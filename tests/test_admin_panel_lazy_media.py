"""Unit & integration tests for backup.nemovapp.ir media_index metadata table & fast pagination."""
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
                "title_fa": rf_main.resolve_exercise_title(fn),
                "file_size_mb": 1.25,
                "upload_date": f"2026-12-01T10:{idx % 60:02d}:00+00:00",
                "upload_shamsi": f"1405/09/10 13:{idx % 60:02d}",
                "url": f"https://backup.nemovapp.ir/{mtype}/{fn}",
            }
        )
    return items


class TestAdminPanelLazyMedia(unittest.TestCase):
    """Covers media_index metadata DB, <50ms pagination with zero S3 calls, upload/delete sync, and legacy SSR."""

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
            self.assertLess(len(resp.content), 45000)
            html_text = resp.text
            self.assertIn("loadMediaPage", html_text)
            self.assertIn("/api/admin/media", html_text)
            self.assertIn("mediaTableContainer", html_text)
            self.assertIn("mediaPagination", html_text)
            self.assertIn("mediaStatCount", html_text)
            self.assertIn("mediaStatSize", html_text)
            self.assertIn("mediaStatLast", html_text)
            self.assertIn("🔄 بروزرسانی از آروان (S3)", html_text)
            self.assertIn("onclick=\"loadMediaPage(1, true)\"", html_text)
            for label in ("اول", "قبلی", "بعدی", "آخر"):
                self.assertIn(label, html_text)

    def test_initial_dashboard_shows_media_index_count_immediately_without_s3(self):
        self._temp_db.replace_media_index(_make_fake_media(12))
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
            self.assertIn("🎬 بانک رسانه‌ها و ویدیوهای حرکات (12)", resp.text)
            self.assertIn('id="mediaStatCount">12</h3>', resp.text)

    def test_initial_dashboard_falls_back_to_s3_cache_count_when_db_empty(self):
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

    def test_api_admin_media_serves_from_media_index_without_s3_calls(self):
        # 1. Unauthenticated -> 401
        r_401 = self.client.get("/api/admin/media")
        self.assertEqual(r_401.status_code, 401)
        self.assertFalse(r_401.json()["success"])

        fake_media = _make_fake_media(120)
        persian_title = rf_main.resolve_exercise_title(fake_media[0]["filename"])
        self._temp_db.replace_media_index(fake_media)

        with patch.object(rf_main.s3, "list_media", side_effect=AssertionError("S3 must not be called when media_index is populated")) as mock_list:
            # Page 1 (default 50)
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

            # Page 2
            r_p2 = self.client.get("/api/admin/media?page=2&per_page=50", cookies=self.cookies)
            self.assertEqual(r_p2.status_code, 200)
            d2 = r_p2.json()
            self.assertEqual(d2["page"], 2)
            self.assertEqual(len(d2["items"]), 50)
            self.assertEqual(d2["items"][0]["index"], 51)
            self.assertEqual(d2["items"][49]["index"], 100)

            # Out-of-bounds page clamped to last page
            r_p99 = self.client.get("/api/admin/media?page=99&per_page=50", cookies=self.cookies)
            self.assertEqual(r_p99.status_code, 200)
            d99 = r_p99.json()
            self.assertEqual(d99["page"], 3)
            self.assertEqual(len(d99["items"]), 20)
            self.assertEqual(d99["items"][0]["index"], 101)
            self.assertEqual(d99["items"][-1]["index"], 120)

            # Search by filename (case-insensitive)
            r_fn = self.client.get("/api/admin/media?q=BARBELL_SQUAT", cookies=self.cookies)
            self.assertEqual(r_fn.status_code, 200)
            dfn = r_fn.json()
            self.assertEqual(dfn["filtered_count"], 1)
            self.assertEqual(dfn["items"][0]["filename"], "barbell_squat_test.jpg")
            self.assertEqual(dfn["items"][0]["type"], "image")

            # Search by Persian title
            r_fa = self.client.get(f"/api/admin/media?q={persian_title}", cookies=self.cookies)
            self.assertEqual(r_fa.status_code, 200)
            dfa = r_fa.json()
            self.assertGreaterEqual(dfa["filtered_count"], 1)
            self.assertTrue(any(it["filename"] == fake_media[0]["filename"] for it in dfa["items"]))

            # per_page clamping [10, 200]
            self.assertEqual(self.client.get("/api/admin/media?per_page=1", cookies=self.cookies).json()["per_page"], 10)
            self.assertEqual(self.client.get("/api/admin/media?per_page=999", cookies=self.cookies).json()["per_page"], 200)

            # Empty search result edge case
            r_empty = self.client.get("/api/admin/media?q=no_such_exercise_xyz", cookies=self.cookies)
            self.assertEqual(r_empty.status_code, 200)
            self.assertEqual(r_empty.json()["filtered_count"], 0)
            self.assertEqual(r_empty.json()["items"], [])
            self.assertEqual(r_empty.json()["total_pages"], 1)

            self.assertEqual(mock_list.call_count, 0)

    def test_api_admin_media_refresh_replaces_media_index_from_s3(self):
        self._temp_db.replace_media_index(_make_fake_media(5))
        new_media = [
            {
                "filename": "fresh_synced.mp4",
                "type": "video",
                "file_size_mb": 3.5,
                "upload_date": "2026-12-26T12:00:00+00:00",
                "upload_shamsi": "1405/10/05 15:30",
                "url": "https://backup.nemovapp.ir/video/fresh_synced.mp4",
            }
        ]
        with patch.object(rf_main.s3, "list_media", return_value=(new_media, "3.50")) as mock_list:
            r_ref = self.client.get("/api/admin/media?refresh=1", cookies=self.cookies)
            self.assertEqual(r_ref.status_code, 200)
            mock_list.assert_called_once_with(origin_url="http://testserver", force_refresh=True)
            data = r_ref.json()
            self.assertEqual(data["total_count"], 1)
            self.assertEqual(data["total_size_mb"], "3.50")
            self.assertEqual(data["items"][0]["filename"], "fresh_synced.mp4")

        # Subsequent read serves from DB without S3
        self.assertEqual(self._temp_db.get_media_index_stats()["total_count"], 1)

    def test_upload_and_delete_endpoints_sync_media_index(self):
        with patch.object(rf_main.s3, "upload_media") as mock_up, \
             patch.object(rf_main.s3, "delete_media") as mock_del:
            # Upload video
            r_up = self.client.post(
                "/api/media/upload",
                files={"file": ("bench_press.mp4", b"0" * 1024, "video/mp4")},
                data={"filename": "bench_press.mp4"},
                headers={"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
            )
            self.assertEqual(r_up.status_code, 200)
            mock_up.assert_called_once()
            self.assertEqual(self._temp_db.get_media_index_stats()["total_count"], 1)
            q_res = self._temp_db.query_media_index(q="bench_press")
            self.assertEqual(q_res["filtered_count"], 1)
            self.assertEqual(q_res["items"][0]["type"], "video")

            # Delete via form endpoint
            r_del = self.client.post(
                "/api/media/delete",
                data={"filename": "bench_press.mp4", "type": "video"},
                cookies=self.cookies,
            )
            self.assertEqual(r_del.status_code, 303)
            mock_del.assert_called_once_with("bench_press.mp4", is_image=False)
            self.assertEqual(self._temp_db.get_media_index_stats()["total_count"], 0)

            # Upload image then delete via path endpoint
            r_up2 = self.client.post(
                "/api/image/upload",
                files={"file": ("pose.jpg", b"1" * 512, "image/jpeg")},
                data={"filename": "pose.jpg"},
                headers={"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
            )
            self.assertEqual(r_up2.status_code, 200)
            self.assertEqual(self._temp_db.get_media_index_stats()["total_count"], 1)
            r_del2 = self.client.delete(
                "/api/media/delete/pose.jpg",
                headers={"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
            )
            self.assertEqual(r_del2.status_code, 200)
            self.assertEqual(self._temp_db.get_media_index_stats()["total_count"], 0)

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
