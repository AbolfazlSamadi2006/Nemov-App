"""Unit tests for direct S3 presigned upload, Keep-Alive fallback, and parallel media sync."""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from nemov.services import cloud_sync_service  # noqa: E402


class _FakeResp:
    def __init__(self, status_code=200, json_data=None):
        self.status_code = status_code
        self._json = json_data or {}

    def json(self):
        return self._json


class TestPresignedAndParallelSync(unittest.TestCase):
    """Covers presigned S3 upload, fallback, transient retry, and parallel ORM-safe sync."""

    def test_video_and_image_direct_presigned_upload_happy_path(self):
        with tempfile.TemporaryDirectory() as td:
            vid_path = Path(td) / "حرکت_تست.mp4"
            vid_path.write_bytes(b"fake_mp4_bytes")
            img_path = Path(td) / "عکس_حرکت.png"
            Image.new("RGB", (64, 64), color=(120, 40, 40)).save(img_path, format="PNG")

            calls = []

            class FakeSess:
                def post(self, url, **kwargs):
                    calls.append(("POST", url, kwargs))
                    fn = kwargs["json_data"]["filename"]
                    kind = "image" if kwargs["json_data"]["is_image"] else "video"
                    return _FakeResp(
                        200,
                        {
                            "success": True,
                            "upload_url": f"https://nemov-storage.s3.ir-central1.arvanstorage.ir/{kind}/{fn}?sig=ok",
                            "headers": {
                                "Content-Type": kwargs["json_data"]["content_type"],
                                "x-amz-acl": "public-read",
                            },
                            "url": f"https://storage.nemovapp.ir/{kind}/{fn}",
                        },
                    )

                def put(self, url, **kwargs):
                    calls.append(("PUT", url, kwargs))
                    return _FakeResp(200)

            with patch.object(cloud_sync_service, "_get_http_session", return_value=FakeSess()):
                ok_v, url_v, fn_v = cloud_sync_service.upload_exercise_video_to_cloud(str(vid_path))
                self.assertTrue(ok_v)
                self.assertEqual(fn_v, "حرکت_تست.mp4")
                self.assertEqual(url_v, "https://storage.nemovapp.ir/video/حرکت_تست.mp4")

                ok_i, url_i, fn_i = cloud_sync_service.upload_exercise_image_to_cloud(str(img_path))
                self.assertTrue(ok_i)
                self.assertEqual(fn_i, "عکس_حرکت.jpg")
                self.assertEqual(url_i, "https://storage.nemovapp.ir/image/عکس_حرکت.jpg")

            # Verify no multipart fallback was triggered when presign succeeded
            post_urls = [c[1] for c in calls if c[0] == "POST"]
            self.assertEqual(len(post_urls), 2)
            self.assertTrue(all(u.endswith("/api/media/presign") for u in post_urls))
            put_calls = [c for c in calls if c[0] == "PUT"]
            self.assertEqual(len(put_calls), 2)
            self.assertEqual(put_calls[0][2]["headers"]["x-amz-acl"], "public-read")

    def test_presign_404_falls_back_gracefully_to_keepalive_multipart(self):
        with tempfile.TemporaryDirectory() as td:
            img_path = Path(td) / "fallback_test.jpg"
            Image.new("RGB", (32, 32), color=(10, 20, 30)).save(img_path, format="JPEG")

            endpoints = []

            class FallbackSess:
                def post(self, url, **kwargs):
                    endpoints.append(url)
                    if url.endswith("/api/media/presign"):
                        return _FakeResp(404)
                    if url.endswith("/api/image/upload"):
                        return _FakeResp(200, {"success": True, "url": "https://storage.nemovapp.ir/image/fallback_test.jpg"})
                    return _FakeResp(500)

                def put(self, url, **kwargs):
                    raise AssertionError("PUT must not be called when presign returns 404")

            with patch.object(cloud_sync_service, "_get_http_session", return_value=FallbackSess()):
                ok, url, fn = cloud_sync_service.upload_exercise_image_to_cloud(str(img_path))

            self.assertTrue(ok)
            self.assertEqual(fn, "fallback_test.jpg")
            self.assertEqual(url, "https://storage.nemovapp.ir/image/fallback_test.jpg")
            self.assertTrue(endpoints[0].endswith("/api/media/presign"))
            self.assertTrue(endpoints[1].endswith("/api/image/upload"))

    def test_presigned_put_retries_on_transient_503_and_connection_reset(self):
        with tempfile.TemporaryDirectory() as td:
            vid_path = Path(td) / "retry_vid.mp4"
            vid_path.write_bytes(b"mp4")

            put_attempts = 0

            class FlakySess:
                def post(self, url, **kwargs):
                    return _FakeResp(200, {
                        "success": True,
                        "upload_url": "https://nemov-storage.s3.ir-central1.arvanstorage.ir/video/retry_vid.mp4",
                        "headers": {"Content-Type": "video/mp4", "x-amz-acl": "public-read"},
                        "url": "https://storage.nemovapp.ir/video/retry_vid.mp4",
                    })

                def put(self, url, **kwargs):
                    nonlocal put_attempts
                    put_attempts += 1
                    if put_attempts == 1:
                        raise ConnectionResetError("WinError 10054 reset")
                    if put_attempts == 2:
                        return _FakeResp(503)
                    return _FakeResp(200)

            with patch.object(cloud_sync_service, "_get_http_session", return_value=FlakySess()), \
                 patch("nemov.services.cloud_sync_service.time.sleep"):
                ok, url, _ = cloud_sync_service.upload_exercise_video_to_cloud(str(vid_path))

            self.assertTrue(ok)
            self.assertEqual(put_attempts, 3)
            self.assertEqual(url, "https://storage.nemovapp.ir/video/retry_vid.mp4")

    def test_parallel_sync_speedup_orm_thread_safety_and_partial_failure(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            exercises = []
            for i in range(1, 6):
                p = td_path / f"ex_{i}.mp4"
                p.write_bytes(b"video")
                exercises.append(SimpleNamespace(
                    id=i,
                    name_fa=f"حرکت {i}",
                    media_path=str(p),
                    video_cloud_url=None,
                    video_url=None,
                ))

            # Add one missing file (resolved path None -> should fail gracefully while others succeed)
            missing_ex = SimpleNamespace(
                id=6,
                name_fa="حرکت گمشده",
                media_path="nonexistent_file_999.mp4",
                video_cloud_url=None,
                video_url=None,
            )
            # Note: is_exercise_media_pending returns False if file is missing on disk, so test a file removed mid-flight
            mid_missing_p = td_path / "vanished.mp4"
            mid_missing_p.write_bytes(b"temp")
            missing_ex.media_path = str(mid_missing_p)
            all_items = exercises + [missing_ex]

            caller_thread = threading.get_ident()
            commit_threads = []
            upload_threads = set()
            sync_events = []

            fake_session = MagicMock()
            fake_session.query.return_value.filter.return_value.all.return_value = all_items
            fake_session.commit.side_effect = lambda: commit_threads.append(threading.get_ident())

            def fake_resolve(path):
                # Remove item 6 right after pending check? Instead keep valid on pending and simulate error in upload
                return path

            def fake_upload(actual_path):
                upload_threads.add(threading.get_ident())
                if actual_path.endswith("vanished.mp4"):
                    return False, "خطای آزمایشی آپلود", "vanished.mp4"
                time.sleep(0.15)
                fn = Path(actual_path).name
                return True, f"https://storage.nemovapp.ir/video/{fn}", fn

            def on_item(eid, name, rg, rb):
                sync_events.append((eid, rg, rb, threading.get_ident()))

            t0 = time.perf_counter()
            with patch.object(cloud_sync_service, "get_session", return_value=fake_session), \
                 patch.object(cloud_sync_service, "mark_data_changed") as mock_dirty, \
                 patch.object(cloud_sync_service, "upload_exercise_media_to_cloud", side_effect=fake_upload):
                succ, fail, errs = cloud_sync_service.sync_all_pending_exercise_media(
                    item_synced_callback=on_item,
                    max_workers=3,
                )
            elapsed = time.perf_counter() - t0

            self.assertEqual(succ, 5)
            self.assertEqual(fail, 1)
            self.assertEqual(len(errs), 1)
            # 5 x 0.15s sequentially = 0.75s; with 3 workers should finish well under 0.55s
            self.assertLess(elapsed, 0.55, f"Expected parallel speedup, got {elapsed:.3f}s")
            # At least 2 distinct worker threads executed uploads
            self.assertGreaterEqual(len(upload_threads), 2)
            # All SQLAlchemy commits and callbacks executed strictly on the caller thread
            self.assertEqual(len(commit_threads), 5)
            self.assertTrue(all(tid == caller_thread for tid in commit_threads))
            self.assertEqual([(e[1], e[2]) for e in sync_events], [(5, 5), (4, 4), (3, 3), (2, 2), (1, 1)])
            self.assertTrue(all(e[3] == caller_thread for e in sync_events))
            self.assertEqual(mock_dirty.call_count, 5)


if __name__ == "__main__":
    unittest.main()
