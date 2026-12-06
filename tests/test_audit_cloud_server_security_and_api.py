import io
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import db as rf_db  # noqa: E402
import main as rf_main  # noqa: E402


class TestAuditCloudServerSecurityAndApi(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = Path(self._td.name) / "cloud_audit.db"
        self._temp_db = rf_db.DatabaseManager()
        self._temp_db.use_pg = False
        self._temp_db.init_and_seed()
        self._db_patch = patch.object(rf_main, "db", self._temp_db)
        self._db_patch.start()
        self.client = TestClient(rf_main.app, follow_redirects=False)

    def tearDown(self):
        self._db_patch.stop()
        rf_db.LOCAL_SQLITE = self._orig_sqlite
        self._td.cleanup()

    def test_01_helpers_health_robots_sitemap_and_subdomain_routing(self):
        self.assertEqual(rf_main.normalize_persian_digits("۰۹۱۲۳٤٥٦"), "09123456")
        self.assertEqual(rf_main.clean_phone("+98 912-345 6789"), "989123456789")
        self.assertRegex(rf_db.to_shamsi(datetime(2024, 3, 20, 12, 30)), r"^\d{4}/\d{2}/\d{2} 12:30$")
        self.assertTrue(rf_main.timing_safe_equal("abc", "abc"))
        self.assertFalse(rf_main.timing_safe_equal("abc", ""))
        self.assertFalse(rf_main.check_api_key(None))
        self.assertTrue(rf_main.check_api_key(rf_main.PRIMARY_SECRET_API_KEY))

        # Health + SEO routes
        h = self.client.get("/health")
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.json()["status"], "ok")
        self.assertEqual(self.client.get("/robots.txt").status_code, 200)
        self.assertEqual(self.client.get("/sitemap.xml").status_code, 200)

        # Landing on root domain vs login prompt on admin subdomain
        r_root = self.client.get("/", headers={"host": "nemovapp.ir"})
        self.assertEqual(r_root.status_code, 200)
        r_admin = self.client.get("/", headers={"host": "panel.nemovapp.ir"})
        self.assertEqual(r_admin.status_code, 200)
        self.assertIn("login", r_admin.text.lower())

        # Unauthenticated dashboard redirect
        r_dash = self.client.get("/dashboard")
        self.assertEqual(r_dash.status_code, 302)
        self.assertEqual(r_dash.headers.get("location"), "/login")

    def test_02_login_cookie_security_and_rate_limiting(self):
        # 5 bad logins trigger 429 on 6th attempt
        for _ in range(5):
            r = self.client.post(
                "/login",
                data={"username": "wrong", "password": "bad"},
                headers={"x-forwarded-for": "198.51.100.77"},
            )
            self.assertEqual(r.status_code, 401)
        r_lock = self.client.post(
            "/login",
            data={"username": rf_main.ADMIN_USER, "password": rf_main.ADMIN_PASS},
            headers={"x-forwarded-for": "198.51.100.77"},
        )
        self.assertEqual(r_lock.status_code, 429)

        # Valid login from clean IP sets HttpOnly cookie & grants dashboard access
        c_auth = TestClient(rf_main.app, follow_redirects=False)
        ok_resp = c_auth.post(
            "/login",
            data={"username": rf_main.ADMIN_USER, "password": rf_main.ADMIN_PASS},
            headers={"x-forwarded-for": "198.51.100.88"},
        )
        self.assertEqual(ok_resp.status_code, 303)
        self.assertIn(rf_main.AUTH_COOKIE_NAME, ok_resp.cookies)
        with patch.object(rf_main.s3, "list_media", return_value=([], "0.00")):
            d_resp = c_auth.get("/dashboard")
        self.assertEqual(d_resp.status_code, 200)

    def test_03_backup_and_media_path_traversal_and_auth_enforcement(self):
        key = rf_main.PRIMARY_SECRET_API_KEY

        # Unauthorized requests must fail cleanly
        self.assertEqual(self.client.get("/api/backup/download/09120000000").status_code, 401)
        self.assertEqual(
            self.client.post("/api/media/presign", json={"filename": "x.mp4"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.post("/api/media/upload", files={"file": ("x.mp4", b"123")}, data={"filename": "x.mp4"}).status_code,
            401,
        )

        # Path traversal attempts blocked on BOTH presign and upload
        for bad_name in ("../secret.txt", "sub/file.mp4", "a\\b.mp4", ""):
            rp = self.client.post("/api/media/presign", headers={"X-API-Key": key}, json={"filename": bad_name})
            self.assertEqual(rp.status_code, 400, f"presign allowed {bad_name!r}")
            ru = self.client.post(
                "/api/media/upload",
                headers={"X-API-Key": key},
                files={"file": ("ok.mp4", b"data")},
                data={"filename": bad_name or ".."},
            )
            self.assertEqual(ru.status_code, 400, f"upload allowed {bad_name!r}")

        # Backup upload -> download -> delete with mocked S3
        store = {}
        with patch.object(rf_main.s3, "upload_backup", side_effect=lambda p, d: store.__setitem__(p, d)), \
             patch.object(rf_main.s3, "download_backup", side_effect=lambda p: store.get(p)), \
             patch.object(rf_main.s3, "delete_backup", side_effect=lambda p: store.pop(p, None)):
            up = self.client.post(
                "/api/backup/upload",
                headers={"X-API-Key": key},
                data={"phone": "۰۹۱۲۳۴۵۶۷۸۹", "trainer_name": "تست"},
                files={"file": ("nemov.db", io.BytesIO(b"SQLITE_TEST_BYTES"))},
            )
            self.assertEqual(up.status_code, 200)
            self.assertTrue(up.json()["success"])

            dl = self.client.get("/api/backup/download/09123456789", headers={"X-API-Key": key})
            self.assertEqual(dl.status_code, 200)
            self.assertEqual(dl.content, b"SQLITE_TEST_BYTES")

            de = self.client.delete("/api/backup/delete/09123456789", headers={"X-API-Key": key})
            self.assertEqual(de.status_code, 200)
            self.assertEqual(self.client.get("/api/backup/download/09123456789", headers={"X-API-Key": key}).status_code, 404)

    def test_04_sms_endpoints_validation_balance_and_send_flow(self):
        key = rf_main.PRIMARY_SECRET_API_KEY

        # Missing phone -> 400
        self.assertEqual(self.client.get("/api/sms/balance").status_code, 400)
        self.assertEqual(self.client.post("/api/sms/register", json={"phone": ""}).status_code, 400)

        # Register + Recharge + Send (simulator mode with empty SMS_API_KEY) + History
        reg = self.client.post("/api/sms/register", json={"phone": "۰۹۱۳۱۱۱۲۲۳۳", "trainer_name": "سهراب"})
        self.assertEqual(reg.status_code, 200)
        self.assertEqual(reg.json()["phone"], "09131112233")

        rech = self.client.post(
            "/api/admin/sms/recharge",
            headers={"X-API-Key": key},
            json={"phone": "09131112233", "amount": "۵"},
        )
        self.assertEqual(rech.status_code, 200)
        self.assertEqual(rech.json()["remaining"], 5)

        # Invalid amount rejected
        self.assertEqual(
            self.client.post("/api/admin/sms/recharge", headers={"X-API-Key": key}, json={"phone": "09131112233", "amount": -1}).status_code,
            400,
        )

        with patch.object(rf_main, "SMS_API_KEY", ""):
            send_ok = self.client.post(
                "/api/sms/send",
                headers={"X-API-Key": key},
                json={"phone": "09131112233", "recipient": "+989121234567", "type": "custom", "message_text": "تست"},
            )
            self.assertEqual(send_ok.status_code, 200)
            self.assertEqual(send_ok.json()["remaining"], 4)

        hist = self.client.get("/api/sms/history?phone=09131112233", headers={"X-API-Key": key})
        self.assertEqual(hist.status_code, 200)
        self.assertEqual(len(hist.json()["logs"]), 1)


if __name__ == "__main__":
    unittest.main()
