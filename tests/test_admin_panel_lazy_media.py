"""Unit & integration tests for backup.nemovapp.ir Admin Panel lazy media loading."""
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
from templates_renderer import render_dashboard_page  # noqa: E402


def _make_fake_media(count: int = 120) -> list[dict]:
    items = []
    for idx in range(count):
        if idx == 0:
            fn = "exercise_fitamin_0005_cf5ebc4d.mp4"
            mtype = "video"
        elif idx == 1:
            fn = "barbell_squat_test.jpg"
            mtype = "image"
        else:
            fn = f"custom_move_{idx:04d}.mp4"
            mtype = "video"
        items.append(
            {
                "filename": fn,
                "type": mtype,
                "file_size_mb": 1.25,
                "upload_date": f"2026-12-01T10:{idx % 60:02d}:00+00:00",
                "upload_shamsi": f"1405/09/10 13:{idx % 60:02d}",
                "url": f"https://backup.nemovapp.ir/{mtype}/{fn}",
            }
        )
    return items


class TestAdminPanelLazyMedia(unittest.TestCase):
    """Covers lazy initial dashboard HTML render, /api/admin/media pagination/search/refresh, and legacy compatibility."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = Path(self._td.name) / "lazy_media_test.db"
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

    def test_initial_dashboard_load_skips_s3_list_media_and_stays_compact(self):
        with patch.object(rf_main.db, "get_all_backups", return_value=[]), \
             patch.object(rf_main.db, "get_all_sms_accounts", return_value=[]), \
             patch.object(rf_main.db, "get_sms_logs", return_value=[]), \
             patch.object(rf_main.db, "list_sms_recharge_orders", return_value=[]), \
             patch.object(rf_main.s3, "_media_cache", None), \
             patch.object(rf_main.s3, "list_media", side_effect=AssertionError("list_media must not be called")) as mock_list:
            resp = self.client.get(
                "/",
                headers={"host": "backup.nemovapp.ir"},
                cookies=self.cookies,
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(mock_list.call_count, 0)
            html_bytes = resp.content
            self.assertLess(len(html_bytes), 45000)
            html_text = resp.text
            self.assertIn("loadMediaPage", html_text)
            self.assertIn("/api/admin/media", html_text)
            self.assertIn("mediaTableContainer", html_text)
            self.assertIn("mediaPagination", html_text)
            self.assertIn("mediaStatCount", html_text)
            self.assertIn("mediaStatSize", html_text)
            self.assertIn("mediaStatLast", html_text)
            self.assertIn("onclick=\"loadMediaPage(1, true)\"", html_text)

    def test_initial_dashboard_shows_cached_media_count_without_calling_s3(self):
        fake_cache = (_make_fake_media(7), "8.75")
        with patch.object(rf_main.db, "get_all_backups", return_value=[]), \
             patch.object(rf_main.db, "get_all_sms_accounts", return_value=[]), \
             patch.object(rf_main.db, "get_sms_logs", return_value=[]), \
             patch.object(rf_main.db, "list_sms_recharge_orders", return_value=[]), \
             patch.object(rf_main.s3, "_media_cache", fake_cache), \
             patch.object(rf_main.s3, "list_media") as mock_list:
            resp = self.client.get("/dashboard?tab=media", cookies=self.cookies)
            self.assertEqual(resp.status_code, 200)
            mock_list.assert_not_called()
            self.assertIn("🎬 بانک رسانه‌ها و ویدیوهای حرکات (7)", resp.text)
            self.assertIn('id="mediaStatCount">7</h3>', resp.text)

    def test_api_admin_media_auth_pagination_search_and_refresh(self):
        # 1. Unauthenticated -> 401
        r_401 = self.client.get("/api/admin/media")
        self.assertEqual(r_401.status_code, 401)
        self.assertFalse(r_401.json()["success"])

        fake_media = _make_fake_media(120)
        persian_title = rf_main.resolve_exercise_title(fake_media[0]["filename"])

        with patch.object(rf_main.s3, "list_media", return_value=(fake_media, "150.00")) as mock_list:
            # 2. First page (default 50 items)
            r_p1 = self.client.get("/api/admin/media", cookies=self.cookies)
            self.assertEqual(r_p1.status_code, 200)
            d1 = r_p1.json()
            self.assertTrue(d1["success"])
            self.assertEqual(d1["total_count"], 120)
            self.assertEqual(d1["filtered_count"], 120)
            self.assertEqual(d1["total_size_mb"], "150.00")
            self.assertEqual(d1["total_pages"], 3)
            self.assertEqual(d1["page"], 1)
            self.assertEqual(d1["per_page"], 50)
            self.assertEqual(len(d1["items"]), 50)
            self.assertEqual(d1["items"][0]["index"], 1)
            self.assertEqual(d1["items"][49]["index"], 50)
            self.assertEqual(d1["items"][0]["title_fa"], persian_title)
            self.assertEqual(d1["last_upload_shamsi"], fake_media[0]["upload_shamsi"])
            mock_list.assert_called_with(origin_url="http://testserver", force_refresh=False)

            # 3. Page 2
            r_p2 = self.client.get("/api/admin/media?page=2&per_page=50", cookies=self.cookies)
            self.assertEqual(r_p2.status_code, 200)
            d2 = r_p2.json()
            self.assertEqual(d2["page"], 2)
            self.assertEqual(len(d2["items"]), 50)
            self.assertEqual(d2["items"][0]["index"], 51)
            self.assertEqual(d2["items"][49]["index"], 100)

            # 4. Out-of-bounds page clamped to last page
            r_p99 = self.client.get("/api/admin/media?page=99&per_page=50", cookies=self.cookies)
            self.assertEqual(r_p99.status_code, 200)
            d99 = r_p99.json()
            self.assertEqual(d99["page"], 3)
            self.assertEqual(len(d99["items"]), 20)
            self.assertEqual(d99["items"][0]["index"], 101)
            self.assertEqual(d99["items"][-1]["index"], 120)

            # 5. Search by filename
            r_fn = self.client.get("/api/admin/media?q=barbell_squat", cookies=self.cookies)
            self.assertEqual(r_fn.status_code, 200)
            dfn = r_fn.json()
            self.assertEqual(dfn["filtered_count"], 1)
            self.assertEqual(dfn["items"][0]["filename"], "barbell_squat_test.jpg")
            self.assertEqual(dfn["items"][0]["type"], "image")

            # 6. Search by Persian title
            r_fa = self.client.get(f"/api/admin/media?q={persian_title}", cookies=self.cookies)
            self.assertEqual(r_fa.status_code, 200)
            dfa = r_fa.json()
            self.assertGreaterEqual(dfa["filtered_count"], 1)
            self.assertTrue(any(it["filename"] == fake_media[0]["filename"] for it in dfa["items"]))

            # 7. Force refresh flag forwarded to s3.list_media
            r_ref = self.client.get("/api/admin/media?page=1&refresh=1", cookies=self.cookies)
            self.assertEqual(r_ref.status_code, 200)
            mock_list.assert_called_with(origin_url="http://testserver", force_refresh=True)

            # 8. per_page clamped into [10, 200]
            r_low = self.client.get("/api/admin/media?per_page=1", cookies=self.cookies)
            self.assertEqual(r_low.json()["per_page"], 10)
            r_high = self.client.get("/api/admin/media?per_page=999", cookies=self.cookies)
            self.assertEqual(r_high.json()["per_page"], 200)

    def test_render_dashboard_page_legacy_non_lazy_compatibility(self):
        sample_media = _make_fake_media(2)
        html_out = render_dashboard_page(
            trainers=[],
            total_size_mb="0.00",
            last_activity="-",
            media_list=sample_media,
            total_media_size_mb="2.50",
            default_tab="media",
            origin_url="https://backup.nemovapp.ir",
            sms_list=[],
            total_sms_remaining=0,
            total_sms_sent=0,
            sms_logs=[],
            sms_recharges=[],
            media_lazy=False,
        )
        self.assertIn("var MEDIA_LAZY = false;", html_out)
        self.assertIn('id="mediaTable"', html_out)
        self.assertIn("exercise_fitamin_0005_cf5ebc4d.mp4", html_out)
        self.assertIn("barbell_squat_test.jpg", html_out)
        self.assertIn('href="/dashboard?tab=media&refresh=1"', html_out)
        self.assertIn("🎬 بانک رسانه‌ها و ویدیوهای حرکات (2)", html_out)


if __name__ == "__main__":
    unittest.main()
