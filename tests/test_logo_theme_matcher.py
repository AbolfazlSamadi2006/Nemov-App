import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFontDatabase

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestLogoThemeMatcher(unittest.TestCase):
    """Stage 5 tests for dominant club logo color extraction & theme recommendation badge."""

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

    @staticmethod
    def _create_logo(tmp_dir: Path, name: str, rgb: tuple[int, int, int]) -> Path:
        p = tmp_dir / f"{name}.png"
        img = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        for y in range(16, 80):
            for x in range(16, 80):
                img.putpixel((x, y), (*rgb, 255))
        img.save(p)
        return p

    def test_01_extract_dominant_color_and_match_palettes(self):
        from nemov.utils.color_utils import extract_dominant_brand_color, find_closest_theme_for_color

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            cases = [
                ("red", (210, 25, 25), "crimson_fury", "crimson_light"),
                ("blue", (37, 99, 235), "arctic_ice", "olympic_white"),
                ("green", (16, 185, 129), "neon_pulse", "fresh_mint"),
                ("gold", (212, 175, 55), "royal_gold", "champagne_gold"),
                ("purple", (139, 92, 246), "cyber_amethyst", "soft_orchid"),
                ("cyan", (6, 182, 212), "electric_cyan", "clinical_cyan"),
                ("orange", (249, 115, 22), "solar_blaze", "solar_light"),
                ("pink", (236, 72, 153), "magenta_force", "rose_light"),
                ("gray", (120, 125, 130), "stealth_silver", "slate_light"),
            ]
            for name, rgb, exp_dark, exp_light in cases:
                logo = self._create_logo(td_path, name, rgb)
                dom = extract_dominant_brand_color(str(logo))
                self.assertIsNotNone(dom)
                self.assertEqual(find_closest_theme_for_color(dom, is_dark=True), exp_dark, f"{name} dark")
                self.assertEqual(find_closest_theme_for_color(dom, is_dark=False), exp_light, f"{name} light")

            # Edge cases: missing, empty, corrupted, transparent
            self.assertIsNone(extract_dominant_brand_color(str(td_path / "missing.png")))
            empty_f = td_path / "empty.png"
            empty_f.write_bytes(b"")
            self.assertIsNone(extract_dominant_brand_color(str(empty_f)))
            bad_f = td_path / "bad.png"
            bad_f.write_bytes(b"not an image")
            self.assertIsNone(extract_dominant_brand_color(str(bad_f)))
            trans_f = td_path / "trans.png"
            Image.new("RGBA", (32, 32), (0, 0, 0, 0)).save(trans_f)
            self.assertIsNone(extract_dominant_brand_color(str(trans_f)))

    def test_02_backup_view_shows_single_badge_for_custom_logo_and_zero_for_default(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.backup_view import BackupView

        with tempfile.TemporaryDirectory() as td:
            purple_logo = self._create_logo(Path(td), "club_purple", (139, 92, 246))

            # Case A: Default Nemov logo -> 0 badges
            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            with patch("nemov.services.backup_service.BackupService.get_all_backups", return_value=[]), \
                 patch("nemov.services.notification_service.NotificationService.get_history", return_value=[]), \
                 patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={"club_logo_path": ""}):
                bv = BackupView()
                bv.tabs.setCurrentWidget(bv.tab_appearance)
                bv.resize(1050, 720)
                bv.show()
                self._pump()
                matched = [cid for cid, c in bv.theme_cards.items() if c.is_logo_matched]
                self.assertEqual(matched, [])
                bv.close()

            # Case B: Custom purple logo in dark mode -> cyber_amethyst; switch to light -> soft_orchid
            with patch("nemov.services.backup_service.BackupService.get_all_backups", return_value=[]), \
                 patch("nemov.services.notification_service.NotificationService.get_history", return_value=[]), \
                 patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={"club_logo_path": purple_logo.name}), \
                 patch("nemov.services.branding_service.BrandingService.get_active_logo_path", return_value=str(purple_logo)):
                bv = BackupView()
                bv.tabs.setCurrentWidget(bv.tab_appearance)
                bv.resize(1050, 720)
                bv.show()
                self._pump()

                matched = [cid for cid, c in bv.theme_cards.items() if c.is_logo_matched]
                self.assertEqual(matched, ["cyber_amethyst"])
                card = bv.theme_cards["cyber_amethyst"]
                self.assertTrue(card.lbl_logo_match.isVisible())
                self.assertFalse(card.lbl_logo_match.geometry().intersects(card.lbl_subtitle.geometry()))
                self.assertGreaterEqual(card.lbl_logo_match.x(), 0)
                self.assertLessEqual(card.lbl_logo_match.x() + card.lbl_logo_match.width(), card.width())

                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self._pump()
                matched_light = [cid for cid, c in bv.theme_cards.items() if c.is_logo_matched]
                self.assertEqual(matched_light, ["soft_orchid"])
                bv.close()

            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)


if __name__ == "__main__":
    unittest.main()
