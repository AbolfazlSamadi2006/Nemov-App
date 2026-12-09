import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFontDatabase, QImage, QPainter, QPixmap
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QLabel, QMainWindow,
    QMessageBox, QVBoxLayout, QWidget
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089\scratch\dialog_backdrop_qa"
)


def _mean_luminance(pixmap: QPixmap) -> float:
    img = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB32)
    w, h = img.width(), img.height()
    if w <= 0 or h <= 0:
        return 0.0
    step_x = max(1, w // 80)
    step_y = max(1, h // 45)
    total = 0.0
    count = 0
    for y in range(0, h, step_y):
        for x in range(0, w, step_x):
            c = img.pixelColor(x, y)
            total += 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()
            count += 1
    return total / max(1, count)


def _composite_dialog_over_host(host_pixmap: QPixmap, dlg_pixmap: QPixmap) -> QPixmap:
    out = QPixmap(host_pixmap)
    painter = QPainter(out)
    x = max(0, (out.width() - dlg_pixmap.width()) // 2)
    y = max(0, (out.height() - dlg_pixmap.height()) // 2)
    painter.drawPixmap(x, y, dlg_pixmap)
    painter.end()
    return out


class TestDialogBackdrop(unittest.TestCase):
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
        from nemov.utils.dialog_backdrop import install_dialog_backdrop, uninstall_dialog_backdrop
        from nemov.utils.theme_manager import ThemeManager

        uninstall_dialog_backdrop(self.app)
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()
        self.manager = install_dialog_backdrop(self.app, animate=False)

    def tearDown(self):
        from nemov.utils.dialog_backdrop import uninstall_dialog_backdrop
        from nemov.utils.theme_manager import ThemeManager

        uninstall_dialog_backdrop(self.app)
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def _make_host(self, w: int = 1000, h: int = 640) -> QMainWindow:
        win = QMainWindow()
        win.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        win.resize(w, h)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.addWidget(QLabel("پنجره اصلی نمو"))
        win.setCentralWidget(body)
        win.show()
        self.app.processEvents()
        return win

    # ------------------------------------------------------------------
    # 1. Single dialog dims & un-dims on accept / reject / hide / close + QMessageBox
    # ------------------------------------------------------------------
    def test_01_single_dialog_dims_and_undims_host_on_close_reject_accept(self):
        host = self._make_host()
        try:
            dlg = QDialog(host)
            dlg.resize(400, 300)

            for close_action in ("reject", "accept", "hide", "close"):
                dlg.show()
                self.app.processEvents()

                overlay = self.manager.get_overlay(host)
                self.assertIsNotNone(overlay, f"Overlay missing on show before {close_action}")
                self.assertTrue(overlay.isVisible())
                self.assertEqual(overlay.geometry(), host.rect())
                self.assertAlmostEqual(overlay.opacity, 1.0, places=2)

                getattr(dlg, close_action)()
                self.app.processEvents()
                self.assertFalse(overlay.isVisible(), f"Overlay stayed visible after {close_action}")

            msg = QMessageBox(host)
            msg.setWindowTitle("تایید")
            msg.setText("آیا مطمئن هستید؟")
            msg.show()
            self.app.processEvents()
            overlay = self.manager.get_overlay(host)
            self.assertIsNotNone(overlay)
            self.assertTrue(overlay.isVisible())

            msg.reject()
            self.app.processEvents()
            self.assertFalse(overlay.isVisible())
        finally:
            host.close()
            host.deleteLater()
            self.app.processEvents()

    # ------------------------------------------------------------------
    # 2. Nested dialogs refcounting & cascading dim
    # ------------------------------------------------------------------
    def test_02_nested_dialogs_refcount_and_cascading_dim(self):
        from nemov.views.components.jalali_calendar_widget import JalaliCalendarDialog

        host = self._make_host()
        try:
            outer_dlg = QDialog(host)
            outer_dlg.resize(620, 520)
            outer_dlg.show()
            self.app.processEvents()

            host_overlay = self.manager.get_overlay(host)
            self.assertIsNotNone(host_overlay)
            self.assertTrue(host_overlay.isVisible())

            inner_dlg = JalaliCalendarDialog(outer_dlg)
            inner_dlg.show()
            self.app.processEvents()

            outer_overlay = self.manager.get_overlay(outer_dlg)
            self.assertIsNotNone(outer_overlay)
            self.assertTrue(outer_overlay.isVisible())
            self.assertTrue(host_overlay.isVisible())

            # Closing inner un-dims outer, keeps host dimmed
            inner_dlg.reject()
            self.app.processEvents()
            self.assertFalse(outer_overlay.isVisible())
            self.assertTrue(host_overlay.isVisible())

            # Two sibling dialogs sharing same host
            sibling_dlg = QDialog(host)
            sibling_dlg.resize(300, 200)
            sibling_dlg.show()
            self.app.processEvents()
            self.assertTrue(host_overlay.isVisible())

            outer_dlg.reject()
            self.app.processEvents()
            self.assertTrue(host_overlay.isVisible(), "Host must stay dimmed while sibling dialog is open")

            sibling_dlg.accept()
            self.app.processEvents()
            self.assertFalse(host_overlay.isVisible(), "Host must un-dim once last dialog closes")
        finally:
            host.close()
            host.deleteLater()
            self.app.processEvents()

    # ------------------------------------------------------------------
    # 3. Parentless fallback & startup dialog with no host
    # ------------------------------------------------------------------
    def test_03_parentless_fallback_and_no_host_startup_graceful(self):
        # No visible host window -> startup dialog must not crash or create orphan overlays
        startup_dlg = QDialog(None)
        startup_dlg.resize(360, 260)
        startup_dlg.show()
        self.app.processEvents()
        self.assertEqual(len(self.manager._host_overlays), 0)
        startup_dlg.close()
        startup_dlg.deleteLater()
        self.app.processEvents()

        # Visible host window + parentless dialog -> resolves host & dims/un-dims cleanly
        host = self._make_host()
        try:
            dlg = QDialog(None)
            dlg.resize(380, 260)
            dlg.show()
            self.app.processEvents()

            overlay = self.manager.get_overlay(host)
            self.assertIsNotNone(overlay)
            self.assertTrue(overlay.isVisible())

            dlg.reject()
            self.app.processEvents()
            self.assertFalse(overlay.isVisible())
        finally:
            host.close()
            host.deleteLater()
            self.app.processEvents()

    # ------------------------------------------------------------------
    # 4. Exclusions, resize sync, and destroyed safety
    # ------------------------------------------------------------------
    def test_04_exclusions_resize_sync_and_destroyed_safety(self):
        host = self._make_host(1100, 680)
        try:
            # 1) ComboBox popup & Popup/ToolTip widgets must NOT trigger dim
            combo = QComboBox(host)
            combo.addItems(["گزینه ۱", "گزینه ۲"])
            combo.move(20, 20)
            combo.show()
            combo.showPopup()
            self.app.processEvents()
            self.assertIsNone(self.manager.get_overlay(host))
            combo.hidePopup()

            popup_w = QWidget(host, Qt.WindowType.Popup)
            popup_w.resize(180, 120)
            popup_w.show()
            self.app.processEvents()
            self.assertIsNone(self.manager.get_overlay(host))
            popup_w.close()

            # 2) Opt-out property _no_backdrop_dim=True
            optout_dlg = QDialog(host)
            optout_dlg.setProperty("_no_backdrop_dim", True)
            optout_dlg.resize(320, 220)
            optout_dlg.show()
            self.app.processEvents()
            self.assertIsNone(self.manager.get_overlay(host))
            optout_dlg.close()

            # 3) QFileDialog excluded
            file_dlg = QFileDialog(host)
            file_dlg.show()
            self.app.processEvents()
            self.assertIsNone(self.manager.get_overlay(host))
            file_dlg.close()
            file_dlg.deleteLater()
            self.app.processEvents()

            # 4) Host resize while dialog is open updates overlay geometry
            dlg = QDialog(host)
            dlg.resize(400, 300)
            dlg.show()
            self.app.processEvents()

            overlay = self.manager.get_overlay(host)
            self.assertIsNotNone(overlay)
            self.assertTrue(overlay.isVisible())

            host.resize(1280, 760)
            self.app.processEvents()
            self.assertEqual(overlay.geometry(), host.rect())

            # 5) deleteLater() while open cleanly un-dims host
            dlg.deleteLater()
            QTest.qWait(30)
            self.app.processEvents()
            self.assertFalse(overlay.isVisible())
        finally:
            host.close()
            host.deleteLater()
            self.app.processEvents()

    # ------------------------------------------------------------------
    # 5. Real MemberFormDialog Visual & Luminance QA (Dark & Light + Animated)
    # ------------------------------------------------------------------
    def test_05_real_member_form_dialog_visual_qa_dark_and_light_themes(self):
        from nemov.utils.dialog_backdrop import install_dialog_backdrop, uninstall_dialog_backdrop
        from nemov.utils.theme_manager import ThemeManager
        from nemov.views.member_form_dialog import MemberFormDialog
        from nemov.views.member_list_view import MemberListView

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        mock_members = [
            SimpleNamespace(
                id=1,
                full_name="علی تستی",
                trainer_name="محراب حاجی‌پور",
                phone="09114444333",
                membership_type="8_sessions",
                membership_expire_shamsi="1405/10/17",
                status="active",
                photo_path="",
            ),
            SimpleNamespace(
                id=2,
                full_name="هانیه صمدی",
                trainer_name="محراب حاجی‌پور",
                phone="09380551779",
                membership_type="12_sessions",
                membership_expire_shamsi="1405/08/01",
                status="expired",
                photo_path="",
            ),
        ]

        with patch("nemov.views.member_list_view.MemberService.get_all_members", return_value=mock_members):
            host = QMainWindow()
            host.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            host.resize(1280, 720)
            list_view = MemberListView(host)
            host.setCentralWidget(list_view)
            host.show()
            self.app.processEvents()

            try:
                # --- Dark Theme (crimson_fury) ---
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                self.app.processEvents()
                dark_before = host.grab()
                dark_before.save(str(QA_OUT_DIR / "dark_before_dim.png"))
                lum_dark_before = _mean_luminance(dark_before)

                with patch.object(MemberFormDialog, "_init_draft_persistence", return_value=None):
                    dlg_dark = MemberFormDialog(host)
                    dlg_dark.show()
                    self.app.processEvents()

                    overlay = self.manager.get_overlay(host)
                    self.assertIsNotNone(overlay)
                    self.assertTrue(overlay.isVisible())
                    self.assertAlmostEqual(overlay.opacity, 1.0, places=2)

                    dark_during = host.grab()
                    lum_dark_during = _mean_luminance(dark_during)
                    self.assertLess(
                        lum_dark_during,
                        lum_dark_before * 0.65,
                        f"Dark backdrop did not dim sufficiently: before={lum_dark_before:.2f}, during={lum_dark_during:.2f}",
                    )

                    dlg_dark_pm = dlg_dark.grab()
                    _composite_dialog_over_host(dark_during, dlg_dark_pm).save(
                        str(QA_OUT_DIR / "dark_dimmed_with_dialog_composite.png")
                    )

                    dlg_dark.reject()
                    self.app.processEvents()
                    self.assertFalse(overlay.isVisible())

                    dark_after = host.grab()
                    dark_after.save(str(QA_OUT_DIR / "dark_after_close.png"))
                    lum_dark_after = _mean_luminance(dark_after)
                    self.assertAlmostEqual(lum_dark_after, lum_dark_before, delta=1.0)
                    dlg_dark.deleteLater()

                # --- Light Theme (olympic_white) ---
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self.app.processEvents()
                light_before = host.grab()
                lum_light_before = _mean_luminance(light_before)

                with patch.object(MemberFormDialog, "_init_draft_persistence", return_value=None):
                    dlg_light = MemberFormDialog(host)
                    dlg_light.show()
                    self.app.processEvents()

                    light_during = host.grab()
                    lum_light_during = _mean_luminance(light_during)
                    self.assertLess(
                        lum_light_during,
                        lum_light_before * 0.70,
                        f"Light backdrop did not dim sufficiently: before={lum_light_before:.2f}, during={lum_light_during:.2f}",
                    )

                    dlg_light_pm = dlg_light.grab()
                    _composite_dialog_over_host(light_during, dlg_light_pm).save(
                        str(QA_OUT_DIR / "light_dimmed_with_dialog_composite.png")
                    )

                    dlg_light.reject()
                    self.app.processEvents()
                    dlg_light.deleteLater()

                # --- Animated Mode Verification (fade-in & fade-out) ---
                uninstall_dialog_backdrop(self.app)
                anim_mgr = install_dialog_backdrop(self.app, animate=True)
                dlg_anim = QDialog(host)
                dlg_anim.resize(360, 240)
                dlg_anim.show()
                self.app.processEvents()
                QTest.qWait(220)
                self.app.processEvents()

                anim_overlay = anim_mgr.get_overlay(host)
                self.assertIsNotNone(anim_overlay)
                self.assertTrue(anim_overlay.isVisible())
                self.assertGreaterEqual(anim_overlay.opacity, 0.95)

                dlg_anim.reject()
                self.app.processEvents()
                QTest.qWait(200)
                self.app.processEvents()
                self.assertFalse(anim_overlay.isVisible())
                dlg_anim.deleteLater()
            finally:
                host.close()
                host.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
