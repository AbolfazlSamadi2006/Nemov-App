import sys
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon
from PyQt6.QtCore import QTimer, Qt
import config
from nemov.database.connection import init_db
from nemov.views.login_view import LoginView

class NemovApplication:
    def __init__(self):
        # Set Windows AppUserModelID so Windows Taskbar pins and displays the custom logo
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(getattr(config, "APP_USER_MODEL_ID", "nemov.sports.management.desktop.v3"))
        except Exception:
            pass

        try:
            QApplication.setHighDpiScaleFactorRoundingPolicy(
                Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
            )
        except Exception:
            pass

        self.app = QApplication(sys.argv)
        self.app.setApplicationName(config.APP_NAME)
        self.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        try:
            from nemov.utils.smooth_scroll import install_smooth_scroll
            self._smooth_scroll_manager = install_smooth_scroll(self.app)
        except Exception:
            pass
        try:
            from nemov.utils.ui_scaling import HorizontalWheelNormalizer
            self._hwheel_normalizer = HorizontalWheelNormalizer(self.app)
            self.app.installEventFilter(self._hwheel_normalizer)
        except Exception:
            pass
        try:
            from nemov.utils.persian_input import install_persian_input_filter
            self._persian_input_filter = install_persian_input_filter(self.app)
        except Exception:
            pass
        try:
            from nemov.utils.dialog_backdrop import install_dialog_backdrop
            self._dialog_backdrop = install_dialog_backdrop(self.app)
        except Exception:
            pass
        try:
            from nemov.utils.persian_dialogs import install_persian_dialog_localizer
            self._persian_dialog_localizer = install_persian_dialog_localizer(self.app)
        except Exception:
            pass

        # Load and register embedded fonts to guarantee crisp Persian rendering across all systems
        try:
            from PyQt6.QtGui import QFontDatabase, QFont
            fonts_dir = config.BASE_DIR / "resources" / "fonts"
            if fonts_dir.exists():
                for font_name in ["Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf", "BKoodakBd.ttf", "BTitrBd.ttf", "segoeui.ttf"]:
                    f_p = fonts_dir / font_name
                    if f_p.exists():
                        QFontDatabase.addApplicationFont(str(f_p))
            self.app.setFont(QFont("Vazirmatn", 11))
        except Exception:
            pass

        # Set Global Application & Taskbar Icon with multi-resolution .ico support
        from nemov.utils.image_utils import get_app_icon, apply_windows_taskbar_icon
        self.app_icon = get_app_icon()
        if not self.app_icon.isNull():
            self.app.setWindowIcon(self.app_icon)

        # Check for Database presence (Portable mode check)
        db_file = config.DATA_DIR / "nemov.db"
        if not db_file.exists():
            from nemov.views.data_migration_dialog import DataMigrationDialog
            dlg = DataMigrationDialog()
            dlg.exec()

        # Initialize Database
        init_db()

        # Load Saved Theme dynamically via ThemeManager with safe fallback
        self.load_stylesheet()

        # Windows setup
        self.login_view = LoginView()
        if not self.app_icon.isNull():
            self.login_view.setWindowIcon(self.app_icon)
        apply_windows_taskbar_icon(self.login_view)
        self.main_window = None

        self.login_view.login_success.connect(self.on_login_success)
        self.app.aboutToQuit.connect(config.sync_data_directories)

        # Windows custom URL protocol (`nemov://`) + single-instance IPC handoff
        self._ipc_bridge = None
        try:
            import os
            if not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                from nemov.utils.protocol_handler import (
                    NemovSingleInstanceBridge,
                    register_nemov_url_protocol,
                )
                register_nemov_url_protocol()
                bridge = NemovSingleInstanceBridge(self.app)
                bridge.deep_link_received.connect(self._handle_deep_link)
                if bridge.start_listening():
                    self._ipc_bridge = bridge
                    self.app.aboutToQuit.connect(bridge.close)
        except Exception:
            pass

    def load_stylesheet(self):
        """
        Loads and applies the saved theme dynamically via ThemeManager with safe fallback.
        Ensures application startup is 100% resilient against database or theme errors.
        """
        try:
            from nemov.utils.theme_manager import ThemeManager
            ThemeManager.apply_saved_theme(self.app)
        except Exception:
            try:
                from nemov.utils.theme_manager import ThemeManager
                ThemeManager.apply_theme("crimson_fury", self.app)
            except Exception:
                pass

    def run(self):
        self.login_view.showMaximized()
        from nemov.utils.image_utils import apply_windows_taskbar_icon
        apply_windows_taskbar_icon(self.login_view)
        # Pre-warm OpenCV C++ DLLs silently in background thread so camera opens instantly
        try:
            import threading
            threading.Thread(target=self._preload_opencv, daemon=True).start()
        except Exception:
            pass
        return self.app.exec()

    def _preload_opencv(self):
        """Warm up OpenCV C++ codecs and drivers in background."""
        try:
            import cv2
            _ = cv2.__version__
        except Exception:
            pass

    def on_login_success(self):
        from nemov.auth.authentication import CurrentUser
        from nemov.utils.logger import log_info
        user = CurrentUser.get()
        username = user.username if user else "مربی"
        user_id = user.id if user else "-"
        log_info(f"Trainer logged in: {username} (ID: {user_id})")
        self.login_view.hide()
        if not self.main_window:
            from nemov.views.main_window import MainWindow
            self.main_window = MainWindow()
            self.main_window.logout_signal.connect(self.on_logout)

        # Force refresh all views and reset to Dashboard for the newly logged-in trainer
        self.main_window.refresh_on_login()
        self.main_window.showMaximized()
        from nemov.utils.image_utils import apply_windows_taskbar_icon
        apply_windows_taskbar_icon(self.main_window)

    def _handle_deep_link(self, payload: dict):
        """Brings the active Nemov window to front and refreshes the relevant balance/license."""
        try:
            from nemov.utils.protocol_handler import bring_window_to_front
            target_win = self.main_window if (self.main_window is not None and self.main_window.isVisible()) else self.login_view
            bring_window_to_front(target_win)
        except Exception:
            pass

        if not isinstance(payload, dict) or self.main_window is None:
            return
        if payload.get("action") != "payment-return":
            return
        ptype = str(payload.get("type") or "").lower()
        try:
            if ptype in ("sms", "wallet"):
                sms_view = getattr(self.main_window, "_view_sms", None)
                if sms_view is not None and hasattr(sms_view, "refresh_balance"):
                    sms_view.refresh_balance()
            elif ptype == "license":
                if hasattr(self.main_window, "_trigger_license_heartbeat"):
                    self.main_window._trigger_license_heartbeat()
        except Exception:
            pass

    def on_logout(self):
        from nemov.auth.authentication import CurrentUser
        from nemov.utils.logger import log_info
        user = CurrentUser.get()
        username = user.username if user else "مربی"
        log_info(f"Trainer logged out: {username}")
        CurrentUser.logout()
        if self.main_window:
            self.main_window.hide()
        self.login_view.txt_username.clear()
        self.login_view.txt_password.clear()
        self.login_view.showMaximized()
        from nemov.utils.image_utils import apply_windows_taskbar_icon
        apply_windows_taskbar_icon(self.login_view)
