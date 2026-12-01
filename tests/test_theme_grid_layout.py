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


class TestThemeGridLayout(unittest.TestCase):
    """Unit & geometry QA tests for Stage 1 theme palette grid layout consistency."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))

    def _pump(self, rounds: int = 3):
        for _ in range(rounds):
            self.app.processEvents()

    def _make_backup_view(self):
        from nemov.views.backup_view import BackupView
        return BackupView()

    @staticmethod
    def _grid_positions(grid, cards):
        positions = {}
        for idx in range(grid.count()):
            item = grid.itemAt(idx)
            if item and item.widget() in cards:
                r, c, _rs, _cs = grid.getItemPosition(idx)
                positions[item.widget().theme_id] = (r, c)
        return positions

    @staticmethod
    def _assert_no_overlap_or_clipping(test_case, container_w: int, cards):
        geoms = [(c.theme_id, c.geometry()) for c in cards if c.isVisible()]
        test_case.assertEqual(len(geoms), len(cards))
        for tid, g in geoms:
            test_case.assertGreaterEqual(g.x(), 0, f"{tid} clipped on left: {g}")
            test_case.assertLessEqual(
                g.x() + g.width(),
                container_w + 2,
                f"{tid} clipped on right ({g.x() + g.width()} > {container_w})",
            )
            test_case.assertEqual(g.height(), 105, f"{tid} unexpected height {g.height()}")
        for i in range(len(geoms)):
            tid_a, ga = geoms[i]
            for j in range(i + 1, len(geoms)):
                tid_b, gb = geoms[j]
                test_case.assertFalse(
                    ga.intersects(gb),
                    f"Cards {tid_a} ({ga}) and {tid_b} ({gb}) overlap",
                )

    def test_01_dark_to_light_navigation_preserves_4_column_order_from_hidden_tab(self):
        """Reproduces hidden-tab open -> switch to appearance -> switch to light -> leave & return."""
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.components.theme_card import PALETTES_METADATA

        ThemeManager.apply_theme("crimson_fury", self.app)

        with patch("nemov.services.backup_service.BackupService.get_all_backups", return_value=[]), \
             patch("nemov.services.notification_service.NotificationService.get_history", return_value=[]), \
             patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={}), \
             patch("nemov.services.branding_service.BrandingService.save_selected_theme_id"):
            bv = self._make_backup_view()
            bv.resize(1050, 680)
            # Open on Tab 0 (tab_appearance is initially hidden)
            bv.tabs.setCurrentIndex(0)
            bv.show()
            self._pump()

            self.assertEqual(bv._theme_grid_cols, 4)

            # Switch to Appearance tab -> must remain 4 cols with deterministic PALETTES_METADATA order
            bv.tabs.setCurrentWidget(bv.tab_appearance)
            self._pump()
            self.assertEqual(bv._theme_grid_cols, 4)

            dark_expected = {
                p["id"]: (idx // 4, idx % 4)
                for idx, p in enumerate([m for m in PALETTES_METADATA if m.get("is_dark", True)])
            }
            light_expected = {
                p["id"]: (idx // 4, idx % 4)
                for idx, p in enumerate([m for m in PALETTES_METADATA if not m.get("is_dark", True)])
            }

            self.assertEqual(self._grid_positions(bv.grid_dark, bv._dark_cards), dark_expected)
            self.assertEqual(self._grid_positions(bv.grid_light, bv._light_cards), light_expected)

            # Click Light theme (olympic_white), navigate away (hide), and return (show)
            bv._on_theme_card_clicked("olympic_white")
            self._pump()
            bv.hide()
            self._pump()
            bv.show()
            self._pump()

            self.assertEqual(bv._theme_grid_cols, 4)
            self.assertEqual(self._grid_positions(bv.grid_dark, bv._dark_cards), dark_expected)
            self.assertEqual(self._grid_positions(bv.grid_light, bv._light_cards), light_expected)

            # Restore default dark theme cleanly
            ThemeManager.apply_theme("crimson_fury", self.app)
            bv.close()

    def test_02_responsive_breakpoints_and_ghost_column_stretch_reset(self):
        """Tests narrow, laptop, and 2K widths plus shrinking back without ghost stretches."""
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", self.app)
        with patch("nemov.services.backup_service.BackupService.get_all_backups", return_value=[]), \
             patch("nemov.services.notification_service.NotificationService.get_history", return_value=[]), \
             patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={}):
            bv = self._make_backup_view()
            bv.tabs.setCurrentWidget(bv.tab_appearance)
            bv.resize(2330, 1400)
            bv.show()
            self._pump()
            self.assertEqual(bv._theme_grid_cols, 6)

            for w, h, expected_min, expected_max in (
                (1050, 680, 4, 4),
                (1136, 720, 4, 4),
                (650, 600, 2, 3),
                (1050, 680, 4, 4),
            ):
                bv.resize(w, h)
                self._pump()
                self.assertGreaterEqual(bv._theme_grid_cols, expected_min)
                self.assertLessEqual(bv._theme_grid_cols, expected_max)
                for grid, cards in ((bv.grid_dark, bv._dark_cards), (bv.grid_light, bv._light_cards)):
                    row_cols = min(bv._theme_grid_cols, len(cards)) if bv._theme_grid_cols > 4 else bv._theme_grid_cols
                    for c in range(8):
                        expected_stretch = 1 if c < row_cols else 0
                        self.assertEqual(
                            grid.columnStretch(c),
                            expected_stretch,
                            f"Width {w}: unexpected columnStretch({c})={grid.columnStretch(c)}",
                        )
            bv.close()

    def test_03_geometry_no_overlap_no_clipping_and_rtl_order_dark_and_light(self):
        """Verifies geometry integrity, zero overlap, zero clipping, and consistent RTL order in Dark & Light."""
        from nemov.utils.theme_manager import ThemeManager

        with patch("nemov.services.backup_service.BackupService.get_all_backups", return_value=[]), \
             patch("nemov.services.notification_service.NotificationService.get_history", return_value=[]), \
             patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={}):
            for theme_id in ("crimson_fury", "olympic_white"):
                ThemeManager.apply_theme(theme_id, self.app)
                bv = self._make_backup_view()
                bv.tabs.setCurrentWidget(bv.tab_appearance)
                bv.resize(1050, 680)
                bv.show()
                self._pump()

                container_w = bv.tab_appearance.widget().width()
                self._assert_no_overlap_or_clipping(self, container_w, bv._dark_cards)
                self._assert_no_overlap_or_clipping(self, container_w, bv._light_cards)

                # Verify RTL horizontal order in Row 0 (card 0 rightmost -> descending x)
                row0_xs = [c.geometry().x() for c in bv._dark_cards[:4]]
                self.assertEqual(row0_xs, sorted(row0_xs, reverse=True), f"RTL order broken in {theme_id}: {row0_xs}")
                # Verify Row 0 cards share identical Y coordinate
                row0_ys = {c.geometry().y() for c in bv._dark_cards[:4]}
                self.assertEqual(len(row0_ys), 1, f"Row 0 Y alignment drifted in {theme_id}: {row0_ys}")

                bv.close()

            ThemeManager.apply_theme("crimson_fury", self.app)


if __name__ == "__main__":
    unittest.main()
