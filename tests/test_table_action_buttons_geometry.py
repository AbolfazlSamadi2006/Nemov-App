"""Geometry & clipping regression tests for table action buttons across all management views."""

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QPushButton

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.database.connection import init_db
from nemov.utils.theme_manager import ThemeManager
from nemov.views.food_library_dialog import FoodLibraryDialog
from nemov.views.accounting_view import AccountingView
from nemov.views.food_library_view import FoodLibraryView
from nemov.views.member_list_view import MemberListView
from nemov.views.templates_manager_view import TemplatesManagerView


class TestTableActionButtonsGeometry(unittest.TestCase):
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
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def _assert_action_cell_unclipped(self, label: str, table, col_idx: int):
        self.assertGreater(table.rowCount(), 0, f"{label} expected at least 1 row")
        cw = table.cellWidget(0, col_idx)
        self.assertIsNotNone(cw, f"{label} missing action cellWidget")

        sh = cw.sizeHint()
        self.assertLessEqual(
            sh.width(),
            cw.width(),
            f"{label}: cellWidget width {cw.width()} too narrow for sizeHint {sh.width()}",
        )
        self.assertLessEqual(
            sh.height(),
            cw.height(),
            f"{label}: cellWidget height {cw.height()} too short for sizeHint {sh.height()}",
        )

        btns = [c for c in cw.findChildren(QPushButton)]
        self.assertGreater(len(btns), 0, f"{label} expected QPushButtons in action cell")
        for btn in btns:
            self.assertLessEqual(
                btn.height(),
                30,
                f"{label} button '{btn.text()}' inflated by QSS to {btn.height()}px",
            )
            self.assertGreaterEqual(
                btn.y(),
                2,
                f"{label} button '{btn.text()}' clipped at top (y={btn.y()})",
            )
            self.assertLessEqual(
                btn.y() + btn.height(),
                cw.height() - 2,
                f"{label} button '{btn.text()}' clipped at bottom ({btn.y()}+{btn.height()} > {cw.height()}-2)",
            )
            self.assertGreaterEqual(
                btn.x(),
                2,
                f"{label} button '{btn.text()}' clipped at left (x={btn.x()})",
            )
            self.assertLessEqual(
                btn.x() + btn.width(),
                cw.width() - 2,
                f"{label} button '{btn.text()}' clipped at right ({btn.x()}+{btn.width()} > {cw.width()}-2)",
            )

    def test_01_food_library_action_buttons_unclipped(self):
        v = FoodLibraryView()
        self._widgets.append(v)
        v.resize(1200, 600)
        v.show()
        self.app.processEvents()
        self._assert_action_cell_unclipped("FoodLibraryView", v.table, 9)

    def test_02_member_list_action_buttons_unclipped(self):
        v = MemberListView()
        self._widgets.append(v)
        v.resize(1200, 600)
        v.show()
        self.app.processEvents()
        self._assert_action_cell_unclipped("MemberListView", v.table, 7)

    def test_03_templates_manager_workout_and_nutrition_buttons_unclipped(self):
        tm = TemplatesManagerView()
        self._widgets.append(tm)
        tm.resize(1200, 600)
        tm.show()
        self.app.processEvents()
        self._assert_action_cell_unclipped("TemplatesManagerView.workouts", tm.table_workouts, 8)

        tm.tabs.setCurrentIndex(1)
        self.app.processEvents()
        self._assert_action_cell_unclipped("TemplatesManagerView.nutrition", tm.table_nutrition, 8)

    def test_04_food_library_dialog_action_button_fits_row_and_column(self):
        dlg = FoodLibraryDialog()
        self._widgets.append(dlg)
        dlg.show()
        self.app.processEvents()
        self.assertGreater(dlg.table.rowCount(), 0)
        self.assertGreaterEqual(dlg.table.rowHeight(0), 48)
        self.assertGreaterEqual(dlg.table.columnWidth(7), 108)
        btn = dlg.table.cellWidget(0, 7)
        self.assertIsInstance(btn, QPushButton)
        self.assertLessEqual(btn.height(), 30)

    def test_05_accounting_action_buttons_unclipped(self):
        v = AccountingView()
        self._widgets.append(v)
        v.resize(1200, 600)
        v.show()
        self.app.processEvents()
        if v.table.rowCount() > 0:
            self._assert_action_cell_unclipped("AccountingView", v.table, 8)
        else:
            self.assertGreaterEqual(v.table.columnWidth(8), 158)


if __name__ == "__main__":
    unittest.main()
