"""Root pytest session hooks enforcing isolated temporary DB & draft directories (Rule 12)."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Configure isolated temp DB & drafts BEFORE any nemov.* or config module is imported.
_PID_TAG = f"pid_{os.getpid()}"
_ISO_DB_DIR = Path(tempfile.gettempdir()) / "nemov_test_db" / _PID_TAG
_ISO_DB_DIR.mkdir(parents=True, exist_ok=True)
_ISO_DB_PATH = _ISO_DB_DIR / "test_nemov.db"
_ISO_DRAFTS_DIR = Path(tempfile.gettempdir()) / "nemov_test_drafts" / _PID_TAG

os.environ.setdefault("NEMOV_TEST_DB_PATH", str(_ISO_DB_PATH))
os.environ.setdefault("NEMOV_TEST_ISOLATE_DRAFTS", "1")

import pytest


def _ensure_isolated_schema() -> None:
    """Creates tables inside the isolated temp SQLite DB only (never touches production DB)."""
    try:
        import config
        db_path = Path(config.DB_PATH).resolve()
        if not db_path.is_relative_to(Path(tempfile.gettempdir()).resolve()):
            return
        from nemov.database import connection as db_conn
        db_conn.Base.metadata.create_all(bind=db_conn.engine)
    except Exception:
        pass


@pytest.fixture(scope="session", autouse=True)
def _cleanup_isolated_test_artifacts():
    _ensure_isolated_schema()
    yield
    db_conn = sys.modules.get("nemov.database.connection")
    if db_conn is not None:
        try:
            sess_local = getattr(db_conn, "SessionLocal", None)
            if sess_local is not None:
                sess_local.remove()
        except Exception:
            pass
        try:
            eng = getattr(db_conn, "engine", None)
            if eng is not None:
                eng.dispose()
        except Exception:
            pass
    for target in (_ISO_DB_DIR, _ISO_DRAFTS_DIR):
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
