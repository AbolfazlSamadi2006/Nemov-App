# -*- coding: utf-8 -*-
"""Comprehensive isolated unit, integration, and QA tests for the Nemov Workout Studio Redesign."""
import gc
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["NEMOV_TEST_ISOLATE_DRAFTS"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pypdfium2 as pdfium
from PIL import Image
from PyQt6.QtCore import QCoreApplication, QEvent, QMimeData, QPoint, QPointF, Qt
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QFontDatabase, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QPushButton
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import scoped_session, sessionmaker

import config


def _create_isolated_db(tmp_dir: Path):
    """Creates a fresh isolated SQLite engine & binds nemov.database.connection to it."""
    import nemov.database.connection as db_conn
    from nemov.models.database_models import Base

    db_path = tmp_dir / "studio_redesign_test.db"
    test_engine = create_engine(
        f"sqlite:///{db_path}",
        echo=False,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(test_engine)
    orig_engine = db_conn.engine
    orig_session_local = db_conn.SessionLocal
    db_conn.engine = test_engine
    db_conn.SessionLocal = scoped_session(
        sessionmaker(autocommit=False, autoflush=False, bind=test_engine, expire_on_commit=False)
    )
    db_conn.check_and_migrate_db()
    return db_path, test_engine, orig_engine, orig_session_local


def _restore_db(test_engine, orig_engine, orig_session_local):
    import nemov.database.connection as db_conn

    try:
        db_conn.SessionLocal.remove()
        test_engine.dispose()
    except Exception:
        pass
    db_conn.engine = orig_engine
    db_conn.SessionLocal = orig_session_local


class TestWorkoutStudioRedesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_studio_qa_"))
        self.drafts_dir = self.tmp_dir / "drafts"
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        self.orig_data_dir = config.DATA_DIR
        self.orig_appdata_dir = config.APPDATA_DATA_DIR
        self.orig_db_path = config.DB_PATH

        config.DATA_DIR = self.tmp_dir
        config.APPDATA_DATA_DIR = self.tmp_dir / "appdata"
        config.APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)

        self.db_path, self.test_engine, self.orig_engine, self.orig_session_local = _create_isolated_db(self.tmp_dir)
        config.DB_PATH = self.db_path

        from nemov.auth.authentication import CurrentUser
        from nemov.utils.theme_manager import ThemeManager

        self._orig_user = getattr(CurrentUser, "_user", None)
        self.coach = SimpleNamespace(
            id=1,
            username="qa_studio_coach",
            full_name="مربی آزمون",
            display_name="مربی آزمون",
            first_name="مربی",
            last_name="آزمون",
            phone="09120001122",
            role="admin",
            is_admin=True,
        )
        CurrentUser.set(self.coach)
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self._widgets = []
        self._seed_data()

    def tearDown(self):
        from nemov.auth.authentication import CurrentUser
        from nemov.utils.theme_manager import ThemeManager

        for w in reversed(self._widgets):
            try:
                binder = getattr(w, "_draft_binder", None)
                if binder is not None:
                    binder.clear_draft(rotate_id=False, emit_signal=False)
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets.clear()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        gc.collect()

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        CurrentUser._user = self._orig_user
        _restore_db(self.test_engine, self.orig_engine, self.orig_session_local)
        config.DATA_DIR = self.orig_data_dir
        config.APPDATA_DATA_DIR = self.orig_appdata_dir
        config.DB_PATH = self.orig_db_path
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _seed_data(self):
        import nemov.database.connection as db_conn
        from nemov.models.database_models import Exercise, HealthRecord, Member, SystemSetting, User

        s = db_conn.get_session()
        try:
            s.add(SystemSetting(key="app_license_active", value="true"))
            u = User(
                username="qa_studio_coach",
                password_hash="dummy",
                role="admin",
                first_name="مربی",
                last_name="آزمون",
                full_name="مربی آزمون",
                phone="09120001122",
            )
            m0 = Member(
                first_name="آرش", last_name="سالم", phone="09121110000",
                gender="male", status="active", membership_type="12_sessions",
                membership_start_shamsi="1405/01/01",
                membership_expire_shamsi="1405/12/29",
            )
            m2 = Member(
                first_name="سارا", last_name="دوهشدار", phone="09121110002",
                gender="female", status="active", membership_type="12_sessions",
                membership_start_shamsi="1405/01/01",
                membership_expire_shamsi="1405/12/29",
            )
            m9 = Member(
                first_name="کیان", last_name="پرهشدار", phone="09121110009",
                gender="male", status="active", membership_type="16_sessions",
                membership_start_shamsi="1405/01/01",
                membership_expire_shamsi="1405/12/29",
            )
            exercises = [
                Exercise(
                    name_fa="پرس سینه هالتر", name_en="Barbell Bench Press",
                    primary_muscle="chest", equipment="هالتر",
                    description="توضیح پیش‌فرض بانک نباید خودکار چاپ شود",
                    contraindications="shoulder_injury",
                    video_cloud_url="https://storage.nemovapp.ir/video/bench.mp4",
                ),
                Exercise(
                    name_fa="قفسه سینه دمبل", name_en="Dumbbell Fly",
                    primary_muscle="سینه", equipment="دمبل",
                    description="بانک قفسه",
                ),
                Exercise(
                    name_fa="زیربغل هالتر خم", name_en="Bent Over Row",
                    primary_muscle="پشت و زیربغل", equipment="هالتر",
                    contraindications="back_injury",
                ),
                Exercise(
                    name_fa="نشر جانب دمبل", name_en="Lateral Raise",
                    primary_muscle="سرشانه", equipment="دمبل",
                ),
                Exercise(
                    name_fa="جلوبازو هالتر", name_en="Barbell Curl",
                    primary_muscle="جلوبازو", equipment="هالتر",
                ),
                Exercise(
                    name_fa="پشت‌بازو سیم‌کش", name_en="Cable Pushdown",
                    primary_muscle="پشت‌بازو", equipment="سیم‌کش",
                ),
                Exercise(
                    name_fa="اسکوات هالتر", name_en="Barbell Squat",
                    primary_muscle="پا و باسن", equipment="هالتر",
                    contraindications="knee_injury",
                ),
                Exercise(
                    name_fa="کرانچ شکم", name_en="Crunch",
                    primary_muscle="شکم و میان‌تنه", equipment="وزن بدن",
                ),
                Exercise(
                    name_fa="ساق پا ایستاده", name_en="Standing Calf Raise",
                    primary_muscle="ساق پا", equipment="دستگاه",
                ),
                Exercise(
                    name_fa="تمرین اصلاحی کمر و گودی کمر", name_en="Cat Cow Stretch",
                    primary_muscle="پشت", equipment="وزن بدن", is_corrective=True,
                ),
            ]
            s.add_all([u, m0, m2, m9] + exercises)
            s.flush()

            # 2 alerts for m2 (1 critical + 1 joint)
            hr2 = HealthRecord(
                member_id=m2.id,
                has_hypertension=True,
                knee_injury="درد خفیف زانوی راست در اسکوات عمیق",
            )
            # 9 alerts for m9 (3 critical + 3 joint + 3 other)
            mc9 = json.dumps({
                "bp": {"subs": ["high"], "note": "۱۴ روی ۹"},
                "diabetes": {"subs": ["type1"], "note": "انسولین روزانه"},
                "heart": {"subs": ["arrhythmia"], "note": "تاییدیه متخصص قلب"},
                "asthma": {"subs": ["exercise"], "note": "اسپری همراه ورزشکار"},
                "thyroid": {"subs": ["hypo"], "note": "لووتیروکسین"},
            }, ensure_ascii=False)
            hr9 = HealthRecord(
                member_id=m9.id,
                medical_conditions_json=mc9,
                knee_injury="آسیب مینیسک زانو",
                back_injury="بیرون‌زدگی دیسک L4-L5",
                shoulder_injury="تاندونیت شانه چپ",
                other_medical="حساسیت به کافئین",
            )
            s.add_all([hr2, hr9])
            s.commit()

            self.m0_id = m0.id
            self.m2_id = m2.id
            self.m9_id = m9.id
            self.ex_ids = [e.id for e in exercises]
            self.ex_objs = list(exercises)
        finally:
            s.close()

    def _make_editor(self):
        from nemov.views.workout_editor_view import WorkoutEditorView

        we = WorkoutEditorView()
        we.resize(1440, 960)
        we.show()
        self.app.processEvents()
        self._widgets.append(we)
        return we

    # ------------------------------------------------------------------
    # 1. Legacy SQLite migration + CRUD + load_plan_for_edit + restore_draft
    # ------------------------------------------------------------------
    def test_01_legacy_migration_crud_load_and_draft_roundtrip(self):
        import nemov.database.connection as db_conn
        from nemov.services.draft_service import DraftService
        from nemov.services.workout_service import WorkoutService

        # Build a legacy DB WITHOUT set_type column on workout_exercises
        legacy_path = self.tmp_dir / "legacy_no_set_type.db"
        con = sqlite3.connect(str(legacy_path))
        try:
            con.execute(
                """
                CREATE TABLE workout_exercises (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    day_id INTEGER NOT NULL,
                    exercise_id INTEGER NOT NULL,
                    custom_exercise_name VARCHAR(100),
                    sets INTEGER DEFAULT 3,
                    reps VARCHAR(50) DEFAULT '10-12',
                    weight_suggestion VARCHAR(50),
                    rest_seconds INTEGER DEFAULT 60,
                    tempo VARCHAR(20),
                    order_index INTEGER DEFAULT 1,
                    trainer_notes TEXT
                );
                """
            )
            con.commit()
        finally:
            con.close()

        legacy_engine = create_engine(f"sqlite:///{legacy_path}", connect_args={"check_same_thread": False})
        orig_eng = db_conn.engine
        try:
            db_conn.engine = legacy_engine
            db_conn.check_and_migrate_db()
            cols = [c["name"] for c in inspect(legacy_engine).get_columns("workout_exercises")]
            self.assertIn("set_type", cols)
            # Calling twice must be idempotent
            db_conn.check_and_migrate_db()
        finally:
            db_conn.engine = orig_eng
            legacy_engine.dispose()

        # WorkoutService CRUD round-trip with all 6 set_type values + invalid input
        all_types = ["single", "superset", "triset", "dropset", "rest_pause", "pyramid", "bogus_val"]
        ex_rows = [
            {
                "exercise_id": self.ex_ids[i % len(self.ex_ids)],
                "sets": 3,
                "reps": "10",
                "weight_suggestion": "40",
                "rest_seconds": 60,
                "tempo": "2-0-2-0",
                "set_type": st,
                "trainer_notes": f"نکته {i + 1}" if i == 0 else "",
            }
            for i, st in enumerate(all_types)
        ]
        created = WorkoutService.create_workout_plan(
            {"title": "برنامه کامل CRUD", "goal": "hypertrophy", "days_per_week": 1, "training_level": "intermediate"},
            [{"day_number": 1, "day_title": "سینه و پشت", "exercises": ex_rows}],
        )
        fetched = WorkoutService.get_plan_by_id(created.id)
        got_types = [we.set_type for we in fetched.days[0].workout_exercises]
        self.assertEqual(got_types, ["single", "superset", "triset", "dropset", "rest_pause", "pyramid", "single"])

        # Update persists changed set_type
        updated_rows = list(ex_rows)
        updated_rows[0] = dict(updated_rows[0], set_type="pyramid")
        WorkoutService.update_workout_plan(
            created.id,
            {"title": "برنامه آپدیت‌شده", "goal": "strength", "days_per_week": 1, "training_level": "advanced"},
            [{"day_number": 1, "day_title": "سینه جدید", "exercises": updated_rows}],
        )
        fetched2 = WorkoutService.get_plan_by_id(created.id)
        self.assertEqual(fetched2.days[0].workout_exercises[0].set_type, "pyramid")

        # load_plan_for_edit & restore_draft round-trip in WorkoutEditorView
        we = self._make_editor()
        we.load_plan_for_edit(created.id)
        self.assertEqual(we.txt_title.text(), "برنامه آپدیت‌شده")
        self.assertEqual(we._days_data[0]["exercises"][0]["set_type"], "pyramid")
        self.assertEqual(we._days_data[0]["exercises"][1]["set_type"], "superset")
        self.assertEqual(we._days_data[0]["exercises"][2]["set_type"], "triset")
        self.assertEqual(we._days_data[0]["exercises"][0]["trainer_notes"], "نکته 1")
        # Never auto-fill bank description on blank note rows
        self.assertEqual(we._days_data[0]["exercises"][1]["trainer_notes"], "")

        we.set_selected_member(self.m0_id)
        we._draft_binder.flush_now()
        payload = we._capture_draft_payload()
        draft = DraftService.save_draft(
            draft_id="roundtrip_set_type",
            section="workout_editor",
            section_title="برنامه‌ریزی تمرینی",
            title="پیش‌نویس ست",
            summary="7 حرکت",
            payload=payload,
        )
        we2 = self._make_editor()
        we2.restore_draft(draft)
        self.assertEqual(we2.txt_title.text(), "برنامه آپدیت‌شده")
        self.assertEqual([e["set_type"] for e in we2._days_data[0]["exercises"]],
                         ["pyramid", "superset", "triset", "dropset", "rest_pause", "pyramid", "single"])
        DraftService.delete_draft("roundtrip_set_type")

    # ------------------------------------------------------------------
    # 2. All 6 set_type values, linked-row roles & dangling validation
    # ------------------------------------------------------------------
    def test_02_set_types_linked_roles_and_dangling_validation(self):
        from nemov.utils.workout_helpers import (
            SET_TYPES,
            VALID_SET_TYPE_IDS,
            collect_workout_validation_errors,
            compute_set_group_roles,
            get_set_type_label,
            normalize_set_type,
        )

        self.assertEqual(len(SET_TYPES), 6)
        self.assertEqual(VALID_SET_TYPE_IDS, {"single", "superset", "triset", "dropset", "rest_pause", "pyramid"})
        self.assertEqual(normalize_set_type(None), "single")
        self.assertEqual(normalize_set_type(""), "single")
        self.assertEqual(normalize_set_type("SUPERSET"), "superset")
        self.assertEqual(normalize_set_type("invalid"), "single")
        self.assertEqual(get_set_type_label("superset", short=True), "سوپرست")
        self.assertEqual(get_set_type_label("triset", short=False), "تری‌ست (با ۲ بعدی)")

        rows = [
            {"set_type": "superset"},
            {"set_type": "single"},
            {"set_type": "triset"},
            {"set_type": "single"},
            {"set_type": "single"},
            {"set_type": "dropset"},
            {"set_type": "rest_pause"},
            {"set_type": "pyramid"},
        ]
        roles = compute_set_group_roles(rows)
        self.assertEqual(roles[0]["role"], "leader")
        self.assertEqual(roles[1]["role"], "paired")
        self.assertEqual(roles[1]["display_label"], "↳ متصل به بالایی")
        self.assertEqual(roles[1]["pdf_label"], "متصل سوپرست")
        self.assertEqual(roles[2]["role"], "leader")
        self.assertEqual(roles[3]["role"], "paired")
        self.assertEqual(roles[4]["role"], "paired")
        self.assertEqual(roles[3]["display_label"], "↳ متصل به بالایی")
        self.assertEqual(roles[4]["pdf_label"], "متصل تری‌ست")
        self.assertEqual([roles[i]["kind"] for i in (5, 6, 7)], ["dropset", "rest_pause", "pyramid"])
        self.assertEqual(compute_set_group_roles([]), [])

        # UI row card displays 'متصل به بالایی' (with @2x RTL vector arrow icon) on paired row
        we = self._make_editor()
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[0], "set_type": "superset"})
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[1], "set_type": "single"})
        self.app.processEvents()
        self.assertIsNotNone(we._row_cards[1].lbl_paired)
        self.assertEqual(we._row_cards[1].lbl_paired.text(), "متصل به بالایی")
        self.assertIsNotNone(we._row_cards[1].lbl_paired._icon_lbl.pixmap())
        self.assertFalse(we._row_cards[1].lbl_paired._icon_lbl.pixmap().isNull())

        # Dangling superset (last row) & dangling triset (second-to-last row)
        errs_sup = collect_workout_validation_errors(
            "تست",
            [{"day_title": "روز سینه", "exercises": [{"sets": "3", "reps": "10", "rest": "60", "set_type": "superset"}]}],
            mode="save",
        )
        self.assertTrue(any(e["rule"] == "superset" for e in errs_sup))

        errs_tri = collect_workout_validation_errors(
            "تست",
            [{"day_title": "روز سینه", "exercises": [
                {"sets": "3", "reps": "10", "rest": "60", "set_type": "triset"},
                {"sets": "3", "reps": "10", "rest": "60", "set_type": "single"},
            ]}],
            mode="save",
        )
        self.assertTrue(any(e["rule"] == "triset" for e in errs_tri))

    # ------------------------------------------------------------------
    # 3. Ordered Multi-Select Queue (۱، ۲، ۳) + Undo + Filter Persistence
    # ------------------------------------------------------------------
    def test_03_ordered_multiselect_queue_persistence_and_single_undo(self):
        we = self._make_editor()
        rail = we.library_rail

        id_a, id_b, id_c = self.ex_ids[0], self.ex_ids[2], self.ex_ids[6]
        rail.toggle_queue(id_a)
        rail.toggle_queue(id_b)
        rail.toggle_queue(id_c)
        self.assertEqual(rail.get_queued_ids(), [id_a, id_b, id_c])
        self.assertEqual(rail.get_queue_order_text(id_a), "۱")
        self.assertEqual(rail.get_queue_order_text(id_b), "۲")
        self.assertEqual(rail.get_queue_order_text(id_c), "۳")

        # Uncheck middle item -> auto-renumbers remaining to ۱، ۲
        rail.toggle_queue(id_b)
        self.assertEqual(rail.get_queued_ids(), [id_a, id_c])
        self.assertEqual(rail.get_queue_order_text(id_a), "۱")
        self.assertEqual(rail.get_queue_order_text(id_c), "۲")
        self.assertEqual(rail.get_queue_order_text(id_b), "")

        # Re-add id_b -> becomes ۳; survives muscle filter & search switches!
        rail.toggle_queue(id_b)
        rail.toggle_muscle_filter("chest")
        rail.txt_search.setText("اسکوات")
        self.app.processEvents()
        self.assertEqual(rail.get_queued_ids(), [id_a, id_c, id_b])
        rail.toggle_muscle_filter("chest")
        rail.txt_search.setText("")
        self.app.processEvents()
        self.assertEqual(rail.get_queue_order_text(id_a), "۱")
        self.assertEqual(rail.get_queue_order_text(id_c), "۲")
        self.assertEqual(rail.get_queue_order_text(id_b), "۳")

        # Clear button resets queue
        rail.btn_batch_clear.click()
        self.assertEqual(rail.get_queued_ids(), [])

        # Queue 3 exercises and batch-add -> exact order & ONE single Undo step!
        rail.toggle_queue(id_c)
        rail.toggle_queue(id_a)
        rail.toggle_queue(id_b)
        rail.btn_batch_add.click()
        self.app.processEvents()
        added_ids = [e["exercise_id"] for e in we._days_data[0]["exercises"]]
        self.assertEqual(added_ids, [id_c, id_a, id_b])
        self.assertEqual(rail.get_queued_ids(), [])

        we.undo()
        self.assertEqual(len(we._days_data[0]["exercises"]), 0)
        we.redo()
        self.assertEqual([e["exercise_id"] for e in we._days_data[0]["exercises"]], [id_c, id_a, id_b])

    # ------------------------------------------------------------------
    # 4. Mouse Wheel Protection (popup closed)
    # ------------------------------------------------------------------
    def test_04_mouse_wheel_protection_on_all_combos(self):
        we = self._make_editor()
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[0]})
        self.app.processEvents()

        # Ensure multiple items exist in templates and member combos
        self.assertGreaterEqual(we.combo_member.count(), 2)
        we.combo_templates.addItem("الگوی اول", 101)
        we.combo_templates.addItem("الگوی دوم", 102)
        we.combo_member.setCurrentIndex(0)
        we.combo_templates.setCurrentIndex(0)
        we.combo_level.setCurrentIndex(0)
        set_combo = we._row_cards[0].combo_set_type
        set_combo.setCurrentIndex(0)

        for cmb in (set_combo, we.combo_member, we.combo_templates, we.combo_level):
            before = cmb.currentIndex()
            ev = QWheelEvent(
                QPointF(10, 10),
                QPointF(10, 10),
                QPoint(0, -120),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            self.app.sendEvent(cmb, ev)
            self.app.processEvents()
            self.assertEqual(cmb.currentIndex(), before, f"Wheel changed index on {cmb.objectName() or type(cmb).__name__}")

    # ------------------------------------------------------------------
    # 5. 4x3 Muscle Filter Grid, bLumbar bg strip, Emerald recolor, Custom Ex
    # ------------------------------------------------------------------
    def test_05_muscle_grid_bg_strip_emerald_recolor_and_custom_exercise(self):
        from nemov.utils.workout_helpers import MUSCLE_FILTERS
        from nemov.views.components.workout_studio_widgets import (
            _shift_overlay_hue_to_emerald,
            load_muscle_thumb_pixmap,
            strip_white_background_pil,
        )

        we = self._make_editor()
        rail = we.library_rail

        # Exact 12 buttons (4x3 grid), NO 'all' button
        self.assertEqual(len(rail.filter_buttons), 12)
        self.assertNotIn("all", rail.filter_buttons)
        self.assertEqual(list(rail.filter_buttons.keys()), [m["key"] for m in MUSCLE_FILTERS])

        # Toggle on/off
        rail.toggle_muscle_filter("chest")
        self.assertEqual(rail.active_filter, "chest")
        self.assertGreaterEqual(len(rail._filtered_exercises()), 1)
        self.assertTrue(all(e["muscle_key"] == "chest" for e in rail._filtered_exercises()))
        rail.toggle_muscle_filter("chest")
        self.assertIsNone(rail.active_filter)

        # White-background stripping on bLumbar-Thoracic.png (corner alpha == 0)
        lumbar_path = PROJECT_ROOT / "resources" / "images" / "anatomy" / "bLumbar-Thoracic.png"
        self.assertTrue(lumbar_path.exists())
        with Image.open(lumbar_path) as im:
            stripped = strip_white_background_pil(im)
            self.assertEqual(stripped.getpixel((0, 0))[3], 0)
            self.assertEqual(stripped.getpixel((stripped.width - 1, 0))[3], 0)
            self.assertEqual(stripped.getpixel((0, stripped.height - 1))[3], 0)
            self.assertEqual(stripped.getpixel((stripped.width - 1, stripped.height - 1))[3], 0)
        # All 12 thumbnails non-null
        for mf in MUSCLE_FILTERS:
            pm = load_muscle_thumb_pixmap(mf["key"], size=18, circular=True)
            self.assertFalse(pm.isNull(), f"Null thumbnail for {mf['key']}")

        # Emerald recoloring on red muscle overlay
        chest_path = PROJECT_ROOT / "resources" / "images" / "anatomy" / "front_chest.webp"
        with Image.open(chest_path) as im:
            green_im = _shift_overlay_hue_to_emerald(im.convert("RGBA"), 148.0)
            greens = 0
            for px in list(green_im.get_flattened_data())[::17]:
                if px[3] > 180 and px[1] > px[0] + 20 and px[1] > px[2]:
                    greens += 1
            self.assertGreater(greens, 100)

        # Custom / unlisted exercise insertion + UnregisteredItemsDialog handling
        with patch("nemov.views.workout_editor_view.QInputDialog.getText", return_value=("اسکات بلغاری اختصاصی", True)):
            rail.add_custom_requested.emit("اسکات بلغاری اختصاصی")
        self.assertEqual(we._days_data[0]["exercises"][0]["custom_exercise_name"], "اسکات بلغاری اختصاصی")
        self.assertIsNone(we._days_data[0]["exercises"][0]["exercise_id"])

        we.txt_title.setText("برنامه با حرکت دلخواه")
        we._days_data[0]["day_title"] = "روز پا"
        we._days_data[1]["day_title"] = "روز سینه"
        we._days_data[2]["day_title"] = "روز پشت"
        we.add_exercise_row(1, ex_data={"exercise_id": self.ex_ids[0]})
        we.add_exercise_row(2, ex_data={"exercise_id": self.ex_ids[2]})
        we._refresh_views()
        with patch("nemov.views.workout_editor_view.UnregisteredItemsDialog") as mock_unreg, \
             patch("nemov.views.workout_editor_view.QMessageBox.information"):
            mock_unreg.ACTION_CANCEL = 0
            mock_unreg.ACTION_UNLISTED = 1
            mock_unreg.return_value.exec.return_value = QDialog.DialogCode.Accepted
            mock_unreg.return_value.action_result = 1
            plan = we.save_plan()
            mock_unreg.assert_called_once()
            self.assertIsNotNone(plan)

    # ------------------------------------------------------------------
    # 6. Drag-and-drop reordering + Undo/Redo + 5s UndoDeleteBanner
    # ------------------------------------------------------------------
    def test_06_dnd_reorder_board_cross_day_and_day_delete_undo_banner(self):
        from nemov.views.components.workout_studio_widgets import (
            MIME_BOARD_DAY,
            MIME_BOARD_EX,
            MIME_DAY_TAB,
            MIME_ROW_IDX,
        )

        we = self._make_editor()
        we._days_data[0]["day_title"] = "روز الف"
        we._days_data[1]["day_title"] = "روز ب"
        we._days_data[2]["day_title"] = "روز ج"
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[0]})
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[1]})
        we.add_exercise_row(1, ex_data={"exercise_id": self.ex_ids[2]})
        we._refresh_views()
        self.app.processEvents()

        # 6a. Day tab DnD: drop day 0 onto day 2
        mime_tab = QMimeData()
        mime_tab.setData(MIME_DAY_TAB, b"0")
        ev_tab = QDropEvent(QPointF(5, 5), Qt.DropAction.MoveAction, mime_tab, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        we.day_tabs_bar._pills[2].dropEvent(ev_tab)
        self.assertEqual([d["day_title"] for d in we._days_data], ["روز ب", "روز ج", "روز الف"])
        we.undo()
        self.assertEqual([d["day_title"] for d in we._days_data], ["روز الف", "روز ب", "روز ج"])

        # 6b. Exercise row DnD: drop row 0 onto row 1
        we._select_day(0, switch_to_day_view=True)
        self.app.processEvents()
        mime_row = QMimeData()
        mime_row.setData(MIME_ROW_IDX, b"0")
        ev_row = QDropEvent(QPointF(5, 5), Qt.DropAction.MoveAction, mime_row, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        we._row_cards[1].dropEvent(ev_row)
        self.assertEqual([e["exercise_id"] for e in we._days_data[0]["exercises"]], [self.ex_ids[1], self.ex_ids[0]])
        we.undo()
        self.assertEqual([e["exercise_id"] for e in we._days_data[0]["exercises"]], [self.ex_ids[0], self.ex_ids[1]])

        # 6c. Weekly Board day column DnD + cross-day exercise card move
        we._set_view_mode("board")
        self.app.processEvents()
        mime_col = QMimeData()
        mime_col.setData(MIME_BOARD_DAY, b"0")
        ev_col = QDropEvent(QPointF(5, 5), Qt.DropAction.MoveAction, mime_col, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        we.kanban_board._columns[1].dropEvent(ev_col)
        self.assertEqual([d["day_title"] for d in we._days_data], ["روز ب", "روز الف", "روز ج"])

        # Cross-day exercise move: day 0 ex 0 -> day 2 column
        mime_ex = QMimeData()
        mime_ex.setData(MIME_BOARD_EX, b"0:0")
        ev_ex = QDropEvent(QPointF(5, 5), Qt.DropAction.MoveAction, mime_ex, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        we.kanban_board._columns[2].dropEvent(ev_ex)
        self.assertEqual(len(we._days_data[0]["exercises"]), 0)
        self.assertEqual(len(we._days_data[2]["exercises"]), 1)
        self.assertEqual(we._days_data[2]["exercises"][0]["exercise_id"], self.ex_ids[2])
        we.undo()
        self.assertEqual(len(we._days_data[0]["exercises"]), 1)

        # 6d. Non-empty day delete triggers 5-second UndoDeleteBanner & undo restores!
        self.assertGreater(len(we._days_data[1]["exercises"]), 0)
        we._on_day_delete_requested(1)
        self.assertEqual(len(we._days_data), 2)
        self.assertTrue(we.undo_delete_banner.isVisible())
        self.assertEqual(we.undo_delete_banner.remaining_seconds, 5)
        we.undo_delete_banner.trigger_undo()
        self.assertEqual(len(we._days_data), 3)
        self.assertEqual(len(we._days_data[1]["exercises"]), 2)

        # Deleting again and committing keeps deletion
        we._on_day_delete_requested(1)
        we.undo_delete_banner.commit_now()
        self.assertEqual(len(we._days_data), 2)

    # ------------------------------------------------------------------
    # 7. Smart Contextual Validation Callout
    # ------------------------------------------------------------------
    def test_07_smart_validation_callout_navigation_fix_and_wrap(self):
        we = self._make_editor()
        we._set_view_mode("board")
        we.txt_title.setText("")
        we.combo_member.set_empty()
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[0], "sets": "0", "reps": "10", "rest": "60"})
        we._days_data[0]["day_title"] = ""
        we._days_data[1]["day_title"] = "روز دو"
        we._days_data[2]["day_title"] = "روز سه"
        self.app.processEvents()

        we.assign_plan()
        self.app.processEvents()
        c = we.validation_callout
        self.assertTrue(c.isVisible())
        self.assertFalse(c.is_fixed_state)
        # First error -> prev hidden, next visible
        self.assertFalse(c.btn_prev.isVisible())
        self.assertTrue(c.btn_next.isVisible())
        self.assertFalse(c.btn_fix.isVisible())

        # Fix title -> emerald ready state & fix button appears!
        we.txt_title.setText("برنامه معتبر")
        we._on_title_edited("برنامه معتبر")
        self.app.processEvents()
        self.assertTrue(c.is_fixed_state)
        self.assertTrue(c.btn_fix.isVisible())

        # Confirm fix -> advances to athlete error
        we._confirm_current_validation_fix()
        self.assertFalse(c.is_fixed_state)
        self.assertEqual(we._val_errors[we._val_idx]["rule"], "athlete")

        # Navigate to last error -> next hidden, prev visible
        we._focus_validation_error(len(we._val_errors) - 1)
        self.assertTrue(c.btn_prev.isVisible())
        self.assertFalse(c.btn_next.isVisible())

        # Jump to 'sets' error -> auto-switches to Single-Day View!
        we._set_view_mode("board")
        sets_idx = next(i for i, e in enumerate(we._val_errors) if e["rule"] == "sets")
        we._focus_validation_error(sets_idx)
        self.assertEqual(we._view_mode, "day")
        self.assertEqual(we._active_day_idx, 0)

        # Confirming fix on the LAST remaining error wraps cleanly to index 0
        we.combo_member.setCurrentIndex(we.combo_member.findData(self.m0_id))
        we._days_data[0]["exercises"][0]["sets"] = "3"
        we._days_data[0]["day_title"] = "روز اول"
        we.add_exercise_row(1, ex_data={"exercise_id": self.ex_ids[1]})
        we.add_exercise_row(2, ex_data={"exercise_id": self.ex_ids[2]})
        we._val_errors = [
            {"rule": "plan_title", "target_key": "plan_title", "day_idx": None, "ex_idx": None, "msg": "عنوان"},
            {"rule": "day_title", "target_key": "day_title:0", "day_idx": 0, "ex_idx": None, "msg": "روز"},
        ]
        we.txt_title.setText("")
        we._days_data[0]["day_title"] = "روز اول"
        we._val_idx = 1
        we._confirm_current_validation_fix()
        self.assertEqual(we._val_idx, 0)
        self.assertEqual(we._val_errors[0]["rule"], "plan_title")

        # Fix final error -> callout hides
        we.txt_title.setText("عنوان کامل")
        we._confirm_current_validation_fix()
        self.assertFalse(c.isVisible())

    # ------------------------------------------------------------------
    # 8. Smart Health Header & Animated 3-Column Drawer (0, 2, 9 alerts)
    # ------------------------------------------------------------------
    def test_08_health_header_and_3col_drawer_0_2_9_alerts(self):
        we = self._make_editor()
        hh = we.health_header

        # 0 alerts -> green check badge
        we.set_selected_member(self.m0_id)
        self.app.processEvents()
        self.assertEqual(hh.alerts["total"], 0)
        self.assertIn("بدون هشدار پزشکی", [l.text() for l in hh.findChildren(type(we.lbl_header_title))])
        self.assertIsNone(hh._capsule_btn)

        # 2 alerts -> inline clickable vector pills (no capsule)
        we.set_selected_member(self.m2_id)
        self.app.processEvents()
        self.assertEqual(hh.alerts["total"], 2)
        self.assertIsNone(hh._capsule_btn)
        self.assertEqual(len(hh.findChildren(QPushButton)), 2)

        # 9 alerts -> compact Smart Severity Capsule + 3-column drawer
        we.set_selected_member(self.m9_id)
        self.app.processEvents()
        self.assertEqual(hh.alerts["total"], 9)
        self.assertEqual(len(hh.alerts["critical"]), 3)
        self.assertEqual(len(hh.alerts["joint"]), 3)
        self.assertEqual(len(hh.alerts["other"]), 3)
        self.assertIsNotNone(hh._capsule_btn)
        hh.set_drawer_open(True, animate=False)
        self.app.processEvents()
        self.assertTrue(hh.drawer.isVisible())
        self.assertGreater(hh.drawer.maximumHeight(), 80)
        self.assertEqual(hh._cols_layout.count(), 3)

        # Zero raw emojis inside health header
        all_texts = "".join(b.text() for b in hh.findChildren(QPushButton))
        for em in ("⚠", "🚨", "💊", "ℹ", "✓", "♥"):
            self.assertNotIn(em, all_texts)

    # ------------------------------------------------------------------
    # 9. Weekly Board (Option A) selection, edit transition & totals
    # ------------------------------------------------------------------
    def test_09_weekly_board_option_a_interactions_and_totals(self):
        we = self._make_editor()
        we._days_data[0]["day_title"] = "سینه"
        we._days_data[1]["day_title"] = "پشت و اصلاحی"
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[0], "sets": "4", "rest": "90"})
        we.add_exercise_row(1, ex_data={"exercise_id": self.ex_ids[9], "sets": "3", "rest": "45", "is_corrective": True})
        we._set_view_mode("board")
        self.app.processEvents()

        # Single-click on day 1 STAYS in board view & updates active day + KPIs
        QTest.mouseClick(we.kanban_board._columns[1], Qt.MouseButton.LeftButton, pos=QPoint(40, 40))
        self.app.processEvents()
        self.assertEqual(we._view_mode, "board")
        self.assertEqual(we._active_day_idx, 1)
        self.assertEqual(we._kpi_sets[2].text(), "۳")

        # Weekly summary bar shows real totals + corrective chip
        sum_texts = " ".join(lbl.text() for lbl in we.kanban_board.summary_bar.findChildren(type(we.lbl_header_title)))
        self.assertIn("خلاصه کل هفته", sum_texts)
        self.assertIn("۷", sum_texts)  # 4 + 3 sets
        self.assertIn("اصلاحی ۳", sum_texts)

        # Clicking 'ویرایش دقیق' transitions to Single-Day View for that day
        we.kanban_board._columns[1].btn_edit.click()
        self.app.processEvents()
        self.assertEqual(we._view_mode, "day")
        self.assertEqual(we._active_day_idx, 1)

    # ------------------------------------------------------------------
    # 10. Real PDF generation + ViewWorkoutPlanDialog
    # ------------------------------------------------------------------
    def test_10_pdf_generation_and_view_workout_plan_dialog(self):
        from nemov.pdf.pdf_generator import PDFGenerator
        from nemov.services.workout_service import WorkoutService
        from nemov.views.member_detail_view import ViewWorkoutPlanDialog

        long_note = (
            "مکث ۲ ثانیه‌ای در پایین حرکت با کنترل کامل کتف و ستون فقرات.\n"
            "در ست آخر تا آستانه ناتوانی کنترل‌شده ادامه دهید و از قفل کامل مفصل پرهیز کنید."
        )
        plan = WorkoutService.create_workout_plan(
            {"title": "برنامه PDF کامل", "goal": "hypertrophy", "days_per_week": 1, "training_level": "intermediate"},
            [{
                "day_number": 1,
                "day_title": "روز ۱: روز تمرین سینه و پشت",
                "exercises": [
                    {"exercise_id": self.ex_ids[0], "sets": 4, "reps": "8-10", "weight_suggestion": "70", "rest_seconds": 90, "tempo": "3-1-1-0", "set_type": "superset", "trainer_notes": long_note},
                    {"exercise_id": self.ex_ids[1], "sets": 4, "reps": "12", "weight_suggestion": "14", "rest_seconds": 60, "tempo": "2-0-2-0", "set_type": "single", "trainer_notes": ""},
                    {"exercise_id": self.ex_ids[2], "sets": 3, "reps": "10", "weight_suggestion": "60", "rest_seconds": 90, "tempo": "2-1-2-0", "set_type": "triset", "trainer_notes": ""},
                    {"exercise_id": self.ex_ids[3], "sets": 3, "reps": "12", "weight_suggestion": "10", "rest_seconds": 45, "tempo": "2-0-1-0", "set_type": "single", "trainer_notes": ""},
                    {"exercise_id": self.ex_ids[4], "sets": 3, "reps": "12", "weight_suggestion": "20", "rest_seconds": 60, "tempo": "2-0-2-0", "set_type": "single", "trainer_notes": ""},
                    {"exercise_id": self.ex_ids[5], "sets": 3, "reps": "15", "weight_suggestion": "25", "rest_seconds": 45, "tempo": "2-0-1-0", "set_type": "dropset", "trainer_notes": ""},
                    {"exercise_id": self.ex_ids[6], "sets": 3, "reps": "8", "weight_suggestion": "80", "rest_seconds": 120, "tempo": "3-1-1-0", "set_type": "rest_pause", "trainer_notes": ""},
                    {"exercise_id": self.ex_ids[7], "sets": 4, "reps": "15", "weight_suggestion": "-", "rest_seconds": 45, "tempo": "2-1-2-0", "set_type": "pyramid", "trainer_notes": ""},
                ],
            }],
        )
        full_plan = WorkoutService.get_plan_by_id(plan.id)
        member = SimpleNamespace(
            id=self.m0_id, full_name="آرش سالم", membership_expire_shamsi="1405/12/29", user_id=1,
        )

        out_pdf = self.tmp_dir / "studio_full.pdf"
        PDFGenerator.generate_workout_pdf(member, full_plan, str(out_pdf))
        self.assertTrue(out_pdf.exists() and out_pdf.stat().st_size > 15_000)

        raw = out_pdf.read_bytes()
        self.assertIn(b"https://storage.nemovapp.ir/video/bench.mp4", raw)

        doc = pdfium.PdfDocument(str(out_pdf))
        txt = "".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))
        doc.close()
        self.assertNotIn("توضیح پیش‌فرض بانک نباید خودکار چاپ شود", txt)
        self.assertNotIn("روز ۱: روز ۱:", txt)

        # ViewWorkoutPlanDialog checks
        dlg = ViewWorkoutPlanDialog(full_plan, member)
        self._widgets.append(dlg)
        dlg.show()
        self.app.processEvents()
        from PyQt6.QtWidgets import QTabWidget, QTableWidget
        tabs = dlg.findChild(QTabWidget)
        self.assertIsNotNone(tabs)
        self.assertNotIn("روز ۱: روز ۱:", tabs.tabText(0))
        tbl = dlg.findChild(QTableWidget)
        self.assertEqual(tbl.columnCount(), 10)
        self.assertEqual(tbl.horizontalHeaderItem(2).text(), "سیستم ست")
        self.assertEqual(tbl.item(0, 2).text(), "سوپرست (با بعدی)")
        self.assertEqual(tbl.item(1, 2).text(), "متصل به بالایی")
        self.assertFalse(tbl.item(1, 2).icon().isNull())
        self.assertEqual(tbl.item(2, 2).text(), "تری‌ست (با ۲ بعدی)")
        self.assertEqual(tbl.item(3, 2).text(), "متصل به بالایی")
        self.assertFalse(tbl.item(3, 2).icon().isNull())
        self.assertEqual(tbl.item(4, 2).text(), "متصل به بالایی")
        self.assertFalse(tbl.item(4, 2).icon().isNull())
        self.assertEqual(tbl.item(5, 2).text(), "دراپ‌ست")
        self.assertEqual(tbl.item(6, 2).text(), "رست-پاز")
        self.assertEqual(tbl.item(7, 2).text(), "هرمی")
        # Row 1 has empty trainer_notes -> bank description must NOT leak
        btn_note_r1 = tbl.cellWidget(1, 8)
        self.assertTrue(btn_note_r1 is None or not isinstance(btn_note_r1, QPushButton) or "مشاهده" not in btn_note_r1.text())

    # ------------------------------------------------------------------
    # 11. Rule 9: 'tests' excluded in Nemov.spec
    # ------------------------------------------------------------------
    def test_11_rule9_tests_excluded_in_nemov_spec(self):
        spec_text = (PROJECT_ROOT / "Nemov.spec").read_text(encoding="utf-8")
        self.assertIn("'tests'", spec_text)
        self.assertIn("excludes=[", spec_text)

    # ------------------------------------------------------------------
    # 12. Model 1 rail switcher, laptop no-overlap & 180° flip animation
    # ------------------------------------------------------------------
    def test_12_model1_rail_switcher_laptop_no_overlap_and_animated_flip(self):
        from PyQt6.QtCore import QAbstractAnimation, QEasingCurve

        we = self._make_editor()
        we.resize(1280, 740)
        we.show()
        for _ in range(4):
            self.app.processEvents()

        rail = we.library_rail
        self.assertEqual(rail.active_rail_tab, "lib")
        self.assertEqual(rail.rail_stack.currentIndex(), 0)
        self.assertEqual(rail.rail_switcher._lib_count, len(rail._exercises))
        self.assertEqual(rail.rail_switcher._anat_count, 0)

        # Verify strict non-overlapping geometry in Library tab at laptop 1280x740
        g_geo = rail._grid_wrap.geometry()
        s_geo = rail.scroll_area.geometry()
        b_geo = rail.btn_add_custom.geometry()
        self.assertLess(g_geo.bottom(), s_geo.top())
        self.assertLess(s_geo.bottom(), b_geo.top())
        self.assertGreaterEqual(s_geo.height(), 150)

        # Add exercises spanning chest + corrective back -> active muscle badge updates live!
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[0], "sets": "4"})
        we.add_exercise_row(0, ex_data={"exercise_id": self.ex_ids[7], "sets": "3"})
        self.app.processEvents()
        self.assertGreaterEqual(rail.rail_switcher._anat_count, 2)

        # Switch to Anatomy tab with animated switcher
        rail.set_rail_tab("anat", animate=True)
        self.assertEqual(rail.active_rail_tab, "anat")
        self.assertEqual(rail.rail_stack.currentIndex(), 1)
        for _ in range(4):
            self.app.processEvents()

        anat = rail.anatomy_widget
        self.assertGreaterEqual(anat.canvas.height(), 200)
        # Ensure canvas caption pill sits strictly above the legend row
        c_bottom = anat.canvas.mapTo(anat, anat.canvas.rect().bottomLeft()).y()
        l_top = anat._dot_norm.mapTo(anat, anat._dot_norm.rect().topLeft()).y()
        self.assertLess(c_bottom, l_top)

        # Verify smooth 180° animated horizontal flip Front -> Back -> Front
        self.assertEqual(anat.current_view, "front")
        self.assertEqual(anat.canvas._flip_anim.duration(), 320)
        self.assertEqual(anat.canvas._flip_anim.easingCurve().type(), QEasingCurve.Type.InOutCubic)
        anat.set_view("back", animate=True)
        self.assertEqual(anat.canvas._flip_anim.state(), QAbstractAnimation.State.Running)
        anat.canvas._on_flip_tick(0.25)
        self.assertEqual(anat.canvas._current_view, "front")
        anat.canvas._on_flip_tick(0.75)
        self.assertEqual(anat.canvas._current_view, "back")
        anat.canvas._flip_anim.stop()
        anat.canvas._on_flip_finished()
        self.assertEqual(anat.current_view, "back")
        self.assertEqual(anat.canvas._flip_progress, 1.0)

        # Flip back via clicking canvas
        anat.canvas.clicked.emit()
        self.assertEqual(anat.current_view, "front")
        self.assertEqual(anat.canvas._flip_anim.state(), QAbstractAnimation.State.Running)
        anat.canvas._flip_anim.stop()
        anat.canvas._on_flip_finished()

        # Smart validation on empty day automatically switches rail from 'anat' -> 'lib'
        rail.set_rail_tab("anat", animate=False)
        we.add_day()
        we.txt_title.setText("برنامه تست")
        we.txt_day_title.setText("روز اول")
        self.app.processEvents()
        target = we._resolve_target_widget({"rule": "day_empty", "day_idx": 1})
        self.assertIs(target, rail.txt_search)
        self.assertEqual(rail.active_rail_tab, "lib")

    # ------------------------------------------------------------------
    # 13. Virtualized Library (1,005 exercises): Latency, Clicks & Reload
    # ------------------------------------------------------------------
    def test_13_virtualized_library_1005_exercises_performance_and_interactions(self):
        import time
        import nemov.database.connection as db_conn
        from nemov.models.database_models import Exercise
        from nemov.services.workout_service import WorkoutService
        from nemov.views.workout_editor_view import WorkoutEditorView

        muscles = [
            ("سینه", "chest", False),
            ("پشت", "back", False),
            ("شانه", "shoulder", False),
            ("جلوبازو", "biceps", False),
            ("پشت‌بازو", "triceps", False),
            ("پا", "legs", False),
            ("شکم", "core", False),
            ("ساق", "calves", False),
            ("پشت", "corrective", True),
        ]
        # Seed additional exercises so total >= 1,005 (syncs cleanly whether legacy or v2 catalog is loaded)
        s = db_conn.get_session()
        try:
            current_cnt = s.query(Exercise).count()
            to_add = max(0, 1005 - current_cnt)
            expected_total = current_cnt + to_add
            bulk = []
            for i in range(to_add):
                pm, _mk, is_corr = muscles[i % len(muscles)]
                bulk.append(Exercise(
                    name_fa=f"حرکت تستی شماره {i + 1}" + (" اصلاحی" if is_corr else ""),
                    name_en=f"Benchmark Exercise {i + 1}",
                    primary_muscle=pm,
                    equipment="دمبل" if i % 2 == 0 else "هالتر",
                    is_corrective=is_corr,
                ))
            if bulk:
                s.add_all(bulk)
                s.commit()
            total_db_ex = s.query(Exercise).count()
        finally:
            s.close()
        self.assertGreaterEqual(total_db_ex, 1005)
        self.assertEqual(total_db_ex, expected_total)

        t0 = time.perf_counter()
        we = WorkoutEditorView()
        init_ms = (time.perf_counter() - t0) * 1000.0
        self._widgets.append(we)
        we.resize(1280, 740)

        t1 = time.perf_counter()
        we.show()
        self.app.processEvents()
        show1_ms = (time.perf_counter() - t1) * 1000.0

        we.hide()
        self.app.processEvents()
        t2 = time.perf_counter()
        we.show()
        self.app.processEvents()
        show2_ms = (time.perf_counter() - t2) * 1000.0

        rail = we.library_rail
        self.assertEqual(rail.visible_exercise_count(), expected_total)
        vis = rail.get_visible_exercises()
        self.assertEqual(len(vis), expected_total)

        q_times = []
        for ex in vis[:3]:
            tq = time.perf_counter()
            rail.toggle_queue(ex["id"])
            self.app.processEvents()
            q_times.append((time.perf_counter() - tq) * 1000.0)
        rail.clear_queue()
        self.app.processEvents()

        tf = time.perf_counter()
        rail.toggle_muscle_filter("corrective")
        self.app.processEvents()
        filter_ms = (time.perf_counter() - tf) * 1000.0
        self.assertGreater(rail.visible_exercise_count(), 100)
        self.assertTrue(all(e["is_corrective"] for e in rail.get_visible_exercises()))
        rail.toggle_muscle_filter("corrective")
        self.app.processEvents()

        if to_add >= 995:
            search_query = "Benchmark Exercise 995"
        else:
            search_query = next(
                (e.get("name_en") or e.get("name_fa"))
                for e in vis
                if (e.get("name_en") or e.get("name_fa"))
                and sum(
                    1
                    for x in vis
                    if (e.get("name_en") or e.get("name_fa")).lower()
                    in f"{x.get('name_fa', '')} {x.get('name_en', '')}".lower()
                )
                == 1
            )

        ts = time.perf_counter()
        rail.txt_search.setText(search_query)
        self.app.processEvents()
        search_ms = (time.perf_counter() - ts) * 1000.0
        self.assertEqual(rail.visible_exercise_count(), 1)
        rail.txt_search.setText("")
        self.app.processEvents()

        print(
            f"[BENCH 1005] init={init_ms:.1f}ms show1={show1_ms:.1f}ms show2={show2_ms:.1f}ms "
            f"queue={[round(x, 2) for x in q_times]}ms filter={filter_ms:.1f}ms search={search_ms:.1f}ms"
        )
        self.assertLess(init_ms, 600.0, f"init too slow: {init_ms:.1f}ms")
        self.assertLess(show1_ms, 250.0, f"show1 too slow: {show1_ms:.1f}ms")
        self.assertLess(show2_ms, 150.0, f"show2 too slow: {show2_ms:.1f}ms")
        for i, qms in enumerate(q_times):
            self.assertLess(qms, 50.0, f"queue click {i + 1} too slow: {qms:.1f}ms")
        self.assertLess(filter_ms, 50.0, f"filter too slow: {filter_ms:.1f}ms")
        self.assertLess(search_ms, 50.0, f"search too slow: {search_ms:.1f}ms")

        # Real viewport QTest.mouseClick on row 0 check square & add button
        model = rail.list_view.model()
        delegate = rail.list_view.itemDelegate()
        idx0 = model.index(0, 0)
        rect0 = rail.list_view.visualRect(idx0)
        ex0_id = rail.get_visible_exercises()[0]["id"]

        QTest.mouseClick(rail.list_view.viewport(), Qt.MouseButton.LeftButton, pos=delegate.check_rect(rect0).center())
        self.app.processEvents()
        self.assertEqual(rail.get_queue_order_text(ex0_id), "۱")

        day0_before = len(we._days_data[0]["exercises"])
        QTest.mouseClick(rail.list_view.viewport(), Qt.MouseButton.LeftButton, pos=delegate.add_rect(rect0).center())
        self.app.processEvents()
        self.assertEqual(len(we._days_data[0]["exercises"]), day0_before + 1)
        self.assertEqual(we._days_data[0]["exercises"][-1]["exercise_id"], ex0_id)
        self.assertTrue(rail.is_flashing(ex0_id))

        # Empty search state shows _empty_box (page index 1)
        rail.txt_search.setText("عبارت ناموجود آزمایشی ۹۹۹۹۹۹")
        self.app.processEvents()
        self.assertEqual(rail.visible_exercise_count(), 0)
        self.assertEqual(rail.scroll_area.currentIndex(), 1)
        rail.txt_search.setText("")
        self.app.processEvents()
        self.assertEqual(rail.scroll_area.currentIndex(), 0)

        # Signature change triggers auto-reload on next showEvent
        sig_before = WorkoutService.get_exercises_cache_signature()
        WorkoutService.create_exercise({
            "name_fa": "حرکت تازه کشف‌شده",
            "name_en": "Fresh Discovery Exercise",
            "primary_muscle": "chest",
            "equipment": "دمبل",
            "is_corrective": False,
        })
        sig_after = WorkoutService.get_exercises_cache_signature()
        self.assertNotEqual(sig_before, sig_after)

        we.hide()
        self.app.processEvents()
        we.show()
        self.app.processEvents()
        self.assertEqual(rail.visible_exercise_count(), expected_total + 1)
        self.assertTrue(any(e["name_fa"] == "حرکت تازه کشف‌شده" for e in rail.get_visible_exercises()))

    def test_14_row_card_english_equipment_bidi_right_alignment(self):
        from nemov.views.components.workout_studio_widgets import WorkoutExerciseRowCard

        expected_align = (
            Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignAbsolute
            | Qt.AlignmentFlag.AlignVCenter
        )

        # Case 1: English equipment only ("bodyweight")
        c_en = WorkoutExerciseRowCard(
            day_idx=0,
            row_idx=0,
            total_rows=4,
            ex_data={
                "exercise_id": 1,
                "exercise_text": "شنا سوئدی",
                "muscle_key": "chest",
                "equipment": "bodyweight",
                "name_en": "",
                "sets": 3,
                "reps": "15",
                "rest_seconds": 60,
                "set_type": "single",
            },
            role_info={"role": "single", "kind": "single"},
        )
        self._widgets.append(c_en)
        self.assertIsNotNone(c_en._lbl_sub)
        self.assertEqual(c_en._lbl_sub.alignment(), expected_align)
        self.assertEqual(c_en._lbl_sub.full_text(), "\u2067\u2066bodyweight\u2069\u2069")
        self.assertNotIn("\u2066", c_en._lbl_sub.toolTip())
        self.assertEqual(c_en._lbl_sub.toolTip(), "bodyweight")

        # Case 2: name_en + English equipment + paired superset role
        c_paired = WorkoutExerciseRowCard(
            day_idx=0,
            row_idx=1,
            total_rows=4,
            ex_data={
                "exercise_id": 2,
                "exercise_text": "پلانک اصلاحی",
                "muscle_key": "abs",
                "equipment": "bodyweight",
                "name_en": "Push-Up",
                "sets": 3,
                "reps": "12",
                "rest_seconds": 45,
                "set_type": "single",
                "is_corrective": True,
            },
            role_info={"role": "paired", "kind": "superset"},
        )
        self._widgets.append(c_paired)
        self.assertIsNotNone(c_paired._lbl_sub)
        self.assertEqual(c_paired._lbl_sub.alignment(), expected_align)
        self.assertEqual(
            c_paired._lbl_sub.full_text(),
            "\u2067\u2066Push-Up\u2069 • \u2066bodyweight\u2069 • سوپرست با حرکت بالایی\u2069",
        )
        self.assertIn("بدون استراحت بین دو حرکت", c_paired._lbl_sub.toolTip())

        # Case 3: Persian equipment ("دمبل") stays RLI-wrapped without LRI around Persian
        c_fa = WorkoutExerciseRowCard(
            day_idx=0,
            row_idx=2,
            total_rows=4,
            ex_data={
                "exercise_id": 3,
                "exercise_text": "پرس دمبل",
                "muscle_key": "chest",
                "equipment": "دمبل",
                "name_en": "",
                "sets": 4,
                "reps": "10",
                "rest_seconds": 60,
                "set_type": "single",
            },
            role_info={"role": "single", "kind": "single"},
        )
        self._widgets.append(c_fa)
        self.assertIsNotNone(c_fa._lbl_sub)
        self.assertEqual(c_fa._lbl_sub.alignment(), expected_align)
        self.assertEqual(c_fa._lbl_sub.full_text(), "\u2067دمبل\u2069")

        # Case 4: "سایر" omitted completely
        c_other = WorkoutExerciseRowCard(
            day_idx=0,
            row_idx=3,
            total_rows=4,
            ex_data={
                "exercise_id": 4,
                "exercise_text": "کشش پویا",
                "muscle_key": "legs",
                "equipment": "سایر",
                "name_en": "",
                "sets": 2,
                "reps": "30 ثانیه",
                "rest_seconds": 30,
                "set_type": "single",
            },
            role_info={"role": "single", "kind": "single"},
        )
        self._widgets.append(c_other)
        self.assertIsNone(c_other._lbl_sub)

    def test_15_row_card_vertical_centering_and_centered_set_type_combo(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.components.workout_studio_widgets import (
            NoWheelComboBox,
            WorkoutExerciseRowCard,
        )

        expected_align = (
            Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignAbsolute
            | Qt.AlignmentFlag.AlignVCenter
        )

        for theme_key in ("crimson_fury", "olympic_white"):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            for set_type, role_info in [
                ("superset", {"role": "head", "kind": "superset"}),
                ("single", {"role": "single", "kind": "single"}),
            ]:
                card = WorkoutExerciseRowCard(
                    day_idx=0,
                    row_idx=0,
                    total_rows=2,
                    ex_data={
                        "exercise_id": 10,
                        "exercise_text": "استپ آپ تک پا با اسمیت",
                        "muscle_key": "legs",
                        "equipment": "machine",
                        "name_en": "استپ آپ تک پا با اسمیت",
                        "sets": 3,
                        "reps": "10-12",
                        "rest_seconds": 60,
                        "set_type": set_type,
                    },
                    role_info=role_info,
                )
                self._widgets.append(card)
                nl = card.lbl_name.parentWidget().layout()
                self.assertIsNotNone(nl)
                self.assertTrue(bool(nl.alignment() & Qt.AlignmentFlag.AlignVCenter))
                self.assertEqual(nl.spacing(), 1)
                self.assertEqual(card.lbl_name.alignment(), expected_align)

                cmb = card.combo_set_type
                self.assertIsNotNone(cmb)
                self.assertIsInstance(cmb, NoWheelComboBox)
                self.assertEqual(type(cmb).__name__, "_CenteredSetTypeCombo")
                self.assertGreater(cmb.count(), 0)
                for i in range(cmb.count()):
                    self.assertEqual(
                        cmb.itemData(i, Qt.ItemDataRole.TextAlignmentRole),
                        Qt.AlignmentFlag.AlignCenter,
                    )

                card.resize(940, 68)
                card.show()
                self.app.processEvents()
                pm = card.grab()
                self.assertFalse(pm.isNull())
                card.close()

    def test_16_icon_only_rail_toggle_and_7_day_tabs_no_clipping(self):
        from PyQt6.QtCore import QSize
        from nemov.views.workout_editor_view import WorkoutEditorView

        we = WorkoutEditorView()
        self._widgets.append(we)
        we.resize(1280, 740)
        we.show()
        self.app.processEvents()

        # Record pill widths at 5 days, then grow to 6 and 7 days and assert ZERO size drop
        while len(we._days_data) < 5:
            we.add_day()
        self.app.processEvents()
        widths_5 = [p.sizeHint().width() for p in we.day_tabs_bar._pills]

        we.add_day()
        self.app.processEvents()
        widths_6 = [p.sizeHint().width() for p in we.day_tabs_bar._pills[:5]]
        self.assertEqual(widths_5, widths_6, "Day 1-5 tab widths must not shrink when adding Day 6")

        we.add_day()
        self.app.processEvents()
        widths_7 = [p.sizeHint().width() for p in we.day_tabs_bar._pills[:5]]
        self.assertEqual(widths_5, widths_7, "Day 1-5 tab widths must not shrink when adding Day 7")

        self.assertEqual(we.btn_toggle_rail.text(), "پنل کناری")
        self.assertEqual(we.btn_toggle_rail.height(), 32)
        self.assertEqual(we.btn_toggle_rail.iconSize(), QSize(13, 13))
        self.assertGreater(
            we.btn_toggle_rail.geometry().x(),
            we._tabs_scroll.geometry().x(),
            "Rail toggle button must sit to the right of Day 1 tabs in RTL layout",
        )
        self.assertEqual(we.day_tabs_bar.count(), 7)
        self.assertTrue(all(not p._compact for p in we.day_tabs_bar._pills))
        self.assertTrue(all(not hasattr(p, "lbl_count") for p in we.day_tabs_bar._pills))

        for w_size in ((1280, 740), (1366, 768)):
            we.resize(*w_size)
            self.app.processEvents()
            tabs_w = we.day_tabs_bar.sizeHint().width()
            vp_w = we._tabs_scroll.viewport().width()
            print(f"[7DAY FIT {w_size[0]}x{w_size[1]}] tabs_hint={tabs_w}px viewport={vp_w}px")
            self.assertLessEqual(
                tabs_w,
                vp_w,
                f"7 day tabs overflow at {w_size}: tabs_hint={tabs_w} > viewport={vp_w}",
            )

        # Animated toggle starts both panel slide & chevron 180° rotation
        self.assertTrue(we.library_rail.isVisible())
        self.assertAlmostEqual(we.btn_toggle_rail.current_angle(), 0.0, places=1)
        we.toggle_side_rail(animate=True)
        from PyQt6.QtCore import QVariantAnimation
        self.assertEqual(we._rail_anim.state(), QVariantAnimation.State.Running)
        self.assertEqual(we.btn_toggle_rail._chevron_anim.state(), QVariantAnimation.State.Running)

        # Instant state switches cleanly hide/show rail, rotate chevron 0° <-> 180°, and adjust workspace spacing
        we.set_side_rail_visible(False, animate=False)
        self.app.processEvents()
        self.assertFalse(we.library_rail.isVisible())
        self.assertEqual(we._workspace_lay.spacing(), 0)
        self.assertAlmostEqual(we.btn_toggle_rail.current_angle(), 180.0, places=1)

        we.set_side_rail_visible(True, animate=False)
        self.app.processEvents()
        self.assertTrue(we.library_rail.isVisible())
        self.assertEqual(we._rail_host.width(), 296)
        self.assertEqual(we._workspace_lay.spacing(), 10)
        self.assertAlmostEqual(we.btn_toggle_rail.current_angle(), 0.0, places=1)
        we.close()

    def test_17_seamless_table_background_and_stretched_empty_day_card(self):
        from PyQt6.QtWidgets import QFrame, QSizePolicy
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.workout_editor_view import WorkoutEditorView

        for theme_key in ("crimson_fury", "olympic_white"):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            we = WorkoutEditorView()
            self._widgets.append(we)
            we.resize(1280, 740)
            we.show()
            self.app.processEvents()

            self.assertEqual(we.content_stack.objectName(), "studio_content_stack")
            day_page = we.content_stack.widget(0)
            self.assertEqual(day_page.objectName(), "studio_day_page")
            self.assertEqual(we.rows_scroll.viewport().objectName(), "workout_rows_viewport")

            qss = we.main_card.styleSheet()
            self.assertIn("QStackedWidget#studio_content_stack", qss)
            self.assertIn("QWidget#studio_day_page", qss)
            self.assertIn("QWidget#workout_rows_viewport", qss)
            self.assertIn("QLineEdit#studio_day_title_input", qss)

            empty = we._rows_host.findChild(QFrame, "empty_day_card")
            self.assertIsNotNone(empty)
            self.assertEqual(empty.sizePolicy().verticalPolicy(), QSizePolicy.Policy.Expanding)
            self.assertEqual(empty.layout().alignment(), Qt.AlignmentFlag.AlignCenter)
            self.assertGreaterEqual(empty.height(), we.rows_scroll.viewport().height() - 12)
            we.close()

    def test_18_row_card_smooth_rounded_corners_no_asymmetric_qss_border(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.components.workout_studio_widgets import WorkoutExerciseRowCard

        cases = [
            ("single", {"role": "single", "kind": "single"}, "single", False),
            ("superset", {"role": "leader", "kind": "superset"}, "start", True),
            ("single", {"role": "paired", "kind": "superset"}, "end", True),
            ("triset", {"role": "leader", "kind": "triset"}, "start", True),
            ("single", {"role": "paired", "kind": "triset"}, "mid", True),
        ]
        for theme_key in ("crimson_fury", "olympic_white"):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            for idx, (st, r_info, g_pos, expect_stripe) in enumerate(cases):
                card = WorkoutExerciseRowCard(
                    day_idx=0,
                    row_idx=idx,
                    total_rows=len(cases),
                    ex_data={
                        "exercise_id": idx + 1,
                        "exercise_text": "استپ",
                        "muscle_key": "legs",
                        "equipment": "bodyweight",
                        "sets": 3,
                        "reps": "12",
                        "rest_seconds": 60,
                        "set_type": st,
                    },
                    role_info=r_info,
                    group_pos=g_pos,
                )
                self._widgets.append(card)
                qss = card.styleSheet()
                self.assertNotIn("border-right:", qss)
                self.assertNotIn("border-top:", qss)
                self.assertIn("QWidget#ex_row_transparent_wrap", qss)
                if expect_stripe:
                    self.assertIsNotNone(card._accent_stripe_color)
                else:
                    self.assertIsNone(card._accent_stripe_color)
                card.resize(920, 66)
                card.show()
                self.app.processEvents()
                pm = card.grab()
                self.assertFalse(pm.isNull())
                card.close()


if __name__ == "__main__":
    unittest.main()
