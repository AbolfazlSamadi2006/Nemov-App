import gc
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
import socket
import json
import urllib.request
import urllib.error
import ssl
import time
import errno
from pathlib import Path
from datetime import datetime
import config
from config import _remove_wal_sidecars
from nemov.database.connection import SessionLocal, checkpoint_wal
from nemov.models.database_models import BackupRecord
from nemov.utils.jalali_date import gregorian_to_shamsi


def _atomic_sqlite_backup(src_db: Path, dest_db: Path) -> bool:
    """
    Creates an atomic, crash-safe copy of a SQLite database using sqlite3.Connection.backup()
    into a temporary file followed by os.replace().
    """
    if not src_db.exists():
        return False
    dest_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = dest_db.with_suffix(".db.tmp")
    src_conn = None
    dst_conn = None
    try:
        src_conn = sqlite3.connect(str(src_db), timeout=5.0)
        dst_conn = sqlite3.connect(str(tmp_db))
        src_conn.backup(dst_conn)
        dst_conn.commit()
        dst_conn.close()
        dst_conn = None
        src_conn.close()
        src_conn = None
        os.replace(tmp_db, dest_db)
        _remove_wal_sidecars(dest_db)
        return True
    except Exception:
        for conn in (dst_conn, src_conn):
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        try:
            _remove_wal_sidecars(dest_db)
            shutil.copy2(src_db, tmp_db)
            os.replace(tmp_db, dest_db)
            return True
        except Exception:
            if tmp_db.exists():
                try:
                    tmp_db.unlink()
                except Exception:
                    pass
            return False


def _is_inside_temp_dir(path: Path) -> bool:
    """Returns True when `path` resides inside the OS temporary directory (isolated test runs)."""
    try:
        return Path(path).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    except Exception:
        return False


def create_local_backup() -> Path:
    """Atomically updates data/backups/latest_backup.db (with 2 rolling copies) and AppData."""
    if not config.DB_PATH.exists():
        return None

    checkpoint_wal("PASSIVE")

    db_is_temp = _is_inside_temp_dir(config.DB_PATH)
    target_backups_dir = config.BACKUPS_DIR
    if db_is_temp and not _is_inside_temp_dir(target_backups_dir):
        target_backups_dir = config.DB_PATH.parent / "backups"

    target_backups_dir.mkdir(parents=True, exist_ok=True)
    local_backup_file = target_backups_dir / "latest_backup.db"
    prev1 = target_backups_dir / "latest_backup_prev1.db"
    prev2 = target_backups_dir / "latest_backup_prev2.db"
    staged_new = target_backups_dir / "latest_backup.staged.tmp"

    try:
        if _atomic_sqlite_backup(config.DB_PATH, staged_new):
            # Rotate existing valid backups without leaving a missing-file window
            if local_backup_file.exists() and local_backup_file.stat().st_size > 0:
                if prev1.exists():
                    try:
                        os.replace(prev1, prev2)
                    except Exception:
                        pass
                try:
                    os.replace(local_backup_file, prev1)
                except Exception:
                    pass
            os.replace(staged_new, local_backup_file)
    except Exception as e:
        print(f"Error saving local backup: {e}")
        if staged_new.exists():
            try:
                staged_new.unlink()
            except Exception:
                pass

    # Atomically mirror to persistent AppData (never let a temp test DB overwrite real AppData)
    if not db_is_temp or _is_inside_temp_dir(config.APPDATA_DATA_DIR):
        try:
            config.APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)
            _atomic_sqlite_backup(config.DB_PATH, config.APPDATA_DATA_DIR / "nemov.db")
        except Exception as e:
            print(f"Error syncing to AppData: {e}")

    return local_backup_file


def export_offline_backup(target_file_path: str) -> bool:
    """Exports a copy of the database to the specified custom path and refreshes local backup."""
    if not config.DB_PATH.exists():
        return False
    try:
        target_p = Path(target_file_path)
        target_p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(config.DB_PATH, target_p)
        create_local_backup()
        return True
    except Exception as e:
        print(f"Error exporting offline backup: {e}")
        return False


def _is_transient_network_error(exc: Exception) -> bool:
    """Checks if the exception is caused by transient network drops, TCP RST (10054), or timeouts."""
    if isinstance(exc, (TimeoutError, socket.timeout, ConnectionResetError)):
        return True
    err_str = str(exc).lower()
    if any(k in err_str for k in ("10054", "forcibly closed", "connection reset", "timed out", "remote end closed", "remotedisconnected")):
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
    return f"خطا در ارتباط با سرور: {err_str}"


def replace_local_database_safely(src_db_path: Path) -> bool:
    """
    Safely replaces the active SQLite database from `src_db_path`:
    1) creates a pre-overwrite local safety copy,
    2) disposes SQLAlchemy session/engine handles to clear Windows file locks,
    3) swaps the file atomically and removes stale WAL sidecars,
    4) mirrors to AppData and runs schema migrations.
    """
    src_p = Path(src_db_path)
    if not src_p.exists() or src_p.stat().st_size < 100:
        return False

    if config.DB_PATH.exists():
        try:
            create_local_backup()
        except Exception:
            pass

    import nemov.database.connection as db_conn

    try:
        db_conn.SessionLocal.remove()
    except Exception:
        pass
    try:
        db_conn.engine.dispose()
    except Exception:
        pass
    gc.collect()

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _remove_wal_sidecars(config.DB_PATH)
    staged_target = config.DB_PATH.with_suffix(".db.restore_staged")
    ok = _atomic_sqlite_backup(src_p, staged_target)
    if not ok:
        shutil.copy2(src_p, staged_target)

    last_perm_err = None
    for attempt in range(3):
        try:
            os.replace(staged_target, config.DB_PATH)
            last_perm_err = None
            break
        except PermissionError as exc:
            last_perm_err = exc
            gc.collect()
            if attempt < 2:
                time.sleep(0.05)
    if last_perm_err is not None:
        raise last_perm_err
    _remove_wal_sidecars(config.DB_PATH)

    try:
        config.APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)
        main_resolved = config.DB_PATH.resolve()
        mirror_p = config.APPDATA_DATA_DIR / "nemov.db"
        should_mirror = True
        try:
            if mirror_p.resolve() == main_resolved:
                should_mirror = False
        except Exception:
            pass
        if should_mirror:
            _remove_wal_sidecars(mirror_p)
            shutil.copy2(config.DB_PATH, mirror_p)
    except Exception:
        pass

    try:
        from nemov.database.connection import check_and_migrate_db
        check_and_migrate_db()
    except Exception:
        pass
    return True


def _clean_phone_digits(phone: str) -> str:
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    return re.sub(r"\D", "", str(phone or "").translate(trans))


def is_internet_connected(timeout: float = 3.0) -> bool:
    """Checks if active internet connection is available."""
    # First check cloud backup server or HTTPS
    try:
        req = urllib.request.Request(config.DEFAULT_CLOUD_BACKUP_URL.rstrip("/"), method="HEAD")
        req.add_header("User-Agent", f"NemovNetCheck/{config.APP_VERSION}")
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with urllib.request.urlopen(req, timeout=timeout, context=ctx):
            return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        pass

    hosts = [
        ("nemovapp.ir", 443),
        ("s3.ir-central1.arvanstorage.ir", 443),
        ("www.aparat.com", 443),
    ]
    for host, port in hosts:
        try:
            s = socket.create_connection((host, port), timeout=timeout)
            s.close()
            return True
        except (socket.timeout, OSError):
            continue
    return False


def _is_endpoint_or_internet_reachable(server_url: str | None = None, timeout: float = 3.0) -> bool:
    if server_url:
        try:
            req = urllib.request.Request(f"{server_url.rstrip('/')}/health", method="GET")
            req.add_header("User-Agent", f"NemovNetCheck/{config.APP_VERSION}")
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with urllib.request.urlopen(req, timeout=timeout, context=ctx):
                return True
        except urllib.error.HTTPError:
            return True
        except Exception:
            # Explicit custom/local server URL was given and did not respond
            if "127.0.0.1" in server_url or "localhost" in server_url:
                return False
    return is_internet_connected(timeout=timeout)


def upload_cloud_backup_detailed(
    trainer_phone: str,
    trainer_name: str = "",
    server_url: str = None,
    base_revision: int = -1,
    device_name: str = "",
    save_history: bool = False,
    source_db_path: Path | None = None,
) -> tuple[bool, dict]:
    """
    Uploads a clean atomic SQLite snapshot to `/api/backup/upload` with optimistic revision
    control (`base_revision`), returning `(ok, details_dict)` including HTTP `409` conflicts.
    """
    src_path = Path(source_db_path) if source_db_path is not None else config.DB_PATH
    if not src_path.exists():
        return False, {"code": "NO_LOCAL_DB", "detail": "فایل پایگاه‌داده یافت نشد."}

    url = (server_url or config.DEFAULT_CLOUD_BACKUP_URL).rstrip("/")
    if not _is_endpoint_or_internet_reachable(url):
        return False, {
            "code": "OFFLINE",
            "online": False,
            "detail": "اتصال اینترنت برقرار نیست. لطفاً سیستم خود را به اینترنت متصل کنید و دوباره تلاش نمایید.",
        }

    upload_endpoint = f"{url}/api/backup/upload"
    is_main_db = False
    try:
        is_main_db = src_path.resolve() == config.DB_PATH.resolve()
    except Exception:
        is_main_db = src_path == config.DB_PATH

    if is_main_db:
        create_local_backup()

    tmp_snapshot: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix="nemov_up_", suffix=".db")
        os.close(fd)
        tmp_snapshot = Path(tmp_name)
        if not _atomic_sqlite_backup(src_path, tmp_snapshot):
            shutil.copy2(src_path, tmp_snapshot)

        db_bytes = tmp_snapshot.read_bytes()
        dev_label = (device_name or socket.gethostname() or "").strip()

        boundary = "----WebKitFormBoundaryNemov" + os.urandom(8).hex()
        body = bytearray()
        for fname, fval in (
            ("phone", trainer_phone),
            ("trainer_name", trainer_name),
            ("base_revision", str(int(base_revision))),
            ("device_name", dev_label),
            ("save_history", "1" if save_history else "0"),
        ):
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(f'Content-Disposition: form-data; name="{fname}"\r\n\r\n'.encode("utf-8"))
            body.extend(f"{fval}\r\n".encode("utf-8"))

        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(b'Content-Disposition: form-data; name="file"; filename="nemov.db"\r\n')
        body.extend(b"Content-Type: application/octet-stream\r\n\r\n")
        body.extend(db_bytes)
        body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))

        db_size_mb = len(db_bytes) / (1024 * 1024)
        adaptive_timeout = max(90, int(db_size_mb * 40))

        req = urllib.request.Request(upload_endpoint, data=bytes(body), method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        req.add_header("X-API-Key", config.CLOUD_BACKUP_SECRET_KEY)
        req.add_header("User-Agent", f"NemovDesktop/{config.APP_VERSION}")
        req.add_header("Connection", "close")

        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        max_retries = 3
        last_exc = None
        for attempt in range(1, max_retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=adaptive_timeout, context=ctx) as response:
                    resp_data = json.loads(response.read().decode("utf-8"))
                    if response.status in (200, 201) and resp_data.get("success", True):
                        return True, {
                            "status_code": response.status,
                            "online": True,
                            "db_revision": int(resp_data.get("db_revision") or 0),
                            "sha256": resp_data.get("sha256") or hashlib.sha256(db_bytes).hexdigest(),
                            "history_saved": bool(resp_data.get("history_saved", False)),
                            "message": resp_data.get("message", "نسخه پشتیبان با موفقیت در سرور و حافظه سیستم ذخیره شد."),
                            "detail": resp_data.get("message", "نسخه پشتیبان با موفقیت در سرور و حافظه سیستم ذخیره شد."),
                        }
                    msg = resp_data.get("detail", resp_data.get("message", "خطا در ثبت بک‌آپ روی سرور."))
                    return False, {"status_code": response.status, "online": True, "detail": msg}
            except urllib.error.HTTPError as e:
                if e.code == 409:
                    try:
                        err_body = json.loads(e.read().decode("utf-8"))
                    except Exception:
                        err_body = {"code": "SYNC_CONFLICT", "detail": "نسخه جدیدتری روی سرور ثبت شده است."}
                    err_body.setdefault("code", "SYNC_CONFLICT")
                    err_body["status_code"] = 409
                    err_body["online"] = True
                    return False, err_body
                if e.code in (502, 503, 504) and attempt < max_retries:
                    time.sleep(2 * attempt)
                    continue
                try:
                    err_body = json.loads(e.read().decode("utf-8"))
                    msg = err_body.get("detail", err_body.get("message", f"خطای سرور: {e.code}"))
                    return False, {"status_code": e.code, "online": True, "detail": msg}
                except Exception:
                    return False, {"status_code": e.code, "online": True, "detail": f"خطای ارتباط با سرور (کد {e.code})"}
            except Exception as e:
                last_exc = e
                if _is_transient_network_error(e) and attempt < max_retries:
                    time.sleep(2 * attempt)
                    continue
                break

        if last_exc:
            return False, {"code": "OFFLINE", "online": False, "detail": _format_network_error_message(last_exc)}
        return False, {"code": "OFFLINE", "online": False, "detail": "خطا در برقراری ارتباط با سرور."}
    except Exception as e:
        return False, {"code": "PREPARE_ERROR", "detail": f"خطا در آماده‌سازی نسخه پشتیبان: {str(e)}"}
    finally:
        if tmp_snapshot and tmp_snapshot.exists():
            try:
                tmp_snapshot.unlink()
            except Exception:
                pass


def upload_cloud_backup(trainer_phone: str, trainer_name: str = "", server_url: str = None) -> tuple[bool, str]:
    """Uploads the database to the Nemov Cloud Backup Server with automatic retry on transient drops."""
    ok, info = upload_cloud_backup_detailed(
        trainer_phone=trainer_phone,
        trainer_name=trainer_name,
        server_url=server_url,
        base_revision=-1,
        save_history=False,
    )
    if ok:
        return True, "نسخه پشتیبان با موفقیت در سرور و حافظه سیستم ذخیره شد."
    return False, str(info.get("detail") or info.get("message") or "خطا در برقراری ارتباط با سرور.")


def download_cloud_backup_to_file(
    trainer_phone: str,
    target_path: Path,
    server_url: str = None,
    revision: int | None = None,
    timeout: float = 45.0,
) -> tuple[bool, dict]:
    """Downloads latest (or specific `revision`) cloud backup DB atomically to `target_path`."""
    clean_p = _clean_phone_digits(trainer_phone)
    if not clean_p:
        return False, {"code": "INVALID_PHONE", "detail": "شماره موبایل مربی نامعتبر است."}

    url = (server_url or config.DEFAULT_CLOUD_BACKUP_URL).rstrip("/")
    if not _is_endpoint_or_internet_reachable(url):
        return False, {
            "code": "OFFLINE",
            "online": False,
            "detail": "اتصال اینترنت برقرار نیست. لطفاً اتصال اینترنت خود را بررسی نمایید.",
        }

    if revision is not None:
        download_endpoint = f"{url}/api/backup/history/{clean_p}/{int(revision)}"
    else:
        download_endpoint = f"{url}/api/backup/download/{clean_p}"

    max_retries = 3
    last_exc = None
    for attempt in range(1, max_retries + 1):
        try:
            req = urllib.request.Request(download_endpoint, method="GET")
            req.add_header("X-API-Key", config.CLOUD_BACKUP_SECRET_KEY)
            req.add_header("User-Agent", f"NemovDesktop/{config.APP_VERSION}")
            req.add_header("Connection", "close")

            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE

            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as response:
                if response.status != 200:
                    return False, {"status_code": response.status, "online": True, "detail": f"سرور با وضعیت {response.status} پاسخ داد."}
                data_bytes = response.read()
                if not data_bytes or len(data_bytes) < 100 or not data_bytes.startswith(b"SQLite format 3\x00"):
                    return False, {"code": "INVALID_DB", "online": True, "detail": "فایل دیتابیس دریافتی از سرور خالی یا نامعتبر است."}

                target_p = Path(target_path)
                target_p.parent.mkdir(parents=True, exist_ok=True)
                staged = target_p.with_suffix(".dl.tmp")
                staged.write_bytes(data_bytes)
                os.replace(staged, target_p)

                hdr_rev = response.headers.get("X-Nemov-Db-Revision") or "0"
                try:
                    rev_num = int(hdr_rev)
                except ValueError:
                    rev_num = int(revision or 0)
                sha_hex = (response.headers.get("X-Nemov-Db-Sha256") or "").strip() or hashlib.sha256(data_bytes).hexdigest()
                return True, {
                    "online": True,
                    "db_revision": rev_num,
                    "sha256": sha_hex,
                    "detail": "اطلاعات و پایگاه‌داده با موفقیت از سرور دریافت و بازیابی شد.",
                }
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False, {"status_code": 404, "online": True, "code": "NOT_FOUND", "detail": "هیچ نسخه پشتیبانی برای این شماره موبایل در سرور یافت نشد."}
            if e.code == 401:
                return False, {"status_code": 401, "online": True, "code": "UNAUTHORIZED", "detail": "کلید احراز هویت سرور نامعتبر است."}
            if e.code in (502, 503, 504) and attempt < max_retries:
                time.sleep(2 * attempt)
                continue
            return False, {"status_code": e.code, "online": True, "detail": f"خطای ارتباط با سرور (کد {e.code})"}
        except Exception as e:
            last_exc = e
            if _is_transient_network_error(e) and attempt < max_retries:
                time.sleep(2 * attempt)
                continue
            break

    if last_exc:
        return False, {"code": "OFFLINE", "online": False, "detail": _format_network_error_message(last_exc)}
    return False, {"code": "OFFLINE", "online": False, "detail": "خطا در دریافت اطلاعات از سرور."}


def download_and_restore_cloud_backup(trainer_phone: str, server_url: str = None) -> tuple[bool, str]:
    """Downloads the latest database backup for the given trainer phone from cloud server and restores it."""
    clean_p = _clean_phone_digits(trainer_phone)
    if not clean_p:
        return False, "شماره موبایل مربی نامعتبر است."

    tmp_dl: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix="nemov_dl_", suffix=".db")
        os.close(fd)
        tmp_dl = Path(tmp_name)

        ok, info = download_cloud_backup_to_file(clean_p, tmp_dl, server_url=server_url)
        if not ok:
            return False, str(info.get("detail") or "خطا در دریافت اطلاعات از سرور.")

        if not replace_local_database_safely(tmp_dl):
            return False, "خطا در جایگزینی ایمن فایل پایگاه‌داده محلی."

        try:
            from nemov.services.cloud_sync_service import save_cloud_sync_state, compute_clean_db_snapshot_and_hash
            snap_tmp = Path(f"{tmp_dl}.post")
            try:
                post_sha = compute_clean_db_snapshot_and_hash(config.DB_PATH, snap_tmp)
            finally:
                if snap_tmp.exists():
                    try:
                        snap_tmp.unlink()
                    except Exception:
                        pass
            save_cloud_sync_state(clean_p, int(info.get("db_revision") or 0), post_sha or info.get("sha256", ""))
        except Exception:
            pass

        return True, "اطلاعات و پایگاه‌داده با موفقیت از سرور دریافت و بازیابی شد."
    finally:
        if tmp_dl and tmp_dl.exists():
            try:
                tmp_dl.unlink()
            except Exception:
                pass


class BackupService:
    @staticmethod
    def restore_from_cloud(trainer_phone: str) -> tuple[bool, str]:
        return download_and_restore_cloud_backup(trainer_phone)
    @staticmethod
    def get_all_backups():
        with SessionLocal() as db:
            return db.query(BackupRecord).order_by(BackupRecord.created_at.desc()).all()

    @staticmethod
    def create_backup(target_filepath: str = None) -> str:
        config.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        now = datetime.now()
        shamsi_date = gregorian_to_shamsi(now.date()).replace("/", "-")
        time_str = now.strftime("%H-%M-%S")
        default_filename = f"nemov_backup_{shamsi_date}_{time_str}.zip"

        if target_filepath:
            p = Path(target_filepath)
            if p.is_dir() or not p.suffix:
                p.mkdir(parents=True, exist_ok=True)
                filepath = p / default_filename
                filename = default_filename
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                filepath = p
                filename = p.name
        else:
            filepath = config.BACKUPS_DIR / default_filename
            filename = default_filename

        checkpoint_wal("PASSIVE")
        if filepath.suffix.lower() == ".db":
            if not _atomic_sqlite_backup(config.DB_PATH, filepath):
                shutil.copy2(config.DB_PATH, filepath)
        else:
            with zipfile.ZipFile(filepath, "w", zipfile.ZIP_DEFLATED) as zipf:
                if config.DB_PATH.exists():
                    zipf.write(config.DB_PATH, arcname="nemov.db")
                if config.UPLOADS_DIR.exists():
                    for root, _, files in os.walk(config.UPLOADS_DIR):
                        for file in files:
                            full_p = Path(root) / file
                            rel_p = full_p.relative_to(config.DATA_DIR)
                            zipf.write(full_p, arcname=str(rel_p))

        file_size_mb = round(os.path.getsize(filepath) / (1024 * 1024), 2)
        shamsi_display = f"{gregorian_to_shamsi(now.date())} {now.strftime('%H:%M:%S')}"

        with SessionLocal() as db:
            record = BackupRecord(
                file_name=filename,
                file_path=str(filepath),
                backup_size_mb=file_size_mb,
                backup_date_shamsi=shamsi_display,
                created_at=now
            )
            db.add(record)
            db.commit()

        create_local_backup()
        return str(filepath)

    @staticmethod
    def record_cloud_backup(trainer_phone: str = "") -> None:
        """Records a successful cloud backup in the database history."""
        now = datetime.now()
        shamsi_date = gregorian_to_shamsi(now.date()).replace("/", "-")
        time_str = now.strftime("%H-%M-%S")
        filename = f"nemov_cloud_backup_{shamsi_date}_{time_str}.db"
        shamsi_display = f"{gregorian_to_shamsi(now.date())} {now.strftime('%H:%M:%S')}"
        size_mb = 0.0
        if config.DB_PATH.exists():
            size_mb = round(os.path.getsize(config.DB_PATH) / (1024 * 1024), 2)

        with SessionLocal() as db:
            record = BackupRecord(
                file_name=filename,
                file_path="☁️ سرور نِمُو (Nemov Cloud Server)",
                backup_size_mb=size_mb,
                backup_date_shamsi=shamsi_display,
                created_at=now
            )
            db.add(record)
            db.commit()

    @staticmethod
    def delete_backup(backup_id: int) -> bool:
        with SessionLocal() as db:
            record = db.query(BackupRecord).filter(BackupRecord.id == backup_id).first()
            if record:
                if record.file_path and os.path.exists(record.file_path):
                    try:
                        os.remove(record.file_path)
                    except Exception as e:
                        print(f"Error removing physical backup file: {e}")
                db.delete(record)
                db.commit()
                return True
            return False

    @staticmethod
    def restore_backup(filepath: str):
        if not os.path.exists(filepath):
            raise FileNotFoundError("فایل بک‌آپ یافت نشد.")

        if zipfile.is_zipfile(filepath):
            _remove_wal_sidecars(config.DB_PATH)
            with zipfile.ZipFile(filepath, "r") as zipf:
                zipf.extractall(config.DATA_DIR)
        else:
            _remove_wal_sidecars(config.DB_PATH)
            shutil.copy2(filepath, config.DB_PATH)
            db_is_temp = _is_inside_temp_dir(config.DB_PATH)
            if not db_is_temp or _is_inside_temp_dir(config.APPDATA_DATA_DIR):
                try:
                    config.APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)
                    _remove_wal_sidecars(config.APPDATA_DATA_DIR / "nemov.db")
                    shutil.copy2(filepath, config.APPDATA_DATA_DIR / "nemov.db")
                except Exception:
                    pass

        create_local_backup()