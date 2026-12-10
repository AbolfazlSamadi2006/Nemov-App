import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QColor, QFontDatabase, QPixmap
from PyQt6.QtWidgets import QApplication, QCheckBox, QLabel

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\4b6897a3-c508-4ec6-8c8a-20cd600f30a6\scratch\theme_member_qa"
)


def _hex_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))

    def _lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _hex_luminance(fg_hex)
    l2 = _hex_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


class TestMemberNameThemeSwitch(unittest.TestCase):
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
        from nemov.utils.theme_manager import ThemeManager

        self._tmp_dir = tempfile.TemporaryDirectory()
        self.avatar_path = str(Path(self._tmp_dir.name) / "member_avatar.png")
        pix = QPixmap(80, 80)
        pix.fill(QColor("#2563EB"))
        self.assertTrue(pix.save(self.avatar_path, "PNG"))

        self.mock_members = [
            SimpleNamespace(
                id=1,
                full_name="شاگرد تستی",
                trainer_name="محراب حاجی‌پور",
                phone="09123456789",
                membership_type="8_sessions",
                membership_expire_shamsi="1405/08/01",
                status="expired",
                photo_path="",
            ),
            SimpleNamespace(
                id=2,
                full_name="ابوالفضل صمدی",
                trainer_name="محراب حاجی‌پور",
                phone="09336427711",
                membership_type="12_sessions",
                membership_expire_shamsi="1405/08/01",
                status="active",
                photo_path=self.avatar_path,
            ),
            SimpleNamespace(
                id=3,
                full_name="John Doe",
                trainer_name="Trainer En",
                phone="09110000001",
                membership_type="16_sessions",
                membership_expire_shamsi="1405/09/15",
                status="active",
                photo_path=None,
            ),
            SimpleNamespace(
                id=4,
                full_name="",
                trainer_name="",
                phone="",
                membership_type="",
                membership_expire_shamsi="",
                status="archived",
                photo_path="nonexistent_file_should_fallback.png",
            ),
        ]
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()
        self._tmp_dir.cleanup()

    def _assert_member_cells_match_palette(self, table, name_col_idx: int, pal, prev_text_color: str = ""):
        ratio = _contrast_ratio(pal.text_primary, pal.bg_card)
        self.assertGreaterEqual(
            ratio,
            4.5,
            f"WCAG contrast ratio too low ({ratio:.2f}) for {pal.text_primary} on {pal.bg_card}",
        )
        for row in range(table.rowCount()):
            cell_w = table.cellWidget(row, name_col_idx)
            self.assertIsNotNone(cell_w, f"Missing cell widget at row={row}, col={name_col_idx}")

            lbl_name = cell_w.findChild(QLabel, "member_name_label")
            self.assertIsNotNone(lbl_name, f"Missing member_name_label at row={row}")
            name_qss = lbl_name.styleSheet()
            self.assertIn(f"color: {pal.text_primary}", name_qss)
            if prev_text_color and prev_text_color.lower() != pal.text_primary.lower():
                self.assertNotIn(prev_text_color.lower(), name_qss.lower())

            lbl_placeholder = cell_w.findChild(QLabel, "member_avatar_placeholder")
            lbl_photo = cell_w.findChild(QLabel, "member_avatar_photo")
            self.assertTrue(
                lbl_placeholder is not None or lbl_photo is not None,
                f"Expected placeholder or photo label at row={row}",
            )
            if lbl_placeholder is not None:
                pm = lbl_placeholder.pixmap()
                self.assertIsNotNone(pm)
                self.assertFalse(pm.isNull())
                self.assertGreaterEqual(pm.width(), 34)
                av_qss = lbl_placeholder.styleSheet()
                self.assertIn("background: transparent", av_qss)
            if lbl_photo is not None:
                pm = lbl_photo.pixmap()
                self.assertIsNotNone(pm)
                self.assertFalse(pm.isNull())

    def test_01_dashboard_member_names_and_avatars_update_across_live_theme_switches(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.dashboard_view import DashboardView

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        with (
            patch("nemov.services.branding_service.BrandingService.get_active_club_name", return_value="نمو"),
            patch("nemov.views.dashboard_view.MemberService.get_all_members", return_value=self.mock_members),
        ):
            view = DashboardView()
            view.resize(1100, 680)
            view.show()
            self.app.processEvents()

            prev_fg = ""
            transitions = (
                "crimson_fury",
                "olympic_white",
                "crimson_fury",
                "nordic_frost",
                "midnight_emerald",
            )
            for idx, theme_key in enumerate(transitions):
                ThemeManager.apply_theme(theme_key, self.app, animate=False)
                self.app.processEvents()
                pal = ThemeManager.get_current_palette()
                self._assert_member_cells_match_palette(view.table, 0, pal, prev_text_color=prev_fg)
                if idx == 1:
                    view.grab().save(str(QA_OUT_DIR / "dashboard_after_dark_to_light.png"))
                elif idx == 2:
                    view.grab().save(str(QA_OUT_DIR / "dashboard_after_light_to_dark.png"))
                prev_fg = pal.text_primary

            view.close()
            view.deleteLater()
            self.app.processEvents()

            # Deleting the view must not raise when theme_changed fires later
            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()

    def test_02_member_list_preserves_selection_and_updates_names_and_avatars_on_theme_switch(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.member_list_view import MemberListView

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        with patch("nemov.views.member_list_view.MemberService.get_all_members", return_value=self.mock_members):
            view = MemberListView()
            view.resize(1150, 700)
            view.show()
            self.app.processEvents()

            # Select rows 0 and 2 before switching themes to ensure in-place update preserves checkmarks
            for sel_row in (0, 2):
                chk_host = view.table.cellWidget(sel_row, 0)
                self.assertIsNotNone(chk_host)
                chk = chk_host.findChild(QCheckBox)
                self.assertIsNotNone(chk)
                chk.setChecked(True)
            self.app.processEvents()

            prev_fg = ""
            transitions = (
                "crimson_fury",
                "olympic_white",
                "crimson_fury",
                "nordic_frost",
                "midnight_emerald",
            )
            for idx, theme_key in enumerate(transitions):
                ThemeManager.apply_theme(theme_key, self.app, animate=False)
                self.app.processEvents()
                pal = ThemeManager.get_current_palette()
                self._assert_member_cells_match_palette(view.table, 1, pal, prev_text_color=prev_fg)

                for sel_row in (0, 2):
                    chk = view.table.cellWidget(sel_row, 0).findChild(QCheckBox)
                    self.assertTrue(chk.isChecked(), f"Row {sel_row} checkbox lost selection after {theme_key}")
                for unsel_row in (1, 3):
                    chk = view.table.cellWidget(unsel_row, 0).findChild(QCheckBox)
                    self.assertFalse(chk.isChecked())

                if idx == 1:
                    view.grab().save(str(QA_OUT_DIR / "members_after_dark_to_light.png"))
                elif idx == 2:
                    view.grab().save(str(QA_OUT_DIR / "members_after_light_to_dark.png"))
                prev_fg = pal.text_primary

            view.close()
            view.deleteLater()
            self.app.processEvents()

            # Deleting the view must not raise when theme_changed fires later
            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
