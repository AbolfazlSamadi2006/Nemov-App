"""
nemov/views/components/undo_redo_rocker.py
Unified, theme-aware tactile rocker widget for Undo/Redo ("قبلی | بعدی")
paired with a height-matched themed Add action button.
"""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QPushButton, QWidget

from nemov.utils.theme_manager import ThemeManager


class _RockerSideProxy:
    """QPushButton-compatible proxy for enabling/disabling one half of UndoRedoRockerWidget."""

    def __init__(self, rocker: "UndoRedoRockerWidget", side: str):
        self._rocker = rocker
        self._side = side

    def setEnabled(self, enabled: bool) -> None:
        self._rocker.set_side_enabled(self._side, bool(enabled))

    def isEnabled(self) -> bool:
        return self._rocker.is_side_enabled(self._side)

    def click(self) -> None:
        if not self.isEnabled():
            return
        if self._side == "undo":
            self._rocker.undo_clicked.emit()
        else:
            self._rocker.redo_clicked.emit()

    def height(self) -> int:
        return self._rocker.height()


class UndoRedoRockerWidget(QWidget):
    """
    Two-sided segmented seesaw/rocker switch ("قبلی | بعدی") with tactile animation:
    clicking one side depresses it inward while lifting the opposite side outward.
    In RTL: right half = قبلی (Undo), left half = بعدی (Redo).
    """

    undo_clicked = pyqtSignal()
    redo_clicked = pyqtSignal()

    def __init__(self, height: int = 38, width: int = 160, parent=None):
        super().__init__(parent)
        self.setObjectName("undo_redo_rocker")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedSize(width, height)
        self.setMouseTracking(True)

        self._tilt: float = 0.0
        self._undo_enabled: bool = False
        self._redo_enabled: bool = False
        self._pressed_side: Optional[str] = None
        self._hovered_side: Optional[str] = None
        self._margin_y: float = 2.0

        self._anim = QPropertyAnimation(self, b"tilt", self)
        self._anim.setDuration(95)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.undo_proxy = _RockerSideProxy(self, "undo")
        self.redo_proxy = _RockerSideProxy(self, "redo")

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    @pyqtProperty(float)
    def tilt(self) -> float:
        return self._tilt

    @tilt.setter
    def tilt(self, val: float) -> None:
        clamped = max(-1.0, min(1.0, float(val)))
        if abs(clamped - self._tilt) > 1e-4:
            self._tilt = clamped
            self.update()

    def _animate_tilt(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._tilt)
        self._anim.setEndValue(float(target))
        self._anim.start()

    def _on_theme_changed(self, _theme_key: str) -> None:
        try:
            self.update()
        except RuntimeError:
            pass

    def set_side_enabled(self, side: str, enabled: bool) -> None:
        if side == "undo":
            if self._undo_enabled == enabled:
                return
            self._undo_enabled = enabled
        else:
            if self._redo_enabled == enabled:
                return
            self._redo_enabled = enabled
        if self._hovered_side == side:
            self._update_cursor_and_tooltip(side)
        self.update()

    def is_side_enabled(self, side: str) -> bool:
        return self._undo_enabled if side == "undo" else self._redo_enabled

    def _side_at_x(self, x: float) -> str:
        # RTL visual order: right half (>= mid) is Undo ("قبلی"), left half (< mid) is Redo ("بعدی")
        return "undo" if x >= (self.width() / 2.0) else "redo"

    def _update_cursor_and_tooltip(self, side: Optional[str]) -> None:
        if side == "undo":
            self.setCursor(Qt.CursorShape.PointingHandCursor if self._undo_enabled else Qt.CursorShape.ArrowCursor)
            self.setToolTip("بازگشت به مرحله قبل — قبلی (Ctrl+Z)")
        elif side == "redo":
            self.setCursor(Qt.CursorShape.PointingHandCursor if self._redo_enabled else Qt.CursorShape.ArrowCursor)
            self.setToolTip("انجام مجدد مرحله بعد — بعدی (Ctrl+Y)")
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseMoveEvent(self, event):
        side = self._side_at_x(event.position().x())
        if side != self._hovered_side:
            self._hovered_side = side
            self._update_cursor_and_tooltip(side)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hovered_side is not None:
            self._hovered_side = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            side = self._side_at_x(event.position().x())
            if self.is_side_enabled(side):
                self._pressed_side = side
                self._animate_tilt(1.0 if side == "undo" else -1.0)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_side is not None:
            pressed = self._pressed_side
            self._pressed_side = None
            self._animate_tilt(0.0)
            pos = event.position()
            if (
                0.0 <= pos.x() <= self.width()
                and 0.0 <= pos.y() <= self.height()
                and self._side_at_x(pos.x()) == pressed
                and self.is_side_enabled(pressed)
            ):
                if pressed == "undo":
                    self.undo_clicked.emit()
                else:
                    self.redo_clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    @staticmethod
    def _draw_curved_arrow(p: QPainter, cx: float, cy: float, direction: int, color: QColor) -> None:
        """Draws a crisp curved vector arrow (-1 = Undo/left, +1 = Redo/right)."""
        p.save()
        pen = QPen(color, 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        path = QPainterPath()
        if direction == -1:
            path.moveTo(cx + 4.2, cy + 3.2)
            path.cubicTo(cx + 4.6, cy - 2.3, cx - 1.4, cy - 3.2, cx - 4.2, cy - 1.4)
            p.drawPath(path)
            p.drawLine(QPointF(cx - 4.2, cy - 1.4), QPointF(cx - 1.1, cy - 4.0))
            p.drawLine(QPointF(cx - 4.2, cy - 1.4), QPointF(cx - 1.6, cy + 1.4))
        else:
            path.moveTo(cx - 4.2, cy + 3.2)
            path.cubicTo(cx - 4.6, cy - 2.3, cx + 1.4, cy - 3.2, cx + 4.2, cy - 1.4)
            p.drawPath(path)
            p.drawLine(QPointF(cx + 4.2, cy - 1.4), QPointF(cx + 1.1, cy - 4.0))
            p.drawLine(QPointF(cx + 4.2, cy - 1.4), QPointF(cx + 1.6, cy + 1.4))
        p.restore()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))

        x = 1.0
        y = self._margin_y
        w = float(self.width()) - 2.0
        h = float(self.height()) - (2.0 * self._margin_y)
        mid = x + w / 2.0
        tilt = self._tilt

        # Outer housing shadow beneath the lifted half when tilted
        if abs(tilt) > 0.05:
            well = QPainterPath()
            well.addRoundedRect(QRectF(x - 0.5, y - 0.5, w + 1.0, h + 1.0), 7.5, 7.5)
            p.fillPath(well, QColor(0, 0, 0, 75 if is_dark else 22))
            sh_w = w / 2.0 + 2.0
            sh_x = x if tilt > 0 else mid - 2.0
            sh = QPainterPath()
            sh.addRoundedRect(QRectF(sh_x, y + 2.2 * abs(tilt), sh_w, h), 7.0, 7.0)
            p.fillPath(sh, QColor(0, 0, 0, int(95 * abs(tilt)) if is_dark else int(35 * abs(tilt))))

        dy_left = -self._margin_y * tilt
        dy_right = self._margin_y * tilt

        base_bg = QColor(pal.btn_sec_bg if is_dark else "#F1F5F9")
        lifted_bg = base_bg.lighter(130 if is_dark else 104)
        pressed_bg = base_bg.darker(138 if is_dark else 112)

        r = 7.0
        tl = QPointF(x, y + dy_left)
        tr = QPointF(x + w, y + dy_right)
        br = QPointF(x + w, y + h + dy_right)
        bl = QPointF(x, y + h + dy_left)

        cap = QPainterPath()
        cap.moveTo(tl.x() + r, tl.y())
        cap.lineTo(tr.x() - r, tr.y())
        cap.quadTo(tr, QPointF(tr.x(), tr.y() + r))
        cap.lineTo(br.x(), br.y() - r)
        cap.quadTo(br, QPointF(br.x() - r, br.y()))
        cap.lineTo(bl.x() + r, bl.y())
        cap.quadTo(bl, QPointF(bl.x(), bl.y() - r))
        cap.lineTo(tl.x(), tl.y() + r)
        cap.quadTo(tl, QPointF(tl.x() + r, tl.y()))
        cap.closeSubpath()

        hgrad = QLinearGradient(QPointF(x, y), QPointF(x + w, y))
        if tilt > 0.05:
            hgrad.setColorAt(0.0, lifted_bg)
            hgrad.setColorAt(0.49, base_bg.lighter(108 if is_dark else 101))
            hgrad.setColorAt(0.51, base_bg.darker(118 if is_dark else 106))
            hgrad.setColorAt(1.0, pressed_bg)
        elif tilt < -0.05:
            hgrad.setColorAt(0.0, pressed_bg)
            hgrad.setColorAt(0.49, base_bg.darker(118 if is_dark else 106))
            hgrad.setColorAt(0.51, base_bg.lighter(108 if is_dark else 101))
            hgrad.setColorAt(1.0, lifted_bg)
        else:
            hgrad.setColorAt(0.0, base_bg)
            hgrad.setColorAt(1.0, base_bg)

        p.fillPath(cap, hgrad)

        p.save()
        p.setClipPath(cap)

        # Hover highlight on the hovered enabled half when at rest
        if abs(tilt) <= 0.05 and self._hovered_side and self.is_side_enabled(self._hovered_side):
            hov_col = QColor(pal.btn_sec_hover)
            hov_col.setAlpha(155 if is_dark else 190)
            hov_rect = QRectF(mid, y, w / 2.0, h) if self._hovered_side == "undo" else QRectF(x, y, w / 2.0, h)
            p.fillRect(hov_rect, hov_col)

        # Inner press shadow + outer lift top rim highlight
        if tilt > 0.05:
            in_sh = QLinearGradient(QPointF(mid, y + dy_right), QPointF(mid, y + dy_right + 9))
            in_sh.setColorAt(0.0, QColor(0, 0, 0, int(115 * tilt) if is_dark else int(42 * tilt)))
            in_sh.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(mid, y - 4, w / 2.0 + 4, 15), in_sh)
            p.setPen(QPen(QColor(255, 255, 255, int(85 * tilt) if is_dark else int(200 * tilt)), 1.3))
            p.drawLine(QPointF(x + 4, y + dy_left + 1), QPointF(mid - 1, y + 1))
        elif tilt < -0.05:
            amt = abs(tilt)
            in_sh = QLinearGradient(QPointF(x, y + dy_left), QPointF(x, y + dy_left + 9))
            in_sh.setColorAt(0.0, QColor(0, 0, 0, int(115 * amt) if is_dark else int(42 * amt)))
            in_sh.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(x - 2, y - 4, w / 2.0 + 2, 15), in_sh)
            p.setPen(QPen(QColor(255, 255, 255, int(85 * amt) if is_dark else int(200 * amt)), 1.3))
            p.drawLine(QPointF(mid + 1, y + 1), QPointF(x + w - 4, y + dy_right + 1))

        # Center vertical divider
        div_col = QColor(255, 255, 255, 34) if is_dark else QColor(15, 23, 42, 34)
        p.setPen(QPen(div_col, 1.0))
        p.drawLine(QPointF(mid, y + 5.5), QPointF(mid, y + h - 5.5))
        p.restore()

        # Border
        if abs(tilt) > 0.05:
            bd_col = QColor(pal.primary).lighter(120 if is_dark else 100)
            bd_col.setAlpha(185)
        elif self._hovered_side and self.is_side_enabled(self._hovered_side):
            bd_col = QColor(pal.primary)
        elif not self._undo_enabled and not self._redo_enabled:
            bd_col = QColor(pal.border)
        else:
            bd_col = QColor(pal.btn_sec_border)
        p.setPen(QPen(bd_col, 1.0))
        p.drawPath(cap)

        # Text + curved arrows
        f = QFont(self.font())
        f.setPointSize(9)
        f.setBold(True)
        p.setFont(f)

        txt_active = QColor(pal.text_primary)
        txt_muted = QColor(pal.text_muted)
        txt_pressed = QColor(pal.primary).lighter(145) if is_dark else QColor(pal.primary)
        if is_dark and txt_pressed.lightnessF() < 0.55:
            txt_pressed = QColor(pal.primary).lighter(175)

        # Left half: بعدی (Redo)
        if not self._redo_enabled:
            left_col = txt_muted
        elif tilt < -0.15:
            left_col = txt_pressed
        else:
            left_col = txt_active

        cy_l = y + h / 2.0 + dy_left * 0.65
        self._draw_curved_arrow(p, x + 17, cy_l, +1, left_col)
        p.setPen(left_col)
        p.drawText(QRectF(x + 22, y + dy_left * 0.65, (w / 2.0) - 24, h), Qt.AlignmentFlag.AlignCenter, "بعدی")

        # Right half: قبلی (Undo)
        if not self._undo_enabled:
            right_col = txt_muted
        elif tilt > 0.15:
            right_col = txt_pressed
        else:
            right_col = txt_active

        cy_r = y + h / 2.0 + dy_right * 0.65
        self._draw_curved_arrow(p, mid + (w / 2.0) - 17, cy_r, -1, right_col)
        p.setPen(right_col)
        p.drawText(QRectF(mid + 2, y + dy_right * 0.65, (w / 2.0) - 24, h), Qt.AlignmentFlag.AlignCenter, "قبلی")

        p.end()


class ThemedAddButton(QPushButton):
    """
    Theme-reactive Add button matching UndoRedoRockerWidget's exact height and
    visual capsule baseline, automatically adapting text/icon contrast to all 22 themes
    and playing a diagonal shimmer sweep when hovered.
    """

    def __init__(self, text: str, height: int = 38, parent=None):
        super().__init__(text, parent)
        self.setObjectName("themed_add_button")
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(13, 13))
        self._shine_pos: float = -1.0
        self._shine_anim = QPropertyAnimation(self, b"shine_pos", self)
        self._shine_anim.setDuration(340)
        self._shine_anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._apply_theme_style()
        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    @pyqtProperty(float)
    def shine_pos(self) -> float:
        return self._shine_pos

    @shine_pos.setter
    def shine_pos(self, val: float) -> None:
        self._shine_pos = float(val)
        self.update()

    def enterEvent(self, event):
        if self.isEnabled():
            self._shine_anim.stop()
            self._shine_anim.setStartValue(-0.35)
            self._shine_anim.setEndValue(1.35)
            self._shine_anim.start()
        super().enterEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if -0.32 <= self._shine_pos <= 1.32 and self.isEnabled():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip_rect = QRectF(1.0, 2.0, float(self.width()) - 2.0, float(self.height()) - 4.0)
            clip_path = QPainterPath()
            clip_path.addRoundedRect(clip_rect, 7.0, 7.0)
            p.setClipPath(clip_path)

            w = float(self.width())
            cx = self._shine_pos * w
            band_w = max(28.0, w * 0.28)
            grad = QLinearGradient(
                QPointF(cx - band_w, 0.0),
                QPointF(cx + band_w * 0.6, float(self.height())),
            )
            grad.setColorAt(0.0, QColor(255, 255, 255, 0))
            grad.setColorAt(0.5, QColor(255, 255, 255, 65))
            grad.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(clip_rect, grad)
            p.end()

    @staticmethod
    def _build_plus_icon(color: QColor) -> QIcon:
        pix = QPixmap(14, 14)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawLine(QPointF(2.5, 7.0), QPointF(11.5, 7.0))
        p.drawLine(QPointF(7.0, 2.5), QPointF(7.0, 11.5))
        p.end()
        return QIcon(pix)

    @staticmethod
    def _pick_foreground(primary_hex: str) -> str:
        def _rel_lum(c: QColor) -> float:
            def _lin(v: float) -> float:
                return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
            return 0.2126 * _lin(c.redF()) + 0.7152 * _lin(c.greenF()) + 0.0722 * _lin(c.blueF())

        bg_l = _rel_lum(QColor(primary_hex))
        cr_dark = (max(bg_l, _rel_lum(QColor("#0F172A"))) + 0.05) / (min(bg_l, _rel_lum(QColor("#0F172A"))) + 0.05)
        cr_light = (1.0 + 0.05) / (bg_l + 0.05)
        return "#0F172A" if cr_dark >= cr_light else "#FFFFFF"

    def _on_theme_changed(self, _theme_key: str) -> None:
        try:
            self._apply_theme_style()
        except RuntimeError:
            pass

    def _apply_theme_style(self) -> None:
        pal = ThemeManager.get_current_palette()
        c_top = QColor(pal.primary)
        c_bot = QColor(pal.primary).darker(114)
        fg_hex = self._pick_foreground(pal.primary)
        # Keep bright hover rich enough that foreground contrast remains >= 4.0 across all 22 themes
        if fg_hex == "#FFFFFF":
            c_hov_top = QColor(pal.primary).lighter(106)
            c_hov_bot = QColor(pal.primary)
        else:
            c_hov_top = QColor(pal.primary_hover or pal.primary).lighter(108)
            c_hov_bot = QColor(pal.primary_hover or pal.primary)
        c_prs = QColor(pal.primary).darker(126)
        bd_col = QColor(pal.primary).lighter(135 if getattr(pal, "is_dark", True) else 85)

        self.setIcon(self._build_plus_icon(QColor(fg_hex)))
        self.setStyleSheet(f"""
            QPushButton#themed_add_button {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {c_top.name()}, stop:1 {c_bot.name()});
                color: {fg_hex};
                border: 1px solid {bd_col.name()};
                border-radius: 7px;
                margin-top: 2px;
                margin-bottom: 2px;
                padding: 0px 14px;
                font-size: 12px;
                font-weight: bold;
            }}
            QPushButton#themed_add_button:hover {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {c_hov_top.name()}, stop:1 {c_hov_bot.name()});
            }}
            QPushButton#themed_add_button:pressed {{
                background-color: {c_prs.name()};
                padding-top: 2px;
            }}
        """)
