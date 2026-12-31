"""Performance, delegate interaction, caching, debounce, and scale tests for FoodLibraryView & WorkoutLibraryView."""

import atexit
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEMOV_TEST_ISOLATE_DRAFTS", "1")

_OWN_TMP_DIR = None
if not os.environ.get("NEMOV_TEST_DB_PATH"):
    _OWN_TMP_DIR = tempfile.mkdtemp(prefix="nemov_lib_perf_test_")
    os.environ["NEMOV_TEST_DB_PATH"] = os.path.join(_OWN_TMP_DIR, "test.db")
    atexit.register(lambda: shutil.rmtree(_OWN_TMP_DIR, ignore_errors=True))

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QFont, QFontDatabase, QMouseEvent
from PyQt6.QtWidgets import QApplication, QMessageBox, QStyleOptionViewItem

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.database.connection import get_session, init_db
from nemov.models.database_models import FoodItem
from nemov.services.nutrition_service import NutritionService
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.table_delegates import CenteredCheckboxDelegate
from nemov.views.food_library_view import FoodLibraryView, FoodOperationsDelegate
from nemov.views.workout_library_view import WorkoutLibraryView


def _make_mouse_event(ev_type: QEvent.Type, pt: QPointF) -> QMouseEvent:
    return QMouseEvent(
        ev_type,
        pt,
        pt,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _make_foods(count: int):
    cats = ["rice", "meat", "legumes", "dairy", "fruits", "nuts", "supplements", "beverages"]
    return [
        SimpleNamespace(
            id=i + 1,
            name_fa=(f"Chicken Breast {i + 1}" if i % 5 == 0 else f"ماده غذایی تست {i + 1}"),
            category=cats[i % len(cats)],
            unit="۱۰۰ گرم",
            calories=120 + (i % 300),
            protein_g=15 + (i % 25),
            carbs_g=10 + (i % 40),
            fat_g=3 + (i % 15),
        )
        for i in range(count)
    ]


def _make_exercises(count: int):
    muscles = ["chest", "legs", "back", "shoulders", "arms", "abs"]
    equips = ["barbell", "dumbbell", "machine", "cable", "bodyweight"]
    return [
        SimpleNamespace(
            id=i + 1,
            name_fa=(f"Bench Press {i + 1}" if i % 7 == 0 else f"حرکت تمرینی تست {i + 1}"),
            primary_muscle=muscles[i % len(muscles)],
            equipment=equips[i % len(equips)],
            contraindications="-",
            description="توضیح کوتاه اجرای صحیح حرکت تمرینی",
            is_corrective=(i % 11 == 0),
            video_cloud_url=None,
            media_path=None,
            media_type=None,
            video_url=None,
            updated_at=None,
        )
        for i in range(count)
    ]


class TestLibraryViewsPerformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 11))

    def setUp(self):
        self._widgets = []
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def tearDown(self):
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets = []
        self.app.processEvents()

    def _clear_foods_table(self):
        session = get_session()
        try:
            session.query(FoodItem).delete()
            session.commit()
        finally:
            session.close()

    def _pump_ms(self, ms: int):
        from PyQt6.QtCore import QElapsedTimer
        t = QElapsedTimer()
        t.start()
        while t.elapsed() < ms:
            self.app.processEvents()

    def test_01_food_cache_hit_and_version_invalidation(self):
        self._clear_foods_table()
        v_start = NutritionService._foods_version

        created = NutritionService.create_food({
            "name_fa": "برنج قهوه‌ای تست",
            "category": "rice",
            "unit": "۱۰۰ گرم",
            "calories": 111.0,
            "protein_g": 2.6,
            "carbs_g": 23.0,
            "fat_g": 0.9,
        })
        self.assertEqual(NutritionService._foods_version, v_start + 1)

        orig_get = NutritionService.get_all_foods
        call_count = {"n": 0}

        def spy_get(*args, **kwargs):
            call_count["n"] += 1
            return orig_get(*args, **kwargs)

        with patch.object(NutritionService, "get_all_foods", side_effect=spy_get):
            view = FoodLibraryView()
            self._widgets.append(view)
            view.resize(1280, 760)
            view.show()
            self.app.processEvents()
            self.assertEqual(call_count["n"], 1)

            # Revisit / double load_foods() should hit cache (no extra DB call)
            view.load_foods()
            view.load_foods()
            self.assertEqual(call_count["n"], 1)

            # update_food bumps _foods_version -> next load_foods() re-queries
            NutritionService.update_food(created.id, {"name_fa": "برنج قهوه‌ای ویرایش‌شده"})
            self.assertEqual(NutritionService._foods_version, v_start + 2)
            view.load_foods()
            self.assertEqual(call_count["n"], 2)
            self.assertEqual(view.table.item(0, 2).text(), "برنج قهوه‌ای ویرایش‌شده")

            # delete_food bumps _foods_version -> next load_foods() re-queries and clears table
            NutritionService.delete_food(created.id)
            self.assertEqual(NutritionService._foods_version, v_start + 3)
            view.load_foods()
            self.assertEqual(call_count["n"], 3)
            self.assertEqual(view.table.rowCount(), 0)

    def test_02_food_search_debounce_persian_english_empty(self):
        self._clear_foods_table()
        NutritionService.create_food({
            "name_fa": "سینه مرغ گریل",
            "category": "meat",
            "unit": "۱۰۰ گرم",
            "calories": 165.0,
            "protein_g": 31.0,
            "carbs_g": 0.0,
            "fat_g": 3.6,
        })
        NutritionService.create_food({
            "name_fa": "Whey Isolate Vanilla",
            "category": "supplements",
            "unit": "۱ اسکوپ",
            "calories": 120.0,
            "protein_g": 27.0,
            "carbs_g": 1.0,
            "fat_g": 0.5,
        })

        orig_get = NutritionService.get_all_foods
        call_count = {"n": 0}

        def spy_get(*args, **kwargs):
            call_count["n"] += 1
            return orig_get(*args, **kwargs)

        with patch.object(NutritionService, "get_all_foods", side_effect=spy_get):
            view = FoodLibraryView()
            self._widgets.append(view)
            view.resize(1280, 760)
            view.show()
            self.app.processEvents()
            self.assertEqual(view.table.rowCount(), 2)
            self.assertEqual(call_count["n"], 1)

            # Typing triggers 180ms single-shot debounce, NOT synchronous query
            self.assertEqual(view._search_timer.interval(), 180)
            self.assertTrue(view._search_timer.isSingleShot())
            view.txt_search.setText("سینه")
            self.assertTrue(view._search_timer.isActive())
            self.assertEqual(call_count["n"], 1)

            self._pump_ms(260)
            self.assertFalse(view._search_timer.isActive())
            self.assertEqual(call_count["n"], 2)
            self.assertEqual(view.table.rowCount(), 1)
            self.assertIn("سینه مرغ", view.table.item(0, 2).text())

            # English search
            view.txt_search.setText("Whey")
            self.assertEqual(call_count["n"], 2)
            self._pump_ms(260)
            self.assertEqual(call_count["n"], 3)
            self.assertEqual(view.table.rowCount(), 1)
            self.assertIn("Whey", view.table.item(0, 2).text())

            # Empty / non-matching search
            view.txt_search.setText("نتیجه‌ای‌ندارد_xyz")
            self._pump_ms(260)
            self.assertEqual(view.table.rowCount(), 0)
            self.assertFalse(view.btn_bulk_delete.isEnabled())

    def test_03_food_select_all_delegate_clicks_and_bulk_delete_undo(self):
        self._clear_foods_table()
        for name in ("املت", "عدسی", "ماست ایسلندی"):
            NutritionService.create_food({
                "name_fa": name,
                "category": "meat",
                "unit": "۱۰۰ گرم",
                "calories": 150.0,
                "protein_g": 12.0,
                "carbs_g": 10.0,
                "fat_g": 6.0,
            })

        view = FoodLibraryView()
        self._widgets.append(view)
        view.resize(1280, 760)
        view.show()
        self.app.processEvents()
        self.assertEqual(view.table.rowCount(), 3)

        # Select-all / deselect-all
        view.chk_select_all.setChecked(True)
        self.app.processEvents()
        self.assertEqual(len(view.get_selected_food_ids()), 3)
        self.assertTrue(view.btn_bulk_delete.isEnabled())
        self.assertIn("۳", view.btn_bulk_delete.text())

        view.chk_select_all.setChecked(False)
        self.app.processEvents()
        self.assertEqual(view.get_selected_food_ids(), [])
        self.assertFalse(view.btn_bulk_delete.isEnabled())

        # Checkbox delegate click via editorEvent (check then uncheck)
        chk_del = view.table.itemDelegateForColumn(0)
        self.assertIsInstance(chk_del, CenteredCheckboxDelegate)
        idx0 = view.table.model().index(0, 0)
        opt0 = QStyleOptionViewItem()
        opt0.rect = view.table.visualRect(idx0)
        opt0.widget = view.table
        hit_pt = QPointF(chk_del._get_hit_rect(opt0.rect).center())
        self.assertTrue(chk_del.editorEvent(_make_mouse_event(QEvent.Type.MouseButtonRelease, hit_pt), view.table.model(), opt0, idx0))
        self.assertTrue(view.is_row_checked(0))
        self.assertEqual(len(view.get_selected_food_ids()), 1)

        self.assertTrue(chk_del.editorEvent(_make_mouse_event(QEvent.Type.MouseButtonRelease, hit_pt), view.table.model(), opt0, idx0))
        self.assertFalse(view.is_row_checked(0))
        self.assertEqual(len(view.get_selected_food_ids()), 0)

        # Operations delegate click: Edit and Delete buttons
        ops_del = view.table.itemDelegateForColumn(9)
        self.assertIsInstance(ops_del, FoodOperationsDelegate)
        idx_ops = view.table.model().index(1, 9)
        opt_ops = QStyleOptionViewItem()
        opt_ops.rect = view.table.visualRect(idx_ops)
        opt_ops.widget = view.table
        edit_rect, del_rect = ops_del._get_button_rects(opt_ops.rect)

        with patch.object(view, "open_edit_dialog") as mock_edit, \
             patch.object(view, "delete_food") as mock_del:
            self.assertTrue(ops_del.editorEvent(
                _make_mouse_event(QEvent.Type.MouseButtonRelease, QPointF(edit_rect.center())),
                view.table.model(), opt_ops, idx_ops,
            ))
            mock_edit.assert_called_once()

            self.assertTrue(ops_del.editorEvent(
                _make_mouse_event(QEvent.Type.MouseButtonRelease, QPointF(del_rect.center())),
                view.table.model(), opt_ops, idx_ops,
            ))
            mock_del.assert_called_once()

        # Bulk delete -> Undo restore -> Bulk delete -> Commit
        view.set_row_checked(0, True)
        view.set_row_checked(2, True)
        self.assertEqual(len(view.get_selected_food_ids()), 2)

        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
             patch.object(QMessageBox, "information"):
            view.bulk_delete_foods()
            self.assertEqual(sum(1 for r in range(3) if view.table.isRowHidden(r)), 2)

            view.undo_banner.trigger_undo()
            self.app.processEvents()
            self.assertEqual(len(NutritionService.get_all_foods()), 3)
            self.assertEqual(sum(1 for r in range(3) if view.table.isRowHidden(r)), 0)

            view.set_row_checked(0, True)
            view.set_row_checked(2, True)
            view.bulk_delete_foods()
            view.undo_banner.commit_now()
            self.app.processEvents()
            self.assertEqual(len(NutritionService.get_all_foods()), 1)
            self.assertEqual(view.table.rowCount(), 1)

    def test_04_scale_377_foods_and_1128_exercises_zero_cell_widgets(self):
        foods = _make_foods(377)
        with patch("nemov.views.food_library_view.NutritionService.get_all_foods", return_value=foods):
            fv = FoodLibraryView()
            self._widgets.append(fv)
            fv.resize(1280, 760)
            fv.show()
            self.app.processEvents()
            self.assertEqual(fv.table.rowCount(), 377)
            for r in range(377):
                self.assertIsNone(fv.table.cellWidget(r, 0))
                self.assertIsNone(fv.table.cellWidget(r, 9))

            fv.chk_select_all.setChecked(True)
            self.assertEqual(len(fv.get_selected_food_ids()), 377)
            fv.chk_select_all.setChecked(False)
            self.assertEqual(fv.get_selected_food_ids(), [])

        exercises = _make_exercises(1128)
        with patch("nemov.views.workout_library_view.WorkoutService.get_all_exercises", return_value=exercises), \
             patch("nemov.services.cloud_sync_service.get_pending_sync_count", return_value=0):
            wv = WorkoutLibraryView()
            self._widgets.append(wv)
            wv.resize(1280, 760)
            wv.show()
            self.app.processEvents()
            self.assertEqual(wv.table.rowCount(), 1128)
            for r in range(1128):
                self.assertIsNone(wv.table.cellWidget(r, 0))
                self.assertIsNone(wv.table.cellWidget(r, 7))

            wv.chk_select_all.setChecked(True)
            self.assertEqual(len(wv.get_selected_exercise_ids()), 1128)
            wv.chk_select_all.setChecked(False)
            self.assertEqual(wv.get_selected_exercise_ids(), [])

            # Delegate click test on WorkoutLibraryView col 0
            w_del = wv.table.itemDelegateForColumn(0)
            self.assertIsInstance(w_del, CenteredCheckboxDelegate)
            idx0 = wv.table.model().index(0, 0)
            opt = QStyleOptionViewItem()
            opt.rect = wv.table.visualRect(idx0)
            opt.widget = wv.table
            pt = QPointF(w_del._get_hit_rect(opt.rect).center())
            self.assertTrue(w_del.editorEvent(_make_mouse_event(QEvent.Type.MouseButtonRelease, pt), wv.table.model(), opt, idx0))
            self.assertTrue(wv.is_row_checked(0))
            self.assertEqual(wv.get_selected_exercise_ids(), [1])


if __name__ == "__main__":
    unittest.main()
