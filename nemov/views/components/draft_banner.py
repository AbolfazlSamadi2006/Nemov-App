from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from nemov.utils.theme_manager import ThemeManager


class DraftBanner(QFrame):
    """
    Slim in-form status banner shown while an active/restored draft exists,
    allowing coaches to permanently discard unsaved draft work in place.
    """

    discard_clicked = pyqtSignal()

    DEFAULT_MESSAGE = "📝 پیش‌نویس ناتمام در حال ویرایش (ذخیره خودکار فعال)"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("draft_banner")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(40)
        self._init_ui()
        self._apply_theme_style()
        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass
        self.hide()

    def _init_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 4, 12, 4)
        layout.setSpacing(10)

        self.lbl_message = QLabel(self.DEFAULT_MESSAGE)
        layout.addWidget(self.lbl_message)
        layout.addStretch(1)

        self.btn_discard = QPushButton("🗑️ صرف‌نظر از پیش‌نویس")
        self.btn_discard.setObjectName("btn_discard_draft")
        self.btn_discard.setFixedHeight(28)
        self.btn_discard.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_discard.setToolTip("حذف همیشگی این پیش‌نویس و بازگشت فرم به حالت خام")
        self.btn_discard.clicked.connect(self.discard_clicked.emit)
        layout.addWidget(self.btn_discard)

    def _on_theme_changed(self, _theme_key: str):
        try:
            self._apply_theme_style()
        except RuntimeError:
            pass

    def _apply_theme_style(self):
        pal = ThemeManager.get_current_palette()
        b_bg, b_fg, b_bd, _ = ThemeManager.get_tone_colors("blue", pal)
        r_bg, r_fg, r_bd, r_hv = ThemeManager.get_tone_colors("rose", pal)

        self.setStyleSheet(f"""
            QFrame#draft_banner {{
                background-color: {b_bg};
                border: 1px solid {b_bd};
                border-radius: 8px;
            }}
            QFrame#draft_banner QLabel {{
                color: {b_fg};
                font-size: 12px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QPushButton#btn_discard_draft {{
                background-color: {r_bg};
                color: {r_fg};
                border: 1px solid {r_bd};
                border-radius: 6px;
                padding: 2px 10px;
                font-size: 11px;
                font-weight: bold;
            }}
            QPushButton#btn_discard_draft:hover {{
                background-color: {r_hv};
                color: #FFFFFF;
                border-color: {r_hv};
            }}
        """)

    def show_banner(self, title: str = ""):
        clean = (title or "").strip()
        if clean:
            self.lbl_message.setText(f"📝 پیش‌نویس ناتمام: {clean} — ذخیره خودکار فعال")
        else:
            self.lbl_message.setText(self.DEFAULT_MESSAGE)
        self.show()

    def hide_banner(self):
        self.hide()
