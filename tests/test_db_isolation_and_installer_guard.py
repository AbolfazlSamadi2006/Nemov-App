"""Guards preventing test DBs from polluting real data/backups/AppData or Windows installer builds."""

from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import config
from nemov.services import backup_service

ROOT_DIR = Path(__file__).resolve().parent.parent


def _make_tiny_sqlite(path: Path, usernames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE)")
        for idx, uname in enumerate(usernames, start=1):
            con.execute("INSERT INTO users (id, username) VALUES (?, ?)", (idx, uname))
        con.commit()
    finally:
        con.close()


class DbIsolationAndInstallerGuardTest(unittest.TestCase):
    """Ensures temp test DBs never overwrite real backups/AppData and installer DBs remain clean."""

    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_db_guard_"))
        self._orig_db = config.DB_PATH
        self._orig_bkp = config.BACKUPS_DIR
        self._orig_appdata = config.APPDATA_DATA_DIR

    def tearDown(self) -> None:
        config.DB_PATH = self._orig_db
        config.BACKUPS_DIR = self._orig_bkp
        config.APPDATA_DATA_DIR = self._orig_appdata
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_temp_db_cannot_pollute_non_temp_backups_or_appdata(self):
        temp_zone = self.tmp_dir / "temp_zone"
        prod_zone = self.tmp_dir / "prod_zone"
        temp_zone.mkdir()
        prod_zone.mkdir()

        fake_db = temp_zone / "e2e.db"
        _make_tiny_sqlite(fake_db, ["admin_e2e"])

        config.DB_PATH = fake_db
        config.BACKUPS_DIR = prod_zone / "backups"
        config.APPDATA_DATA_DIR = prod_zone / "appdata"

        with patch("nemov.services.backup_service.tempfile.gettempdir", return_value=str(temp_zone)), \
             patch("nemov.services.backup_service.checkpoint_wal"):
            out = backup_service.create_local_backup()

        self.assertIsNotNone(out)
        self.assertTrue(out.exists())
        self.assertEqual(out.resolve(), (temp_zone / "backups" / "latest_backup.db").resolve())
        self.assertFalse((prod_zone / "backups" / "latest_backup.db").exists())
        self.assertFalse((prod_zone / "appdata" / "nemov.db").exists())
        self.assertFalse((prod_zone / "appdata" / "yalda.db").exists())

    def test_02_temp_db_with_temp_backups_and_appdata_still_works(self):
        temp_zone = self.tmp_dir / "temp_zone"
        temp_zone.mkdir()
        iso_db = temp_zone / "isolated.db"
        _make_tiny_sqlite(iso_db, ["admin", "mehrab"])

        config.DB_PATH = iso_db
        config.BACKUPS_DIR = temp_zone / "backups"
        config.APPDATA_DATA_DIR = temp_zone / "appdata"

        with patch("nemov.services.backup_service.tempfile.gettempdir", return_value=str(temp_zone)), \
             patch("nemov.services.backup_service.checkpoint_wal"):
            out = backup_service.create_local_backup()

        self.assertEqual(out.resolve(), (temp_zone / "backups" / "latest_backup.db").resolve())
        self.assertTrue(out.exists())
        self.assertTrue((temp_zone / "appdata" / "nemov.db").exists())
        self.assertTrue((temp_zone / "appdata" / "yalda.db").exists())

    def test_03_installer_source_databases_are_clean_real_and_non_test(self):
        forbidden_test_users = {"admin_e2e", "coach_e2e", "test_trainer", "branding_coach", "qa_admin", "admin_audit"}
        expected_real_users = {"admin", "mehrab", "abolfazl"}

        for db_name in ("nemov.db", "yalda.db"):
            db_path = ROOT_DIR / "data" / db_name
            self.assertTrue(db_path.exists(), f"Missing installer source DB: {db_path}")
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
            try:
                integ = con.execute("PRAGMA integrity_check").fetchone()[0]
                self.assertEqual(integ, "ok", f"Corrupt DB {db_path}: {integ}")
                usernames = {r[0] for r in con.execute("SELECT username FROM users").fetchall()}
            finally:
                con.close()

            self.assertFalse(
                forbidden_test_users & usernames,
                f"Test accounts leaked into {db_path}: {forbidden_test_users & usernames}",
            )
            self.assertTrue(
                expected_real_users.issubset(usernames),
                f"Expected real users missing in {db_path}: found {usernames}",
            )

        nsi_text = (ROOT_DIR / "installer.nsi").read_text(encoding="utf-8")
        self.assertIn("SetOverwrite off", nsi_text)
        self.assertIn(r"data\nemov.db", nsi_text)
        self.assertIn(r"data\yalda.db", nsi_text)

        spec_text = (ROOT_DIR / "Nemov.spec").read_text(encoding="utf-8")
        self.assertIn("'tests'", spec_text)


if __name__ == "__main__":
    unittest.main()
