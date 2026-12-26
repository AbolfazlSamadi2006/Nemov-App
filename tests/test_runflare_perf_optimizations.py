"""Unit & QA tests for Nemov Runflare server performance optimizations."""
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import db as rf_db  # noqa: E402
import main as rf_main  # noqa: E402
from s3_storage import ArvanS3Storage  # noqa: E402


class TestRunflarePerfOptimizations(unittest.TestCase):
    """Covers media Cache-Control, no redundant head_media, list_media TTL + refresh, and workers=2."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = Path(self._td.name) / "perf_test.db"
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

    def test_serve_video_html_and_raw_skip_head_media_and_set_cache_headers(self):
        with patch.object(rf_main.s3, "head_media", side_effect=AssertionError("head_media must not be called")) as mock_head:
            # Browser HTML view
            r_html = self.client.get(
                "/video/exercise_fitamin_0005_cf5ebc4d.mp4",
                headers={"Accept": "text/html,application/xhtml+xml"},
            )
            self.assertEqual(r_html.status_code, 200)
            self.assertIn("public, max-age=86400", r_html.headers.get("cache-control", ""))
            self.assertIn("nemov-storage", r_html.text)

            # Raw redirect (?raw=1)
            r_raw = self.client.get("/video/exercise_fitamin_0005_cf5ebc4d.mp4?raw=1")
            self.assertEqual(r_raw.status_code, 302)
            self.assertIn("public, max-age=86400", r_raw.headers.get("cache-control", ""))
            self.assertIn("exercise_fitamin_0005_cf5ebc4d.mp4", r_raw.headers.get("location", ""))

            # Download redirect (?download=1) and ?play=1 HTML
            r_dl = self.client.get("/video/test.mp4?download=1")
            self.assertEqual(r_dl.status_code, 302)
            self.assertIn("public, max-age=86400", r_dl.headers.get("cache-control", ""))

            r_play = self.client.get("/video/test.mp4?play=1", headers={"Accept": "*/*"})
            self.assertEqual(r_play.status_code, 200)
            self.assertIn("public, max-age=86400", r_play.headers.get("cache-control", ""))

            # HEAD request -> raw 302 with Cache-Control
            r_head = self.client.head("/video/test.mp4")
            self.assertEqual(r_head.status_code, 302)
            self.assertIn("public, max-age=86400", r_head.headers.get("cache-control", ""))

            mock_head.assert_not_called()

    def test_serve_video_image_extension_redirects_to_image_with_cache(self):
        with patch.object(rf_main.s3, "head_media", side_effect=AssertionError("head_media must not be called")):
            r = self.client.get("/video/pose_preview.jpg")
            self.assertEqual(r.status_code, 302)
            self.assertEqual(r.headers.get("location"), "/image/pose_preview.jpg")
            self.assertIn("public, max-age=86400", r.headers.get("cache-control", ""))

    def test_serve_image_persian_and_unicode_filenames(self):
        with patch.object(rf_main.s3, "head_media", side_effect=AssertionError("head_media must not be called")):
            # Persian URL-encoded filename on /image/ (HTML)
            r_html = self.client.get(
                "/image/%D8%A7%D8%B3%DA%A9%D9%88%D8%A7%D8%AA%20%D8%AA%D8%B3%D8%AA.png?title=",
                headers={"Accept": "text/html"},
            )
            self.assertEqual(r_html.status_code, 200)
            self.assertIn("public, max-age=86400", r_html.headers.get("cache-control", ""))

            # Persian filename on /video/ (?raw=1)
            r_raw = self.client.get("/video/%D8%A7%D8%B3%DA%A9%D9%88%D8%A7%D8%AA%20%D8%AA%D8%B3%D8%AA.mp4?raw=1")
            self.assertEqual(r_raw.status_code, 302)
            self.assertIn("public, max-age=86400", r_raw.headers.get("cache-control", ""))

            # Empty / edge query param on /image/
            r_img_raw = self.client.get("/image/sample.webp?raw=1")
            self.assertEqual(r_img_raw.status_code, 302)
            self.assertIn("public, max-age=86400", r_img_raw.headers.get("cache-control", ""))

    def test_s3_list_media_cache_ttl_600_force_refresh_and_invalidation(self):
        storage = ArvanS3Storage()
        storage.access_key = "test_key"
        storage.secret_key = "test_sec"
        storage.bucket = "test-bucket"

        call_count = 0

        def make_pages(prefix):
            if prefix == "video/":
                return [
                    {
                        "Contents": [
                            {
                                "Key": f"video/ex_{call_count}.mp4",
                                "Size": 1048576,
                                "LastModified": datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
                            }
                        ]
                    }
                ]
            return []

        paginator = MagicMock()
        paginator.paginate.side_effect = lambda Bucket, Prefix: make_pages(Prefix)

        fake_client = MagicMock()

        def get_paginator_side_effect(name):
            nonlocal call_count
            self.assertEqual(name, "list_objects_v2")
            call_count += 1
            return paginator

        fake_client.get_paginator.side_effect = get_paginator_side_effect
        storage._client = fake_client

        # First call populates cache
        items1, total1 = storage.list_media(origin_url="https://storage.nemovapp.ir")
        self.assertEqual(call_count, 1)
        self.assertEqual(items1[0]["filename"], "ex_1.mp4")
        self.assertEqual(total1, "1.00")

        # Second call within default 600s TTL hits cache (e.g. +300s simulated)
        storage._media_cache_time -= 300
        items2, _ = storage.list_media(origin_url="https://storage.nemovapp.ir")
        self.assertEqual(call_count, 1)
        self.assertEqual(items2[0]["filename"], "ex_1.mp4")

        # Force refresh bypasses cache
        items3, _ = storage.list_media(origin_url="https://storage.nemovapp.ir", force_refresh=True)
        self.assertEqual(call_count, 2)
        self.assertEqual(items3[0]["filename"], "ex_2.mp4")

        # Expiry after 600s invalidates cache automatically
        storage._media_cache_time -= 601
        items4, _ = storage.list_media(origin_url="https://storage.nemovapp.ir")
        self.assertEqual(call_count, 3)
        self.assertEqual(items4[0]["filename"], "ex_3.mp4")

        # upload_media & delete_media invalidate cache
        storage.upload_media("new.mp4", b"abc", "video/mp4", is_image=False)
        self.assertIsNone(storage._media_cache)
        storage.list_media()
        self.assertEqual(call_count, 4)

        storage.delete_media("new.mp4", is_image=False)
        self.assertIsNone(storage._media_cache)

    def test_dashboard_refresh_button_and_force_refresh_flag(self):
        fake_media = [
            {
                "filename": "exercise_fitamin_0005_cf5ebc4d.mp4",
                "type": "video",
                "file_size_mb": 0.74,
                "upload_date": "2026-12-01T10:00:00+00:00",
                "upload_shamsi": "1405/09/10 13:30",
                "url": "https://backup.nemovapp.ir/video/exercise_fitamin_0005_cf5ebc4d.mp4",
            }
        ]
        cookies = {rf_main.AUTH_COOKIE_NAME: rf_main.AUTH_SECRET_TOKEN}
        with patch.object(rf_main.db, "get_all_backups", return_value=[]), \
             patch.object(rf_main.db, "get_all_sms_accounts", return_value=[]), \
             patch.object(rf_main.db, "get_sms_logs", return_value=[]), \
             patch.object(rf_main.s3, "list_media", return_value=(fake_media, "0.74")) as mock_list:
            # Initial dashboard HTML uses lazy loading (does not call s3.list_media)
            r_dash = self.client.get("/dashboard?tab=media", cookies=cookies)
            self.assertEqual(r_dash.status_code, 200)
            mock_list.assert_not_called()

            html = r_dash.text
            self.assertIn('dir="rtl"', html)
            self.assertIn('onclick="loadMediaPage(1, true)"', html)
            self.assertIn("🔄 بروزرسانی از آروان (S3)", html)
            # Verify refresh button is inside #panelMedia with responsive wrap & accessible min-height
            panel_match = re.search(r'<div id="panelMedia".*?</div>\s*<div id="panelMessages"', html, re.DOTALL)
            self.assertIsNotNone(panel_match)
            panel_html = panel_match.group(0)
            self.assertIn('onclick="loadMediaPage(1, true)"', panel_html)
            self.assertIn("flex-wrap: wrap", panel_html)
            self.assertIn("min-height: 38px", panel_html)

            # Empty media_index triggers initial sync with force_refresh=False
            r_normal = self.client.get("/api/admin/media?refresh=0", cookies=cookies)
            self.assertEqual(r_normal.status_code, 200)
            mock_list.assert_called_with(origin_url="http://testserver", force_refresh=False)

            # Once media_index is populated, refresh=0 skips S3 completely
            mock_list.reset_mock()
            r_cached = self.client.get("/api/admin/media?refresh=0", cookies=cookies)
            self.assertEqual(r_cached.status_code, 200)
            mock_list.assert_not_called()

            # Explicit refresh=1 forces S3 sync and replaces media_index
            r_ref = self.client.get("/api/admin/media?refresh=1", cookies=cookies)
            self.assertEqual(r_ref.status_code, 200)
            mock_list.assert_called_with(origin_url="http://testserver", force_refresh=True)

    def test_procfile_and_dockerfile_multi_worker_and_spec_excludes_tests(self):
        procfile = (RUNFLARE_DIR / "Procfile").read_text(encoding="utf-8")
        dockerfile = (ROOT_DIR / "nemov_cloud_server" / "Dockerfile").read_text(encoding="utf-8")
        spec_text = (ROOT_DIR / "Nemov.spec").read_text(encoding="utf-8")

        self.assertIn("--workers 2", procfile)
        self.assertIn("main:app", procfile)
        self.assertIn('"--workers", "2"', dockerfile)
        self.assertIn("'tests'", spec_text)

    def test_gzip_middleware_compresses_large_dashboard_html(self):
        fake_media = [
            {
                "filename": f"exercise_fitamin_{idx:04d}_abcd1234.mp4",
                "type": "video",
                "file_size_mb": 0.75,
                "upload_date": "2026-12-01T10:00:00+00:00",
                "upload_shamsi": "1405/09/10 13:30",
                "url": f"https://backup.nemovapp.ir/video/exercise_fitamin_{idx:04d}_abcd1234.mp4",
            }
            for idx in range(250)
        ]
        cookies = {rf_main.AUTH_COOKIE_NAME: rf_main.AUTH_SECRET_TOKEN}
        with patch.object(rf_main.db, "get_all_backups", return_value=[]), \
             patch.object(rf_main.db, "get_all_sms_accounts", return_value=[]), \
             patch.object(rf_main.db, "get_sms_logs", return_value=[]), \
             patch.object(rf_main.s3, "list_media", return_value=(fake_media, "187.50")):
            # 1. Lazy dashboard HTML stays compact (<50KB) and is still gzip-compressed
            r_dash = self.client.get(
                "/dashboard?tab=media",
                cookies=cookies,
                headers={"Accept-Encoding": "gzip"},
            )
            self.assertEqual(r_dash.status_code, 200)
            self.assertEqual(r_dash.headers.get("content-encoding"), "gzip")
            dash_raw = len(r_dash.content)
            dash_wire = int(r_dash.headers.get("content-length", "0"))
            self.assertGreater(dash_raw, 1000)
            self.assertLess(dash_raw, 50000)
            self.assertGreater(dash_wire, 0)
            self.assertLess(dash_wire, dash_raw * 0.5)

            # 2. Large paginated /api/admin/media JSON payload is gzip-compressed efficiently
            r_api = self.client.get(
                "/api/admin/media?per_page=200",
                cookies=cookies,
                headers={"Accept-Encoding": "gzip"},
            )
            self.assertEqual(r_api.status_code, 200)
            self.assertEqual(r_api.headers.get("content-encoding"), "gzip")
            api_raw = len(r_api.content)
            api_wire = int(r_api.headers.get("content-length", "0"))
            self.assertGreater(api_raw, 30000)
            self.assertGreater(api_wire, 0)
            self.assertLess(api_wire, api_raw * 0.4)

    def test_api_media_presign_endpoints_and_validation(self):
        # 1. Invalid API key -> 401
        r_401 = self.client.post(
            "/api/media/presign",
            json={"filename": "ex1.mp4"},
            headers={"X-API-Key": "wrong_key"},
        )
        self.assertEqual(r_401.status_code, 401)

        # 2. Path traversal / empty filename -> 400
        for bad_name in ("", "../secret.mp4", "folder/file.mp4", "a\\b.mp4"):
            r_400 = self.client.post(
                "/api/media/presign",
                json={"filename": bad_name},
                headers={"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
            )
            self.assertEqual(r_400.status_code, 400)

        # 3. Unconfigured S3 -> 503
        storage_no_s3 = ArvanS3Storage()
        storage_no_s3.access_key = ""
        storage_no_s3.secret_key = ""
        with patch.object(rf_main, "s3", storage_no_s3):
            r_503 = self.client.post(
                "/api/media/presign",
                json={"filename": "valid.mp4"},
                headers={"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
            )
            self.assertEqual(r_503.status_code, 503)

        # 4. Valid video, image, and Persian filenames + cache invalidation
        mock_storage = ArvanS3Storage()
        mock_storage._media_cache = ([{"filename": "old.mp4"}], "1.00")
        fake_boto = MagicMock()
        fake_boto.generate_presigned_url.return_value = "https://nemov-storage.s3.ir-central1.arvanstorage.ir/video/ex.mp4?X-Amz-Signature=abc"
        mock_storage._client = fake_boto
        mock_storage.access_key = "k"
        mock_storage.secret_key = "s"

        with patch.object(rf_main, "s3", mock_storage):
            r_vid = self.client.post(
                "/api/media/presign",
                json={"filename": "اسکوات.mp4"},
                headers={"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
            )
            self.assertEqual(r_vid.status_code, 200)
            dv = r_vid.json()
            self.assertTrue(dv["success"])
            self.assertEqual(dv["key"], "video/اسکوات.mp4")
            self.assertEqual(dv["headers"]["Content-Type"], "video/mp4")
            self.assertEqual(dv["headers"]["x-amz-acl"], "public-read")
            self.assertIsNone(mock_storage._media_cache)

            r_img = self.client.post(
                "/api/media/presign",
                json={"filename": "pose.jpg"},
                headers={"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY},
            )
            self.assertEqual(r_img.status_code, 200)
            di = r_img.json()
            self.assertEqual(di["key"], "image/pose.jpg")
            self.assertEqual(di["headers"]["Content-Type"], "image/jpeg")
            self.assertIn("/image/pose.jpg", di["url"])


if __name__ == "__main__":
    unittest.main()
