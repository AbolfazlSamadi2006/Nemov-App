"""Unit & PyQt6 visual QA tests for unnumbered MemberFormDialog tabs and balanced archive status column."""

import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QFontDatabase, QFontMetrics
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from nemov.utils.theme_manager import ThemeManager
from nemov.views.member_detail_view import MemberDetailView
from nemov.views.member_form_dialog import MemberFormDialog


ROOT_DIR = Path(__file__).resolve().parent.parent
ARTIFACT_DIR = Path(r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089")


class ArchiveStatusAndFormTabsTest(unittest.TestCase):
    """Verifies MemberFormDialog tab labels have no numbering and MemberDetailView status column never elides."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            ROOT_DIR / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            ROOT_DIR / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
            ROOT_DIR / "nemov_license_server" / "app" / "static" / "Vazirmatn-Regular.ttf",
        ):
            if fp.exists():
                fid = QFontDatabase.addApplicationFont(str(fp))
                if fid >= 0:
                    fams = QFontDatabase.applicationFontFamilies(fid)
                    if fams:
                        cls.app.setFont(QFont(fams[0], 10))
                        break

    def setUp(self):
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def test_01_member_form_tabs_have_no_numeric_prefixes(self):
        with (
            patch("nemov.services.draft_service.DraftService.list_drafts", return_value=[]),
            patch("nemov.services.draft_service.DraftService.save_draft"),
            patch("nemov.services.draft_service.DraftService.delete_draft"),
        ):
            dlg = MemberFormDialog()
            try:
                dlg.resize(900, 620)
                dlg.show()
                QTest.qWait(30)
                self.app.processEvents()

                self.assertEqual(dlg.btn_tab_quick.text(), "ثبت سریع و عضویت")
                self.assertEqual(dlg.btn_tab_details.text(), "مشخصات بدنی، بیمه و یادداشت")
                self.assertNotIn("۱", dlg.btn_tab_quick.text())
                self.assertNotIn("1", dlg.btn_tab_quick.text())
                self.assertNotIn("۲", dlg.btn_tab_details.text())
                self.assertNotIn("2", dlg.btn_tab_details.text())

                if ARTIFACT_DIR.exists():
                    dlg.tab_bar_frame.grab().save(str(ARTIFACT_DIR / "qa_form_tabs_clean.png"))
            finally:
                dlg.close()
                dlg.deleteLater()

    def test_02_workout_and_nutrition_archive_status_columns_fit_longest_text_and_preserve_title(self):
        mock_member = SimpleNamespace(
            id=5,
            full_name="علی تستی",
            first_name="علی",
            last_name="تستی",
            phone="09114444333",
            gender="male",
            birth_date_shamsi="1375/05/05",
            registration_date_shamsi="1405/09/01",
            insurance_date_shamsi="",
            tuition_fee=1200000,
            height_cm=180.0,
            initial_weight_kg=80.0,
            activity_level="moderately_active",
            membership_expire_shamsi="1405/10/17",
            photo_path=None,
        )
        mock_workouts = [
            SimpleNamespace(
                id=101,
                assigned_date_shamsi="1405/09/18",
                is_active=True,
                plan=SimpleNamespace(
                    id=11,
                    title="برنامه حجمی پیشرفته ۴ روزه",
                    goal="hypertrophy",
                    days_per_week=4,
                    training_level="advanced",
                ),
            ),
            SimpleNamespace(
                id=102,
                assigned_date_shamsi="1405/08/10",
                is_active=False,
                plan=SimpleNamespace(
                    id=12,
                    title="برنامه چربی‌سوزی دوره قبل",
                    goal="fat_loss",
                    days_per_week=3,
                    training_level="intermediate",
                ),
            ),
        ]
        mock_nutritions = [
            SimpleNamespace(
                id=201,
                assigned_date_shamsi="1405/09/18",
                is_active=True,
                plan=SimpleNamespace(
                    id=21,
                    title="رژیم عضله‌سازی پاک و پرپروتئین",
                    goal="muscle_gain",
                    target_calories=2900,
                    target_protein=185,
                    target_carbs=340,
                    target_fat=75,
                ),
            ),
            SimpleNamespace(
                id=202,
                assigned_date_shamsi="1405/08/10",
                is_active=False,
                plan=SimpleNamespace(
                    id=22,
                    title="رژیم کات فصل تابستان",
                    goal="weight_loss",
                    target_calories=2100,
                    target_protein=160,
                    target_carbs=190,
                    target_fat=55,
                ),
            ),
        ]

        with (
            patch("nemov.views.member_detail_view.MemberService.get_member_by_id", return_value=mock_member),
            patch("nemov.views.member_detail_view.WorkoutService.get_member_assignments", return_value=mock_workouts),
            patch("nemov.views.member_detail_view.NutritionService.get_member_assignments", return_value=mock_nutritions),
        ):
            view = MemberDetailView(member_id=5)
            try:
                view.resize(1160, 720)
                view.show()

                for tab_idx, tbl, title_min, screenshot_name in (
                    (2, view.table_workout, 155, "qa_workout_archive_status_col.png"),
                    (3, view.table_nutrition, 130, "qa_nutrition_archive_status_col.png"),
                ):
                    view.tabs.setCurrentIndex(tab_idx)
                    QTest.qWait(40)
                    self.app.processEvents()

                    status_w = tbl.columnWidth(7)
                    date_w = tbl.columnWidth(6)
                    title_w = tbl.columnWidth(2)
                    self.assertGreaterEqual(date_w, 104, f"Date column too narrow: {date_w}")
                    self.assertGreaterEqual(status_w, 126)
                    self.assertLessEqual(status_w, 138)
                    self.assertGreaterEqual(title_w, title_min, f"Title column too narrow: {title_w}")
                    if tab_idx == 2:
                        goal_w = tbl.columnWidth(3)
                        self.assertGreaterEqual(goal_w, 155, f"Workout goal column too narrow: {goal_w}")

                    fm = QFontMetrics(tbl.font())
                    date_elided = fm.elidedText("1405/09/15", Qt.TextElideMode.ElideRight, date_w - 16)
                    self.assertEqual(date_elided, "1405/09/15", f"Date elided ({date_elided!r}) at width={date_w}")
                    if tab_idx == 3:
                        goal_col_w = tbl.columnWidth(3)
                        self.assertEqual(tbl.item(0, 3).text(), "عضله‌سازی")
                        self.assertEqual(tbl.item(1, 3).text(), "کاهش وزن")
                        for g_txt in ("عضله‌سازی", "کاهش وزن", "افزایش وزن", "تثبیت وزن"):
                            self.assertEqual(
                                fm.elidedText(g_txt, Qt.TextElideMode.ElideRight, goal_col_w - 16),
                                g_txt,
                                f"Nutrition goal elided at width={goal_col_w}: {g_txt}",
                            )
                    for txt in ("🟢 فعال (جاری)", "⚪ بایگانی (سابق)"):
                        elided = fm.elidedText(txt, Qt.TextElideMode.ElideRight, status_w - 22)
                        self.assertEqual(elided, txt, f"Status text elided ({elided!r}) at width={status_w}")

                    if ARTIFACT_DIR.exists():
                        tbl.grab().save(str(ARTIFACT_DIR / screenshot_name))

                # On wide desktop viewport, workout goal column stretches to fit full label
                view.tabs.setCurrentIndex(2)
                view.resize(1500, 720)
                QTest.qWait(40)
                self.app.processEvents()
                wide_goal_w = view.table_workout.columnWidth(3)
                self.assertGreaterEqual(wide_goal_w, 220, f"Wide workout goal column too narrow: {wide_goal_w}")
            finally:
                view.close()
                view.deleteLater()


if __name__ == "__main__":
    unittest.main()
