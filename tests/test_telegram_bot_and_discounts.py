"""Comprehensive tests for Dual-Purpose Telegram Bot, synced discount codes,
webhook security, S3 backup delivery, 2-way support tickets, broadcast & auto-reminders."""

from __future__ import annotations

import asyncio
import csv
from datetime import datetime, timedelta, timezone
import importlib
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select

import config
from nemov_license_server.app import service as lic_service
from nemov_license_server.app.config import Settings
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.main import create_app
from nemov_license_server.app.models import Account, Payment, Subscription


ADMIN_CHAT_ID = 1371734459
COACH_CHAT_ID = 5500112233
COACH2_CHAT_ID = 5500112244
WEBHOOK_SECRET = "test_tg_webhook_secret_xyz"


class FakeSmsSender:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        self.sent.append((phone, code))
        return True, "ok"


class FakeZibal:
    def __init__(self):
        self.seq = 0
        self.requests: list[dict] = []
        self.verifies: list[dict] = []

    def request_payment(
        self,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str = "",
        email: str = "",
    ) -> tuple[bool, str, str, str]:
        self.seq += 1
        tid = f"88000{self.seq}"
        self.requests.append({
            "track_id": tid,
            "amount_rial": amount_rial,
            "callback_url": callback_url,
            "description": description,
            "mobile": mobile,
        })
        return True, tid, f"https://gateway.zibal.ir/start/{tid}", ""

    def verify_payment(self, authority: str = "", amount_rial: int = 0, track_id: str = "") -> dict:
        tid = authority or track_id
        self.verifies.append({"track_id": tid, "amount_rial": amount_rial})
        return {
            "ok": True,
            "code": 100,
            "ref_id": f"REF-{tid}",
            "card_pan": "6037-99**-****-1234",
            "message": "verified",
        }

    def inquiry_payment(self, track_id: str) -> dict:
        return {"ok": False, "paid": False}


class FakeTelegramClient:
    """In-memory async TelegramClient test double recording every outbound call."""

    def __init__(self, configured: bool = True):
        self._configured = configured
        self.next_msg_id = 100
        self.messages: list[dict] = []
        self.documents: list[dict] = []
        self.photos: list[dict] = []
        self.callbacks: list[dict] = []
        self.webhooks: list[dict] = []
        self.commands: list[dict] = []

    def is_configured(self) -> bool:
        return self._configured

    async def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML", disable_web_page_preview=True, reply_to_message_id=None):
        self.next_msg_id += 1
        rec = {
            "chat_id": int(chat_id),
            "text": str(text),
            "reply_markup": reply_markup,
            "reply_to_message_id": reply_to_message_id,
            "message_id": self.next_msg_id,
        }
        self.messages.append(rec)
        return {"ok": True, "result": {"message_id": self.next_msg_id}}

    async def edit_message_text(self, chat_id, message_id, text, reply_markup=None, parse_mode="HTML", disable_web_page_preview=True):
        self.messages.append({"chat_id": int(chat_id), "message_id": int(message_id), "text": str(text), "reply_markup": reply_markup, "edited": True})
        return {"ok": True, "result": {"message_id": int(message_id)}}

    async def answer_callback_query(self, callback_query_id, text="", show_alert=False):
        self.callbacks.append({"id": callback_query_id, "text": text, "show_alert": show_alert})
        return {"ok": True}

    async def send_document(self, chat_id, filename, file_bytes, caption="", reply_markup=None, parse_mode="HTML"):
        self.next_msg_id += 1
        self.documents.append({
            "chat_id": int(chat_id),
            "filename": filename,
            "size": len(file_bytes),
            "bytes": file_bytes,
            "caption": caption,
            "reply_markup": reply_markup,
        })
        return {"ok": True, "result": {"message_id": self.next_msg_id}}

    async def send_photo(self, chat_id, photo, caption="", reply_markup=None, parse_mode="HTML", filename="photo.jpg"):
        self.next_msg_id += 1
        self.photos.append({"chat_id": int(chat_id), "photo": photo, "caption": caption, "message_id": self.next_msg_id})
        return {"ok": True, "result": {"message_id": self.next_msg_id}}

    async def set_webhook(self, url, secret_token="", allowed_updates=None):
        self.webhooks.append({"url": url, "secret_token": secret_token})
        return {"ok": True}

    async def set_my_commands(self, commands, scope=None):
        self.commands.append({"commands": commands, "scope": scope})
        return {"ok": True}


class FakeS3Storage:
    def __init__(self):
        self.backups: dict[str, bytes] = {}
        self.presigned_calls: list[tuple[str, int]] = []

    def download_backup(self, phone: str) -> bytes | None:
        return self.backups.get(phone)

    def generate_presigned_download_url(self, phone: str, expires_in: int = 900) -> str | None:
        if phone not in self.backups:
            return None
        self.presigned_calls.append((phone, expires_in))
        return f"https://s3.example.invalid/presigned/{phone}?exp={expires_in}"


def _msg_update(chat_id: int, text: str = "", username: str = "coach", first_name: str = "مربی", reply_to_message_id: int | None = None, photo_id: str | None = None, caption: str = "") -> dict:
    msg: dict = {
        "message_id": 1,
        "chat": {"id": chat_id},
        "from": {"id": chat_id, "username": username, "first_name": first_name},
    }
    if text:
        msg["text"] = text
    if caption:
        msg["caption"] = caption
    if photo_id:
        msg["photo"] = [{"file_id": photo_id}]
    if reply_to_message_id is not None:
        msg["reply_to_message"] = {"message_id": reply_to_message_id}
    return {"message": msg}


def _cb_update(chat_id: int, data: str, cb_id: str = "cb1") -> dict:
    return {
        "callback_query": {
            "id": cb_id,
            "data": data,
            "message": {"chat": {"id": chat_id}, "message_id": 1},
        }
    }


class TelegramBotAndDiscountsTest(unittest.TestCase):
    """End-to-end verification of Telegram bot, synced discounts, webhook, scheduler & relay client."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_tg_bot_"))
        self.srv_root = str(config.BASE_DIR / "nemov_cloud_server" / "runflare_app")
        self._added_path = False
        if self.srv_root not in sys.path:
            sys.path.insert(0, self.srv_root)
            self._added_path = True

        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "NEMOV_LOCAL_SQLITE",
                "S3_LOCAL_FALLBACK_DIR",
                "ADMIN_TELEGRAM_IDS",
                "TELEGRAM_WEBHOOK_SECRET",
                "TELEGRAM_BOT_TOKEN",
            )
        }
        os.environ["NEMOV_LOCAL_SQLITE"] = str(self.tmp_dir / "cloud.db")
        os.environ["S3_LOCAL_FALLBACK_DIR"] = str(self.tmp_dir / "s3")
        os.environ["ADMIN_TELEGRAM_IDS"] = str(ADMIN_CHAT_ID)
        os.environ["TELEGRAM_WEBHOOK_SECRET"] = WEBHOOK_SECRET
        os.environ["TELEGRAM_BOT_TOKEN"] = ""

        for mod_name in ("main", "db", "s3_storage", "templates_renderer", "telegram_hooks", "telegram_client", "telegram_bot", "telegram_scheduler"):
            sys.modules.pop(mod_name, None)

        self.cloud_main = importlib.import_module("main")
        self.tg_hooks = importlib.import_module("telegram_hooks")
        self.tg_bot_mod = importlib.import_module("telegram_bot")
        self.tg_client_mod = importlib.import_module("telegram_client")
        self.tg_sched_mod = importlib.import_module("telegram_scheduler")
        self.cloud_main.db.safe_init_and_seed()

        # Spin up isolated license app
        self.fake_sms = FakeSmsSender()
        self.fake_zibal = FakeZibal()
        self.lic_settings = Settings(
            database_url=f"sqlite:///{self.tmp_dir / 'lic.db'}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="tg_test_secret_key",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            zibal_merchant_id="zibal",
            zibal_sandbox=True,
            public_base_url="https://nemovapp.ir/license",
            main_site_url="https://nemovapp.ir",
        )
        self.lic_app = create_app(
            key_manager=Ed25519KeyManager.generate(),
            sms_sender=self.fake_sms,
            payment_gateway=self.fake_zibal,
            settings=self.lic_settings,
        )

        self.fake_tg = FakeTelegramClient(configured=True)
        self.fake_s3 = FakeS3Storage()
        self.bot = self.tg_bot_mod.TelegramBotService(
            db=self.cloud_main.db,
            s3=self.fake_s3,
            client=self.fake_tg,
            license_context_provider=lambda: self.lic_app,
            zibal_client_factory=lambda: self.fake_zibal,
            main_site_url="https://nemovapp.ir",
        )
        self.cloud_main.telegram_bot = self.bot
        self.tg_hooks.register_telegram_notifier(self.bot.notify_sale_event_sync_bridge)
        self.tg_hooks.register_discount_validator(self.cloud_main.db.validate_discount_code)
        self.tg_hooks.register_discount_redeemer(self.cloud_main.db.redeem_discount_code_atomic)

        self.cloud_client = TestClient(self.cloud_main.cloud_app)
        self.lic_client = TestClient(self.lic_app)
        self.api_headers = {"X-API-Key": self.cloud_main.PRIMARY_SECRET_API_KEY}

    def tearDown(self):
        self.tg_hooks.clear_hooks()
        try:
            self.lic_app.state.engine.dispose()
        except Exception:
            pass
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if self._added_path and self.srv_root in sys.path:
            sys.path.remove(self.srv_root)
        for mod_name in ("main", "db", "s3_storage", "templates_renderer", "telegram_hooks", "telegram_client", "telegram_bot", "telegram_scheduler"):
            sys.modules.pop(mod_name, None)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _run(self, coro):
        return asyncio.run(coro)

    def _link_coach(self, chat_id: int, phone: str, name: str = "مربی تست") -> None:
        self.cloud_main.db.upsert_telegram_link(
            chat_id=chat_id, phone=phone, full_name=name, role_mode="coach", state_dict={}
        )

    def _seed_account_with_sub(self, phone: str, name: str, plan_code: str, days_left: int, status: str = "active") -> Account:
        now = datetime.now(timezone.utc)
        with self.lic_app.state.session_factory() as sess:
            acc = sess.scalar(select(Account).where(Account.phone == phone))
            if acc is None:
                acc = Account(phone=phone, full_name=name, trial_used=True)
                sess.add(acc)
                sess.flush()
            sess.add(Subscription(
                account_id=acc.id,
                plan_code=plan_code,
                period_code="monthly",
                status=status,
                starts_at=now - timedelta(days=30 - days_left),
                expires_at=now + timedelta(days=days_left),
                grace_until=now + timedelta(days=days_left + 1),
                source="zibal",
            ))
            sess.commit()
            sess.refresh(acc)
            return acc

    def test_01_webhook_secret_enforcement_and_admin_guard(self):
        # Missing secret header -> 403
        r_miss = self.cloud_client.post("/api/telegram/webhook", json=_msg_update(COACH_CHAT_ID, "/start"))
        self.assertEqual(r_miss.status_code, 403)

        # Wrong secret header -> 403
        r_bad = self.cloud_client.post(
            "/api/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong_secret"},
            json=_msg_update(COACH_CHAT_ID, "/start"),
        )
        self.assertEqual(r_bad.status_code, 403)

        # Valid secret -> 200
        r_ok = self.cloud_client.post(
            "/api/telegram/webhook",
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
            json=_msg_update(COACH_CHAT_ID, "/admin"),
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.json()["denied"])
        self.assertIn("دسترسی", self.fake_tg.messages[-1]["text"])

        # Non-admin calling admin callback -> denied
        res_cb = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "a:stats")))
        self.assertTrue(res_cb["denied"])

        # Admin unconfigured webhook secret -> 403
        with patch.dict(os.environ, {"TELEGRAM_WEBHOOK_SECRET": ""}):
            r_unconf = self.cloud_client.post(
                "/api/telegram/webhook",
                headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
                json=_msg_update(ADMIN_CHAT_ID, "/admin"),
            )
            self.assertEqual(r_unconf.status_code, 403)

    def test_02_otp_linking_flow_and_logout(self):
        self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "/start")))
        self.assertEqual(self.cloud_main.db.get_telegram_link(COACH_CHAT_ID)["state"]["step"], "await_phone")

        # Invalid phone rejected
        r_inv = self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "12345")))
        self.assertEqual(r_inv["action"], "invalid_phone")

        # Valid Persian-digit phone triggers OTP SMS
        r_sent = self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "۰۹۱۲۳۴۵۶۷۸۹")))
        self.assertEqual(r_sent["action"], "otp_sent")
        self.assertEqual(len(self.fake_sms.sent), 1)
        otp_code = self.fake_sms.sent[-1][1]

        # Wrong OTP rejected
        r_bad = self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "00000")))
        self.assertEqual(r_bad["action"], "otp_verify_failed")

        # Correct OTP (Persian digits) links account
        persian_otp = otp_code.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        r_ok = self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, persian_otp)))
        self.assertEqual(r_ok["action"], "linked")
        self.assertEqual(self.cloud_main.db.get_telegram_link(COACH_CHAT_ID)["phone"], "09123456789")

        # Logout unlinks phone
        r_out = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:logout")))
        self.assertEqual(r_out["action"], "logout")
        self.assertEqual(self.cloud_main.db.get_telegram_link(COACH_CHAT_ID)["phone"], "")

    def test_03_discount_lifecycle_preview_and_server_side_zibal_reduction(self):
        db = self.cloud_main.db
        db.create_discount_code("SAVE20", percent=20, scope="both", max_uses=2, per_user_limit=1, created_by="admin")
        db.create_discount_code("SMSONLY", percent=50, scope="sms", max_uses=5, per_user_limit=1)
        db.create_discount_code("LICONLY", percent=10, scope="license", max_uses=5, per_user_limit=1)
        db.create_discount_code(
            "EXPIRED10", percent=10, scope="both",
            expires_at=(datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        )
        with self.assertRaises(ValueError):
            db.create_discount_code("BIG99", percent=99, scope="both")
        db.create_discount_code("BIG90", percent=90, scope="both")

        # Scope & expiry checks
        self.assertFalse(db.validate_discount_code("SMSONLY", "09120000001", "license", 999_000)["valid"])
        self.assertFalse(db.validate_discount_code("LICONLY", "09120000001", "sms", 30_000)["valid"])
        self.assertFalse(db.validate_discount_code("EXPIRED10", "09120000001", "sms", 30_000)["valid"])

        # Preview endpoint (lowercase + Persian digits)
        r_prev = self.cloud_client.post(
            "/api/discount/preview",
            json={"code": "save۲۰", "phone": "۰۹۱۲۳۳۳۴۴۵۵", "order_type": "sms", "original_toman": 100_000},
        )
        self.assertEqual(r_prev.status_code, 200)
        pv = r_prev.json()
        self.assertTrue(pv["valid"])
        self.assertEqual(pv["code"], "SAVE20")
        self.assertEqual(pv["discount_toman"], 20_000)
        self.assertEqual(pv["final_toman"], 80_000)

        # Min payable floor (1,000 Toman): 90% off 1,500 would be 150 -> clamped to 1,000
        floor_res = db.validate_discount_code("BIG90", "09129999999", "sms", 1500)
        self.assertTrue(floor_res["valid"])
        self.assertEqual(floor_res["final_toman"], 1000)

        # SMS recharge with discount code charges discounted Rial on Zibal & redeems atomically on callback
        self._link_coach(COACH_CHAT_ID, "09123334455", "سهراب")
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            r_sms = self.cloud_client.post(
                "/api/sms/recharge/create",
                headers=self.api_headers,
                json={"phone": "09123334455", "sms_count": 100, "trainer_name": "سهراب", "discount_code": "save۲۰"},
            )
            self.assertEqual(r_sms.status_code, 200, r_sms.text)
            ord_sms = r_sms.json()
            self.assertEqual(ord_sms["amount_toman"], 24_000)
            self.assertEqual(ord_sms["amount_rial"], 240_000)
            self.assertEqual(self.fake_zibal.requests[-1]["amount_rial"], 240_000)

            cb = self.cloud_client.get(f"/sms/payment/callback?trackId={ord_sms['track_id']}&success=1&status=2")
            self.assertEqual(cb.status_code, 200)

        # Idempotent double redemption fails silently without double-incrementing used_count
        self.assertEqual(db.get_discount_code("SAVE20")["used_count"], 1)
        self.assertFalse(db.redeem_discount_code_atomic("SAVE20", "09123334455", "sms", ord_sms["order_id"], 30_000, 6_000, 24_000))
        self.assertEqual(db.get_discount_code("SAVE20")["used_count"], 1)

        # per_user_limit=1 blocks same phone from reusing SAVE20
        self.assertFalse(db.validate_discount_code("SAVE20", "09123334455", "sms", 30_000)["valid"])

        # Coach receipt & admin sale alert fired
        coach_msgs = [m["text"] for m in self.fake_tg.messages if m["chat_id"] == COACH_CHAT_ID]
        admin_msgs = [m["text"] for m in self.fake_tg.messages if m["chat_id"] == ADMIN_CHAT_ID]
        self.assertTrue(any("رسید شارژ بسته پیامکی" in t for t in coach_msgs))
        self.assertTrue(any("فروش جدید بسته پیامکی" in t and "SAVE20" in t for t in admin_msgs))

        # License checkout with SAVE20 (2nd user uses final slot -> max_uses=2 exhausted)
        acc2 = self._seed_account_with_sub("09127770002", "کاوه", "bronze", 20)
        with self.lic_app.state.session_factory() as sess:
            co = lic_service.create_checkout(
                sess,
                account=sess.get(Account, acc2.id),
                plan_code="silver",
                period_code="monthly",
                callback_url="https://nemovapp.ir/license/payment/callback",
                settings=self.lic_settings,
                gateway=self.fake_zibal,
                discount_code="SAVE20",
            )
            self.assertEqual(co["amount_toman"], 1_039_200)  # 1,299,000 * 0.8
            self.assertEqual(co["amount_rial"], 10_392_000)

            lic_service.complete_payment_callback(
                sess,
                authority=co["authority"],
                status_param="OK",
                settings=self.lic_settings,
                gateway=self.fake_zibal,
            )

        self.assertEqual(db.get_discount_code("SAVE20")["used_count"], 2)
        self.assertFalse(db.validate_discount_code("SAVE20", "09129998877", "license", 999_000)["valid"])
        admin_msgs_after = [m["text"] for m in self.fake_tg.messages if m["chat_id"] == ADMIN_CHAT_ID]
        self.assertTrue(any("فروش جدید اشتراک" in t for t in admin_msgs_after))

        # Verify admin stats actually counts verified license revenue (no AttributeError on paid_at!)
        r_st_rev = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:stats")))
        self.assertEqual(r_st_rev["sms_30"], 24_000)
        self.assertEqual(r_st_rev["lic_30"], 1_039_200)

        # Verify coach history marks verified license payment as موفق ✅
        self._link_coach(COACH2_CHAT_ID, "09127770002", "کاوه")
        self._run(self.bot.handle_update(_cb_update(COACH2_CHAT_ID, "c:history")))
        self.assertIn("موفق ✅", self.fake_tg.messages[-1]["text"])

        # Checkout page renders discount input & apply button
        r_co_html = self.lic_client.get("/checkout")
        self.assertEqual(r_co_html.status_code, 200)
        self.assertIn("کد تخفیف", r_co_html.text)
        self.assertIn("/api/discount/preview", r_co_html.text)

    def test_04_coach_flows_status_no_device_count_sms_history_backup_download(self):
        phone = "09126661122"
        other_phone = "09129999988"
        self._link_coach(COACH_CHAT_ID, phone, "آرش")
        self._seed_account_with_sub(phone, "آرش", "gold", 15)
        self.cloud_main.db.upsert_sms_account({
            "phone": phone, "trainer_name": "آرش", "remaining": 85, "total_credited": 100, "total_used": 15, "status": "active", "last_recharge_shamsi": "1405/10/01"
        })

        # 1) Status: MUST NOT mention device/HWID count anywhere!
        r_st = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:status")))
        self.assertEqual(r_st["action"], "coach_status")
        st_txt = self.fake_tg.messages[-1]["text"]
        self.assertIn("طلایی", st_txt)
        self.assertIn("🟩", st_txt)
        for forbidden in ("دستگاه", "HWID", "hwid", "دیوایس", "اسلات"):
            self.assertNotIn(forbidden, st_txt)

        # 2) SMS menu + custom validation (<50, >1000, "abc", Persian ۷۳)
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:sms_menu")))
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:sp_custom")))
        for bad in ("49", "1001", "abc"):
            res = self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, bad)))
            self.assertEqual(res["action"], "invalid_sms_count")
        res_ok = self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "۷۳")))
        self.assertEqual(res_ok["action"], "sms_discount_prompt")
        self.assertEqual(res_ok["sms_count"], 73)
        res_pay = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:sp_pay:73")))
        self.assertEqual(res_pay["action"], "sms_checkout_created")
        self.assertEqual(res_pay["amount_toman"], 73 * 300)

        # 3) License checkout link from bot
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:buy_lic")))
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:lp:silver")))
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:ld:silver:monthly")))
        r_lic = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:ld_pay:silver:monthly")))
        self.assertEqual(r_lic["action"], "lic_checkout_created")
        self.assertTrue(r_lic["payment_url"].startswith("https://gateway.zibal.ir/start/"))

        # 4) Combined history shows orders
        r_hist = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:history")))
        self.assertEqual(r_hist["action"], "coach_history")
        self.assertGreaterEqual(r_hist["count"], 2)

        # 5) Backup: missing -> small (sendDocument) -> >50MB (presigned URL) & own-phone isolation
        self.fake_s3.backups[other_phone] = b"OTHER_COACH_DB"
        r_b0 = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:backup")))
        self.assertEqual(r_b0["action"], "backup_not_found")
        self.assertEqual(len(self.fake_tg.documents), 0)

        self.fake_s3.backups[phone] = b"SMALL_DB_BYTES"
        r_b1 = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:backup")))
        self.assertEqual(r_b1["action"], "backup_sent_document")
        self.assertEqual(self.fake_tg.documents[-1]["bytes"], b"SMALL_DB_BYTES")

        self.fake_s3.backups[phone] = b"x" * (50 * 1024 * 1024 + 10)
        r_b2 = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:backup")))
        self.assertEqual(r_b2["action"], "backup_sent_presigned")
        self.assertEqual(self.fake_s3.presigned_calls[-1], (phone, 900))
        self.assertIn("s3.example.invalid/presigned/", str(self.fake_tg.messages[-1]["reply_markup"]))

        # 6) Download link
        r_dl = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:download")))
        self.assertEqual(r_dl["action"], "download")
        self.assertIn("3.4.8", self.fake_tg.messages[-1]["text"])

    def test_05_admin_stats_search_manage_discount_wizard_broadcast_tickets_and_mode_switch(self):
        phone_exp = "09120001111"
        phone_ok = "09120002222"
        self._link_coach(COACH_CHAT_ID, phone_exp, "فرهاد")
        self._link_coach(COACH2_CHAT_ID, phone_ok, "مهدی")
        self._seed_account_with_sub(phone_exp, "فرهاد", "silver", 5)  # <= 7 days!
        self._seed_account_with_sub(phone_ok, "مهدی", "gold", 25)

        # Stats show expiring <= 7 days
        r_stats = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:stats")))
        self.assertEqual(r_stats["action"], "admin_stats")
        self.assertEqual(r_stats["active_coaches"], 2)
        self.assertEqual(r_stats["expiring_7d_count"], 1)
        self.assertIn(phone_exp, self.fake_tg.messages[-1]["text"])

        # Search + extend + change plan + SMS adjust + block/unblock
        self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:search")))
        r_srch = self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "فرهاد")))
        self.assertEqual(r_srch["phones"], [phone_exp])

        r_ext = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:ext:{phone_exp}:7")))
        self.assertEqual(r_ext["action"], "extended")

        r_plan = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:setplan:{phone_exp}:gold")))
        self.assertEqual(r_plan["plan_code"], "gold")

        self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:smsadj:{phone_exp}")))
        r_sms1 = self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "+100")))
        self.assertEqual(r_sms1["new_remaining"], 100)
        self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:smsadj:{phone_exp}")))
        r_sms2 = self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "-30")))
        self.assertEqual(r_sms2["new_remaining"], 70)

        r_blk = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:blk:{phone_exp}:1")))
        self.assertTrue(r_blk["blocked"])
        r_unblk = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:blk:{phone_exp}:0")))
        self.assertFalse(r_unblk["blocked"])

        # Discount wizard + 1-click Broadcast + toggle active
        self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:dnew")))
        self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "YELDA25")))
        self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "25")))
        self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:dscope:both")))
        self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "10")))
        r_dc = self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "7")))
        self.assertEqual(r_dc["action"], "disc_created")
        self.assertEqual(r_dc["code"], "YELDA25")

        r_bc_disc = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:dbcast:YELDA25")))
        self.assertEqual(r_bc_disc["sent"], 2)

        self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:dtog:YELDA25")))
        self.assertEqual(int(self.cloud_main.db.get_discount_code("YELDA25")["is_active"]), 0)

        # 2-way ticket forwarding & Reply routing
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:support")))
        r_tk = self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "سلام، راهنمایی می‌خواستم")))
        self.assertEqual(r_tk["action"], "support_forwarded")
        forwarded = next(m for m in reversed(self.fake_tg.messages) if m["chat_id"] == ADMIN_CHAT_ID)
        admin_msg_id = forwarded["message_id"]

        r_rep = self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "پاسخ پشتیبانی: حتماً!", reply_to_message_id=admin_msg_id)))
        self.assertEqual(r_rep["action"], "ticket_reply_sent")
        coach_last = next(m for m in reversed(self.fake_tg.messages) if m["chat_id"] == COACH_CHAT_ID)
        self.assertIn("پاسخ پشتیبانی: حتماً!", coach_last["text"])

    def test_07_admin_coach_directory_filters_pagination_and_security(self):
        # Seed diverse coaches: 1 gold, 1 silver, 1 bronze, 1 trial, 1 expired/blocked, plus extra to test pagination (>8)
        self._seed_account_with_sub("09121110001", "سارا طلایی", "gold", 20)
        self._seed_account_with_sub("09121110002", "رضا نقره‌ای", "silver", 12)
        self._seed_account_with_sub("09121110003", "امیر برنزی", "bronze", 8)
        self._seed_account_with_sub("09121110004", "نیما تست", "gold", 4, status="trial")
        acc_exp = self._seed_account_with_sub("09121110005", "کاوه منقضی", "silver", 0)
        with self.lic_app.state.session_factory() as sess:
            a = sess.get(Account, acc_exp.id)
            a.is_blocked = True
            sess.commit()

        for i in range(6, 11):
            self._seed_account_with_sub(f"091211100{i:02d}", f"مربی {i}", "silver", 10 + i)

        # Non-admin must be rejected on all directory callbacks
        for cb in ("a:coaches", "a:clist:all:0", "a:card:09121110001"):
            r_deny = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, cb)))
            self.assertTrue(r_deny["denied"])

        # Filter summary counts (include any seeded SMS-only accounts in baseline 'expired' count)
        baseline_sms_only = len(self.cloud_main.db.get_all_sms_accounts() or [])
        r_flt = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:coaches")))
        self.assertEqual(r_flt["action"], "admin_coaches_filter")
        self.assertEqual(r_flt["counts"], {
            "all": 10 + baseline_sms_only,
            "gold": 1,
            "silver": 6,
            "bronze": 1,
            "trial": 1,
            "expired": 1 + baseline_sms_only,
        })

        # Individual plan filters & NO device/HWID count text
        for bucket, expected_phone in [
            ("gold", "09121110001"),
            ("bronze", "09121110003"),
            ("trial", "09121110004"),
        ]:
            r_b = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:clist:{bucket}:0")))
            self.assertEqual(r_b["action"], "admin_coaches_list")
            self.assertEqual(r_b["phones"], [expected_phone])
            msg_txt = self.fake_tg.messages[-1]["text"]
            for forbidden_word in ("دستگاه", "HWID", "hwid", "اسلات"):
                self.assertNotIn(forbidden_word, msg_txt)

        r_exp = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:clist:expired:0")))
        self.assertEqual(r_exp["action"], "admin_coaches_list")
        self.assertIn("09121110005", r_exp["phones"])
        self.assertEqual(r_exp["total"], 1 + baseline_sms_only)

        # Pagination on 'all' (page size 8 -> page 0 has 8, page 1 has remainder)
        expected_total = 10 + baseline_sms_only
        r_p0 = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:clist:all:0")))
        self.assertEqual(r_p0["total"], expected_total)
        self.assertEqual(len(r_p0["phones"]), 8)
        self.assertIn("صفحه بعد", str(self.fake_tg.messages[-1]["reply_markup"]))

        r_p1 = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:clist:all:1")))
        self.assertEqual(len(r_p1["phones"]), min(8, expected_total - 8))
        self.assertIn("صفحه قبل", str(self.fake_tg.messages[-1]["reply_markup"]))

        # Tapping a coach opens their management card directly
        r_card = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:card:09121110001")))
        self.assertEqual(r_card["action"], "admin_coach_card")
        self.assertIn("09121110001", self.fake_tg.messages[-1]["text"])
        self.assertIn("تمدید ۳۰ روز", str(self.fake_tg.messages[-1]["reply_markup"]))
        self.assertIn("a:tx:09121110001", str(self.fake_tg.messages[-1]["reply_markup"]))

        # Seed a license Payment and SMS recharge order for 09121110001
        from nemov_license_server.app.models import Payment
        with self.lic_app.state.session_factory() as sess:
            acc1 = sess.scalar(select(Account).where(Account.phone == "09121110001"))
            sess.add(Payment(
                account_id=acc1.id,
                plan_code="gold",
                period_code="monthly",
                amount_toman=1599000,
                amount_rial=15990000,
                authority="TRACK-LIC-777",
                ref_id="REF-LIC-888",
                status="verified",
                invoice_no="INV-TEST-001",
                discount_code="VIP10",
                verified_at=datetime.now(timezone.utc),
            ))
            sess.commit()
        sms_ord = self.cloud_main.db.create_sms_recharge_order({
            "order_id": "SMS-ORD-TX1",
            "phone": "09121110001",
            "trainer_name": "سارا طلایی",
            "sms_count": 100,
            "amount_toman": 30000,
            "amount_rial": 300000,
            "track_id": "TRK-SMS-111",
            "status": "pending",
        })
        now_iso = datetime.now(timezone.utc).isoformat()
        self.cloud_main.db.mark_sms_recharge_paid_atomic(
            order_id=sms_ord["order_id"],
            ref_id="REF-SMS-222",
            card_pan="6037****1234",
            paid_at=now_iso,
            paid_at_shamsi="1405/10/04 00:50",
        )

        # Non-admin denied on a:tx
        r_tx_deny = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "a:tx:09121110001")))
        self.assertTrue(r_tx_deny["denied"])

        # Admin sees full origin, license payment, and SMS recharge details with NO device/HWID count
        r_tx = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:tx:09121110001")))
        self.assertEqual(r_tx["action"], "admin_coach_transactions")
        self.assertEqual(r_tx["subscription_count"], 1)
        self.assertEqual(r_tx["payment_count"], 1)
        self.assertEqual(r_tx["sms_order_count"], 1)
        tx_txt = self.fake_tg.messages[-1]["text"]
        for expected in ("zibal", "INV-TEST-001", "REF-LIC-888", "TRACK-LIC-777", "VIP10", "TRK-SMS-111", "REF-SMS-222"):
            self.assertIn(expected, tx_txt)
        for forbidden_word in ("دستگاه", "HWID", "hwid", "اسلات"):
            self.assertNotIn(forbidden_word, tx_txt)

        # Switch-to-Coach test mode & return
        r_sw = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:as_coach")))
        self.assertEqual(r_sw["action"], "admin_as_coach")
        self.assertEqual(self.cloud_main.db.get_telegram_link(ADMIN_CHAT_ID)["role_mode"], "admin_as_coach")
        r_back = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:menu")))
        self.assertEqual(r_back["action"], "admin_menu")
        self.assertEqual(self.cloud_main.db.get_telegram_link(ADMIN_CHAT_ID)["role_mode"], "admin")

    def test_06_auto_reminders_deduplication_and_button_style_fallback(self):
        p3 = "09121110003"
        p1 = "09121110001"
        p_ok = "09121110099"
        self._link_coach(1003, p3, "مربی سه روزه")
        self._link_coach(1001, p1, "مربی یک روزه")
        self._link_coach(1099, p_ok, "مربی سالم")

        self._seed_account_with_sub(p3, "مربی سه روزه", "bronze", 3)
        self._seed_account_with_sub(p1, "مربی یک روزه", "silver", 1)
        self._seed_account_with_sub(p_ok, "مربی سالم", "gold", 20)

        self.cloud_main.db.upsert_sms_account({"phone": p3, "trainer_name": "سه", "remaining": 5, "total_credited": 50, "total_used": 45, "status": "active", "last_recharge_shamsi": "-"})
        self.cloud_main.db.upsert_sms_account({"phone": p_ok, "trainer_name": "سالم", "remaining": 50, "total_credited": 50, "total_used": 0, "status": "active", "last_recharge_shamsi": "-"})

        r1 = self._run(self.tg_sched_mod.run_reminder_check_once(self.bot))
        self.assertEqual(r1["expiry_sent"], 2)
        self.assertEqual(r1["low_sms_sent"], 1)
        self.assertEqual([m["chat_id"] for m in self.fake_tg.messages if m["chat_id"] == 1099], [])

        # Second run is 100% deduplicated
        r2 = self._run(self.tg_sched_mod.run_reminder_check_once(self.bot))
        self.assertEqual(r2["expiry_sent"], 0)
        self.assertEqual(r2["low_sms_sent"], 0)

        # TelegramClient strips button `style` on fallback retry
        markup = self.tg_client_mod.inline_keyboard([
            [self.tg_client_mod.inline_button("OK", callback_data="x", style="success")]
        ])
        stripped = self.tg_client_mod.strip_button_styles(markup)
        self.assertIn("style", markup["inline_keyboard"][0][0])
        self.assertNotIn("style", stripped["inline_keyboard"][0][0])

        calls = []

        class _FakeResp:
            def __init__(self, payload):
                self._p = payload
                self.content = b"{}"
                self.is_success = True

            def json(self):
                return self._p

        class _FakeAsyncClient:
            def __init__(self, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, json=None, headers=None):
                calls.append({"json": json, "headers": headers})
                if len(calls) == 1:
                    return _FakeResp({"ok": False, "description": "Bad Request: style unsupported"})
                return _FakeResp({"ok": True, "result": {"message_id": 7}})

        client = self.tg_client_mod.TelegramClient(token="123:ABC", api_base_url="https://relay.example", relay_secret="rel_sec")
        with patch.object(self.tg_client_mod.httpx, "AsyncClient", _FakeAsyncClient):
            out = self._run(client.send_message(100, "hello", reply_markup=markup))
        self.assertTrue(out["ok"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["headers"]["X-Relay-Secret"], "rel_sec")
        self.assertNotIn("style", calls[1]["json"]["reply_markup"]["inline_keyboard"][0][0])

    def test_09_admin_suite_v2_recent_tx_csv_dm_backup_and_delete(self):
        # Non-admin MUST be rejected on ALL new v2 admin callbacks
        for cb in (
            "a:recent",
            "a:rtx:all",
            "a:rtx:paid",
            "a:export",
            "a:exp:coaches",
            "a:exp:sales",
            "a:dm:09128881111",
            "a:abackup:09128881111",
            "a:del:09128881111",
            "a:delok:09128881111",
        ):
            r_deny = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, cb)))
            self.assertTrue(r_deny["denied"], f"Expected denied for {cb}")

        # Seed coaches: 1 linked with mixed license+SMS orders, 1 unlinked
        phone_linked = "09128881111"
        phone_unlinked = "09128882222"
        acc1 = self._seed_account_with_sub(phone_linked, "پارسا تستی", "gold", 20)
        self._seed_account_with_sub(phone_unlinked, "سهیل بدون‌تلگرام", "bronze", 10)
        self._link_coach(COACH_CHAT_ID, phone_linked, "پارسا تستی")
        self.cloud_main.db.upsert_sms_account({
            "phone": phone_linked, "trainer_name": "پارسا تستی", "remaining": 120,
            "total_credited": 150, "total_used": 30, "status": "active", "last_recharge_shamsi": "1405/10/01",
        })

        now = datetime.now(timezone.utc)
        with self.lic_app.state.session_factory() as sess:
            sess.add_all([
                Payment(
                    account_id=acc1.id, plan_code="gold", period_code="monthly",
                    amount_toman=1_279_200, amount_rial=12_792_000, original_amount_toman=1_599_000,
                    discount_code="SAVE20", discount_amount_toman=319_800,
                    authority="AUTH-PAID-1", ref_id="REF-PAID-1", status="verified",
                    invoice_no="NMV-V2-PAID", created_at=now - timedelta(hours=3), verified_at=now - timedelta(hours=2),
                ),
                Payment(
                    account_id=acc1.id, plan_code="silver", period_code="monthly",
                    amount_toman=1_299_000, amount_rial=12_990_000,
                    authority="AUTH-FAIL-1", ref_id="", status="failed",
                    invoice_no="NMV-V2-FAIL", created_at=now - timedelta(hours=4),
                ),
            ])
            sess.commit()

        self.cloud_main.db.create_sms_recharge_order({
            "order_id": "sms_v2_paid", "phone": phone_linked, "trainer_name": "پارسا تستی",
            "sms_count": 100, "unit_price_toman": 300, "amount_toman": 30_000, "amount_rial": 300_000,
            "track_id": "TRK-SMS-PAID", "ref_id": "REF-SMS-PAID", "status": "paid", "credited": 1,
            "created_at": (now - timedelta(hours=1)).isoformat(), "paid_at": (now - timedelta(minutes=30)).isoformat(),
            "created_at_shamsi": "1405/10/03 00:00", "paid_at_shamsi": "1405/10/03 00:30",
        })
        self.cloud_main.db.create_sms_recharge_order({
            "order_id": "sms_v2_pend", "phone": phone_linked, "trainer_name": "پارسا تستی",
            "sms_count": 50, "unit_price_toman": 300, "amount_toman": 15_000, "amount_rial": 150_000,
            "track_id": "TRK-SMS-PEND", "ref_id": "", "status": "pending", "credited": 0,
            "created_at": now.isoformat(), "paid_at": "",
            "created_at_shamsi": "1405/10/03 01:00", "paid_at_shamsi": "-",
        })
        self.cloud_main.db.mark_reminder_sent(f"exp:{phone_linked}:2026-12-30:3", phone_linked, "expiry_3d")
        self.cloud_main.db.create_discount_code("V2DEL", percent=10, scope="both")
        self.cloud_main.db.redeem_discount_code_atomic("V2DEL", phone_linked, "sms", "sms_v2_paid", 30_000, 3_000, 27_000)

        # Feature 1: Recent transactions + filters (all, paid, failed, pending)
        r_all = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:recent")))
        self.assertEqual(r_all["action"], "admin_recent_transactions")
        self.assertEqual(r_all["filter"], "all")
        self.assertEqual(r_all["count"], 4)

        r_paid = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:rtx:paid")))
        self.assertEqual(r_paid["count"], 2)
        self.assertEqual({t["ref_id"] for t in r_paid["items"]}, {"REF-PAID-1", "REF-SMS-PAID"})

        r_fail = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:rtx:failed")))
        self.assertEqual(r_fail["count"], 1)
        self.assertEqual(r_fail["items"][0]["track_id"], "AUTH-FAIL-1")

        r_pend = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:rtx:pending")))
        self.assertEqual(r_pend["count"], 1)
        self.assertEqual(r_pend["items"][0]["track_id"], "TRK-SMS-PEND")

        # Feature 2: Export submenu + Coaches & Sales UTF-8 BOM CSVs (zero device/HWID columns)
        r_expm = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:export")))
        self.assertEqual(r_expm["action"], "admin_export_menu")

        r_ccsv = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:exp:coaches")))
        self.assertEqual(r_ccsv["action"], "admin_export_coaches")
        doc_c = self.fake_tg.documents[-1]
        self.assertTrue(doc_c["bytes"].startswith(b"\xef\xbb\xbf"))
        c_rows = list(csv.reader(io.StringIO(doc_c["bytes"].decode("utf-8-sig"))))
        self.assertEqual(c_rows[0], ["نام", "موبایل", "پلن", "وضعیت", "روز باقی‌مانده", "موجودی پیامک", "آخرین بکاپ ابری"])
        for forbidden in ("دستگاه", "HWID", "hwid", "دیوایس", "اسلات"):
            self.assertNotIn(forbidden, " ".join(c_rows[0]))
        self.assertTrue(any(r[1] == phone_linked and r[5] == "120" for r in c_rows[1:]))

        r_scsv = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:exp:sales")))
        self.assertEqual(r_scsv["action"], "admin_export_sales")
        doc_s = self.fake_tg.documents[-1]
        self.assertTrue(doc_s["bytes"].startswith(b"\xef\xbb\xbf"))
        s_rows = list(csv.reader(io.StringIO(doc_s["bytes"].decode("utf-8-sig"))))
        self.assertEqual(
            s_rows[0],
            ["نوع", "موبایل", "شرح", "مبلغ اصلی (تومان)", "کد تخفیف", "مبلغ تخفیف (تومان)", "مبلغ نهایی (تومان)", "وضعیت", "تاریخ شمسی", "کد پیگیری", "رسید بانکی"],
        )
        self.assertEqual(len(s_rows) - 1, 4)
        self.assertTrue(any(r[4] == "SAVE20" and r[6] == "1279200" for r in s_rows[1:]))

        # Feature 3: Direct Message (unlinked notice + linked text delivery)
        r_dm_un = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:dm:{phone_unlinked}")))
        self.assertEqual(r_dm_un["action"], "admin_dm_not_linked")
        self.assertIn("متصل نکرده", self.fake_tg.messages[-1]["text"])

        r_dm_pr = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:dm:{phone_linked}")))
        self.assertEqual(r_dm_pr["action"], "admin_dm_prompt")
        r_dm_ok = self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "سلام پارسا جان!")))
        self.assertEqual(r_dm_ok["action"], "admin_dm_sent")
        self.assertEqual(r_dm_ok["sent"], 1)
        coach_dm = next(m for m in reversed(self.fake_tg.messages) if m["chat_id"] == COACH_CHAT_ID)
        self.assertIn("پیام از مدیریت نِمو", coach_dm["text"])
        self.assertIn("سلام پارسا جان!", coach_dm["text"])

        # Feature 4: Admin backup download (missing -> <=50MB document -> >50MB presigned URL)
        r_b0 = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:abackup:{phone_linked}")))
        self.assertEqual(r_b0["action"], "admin_backup_not_found")

        self.fake_s3.backups[phone_linked] = b"ADMIN_SMALL_DB"
        r_b1 = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:abackup:{phone_linked}")))
        self.assertEqual(r_b1["action"], "admin_backup_sent_document")
        self.assertEqual(self.fake_tg.documents[-1]["chat_id"], ADMIN_CHAT_ID)
        self.assertEqual(self.fake_tg.documents[-1]["bytes"], b"ADMIN_SMALL_DB")

        self.fake_s3.backups[phone_linked] = b"Z" * (50 * 1024 * 1024 + 5)
        r_b2 = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:abackup:{phone_linked}")))
        self.assertEqual(r_b2["action"], "admin_backup_sent_presigned")
        self.assertEqual(self.fake_s3.presigned_calls[-1], (phone_linked, 900))
        self.assertIn("s3.example.invalid/presigned/", str(self.fake_tg.messages[-1]["reply_markup"]))

        # Feature 5: 2-step delete confirmation -> permanent purge across license + cloud DB
        r_del1 = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:del:{phone_linked}")))
        self.assertEqual(r_del1["action"], "admin_delete_confirm_prompt")
        self.assertIn(f"a:delok:{phone_linked}", str(self.fake_tg.messages[-1]["reply_markup"]))

        r_del2 = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:delok:{phone_linked}")))
        self.assertEqual(r_del2["action"], "admin_coach_deleted")
        self.assertEqual(r_del2["license_deleted"], 1)
        self.assertEqual(r_del2["cloud_counts"]["sms_accounts"], 1)
        self.assertEqual(r_del2["cloud_counts"]["sms_recharge_payments"], 2)
        self.assertEqual(r_del2["cloud_counts"]["telegram_links"], 1)
        self.assertEqual(r_del2["cloud_counts"]["telegram_reminder_logs"], 1)
        self.assertEqual(r_del2["cloud_counts"]["discount_redemptions"], 1)

        # Verify coach is gone from DB, directory list, and active stats
        with self.lic_app.state.session_factory() as sess:
            self.assertIsNone(sess.scalar(select(Account).where(Account.phone == phone_linked)))
        self.assertIsNone(self.cloud_main.db.get_sms_account(phone_linked))
        self.assertEqual(self.cloud_main.db.get_telegram_links_by_phone(phone_linked), [])

        r_dir = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:clist:all:0")))
        self.assertNotIn(phone_linked, r_dir["phones"])
        self.assertIn(phone_unlinked, r_dir["phones"])

        r_st = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, "a:stats")))
        self.assertEqual(r_st["active_coaches"], 1)


if __name__ == "__main__":
    unittest.main()
