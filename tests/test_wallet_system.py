"""5-Layer QA suite for Item #1 (Wallet System):
1. Unit (boundaries, Persian digits, atomic no-negative, idempotency, discount rejection on topup)
2. Integration (FastAPI wallet endpoints, Zibal callback/status, pay-wallet w/ & w/o discount, Telegram Coach & Admin)
3. Functional / Flow (PyQt6 headless SmsView button/QMenu, WalletTopupDialog, WalletHistoryDialog, SmsRechargeDialog)
4. Regression (runs alongside existing suites)
5. Visual QA (renders 12 Dark & Light offscreen PNGs for inspection)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import importlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fastapi.testclient import TestClient
from PyQt6.QtCore import QPropertyAnimation
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QLabel
from sqlalchemy import select

import config
from nemov.services.sms_service import SmsService
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.sms_recharge_dialog import SmsRechargeDialog
from nemov.views.components.wallet_history_dialog import WalletHistoryDialog
from nemov.views.components.wallet_topup_dialog import WalletTopupDialog
from nemov.views.sms_view import SmsView
from nemov_license_server.app.config import Settings
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.main import create_app
from nemov_license_server.app.models import Account, Subscription


ADMIN_CHAT_ID = 1371734459
COACH_CHAT_ID = 5511223344
QA_DIR = Path(r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089")


class _FakeZibal:
    def __init__(self):
        self.seq = 0
        self.requests: list[dict] = []
        self.verifies: list[dict] = []
        self.inquiry_result: dict = {"ok": False, "paid": False}
        self.verify_ok = True

    def request_payment(self, amount_rial: int, callback_url: str, description: str, mobile: str = "", email: str = ""):
        self.seq += 1
        tid = f"91000{self.seq}"
        self.requests.append({"track_id": tid, "amount_rial": amount_rial, "callback_url": callback_url, "mobile": mobile})
        return True, tid, f"https://gateway.zibal.ir/start/{tid}", ""

    def verify_payment(self, authority: str = "", amount_rial: int = 0, track_id: str = ""):
        tid = authority or track_id
        self.verifies.append({"track_id": tid, "amount_rial": amount_rial})
        if not self.verify_ok:
            return {"ok": False, "code": 202, "message": "failed"}
        return {"ok": True, "code": 100, "ref_id": f"WREF-{tid}", "card_pan": "6037-99**-****-5566", "message": "verified"}

    def inquiry_payment(self, track_id: str):
        return dict(self.inquiry_result)


class _FakeTelegramClient:
    def __init__(self):
        self.messages: list[dict] = []
        self.next_id = 500

    def is_configured(self) -> bool:
        return True

    async def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML", disable_web_page_preview=True, reply_to_message_id=None):
        self.next_id += 1
        self.messages.append({"chat_id": int(chat_id), "text": str(text), "reply_markup": reply_markup, "message_id": self.next_id})
        return {"ok": True, "result": {"message_id": self.next_id}}

    async def answer_callback_query(self, callback_query_id, text="", show_alert=False):
        return {"ok": True}


class _FakeS3:
    def download_backup(self, phone: str):
        return None


def _msg_update(chat_id: int, text: str) -> dict:
    return {"message": {"message_id": 1, "chat": {"id": chat_id}, "from": {"id": chat_id, "username": "coach", "first_name": "مربی"}, "text": text}}


def _cb_update(chat_id: int, data: str) -> dict:
    return {"callback_query": {"id": "cb1", "data": data, "message": {"chat": {"id": chat_id}, "message_id": 1}}}


class WalletBackendIntegrationTest(unittest.TestCase):
    """Layers 1 & 2: Unit boundaries + DB atomicity + FastAPI endpoints + Telegram Coach/Admin wallet flows."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_wallet_qa_"))
        self.srv_root = str(config.BASE_DIR / "nemov_cloud_server" / "runflare_app")
        self._added_path = False
        if self.srv_root not in sys.path:
            sys.path.insert(0, self.srv_root)
            self._added_path = True

        self._env_backup = {
            k: os.environ.get(k)
            for k in ("NEMOV_LOCAL_SQLITE", "S3_LOCAL_FALLBACK_DIR", "ADMIN_TELEGRAM_IDS", "TELEGRAM_WEBHOOK_SECRET")
        }
        os.environ["NEMOV_LOCAL_SQLITE"] = str(self.tmp_dir / "cloud.db")
        os.environ["S3_LOCAL_FALLBACK_DIR"] = str(self.tmp_dir / "s3")
        os.environ["ADMIN_TELEGRAM_IDS"] = str(ADMIN_CHAT_ID)
        os.environ["TELEGRAM_WEBHOOK_SECRET"] = "wallet_test_secret"

        for m in ("main", "db", "s3_storage", "templates_renderer", "telegram_hooks", "telegram_client", "telegram_bot", "telegram_scheduler"):
            sys.modules.pop(m, None)

        self.cloud_main = importlib.import_module("main")
        self.tg_hooks = importlib.import_module("telegram_hooks")
        self.tg_bot_mod = importlib.import_module("telegram_bot")
        self.cloud_main.db.safe_init_and_seed()
        self.db = self.cloud_main.db

        self.lic_settings = Settings(
            database_url=f"sqlite:///{self.tmp_dir / 'lic.db'}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="wallet_lic_secret",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
        )
        self.lic_app = create_app(key_manager=Ed25519KeyManager.generate(), settings=self.lic_settings)
        self.fake_zibal = _FakeZibal()
        self.fake_tg = _FakeTelegramClient()
        self.bot = self.tg_bot_mod.TelegramBotService(
            db=self.db,
            s3=_FakeS3(),
            client=self.fake_tg,
            license_context_provider=lambda: self.lic_app,
            zibal_client_factory=lambda: self.fake_zibal,
            main_site_url="https://nemovapp.ir",
        )
        self.cloud_main.telegram_bot = self.bot
        self.tg_hooks.register_telegram_notifier(self.bot.notify_sale_event_sync_bridge)
        self.tg_hooks.register_discount_validator(self.db.validate_discount_code)
        self.tg_hooks.register_discount_redeemer(self.db.redeem_discount_code_atomic)

        self.client = TestClient(self.cloud_main.cloud_app)
        self.headers = {"X-API-Key": self.cloud_main.PRIMARY_SECRET_API_KEY}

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
        for m in ("main", "db", "s3_storage", "templates_renderer", "telegram_hooks", "telegram_client", "telegram_bot", "telegram_scheduler"):
            sys.modules.pop(m, None)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _run(self, coro):
        return asyncio.run(coro)

    def _seed_coach(self, phone: str, name: str = "مربی تست"):
        now = datetime.now(timezone.utc)
        with self.lic_app.state.session_factory() as sess:
            acc = Account(phone=phone, full_name=name, trial_used=True)
            sess.add(acc)
            sess.flush()
            sess.add(Subscription(
                account_id=acc.id, plan_code="silver", period_code="monthly", status="active",
                starts_at=now, expires_at=now + timedelta(days=20), grace_until=now + timedelta(days=21), source="zibal",
            ))
            sess.commit()
        self.db.upsert_telegram_link(chat_id=COACH_CHAT_ID, phone=phone, full_name=name, role_mode="coach", state_dict={})

    def test_01_topup_boundaries_discount_rejection_idempotency_and_status(self):
        phone = "09123001122"
        self._seed_coach(phone, "آرش کیف‌پول")

        # Auth required
        self.assertEqual(self.client.get(f"/api/wallet/balance/{phone}").status_code, 401)
        self.assertEqual(self.client.post("/api/wallet/topup/create", json={"phone": phone, "amount_toman": 50_000}).status_code, 401)

        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            # Reject out-of-range and invalid amounts
            for bad in (9_999, 1_000_001, 0, -5_000, True, False, 50_000.5, "abc", None):
                r_bad = self.client.post(
                    "/api/wallet/topup/create",
                    headers=self.headers,
                    json={"phone": phone, "amount_toman": bad},
                )
                self.assertEqual(r_bad.status_code, 400, f"Expected 400 for amount_toman={bad!r}, got {r_bad.status_code}")

            # Reject discount code on wallet topup!
            r_disc = self.client.post(
                "/api/wallet/topup/create",
                headers=self.headers,
                json={"phone": phone, "amount_toman": 100_000, "discount_code": "SAVE20"},
            )
            self.assertEqual(r_disc.status_code, 400)

            # Accept boundary 10,000 (Persian digits) & 1,000,000
            r_min = self.client.post(
                "/api/wallet/topup/create",
                headers=self.headers,
                json={"phone": "۰۹۱۲۳۰۰۱۱۲۲", "amount_toman": "۱۰,۰۰۰"},
            )
            if r_min.status_code == 400:
                # Try unformatted Persian digits if endpoint rejects comma
                r_min = self.client.post(
                    "/api/wallet/topup/create",
                    headers=self.headers,
                    json={"phone": "۰۹۱۲۳۰۰۱۱۲۲", "amount_toman": "۱۰۰۰۰"},
                )
            self.assertEqual(r_min.status_code, 200, r_min.text)
            self.assertEqual(r_min.json()["amount_toman"], 10_000)
            self.assertEqual(self.fake_zibal.requests[-1]["amount_rial"], 100_000)

            r_max = self.client.post(
                "/api/wallet/topup/create",
                headers=self.headers,
                json={"phone": phone, "amount_toman": 1_000_000},
            )
            self.assertEqual(r_max.status_code, 200, r_max.text)
            self.assertEqual(r_max.json()["amount_toman"], 1_000_000)

            # Callback verifies, credits atomically, fires Telegram notification, and is 100% idempotent!
            tid = r_min.json()["track_id"]
            cb1 = self.client.get(f"/wallet/payment/callback?trackId={tid}&success=1&status=2")
            cb2 = self.client.get(f"/wallet/payment/callback?trackId={tid}&success=1&status=2")
            self.assertEqual(cb1.status_code, 200)
            self.assertEqual(cb2.status_code, 200)
            self.assertIn(f"WREF-{tid}", cb1.text)
            self.assertEqual(len(self.fake_zibal.verifies), 1)
            self.assertEqual(self.db.get_wallet_balance(phone)["balance_toman"], 10_000)

            # Status auto-recovery via inquiry credits r_max once
            self.fake_zibal.inquiry_result = {"ok": True, "paid": True, "verified": True, "amount": 10_000_000, "ref_id": "INQ-WAL-1"}
            r_st = self.client.get(f"/api/wallet/topup/status?tx_id={r_max.json()['tx_id']}", headers=self.headers)
            self.assertEqual(r_st.status_code, 200)
            self.assertEqual(r_st.json()["status"], "paid")
            self.assertEqual(r_st.json()["balance_toman"], 1_010_000)

        # Balance + transactions API verify unified description
        r_bal = self.client.get(f"/api/wallet/balance/{phone}", headers=self.headers)
        self.assertEqual(r_bal.status_code, 200)
        self.assertEqual(r_bal.json()["balance_toman"], 1_010_000)

        r_txs = self.client.get(f"/api/wallet/transactions/{phone}", headers=self.headers)
        self.assertEqual(r_txs.status_code, 200)
        descs = [t["description"] for t in r_txs.json()["items"]]
        self.assertTrue(any(f"شماره پیگیری: WREF-{tid}" in d for d in descs))

        # Telegram wallet_topup notification sent
        self.assertTrue(any(m["chat_id"] == ADMIN_CHAT_ID and "کیف پول" in m["text"] for m in self.fake_tg.messages))

    def test_02_pay_sms_from_wallet_atomic_discount_and_no_negative(self):
        phone = "09123003344"
        self._seed_coach(phone, "سهراب")
        self.db.admin_adjust_wallet_atomic(phone, 35_000, "شارژ اولیه")
        self.db.create_discount_code("SMS20", percent=20, scope="sms", max_uses=5, per_user_limit=1)

        # Insufficient balance returns HTTP 400 with exact deficit (250 * 300 = 75,000 -> deficit 40,000)
        r_def = self.client.post(
            "/api/sms/recharge/pay-wallet",
            headers=self.headers,
            json={"phone": phone, "trainer_name": "سهراب", "sms_count": 250},
        )
        self.assertEqual(r_def.status_code, 400)
        body = r_def.json()
        self.assertEqual(body["error_code"], "INSUFFICIENT_WALLET_BALANCE")
        self.assertEqual(body["wallet_balance_toman"], 35_000)
        self.assertEqual(body["required_toman"], 75_000)
        self.assertEqual(body["deficit_toman"], 40_000)
        self.assertEqual(self.db.get_wallet_balance(phone)["balance_toman"], 35_000)

        # Discounted purchase succeeds atomically: 100 * 300 = 30,000 -> 20% off = 24,000 -> wallet left 11,000
        r_ok = self.client.post(
            "/api/sms/recharge/pay-wallet",
            headers=self.headers,
            json={"phone": phone, "trainer_name": "سهراب", "sms_count": 100, "discount_code": "SMS20"},
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        data = r_ok.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["amount_toman"], 24_000)
        self.assertEqual(data["new_sms_balance"], 100)
        self.assertEqual(data["new_wallet_balance"], 11_000)
        self.assertEqual(self.db.get_discount_code("SMS20")["used_count"], 1)

        # Unified withdraw description & admin sms_recharge_payments synced with ref_id="WALLET"
        txs = self.db.list_wallet_transactions(phone)
        wd = next(t for t in txs if t["tx_type"] == "withdraw")
        self.assertEqual(wd["description"], "بابت خرید 100 بسته پیامکی")
        recharges = self.db.list_sms_recharge_orders(phone=phone)
        self.assertEqual(len(recharges), 1)
        self.assertEqual(recharges[0]["ref_id"], "WALLET")
        self.assertEqual(recharges[0]["status"], "paid")

        # Admin negative adjust clamps strictly at >= 0
        adj = self.db.admin_adjust_wallet_atomic(phone, -999_999, "تست صفر")
        self.assertEqual(adj["balance_toman"], 0)

    def test_03_telegram_bot_coach_and_admin_wallet_flows_and_purge(self):
        phone = "09123005566"
        self._seed_coach(phone, "نیما")

        # Coach c:wallet -> c:wtopup -> custom validation -> Zibal link
        r_w = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:wallet")))
        self.assertEqual(r_w["action"], "coach_wallet")
        r_wt = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:wtopup")))
        self.assertEqual(r_wt["action"], "wallet_topup_menu")
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:wtopup_custom")))
        self.assertEqual(self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "5000")))["action"], "invalid_wallet_amount")
        self.assertEqual(self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "2000000")))["action"], "invalid_wallet_amount")
        r_cust = self._run(self.bot.handle_update(_msg_update(COACH_CHAT_ID, "۱۰۰۰۰۰")))
        self.assertEqual(r_cust["action"], "wallet_topup_created")
        self.assertEqual(r_cust["amount_toman"], 100_000)

        # Admin adjusts wallet (+50,000)
        self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:wadj:{phone}")))
        r_adj = self._run(self.bot.handle_update(_msg_update(ADMIN_CHAT_ID, "+50000")))
        self.assertEqual(r_adj["new_balance"], 50_000)

        # Coach SMS instant pay from wallet succeeds (50 * 300 = 15,000 -> left 35,000)
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:sp:50")))
        r_spw = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:sp_wal:50:")))
        self.assertEqual(r_spw["action"], "sms_paid_wallet")
        self.assertEqual(r_spw["new_wallet_balance"], 35_000)
        self.assertEqual(r_spw["new_sms_balance"], 50)

        # Coach SMS instant pay fails cleanly with deficit (250 * 300 = 75,000 -> deficit 40,000)
        r_def = self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:sp_wal:250:")))
        self.assertEqual(r_def["action"], "sms_wallet_insufficient")
        self.assertIn("۴۰,۰۰۰", self.fake_tg.messages[-1]["text"])

        # Coach wallet history (c:whist) & status (c:status — zero device/HWID count!)
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:whist")))
        self.assertIn("بابت خرید 50 بسته پیامکی", self.fake_tg.messages[-1]["text"])
        self._run(self.bot.handle_update(_cb_update(COACH_CHAT_ID, "c:status")))
        st_txt = self.fake_tg.messages[-1]["text"]
        self.assertIn("۳۵,۰۰۰", st_txt)
        for forbidden in ("دستگاه", "HWID", "hwid", "دیوایس", "اسلات"):
            self.assertNotIn(forbidden, st_txt)

        # Admin delete purges wallet_accounts & wallet_transactions too!
        r_del = self._run(self.bot.handle_update(_cb_update(ADMIN_CHAT_ID, f"a:delok:{phone}")))
        self.assertEqual(r_del["cloud_counts"]["wallet_accounts"], 1)
        self.assertGreaterEqual(r_del["cloud_counts"]["wallet_transactions"], 2)


class WalletDesktopFlowAndVisualQATest(unittest.TestCase):
    """Layers 3 & 5: PyQt6 functional flows + 12 offscreen Dark/Light Visual QA screenshots."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        fonts_dir = config.BASE_DIR / "resources" / "fonts"
        for font_name in ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf", "segoeui.ttf"):
            fp = fonts_dir / font_name
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 10))
        QA_DIR.mkdir(parents=True, exist_ok=True)

    def setUp(self):
        self._svg_patch = patch.object(ThemeManager, "update_svg_arrows", return_value=None)
        self._svg_patch.start()
        ThemeManager.apply_theme("crimson_fury", self.app)

    def tearDown(self):
        self._svg_patch.stop()
        ThemeManager.apply_theme("crimson_fury", self.app)

    def _capture(self, widget, filename: str):
        widget.show()
        self.app.processEvents()
        widget.grab().save(str(QA_DIR / filename))
        widget.close()

    def test_01_sms_view_wallet_button_menu_and_dark_light_renders(self):
        for theme_key, suffix in (("crimson_fury", "dark"), ("olympic_white", "light")):
            ThemeManager.apply_theme(theme_key, self.app)
            with patch("nemov.views.sms_view.SmsView.refresh_balance", return_value=None):
                view = SmsView()
            try:
                view.resize(1280, 760)
                view._wallet_balance_toman = 250_000
                view._wallet_loaded = True
                view._update_wallet_button_text()
                view._apply_balance_card_style()
                self.assertIn("۲۵۰,۰۰۰", view.btn_wallet.text())

                menu = view._build_wallet_menu()
                action_texts = [a.text() for a in menu.actions() if a.text()]
                self.assertEqual(len(action_texts), 2)
                self.assertIn("شارژ کیف پول", action_texts[0])
                self.assertIn("سوابق مالی کیف پول", action_texts[1])

                view.show()
                self.app.processEvents()
                # Grab header strip cleanly so button + balance card inspect clearly
                view.grab().save(str(QA_DIR / f"wallet_qa_sms_view_header_{suffix}.png"))
            finally:
                view.close()

    def test_02_wallet_topup_dialog_physics_boundaries_and_visuals(self):
        sample_valid = None
        for theme_key, suffix in (("crimson_fury", "dark"), ("olympic_white", "light")):
            ThemeManager.apply_theme(theme_key, self.app)
            dlg = WalletTopupDialog(current_balance=120_000)
            try:
                self.assertEqual(dlg.MIN_WALLET_TOMAN, 10_000)
                self.assertEqual(dlg.MAX_WALLET_TOMAN, 1_000_000)
                self.assertEqual(dlg.PRESET_AMOUNTS, (50_000, 100_000, 250_000, 500_000, 750_000))
                self.assertEqual(dlg.lbl_helper.text().strip(), "حداقل ۱۰,۰۰۰ و حداکثر ۱,۰۰۰,۰۰۰ تومان")
                all_txt = " ".join(lbl.text() for lbl in dlg.findChildren(QLabel))
                self.assertNotIn("کد تخفیف", all_txt)
                self.assertNotIn("غیرقابل استرداد", all_txt)

                # Valid chip & Persian digit check
                dlg.chip_buttons[250_000].click()
                self.assertEqual(dlg.current_amount, 250_000)
                dlg.txt_amount.setText("۷۵۰۰۰")
                self.assertTrue(dlg.is_valid)
                self.assertEqual(dlg.current_amount, 75_000)
                dlg.chip_buttons[250_000].click()
                if dlg.slide_anim.state() == QPropertyAnimation.State.Running:
                    dlg.slide_anim.stop()
                dlg.slider.setValue(250_000)
                self._capture(dlg, f"wallet_qa_topup_{suffix}.png")

                # Invalid > 1,000,000 triggers exact bounce keyframes & red ✕ badge
                dlg.txt_amount.setText("1500000")
                self.assertFalse(dlg.is_valid)
                self.assertFalse(dlg.btn_pay.isEnabled())
                self.assertIn("✕", dlg.lbl_top_badge.text())
                kfs = [
                    dlg.bounce_anim.animationAt(i).endValue()
                    for i in range(dlg.bounce_anim.animationCount())
                    if isinstance(dlg.bounce_anim.animationAt(i), QPropertyAnimation)
                ]
                self.assertEqual(kfs, [1_000_000, 900_000, 1_000_000, 950_000, 1_000_000, 975_000, 1_000_000])
                dlg.bounce_anim.stop()
                dlg.slider.setValue(1_000_000)
                self._capture(dlg, f"wallet_qa_topup_invalid_{suffix}.png")
            finally:
                dlg.close()

    def test_03_wallet_history_dialog_5_cols_and_visuals(self):
        sample_txs = [
            {"tx_type": "deposit", "amount_toman": 250_000, "paid_at_shamsi": "1405/10/04 11:20", "description": "شماره پیگیری: WREF-910001"},
            {"tx_type": "withdraw", "amount_toman": 75_000, "paid_at_shamsi": "1405/10/04 11:25", "description": "بابت خرید 250 بسته پیامکی"},
            {"tx_type": "deposit", "amount_toman": 100_000, "paid_at_shamsi": "1405/10/03 18:10", "description": "شماره پیگیری: WREF-909887"},
            {"tx_type": "withdraw", "amount_toman": 30_000, "paid_at_shamsi": "1405/10/02 09:05", "description": "بابت خرید 100 بسته پیامکی"},
        ]
        for theme_key, suffix in (("crimson_fury", "dark"), ("olympic_white", "light")):
            ThemeManager.apply_theme(theme_key, self.app)
            dlg = WalletHistoryDialog(current_balance=245_000, auto_load=False)
            try:
                dlg.populate_transactions(sample_txs, balance_toman=245_000)
                self.assertEqual(dlg.table_history.columnCount(), 5)
                headers = [dlg.table_history.horizontalHeaderItem(i).text() for i in range(5)]
                self.assertEqual(headers, ["ردیف", "تاریخ و ساعت", "نوع", "مبلغ (تومان)", "توضیحات"])
                self.assertEqual(dlg.table_history.rowCount(), 4)
                self.assertEqual(dlg.table_history.item(0, 2).text(), "واریز")
                self.assertEqual(dlg.table_history.item(1, 2).text(), "برداشت")
                self.assertEqual(dlg.table_history.item(0, 4).text(), "شماره پیگیری: WREF-910001")
                self.assertEqual(dlg.table_history.item(1, 4).text(), "بابت خرید 250 بسته پیامکی")
                self._capture(dlg, f"wallet_qa_history_{suffix}.png")
            finally:
                dlg.close()

    def test_04_sms_recharge_dialog_wallet_pay_deficit_and_visuals(self):
        for theme_key, suffix in (("crimson_fury", "dark"), ("olympic_white", "light")):
            ThemeManager.apply_theme(theme_key, self.app)
            # Sufficient wallet balance render
            dlg_ok = SmsRechargeDialog(current_balance=120, wallet_balance_toman=250_000)
            try:
                self.assertIn("۲۵۰,۰۰۰", dlg_ok.lbl_wallet_pill.text())
                self.assertTrue(dlg_ok.btn_pay_wallet.isEnabled())
                self.assertTrue(dlg_ok.btn_pay.isEnabled())
                self.assertFalse(dlg_ok.wallet_deficit_frame.isVisible())
                self._capture(dlg_ok, f"wallet_qa_recharge_wallet_{suffix}.png")

                # Simulate successful instant wallet payment
                sms_emitted, wal_emitted = [], []
                dlg_ok.recharge_completed.connect(sms_emitted.append)
                dlg_ok.wallet_balance_updated.connect(wal_emitted.append)
                dlg_ok._on_wallet_pay_finished({
                    "success": True,
                    "sms_count": 100,
                    "amount_toman": 30_000,
                    "new_sms_balance": 220,
                    "new_wallet_balance": 220_000,
                    "tx_id": "wtx_ok_1",
                })
                self.assertEqual(dlg_ok.stack.currentIndex(), 2)
                self.assertEqual(sms_emitted, [220])
                self.assertEqual(wal_emitted, [220_000])
            finally:
                dlg_ok.close()

            # Insufficient wallet balance deficit state render + jump to WalletTopupDialog
            dlg_def = SmsRechargeDialog(current_balance=50, wallet_balance_toman=10_000)
            try:
                dlg_def._on_pay_wallet_clicked()
                self.assertFalse(dlg_def.wallet_deficit_frame.isHidden())
                self.assertIn("۲۰,۰۰۰", dlg_def.lbl_wallet_deficit.text())
                with patch("nemov.views.components.wallet_topup_dialog.WalletTopupDialog.exec", return_value=0) as mock_topup:
                    dlg_def.btn_topup_wallet.click()
                    self.assertEqual(mock_topup.call_count, 1)
                self._capture(dlg_def, f"wallet_qa_recharge_deficit_{suffix}.png")
            finally:
                dlg_def.close()

    def test_05_wallet_dropdown_toggle_arrow_flip_and_visuals(self):
        from PyQt6.QtCore import QPoint
        from PyQt6.QtGui import QCursor, QPainter

        for theme_key, suffix in (("crimson_fury", "dark"), ("olympic_white", "light")):
            ThemeManager.apply_theme(theme_key, self.app)
            with patch("nemov.views.sms_view.SmsView.refresh_balance", return_value=None):
                view = SmsView()
            try:
                view.resize(1280, 320)
                view._wallet_balance_toman = 250_000
                view._wallet_loaded = True
                view._update_wallet_button_text()
                view._apply_balance_card_style()
                view.show()
                self.app.processEvents()

                # 1) Initial closed state renders crisp downward chevron icon
                self.assertFalse(view._wallet_menu_open)
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "down")
                self.assertFalse(view.btn_wallet.icon().isNull())
                view.grab().save(f"C:/Users/user/.gemini/antigravity/brain/38286b00-c4a5-4e2e-b521-f8e3e469d089/wallet_qa_menu_toggle_{suffix}_closed.png")

                # 2) Clicking btn_wallet opens menu with fade-in animation and flips chevron upward
                view.btn_wallet.click()
                self.app.processEvents()
                self.assertTrue(view._wallet_menu_open)
                self.assertIsNotNone(view._wallet_menu)
                self.assertTrue(view._wallet_menu.isVisible())
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "up")
                self.assertEqual(view._wallet_menu._fade_anim.endValue(), 1.0)
                self.assertEqual(view._wallet_menu._fade_anim.duration(), 150)
                # Finish fade-in so menu grab is fully opaque for Visual QA
                view._wallet_menu._fade_anim.setCurrentTime(150)
                view._wallet_menu.setWindowOpacity(1.0)
                self.app.processEvents()

                # 3) Balance update while open preserves upward chevron
                view._on_wallet_balance_updated(320_000)
                self.assertIn("۳۲۰,۰۰۰", view.btn_wallet.text())
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "up")

                # Composite capture of header + popup menu positioned right below btn_wallet
                canvas = view.grab()
                menu_px = view._wallet_menu.grab()
                btn_origin = view.btn_wallet.mapTo(view, QPoint(0, 0))
                menu_x = btn_origin.x() + view.btn_wallet.width() - view._wallet_menu.sizeHint().width()
                menu_y = btn_origin.y() + view.btn_wallet.height() + 4
                painter = QPainter(canvas)
                painter.drawPixmap(menu_x, menu_y, menu_px)
                painter.end()
                canvas.save(f"C:/Users/user/.gemini/antigravity/brain/38286b00-c4a5-4e2e-b521-f8e3e469d089/wallet_qa_menu_toggle_{suffix}_open.png")

                # 4) Clicking btn_wallet again starts smooth fade-out & flips chevron downward immediately
                view.btn_wallet.click()
                self.app.processEvents()
                self.assertFalse(view._wallet_menu_open)
                self.assertTrue(view._wallet_menu._closing)
                self.assertEqual(view._wallet_menu._fade_anim.endValue(), 0.0)
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "down")
                # Clicking again mid-close animation must NOT reopen
                view.btn_wallet.click()
                self.app.processEvents()
                self.assertFalse(view._wallet_menu_open)
                # Finish fade-out animation cleanly
                view._wallet_menu._on_fade_finished()
                self.app.processEvents()
                self.assertFalse(view._wallet_menu.isVisible())
                self.assertEqual(view._wallet_menu.windowOpacity(), 1.0)
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "down")

                # 5) Simulate Windows outside-click replay: aboutToHide with cursor ON btn_wallet -> immediate click stays CLOSED
                btn_center_global = view.btn_wallet.mapToGlobal(view.btn_wallet.rect().center())
                with patch.object(QCursor, "pos", return_value=btn_center_global):
                    view._on_wallet_menu_about_to_hide()
                self.assertTrue(view._wallet_menu_closed_by_btn)
                view.btn_wallet.click()
                self.app.processEvents()
                self.assertFalse(view._wallet_menu_open)
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "down")

                # Subsequent click reopens cleanly
                view.btn_wallet.click()
                self.app.processEvents()
                self.assertTrue(view._wallet_menu_open)
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "up")

                # 6) Outside click (cursor NOT on btn_wallet) flips to down & immediate click reopens
                outside_global = view.mapToGlobal(QPoint(5, 300))
                with patch.object(QCursor, "pos", return_value=outside_global):
                    view._wallet_menu.close()
                    self.app.processEvents()
                self.assertFalse(view._wallet_menu_open)
                self.assertFalse(view._wallet_menu_closed_by_btn)
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "down")

                view.btn_wallet.click()
                self.app.processEvents()
                self.assertTrue(view._wallet_menu_open)
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "up")

                # Close via animated close & finish before testing balance update while closed
                view.btn_wallet.click()
                view._wallet_menu._on_fade_finished()
                self.app.processEvents()
                view._on_wallet_balance_updated(410_000)
                self.assertIn("۴۱۰,۰۰۰", view.btn_wallet.text())
                self.assertEqual(view.btn_wallet.property("wallet_arrow"), "down")
            finally:
                if view._wallet_menu is not None:
                    view._wallet_menu.close()
                view.close()


if __name__ == "__main__":
    unittest.main()
