"""Comprehensive Phase 2 unit, integration, API, and accounting-sync tests for
Cloud Auto-SMS & Telegram Coach Sync (member search/management, urgent broadcasts,
and pending tuition event accounting sync).

Strictly isolated from production databases (`data/nemov.db`, `data/drafts/`, and
`nemov_cloud_server/runflare_app/local_fallback.db`).
"""

from __future__ import annotations

import asyncio
import atexit
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLOUD_APP_DIR = PROJECT_ROOT / "nemov_cloud_server" / "runflare_app"
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(CLOUD_APP_DIR) not in sys.path:
    sys.path.insert(0, str(CLOUD_APP_DIR))

# Guarantee full isolation even if run directly via `python -m unittest`
_OWN_TMP_DIR = tempfile.TemporaryDirectory(prefix="nemov_p2_qa_")
_OWN_SERVER_DB = Path(_OWN_TMP_DIR.name) / "test_cloud_server_p2.db"
os.environ["NEMOV_LOCAL_SQLITE"] = str(_OWN_SERVER_DB)
os.environ.pop("DATABASE_URL", None)
if "NEMOV_TEST_DB_PATH" not in os.environ:
    os.environ["NEMOV_TEST_DB_PATH"] = str(Path(_OWN_TMP_DIR.name) / "test_nemov_desktop_p2.db")
os.environ.setdefault("NEMOV_TEST_ISOLATE_DRAFTS", "1")
os.environ["NEMOV_ENABLE_CLOUD_SYNC_IN_TESTS"] = "0"


def _cleanup_tmp():
    try:
        db_conn.engine.dispose()
    except Exception:
        pass
    try:
        _OWN_TMP_DIR.cleanup()
    except Exception:
        pass


atexit.register(_cleanup_tmp)

from fastapi.testclient import TestClient

import db as cloud_db_mod
import jalali_helpers as jh
import telegram_bot as tg_mod

import nemov.database.connection as db_conn
from nemov.models.database_models import HealthRecord, Member, SystemSetting, TuitionPayment, User
from nemov.services import member_cloud_sync_service as sync_svc
from nemov.services.sms_service import SmsService
from nemov.utils.jalali_date import get_today_shamsi
from nemov.utils.security import hash_password


class _MockTelegramClient:
    """In-memory Telegram client recording all sent messages and markup."""

    def __init__(self, configured: bool = True):
        self._configured = configured
        self.sent_messages: list[dict] = []
        self.answered_callbacks: list[str] = []

    def is_configured(self) -> bool:
        return self._configured

    async def answer_callback_query(self, callback_query_id: str, **_kwargs):
        self.answered_callbacks.append(callback_query_id)
        return {"ok": True}

    async def send_message(self, chat_id: int, text: str, reply_markup=None, **_kwargs):
        self.sent_messages.append({"chat_id": int(chat_id), "text": str(text), "reply_markup": reply_markup})
        return {"ok": True, "result": {"message_id": len(self.sent_messages)}}


def _all_buttons(markup: dict | None) -> list[dict]:
    if not markup:
        return []
    out: list[dict] = []
    for row in markup.get("inline_keyboard") or []:
        for btn in row:
            out.append(btn)
    return out


def _assert_cb_bytes(tc: unittest.TestCase, markup: dict | None) -> None:
    for btn in _all_buttons(markup):
        cb = str(btn.get("callback_data") or "")
        tc.assertLessEqual(
            len(cb.encode("utf-8")),
            64,
            f"callback_data exceeded 64 bytes: {cb!r} ({len(cb.encode('utf-8'))} bytes)",
        )


class _FakeHttpResponse:
    def __init__(self, payload: dict, status: int = 200):
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def _make_server_db(name: str) -> cloud_db_mod.DatabaseManager:
    tmp_path = Path(_OWN_TMP_DIR.name) / name
    if tmp_path.exists():
        tmp_path.unlink()
    old_env = os.environ.get("NEMOV_LOCAL_SQLITE")
    os.environ["NEMOV_LOCAL_SQLITE"] = str(tmp_path)
    try:
        mgr = cloud_db_mod.DatabaseManager()
        mgr.use_pg = False
        mgr.sqlite_path = tmp_path
        mgr.init_and_seed()
        return mgr
    finally:
        if old_env is not None:
            os.environ["NEMOV_LOCAL_SQLITE"] = old_env


def _seed_sms_balance(dbm: cloud_db_mod.DatabaseManager, phone: str, remaining: int, trainer_name: str = "مربی تست"):
    dbm.upsert_sms_account({
        "phone": phone,
        "trainer_name": trainer_name,
        "gym_name": "باشگاه المپیک",
        "remaining": remaining,
        "total_credited": remaining,
        "total_used": 0,
        "status": "active",
        "last_recharge_shamsi": "1405/01/01",
    })


class TestCloudDatabasePhase2(unittest.TestCase):
    """Tests for `runflare_app/db.py` Phase 2 search, quick-edit, and pending_tuition_events."""

    def setUp(self):
        self.db = _make_server_db(f"p2_db_{self._testMethodName}.db")
        self.tp = "09124440000"
        self.other_tp = "09125550000"
        today_g = jh.tehran_now().date()
        self.today_s = jh.gregorian_to_shamsi(today_g)
        self.plus15_s = jh.gregorian_to_shamsi(today_g + timedelta(days=15))
        self.minus5_s = jh.gregorian_to_shamsi(today_g - timedelta(days=5))

    def test_search_get_by_uid_and_normalization(self):
        m1 = self.db.create_coach_member_from_telegram(
            self.tp,
            {
                "first_name": "محمد\u200cرضا",
                "last_name": "کاظمی",
                "phone": "09121112233",
                "membership_start_shamsi": self.today_s,
                "membership_expire_shamsi": self.plus15_s,
            },
        )
        m2 = self.db.create_coach_member_from_telegram(
            self.tp,
            {
                "first_name": "Alex",
                "last_name": "Smith",
                "phone": "09357778899",
                "membership_start_shamsi": self.today_s,
                "membership_expire_shamsi": self.plus15_s,
            },
        )
        m_other = self.db.create_coach_member_from_telegram(
            self.other_tp,
            {
                "first_name": "محمدرضا",
                "last_name": "کاظمی",
                "phone": "09121112233",
            },
        )
        # Soft-deleted member must not show up in search or get_by_uid(include_deleted=False)
        m_del = self.db.create_coach_member_from_telegram(
            self.tp,
            {
                "first_name": "سارا",
                "last_name": "حذف‌شده",
                "phone": "09129990001",
            },
        )
        self.db.sync_coach_members(
            self.tp,
            [{
                "sync_uid": m_del["sync_uid"],
                "deleted_at_utc": "2099-01-01T00:00:00Z",
                "updated_at_utc": "2099-01-01T00:00:00Z",
            }],
        )

        # Arabic Yeh/Kaf + no ZWNJ matches Persian member
        res_ar = self.db.search_coach_members(self.tp, "كاظمي")
        self.assertEqual([r["sync_uid"] for r in res_ar], [m1["sync_uid"]])
        res_zwnj = self.db.search_coach_members(self.tp, "محمدرضا")
        self.assertEqual([r["sync_uid"] for r in res_zwnj], [m1["sync_uid"]])
        # English case-insensitive
        res_en = self.db.search_coach_members(self.tp, "alex smith")
        self.assertEqual([r["sync_uid"] for r in res_en], [m2["sync_uid"]])
        # Persian digits phone substring & +98 format
        res_ph_fa = self.db.search_coach_members(self.tp, "۱۱۱۲۲۳۳")
        self.assertEqual([r["sync_uid"] for r in res_ph_fa], [m1["sync_uid"]])
        res_ph_98 = self.db.search_coach_members(self.tp, "00989357778899")
        self.assertEqual([r["sync_uid"] for r in res_ph_98], [m2["sync_uid"]])
        # Empty query & deleted exclusion
        self.assertEqual(self.db.search_coach_members(self.tp, "   "), [])
        self.assertEqual(self.db.search_coach_members(self.tp, "سارا"), [])

        # get_coach_member_by_uid trainer scoping & deleted handling
        self.assertIsNotNone(self.db.get_coach_member_by_uid(self.tp, m1["sync_uid"]))
        self.assertIsNone(self.db.get_coach_member_by_uid(self.tp, m_other["sync_uid"]))
        self.assertIsNone(self.db.get_coach_member_by_uid(self.tp, m_del["sync_uid"]))
        self.assertIsNotNone(self.db.get_coach_member_by_uid(self.tp, m_del["sync_uid"], include_deleted=True))

        # Limit boundary
        for i in range(18):
            self.db.create_coach_member_from_telegram(
                self.tp,
                {"first_name": "تست", "last_name": f"کاربر{i}", "phone": f"0912000{i:04d}"},
            )
        self.assertEqual(len(self.db.search_coach_members(self.tp, "تست", limit=15)), 15)

    def test_update_coach_member_unarchive_and_validation(self):
        # Seed archived member with blank start date and future expire date
        self.db.sync_coach_members(
            self.tp,
            [
                {
                    "sync_uid": "arch_future",
                    "first_name": "نیما",
                    "last_name": "آینده",
                    "phone": "09121000001",
                    "membership_start_shamsi": "",
                    "membership_expire_shamsi": self.plus15_s,
                    "status": "archived",
                    "updated_at_utc": "2026-12-30T10:00:00Z",
                },
                {
                    "sync_uid": "arch_past",
                    "first_name": "رضا",
                    "last_name": "گذشته",
                    "phone": "09121000002",
                    "membership_start_shamsi": "",
                    "membership_expire_shamsi": self.minus5_s,
                    "status": "archived",
                    "updated_at_utc": "2026-12-30T10:00:00Z",
                },
            ],
        )

        # Updating expire without touching status keeps archived
        still_arch = self.db.update_coach_member_from_telegram(
            self.tp, "arch_future", {"membership_expire_shamsi": self.plus15_s}
        )
        self.assertEqual(still_arch["status"], "archived")
        self.assertGreater(still_arch["updated_at_utc"], "2026-12-30T10:00:00Z")

        # Unarchiving future member fills blank start date and computes active
        un_future = self.db.update_coach_member_from_telegram(
            self.tp, "arch_future", {"status": "active"}
        )
        self.assertEqual(un_future["status"], "active")
        self.assertEqual(un_future["membership_start_shamsi"], self.today_s)
        self.assertGreater(un_future["updated_at_utc"], still_arch["updated_at_utc"])

        # Unarchiving expired member fills blank start date and computes expired
        un_past = self.db.update_coach_member_from_telegram(
            self.tp, "arch_past", {"status": "active"}
        )
        self.assertEqual(un_past["status"], "expired")
        self.assertEqual(un_past["membership_start_shamsi"], self.today_s)

        # Invalid field rejections
        with self.assertRaises(ValueError):
            self.db.update_coach_member_from_telegram(self.tp, "arch_future", {"phone": "12345"})
        with self.assertRaises(ValueError):
            self.db.update_coach_member_from_telegram(self.tp, "arch_future", {"birth_date_shamsi": "1404/12/30"})
        with self.assertRaises(ValueError):
            self.db.update_coach_member_from_telegram(self.tp, "arch_future", {"membership_expire_shamsi": "bad"})
        with self.assertRaises(ValueError):
            self.db.update_coach_member_from_telegram(self.tp, "arch_future", {"tuition_fee": -100})
        with self.assertRaises(ValueError):
            self.db.update_coach_member_from_telegram(self.tp, "arch_future", {"status": "unknown"})

        # "-" clears phone cleanly
        dash_upd = self.db.update_coach_member_from_telegram(self.tp, "arch_future", {"phone": "-"})
        self.assertEqual(dash_upd["phone"], "-")
        # Unknown UID returns None
        self.assertIsNone(self.db.update_coach_member_from_telegram(self.tp, "missing_uid", {"phone": "-"}))

    def test_pending_tuition_events_crud_and_idempotent_ack(self):
        ev1 = self.db.create_pending_tuition_event(
            self.tp,
            "uid_1",
            member_name="علی رضایی",
            amount=1200000,
            payment_date_shamsi=self.today_s,
            new_expire_shamsi=self.plus15_s,
            notes="تمدید ۱ ماهه شهریه از ربات تلگرام",
        )
        ev2 = self.db.create_pending_tuition_event(
            self.tp,
            "uid_2",
            member_name="سارا حسینی",
            amount=950000,
            payment_date_shamsi=self.today_s,
            new_expire_shamsi=self.plus15_s,
            notes="تمدید ۱ ماهه شهریه از ربات تلگرام",
        )
        ev_other = self.db.create_pending_tuition_event(
            self.other_tp,
            "uid_x",
            member_name="مربی دیگر",
            amount=500000,
            payment_date_shamsi=self.today_s,
            new_expire_shamsi=self.plus15_s,
        )

        # Validation rejects <=0 amount or invalid Shamsi date
        with self.assertRaises(ValueError):
            self.db.create_pending_tuition_event(
                self.tp, "uid_1", member_name="A", amount=0,
                payment_date_shamsi=self.today_s, new_expire_shamsi=self.plus15_s,
            )
        with self.assertRaises(ValueError):
            self.db.create_pending_tuition_event(
                self.tp, "uid_1", member_name="A", amount=1000,
                payment_date_shamsi="1404/12/30", new_expire_shamsi=self.plus15_s,
            )

        listed = self.db.list_pending_tuition_events(self.tp)
        self.assertEqual({e["event_id"] for e in listed}, {ev1["event_id"], ev2["event_id"]})

        # Cross-trainer ack must NOT affect other trainer's event
        self.assertEqual(self.db.ack_tuition_events(self.tp, [ev_other["event_id"]]), 0)
        self.assertEqual(len(self.db.list_pending_tuition_events(self.other_tp)), 1)

        # First ack marks ev1; second ack is idempotent (0 rows)
        self.assertEqual(self.db.ack_tuition_events(self.tp, [ev1["event_id"], ev1["event_id"]]), 1)
        self.assertEqual(self.db.ack_tuition_events(self.tp, [ev1["event_id"]]), 0)
        rem = self.db.list_pending_tuition_events(self.tp)
        self.assertEqual([e["event_id"] for e in rem], [ev2["event_id"]])


class TestFastApiSyncPendingTuitionEvents(unittest.TestCase):
    """Tests FastAPI `POST /api/sync/members` pending_tuition_events delivery & ack."""

    def test_sync_members_endpoint_returns_and_acks_events(self):
        import main as cloud_main

        tmp_db = _make_server_db("p2_api_sync.db")
        tp = "09126660000"
        ev = tmp_db.create_pending_tuition_event(
            tp,
            "sync_uid_api_1",
            member_name="سهراب",
            amount=1500000,
            payment_date_shamsi=jh.get_today_shamsi(),
            new_expire_shamsi=jh.add_months_shamsi(jh.get_today_shamsi(), 1),
            notes="تست API",
        )
        api_key = "test-secret-p2-key"
        headers = {"X-API-Key": api_key}

        with (
            patch.object(cloud_main, "db", tmp_db),
            patch.object(cloud_main, "check_api_key", side_effect=lambda k: k == api_key),
        ):
            client = TestClient(cloud_main.cloud_app)

            # Non-list acked_tuition_event_ids -> 400
            r_bad = client.post(
                "/api/sync/members",
                json={"trainer_phone": tp, "members": [], "acked_tuition_event_ids": "not-a-list"},
                headers=headers,
            )
            self.assertEqual(r_bad.status_code, 400)

            # First sync returns pending event
            r1 = client.post(
                "/api/sync/members",
                json={"trainer_phone": tp, "members": []},
                headers=headers,
            )
            self.assertEqual(r1.status_code, 200)
            b1 = r1.json()
            self.assertTrue(b1["success"])
            self.assertEqual(len(b1["pending_tuition_events"]), 1)
            self.assertEqual(b1["pending_tuition_events"][0]["event_id"], ev["event_id"])
            self.assertEqual(b1["pending_tuition_events"][0]["amount"], 1500000.0)

            # Sync passing ack removes event immediately from response
            r2 = client.post(
                "/api/sync/members",
                json={
                    "trainer_phone": tp,
                    "members": [],
                    "acked_tuition_event_ids": [ev["event_id"]],
                },
                headers=headers,
            )
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.json()["pending_tuition_events"], [])

            # Re-acking same ID is idempotent & stays empty
            r3 = client.post(
                "/api/sync/members",
                json={
                    "trainer_phone": tp,
                    "members": [],
                    "acked_tuition_event_ids": [ev["event_id"]],
                },
                headers=headers,
            )
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(r3.json()["pending_tuition_events"], [])


class TestTelegramBotPhase2(unittest.TestCase):
    """End-to-end tests for Telegram Phase 2 search, renewal, archive, edit & broadcast."""

    def setUp(self):
        self.db = _make_server_db(f"p2_tg_{self._testMethodName}.db")
        self.tp = "09127770000"
        self.chat_id = 9201
        self.db.upsert_telegram_link(
            chat_id=self.chat_id,
            phone=self.tp,
            full_name="مربی فاز ۲",
            role_mode="coach",
            state_dict={},
        )
        _seed_sms_balance(self.db, self.tp, remaining=10, trainer_name="مربی فاز ۲")
        self.client = _MockTelegramClient()
        self.dispatched: list[dict] = []

        async def _fake_dispatch(tp, recipient, **kwargs):
            acc = self.db.get_sms_account(tp) or {}
            rem = int(acc.get("remaining") or 0)
            if rem <= 0:
                return {"success": False, "remaining": 0, "detail": "کمبود اعتبار", "low_credit": True}
            self.db.upsert_sms_account({**acc, "remaining": rem - 1})
            self.dispatched.append({"tp": tp, "recipient": recipient, **kwargs})
            return {"success": True, "remaining": rem - 1, "detail": "sent", "low_credit": False}

        self.bot = tg_mod.TelegramBotService(db=self.db, s3=MagicMock(), client=self.client)
        self.bot.set_sms_dispatcher(_fake_dispatch)

        today_g = jh.tehran_now().date()
        self.today_s = jh.gregorian_to_shamsi(today_g)
        self.tmrw_s = jh.gregorian_to_shamsi(today_g + timedelta(days=1))
        self.plus10_s = jh.gregorian_to_shamsi(today_g + timedelta(days=10))
        self.minus7_s = jh.gregorian_to_shamsi(today_g - timedelta(days=7))

    def _cb(self, data: str):
        return asyncio.run(self.bot.handle_update({
            "callback_query": {
                "id": f"cb_{len(self.client.answered_callbacks)}",
                "data": data,
                "message": {"chat": {"id": self.chat_id}},
            }
        }))

    def _msg(self, text: str):
        return asyncio.run(self.bot.handle_update({
            "message": {
                "chat": {"id": self.chat_id},
                "from": {"id": self.chat_id, "first_name": "مربی"},
                "text": text,
            }
        }))

    def test_hub_search_long_uid_callback_limit_and_card(self):
        # Hub has c:m_search & c:bcast_menu with ZERO parenthetical clutter
        self._cb("c:club_hub")
        hub_btns = _all_buttons(self.client.sent_messages[-1]["reply_markup"])
        hub_cbs = [b.get("callback_data") for b in hub_btns]
        self.assertIn("c:m_search", hub_cbs)
        self.assertIn("c:bcast_menu", hub_cbs)
        for b in hub_btns:
            self.assertNotIn("(", b["text"])
            self.assertNotIn(")", b["text"])

        # Seed a member with max-length 64-char sync_uid to stress Telegram 64-byte limit
        long_uid = "u" * 64
        self.db.sync_coach_members(
            self.tp,
            [{
                "sync_uid": long_uid,
                "first_name": "پویا",
                "last_name": "درازا",
                "phone": "09123456789",
                "gender": "male",
                "membership_type": "16_sessions",
                "membership_start_shamsi": self.today_s,
                "membership_expire_shamsi": self.plus10_s,
                "tuition_fee": 1400000,
                "status": "active",
                "updated_at_utc": "2026-12-30T10:00:00Z",
            }],
        )

        self._cb("c:m_search")
        self._msg("پویا")
        res_msg = self.client.sent_messages[-1]
        _assert_cb_bytes(self, res_msg["reply_markup"])
        card_btn = next(b for b in _all_buttons(res_msg["reply_markup"]) if b["callback_data"].startswith("c:m_card:"))
        self._cb(card_btn["callback_data"])

        card_msg = self.client.sent_messages[-1]
        _assert_cb_bytes(self, card_msg["reply_markup"])
        self.assertIn("پویا درازا", card_msg["text"])
        self.assertIn("فعال", card_msg["text"])
        self.assertIn(jh.to_persian_digits("09123456789"), card_msg["text"])

        # Also check edit submenu callback_data lengths for 64-char UID
        edit_btn = next(b for b in _all_buttons(card_msg["reply_markup"]) if b["callback_data"].startswith("c:m_edit:"))
        self._cb(edit_btn["callback_data"])
        _assert_cb_bytes(self, self.client.sent_messages[-1]["reply_markup"])

        # Search by phone returns the same member; unknown search shows friendly empty state
        self._cb("c:m_search")
        self._msg("ناموجود_xyz")
        self.assertIn("یافت نشد", self.client.sent_messages[-1]["text"])
        self._msg("۰۹۱۲۳۴۵")
        phone_res_msg = self.client.sent_messages[-1]
        _assert_cb_bytes(self, phone_res_msg["reply_markup"])
        self.assertIn(
            "پویا درازا",
            json.dumps(phone_res_msg["reply_markup"], ensure_ascii=False),
        )

    def test_renewal_existing_custom_skip_and_unarchive(self):
        # 1) Active member with existing fee -> renew using default fee button
        m_act = self.db.create_coach_member_from_telegram(
            self.tp,
            {
                "first_name": "کامران",
                "last_name": "فعال",
                "phone": "09120001001",
                "membership_start_shamsi": self.today_s,
                "membership_expire_shamsi": self.plus10_s,
                "tuition_fee": 1200000,
            },
        )
        expected_act_exp = jh.add_months_shamsi(self.plus10_s, 1)
        self._cb(f"c:m_ren:{m_act['sync_uid']}")
        _assert_cb_bytes(self, self.client.sent_messages[-1]["reply_markup"])
        self._cb(f"c:m_ren_def:{m_act['sync_uid']}")
        updated_act = self.db.get_coach_member_by_uid(self.tp, m_act["sync_uid"])
        self.assertEqual(updated_act["membership_expire_shamsi"], expected_act_exp)
        self.assertEqual(updated_act["status"], "active")
        evs = self.db.list_pending_tuition_events(self.tp)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["amount"], 1200000.0)
        self.assertEqual(evs[0]["new_expire_shamsi"], expected_act_exp)

        # Double-click guard on stale default button must NOT create second event
        self._cb(f"c:m_ren_def:{m_act['sync_uid']}")
        self.assertEqual(len(self.db.list_pending_tuition_events(self.tp)), 1)

        # 2) Expired + archived member with blank start -> custom amount -> renews from TODAY, unarchives, fills start
        self.db.sync_coach_members(
            self.tp,
            [{
                "sync_uid": "m_exp_arch",
                "first_name": "مهسا",
                "last_name": "منقضی",
                "phone": "09120001002",
                "membership_start_shamsi": "",
                "membership_expire_shamsi": self.minus7_s,
                "tuition_fee": 900000,
                "status": "archived",
                "updated_at_utc": "2026-12-30T10:00:00Z",
            }],
        )
        expected_today_plus_1 = jh.add_months_shamsi(self.today_s, 1)
        self._cb("c:m_ren:m_exp_arch")
        self._msg("مبلغ_غلط")
        self.assertIn("❌", self.client.sent_messages[-1]["text"])
        self._msg("۱,۶۵۰,۰۰۰ تومان")
        updated_exp = self.db.get_coach_member_by_uid(self.tp, "m_exp_arch")
        self.assertEqual(updated_exp["membership_expire_shamsi"], expected_today_plus_1)
        self.assertEqual(updated_exp["membership_start_shamsi"], self.today_s)
        self.assertEqual(updated_exp["status"], "active")
        self.assertEqual(updated_exp["tuition_fee"], 1650000.0)
        evs2 = self.db.list_pending_tuition_events(self.tp)
        self.assertEqual(len(evs2), 2)
        ev_by_uid = {e["sync_uid"]: e for e in evs2}
        self.assertIn("m_exp_arch", ev_by_uid)
        self.assertEqual(ev_by_uid["m_exp_arch"]["amount"], 1650000.0)

        # 3) Skip amount -> updates expiry & unarchives, creates NO pending_tuition_event
        m_skip = self.db.create_coach_member_from_telegram(
            self.tp,
            {
                "first_name": "بهرام",
                "last_name": "رایگان",
                "phone": "09120001003",
                "membership_start_shamsi": self.today_s,
                "membership_expire_shamsi": self.minus7_s,
                "tuition_fee": 800000,
            },
        )
        self._cb(f"c:m_ren:{m_skip['sync_uid']}")
        self._cb(f"c:m_ren_skip:{m_skip['sync_uid']}")
        updated_skip = self.db.get_coach_member_by_uid(self.tp, m_skip["sync_uid"])
        self.assertEqual(updated_skip["membership_expire_shamsi"], expected_today_plus_1)
        self.assertEqual(updated_skip["status"], "active")
        # Still only 2 pending tuition events!
        self.assertEqual(len(self.db.list_pending_tuition_events(self.tp)), 2)

    def test_archive_toggle_and_quick_edit_validation(self):
        m = self.db.create_coach_member_from_telegram(
            self.tp,
            {
                "first_name": "آرش",
                "last_name": "ویرایش",
                "phone": "09120002001",
                "birth_date_shamsi": "1375/01/01",
                "membership_start_shamsi": self.today_s,
                "membership_expire_shamsi": self.plus10_s,
            },
        )
        uid = m["sync_uid"]

        # Archive -> card shows آرشیو & خروج از آرشیو
        self._cb(f"c:m_arch:{uid}")
        self.assertEqual(self.db.get_coach_member_by_uid(self.tp, uid)["status"], "archived")
        self.assertIn("خروج از آرشیو", json.dumps(self.client.sent_messages[-1]["reply_markup"], ensure_ascii=False))

        # Unarchive -> back to active
        self._cb(f"c:m_arch:{uid}")
        self.assertEqual(self.db.get_coach_member_by_uid(self.tp, uid)["status"], "active")
        self.assertIn("فعال", self.client.sent_messages[-1]["text"])

        # Edit phone: reject invalid, accept valid Persian digits
        self._cb(f"c:m_ef:{uid}:phone")
        self._msg("0912bad")
        self.assertIn("❌", self.client.sent_messages[-1]["text"])
        self._msg("۰۹۳۵۱۱۱۲۲۳۳")
        self.assertEqual(self.db.get_coach_member_by_uid(self.tp, uid)["phone"], "09351112233")

        # Edit birth: reject non-leap 1404/12/30, accept leap 1403/12/30
        self._cb(f"c:m_ef:{uid}:birth")
        self._msg("1404/12/30")
        self.assertIn("❌", self.client.sent_messages[-1]["text"])
        self._msg("۱۴۰۳/۱۲/۳۰")
        self.assertEqual(self.db.get_coach_member_by_uid(self.tp, uid)["birth_date_shamsi"], "1403/12/30")

        # Edit start: reject bad, accept valid
        self._cb(f"c:m_ef:{uid}:start")
        self._msg("1405/13/01")
        self.assertIn("❌", self.client.sent_messages[-1]["text"])
        self._msg("1405/01/15")
        self.assertEqual(self.db.get_coach_member_by_uid(self.tp, uid)["membership_start_shamsi"], "1405/01/15")

        # Edit expire: reject bad, accept past date -> status becomes expired
        self._cb(f"c:m_ef:{uid}:expire")
        self._msg("invalid-date")
        self.assertIn("❌", self.client.sent_messages[-1]["text"])
        self._msg(self.minus7_s)
        m_after = self.db.get_coach_member_by_uid(self.tp, uid)
        self.assertEqual(m_after["membership_expire_shamsi"], self.minus7_s)
        self.assertEqual(m_after["status"], "expired")

    def test_broadcast_holiday_and_hours_filtering_dedup_credit_guard_and_double_click(self):
        # Seed mixed roster: 2 unique active phones (1 duplicated!), 1 archived, 1 expired, 1 "-" phone
        self.db.sync_coach_members(
            self.tp,
            [
                {
                    "sync_uid": "bc_1",
                    "first_name": "علی",
                    "last_name": "یک",
                    "phone": "09128880001",
                    "membership_expire_shamsi": self.plus10_s,
                    "status": "active",
                    "updated_at_utc": "2026-12-30T10:00:00Z",
                },
                {
                    "sync_uid": "bc_dup",
                    "first_name": "علی",
                    "last_name": "تکراری",
                    "phone": "۰۹۱۲۸۸۸۰۰۰۱",
                    "membership_expire_shamsi": self.plus10_s,
                    "status": "active",
                    "updated_at_utc": "2026-12-30T10:00:00Z",
                },
                {
                    "sync_uid": "bc_2",
                    "first_name": "سارا",
                    "last_name": "دو",
                    "phone": "09128880002",
                    "membership_expire_shamsi": self.today_s,
                    "status": "active",
                    "updated_at_utc": "2026-12-30T10:00:00Z",
                },
                {
                    "sync_uid": "bc_arch",
                    "first_name": "آرشیوی",
                    "last_name": "-",
                    "phone": "09128880003",
                    "membership_expire_shamsi": self.plus10_s,
                    "status": "archived",
                    "updated_at_utc": "2026-12-30T10:00:00Z",
                },
                {
                    "sync_uid": "bc_exp",
                    "first_name": "منقضی",
                    "last_name": "-",
                    "phone": "09128880004",
                    "membership_expire_shamsi": self.minus7_s,
                    "status": "expired",
                    "updated_at_utc": "2026-12-30T10:00:00Z",
                },
                {
                    "sync_uid": "bc_dash",
                    "first_name": "بی‌شماره",
                    "last_name": "-",
                    "phone": "-",
                    "membership_expire_shamsi": self.plus10_s,
                    "status": "active",
                    "updated_at_utc": "2026-12-30T10:00:00Z",
                },
            ],
        )

        with patch.object(tg_mod, "BROADCAST_DELAY_SECONDS", 0):
            # A) Insufficient balance (1 < 2 unique active recipients) -> blocks send & shows c:sms_menu
            _seed_sms_balance(self.db, self.tp, remaining=1, trainer_name="مربی فاز ۲")
            self._cb("c:bcast_menu")
            self._cb("c:bc_hol")
            self._cb("c:bc_hd:tmrw")
            self._msg("تعمیرات و سرویس تهویه")
            low_preview = self.client.sent_messages[-1]
            low_cbs = {b.get("callback_data") for b in _all_buttons(low_preview["reply_markup"])}
            self.assertIn("c:sms_menu", low_cbs)
            self.assertNotIn("c:bc_send", low_cbs)
            self.assertIn(jh.to_persian_digits("2"), low_preview["text"])
            self.assertIn("تعمیرات و سرویس تهویه", low_preview["text"])
            self.assertIn(self.tmrw_s, low_preview["text"])

            # Attempt stale send -> sends 0 SMS
            self._cb("c:bc_send")
            self.assertEqual(len(self.dispatched), 0)

            # B) Recharge to 5 -> Holiday broadcast (146877) succeeds for exactly 2 deduped phones
            _seed_sms_balance(self.db, self.tp, remaining=5, trainer_name="مربی فاز ۲")
            self._cb("c:bc_hol")
            self._cb("c:bc_hd:today")
            self._msg("مناسبت ویژه")
            ok_preview = self.client.sent_messages[-1]
            ok_cbs = {b.get("callback_data") for b in _all_buttons(ok_preview["reply_markup"])}
            self.assertIn("c:bc_send", ok_cbs)

            res_send = self._cb("c:bc_send")
            self.assertEqual(res_send["sent_count"], 2)
            self.assertEqual(res_send["failed_count"], 0)
            self.assertEqual(res_send["remaining"], 3)
            self.assertEqual({d["recipient"] for d in self.dispatched}, {"09128880001", "09128880002"})
            self.assertTrue(all(d["template_id"] == 146877 for d in self.dispatched))

            # Double-click guard -> second c:bc_send sends ZERO extra SMS
            res_dup = self._cb("c:bc_send")
            self.assertEqual(res_dup["action"], "bc_stale")
            self.assertEqual(len(self.dispatched), 2)

            # C) Working hours broadcast (385003) with skip note
            self.dispatched.clear()
            self._cb("c:bc_hrs")
            self._msg("شنبه تا پنجشنبه")
            self._msg("۰۸:۰۰ تا ۱۴:۰۰")
            self._msg("۱۴:۳۰ تا ۲۲:۳۰")
            self._cb("c:bc_hn_skip")
            hrs_preview = self.client.sent_messages[-1]
            self.assertIn("شنبه تا پنجشنبه", hrs_preview["text"])
            self.assertIn("۰۸:۰۰ تا ۱۴:۰۰", hrs_preview["text"])
            self.assertIn("۱۴:۳۰ تا ۲۲:۳۰", hrs_preview["text"])
            res_hrs = self._cb("c:bc_send")
            self.assertEqual(res_hrs["sent_count"], 2)
            self.assertEqual(res_hrs["remaining"], 1)
            self.assertTrue(all(d["template_id"] == 385003 for d in self.dispatched))
            self.assertEqual(
                {p["name"]: p["value"] for p in self.dispatched[0]["parameters"]},
                {
                    "GYM": "باشگاه المپیک",
                    "DAYS": "شنبه تا پنجشنبه",
                    "WOMEN": "۰۸:۰۰ تا ۱۴:۰۰",
                    "MEN": "۱۴:۳۰ تا ۲۲:۳۰",
                    "NOTE": "-",
                },
            )


class TestDesktopMemberCloudSyncPhase2(unittest.TestCase):
    """Tests desktop `MemberCloudSyncService` pending tuition event accounting sync & dedup."""

    def setUp(self):
        db_conn.init_db()
        with db_conn.SessionLocal() as s:
            s.query(TuitionPayment).delete()
            s.query(HealthRecord).delete()
            s.query(Member).delete()
            s.query(SystemSetting).delete()
            s.query(User).delete()
            u = User(
                username="p2_coach",
                password_hash=hash_password("pass1234"),
                full_name="مربی دسکتاپ",
                phone="09129990000",
                role="trainer",
            )
            s.add(u)
            s.commit()
            self.coach_id = u.id

    def test_tuition_events_sync_dedup_auto_extend_false_remap_and_ack(self):
        today_s = get_today_shamsi()
        orig_exp = jh.add_months_shamsi(today_s, 1)
        new_exp = jh.add_months_shamsi(today_s, 2)

        with db_conn.SessionLocal() as s:
            m = Member(
                user_id=self.coach_id,
                first_name="نیما",
                last_name="اکانتینگ",
                phone="09121234567",
                registration_date_shamsi=today_s,
                membership_start_shamsi=today_s,
                membership_expire_shamsi=orig_exp,
                status="active",
                sync_uid="old_local_uid",
                updated_at=datetime(2026, 12, 30, 8, 0, 0),
            )
            s.add(m)
            s.commit()
            local_m_id = m.id

        calls: list[dict] = []
        ev_main = {
            "event_id": "EvCaseSensitive_01",
            "sync_uid": "old_local_uid",
            "member_name": "نیما اکانتینگ",
            "amount": 1350000,
            "payment_date_shamsi": today_s,
            "new_expire_shamsi": new_exp,
            "notes": "تمدید ۱ ماهه شهریه از ربات تلگرام",
        }
        ev_zero = {
            "event_id": "ev_zero_02",
            "sync_uid": "remapped_uid_01",
            "member_name": "نیما اکانتینگ",
            "amount": 0,
            "payment_date_shamsi": today_s,
            "new_expire_shamsi": new_exp,
            "notes": "بدون مبلغ",
        }
        ev_unmatched = {
            "event_id": "ev_unmatched_03",
            "sync_uid": "does_not_exist_yet",
            "member_name": "ناشناخته",
            "amount": 500000,
            "payment_date_shamsi": today_s,
            "new_expire_shamsi": new_exp,
            "notes": "منتظر همگام‌سازی",
        }

        def _fake_urlopen(req, timeout=15):
            payload = json.loads(req.data.decode("utf-8"))
            calls.append(payload)
            if payload.get("members"):
                return _FakeHttpResponse({
                    "success": True,
                    "members": [{
                        "sync_uid": "remapped_uid_01",
                        "first_name": "نیما",
                        "last_name": "اکانتینگ",
                        "phone": "09121234567",
                        "membership_start_shamsi": today_s,
                        "membership_expire_shamsi": new_exp,
                        "status": "active",
                        "updated_at_utc": "2026-12-30T10:00:00Z",
                    }],
                    "uid_remaps": {"old_local_uid": "remapped_uid_01"},
                    "pending_tuition_events": [ev_main, ev_main, ev_zero, ev_unmatched],
                    "server_time_utc": "2026-12-30T10:00:05Z",
                })
            # Follow-up ack succeeds
            return _FakeHttpResponse({"success": True, "members": [], "pending_tuition_events": []})

        with (
            patch.object(SmsService, "get_trainer_phone", return_value="09129990000"),
            patch("urllib.request.urlopen", side_effect=_fake_urlopen),
        ):
            res1 = sync_svc.sync_members()

        self.assertTrue(res1["success"])
        self.assertEqual(res1["tuition_events_synced"], 2)
        # Follow-up ack must include ev_main & ev_zero, and MUST NOT include ev_unmatched!
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            set(calls[1]["acked_tuition_event_ids"]),
            {"EvCaseSensitive_01", "ev_zero_02"},
        )

        with db_conn.SessionLocal() as s:
            payments = s.query(TuitionPayment).all()
            self.assertEqual(len(payments), 1)
            self.assertEqual(payments[0].member_id, local_m_id)
            self.assertEqual(float(payments[0].amount), 1350000.0)
            self.assertIn("[TG:EvCaseSensitive_01]", payments[0].notes or "")
            # auto_extend=False: member expiry stays exact server LWW `new_exp`, NOT `new_exp + 1 month`!
            refreshed = s.get(Member, local_m_id)
            self.assertEqual(refreshed.membership_expire_shamsi, new_exp)
            self.assertEqual(refreshed.sync_uid, "remapped_uid_01")

            # Simulate SystemSetting wiped completely AND server re-delivering ev_main!
            s.query(SystemSetting).delete()
            s.commit()

        calls.clear()

        def _fake_urlopen_redeliver(req, timeout=15):
            payload = json.loads(req.data.decode("utf-8"))
            calls.append(payload)
            if len(calls) == 1:
                return _FakeHttpResponse({
                    "success": True,
                    "members": [],
                    "uid_remaps": {},
                    "pending_tuition_events": [ev_main],
                })
            # Simulate follow-up ack network drop -> must save to pending_tuition_ack_ids_json
            raise urllib.error.URLError("dropped")

        with (
            patch.object(SmsService, "get_trainer_phone", return_value="09129990000"),
            patch("urllib.request.urlopen", side_effect=_fake_urlopen_redeliver),
        ):
            res2 = sync_svc.sync_members()

        self.assertTrue(res2["success"])
        self.assertEqual(res2["tuition_events_synced"], 0)
        with db_conn.SessionLocal() as s:
            # STILL exactly 1 TuitionPayment even after SystemSetting wipe!
            self.assertEqual(s.query(TuitionPayment).count(), 1)
            ack_row = s.query(SystemSetting).filter_by(key=sync_svc.KEY_PENDING_TUITION_ACK_IDS).first()
            self.assertIsNotNone(ack_row)
            self.assertIn("EvCaseSensitive_01", json.loads(ack_row.value))

        # Next sync retries the persisted ack ID and clears pending_tuition_ack_ids_json
        calls.clear()
        with (
            patch.object(SmsService, "get_trainer_phone", return_value="09129990000"),
            patch(
                "urllib.request.urlopen",
                side_effect=lambda req, timeout=15: (
                    calls.append(json.loads(req.data.decode("utf-8")))
                    or _FakeHttpResponse({"success": True, "members": [], "pending_tuition_events": []})
                ),
            ),
        ):
            res3 = sync_svc.sync_all()

        self.assertTrue(res3["success"])
        self.assertIn("tuition_events_synced", res3)
        sync_members_payload = next(c for c in calls if "acked_tuition_event_ids" in c)
        self.assertIn("EvCaseSensitive_01", sync_members_payload["acked_tuition_event_ids"])
        with db_conn.SessionLocal() as s:
            ack_row = s.query(SystemSetting).filter_by(key=sync_svc.KEY_PENDING_TUITION_ACK_IDS).first()
            self.assertEqual(json.loads(ack_row.value), [])


if __name__ == "__main__":
    unittest.main()
