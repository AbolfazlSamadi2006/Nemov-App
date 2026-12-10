from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from nemov.utils.theme_manager import ThemeManager


class DraftBanner(QFrame):
    """
    Slim in-form status banner shown when returning to an abandoned or restored draft,
    allowing coaches to either dismiss the banner and continue editing or permanently discard.
    """

    discard_clicked = pyqtSignal()
    dismiss_clicked = pyqtSignal()

    DEFAULT_MESSAGE = "📝 پیش‌نویس ناتمام"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("draft_banner")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(42)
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
        layout.setSpacing(8)

        self.lbl_message = QLabel(self.DEFAULT_MESSAGE)
        layout.addWidget(self.lbl_message, 1)

        self.btn_dismiss = QPushButton("ادامه ویرایش ✕")
        self.btn_dismiss.setObjectName("btn_dismiss_draft")
        self.btn_dismiss.setFixedHeight(28)
        self.btn_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dismiss.setToolTip("بستن نوار و ادامه ویرایش (پیش‌نویس حفظ می‌شود)")
        self.btn_dismiss.clicked.connect(self.dismiss_clicked.emit)
        layout.addWidget(self.btn_dismiss)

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
        b_bg, b_fg, b_bd, b_hv = ThemeManager.get_tone_colors("blue", pal)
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
            QPushButton#btn_dismiss_draft {{
                background-color: transparent;
                color: {b_fg};
                border: 1px solid {b_bd};
                border-radius: 6px;
                padding: 2px 10px;
                font-size: 11px;
                font-weight: bold;
            }}
            QPushButton#btn_dismiss_draft:hover {{
                background-color: {b_hv};
                color: #FFFFFF;
                border-color: {b_hv};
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

    def show_banner(self, title: str = "", summary: str = "", time_label: str = ""):
        clean = (title or "").strip()
        clean_summary = (summary or "").strip()
        clean_time = (time_label or "").strip()

        parts = [f"📝 پیش‌نویس رهاشده: {clean}" if clean else self.DEFAULT_MESSAGE]
        if clean_summary and clean_summary not in clean:
            parts.append(f" — {clean_summary}")
        if clean_time:
            if clean_time == "از نشست قبلی":
                parts.append(" • از نشست قبلی")
            else:
                parts.append(f" • آخرین ویرایش: {clean_time}")

        full_text = "".join(parts)
        self.lbl_message.setText(full_text)
        self.lbl_message.setToolTip(full_text)
        self.show()

    def hide_banner(self):
        self.hide()
