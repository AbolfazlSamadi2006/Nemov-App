import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton, QLabel
from PyQt6.QtCore import Qt, QTimer, QEventLoop

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestThemeCrossFade(unittest.TestCase):
    """Unit & visual-lifecycle tests for Stage 2 smooth 180ms cross-fade transition."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        from nemov.utils.theme_manager import ThemeManager
        ThemeManager.apply_theme("crimson_fury", cls.app, animate=False)

    def _pump_ms(self, ms: int = 260):
        step = 20
        for _ in range(max(1, ms // step)):
            loop = QEventLoop()
            QTimer.singleShot(step, loop.quit)
            loop.exec()
            self.app.processEvents()

    def _make_sample_window(self) -> QWidget:
        w = QWidget()
        w.resize(360, 240)
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("نمو تست انیمیشن تغییر تم"))
        lay.addWidget(QPushButton("دکمه نمونه"))
        w.show()
        self.app.processEvents()
        return w

    def test_01_distinct_theme_switch_spawns_mouse_transparent_overlay_and_cleans_up(self):
        from nemov.utils.theme_manager import ThemeManager, _ThemeCrossFadeOverlay

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        win = self._make_sample_window()

        ThemeManager.apply_theme("olympic_white", self.app, animate=True)
        overlay = getattr(win, "_theme_fade_overlay", None)
        self.assertIsNotNone(overlay)
        self.assertIsInstance(overlay, _ThemeCrossFadeOverlay)
        self.assertTrue(overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertEqual(overlay.size(), win.size())
        self.assertEqual(overlay._anim.duration(), 180)

        self._pump_ms(280)
        self.assertIsNone(getattr(win, "_theme_fade_overlay", None))
        win.close()

    def test_02_same_theme_and_animate_false_skip_overlay(self):
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        win = self._make_sample_window()

        # Same theme switch should NOT create overlay
        ThemeManager.apply_theme("crimson_fury", self.app, animate=True)
        self.assertIsNone(getattr(win, "_theme_fade_overlay", None))

        # Distinct theme with animate=False should NOT create overlay
        ThemeManager.apply_theme("royal_gold", self.app, animate=False)
        self.assertIsNone(getattr(win, "_theme_fade_overlay", None))
        win.close()

    def test_03_rapid_consecutive_switches_replace_cleanly_without_leaks(self):
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        win = self._make_sample_window()

        for key in ("olympic_white", "neon_pulse", "soft_orchid", "electric_cyan", "crimson_fury"):
            ThemeManager.apply_theme(key, self.app, animate=True)
            self._pump_ms(30)

        self._pump_ms(280)
        self.assertIsNone(getattr(win, "_theme_fade_overlay", None))
        self.assertEqual(len(win.findChildren(QLabel, "_themeCrossFadeOverlay")), 0)
        win.close()


if __name__ == "__main__":
    unittest.main()
