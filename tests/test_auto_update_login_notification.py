"""Unit & UI QA tests for automatic per-login GitHub update check & clickable notification banner."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QFont, QFontDatabase, QMouseEvent
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.auth.authentication import CurrentUser
from nemov.database.connection import init_db
from nemov.services.update_service import UpdateService
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.update_notification_banner import UpdateNotificationBanner
from nemov.views.main_window import MainWindow


class TestAutoUpdateLoginNotification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 11))

    def setUp(self):
        self._widgets = []
        self._orig_info = UpdateService._latest_info
        self._orig_has = UpdateService._has_update
        self._orig_seen = UpdateService._notification_seen
        UpdateService._latest_info = None
        UpdateService._has_update = False
        UpdateService._notification_seen = False
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.coach = SimpleNamespace(
            id=1,
            username="coach1",
            full_name="مربی",
            display_name="مربی",
            phone="09120001122",
            role="admin",
            is_admin=True,
        )

    def tearDown(self):
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets = []
        self.app.processEvents()
        UpdateService._latest_info = self._orig_info
        UpdateService._has_update = self._orig_has
        UpdateService._notification_seen = self._orig_seen
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def _make_window(self) -> MainWindow:
        mw = MainWindow()
        self._widgets.append(mw)
        mw.resize(1280, 800)
        mw.show()
        self.app.processEvents()
        return mw

    def test_01_update_service_session_notification_reset_and_seen(self):
        UpdateService.set_check_result(True, {"tag_name": "v9.9.9"})
        self.assertTrue(UpdateService.is_notification_pending())

        UpdateService.mark_notification_seen()
        self.assertFalse(UpdateService.is_notification_pending())

        UpdateService.reset_session_notification()
        self.assertTrue(UpdateService.is_notification_pending())

    def test_02_refresh_on_login_and_relogin_arm_timer_and_reset_seen(self):
        with (
            patch.object(CurrentUser, "get", return_value=self.coach),
            patch.object(CurrentUser, "logout", return_value=None),
            patch.object(MainWindow, "_trigger_license_heartbeat"),
            patch.object(MainWindow, "_trigger_startup_cloud_sync"),
        ):
            mw = self._make_window()
            UpdateService.set_check_result(True, {"tag_name": "v9.9.9"})
            UpdateService.mark_notification_seen()
            self.assertFalse(UpdateService.is_notification_pending())

            mw.refresh_on_login()
            self.assertTrue(UpdateService.is_notification_pending())
            self.assertTrue(mw._login_update_timer.isActive())
            self.assertEqual(mw._login_update_timer.interval(), 4000)

            mw.logout()
            self.assertFalse(mw._login_update_timer.isActive())
            self.assertFalse(mw.update_banner.isVisible())

            # Re-login must re-arm the check timer and reset seen state again
            UpdateService.mark_notification_seen()
            mw.refresh_on_login()
            self.assertTrue(UpdateService.is_notification_pending())
            self.assertTrue(mw._login_update_timer.isActive())

    def test_03_offline_error_is_silent_and_update_shows_banner_and_sidebar(self):
        with (
            patch.object(CurrentUser, "get", return_value=self.coach),
            patch.object(MainWindow, "_trigger_license_heartbeat"),
            patch.object(MainWindow, "_trigger_startup_cloud_sync"),
        ):
            mw = self._make_window()
            mw._on_bg_update_check_finished(False, {}, "عدم دسترسی به اینترنت")
            self.assertFalse(mw.update_banner.isVisible())
            self.assertFalse(UpdateService.has_update_available())

            info = {"tag_name": "v9.9.9", "body": "تغییرات جدید"}
            mw._on_bg_update_check_finished(True, info, "")
            self.app.processEvents()

            self.assertTrue(UpdateService.has_update_available())
            self.assertTrue(mw.update_banner.isVisible())
            self.assertIn("v9.9.9", mw.update_banner.lbl_message.text())
            self.assertTrue(mw.sidebar.btn_notif_bell.isVisible())
            self.assertGreaterEqual(mw.sidebar.btn_notif_bell.unread_count, 1)

    def test_04_banner_click_and_open_btn_navigate_to_developer_and_close_dismisses(self):
        with (
            patch.object(CurrentUser, "get", return_value=self.coach),
            patch.object(MainWindow, "_trigger_license_heartbeat"),
            patch.object(MainWindow, "_trigger_startup_cloud_sync"),
        ):
            mw = self._make_window()
            info = {"tag_name": "v9.9.9"}

            # 1) Clicking btn_open navigates to developer page and hides banner
            mw._on_bg_update_check_finished(True, info, "")
            self.assertTrue(mw.update_banner.isVisible())
            mw.update_banner.btn_open.click()
            self.app.processEvents()
            self.assertFalse(mw.update_banner.isVisible())
            self.assertFalse(UpdateService.is_notification_pending())
            self.assertEqual(mw._current_page_state, ("page", "developer"))

            # 2) Reset back to dashboard and click banner body directly
            mw.sidebar.navigate("dashboard")
            UpdateService.reset_session_notification()
            mw._on_bg_update_check_finished(True, info, "")
            self.assertTrue(mw.update_banner.isVisible())
            ev = QMouseEvent(
                QMouseEvent.Type.MouseButtonPress,
                QPointF(mw.update_banner.width() * 0.5, mw.update_banner.height() * 0.5),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            mw.update_banner.mousePressEvent(ev)
            self.app.processEvents()
            self.assertFalse(mw.update_banner.isVisible())
            self.assertEqual(mw._current_page_state, ("page", "developer"))

            # 3) Clicking close button dismisses banner without navigating
            mw.sidebar.navigate("dashboard")
            UpdateService.reset_session_notification()
            mw._on_bg_update_check_finished(True, info, "")
            self.assertTrue(mw.update_banner.isVisible())
            mw.update_banner.btn_close.click()
            self.app.processEvents()
            self.assertFalse(mw.update_banner.isVisible())
            self.assertFalse(UpdateService.is_notification_pending())
            self.assertEqual(mw._current_page_state, ("page", "dashboard"))

    def test_05_worker_guards_skip_when_logged_out_or_running(self):
        with (
            patch.object(CurrentUser, "get", return_value=None),
            patch("nemov.services.update_service.UpdateCheckWorker") as mock_worker_cls,
        ):
            mw = self._make_window()
            mw._start_background_update_check()
            mock_worker_cls.assert_not_called()

        with (
            patch.object(CurrentUser, "get", return_value=self.coach),
            patch("nemov.services.update_service.UpdateCheckWorker") as mock_worker_cls,
        ):
            mw2 = self._make_window()
            running_worker = MagicMock()
            running_worker.isRunning.return_value = True
            mw2._bg_update_worker = running_worker
            mw2._start_background_update_check()
            mock_worker_cls.assert_not_called()

    def test_06_banner_theming_dark_and_light(self):
        banner = UpdateNotificationBanner()
        self._widgets.append(banner)
        banner.setFixedWidth(720)

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        banner.show_update({"tag_name": "v3.5.0"})
        self.assertIn("#064E3B", banner.styleSheet())
        self.assertTrue(banner.isVisible())

        ThemeManager.apply_theme("olympic_white", self.app, animate=False)
        banner.apply_theme()
        self.assertIn("#ECFDF5", banner.styleSheet())


if __name__ == "__main__":
    unittest.main()
