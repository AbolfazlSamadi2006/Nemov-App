# -*- coding: utf-8 -*-
"""
nemov/utils/smart_tooltip.py
Application-wide warm-group sliding tooltip engine for Nemov.

Features:
- Cold hover delay (350ms) with subtle fade-in (110ms OutCubic) so casual cursor sweeps stay calm.
- Warm adjacent transitions: 140ms leave grace prevents flicker across button gaps; 300ms warm
  window lets re-entry show immediately (0ms). Moving to another tooltipped widget while open
  reuses the single bubble and smoothly glides (120ms OutCubic) with zero delay.
- Frameless, translucent, rounded modern bubble matching Dark/Light themes with crisp pointer
  triangle, RTL Persian word-wrapping, and screen-edge clamping.
- Suppresses Qt's native QToolTip only for widgets with non-empty toolTip() so item-view/model
  tooltips continue working natively.
- Full PyQt6 sip.isdeleted guards across all timers and widget references.
"""
from __future__ import annotations

import time
from typing import Optional, Tuple

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import QApplication, QWidget

try:
    from PyQt6 import sip as _sip
except ImportError:
    _sip = None

COLD_DELAY_MS = 350
LEAVE_GRACE_MS = 140
WARM_WINDOW_MS = 300
GLIDE_DURATION_MS = 120
FADE_DURATION_MS = 110


def _is_alive(obj: Optional[QObject]) -> bool:
    if obj is None:
        return False
    if _sip is not None:
        try:
            return not _sip.isdeleted(obj)
        except Exception:
            return False
    return True


class _SmartTooltipBubble(QWidget):
    """Single reusable modern translucent tooltip bubble with smooth glide & fade animations."""

    def __init__(self):
        super().__init__(None)
        self.setObjectName("_nemov_smart_tooltip_bubble")
        self.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self._text: str = ""
        self._arrow_above: bool = True  # True => bubble sits below target, pointer on top edge
        self._arrow_x: float = 20.0
        self._shadow_pad: int = 6
        self._arrow_h: int = 5
        self._radius: float = 8.0
        self._max_text_w: int = 280
        self._pad_x: int = 10
        self._pad_y: int = 6

        self._font = QFont("Vazirmatn")
        self._font.setPixelSize(11)
        self._font.setWeight(QFont.Weight.Medium)

        self._pos_anim = QPropertyAnimation(self, b"pos", self)
        self._pos_anim.setDuration(GLIDE_DURATION_MS)
        self._pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(FADE_DURATION_MS)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def current_text(self) -> str:
        return self._text

    def _compute_size(self, text: str) -> QSize:
        fm = QFontMetrics(self._font)
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignCenter)
        rect = fm.boundingRect(QRect(0, 0, self._max_text_w, 1000), flags, text)
        body_w = max(28, rect.width() + 2 * self._pad_x)
        body_h = max(22, rect.height() + 2 * self._pad_y)
        total_w = body_w + 2 * self._shadow_pad
        total_h = body_h + self._arrow_h + 2 * self._shadow_pad
        return QSize(total_w, total_h)

    def compute_target_geometry(self, target: QWidget, size: QSize) -> Tuple[QPoint, bool, float]:
        t_top_left = target.mapToGlobal(QPoint(0, 0))
        t_rect = QRect(t_top_left, target.size())

        screen = None
        try:
            screen = target.screen()
        except Exception:
            screen = None
        if screen is None:
            screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)

        w, h = size.width(), size.height()
        target_cx = t_rect.left() + t_rect.width() / 2.0

        # Default: below target; flip above if overflowing bottom of available screen geometry
        arrow_above = True
        y = t_rect.bottom() + 4 - self._shadow_pad
        if y + h > avail.bottom() - 4:
            space_above = t_rect.top() - avail.top()
            space_below = avail.bottom() - t_rect.bottom()
            if space_above > space_below:
                arrow_above = False
                y = t_rect.top() - h + self._shadow_pad - 4

        min_y = avail.top() + 4 - self._shadow_pad
        max_y = max(min_y, avail.bottom() - h - 4 + self._shadow_pad)
        y = max(min_y, min(max_y, y))

        x = int(round(target_cx - w / 2.0))
        min_x = avail.left() + 4 - self._shadow_pad
        max_x = max(min_x, avail.right() - w - 4 + self._shadow_pad)
        x = max(min_x, min(max_x, x))

        min_ax = float(self._shadow_pad + 12)
        max_ax = max(min_ax, float(w - self._shadow_pad - 12))
        arrow_x = max(min_ax, min(max_ax, float(target_cx - x)))
        return QPoint(int(x), int(y)), arrow_above, arrow_x

    def show_for_widget(self, target: QWidget, text: str, glide: bool) -> None:
        if not _is_alive(target):
            return
        self._text = text
        sz = self._compute_size(text)
        target_pos, arrow_above, arrow_x = self.compute_target_geometry(target, sz)
        self._arrow_above = arrow_above
        self._arrow_x = arrow_x
        self.resize(sz)

        if glide and self.isVisible():
            if self._fade_anim.state() == QPropertyAnimation.State.Running:
                self._fade_anim.stop()
            if self._pos_anim.state() == QPropertyAnimation.State.Running:
                self._pos_anim.stop()
            self.setWindowOpacity(1.0)
            self._pos_anim.setStartValue(self.pos())
            self._pos_anim.setEndValue(target_pos)
            self._pos_anim.start()
            self.raise_()
            self.update()
            return

        if self._pos_anim.state() == QPropertyAnimation.State.Running:
            self._pos_anim.stop()
        if self._fade_anim.state() == QPropertyAnimation.State.Running:
            self._fade_anim.stop()
        self.move(target_pos)
        try:
            self.setWindowOpacity(0.0)
        except Exception:
            pass
        self.show()
        self.raise_()
        self.update()
        try:
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        except Exception:
            try:
                self.setWindowOpacity(1.0)
            except Exception:
                pass

    def hide_bubble(self) -> None:
        if self._pos_anim.state() == QPropertyAnimation.State.Running:
            self._pos_anim.stop()
        if self._fade_anim.state() == QPropertyAnimation.State.Running:
            self._fade_anim.stop()
        if self.isVisible():
            self.hide()

    def _resolve_colors(self) -> Tuple[QColor, QColor, QColor, QColor]:
        is_dark = True
        try:
            from nemov.utils.theme_manager import ThemeManager
            pal = ThemeManager.get_current_palette()
            is_dark = bool(getattr(pal, "is_dark", True))
        except Exception:
            pass
        bg = QColor("#24262B") if is_dark else QColor("#0F172A")
        bd = QColor("#3F4451") if is_dark else QColor("#334155")
        fg = QColor("#F8FAFC")
        shadow = QColor(0, 0, 0, 75 if is_dark else 45)
        return bg, bd, fg, shadow

    def paintEvent(self, _event) -> None:
        if not self._text:
            return
        bg, bd, fg, shadow = self._resolve_colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        sp = float(self._shadow_pad)
        ah = float(self._arrow_h)
        bw = float(self.width()) - 2.0 * sp
        bh = float(self.height()) - 2.0 * sp - ah
        bx = sp
        by = sp + ah if self._arrow_above else sp
        r = QRectF(bx, by, bw, bh)

        # Soft drop shadow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shadow)
        p.drawRoundedRect(QRectF(bx, by + 2.0, bw, bh), self._radius, self._radius)

        # Rounded body + crisp 1px border
        p.setBrush(bg)
        p.setPen(QPen(bd, 1.0))
        p.drawRoundedRect(r, self._radius, self._radius)

        # Pointer triangle seamlessly blended into body
        ax = self._arrow_x
        tri = QPainterPath()
        if self._arrow_above:
            tri.moveTo(ax - 5.0, by + 0.5)
            tri.lineTo(ax, by - ah)
            tri.lineTo(ax + 5.0, by + 0.5)
            tri.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawPath(tri)
            p.setPen(QPen(bd, 1.0))
            p.drawLine(QPointF(ax - 5.0, by), QPointF(ax, by - ah))
            p.drawLine(QPointF(ax, by - ah), QPointF(ax + 5.0, by))
        else:
            bot = by + bh
            tri.moveTo(ax - 5.0, bot - 0.5)
            tri.lineTo(ax, bot + ah)
            tri.lineTo(ax + 5.0, bot - 0.5)
            tri.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawPath(tri)
            p.setPen(QPen(bd, 1.0))
            p.drawLine(QPointF(ax - 5.0, bot), QPointF(ax, bot + ah))
            p.drawLine(QPointF(ax, bot + ah), QPointF(ax + 5.0, bot))

        # Crisp RTL word-wrapped Persian text
        p.setFont(self._font)
        p.setPen(fg)
        text_r = r.adjusted(self._pad_x - 2, self._pad_y - 2, -(self._pad_x - 2), -(self._pad_y - 2))
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignCenter)
        p.drawText(text_r, flags, self._text)
        p.end()


class SmartTooltipManager(QObject):
    """Global application event filter coordinating cold delay, warm switching, and smooth glide."""

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._bubble: Optional[_SmartTooltipBubble] = None
        self._active_widget: Optional[QWidget] = None
        self._pending_widget: Optional[QWidget] = None
        self._last_hide_ts: float = 0.0

        self._show_timer = QTimer(self)
        self._show_timer.setSingleShot(True)
        self._show_timer.setInterval(COLD_DELAY_MS)
        self._show_timer.timeout.connect(self._on_show_timeout)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(LEAVE_GRACE_MS)
        self._hide_timer.timeout.connect(self._on_hide_timeout)

    def _ensure_bubble(self) -> _SmartTooltipBubble:
        if not _is_alive(self._bubble):
            self._bubble = _SmartTooltipBubble()
        return self._bubble

    def refresh_theme(self) -> None:
        if _is_alive(self._bubble) and self._bubble.isVisible():
            self._bubble.update()

    def _resolve_tooltip_widget(self, widget: QWidget) -> Optional[QWidget]:
        if not _is_alive(widget):
            return None
        tip = str(widget.toolTip() or "").strip()
        if tip:
            return widget
        # Walk up at most 2 ancestors ONLY when widget is mouse-transparent (e.g. icon QLabel inside QPushButton)
        cur = widget
        for _ in range(2):
            if not cur.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents):
                break
            parent = cur.parentWidget()
            if not _is_alive(parent):
                break
            if str(parent.toolTip() or "").strip():
                return parent
            cur = parent
        return None

    def _is_bubble_visible(self) -> bool:
        return _is_alive(self._bubble) and self._bubble.isVisible()

    def _show_now(self, target: QWidget, glide: bool) -> None:
        if not _is_alive(target) or not target.isVisible():
            return
        tip = str(target.toolTip() or "").strip()
        if not tip:
            return
        self._show_timer.stop()
        self._hide_timer.stop()
        self._pending_widget = None
        self._active_widget = target
        bubble = self._ensure_bubble()
        bubble.show_for_widget(target, tip, glide=glide)

    def _hide_now(self, record_warm: bool) -> None:
        self._show_timer.stop()
        self._hide_timer.stop()
        self._pending_widget = None
        was_visible = self._is_bubble_visible()
        if _is_alive(self._bubble):
            self._bubble.hide_bubble()
        self._active_widget = None
        if record_warm and was_visible:
            self._last_hide_ts = time.monotonic()

    def _on_show_timeout(self) -> None:
        target = self._pending_widget
        self._pending_widget = None
        if not _is_alive(target) or not target.isVisible():
            return
        self._show_now(target, glide=self._is_bubble_visible())

    def _on_hide_timeout(self) -> None:
        self._hide_now(record_warm=True)

    def eventFilter(self, obj, event):
        if event is None or not isinstance(obj, QWidget):
            return super().eventFilter(obj, event)
        if not _is_alive(obj):
            return False
        if isinstance(obj, _SmartTooltipBubble):
            return False
        if obj.windowType() == Qt.WindowType.ToolTip:
            return False

        etype = event.type()
        if etype == QEvent.Type.ToolTip:
            target = self._resolve_tooltip_widget(obj)
            if target is not None:
                # Suppress native ugly QToolTip & show our modern bubble if not already shown
                if not (self._is_bubble_visible() and self._active_widget is target):
                    self._show_now(target, glide=self._is_bubble_visible())
                return True
            return False

        if etype == QEvent.Type.Enter:
            target = self._resolve_tooltip_widget(obj)
            if target is not None and target.isVisible():
                self._hide_timer.stop()
                if self._is_bubble_visible():
                    if self._active_widget is not target:
                        self._show_now(target, glide=True)
                elif self._last_hide_ts > 0.0 and (time.monotonic() - self._last_hide_ts) * 1000.0 <= WARM_WINDOW_MS:
                    self._show_now(target, glide=False)
                else:
                    self._pending_widget = target
                    self._show_timer.start(COLD_DELAY_MS)
            return False

        if etype == QEvent.Type.Leave:
            if obj is self._pending_widget:
                self._show_timer.stop()
                self._pending_widget = None
            if obj is self._active_widget and self._is_bubble_visible():
                self._hide_timer.start(LEAVE_GRACE_MS)
            return False

        if etype in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel,
            QEvent.Type.WindowDeactivate,
            QEvent.Type.ApplicationDeactivate,
        ):
            if self._show_timer.isActive() or self._is_bubble_visible():
                self._hide_now(record_warm=False)
            return False

        if etype == QEvent.Type.Hide:
            if obj is self._pending_widget:
                self._show_timer.stop()
                self._pending_widget = None
            if obj is self._active_widget:
                self._hide_now(record_warm=False)
            return False

        return super().eventFilter(obj, event)


_MANAGER_INSTANCE: Optional[SmartTooltipManager] = None


def get_smart_tooltip_manager() -> Optional[SmartTooltipManager]:
    return _MANAGER_INSTANCE if _is_alive(_MANAGER_INSTANCE) else None


def install_app_smart_tooltips(app: Optional[QApplication]) -> Optional[SmartTooltipManager]:
    """Idempotently installs the global warm-group sliding tooltip manager on QApplication."""
    global _MANAGER_INSTANCE
    if app is None:
        return None
    if not _is_alive(_MANAGER_INSTANCE):
        _MANAGER_INSTANCE = SmartTooltipManager(app)
        app.installEventFilter(_MANAGER_INSTANCE)
    else:
        app.removeEventFilter(_MANAGER_INSTANCE)
        app.installEventFilter(_MANAGER_INSTANCE)
        _MANAGER_INSTANCE.refresh_theme()
    return _MANAGER_INSTANCE
