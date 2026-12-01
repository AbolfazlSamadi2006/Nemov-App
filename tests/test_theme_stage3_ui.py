import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFontDatabase

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestThemeStage3UI(unittest.TestCase):
    """Unit & geometry QA tests for Stage 3: Mini-UI preview cards, Segmented Filter, and Undo Banner."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))

    @classmethod
    def tearDownClass(cls):
        from nemov.utils.theme_manager import ThemeManager
        ThemeManager.apply_theme("crimson_fury", cls.app, animate=False)

    def _pump(self, rounds: int = 3):
        for _ in range(rounds):
            self.app.processEvents()

    def test_01_mini_ui_preview_renders_distinct_dark_and_light_pixmaps(self):
        from nemov.views.components.theme_card import ThemePaletteCard, PALETTES_METADATA, _MiniAppPreviewWidget

        dark_meta = next(p for p in PALETTES_METADATA if p["id"] == "crimson_fury")
        light_meta = next(p for p in PALETTES_METADATA if p["id"] == "olympic_white")

        c_dark = ThemePaletteCard(dark_meta, is_selected=True)
        c_light = ThemePaletteCard(light_meta, is_selected=False)
        c_dark.resize(230, 140)
        c_light.resize(230, 140)
        c_dark.show()
        c_light.show()
        self._pump()

        self.assertIsInstance(c_dark.mini_preview, _MiniAppPreviewWidget)
        self.assertIsInstance(c_light.mini_preview, _MiniAppPreviewWidget)
        self.assertEqual(c_dark.height(), 140)
        self.assertEqual(c_dark.mini_preview.height(), 68)

        img_d = c_dark.mini_preview.grab().toImage()
        img_l = c_light.mini_preview.grab().toImage()
        self.assertFalse(img_d.isNull())
        self.assertFalse(img_l.isNull())

        def avg_luma(img):
            total = 0.0
            cnt = 0
            for y in range(4, img.height() - 4, 4):
                for x in range(4, img.width() - 4, 4):
                    col = img.pixelColor(x, y)
                    total += 0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()
                    cnt += 1
            return total / max(1, cnt)

        self.assertLess(avg_luma(img_d), 75.0)
        self.assertGreater(avg_luma(img_l), 180.0)
        c_dark.close()
        c_light.close()

    def test_02_segmented_filter_toggles_dark_and_light_sections_cleanly(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.backup_view import BackupView

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        with patch("nemov.services.backup_service.BackupService.get_all_backups", return_value=[]), \
             patch("nemov.services.notification_service.NotificationService.get_history", return_value=[]), \
             patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={}):
            bv = BackupView()
            bv.tabs.setCurrentWidget(bv.tab_appearance)
            bv.resize(1050, 720)
            bv.show()
            self._pump()

            self.assertTrue(bv.btn_filter_all.isChecked())
            self.assertTrue(bv.dark_section_widget.isVisible())
            self.assertTrue(bv.light_section_widget.isVisible())

            bv.btn_filter_dark.click()
            self._pump()
            self.assertTrue(bv.btn_filter_dark.isChecked())
            self.assertFalse(bv.btn_filter_all.isChecked())
            self.assertTrue(bv.dark_section_widget.isVisible())
            self.assertFalse(bv.light_section_widget.isVisible())

            bv.btn_filter_light.click()
            self._pump()
            self.assertTrue(bv.btn_filter_light.isChecked())
            self.assertFalse(bv.dark_section_widget.isVisible())
            self.assertTrue(bv.light_section_widget.isVisible())

            bv.btn_filter_all.click()
            self._pump()
            self.assertTrue(bv.dark_section_widget.isVisible())
            self.assertTrue(bv.light_section_widget.isVisible())
            bv.close()

    def test_03_theme_undo_banner_shows_reverts_and_does_not_loop(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.backup_view import BackupView

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        saved_ids = []
        with patch("nemov.services.backup_service.BackupService.get_all_backups", return_value=[]), \
             patch("nemov.services.notification_service.NotificationService.get_history", return_value=[]), \
             patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={}), \
             patch("nemov.services.branding_service.BrandingService.save_selected_theme_id", side_effect=saved_ids.append):
            bv = BackupView()
            bv.tabs.setCurrentWidget(bv.tab_appearance)
            bv.resize(1050, 720)
            bv.show()
            self._pump()

            self.assertFalse(bv.theme_undo_banner.isVisible())

            bv._on_theme_card_clicked("crimson_fury")
            self._pump()
            self.assertFalse(bv.theme_undo_banner.isVisible())

            bv._on_theme_card_clicked("olympic_white")
            self._pump()
            self.assertTrue(bv.theme_undo_banner.isVisible())
            self.assertEqual(ThemeManager.get_current_theme_key(), "olympic_white")
            self.assertIn("سفید آبی", bv.lbl_theme_undo_msg.text())
            self.assertIn("قرمز", bv.btn_theme_undo.text())

            bv.btn_theme_undo.click()
            self._pump()
            self.assertEqual(ThemeManager.get_current_theme_key(), "crimson_fury")
            self.assertFalse(bv.theme_undo_banner.isVisible())
            self.assertTrue(bv.theme_cards["crimson_fury"].is_selected)
            self.assertFalse(bv.theme_cards["olympic_white"].is_selected)
            self.assertEqual(saved_ids[-1], "crimson_fury")

            bv._on_theme_card_clicked("neon_pulse")
            self._pump()
            self.assertTrue(bv.theme_undo_banner.isVisible())
            bv.btn_theme_undo_close.click()
            self._pump()
            self.assertFalse(bv.theme_undo_banner.isVisible())

            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            bv.close()


if __name__ == "__main__":
    unittest.main()
