"""Unit & integration tests for Model 1 trainer-filtered and server-paginated SMS logs."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import db as rf_db  # noqa: E402
import main as rf_main  # noqa: E402


class TestAdminSmsLogsFilter(unittest.TestCase):
    """Covers db.get_sms_log_trainers(), /api/admin/sms-logs filtering/pagination, and dashboard JS/UI."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = Path(self._td.name) / "sms_logs_filter_test.db"
        self._temp_db = rf_db.DatabaseManager()
        self._temp_db.use_pg = False
        self._temp_db.init_and_seed()
        self._db_patch = patch.object(rf_main, "db", self._temp_db)
        self._db_patch.start()
        self.client = TestClient(rf_main.app, follow_redirects=False)
        self.cookies = {rf_main.AUTH_COOKIE_NAME: rf_main.AUTH_SECRET_TOKEN}

    def tearDown(self):
        self._db_patch.stop()
        rf_db.LOCAL_SQLITE = self._orig_sqlite
        self._td.cleanup()

    def _clear_sms_tables(self):
        with self._temp_db._connect() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM sms_logs")
            cur.execute("DELETE FROM sms_accounts")
            conn.commit()

    def _seed_logs(self):
        self._clear_sms_tables()
        self._temp_db.upsert_sms_account(
            {
                "phone": "09336427711",
                "trainer_name": "ابوالفضل صمدی",
                "remaining": 100,
                "total_credited": 200,
                "total_used": 100,
                "status": "active",
            }
        )
        # Same phone with two name variants (should merge cleanly into 1 canonical entry)
        self._temp_db.add_sms_log(
            {
                "id": "log_a_1",
                "date_shamsi": "1405/10/01 10:00",
                "trainer_name": "ابوالفضل صمدی",
                "trainer_phone": "09336427711",
                "recipient": "09121110001",
                "member_name": "علی رضایی",
                "type": "registration",
                "detail": "موفق",
            }
        )
        self._temp_db.add_sms_log(
            {
                "id": "log_a_2",
                "date_shamsi": "1405/10/01 10:05",
                "trainer_name": "ابوالفضل صمدی (مدیر سیستم)",
                "trainer_phone": "09336427711",
                "recipient": "09121110002",
                "member_name": "سارا محمدی",
                "type": "plan_assigned",
                "detail": "ارسال شد",
            }
        )
        # Second trainer without sms_accounts row (uses latest log trainer_name)
        self._temp_db.add_sms_log(
            {
                "id": "log_b_1",
                "date_shamsi": "1405/10/01 11:00",
                "trainer_name": "حسین کریمی",
                "trainer_phone": "09129998877",
                "recipient": "09135554433",
                "member_name": "رضا احمدی",
                "type": "expiration_reminder",
                "detail": "یادآوری",
            }
        )

    def test_get_sms_log_trainers_merges_variants_and_prefers_sms_accounts_name(self):
        self._seed_logs()
        trainers = self._temp_db.get_sms_log_trainers()
        self.assertEqual(len(trainers), 2)
        self.assertEqual(trainers[0]["trainer_phone"], "09336427711")
        self.assertEqual(trainers[0]["trainer_name"], "ابوالفضل صمدی")
        self.assertEqual(trainers[0]["log_count"], 2)
        self.assertEqual(trainers[1]["trainer_phone"], "09129998877")
        self.assertEqual(trainers[1]["trainer_name"], "حسین کریمی")
        self.assertEqual(trainers[1]["log_count"], 1)

    def test_api_admin_sms_logs_auth_filter_search_and_pagination(self):
        # 1. Unauthenticated -> 401
        r_401 = self.client.get("/api/admin/sms-logs")
        self.assertEqual(r_401.status_code, 401)
        self.assertFalse(r_401.json()["success"])

        self._seed_logs()
        # Add 22 more logs for trainer A to verify pagination (total 25, trainer A = 24)
        for i in range(22):
            self._temp_db.add_sms_log(
                {
                    "id": f"log_bulk_{i:03d}",
                    "date_shamsi": f"1405/10/02 12:{i:02d}",
                    "trainer_name": "ابوالفضل صمدی",
                    "trainer_phone": "09336427711",
                    "recipient": f"0912000{i:04d}",
                    "member_name": f"ورزشکار {i}",
                    "type": "custom",
                    "detail": "bulk",
                }
            )

        # 2. All logs, per_page=10 (3 pages)
        r_all = self.client.get("/api/admin/sms-logs?page=1&per_page=10", cookies=self.cookies)
        self.assertEqual(r_all.status_code, 200)
        d_all = r_all.json()
        self.assertTrue(d_all["success"])
        self.assertEqual(d_all["total_count"], 25)
        self.assertEqual(d_all["filtered_count"], 25)
        self.assertEqual(d_all["total_pages"], 3)
        self.assertEqual(len(d_all["items"]), 10)
        self.assertEqual(d_all["items"][0]["index"], 1)
        self.assertEqual(d_all["items"][9]["index"], 10)

        # 3. Page 3
        r_p3 = self.client.get("/api/admin/sms-logs?page=3&per_page=10", cookies=self.cookies)
        d_p3 = r_p3.json()
        self.assertEqual(d_p3["page"], 3)
        self.assertEqual(len(d_p3["items"]), 5)
        self.assertEqual(d_p3["items"][0]["index"], 21)
        self.assertEqual(d_p3["items"][-1]["index"], 25)

        # 4. Filter by trainer_phone (accepts Persian digits too via clean_phone)
        r_tr = self.client.get("/api/admin/sms-logs?trainer_phone=۰۹۱۲۹۹۹۸۸۷۷", cookies=self.cookies)
        d_tr = r_tr.json()
        self.assertEqual(d_tr["filtered_count"], 1)
        self.assertEqual(d_tr["items"][0]["member_name"], "رضا احمدی")

        # 5. Search by member_name and recipient
        r_name = self.client.get("/api/admin/sms-logs?q=سارا", cookies=self.cookies)
        self.assertEqual(r_name.json()["filtered_count"], 1)
        self.assertEqual(r_name.json()["items"][0]["recipient"], "09121110002")

        r_phone = self.client.get("/api/admin/sms-logs?q=0913555", cookies=self.cookies)
        self.assertEqual(r_phone.json()["filtered_count"], 1)
        self.assertEqual(r_phone.json()["items"][0]["trainer_phone"], "09129998877")

        # 6. per_page clamping [10, 200]
        self.assertEqual(self.client.get("/api/admin/sms-logs?per_page=2", cookies=self.cookies).json()["per_page"], 10)
        self.assertEqual(self.client.get("/api/admin/sms-logs?per_page=999", cookies=self.cookies).json()["per_page"], 200)

    def test_dashboard_messages_tab_renders_filter_ui_and_valid_js(self):
        self._seed_logs()
        with patch.object(rf_main.db, "get_all_backups", return_value=[]), \
             patch.object(rf_main.db, "list_sms_recharge_orders", return_value=[]), \
             patch.object(rf_main.s3, "list_media", side_effect=AssertionError("S3 must not be called")):
            resp = self.client.get("/dashboard?tab=messages", cookies=self.cookies)
        self.assertEqual(resp.status_code, 200)
        html_text = resp.text
        self.assertIn('id="smsLogsTrainerFilter"', html_text)
        self.assertIn('id="searchSmsLogsInput"', html_text)
        self.assertIn('id="smsLogsTableContainer"', html_text)
        self.assertIn('id="smsLogsPagination"', html_text)
        self.assertIn("loadSmsLogsPage", html_text)
        self.assertIn("همه مربیان", html_text)
        self.assertIn("ابوالفضل صمدی (۲)", html_text)
        self.assertIn("حسین کریمی (۱)", html_text)
        self.assertNotIn("جستجوی شاگرد یا شماره...", html_text)

        m = re.search(r"<script>(.*?)</script>", html_text, re.DOTALL)
        self.assertIsNotNone(m)
        js = m.group(1)
        self.assertNotIn("{{", js)
        self.assertNotIn("}}", js)
        if shutil.which("node"):
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
                tf.write(js)
                tp = Path(tf.name)
            try:
                proc = subprocess.run(["node", "--check", str(tp)], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)
            finally:
                tp.unlink(missing_ok=True)

    def test_sms_admin_subtabs_default_deep_link_fallback_and_js(self):
        self._seed_logs()
        cases = [
            ("/dashboard?tab=messages", "accounts"),
            ("/dashboard?tab=messages&sub=purchases", "purchases"),
            ("/dashboard?tab=messages&sub=logs", "logs"),
            ("/dashboard?tab=messages&sub=invalid_tab", "accounts"),
        ]
        meta = {
            "accounts": ("btnSmsSubAccounts", "smsSubPanelAccounts"),
            "purchases": ("btnSmsSubPurchases", "smsSubPanelPurchases"),
            "logs": ("btnSmsSubLogs", "smsSubPanelLogs"),
        }
        with patch.object(rf_main.db, "get_all_backups", return_value=[]), \
             patch.object(rf_main.db, "list_sms_recharge_orders", return_value=[]), \
             patch.object(rf_main.s3, "list_media", side_effect=AssertionError("S3 must not be called")):
            for url, expected_sub in cases:
                resp = self.client.get(url, cookies=self.cookies)
                self.assertEqual(resp.status_code, 200)
                html_text = resp.text
                self.assertIn('role="tablist"', html_text)
                for key, (btn_id, panel_id) in meta.items():
                    btn_match = re.search(rf'<button[^>]*id="{btn_id}"[^>]*>', html_text)
                    panel_match = re.search(rf'<div[^>]*id="{panel_id}"[^>]*>', html_text)
                    self.assertIsNotNone(btn_match, f"Missing {btn_id} for {url}")
                    self.assertIsNotNone(panel_match, f"Missing {panel_id} for {url}")
                    if key == expected_sub:
                        self.assertIn('aria-selected="true"', btn_match.group(0))
                        self.assertIn('class="subtab-btn active"', btn_match.group(0))
                        self.assertIn('class="subtab-panel active"', panel_match.group(0))
                    else:
                        self.assertIn('aria-selected="false"', btn_match.group(0))
                        self.assertIn('class="subtab-btn "', btn_match.group(0))
                        self.assertIn('class="subtab-panel "', panel_match.group(0))

                m = re.search(r"<script>(.*?)</script>", html_text, re.DOTALL)
                self.assertIsNotNone(m)
                js = m.group(1)
                self.assertNotIn("{{", js)
                self.assertNotIn("}}", js)
                self.assertIn("function switchSmsSubTab(", js)
                self.assertIn("switchSmsSubTab('accounts');", js)
                qf_match = re.search(r"function quickFillRecharge\(.*?\n\}", js, re.DOTALL)
                self.assertIsNotNone(qf_match)
                self.assertIn("switchSmsSubTab('accounts')", qf_match.group(0))
                if expected_sub == "logs" and shutil.which("node"):
                    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
                        tf.write(js)
                        tp = Path(tf.name)
                    try:
                        proc = subprocess.run(["node", "--check", str(tp)], capture_output=True, text=True)
                        self.assertEqual(proc.returncode, 0, proc.stderr)
                    finally:
                        tp.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
