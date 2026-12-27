from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QWidget
)
from PyQt6.QtCore import Qt, QTimer, QElapsedTimer, QRectF, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from nemov.utils.theme_manager import ThemeManager

_PERSIAN_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def _interpolate_countdown_color(progress: float, is_dark: bool) -> QColor:
    """Linearly interpolates countdown accent from Amber (progress=1.0) to Red (progress=0.0)."""
    p = max(0.0, min(1.0, float(progress)))
    t = 1.0 - p
    if is_dark:
        r0, g0, b0 = 255, 167, 38   # #FFA726
        r1, g1, b1 = 239, 68, 68    # #EF4444
    else:
        r0, g0, b0 = 217, 119, 6    # #D97706
        r1, g1, b1 = 220, 38, 38    # #DC2626
    r = int(round(r0 + (r1 - r0) * t))
    g = int(round(g0 + (g1 - g0) * t))
    b = int(round(b0 + (b1 - b0) * t))
    return QColor(r, g, b)


class _CountdownRingWidget(QWidget):
    """Crisp vector circular countdown ring displaying remaining seconds in Persian digits."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(24, 24)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._progress: float = 1.0
        self._remaining_seconds: int = 5
        self._accent_color: QColor = _interpolate_countdown_color(1.0, True)
        self._track_color: QColor = QColor(229, 57, 53, 56)

    def set_state(self, progress: float, remaining_seconds: int, accent_color: QColor, track_color: QColor):
        self._progress = max(0.0, min(1.0, float(progress)))
        self._remaining_seconds = max(0, int(remaining_seconds))
        self._accent_color = QColor(accent_color)
        self._track_color = QColor(track_color)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        pen_w = 2.4
        pad = pen_w / 2.0 + 0.8
        rect = QRectF(pad, pad, self.width() - 2.0 * pad, self.height() - 2.0 * pad)

        # Full circular track
        track_pen = QPen(self._track_color, pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)

        # Active arc starting at 12 o'clock (90 * 16)
        span_angle = int(round(360 * 16 * self._progress))
        if span_angle > 0:
            arc_pen = QPen(self._accent_color, pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            p.drawArc(rect, 90 * 16, span_angle)

        # Centered bold Persian digit
        f = QFont(self.font())
        f.setBold(True)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(self._accent_color)
        digit_txt = str(self._remaining_seconds).translate(_PERSIAN_DIGITS)
        p.drawText(QRectF(0, 0.5, self.width(), self.height()), int(Qt.AlignmentFlag.AlignCenter), digit_txt)
        p.end()


class UndoDeleteBanner(QFrame):
    """
    A 5-second countdown notification banner that allows coaches to Undo accidental deletions.
    If 'بازگردانی' is clicked within the countdown, the deletion is cancelled.
    If the countdown expires or 'تأیید فوری' is clicked, the deletion is permanently committed.
    """
    undone = pyqtSignal()
    committed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.remaining_seconds = 5
        self.total_seconds = 5
        self.pending_items = []
        self.on_commit_callback = None
        self.on_undo_callback = None

        self._progress = 1.0
        self._is_dark = True
        self._track_color = QColor(229, 57, 53, 56)
        self._accent_color = _interpolate_countdown_color(1.0, True)
        self._last_cd_hex = ""

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._on_tick)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._elapsed = QElapsedTimer()

        self.init_ui()
        self._apply_theme_style()
        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass
        self.hide()

    def _on_theme_changed(self, _theme_key: str):
        try:
            self._apply_theme_style()
        except RuntimeError:
            pass

    def _apply_theme_style(self):
        pal = ThemeManager.get_current_palette()
        r_bg, _r_fg, _r_bd, _ = ThemeManager.get_tone_colors("rose", pal)
        self._is_dark = bool(pal.is_dark)
        banner_bg = "#261616" if self._is_dark else r_bg
        border_rgba = "rgba(229, 57, 53, 0.40)" if self._is_dark else "rgba(220, 38, 38, 0.32)"
        self._track_color = QColor(229, 57, 53, 56) if self._is_dark else QColor(220, 38, 38, 41)

        self.setStyleSheet(f"""
            QFrame#undo_banner {{
                background-color: {banner_bg};
                border: 1px solid {border_rgba};
                border-radius: 8px;
            }}
            QLabel {{
                color: {pal.text_primary};
                font-size: 13px;
                font-weight: 500;
                background: transparent;
                border: none;
            }}
            QPushButton#btn_undo {{
                background-color: #10B981;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 6px 14px;
                font-weight: bold;
                font-size: 12px;
            }}
            QPushButton#btn_undo:hover {{
                background-color: #059669;
            }}
            QPushButton#btn_dismiss {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 6px;
                padding: 6px 12px;
                font-size: 12px;
            }}
            QPushButton#btn_dismiss:hover {{
                color: {pal.text_primary};
                border-color: {pal.border};
                background-color: {pal.btn_sec_hover};
            }}
        """)
        self._last_cd_hex = ""
        self._refresh_visual_progress()

    def _refresh_visual_progress(self):
        self._accent_color = _interpolate_countdown_color(self._progress, self._is_dark)
        cd_hex = self._accent_color.name()
        if hasattr(self, "lbl_countdown") and cd_hex != self._last_cd_hex:
            self._last_cd_hex = cd_hex
            self.lbl_countdown.setStyleSheet(f"color: {cd_hex}; font-weight: bold; background: transparent; border: none;")
        if hasattr(self, "ring_widget"):
            self.ring_widget.set_state(self._progress, self.remaining_seconds, self._accent_color, self._track_color)
        self.update()

    def init_ui(self):
        self.setObjectName("undo_banner")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 10)
        layout.setSpacing(10)

        self.lbl_message = QLabel("🗑️ موارد انتخاب‌شده حذف شدند.")
        self.ring_widget = _CountdownRingWidget(self)
        self.lbl_countdown = QLabel("فرصت بازگردانی: ۵ ثانیه")

        self.btn_undo = QPushButton("↺ بازگردانی (Undo)")
        self.btn_undo.setObjectName("btn_undo")
        self.btn_undo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_undo.clicked.connect(self.trigger_undo)

        self.btn_dismiss = QPushButton("✕ تأیید فوری")
        self.btn_dismiss.setObjectName("btn_dismiss")
        self.btn_dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dismiss.setToolTip("حذف دائمی بدون معطلی ۵ ثانیه‌ای")
        self.btn_dismiss.clicked.connect(self.commit_now)

        layout.addWidget(self.lbl_message)
        layout.addWidget(self.ring_widget, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.lbl_countdown)
        layout.addStretch()
        layout.addWidget(self.btn_undo)
        layout.addWidget(self.btn_dismiss)

    def start_countdown(self, item_count: int, pending_items: list, on_commit, on_undo, item_label: str = "مورد", duration_seconds: int = 5):
        """
        Starts the 5-second undo countdown.
        """
        # If there's an existing countdown running, commit it first
        if self.timer.isActive():
            self.commit_now()

        self.total_seconds = duration_seconds
        self.remaining_seconds = duration_seconds
        self.pending_items = list(pending_items)
        self.on_commit_callback = on_commit
        self.on_undo_callback = on_undo
        self.item_label = item_label

        fa_count = str(item_count).translate(_PERSIAN_DIGITS)
        fa_sec = str(self.remaining_seconds).translate(_PERSIAN_DIGITS)
        self.lbl_message.setText(f"🗑️ تعداد {fa_count} {item_label} حذف شد.")
        self.lbl_countdown.setText(f"فرصت بازگردانی: {fa_sec} ثانیه")

        self._progress = 1.0
        self._elapsed.start()
        self._refresh_visual_progress()

        self.show()
        self.timer.start()
        self._anim_timer.start()

    def _on_anim_tick(self):
        if not self.timer.isActive() or self.total_seconds <= 0:
            if self._anim_timer.isActive():
                self._anim_timer.stop()
            return
        elapsed_ms = self._elapsed.elapsed()
        total_ms = max(1, int(self.total_seconds * 1000))
        self._progress = max(0.0, min(1.0, 1.0 - (elapsed_ms / total_ms)))
        self._refresh_visual_progress()

    def _on_tick(self):
        self.remaining_seconds -= 1
        if self.remaining_seconds <= 0:
            self.commit_now()
        else:
            fa_sec = str(self.remaining_seconds).translate(_PERSIAN_DIGITS)
            self.lbl_countdown.setText(f"فرصت بازگردانی: {fa_sec} ثانیه")
            self._progress = min(self._progress, self.remaining_seconds / max(1, self.total_seconds))
            self._refresh_visual_progress()

    def trigger_undo(self):
        """Cancels deletion and restores items."""
        if self.timer.isActive():
            self.timer.stop()
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        self.hide()
        items_to_restore = list(self.pending_items)
        self.pending_items = []
        if self.on_undo_callback:
            self.on_undo_callback(items_to_restore)
        self.undone.emit()

    def commit_now(self):
        """Permanently commits the deletion."""
        if self.timer.isActive():
            self.timer.stop()
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        self.hide()
        items_to_delete = list(self.pending_items)
        self.pending_items = []
        if self.on_commit_callback:
            self.on_commit_callback(items_to_delete)
        self.committed.emit()

    def hideEvent(self, event):
        if hasattr(self, "_anim_timer") and self._anim_timer.isActive():
            self._anim_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        inner_rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        if inner_rect.width() <= 0 or inner_rect.height() <= 0:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        clip_path = QPainterPath()
        clip_path.addRoundedRect(inner_rect, 7.0, 7.0)
        p.setClipPath(clip_path)

        bar_h = 3.0
        bar_y = inner_rect.bottom() - bar_h
        track_rect = QRectF(inner_rect.left(), bar_y, inner_rect.width(), bar_h)
        p.fillRect(track_rect, self._track_color)

        fill_w = inner_rect.width() * max(0.0, min(1.0, self._progress))
        if fill_w > 0.0:
            fill_rect = QRectF(inner_rect.right() - fill_w, bar_y, fill_w, bar_h)
            p.fillRect(fill_rect, self._accent_color)

        p.end()
