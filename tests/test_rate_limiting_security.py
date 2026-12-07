"""Unit & UI QA tests for server-side and desktop persistent rate limiting and SMS history auth."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from fastapi.testclient import TestClient

_APP = QApplication.instance() or QApplication(sys.argv)

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import db as rf_db  # noqa: E402
import main as rf_main  # noqa: E402
from nemov.utils import rate_limiter  # noqa: E402
from nemov.services.sms_service import SmsService  # noqa: E402


class TestServerRateLimitingAndAuth(unittest.TestCase):
    """Tests shared DB-backed rate limits across all protected server endpoints."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.db_path = Path(self._td.name) / "test_cloud.db"
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = self.db_path
        self.test_db = rf_db.DatabaseManager()
        self.test_db.use_pg = False
        self.test_db.init_and_seed()
        # Seed two trainers with ample SMS balance
        for phone in ("09120000001", "09336427711"):
            self.test_db.upsert_sms_account({
                "phone": phone,
                "trainer_name": "مربی تست",
                "gym_name": "نمو",
                "remaining": 500,
                "total_credited": 500,
                "total_used": 0,
                "status": "active",
                "registered_at_shamsi": "1405/09/11 12:00",
                "last_recharge_shamsi": "-",
            })
        self._db_patch = patch.object(rf_main, "db", self.test_db)
        self._sms_key_patch = patch.object(rf_main, "SMS_API_KEY", "")
        self._db_patch.start()
        self._sms_key_patch.start()
        self.client = TestClient(rf_main.app, follow_redirects=False)

    def tearDown(self):
        self._sms_key_patch.stop()
        self._db_patch.stop()
        rf_db.LOCAL_SQLITE = self._orig_sqlite
        self._td.cleanup()

    def test_otp_rate_limits_60s_cooldown_10_per_hour_and_ip_isolation(self):
        hdrs_ip1 = {"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY, "Ar-Real-Ip": "10.0.0.1"}
        hdrs_ip2 = {"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY, "Ar-Real-Ip": "10.0.0.2"}

        # 1st OTP to 09121111111 succeeds
        r1 = self.client.post(
            "/api/sms/send",
            headers=hdrs_ip1,
            json={"phone": "09336427711", "recipient": "09121111111", "template_id": 585804, "type": "otp"},
        )
        self.assertEqual(r1.status_code, 200)

        # 2nd OTP immediately within 60s -> 429 + Retry-After
        r2 = self.client.post(
            "/api/sms/send",
            headers=hdrs_ip1,
            json={"phone": "09336427711", "recipient": "09121111111", "template_id": 585804, "type": "otp"},
        )
        self.assertEqual(r2.status_code, 429)
        self.assertTrue(int(r2.headers.get("retry-after", "0")) >= 1)

        # Even if 60s cooldown passes 9 more times (total 10 in 1h), 11th in 1h is blocked
        for i in range(9):
            self.test_db.reset_rate_limit("rl:otp:rec:60s:09121111111")
            r_ok = self.client.post(
                "/api/sms/send",
                headers=hdrs_ip1,
                json={"phone": "09336427711", "recipient": "09121111111", "template_id": 585804, "type": "otp"},
            )
            self.assertEqual(r_ok.status_code, 200, f"Failed on allowed OTP #{i+2}")

        self.test_db.reset_rate_limit("rl:otp:rec:60s:09121111111")
        r11 = self.client.post(
            "/api/sms/send",
            headers=hdrs_ip1,
            json={"phone": "09336427711", "recipient": "09121111111", "template_id": 585804, "type": "otp"},
        )
        self.assertEqual(r11.status_code, 429)

        # Another IP sending to another number still works cleanly
        r_other = self.client.post(
            "/api/sms/send",
            headers=hdrs_ip2,
            json={"phone": "09336427711", "recipient": "09122222222", "template_id": 585804, "type": "otp"},
        )
        self.assertEqual(r_other.status_code, 200)

        # IP limit 15/1h kicks in after 5 more distinct numbers on IP1 (10 + 5 = 15)
        for j in range(5):
            r_ip1 = self.client.post(
                "/api/sms/send",
                headers=hdrs_ip1,
                json={"phone": "09336427711", "recipient": f"0912333000{j}", "template_id": 585804, "type": "otp"},
            )
            self.assertEqual(r_ip1.status_code, 200)
        r_ip1_over = self.client.post(
            "/api/sms/send",
            headers=hdrs_ip1,
            json={"phone": "09336427711", "recipient": "09123339999", "template_id": 585804, "type": "otp"},
        )
        self.assertEqual(r_ip1_over.status_code, 429)

    def test_normal_sms_per_type_1_min_dedup_and_trainer_30_per_min(self):
        hdrs = {"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY, "X-Forwarded-For": "20.0.0.1"}

        # Different message types to same recipient within 1 min ARE allowed
        r_reg = self.client.post(
            "/api/sms/send",
            headers=hdrs,
            json={"phone": "09120000001", "recipient": "09124444444", "type": "registration", "message_text": "hi"},
        )
        self.assertEqual(r_reg.status_code, 200)
        r_plan = self.client.post(
            "/api/sms/send",
            headers=hdrs,
            json={"phone": "09120000001", "recipient": "09124444444", "type": "plan_assigned", "message_text": "plan"},
        )
        self.assertEqual(r_plan.status_code, 200)

        # Exact same type to same recipient within 1 min -> 429
        r_dup = self.client.post(
            "/api/sms/send",
            headers=hdrs,
            json={"phone": "09120000001", "recipient": "09124444444", "type": "registration", "message_text": "hi"},
        )
        self.assertEqual(r_dup.status_code, 429)

        # Trainer limit: 28 more (total 30) pass, 31st returns 429
        for idx in range(28):
            r_tr = self.client.post(
                "/api/sms/send",
                headers=hdrs,
                json={"phone": "09120000001", "recipient": f"0912555{idx:04d}", "type": "custom", "message_text": "x"},
            )
            self.assertEqual(r_tr.status_code, 200)
        r_over = self.client.post(
            "/api/sms/send",
            headers=hdrs,
            json={"phone": "09120000001", "recipient": "09125559999", "type": "custom", "message_text": "x"},
        )
        self.assertEqual(r_over.status_code, 429)

    def test_admin_login_lockout_after_5_failures_and_reset_on_success(self):
        hdrs_bad = {"Ar-Real-Ip": "30.0.0.1"}
        hdrs_ok = {"Ar-Real-Ip": "30.0.0.2"}

        for _ in range(5):
            r = self.client.post("/login", headers=hdrs_bad, data={"username": rf_main.ADMIN_USER, "password": "wrong"})
            self.assertEqual(r.status_code, 401)

        # 6th attempt even with right password is blocked 429 for ~900s
        r_locked = self.client.post("/login", headers=hdrs_bad, data={"username": rf_main.ADMIN_USER, "password": rf_main.ADMIN_PASS})
        self.assertEqual(r_locked.status_code, 429)
        self.assertGreater(int(r_locked.headers.get("retry-after", "0")), 600)

        # Different IP logs in cleanly after 4 failures and resets counter
        for _ in range(4):
            r = self.client.post("/login", headers=hdrs_ok, data={"username": rf_main.ADMIN_USER, "password": "wrong"})
            self.assertEqual(r.status_code, 401)
        r_good = self.client.post("/login", headers=hdrs_ok, data={"username": rf_main.ADMIN_USER, "password": rf_main.ADMIN_PASS})
        self.assertEqual(r_good.status_code, 303)
        ok_status, _ = self.test_db.check_rate_limit_status("rl:login:30.0.0.2", limit=5, window_seconds=300)
        self.assertTrue(ok_status)

    def test_sms_history_requires_auth_and_rate_limits(self):
        hdrs_ip = {"Ar-Real-Ip": "40.0.0.1"}
        # Unauthenticated blocked 401
        r_noauth = self.client.get("/api/sms/history", headers=hdrs_ip)
        self.assertEqual(r_noauth.status_code, 401)

        # API key or admin cookie allowed up to 20/min
        for _ in range(20):
            r = self.client.get(
                "/api/sms/history",
                headers={**hdrs_ip, "X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
            )
            self.assertEqual(r.status_code, 200)
        r_429 = self.client.get(
            "/api/sms/history",
            headers={**hdrs_ip, "X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
        )
        self.assertEqual(r_429.status_code, 429)

        # Cookie auth works on fresh IP
        r_cookie = self.client.get(
            "/api/sms/history",
            headers={"Ar-Real-Ip": "40.0.0.2"},
            cookies={rf_main.AUTH_COOKIE_NAME: rf_main.AUTH_SECRET_TOKEN},
        )
        self.assertEqual(r_cookie.status_code, 200)

    def test_sms_register_and_balance_10_new_accounts_per_hour_and_20_per_min(self):
        hdrs = {"Ar-Real-Ip": "50.0.0.1"}
        # Create 10 brand new accounts via register/balance
        for idx in range(10):
            r = self.client.post(
                "/api/sms/register",
                headers=hdrs,
                json={"phone": f"091311100{idx:02d}", "trainer_name": "مربی"},
            )
            self.assertEqual(r.status_code, 200)

        # 11th brand new account blocked by 10/1h newacc limit
        r_new11 = self.client.get("/api/sms/balance?phone=09131110099", headers=hdrs)
        self.assertEqual(r_new11.status_code, 429)

        # Existing account balance still queries cleanly up to 20/min (already used 11)
        for _ in range(9):
            r_ex = self.client.get("/api/sms/balance?phone=09131110000", headers=hdrs)
            self.assertEqual(r_ex.status_code, 200)
        r_pub21 = self.client.get("/api/sms/balance?phone=09131110000", headers=hdrs)
        self.assertEqual(r_pub21.status_code, 429)

    def test_backup_presign_and_unthrottled_health(self):
        hdrs = {"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY, "Ar-Real-Ip": "60.0.0.1"}
        fake_s3 = MagicMock()
        fake_s3.download_backup.return_value = b"sqlite"
        fake_s3.generate_presigned_upload_url.return_value = {
            "upload_url": "https://s3.example/x",
            "headers": {"Content-Type": "video/mp4", "x-amz-acl": "public-read"},
            "key": "video/x.mp4",
            "expires_in": 900,
        }
        with patch.object(rf_main, "s3", fake_s3):
            for _ in range(25):
                r_dl = self.client.get("/api/backup/download/09120000001", headers=hdrs)
                self.assertEqual(r_dl.status_code, 200)
            r_dl26 = self.client.get("/api/backup/download/09120000001", headers=hdrs)
            self.assertEqual(r_dl26.status_code, 429)

            # Presign allows 180/min per IP -> 181st blocked
            for _ in range(180):
                r_p = self.client.post("/api/media/presign", headers=hdrs, json={"filename": "ex.mp4"})
                self.assertEqual(r_p.status_code, 200)
            r_p181 = self.client.post("/api/media/presign", headers=hdrs, json={"filename": "ex.mp4"})
            self.assertEqual(r_p181.status_code, 429)

        # Health remains unthrottled even after heavy hits
        for _ in range(25):
            self.assertEqual(self.client.get("/health", headers=hdrs).status_code, 200)


class TestDesktopPersistentRateLimiterAndUiLockouts(unittest.TestCase):
    """Tests persistent disk rate limiter, SmsService OTP cooldown, LoginView & RecoveryDialog UI."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.state_file = Path(self._td.name) / "rate_limit_state.json"
        self._patch_state = patch.object(rate_limiter, "_STATE_FILE", self.state_file)
        self._patch_state.start()
        SmsService._otp_cache.clear()

    def tearDown(self):
        self._patch_state.stop()
        self._td.cleanup()

    def test_persistent_cooldown_and_sms_service_otp_enforcement(self):
        rate_limiter.set_cooldown("otp:09128887766", 60)
        self.assertTrue(self.state_file.exists())
        rem = rate_limiter.get_remaining_cooldown("otp:09128887766")
        self.assertGreaterEqual(rem, 58)

        # SmsService must refuse sending within active cooldown without calling gateway
        with patch.object(SmsService, "send_single_sms") as mock_send:
            ok, msg = SmsService.send_otp_sms("09128887766", "تست", otp_code="12345")
        self.assertFalse(ok)
        self.assertIn("صبر کنید", msg)
        mock_send.assert_not_called()

        # Once reset, sending succeeds and re-arms persistent 60s cooldown
        rate_limiter.reset_attempts("otp:09128887766")
        with patch.object(SmsService, "send_single_sms", return_value=(True, "ok", 10)) as mock_send:
            ok2, _ = SmsService.send_otp_sms("09128887766", "تست", otp_code="54321")
        self.assertTrue(ok2)
        self.assertGreaterEqual(rate_limiter.get_remaining_cooldown("otp:09128887766"), 58)

    def test_login_view_5_failures_lockout_persists_across_reopen_and_visual_qa(self):
        from nemov.views.login_view import LoginView

        with patch("nemov.views.login_view.check_username_exists", return_value=True), \
             patch("nemov.views.login_view.is_app_license_active", return_value=True), \
             patch("nemov.views.login_view.authenticate_user", return_value=None), \
             patch("nemov.views.login_view.CredentialManager.get_all_saved_usernames", return_value=[]):
            lv = LoginView()
            lv.resize(900, 760)
            lv.show()
            _APP.processEvents()

            lv.txt_username.setText("abolfazl")
            lv.txt_password.setText("wrong1")
            for _ in range(5):
                lv.do_login()
            _APP.processEvents()

            self.assertFalse(lv.btn_login.isEnabled())
            self.assertIn("مسدودیت موقت", lv.btn_login.text())
            self.assertTrue(lv.lbl_pass_error.isVisible())
            self.assertIn("مسدود شد", lv.lbl_pass_error.text())
            # Typing must NOT clear active lockout warning
            lv.txt_password.setText("wrong_again")
            _APP.processEvents()
            self.assertTrue(lv.lbl_pass_error.isVisible())
            self.assertGreaterEqual(lv.login_lock_countdown, 28)

            # Visual QA: ensure no clipping inside card
            self.assertLessEqual(lv.btn_login.geometry().bottom(), lv.card.rect().height())
            lv.close()
            lv.deleteLater()

            # Reopening LoginView must keep lockout active from disk
            lv2 = LoginView()
            lv2.resize(900, 760)
            lv2.show()
            _APP.processEvents()
            self.assertFalse(lv2.btn_login.isEnabled())
            self.assertIn("مسدودیت موقت", lv2.btn_login.text())
            lv2.close()
            lv2.deleteLater()

    def test_password_recovery_secret_lockout_and_otp_cooldown_ui(self):
        from nemov.views.password_recovery_dialog import PasswordRecoveryDialog

        fake_user = SimpleNamespace(display_name="مربی", phone="09127776655")
        rate_limiter.set_cooldown("otp:09127776655", 45)

        with patch("nemov.views.password_recovery_dialog.find_user_by_email_or_phone", return_value=fake_user), \
             patch("nemov.views.password_recovery_dialog.verify_recovery_credentials", return_value=None), \
             patch("nemov.views.password_recovery_dialog.QMessageBox.warning") as mock_warn, \
             patch("nemov.views.password_recovery_dialog.QMessageBox.critical") as mock_crit:
            dlg = PasswordRecoveryDialog()
            dlg.txt_sms_identity.setText("09127776655")
            dlg.do_send_sms_otp()
            self.assertFalse(dlg.btn_send_otp.isEnabled())
            self.assertIn("ارسال مجدد", dlg.btn_send_otp.text())
            mock_warn.assert_called()

            # 5 invalid secret recovery attempts lock for 30s
            dlg.txt_phone.setText("09127776655")
            dlg.txt_recovery_code.setText("badsecret")
            for _ in range(4):
                dlg.do_verify_secret()
            self.assertEqual(mock_crit.call_count, 4)
            dlg.do_verify_secret()
            self.assertGreater(rate_limiter.get_remaining_cooldown("recovery:secret"), 25)
            dlg.close()
            dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
