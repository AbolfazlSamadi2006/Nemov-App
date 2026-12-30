"""Unit tests for orphan health_records FK cleanup/prevention and RTL/BiDi fixes."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["NEMOV_TEST_ISOLATE_DRAFTS"] = "1"

_APP_REF = None


def _get_qapp():
    global _APP_REF
    from PyQt6.QtWidgets import QApplication
    _APP_REF = QApplication.instance() or _APP_REF or QApplication([])
    return _APP_REF


class TestHealthRecordFkAndRtlFixes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="nemov_fk_rtl_")
        self.db_path = Path(self._tmp.name) / "test.db"
        self._old_env = os.environ.get("NEMOV_TEST_DB_PATH")
        os.environ["NEMOV_TEST_DB_PATH"] = str(self.db_path)

        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker, scoped_session
        import nemov.database.connection as conn_mod
        from nemov.models.database_models import Base

        self._orig_engine = conn_mod.engine
        self._orig_session = conn_mod.SessionLocal
        self.engine = create_engine(
            f"sqlite:///{self.db_path.as_posix()}",
            echo=False,
            connect_args={"check_same_thread": False},
        )
        self.Session = scoped_session(
            sessionmaker(autocommit=False, autoflush=False, bind=self.engine, expire_on_commit=False)
        )
        conn_mod.engine = self.engine
        conn_mod.SessionLocal = self.Session
        Base.metadata.create_all(bind=self.engine)

    def tearDown(self):
        import nemov.database.connection as conn_mod

        try:
            self.Session.remove()
            self.engine.dispose()
        finally:
            conn_mod.engine = self._orig_engine
            conn_mod.SessionLocal = self._orig_session
            if self._old_env is None:
                os.environ.pop("NEMOV_TEST_DB_PATH", None)
            else:
                os.environ["NEMOV_TEST_DB_PATH"] = self._old_env
            self._tmp.cleanup()

    def test_migration_cleans_orphan_health_records_and_keeps_valid(self):
        import nemov.database.connection as conn_mod
        from nemov.models.database_models import Member, HealthRecord

        s = self.Session()
        m = Member(
            first_name="Ali",
            last_name="Test",
            phone="09120000001",
            membership_start_shamsi="1405/01/01",
            membership_expire_shamsi="1405/02/01",
        )
        s.add(m)
        s.commit()
        valid_id = m.id
        s.add(HealthRecord(member_id=valid_id, knee_injury="valid note"))
        s.add(HealthRecord(member_id=99901, other_medical="orphan1"))
        s.add(HealthRecord(member_id=99902, other_medical="orphan2"))
        s.commit()
        s.close()

        conn_mod.check_and_migrate_db()

        con = sqlite3.connect(str(self.db_path))
        fk = con.execute("PRAGMA foreign_key_check").fetchall()
        rows = con.execute("SELECT member_id, knee_injury FROM health_records").fetchall()
        con.close()
        self.assertEqual(fk, [])
        self.assertEqual(rows, [(valid_id, "valid note")])

    def test_get_and_update_health_record_reject_missing_member(self):
        from nemov.services.member_service import MemberService
        from nemov.models.database_models import HealthRecord

        rec = MemberService.get_health_record(999999)
        self.assertIsNone(rec)

        with self.assertRaises(ValueError):
            MemberService.update_health_record(999999, {"other_medical": "x"})

        s = self.Session()
        cnt = s.query(HealthRecord).count()
        s.close()
        self.assertEqual(cnt, 0)

    def test_delete_member_removes_health_record(self):
        from nemov.services.member_service import MemberService
        from nemov.models.database_models import Member, HealthRecord

        s = self.Session()
        m = Member(
            first_name="Sara",
            last_name="Test",
            phone="09120000002",
            membership_start_shamsi="1405/01/01",
            membership_expire_shamsi="1405/02/01",
        )
        s.add(m)
        s.commit()
        mid = m.id
        s.close()

        rec = MemberService.get_health_record(mid)
        self.assertIsNotNone(rec)
        self.assertTrue(MemberService.delete_member(mid))

        con = sqlite3.connect(str(self.db_path))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM health_records WHERE member_id=?", (mid,)).fetchone()[0], 0)
        self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
        con.close()

    def test_exercise_form_dialog_rtl_placeholders_and_contra_roundtrip(self):
        app = _get_qapp()
        self.assertIsNotNone(app)

        from nemov.views.workout_library_view import ExerciseFormDialog, _format_contra_fa, _parse_contra_keys

        self.assertEqual(_format_contra_fa("knee_injury, back_injury"), "آسیب زانو، آسیب کمر")
        self.assertEqual(_parse_contra_keys("آسیب زانو، آسیب کمر"), "knee_injury, back_injury")
        self.assertEqual(_parse_contra_keys("آسیب شانه، محدودیت خاص"), "shoulder_injury, محدودیت خاص")

        fake_ex = SimpleNamespace(
            id=1,
            name_fa="اسکوات تست",
            primary_muscle="legs_front",
            equipment="barbell",
            contraindications="knee_injury, back_injury",
            video_url="",
            description="توضیح",
            is_corrective=False,
            media_path=None,
            media_type="video",
            thumbnail_path=None,
            video_cloud_url=None,
        )
        dlg = ExerciseFormDialog(parent=None, exercise_data=fake_ex)
        try:
            first_item = dlg.combo_muscle.itemText(0)
            self.assertEqual(first_item, "انتخاب عضله هدف")
            self.assertNotIn("...", first_item)

            ph = dlg.txt_contra.placeholderText()
            self.assertFalse(any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in ph), f"ASCII in placeholder: {ph!r}")
            self.assertEqual(dlg.txt_contra.text(), "آسیب زانو، آسیب کمر")
            self.assertEqual(dlg.get_data()["contraindications"], "knee_injury, back_injury")
        finally:
            dlg.close()
            dlg.deleteLater()
            app.processEvents()

    def test_quick_library_delegate_uses_rtl_text_option(self):
        from PyQt6.QtCore import Qt
        from nemov.views.components.workout_studio_widgets import (
            _ExerciseLibraryModel,
            _VirtualizedExerciseListView,
        )

        app = _get_qapp()
        self.assertIsNotNone(app)
        model = _ExerciseLibraryModel()
        lv = _VirtualizedExerciseListView(model)
        try:
            dlg = lv.delegate
            self.assertEqual(dlg._rtl_text_opt.textDirection(), Qt.LayoutDirection.RightToLeft)
            self.assertIsInstance(lv.model(), _ExerciseLibraryModel)
        finally:
            lv.close()
            lv.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
