"""Root pytest session hooks ensuring temporary isolated test draft dirs are cleaned up."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest


@pytest.fixture(scope="session", autouse=True)
def _cleanup_isolated_test_drafts():
    os.environ.setdefault("NEMOV_TEST_ISOLATE_DRAFTS", "1")
    yield
    iso_dir = Path(tempfile.gettempdir()) / "nemov_test_drafts" / f"pid_{os.getpid()}"
    if iso_dir.exists():
        shutil.rmtree(iso_dir, ignore_errors=True)
