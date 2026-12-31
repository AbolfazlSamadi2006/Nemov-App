import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QComboBox, QDialog
from PyQt6.QtCore import Qt

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestNutritionEditorFull(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _pump(self):
        for _ in range(4):
            self.app.processEvents()

    def _make_sample_env(self):
        member = SimpleNamespace(
            id=1, full_name="ابوالفضل صمدی", status="expired",
            height_cm=180.0, initial_weight_kg=75.0, birth_date_shamsi="1380/01/01",
            gender="male", activity_level="moderately_active"
        )
        foods = [
            SimpleNamespace(id=10, name_fa="تخم مرغ", category="meat", unit="عدد", calories=70, protein_g=6, carbs_g=0.5, fat_g=5),
            SimpleNamespace(id=11, name_fa="سینه مرغ", category="meat", unit="۱۰۰ گرم", calories=165, protein_g=31, carbs_g=0, fat_g=3.6),
            SimpleNamespace(id=12, name_fa="برنج پخته", category="rice", unit="کفگیر", calories=130, protein_g=2.5, carbs_g=28, fat_g=0.3),
        ]
        return member, foods

    # ------------------------------------------------------------------
    # 1. Redesigned Studio workspace controls across ALL days_mode options
    # ------------------------------------------------------------------
    def test_01_studio_controls_and_rail_independent_across_all_days_modes(self):
        from nemov.views.nutrition_editor_view import NutritionEditorView

        member, foods = self._make_sample_env()
        with patch("nemov.views.nutrition_editor_view.MemberService.get_all_members", return_value=[member]), \
             patch("nemov.views.nutrition_editor_view.MemberService.get_member_by_id", return_value=member), \
             patch("nemov.views.nutrition_editor_view.NutritionService.get_all_plans", return_value=[]), \
             patch("nemov.views.nutrition_editor_view.NutritionService.get_all_foods", return_value=foods):
            view = NutritionEditorView()
            view.resize(1280, 760)
            view.show()
            self._pump()

            # Header Row 2 undo/redo rocker and studio header controls visible across all modes
            self.assertEqual(view.undo_redo_rocker.height(), 26)
            self.assertIs(view.undo_redo_rocker.parent(), view.header_card)
            self.assertTrue(view.undo_redo_rocker.isVisible())
            self.assertTrue(view.btn_toggle_rail.isVisible())
            self.assertTrue(view.view_switcher.isVisible())
            self.assertEqual(len(view.meal_pill_bar._pills), 6)
            self.assertEqual(len(view.footer_card.findChildren(QComboBox)), 0)

            # Adding food to active day + active meal (Wednesday -> Lunch) in 7_days
            view.tabs.setCurrentIndex(4)  # چهارشنبه
            view._on_meal_activated("lunch")
            view._on_rail_add_single({"id": 11, "name_fa": "سینه مرغ", "category": "meat", "unit": "۱۰۰ گرم", "calories": 165, "protein_g": 31, "carbs_g": 0, "fat_g": 3.6})
            self._pump()
            lunch_tbl = view.meal_tables[4 * 6 + 2][1]
            self.assertEqual(lunch_tbl.rowCount(), 1)

            # Switch to all_days ("کلیه روزها (ثابت)") keeping content
            with patch("nemov.views.nutrition_editor_view.DaySelectionReductionDialog") as m_red:
                m_red.return_value.exec.return_value = QDialog.DialogCode.Accepted
                m_red.return_value.start_fresh = False
                m_red.return_value.selected_indices = [4]
                idx_all = view.combo_days.findData("all_days")
                view.combo_days.setCurrentIndex(idx_all)
                self._pump()

            self.assertEqual(view.tabs.count(), 1)
            self.assertTrue(view.btn_toggle_rail.isVisible())
            self.assertTrue(view.txt_title.isVisible())
            self.assertTrue(view.combo_member_top.isVisible())
            self.assertTrue(view.combo_templates.isVisible())

            # In all_days mode, adding food targets active meal slot (morning_snack)
            view._on_meal_activated("morning_snack")
            snack_tbl = view.meal_tables[1][1]
            before_rows = snack_tbl.rowCount()
            view.on_add_food_clicked()
            self._pump()
            self.assertEqual(snack_tbl.rowCount(), before_rows + 1)

            # Undo & Redo remain enabled and functional across mode switch
            self.assertTrue(view.btn_undo.isEnabled())
            view.btn_undo.click()
            self._pump()
            self.assertEqual(snack_tbl.rowCount(), before_rows)

            # Verify remaining modes (training_rest, 2..6 days)
            for mode_key in ("training_rest", "2_days", "3_days", "4_days", "5_days", "6_days"):
                view._prev_days_mode = view.combo_days.currentData()
                view.setup_meal_tabs_with_data(mode_key, None)
                self._pump()
                self.assertEqual(view.undo_redo_rocker.height(), 26)
                self.assertTrue(view.undo_redo_rocker.isVisible())
                self.assertEqual(len(view.meal_pill_bar._pills), 6)

            view.close()
            view.deleteLater()
            self._pump()

    # ------------------------------------------------------------------
    # 2. Macro Rings Card: goal factors, macros, TDEE buttons & collapse
    # ------------------------------------------------------------------
    def test_02_macro_rings_card_tdee_goal_and_collapse(self):
        from nemov.utils.nutrition_helpers import NUTRITION_GOAL_BY_KEY
        from nemov.views.nutrition_editor_view import NutritionEditorView

        member, foods = self._make_sample_env()
        with patch("nemov.views.nutrition_editor_view.MemberService.get_all_members", return_value=[member]), \
             patch("nemov.views.nutrition_editor_view.MemberService.get_member_by_id", return_value=member), \
             patch("nemov.views.nutrition_editor_view.NutritionService.get_all_plans", return_value=[]), \
             patch("nemov.views.nutrition_editor_view.NutritionService.get_all_foods", return_value=foods):
            view = NutritionEditorView()
            view.resize(1280, 760)
            view.show()
            view.set_selected_member(1)
            self._pump()

            # Check initial TDEE and muscle_gain defaults (75kg * 2.2/5.0/1.0 -> 165P / 375C / 75F)
            self.assertGreater(view._current_member_tdee, 0)
            base_tdee = view._current_member_tdee
            self.assertEqual(view.txt_target_p.text(), str(int(round(75.0 * 2.2))))
            self.assertEqual(view.txt_target_c.text(), str(int(round(75.0 * 5.0))))
            self.assertEqual(view.txt_target_f.text(), str(int(round(75.0 * 1.0))))

            # Switching Goal to weight_loss updates factors from NUTRITION_GOAL_OPTIONS contract
            wl = NUTRITION_GOAL_BY_KEY["weight_loss"]
            idx_wl = view.combo_goal.findData("weight_loss")
            view.combo_goal.setCurrentIndex(idx_wl)
            self.assertEqual(view.txt_factor_p.text(), f"{wl['protein_factor']:.1f}")
            self.assertEqual(view.txt_factor_c.text(), f"{wl['carbs_factor']:.1f}")
            self.assertEqual(view.txt_factor_f.text(), f"{wl['fat_factor']:.1f}")
            self.assertEqual(view.txt_target_c.text(), str(int(round(75.0 * wl["carbs_factor"]))))

            # Manual TDEE buttons +300, +500, -300, -500 and floor clamp at 0
            view.btn_tdee_p300.click()
            self.assertEqual(view._current_member_tdee, base_tdee + 300)
            view.btn_tdee_m500.click()
            self.assertEqual(view._current_member_tdee, base_tdee - 200)
            view.txt_member_tdee.setText("100")
            view._on_manual_tdee_edited("100")
            view.btn_tdee_m500.click()
            self.assertEqual(view._current_member_tdee, 0)

            # Sync TDEE with macro energy button ("اعمال از ماکرو")
            expected_macro_kcal = int(view.txt_target_p.text()) * 4 + int(view.txt_target_c.text()) * 4 + int(view.txt_target_f.text()) * 9
            view.btn_sync_tdee.click()
            self.assertEqual(view._current_member_tdee, expected_macro_kcal)

            # Reverse calculation when trainer edits target protein grams
            view.txt_target_p.setText("150")
            view._on_target_macro_edited("protein")
            self.assertEqual(view.txt_factor_p.text(), "2.0")

            # Collapse and expand macro rings card & side rail summary pill
            view.rings_card.set_collapsed(True)
            self._pump()
            self.assertTrue(view.rings_card.is_collapsed())
            self.assertIn("نمایش", view.rings_card.btn_toggle_collapse.text())
            view.rings_card.set_collapsed(False)
            self._pump()
            self.assertFalse(view.rings_card.is_collapsed())
            self.assertIn("جمع کردن", view.rings_card.btn_toggle_collapse.text())

            view.set_side_rail_visible(False, animate=False)
            self._pump()
            self.assertTrue(view.collapsed_macro_pill.isVisible())
            view.set_side_rail_visible(True, animate=False)
            view.food_rail.set_rail_mode("rings", animate=False, emit_signal=True)
            self._pump()
            self.assertTrue(view.collapsed_macro_pill.isVisible())
            view.food_rail.set_rail_mode("food", animate=False, emit_signal=True)
            self._pump()
            self.assertTrue(view.collapsed_macro_pill.isVisible())

            view.close()
            view.deleteLater()
            self._pump()

    # ------------------------------------------------------------------
    # 3. Meal calculations, Persian/Arabic numbers, custom food & get_plan_data
    # ------------------------------------------------------------------
    def test_03_meal_amounts_calories_custom_food_and_get_plan_data(self):
        from nemov.views.nutrition_editor_view import NutritionEditorView

        member, foods = self._make_sample_env()
        with patch("nemov.views.nutrition_editor_view.MemberService.get_all_members", return_value=[member]), \
             patch("nemov.views.nutrition_editor_view.MemberService.get_member_by_id", return_value=member), \
             patch("nemov.views.nutrition_editor_view.NutritionService.get_all_plans", return_value=[]), \
             patch("nemov.views.nutrition_editor_view.NutritionService.get_all_foods", return_value=foods):
            view = NutritionEditorView()
            view.txt_title.setText("برنامه تستی کامل")
            view.set_selected_member(1)

            # Switch to all_days and populate Breakfast with chicken (2.5x) + custom food (invalid amount)
            view.setup_meal_tabs_with_data("all_days", None)
            view._prev_days_mode = "all_days"
            view.combo_days.blockSignals(True)
            view.combo_days.setCurrentIndex(view.combo_days.findData("all_days"))
            view.combo_days.blockSignals(False)

            view._days_data[0]["meals"]["breakfast"]["items"] = [
                view._item_from_food(foods[1], amount=1.0, notes="قبل تمرین"),
                {
                    "food_id": None,
                    "custom_food_name": "معجون خانگی ویژه",
                    "food_text": "معجون خانگی ویژه",
                    "amount": 1.0,
                    "unit": "واحد",
                    "notes": "",
                },
            ]
            view._refresh_views()
            tbl = view.meal_tables[0][1]
            self.assertEqual(tbl.rowCount(), 2)

            # Persian decimal "۲.۵" via compatibility proxy
            tbl.cellWidget(0, 1).setText("۲.۵")
            tbl.cellWidget(1, 1).setText("abc")
            view.update_dynamic_calories()

            view._on_meal_activated("breakfast")
            self._pump()
            expected_kcal = int(round(165 * 2.5))
            self.assertIn(f"{expected_kcal:,}", view._active_row_cards[0]._lbl_kcal.text())
            self.assertIn("0", view._active_row_cards[1]._lbl_kcal.text())

            plan_info, meals_data = view.get_plan_data()
            self.assertEqual(plan_info["title"], "برنامه تستی کامل")
            self.assertEqual(plan_info["goal"], "muscle_gain")
            self.assertGreater(plan_info["target_calories"], 0)
            self.assertEqual(len(meals_data), 6)
            breakfast_items = meals_data[0]["items"]
            self.assertEqual(len(breakfast_items), 2)
            self.assertEqual(breakfast_items[0]["food_id"], 11)
            self.assertAlmostEqual(breakfast_items[0]["amount"], 2.5)
            self.assertEqual(breakfast_items[0]["notes"], "قبل تمرین")
            self.assertIsNone(breakfast_items[1]["food_id"])
            self.assertEqual(breakfast_items[1]["custom_food_name"], "معجون خانگی ویژه")
            self.assertEqual(breakfast_items[1]["amount"], 1.0)

            view.close()
            view.deleteLater()
            self._pump()


if __name__ == "__main__":
    unittest.main()
