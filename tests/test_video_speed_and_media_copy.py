"""Unit tests for S3 Cache-Control, server-side copy_media API, and video/image player UX."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import db as rf_db  # noqa: E402
import main as rf_main  # noqa: E402
from s3_storage import ArvanS3Storage, MEDIA_OBJECT_CACHE_CONTROL, _normalize_public_base_url  # noqa: E402
from templates_renderer import render_image_viewer, render_video_player  # noqa: E402


EXPECTED_CACHE_CONTROL = "public, max-age=31536000, immutable"


class _FakeMediaS3Client:
    """In-memory S3 client recording put_object, copy_object, head_object, delete_object, and presign calls."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], dict] = {}
        self.copy_calls: list[dict] = []
        self.delete_calls: list[tuple[str, str]] = []
        self.presign_calls: list[dict] = []

    def put_object(self, **kwargs) -> dict:
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = {
            "Body": kwargs.get("Body", b""),
            "ContentType": kwargs.get("ContentType", ""),
            "ACL": kwargs.get("ACL", ""),
            "CacheControl": kwargs.get("CacheControl", ""),
        }
        return {"ETag": "fake"}

    def head_object(self, Bucket: str, Key: str) -> dict:
        item = self.objects.get((Bucket, Key))
        if item is None:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
        return {
            "ContentLength": len(item["Body"]),
            "ContentType": item.get("ContentType", ""),
        }

    def copy_object(self, **kwargs) -> dict:
        self.copy_calls.append(dict(kwargs))
        src = kwargs["CopySource"]
        src_item = self.objects.get((src["Bucket"], src["Key"]))
        if src_item is None:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "Not Found"}}, "CopyObject")
        self.objects[(kwargs["Bucket"], kwargs["Key"])] = {
            "Body": src_item["Body"],
            "ContentType": kwargs.get("ContentType", ""),
            "ACL": kwargs.get("ACL", ""),
            "CacheControl": kwargs.get("CacheControl", ""),
        }
        return {"CopyObjectResult": {"ETag": "copied"}}

    def delete_object(self, Bucket: str, Key: str) -> dict:
        self.delete_calls.append((Bucket, Key))
        self.objects.pop((Bucket, Key), None)
        return {}

    def generate_presigned_url(self, ClientMethod: str, Params: dict, ExpiresIn: int, HttpMethod: str) -> str:
        self.presign_calls.append({
            "method": ClientMethod,
            "params": dict(Params),
            "expires_in": ExpiresIn,
            "http_method": HttpMethod,
        })
        return f"https://nemov-storage.s3.ir-central1.arvanstorage.ir/{Params['Key']}?sig=ok"


class TestS3CacheControlAndCopyMedia(unittest.TestCase):
    """Covers immutable Cache-Control on uploads/presign and server-side copy_media."""

    def _make_storage(self) -> tuple[ArvanS3Storage, _FakeMediaS3Client]:
        storage = ArvanS3Storage()
        storage.bucket = "nemov-storage"
        storage.access_key = "ak"
        storage.secret_key = "sk"
        fake_client = _FakeMediaS3Client()
        storage._client = fake_client
        storage._media_cache = ([{"filename": "stale.mp4"}], "1.00")
        return storage, fake_client

    def test_constant_and_upload_media_set_immutable_cache_control(self):
        self.assertEqual(MEDIA_OBJECT_CACHE_CONTROL, EXPECTED_CACHE_CONTROL)
        storage, fake_client = self._make_storage()

        storage.upload_media("clip.mp4", b"video-data", "video/mp4", is_image=False)
        obj = fake_client.objects[("nemov-storage", "video/clip.mp4")]
        self.assertEqual(obj["CacheControl"], EXPECTED_CACHE_CONTROL)
        self.assertEqual(obj["ACL"], "public-read")
        self.assertEqual(obj["ContentType"], "video/mp4")
        self.assertIsNone(storage._media_cache)

    def test_generate_presigned_upload_url_signs_and_returns_cache_control(self):
        storage, fake_client = self._make_storage()

        res = storage.generate_presigned_upload_url("pose.jpg", "image/jpeg", is_image=True, expires_in=600)
        self.assertEqual(res["key"], "image/pose.jpg")
        self.assertEqual(res["headers"]["Cache-Control"], EXPECTED_CACHE_CONTROL)
        self.assertEqual(res["headers"]["Content-Type"], "image/jpeg")
        self.assertEqual(res["headers"]["x-amz-acl"], "public-read")
        signed_params = fake_client.presign_calls[-1]["params"]
        self.assertEqual(signed_params["CacheControl"], EXPECTED_CACHE_CONTROL)
        self.assertEqual(signed_params["ACL"], "public-read")
        self.assertEqual(signed_params["ContentType"], "image/jpeg")
        self.assertIsNone(storage._media_cache)

    def test_copy_media_unconfigured_and_missing_source(self):
        unconf = ArvanS3Storage()
        unconf.access_key = ""
        unconf.secret_key = ""
        with self.assertRaises(RuntimeError):
            unconf.copy_media("a.mp4", "b.mp4")

        storage, _ = self._make_storage()
        with self.assertRaises(FileNotFoundError):
            storage.copy_media("missing.mp4", "dst.mp4")

    def test_copy_media_preserves_ctype_replaces_metadata_and_handles_delete_source(self):
        storage, fake_client = self._make_storage()
        raw = b"x" * 2048
        fake_client.put_object(
            Bucket="nemov-storage",
            Key="video/exercise_pulse_4802.mp4",
            Body=raw,
            ContentType="video/webm",
            ACL="public-read",
        )

        # Copy without deleting source & preserve source ContentType
        res_keep = storage.copy_media(
            "exercise_pulse_4802.mp4",
            "exercise_corrective_4802.mp4",
            is_image=False,
            content_type=None,
            delete_source=False,
        )
        self.assertEqual(res_keep, {
            "src_key": "video/exercise_pulse_4802.mp4",
            "dst_key": "video/exercise_corrective_4802.mp4",
            "content_type": "video/webm",
            "size": 2048,
            "deleted_source": False,
        })
        self.assertIn(("nemov-storage", "video/exercise_pulse_4802.mp4"), fake_client.objects)
        copied_obj = fake_client.objects[("nemov-storage", "video/exercise_corrective_4802.mp4")]
        self.assertEqual(copied_obj["CacheControl"], EXPECTED_CACHE_CONTROL)
        self.assertEqual(copied_obj["ACL"], "public-read")
        self.assertEqual(copied_obj["ContentType"], "video/webm")
        copy_kwargs = fake_client.copy_calls[-1]
        self.assertEqual(copy_kwargs["MetadataDirective"], "REPLACE")
        self.assertEqual(copy_kwargs["CacheControl"], EXPECTED_CACHE_CONTROL)
        self.assertEqual(copy_kwargs["CopySource"], {"Bucket": "nemov-storage", "Key": "video/exercise_pulse_4802.mp4"})
        self.assertEqual(fake_client.delete_calls, [])
        self.assertIsNone(storage._media_cache)

        # Self-copy with delete_source=True MUST NOT delete the object
        storage._media_cache = ([{"filename": "stale.mp4"}], "1.00")
        res_self = storage.copy_media(
            "exercise_corrective_4802.mp4",
            "exercise_corrective_4802.mp4",
            is_image=False,
            content_type="video/mp4",
            delete_source=True,
        )
        self.assertFalse(res_self["deleted_source"])
        self.assertEqual(res_self["content_type"], "video/mp4")
        self.assertIn(("nemov-storage", "video/exercise_corrective_4802.mp4"), fake_client.objects)
        self.assertEqual(fake_client.delete_calls, [])
        self.assertIsNone(storage._media_cache)

        # Copy with delete_source=True and src != dst deletes source
        res_move = storage.copy_media(
            "exercise_pulse_4802.mp4",
            "exercise_final_4802.mp4",
            is_image=False,
            delete_source=True,
        )
        self.assertTrue(res_move["deleted_source"])
        self.assertNotIn(("nemov-storage", "video/exercise_pulse_4802.mp4"), fake_client.objects)
        self.assertIn(("nemov-storage", "video/exercise_final_4802.mp4"), fake_client.objects)
        self.assertEqual(fake_client.delete_calls, [("nemov-storage", "video/exercise_pulse_4802.mp4")])

        # Image copy uses image/ prefix and fallback image/jpeg
        fake_client.put_object(
            Bucket="nemov-storage",
            Key="image/src.jpg",
            Body=b"img-bytes",
            ContentType="",
            ACL="public-read",
        )
        res_img = storage.copy_media("src.jpg", "dst.jpg", is_image=True)
        self.assertEqual(res_img["src_key"], "image/src.jpg")
        self.assertEqual(res_img["dst_key"], "image/dst.jpg")
        self.assertEqual(res_img["content_type"], "image/jpeg")


class TestApiMediaCopyEndpoint(unittest.TestCase):
    """Covers POST /api/media/copy auth, validation, errors, and media_index sync on isolated SQLite."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = Path(self._td.name) / "media_copy_test.db"
        self._temp_db = rf_db.DatabaseManager()
        self._temp_db.use_pg = False
        self._temp_db.init_and_seed()
        self._db_patch = patch.object(rf_main, "db", self._temp_db)
        self._db_patch.start()
        self.client = TestClient(rf_main.app, follow_redirects=False)
        self.headers = {"X-API-Key": rf_main.PRIMARY_SECRET_API_KEY}

    def tearDown(self):
        self._db_patch.stop()
        rf_db.LOCAL_SQLITE = self._orig_sqlite
        self._td.cleanup()

    def test_copy_endpoint_auth_validation_and_error_codes(self):
        # 401 invalid / missing API key
        self.assertEqual(
            self.client.post("/api/media/copy", json={"src_filename": "a.mp4", "dst_filename": "b.mp4"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/media/copy",
                json={"src_filename": "a.mp4", "dst_filename": "b.mp4"},
                headers={"X-API-Key": "invalid"},
            ).status_code,
            401,
        )

        # 400 path traversal / empty filenames on either src or dst
        for bad in ("", "   ", "../secret.mp4", "dir/file.mp4", "dir\\file.mp4"):
            r_src = self.client.post(
                "/api/media/copy",
                json={"src_filename": bad, "dst_filename": "ok.mp4"},
                headers=self.headers,
            )
            self.assertEqual(r_src.status_code, 400, f"bad src={bad!r}")
            r_dst = self.client.post(
                "/api/media/copy",
                json={"src_filename": "ok.mp4", "dst_filename": bad},
                headers=self.headers,
            )
            self.assertEqual(r_dst.status_code, 400, f"bad dst={bad!r}")

        # 400 non-object / malformed JSON body
        r_bad_json = self.client.post(
            "/api/media/copy",
            content=b"not-json",
            headers={**self.headers, "Content-Type": "application/json"},
        )
        self.assertEqual(r_bad_json.status_code, 400)

        # 503 unconfigured S3
        no_s3 = ArvanS3Storage()
        no_s3.access_key = ""
        no_s3.secret_key = ""
        with patch.object(rf_main, "s3", no_s3):
            r_503 = self.client.post(
                "/api/media/copy",
                json={"src_filename": "a.mp4", "dst_filename": "b.mp4"},
                headers=self.headers,
            )
            self.assertEqual(r_503.status_code, 503)

        # 404 missing source object
        storage = ArvanS3Storage()
        storage.bucket = "nemov-storage"
        storage.access_key = "ak"
        storage.secret_key = "sk"
        storage._client = _FakeMediaS3Client()
        with patch.object(rf_main, "s3", storage):
            r_404 = self.client.post(
                "/api/media/copy",
                json={"src_filename": "missing.mp4", "dst_filename": "dst.mp4"},
                headers=self.headers,
            )
            self.assertEqual(r_404.status_code, 404)
            self.assertEqual(r_404.json()["detail"], "فایل مبدا یافت نشد.")

    def test_copy_endpoint_200_syncs_media_index_and_supports_persian_and_self_copy(self):
        storage = ArvanS3Storage()
        storage.bucket = "nemov-storage"
        storage.access_key = "ak"
        storage.secret_key = "sk"
        fake_client = _FakeMediaS3Client()
        storage._client = fake_client
        fake_client.put_object(
            Bucket="nemov-storage",
            Key="video/exercise_pulse_4802.mp4",
            Body=b"0" * (1024 * 1024),
            ContentType="video/mp4",
            ACL="public-read",
        )
        self._temp_db.upsert_media_index_item(
            filename="exercise_pulse_4802.mp4",
            media_type="video",
            title_fa="حرکت مبدا",
            file_size_mb=1.0,
            upload_date="2026-12-01T00:00:00+00:00",
            upload_shamsi="1405/09/10 03:30",
        )

        with patch.object(rf_main, "s3", storage):
            # 1. Copy (keep source)
            r_copy = self.client.post(
                "/api/media/copy",
                json={
                    "src_filename": "exercise_pulse_4802.mp4",
                    "dst_filename": "exercise_corrective_4802.mp4",
                    "delete_source": False,
                },
                headers=self.headers,
            )
            self.assertEqual(r_copy.status_code, 200)
            body = r_copy.json()
            self.assertTrue(body["success"])
            self.assertEqual(body["src_filename"], "exercise_pulse_4802.mp4")
            self.assertEqual(body["dst_filename"], "exercise_corrective_4802.mp4")
            self.assertEqual(body["url"], "http://testserver/video/exercise_corrective_4802.mp4")
            self.assertFalse(body["deleted_source"])
            self.assertEqual(body["size_mb"], 1.0)
            self.assertEqual(self._temp_db.get_media_index_stats()["total_count"], 2)

            # 2. Self-copy with delete_source=True must preserve index row and S3 object
            r_self = self.client.post(
                "/api/media/copy",
                json={
                    "src_filename": "exercise_corrective_4802.mp4",
                    "dst_filename": "exercise_corrective_4802.mp4",
                    "delete_source": True,
                },
                headers=self.headers,
            )
            self.assertEqual(r_self.status_code, 200)
            self.assertFalse(r_self.json()["deleted_source"])
            self.assertEqual(self._temp_db.get_media_index_stats()["total_count"], 2)

            # 3. Move with string delete_source="true" removes source from S3 and media_index
            r_move = self.client.post(
                "/api/media/copy",
                json={
                    "src_filename": "exercise_pulse_4802.mp4",
                    "dst_filename": "حرکت_اصلاحی_تست.mp4",
                    "delete_source": "true",
                },
                headers=self.headers,
            )
            self.assertEqual(r_move.status_code, 200)
            self.assertTrue(r_move.json()["deleted_source"])
            self.assertEqual(r_move.json()["url"], "http://testserver/video/حرکت_اصلاحی_تست.mp4")
            self.assertEqual(self._temp_db.query_media_index(q="exercise_pulse_4802")["filtered_count"], 0)
            self.assertEqual(self._temp_db.query_media_index(q="حرکت_اصلاحی_تست")["filtered_count"], 1)

            # 4. Image copy with is_image="true"
            fake_client.put_object(
                Bucket="nemov-storage",
                Key="image/اسکوات.jpg",
                Body=b"1" * 512,
                ContentType="image/jpeg",
                ACL="public-read",
            )
            r_img = self.client.post(
                "/api/media/copy",
                json={
                    "src_filename": "اسکوات.jpg",
                    "dst_filename": "اسکوات_جدید.jpg",
                    "is_image": "true",
                },
                headers=self.headers,
            )
            self.assertEqual(r_img.status_code, 200)
            self.assertEqual(r_img.json()["url"], "http://testserver/image/اسکوات_جدید.jpg")
            img_item = self._temp_db.query_media_index(q="اسکوات_جدید")["items"][0]
            self.assertEqual(img_item["type"], "image")


class TestVideoAndImagePlayerTemplates(unittest.TestCase):
    """Covers preconnect hints, spinner/error overlays, RTL, CSS hygiene, and XSS escaping."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = Path(self._td.name) / "player_test.db"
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

    def test_render_video_player_preconnect_overlays_rtl_and_css_hygiene(self):
        stream_url = "https://nemov-storage.s3.ir-central1.arvanstorage.ir/video/exercise_corrective_4802.mp4"
        html_out = render_video_player("حرکت اصلاحی", stream_url, "exercise_corrective_4802.mp4")

        self.assertIn('lang="fa" dir="rtl"', html_out)
        self.assertIn(
            '<link rel="preconnect" href="https://nemov-storage.s3.ir-central1.arvanstorage.ir" crossorigin>',
            html_out,
        )
        self.assertIn(
            '<link rel="dns-prefetch" href="https://nemov-storage.s3.ir-central1.arvanstorage.ir">',
            html_out,
        )
        self.assertIn('id="gymVideo" playsinline preload="auto" loop controls autoplay muted', html_out)
        self.assertIn(f'<source src="{stream_url}" type="video/mp4">', html_out)
        self.assertIn('class="download-btn"', html_out)
        self.assertIn('id="videoLoader"', html_out)
        self.assertIn('id="videoError"', html_out)
        self.assertIn('id="videoRetryBtn"', html_out)
        self.assertIn("@keyframes nemovSpin", html_out)
        self.assertIn("در حال بارگذاری ویدیو", html_out)
        self.assertIn("خطا در بارگذاری ویدیو", html_out)
        self.assertIn("تلاش مجدد", html_out)
        self.assertIn("loadeddata", html_out)
        self.assertIn("canplay", html_out)
        self.assertIn("playing", html_out)
        self.assertIn("waiting", html_out)
        self.assertIn("querySelector('source')", html_out)
        self.assertIn("video.load();", html_out)
        self.assertNotIn("border: dashed", html_out.lower())
        # Ensure zero #RRGGBBAA 8-digit hex colors inside <style>
        style_match = re.search(r"<style>(.*?)</style>", html_out, re.DOTALL)
        self.assertIsNotNone(style_match)
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{8}\b", style_match.group(1)))

    def test_render_video_player_xss_escaping_and_non_http_url(self):
        evil_title = '<script>alert("x")</script>'
        evil_url = 'https://cdn.example.com/a.mp4" onmouseover="alert(1)'
        html_out = render_video_player(evil_title, evil_url, "evil.mp4")

        self.assertNotIn("<script>alert", html_out)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", html_out)
        self.assertNotIn('onmouseover="alert(1)"', html_out)

        rel_html = render_video_player("عنوان", "/video/local.mp4", "local.mp4")
        self.assertNotIn('rel="preconnect"', rel_html)
        self.assertNotIn('rel="dns-prefetch"', rel_html)

    def test_get_video_route_renders_upgraded_player(self):
        resp = self.client.get(
            "/video/exercise_corrective_4802.mp4",
            headers={"Accept": "text/html,application/xhtml+xml"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("public, max-age=86400", resp.headers.get("cache-control", ""))
        self.assertIn('rel="preconnect"', resp.text)
        self.assertIn('rel="dns-prefetch"', resp.text)
        self.assertIn('id="videoLoader"', resp.text)
        self.assertIn('id="videoError"', resp.text)
        self.assertIn('id="videoRetryBtn"', resp.text)

    def test_render_image_viewer_preconnect_and_escaping(self):
        img_url = "https://nemov-storage.s3.ir-central1.arvanstorage.ir/image/squat.jpg"
        html_out = render_image_viewer('<b>اسکوات</b>', img_url)
        self.assertIn(
            '<link rel="preconnect" href="https://nemov-storage.s3.ir-central1.arvanstorage.ir" crossorigin>',
            html_out,
        )
        self.assertIn(
            '<link rel="dns-prefetch" href="https://nemov-storage.s3.ir-central1.arvanstorage.ir">',
            html_out,
        )
        self.assertIn("&lt;b&gt;اسکوات&lt;/b&gt;", html_out)
        self.assertNotIn("<b>اسکوات</b>", html_out)

        rel_html = render_image_viewer("تست", "/image/local.jpg")
        self.assertNotIn('rel="preconnect"', rel_html)


class TestArvanCdnPublicMediaUrl(unittest.TestCase):
    """Covers S3_PUBLIC_BASE_URL normalization, fallback, encoding, and /video route integration."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = Path(self._td.name) / "cdn_url_test.db"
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

    def test_unset_empty_and_whitespace_public_base_url_preserves_default_s3_url(self):
        base_env = {k: v for k, v in os.environ.items() if k != "S3_PUBLIC_BASE_URL"}
        base_env.update({
            "S3_ENDPOINT": "https://s3.ir-central1.arvanstorage.ir",
            "S3_BUCKET": "nemov-storage",
        })
        cases = (
            ("unset", None),
            ("empty", ""),
            ("whitespace", "   "),
        )
        for label, val in cases:
            env = dict(base_env)
            if val is not None:
                env["S3_PUBLIC_BASE_URL"] = val
            with patch.dict(os.environ, env, clear=True):
                storage = ArvanS3Storage()
                self.assertEqual(storage.public_base_url, "", label)
                self.assertEqual(
                    storage.get_public_media_url("exercise_nemov_0426.mp4", is_image=False),
                    "https://nemov-storage.s3.ir-central1.arvanstorage.ir/video/exercise_nemov_0426.mp4",
                    label,
                )
                self.assertEqual(
                    storage.get_public_media_url("squat.jpg", is_image=True),
                    "https://nemov-storage.s3.ir-central1.arvanstorage.ir/image/squat.jpg",
                    label,
                )

    def test_normalize_and_custom_public_base_url_variants(self):
        self.assertEqual(_normalize_public_base_url("  "), "")
        self.assertEqual(_normalize_public_base_url("///"), "")
        self.assertEqual(_normalize_public_base_url("https://media.nemovapp.ir"), "https://media.nemovapp.ir")
        self.assertEqual(_normalize_public_base_url("https://media.nemovapp.ir/"), "https://media.nemovapp.ir")
        self.assertEqual(_normalize_public_base_url("https://media.nemovapp.ir///"), "https://media.nemovapp.ir")
        self.assertEqual(_normalize_public_base_url("media.nemovapp.ir"), "https://media.nemovapp.ir")
        self.assertEqual(_normalize_public_base_url("  media.nemovapp.ir/  "), "https://media.nemovapp.ir")
        self.assertEqual(_normalize_public_base_url("http://media.nemovapp.ir/"), "http://media.nemovapp.ir")
        self.assertEqual(_normalize_public_base_url("HTTPS://media.nemovapp.ir/"), "HTTPS://media.nemovapp.ir")

        variants = (
            ("https://media.nemovapp.ir", "https://media.nemovapp.ir"),
            ("https://media.nemovapp.ir/", "https://media.nemovapp.ir"),
            ("media.nemovapp.ir", "https://media.nemovapp.ir"),
            ("  ", "https://nemov-storage.s3.ir-central1.arvanstorage.ir"),
        )
        for raw_val, expected_origin in variants:
            with patch.dict(
                os.environ,
                {
                    "S3_ENDPOINT": "https://s3.ir-central1.arvanstorage.ir",
                    "S3_BUCKET": "nemov-storage",
                    "S3_PUBLIC_BASE_URL": raw_val,
                },
                clear=False,
            ):
                storage = ArvanS3Storage()
                self.assertEqual(
                    storage.get_public_media_url("clip.mp4", is_image=False),
                    f"{expected_origin}/video/clip.mp4",
                    f"raw={raw_val!r}",
                )
                self.assertEqual(
                    storage.get_public_media_url("pose.png", is_image=True),
                    f"{expected_origin}/image/pose.png",
                    f"raw={raw_val!r}",
                )

    def test_persian_and_special_filenames_are_percent_encoded(self):
        fname_vid = "اسکوات هالتر #1 (ویرایش).mp4"
        fname_img = "پرس سینه دمبل & فیت 2.jpg"
        with patch.dict(
            os.environ,
            {
                "S3_ENDPOINT": "https://s3.ir-central1.arvanstorage.ir",
                "S3_BUCKET": "nemov-storage",
                "S3_PUBLIC_BASE_URL": "https://media.nemovapp.ir/",
            },
            clear=False,
        ):
            storage = ArvanS3Storage()
            self.assertEqual(
                storage.get_public_media_url(fname_vid, is_image=False),
                f"https://media.nemovapp.ir/video/{quote(fname_vid)}",
            )
            self.assertEqual(
                storage.get_public_media_url(fname_img, is_image=True),
                f"https://media.nemovapp.ir/image/{quote(fname_img)}",
            )

    def test_video_route_html_and_raw_redirect_use_cdn_public_base_url(self):
        expected_url = "https://media.nemovapp.ir/video/exercise_nemov_0426.mp4"
        with patch.dict(
            os.environ,
            {
                "S3_ENDPOINT": "https://s3.ir-central1.arvanstorage.ir",
                "S3_BUCKET": "nemov-storage",
                "S3_PUBLIC_BASE_URL": "https://media.nemovapp.ir",
            },
            clear=False,
        ):
            cdn_storage = ArvanS3Storage()
            with patch.object(rf_main, "s3", cdn_storage):
                html_resp = self.client.get(
                    "/video/exercise_nemov_0426.mp4",
                    headers={"Accept": "text/html,application/xhtml+xml"},
                )
                self.assertEqual(html_resp.status_code, 200)
                self.assertIn(
                    '<link rel="preconnect" href="https://media.nemovapp.ir" crossorigin>',
                    html_resp.text,
                )
                self.assertIn(
                    '<link rel="dns-prefetch" href="https://media.nemovapp.ir">',
                    html_resp.text,
                )
                self.assertIn(f'<source src="{expected_url}"', html_resp.text)
                self.assertIn(f'href="{expected_url}"', html_resp.text)

                raw_resp = self.client.get("/video/exercise_nemov_0426.mp4?raw=1")
                self.assertEqual(raw_resp.status_code, 302)
                self.assertEqual(raw_resp.headers.get("location"), expected_url)


if __name__ == "__main__":
    unittest.main()
