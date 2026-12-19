import os
import re
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

from nemov.utils.theme_manager import ThemeManager


def _hex_luminance(hex_color: str) -> float:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


class TestTableAlternateRowTheme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_all_themes_define_matching_alternate_row_qss(self):
        self.assertGreater(len(ThemeManager.PALETTES), 0)
        for key, palette in ThemeManager.PALETTES.items():
            qss = ThemeManager.generate_qss(key)
            self.assertIn(
                "QTableWidget::item:alternate",
                qss,
                f"Theme '{key}' missing QTableWidget::item:alternate rule",
            )
            m = re.search(r"alternate-background-color:\s*(#[0-9a-fA-F]{3,6})\s*;", qss)
            self.assertIsNotNone(m, f"Theme '{key}' missing alternate-background-color")
            lum = _hex_luminance(m.group(1))
            if palette.is_dark:
                self.assertLess(
                    lum,
                    0.35,
                    f"Dark theme '{key}' alternate row bg {m.group(1)} is too bright (lum={lum:.3f})",
                )
            else:
                self.assertGreater(
                    lum,
                    0.80,
                    f"Light theme '{key}' alternate row bg {m.group(1)} is too dark (lum={lum:.3f})",
                )

    def _render_and_sample_row_avg_rgb(self, theme_key: str) -> tuple[float, float]:
        with patch.object(ThemeManager, "update_svg_arrows"):
            ThemeManager.apply_theme(theme_key, app=self.app, animate=False)
        table = QTableWidget(4, 2)
        table.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        table.setHorizontalHeaderLabels(["عنوان", "مبلغ"])
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(44)
        table.setAlternatingRowColors(True)
        table.setColumnWidth(0, 220)
        table.setColumnWidth(1, 180)
        table.resize(440, 240)
        for row in range(4):
            table.setItem(row, 0, QTableWidgetItem(f"ردیف {row + 1}"))
            table.setItem(row, 1, QTableWidgetItem("1,200,000"))
        table.show()
        self.app.processEvents()

        img = table.viewport().grab().toImage()
        # Sample near left/empty edge inside row 0 and row 1 (avoiding centered text glyphs)
        def row_avg(row_idx: int) -> float:
            y = row_idx * 44 + 22
            xs = [8, 12, 16, img.width() - 12, img.width() - 16]
            vals = []
            for x in xs:
                c = img.pixelColor(x, y)
                vals.append((c.red() + c.green() + c.blue()) / 3.0)
            return sum(vals) / len(vals)

        r0 = row_avg(0)
        r1 = row_avg(1)
        table.close()
        return r0, r1

    def test_offscreen_pixel_render_dark_and_light_themes(self):
        # Dark theme: crimson_fury
        dark_r0, dark_r1 = self._render_and_sample_row_avg_rgb("crimson_fury")
        self.assertLess(dark_r0, 70.0, f"crimson_fury row 0 expected dark, got avg RGB={dark_r0:.1f}")
        self.assertLess(dark_r1, 70.0, f"crimson_fury row 1 expected dark, got avg RGB={dark_r1:.1f}")

        # First available light theme
        light_key = next((k for k, p in ThemeManager.PALETTES.items() if not p.is_dark), None)
        self.assertIsNotNone(light_key, "Expected at least one light theme in ThemeManager.PALETTES")
        light_r0, light_r1 = self._render_and_sample_row_avg_rgb(light_key)
        self.assertGreater(light_r0, 200.0, f"Light theme '{light_key}' row 0 expected light, got avg RGB={light_r0:.1f}")
        self.assertGreater(light_r1, 200.0, f"Light theme '{light_key}' row 1 expected light, got avg RGB={light_r1:.1f}")


if __name__ == "__main__":
    unittest.main()
