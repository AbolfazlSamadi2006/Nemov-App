from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QMessageBox, QFrame,
    QCheckBox, QCompleter
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QStringListModel, QThread, QTimer
from PyQt6.QtGui import QPixmap, QIcon
import config
from nemov.auth.authentication import authenticate_user, is_app_license_active, check_username_exists
from nemov.utils.security import normalize_digits
from nemov.utils.credential_manager import CredentialManager
from nemov.views.password_recovery_dialog import PasswordRecoveryDialog
from nemov.views.trainer_register_dialog import TrainerRegisterDialog, _make_eye_icon
from nemov.views.cloud_restore_dialog import CloudRestoreDialog
from nemov.utils.theme_manager import ThemeManager

class SendDevOtpThread(QThread):
    finished_signal = pyqtSignal(bool, str)

    def run(self):
        try:
            from nemov.services.sms_service import SmsService
            from nemov.auth.authentication import get_developer_info
            dev_phone = get_developer_info().get("phone", "09336427711")
            success, msg = SmsService.send_developer_activation_otp_sms(to_phone=dev_phone)
            self.finished_signal.emit(success, msg)
        except Exception as e:
            self.finished_signal.emit(False, str(e))

STYLE_INPUT_NORMAL = ""
STYLE_INPUT_ERROR = ""

class LoginView(QWidget):
    login_success = pyqtSignal()

    @staticmethod
    def _get_input_style(palette, is_error=False) -> str:
        input_bg = getattr(palette, "bg_input", getattr(palette, "input_bg", palette.bg_card if palette.is_dark else "#FFFFFF"))
        input_border = getattr(palette, "input_border", palette.border_light)
        focus_border = getattr(palette, "input_focus_border", palette.primary)

        if is_error:
            err_bg = "#2D1515" if palette.is_dark else "#FEF2F2"
            err_text = "#FFAAAA" if palette.is_dark else "#991B1B"
            err_border = "#EF4444" if palette.is_dark else "#DC2626"
            return f"""
                QLineEdit {{
                    background-color: {err_bg};
                    color: {err_text};
                    border: 1.5px solid {err_border};
                    border-radius: 6px;
                    padding: 6px 12px;
                    font-size: 14px;
                }}
                QLineEdit:focus {{
                    border: 1.5px solid #FF4444;
                }}
            """
        else:
            return f"""
                QLineEdit {{
                    background-color: {input_bg};
                    color: {palette.text_primary};
                    border: 1px solid {input_border};
                    border-radius: 6px;
                    padding: 6px 12px;
                    font-size: 14px;
                }}
                QLineEdit:focus {{
                    border: 1.5px solid {focus_border};
                }}
            """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("login_view")
        self.setWindowTitle(f"{config.APP_TITLE} - ورود به سیستم")

        # Explicitly set window icon to multi-resolution nemov.ico
        from nemov.utils.image_utils import get_app_icon, apply_windows_taskbar_icon
        app_icon = get_app_icon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)
        apply_windows_taskbar_icon(self)

        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._is_auto_filling = False
        self._user_has_error = False
        self._pass_has_error = False

        self.otp_countdown = 0
        self.otp_timer = QTimer(self)
        self.otp_timer.setInterval(1000)
        self.otp_timer.timeout.connect(self._on_otp_timer_tick)
        self.otp_thread = None

        self.login_lock_countdown = 0
        self.login_lock_timer = QTimer(self)
        self.login_lock_timer.setInterval(1000)
        self.login_lock_timer.timeout.connect(self._on_login_lock_tick)

        self.init_ui()

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

        self._apply_theme_style()

    def _on_theme_changed(self, theme_key: str):
        self._apply_theme_style()

    def showEvent(self, event):
        super().showEvent(event)
        from nemov.utils.image_utils import apply_windows_taskbar_icon
        apply_windows_taskbar_icon(self)
        self._apply_theme_style()
        self.refresh_activation_state()
        self.clear_user_error()
        self.clear_pass_error()
        self.load_remembered_credentials()
        self._sync_persistent_cooldowns()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            u_norm = normalize_digits(self.txt_username.text().strip())
            p_text = self.txt_password.text().strip()
            if u_norm and p_text:
                self.do_login()
                event.accept()
                return
            elif u_norm and not p_text:
                if CredentialManager.has_credential(u_norm):
                    self.on_account_selected(u_norm)
                    if self.txt_password.text().strip():
                        self.do_login()
                        event.accept()
                        return
                self.txt_password.setFocus()
                event.accept()
                return
        super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_responsive_card_size()

    def _update_responsive_card_size(self):
        if not hasattr(self, "card"):
            return
        w, h = self.width(), self.height()
        if w >= 2050 and h >= 1080:
            card_w = min(640, max(480, int(w * 0.28)))
            card_h = min(740, max(640, int(h * 0.54)))
        else:
            # Reserve 24px horizontal card margins + ~24px for vertical scrollbar so no H-scroll appears
            card_w = min(480, max(320, w - 48)) if w > 0 else 480
            card_h = 640
        self.card.setFixedSize(card_w, card_h)

    def init_ui(self):
        from nemov.utils.ui_scaling import create_transparent_scroll_area
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)

        center_host = QWidget()
        main_layout = QVBoxLayout(center_host)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Login Card Container
        self.card = QFrame()
        self.card.setFixedSize(480, 640)
        self.card.setObjectName("login_card")

        card_layout = QVBoxLayout(self.card)
        card_layout.setSpacing(8)

        # Logo Image (Enlarged, adapts automatically for light vs dark themes)
        self.lbl_logo = QLabel()
        self.lbl_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._refresh_logo_pixmap()
        if not self.lbl_logo.pixmap() or self.lbl_logo.pixmap().isNull():
            self.lbl_logo.hide()
        card_layout.addWidget(self.lbl_logo)

        # Subtitle Text
        self.sub_lbl = QLabel(f"ورود به {config.APP_TITLE}")
        self.sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self.sub_lbl)

        # Username Input
        self.lbl_user = QLabel("نام کاربری:")
        
        self.txt_username = QLineEdit()
        self.txt_username.setFixedHeight(40)
        self.txt_username.setPlaceholderText("نام کاربری را وارد کنید")
        self.txt_username.textChanged.connect(self.on_username_text_changed)
        self.txt_username.returnPressed.connect(self.on_username_return_pressed)
        
        # Setup Auto-Complete Completer for Remembered Users
        self.completer = QCompleter(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchFlag.MatchStartsWith)
        self.completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer.setMaxVisibleItems(8)
        self.txt_username.setCompleter(self.completer)
        self.completer.activated[str].connect(self.on_account_selected)

        self.lbl_user_error = QLabel()
        self.lbl_user_error.setVisible(False)
        
        card_layout.addWidget(self.lbl_user)
        card_layout.addWidget(self.txt_username)
        card_layout.addWidget(self.lbl_user_error)

        # Password Input Layout with Eye Button
        self.lbl_pass = QLabel("کلمه عبور:")
        
        pass_box = QHBoxLayout()
        pass_box.setSpacing(6)

        self.txt_password = QLineEdit()
        self.txt_password.setFixedHeight(40)
        self.txt_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_password.setPlaceholderText("کلمه عبور را وارد کنید")
        self.txt_password.returnPressed.connect(self.do_login)
        self.txt_password.textChanged.connect(self.clear_pass_error)

        self.btn_eye = QPushButton("")
        self.btn_eye.setObjectName("eye_button")
        self.btn_eye.setFixedSize(44, 40)
        self.btn_eye.setIconSize(QSize(18, 18))
        self.btn_eye.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eye.setToolTip("نمایش / پنهان‌سازی کلمه عبور")
        self.btn_eye.clicked.connect(lambda: self.toggle_password(self.txt_password, self.btn_eye))

        pass_box.addWidget(self.txt_password)
        pass_box.addWidget(self.btn_eye)

        self.lbl_pass_error = QLabel()
        self.lbl_pass_error.setVisible(False)

        card_layout.addWidget(self.lbl_pass)
        card_layout.addLayout(pass_box)
        card_layout.addWidget(self.lbl_pass_error)

        # Developer OTP Request Button and Status Info
        self.btn_dev_otp = QPushButton("📱 ارسال رمز یک‌بارمصرف به شماره سازنده")
        self.btn_dev_otp.setFixedHeight(34)
        self.btn_dev_otp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dev_otp.setObjectName("dev_otp_button")
        self.btn_dev_otp.setToolTip("ارسال پیامکی کد امنیتی ۵ رقمی به شماره ۰۹۳۳۶۴۲۷۷۱۱ (SMS.ir) جهت ورود و فعال‌سازی برنامه")
        self.btn_dev_otp.clicked.connect(self.request_dev_otp)
        self.btn_dev_otp.setVisible(False)

        self.lbl_otp_info = QLabel()
        self.lbl_otp_info.setVisible(False)
        self.lbl_otp_info.setWordWrap(True)
        self.lbl_otp_info.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card_layout.addWidget(self.btn_dev_otp)
        card_layout.addWidget(self.lbl_otp_info)

        # Remember Me Checkbox Row
        row_remember = QHBoxLayout()
        row_remember.setSpacing(8)
        self.chk_remember = QCheckBox("مرا به خاطر بسپار")
        self.chk_remember.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_remember.toggled.connect(self.on_remember_toggled)
        row_remember.addWidget(self.chk_remember)
        row_remember.addStretch()
        card_layout.addLayout(row_remember)
        card_layout.addSpacing(4)

        # Actions Row: Forgot Password & Register New Trainer
        row_actions = QHBoxLayout()
        row_actions.setSpacing(8)

        self.btn_forgot = QPushButton("🔑 فراموشی کلمه عبور")
        self.btn_forgot.setFixedHeight(36)
        self.btn_forgot.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_forgot.clicked.connect(self.open_forgot_dialog)

        self.btn_register = QPushButton("📝 ثبت‌نام مربی جدید")
        self.btn_register.setFixedHeight(36)
        self.btn_register.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_register.clicked.connect(self.open_register_dialog)

        row_actions.addWidget(self.btn_forgot)
        row_actions.addWidget(self.btn_register)
        card_layout.addLayout(row_actions)

        # Cloud Restore Button (for new computer or fresh install)
        self.btn_cloud = QPushButton("☁️ بازیابی اطلاعات از سرور (سیستم جدید)")
        self.btn_cloud.setFixedHeight(36)
        self.btn_cloud.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cloud.clicked.connect(self.open_cloud_restore_dialog)
        card_layout.addWidget(self.btn_cloud)

        # Central Nemov License & 5-Day Trial Account Button
        self.btn_license_account = QPushButton("🔐 حساب اشتراک نِمو (۵ روز تست رایگان)")
        self.btn_license_account.setFixedHeight(36)
        self.btn_license_account.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_license_account.clicked.connect(self.open_license_account_dialog)
        card_layout.addWidget(self.btn_license_account)
        card_layout.addSpacing(6)

        # Submit Login Button
        self.btn_login = QPushButton("ورود به سیستم")
        self.btn_login.setFixedHeight(44)
        self.btn_login.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_login.setDefault(True)
        self.btn_login.setAutoDefault(True)
        self.btn_login.clicked.connect(self.do_login)
        card_layout.addWidget(self.btn_login)

        main_layout.addWidget(self.card)
        outer_layout.addWidget(create_transparent_scroll_area(center_host, "login_host"))

    def _refresh_logo_pixmap(self):
        """Selects dark-bg or light-bg official Nemov logo matching active theme."""
        if not hasattr(self, "lbl_logo"):
            return
        try:
            palette = ThemeManager.get_current_palette()
            is_dark = bool(getattr(palette, "is_dark", True))
        except Exception:
            is_dark = True

        candidates = (
            [
                config.BASE_DIR / "resources" / "images" / "nemov_logo.png",
                config.BASE_DIR / "resources" / "images" / "app_icon.png",
            ]
            if is_dark
            else [
                config.BASE_DIR / "resources" / "images" / "nemov_logo_light.png",
                config.BASE_DIR / "resources" / "images" / "nemov_logo.png",
                config.BASE_DIR / "resources" / "images" / "app_icon.png",
            ]
        )
        for icon_path in candidates:
            if icon_path.exists():
                pix = QPixmap(str(icon_path)).scaled(
                    110, 110, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                )
                if not pix.isNull():
                    self.lbl_logo.setPixmap(pix)
                    self.lbl_logo.show()
                    return

    def _apply_theme_style(self):
        """Applies dynamic theme styling to login canvas, card, inputs, buttons, and popups."""
        try:
            palette = ThemeManager.get_current_palette()
        except Exception:
            return

        primary_text = getattr(palette, "text_on_primary", getattr(palette, "primary_text", "#FFFFFF"))

        # 1. Root canvas background (scoped strictly to QWidget#login_view to avoid cascade)
        self.setStyleSheet(f"QWidget#login_view {{ background-color: {palette.bg_base}; }}")

        # 2. Login card container + logo contrast
        self._refresh_logo_pixmap()
        if hasattr(self, "card"):
            self.card.setStyleSheet(f"""
                QFrame#login_card {{
                    background-color: {palette.bg_card};
                    border: 1px solid {palette.border};
                    border-radius: 12px;
                    padding: 20px 25px;
                }}
                QLabel {{
                    background-color: transparent;
                    background: transparent;
                }}
            """)

        # 3. Titles & Field labels
        if hasattr(self, "sub_lbl"):
            self.sub_lbl.setStyleSheet(f"color: {palette.text_secondary}; font-size: 14px; font-weight: bold; background: transparent; margin-top: 4px; margin-bottom: 6px;")
        if hasattr(self, "lbl_user"):
            self.lbl_user.setStyleSheet(f"color: {palette.text_primary}; font-weight: bold; background: transparent;")
        if hasattr(self, "lbl_pass"):
            self.lbl_pass.setStyleSheet(f"color: {palette.text_primary}; font-weight: bold; background: transparent;")

        # 4. Inputs
        if hasattr(self, "txt_username"):
            self.txt_username.setStyleSheet(self._get_input_style(palette, is_error=getattr(self, "_user_has_error", False)))
        if hasattr(self, "txt_password"):
            self.txt_password.setStyleSheet(self._get_input_style(palette, is_error=getattr(self, "_pass_has_error", False)))

        # 5. Error labels
        err_color = "#EF4444" if palette.is_dark else "#DC2626"
        if hasattr(self, "lbl_user_error"):
            self.lbl_user_error.setStyleSheet(f"color: {err_color}; font-size: 12px; font-weight: bold; background: transparent; padding: 2px;")
        if hasattr(self, "lbl_pass_error"):
            self.lbl_pass_error.setStyleSheet(f"color: {err_color}; font-size: 12px; font-weight: bold; background: transparent; padding: 2px;")

        # 6. Eye password toggle button
        if hasattr(self, "btn_eye"):
            self.btn_eye.setStyleSheet(f"""
                QPushButton#eye_button {{
                    background-color: {palette.primary};
                    color: {primary_text};
                    border: 1px solid {palette.primary_hover};
                    border-radius: 6px;
                    padding: 0px;
                    margin: 0px;
                }}
                QPushButton#eye_button:hover {{
                    background-color: {palette.primary_hover};
                }}
            """)
            is_open = hasattr(self, "txt_password") and self.txt_password.echoMode() == QLineEdit.EchoMode.Normal
            self.btn_eye.setIcon(_make_eye_icon(primary_text or "#FFFFFF", crossed=is_open, size=18))

        # 7. Remember Checkbox
        if hasattr(self, "chk_remember"):
            check_icon_path = (config.BASE_DIR / "resources" / "images" / "check.svg").as_posix()
            self.chk_remember.setStyleSheet(f"""
                QCheckBox {{
                    color: {palette.text_secondary};
                    font-size: 13px;
                    font-weight: 500;
                    background: transparent;
                    spacing: 8px;
                }}
                QCheckBox:hover {{
                    color: {palette.text_primary};
                }}
                QCheckBox::indicator {{
                    width: 18px;
                    height: 18px;
                    border: 1px solid {palette.indicator_border};
                    border-radius: 4px;
                    background-color: {palette.indicator_bg};
                }}
                QCheckBox::indicator:hover {{
                    border: 1px solid {palette.primary_hover};
                }}
                QCheckBox::indicator:checked {{
                    background-color: {palette.primary};
                    border: 1px solid {palette.primary_hover};
                    image: url("{check_icon_path}");
                }}
            """)

        # 8. Forgot password button
        if hasattr(self, "btn_forgot"):
            self.btn_forgot.setStyleSheet(f"""
                QPushButton {{
                    background-color: {palette.btn_sec_bg};
                    color: {palette.btn_sec_text};
                    border: 1px solid {palette.btn_sec_border};
                    border-radius: 6px;
                    font-size: 12px;
                }}
                QPushButton:hover {{
                    background-color: {palette.btn_sec_hover};
                    color: {palette.text_primary};
                }}
            """)

        # 9. Cloud Restore Button
        if hasattr(self, "btn_cloud"):
            cloud_bg = "#1E3A8A" if palette.is_dark else "#EFF6FF"
            cloud_text = "#93C5FD" if palette.is_dark else "#1D4ED8"
            cloud_border = "#2563EB" if palette.is_dark else "#BFDBFE"
            cloud_hover = "#2563EB" if palette.is_dark else "#DBEAFE"
            self.btn_cloud.setStyleSheet(f"""
                QPushButton {{
                    background-color: {cloud_bg};
                    color: {cloud_text};
                    border: 1px solid {cloud_border};
                    border-radius: 6px;
                    font-size: 12px;
                    font-weight: bold;
                }}
                QPushButton:hover {{
                    background-color: {cloud_hover};
                    color: {"#FFFFFF" if palette.is_dark else "#1E40AF"};
                }}
            """)

        if hasattr(self, "btn_license_account"):
            lic_bg = "#3B2F0B" if palette.is_dark else "#FEFCE8"
            lic_text = "#FDE047" if palette.is_dark else "#854D0E"
            lic_border = "#CA8A04" if palette.is_dark else "#FDE047"
            lic_hover = "#713F12" if palette.is_dark else "#FEF08A"
            self.btn_license_account.setStyleSheet(f"""
                QPushButton {{
                    background-color: {lic_bg};
                    color: {lic_text};
                    border: 1px solid {lic_border};
                    border-radius: 6px;
                    font-size: 12px;
                    font-weight: bold;
                }}
                QPushButton:hover {{
                    background-color: {lic_hover};
                    color: {"#FFFFFF" if palette.is_dark else "#713F12"};
                }}
            """)

        # 10. Login Submit Button
        if hasattr(self, "btn_login"):
            self.btn_login.setStyleSheet(f"""
                QPushButton {{
                    background-color: {palette.primary};
                    color: {primary_text};
                    font-size: 15px;
                    font-weight: bold;
                    border: none;
                    border-radius: 6px;
                }}
                QPushButton:hover {{
                    background-color: {palette.primary_hover};
                }}
                QPushButton:pressed {{
                    background-color: {palette.primary_pressed};
                }}
            """)

        # 11. Auto-complete popup dropdown
        if hasattr(self, "completer") and self.completer:
            popup = self.completer.popup()
            if popup:
                popup.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
                popup_bg = palette.bg_surface if palette.is_dark else "#FFFFFF"
                popup_border = palette.border
                popup_hover = palette.table_item_selected if not palette.is_dark else palette.bg_card
                popup_sel = palette.primary
                popup_sel_txt = palette.primary_text
                popup.setStyleSheet(f"""
                    QListView {{
                        background-color: {popup_bg};
                        color: {palette.text_primary};
                        border: 1px solid {popup_border};
                        border-radius: 6px;
                        selection-background-color: {popup_sel};
                        selection-color: {popup_sel_txt};
                        padding: 4px;
                        font-size: 13px;
                        outline: none;
                    }}
                    QListView::item {{
                        padding: 8px 12px;
                        border-radius: 4px;
                    }}
                    QListView::item:hover {{
                        background-color: {popup_hover};
                        color: {palette.text_primary};
                    }}
                    QListView::item:selected {{
                        background-color: {popup_sel};
                        color: {popup_sel_txt};
                    }}
                """)

        # 12. Register button state styling
        self.refresh_activation_state()

        # 13. Developer OTP Button and Info Label
        if hasattr(self, "btn_dev_otp"):
            if palette.is_dark:
                dev_bg = "#271719" if palette.key == "crimson_fury" else palette.bg_surface
                dev_color = "#FCA5A5" if palette.key == "crimson_fury" else getattr(palette, "primary_light", palette.primary_hover)
                dev_border = "#EF4444" if palette.key == "crimson_fury" else palette.primary
                dev_hover_bg = palette.primary
                dev_hover_color = primary_text
                dev_dis_bg = palette.bg_surface
                dev_dis_color = palette.text_muted
                dev_dis_border = palette.border
            else:
                dev_bg = "#F0FDF4"
                dev_color = "#15803D"
                dev_border = "#16A34A"
                dev_hover_bg = "#16A34A"
                dev_hover_color = "#FFFFFF"
                dev_dis_bg = "#F1F5F9"
                dev_dis_color = "#94A3B8"
                dev_dis_border = "#CBD5E1"

            self.btn_dev_otp.setStyleSheet(f"""
                QPushButton#dev_otp_button {{
                    background-color: {dev_bg};
                    color: {dev_color};
                    border: 1.5px solid {dev_border};
                    border-radius: 6px;
                    font-size: 13px;
                    font-weight: bold;
                    padding: 4px 8px;
                }}
                QPushButton#dev_otp_button:hover {{
                    background-color: {dev_hover_bg};
                    color: {dev_hover_color};
                    border-style: solid;
                }}
                QPushButton#dev_otp_button:disabled {{
                    background-color: {dev_dis_bg};
                    color: {dev_dis_color};
                    border: 1px solid {dev_dis_border};
                }}
            """)

        if hasattr(self, "lbl_otp_info"):
            otp_info_bg = "#1E293B" if palette.is_dark else "#F0FDF4"
            otp_info_color = "#93C5FD" if palette.is_dark else "#166534"
            otp_info_border = "#3B82F6" if palette.is_dark else "#86EFAC"
            self.lbl_otp_info.setStyleSheet(f"""
                background-color: {otp_info_bg};
                color: {otp_info_color};
                border: 1px solid {otp_info_border};
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 11px;
                line-height: 1.4;
            """)

    def clear_user_error(self):
        self._user_has_error = False
        try:
            palette = ThemeManager.get_current_palette()
            self.txt_username.setStyleSheet(self._get_input_style(palette, is_error=False))
        except Exception:
            pass
        self.lbl_user_error.setText("")
        self.lbl_user_error.setVisible(False)

    def clear_pass_error(self):
        if getattr(self, "login_lock_countdown", 0) > 0:
            return
        self._pass_has_error = False
        try:
            palette = ThemeManager.get_current_palette()
            self.txt_password.setStyleSheet(self._get_input_style(palette, is_error=False))
        except Exception:
            pass
        self.lbl_pass_error.setText("")
        self.lbl_pass_error.setVisible(False)

    def refresh_activation_state(self):
        active = is_app_license_active()
        try:
            palette = ThemeManager.get_current_palette()
        except Exception:
            palette = None

        if hasattr(self, "btn_dev_otp"):
            if not active:
                self.btn_dev_otp.setVisible(True)
            elif hasattr(self, "txt_username"):
                u_clean = normalize_digits(self.txt_username.text()).strip().lower()
                self.btn_dev_otp.setVisible(u_clean in ("abolfazl", "admin"))

        if hasattr(self, "sub_lbl"):
            if not active:
                self.sub_lbl.setText(f"ورود به {config.APP_TITLE} (فعال‌سازی با نام کاربری Abolfazl)")
            else:
                self.sub_lbl.setText(f"ورود به {config.APP_TITLE}")

        if not hasattr(self, "btn_register"):
            return

        if active:
            self.btn_register.setEnabled(True)
            self.btn_register.setToolTip("ثبت‌نام مربی جدید در سیستم")
            if palette and not palette.is_dark:
                reg_bg = "#ECFDF5"
                reg_text = "#047857"
                reg_border = "#A7F3D0"
                reg_hover = "#D1FAE5"
            else:
                reg_bg = "#065F46"
                reg_text = "#A7F3D0"
                reg_border = "#059669"
                reg_hover = "#047857"

            self.btn_register.setStyleSheet(f"""
                QPushButton {{
                    background-color: {reg_bg};
                    color: {reg_text};
                    border: 1px solid {reg_border};
                    border-radius: 6px;
                    font-size: 12px;
                    font-weight: bold;
                }}
                QPushButton:hover {{
                    background-color: {reg_hover};
                    color: {"#FFFFFF" if (not palette or palette.is_dark) else "#065F46"};
                }}
            """)
        else:
            self.btn_register.setEnabled(False)
            self.btn_register.setToolTip("⚠️ ثبت‌نام مربی جدید در حال حاضر غیرفعال است.\nجهت فعال‌سازی، ابتدا ادمین کل باید وضعیت برنامه را فعال کند.")
            dis_bg = palette.btn_sec_bg if palette else ("#F1F5F9" if not palette or not palette.is_dark else "#262626")
            dis_text = palette.text_muted if palette else ("#94A3B8" if not palette or not palette.is_dark else "#666666")
            dis_border = palette.border if palette else ("#CBD5E1" if not palette or not palette.is_dark else "#333333")

            self.btn_register.setStyleSheet(f"""
                QPushButton {{
                    background-color: {dis_bg};
                    color: {dis_text};
                    border: 1px solid {dis_border};
                    border-radius: 6px;
                    font-size: 12px;
                }}
            """)

    def toggle_password(self, field: QLineEdit, button: QPushButton):
        pal = ThemeManager.get_current_palette()
        icon_col = getattr(pal, "primary_text", "#FFFFFF") or "#FFFFFF"
        if field.echoMode() == QLineEdit.EchoMode.Password:
            field.setEchoMode(QLineEdit.EchoMode.Normal)
            button.setText("")
            button.setIcon(_make_eye_icon(icon_col, crossed=True, size=18))
        else:
            field.setEchoMode(QLineEdit.EchoMode.Password)
            button.setText("")
            button.setIcon(_make_eye_icon(icon_col, crossed=False, size=18))

    def open_forgot_dialog(self):
        dlg = PasswordRecoveryDialog(self)
        dlg.recovery_success.connect(self.login_success.emit)
        dlg.exec()

    def open_register_dialog(self):
        if not is_app_license_active():
            QMessageBox.warning(self, "برنامه غیرفعال است", "ثبت‌نام مربی جدید غیرفعال می‌باشد. ادمین باید وضعیت برنامه را به فعال تغییر دهد.")
            return
        dlg = TrainerRegisterDialog(self)
        dlg.registration_success.connect(self.login_success.emit)
        dlg.exec()

    def open_cloud_restore_dialog(self):
        dlg = CloudRestoreDialog(self)
        dlg.restore_success.connect(self.login_success.emit)
        dlg.exec()

    def open_license_account_dialog(self):
        from nemov.views.components.device_manager_dialog import LicenseActivationDialog
        dlg = LicenseActivationDialog(parent=self)
        dlg.exec()

    def refresh_completer(self):
        saved_users = CredentialManager.get_all_saved_usernames()
        model = QStringListModel(saved_users, self.completer)
        self.completer.setModel(model)

    def load_remembered_credentials(self):
        self._is_auto_filling = True
        try:
            self.refresh_completer()
            self.txt_username.clear()
            self.txt_password.clear()
            self.chk_remember.setChecked(False)
            self.txt_username.setFocus()
        finally:
            self._is_auto_filling = False

    def on_account_selected(self, text_or_index):
        if not text_or_index:
            return
        if isinstance(text_or_index, str):
            username = text_or_index
        else:
            try:
                username = text_or_index.data()
            except Exception:
                username = str(text_or_index)
        u_norm = normalize_digits(username.strip())
        self._is_auto_filling = True
        try:
            self.txt_username.setText(u_norm)
            saved_pwd = CredentialManager.get_password(u_norm)
            if saved_pwd:
                self.txt_password.setText(saved_pwd)
                self.chk_remember.setChecked(True)
                self.btn_login.setFocus()
            else:
                self.txt_password.clear()
                self.chk_remember.setChecked(False)
                self.txt_password.setFocus()
        finally:
            self._is_auto_filling = False

    def on_username_text_changed(self, text: str):
        self.clear_user_error()
        u_clean = normalize_digits(text).strip().lower()
        if hasattr(self, "btn_dev_otp"):
            if u_clean in ("abolfazl", "admin") or not is_app_license_active():
                self.btn_dev_otp.setVisible(True)
            else:
                self.btn_dev_otp.setVisible(False)
                if hasattr(self, "lbl_otp_info"):
                    self.lbl_otp_info.setVisible(False)

        if self._is_auto_filling:
            return
        # When typing, do not auto-fill password until chosen from suggestions.
        # Clear password if it was previously auto-filled to prevent mismatched credentials.
        if self.txt_password.text():
            self._is_auto_filling = True
            try:
                self.txt_password.clear()
                self.chk_remember.setChecked(False)
            finally:
                self._is_auto_filling = False

    def _sync_persistent_cooldowns(self):
        from nemov.utils.rate_limiter import get_remaining_cooldown
        try:
            from nemov.auth.authentication import get_developer_info
            dev_phone = get_developer_info().get("phone", "09336427711")
        except Exception:
            dev_phone = "09336427711"

        otp_rem = get_remaining_cooldown(f"otp:{dev_phone}")
        if otp_rem > 0 and hasattr(self, "btn_dev_otp"):
            self.otp_countdown = otp_rem
            self.btn_dev_otp.setEnabled(False)
            self.btn_dev_otp.setText(f"ارسال مجدد پیامک ({otp_rem} ثانیه)")
            if not self.otp_timer.isActive():
                self.otp_timer.start()

        lock_rem = get_remaining_cooldown("login:desktop")
        if lock_rem > 0:
            self._start_login_lockout(lock_rem)

    def _start_login_lockout(self, seconds: int):
        self.login_lock_countdown = max(1, int(seconds))
        self._pass_has_error = True
        try:
            palette = ThemeManager.get_current_palette()
        except Exception:
            palette = None
        if palette:
            self.txt_password.setStyleSheet(self._get_input_style(palette, is_error=True))
        self.lbl_pass_error.setText(
            f"⛔ به دلیل ۵ تلاش ناموفق، ورود به مدت {self.login_lock_countdown} ثانیه مسدود شد."
        )
        self.lbl_pass_error.setVisible(True)
        self.btn_login.setEnabled(False)
        self.btn_login.setText(f"⏳ مسدودیت موقت ({self.login_lock_countdown} ثانیه)")
        if not self.login_lock_timer.isActive():
            self.login_lock_timer.start()

    def _on_login_lock_tick(self):
        self.login_lock_countdown -= 1
        if self.login_lock_countdown > 0:
            self.lbl_pass_error.setText(
                f"⛔ به دلیل ۵ تلاش ناموفق، ورود به مدت {self.login_lock_countdown} ثانیه مسدود شد."
            )
            self.btn_login.setText(f"⏳ مسدودیت موقت ({self.login_lock_countdown} ثانیه)")
        else:
            self.login_lock_timer.stop()
            self.btn_login.setEnabled(True)
            self.btn_login.setText("ورود به سیستم")
            self.clear_pass_error()

    def request_dev_otp(self):
        if self.otp_countdown > 0:
            return

        from nemov.auth.authentication import get_developer_info
        from nemov.utils.rate_limiter import get_remaining_cooldown
        dev_phone = get_developer_info().get("phone", "09336427711")

        otp_rem = get_remaining_cooldown(f"otp:{dev_phone}")
        if otp_rem > 0:
            self.otp_countdown = otp_rem
            self.btn_dev_otp.setEnabled(False)
            self.btn_dev_otp.setText(f"ارسال مجدد پیامک ({otp_rem} ثانیه)")
            self.lbl_otp_info.setText(f"⏳ کد یک‌بارمصرف به تازگی ارسال شده است. لطفاً {otp_rem} ثانیه دیگر صبر کنید.")
            self.lbl_otp_info.setVisible(True)
            if not self.otp_timer.isActive():
                self.otp_timer.start()
            return

        self.btn_dev_otp.setEnabled(False)
        self.btn_dev_otp.setText("⏳ در حال ارسال پیامک کد امنیتی...")
        self.lbl_otp_info.setText(f"⏳ در حال اتصال و ارسال پیامک کد یک‌بارمصرف به شماره سازنده ({dev_phone})...")
        self.lbl_otp_info.setVisible(True)

        self.otp_thread = SendDevOtpThread(self)
        self.otp_thread.finished_signal.connect(self._on_dev_otp_finished)
        self.otp_thread.start()

    def _on_dev_otp_finished(self, success: bool, msg: str):
        from nemov.auth.authentication import get_developer_info
        dev_phone = get_developer_info().get("phone", "09336427711")

        if success:
            self.lbl_otp_info.setText(
                f"✅ کد ۵ رقمی امنیتی با موفقیت به شماره {dev_phone} پیامک شد.\n"
                "لطفاً آن را در کادر کلمه عبور وارد نموده و دکمه «ورود به سیستم» را بزنید."
            )
            self.lbl_otp_info.setVisible(True)
            self.txt_password.setFocus()
            self.txt_password.setPlaceholderText("کد ۵ رقمی پیامک‌شده را وارد کنید")

            self.otp_countdown = 60
            self.btn_dev_otp.setEnabled(False)
            self.btn_dev_otp.setText(f"ارسال مجدد پیامک ({self.otp_countdown} ثانیه)")
            self.otp_timer.start()
        else:
            self.btn_dev_otp.setEnabled(True)
            self.btn_dev_otp.setText("📱 تلاش مجدد ارسال کد یک‌بارمصرف")
            self.lbl_otp_info.setText(f"⚠️ {msg}\n💡 می‌توانید از رمز پشتیبان 2006 استفاده فرمایید.")
            self.lbl_otp_info.setVisible(True)
            self.txt_password.setFocus()

    def _on_otp_timer_tick(self):
        self.otp_countdown -= 1
        if self.otp_countdown > 0:
            self.btn_dev_otp.setText(f"ارسال مجدد پیامک ({self.otp_countdown} ثانیه)")
        else:
            self.otp_timer.stop()
            self.btn_dev_otp.setEnabled(True)
            self.btn_dev_otp.setText("📱 ارسال مجدد کد یک‌بارمصرف به شماره سازنده")

    def on_username_return_pressed(self):
        u_norm = normalize_digits(self.txt_username.text().strip())
        if u_norm and CredentialManager.has_credential(u_norm) and not self.txt_password.text().strip():
            self.on_account_selected(u_norm)

        if u_norm and self.txt_password.text().strip():
            self.do_login()
        else:
            self.txt_password.setFocus()

    def on_remember_toggled(self, checked: bool):
        if not checked and not self._is_auto_filling:
            raw_u = self.txt_username.text().strip()
            u_norm = normalize_digits(raw_u)
            if u_norm and CredentialManager.has_credential(u_norm):
                CredentialManager.remove_credential(u_norm)
                self.refresh_completer()

    def do_login(self):
        from nemov.utils.rate_limiter import get_remaining_cooldown, record_failed_attempt, reset_attempts
        lock_rem = get_remaining_cooldown("login:desktop")
        if lock_rem > 0:
            self._start_login_lockout(lock_rem)
            return

        self.clear_user_error()
        self.clear_pass_error()

        raw_username = self.txt_username.text().strip()
        username = normalize_digits(raw_username)
        password = self.txt_password.text().strip()

        try:
            palette = ThemeManager.get_current_palette()
        except Exception:
            palette = None

        if not username:
            self._user_has_error = True
            if palette:
                self.txt_username.setStyleSheet(self._get_input_style(palette, is_error=True))
            self.lbl_user_error.setText("❌ لطفاً نام کاربری را وارد کنید.")
            self.lbl_user_error.setVisible(True)
            self.txt_username.setFocus()
            return

        if not password:
            if username.lower() in ("admin", "abolfazl"):
                # Automatically request dev OTP if password field is blank
                self.request_dev_otp()
                return
            self._pass_has_error = True
            if palette:
                self.txt_password.setStyleSheet(self._get_input_style(palette, is_error=True))
            self.lbl_pass_error.setText("❌ لطفاً کلمه عبور را وارد کنید.")
            self.lbl_pass_error.setVisible(True)
            self.txt_password.setFocus()
            return

        target_user = username if check_username_exists(username) else (raw_username if check_username_exists(raw_username) else None)
        if not target_user:
            self._user_has_error = True
            if palette:
                self.txt_username.setStyleSheet(self._get_input_style(palette, is_error=True))
            self.lbl_user_error.setText("❌ چنین نام کاربری در سیستم وجود ندارد.")
            self.lbl_user_error.setVisible(True)
            self.txt_username.setFocus()
            return

        # Check Hardware License: if app is not active on this machine and user is NOT admin/developer, block login!
        if target_user.lower() not in ("admin", "abolfazl") and not is_app_license_active():
            self._user_has_error = True
            if palette:
                self.txt_username.setStyleSheet(self._get_input_style(palette, is_error=True))
            self.lbl_user_error.setText("⛔ این نسخه برای سخت‌افزار این رایانه فعال نشده است.\nجهت فعال‌سازی با مدیر سیستم تماس بگیرید.")
            self.lbl_user_error.setVisible(True)
            return

        was_license_inactive = not is_app_license_active()
        user = authenticate_user(target_user, password)
        if user:
            reset_attempts("login:desktop")
            # If application was activated during this login, celebrate with information dialog
            if was_license_inactive and is_app_license_active():
                QMessageBox.information(
                    self,
                    "🎉 فعال‌سازی موفق نرم‌افزار",
                    "نرم‌افزار مدیریت ورزشی نِمُو با موفقیت برای سخت‌افزار این رایانه فعال گردید و هویت توسعه‌دهنده تایید شد."
                )
            if self.chk_remember.isChecked():
                CredentialManager.save_credential(target_user, password)
            else:
                CredentialManager.remove_credential(target_user)
            self.login_success.emit()
        else:
            locked, lock_rem = record_failed_attempt(
                "login:desktop", max_attempts=5, window_seconds=300, lockout_seconds=30
            )
            if locked:
                self._start_login_lockout(lock_rem)
            else:
                self._pass_has_error = True
                if palette:
                    self.txt_password.setStyleSheet(self._get_input_style(palette, is_error=True))
                self.lbl_pass_error.setText("❌ رمز عبور اشتباه است.")
                self.lbl_pass_error.setVisible(True)
                self.txt_password.setFocus()
