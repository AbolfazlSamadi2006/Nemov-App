"""Comprehensive Unit, Integration, Animation, and Visual QA tests for Health Record Model 1 Redesign."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QMessageBox
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import config
import nemov.auth.authentication  # noqa: F401 - bind real get_session before any test patch
from nemov.models.database_models import Base, HealthRecord, Member
from nemov.utils.medical_conditions import (
    CATALOG_BY_ID,
    MEDICAL_CONDITION_CATALOG,
    deserialize_health_record_conditions,
    evaluate_medical_risk,
    format_conditions_report_lines,
    get_chip_sub_summary,
    get_condition_severity,
    merge_conditions_json,
    normalize_conditions_state,
    serialize_conditions_to_fields,
)
from nemov.utils.theme_manager import ThemeManager
from nemov.views.health_record_view import (
    HealthRecordView,
    _AnimatedMedicalDrawer,
)

QA_DIR = Path(r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089")


class TestMedicalConditionsLogic(unittest.TestCase):
    def test_01_catalog_completeness_and_rule10_persian_hygiene(self):
        self.assertEqual(len(MEDICAL_CONDITION_CATALOG), 12)
        expected_ids = (
            "bp", "diabetes", "heart", "asthma", "epilepsy", "migraine",
            "thyroid", "liver_kidney", "anemia", "digestive", "allergy", "medication",
        )
        self.assertEqual(tuple(c["id"] for c in MEDICAL_CONDITION_CATALOG), expected_ids)
        latin_re = re.compile(r"[A-Za-z]")
        for item in MEDICAL_CONDITION_CATALOG:
            for field in ("title", "short", "note_placeholder"):
                val = str(item[field])
                self.assertNotIn("...", val, f"Ellipsis found in {item['id']}.{field}")
                self.assertNotIn("…", val, f"Unicode ellipsis found in {item['id']}.{field}")
                self.assertIsNone(latin_re.search(val), f"Latin token found in {item['id']}.{field}: {val}")
            for opt in item["options"]:
                for ofield in ("label", "chip"):
                    val = str(opt[ofield])
                    self.assertNotIn("...", val)
                    self.assertIsNone(latin_re.search(val), f"Latin token found in {item['id']}.{opt['id']}.{ofield}: {val}")

    def test_02_normalization_legacy_migration_and_explicit_empty_json(self):
        # Single-select trims multiple subs to 1 in catalog order
        norm = normalize_conditions_state({
            "bp": {"subs": ["fluctuating", "high"], "note": " 14/9 "},
            "heart": {"subs": ["arrhythmia", "mi", "invalid_opt"], "note": "ok"},
            "unknown_id": {"subs": ["x"], "note": "y"},
        })
        self.assertEqual(list(norm.keys()), ["bp", "heart"])
        self.assertEqual(norm["bp"], {"subs": ["high"], "note": "14/9"})
        self.assertEqual(norm["heart"], {"subs": ["mi", "arrhythmia"], "note": "ok"})

        # Malformed JSON returns empty dict safely
        self.assertEqual(normalize_conditions_state("{bad json"), {})
        self.assertEqual(normalize_conditions_state(None), {})

        # Explicit "{}" means ZERO conditions (must NOT resurrect legacy booleans)
        rec_cleared = SimpleNamespace(
            medical_conditions_json="{}",
            has_hypertension=True,
            has_allergy=True,
            allergy_details="old",
        )
        self.assertEqual(deserialize_health_record_conditions(rec_cleared), {})

        # Legacy record (empty/None JSON) migrates seamlessly
        rec_legacy = SimpleNamespace(
            medical_conditions_json=None,
            has_hypertension=True,
            has_diabetes=True,
            has_heart_issue=False,
            has_allergy=True,
            allergy_details="بادام‌زمینی",
            has_medication_restriction=False,
            medication_restriction_details="منع کافئین",
        )
        mig = deserialize_health_record_conditions(rec_legacy)
        self.assertEqual(mig["bp"], {"subs": ["high"], "note": ""})
        self.assertEqual(mig["diabetes"], {"subs": [], "note": ""})
        self.assertEqual(mig["allergy"], {"subs": [], "note": "بادام‌زمینی"})
        self.assertEqual(mig["medication"], {"subs": [], "note": "منع کافئین"})

    def test_03_serialization_severity_risk_merge_and_report(self):
        state = {
            "bp": {"subs": ["high"], "note": "۱۴ روی ۹"},
            "heart": {"subs": ["mi", "arrhythmia"], "note": "تحت نظر"},
            "migraine": {"subs": ["migraine"], "note": ""},
        }
        fields = serialize_conditions_to_fields(state)
        self.assertTrue(fields["has_hypertension"])
        self.assertTrue(fields["has_heart_issue"])
        self.assertFalse(fields["has_diabetes"])
        self.assertFalse(fields["has_allergy"])
        self.assertEqual(json.loads(fields["medical_conditions_json"])["bp"]["subs"], ["high"])

        self.assertEqual(get_condition_severity("bp", state["bp"]), "crit")
        self.assertEqual(get_condition_severity("migraine", state["migraine"]), "warn")
        self.assertEqual(get_condition_severity("asthma", None), "none")

        self.assertEqual(get_chip_sub_summary("bp", state["bp"]), "بالا")
        self.assertEqual(get_chip_sub_summary("heart", state["heart"]), "۲ مورد")
        self.assertEqual(get_chip_sub_summary("diabetes", {"subs": [], "note": ""}), "تعیین نوع")
        self.assertEqual(get_chip_sub_summary("asthma", None), "")

        self.assertEqual(evaluate_medical_risk({}), (0, 0, "safe"))
        self.assertEqual(evaluate_medical_risk({"migraine": state["migraine"]}), (1, 0, "warn"))
        self.assertEqual(evaluate_medical_risk(state), (3, 2, "crit"))

        # Multi-device merge
        local_j = json.dumps({"bp": {"subs": ["low"], "note": "قدیمی"}, "heart": {"subs": ["mi"], "note": "A"}})
        rem_j = json.dumps({"heart": {"subs": ["arrhythmia"], "note": "B"}, "asthma": {"subs": ["exercise"], "note": "اسپری"}})
        merged = json.loads(merge_conditions_json(local_j, rem_j, rem_is_newer=True))
        self.assertEqual(merged["bp"]["subs"], ["low"])
        self.assertEqual(merged["heart"]["subs"], ["mi", "arrhythmia"])
        self.assertEqual(merged["heart"]["note"], "B")
        self.assertEqual(merged["asthma"]["subs"], ["exercise"])
        self.assertIsNone(merge_conditions_json(None, "", rem_is_newer=True))

        # Report formatting
        lines = format_conditions_report_lines(state, other_medical="عمل بینی")
        self.assertTrue(any("فشار خون بالا" in ln and "۱۴ روی ۹" in ln for ln in lines))
        self.assertTrue(any("سابقه سکته قلبی" in ln and "آریتمی" in ln for ln in lines))
        self.assertTrue(any("سایر موارد پزشکی: عمل بینی" in ln for ln in lines))


class TestHealthRecordViewModel1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        fonts_dir = Path("resources") / "fonts"
        for fn in ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf"):
            fp = fonts_dir / fn
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 11))

    def _pump_ms(self, ms: int):
        deadline = time.monotonic() + ms / 1000.0
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.015)
        self.app.processEvents()

    def setUp(self):
        import shutil
        self._draft_tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_med_drafts_"))
        self._orig_data_dir = config.DATA_DIR
        self._orig_appdata_dir = config.APPDATA_DATA_DIR
        config.DATA_DIR = self._draft_tmp_dir / "data"
        config.APPDATA_DATA_DIR = self._draft_tmp_dir / "appdata"
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        config.APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)

        def _cleanup_drafts():
            config.DATA_DIR = self._orig_data_dir
            config.APPDATA_DATA_DIR = self._orig_appdata_dir
            shutil.rmtree(self._draft_tmp_dir, ignore_errors=True)

        self.addCleanup(_cleanup_drafts)

    def _make_temp_db(self):
        fd, db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        engine = create_engine(f"sqlite:///{db_path}")
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine, expire_on_commit=False)
        with Session() as s:
            m = Member(
                full_name="ابوالفضل صمدی",
                gender="male",
                phone="09120001234",
                birth_date_shamsi="1378/01/01",
                membership_start_shamsi="1405/01/01",
                membership_expire_shamsi="1405/12/29",
                status="active",
            )
            s.add(m)
            s.commit()
            mid = m.id
        return db_path, engine, Session, mid

    def test_01_rule10_static_safety_on_health_record_view(self):
        src = Path("nemov/views/health_record_view.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"border(?:-[a-z]+)?\s*:\s*[^;\n]*\bdashed\b", src, re.I))
        self.assertIsNone(re.search(r"#[0-9A-Fa-f]{8}\b", src))
        self.assertNotIn("theme_changed.connect(lambda", src)
        self.assertNotIn("تک‌انتخابی", src)
        self.assertNotIn("چندانتخابی", src)
        self.assertEqual(_AnimatedMedicalDrawer.EXPAND_DURATION_MS, 600)
        self.assertEqual(_AnimatedMedicalDrawer.COLLAPSE_DURATION_MS, 450)

    def test_02_chips_segmented_multi_animation_interrupt_and_db_roundtrip(self):
        db_path, engine, Session, mid = self._make_temp_db()
        prev_theme = ThemeManager.get_current_theme_key()
        try:
            with patch("nemov.database.connection.get_session", side_effect=lambda: Session()), \
                 patch("nemov.services.member_service.get_session", side_effect=lambda: Session()), \
                 patch("nemov.services.member_service.mark_data_changed", lambda: None), \
                 patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "critical", return_value=QMessageBox.StandardButton.Ok):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                view = HealthRecordView(mid)
                view.resize(1240, 820)
                view.show()
                self._pump_ms(60)

                # Rule 12 isolation guardrail: active DB_PATH must reside inside temp dir
                temp_root = Path(tempfile.gettempdir()).resolve()
                active_db = Path(config.DB_PATH).resolve()
                self.assertTrue(
                    active_db.is_relative_to(temp_root),
                    f"Rule 12 violation: config.DB_PATH={active_db} is outside {temp_root}",
                )

                # 12 catalog chips, 0 drawers initially; all titles & sub-labels visually right-aligned
                self.assertEqual(len(view._condition_chips), 12)
                self.assertEqual(len(view._drawers), 0)
                self.assertFalse(view.medical_drawers_widget.isVisible())
                for cid, chip in view._condition_chips.items():
                    self.assertTrue(
                        bool(chip.lbl_title.alignment() & Qt.AlignmentFlag.AlignRight)
                        and bool(chip.lbl_title.alignment() & Qt.AlignmentFlag.AlignAbsolute),
                        f"{cid}.lbl_title missing AlignRight | AlignAbsolute: {chip.lbl_title.alignment()}",
                    )
                    self.assertTrue(
                        bool(chip.lbl_sub.alignment() & Qt.AlignmentFlag.AlignRight)
                        and bool(chip.lbl_sub.alignment() & Qt.AlignmentFlag.AlignAbsolute),
                        f"{cid}.lbl_sub missing AlignRight | AlignAbsolute: {chip.lbl_sub.alignment()}",
                    )

                # Activate BP (Segmented single-select)
                view._condition_chips["bp"].click()
                self._pump_ms(680)
                drw_bp = view._drawers["bp"]
                self.assertTrue(drw_bp.isVisible())
                self.assertEqual(drw_bp.title_col.width(), 136)
                self.assertEqual(drw_bp.lbl_note.width(), 136)
                self.assertEqual(drw_bp.get_entry()["subs"], ["high"])
                # Clicking second segment enforces exclusivity
                drw_bp._option_buttons["low"].click()
                self.app.processEvents()
                self.assertEqual(drw_bp.get_entry()["subs"], ["low"])
                self.assertFalse(drw_bp._option_buttons["high"].isChecked())
                drw_bp._option_buttons["high"].click()
                drw_bp.txt_note.setText("۱۴ روی ۹")

                # Activate Heart (Multi check-chips)
                view._condition_chips["heart"].click()
                self._pump_ms(680)
                drw_heart = view._drawers["heart"]
                self.assertEqual(drw_heart.title_col.width(), 136)
                self.assertEqual(len(drw_heart._option_buttons), 6)
                drw_heart._option_buttons["arrhythmia"].click()
                self.app.processEvents()
                self.assertEqual(drw_heart.get_entry()["subs"], ["mi", "arrhythmia"])

                # Interrupt-safe collapse -> re-expand mid-animation
                view._condition_chips["heart"].click()
                self._pump_ms(120)
                view._condition_chips["heart"].click()
                self._pump_ms(680)
                self.assertIn("heart", view._drawers)
                self.assertTrue(view._drawers["heart"].isVisible())
                self.assertTrue(view._condition_chips["heart"].isChecked())

                # Save & reload DB roundtrip
                view.save_data()
                with Session() as s:
                    saved = s.query(HealthRecord).filter_by(member_id=mid).first()
                    self.assertIsNotNone(saved)
                    self.assertTrue(saved.has_hypertension)
                    self.assertTrue(saved.has_heart_issue)
                    parsed = json.loads(saved.medical_conditions_json)
                    self.assertEqual(parsed["bp"], {"subs": ["high"], "note": "۱۴ روی ۹"})
                    self.assertEqual(parsed["heart"]["subs"], ["mi"])

                # Draft save/restore & Reset
                draft_payload = view._get_current_form_data()
                view._condition_chips["bp"].click()
                self._pump_ms(520)
                self.assertNotIn("bp", view._drawers)
                view.restore_draft({"payload": draft_payload, "draft_id": "d_test"})
                self._pump_ms(40)
                self.assertIn("bp", view._drawers)
                self.assertEqual(view._drawers["bp"].txt_note.text(), "۱۴ روی ۹")

                view.revert_changes()
                self._pump_ms(40)
                self.assertIn("bp", view._drawers)
                self.assertFalse(view.btn_save.isEnabled())

                view.close()
                view.deleteLater()
                self.app.processEvents()
        finally:
            ThemeManager.apply_theme(prev_theme, self.app, animate=False)
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_03_visual_qa_renders_clean_active_dark_light_and_scrolled(self):
        QA_DIR.mkdir(parents=True, exist_ok=True)
        db_path, engine, Session, mid = self._make_temp_db()
        prev_theme = ThemeManager.get_current_theme_key()
        try:
            with patch("nemov.database.connection.get_session", side_effect=lambda: Session()), \
                 patch("nemov.services.member_service.get_session", side_effect=lambda: Session()), \
                 patch("nemov.services.member_service.mark_data_changed", lambda: None), \
                 patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok):
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                view = HealthRecordView(mid)
                view.resize(1240, 820)
                view.show()
                self._pump_ms(80)

                # 1) Clean Dark (0 conditions)
                p_clean = QA_DIR / "qa_medical_model1_clean_dark.png"
                view.grab().save(str(p_clean))
                self.assertTrue(p_clean.exists() and p_clean.stat().st_size > 10_000)

                # Populate 4 conditions: BP high, Diabetes type2, Heart mi+arrhythmia, Migraine
                view._suppress_drawer_anim = True
                try:
                    view._medical_state = {
                        "bp": {"subs": ["high"], "note": "آخرین عدد ۱۴ روی ۹ — مصرف قرص لوزارتان ۵۰"},
                        "diabetes": {"subs": ["type2"], "note": "قند ناشتا ۱۳۵ — متفورمین صبح و شب"},
                        "heart": {"subs": ["mi", "arrhythmia"], "note": "تاییدیه پزشک قلب با سقف ضربان ۱۳۰"},
                        "migraine": {"subs": ["migraine", "vertigo"], "note": "حساسیت به کم‌آبی و تمرینات پرفشار"},
                    }
                    view._rebuild_drawers_from_state(animate=False)
                    view.txt_knee.setPlainText("درد خفیف زانوی راست هنگام اسکات عمیق")
                    view._style_toggle_chips()
                    view._style_medical_detail_boxes()
                    view._update_medical_hint()
                    view._update_risk_summary()
                finally:
                    view._suppress_drawer_anim = False

                self._pump_ms(100)

                # 2) Active Dark (4 drawers)
                p_active_dark = QA_DIR / "qa_medical_model1_active_dark.png"
                img_dark = view.grab().toImage()
                img_dark.save(str(p_active_dark))
                self.assertTrue(p_active_dark.exists() and p_active_dark.stat().st_size > 10_000)

                # Verify exact 136px title column alignment across all 4 drawers
                for drw in view._drawers.values():
                    self.assertEqual(drw.title_col.width(), 136)
                    self.assertEqual(drw.lbl_note.width(), 136)

                # 3) Scrolled Dark (Section 2 & bottom controls)
                sb = view.scroll_area.verticalScrollBar()
                sb.setValue(sb.maximum())
                self._pump_ms(80)
                p_scrolled = QA_DIR / "qa_medical_model1_scrolled_dark.png"
                view.grab().save(str(p_scrolled))
                self.assertTrue(p_scrolled.exists() and p_scrolled.stat().st_size > 10_000)

                # 4) Active Light (olympic_white)
                sb.setValue(0)
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self._pump_ms(100)
                p_active_light = QA_DIR / "qa_medical_model1_active_light.png"
                img_light = view.grab().toImage()
                img_light.save(str(p_active_light))
                self.assertTrue(p_active_light.exists() and p_active_light.stat().st_size > 10_000)
                self.assertNotEqual(
                    img_dark.bits().asstring(img_dark.sizeInBytes()),
                    img_light.bits().asstring(img_light.sizeInBytes()),
                )

                view.close()
                view.deleteLater()
                self.app.processEvents()
        finally:
            ThemeManager.apply_theme(prev_theme, self.app, animate=False)
            engine.dispose()
            if os.path.exists(db_path):
                os.unlink(db_path)


if __name__ == "__main__":
    unittest.main()
