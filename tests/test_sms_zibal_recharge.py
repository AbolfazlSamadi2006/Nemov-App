"""Comprehensive tests for Zibal SMS package recharge, idempotency, admin sync,
all-plan sms_panel enablement, SmsService HTTP helpers, and SmsRechargeDialog UI."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime, timedelta, timezone
import importlib
import io
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error

from fastapi.testclient import TestClient
from PyQt6.QtCore import QPropertyAnimation
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import config
from nemov.auth.authentication import CurrentUser
from nemov.models.database_models import User
from nemov.services.license_service import LicenseService, get_machine_hwid_and_hash
from nemov.services.sms_service import SmsService
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.sms_recharge_dialog import SmsRechargeDialog
from nemov.views.main_window import MainWindow
from nemov.views.sms_view import SmsView
from nemov_license_server.app.config import DEFAULT_PLAN_SEEDS
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.database import seed_default_plans
from nemov_license_server.app.models import Base as LicBase, Plan, PlanPrice


class FakeZibalClient:
    """Configurable in-memory double matching ZibalClient's contract."""

    def __init__(self):
        self.seq = 0
        self.requests: list[dict] = []
        self.verifies: list[dict] = []
        self.inquiries: list[str] = []
        self.request_result: tuple[bool, str, str, str] | None = None
        self.verify_result: dict = {"ok": True, "code": 100, "ref_id": "REF-ZIBAL-8899", "card_pan": "6037-99**-****-1234", "message": "Verified"}
        self.inquiry_result: dict = {"ok": False, "paid": False, "verified": False}

    def request_payment(
        self,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str = "",
        email: str = "",
    ) -> tuple[bool, str, str, str]:
        self.seq += 1
        self.requests.append({
            "amount_rial": amount_rial,
            "callback_url": callback_url,
            "description": description,
            "mobile": mobile,
        })
        if self.request_result is not None:
            return self.request_result
        track_id = f"70000{self.seq}"
        return True, track_id, f"https://gateway.zibal.ir/start/{track_id}", ""

    def verify_payment(self, track_id: str, amount_rial: int) -> dict:
        self.verifies.append({"track_id": track_id, "amount_rial": amount_rial})
        return dict(self.verify_result)

    def inquiry_payment(self, track_id: str) -> dict:
        self.inquiries.append(track_id)
        return dict(self.inquiry_result)


class _MockHttpResponse:
    def __init__(self, payload: dict):
        self._bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._bytes

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class CloudSmsZibalRechargeBackendTest(unittest.TestCase):
    """Tests Runflare cloud backend SMS recharge creation, callback, idempotency, status, and admin sync."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_sms_zibal_"))
        self.srv_root = str(config.BASE_DIR / "nemov_cloud_server" / "runflare_app")
        self._added_path = False
        if self.srv_root not in sys.path:
            sys.path.insert(0, self.srv_root)
            self._added_path = True

        self._prev_sqlite = os.environ.get("NEMOV_LOCAL_SQLITE")
        self._prev_s3 = os.environ.get("S3_LOCAL_FALLBACK_DIR")
        os.environ["NEMOV_LOCAL_SQLITE"] = str(self.tmp_dir / "cloud.db")
        os.environ["S3_LOCAL_FALLBACK_DIR"] = str(self.tmp_dir / "s3")

        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)

        self.cloud_main = importlib.import_module("main")
        self.cloud_main.db.safe_init_and_seed()
        self.fake_zibal = FakeZibalClient()
        self.api_key = self.cloud_main.PRIMARY_SECRET_API_KEY
        self.client = TestClient(self.cloud_main.cloud_app)

    def tearDown(self):
        if self._prev_sqlite is None:
            os.environ.pop("NEMOV_LOCAL_SQLITE", None)
        else:
            os.environ["NEMOV_LOCAL_SQLITE"] = self._prev_sqlite
        if self._prev_s3 is None:
            os.environ.pop("S3_LOCAL_FALLBACK_DIR", None)
        else:
            os.environ["S3_LOCAL_FALLBACK_DIR"] = self._prev_s3
        if self._added_path and self.srv_root in sys.path:
            sys.path.remove(self.srv_root)
        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _headers(self) -> dict:
        return {"X-API-Key": self.api_key}

    def _create_order(self, phone: str = "09123456789", sms_count: int = 100, **extra) -> dict:
        payload = {"phone": phone, "sms_count": sms_count, **extra}
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            r = self.client.post("/api/sms/recharge/create", headers=self._headers(), json=payload)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_01_create_order_auth_validation_and_server_side_pricing(self):
        # Missing/wrong API key -> 401
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            r_unauth = self.client.post("/api/sms/recharge/create", json={"phone": "09123456789", "sms_count": 100})
            self.assertEqual(r_unauth.status_code, 401)

            # Invalid counts: 49, 0, -5, 1001, float, bool, "abc", None
            for bad_count in (49, 0, -5, 1001, 100.5, True, False, "abc", None):
                r_bad = self.client.post(
                    "/api/sms/recharge/create",
                    headers=self._headers(),
                    json={"phone": "09123456789", "sms_count": bad_count},
                )
                self.assertEqual(r_bad.status_code, 400, f"Expected 400 for sms_count={bad_count!r}, got {r_bad.status_code}")

            # Invalid phone numbers
            for bad_phone in ("", "123", "02144556677", "091234567"):
                r_bp = self.client.post(
                    "/api/sms/recharge/create",
                    headers=self._headers(),
                    json={"phone": bad_phone, "sms_count": 100},
                )
                self.assertEqual(r_bp.status_code, 400, f"Expected 400 for phone={bad_phone!r}")

            # Valid boundary & arbitrary counts (including client-supplied spoofed price fields!)
            for valid_count in (50, 73, 999, 1000):
                res = self._create_order(
                    phone="۰۹۱۲۳۴۵۶۷۸۹",
                    sms_count=valid_count,
                    trainer_name="مربی علی",
                    amount_toman=1,
                    amount_rial=10,
                    unit_price_toman=1,
                    price=1,
                )
                expected_toman = valid_count * 300
                expected_rial = valid_count * 3000
                self.assertTrue(res["success"])
                self.assertEqual(res["sms_count"], valid_count)
                self.assertEqual(res["unit_price_toman"], 300)
                self.assertEqual(res["amount_toman"], expected_toman)
                self.assertEqual(res["amount_rial"], expected_rial)
                self.assertEqual(self.fake_zibal.requests[-1]["amount_rial"], expected_rial)
                self.assertEqual(self.fake_zibal.requests[-1]["mobile"], "09123456789")
                self.assertTrue(res["payment_url"].startswith("https://gateway.zibal.ir/start/"))

            # Zibal gateway failure -> 502 with Persian detail
            self.fake_zibal.request_result = (False, "", "", "عدم ارتباط با زیبال")
            r_502 = self.client.post(
                "/api/sms/recharge/create",
                headers=self._headers(),
                json={"phone": "09123456789", "sms_count": 100},
            )
            self.assertEqual(r_502.status_code, 502)
            self.assertIn("زیبال", r_502.json()["detail"])

    def test_02_callback_verify_idempotency_failure_and_inquiry_recovery(self):
        # Unknown trackId -> 404 HTML receipt
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            r_404 = self.client.get("/sms/payment/callback?trackId=99999999")
        self.assertEqual(r_404.status_code, 404)
        self.assertIn("dir=\"rtl\"", r_404.text)

        # Successful callback credits atomically & calling TWICE is 100% idempotent
        order = self._create_order(phone="09121112233", sms_count=250, trainer_name="سهراب مربی")
        track_id = order["track_id"]

        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            cb1 = self.client.get(f"/sms/payment/callback?trackId={track_id}&success=1&status=2")
            cb2 = self.client.get(f"/sms/payment/callback?trackId={track_id}&success=1&status=2")

        self.assertEqual(cb1.status_code, 200)
        self.assertEqual(cb2.status_code, 200)
        self.assertIn("REF-ZIBAL-8899", cb1.text)
        self.assertIn("REF-ZIBAL-8899", cb2.text)
        self.assertIn("dir=\"rtl\"", cb1.text)
        self.assertEqual(len(self.fake_zibal.verifies), 1)

        acc = self.cloud_main.db.get_sms_account("09121112233")
        self.assertIsNotNone(acc)
        self.assertEqual(int(acc["remaining"]), 250)
        self.assertEqual(int(acc["total_credited"]), 250)

        # Atomic DB call repeated directly also refuses double credit
        credited_again, bal_after, _ = self.cloud_main.db.mark_sms_recharge_paid_atomic(
            order["order_id"], "REF-DUP", "", "2026-12-23T18:00:00Z", "1405/10/02"
        )
        self.assertFalse(credited_again)
        self.assertEqual(bal_after, 250)

        # Failed payment marks failed & does NOT credit
        order_fail = self._create_order(phone="09124445566", sms_count=100, trainer_name="مربی لغو")
        self.fake_zibal.verify_result = {"ok": False, "code": 202, "message": "Cancelled by user"}
        self.fake_zibal.inquiry_result = {"ok": False, "paid": False}
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            cb_fail = self.client.get(f"/sms/payment/callback?trackId={order_fail['track_id']}&success=0&status=3")
        self.assertEqual(cb_fail.status_code, 200)
        self.assertIn("۷۲", cb_fail.text)
        stored_fail = self.cloud_main.db.get_sms_recharge_order(order_id=order_fail["order_id"])
        self.assertEqual(stored_fail["status"], "failed")
        self.assertEqual(int(stored_fail["credited"]), 0)
        self.assertIsNone(self.cloud_main.db.get_sms_account("09124445566"))

        # Inquiry fallback recovers when verify_payment fails & amount matches
        order_rec = self._create_order(phone="09127778899", sms_count=73, trainer_name="مربی بازیابی")
        self.fake_zibal.verify_result = {"ok": False, "code": -1, "message": "timeout"}
        self.fake_zibal.inquiry_result = {
            "ok": True,
            "paid": True,
            "verified": True,
            "amount": 73 * 3000,
            "ref_id": "REF-INQ-REC-73",
            "card_pan": "6219-86**-****-4321",
        }
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            cb_rec = self.client.get(f"/sms/payment/callback?trackId={order_rec['track_id']}&success=1&status=2")
        self.assertEqual(cb_rec.status_code, 200)
        self.assertIn("REF-INQ-REC-73", cb_rec.text)
        self.assertEqual(int(self.cloud_main.db.get_sms_account("09127778899")["remaining"]), 73)

        # Inquiry with mismatched amount MUST NOT credit
        order_mis = self._create_order(phone="09129990011", sms_count=100, trainer_name="مربی نامعتبر")
        self.fake_zibal.inquiry_result = {
            "ok": True,
            "paid": True,
            "verified": True,
            "amount": 500,  # Wrong amount!
            "ref_id": "REF-WRONG-AMT",
        }
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            cb_mis = self.client.get(f"/sms/payment/callback?trackId={order_mis['track_id']}&success=1&status=2")
        self.assertEqual(cb_mis.status_code, 200)
        self.assertIsNone(self.cloud_main.db.get_sms_account("09129990011"))

    def test_03_status_endpoint_and_inquiry_auto_recovery_credits_once(self):
        # Auth & 404
        self.assertEqual(self.client.get("/api/sms/recharge/status?order_id=sms_missing").status_code, 401)
        self.assertEqual(
            self.client.get("/api/sms/recharge/status?order_id=sms_missing", headers=self._headers()).status_code,
            404,
        )

        order = self._create_order(phone="09125556677", sms_count=150, trainer_name="مربی وضعیت")
        self.fake_zibal.inquiry_result = {"ok": False, "paid": False}
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            r_pend = self.client.get(
                f"/api/sms/recharge/status?order_id={order['order_id']}",
                headers=self._headers(),
            )
        self.assertEqual(r_pend.status_code, 200)
        self.assertEqual(r_pend.json()["status"], "pending")
        self.assertEqual(r_pend.json()["credited"], 0)

        # Auto-recover via inquiry + verify_payment when verified=False
        self.fake_zibal.inquiry_result = {
            "ok": True,
            "paid": True,
            "verified": False,
            "amount": 150 * 3000,
            "ref_id": "",
        }
        self.fake_zibal.verify_result = {"ok": True, "ref_id": "REF-STATUS-150", "card_pan": "5022-29**-****-9988"}
        with patch.object(self.cloud_main, "_get_zibal_client", return_value=self.fake_zibal):
            r_paid1 = self.client.get(
                f"/api/sms/recharge/status?order_id={order['order_id']}",
                headers=self._headers(),
            )
            r_paid2 = self.client.get(
                f"/api/sms/recharge/status?order_id={order['order_id']}",
                headers=self._headers(),
            )

        self.assertEqual(r_paid1.status_code, 200)
        self.assertEqual(r_paid1.json()["status"], "paid")
        self.assertEqual(r_paid1.json()["credited"], 1)
        self.assertEqual(r_paid1.json()["ref_id"], "REF-STATUS-150")
        self.assertEqual(r_paid1.json()["new_balance"], 150)

        self.assertEqual(r_paid2.status_code, 200)
        self.assertEqual(r_paid2.json()["new_balance"], 150)
        self.assertEqual(int(self.cloud_main.db.get_sms_account("09125556677")["remaining"]), 150)

    def test_04_admin_api_summary_auth_and_dashboard_messages_table(self):
        # Unauthorized -> 401
        self.assertEqual(self.client.get("/api/admin/sms/recharges").status_code, 401)

        o1 = self._create_order(phone="09121000001", sms_count=100, trainer_name="مربی اول <script>x</script>")
        o2 = self._create_order(phone="09121000002", sms_count=200, trainer_name="مربی دوم")
        o3 = self._create_order(phone="09121000003", sms_count=50, trainer_name="مربی ناموفق")

        self.cloud_main.db.mark_sms_recharge_paid_atomic(o1["order_id"], "REF-ADM-1", "", "2026-12-23T18:01:00Z", "1405/10/02 21:31")
        self.cloud_main.db.mark_sms_recharge_paid_atomic(o2["order_id"], "REF-ADM-2", "", "2026-12-23T18:02:00Z", "1405/10/02 21:32")
        self.cloud_main.db.mark_sms_recharge_failed(o3["order_id"], "failed")

        r_adm = self.client.get("/api/admin/sms/recharges", headers=self._headers())
        self.assertEqual(r_adm.status_code, 200)
        data = r_adm.json()
        self.assertTrue(data["success"])
        self.assertEqual(len(data["items"]), 3)
        self.assertEqual(data["summary"], {
            "paid_count": 2,
            "total_sms_sold": 300,
            "total_revenue_toman": 90_000,
        })

        # Filtering by status & phone
        r_paid = self.client.get("/api/admin/sms/recharges?status=paid&phone=09121000002", headers=self._headers())
        self.assertEqual(r_paid.status_code, 200)
        self.assertEqual(len(r_paid.json()["items"]), 1)
        self.assertEqual(r_paid.json()["items"][0]["ref_id"], "REF-ADM-2")

        # Dashboard session cookie auth + rendered table + XSS escaping in smsRechargesTable
        self.client.cookies.set(self.cloud_main.AUTH_COOKIE_NAME, self.cloud_main.AUTH_SECRET_TOKEN)
        r_dash = self.client.get("/dashboard?tab=messages")
        self.assertEqual(r_dash.status_code, 200)
        self.assertIn("تاریخچه خریدهای آنلاین بسته‌ی پیامکی", r_dash.text)
        m_tbl = re.search(r'<table id="smsRechargesTable">.*?</table>', r_dash.text, flags=re.S)
        self.assertIsNotNone(m_tbl, "smsRechargesTable not found in /dashboard?tab=messages")
        recharges_html = m_tbl.group(0)
        self.assertIn("REF-ADM-1", recharges_html)
        self.assertIn("REF-ADM-2", recharges_html)
        self.assertNotIn("<script>x</script>", recharges_html)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", recharges_html)

        # Admin cookie also authorizes JSON endpoint
        r_adm_cookie = self.client.get("/api/admin/sms/recharges")
        self.assertEqual(r_adm_cookie.status_code, 200)

    def test_05_dashboard_xss_escape_js_and_data_attrs_regression(self):
        import templates_renderer as tr

        payload = '<script>alert("x")</script>" onclick="alert(1)&\'\\\r\n\u2028\u2029'
        escaped = tr.escape_js(payload)
        for forbidden in ("<", ">", '"', "'", "&", "\r", "\n", "\u2028", "\u2029"):
            self.assertNotIn(forbidden, escaped, f"Unescaped {forbidden!r} in escape_js output: {escaped!r}")
        for expected in ("\\u003c", "\\u003e", "\\u0022", "\\u0027", "\\u0026", "\\u2028", "\\u2029", "\\n", "\\\\"):
            self.assertIn(expected, escaped)

        evil_name = '<script>alert("x")</script>" onclick="alert(1)'
        order = self._create_order(phone="09128887766", sms_count=50, trainer_name=evil_name)
        self.cloud_main.db.mark_sms_recharge_paid_atomic(
            order["order_id"], "REF-XSS-1", "", "2026-12-23T18:10:00Z", "1405/10/02 21:40"
        )
        self.client.cookies.set(self.cloud_main.AUTH_COOKIE_NAME, self.cloud_main.AUTH_SECRET_TOKEN)
        r_dash = self.client.get("/dashboard?tab=messages")
        self.assertEqual(r_dash.status_code, 200)
        html_body = r_dash.text

        # Neither smsTable nor smsRechargesTable nor anywhere on the page may contain raw injected script/attribute
        self.assertNotIn('<script>alert("x")</script>', html_body)
        self.assertNotIn('onclick="alert(1)', html_body)
        self.assertNotIn('onclick="quickFillRecharge(', html_body)

        for table_id in ("smsTable", "smsRechargesTable"):
            m = re.search(rf'<table id="{table_id}">.*?</table>', html_body, flags=re.S)
            self.assertIsNotNone(m, f"{table_id} missing from /dashboard?tab=messages")
            tbl_html = m.group(0)
            self.assertNotIn("<script>alert", tbl_html)
            self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", tbl_html)

        # Verify delegated quick-recharge attributes & listener preserved
        self.assertIn("data-quick-recharge-phone=", html_body)
        self.assertIn("data-quick-recharge-name=", html_body)
        self.assertIn("quickFillRecharge", html_body)


class SeedDefaultPlansMigrationTest(unittest.TestCase):
    """Verifies idempotent migration enables sms_panel without overwriting admin-edited prices."""

    def test_seed_default_plans_enables_sms_panel_preserves_prices(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_plan_mig_"))
        engine = create_engine(f"sqlite:///{tmp_dir / 'lic.db'}", connect_args={"check_same_thread": False})
        try:
            LicBase.metadata.create_all(engine)
            Session = sessionmaker(bind=engine)
            with Session() as sess:
                # Seed legacy bronze/silver rows where sms_panel was False and admin edited prices
                bronze_legacy_feats = {"athletes_management": True, "cloud_sync_latest": True, "sms_panel": False}
                silver_legacy_feats = {"athletes_management": True, "accounting": True, "sms_panel": False}
                p_b = Plan(
                    code="bronze",
                    title_fa="برنزی سفارشی",
                    description_fa="legacy",
                    star_color="bronze",
                    max_devices=1,
                    sort_order=1,
                    features_json=json.dumps(bronze_legacy_feats),
                    is_active=True,
                )
                p_s = Plan(
                    code="silver",
                    title_fa="نقره‌ای سفارشی",
                    description_fa="legacy",
                    star_color="silver",
                    max_devices=2,
                    sort_order=2,
                    features_json=json.dumps(silver_legacy_feats),
                    is_active=True,
                )
                sess.add_all([p_b, p_s])
                sess.flush()
                sess.add(PlanPrice(plan_id=p_b.id, period_code="monthly", title_fa="یک ماهه", duration_days=30, price_toman=1_234_000, discount_percent=15))
                sess.add(PlanPrice(plan_id=p_s.id, period_code="monthly", title_fa="یک ماهه", duration_days=30, price_toman=2_345_000, discount_percent=20))
                sess.commit()

                # Run seed twice for idempotency
                seed_default_plans(sess)
                seed_default_plans(sess)

                b_after = sess.scalar(select(Plan).where(Plan.code == "bronze"))
                s_after = sess.scalar(select(Plan).where(Plan.code == "silver"))
                g_after = sess.scalar(select(Plan).where(Plan.code == "gold"))

                self.assertTrue(json.loads(b_after.features_json)["sms_panel"])
                self.assertTrue(json.loads(s_after.features_json)["sms_panel"])
                self.assertTrue(json.loads(g_after.features_json)["sms_panel"])
                self.assertEqual(b_after.title_fa, "برنزی سفارشی")

                b_price = sess.scalar(select(PlanPrice).where(PlanPrice.plan_id == b_after.id, PlanPrice.period_code == "monthly"))
                s_price = sess.scalar(select(PlanPrice).where(PlanPrice.plan_id == s_after.id, PlanPrice.period_code == "monthly"))
                self.assertEqual(b_price.price_toman, 1_234_000)
                self.assertEqual(b_price.discount_percent, 15)
                self.assertEqual(s_price.price_toman, 2_345_000)
                self.assertEqual(s_price.discount_percent, 20)
        finally:
            engine.dispose()
            shutil.rmtree(tmp_dir, ignore_errors=True)


class DesktopSmsServiceAndDialogTest(unittest.TestCase):
    """Tests SmsService recharge HTTP clients, SmsRechargeDialog physics/UI, SmsView integration & MainWindow gating."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._svg_patch = patch.object(ThemeManager, "update_svg_arrows", return_value=None)
        self._svg_patch.start()
        ThemeManager.apply_theme("crimson_fury", self.app)

    def tearDown(self):
        self._svg_patch.stop()
        CurrentUser.logout()
        LicenseService.reset_instance()

    def test_01_sms_service_create_and_status_methods(self):
        # Local guards
        self.assertFalse(SmsService.create_recharge_order(49, trainer_phone="09123456789")["success"])
        self.assertFalse(SmsService.create_recharge_order(1001, trainer_phone="09123456789")["success"])
        self.assertFalse(SmsService.create_recharge_order(True, trainer_phone="09123456789")["success"])
        self.assertFalse(SmsService.create_recharge_order(100.5, trainer_phone="09123456789")["success"])
        with patch.object(SmsService, "get_trainer_phone", return_value=""), \
             patch("urllib.request.urlopen", side_effect=AssertionError("Should not make HTTP call when phone is missing")):
            self.assertFalse(SmsService.create_recharge_order(100, trainer_phone="")["success"])
        self.assertFalse(SmsService.check_recharge_status("")["success"])

        # Mocked HTTP create success
        captured = {}

        def _fake_urlopen_create(req, timeout=15):
            captured["url"] = req.full_url
            captured["api_key"] = req.get_header("X-api-key")
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return _MockHttpResponse({
                "success": True,
                "order_id": "sms_abc123",
                "track_id": "777888",
                "payment_url": "https://gateway.zibal.ir/start/777888",
                "sms_count": 250,
                "amount_toman": 75000,
            })

        with patch("urllib.request.urlopen", side_effect=_fake_urlopen_create), \
             patch.object(SmsService, "get_trainer_name", return_value="مربی تست"), \
             patch.object(SmsService, "get_gym_name", return_value="نِمو"):
            res = SmsService.create_recharge_order(250, trainer_phone="۰۹۱۲۳۴۵۶۷۸۹")

        self.assertTrue(res["success"])
        self.assertEqual(res["order_id"], "sms_abc123")
        self.assertTrue(captured["url"].endswith("/api/sms/recharge/create"))
        self.assertEqual(captured["api_key"], SmsService._get_api_key())
        self.assertEqual(captured["body"]["phone"], "09123456789")
        self.assertEqual(captured["body"]["sms_count"], 250)

        # Mocked HTTP status success
        with patch("urllib.request.urlopen", return_value=_MockHttpResponse({
            "success": True,
            "order_id": "sms_abc123",
            "status": "paid",
            "credited": 1,
            "ref_id": "REF-99",
            "new_balance": 250,
        })):
            st = SmsService.check_recharge_status("sms_abc123")
        self.assertTrue(st["success"])
        self.assertEqual(st["status"], "paid")
        self.assertEqual(st["new_balance"], 250)

        # HTTPError with JSON detail
        err_json = urllib.error.HTTPError(
            "http://example.com", 400, "Bad Request", {}, io.BytesIO(json.dumps({"detail": "تعداد نامعتبر است"}).encode("utf-8"))
        )
        with patch("urllib.request.urlopen", side_effect=err_json):
            r_err = SmsService.create_recharge_order(100, trainer_phone="09123456789")
        self.assertFalse(r_err["success"])
        self.assertEqual(r_err["detail"], "تعداد نامعتبر است")

        # Network error fallback
        with patch("urllib.request.urlopen", side_effect=OSError("network down")):
            r_net = SmsService.check_recharge_status("sms_abc123")
        self.assertFalse(r_net["success"])
        self.assertIn("اتصال", r_net["detail"])

    def test_02_recharge_dialog_states_bounce_validation_and_content(self):
        dlg = SmsRechargeDialog(current_balance=120)
        try:
            # Default valid state
            self.assertTrue(dlg.is_valid)
            self.assertEqual(dlg.current_count, 100)
            self.assertEqual(dlg.slider.minimum(), 50)
            self.assertEqual(dlg.slider.maximum(), 1000)
            self.assertIn("۱,۰۰۰", dlg.lbl_helper.text())
            self.assertIn("۳۰۰", dlg.lbl_price_formula.text())
            self.assertTrue(dlg.btn_pay.isEnabled())
            self.assertEqual(set(dlg.chip_buttons.keys()), {50, 100, 250, 500, 1000})

            # Quick chip click
            dlg.chip_buttons[500].click()
            self.assertTrue(dlg.is_valid)
            self.assertEqual(dlg.current_count, 500)
            self.assertEqual(dlg.target_price, 500 * 300)

            # Manual typing English 73 + step snap to multiples of 50
            dlg.txt_count.setText("73")
            self.assertTrue(dlg.is_valid)
            self.assertEqual(dlg.current_count, 73)
            self.assertIn("۷۳", dlg.lbl_top_badge.text())
            self.assertEqual(dlg.target_price, 73 * 300)
            self.assertIn("۱۹۳", dlg.lbl_balance_preview.text())  # 120 + 73
            self.assertTrue(dlg.btn_pay.isEnabled())

            dlg.btn_plus.click()
            self.assertEqual(dlg.current_count, 100)
            dlg.txt_count.setText("73")
            dlg.btn_minus.click()
            self.assertEqual(dlg.current_count, 50)

            # Manual typing Persian ۹۹۹
            dlg.txt_count.setText("۹۹۹")
            self.assertTrue(dlg.is_valid)
            self.assertEqual(dlg.current_count, 999)
            self.assertIn("۹۹۹", dlg.lbl_top_badge.text())
            self.assertEqual(dlg.target_price, 999 * 300)  # 299,700
            dlg.price_anim.stop()
            dlg._on_price_anim_finished()
            self.assertIn("۲۹۹,۷۰۰", dlg.lbl_price.text())
            self.assertIn("۱,۱۱۹", dlg.lbl_balance_preview.text())  # 120 + 999
            self.assertTrue(dlg.btn_pay.isEnabled())

            # Typing 1500 (> 1000) triggers exact damped bounce keyframes & red invalid UI without wiping input
            dlg.txt_count.setText("1500")
            self.assertFalse(dlg.is_valid)
            self.assertFalse(dlg.btn_pay.isEnabled())
            self.assertEqual(dlg.txt_count.text(), "1500")
            self.assertIn("✕", dlg.lbl_top_badge.text())
            self.assertIn("۱,۵۰۰", dlg.lbl_top_badge.text())
            self.assertIn("۱,۰۰۰", dlg.lbl_helper.text())
            keyframes = [
                dlg.bounce_anim.animationAt(i).endValue()
                for i in range(dlg.bounce_anim.animationCount())
                if isinstance(dlg.bounce_anim.animationAt(i), QPropertyAnimation)
            ]
            self.assertEqual(keyframes, [1000, 900, 1000, 950, 1000, 975, 1000])
            # Verify red styling on badge & helper
            pal = ThemeManager.get_current_palette()
            _, r_fg, _, _ = ThemeManager.get_tone_colors("rose", pal)
            self.assertIn(r_fg.lower(), dlg.lbl_top_badge.styleSheet().lower())
            self.assertIn(r_fg.lower(), dlg.lbl_helper.styleSheet().lower())

            # Typing 9 (< 50) does NOT wipe input (user can finish typing 99)
            dlg.txt_count.setText("9")
            self.assertEqual(dlg.txt_count.text(), "9")
            self.assertFalse(dlg.is_valid)
            self.assertFalse(dlg.btn_pay.isEnabled())
            self.assertIn("✕", dlg.lbl_top_badge.text())
            self.assertIn("۵۰", dlg.lbl_helper.text())

            # Finish typing 99 -> recovers cleanly
            dlg.txt_count.setText("99")
            self.assertTrue(dlg.is_valid)
            self.assertEqual(dlg.current_count, 99)
            self.assertTrue(dlg.btn_pay.isEnabled())

            # Non-numeric / empty invalid without crashing
            dlg.txt_count.setText("abc")
            self.assertFalse(dlg.is_valid)
            self.assertFalse(dlg.btn_pay.isEnabled())

            # Verify no card-to-card instructions or 16-digit bank card numbers; Telegram @AqaSamadi present
            all_text = " ".join(lbl.text() for lbl in dlg.findChildren(QLabel))
            self.assertNotIn("کارت به کارت", all_text)
            self.assertNotIn("کارت‌به‌کارت", all_text)
            self.assertNotIn("شماره کارت", all_text)
            self.assertIsNone(re.search(r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b", all_text))
            self.assertIn("@AqaSamadi", all_text)

            # Page 2 receipt & signal emission (emits once)
            emitted = []
            dlg.recharged_signal.connect(emitted.append)
            dlg._current_order = {"order_id": "sms_test", "track_id": "TRK-1", "sms_count": 100, "amount_toman": 30000}
            dlg._show_success_receipt({
                "ref_id": "REF-UI-100",
                "track_id": "TRK-1",
                "sms_count": 100,
                "amount_toman": 30000,
                "new_balance": 220,
                "paid_at_shamsi": "1405/10/02 21:40",
            })
            self.assertEqual(dlg.stack.currentIndex(), 2)
            self.assertEqual(dlg.lbl_rc_ref_id.text(), "REF-UI-100")
            self.assertEqual(emitted, [220])
        finally:
            dlg.close()

    def test_03_sms_view_opens_new_dialog_and_mainwindow_allows_bronze_silver(self):
        with patch("nemov.views.sms_view.SmsView.refresh_balance", return_value=None):
            view = SmsView()
        try:
            view._balance_data = {"remaining": 45, "total_credited": 100}
            with patch("nemov.views.components.sms_recharge_dialog.SmsRechargeDialog.exec", return_value=0) as mock_exec, \
                 patch("nemov.views.sms_view.RechargeInfoDialog.exec", return_value=0) as mock_old:
                view.show_recharge_dialog()
                self.assertEqual(mock_exec.call_count, 1)
                self.assertEqual(mock_old.call_count, 0)
        finally:
            view.close()

        # Verify MainWindow permits Bronze & Silver to open SMS page without blocking dialog
        key_mgr = Ed25519KeyManager.generate()
        _, local_hash = get_machine_hwid_and_hash()
        now = datetime.now(timezone.utc)
        tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_mw_sms_"))
        try:
            for plan_code in ("bronze", "silver"):
                LicenseService.reset_instance()
                seed = next(p for p in DEFAULT_PLAN_SEEDS if p["code"] == plan_code)
                self.assertTrue(seed["features"]["sms_panel"])
                tok = key_mgr.sign_license_payload({
                    "v": 1,
                    "account_id": 1,
                    "phone": "09123456789",
                    "full_name": "مربی",
                    "device_id": 1,
                    "hwid_hash": local_hash,
                    "device_name": "PC",
                    "subscription_id": 1,
                    "state": "active",
                    "plan_code": plan_code,
                    "plan_title_fa": seed["title_fa"],
                    "star_color": seed["star_color"],
                    "period_code": "monthly",
                    "max_devices": seed["max_devices"],
                    "is_read_only": False,
                    "starts_at": (now - timedelta(days=1)).isoformat(),
                    "expires_at": (now + timedelta(days=20)).isoformat(),
                    "grace_until": (now + timedelta(days=21)).isoformat(),
                    "server_time": now.isoformat(),
                    "features": seed["features"],
                })
                svc = LicenseService(
                    server_url="http://127.0.0.1:9",
                    public_key_b64=key_mgr.public_key_b64,
                    enforcement_mode="strict",
                    state_paths=[tmp_dir / f"{plan_code}_a.json", tmp_dir / f"{plan_code}_b.json"],
                    http_timeout=1.0,
                )
                svc._state["license_token"] = tok
                LicenseService._instance = svc
                CurrentUser.set(User(id=2, username="coach_test", role="trainer", password_hash="x"))

                with patch("nemov.services.backup_service.create_local_backup", return_value=None), \
                     patch("nemov.services.autosave_service.AutoSaveManager.flush_local_sync", return_value=None), \
                     patch("nemov.views.sms_view.SmsView.refresh_balance", return_value=None), \
                     patch.object(QMessageBox, "exec", return_value=0) as mock_box:
                    win = MainWindow()
                    try:
                        win.switch_page("sms")
                        self.assertEqual(mock_box.call_count, 0, f"{plan_code} plan should NOT block sms page")
                    finally:
                        win.close()
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
