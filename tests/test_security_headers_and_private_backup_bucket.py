"""Unit tests for HTTP security headers and private backup bucket separation."""

from __future__ import annotations

import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import db as rf_db  # noqa: E402
import main as rf_main  # noqa: E402
from s3_storage import ArvanS3Storage  # noqa: E402
from nemov_license_server.app.config import Settings  # noqa: E402
from nemov_license_server.app.crypto import Ed25519KeyManager  # noqa: E402
from nemov_license_server.app.main import create_app  # noqa: E402


EXPECTED_SECURITY_HEADERS = {
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "x-content-type-options": "nosniff",
    "x-frame-options": "SAMEORIGIN",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


class _FakeS3Client:
    """In-memory multi-bucket S3 stub recording objects, ACLs, and bucket calls."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], dict] = {}
        self.deleted_calls: list[tuple[str, str]] = []
        self.presigned_calls: list[dict] = []

    def head_object(self, Bucket: str, Key: str) -> dict:
        item = self.objects.get((Bucket, Key))
        if item is None:
            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}},
                "HeadObject",
            )
        return {
            "ContentLength": len(item["Body"]),
            "ContentType": item.get("ContentType", "application/octet-stream"),
        }

    def put_object(
        self,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str = "",
        ACL: str = "",
        CacheControl: str = "",
    ) -> dict:
        self.objects[(Bucket, Key)] = {
            "Body": Body,
            "ContentType": ContentType,
            "ACL": ACL,
            "CacheControl": CacheControl,
        }
        return {"ETag": "fake"}

    def get_object(self, Bucket: str, Key: str) -> dict:
        item = self.objects.get((Bucket, Key))
        if item is None:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "The specified key does not exist."}},
                "GetObject",
            )
        return {"Body": io.BytesIO(item["Body"])}

    def delete_object(self, Bucket: str, Key: str) -> dict:
        self.deleted_calls.append((Bucket, Key))
        self.objects.pop((Bucket, Key), None)
        return {}

    def generate_presigned_url(self, ClientMethod: str, Params: dict, ExpiresIn: int, HttpMethod: str) -> str:
        self.presigned_calls.append(
            {"method": ClientMethod, "params": dict(Params), "expires_in": ExpiresIn, "http_method": HttpMethod}
        )
        return f"https://fake-s3.local/{Params['Bucket']}/{Params['Key']}"


class TestSecurityHeaders(unittest.TestCase):
    """Verifies Grade A+ security headers across cloud and license servers."""

    def setUp(self):
        self._td = Path(tempfile.mkdtemp(prefix="nemov_sec_hdr_"))
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = self._td / "cloud_sec.db"
        self._temp_db = rf_db.DatabaseManager()
        self._temp_db.use_pg = False
        self._temp_db.init_and_seed()
        self._db_patch = patch.object(rf_main, "db", self._temp_db)
        self._db_patch.start()
        self.cloud_client = TestClient(rf_main.app, follow_redirects=False)

        lic_settings = Settings(
            database_url=f"sqlite:///{self._td / 'lic_sec.db'}",
            ed25519_private_key_b64="",
            dev_key_path=self._td / ".dev_key",
            session_secret_key="test_secret_key_for_security_headers",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            trial_days=5,
            grace_days=1,
            max_device_switches_per_month=5,
            otp_expiry_seconds=300,
            otp_cooldown_seconds=60,
        )
        self.license_app = create_app(
            key_manager=Ed25519KeyManager.generate(),
            settings=lic_settings,
        )
        self.license_client = TestClient(self.license_app, follow_redirects=False)

    def tearDown(self):
        self._db_patch.stop()
        rf_db.LOCAL_SQLITE = self._orig_sqlite
        rf_main.app.reset_license_app()
        try:
            self.license_app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self._td, ignore_errors=True)

    def _assert_security_headers(self, response, context: str) -> None:
        for hdr, expected in EXPECTED_SECURITY_HEADERS.items():
            self.assertEqual(
                response.headers.get(hdr),
                expected,
                f"Header mismatch for {hdr!r} on {context}",
            )

    def test_cloud_server_endpoints_emit_all_security_headers(self):
        for method, path, headers in (
            ("GET", "/health", {"host": "nemovapp.ir"}),
            ("GET", "/", {"host": "nemovapp.ir"}),
            ("GET", "/definitely-missing-route-404", {"host": "nemovapp.ir"}),
            ("GET", "/robots.txt", {"host": "storage.nemovapp.ir"}),
            ("GET", "/dashboard", {"host": "backup.nemovapp.ir"}),
        ):
            resp = self.cloud_client.request(method, path, headers=headers)
            self._assert_security_headers(resp, f"cloud {method} {path}")

    def test_license_server_endpoints_and_host_dispatch_emit_security_headers(self):
        for path in ("/health", "/nonexistent-license-route-404"):
            resp = self.license_client.get(path)
            self._assert_security_headers(resp, f"license {path}")

        # Verify HostDispatchASGI routes `license.nemovapp.ir` to license server with headers
        with patch.object(rf_main.app, "get_license_app", return_value=self.license_app):
            routed = self.cloud_client.get("/health", headers={"host": "license.nemovapp.ir"})
            self.assertEqual(routed.status_code, 200)
            self._assert_security_headers(routed, "HostDispatchASGI license.nemovapp.ir /health")

    def test_health_reports_boolean_flag_and_hides_private_backup_bucket_name(self):
        fake_s3 = ArvanS3Storage()
        fake_s3.bucket = "nemov-storage"
        fake_s3.backup_bucket = "secret-private-backup-bucket"

        with patch.object(rf_main, "s3", fake_s3):
            resp = self.cloud_client.get("/health")
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertIs(payload.get("s3_backup_bucket_separated"), True)
        self.assertNotIn("secret-private-backup-bucket", resp.text)


class TestPrivateBackupBucketSeparation(unittest.TestCase):
    """Verifies isolated private backup bucket writes, legacy fallback reads, and media isolation."""

    def test_default_env_keeps_backup_bucket_equal_to_media_bucket(self):
        for env_overrides in (
            {"S3_BUCKET": "nemov-storage"},
            {"S3_BUCKET": "nemov-storage", "S3_BACKUP_BUCKET": "   "},
        ):
            with patch.dict(os.environ, env_overrides, clear=True):
                storage = ArvanS3Storage()
            self.assertEqual(storage.bucket, "nemov-storage")
            self.assertEqual(storage.backup_bucket, "nemov-storage")
            self.assertFalse(storage.is_backup_bucket_separated())
            self.assertEqual(storage._backup_read_buckets(), ["nemov-storage"])

    def test_separated_backup_bucket_writes_private_reads_fallback_and_isolates_media(self):
        with patch.dict(
            os.environ,
            {
                "S3_BUCKET": "nemov-storage",
                "S3_BACKUP_BUCKET": "nemov-backups",
                "S3_ACCESS_KEY": "ak",
                "S3_SECRET_KEY": "sk",
            },
            clear=True,
        ):
            storage = ArvanS3Storage()

        fake_client = _FakeS3Client()
        storage._client = fake_client

        self.assertTrue(storage.is_backup_bucket_separated())
        self.assertEqual(storage._backup_read_buckets(), ["nemov-backups", "nemov-storage"])

        # 1. Seed a legacy backup in public media bucket; verify read/exists falls back gracefully
        fake_client.put_object(
            Bucket="nemov-storage",
            Key="backups/09120000001/nemov.db",
            Body=b"LEGACY_DB",
            ACL="private",
        )
        fake_client.put_object(
            Bucket="nemov-storage",
            Key="backups/09120000001/history/rev_1.db",
            Body=b"LEGACY_REV1",
            ACL="private",
        )
        self.assertTrue(storage.backup_exists("09120000001"))
        self.assertEqual(storage.download_backup("09120000001"), b"LEGACY_DB")
        self.assertEqual(
            storage.download_backup_snapshot("backups/09120000001/history/rev_1.db"),
            b"LEGACY_REV1",
        )

        # 2. New writes must go ONLY to nemov-backups with ACL="private"
        storage.upload_backup("09120000001", b"NEW_PRIVATE_DB")
        snap_key = storage.upload_backup_snapshot("09120000001", 2, b"NEW_PRIVATE_REV2")
        self.assertEqual(snap_key, "backups/09120000001/history/rev_2.db")

        self.assertEqual(
            fake_client.objects[("nemov-backups", "backups/09120000001/nemov.db")]["ACL"],
            "private",
        )
        self.assertEqual(
            fake_client.objects[("nemov-backups", "backups/09120000001/history/rev_2.db")]["ACL"],
            "private",
        )
        self.assertNotIn(("nemov-storage", "backups/09120000001/history/rev_2.db"), fake_client.objects)
        # Newer private backup takes precedence over legacy bucket copy
        self.assertEqual(storage.download_backup("09120000001"), b"NEW_PRIVATE_DB")

        # 3. Media operations stay strictly on nemov-storage
        storage.upload_media("squat.mp4", b"VIDEO_BYTES", "video/mp4", is_image=False)
        self.assertIn(("nemov-storage", "video/squat.mp4"), fake_client.objects)
        self.assertNotIn(("nemov-backups", "video/squat.mp4"), fake_client.objects)
        self.assertEqual(storage.head_media("squat.mp4")["size"], len(b"VIDEO_BYTES"))
        self.assertIn("nemov-storage.s3.ir-central1.arvanstorage.ir/video/squat.mp4", storage.get_public_media_url("squat.mp4"))

        presigned = storage.generate_presigned_upload_url("bench.mp4", "video/mp4", is_image=False)
        self.assertIn("/nemov-storage/video/bench.mp4", presigned["upload_url"])
        self.assertEqual(fake_client.presigned_calls[-1]["params"]["Bucket"], "nemov-storage")

        # delete_object_key on non-backup prefix deletes ONLY from nemov-storage
        storage.delete_object_key("video/squat.mp4")
        self.assertNotIn(("nemov-storage", "video/squat.mp4"), fake_client.objects)
        self.assertNotIn(("nemov-backups", "video/squat.mp4"), fake_client.deleted_calls)

        # 4. Deleting backups removes from BOTH nemov-backups and legacy nemov-storage
        storage.delete_object_key("backups/09120000001/history/rev_1.db")
        self.assertNotIn(("nemov-storage", "backups/09120000001/history/rev_1.db"), fake_client.objects)

        storage.delete_backup("09120000001")
        self.assertNotIn(("nemov-backups", "backups/09120000001/nemov.db"), fake_client.objects)
        self.assertNotIn(("nemov-storage", "backups/09120000001/nemov.db"), fake_client.objects)
        self.assertFalse(storage.backup_exists("09120000001"))


if __name__ == "__main__":
    unittest.main()
