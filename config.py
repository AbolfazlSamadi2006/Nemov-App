import os
from pathlib import Path
import sqlite3
import sys
import shutil

if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
if sys.stderr and hasattr(sys.stderr, 'reconfigure'):
    try:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

# Base directories
if getattr(sys, 'frozen', False):
    # Running as compiled PyInstaller EXE: place data folder right next to Nemov.exe
    EXE_DIR = Path(sys.executable).resolve().parent
    if hasattr(sys, '_MEIPASS'):
        BASE_DIR = Path(sys._MEIPASS).resolve()
    elif (EXE_DIR / "_internal").exists():
        BASE_DIR = (EXE_DIR / "_internal").resolve()
    else:
        BASE_DIR = EXE_DIR
    DATA_DIR = EXE_DIR / "data"
else:
    # Running as source python
    BASE_DIR = Path(__file__).resolve().parent
    EXE_DIR = BASE_DIR
    DATA_DIR = BASE_DIR / "data"

# AppData persistent path
APPDATA_DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Nemov" / "data"
LEGACY_APPDATA_DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "YaldaGym" / "data"
APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)

DATA_DIR.mkdir(parents=True, exist_ok=True)
BRANDING_DIR = DATA_DIR / "branding"
BRANDING_DIR.mkdir(parents=True, exist_ok=True)

def _remove_wal_sidecars(db_path: Path):
    """Deletes stale SQLite WAL/SHM sidecar files before replacing a .db file."""
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{db_path}{suffix}")
        if sidecar.exists():
            try:
                sidecar.unlink()
            except Exception:
                pass


def sync_data_directories():
    """Finds the latest database (nemov.db or yalda.db) across runtime data folder, backups folder, and persistent AppData folder (with legacy YaldaGym migration fallback) to guarantee zero data loss."""
    search_locations = [
        DATA_DIR,
        APPDATA_DATA_DIR
    ]
    if LEGACY_APPDATA_DATA_DIR.exists():
        search_locations.append(LEGACY_APPDATA_DATA_DIR)

    target_locations = [
        DATA_DIR,
        APPDATA_DATA_DIR
    ]
    
    db_candidates = []
    for loc in search_locations:
        for db_name in ["nemov.db", "yalda.db"]:
            db_p = loc / db_name
            if db_p.exists() and db_p.stat().st_size > 0:
                wal_db = Path(f"{db_p}-wal")
                eff_mtime = max(db_p.stat().st_mtime, wal_db.stat().st_mtime if wal_db.exists() else 0.0)
                db_candidates.append((eff_mtime, db_p, loc))
        # Also check latest_backup.db inside backups/ (with effective WAL mtime)
        backup_p = loc / "backups" / "latest_backup.db"
        wal_p = Path(f"{backup_p}-wal")
        if backup_p.exists() and backup_p.stat().st_size > 0:
            eff_mtime = max(backup_p.stat().st_mtime, wal_p.stat().st_mtime if wal_p.exists() else 0.0)
            db_candidates.append((eff_mtime, backup_p, loc))
            
    if db_candidates:
        db_candidates.sort(key=lambda x: x[0], reverse=True)
        latest_mtime, latest_db, latest_loc = db_candidates[0]
        
        # Mirror latest DB to all target locations cleanly (purging stale WAL sidecars first)
        for target_loc in target_locations:
            target_loc.mkdir(parents=True, exist_ok=True)
            for target_name in ["nemov.db", "yalda.db"]:
                target_db = target_loc / target_name
                try:
                    if target_db.exists() and target_db.resolve() == latest_db.resolve():
                        continue
                except Exception:
                    pass
                tgt_wal = Path(f"{target_db}-wal")
                tgt_mtime = max(
                    target_db.stat().st_mtime if target_db.exists() else 0.0,
                    tgt_wal.stat().st_mtime if tgt_wal.exists() else 0.0,
                )
                if not target_db.exists() or tgt_mtime < latest_mtime:
                    try:
                        _remove_wal_sidecars(target_db)
                        tmp_db = target_db.with_suffix(".db.sync.tmp")
                        src_c = None
                        dst_c = None
                        try:
                            src_c = sqlite3.connect(str(latest_db), timeout=2.0)
                            dst_c = sqlite3.connect(str(tmp_db))
                            src_c.backup(dst_c)
                            dst_c.close()
                            dst_c = None
                            src_c.close()
                            src_c = None
                            os.replace(tmp_db, target_db)
                        except Exception:
                            for c in (dst_c, src_c):
                                if c is not None:
                                    try:
                                        c.close()
                                    except Exception:
                                        pass
                            if tmp_db.exists():
                                try:
                                    tmp_db.unlink()
                                except Exception:
                                    pass
                            shutil.copy2(latest_db, target_db)
                    except Exception:
                        pass
            
            # Mirror uploads folder
            src_uploads = latest_loc / "uploads"
            tgt_uploads = target_loc / "uploads"
            if src_uploads.exists():
                for item in src_uploads.rglob("*"):
                    if item.is_file():
                        try:
                            rel_p = item.relative_to(src_uploads)
                            dest_p = tgt_uploads / rel_p
                            dest_p.parent.mkdir(parents=True, exist_ok=True)
                            if not dest_p.exists() or dest_p.stat().st_mtime < item.stat().st_mtime:
                                shutil.copy2(item, dest_p)
                        except Exception:
                            pass

            # Mirror branding folder if present
            src_branding = latest_loc / "branding"
            tgt_branding = target_loc / "branding"
            if src_branding.exists():
                for item in src_branding.rglob("*"):
                    if item.is_file():
                        try:
                            rel_p = item.relative_to(src_branding)
                            dest_p = tgt_branding / rel_p
                            dest_p.parent.mkdir(parents=True, exist_ok=True)
                            if not dest_p.exists() or dest_p.stat().st_mtime < item.stat().st_mtime:
                                shutil.copy2(item, dest_p)
                        except Exception:
                            pass

# Execute initial sync
sync_data_directories()

# Sub-directories for uploads and data
UPLOADS_DIR = DATA_DIR / "uploads"
PROFILE_PHOTOS_DIR = UPLOADS_DIR / "profile-photos"
PROGRESS_PHOTOS_DIR = UPLOADS_DIR / "progress-photos"
EXERCISE_MEDIA_DIR = UPLOADS_DIR / "exercise-media"
PDF_EXPORTS_DIR = DATA_DIR / "pdf"
BACKUPS_DIR = DATA_DIR / "backups"

for folder in [UPLOADS_DIR, PROFILE_PHOTOS_DIR, PROGRESS_PHOTOS_DIR, EXERCISE_MEDIA_DIR, PDF_EXPORTS_DIR, BACKUPS_DIR, BRANDING_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

# Database URI (Primary nemov.db with automatic fallback to legacy yalda.db)
DB_PATH = DATA_DIR / "nemov.db"
if not DB_PATH.exists() and (DATA_DIR / "yalda.db").exists():
    try:
        shutil.copy2(DATA_DIR / "yalda.db", DB_PATH)
    except Exception:
        DB_PATH = DATA_DIR / "yalda.db"
DATABASE_URI = f"sqlite:///{DB_PATH}"



# App Details
APP_NAME = "نِمو"
APP_TITLE = "نرم‌افزار مدیریت ورزشی نِمو"
APP_ENGLISH_NAME = "Nemov"
APP_VERSION = "v3.4.6"
APP_USER_MODEL_ID = "nemov.sports.management.desktop.v3"
GYM_ADDRESS = "باشگاه بدنسازی یلدا | مازندران، قائمشهر، خیابان کوچکسرا، نبش شقایق ۳"




# Styling & Colors (Dark Red & Black Theme)
COLOR_BACKGROUND = "#121212"
COLOR_SURFACE = "#1E1E1E"
COLOR_SURFACE_LIGHT = "#2D2D2D"
COLOR_PRIMARY_ACCENT = "#8B0000"      # Dark Red
COLOR_PRIMARY_ACCENT_HOVER = "#A91D22" # Lighter Dark Red
COLOR_TEXT_PRIMARY = "#FFFFFF"
COLOR_TEXT_SECONDARY = "#B0B0B0"
COLOR_SUCCESS = "#2E7D32"
COLOR_WARNING = "#F57C00"
COLOR_ERROR = "#D32F2F"
COLOR_BORDER = "#333333"

# Fonts
FONT_FAMILY = "Vazirmatn"

# Cloud Backup Server Settings
DEFAULT_CLOUD_BACKUP_URL = os.environ.get("NEMOV_CLOUD_URL", os.environ.get("YALDA_CLOUD_URL", "https://storage.nemovapp.ir"))
CLOUD_BACKUP_SECRET_KEY = os.environ.get("NEMOV_CLOUD_SECRET", "nemov_cloud_security")

# License & Subscription Server Settings
DEFAULT_LICENSE_SERVER_URL = os.environ.get("NEMOV_LICENSE_URL", "https://license.nemovapp.ir").strip().rstrip("/")
LICENSE_PUBLIC_KEY_B64 = os.environ.get(
    "NEMOV_LICENSE_PUBLIC_KEY_B64",
    "3X3ks100cGgEQEJ5ppzVnIMxeOWH6LCN5a_V2ADZC8I",
).strip()
LICENSE_ENFORCEMENT_MODE = os.environ.get("NEMOV_LICENSE_ENFORCEMENT", "soft").strip().lower()

# Support Email Settings (Gmail SMTP)
SUPPORT_EMAIL_ADDRESS = "gymassistantapp.support@gmail.com"
SUPPORT_EMAIL_DISPLAY_ADDRESS = "support@nemovapp.ir"
SUPPORT_EMAIL_APP_PASSWORD = "bfiwutjzroelfpow"
SUPPORT_EMAIL_SENDER_NAME = "پشتیبانی نرم‌افزار مدیریت ورزشی نِمو (Nemov)"
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT_SSL = 465
SMTP_PORT_TLS = 587

