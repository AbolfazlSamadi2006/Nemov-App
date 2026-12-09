import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089\scratch\backup_tabs_split_qa"
)


class TestBackupViewTabsSplitQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 11))

    def setUp(self):
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def _make_backup_view(self):
        from nemov.views.backup_view import BackupView

        with (
            patch("nemov.services.backup_service.BackupService.get_all_backups", return_value=[]),
            patch("nemov.services.notification_service.NotificationService.get_history", return_value=[]),
            patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={}),
        ):
            bv = BackupView()
        return bv

    def test_01_branding_and_appearance_are_separate_tabs_with_exact_widgets(self):
        bv = self._make_backup_view()
        try:
            self.assertEqual(bv.tabs.count(), 5)
            idx_branding = bv.tabs.indexOf(bv.tab_branding)
            idx_appearance = bv.tabs.indexOf(bv.tab_appearance)
            self.assertGreaterEqual(idx_branding, 0)
            self.assertGreaterEqual(idx_appearance, 0)
            self.assertNotEqual(idx_branding, idx_appearance)

            lbl_branding = bv.tabs.tabText(idx_branding)
            lbl_appearance = bv.tabs.tabText(idx_appearance)
            self.assertIn("برندینگ باشگاه", lbl_branding)
            self.assertNotIn("ظاهری", lbl_branding)
            self.assertIn("تنظیمات ظاهری", lbl_appearance)
            self.assertNotIn("برندینگ", lbl_appearance)

            # Branding widgets belong strictly to tab_branding
            for w in (
                bv.txt_club_name,
                bv.txt_club_phone,
                bv.txt_club_address,
                bv.btn_save_club_info,
                bv.lbl_logo_preview,
                bv.btn_upload_logo,
                bv.btn_reset_logo,
            ):
                self.assertTrue(bv.tab_branding.isAncestorOf(w), f"{w.objectName()} not under tab_branding")
                self.assertFalse(bv.tab_appearance.isAncestorOf(w), f"{w.objectName()} unexpectedly under tab_appearance")

            # Appearance widgets belong strictly to tab_appearance
            for w in (
                bv.theme_filter_frame,
                bv.dark_section_widget,
                bv.light_section_widget,
                *bv.theme_cards.values(),
            ):
                self.assertTrue(bv.tab_appearance.isAncestorOf(w))
                self.assertFalse(bv.tab_branding.isAncestorOf(w))

            # Scoped transparent scroll container stylesheets
            branding_container = bv.tab_branding.widget()
            appearance_container = bv.tab_appearance.widget()
            self.assertEqual(branding_container.objectName(), "branding_scroll_container")
            self.assertIn("QWidget#branding_scroll_container", branding_container.styleSheet())
            self.assertEqual(appearance_container.objectName(), "appearance_scroll_container")
            self.assertIn("QWidget#appearance_scroll_container", appearance_container.styleSheet())
        finally:
            bv.close()
            bv.deleteLater()
            self.app.processEvents()

    def test_02_tab_switching_theme_grid_reflow_and_visual_qa(self):
        from nemov.utils.theme_manager import ThemeManager

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        bv = self._make_backup_view()
        try:
            bv.resize(1200, 720)
            bv.show()
            self.app.processEvents()

            # Dark Theme - Branding Tab
            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            bv.tabs.setCurrentWidget(bv.tab_branding)
            self.app.processEvents()
            self.assertTrue(bv.txt_club_name.isVisible())
            self.assertTrue(bv.lbl_logo_preview.isVisible())
            bv.grab().save(str(QA_OUT_DIR / "dark_tab_branding.png"))

            # Dark Theme - Appearance Tab (theme filter & dark cards right at top)
            bv.tabs.setCurrentWidget(bv.tab_appearance)
            self.app.processEvents()
            self.assertEqual(bv._theme_grid_cols, 4)
            self.assertLess(bv.theme_filter_frame.mapTo(bv.tab_appearance, bv.theme_filter_frame.rect().topLeft()).y(), 180)
            bv.grab().save(str(QA_OUT_DIR / "dark_tab_appearance.png"))

            # Light Theme - Branding & Appearance Tabs
            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            bv.tabs.setCurrentWidget(bv.tab_branding)
            self.app.processEvents()
            bv.grab().save(str(QA_OUT_DIR / "light_tab_branding.png"))

            bv.tabs.setCurrentWidget(bv.tab_appearance)
            self.app.processEvents()
            self.assertEqual(bv._theme_grid_cols, 4)
            bv.grab().save(str(QA_OUT_DIR / "light_tab_appearance.png"))
        finally:
            bv.close()
            bv.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
