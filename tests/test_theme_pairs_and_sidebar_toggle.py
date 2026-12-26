import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtCore import Qt, QPoint, QTimer, QEventLoop

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestThemePairsAndSidebarToggle(unittest.TestCase):
    """Stage 4 unit, WCAG contrast, pair-memory, and sidebar Day/Night toggle QA tests."""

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

    def _pump_ms(self, ms: int = 240):
        step = 20
        for _ in range(max(1, ms // step)):
            loop = QEventLoop()
            QTimer.singleShot(step, loop.quit)
            loop.exec()
            self.app.processEvents()

    def test_01_all_22_palettes_and_wcag_aa_contrast(self):
        """Audits all 22 palettes (12 Dark + 10 Light) for strict WCAG AA contrast."""
        from nemov.utils.theme_manager import ThemeManager
        from nemov.utils.color_utils import contrast_ratio
        from nemov.views.components.theme_card import PALETTES_METADATA
        from nemov.services.branding_service import LIGHT_PALETTES

        dark_keys = [k for k, p in ThemeManager.PALETTES.items() if p.is_dark]
        light_keys = [k for k, p in ThemeManager.PALETTES.items() if not p.is_dark]

        self.assertEqual(len(dark_keys), 12)
        self.assertEqual(len(light_keys), 10)
        self.assertEqual(set(light_keys), LIGHT_PALETTES)
        self.assertEqual([m["id"] for m in PALETTES_METADATA], list(ThemeManager.PALETTES.keys()))
        self.assertEqual(set(ThemeManager.DEFAULT_DARK_TO_LIGHT_PAIR.keys()), set(dark_keys))
        self.assertEqual(set(ThemeManager.DEFAULT_LIGHT_TO_DARK_PAIR.keys()), set(light_keys))

        for key, pal in ThemeManager.PALETTES.items():
            # Primary text vs primary background must meet WCAG AA normal text (>= 7.0)
            self.assertGreaterEqual(contrast_ratio(pal.text_primary, pal.bg_base), 7.0, f"{key} text_primary/bg_base")
            self.assertGreaterEqual(contrast_ratio(pal.text_primary, pal.bg_card), 7.0, f"{key} text_primary/bg_card")
            self.assertGreaterEqual(contrast_ratio(pal.text_secondary, pal.bg_card), 4.5, f"{key} text_secondary/bg_card")
            if not pal.is_dark:
                # All light theme primary CTA buttons must pass WCAG AA (>= 4.5:1)
                ratio = contrast_ratio(pal.primary_text, pal.primary)
                self.assertGreaterEqual(ratio, 4.5, f"{key} primary button contrast too low: {ratio:.2f}")

    def test_02_per_dark_theme_pair_memory_override_and_reset(self):
        """Verifies per-dark-theme light memory, manual override, and reset to default."""
        from nemov.utils.theme_manager import ThemeManager
        from nemov.services.branding_service import BrandingService

        store = {}

        def fake_get(k, default=""):
            return store.get(k, default)

        def fake_set(k, v):
            store[k] = v
            return True

        with patch.object(BrandingService, "_get_setting_value", side_effect=fake_get), \
             patch.object(BrandingService, "_set_setting_value", side_effect=fake_set):
            # 1. Default pair for crimson_fury is crimson_light
            self.assertEqual(BrandingService.get_light_pair_for_dark("crimson_fury"), "crimson_light")
            self.assertEqual(BrandingService.get_toggle_target_theme("crimson_fury"), "crimson_light")

            # 2. Customize pair for crimson_fury -> olympic_white, leave royal_gold at champagne_gold
            BrandingService.set_light_pair_for_dark("crimson_fury", "olympic_white")
            self.assertEqual(BrandingService.get_toggle_target_theme("crimson_fury"), "olympic_white")
            self.assertEqual(BrandingService.get_light_pair_for_dark("royal_gold"), "champagne_gold")

            # 3. Toggling back from olympic_white restores last dark (crimson_fury)
            self.assertEqual(BrandingService.get_toggle_target_theme("olympic_white"), "crimson_fury")

            # 4. Switching dark to royal_gold and toggling from champagne_gold returns royal_gold
            self.assertEqual(BrandingService.get_toggle_target_theme("royal_gold"), "champagne_gold")
            self.assertEqual(BrandingService.get_toggle_target_theme("champagne_gold"), "royal_gold")

            # 5. Resetting crimson_fury pair brings back crimson_light
            BrandingService.reset_light_pair_for_dark("crimson_fury")
            self.assertEqual(BrandingService.get_light_pair_for_dark("crimson_fury"), "crimson_light")
            # Invalid override rejected cleanly
            self.assertFalse(BrandingService.set_light_pair_for_dark("crimson_fury", "royal_gold"))
            self.assertFalse(BrandingService.set_light_pair_for_dark("olympic_white", "crimson_light"))
            self.assertIn("crimson_light", ThemeManager.PALETTES)

    def test_03_sidebar_top_day_night_toggle_geometry_click_and_collapsed_state(self):
        """Tests top-of-sidebar Sun/Moon button position, no overlap, expanded/collapsed clicks, and tooltip."""
        from nemov.utils.theme_manager import ThemeManager
        from nemov.services.branding_service import BrandingService
        from nemov.views.components.sidebar import Sidebar

        store = {}

        def fake_get(k, default=""):
            return store.get(k, default)

        def fake_set(k, v):
            store[k] = v
            return True

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

        with patch("nemov.services.branding_service.BrandingService.get_club_info", return_value={"club_name": "", "club_logo_path": ""}), \
             patch("nemov.services.notification_service.NotificationService.sync_and_get_unread_sidebar_notifications", return_value=([(SimpleNamespace(id=1, full_name="شاگرد نمونه"), 0, 5)], [])), \
             patch.object(BrandingService, "_get_setting_value", side_effect=fake_get), \
             patch.object(BrandingService, "_set_setting_value", side_effect=fake_set), \
             patch.object(BrandingService, "save_selected_theme_id"):
            sb = Sidebar()
            sb.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            sb.resize(230, 740)
            sb.show()
            self.app.processEvents()

            # Expanded header geometry integrity
            self.assertTrue(sb.btn_theme_toggle.isVisible())
            self.assertTrue(sb.btn_toggle_sidebar.isVisible())
            self.assertIn("روز", sb.btn_theme_toggle.toolTip())

            g_bell = sb.btn_notif_bell.geometry()
            g_col = sb.btn_toggle_sidebar.geometry()
            self.assertFalse(g_bell.intersects(g_col), f"Header buttons overlap: {g_bell} vs {g_col}")

            brand_rect = sb.brand_cluster.geometry()
            slot_rect = sb.btn_toggle_sidebar.parentWidget().geometry()
            self.assertFalse(brand_rect.intersects(slot_rect), f"Brand cluster overlaps toggle slot: {brand_rect} vs {slot_rect}")

            g_theme = sb.btn_theme_toggle.geometry()
            self.assertFalse(g_theme.intersects(sb.btn_logout.geometry()), f"Theme toggle overlaps logout: {g_theme} vs {sb.btn_logout.geometry()}")
            self.assertFalse(g_theme.intersects(sb.btn_dev.geometry()), f"Theme toggle overlaps dev: {g_theme} vs {sb.btn_dev.geometry()}")

            # Verify logo <-> title spacing stays preserved
            logo_left = sb.logo_lbl.mapTo(sb, QPoint(0, 0)).x()
            title_right = sb.title_lbl.mapTo(sb, QPoint(sb.title_lbl.width() - 1, 0)).x()
            gap = logo_left - title_right
            self.assertGreaterEqual(gap, 10)
            self.assertLessEqual(gap, 22)

            # Click Sun -> switches to crimson_light, tooltip updates to Night
            sb.btn_theme_toggle.click()
            self._pump_ms(240)
            self.assertEqual(ThemeManager.get_current_theme_key(), "crimson_light")
            self.assertIn("شب", sb.btn_theme_toggle.toolTip())

            # Collapse sidebar -> collapsed theme button visible & zero overlap with expand button
            sb.set_collapsed(True, animate=False)
            self.app.processEvents()
            self.assertTrue(sb.btn_collapsed_theme_toggle.isVisible())
            self.assertFalse(sb.btn_collapsed_theme_toggle.geometry().intersects(sb.btn_expand_sidebar.geometry()))

            # Click collapsed Moon -> switches back to crimson_fury
            sb.btn_collapsed_theme_toggle.click()
            self._pump_ms(240)
            self.assertEqual(ThemeManager.get_current_theme_key(), "crimson_fury")
            self.assertIn("روز", sb.btn_theme_toggle.toolTip())

            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            sb.close()


if __name__ == "__main__":
    unittest.main()
