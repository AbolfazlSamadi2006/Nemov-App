import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from PyQt6.QtCore import QEvent, QPoint, QPointF, QSize, Qt
from PyQt6.QtGui import QEnterEvent, QFont, QFontDatabase, QImage, QWheelEvent
from PyQt6.QtWidgets import QApplication, QMessageBox

import nemov.database.connection as db_conn
from nemov.models.database_models import Base, HealthRecord, Member, PhysicalAssessment
from nemov.services.assessment_service import AssessmentService
from nemov.utils.bmr_calculator import calculate_us_navy_body_fat
from nemov.utils.theme_manager import ThemeManager
from nemov.views.assessment_view import (
    AssessmentView,
    EditAssessmentDialog,
    _compute_symmetry_status,
)
from nemov.views.components.body_anatomy_widget import (
    ANATOMY_REGIONS,
    BodyAnatomyWidget,
    _load_anatomy_pixmap,
)
from nemov.views.health_record_view import HealthRecordView

ARTIFACT_DIR = Path(
    "C:/Users/user/.gemini/antigravity/brain/38286b00-c4a5-4e2e-b521-f8e3e469d089"
)

BILATERAL_COLS = (
    "right_shoulder_circ",
    "left_shoulder_circ",
    "right_arm_circ",
    "left_arm_circ",
    "right_forearm_circ",
    "left_forearm_circ",
    "right_thigh_circ",
    "left_thigh_circ",
    "right_calf_circ",
    "left_calf_circ",
)

EXPECTED_ASSETS = (
    "front_grey_body.webp",
    "back_grey_body.webp",
    "front_neck.webp",
    "front_deltoid_anterior.webp",
    "front_deltoid_lateral.webp",
    "front_chest.webp",
    "front_biceps.webp",
    "front_brachioradialis.webp",
    "front_rectus_abdominis.webp",
    "front_oliques.webp",
    "front_quadriceps.webp",
    "back_gluteus_maximus.webp",
    "back_gastrocnemius.webp",
    "back_soleus.webp",
    "back_hamstrings.webp",
    "back_erector_spinae.webp",
    "back_deltoids.webp",
    "back_triceps.webp",
    "bHip-and-Knee.png",
    "bLumbar-Thoracic.png",
    "bShoulder.png",
    "bElbow-and-Hand.png",
)


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    repo_root = Path(__file__).resolve().parents[1]
    fonts_dir = repo_root / "resources" / "fonts"
    if fonts_dir.exists():
        for font_file in sorted(fonts_dir.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(font_file))
    if "Vazirmatn" in QFontDatabase.families():
        app.setFont(QFont("Vazirmatn", 10))
    return app


def _make_temp_db():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    engine = create_engine(f"sqlite:///{tmp.name}", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    return tmp.name, engine, Session


class TestAssessmentHealthUnitAndStatic(unittest.TestCase):
    def test_01_us_navy_body_fat_male_female_and_boundaries(self):
        bf_m, cat_m = calculate_us_navy_body_fat(180, 39, 86, gender="male")
        self.assertIsNotNone(bf_m)
        self.assertTrue(14.0 <= bf_m < 20.0, f"Unexpected male BF%: {bf_m}")
        self.assertIn(cat_m, ("ورزشکاری", "تناسب اندام", "نرمال", "اضافه‌وزن"))

        bf_f, cat_f = calculate_us_navy_body_fat(165, 32, 74, gender="female", hip_cm=96)
        self.assertIsNotNone(bf_f)
        self.assertTrue(20.0 <= bf_f < 32.0, f"Unexpected female BF%: {bf_f}")
        self.assertIn(cat_f, ("ورزشکاری", "تناسب اندام", "نرمال", "اضافه‌وزن"))

        # Persian gender labels supported
        bf_f_fa, _ = calculate_us_navy_body_fat(165, 32, 74, gender="زن", hip_cm=96)
        self.assertEqual(bf_f, bf_f_fa)

        # Invalid / zero / negative / impossible inputs
        self.assertEqual(calculate_us_navy_body_fat(0, 38, 85, "male"), (None, ""))
        self.assertEqual(calculate_us_navy_body_fat(180, 0, 85, "male"), (None, ""))
        self.assertEqual(calculate_us_navy_body_fat(180, 38, 0, "male"), (None, ""))
        self.assertEqual(calculate_us_navy_body_fat(180, 40, 40, "male"), (None, ""))
        self.assertEqual(calculate_us_navy_body_fat(180, 42, 40, "male"), (None, ""))
        self.assertEqual(calculate_us_navy_body_fat(165, 32, 74, "female", hip_cm=None), (None, ""))
        self.assertEqual(calculate_us_navy_body_fat(165, 32, 74, "female", hip_cm=0), (None, ""))
        self.assertEqual(calculate_us_navy_body_fat("bad", 38, 85, "male"), (None, ""))
        # Out-of-range (>60% or <3%) rejected
        self.assertEqual(calculate_us_navy_body_fat(160, 20, 150, "male"), (None, ""))
        self.assertEqual(calculate_us_navy_body_fat(200, 45, 46, "male"), (None, ""))

    def test_02_symmetry_status_logic(self):
        txt_empty, tone_empty = _compute_symmetry_status(0, 0)
        self.assertEqual(tone_empty, "neutral")
        self.assertTrue(isinstance(txt_empty, str))

        txt_eq, tone_eq = _compute_symmetry_status(38.5, 38.5)
        self.assertIn("متقارن", txt_eq)
        self.assertEqual(tone_eq, "emerald")

        txt_small, tone_small = _compute_symmetry_status(38.5, 38.2)
        self.assertIn("متقارن", txt_small)
        self.assertEqual(tone_small, "emerald")

        txt_diff, tone_diff = _compute_symmetry_status(39.0, 37.5)
        self.assertIn("اختلاف", txt_diff)
        self.assertEqual(tone_diff, "amber")

        txt_big, tone_big = _compute_symmetry_status(40.0, 37.0)
        self.assertIn("اختلاف", txt_big)
        self.assertEqual(tone_big, "amber")

        # Single side filled -> neutral/incomplete
        _, tone_single = _compute_symmetry_status(38.0, 0.0)
        self.assertEqual(tone_single, "neutral")

    def test_03_static_ci_safety_and_assets_present(self):
        repo_root = Path(__file__).resolve().parents[1]
        targets = (
            repo_root / "nemov" / "views" / "components" / "body_anatomy_widget.py",
            repo_root / "nemov" / "views" / "assessment_view.py",
            repo_root / "nemov" / "views" / "health_record_view.py",
        )
        hex8_re = re.compile(r"#[0-9A-Fa-f]{8}\b")
        lambda_theme_re = re.compile(r"theme_changed\.connect\(\s*lambda\b")

        for path in targets:
            content = path.read_text(encoding="utf-8")
            self.assertEqual(
                hex8_re.findall(content),
                [],
                f"Found 8-digit hex in {path.name}",
            )
            self.assertIsNone(
                lambda_theme_re.search(content),
                f"Found lambda on theme_changed in {path.name}",
            )
            self.assertNotIn(
                "(جدید)",
                content,
                f"Found leftover preview label '(جدید)' in {path.name}",
            )
            self.assertNotIn(
                "دور سرشانه اضافه شد",
                content,
                f"Found leftover preview text in {path.name}",
            )

        anatomy_dir = repo_root / "resources" / "images" / "anatomy"
        for filename in EXPECTED_ASSETS:
            self.assertTrue(
                (anatomy_dir / filename).is_file(),
                f"Missing anatomy asset: {filename}",
            )

    def test_04_rule10_no_dashed_buttons_and_clean_rtl_placeholders(self):
        repo_root = Path(__file__).resolve().parents[1]
        dashed_re = re.compile(r"border[^;\n]*dashed", re.IGNORECASE)
        for rel in (
            "nemov/views/assessment_view.py",
            "nemov/views/health_record_view.py",
        ):
            src = (repo_root / rel).read_text(encoding="utf-8")
            self.assertEqual(
                dashed_re.findall(src),
                [],
                f"Rule-10 violation: found dashed border in {rel}",
            )

        hr_src = (repo_root / "nemov/views/health_record_view.py").read_text(encoding="utf-8")
        self.assertNotIn("L4-L5", hr_src, "Found mixed Latin token 'L4-L5' in health_record_view.py")
        placeholders = re.findall(r"setPlaceholderText\(\s*['\"]([^'\"]*)['\"]\s*\)", hr_src)
        self.assertGreaterEqual(len(placeholders), 5)
        for ph in placeholders:
            self.assertFalse(ph.endswith("..."), f"Trailing '...' in placeholder: {ph}")
            self.assertFalse(ph.startswith("..."), f"Leading '...' in placeholder: {ph}")


class TestAssessmentMigrationAndServiceIntegration(unittest.TestCase):
    def test_01_idempotent_migration_adds_all_10_columns(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        engine = None
        try:
            con = sqlite3.connect(tmp.name)
            con.execute(
                """
                CREATE TABLE physical_assessments (
                    id INTEGER PRIMARY KEY,
                    member_id INTEGER,
                    assessment_date_shamsi TEXT,
                    weight_kg REAL,
                    body_fat_percentage REAL,
                    neck_circ REAL,
                    chest_circ REAL,
                    arm_circ REAL,
                    abdomen_circ REAL,
                    waist_circ REAL,
                    hip_circ REAL,
                    thigh_circ REAL
                )
                """
            )
            con.commit()
            con.close()

            engine = create_engine(f"sqlite:///{tmp.name}", future=True)
            with patch.object(db_conn, "engine", engine):
                db_conn.check_and_migrate_db()
                # Run a second time to verify idempotency
                db_conn.check_and_migrate_db()

            cols = {c["name"] for c in inspect(engine).get_columns("physical_assessments")}
            for col in BILATERAL_COLS:
                self.assertIn(col, cols, f"Migration missing column {col}")
        finally:
            if engine is not None:
                engine.dispose()
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)

    def test_02_service_bilateral_sync_legacy_fallback_autofat_and_compare(self):
        db_path, engine, Session = _make_temp_db()
        try:
            def _get_session():
                return Session()

            with patch.object(
                __import__("nemov.services.assessment_service", fromlist=["get_session"]),
                "get_session",
                side_effect=_get_session,
            ), patch(
                "nemov.services.assessment_service.mark_data_changed",
                lambda: None,
            ):
                s = Session()
                member = Member(
                    first_name="آرش",
                    last_name="راد",
                    phone="09120001122",
                    gender="male",
                    height_cm=180.0,
                    initial_weight_kg=82.0,
                    birth_date_shamsi="1374/02/15",
                    membership_start_shamsi="1405/08/01",
                    membership_expire_shamsi="1405/12/01",
                )
                s.add(member)
                s.commit()
                mid = member.id
                s.close()

                # 1) New bilateral assessment with omitted legacy arm_circ/thigh_circ & body_fat_percentage
                a1 = AssessmentService.add_assessment(
                    mid,
                    {
                        "assessment_date_shamsi": "1405/09/01",
                        "height_cm": 180.0,
                        "weight_kg": 82.0,
                        "neck_circ": 39.0,
                        "chest_circ": 102.0,
                        "abdomen_circ": 88.0,
                        "waist_circ": 86.0,
                        "hip_circ": 98.0,
                        "right_shoulder_circ": 118.0,
                        "left_shoulder_circ": 117.5,
                        "right_arm_circ": 38.0,
                        "left_arm_circ": 37.0,
                        "right_forearm_circ": 30.0,
                        "left_forearm_circ": 29.5,
                        "right_thigh_circ": 60.0,
                        "left_thigh_circ": 59.0,
                        "right_calf_circ": 39.0,
                        "left_calf_circ": 38.5,
                    },
                )
                self.assertEqual(a1.right_shoulder_circ, 118.0)
                self.assertEqual(a1.left_calf_circ, 38.5)
                self.assertEqual(a1.arm_circ, 37.5)
                self.assertEqual(a1.thigh_circ, 59.5)
                expected_bf, _ = calculate_us_navy_body_fat(180.0, 39.0, 86.0, "male")
                self.assertEqual(a1.body_fat_percentage, expected_bf)

                # 2) Legacy-only record preserves arm_circ/thigh_circ untouched
                a_legacy = AssessmentService.add_assessment(
                    mid,
                    {
                        "assessment_date_shamsi": "1405/09/10",
                        "height_cm": 180.0,
                        "weight_kg": 80.5,
                        "body_fat_percentage": 15.2,
                        "arm_circ": 36.4,
                        "thigh_circ": 57.2,
                    },
                )
                self.assertEqual(a_legacy.arm_circ, 36.4)
                self.assertEqual(a_legacy.thigh_circ, 57.2)
                self.assertEqual(a_legacy.body_fat_percentage, 15.2)

                # 3) Update bilateral fields
                updated = AssessmentService.update_assessment(
                    a1.id,
                    {
                        "weight_kg": 82.0,
                        "right_arm_circ": 39.0,
                        "left_arm_circ": 38.0,
                        "right_calf_circ": 40.0,
                        "left_calf_circ": 39.5,
                    },
                )
                self.assertTrue(updated)

                # 4) Compare includes all 10 bilateral *_diff keys
                cmp_res = AssessmentService.compare_assessments(a_legacy.id, a1.id)
                self.assertIsNotNone(cmp_res)
                diffs = cmp_res["diff"]
                for col in BILATERAL_COLS:
                    diff_key = col.replace("_circ", "_diff")
                    self.assertIn(diff_key, diffs, f"Missing {diff_key} in compare_assessments")
                self.assertAlmostEqual(diffs["right_arm_diff"], 39.0, places=1)
                self.assertAlmostEqual(diffs["left_calf_diff"], 39.5, places=1)
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)


class TestAssessmentHealthFlowAndVisualQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _get_qapp()
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

    def _setup_member_db(self):
        db_path, engine, Session = _make_temp_db()
        s = Session()
        member = Member(
            first_name="آرش",
            last_name="راد",
            phone="09123334455",
            gender="male",
            height_cm=180.0,
            initial_weight_kg=82.0,
            birth_date_shamsi="1374/02/15",
            membership_start_shamsi="1405/08/01",
            membership_expire_shamsi="1405/12/01",
        )
        s.add(member)
        s.commit()
        mid = member.id
        # Seed a previous assessment for delta KPI display
        prev = PhysicalAssessment(
            member_id=mid,
            assessment_date_shamsi="1405/08/15",
            height_cm=180.0,
            weight_kg=83.4,
            body_fat_percentage=18.2,
            neck_circ=39.0,
            chest_circ=101.0,
            abdomen_circ=89.0,
            waist_circ=87.5,
            hip_circ=99.0,
            arm_circ=37.5,
            thigh_circ=59.0,
            right_shoulder_circ=117.0,
            left_shoulder_circ=116.5,
            right_arm_circ=37.8,
            left_arm_circ=37.2,
            right_forearm_circ=29.5,
            left_forearm_circ=29.0,
            right_thigh_circ=59.5,
            left_thigh_circ=58.5,
            right_calf_circ=38.8,
            left_calf_circ=38.2,
        )
        s.add(prev)
        hr = HealthRecord(
            member_id=mid,
            has_hypertension=True,
            has_diabetes=False,
            has_heart_issue=False,
            has_allergy=True,
            allergy_details="حساسیت به بادام‌زمینی",
            knee_injury="درد خفیف زانوی راست در اسکات عمیق",
            back_injury="",
            shoulder_injury="کشیدگی قبلی کتف چپ",
            wrist_injury="",
            exercise_limitations="پرهیز از اسکات سنگین بدون زانوبند",
            trainer_notes="پایش فشار خون پیش از تمرینات پرفشار",
        )
        s.add(hr)
        s.commit()
        prev_id = prev.id
        s.close()
        return db_path, engine, Session, mid, prev_id

    def test_01_body_anatomy_widget_flip_unilateral_and_pixels(self):
        w = BodyAnatomyWidget()
        w.resize(300, 480)
        w.show()
        self.app.processEvents()

        # Verify all base + region pixmaps load cleanly
        self.assertFalse(_load_anatomy_pixmap("front_grey_body.webp", "both").isNull())
        self.assertFalse(_load_anatomy_pixmap("back_grey_body.webp", "both").isNull())
        self.assertEqual(len(ANATOMY_REGIONS), 15)
        for key, cfg in ANATOMY_REGIONS.items():
            for layer in cfg["layers"]:
                pm = _load_anatomy_pixmap(layer, cfg["clip"])
                self.assertFalse(pm.isNull(), f"Null pixmap for {key}:{layer}")

        # Verify anatomical L/R convention (front right -> left_half, back right -> right_half)
        self.assertEqual(ANATOMY_REGIONS["right_arm"]["clip"], "left_half")
        self.assertEqual(ANATOMY_REGIONS["left_arm"]["clip"], "right_half")
        self.assertEqual(ANATOMY_REGIONS["right_calf"]["clip"], "right_half")
        self.assertEqual(ANATOMY_REGIONS["left_calf"]["clip"], "left_half")

        # Animated 180° flip front -> back
        w.set_active_region("right_arm", 38.5, animate=False)
        self.assertEqual(w.current_view, "front")
        img_ra = w.grab().toImage()

        w.set_active_region("left_arm", 37.8, animate=False)
        self.assertEqual(w.current_view, "front")
        img_la = w.grab().toImage()
        self.assertNotEqual(img_ra.bits().asstring(img_ra.sizeInBytes()), img_la.bits().asstring(img_la.sizeInBytes()))

        w.set_active_region("left_calf", 38.6, animate=True)
        self.assertEqual(w.current_view, "back")
        self.assertEqual(w.active_region, "left_calf")
        # Snap to finish check
        w.set_active_region("left_calf", 38.6, animate=False)
        self.assertEqual(w.flip_progress, 1.0)
        img_lc = w.grab().toImage()

        w.set_active_region("right_calf", 39.2, animate=False)
        img_rc = w.grab().toImage()
        self.assertNotEqual(img_lc.bits().asstring(img_lc.sizeInBytes()), img_rc.bits().asstring(img_rc.sizeInBytes()))

        w.close()
        w.deleteLater()
        self.app.processEvents()

    def test_02_assessment_view_flow_autonavy_override_edit_and_renders(self):
        db_path, engine, Session, mid, prev_id = self._setup_member_db()
        try:
            def _get_session():
                return Session()

            with patch("nemov.database.connection.get_session", side_effect=_get_session), \
                 patch("nemov.services.assessment_service.get_session", side_effect=_get_session), \
                 patch("nemov.services.member_service.get_session", side_effect=_get_session), \
                 patch("nemov.services.assessment_service.mark_data_changed", lambda: None), \
                 patch("nemov.services.member_service.mark_data_changed", lambda: None), \
                 patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "critical", return_value=QMessageBox.StandardButton.Ok):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                view = AssessmentView(mid)
                view.resize(1280, 900)
                view.show()
                self.app.processEvents()

                # Legacy compatibility attributes present
                for attr in (
                    "table", "records_list", "spin_height", "spin_weight", "spin_fat",
                    "spin_neck", "spin_chest", "spin_abdomen", "spin_waist", "spin_hip",
                    "spin_arm", "spin_thigh", "lbl_live_bmr", "undo_banner", "draft_banner",
                ):
                    self.assertTrue(hasattr(view, attr), f"Missing attribute: {attr}")

                # Fill realistic values & verify US Navy auto-calc
                view.spin_height.setValue(180.0)
                view.spin_weight.setValue(82.0)
                view.spin_neck.setValue(39.0)
                view.spin_chest.setValue(103.0)
                view.spin_abdomen.setValue(87.0)
                view.spin_waist.setValue(85.5)
                view.spin_hip.setValue(98.0)
                view.spin_right_shoulder.setValue(119.0)
                view.spin_left_shoulder.setValue(118.5)
                view.spin_right_arm.setValue(38.5)
                view.spin_left_arm.setValue(37.2)
                view.spin_right_forearm.setValue(30.2)
                view.spin_left_forearm.setValue(29.8)
                view.spin_right_thigh.setValue(60.5)
                view.spin_left_thigh.setValue(59.8)
                view.spin_right_calf.setValue(39.2)
                view.spin_left_calf.setValue(38.4)
                view.update_live_bmr()
                self.app.processEvents()

                expected_bf, _ = calculate_us_navy_body_fat(180.0, 39.0, 85.5, "male")
                self.assertAlmostEqual(view.spin_fat.value(), expected_bf, places=1)
                self.assertFalse(view._fat_manual_override)

                # Manual override -> auto reset
                view.spin_fat.setValue(14.5)
                self.app.processEvents()
                self.assertTrue(view._fat_manual_override)
                view._reset_fat_auto_mode()
                self.app.processEvents()
                self.assertFalse(view._fat_manual_override)
                self.assertAlmostEqual(view.spin_fat.value(), expected_bf, places=1)

                # Render 1: Dark Front Right Arm (sync toggle via view helper + snap animation)
                view._on_view_toggle("front")
                view.anatomy_widget.set_active_region("right_arm", 38.5, animate=False)
                view._update_view_toggle_styles()
                self.app.processEvents()
                p1 = ARTIFACT_DIR / "qa_assessment_dark_front_right_arm.png"
                img_p1 = view.grab().toImage()
                img_p1.save(str(p1))
                self.assertTrue(p1.exists() and p1.stat().st_size > 10000)

                # Render 2: Dark Back Left Calf
                view._on_view_toggle("back")
                view.anatomy_widget.set_active_region("left_calf", 38.4, animate=False)
                view._update_view_toggle_styles()
                self.app.processEvents()
                p2 = ARTIFACT_DIR / "qa_assessment_dark_back_left_calf.png"
                img_p2 = view.grab().toImage()
                img_p2.save(str(p2))
                self.assertTrue(p2.exists() and p2.stat().st_size > 10000)

                # Render 3: Light Front Right Shoulder (animate=False avoids 180ms cross-fade overlay)
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                view._on_view_toggle("front")
                view.anatomy_widget.set_active_region("right_shoulder", 119.0, animate=False)
                view._update_view_toggle_styles()
                self.app.processEvents()
                p3 = ARTIFACT_DIR / "qa_assessment_light_front_right_shoulder.png"
                img_p3 = view.grab().toImage()
                img_p3.save(str(p3))
                self.assertTrue(p3.exists() and p3.stat().st_size > 10000)
                self.assertNotEqual(
                    img_p2.bits().asstring(img_p2.sizeInBytes()),
                    img_p3.bits().asstring(img_p3.sizeInBytes()),
                    "Light theme render matched Dark theme render!",
                )

                # Save assessment and verify persisted row + EditAssessmentDialog
                view.save_assessment()
                self.app.processEvents()
                self.assertGreaterEqual(len(view.records_list), 2)

                latest = view.records_list[0]
                dlg = EditAssessmentDialog(latest, view)
                self.assertEqual(dlg.spin_right_arm.value(), 38.5)
                self.assertEqual(dlg.spin_left_calf.value(), 38.4)
                dlg.close()
                dlg.deleteLater()

                # Switch back to dark & teardown cleanly
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                self.app.processEvents()
                view.close()
                view.deleteLater()
                self.app.processEvents()
                # Ensure no dangling signal crash when theme changes post-close
                ThemeManager.apply_theme("olympic_white", self.app)
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_03_health_record_view_chips_risk_bar_roundtrip_and_renders(self):
        db_path, engine, Session, mid, _ = self._setup_member_db()
        try:
            def _get_session():
                return Session()

            with patch("nemov.database.connection.get_session", side_effect=_get_session), \
                 patch("nemov.services.member_service.get_session", side_effect=_get_session), \
                 patch("nemov.services.member_service.mark_data_changed", lambda: None), \
                 patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "critical", return_value=QMessageBox.StandardButton.Ok):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                view = HealthRecordView(mid)
                view.resize(1240, 860)
                view.show()
                self.app.processEvents()

                # Initial loaded state: hypertension + allergy text (2 med alerts), knee + shoulder (2 joints)
                self.assertTrue(view.chk_hypertension.isChecked())
                self.assertTrue(view.chk_allergy.isChecked())
                self.assertEqual(view._count_active_medical_alerts(), 2)
                self.assertEqual(view._count_active_joint_injuries(), 2)

                # Toggle diabetes chip live
                view.chk_diabetes.setChecked(True)
                self.app.processEvents()
                self.assertEqual(view._count_active_medical_alerts(), 3)

                # Render 4: Dark
                p4 = ARTIFACT_DIR / "qa_health_record_dark.png"
                img_p4 = view.grab().toImage()
                img_p4.save(str(p4))
                self.assertTrue(p4.exists() and p4.stat().st_size > 10000)

                # Render 5: Light (animate=False avoids 180ms cross-fade overlay)
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self.app.processEvents()
                p5 = ARTIFACT_DIR / "qa_health_record_light.png"
                img_p5 = view.grab().toImage()
                img_p5.save(str(p5))
                self.assertTrue(p5.exists() and p5.stat().st_size > 10000)
                self.assertNotEqual(
                    img_p4.bits().asstring(img_p4.sizeInBytes()),
                    img_p5.bits().asstring(img_p5.sizeInBytes()),
                    "HealthRecordView Light render matched Dark render!",
                )

                # Save & reload roundtrip
                view.txt_wrist.setPlainText("پیچ‌خوردگی خفیف مچ دست چپ")
                self.app.processEvents()
                self.assertEqual(view._count_active_joint_injuries(), 3)
                view.save_data()
                view.load_data()
                self.app.processEvents()
                self.assertTrue(view.chk_diabetes.isChecked())
                self.assertIn("پیچ‌خوردگی", view.txt_wrist.toPlainText())

                # Clean teardown + post-close theme switch safety
                view.close()
                view.deleteLater()
                self.app.processEvents()
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_04_compact_assessment_wheel_lock_kpi_inline_and_full_renders(self):
        db_path, engine, Session, mid, _ = self._setup_member_db()
        try:
            def _get_session():
                return Session()

            with patch("nemov.database.connection.get_session", side_effect=_get_session), \
                 patch("nemov.services.assessment_service.get_session", side_effect=_get_session), \
                 patch("nemov.services.member_service.get_session", side_effect=_get_session), \
                 patch("nemov.services.assessment_service.mark_data_changed", lambda: None), \
                 patch("nemov.services.member_service.mark_data_changed", lambda: None), \
                 patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "critical", return_value=QMessageBox.StandardButton.Ok):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                view = AssessmentView(mid)
                view.resize(1280, 760)
                view.show()
                self.app.processEvents()

                view.spin_height.setValue(180.0)
                view.spin_weight.setValue(82.0)
                view.spin_neck.setValue(39.0)
                view.spin_chest.setValue(103.0)
                view.spin_abdomen.setValue(87.0)
                view.spin_waist.setValue(85.5)
                view.spin_hip.setValue(98.0)
                view.spin_right_shoulder.setValue(119.0)
                view.spin_left_shoulder.setValue(118.5)
                view.spin_right_arm.setValue(38.5)
                view.spin_left_arm.setValue(37.2)
                view.spin_right_forearm.setValue(30.2)
                view.spin_left_forearm.setValue(29.8)
                view.spin_right_thigh.setValue(60.5)
                view.spin_left_thigh.setValue(59.8)
                view.spin_right_calf.setValue(39.2)
                view.spin_left_calf.setValue(38.4)
                view.update_live_bmr()
                view._on_view_toggle("front")
                view.anatomy_widget.set_active_region("right_arm", 38.5, animate=False)
                view._update_view_toggle_styles()
                self.app.processEvents()

                # 1) Wheel-lock check on spin_right_arm and spin_weight (and redundant hint label removed)
                from PyQt6.QtWidgets import QLabel
                all_assess_labels = [lbl.text() for lbl in view.findChildren(QLabel)]
                self.assertFalse(any("با چرخ موس فقط صفحه اسکرول" in t for t in all_assess_labels))
                self.assertFalse(hasattr(view, "lbl_limbs_hint"))
                for spin, expected in ((view.spin_right_arm, 38.5), (view.spin_weight, 82.0)):
                    ev = QWheelEvent(
                        QPointF(10, 10),
                        QPointF(10, 10),
                        QPoint(0, 120),
                        QPoint(0, 120),
                        Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase,
                        False,
                    )
                    QApplication.sendEvent(spin, ev)
                    self.app.processEvents()
                    self.assertEqual(spin.value(), expected, f"Wheel changed spinbox value!")

                # 2) KPI inline badge check (value & badge on same horizontal row)
                kpi_pairs = (
                    (view.kpi_weight_card, view.lbl_kpi_weight_val, view.lbl_kpi_weight_badge),
                    (view.kpi_bmi_card, view.lbl_kpi_bmi_val, view.lbl_kpi_bmi_badge),
                    (view.kpi_bf_card, view.lbl_kpi_bf_val, view.lbl_kpi_bf_badge),
                    (view.kpi_bmr_card, view.lbl_kpi_bmr_val, view.lbl_kpi_bmr_badge),
                    (view.kpi_whr_card, view.lbl_kpi_whr_val, view.lbl_kpi_whr_badge),
                )
                for card, val_lbl, badge_lbl in kpi_pairs:
                    val_cy = val_lbl.mapTo(card, val_lbl.rect().center()).y()
                    badge_cy = badge_lbl.mapTo(card, badge_lbl.rect().center()).y()
                    self.assertLessEqual(
                        abs(val_cy - badge_cy),
                        10,
                        f"KPI {card} value/badge not inline: {val_cy} vs {badge_cy}",
                    )

                # 3) Bottom photo buttons fit fully inside viewport without clipping
                btn_before_bottom = view.btn_before.mapTo(view, QPoint(0, view.btn_before.height())).y()
                btn_after_bottom = view.btn_after.mapTo(view, QPoint(0, view.btn_after.height())).y()
                self.assertLessEqual(btn_before_bottom, view.height(), "btn_before clipped at bottom!")
                self.assertLessEqual(btn_after_bottom, view.height(), "btn_after clipped at bottom!")

                # Simulate hover on btn_before for Rule-10 interactive check
                enter_ev = QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10))
                QApplication.sendEvent(view.btn_before, enter_ev)
                self.app.processEvents()

                # Render Dark full content
                p_dark = ARTIFACT_DIR / "qa_compact_assessment_dark.png"
                img_dark = view.grab().toImage()
                img_dark.save(str(p_dark))
                self.assertTrue(p_dark.exists() and p_dark.stat().st_size > 10000)

                # Render Light full content
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                view._on_view_toggle("front")
                view.anatomy_widget.set_active_region("right_arm", 38.5, animate=False)
                view._update_view_toggle_styles()
                self.app.processEvents()
                p_light = ARTIFACT_DIR / "qa_compact_assessment_light.png"
                img_light = view.grab().toImage()
                img_light.save(str(p_light))
                self.assertTrue(p_light.exists() and p_light.stat().st_size > 10000)
                self.assertNotEqual(
                    img_dark.bits().asstring(img_dark.sizeInBytes()),
                    img_light.bits().asstring(img_light.sizeInBytes()),
                    "Compact AssessmentView Light render matched Dark render!",
                )

                view.close()
                view.deleteLater()
                self.app.processEvents()
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_05_compact_health_record_conditional_boxes_and_renders(self):
        # Clean member with NO health record alerts
        db_path, engine, Session = _make_temp_db()
        try:
            s = Session()
            member = Member(
                first_name="سارا",
                last_name="مرادی",
                phone="09125556677",
                gender="female",
                height_cm=166.0,
                initial_weight_kg=60.0,
                birth_date_shamsi="1376/06/20",
                membership_start_shamsi="1405/08/01",
                membership_expire_shamsi="1405/12/01",
            )
            s.add(member)
            s.commit()
            mid = member.id
            s.close()

            def _get_session():
                return Session()

            with patch("nemov.database.connection.get_session", side_effect=_get_session), \
                 patch("nemov.services.member_service.get_session", side_effect=_get_session), \
                 patch("nemov.services.member_service.mark_data_changed", lambda: None), \
                 patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "critical", return_value=QMessageBox.StandardButton.Ok):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                view = HealthRecordView(mid)
                view.resize(1240, 760)
                view.show()
                self.app.processEvents()

                # Clean state: both boxes and details_row_widget hidden
                self.assertFalse(view.chk_allergy.isChecked())
                self.assertFalse(view.chk_medication.isChecked())
                self.assertFalse(view.box_allergy.isVisible())
                self.assertFalse(view.box_medication.isVisible())
                self.assertFalse(view.details_row_widget.isVisible())

                p_clean = ARTIFACT_DIR / "qa_compact_health_clean_dark.png"
                img_clean = view.grab().toImage()
                img_clean.save(str(p_clean))
                self.assertTrue(p_clean.exists() and p_clean.stat().st_size > 10000)

                # Reveal allergy via chip click
                view.chk_allergy.click()
                self.app.processEvents()
                self.assertTrue(view.box_allergy.isVisible())
                self.assertFalse(view.box_medication.isVisible())
                self.assertTrue(view.details_row_widget.isVisible())

                # Reveal medication via direct setText
                view.txt_medication_restriction.setText("منع مصرف مکمل کافئین بالا")
                self.app.processEvents()
                self.assertTrue(view.box_medication.isVisible())
                self.assertTrue(view.chk_medication.isChecked())

                # Uncheck & clear both -> pump past 450ms collapse animation -> hidden again
                import time
                view.chk_allergy.click()
                view.txt_allergy.clear()
                view.chk_medication.click()
                view.txt_medication_restriction.clear()
                deadline = time.monotonic() + 0.65
                while time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.015)
                self.assertFalse(view.box_allergy.isVisible())
                self.assertFalse(view.box_medication.isVisible())
                self.assertFalse(view.details_row_widget.isVisible())

                # Populate active state for Dark & Light renders
                view.chk_hypertension.setChecked(True)
                view.chk_allergy.setChecked(True)
                view.txt_allergy.setText("حساسیت به بادام‌زمینی و پنی‌سیلین")
                view.txt_medication_restriction.setText("مصرف داروی کنترل فشار خون")
                view.txt_knee.setPlainText("درد خفیف زانوی راست")
                view.txt_shoulder.setPlainText("کشیدگی قبلی کتف چپ")
                view.txt_limitations.setPlainText("پرهیز از اسکات سنگین بدون زانوبند")
                view.txt_notes.setPlainText("پایش فشار خون پیش از تمرینات پرفشار")
                self.app.processEvents()

                p_active_dark = ARTIFACT_DIR / "qa_compact_health_active_dark.png"
                img_active_dark = view.grab().toImage()
                img_active_dark.save(str(p_active_dark))
                self.assertTrue(p_active_dark.exists() and p_active_dark.stat().st_size > 10000)

                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self.app.processEvents()
                p_active_light = ARTIFACT_DIR / "qa_compact_health_active_light.png"
                img_active_light = view.grab().toImage()
                img_active_light.save(str(p_active_light))
                self.assertTrue(p_active_light.exists() and p_active_light.stat().st_size > 10000)
                self.assertNotEqual(
                    img_active_dark.bits().asstring(img_active_dark.sizeInBytes()),
                    img_active_light.bits().asstring(img_active_light.sizeInBytes()),
                    "Compact HealthRecordView Light render matched Dark render!",
                )

                view.close()
                view.deleteLater()
                self.app.processEvents()
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        finally:
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_11_health_risk_bar_model2_uniform_buttons_and_inline_pills_qa(self):
        from types import SimpleNamespace
        from PyQt6.QtCore import QPoint
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.health_record_view import HealthRecordView

        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        engine = create_engine(f"sqlite:///{db_path}")
        Base.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine)
        orig_theme = ThemeManager.get_current_palette().key

        try:
            with SessionLocal() as s:
                m = Member(
                    full_name="ابوالفضل صمدی",
                    gender="male",
                    phone="09120000009",
                    birth_date_shamsi="1378/01/01",
                    membership_start_shamsi="1405/01/01",
                    membership_expire_shamsi="1405/12/29",
                    status="active",
                )
                s.add(m)
                s.commit()
                mid = m.id

            with patch("nemov.services.member_service.get_session", return_value=SessionLocal()), \
                 patch("nemov.views.health_record_view.MemberService.get_member_by_id", return_value=SimpleNamespace(id=mid, full_name="ابوالفضل صمدی")), \
                 patch("nemov.views.health_record_view.MemberService.get_health_record", return_value=None):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                view = HealthRecordView(mid)
                view.resize(1100, 560)
                view.show()
                self.app.processEvents()

                # Trigger 5 medical alerts & dirty state so Save/Reset buttons are enabled
                for chip in (view.chk_hypertension, view.chk_diabetes, view.chk_heart, view.chk_allergy, view.chk_medication):
                    chip.setChecked(True)
                self.app.processEvents()

                self.assertEqual(view.btn_reset.height(), 36)
                self.assertEqual(view.btn_save.height(), 36)
                self.assertEqual(view.lbl_med_alerts_badge.height(), 24)
                self.assertEqual(view.lbl_joint_alerts_badge.height(), 24)
                self.assertTrue(view.lbl_risk_subtitle.isVisible())
                self.assertIn("۵ هشدار پزشکی", view.lbl_med_alerts_badge.text())
                self.assertIn("۰ آسیب مفصلی", view.lbl_joint_alerts_badge.text())

                # Verify zero clipping inside risk_bar
                rb_rect = view.risk_bar.rect()
                for w in (
                    view.lbl_risk_title,
                    view.lbl_risk_subtitle,
                    view.lbl_med_alerts_badge,
                    view.lbl_joint_alerts_badge,
                    view.btn_reset,
                    view.btn_save,
                ):
                    tl = w.mapTo(view.risk_bar, QPoint(0, 0))
                    br = w.mapTo(view.risk_bar, QPoint(w.width(), w.height()))
                    self.assertTrue(
                        rb_rect.contains(tl.x(), tl.y()) and tl.x() >= 0 and br.x() <= rb_rect.width() and br.y() <= rb_rect.height(),
                        f"Widget {w} clipped inside risk_bar {rb_rect}: {tl} -> {br}",
                    )

                # Verify RTL row layout: title (right) > med badge > joint badge > reset > save (left)
                title_x = view.lbl_risk_title.mapTo(view.risk_bar, QPoint(0, 0)).x()
                med_x = view.lbl_med_alerts_badge.mapTo(view.risk_bar, QPoint(0, 0)).x()
                joint_x = view.lbl_joint_alerts_badge.mapTo(view.risk_bar, QPoint(0, 0)).x()
                reset_x = view.btn_reset.mapTo(view.risk_bar, QPoint(0, 0)).x()
                save_x = view.btn_save.mapTo(view.risk_bar, QPoint(0, 0)).x()
                self.assertGreater(title_x, med_x)
                self.assertGreater(med_x, joint_x)
                self.assertGreater(joint_x, reset_x)
                self.assertGreater(reset_x, save_x)

                # Same vertical row for title and both pills
                title_cy = view.lbl_risk_title.mapTo(view.risk_bar, view.lbl_risk_title.rect().center()).y()
                med_cy = view.lbl_med_alerts_badge.mapTo(view.risk_bar, view.lbl_med_alerts_badge.rect().center()).y()
                joint_cy = view.lbl_joint_alerts_badge.mapTo(view.risk_bar, view.lbl_joint_alerts_badge.rect().center()).y()
                self.assertLessEqual(abs(title_cy - med_cy), 4)
                self.assertLessEqual(abs(title_cy - joint_cy), 4)

                # Save Dark & Light Visual QA renders of risk_bar
                ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
                view.risk_bar.grab().save(str(ARTIFACT_DIR / "qa_health_risk_bar_model2_dark.png"))
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self.app.processEvents()
                view.risk_bar.grab().save(str(ARTIFACT_DIR / "qa_health_risk_bar_model2_light.png"))

                view.close()
                view.deleteLater()
                self.app.processEvents()
        finally:
            ThemeManager.apply_theme(orig_theme, self.app, animate=False)
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)


if __name__ == "__main__":
    unittest.main()
