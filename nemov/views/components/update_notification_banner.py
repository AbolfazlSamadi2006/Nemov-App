"""Global clickable banner shown below the header bar when a newer Nemov release is detected."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton


class UpdateNotificationBanner(QFrame):
    """Slim clickable notification strip alerting the coach to an available GitHub release."""

    open_update_requested = pyqtSignal()
    dismiss_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("update_notification_banner")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 4, 14, 4)
        layout.setSpacing(10)

        self.lbl_message = QLabel("")
        self.lbl_message.setWordWrap(False)
        self.lbl_message.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self.lbl_message.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.lbl_message, 1)

        self.btn_open = QPushButton("⬇️ مشاهده و دریافت")
        self.btn_open.setObjectName("update_banner_open_btn")
        self.btn_open.setFixedHeight(28)
        self.btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open.clicked.connect(self.open_update_requested.emit)
        layout.addWidget(self.btn_open, 0)

        self.btn_close = QPushButton("✕")
        self.btn_close.setObjectName("update_banner_close_btn")
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setToolTip("بستن اعلان")
        self.btn_close.clicked.connect(self.dismiss_requested.emit)
        layout.addWidget(self.btn_close, 0)

        self.apply_theme()
        self.setVisible(False)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint())
            if child is not self.btn_close:
                self.open_update_requested.emit()
                event.accept()
                return
        super().mousePressEvent(event)

    def show_update(self, info: dict) -> None:
        tag_name = str((info or {}).get("tag_name") or "").strip() or "جدید"
        self.lbl_message.setText(
            f"🚀 نسخه جدید نِمو (\u200E{tag_name}\u200E) منتشر شد! برای مشاهده تغییرات و دریافت کلیک کنید."
        )
        self.apply_theme()
        self.setVisible(True)

    def hide_banner(self) -> None:
        self.setVisible(False)

    def apply_theme(self) -> None:
        is_dark = True
        try:
            from nemov.utils.theme_manager import ThemeManager
            pal = ThemeManager.get_current_palette()
            if pal is not None:
                is_dark = bool(pal.is_dark)
        except Exception:
            pass

        if is_dark:
            bg = "#064E3B"
            border = "#10B981"
            fg = "#ECFDF5"
            open_bg = "#10B981"
            open_hover = "#34D399"
            open_fg = "#022C22"
            close_bg = "rgba(255, 255, 255, 0.10)"
            close_hover = "rgba(239, 68, 68, 0.85)"
            close_fg = "#ECFDF5"
        else:
            bg = "#ECFDF5"
            border = "#10B981"
            fg = "#065F46"
            open_bg = "#059669"
            open_hover = "#047857"
            open_fg = "#FFFFFF"
            close_bg = "rgba(6, 95, 70, 0.10)"
            close_hover = "#DC2626"
            close_fg = "#065F46"

        self.setStyleSheet(f"""
            QFrame#update_notification_banner {{
                background-color: {bg};
                border-bottom: 1px solid {border};
            }}
            QFrame#update_notification_banner QLabel {{
                color: {fg};
                font-size: 12px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QPushButton#update_banner_open_btn {{
                background-color: {open_bg};
                color: {open_fg};
                border: none;
                border-radius: 6px;
                padding: 3px 12px;
                font-size: 11px;
                font-weight: bold;
            }}
            QPushButton#update_banner_open_btn:hover {{
                background-color: {open_hover};
            }}
            QPushButton#update_banner_close_btn {{
                background-color: {close_bg};
                color: {close_fg};
                border: none;
                border-radius: 6px;
                font-size: 11px;
                font-weight: bold;
                padding: 0px;
            }}
            QPushButton#update_banner_close_btn:hover {{
                background-color: {close_hover};
                color: #FFFFFF;
            }}
        """)
