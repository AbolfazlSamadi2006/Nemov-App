"""Unit & E2E tests for Telegram Admin Bot live plan pricing control."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import db as rf_db  # noqa: E402
import telegram_bot as tg  # noqa: E402
import templates_renderer as tr  # noqa: E402
from nemov_license_server.app import service as lic_service  # noqa: E402
from nemov_license_server.app.config import Settings  # noqa: E402
from nemov_license_server.app.database import build_engine, create_session_factory, init_db, seed_default_plans  # noqa: E402
from nemov_license_server.app.models import AdminAuditLog, Plan, PlanPrice  # noqa: E402


class _FakeTelegramClient:
    def __init__(self):
        self.messages: list[dict] = []
        self.callbacks: list[dict] = []

    async def send_message(self, chat_id, text, reply_markup=None, parse_mode="HTML"):
        self.messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
        return {"ok": True, "result": {"message_id": len(self.messages)}}

    async def answer_callback_query(self, callback_query_id, text="", show_alert=False):
        self.callbacks.append({"id": callback_query_id, "text": text, "show_alert": show_alert})
        return {"ok": True}


class TestTelegramAdminPricing(unittest.TestCase):
    ADMIN_CHAT_ID = 999000111
    COACH_CHAT_ID = 888000222

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = Path(self._td.name) / "cloud_test.db"
        self.cloud_db = rf_db.DatabaseManager()
        self.cloud_db.use_pg = False
        self.cloud_db.init_and_seed()

        lic_db_path = Path(self._td.name) / "license_test.db"
        dev_key_path = Path(self._td.name) / "ed25519_dev.pem"
        self.lic_settings = Settings(
            database_url=f"sqlite:///{lic_db_path.as_posix()}",
            ed25519_private_key_b64="",
            session_secret_key="test-session-secret",
            sms_api_key="test-sms-key",
            dev_key_path=dev_key_path,
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            zibal_sandbox=True,
        )
        self.lic_engine = build_engine(self.lic_settings.database_url)
        init_db(self.lic_engine)
        self.lic_sf = create_session_factory(self.lic_engine)
        with self.lic_sf() as sess:
            seed_default_plans(sess)

        self.client = _FakeTelegramClient()
        self.bot = tg.TelegramBotService(
            db=self.cloud_db,
            s3=None,
            client=self.client,
            license_context_provider=lambda: {"settings": self.lic_settings, "session_factory": self.lic_sf},
        )
        self._admin_patch = patch.object(tg, "is_admin_chat", side_effect=lambda cid: int(cid) == self.ADMIN_CHAT_ID)
        self._admin_patch.start()

    def tearDown(self):
        self._admin_patch.stop()
        self.lic_engine.dispose()
        rf_db.LOCAL_SQLITE = self._orig_sqlite
        self._td.cleanup()

    def _run(self, coro):
        return asyncio.run(coro)

    def _cb(self, chat_id: int, data: str):
        return self._run(
            self.bot.handle_update(
                {
                    "callback_query": {
                        "id": f"cb_{chat_id}_{data}",
                        "from": {"id": chat_id, "first_name": "Tester"},
                        "message": {"chat": {"id": chat_id}, "message_id": 1},
                        "data": data,
                    }
                }
            )
        )

    def _msg(self, chat_id: int, text: str):
        return self._run(
            self.bot.handle_update(
                {
                    "message": {
                        "chat": {"id": chat_id},
                        "from": {"id": chat_id, "first_name": "Tester"},
                        "text": text,
                    }
                }
            )
        )

    def test_non_admin_is_rejected_from_pricing_controls(self):
        for cb_data in ("a:prices", "a:price:p:bronze", "a:price:e:bronze:monthly", "a:price:save"):
            res = self._cb(self.COACH_CHAT_ID, cb_data)
            self.assertTrue(res.get("denied"), f"Expected denied for {cb_data}")
        self.assertIn("دسترسی", self.client.messages[-1]["text"])

    def test_full_admin_pricing_flow_updates_db_audit_and_landing_page(self):
        # 1. Admin overview
        res = self._cb(self.ADMIN_CHAT_ID, "a:prices")
        self.assertEqual(res.get("action"), "admin_prices_overview")
        self.assertEqual(res.get("plan_count"), 3)
        overview_text = self.client.messages[-1]["text"]
        self.assertIn("برنزی", overview_text)
        self.assertIn("نقره‌ای", overview_text)
        self.assertIn("طلایی", overview_text)

        # 2. Plan period list
        res = self._cb(self.ADMIN_CHAT_ID, "a:price:p:bronze")
        self.assertEqual(res.get("action"), "admin_plan_prices")
        period_text = self.client.messages[-1]["text"]
        self.assertIn("ماهانه", period_text)
        self.assertIn("سالانه", period_text)

        # 3. Prompt for new monthly price
        res = self._cb(self.ADMIN_CHAT_ID, "a:price:e:bronze:monthly")
        self.assertEqual(res.get("action"), "admin_price_prompt")
        self.assertIn("۹۹۹,۰۰۰", self.client.messages[-1]["text"])

        # 4. Invalid inputs rejected without mutating DB
        self.assertEqual(self._msg(self.ADMIN_CHAT_ID, "سلام")["action"], "admin_price_invalid")
        self.assertEqual(self._msg(self.ADMIN_CHAT_ID, "500")["action"], "admin_price_out_of_range")

        # 5. Valid Persian digits with commas -> confirmation step
        res = self._msg(self.ADMIN_CHAT_ID, "۱,۱۵۰,۰۰۰ تومان")
        self.assertEqual(res.get("action"), "admin_price_confirm_prompt")
        self.assertEqual(res.get("new_price"), 1_150_000)
        confirm_text = self.client.messages[-1]["text"]
        self.assertIn("۹۹۹,۰۰۰", confirm_text)
        self.assertIn("۱,۱۵۰,۰۰۰", confirm_text)

        # 6. Confirm & save -> updates DB + AdminAudit + landing SSR output immediately
        res = self._cb(self.ADMIN_CHAT_ID, "a:price:save")
        self.assertEqual(res.get("action"), "admin_price_saved")
        self.assertEqual(res.get("old_price"), 999_000)
        self.assertEqual(res.get("new_price"), 1_150_000)
        self.assertIn("سایت اصلی", self.client.messages[-1]["text"])

        with self.lic_sf() as sess:
            bronze = sess.scalar(select(Plan).where(Plan.code == "bronze"))
            monthly = sess.scalar(
                select(PlanPrice).where(PlanPrice.plan_id == bronze.id, PlanPrice.period_code == "monthly")
            )
            self.assertEqual(monthly.price_toman, 1_150_000)

            audit = sess.scalar(select(AdminAuditLog).where(AdminAuditLog.action == "update_plan_price"))
            self.assertIsNotNone(audit)
            self.assertEqual(audit.target_id, "bronze:monthly")
            self.assertIn(str(self.ADMIN_CHAT_ID), audit.admin_actor)

            live_catalog = lic_service.get_plans_catalog(sess)

        landing_html = tr.render_landing_page(live_plans=live_catalog)
        self.assertIn('id="lp-price-bronze">۱,۱۵۰,۰۰۰<', landing_html)
        self.assertIn('"price": 1150000', landing_html)

    def test_save_without_pending_state_is_safe(self):
        res = self._cb(self.ADMIN_CHAT_ID, "a:price:save")
        self.assertEqual(res.get("action"), "admin_price_no_pending")

    def test_main_get_live_license_plans_fallback_real_db(self):
        """Verifies main._get_live_license_plans() fallback imports & reads real license DB unmocked."""
        import importlib

        orig_main = sys.modules.get("main")
        orig_sys_path = list(sys.path)
        expected_main = (RUNFLARE_DIR / "main.py").resolve()
        orig_file = (
            Path(getattr(orig_main, "__file__", "") or "").resolve()
            if orig_main is not None and getattr(orig_main, "__file__", None)
            else None
        )
        reloaded = False
        orig_sf = None
        rf_main = None
        orig_bot_ctx = self.bot._get_license_ctx
        try:
            if orig_main is None or orig_file != expected_main:
                runflare_str = str(RUNFLARE_DIR)
                if runflare_str in sys.path:
                    sys.path.remove(runflare_str)
                sys.path.insert(0, runflare_str)
                sys.modules.pop("main", None)
                rf_main = importlib.import_module("main")
                reloaded = True
            else:
                rf_main = orig_main

            orig_sf = rf_main._cached_license_session_factory
            rf_main._cached_license_session_factory = None
            with patch.object(rf_main.telegram_bot, "_get_license_ctx", side_effect=RuntimeError("no router")), \
                 patch("nemov_license_server.app.config.load_settings", return_value=self.lic_settings):
                plans = rf_main._get_live_license_plans()
                self.assertIsInstance(plans, list)
                self.assertGreaterEqual(len(plans), 3)
                codes = {p["code"] for p in plans}
                self.assertTrue({"bronze", "silver", "gold"}.issubset(codes))
        finally:
            if rf_main is not None:
                if rf_main._cached_license_session_factory is not None:
                    bind = rf_main._cached_license_session_factory.kw.get("bind")
                    if bind is not None:
                        bind.dispose()
                rf_main._cached_license_session_factory = orig_sf
            if reloaded:
                if orig_main is not None:
                    sys.modules["main"] = orig_main
                else:
                    sys.modules.pop("main", None)
            sys.path[:] = orig_sys_path
            self.bot._get_license_ctx = orig_bot_ctx


if __name__ == "__main__":
    unittest.main()
