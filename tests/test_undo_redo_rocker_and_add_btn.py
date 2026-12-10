import os
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QFontDatabase, QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.auth.authentication import CurrentUser
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.undo_redo_rocker import ThemedAddButton, UndoRedoRockerWidget

QA_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089"
)


class TestUndoRedoRockerAndAddButton(unittest.TestCase):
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
        self.coach = SimpleNamespace(
            id=1,
            username="coach_ui",
            full_name="مربی تست",
            display_name="مربی تست",
            phone="09120001122",
            role="admin",
            is_admin=True,
        )
        self.mock_member = SimpleNamespace(
            id=10,
            full_name="ورزشکار تست",
            first_name="ورزشکار",
            last_name="تست",
            phone="09123334455",
            trainer_name="مربی تست",
            membership_type="12_sessions",
            membership_expire_shamsi="1405/12/01",
            status="active",
            photo_path="",
            height_cm=180.0,
            initial_weight_kg=80.0,
            birth_date_shamsi="1376/01/01",
            gender="male",
            activity_level="moderately_active",
        )
        self.mock_exercises = [
            SimpleNamespace(id=1, name_fa="پرس سینه", primary_muscle="سینه", description="", notes="", default_bank_notes=""),
        ]
        self.mock_foods = [
            SimpleNamespace(id=1, name_fa="سینه مرغ", unit_type="گرم", unit="گرم", base_amount=100, calories=165, protein_g=31.0, carbs_g=0.0, fat_g=3.6, default_amount=150),
        ]
        self._widgets = []
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets = []
        self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def _isolation_stack(self):
        stack = ExitStack()
        stack.enter_context(patch.object(CurrentUser, "get", return_value=self.coach))
        stack.enter_context(patch("nemov.services.branding_service.BrandingService.get_active_club_name", return_value="نمو"))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_all_members", return_value=[self.mock_member]))
        stack.enter_context(patch("nemov.services.member_service.MemberService.get_member_by_id", return_value=self.mock_member))
        stack.enter_context(patch("nemov.services.nutrition_service.NutritionService.get_all_foods", return_value=self.mock_foods))
        stack.enter_context(patch("nemov.services.nutrition_service.NutritionService.get_all_plans", return_value=[]))
        stack.enter_context(patch("nemov.services.workout_service.WorkoutService.get_all_exercises", return_value=self.mock_exercises))
        stack.enter_context(patch("nemov.services.workout_service.WorkoutService.get_all_plans", return_value=[]))
        return stack

    def test_01_rocker_tilt_animation_signals_and_disabled_guard(self):
        rocker = UndoRedoRockerWidget(height=38, width=160)
        self._widgets.append(rocker)
        rocker.show()
        self.app.processEvents()

        undo_calls = []
        redo_calls = []
        rocker.undo_clicked.connect(lambda: undo_calls.append(1))
        rocker.redo_clicked.connect(lambda: redo_calls.append(1))

        right_pos = QPointF(rocker.width() * 0.78, rocker.height() / 2.0)  # قبلی (Undo)
        left_pos = QPointF(rocker.width() * 0.22, rocker.height() / 2.0)   # بعدی (Redo)

        # Disabled state: pressing must NOT tilt or emit
        QTest.mouseClick(rocker, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, right_pos.toPoint())
        QTest.mouseClick(rocker, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, left_pos.toPoint())
        self.assertEqual(undo_calls, [])
        self.assertEqual(redo_calls, [])
        self.assertEqual(rocker.tilt, 0.0)

        # Enable Undo only -> press right half sets positive tilt, release emits undo_clicked
        rocker.undo_proxy.setEnabled(True)
        press_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress, right_pos, right_pos,
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        rocker.mousePressEvent(press_ev)
        QTest.qWait(120)
        self.assertGreater(rocker.tilt, 0.7)
        rel_ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease, right_pos, right_pos,
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        )
        rocker.mouseReleaseEvent(rel_ev)
        QTest.qWait(120)
        self.assertEqual(len(undo_calls), 1)
        self.assertLess(abs(rocker.tilt), 0.1)

        # Enable Redo -> press left half sets negative tilt, release emits redo_clicked
        rocker.redo_proxy.setEnabled(True)
        press_l = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress, left_pos, left_pos,
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        rocker.mousePressEvent(press_l)
        QTest.qWait(120)
        self.assertLess(rocker.tilt, -0.7)
        rel_l = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease, left_pos, left_pos,
            Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        )
        rocker.mouseReleaseEvent(rel_l)
        QTest.qWait(120)
        self.assertEqual(len(redo_calls), 1)
        self.assertLess(abs(rocker.tilt), 0.1)
        rocker.close()

    def test_02_themed_add_button_adapts_contrast_across_themes(self):
        btn = ThemedAddButton("افزودن حرکت", height=38)
        self._widgets.append(btn)
        btn.show()
        for tkey, expected_fg in [
            ("crimson_fury", "#FFFFFF"),
            ("olympic_white", "#FFFFFF"),
            ("national_pride", "#FFFFFF"),
            ("neon_pulse", "#0F172A"),
            ("royal_gold", "#0F172A"),
            ("arctic_ice", "#0F172A"),
        ]:
            ThemeManager.apply_theme(tkey, self.app, animate=False)
            self.app.processEvents()
            self.assertIn(expected_fg, btn.styleSheet(), f"Contrast mismatch for {tkey}")
        btn.close()

    def test_03_workout_and_nutrition_height_parity_integration_and_qa(self):
        from nemov.views.nutrition_editor_view import NutritionEditorView
        from nemov.views.workout_editor_view import WorkoutEditorView

        QA_DIR.mkdir(parents=True, exist_ok=True)
        with self._isolation_stack():
            # 1. WorkoutEditorView height parity & QA
            we = WorkoutEditorView()
            self._widgets.append(we)
            we.resize(1040, 680)
            we.show()
            self.app.processEvents()

            w_rocker = we.tabs.widget(0).findChild(UndoRedoRockerWidget)
            w_add = we.tabs.widget(0).findChild(ThemedAddButton)
            self.assertIsNotNone(w_rocker)
            self.assertIsNotNone(w_add)
            self.assertEqual(w_rocker.height(), w_add.height())
            self.assertEqual(w_rocker.height(), 38)

            # Trigger edit -> undo enabled, click undo -> redo enabled
            we.add_exercise_row(we.day_tables[0][1])
            self.app.processEvents()
            self.assertTrue(w_rocker.undo_proxy.isEnabled())
            self.assertFalse(w_rocker.redo_proxy.isEnabled())

            day0 = we.tabs.widget(0)
            day0.grab().save(str(QA_DIR / "qa_workout_rocker_dark.png"))
            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()
            day0.grab().save(str(QA_DIR / "qa_workout_rocker_light.png"))
            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            self.app.processEvents()

            w_rocker.undo_proxy.click()
            self.app.processEvents()
            self.assertTrue(w_rocker.redo_proxy.isEnabled())
            we.close()

            # 2. NutritionEditorView height parity & QA
            ne = NutritionEditorView()
            self._widgets.append(ne)
            ne.resize(1100, 720)
            ne.show()
            self.app.processEvents()

            self.assertEqual(ne.undo_redo_rocker.height(), ne.btn_add_food.height())
            self.assertEqual(ne.undo_redo_rocker.height(), 36)

            ne.btn_add_food.click()
            self.app.processEvents()
            self.assertTrue(ne.btn_undo.isEnabled())

            ne.tabs_wrapper.grab().save(str(QA_DIR / "qa_nutrition_rocker_dark.png"))
            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()
            ne.tabs_wrapper.grab().save(str(QA_DIR / "qa_nutrition_rocker_light.png"))
            ne.close()


if __name__ == "__main__":
    unittest.main()
