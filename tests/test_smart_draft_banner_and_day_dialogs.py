import os
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication, QDialog

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config
from nemov.auth.authentication import CurrentUser
from nemov.services.draft_service import (
    APP_SESSION_STARTED_AT,
    DraftService,
    format_draft_time_label,
)
from nemov.utils.theme_manager import ThemeManager

QA_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089"
)


class TestSmartDraftBannerAndDayDialogs(unittest.TestCase):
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
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_smart_ux_"))
        self.drafts_dir = self.tmp_dir / "drafts"
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        self.appdata_dir = self.tmp_dir / "appdata"
        self.appdata_dir.mkdir(parents=True, exist_ok=True)

        self.orig_appdata = config.APPDATA_DATA_DIR
        config.APPDATA_DATA_DIR = self.appdata_dir

        self.coach = SimpleNamespace(
            id=1,
            username="coach_smart",
            full_name="مربی هوشمند",
            display_name="مربی هوشمند",
            phone="09120001122",
            role="admin",
            is_admin=True,
        )
        self.mock_member = SimpleNamespace(
            id=10,
            full_name="ابوالفضل صمدی",
            first_name="ابوالفضل",
            last_name="صمدی",
            phone="09123334455",
            trainer_name="مربی هوشمند",
            membership_type="12_sessions",
            membership_expire_shamsi="1405/12/01",
            status="active",
            photo_path="",
            height_cm=180.0,
            initial_weight_kg=82.0,
            birth_date_shamsi="1376/02/15",
            gender="male",
            activity_level="moderately_active",
        )
        self.mock_exercises = [
            SimpleNamespace(id=1, name_fa="پرس سینه هالتر", primary_muscle="سینه", description="", notes="", default_bank_notes=""),
            SimpleNamespace(id=2, name_fa="زیربغل هالتر خم", primary_muscle="پشت", description="", notes="", default_bank_notes=""),
        ]
        self.mock_foods = [
            SimpleNamespace(id=1, name_fa="سینه مرغ گریل", unit_type="گرم", unit="گرم", base_amount=100, calories=165, protein_g=31.0, carbs_g=0.0, fat_g=3.6, default_amount=150),
            SimpleNamespace(id=2, name_fa="برنج کته", unit_type="گرم", unit="گرم", base_amount=100, calories=130, protein_g=2.7, carbs_g=28.0, fat_g=0.3, default_amount=200),
        ]
        self._widgets_to_dispose = []
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        for w in reversed(self._widgets_to_dispose):
            try:
                binder = getattr(w, "_draft_binder", None)
                if binder is not None:
                    binder.clear_draft(rotate_id=False, emit_signal=False)
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets_to_dispose = []
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        import gc
        gc.collect()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()
        config.APPDATA_DATA_DIR = self.orig_appdata
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _isolation_stack(self):
        stack = ExitStack()
        stack.enter_context(patch("nemov.services.draft_service._get_drafts_dirs", return_value=[self.drafts_dir]))
        stack.enter_context(patch.object(CurrentUser, "get", return_value=self.coach))
        stack.enter_context(patch("nemov.services.branding_service.BrandingService.get_active_club_name", return_value="نمو"))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_all_members", return_value=[self.mock_member]))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_member_by_id", return_value=self.mock_member))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_health_record", return_value=None))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_medical_documents", return_value=[]))
        stack.enter_context(patch("nemov.services.assessment_service.AssessmentService.get_member_assessments", return_value=[]))
        stack.enter_context(patch("nemov.services.nutrition_service.NutritionService.get_all_foods", return_value=self.mock_foods))
        stack.enter_context(patch("nemov.services.nutrition_service.NutritionService.get_all_plans", return_value=[]))
        stack.enter_context(patch("nemov.services.workout_service.WorkoutService.get_all_exercises", return_value=self.mock_exercises))
        stack.enter_context(patch("nemov.services.workout_service.WorkoutService.get_all_plans", return_value=[]))
        return stack

    def test_01_format_draft_time_label_cases(self):
        now = time.time()
        self.assertEqual(format_draft_time_label(None), "")
        self.assertEqual(format_draft_time_label("invalid"), "")
        self.assertEqual(format_draft_time_label(APP_SESSION_STARTED_AT - 10), "از نشست قبلی")
        self.assertEqual(format_draft_time_label(now - 20, session_started_at=now - 100), "لحظاتی پیش")
        self.assertEqual(format_draft_time_label(now - 180, session_started_at=now - 500), "3 دقیقه پیش")
        self.assertEqual(format_draft_time_label(now - 7200, session_started_at=now - 10000), "2 ساعت پیش")
        self.assertEqual(format_draft_time_label(now - 172800, session_started_at=now - 200000), "2 روز پیش")

    def test_02_smart_draft_banner_lifecycle_across_all_editors_and_qa(self):
        from nemov.views.assessment_view import AssessmentView
        from nemov.views.health_record_view import HealthRecordView
        from nemov.views.nutrition_editor_view import NutritionEditorView
        from nemov.views.workout_editor_view import WorkoutEditorView

        QA_DIR.mkdir(parents=True, exist_ok=True)
        with self._isolation_stack():
            # 1. WorkoutEditorView: stays hidden during live typing + flush
            we = WorkoutEditorView()
            self._widgets_to_dispose.append(we)
            we.resize(1024, 680)
            we.show()
            self.app.processEvents()
            self.assertFalse(we.draft_banner.isVisible())

            we.txt_title.setText("حجم 4 روزه")
            we._snapshot_change()
            self.assertTrue(we._draft_binder.flush_now())
            self.app.processEvents()
            self.assertFalse(we.draft_banner.isVisible())

            # Leave and return -> banner appears with title, summary & relative time
            we.hide()
            self.app.processEvents()
            we.show()
            self.app.processEvents()
            self.assertTrue(we.draft_banner.isVisible())
            msg = we.draft_banner.lbl_message.text()
            self.assertIn("پیش‌نویس رهاشده", msg)
            self.assertIn("حجم 4 روزه", msg)
            self.assertIn("۰ حرکت", msg)
            self.assertIn("آخرین ویرایش:", msg)

            # Visual QA screenshots (dark & light at 1024px width)
            we.draft_banner.grab().save(str(QA_DIR / "qa_smart_draft_banner_dark.png"))
            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()
            we.draft_banner.grab().save(str(QA_DIR / "qa_smart_draft_banner_light.png"))
            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            self.app.processEvents()

            # Starting to edit auto-hides the banner while keeping draft intact
            we.txt_title.setText("حجم 4 روزه پیشرفته")
            we._snapshot_change()
            self.app.processEvents()
            self.assertFalse(we.draft_banner.isVisible())
            self.assertIsNotNone(DraftService.get_draft(we.get_active_draft_id()))

            # Leave & return again -> banner returns
            we.hide()
            self.app.processEvents()
            we.show()
            self.app.processEvents()
            self.assertTrue(we.draft_banner.isVisible())

            # Clicking "ادامه ویرایش ✕" hides banner without deleting draft
            wid = we.get_active_draft_id()
            we.draft_banner.btn_dismiss.click()
            self.app.processEvents()
            self.assertFalse(we.draft_banner.isVisible())
            self.assertIsNotNone(DraftService.get_draft(wid))

            # Leaving without editing AFTER explicit dismiss should still re-remind when returning
            we.hide()
            self.app.processEvents()
            we.show()
            self.app.processEvents()
            self.assertTrue(we.draft_banner.isVisible())

            # Clicking discard removes draft forever and keeps banner hidden
            we.draft_banner.btn_discard.click()
            self.app.processEvents()
            self.assertFalse(we.draft_banner.isVisible())
            self.assertIsNone(DraftService.get_draft(wid))

            # Restore from previous session -> shows "از نشست قبلی"
            old_draft = DraftService.save_draft(
                draft_id="wrk_prev_session",
                section="workout_editor",
                section_title="برنامه‌ریزی تمرینی",
                title="برنامه تمرینی قبلی",
                summary="1 حرکت",
                payload={"title": "برنامه نشست قبل", "days": [{"day_title": "روز 1", "exercises": []}]},
            )
            old_draft["updated_at"] = APP_SESSION_STARTED_AT - 1200
            we.restore_draft(old_draft)
            self.app.processEvents()
            self.assertTrue(we.draft_banner.isVisible())
            self.assertIn("از نشست قبلی", we.draft_banner.lbl_message.text())
            we.close()

            # 2. NutritionEditorView, AssessmentView, HealthRecordView: silent live edit + auto-hide on edit
            ne = NutritionEditorView()
            self._widgets_to_dispose.append(ne)
            ne.show()
            ne.txt_title.setText("رژیم تست")
            ne._snapshot_change()
            ne._draft_binder.flush_now()
            self.assertFalse(ne.draft_banner.isVisible())
            ne.hide()
            ne.show()
            self.assertTrue(ne.draft_banner.isVisible())
            ne.draft_banner.btn_dismiss.click()
            self.assertFalse(ne.draft_banner.isVisible())
            ne.close()

            av = AssessmentView(member_id=self.mock_member.id)
            self._widgets_to_dispose.append(av)
            av.show()
            av.spin_waist.setValue(85.0)
            av._draft_binder.flush_now()
            self.assertFalse(av.draft_banner.isVisible())
            av.hide()
            av.show()
            self.assertTrue(av.draft_banner.isVisible())
            av.spin_weight.setValue(83.0)
            self.assertFalse(av.draft_banner.isVisible())
            av.close()

            hv = HealthRecordView(member_id=self.mock_member.id)
            self._widgets_to_dispose.append(hv)
            hv.show()
            hv.txt_limitations.setText("آسیب مچ")
            hv._draft_binder.flush_now()
            self.assertFalse(hv.draft_banner.isVisible())
            hv.hide()
            hv.show()
            self.assertTrue(hv.draft_banner.isVisible())
            hv.draft_banner.btn_dismiss.click()
            self.assertFalse(hv.draft_banner.isVisible())
            hv.close()

    def test_03_workout_day_changes_instant_when_empty_or_non_destructive(self):
        from nemov.views.workout_editor_view import WorkoutEditorView

        with (
            self._isolation_stack(),
            patch("nemov.views.workout_editor_view.DayIncreaseChoiceDialog") as mock_inc,
            patch("nemov.views.workout_editor_view.DaySelectionReductionDialog") as mock_red,
        ):
            we = WorkoutEditorView()
            self._widgets_to_dispose.append(we)
            we.show()
            self.app.processEvents()

            # Initially 3 empty days -> increase 3 -> 5 and reduce 5 -> 2 with ZERO dialogs
            we.combo_days.setCurrentIndex(we.combo_days.findData(5))
            self.app.processEvents()
            self.assertEqual(we.tabs.count(), 5)
            self.assertEqual(mock_inc.call_count, 0)

            we.combo_days.setCurrentIndex(we.combo_days.findData(2))
            self.app.processEvents()
            self.assertEqual(we.tabs.count(), 2)
            self.assertEqual(mock_red.call_count, 0)

            # Populate Day 1 & Day 2 ONLY, increase 2 -> 4 (no cache for 4 -> instant!),
            # then reduce 4 -> 2 (Days 3 & 4 empty -> instant!)
            we.add_exercise_row(we.day_tables[0][1])
            we.day_tables[0][1].cellWidget(0, 0).setCurrentIndex(0)
            we.add_exercise_row(we.day_tables[1][1])
            we.day_tables[1][1].cellWidget(0, 0).setCurrentIndex(1)
            we.combo_days.setCurrentIndex(we.combo_days.findData(4))
            self.app.processEvents()
            self.assertEqual(we.tabs.count(), 4)
            self.assertEqual(mock_inc.call_count, 0)

            we.combo_days.setCurrentIndex(we.combo_days.findData(2))
            self.app.processEvents()
            self.assertEqual(we.tabs.count(), 2)
            self.assertEqual(mock_red.call_count, 0)
            self.assertEqual(we.day_tables[0][1].rowCount(), 1)
            self.assertEqual(we.day_tables[1][1].rowCount(), 1)

            # Undo restores 4 days cleanly
            we.undo()
            self.app.processEvents()
            self.assertEqual(we.tabs.count(), 4)

            # Put exercise on Day 4, reduce 4 -> 2 -> MUST open DaySelectionReductionDialog!
            we.add_exercise_row(we.day_tables[3][1])
            we.day_tables[3][1].cellWidget(0, 0).setCurrentIndex(0)
            fake_red = SimpleNamespace(exec=lambda: QDialog.DialogCode.Rejected)
            mock_red.return_value = fake_red
            we.combo_days.setCurrentIndex(we.combo_days.findData(2))
            self.app.processEvents()
            self.assertEqual(mock_red.call_count, 1)
            self.assertEqual(we.combo_days.currentData(), 4)

            # Now simulate reducing 4 -> 2 successfully, and then increasing back 2 -> 4
            # where 4 has a cached non-empty plan -> MUST open DayIncreaseChoiceDialog!
            mock_red_accept = SimpleNamespace(
                exec=lambda: QDialog.DialogCode.Accepted,
                start_fresh=False,
                selected_indices=[0, 1],
            )
            mock_red.return_value = mock_red_accept
            we.combo_days.setCurrentIndex(we.combo_days.findData(2))
            self.app.processEvents()
            self.assertEqual(we.tabs.count(), 2)

            mock_inc.return_value = SimpleNamespace(
                exec=lambda: QDialog.DialogCode.Accepted,
                choice="restore",
            )
            we.combo_days.setCurrentIndex(we.combo_days.findData(4))
            self.app.processEvents()
            self.assertEqual(mock_inc.call_count, 1)
            self.assertEqual(we.tabs.count(), 4)
            we.close()

    def test_04_nutrition_day_changes_instant_when_empty_or_non_destructive(self):
        from nemov.views.nutrition_editor_view import NutritionEditorView

        with (
            self._isolation_stack(),
            patch("nemov.views.nutrition_editor_view.DayIncreaseChoiceDialog") as mock_inc,
            patch("nemov.views.nutrition_editor_view.DaySelectionReductionDialog") as mock_red,
        ):
            ne = NutritionEditorView()
            self._widgets_to_dispose.append(ne)
            ne.show()
            self.app.processEvents()

            # Switch to 4_days -> 2_days -> 5_days while empty => ZERO dialogs
            ne.combo_days.setCurrentIndex(ne.combo_days.findData("4_days"))
            self.app.processEvents()
            self.assertEqual(mock_red.call_count, 0)
            self.assertEqual(mock_inc.call_count, 0)

            ne.combo_days.setCurrentIndex(ne.combo_days.findData("2_days"))
            self.app.processEvents()
            self.assertEqual(mock_red.call_count, 0)

            # Populate Day 1 only (first meal table of day 1) and add Day 3 empty
            first_day1_table = ne.meal_tables[0][1]
            ne.add_food_row(first_day1_table)
            fcmb0 = first_day1_table.cellWidget(0, 0)
            fcmb0.setCurrentIndex(fcmb0.findData(1))
            ne.combo_days.setCurrentIndex(ne.combo_days.findData("4_days"))
            self.app.processEvents()
            self.assertEqual(mock_inc.call_count, 0)

            # Reducing 4_days -> 2_days drops only empty days 3 & 4 => ZERO dialog
            ne.combo_days.setCurrentIndex(ne.combo_days.findData("2_days"))
            self.app.processEvents()
            self.assertEqual(mock_red.call_count, 0)

            # Now populate Day 3 and try reducing 3_days -> 2_days => MUST prompt
            ne.combo_days.setCurrentIndex(ne.combo_days.findData("3_days"))
            self.app.processEvents()
            self.assertGreaterEqual(len(ne.meal_tables), 18)
            day3_table0 = ne.meal_tables[12][1]
            ne.add_food_row(day3_table0)
            fcmb3 = day3_table0.cellWidget(0, 0)
            fcmb3.setCurrentIndex(fcmb3.findData(2))

            mock_red.return_value = SimpleNamespace(exec=lambda: QDialog.DialogCode.Rejected)
            ne.combo_days.setCurrentIndex(ne.combo_days.findData("2_days"))
            self.app.processEvents()
            self.assertEqual(mock_red.call_count, 1)
            self.assertEqual(ne.combo_days.currentData(), "3_days")
            ne.close()

    def test_05_smart_reduction_dialog_preselection_warning_and_qa(self):
        from nemov.views.components.day_management_dialogs import DaySelectionReductionDialog

        QA_DIR.mkdir(parents=True, exist_ok=True)
        # Days 1 and 3 populated; Days 2 and 4 empty -> reducing to 2 days MUST pre-select Day 1 (0) and Day 3 (2)
        summary = [
            (0, "روز 1: سینه", "4 حرکت", 4),
            (1, "روز 2: تمرین عضلات", "0 حرکت", 0),
            (2, "روز 3: پا و سرشانه", "5 حرکت", 5),
            (3, "روز 4: تمرین عضلات", "0 حرکت", 0),
        ]
        dlg = DaySelectionReductionDialog(summary, target_count=2, is_nutrition=False)
        self._widgets_to_dispose.append(dlg)
        dlg.show()
        self.app.processEvents()

        self.assertIsNotNone(dlg.lbl_warning)
        self.assertIn("روز 3: پا و سرشانه (5 حرکت)", dlg.lbl_warning.text())
        self.assertEqual([c.currentData() for c in dlg.combos], [0, 2])

        dlg.grab().save(str(QA_DIR / "qa_day_reduction_smart_dark.png"))
        ThemeManager.apply_theme("olympic_white", self.app, animate=False)
        self.app.processEvents()
        dlg_light = DaySelectionReductionDialog(summary, target_count=2, is_nutrition=False)
        self._widgets_to_dispose.append(dlg_light)
        dlg_light.show()
        self.app.processEvents()
        dlg_light.grab().save(str(QA_DIR / "qa_day_reduction_smart_light.png"))
        dlg.close()
        dlg_light.close()


if __name__ == "__main__":
    unittest.main()
