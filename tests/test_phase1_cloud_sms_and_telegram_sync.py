"""Comprehensive Phase 1 unit, integration, API, and UI tests for Cloud Auto-SMS & Telegram Coach Sync.

Strictly isolated from production databases (`data/nemov.db`, `data/drafts/`, and
`nemov_cloud_server/runflare_app/local_fallback.db`).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import shutil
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
_OWN_TMP_DIR = tempfile.TemporaryDirectory(prefix="nemov_p1_qa_")
_OWN_SERVER_DB = Path(_OWN_TMP_DIR.name) / "test_cloud_server.db"
os.environ["NEMOV_LOCAL_SQLITE"] = str(_OWN_SERVER_DB)
os.environ.pop("DATABASE_URL", None)
if "NEMOV_TEST_DB_PATH" not in os.environ:
    os.environ["NEMOV_TEST_DB_PATH"] = str(Path(_OWN_TMP_DIR.name) / "test_nemov_desktop.db")
os.environ.setdefault("NEMOV_TEST_ISOLATE_DRAFTS", "1")
os.environ["NEMOV_ENABLE_CLOUD_SYNC_IN_TESTS"] = "0"

from fastapi.testclient import TestClient
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication
from sqlalchemy import text

import auto_sms_scheduler
import db as cloud_db_mod
import jalali_helpers as jh
import telegram_bot as tg_mod

import nemov.database.connection as db_conn
from nemov.auth.authentication import CurrentUser
from nemov.models.database_models import DeletedMemberSync, HealthRecord, Member, SystemSetting, User
from nemov.services import member_cloud_sync_service as sync_svc
from nemov.services.member_service import MemberService
from nemov.services.sms_service import SmsService
from nemov.utils.jalali_date import add_days_shamsi, get_today_shamsi
from nemov.utils.security import hash_password
from nemov.utils.theme_manager import ThemeManager
from nemov.views.member_list_view import MemberListView
from nemov.views.sms_view import SmsBalanceThread, SmsView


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
        "remaining": remaining,
        "total_credited": remaining,
        "total_used": 0,
        "status": "active",
        "last_recharge_shamsi": "1405/01/01",
    })


class TestJalaliHelpers(unittest.TestCase):
    """Tests for pure-Python `jalali_helpers.py`."""

    def test_leap_years_and_validation(self):
        self.assertTrue(jh.is_jalali_leap(1399))
        self.assertTrue(jh.is_jalali_leap(1403))
        self.assertFalse(jh.is_jalali_leap(1404))
        self.assertTrue(jh.is_jalali_leap(1408))

        self.assertTrue(jh.is_valid_shamsi("1403/12/30"))
        self.assertTrue(jh.is_valid_shamsi("۱۴۰۳/۱۲/۳۰"))
        self.assertFalse(jh.is_valid_shamsi("1404/12/30"))
        self.assertFalse(jh.is_valid_shamsi("1404/13/01"))
        self.assertFalse(jh.is_valid_shamsi("1404/07/31"))
        self.assertFalse(jh.is_valid_shamsi(""))
        self.assertFalse(jh.is_valid_shamsi("not-a-date"))

        with self.assertRaises(ValueError):
            jh.shamsi_to_gregorian("1404/12/30")
        g_leap = jh.shamsi_to_gregorian("1403/12/30")
        self.assertEqual(jh.gregorian_to_shamsi(g_leap), "1403/12/30")

    def test_add_months_shamsi_leap_and_non_leap(self):
        self.assertEqual(jh.add_months_shamsi("1403/11/30", 1), "1403/12/30")
        self.assertEqual(jh.add_months_shamsi("1404/11/30", 1), "1404/12/29")
        self.assertEqual(jh.add_months_shamsi("1403/12/30", 12), "1404/12/29")
        self.assertEqual(jh.add_months_shamsi("1404/06/31", 1), "1404/07/30")
        self.assertEqual(jh.add_months_shamsi("۱۴۰۳/۱۱/۳۰", 1), "1403/12/30")

    def test_days_until_expire_and_membership_active_boundaries(self):
        today_g = date(2026, 3, 25)
        today_s = jh.gregorian_to_shamsi(today_g)
        yest_s = jh.gregorian_to_shamsi(today_g - timedelta(days=1))
        plus5_s = jh.gregorian_to_shamsi(today_g + timedelta(days=5))

        self.assertEqual(jh.days_until_expire(today_s, today_g=today_g), 0)
        self.assertEqual(jh.days_until_expire(yest_s, today_g=today_g), -1)
        self.assertEqual(jh.days_until_expire(plus5_s, today_g=today_g), 5)
        self.assertEqual(jh.days_until_expire("", today_g=today_g), -999)
        self.assertEqual(jh.days_until_expire("1404/12/30", today_g=today_g), -999)

        self.assertTrue(jh.is_membership_active(today_s, today_g=today_g))
        self.assertFalse(jh.is_membership_active(yest_s, today_g=today_g))
        self.assertTrue(jh.is_membership_active(plus5_s, today_g=today_g))
        self.assertFalse(jh.is_membership_active("", today_g=today_g))

    def test_tehran_time_and_digit_normalization(self):
        # 20:30 UTC == 00:00 next day in Tehran (UTC+03:30)
        utc_dt = datetime(2026, 3, 20, 20, 30, 0, tzinfo=timezone.utc)
        ir_dt = jh.tehran_now(utc_dt)
        self.assertEqual((ir_dt.year, ir_dt.month, ir_dt.day, ir_dt.hour, ir_dt.minute), (2026, 3, 21, 0, 0))
        self.assertEqual(jh.get_today_shamsi(utc_dt), "1405/01/01")

        self.assertEqual(jh.normalize_digits(" ۰۹۱۲-٣٤٥ "), "0912-345")
        self.assertEqual(jh.to_persian_digits("1405/09/03"), "۱۴۰۵/۰۹/۰۳")
        self.assertEqual(jh.format_shamsi("۱۴۰۵/۱/۵"), "1405/01/05")
        self.assertEqual(jh.format_shamsi(""), "")


class TestCloudDatabasePhase1(unittest.TestCase):
    """Tests for `runflare_app/db.py` Phase 1 tables & LWW/dedup/atomic dispatch methods."""

    def setUp(self):
        self.db = _make_server_db(f"cloud_db_{self._testMethodName}.db")
        self.tp = "09121110000"

    def test_settings_defaults_clamping_and_lww(self):
        defaults = self.db.get_coach_auto_sms_settings(self.tp)
        self.assertFalse(defaults["welcome_enabled"])
        self.assertFalse(defaults["birthday_enabled"])
        self.assertFalse(defaults["tuition_enabled"])
        self.assertEqual(defaults["tuition_days_ahead"], 1)
        self.assertEqual(defaults["send_hour_tehran"], 9)

        # Clamping upper bounds
        saved = self.db.upsert_coach_auto_sms_settings(
            self.tp,
            {
                "trainer_name": "مربی الف",
                "gym_name": "باشگاه المپیک",
                "welcome_enabled": True,
                "birthday_enabled": True,
                "tuition_enabled": False,
                "tuition_days_ahead": 99,
                "send_hour_tehran": 23,
                "updated_at_utc": "2026-12-30T10:00:00Z",
            },
        )
        self.assertEqual(saved["tuition_days_ahead"], 3)
        self.assertEqual(saved["send_hour_tehran"], 21)
        self.assertTrue(saved["welcome_enabled"])

        # Older update ignored when force=False
        ignored = self.db.upsert_coach_auto_sms_settings(
            self.tp,
            {
                "welcome_enabled": False,
                "tuition_days_ahead": -5,
                "send_hour_tehran": 2,
                "updated_at_utc": "2026-12-30T09:00:00Z",
            },
            force=False,
        )
        self.assertTrue(ignored["welcome_enabled"])
        self.assertEqual(ignored["tuition_days_ahead"], 3)
        self.assertEqual(ignored["send_hour_tehran"], 21)

        # force=True overrides and clamps lower bounds
        forced = self.db.upsert_coach_auto_sms_settings(
            self.tp,
            {
                "welcome_enabled": False,
                "tuition_days_ahead": -5,
                "send_hour_tehran": 2,
                "updated_at_utc": "2026-12-30T08:00:00Z",
            },
            force=True,
        )
        self.assertFalse(forced["welcome_enabled"])
        self.assertEqual(forced["tuition_days_ahead"], 0)
        self.assertEqual(forced["send_hour_tehran"], 7)

    def test_telegram_member_create_and_find_by_phone(self):
        created = self.db.create_coach_member_from_telegram(
            self.tp,
            {
                "first_name": "رضا",
                "last_name": "کریمی",
                "phone": "۰۹۱۲۳۳۳۴۴۵۵",
                "gender": "male",
                "membership_type": "12_sessions",
                "membership_start_shamsi": "1405/10/01",
                "membership_expire_shamsi": "1405/11/01",
                "tuition_fee": 1800000,
            },
        )
        self.assertEqual(created["source"], "telegram")
        self.assertEqual(created["phone"], "09123334455")
        found = self.db.find_coach_member_by_phone(self.tp, "۰۹۱۲-۳۳۳-۴۴۵۵")
        self.assertIsNotNone(found)
        self.assertEqual(found["sync_uid"], created["sync_uid"])
        self.assertIsNone(self.db.find_coach_member_by_phone(self.tp, "-"))
        self.assertIsNone(self.db.find_coach_member_by_phone("09998887766", "09123334455"))

    def test_sync_coach_members_lww_dedup_remap_soft_delete_and_cross_trainer(self):
        now_utc = datetime.now(timezone.utc)
        base_iso = (now_utc - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        newer_iso = (now_utc + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        older_iso = (now_utc - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")

        # Create via Telegram first (gets server uid)
        tg_m = self.db.create_coach_member_from_telegram(
            self.tp,
            {
                "first_name": "سارا",
                "last_name": "مهدوی",
                "phone": "09125551111",
                "gender": "female",
                "membership_start_shamsi": "1405/10/01",
                "membership_expire_shamsi": "1405/11/01",
                "updated_at_utc": base_iso,
            },
        )
        srv_uid = tg_m["sync_uid"]

        # Desktop sends same phone+name with different sync_uid -> must remap!
        res = self.db.sync_coach_members(
            self.tp,
            [
                {
                    "sync_uid": "desk_uid_1",
                    "first_name": "سارا",
                    "last_name": "مهدوی",
                    "phone": "09125551111",
                    "gender": "female",
                    "membership_start_shamsi": "1405/10/01",
                    "membership_expire_shamsi": "1405/12/01",
                    "notes": "به‌روز شده از دسکتاپ",
                    "updated_at_utc": newer_iso,
                },
                # Two distinct athletes with "-" phone must NOT dedup into one!
                {
                    "sync_uid": "dash_1",
                    "first_name": "علی",
                    "last_name": "بی‌شماره",
                    "phone": "-",
                    "membership_expire_shamsi": "1405/11/01",
                    "updated_at_utc": base_iso,
                },
                {
                    "sync_uid": "dash_2",
                    "first_name": "علی",
                    "last_name": "بی‌شماره",
                    "phone": "-",
                    "membership_expire_shamsi": "1405/11/01",
                    "updated_at_utc": base_iso,
                },
            ],
        )
        self.assertEqual(res["uid_remaps"], {"desk_uid_1": srv_uid})
        self.assertEqual(res["stats"]["updated"], 1)
        self.assertEqual(res["stats"]["inserted"], 2)
        by_uid = {m["sync_uid"]: m for m in res["members"]}
        self.assertEqual(by_uid[srv_uid]["notes"], "به‌روز شده از دسکتاپ")
        self.assertIn("dash_1", by_uid)
        self.assertIn("dash_2", by_uid)

        # Older update skipped
        older = self.db.sync_coach_members(
            self.tp,
            [{
                "sync_uid": srv_uid,
                "first_name": "سارا",
                "last_name": "مهدوی",
                "phone": "09125551111",
                "notes": "قدیمی",
                "updated_at_utc": older_iso,
            }],
        )
        self.assertEqual(older["stats"]["skipped_older"], 1)
        self.assertEqual(
            {m["sync_uid"]: m for m in older["members"]}[srv_uid]["notes"],
            "به‌روز شده از دسکتاپ",
        )

        # Soft delete + equal timestamp must NOT resurrect
        del_iso = (now_utc + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        del_res = self.db.sync_coach_members(
            self.tp,
            [{
                "sync_uid": srv_uid,
                "deleted_at_utc": del_iso,
                "updated_at_utc": del_iso,
            }],
        )
        self.assertEqual(del_res["stats"]["updated"], 1)
        self.assertEqual(
            {m["sync_uid"]: m for m in del_res["members"]}[srv_uid]["deleted_at_utc"],
            del_iso,
        )
        no_resurrect = self.db.sync_coach_members(
            self.tp,
            [{
                "sync_uid": srv_uid,
                "first_name": "سارا",
                "last_name": "مهدوی",
                "phone": "09125551111",
                "deleted_at_utc": "",
                "updated_at_utc": del_iso,
            }],
        )
        self.assertEqual(no_resurrect["stats"]["skipped_older"], 1)
        self.assertTrue(
            bool({m["sync_uid"]: m for m in no_resurrect["members"]}[srv_uid]["deleted_at_utc"])
        )

        # Active list excludes soft-deleted rows
        active_uids = {m["sync_uid"] for m in self.db.list_coach_members(self.tp, include_deleted=False)}
        self.assertNotIn(srv_uid, active_uids)

    def test_try_claim_auto_sms_dispatch_atomic_and_retry_failed(self):
        meta = {
            "trainer_phone": self.tp,
            "sync_uid": "u1",
            "member_name": "آرش",
            "recipient_phone": "09120001111",
            "msg_type": "birthday",
            "target_date_shamsi": "1405/10/09",
        }
        self.assertTrue(self.db.try_claim_auto_sms_dispatch("k1", meta))
        self.assertFalse(self.db.try_claim_auto_sms_dispatch("k1", meta))
        self.assertFalse(self.db.try_claim_auto_sms_dispatch("k1", meta, retry_failed=True))

        # failed_low_credit CAN be reclaimed when retry_failed=True
        self.db.update_auto_sms_dispatch_status("k1", "failed_low_credit", "کمبود اعتبار")
        self.assertEqual(len(self.db.list_failed_auto_sms_today(self.tp, "1405/10/09")), 1)
        self.assertFalse(self.db.try_claim_auto_sms_dispatch("k1", meta, retry_failed=False))
        self.assertTrue(self.db.try_claim_auto_sms_dispatch("k1", meta, retry_failed=True))

        # sent CANNOT be reclaimed
        self.db.update_auto_sms_dispatch_status("k1", "sent", "ok")
        self.assertFalse(self.db.try_claim_auto_sms_dispatch("k1", meta, retry_failed=True))

        # failed_error CANNOT be reclaimed by retry_failed
        self.assertTrue(self.db.try_claim_auto_sms_dispatch("k2", meta))
        self.db.update_auto_sms_dispatch_status("k2", "failed_error", "network")
        self.assertFalse(self.db.try_claim_auto_sms_dispatch("k2", meta, retry_failed=True))

        # Daily report dedup
        self.assertFalse(self.db.has_daily_report_sent("rep:1"))
        self.db.mark_daily_report_sent("rep:1")
        self.assertTrue(self.db.has_daily_report_sent("rep:1"))


class TestAutoSmsScheduler(unittest.TestCase):
    """Tests for `runflare_app/auto_sms_scheduler.py`."""

    def setUp(self):
        self.db = _make_server_db(f"sched_{self._testMethodName}.db")
        self.tp = "09122220000"
        self.chat_id = 7001
        self.db.upsert_telegram_link(
            chat_id=self.chat_id,
            phone=self.tp,
            full_name="مربی زمان‌بند",
            role_mode="coach",
            state_dict={},
        )
        self.db.upsert_coach_auto_sms_settings(
            self.tp,
            {
                "trainer_name": "مربی تست",
                "gym_name": "قهرمان",
                "welcome_enabled": True,
                "birthday_enabled": True,
                "tuition_enabled": True,
                "tuition_days_ahead": 1,
                "send_hour_tehran": 10,
                "updated_at_utc": "2026-12-30T05:00:00Z",
            },
            force=True,
        )
        # Fixed Tehran time: 2026-12-30 10:30 IRST == 07:00 UTC
        self.now_in_window = datetime(2026, 12, 30, 7, 0, 0, tzinfo=timezone.utc)
        ir_date = jh.tehran_now(self.now_in_window).date()
        self.today_s = jh.gregorian_to_shamsi(ir_date)
        self.tomorrow_s = jh.gregorian_to_shamsi(ir_date + timedelta(days=1))
        self.yest_s = jh.gregorian_to_shamsi(ir_date - timedelta(days=1))
        self.plus10_s = jh.gregorian_to_shamsi(ir_date + timedelta(days=10))
        self.plus5_s = jh.gregorian_to_shamsi(ir_date + timedelta(days=5))
        mm_dd = self.today_s[5:]

        self.db.sync_coach_members(
            self.tp,
            [
                # Active birthday today -> MUST SEND birthday (875172)
                {
                    "sync_uid": "m_bday_ok",
                    "first_name": "علی",
                    "last_name": "تولد",
                    "phone": "09120000001",
                    "birth_date_shamsi": f"1375/{mm_dd}",
                    "membership_expire_shamsi": self.plus10_s,
                    "status": "active",
                    "updated_at_utc": "2026-12-30T06:00:00Z",
                },
                # Expired birthday today -> MUST SKIP birthday
                {
                    "sync_uid": "m_bday_exp",
                    "first_name": "مهدی",
                    "last_name": "منقضی",
                    "phone": "09120000002",
                    "birth_date_shamsi": f"1375/{mm_dd}",
                    "membership_expire_shamsi": self.yest_s,
                    "status": "expired",
                    "updated_at_utc": "2026-12-30T06:00:00Z",
                },
                # Archived birthday today -> MUST SKIP birthday
                {
                    "sync_uid": "m_bday_arch",
                    "first_name": "سعید",
                    "last_name": "آرشیو",
                    "phone": "09120000003",
                    "birth_date_shamsi": f"1375/{mm_dd}",
                    "membership_expire_shamsi": self.plus10_s,
                    "status": "archived",
                    "updated_at_utc": "2026-12-30T06:00:00Z",
                },
                # Tuition due tomorrow (days_left == tuition_days_ahead == 1) -> MUST SEND tuition (183344)
                {
                    "sync_uid": "m_tui_1",
                    "first_name": "نیما",
                    "last_name": "فردا",
                    "phone": "09120000004",
                    "membership_expire_shamsi": self.tomorrow_s,
                    "status": "active",
                    "updated_at_utc": "2026-12-30T06:00:00Z",
                },
                # Tuition due today (days_left == 0) -> MUST SEND tuition (183344)
                {
                    "sync_uid": "m_tui_0",
                    "first_name": "سارا",
                    "last_name": "امروز",
                    "phone": "09120000005",
                    "membership_expire_shamsi": self.today_s,
                    "status": "active",
                    "updated_at_utc": "2026-12-30T06:00:00Z",
                },
                # Tuition due in 5 days -> MUST SKIP
                {
                    "sync_uid": "m_tui_5",
                    "first_name": "رضا",
                    "last_name": "دور",
                    "phone": "09120000006",
                    "membership_expire_shamsi": self.plus5_s,
                    "status": "active",
                    "updated_at_utc": "2026-12-30T06:00:00Z",
                },
            ],
        )

    def test_skips_outside_window_sends_and_deduplicates(self):
        dispatched: list[dict] = []

        async def fake_dispatch(tp, recipient, **kwargs):
            dispatched.append({"tp": tp, "recipient": recipient, **kwargs})
            return {"success": True, "remaining": 50 - len(dispatched), "detail": "sent", "low_credit": False}

        bot = MagicMock()
        bot.client = _MockTelegramClient()

        # 09:30 Tehran (< send_hour 10) -> skip
        early = datetime(2026, 12, 30, 6, 0, 0, tzinfo=timezone.utc)
        r_early = asyncio.run(
            auto_sms_scheduler.run_auto_sms_check_for_trainer(
                self.db, fake_dispatch, self.tp, now_utc=early, bot_service=bot
            )
        )
        self.assertTrue(r_early.get("skipped"))
        self.assertEqual(r_early["reason"], "outside_window")

        # 22:00 Tehran (> 21) -> skip
        late = datetime(2026, 12, 30, 18, 30, 0, tzinfo=timezone.utc)
        r_late = asyncio.run(
            auto_sms_scheduler.run_auto_sms_check_for_trainer(
                self.db, fake_dispatch, self.tp, now_utc=late, bot_service=bot
            )
        )
        self.assertTrue(r_late.get("skipped"))
        self.assertEqual(len(dispatched), 0)

        # In window -> sends exactly 1 birthday + 2 tuition
        res1 = asyncio.run(
            auto_sms_scheduler.run_auto_sms_check_for_trainer(
                self.db, fake_dispatch, self.tp, now_utc=self.now_in_window, bot_service=bot
            )
        )
        self.assertEqual(res1["birthday_sent"], 1)
        self.assertEqual(res1["tuition_sent"], 2)
        self.assertEqual(res1["failed_low_credit"], 0)
        self.assertEqual({d["recipient"] for d in dispatched}, {"09120000001", "09120000004", "09120000005"})
        self.assertEqual(len(bot.client.sent_messages), 1)

        # Second run -> ZERO duplicate sends & ZERO duplicate report
        res2 = asyncio.run(
            auto_sms_scheduler.run_auto_sms_check_for_trainer(
                self.db, fake_dispatch, self.tp, now_utc=self.now_in_window, bot_service=bot
            )
        )
        self.assertEqual(res2["birthday_sent"], 0)
        self.assertEqual(res2["tuition_sent"], 0)
        self.assertEqual(len(dispatched), 3)
        self.assertEqual(len(bot.client.sent_messages), 1)

    def test_low_credit_alert_buttons_and_retry_after_recharge(self):
        balance = {"rem": 0}
        sent_ok: list[str] = []

        async def fake_dispatch(_tp, recipient, **_kwargs):
            if balance["rem"] <= 0:
                return {"success": False, "remaining": 0, "detail": "موجودی کافی نیست", "low_credit": True}
            balance["rem"] -= 1
            sent_ok.append(recipient)
            return {"success": True, "remaining": balance["rem"], "detail": "sent", "low_credit": False}

        bot = MagicMock()
        bot.client = _MockTelegramClient()

        res_low = asyncio.run(
            auto_sms_scheduler.run_auto_sms_check_for_trainer(
                self.db, fake_dispatch, self.tp, now_utc=self.now_in_window, bot_service=bot
            )
        )
        self.assertEqual(res_low["failed_low_credit"], 3)
        self.assertEqual(res_low["birthday_sent"] + res_low["tuition_sent"], 0)
        self.assertEqual(len(bot.client.sent_messages), 1)
        alert_btns = {b.get("callback_data") for b in _all_buttons(bot.client.sent_messages[0]["reply_markup"])}
        self.assertIn("c:sms_menu", alert_btns)
        self.assertIn("c:sms_retry_today", alert_btns)

        # Recharge and retry failed today -> all 3 succeed!
        balance["rem"] = 10
        res_retry = asyncio.run(
            auto_sms_scheduler.run_auto_sms_check_for_trainer(
                self.db,
                fake_dispatch,
                self.tp,
                now_utc=self.now_in_window,
                force_now=True,
                retry_failed=True,
                bot_service=bot,
            )
        )
        self.assertEqual(res_retry["birthday_sent"], 1)
        self.assertEqual(res_retry["tuition_sent"], 2)
        self.assertEqual(res_retry["failed_low_credit"], 0)
        self.assertEqual(len(sent_ok), 3)


class TestTelegramBotPhase1(unittest.TestCase):
    """End-to-end tests for Telegram bot Phase 1 flows using mocked client & isolated DB."""

    def setUp(self):
        self.db = _make_server_db(f"tg_{self._testMethodName}.db")
        self.tp = "09123330000"
        self.chat_id = 9001
        self.db.upsert_telegram_link(
            chat_id=self.chat_id,
            phone=self.tp,
            full_name="مربی ربات",
            role_mode="coach",
            state_dict={},
        )
        _seed_sms_balance(self.db, self.tp, remaining=5, trainer_name="مربی ربات")
        self.client = _MockTelegramClient()
        self.dispatched: list[dict] = []
        self.low_credit_mode = False

        async def _fake_dispatch(tp, recipient, **kwargs):
            if self.low_credit_mode:
                return {"success": False, "remaining": 0, "detail": "اعتبار تمام شده", "low_credit": True}
            self.dispatched.append({"tp": tp, "recipient": recipient, **kwargs})
            return {"success": True, "remaining": 4, "detail": "ok", "low_credit": False}

        self.bot = tg_mod.TelegramBotService(db=self.db, s3=MagicMock(), client=self.client)
        self.bot.set_sms_dispatcher(_fake_dispatch)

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

    def test_club_hub_clean_labels_and_full_wizard_with_welcome_sms(self):
        # Coach menu includes c:club_hub
        menu_btns = _all_buttons(self.bot._coach_menu_markup(self.chat_id))
        self.assertTrue(any(b.get("callback_data") == "c:club_hub" for b in menu_btns))

        # Club hub has ZERO parenthetical clutter
        self._cb("c:club_hub")
        hub_msg = self.client.sent_messages[-1]
        hub_btns = _all_buttons(hub_msg["reply_markup"])
        hub_cbs = [b.get("callback_data") for b in hub_btns]
        self.assertEqual(hub_cbs, ["c:m_add", "c:m_search", "c:bcast_menu", "c:as_menu", "c:m_stats", "c:menu"])
        for b in hub_btns:
            self.assertNotIn("(", b["text"])
            self.assertNotIn(")", b["text"])

        # Enable welcome SMS first
        self._cb("c:as_menu")
        self._cb("c:as_tog:welcome")
        self.assertTrue(self.db.get_coach_auto_sms_settings(self.tp)["welcome_enabled"])

        # Seed existing member for duplicate-phone check
        self.db.create_coach_member_from_telegram(
            self.tp,
            {"first_name": "قدیمی", "last_name": "عضو", "phone": "09124445566"},
        )

        # Wizard flow
        self._cb("c:m_add")
        self._msg("امیر حسینی")
        # Duplicate phone warning -> retry -> enter new phone
        self._msg("۰۹۱۲۴۴۴۵۵۶۶")
        dup_cbs = {b.get("callback_data") for b in _all_buttons(self.client.sent_messages[-1]["reply_markup"])}
        self.assertIn("c:m_add_dup_ok", dup_cbs)
        self.assertIn("c:m_add_retry_phone", dup_cbs)
        self._cb("c:m_add_retry_phone")
        self._msg("۰۹۱۲۷۷۷۸۸۹۹")
        self._cb("c:m_add_g:male")
        self._cb("c:m_add_mt:12_sessions")

        # Custom start date: reject invalid, accept valid leap year
        self._cb("c:m_add_start_custom")
        self._msg("1404/12/30")
        self.assertIn("❌", self.client.sent_messages[-1]["text"])
        self._msg("۱۴۰۵/۰۱/۱۰")

        # Custom expire date: reject < start and reject invalid leap date
        self._cb("c:m_add_exp_custom")
        self._msg("1405/01/05")
        self.assertIn("❌", self.client.sent_messages[-1]["text"])
        self._msg("1405/02/15")

        # Fee & bday skip -> preview card
        self._cb("c:m_add_fee_skip")
        self._cb("c:m_add_bday_skip")
        preview_msg = self.client.sent_messages[-1]
        preview_cbs = {b.get("callback_data") for b in _all_buttons(preview_msg["reply_markup"])}
        self.assertIn("c:m_add_confirm", preview_cbs)
        self.assertIn("c:m_add_edit_start", preview_cbs)
        self.assertIn("c:m_add_edit_exp", preview_cbs)
        self.assertIn("امیر حسینی", preview_msg["text"])

        # Edit expire date from preview and confirm
        self._cb("c:m_add_edit_exp")
        self._msg("۱۴۰۵/۰۳/۰۱")
        self.assertIn("۱۴۰۵/۰۳/۰۱", self.client.sent_messages[-1]["text"])
        self._cb("c:m_add_confirm")

        members = self.db.list_coach_members(self.tp)
        created = [m for m in members if m["phone"] == "09127778899"]
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["membership_start_shamsi"], "1405/01/10")
        self.assertEqual(created[0]["membership_expire_shamsi"], "1405/03/01")
        # Welcome SMS sent with template 676700
        self.assertEqual(len(self.dispatched), 1)
        self.assertEqual(self.dispatched[0]["template_id"], 676700)
        self.assertEqual(self.dispatched[0]["msg_type"], "welcome")

        # Low-credit welcome SMS shows c:sms_menu button
        self.low_credit_mode = True
        self._cb("c:m_add")
        self._msg("سارا کم‌اعتبار")
        self._msg("09128889900")
        self._cb("c:m_add_g:female")
        self._cb("c:m_add_mt:8_sessions")
        self._cb("c:m_add_start_today")
        self._cb("c:m_add_dur:1")
        self._cb("c:m_add_fee_skip")
        self._cb("c:m_add_bday_skip")
        self._cb("c:m_add_confirm")
        last_msg = self.client.sent_messages[-1]
        self.assertTrue(any(b.get("callback_data") == "c:sms_menu" for b in _all_buttons(last_msg["reply_markup"])))

    def test_auto_sms_settings_stats_lists_and_retry_today(self):
        # Settings: toggles, days, hours (07:00..21:00 = 15 buttons)
        self._cb("c:as_tog:birthday")
        self._cb("c:as_tog:tuition")
        self._cb("c:as_days_menu")
        days_cbs = {b.get("callback_data") for b in _all_buttons(self.client.sent_messages[-1]["reply_markup"])}
        for d in range(4):
            self.assertIn(f"c:as_days:{d}", days_cbs)
        self._cb("c:as_days:2")
        self._cb("c:as_hour_menu")
        hour_btns = [
            b for b in _all_buttons(self.client.sent_messages[-1]["reply_markup"])
            if (b.get("callback_data") or "").startswith("c:as_hour:")
        ]
        self.assertEqual(len(hour_btns), 15)
        self.assertEqual(
            {b["callback_data"] for b in hour_btns},
            {f"c:as_hour:{h}" for h in range(7, 22)},
        )
        self._cb("c:as_hour:14")
        st = self.db.get_coach_auto_sms_settings(self.tp)
        self.assertTrue(st["birthday_enabled"])
        self.assertTrue(st["tuition_enabled"])
        self.assertEqual(st["tuition_days_ahead"], 2)
        self.assertEqual(st["send_hour_tehran"], 14)

        # Stats & lists (`soon`, `expired`, `bday`)
        today_s = jh.get_today_shamsi()
        today_g = jh.shamsi_to_gregorian(today_s)
        soon_s = jh.gregorian_to_shamsi(today_g + timedelta(days=2))
        exp_s = jh.gregorian_to_shamsi(today_g - timedelta(days=3))
        bday_s = f"1376/{today_s[5:]}"

        self.db.sync_coach_members(
            self.tp,
            [
                {
                    "sync_uid": "st_soon",
                    "first_name": "نزدیک",
                    "last_name": "انقضا",
                    "phone": "09121110001",
                    "membership_expire_shamsi": soon_s,
                    "birth_date_shamsi": bday_s,
                    "status": "active",
                    "updated_at_utc": jh.utc_now_iso(),
                },
                {
                    "sync_uid": "st_exp",
                    "first_name": "منقضی",
                    "last_name": "شده",
                    "phone": "09121110002",
                    "membership_expire_shamsi": exp_s,
                    "status": "expired",
                    "updated_at_utc": jh.utc_now_iso(),
                },
            ],
        )
        self._cb("c:m_stats")
        stats_text = self.client.sent_messages[-1]["text"]
        self.assertIn("آمار", stats_text)

        self._cb("c:m_list:soon")
        self.assertIn("نزدیک", self.client.sent_messages[-1]["text"])
        self._cb("c:m_list:expired")
        self.assertIn("منقضی", self.client.sent_messages[-1]["text"])
        self._cb("c:m_list:bday")
        self.assertIn("نزدیک", self.client.sent_messages[-1]["text"])

        # Seed a failed_low_credit item today and trigger c:sms_retry_today
        self.db.try_claim_auto_sms_dispatch(
            f"tuition:{self.tp}:st_soon:{soon_s}",
            {
                "trainer_phone": self.tp,
                "sync_uid": "st_soon",
                "member_name": "نزدیک انقضا",
                "recipient_phone": "09121110001",
                "msg_type": "tuition",
                "target_date_shamsi": today_s,
            },
        )
        self.db.update_auto_sms_dispatch_status(
            f"tuition:{self.tp}:st_soon:{soon_s}", "failed_low_credit", "کمبود اعتبار"
        )
        self._cb("c:sms_retry_today")
        self.assertTrue(any(d["recipient"] == "09121110001" for d in self.dispatched))


class TestFastApiSyncEndpoints(unittest.TestCase):
    """Tests FastAPI auth (401) & roundtrip on `/api/sync/*` and `/api/sms/auto/trigger`."""

    @classmethod
    def setUpClass(cls):
        os.environ["NEMOV_LOCAL_SQLITE"] = str(_OWN_SERVER_DB)
        import main as main_mod
        cls.main_mod = main_mod

    def setUp(self):
        self.temp_db = _make_server_db(f"api_{self._testMethodName}.db")
        self._orig_db = self.main_mod.db
        self._orig_dispatch = self.main_mod.dispatch_sms_core
        self._orig_bot = self.main_mod.telegram_bot
        self.main_mod.db = self.temp_db
        mock_bot = MagicMock()
        mock_bot.client = _MockTelegramClient(configured=False)
        self.main_mod.telegram_bot = mock_bot

        async def _fake_dispatch(_tp, _rec, **_kw):
            return {"success": True, "remaining": 9, "detail": "ok", "low_credit": False}

        self.main_mod.dispatch_sms_core = _fake_dispatch
        self.client = TestClient(self.main_mod.cloud_app)
        self.headers = {"X-API-Key": self.main_mod.PRIMARY_SECRET_API_KEY}

    def tearDown(self):
        self.main_mod.db = self._orig_db
        self.main_mod.dispatch_sms_core = self._orig_dispatch
        self.main_mod.telegram_bot = self._orig_bot

    def test_auth_401_and_authenticated_roundtrip(self):
        for ep in ("/api/sync/auto-sms-settings", "/api/sync/members", "/api/sms/auto/trigger"):
            r = self.client.post(ep, json={"trainer_phone": "09129990000"})
            self.assertEqual(r.status_code, 401, f"{ep} must reject missing X-API-Key")

        # Invalid phone -> 400
        self.assertEqual(
            self.client.post("/api/sync/members", json={"trainer_phone": "123"}, headers=self.headers).status_code,
            400,
        )

        # Settings roundtrip
        r_set = self.client.post(
            "/api/sync/auto-sms-settings",
            json={
                "trainer_phone": "09129990000",
                "settings": {
                    "trainer_name": "مربی ای‌پی‌آی",
                    "gym_name": "المپیک",
                    "welcome_enabled": True,
                    "birthday_enabled": True,
                    "tuition_enabled": True,
                    "tuition_days_ahead": 2,
                    "send_hour_tehran": 11,
                    "updated_at_utc": "2026-12-30T12:00:00Z",
                },
            },
            headers=self.headers,
        )
        self.assertEqual(r_set.status_code, 200)
        body = r_set.json()
        self.assertTrue(body["success"])
        self.assertEqual(body["settings"]["send_hour_tehran"], 11)
        self.assertEqual(body["settings"]["tuition_days_ahead"], 2)

        # Members roundtrip
        today_s = jh.get_today_shamsi()
        r_mem = self.client.post(
            "/api/sync/members",
            json={
                "trainer_phone": "09129990000",
                "members": [{
                    "sync_uid": "api_u1",
                    "first_name": "بهرام",
                    "last_name": "تست",
                    "phone": "09127771122",
                    "birth_date_shamsi": f"1374/{today_s[5:]}",
                    "membership_expire_shamsi": today_s,
                    "status": "active",
                    "updated_at_utc": jh.utc_now_iso(),
                }],
            },
            headers=self.headers,
        )
        self.assertEqual(r_mem.status_code, 200)
        self.assertEqual(r_mem.json()["stats"]["inserted"], 1)

        # Trigger auto SMS
        r_trig = self.client.post(
            "/api/sms/auto/trigger",
            json={"trainer_phone": "09129990000", "force_now": True},
            headers=self.headers,
        )
        self.assertEqual(r_trig.status_code, 200)
        tj = r_trig.json()
        self.assertTrue(tj["success"])
        self.assertEqual(tj["birthday_sent"], 1)
        self.assertEqual(tj["tuition_sent"], 1)


class TestDesktopCloudSyncAndUI(unittest.TestCase):
    """Desktop sync service (mocked HTTP), SmsService delegation, and UI layout/alignment assertions."""

    @classmethod
    def setUpClass(cls):
        db_conn.Base.metadata.create_all(bind=db_conn.engine)
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                fid = QFontDatabase.addApplicationFont(str(fp))
                if fid >= 0:
                    fams = QFontDatabase.applicationFontFamilies(fid)
                    if fams:
                        cls.app.setFont(QFont(fams[0], 10))
                        break

    def setUp(self):
        self._widgets = []
        self._clear_db()
        with db_conn.SessionLocal() as s:
            admin = User(
                username="p1_admin",
                password_hash=hash_password("pw"),
                full_name="مدیر کل",
                phone="09120000010",
                role="admin",
                is_active=True,
            )
            coach2 = User(
                username="p1_coach2",
                password_hash=hash_password("pw"),
                full_name="مربی دوم",
                phone="09120000020",
                role="coach",
                is_active=True,
            )
            s.add_all([admin, coach2])
            s.commit()
            s.refresh(admin)
            s.refresh(coach2)
            self.admin_id = admin.id
            self.coach2_id = coach2.id
            CurrentUser.set(admin)
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def tearDown(self):
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets.clear()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self._clear_db()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def _clear_db(self):
        with db_conn.SessionLocal() as s:
            for tbl in ("deleted_member_sync_queue", "health_records", "members", "system_settings", "users"):
                s.execute(text(f"DELETE FROM {tbl}"))
            s.commit()

    def test_pull_before_push_telegram_member_multitrainer_soft_delete_and_offline(self):
        today = get_today_shamsi()
        m_local = MemberService.create_member({
            "first_name": "محلی",
            "last_name": "قدیمی",
            "phone": "09121112200",
            "membership_start_shamsi": today,
            "membership_expire_shamsi": add_days_shamsi(today, 20),
            "status": "active",
            "user_id": self.admin_id,
        })
        m_del = MemberService.create_member({
            "first_name": "حذفی",
            "last_name": "سرور",
            "phone": "09121112201",
            "membership_start_shamsi": today,
            "membership_expire_shamsi": add_days_shamsi(today, 20),
            "status": "active",
            "user_id": self.coach2_id,
        })
        # Pre-set old updated_at on local member so server newer edit wins
        with db_conn.SessionLocal() as s:
            r1 = s.get(Member, m_local.id)
            r1.updated_at = datetime(2026, 12, 30, 8, 0, 0)
            r2 = s.get(Member, m_del.id)
            r2.updated_at = datetime(2026, 12, 30, 8, 0, 0)
            s.commit()

        def _fake_urlopen(req, timeout=15.0):
            body = json.loads(req.data.decode("utf-8"))
            tp = body["trainer_phone"]
            if tp == "09120000010":
                return _FakeHttpResponse({
                    "success": True,
                    "members": [
                        {
                            "sync_uid": m_local.sync_uid,
                            "first_name": "محلی",
                            "last_name": "به‌روزشده",
                            "phone": "09121112200",
                            "membership_start_shamsi": today,
                            "membership_expire_shamsi": add_days_shamsi(today, 30),
                            "status": "active",
                            "updated_at_utc": "2026-12-30T12:00:00Z",
                            "deleted_at_utc": "",
                        },
                    ],
                    "uid_remaps": {},
                })
            # coach2 gets 1 brand-new Telegram member + 1 soft-delete tombstone
            return _FakeHttpResponse({
                "success": True,
                "members": [
                    {
                        "sync_uid": "tg_new_coach2",
                        "first_name": "سارا",
                        "last_name": "تلگرام",
                        "phone": "09128887700",
                        "gender": "female",
                        "membership_start_shamsi": today,
                        "membership_expire_shamsi": add_days_shamsi(today, 30),
                        "status": "active",
                        "source": "telegram",
                        "updated_at_utc": "2026-12-30T12:05:00Z",
                        "deleted_at_utc": "",
                    },
                    {
                        "sync_uid": m_del.sync_uid,
                        "deleted_at_utc": "2026-12-30T12:05:00Z",
                        "updated_at_utc": "2026-12-30T12:05:00Z",
                    },
                ],
                "uid_remaps": {},
            })

        with (
            patch.object(SmsService, "get_trainer_phone", return_value="09120000010"),
            patch.object(SmsService, "_get_base_url", return_value="http://mock.local"),
            patch.object(SmsService, "send_welcome_sms_if_enabled") as m_welcome,
            patch("urllib.request.urlopen", side_effect=_fake_urlopen),
        ):
            res = sync_svc.sync_members()

        self.assertTrue(res["success"])
        self.assertEqual(res["pulled_new"], 1)
        self.assertEqual(res["pulled_updated"], 1)
        self.assertEqual(res["pulled_deleted"], 1)
        m_welcome.assert_not_called()

        with db_conn.SessionLocal() as s:
            upd = s.get(Member, m_local.id)
            self.assertEqual(upd.last_name, "به‌روزشده")
            self.assertIsNone(s.get(Member, m_del.id))
            # Soft delete MUST NOT enqueue DeletedMemberSync
            self.assertEqual(s.query(DeletedMemberSync).count(), 0)
            tg_m = s.query(Member).filter_by(sync_uid="tg_new_coach2").first()
            self.assertIsNotNone(tg_m)
            self.assertEqual(tg_m.user_id, self.coach2_id)
            self.assertIsNotNone(s.query(HealthRecord).filter_by(member_id=tg_m.id).first())

        # Offline graceful failure (never raises)
        with (
            patch.object(SmsService, "get_trainer_phone", return_value="09120000010"),
            patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")),
        ):
            off = sync_svc.sync_members()
        self.assertFalse(off["success"])
        self.assertTrue(off.get("offline"))

    def test_sms_service_cloud_delegation(self):
        with db_conn.SessionLocal() as s:
            s.add(SystemSetting(key="sms_cloud_sync_last_ok_utc", value="2026-12-30T10:00:00Z"))
            s.commit()

        self.assertTrue(SmsService.is_cloud_auto_sms_active())
        with patch.object(SmsService, "_get_base_url", return_value="http://mock.local"):
            rb = SmsService.check_and_send_automated_birthdays()
            rt = SmsService.check_and_send_automated_tuitions()
        self.assertFalse(rb["executed"])
        self.assertTrue(rb.get("delegated_to_cloud"))
        self.assertEqual(rb["sent_count"], 0)
        self.assertFalse(rt["executed"])
        self.assertTrue(rt.get("delegated_to_cloud"))
        self.assertEqual(rt["sent_count"], 0)

    def test_member_list_view_exact_2x2_button_alignment(self):
        mlv = MemberListView()
        self._widgets.append(mlv)
        for theme_key in ("crimson_fury", "olympic_white"):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            mlv._apply_theme_style()
            for width in (1180, 1024):
                mlv.resize(width, 680)
                mlv.show()
                for _ in range(3):
                    self.app.processEvents()
                b_sync = mlv.btn_sync_server
                b_add = mlv.btn_add_member
                b_arch = mlv.btn_bulk_archive
                b_del = mlv.btn_bulk_delete

                # Exact equal widths & 34px heights
                self.assertEqual(b_sync.height(), 34)
                self.assertEqual(b_add.height(), 34)
                self.assertEqual(b_arch.height(), 34)
                self.assertEqual(b_del.height(), 34)
                self.assertEqual(b_sync.width(), b_add.width())
                self.assertEqual(b_sync.width(), b_arch.width())
                self.assertEqual(b_sync.width(), b_del.width())

                # Exact aligned x edges (map to mlv coordinates)
                g_sync = b_sync.mapTo(mlv, b_sync.rect().topLeft())
                g_arch = b_arch.mapTo(mlv, b_arch.rect().topLeft())
                g_add = b_add.mapTo(mlv, b_add.rect().topLeft())
                g_del = b_del.mapTo(mlv, b_del.rect().topLeft())
                self.assertEqual(g_sync.x(), g_arch.x(), f"{theme_key}@{width}: sync/arch left mismatch")
                self.assertEqual(g_add.x(), g_del.x(), f"{theme_key}@{width}: add/del left mismatch")
                self.assertEqual(
                    g_sync.x() - (g_add.x() + b_add.width()),
                    g_arch.x() - (g_del.x() + b_del.width()),
                    f"{theme_key}@{width}: horizontal pair spacing mismatch",
                )
                if width == 1024:
                    # Zero horizontal overflow at 1024px so col 7 (حذف) stays 100% visible
                    self.assertEqual(
                        mlv.table.horizontalScrollBar().maximum(),
                        0,
                        f"{theme_key}@1024: unexpected horizontal scrollbar max={mlv.table.horizontalScrollBar().maximum()}",
                    )
                    self.assertGreaterEqual(mlv.table.columnWidth(7), 236)

    def test_sms_view_cloud_schedule_card_controls_and_exact_persian_text(self):
        with (
            patch("nemov.views.sms_view.MemberService.get_all_members", return_value=[]),
            patch.object(SmsBalanceThread, "start", return_value=None),
        ):
            sv = SmsView()
        self._widgets.append(sv)
        sv.resize(1180, 720)
        sv.tabs.setCurrentWidget(sv.tab_automated)
        sv.show()
        self.app.processEvents()

        self.assertEqual(sv.combo_send_hour.currentData(), "9")
        hour_data = [sv.combo_send_hour.itemData(i) for i in range(sv.combo_send_hour.count())]
        self.assertEqual(hour_data, [str(h) for h in range(7, 22)])

        tuition_days_data = [sv.combo_tuition_days.itemData(i) for i in range(sv.combo_tuition_days.count())]
        self.assertEqual(tuition_days_data, ["0", "1", "2", "3"])

        self.assertIsNotNone(sv.lbl_cloud_sync_pill)
        self.assertEqual(
            sv.lbl_cloud_sync_note.text(),
            "تغییرات شما به‌صورت خودکار با سرور و ربات تلگرام همگام‌سازی می‌شود.",
        )

        # Offline state in cardBalance must never clip "عدم اتصال به اینترنت" at 1180px
        for theme_key in ("crimson_fury", "olympic_white"):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            sv.on_balance_received({"success": False})
            self.app.processEvents()
            self.assertEqual(sv.card_balance.height(), 38)
            self.assertGreaterEqual(
                sv.lbl_balance_val.width(),
                sv.lbl_balance_val.sizeHint().width(),
                f"{theme_key}@1180: cardBalance clipped offline text ({sv.lbl_balance_val.width()} < {sv.lbl_balance_val.sizeHint().width()})",
            )

    def test_dev_source_cloud_sync_guard_blocks_unfrozen_and_allows_frozen_or_opt_in(self):
        import nemov.services.member_cloud_sync_service as sync_svc

        # 1) Default source run (not frozen, no opt-in env) -> blocked
        env_clean = {
            k: v for k, v in os.environ.items()
            if k not in ("NEMOV_ENABLE_DEV_CLOUD_SYNC", "NEMOV_TEST_DB_PATH")
        }
        with (
            patch.dict(os.environ, env_clean, clear=True),
            patch.object(sys, "frozen", False, create=True),
            patch.object(sync_svc, "_http_post_json") as mock_http,
        ):
            self.assertTrue(sync_svc.is_dev_source_cloud_sync_blocked())
            sync_svc.schedule_debounced_sync(delay_ms=10)
            worker = sync_svc.MemberCloudSyncWorker(mode="all")
            received = []
            worker.finished_signal.connect(received.append)
            worker.run()
            self.assertEqual(len(received), 1)
            self.assertFalse(received[0]["success"])
            self.assertTrue(received[0].get("skipped_dev_mode"))
            mock_http.assert_not_called()

        # 2) Explicit opt-in env -> allowed from source
        with (
            patch.dict(os.environ, {"NEMOV_ENABLE_DEV_CLOUD_SYNC": "1"}, clear=False),
            patch.object(sys, "frozen", False, create=True),
        ):
            self.assertFalse(sync_svc.is_dev_source_cloud_sync_blocked())

        # 3) Frozen production build (Nemov.exe) -> always allowed
        with (
            patch.dict(os.environ, env_clean, clear=True),
            patch.object(sys, "frozen", True, create=True),
        ):
            self.assertFalse(sync_svc.is_dev_source_cloud_sync_blocked())


if __name__ == "__main__":
    unittest.main()
