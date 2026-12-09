import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import jdatetime
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication, QPushButton

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.jalali_calendar_widget import JalaliCalendarDialog, JalaliDatePicker

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\4b6897a3-c508-4ec6-8c8a-20cd600f30a6\scratch\calendar_qa"
)


class _FixedTodayDate(jdatetime.date):
    @classmethod
    def today(cls):
        return cls(1405, 9, 17)


class TestJalaliCalendarSelectedDateQA(unittest.TestCase):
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

    def _day_button(self, dlg: JalaliCalendarDialog, day: int) -> QPushButton:
        return next(
            b
            for b in dlg.findChildren(QPushButton, "cal_day_btn")
            if b.text() == str(day)
        )

    def test_01_selected_different_from_today_highlights_selected_fill_and_today_border(self):
        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        with patch("nemov.views.components.jalali_calendar_widget.jdatetime.date", _FixedTodayDate):
            for theme_key, fname in (
                ("crimson_fury", "calendar_selected_diff_from_today_dark.png"),
                ("olympic_white", "calendar_selected_diff_from_today_light.png"),
            ):
                ThemeManager.apply_theme(theme_key, self.app, animate=False)
                self.app.processEvents()

                dlg = JalaliCalendarDialog(initial_date="1405/09/24")
                self._widgets.append(dlg)
                dlg.show()
                self.app.processEvents()

                self.assertEqual(dlg.current_year, 1405)
                self.assertEqual(dlg.current_month, 9)
                self.assertEqual(dlg.selected_date, (1405, 9, 24))
                self.assertEqual(dlg.year_combo.currentText(), "1405")
                self.assertEqual(dlg.month_combo.currentData(), 9)

                btn_sel = self._day_button(dlg, 24)
                btn_today = self._day_button(dlg, 17)
                btn_other = self._day_button(dlg, 10)

                self.assertEqual(btn_sel.property("selected"), "true")
                self.assertIsNone(btn_sel.property("today"))
                self.assertEqual(btn_today.property("today"), "true")
                self.assertIsNone(btn_today.property("selected"))
                self.assertIsNone(btn_other.property("today"))
                self.assertIsNone(btn_other.property("selected"))

                # Ensure [selected="true"] rule appears AFTER [today="true"] in QSS
                qss = dlg.styleSheet()
                self.assertGreater(
                    qss.index('QPushButton#cal_day_btn[selected="true"]'),
                    qss.index('QPushButton#cal_day_btn[today="true"]'),
                )

                dlg.grab().save(str(QA_OUT_DIR / fname))
                dlg.close()

    def test_02_selected_equals_today_uses_single_selected_fill(self):
        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        with patch("nemov.views.components.jalali_calendar_widget.jdatetime.date", _FixedTodayDate):
            dlg = JalaliCalendarDialog(initial_date="1405/09/17")
            self._widgets.append(dlg)
            dlg.show()
            self.app.processEvents()

            btn_17 = self._day_button(dlg, 17)
            self.assertEqual(btn_17.property("selected"), "true")
            self.assertEqual(btn_17.property("today"), "true")
            selected_btns = [
                b for b in dlg.findChildren(QPushButton, "cal_day_btn")
                if b.property("selected") == "true"
            ]
            self.assertEqual(len(selected_btns), 1)
            self.assertEqual(selected_btns[0].text(), "17")

            dlg.grab().save(str(QA_OUT_DIR / "calendar_selected_equals_today_dark.png"))
            dlg.close()

    def test_03_different_year_and_month_persian_and_dashed_dates(self):
        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        with patch("nemov.views.components.jalali_calendar_widget.jdatetime.date", _FixedTodayDate):
            dlg_fa = JalaliCalendarDialog(initial_date="۱۳۷۵/۰۵/۱۰")
            self._widgets.append(dlg_fa)
            dlg_fa.show()
            self.app.processEvents()

            self.assertEqual(dlg_fa.current_year, 1375)
            self.assertEqual(dlg_fa.current_month, 5)
            self.assertEqual(dlg_fa.selected_date, (1375, 5, 10))
            self.assertEqual(dlg_fa.year_combo.currentText(), "1375")
            self.assertEqual(dlg_fa.month_combo.currentText(), "مرداد")
            self.assertEqual(self._day_button(dlg_fa, 10).property("selected"), "true")
            self.assertFalse(
                any(b.property("today") == "true" for b in dlg_fa.findChildren(QPushButton, "cal_day_btn"))
            )
            dlg_fa.grab().save(str(QA_OUT_DIR / "calendar_different_year_month_dark.png"))
            dlg_fa.close()

            dlg_dash = JalaliCalendarDialog(initial_date="1404-02-15")
            self._widgets.append(dlg_dash)
            dlg_dash.show()
            self.app.processEvents()
            self.assertEqual(dlg_dash.selected_date, (1404, 2, 15))
            self.assertEqual(dlg_dash.month_combo.currentText(), "اردیبهشت")
            self.assertEqual(self._day_button(dlg_dash, 15).property("selected"), "true")
            dlg_dash.close()

    def test_04_empty_or_invalid_date_defaults_safely_to_today_and_picker_roundtrip(self):
        with patch("nemov.views.components.jalali_calendar_widget.jdatetime.date", _FixedTodayDate):
            for bad_val in ("", None, "bad-date", "1405/13/45"):
                dlg = JalaliCalendarDialog(initial_date=bad_val)
                self._widgets.append(dlg)
                dlg.show()
                self.app.processEvents()
                self.assertIsNone(dlg.selected_date)
                self.assertEqual((dlg.current_year, dlg.current_month), (1405, 9))
                self.assertEqual(self._day_button(dlg, 17).property("today"), "true")
                self.assertFalse(
                    any(b.property("selected") == "true" for b in dlg.findChildren(QPushButton, "cal_day_btn"))
                )
                dlg.close()

            # End-to-end JalaliDatePicker round-trip
            picker = JalaliDatePicker(default_today=False)
            self._widgets.append(picker)
            picker.setText("1405/09/24")
            dlg2 = JalaliCalendarDialog(picker, initial_date=picker.text())
            self._widgets.append(dlg2)
            dlg2.date_selected.connect(picker.set_date)
            dlg2.show()
            self.app.processEvents()

            self.assertEqual(dlg2.selected_date, (1405, 9, 24))
            self.assertEqual(self._day_button(dlg2, 24).property("selected"), "true")
            self._day_button(dlg2, 28).click()
            self.app.processEvents()
            self.assertEqual(picker.text(), "1405/09/28")

            # Reopening picker's calendar starts on 1405/09/28
            dlg3 = JalaliCalendarDialog(picker, initial_date=picker.text())
            self._widgets.append(dlg3)
            self.assertEqual(dlg3.selected_date, (1405, 9, 28))
            self.assertEqual(self._day_button(dlg3, 28).property("selected"), "true")
            dlg3.close()


if __name__ == "__main__":
    unittest.main()
