import os
import uuid
import json
import ssl
import time
import socket
import errno
import http.client
import tempfile
import threading
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image
import config
from nemov.database.connection import get_session, mark_data_changed
from nemov.models.database_models import Exercise

_THREAD_LOCAL = threading.local()

VIDEO_EXTENSIONS = ['.mp4', '.avi', '.mkv', '.webm', '.mov']
IMAGE_EXTENSIONS = ['.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif']


class _HttpResponse:
    """Minimal Keep-Alive response wrapper compatible with presigned & multipart uploads."""

    def __init__(self, status_code: int, content: bytes):
        self.status_code = status_code
        self.content = content

    def json(self):
        return json.loads(self.content.decode("utf-8"))


class _KeepAliveHttpClient:
    """Thread-local stdlib HTTP/1.1 Keep-Alive connection pool (zero external dependencies)."""

    def __init__(self):
        self._conns: dict[tuple[str, str, int], http.client.HTTPConnection] = {}
        self._ssl_ctx = ssl.create_default_context()
        self._ssl_ctx.check_hostname = False
        self._ssl_ctx.verify_mode = ssl.CERT_NONE

    def _get_conn(self, scheme: str, host: str, port: int, timeout: float):
        key = (scheme, host, port)
        conn = self._conns.get(key)
        if conn is None:
            if scheme == "https":
                conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=self._ssl_ctx)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
            self._conns[key] = conn
        else:
            conn.timeout = timeout
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
        return key, conn

    def _drop_conn(self, key: tuple[str, str, int]):
        conn = self._conns.pop(key, None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def request(self, method: str, url: str, body: bytes | None = None, headers: dict | None = None, timeout: float = 30.0) -> _HttpResponse:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        host = parsed.hostname or ""
        port = parsed.port or (443 if scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        req_headers = {"Connection": "keep-alive"}
        if headers:
            req_headers.update(headers)

        key, conn = self._get_conn(scheme, host, port, timeout)
        try:
            conn.request(method, path, body=body, headers=req_headers)
            resp = conn.getresponse()
            data = resp.read()
            if resp.will_close:
                self._drop_conn(key)
            return _HttpResponse(resp.status, data)
        except (http.client.HTTPException, ConnectionResetError, BrokenPipeError):
            # Reopen cleanly once if an idle Keep-Alive socket was closed by peer
            self._drop_conn(key)
            key, conn = self._get_conn(scheme, host, port, timeout)
            try:
                conn.request(method, path, body=body, headers=req_headers)
                resp = conn.getresponse()
                data = resp.read()
                if resp.will_close:
                    self._drop_conn(key)
                return _HttpResponse(resp.status, data)
            except Exception:
                self._drop_conn(key)
                raise
        except Exception:
            self._drop_conn(key)
            raise

    def post(self, url: str, body: bytes | None = None, json_data: dict | None = None, headers: dict | None = None, timeout: float = 30.0) -> _HttpResponse:
        req_headers = dict(headers or {})
        payload = body
        if json_data is not None:
            payload = json.dumps(json_data).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        return self.request("POST", url, body=payload, headers=req_headers, timeout=timeout)

    def put(self, url: str, body: bytes | None = None, headers: dict | None = None, timeout: float = 30.0) -> _HttpResponse:
        return self.request("PUT", url, body=body, headers=headers, timeout=timeout)


def _get_http_session() -> _KeepAliveHttpClient:
    """Returns a thread-local Keep-Alive HTTP client with socket reuse."""
    client = getattr(_THREAD_LOCAL, "http_session", None)
    if client is None:
        client = _KeepAliveHttpClient()
        _THREAD_LOCAL.http_session = client
    return client


def _is_transient_network_error(exc: Exception) -> bool:
    """Checks if the exception is caused by transient network drops, TCP RST (10054), or timeouts."""
    if isinstance(exc, (
        TimeoutError,
        socket.timeout,
        ConnectionResetError,
        BrokenPipeError,
        http.client.HTTPException,
    )):
        return True
    err_str = str(exc).lower()
    if any(k in err_str for k in ("10054", "forcibly closed", "connection reset", "timed out", "remote end closed", "remotedisconnected")):
        return True
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in (errno.ECONNRESET, 10054, errno.ETIMEDOUT, 10060):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout, ConnectionResetError)):
            return True
        if isinstance(reason, OSError):
            if getattr(reason, "errno", None) in (errno.ECONNRESET, 10054, errno.ETIMEDOUT, 10060):
                return True
        reason_str = str(reason).lower()
        if any(k in reason_str for k in ("10054", "forcibly closed", "connection reset", "timed out", "remote disconnected")):
            return True
    return False


def _format_network_error_message(exc: Exception) -> str:
    """Converts raw socket / network exceptions into user-friendly Persian guidance."""
    err_str = str(exc)
    if "10054" in err_str or "forcibly closed" in err_str.lower() or "connection reset" in err_str.lower():
        return "ارتباط با سرور به دلیل اختلال لحظه‌ای شبکه یا فایروال اینترنت قطع شد (WinError 10054). لطفاً چند لحظه بعد مجدداً تلاش نمایید."
    if "timed out" in err_str.lower() or isinstance(exc, (TimeoutError, socket.timeout)):
        return "مهلت زمانی اتصال به سرور به پایان رسید (Timeout). لطفاً سرعت اینترنت را بررسی نموده و دوباره تلاش کنید."
    return f"خطای ارتباط با سرور: {err_str}"


def _build_multipart_body(filename: str, file_bytes: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    body = bytearray()
    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(b'Content-Disposition: form-data; name="filename"\r\n\r\n')
    body.extend(f"{filename}\r\n".encode("utf-8"))
    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode("utf-8"))
    body.extend(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
    body.extend(file_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("utf-8"))
    return bytes(body), boundary


def _try_direct_presigned_upload(
    base_url: str,
    filename: str,
    file_bytes: bytes,
    content_type: str,
    is_image: bool,
    adaptive_timeout: int,
) -> tuple[bool, str, str] | None:
    """Requests a presigned S3 PUT URL and uploads directly to ArvanCloud; returns None to trigger proxy fallback."""
    session = _get_http_session()
    try:
        presign_resp = session.post(
            f"{base_url}/api/media/presign",
            json_data={"filename": filename, "content_type": content_type, "is_image": is_image},
            headers={
                "X-API-Key": config.CLOUD_BACKUP_SECRET_KEY,
                "User-Agent": f"YaldaGymDesktop/{config.APP_VERSION}",
            },
            timeout=20,
        )
    except Exception:
        return None

    if presign_resp.status_code in (404, 405, 501, 503) or presign_resp.status_code != 200:
        return None

    try:
        pdata = presign_resp.json()
    except Exception:
        return None

    upload_url = (pdata.get("upload_url") or "").strip()
    if not pdata.get("success") or not upload_url:
        return None

    put_headers = dict(pdata.get("headers") or {})
    put_headers.setdefault("Content-Type", content_type)
    put_headers.setdefault("x-amz-acl", "public-read")

    folder = "image" if is_image else "video"
    public_url = (pdata.get("url") or f"{base_url}/{folder}/{filename}").strip()

    for attempt in range(1, 4):
        try:
            put_resp = session.put(
                upload_url,
                body=file_bytes,
                headers=put_headers,
                timeout=adaptive_timeout,
            )
            if put_resp.status_code in (200, 201, 204):
                return True, public_url, filename
            if put_resp.status_code in (502, 503, 504) and attempt < 3:
                time.sleep(2 * attempt)
                continue
            return None
        except Exception as exc:
            if _is_transient_network_error(exc) and attempt < 3:
                time.sleep(2 * attempt)
                continue
            return None
    return None


def _upload_media_bytes_with_fallback(
    base_url: str,
    primary_endpoint: str,
    filename: str,
    file_bytes: bytes,
    content_type: str,
    is_image: bool,
    adaptive_timeout: int,
    fallback_endpoint: str | None = None,
    default_fail_msg: str = "خطا در ارسال فایل به سرور",
) -> tuple[bool, str, str]:
    """Uploads media via direct presigned PUT first, falling back to Runflare Keep-Alive multipart."""
    direct = _try_direct_presigned_upload(
        base_url=base_url,
        filename=filename,
        file_bytes=file_bytes,
        content_type=content_type,
        is_image=is_image,
        adaptive_timeout=adaptive_timeout,
    )
    if direct is not None:
        return direct

    session = _get_http_session()
    mp_body, boundary = _build_multipart_body(filename, file_bytes, content_type)
    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "X-API-Key": config.CLOUD_BACKUP_SECRET_KEY,
        "User-Agent": f"YaldaGymDesktop/{config.APP_VERSION}",
    }
    folder = "image" if is_image else "video"
    last_exc = None

    for attempt in range(1, 4):
        try:
            resp = session.post(
                primary_endpoint,
                body=mp_body,
                headers=headers,
                timeout=adaptive_timeout,
            )
            if resp.status_code == 404 and fallback_endpoint:
                resp = session.post(
                    fallback_endpoint,
                    body=mp_body,
                    headers=headers,
                    timeout=adaptive_timeout,
                )

            if resp.status_code in (200, 201):
                resp_data = resp.json()
                if resp_data.get("success", True):
                    media_url = resp_data.get("url", f"{base_url}/{folder}/{filename}")
                    return True, media_url, filename
                return False, resp_data.get("detail", resp_data.get("message", default_fail_msg)), filename

            if resp.status_code in (502, 503, 504) and attempt < 3:
                time.sleep(2 * attempt)
                continue

            try:
                err_data = resp.json()
                msg = err_data.get("detail", err_data.get("message", f"خطای سرور: {resp.status_code}"))
            except Exception:
                msg = f"خطای سرور (کد {resp.status_code})"
            return False, msg, filename
        except Exception as exc:
            last_exc = exc
            if _is_transient_network_error(exc) and attempt < 3:
                time.sleep(2 * attempt)
                continue
            break

    if last_exc:
        return False, _format_network_error_message(last_exc), filename
    return False, default_fail_msg, filename


def upload_exercise_video_to_cloud(video_path: str, custom_filename: str = None) -> tuple[bool, str, str]:
    """
    Uploads a local exercise video file to the Runflare / ArvanCloud video endpoint.
    Automatically ensures web-standard H.264 format with faststart before upload.
    Returns: (success: bool, url_or_error: str, filename: str)
    """
    if not video_path or not os.path.exists(video_path):
        return False, "فایل ویدیویی روی دیسک یافت نشد.", ""

    base_url = config.DEFAULT_CLOUD_BACKUP_URL.rstrip("/")
    upload_endpoint = f"{base_url}/api/video/upload"

    p = Path(video_path)
    filename = custom_filename or p.name

    upload_path = video_path
    temp_h264_path = None

    # Automatically ensure web-standard H.264 format, 720p HD scaling, and high-efficiency compression before upload
    try:
        import subprocess
        import imageio_ffmpeg
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        temp_dir = tempfile.gettempdir()
        temp_h264_path = os.path.join(temp_dir, f"h264_{uuid.uuid4().hex[:8]}.mp4")

        cmd = [
            ffmpeg_exe, "-y",
            "-i", str(video_path),
            "-vf", "scale=-2:min(720\\,ih)",
            "-c:v", "libx264",
            "-r", "25",
            "-preset", "fast",
            "-crf", "26",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-an",
            temp_h264_path
        ]
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        res = subprocess.run(cmd, capture_output=True, creationflags=flags)
        if res.returncode == 0 and os.path.exists(temp_h264_path) and os.path.getsize(temp_h264_path) > 0:
            upload_path = temp_h264_path
            if not filename.lower().endswith(".mp4"):
                filename = f"{p.stem}.mp4"
    except Exception:
        pass

    try:
        with open(upload_path, "rb") as f:
            video_bytes = f.read()

        file_size_mb = len(video_bytes) / (1024 * 1024)
        adaptive_timeout = max(180, int(file_size_mb * 45))
        return _upload_media_bytes_with_fallback(
            base_url=base_url,
            primary_endpoint=upload_endpoint,
            filename=filename,
            file_bytes=video_bytes,
            content_type="video/mp4",
            is_image=False,
            adaptive_timeout=adaptive_timeout,
            default_fail_msg="خطا در ارسال ویدیو به سرور",
        )
    finally:
        if temp_h264_path and os.path.exists(temp_h264_path):
            try:
                os.remove(temp_h264_path)
            except Exception:
                pass


def upload_exercise_image_to_cloud(image_path: str, custom_filename: str = None) -> tuple[bool, str, str]:
    """
    Uploads a local exercise image file to the Runflare / ArvanCloud image endpoint.
    Automatically ensures web-optimized format (JPEG quality 92) before upload.
    Returns: (success: bool, url_or_error: str, filename: str)
    """
    if not image_path or not os.path.exists(image_path):
        return False, "فایل تصویری روی دیسک یافت نشد.", ""

    base_url = config.DEFAULT_CLOUD_BACKUP_URL.rstrip("/")
    upload_endpoint = f"{base_url}/api/image/upload"

    p = Path(image_path)
    filename = custom_filename or p.name

    upload_path = image_path
    temp_img_path = None

    # Optimize image for web delivery
    try:
        loaded = Image.open(image_path)
        if loaded.mode != "RGB":
            loaded = loaded.convert("RGB")
        temp_dir = tempfile.gettempdir()
        temp_img_path = os.path.join(temp_dir, f"opt_{uuid.uuid4().hex[:8]}.jpg")
        loaded.save(temp_img_path, format="JPEG", quality=92, optimize=True)
        if os.path.exists(temp_img_path) and os.path.getsize(temp_img_path) > 0:
            upload_path = temp_img_path
            if not filename.lower().endswith(('.jpg', '.jpeg')):
                filename = f"{p.stem}.jpg"
    except Exception:
        pass

    try:
        with open(upload_path, "rb") as f:
            img_bytes = f.read()

        img_size_mb = len(img_bytes) / (1024 * 1024)
        adaptive_timeout = max(90, int(img_size_mb * 30))
        return _upload_media_bytes_with_fallback(
            base_url=base_url,
            primary_endpoint=upload_endpoint,
            filename=filename,
            file_bytes=img_bytes,
            content_type="image/jpeg",
            is_image=True,
            adaptive_timeout=adaptive_timeout,
            fallback_endpoint=f"{base_url}/api/video/upload",
            default_fail_msg="خطا در ارسال تصویر به سرور",
        )
    finally:
        if temp_img_path and os.path.exists(temp_img_path):
            try:
                os.remove(temp_img_path)
            except Exception:
                pass


def upload_exercise_media_to_cloud(media_path: str, custom_filename: str = None) -> tuple[bool, str, str]:
    """
    Automatically detects if media_path is video or image and uploads to cloud.
    """
    if not media_path:
        return False, "مسیر رسانه نامعتبر است.", ""
    ext = os.path.splitext(media_path)[1].lower()
    if ext in VIDEO_EXTENSIONS:
        return upload_exercise_video_to_cloud(media_path, custom_filename)
    else:
        return upload_exercise_image_to_cloud(media_path, custom_filename)


def resolve_exercise_media_path(media_path: str) -> str | None:
    """
    Finds and resolves an exercise media file across candidate directories.
    """
    if not media_path:
        return None
    p = Path(media_path)
    if p.exists() and p.is_file():
        return str(p.resolve())

    filename = p.name
    candidate_dirs = [
        config.EXERCISE_MEDIA_DIR,
        config.DATA_DIR / "uploads" / "exercise-media",
        config.APPDATA_DATA_DIR / "uploads" / "exercise-media",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidate_dirs.append(Path(local_app_data) / "Programs" / "YaldaGym" / "data" / "uploads" / "exercise-media")

    for d in candidate_dirs:
        try:
            cand = d / filename
            if cand.exists() and cand.is_file():
                return str(cand.resolve())
        except Exception:
            pass
    return None


def is_exercise_media_pending(ex: Exercise) -> bool:
    """
    Determines whether an exercise has a local media file (video or image)
    that needs to be synced/uploaded to the cloud.
    """
    if not ex or not ex.media_path or not str(ex.media_path).strip():
        return False

    actual_path = resolve_exercise_media_path(ex.media_path)
    if not actual_path or not os.path.exists(actual_path):
        return False

    cloud_url = (getattr(ex, "video_cloud_url", "") or "").strip()
    if not cloud_url:
        return True

    from urllib.parse import unquote
    decoded_url = unquote(cloud_url).lower()
    local_stem = Path(actual_path).stem.lower()

    # If the cloud URL doesn't contain the local media stem, it is outdated
    if local_stem not in decoded_url:
        return True

    return False


def is_exercise_video_pending(ex: Exercise) -> bool:
    """Backward compatibility alias for is_exercise_media_pending."""
    return is_exercise_media_pending(ex)


def get_pending_sync_ids() -> set[int]:
    """Returns IDs of all exercises that have a local media file needing cloud sync."""
    session = get_session()
    try:
        exercises = session.query(Exercise).filter(
            Exercise.media_path.isnot(None),
            Exercise.media_path != ""
        ).all()
        return {ex.id for ex in exercises if is_exercise_media_pending(ex)}
    except Exception:
        return set()
    finally:
        session.close()


def sync_all_pending_exercise_media(
    progress_callback=None,
    exercise_ids=None,
    item_synced_callback=None,
    max_workers: int = 3,
) -> tuple[int, int, list]:
    """
    Scans exercises with a local media file needing cloud synchronization (optionally
    scoped to `exercise_ids`) and uploads them concurrently using presigned direct S3
    with Keep-Alive fallback. SQLAlchemy ORM commits remain strictly on the calling thread.

    progress_callback(current, total, exercise_name) fires as each item completes (or fails).
    item_synced_callback(exercise_id, exercise_name, remaining_global, remaining_batch)
    fires right after each item commits cleanly so UI counters can decrement one-by-one.
    Returns: (success_count, fail_count, list_of_errors)
    """
    session = get_session()
    try:
        all_exercises = session.query(Exercise).filter(
            Exercise.media_path.isnot(None),
            Exercise.media_path != ""
        ).all()

        all_pending = [ex for ex in all_exercises if is_exercise_media_pending(ex)]
        remaining_global = len(all_pending)

        if exercise_ids is not None:
            target_set = set(exercise_ids)
            pending_exercises = [ex for ex in all_pending if ex.id in target_set]
        else:
            pending_exercises = all_pending

        total = len(pending_exercises)
        if total == 0:
            return 0, 0, []

        remaining_batch = total
        success_count = 0
        fail_count = 0
        errors = []
        completed_count = 0

        ex_by_id = {ex.id: ex for ex in pending_exercises}
        upload_jobs: list[tuple[int, str, str]] = []

        for ex in pending_exercises:
            actual_path = resolve_exercise_media_path(ex.media_path)
            if not actual_path or not os.path.exists(actual_path):
                completed_count += 1
                if progress_callback:
                    progress_callback(completed_count, total, ex.name_fa)
                fail_count += 1
                errors.append(f"فایل رسانه برای حرکت «{ex.name_fa}» یافت نشد.")
            else:
                upload_jobs.append((ex.id, ex.name_fa, actual_path))

        if upload_jobs:
            effective_workers = max(1, min(int(max_workers or 1), 4, len(upload_jobs)))
            with ThreadPoolExecutor(max_workers=effective_workers) as executor:
                future_map = {
                    executor.submit(upload_exercise_media_to_cloud, actual_path): (ex_id, ex_name)
                    for ex_id, ex_name, actual_path in upload_jobs
                }
                for future in as_completed(future_map):
                    ex_id, ex_name = future_map[future]
                    completed_count += 1
                    try:
                        success, res_url, _fname = future.result()
                    except Exception as exc:
                        success, res_url = False, str(exc)

                    if progress_callback:
                        progress_callback(completed_count, total, ex_name)

                    if success:
                        ex = ex_by_id[ex_id]
                        ex.video_cloud_url = res_url
                        if not ex.video_url or "workers.dev" in ex.video_url:
                            ex.video_url = res_url
                        session.commit()
                        mark_data_changed()
                        success_count += 1
                        remaining_global = max(0, remaining_global - 1)
                        remaining_batch = max(0, remaining_batch - 1)
                        if item_synced_callback:
                            item_synced_callback(ex.id, ex_name, remaining_global, remaining_batch)
                    else:
                        fail_count += 1
                        errors.append(f"خطا در آپلود حرکت «{ex_name}»: {res_url}")

        return success_count, fail_count, errors
    finally:
        session.close()


def sync_all_pending_exercise_videos(
    progress_callback=None,
    exercise_ids=None,
    item_synced_callback=None,
    max_workers: int = 3,
) -> tuple[int, int, list]:
    """Backward compatibility alias for sync_all_pending_exercise_media."""
    return sync_all_pending_exercise_media(
        progress_callback=progress_callback,
        exercise_ids=exercise_ids,
        item_synced_callback=item_synced_callback,
        max_workers=max_workers,
    )


def get_pending_sync_count() -> int:
    """
    Returns the count of exercises that have a local media file (video or image) needing cloud sync.
    """
    return len(get_pending_sync_ids())


def check_internet_connection(timeout: float = 3.0) -> bool:
    """
    Reliably verifies active connectivity by probing Runflare, ArvanCloud, and Iranian HTTPS endpoints.
    Works reliably on Iranian domestic networks without VPN and never raises uncaught exceptions.
    """
    import urllib.request
    import urllib.error
    import ssl

    test_urls = [
        config.DEFAULT_CLOUD_BACKUP_URL.rstrip("/"),
        "https://nemovapp.ir",
        "https://s3.ir-central1.arvanstorage.ir",
        "https://www.aparat.com",
    ]

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    for url in test_urls:
        try:
            req = urllib.request.Request(url, method="HEAD")
            req.add_header("User-Agent", f"YaldaGymNetCheck/{config.APP_VERSION}")
            with urllib.request.urlopen(req, timeout=timeout, context=ctx):
                return True
        except urllib.error.HTTPError:
            # Reached the remote web server (status 200..499 proves internet is alive)
            return True
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
        except Exception:
            continue

    return False
