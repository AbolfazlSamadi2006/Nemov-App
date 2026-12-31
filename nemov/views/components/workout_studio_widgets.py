# -*- coding: utf-8 -*-
"""
nemov/views/components/workout_studio_widgets.py
Reusable PyQt6 widgets for the redesigned Nemov Workout Studio.

Follows strict Qt6 hygiene:
- Solid borders only on all rounded widgets (never dashed).
- Zero `#RRGGBBAA` 8-digit hex strings in QSS (uses rgba(...) or #RRGGBB).
- All custom vector icons rendered via QPainter at @2x DPR matching iconSize 1:1.
- Full RTL/BiDi Persian layout and live Dark/Light theme adaptation via ThemeManager.
"""
from __future__ import annotations

import colorsys
import math
import sys
from collections import deque
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from PIL import Image
from PyQt6.QtCore import (
    QAbstractListModel,
    QEasingCurve,
    QEvent,
    QMimeData,
    QModelIndex,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QDrag,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTextOption,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionComboBox,
    QStylePainter,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from nemov.utils.theme_manager import ThemeManager
from nemov.utils.workout_helpers import (
    EQUIPMENT_LABEL_BY_KEY,
    MUSCLE_FILTER_BY_KEY,
    MUSCLE_FILTERS,
    SET_TYPES,
    calc_day_metrics,
    calc_week_metrics,
    compute_set_group_roles,
    format_workout_day_header,
    get_exercise_health_caution,
    get_set_type_label,
    map_exercise_to_muscle_key,
    normalize_set_type,
    to_fa_digits,
)

MIME_DAY_TAB = "application/x-nemov-day-index"
MIME_ROW_IDX = "application/x-nemov-row-index"
MIME_BOARD_DAY = "application/x-nemov-board-day-idx"
MIME_BOARD_EX = "application/x-nemov-board-ex"

_ANATOMY_CACHE: Dict[Tuple[str, str, str], QPixmap] = {}
_THUMB_CACHE: Dict[Tuple[str, int, bool], QPixmap] = {}
_STRIPPED_PIL_CACHE: Dict[str, Image.Image] = {}
_VECTOR_ICON_CACHE: Dict[Tuple[str, int, str], QIcon] = {}
_VECTOR_PIXMAP_CACHE: Dict[Tuple[str, int, str], QPixmap] = {}


# =========================================================================
# THEME TOKENS & CONTRAST HELPERS
# =========================================================================

def _hex_to_rgb_tuple(hex_color: str) -> Tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return (225, 29, 72)
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return (225, 29, 72)


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = _hex_to_rgb_tuple(hex_color)
    return f"rgba({r}, {g}, {b}, {max(0.0, min(1.0, alpha)):.3f})"


def _qcolor(color_str: str) -> QColor:
    """Parses '#RGB', '#RRGGBB', named colors, or CSS 'rgba(r, g, b, a)' / 'rgb(r, g, b)'."""
    s = (color_str or "").strip()
    low = s.lower()
    if low.startswith("rgba(") and s.endswith(")"):
        parts = [pt.strip() for pt in s[5:-1].split(",")]
        if len(parts) == 4:
            try:
                r = max(0, min(255, int(round(float(parts[0])))))
                g = max(0, min(255, int(round(float(parts[1])))))
                b = max(0, min(255, int(round(float(parts[2])))))
                a_f = float(parts[3])
                a = max(0, min(255, int(round(a_f * 255.0 if a_f <= 1.0 else a_f))))
                return QColor(r, g, b, a)
            except ValueError:
                pass
    elif low.startswith("rgb(") and s.endswith(")"):
        parts = [pt.strip() for pt in s[4:-1].split(",")]
        if len(parts) == 3:
            try:
                r = max(0, min(255, int(round(float(parts[0])))))
                g = max(0, min(255, int(round(float(parts[1])))))
                b = max(0, min(255, int(round(float(parts[2])))))
                return QColor(r, g, b)
            except ValueError:
                pass
    c = QColor(s)
    return c if c.isValid() else QColor(0, 0, 0, 0)


def _pick_on_color(hex_bg: str) -> str:
    r, g, b = _hex_to_rgb_tuple(hex_bg)

    def _lin(v: int) -> float:
        c = v / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    cr_dark = (max(lum, 0.0085) + 0.05) / (min(lum, 0.0085) + 0.05)
    cr_light = 1.05 / (lum + 0.05)
    return "#0F172A" if cr_dark >= cr_light else "#FFFFFF"


def get_studio_tokens(pal=None) -> Dict[str, object]:
    """Computes clean Dark/Light design tokens synced to the active ThemePalette."""
    p = pal or ThemeManager.get_current_palette()
    is_dark = bool(getattr(p, "is_dark", True))
    accent = getattr(p, "primary", "#E11D48") or "#E11D48"
    accent_fg = _pick_on_color(accent)

    if is_dark:
        surf = p.bg_surface
        surf2 = p.bg_card
        surf3_c = QColor(p.bg_card).lighter(124)
        surf3 = surf3_c.name()
        bd = p.border
        bd_strong = p.border_light or "#3A445C"
        mannequin_bg = QColor(p.bg_base).darker(108).name()
        row_alt = "rgba(255, 255, 255, 0.022)"
        emerald = "#10B981"
        purple = "#A855F7"
        amber = "#F59E0B"
        sky = "#0EA5E9"
        rose = "#FB7185"
        callout_err_bg = "#1A1016"
        callout_err_fg = "#FFE4E6"
        callout_ok_bg = "#0E1D18"
        callout_ok_fg = "#D1FAE5"
        note_bg = "rgba(245, 158, 11, 0.065)"
    else:
        surf = p.bg_card if p.bg_card else "#FFFFFF"
        surf2 = p.bg_surface if p.bg_surface else "#F8FAFC"
        surf3 = "#EDF2F7"
        bd = p.border if p.border else "#D5DCE6"
        bd_strong = "#94A3B8"
        mannequin_bg = "#EEF2F6"
        row_alt = "rgba(15, 23, 42, 0.022)"
        emerald = "#059669"
        purple = "#7E22CE"
        amber = "#B45309"
        sky = "#0284C7"
        rose = "#BE123C"
        callout_err_bg = "#FFF1F2"
        callout_err_fg = "#881337"
        callout_ok_bg = "#ECFDF5"
        callout_ok_fg = "#065F46"
        note_bg = "rgba(217, 119, 6, 0.07)"

    return {
        "is_dark": is_dark,
        "bg": p.bg_base,
        "surface": surf,
        "surface2": surf2,
        "surface3": surf3,
        "input_bg": p.input_bg or surf2,
        "input_border": p.input_border or bd,
        "border": bd,
        "border_strong": bd_strong,
        "text": p.text_primary,
        "text_soft": p.text_secondary,
        "muted": p.text_muted,
        "accent": accent,
        "accent_hover": getattr(p, "primary_hover", accent) or accent,
        "accent_fg": accent_fg,
        "accent_bg": _rgba(accent, 0.15 if is_dark else 0.09),
        "accent_bd": _rgba(accent, 0.52 if is_dark else 0.46),
        "crimson": "#E11D48" if is_dark else "#BE123C",
        "crimson_bg": _rgba("#E11D48", 0.15 if is_dark else 0.09),
        "crimson_bd": _rgba("#E11D48", 0.52 if is_dark else 0.45),
        "emerald": emerald,
        "emerald_bg": _rgba("#10B981", 0.14 if is_dark else 0.09),
        "emerald_bd": _rgba("#10B981", 0.52 if is_dark else 0.45),
        "purple": purple,
        "purple_bg": _rgba("#A855F7", 0.15 if is_dark else 0.09),
        "purple_bd": _rgba("#A855F7", 0.54 if is_dark else 0.45),
        "amber": amber,
        "amber_bg": _rgba("#F59E0B", 0.14 if is_dark else 0.10),
        "amber_bd": _rgba("#F59E0B", 0.52 if is_dark else 0.46),
        "sky": sky,
        "sky_bg": _rgba("#0EA5E9", 0.15 if is_dark else 0.09),
        "sky_bd": _rgba("#0EA5E9", 0.52 if is_dark else 0.45),
        "rose": rose,
        "rose_bg": _rgba("#FB7185", 0.15 if is_dark else 0.09),
        "rose_bd": _rgba("#FB7185", 0.52 if is_dark else 0.42),
        "mannequin_bg": mannequin_bg,
        "row_alt": row_alt,
        "callout_err_bg": callout_err_bg,
        "callout_err_fg": callout_err_fg,
        "callout_ok_bg": callout_ok_bg,
        "callout_ok_fg": callout_ok_fg,
        "note_bg": note_bg,
    }


def _set_type_style_colors(set_type: str, tok: Dict[str, object]) -> Tuple[str, str, str]:
    st = normalize_set_type(set_type)
    if st == "superset":
        return str(tok["emerald_bg"]), str(tok["emerald_bd"]), str(tok["emerald"])
    if st == "triset":
        return str(tok["purple_bg"]), str(tok["purple_bd"]), str(tok["purple"])
    if st == "dropset":
        return str(tok["amber_bg"]), str(tok["amber_bd"]), str(tok["amber"])
    if st == "rest_pause":
        return str(tok["sky_bg"]), str(tok["sky_bd"]), str(tok["sky"])
    if st == "pyramid":
        return str(tok["rose_bg"]), str(tok["rose_bd"]), str(tok["rose"])
    return str(tok["surface"]), str(tok["border"]), str(tok["text_soft"])


def _muscle_label_from_key(muscle_key: str) -> str:
    for item in MUSCLE_FILTERS:
        if item["key"] == muscle_key:
            return item["label"]
    return "سایر"


# =========================================================================
# @2x DPR VECTOR ICON HELPERS
# =========================================================================

def _make_vector_pixmap(draw_fn: Callable[[QPainter, float, QColor], None], size: int, color_hex: str) -> QPixmap:
    key = (draw_fn.__name__, int(size), str(color_hex))
    cached = _VECTOR_PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached
    pix = QPixmap(int(size) * 2, int(size) * 2)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw_fn(p, float(size), QColor(color_hex))
    p.end()
    _VECTOR_PIXMAP_CACHE[key] = pix
    return pix


def _make_vector_icon(draw_fn: Callable[[QPainter, float, QColor], None], size: int, color_hex: str) -> QIcon:
    key = (draw_fn.__name__, int(size), str(color_hex))
    cached = _VECTOR_ICON_CACHE.get(key)
    if cached is not None:
        return cached
    icon = QIcon(_make_vector_pixmap(draw_fn, size, color_hex))
    _VECTOR_ICON_CACHE[key] = icon
    return icon


def _draw_shield_alert(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(s * 0.5, s * 0.10)
    path.lineTo(s * 0.86, s * 0.25)
    path.lineTo(s * 0.84, s * 0.56)
    path.cubicTo(s * 0.82, s * 0.74, s * 0.67, s * 0.86, s * 0.50, s * 0.92)
    path.cubicTo(s * 0.33, s * 0.86, s * 0.18, s * 0.74, s * 0.16, s * 0.56)
    path.lineTo(s * 0.14, s * 0.25)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(s * 0.5, s * 0.34), QPointF(s * 0.5, s * 0.56))
    p.setBrush(col)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(s * 0.5, s * 0.70), s * 0.065, s * 0.065)


def _draw_warning_triangle(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    poly = QPolygonF([
        QPointF(s * 0.50, s * 0.13),
        QPointF(s * 0.89, s * 0.83),
        QPointF(s * 0.11, s * 0.83),
    ])
    p.drawPolygon(poly)
    p.drawLine(QPointF(s * 0.50, s * 0.37), QPointF(s * 0.50, s * 0.60))
    p.setBrush(col)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(s * 0.50, s * 0.72), s * 0.06, s * 0.06)


def _draw_medical_plus(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76))
    p.drawLine(QPointF(s * 0.50, s * 0.30), QPointF(s * 0.50, s * 0.70))
    p.drawLine(QPointF(s * 0.30, s * 0.50), QPointF(s * 0.70, s * 0.50))


def _draw_check_circle(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76))
    path = QPainterPath()
    path.moveTo(s * 0.31, s * 0.52)
    path.lineTo(s * 0.45, s * 0.66)
    path.lineTo(s * 0.71, s * 0.36)
    p.drawPath(path)


def _draw_check_mark(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    path = QPainterPath()
    path.moveTo(s * 0.20, s * 0.53)
    path.lineTo(s * 0.42, s * 0.74)
    path.lineTo(s * 0.82, s * 0.28)
    p.drawPath(path)


def _draw_rtl_link_arrow(p: QPainter, s: float, col: QColor) -> None:
    """Crisp RTL bent connector arrow (↲): drops from top-right and points left."""
    pen = QPen(col, max(1.35, s * 0.13), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    r = s * 0.16
    shaft = QPainterPath()
    shaft.moveTo(s * 0.78, s * 0.14)
    shaft.lineTo(s * 0.78, s * 0.62 - r)
    shaft.quadTo(s * 0.78, s * 0.62, s * 0.78 - r, s * 0.62)
    shaft.lineTo(s * 0.20, s * 0.62)
    p.drawPath(shaft)
    tip = QPainterPath()
    tip.moveTo(s * 0.40, s * 0.41)
    tip.lineTo(s * 0.19, s * 0.62)
    tip.lineTo(s * 0.40, s * 0.83)
    p.drawPath(tip)


def make_rtl_link_arrow_pixmap(size: int, color_hex: str) -> QPixmap:
    pix = QPixmap(size * 2, size * 2)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _draw_rtl_link_arrow(p, float(size), QColor(color_hex))
    p.end()
    return pix


def make_rtl_link_arrow_icon(size: int, color_hex: str) -> QIcon:
    return QIcon(make_rtl_link_arrow_pixmap(size, color_hex))


class _PairedSetBadge(QFrame):
    """RTL paired-row badge displaying a crisp @2x left-pointing bent arrow + Persian label."""

    def __init__(self, parent=None, label_text: str = "متصل به بالایی"):
        super().__init__(parent)
        self.setObjectName("paired_set_badge")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(28)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(4)
        lay.addStretch(1)
        self._icon_lbl = QLabel(self)
        self._icon_lbl.setFixedSize(12, 12)
        self._icon_lbl.setStyleSheet("background: transparent; border: none;")
        self._text_lbl = QLabel(label_text, self)
        self._text_lbl.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(self._icon_lbl)
        lay.addWidget(self._text_lbl)
        lay.addStretch(1)

    def text(self) -> str:
        return self._text_lbl.text()

    def apply_colors(self, bg: str, bd: str, fg: str) -> None:
        self.setStyleSheet(f"""
            QFrame#paired_set_badge {{
                background-color: {bg};
                border: 1px solid {bd};
                border-radius: 7px;
            }}
        """)
        self._icon_lbl.setPixmap(make_rtl_link_arrow_pixmap(12, fg))
        self._text_lbl.setStyleSheet(f"""
            QLabel {{
                background: transparent;
                border: none;
                color: {fg};
                font-size: 10px;
                font-weight: bold;
            }}
        """)


def _clear_layout_immediate(lay) -> None:
    """Removes and hides child widgets immediately so zero ghost pixels linger during rapid redraws."""
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout_immediate(item.layout())


class _DotIndicator(QWidget):
    """Crisp painted solid circle dot (avoids Qt stylesheet overriding rich-text dot color)."""

    def __init__(self, color_hex: str, diameter: int = 8, parent=None):
        super().__init__(parent)
        self._color = QColor(color_hex)
        self._d = int(diameter)
        self.setFixedSize(self._d, self._d)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_color(self, color_hex: str) -> None:
        self._color = QColor(color_hex)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(self._color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(0.5, 0.5, float(self._d) - 1.0, float(self._d) - 1.0))
        p.end()


def _draw_plus(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(s * 0.50, s * 0.18), QPointF(s * 0.50, s * 0.82))
    p.drawLine(QPointF(s * 0.18, s * 0.50), QPointF(s * 0.82, s * 0.50))


def _draw_close(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(s * 0.25, s * 0.25), QPointF(s * 0.75, s * 0.75))
    p.drawLine(QPointF(s * 0.75, s * 0.25), QPointF(s * 0.25, s * 0.75))


def _draw_note(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.16, s * 0.14, s * 0.68, s * 0.72), 2.0, 2.0)
    p.drawLine(QPointF(s * 0.30, s * 0.38), QPointF(s * 0.70, s * 0.38))
    p.drawLine(QPointF(s * 0.30, s * 0.54), QPointF(s * 0.70, s * 0.54))
    p.drawLine(QPointF(s * 0.30, s * 0.70), QPointF(s * 0.55, s * 0.70))


def _draw_trash(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(s * 0.18, s * 0.26), QPointF(s * 0.82, s * 0.26))
    p.drawLine(QPointF(s * 0.38, s * 0.16), QPointF(s * 0.62, s * 0.16))
    path = QPainterPath()
    path.moveTo(s * 0.26, s * 0.26)
    path.lineTo(s * 0.30, s * 0.82)
    path.lineTo(s * 0.70, s * 0.82)
    path.lineTo(s * 0.74, s * 0.26)
    p.drawPath(path)
    p.drawLine(QPointF(s * 0.43, s * 0.42), QPointF(s * 0.43, s * 0.69))
    p.drawLine(QPointF(s * 0.57, s * 0.42), QPointF(s * 0.57, s * 0.69))


def _draw_chevron_up(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    path = QPainterPath()
    path.moveTo(s * 0.22, s * 0.64)
    path.lineTo(s * 0.50, s * 0.34)
    path.lineTo(s * 0.78, s * 0.64)
    p.drawPath(path)


class _ElidedLabel(QLabel):
    """Single-line label that cleanly elides overflowing text with ellipsis instead of hard glyph clipping."""

    def __init__(self, text: str = "", parent=None, mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight):
        super().__init__(text, parent)
        self._full_text = str(text or "")
        self._elide_mode = mode
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        self._full_text = str(text or "")
        self._update_elision()

    def full_text(self) -> str:
        return self._full_text

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_elision()

    def _update_elision(self) -> None:
        avail = max(8, self.contentsRect().width())
        fm = QFontMetrics(self.font())
        elided = fm.elidedText(self._full_text, self._elide_mode, avail)
        super().setText(elided)


def _slim_scrollbar_qss(tok: Dict[str, object]) -> str:
    handle_col = str(tok["border_strong"])
    hover_col = str(tok["muted"])
    return f"""
        QScrollBar:vertical {{
            background: transparent;
            width: 5px;
            margin: 2px 0px 2px 0px;
            border: none;
        }}
        QScrollBar::handle:vertical {{
            background: {handle_col};
            border-radius: 2px;
            min-height: 22px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {hover_col};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
            border: none;
            background: transparent;
        }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
            background: transparent;
        }}
        QScrollBar:horizontal {{
            background: transparent;
            height: 4px;
            margin: 0px 2px 0px 2px;
            border: none;
        }}
        QScrollBar::handle:horizontal {{
            background: {handle_col};
            border-radius: 2px;
            min-width: 24px;
        }}
        QScrollBar::handle:horizontal:hover {{
            background: {hover_col};
        }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
            width: 0px;
            border: none;
            background: transparent;
        }}
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
            background: transparent;
        }}
        QAbstractScrollArea::corner {{
            background: transparent;
            border: none;
        }}
    """


def _draw_arrow_right(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(s * 0.18, s * 0.50), QPointF(s * 0.80, s * 0.50))
    path = QPainterPath()
    path.moveTo(s * 0.54, s * 0.24)
    path.lineTo(s * 0.82, s * 0.50)
    path.lineTo(s * 0.54, s * 0.76)
    p.drawPath(path)


def _draw_arrow_left(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(QPointF(s * 0.20, s * 0.50), QPointF(s * 0.82, s * 0.50))
    path = QPainterPath()
    path.moveTo(s * 0.46, s * 0.24)
    path.lineTo(s * 0.18, s * 0.50)
    path.lineTo(s * 0.46, s * 0.76)
    p.drawPath(path)


def _draw_chevron_down(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    path = QPainterPath()
    path.moveTo(s * 0.22, s * 0.36)
    path.lineTo(s * 0.50, s * 0.66)
    path.lineTo(s * 0.78, s * 0.36)
    p.drawPath(path)


def _draw_grip_pixmap(color_hex: str, w: int = 10, h: int = 16) -> QPixmap:
    pix = QPixmap(w * 2, h * 2)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(color_hex))
    p.setPen(Qt.PenStyle.NoPen)
    for ry in (3.0, 8.0, 13.0):
        for rx in (3.0, 7.0):
            p.drawEllipse(QPointF(rx, ry), 1.15, 1.15)
    p.end()
    return pix


def _draw_rail_icon(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.64), 2.0, 2.0)
    p.drawLine(QPointF(s * 0.62, s * 0.18), QPointF(s * 0.62, s * 0.82))


# =========================================================================
# ANATOMY IMAGE LOADING, BACKGROUND STRIPPING & EMERALD HUE SHIFT
# =========================================================================

def _resolve_anatomy_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass_dir = Path(sys._MEIPASS) / "resources" / "images" / "anatomy"
        if meipass_dir.exists():
            return meipass_dir
    try:
        import config
        cfg_dir = Path(config.BASE_DIR) / "resources" / "images" / "anatomy"
        if cfg_dir.exists():
            return cfg_dir
    except Exception:
        pass
    return Path(__file__).resolve().parents[3] / "resources" / "images" / "anatomy"


def strip_white_background_pil(pil_img: Image.Image) -> Image.Image:
    """
    Removes opaque white backdrop from corrective anatomy PNGs via BFS flood-fill
    seeded from outer edges and already-transparent pixels, followed by a gentle
    anti-alias halo cleanup so illustrations sit cleanly on Dark and Light surfaces.
    """
    rgba = pil_img.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()

    def _is_near_white(r: int, g: int, b: int) -> bool:
        hi = max(r, g, b)
        lo = min(r, g, b)
        return r >= 224 and g >= 224 and b >= 224 and (hi - lo) <= 30

    visited = bytearray(w * h)
    q = deque()

    # Seed from border pixels and pixels already transparent (handles transparent margin around white bg)
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            is_edge = (x == 0 or y == 0 or x == w - 1 or y == h - 1)
            if a < 16 or (is_edge and _is_near_white(r, g, b)):
                idx = y * w + x
                visited[idx] = 1
                q.append((x, y))
                if is_edge and _is_near_white(r, g, b):
                    px[x, y] = (0, 0, 0, 0)

    while q:
        cx, cy = q.popleft()
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if visited[idx]:
                    continue
                r, g, b, a = px[nx, ny]
                if a >= 16 and _is_near_white(r, g, b):
                    visited[idx] = 1
                    px[nx, ny] = (0, 0, 0, 0)
                    q.append((nx, ny))

    # Anti-alias halo cleanup on pixels directly bordering cleared background
    fringe_updates = []
    for y in range(h):
        for x in range(w):
            idx = y * w + x
            if visited[idx]:
                continue
            r, g, b, a = px[x, y]
            if a < 16:
                continue
            adj_bg = False
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if 0 <= nx < w and 0 <= ny < h and visited[ny * w + nx]:
                    adj_bg = True
                    break
            if not adj_bg:
                continue
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            sat = max(r, g, b) - min(r, g, b)
            if lum > 195 and sat <= 42:
                alpha_scale = max(0.0, min(1.0, (240.0 - lum) / 48.0))
                new_a = int(round(a * alpha_scale))
                # Softly suppress bright halo tint
                fringe_updates.append((x, y, (int(r * 0.72), int(g * 0.72), int(b * 0.72), new_a)))

    for x, y, val in fringe_updates:
        px[x, y] = val

    return rgba


def _pil_to_qpixmap(rgba: Image.Image) -> QPixmap:
    w, h = rgba.size
    raw = rgba.tobytes("raw", "RGBA")
    qimg = QImage(raw, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg)


def _shift_overlay_hue_to_emerald(rgba: Image.Image, target_hue_deg: float = 148.0) -> Image.Image:
    """Recolors muscle overlay layers in memory via HSV hue shift preserving 3D fiber shading."""
    out = rgba.convert("RGBA").copy()
    w, h = out.size
    px = out.load()
    target_h = target_hue_deg / 360.0
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            _h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            # Only tint chromatic (red/pink muscle) pixels; preserve pure neutral highlights/shadows gently
            if s > 0.12:
                ns = min(1.0, s * 0.96)
                nv = min(1.0, v * 1.02)
                nr, ng, nb = colorsys.hsv_to_rgb(target_h, ns, nv)
                px[x, y] = (int(nr * 255), int(ng * 255), int(nb * 255), a)
    return out


def _load_anatomy_layer(filename: str, tone: str = "normal", clip_side: str = "both") -> QPixmap:
    """
    Loads an anatomy overlay layer with caching.
    tone: 'normal' | 'emerald'
    clip_side: 'both' | 'left_half' | 'right_half'
    """
    key = (filename, tone, clip_side)
    cached = _ANATOMY_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return cached

    path = _resolve_anatomy_dir() / filename
    if not path.exists():
        return QPixmap()

    try:
        with Image.open(path) as im:
            rgba = im.convert("RGBA")
            if tone == "emerald":
                rgba = _shift_overlay_hue_to_emerald(rgba, 148.0)
            w, h = rgba.size
            if clip_side in ("left_half", "right_half"):
                half_x = w // 2
                alpha = rgba.getchannel("A")
                mask = Image.new("L", (w, h), 0)
                if clip_side == "left_half":
                    mask.paste(alpha.crop((0, 0, half_x, h)), (0, 0))
                else:
                    mask.paste(alpha.crop((half_x, 0, w, h)), (half_x, 0))
                rgba.putalpha(mask)
            pm = _pil_to_qpixmap(rgba)
            _ANATOMY_CACHE[key] = pm
            return pm
    except Exception:
        return QPixmap()


def _draw_cardio_badge(p: QPainter, s: float) -> None:
    """Crisp @2x circular dark-rose badge with antialiased ECG heartbeat pulse."""
    rect = QRectF(0.75, 0.75, s - 1.5, s - 1.5)
    p.setBrush(QColor("#2A1219"))
    p.setPen(QPen(QColor("#F43F5E"), 1.15))
    p.drawEllipse(rect)

    ecg = QPainterPath()
    ecg.moveTo(s * 0.17, s * 0.54)
    ecg.lineTo(s * 0.32, s * 0.54)
    ecg.lineTo(s * 0.40, s * 0.31)
    ecg.lineTo(s * 0.50, s * 0.72)
    ecg.lineTo(s * 0.59, s * 0.42)
    ecg.lineTo(s * 0.67, s * 0.54)
    ecg.lineTo(s * 0.83, s * 0.54)
    pen = QPen(QColor("#FB7185"), 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(pen)
    p.drawPath(ecg)


def _draw_stretch_badge(p: QPainter, s: float) -> None:
    """Crisp @2x circular dark-sky badge with antialiased dynamic flexibility arc-reach glyph."""
    rect = QRectF(0.75, 0.75, s - 1.5, s - 1.5)
    p.setBrush(QColor("#0F2230"))
    p.setPen(QPen(QColor("#38BDF8"), 1.15))
    p.drawEllipse(rect)

    arc = QPainterPath()
    arc.moveTo(s * 0.24, s * 0.70)
    arc.quadTo(s * 0.30, s * 0.30, s * 0.72, s * 0.30)
    pen = QPen(QColor("#7DD3FC"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(pen)
    p.drawPath(arc)

    # Diagonal arrow head pointing up-right to convey reach / mobility
    head = QPainterPath()
    head.moveTo(s * 0.59, s * 0.21)
    head.lineTo(s * 0.74, s * 0.30)
    head.lineTo(s * 0.62, s * 0.42)
    p.drawPath(head)

    # Subtle secondary opposing stretch curve dot (anchor point)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#38BDF8"))
    p.drawEllipse(QPointF(s * 0.64, s * 0.66), s * 0.085, s * 0.085)


def load_muscle_thumb_pixmap(muscle_key: str, size: int = 20, circular: bool = True) -> QPixmap:
    """
    Loads a crisp @2x DPR circular muscle thumbnail pixmap from resources/images/anatomy/.
    For body muscles (including 'neck'), composites grey base + colored overlay zoomed to the muscle bbox.
    For 'cardio' and 'stretch', renders crisp vector @2x DPR badge icons.
    For 'corrective' (bLumbar-Thoracic.png), strips the white background in memory first.
    """
    cache_key = (muscle_key, int(size), bool(circular))
    cached = _THUMB_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached

    entry = next((m for m in MUSCLE_FILTERS if m["key"] == muscle_key), None)
    if not entry:
        return QPixmap()

    px_sz = int(size) * 2
    if muscle_key in ("cardio", "stretch"):
        badge = QPixmap(px_sz, px_sz)
        badge.setDevicePixelRatio(2.0)
        badge.fill(Qt.GlobalColor.transparent)
        p = QPainter(badge)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if muscle_key == "cardio":
            _draw_cardio_badge(p, float(size))
        else:
            _draw_stretch_badge(p, float(size))
        p.end()
        _THUMB_CACHE[cache_key] = badge
        return badge

    anat_dir = _resolve_anatomy_dir()
    out_canvas = Image.new("RGBA", (px_sz, px_sz), (0, 0, 0, 0))

    try:
        if muscle_key == "corrective" or not entry.get("thumb_base"):
            ov_name = entry.get("thumb_overlay") or "bLumbar-Thoracic.png"
            stripped = _STRIPPED_PIL_CACHE.get(ov_name)
            if stripped is None:
                p_ov = anat_dir / ov_name
                if not p_ov.exists():
                    return QPixmap()
                with Image.open(p_ov) as raw_im:
                    stripped = strip_white_background_pil(raw_im)
                _STRIPPED_PIL_CACHE[ov_name] = stripped
            bbox = stripped.getbbox()
            crop_im = stripped.crop(bbox) if bbox else stripped
            cw, ch = crop_im.size
            side = max(cw, ch)
            pad_side = int(side * 1.12)
            sq = Image.new("RGBA", (pad_side, pad_side), (0, 0, 0, 0))
            sq.paste(crop_im, ((pad_side - cw) // 2, (pad_side - ch) // 2), crop_im)
            out_canvas = sq.resize((px_sz, px_sz), Image.Resampling.LANCZOS)
        else:
            base_name = entry["thumb_base"]
            ov_name = entry["thumb_overlay"]
            p_base = anat_dir / base_name
            p_ov = anat_dir / ov_name
            if not p_base.exists():
                return QPixmap()
            with Image.open(p_base) as bm:
                comp = bm.convert("RGBA")
            ov_bbox = None
            if p_ov.exists():
                with Image.open(p_ov) as om:
                    ov = om.convert("RGBA")
                if ov.size != comp.size:
                    ov = ov.resize(comp.size, Image.Resampling.LANCZOS)
                ov_bbox = ov.getbbox()
                comp = Image.alpha_composite(comp, ov)
            # Crop generously around the target muscle so it reads clearly in a 20px circle
            w, h = comp.size
            if ov_bbox:
                x1, y1, x2, y2 = ov_bbox
                cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
                span = max(x2 - x1, y2 - y1)
                half = int(max(span * 0.72, 96))
                left = max(0, cx - half)
                right = min(w, cx + half)
                top = max(0, cy - half)
                bottom = min(h, cy + half)
                side = max(right - left, bottom - top)
                sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
                cropped = comp.crop((left, top, right, bottom))
                sq.paste(cropped, ((side - cropped.width) // 2, (side - cropped.height) // 2), cropped)
                out_canvas = sq.resize((px_sz, px_sz), Image.Resampling.LANCZOS)
            else:
                out_canvas = comp.resize((px_sz, px_sz), Image.Resampling.LANCZOS)

        pm_raw = _pil_to_qpixmap(out_canvas)
        pm_raw.setDevicePixelRatio(2.0)

        if not circular:
            _THUMB_CACHE[cache_key] = pm_raw
            return pm_raw

        masked = QPixmap(px_sz, px_sz)
        masked.setDevicePixelRatio(2.0)
        masked.fill(Qt.GlobalColor.transparent)
        p = QPainter(masked)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        clip = QPainterPath()
        clip.addEllipse(QRectF(0.0, 0.0, float(size), float(size)))
        p.setClipPath(clip)
        p.drawPixmap(QRectF(0.0, 0.0, float(size), float(size)), pm_raw, QRectF(0.0, 0.0, float(px_sz), float(px_sz)))
        p.end()

        _THUMB_CACHE[cache_key] = masked
        return masked
    except Exception:
        return QPixmap()


# =========================================================================
# 1. NoWheelComboBox & NoWheelEventFilter
# =========================================================================

class NoWheelEventFilter(QObject):
    """Ignores wheelEvent on controls when closed/un-popped so parent scroll area receives scrolling."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            if isinstance(obj, QComboBox):
                view = obj.view()
                if view is not None and view.isVisible():
                    return False
            event.ignore()
            return True
        return super().eventFilter(obj, event)


class NoWheelComboBox(QComboBox):
    """QComboBox that ignores wheel events while its popup list is closed."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event: QWheelEvent):
        view = self.view()
        if view is not None and view.isVisible():
            super().wheelEvent(event)
            return
        event.ignore()


# =========================================================================
# 2. SlidingViewSwitcher (تک‌روز | برد هفتگی)
# =========================================================================

class SlidingViewSwitcher(QWidget):
    """Dual segmented switcher with smooth QVariantAnimation (OutCubic) sliding pill."""

    view_changed = pyqtSignal(str)  # "day" | "board"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sliding_view_switcher")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedSize(176, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

        self._view = "day"
        self._thumb_pos = 0.0  # 0.0 = day (right half in RTL), 1.0 = board (left half in RTL)
        self._hover_side: Optional[str] = None

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_tick)

        ThemeManager.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _key: str):
        try:
            self.update()
        except RuntimeError:
            pass

    @property
    def current_view(self) -> str:
        return self._view

    def set_view(self, view: str, animate: bool = True, emit_signal: bool = False) -> None:
        target = "board" if view == "board" else "day"
        changed = target != self._view
        self._view = target
        end_pos = 1.0 if target == "board" else 0.0
        self._anim.stop()
        if not animate:
            self._thumb_pos = end_pos
            self.update()
        else:
            self._anim.setStartValue(self._thumb_pos)
            self._anim.setEndValue(end_pos)
            self._anim.start()
        if emit_signal and changed:
            self.view_changed.emit(target)

    def _on_anim_tick(self, val):
        self._thumb_pos = float(val)
        self.update()

    def _side_at_x(self, x: float) -> str:
        # RTL visual order: right half is "day" ("تک‌روز"), left half is "board" ("برد هفتگی")
        return "day" if x >= (self.width() * 0.46) else "board"

    def day_rect(self) -> QRectF:
        pad = 3.0
        w = self.width() - pad * 2.0
        return QRectF(pad + w * 0.54, pad, w * 0.46, self.height() - pad * 2.0)

    def board_rect(self) -> QRectF:
        pad = 3.0
        w = self.width() - pad * 2.0
        return QRectF(pad, pad, w * 0.54, self.height() - pad * 2.0)

    def mouseMoveEvent(self, event):
        side = self._side_at_x(event.position().x())
        if side != self._hover_side:
            self._hover_side = side
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_side = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            side = self._side_at_x(event.position().x())
            self.set_view(side, animate=True, emit_signal=True)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event):
        tok = get_studio_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QColor(str(tok["surface2"])))
        p.setPen(QPen(QColor(str(tok["border"])), 1.0))
        p.drawRoundedRect(rect, 9.0, 9.0)

        r_day = self.day_rect()
        r_brd = self.board_rect()
        t = self._thumb_pos
        thumb_rect = QRectF(
            r_day.x() + (r_brd.x() - r_day.x()) * t,
            r_day.y(),
            r_day.width() + (r_brd.width() - r_day.width()) * t,
            r_day.height(),
        )

        # Hover tint behind inactive side
        if self._hover_side == "day" and self._view != "day":
            p.setBrush(QColor(str(tok["surface3"])))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r_day, 6.5, 6.5)
        elif self._hover_side == "board" and self._view != "board":
            p.setBrush(QColor(str(tok["surface3"])))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r_brd, 6.5, 6.5)

        # Active sliding pill
        p.setBrush(QColor(str(tok["accent"])))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(thumb_rect, 6.5, 6.5)

        f = QFont("Vazirmatn")
        f.setPixelSize(11)
        f.setBold(True)
        p.setFont(f)

        # Draw day label + list icon (right side)
        day_fg = QColor(str(tok["accent_fg"])) if self._thumb_pos < 0.5 else QColor(str(tok["text_soft"]))
        p.setPen(day_fg)
        self._draw_list_glyph(p, r_day.right() - 18.0, r_day.center().y(), day_fg)
        p.drawText(QRectF(r_day.left() + 2, r_day.top(), r_day.width() - 22, r_day.height()),
                   int(Qt.AlignmentFlag.AlignCenter), "تک‌روز")

        # Draw board label + kanban icon (left side)
        brd_fg = QColor(str(tok["accent_fg"])) if self._thumb_pos >= 0.5 else QColor(str(tok["text_soft"]))
        p.setPen(brd_fg)
        self._draw_board_glyph(p, r_brd.right() - 18.0, r_brd.center().y(), brd_fg)
        p.drawText(QRectF(r_brd.left() + 2, r_brd.top(), r_brd.width() - 22, r_brd.height()),
                   int(Qt.AlignmentFlag.AlignCenter), "برد هفتگی")

        p.end()

    @staticmethod
    def _draw_list_glyph(p: QPainter, cx: float, cy: float, col: QColor) -> None:
        p.save()
        p.setPen(QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for dy in (-3.2, 0.0, 3.2):
            p.drawLine(QPointF(cx - 4.8, cy + dy), QPointF(cx + 4.8, cy + dy))
        p.restore()

    @staticmethod
    def _draw_board_glyph(p: QPainter, cx: float, cy: float, col: QColor) -> None:
        p.save()
        p.setPen(QPen(col, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(cx - 5.2, cy - 4.5, 2.7, 9.0), 0.7, 0.7)
        p.drawRoundedRect(QRectF(cx - 1.35, cy - 4.5, 2.7, 6.2), 0.7, 0.7)
        p.drawRoundedRect(QRectF(cx + 2.5, cy - 4.5, 2.7, 7.6), 0.7, 0.7)
        p.restore()


# =========================================================================
# 3. HealthSeverityHeaderWidget + Animated 3-Column Drawer
# =========================================================================

class _HealthChevronButton(QFrame):
    """Clickable Smart Severity Capsule QFrame (properly computes layout sizeHint for chips)."""

    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("health_severity_capsule")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._angle = 0.0

        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 0, 8, 0)
        lay.setSpacing(6)

        self.lbl_lead = QLabel(self)
        self.lbl_lead.setFixedSize(14, 14)
        self.lbl_lead.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_lead)

        self.chips_layout = QHBoxLayout()
        self.chips_layout.setContentsMargins(0, 0, 0, 0)
        self.chips_layout.setSpacing(4)
        lay.addLayout(self.chips_layout)

        self.lbl_chev = QLabel(self)
        self.lbl_chev.setFixedSize(14, 14)
        self.lbl_chev.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_chev)

        self._chev_color = "#8B98AE"
        self._refresh_chev()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def set_chev_color(self, color_hex: str) -> None:
        self._chev_color = color_hex
        self._refresh_chev()

    def set_chevron_angle(self, deg: float) -> None:
        self._angle = float(deg)
        self._refresh_chev()

    def _refresh_chev(self) -> None:
        pix = QPixmap(28, 28)
        pix.setDevicePixelRatio(2.0)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.translate(7.0, 7.0)
        p.rotate(self._angle)
        p.translate(-7.0, -7.0)
        _draw_chevron_down(p, 14.0, QColor(self._chev_color))
        p.end()
        self.lbl_chev.setPixmap(pix)


class HealthSeverityHeaderWidget(QWidget):
    """
    Adaptive inline medical alert header widget:
    - 0 alerts: green vector check badge 'بدون هشدار پزشکی'.
    - 1-2 alerts: clickable color-coded pills with @2x vector icons.
    - >=3 alerts: compact Smart Severity Capsule ('● X بحرانی • ● Y مفصلی • ● Z سایر ▾').
    Clicking pills/capsule smoothly expands/collapses `self.drawer` (420ms InOutCubic).
    """

    drawer_toggled = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("health_severity_header")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        self._alerts: Dict = {"total": 0, "critical": [], "joint": [], "other": [], "all": [], "caution_tokens": set()}
        self._is_open = False
        self._member_name = ""

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(5)

        # Drawer widget meant to be placed directly beneath header Row 2 by parent view
        self.drawer = QFrame()
        self.drawer.setObjectName("health_detail_drawer")
        self.drawer.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.drawer.setMaximumHeight(0)
        self.drawer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.drawer.hide()

        d_outer = QVBoxLayout(self.drawer)
        d_outer.setContentsMargins(0, 6, 0, 0)
        d_outer.setSpacing(0)

        self._drawer_card = QFrame(self.drawer)
        self._drawer_card.setObjectName("health_drawer_card")
        d_card_lay = QVBoxLayout(self._drawer_card)
        d_card_lay.setContentsMargins(12, 10, 12, 10)
        d_card_lay.setSpacing(8)

        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(8)
        self._lbl_drawer_title = QLabel("جزئیات هشدارهای پزشکی و مفصلی")
        self._lbl_drawer_title.setObjectName("health_drawer_title")
        self._btn_drawer_close = QPushButton("بستن جزئیات")
        self._btn_drawer_close.setObjectName("health_drawer_close")
        self._btn_drawer_close.setFixedHeight(24)
        self._btn_drawer_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_drawer_close.clicked.connect(lambda: self.set_drawer_open(False))
        hdr_row.addWidget(self._lbl_drawer_title, 1)
        hdr_row.addWidget(self._btn_drawer_close)
        d_card_lay.addLayout(hdr_row)

        self._cols_layout = QHBoxLayout()
        self._cols_layout.setContentsMargins(0, 0, 0, 0)
        self._cols_layout.setSpacing(8)
        d_card_lay.addLayout(self._cols_layout)

        d_outer.addWidget(self._drawer_card)

        self._capsule_btn: Optional[_HealthChevronButton] = None

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(420)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._anim.valueChanged.connect(self._on_anim_tick)
        self._anim.finished.connect(self._on_anim_finished)

        ThemeManager.theme_changed.connect(self._on_theme_changed)
        self.set_alerts(self._alerts, member_name="")

    def _on_theme_changed(self, _key: str):
        try:
            self._rebuild_ui()
        except RuntimeError:
            pass

    @property
    def is_open(self) -> bool:
        return self._is_open

    @property
    def alerts(self) -> Dict:
        return self._alerts

    def set_alerts(self, alert_info: Optional[Dict], member_name: str = "") -> None:
        self._alerts = alert_info or {"total": 0, "critical": [], "joint": [], "other": [], "all": [], "caution_tokens": set()}
        self._member_name = (member_name or "").strip()
        if int(self._alerts.get("total", 0) or 0) == 0 and self._is_open:
            self.set_drawer_open(False, animate=False)
        self._rebuild_ui()
        if self._is_open:
            target = self._compute_drawer_target_height()
            self.drawer.setMaximumHeight(target)

    def toggle_drawer(self) -> None:
        if int(self._alerts.get("total", 0) or 0) == 0:
            return
        self.set_drawer_open(not self._is_open, animate=True)

    def set_drawer_open(self, open_state: bool, animate: bool = True) -> None:
        if open_state and int(self._alerts.get("total", 0) or 0) == 0:
            open_state = False
        self._is_open = bool(open_state)
        self._anim.stop()
        if not animate:
            if self._is_open:
                self.drawer.show()
                self.drawer.setMaximumHeight(self._compute_drawer_target_height())
                if self._capsule_btn:
                    self._capsule_btn.set_chevron_angle(180.0)
            else:
                self.drawer.setMaximumHeight(0)
                self.drawer.hide()
                if self._capsule_btn:
                    self._capsule_btn.set_chevron_angle(0.0)
            self.drawer_toggled.emit(self._is_open)
            return

        if self._is_open:
            self.drawer.show()
            target_h = self._compute_drawer_target_height()
            self._anim.setStartValue(float(max(0, self.drawer.maximumHeight())))
            self._anim.setEndValue(float(target_h))
        else:
            start_h = self.drawer.height() if self.drawer.height() > 0 else self.drawer.maximumHeight()
            self._anim.setStartValue(float(start_h))
            self._anim.setEndValue(0.0)
        self._anim.start()
        self.drawer_toggled.emit(self._is_open)

    def _compute_drawer_target_height(self) -> int:
        self._drawer_card.adjustSize()
        self.drawer.adjustSize()
        sh = self._drawer_card.sizeHint().height()
        return max(92, sh + 12)

    def _on_anim_tick(self, val):
        h = int(round(float(val)))
        self.drawer.setMaximumHeight(max(0, h))
        if self._capsule_btn:
            end_h = max(1, self._compute_drawer_target_height())
            frac = max(0.0, min(1.0, float(val) / end_h))
            self._capsule_btn.set_chevron_angle(frac * 180.0)

    def _on_anim_finished(self):
        if not self._is_open:
            self.drawer.hide()
            self.drawer.setMaximumHeight(0)
            if self._capsule_btn:
                self._capsule_btn.set_chevron_angle(0.0)
        else:
            self.drawer.setMaximumHeight(self._compute_drawer_target_height())
            if self._capsule_btn:
                self._capsule_btn.set_chevron_angle(180.0)

    def _clear_layout(self, lay) -> None:
        _clear_layout_immediate(lay)

    def _rebuild_ui(self) -> None:
        tok = get_studio_tokens()
        self._clear_layout(self._layout)
        self._clear_layout(self._cols_layout)
        self._capsule_btn = None

        crit = list(self._alerts.get("critical") or [])
        joint = list(self._alerts.get("joint") or [])
        other = list(self._alerts.get("other") or [])
        total = len(crit) + len(joint) + len(other)

        # Style drawer card
        self._drawer_card.setStyleSheet(f"""
            QFrame#health_drawer_card {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["crimson_bd"]};
                border-radius: 12px;
            }}
            QLabel#health_drawer_title {{
                color: {tok["text"]};
                font-size: 12px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QPushButton#health_drawer_close {{
                background-color: {tok["surface"]};
                color: {tok["text_soft"]};
                border: 1px solid {tok["border"]};
                border-radius: 7px;
                padding: 0px 10px;
                font-size: 10px;
                font-weight: bold;
            }}
            QPushButton#health_drawer_close:hover {{
                border-color: {tok["crimson_bd"]};
                color: {tok["crimson"]};
            }}
        """)

        if total == 0:
            ok_badge = QFrame(self)
            ok_badge.setObjectName("health_badge_ok")
            ok_badge.setFixedHeight(26)
            ok_badge.setStyleSheet(f"""
                QFrame#health_badge_ok {{
                    background-color: {tok["emerald_bg"]};
                    border: 1px solid {tok["emerald_bd"]};
                    border-radius: 13px;
                }}
                QLabel {{
                    color: {tok["emerald"]};
                    font-size: 11px;
                    font-weight: bold;
                    background: transparent;
                    border: none;
                }}
            """)
            bl = QHBoxLayout(ok_badge)
            bl.setContentsMargins(9, 0, 9, 0)
            bl.setSpacing(5)
            ico_lbl = QLabel(ok_badge)
            ico_lbl.setFixedSize(13, 13)
            ico_lbl.setPixmap(_make_vector_icon(_draw_check_circle, 13, str(tok["emerald"])).pixmap(13, 13))
            txt_lbl = QLabel("بدون هشدار پزشکی", ok_badge)
            bl.addWidget(ico_lbl)
            bl.addWidget(txt_lbl)
            self._layout.addWidget(ok_badge)
            return

        if total <= 2:
            items = [(a, "critical") for a in crit] + [(a, "joint") for a in joint] + [(a, "other") for a in other]
            for alert, cat in items:
                if cat == "critical":
                    bg, bd, fg, draw_fn = tok["crimson_bg"], tok["crimson_bd"], tok["crimson"], _draw_shield_alert
                elif cat == "joint":
                    bg, bd, fg, draw_fn = tok["amber_bg"], tok["amber_bd"], tok["amber"], _draw_warning_triangle
                else:
                    bg, bd, fg, draw_fn = tok["sky_bg"], tok["sky_bd"], tok["sky"], _draw_medical_plus
                btn = QPushButton(str(alert.get("title", "")).strip(), self)
                btn.setObjectName(f"health_pill_{cat}")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setFixedHeight(26)
                btn.setIcon(_make_vector_icon(draw_fn, 13, str(fg)))
                btn.setIconSize(QSize(13, 13))
                btn.setToolTip("مشاهده جزئیات هشدار پزشکی")
                btn.setStyleSheet(f"""
                    QPushButton#health_pill_{cat} {{
                        background-color: {bg};
                        border: 1px solid {bd};
                        border-radius: 13px;
                        color: {fg};
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 10px;
                    }}
                    QPushButton#health_pill_{cat}:hover {{
                        border-color: {fg};
                    }}
                """)
                btn.clicked.connect(self.toggle_drawer)
                self._layout.addWidget(btn)
        else:
            # Compact Smart Severity Capsule for >= 3 alerts (never clips at 1140px!)
            cap = _HealthChevronButton(self)
            cap.lbl_lead.setPixmap(_make_vector_icon(_draw_shield_alert, 14, str(tok["crimson"])).pixmap(14, 14))
            cap.set_chev_color(str(tok["muted"]))
            cap.set_chevron_angle(180.0 if self._is_open else 0.0)
            cap.setToolTip("کلیک برای باز یا بسته کردن جزئیات دسته‌بندی‌شده هشدارهای پزشکی")
            cap.setStyleSheet(f"""
                QFrame#health_severity_capsule {{
                    background-color: {tok["surface2"]};
                    border: 1px solid {tok["crimson_bd"]};
                    border-radius: 14px;
                }}
                QFrame#health_severity_capsule:hover {{
                    border-color: {tok["crimson"]};
                    background-color: {tok["crimson_bg"]};
                }}
            """)
            parts = [
                (len(crit), "بحرانی", tok["crimson"], tok["crimson_bg"]),
                (len(joint), "مفصلی", tok["amber"], tok["amber_bg"]),
                (len(other), "سایر", tok["sky"], tok["sky_bg"]),
            ]
            active_parts = [pt for pt in parts if pt[0] > 0]
            for idx_p, (cnt, lbl_txt, fg, bg) in enumerate(active_parts):
                chip_frame = QFrame(cap)
                chip_frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                chip_frame.setStyleSheet(f"background-color: {bg}; border: none; border-radius: 9px;")
                cfl = QHBoxLayout(chip_frame)
                cfl.setContentsMargins(6, 2, 6, 2)
                cfl.setSpacing(4)
                dot = _DotIndicator(str(fg), 6, chip_frame)
                chip_lbl = QLabel(f"{to_fa_digits(cnt)} {lbl_txt}", chip_frame)
                chip_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                chip_lbl.setStyleSheet(f"color: {fg}; background: transparent; border: none; font-size: 10px; font-weight: bold;")
                cfl.addWidget(dot)
                cfl.addWidget(chip_lbl)
                cap.chips_layout.addWidget(chip_frame)
                if idx_p < len(active_parts) - 1:
                    sep = QLabel("•", cap)
                    sep.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                    sep.setStyleSheet(f"color: {tok['muted']}; background: transparent; border: none; font-size: 10px;")
                    cap.chips_layout.addWidget(sep)
            cap.clicked.connect(self.toggle_drawer)
            self._capsule_btn = cap
            self._layout.addWidget(cap)

        # Populate categorized 3-column drawer
        who = f" {self._member_name}" if self._member_name else ""
        self._lbl_drawer_title.setText(f"پرونده پزشکی و هشدارهای{who} ({to_fa_digits(total)} مورد)")

        categories = [
            ("critical", "شرایط بحرانی", crit, tok["crimson"], tok["crimson_bg"], _draw_shield_alert),
            ("joint", "آسیب‌های مفصلی", joint, tok["amber"], tok["amber_bg"], _draw_warning_triangle),
            ("other", "سایر شرایط و داروها", other, tok["sky"], tok["sky_bg"], _draw_medical_plus),
        ]
        for cat_key, col_title, col_items, fg, bg, draw_fn in categories:
            if not col_items:
                continue
            col_frame = QFrame(self._drawer_card)
            col_frame.setObjectName(f"health_col_{cat_key}")
            col_frame.setStyleSheet(f"""
                QFrame#health_col_{cat_key} {{
                    background-color: {tok["surface"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 9px;
                }}
            """)
            cl = QVBoxLayout(col_frame)
            cl.setContentsMargins(9, 8, 9, 8)
            cl.setSpacing(6)

            chdr = QHBoxLayout()
            chdr.setSpacing(5)
            c_ico = QLabel(col_frame)
            c_ico.setFixedSize(13, 13)
            c_ico.setPixmap(_make_vector_icon(draw_fn, 13, str(fg)).pixmap(13, 13))
            c_lbl = QLabel(col_title, col_frame)
            c_lbl.setStyleSheet(f"color: {fg}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
            c_cnt = QLabel(to_fa_digits(len(col_items)), col_frame)
            c_cnt.setStyleSheet(f"background-color: {bg}; color: {fg}; border-radius: 8px; padding: 0px 6px; font-size: 10px; font-weight: bold;")
            chdr.addWidget(c_ico)
            chdr.addWidget(c_lbl, 1)
            chdr.addWidget(c_cnt)
            cl.addLayout(chdr)

            line = QFrame(col_frame)
            line.setFixedHeight(1)
            line.setStyleSheet(f"background-color: {tok['border']}; border: none;")
            cl.addWidget(line)

            for item in col_items:
                icard = QFrame(col_frame)
                icard.setObjectName("health_item_card")
                icard.setStyleSheet(f"""
                    QFrame#health_item_card {{
                        background-color: {tok["surface2"]};
                        border: 1px solid {tok["border"]};
                        border-radius: 7px;
                    }}
                """)
                il = QVBoxLayout(icard)
                il.setContentsMargins(7, 5, 7, 5)
                il.setSpacing(2)
                t_lbl = QLabel(str(item.get("title", "")).strip(), icard)
                t_lbl.setWordWrap(True)
                t_lbl.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
                il.addWidget(t_lbl)
                note = str(item.get("note", "") or "").strip()
                if note:
                    n_lbl = QLabel(note, icard)
                    n_lbl.setWordWrap(True)
                    n_lbl.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; background: transparent; border: none;")
                    il.addWidget(n_lbl)
                cl.addWidget(icard)

            cl.addStretch()
            self._cols_layout.addWidget(col_frame, 1)


# =========================================================================
# 4. WorkoutAnatomyMiniWidget (Clean Card, 180° Flip, Red/Emerald Shading)
# =========================================================================

class _MannequinFlipCanvas(QWidget):
    """Layered mannequin with 320ms InOutCubic 180° horizontal flip and red/emerald muscle overlays."""

    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setMinimumHeight(210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("کلیک برای چرخش بین نمای جلو و پشت")

        self._current_view = "front"
        self._target_view = "front"
        self._flip_start_view = "front"
        self._flip_progress = 1.0
        self._muscle_stats: Dict[str, Dict[str, int]] = {}

        self._flip_anim = QVariantAnimation(self)
        self._flip_anim.setDuration(320)
        self._flip_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._flip_anim.setStartValue(0.0)
        self._flip_anim.setEndValue(1.0)
        self._flip_anim.valueChanged.connect(self._on_flip_tick)
        self._flip_anim.finished.connect(self._on_flip_finished)

    @property
    def current_view(self) -> str:
        return self._target_view

    def set_view(self, view: str, animate: bool = True) -> None:
        target = "back" if view == "back" else "front"
        if target == self._target_view and self._current_view == target and self._flip_progress >= 1.0:
            return
        self._flip_start_view = self._current_view
        self._target_view = target
        self._flip_anim.stop()
        if not animate:
            self._current_view = target
            self._flip_progress = 1.0
            self.update()
            return
        self._flip_progress = 0.0
        self._flip_anim.start()

    def set_muscle_stats(self, stats: Dict[str, Dict[str, int]]) -> None:
        self._muscle_stats = dict(stats or {})
        self.update()

    def _on_flip_tick(self, val):
        t = float(val)
        self._flip_progress = t
        self._current_view = self._flip_start_view if t < 0.5 else self._target_view
        self.update()

    def _on_flip_finished(self):
        self._current_view = self._target_view
        self._flip_progress = 1.0
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def _compute_body_rect(self) -> QRectF:
        w, h = float(self.width()), float(self.height())
        top_pad = 10.0
        bottom_pad = 34.0
        avail_w = max(60.0, w - 16.0)
        avail_h = max(90.0, h - top_pad - bottom_pad)
        aspect = 301.0 / 738.0
        if avail_w / avail_h > aspect:
            dh = avail_h
            dw = dh * aspect
        else:
            dw = avail_w
            dh = dw / aspect
        return QRectF((w - dw) / 2.0, top_pad + (avail_h - dh) / 2.0, dw, dh)

    def paintEvent(self, _event):
        tok = get_studio_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w, h = float(self.width()), float(self.height())
        # Clean neutral card surface — ZERO red backdrop/haze!
        p.setBrush(QColor(str(tok["mannequin_bg"])))
        p.setPen(QPen(QColor(str(tok["border"])), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 11.0, 11.0)

        sx = max(0.03, abs(math.cos(math.pi * self._flip_progress))) if self._flip_progress < 1.0 else 1.0
        body_rect = self._compute_body_rect()
        cx = body_rect.center().x()

        p.save()
        p.translate(cx, 0.0)
        p.scale(sx, 1.0)
        p.translate(-cx, 0.0)

        base_file = "front_grey_body.webp" if self._current_view == "front" else "back_grey_body.webp"
        base_pm = _load_anatomy_layer(base_file, "normal", "both")
        if not base_pm.isNull():
            p.drawPixmap(body_rect, base_pm, QRectF(0, 0, base_pm.width(), base_pm.height()))

        # Active/corrective muscles on mannequin: fallback corrective-without-muscle to "back"
        resolved_stats: Dict[str, Dict[str, int]] = {}
        for mk, d in self._muscle_stats.items():
            target_k = "back" if mk == "corrective" else mk
            slot = resolved_stats.setdefault(target_k, {"normal": 0, "corrective": 0})
            slot["normal"] += int(d.get("normal", 0))
            slot["corrective"] += int(d.get("corrective", 0))

        # Calculate max sets across mannequin-rendered muscles only (exclude non-body cardio/stretch)
        max_sets = 1
        for entry in MUSCLE_FILTERS:
            if entry["key"] == "corrective":
                continue
            if entry.get("view") not in ("front", "back") or not (entry.get("layers") or ()):
                continue
            d = resolved_stats.get(entry["key"])
            if d:
                tot = d["normal"] + d["corrective"]
                if tot > max_sets:
                    max_sets = tot

        active_here = 0
        active_other = 0
        for entry in MUSCLE_FILTERS:
            m_key = entry["key"]
            if m_key == "corrective":
                continue
            entry_view = entry.get("view")
            entry_layers = entry.get("layers") or ()
            if entry_view not in ("front", "back") or not entry_layers:
                continue
            st = resolved_stats.get(m_key)
            if not st:
                continue
            n_sets = int(st.get("normal", 0))
            c_sets = int(st.get("corrective", 0))
            total_s = n_sets + c_sets
            if total_s <= 0:
                continue
            if entry.get("view") == self._current_view:
                active_here += 1
                opacity = 0.62 + 0.38 * (total_s / max_sets)
                p.save()
                p.setOpacity(min(1.0, opacity))
                for layer_file in entry.get("layers", ()):
                    if c_sets > 0 and n_sets == 0:
                        ov = _load_anatomy_layer(layer_file, "emerald", "both")
                        if not ov.isNull():
                            p.drawPixmap(body_rect, ov, QRectF(0, 0, ov.width(), ov.height()))
                    elif n_sets > 0 and c_sets == 0:
                        ov = _load_anatomy_layer(layer_file, "normal", "both")
                        if not ov.isNull():
                            p.drawPixmap(body_rect, ov, QRectF(0, 0, ov.width(), ov.height()))
                    else:
                        # Mixed normal + corrective: clean half/half split (no muddy brown blending!)
                        ov_norm = _load_anatomy_layer(layer_file, "normal", "right_half")
                        ov_corr = _load_anatomy_layer(layer_file, "emerald", "left_half")
                        if not ov_norm.isNull():
                            p.drawPixmap(body_rect, ov_norm, QRectF(0, 0, ov_norm.width(), ov_norm.height()))
                        if not ov_corr.isNull():
                            p.drawPixmap(body_rect, ov_corr, QRectF(0, 0, ov_corr.width(), ov_corr.height()))
                p.restore()
            else:
                active_other += 1

        p.restore()

        # Subtle neutral caption pill (pure Persian RTL reading order)
        view_fa = "جلو" if self._current_view == "front" else "پشت"
        if active_here == 0 and active_other == 0:
            cap_text = "بدون عضله درگیر"
        elif active_other > 0:
            cap_text = f"نمای {view_fa}: {to_fa_digits(active_here)} عضله • سمت مقابل: {to_fa_digits(active_other)}"
        else:
            cap_text = f"نمای {view_fa}: {to_fa_digits(active_here)} عضله درگیر"

        f = QFont("Vazirmatn")
        f.setPixelSize(10)
        f.setBold(True)
        p.setFont(f)
        tw = QFontMetrics(f).horizontalAdvance(cap_text)
        pill_w = min(w - 14.0, max(96.0, tw + 18.0))
        pill_h = 20.0
        pill_rect = QRectF((w - pill_w) / 2.0, h - pill_h - 6.0, pill_w, pill_h)
        p.setBrush(QColor(str(tok["surface"])))
        p.setPen(QPen(QColor(str(tok["border"])), 1.0))
        p.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)
        p.setPen(QColor(str(tok["text_soft"])))
        p.drawText(pill_rect, int(Qt.AlignmentFlag.AlignCenter), cap_text)

        p.end()


class WorkoutAnatomyMiniWidget(QFrame):
    """Clean corner card housing Front/Back flip mannequin, 2-dot legend, and per-muscle volume bars."""

    stats_updated = pyqtSignal(int)  # active muscle count

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("workout_anatomy_card")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self._stats: Dict[str, Dict[str, int]] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(7)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self._lbl_title = QLabel("نمای آناتومی روز فعال", self)
        self._lbl_title.setObjectName("anatomy_title")
        hdr.addWidget(self._lbl_title, 1)

        self._toggle_wrap = QFrame(self)
        self._toggle_wrap.setObjectName("anatomy_view_toggle")
        tl = QHBoxLayout(self._toggle_wrap)
        tl.setContentsMargins(2, 2, 2, 2)
        tl.setSpacing(2)
        self.btn_front = QPushButton("جلو", self._toggle_wrap)
        self.btn_back = QPushButton("پشت", self._toggle_wrap)
        for b in (self.btn_front, self.btn_back):
            b.setFixedHeight(22)
            b.setMinimumWidth(38)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_front.clicked.connect(lambda: self.set_view("front", animate=True))
        self.btn_back.clicked.connect(lambda: self.set_view("back", animate=True))
        tl.addWidget(self.btn_front)
        tl.addWidget(self.btn_back)
        hdr.addWidget(self._toggle_wrap)
        lay.addLayout(hdr)

        self.canvas = _MannequinFlipCanvas(self)
        self.canvas.clicked.connect(self.toggle_view)
        lay.addWidget(self.canvas, 1)

        # 2-dot legend in its own fixed-height row below canvas (guaranteed zero overlap with caption pill!)
        leg_wrap = QWidget(self)
        leg_wrap.setFixedHeight(20)
        leg_row = QHBoxLayout(leg_wrap)
        leg_row.setContentsMargins(0, 2, 0, 0)
        leg_row.setSpacing(6)
        leg_row.addStretch()
        self._dot_norm_ico = _DotIndicator("#EF4444", 8, leg_wrap)
        self._dot_norm = QLabel("تمرینی", leg_wrap)
        self._dot_corr_ico = _DotIndicator("#10B981", 8, leg_wrap)
        self._dot_corr = QLabel("اصلاحی", leg_wrap)
        leg_row.addWidget(self._dot_norm_ico)
        leg_row.addWidget(self._dot_norm)
        leg_row.addSpacing(12)
        leg_row.addWidget(self._dot_corr_ico)
        leg_row.addWidget(self._dot_corr)
        leg_row.addStretch()
        lay.addWidget(leg_wrap)

        self._bars_wrap = QWidget(self)
        self._bars_layout = QVBoxLayout(self._bars_wrap)
        self._bars_layout.setContentsMargins(0, 0, 0, 0)
        self._bars_layout.setSpacing(5)
        lay.addWidget(self._bars_wrap)

        ThemeManager.theme_changed.connect(self._on_theme_changed)
        self._apply_theme()

    def _on_theme_changed(self, _key: str):
        try:
            self._apply_theme()
            self._rebuild_bars()
            self.canvas.update()
        except RuntimeError:
            pass

    @property
    def current_view(self) -> str:
        return self.canvas.current_view

    def toggle_view(self) -> None:
        self.set_view("back" if self.current_view == "front" else "front", animate=True)

    def set_view(self, view: str, animate: bool = True) -> None:
        self.canvas.set_view(view, animate=animate)
        self._update_toggle_styles()

    def active_muscle_count(self) -> int:
        cnt = 0
        for data in self._stats.values():
            if int(data.get("normal", 0)) + int(data.get("corrective", 0)) > 0:
                cnt += 1
        return cnt

    def update_muscle_stats(self, stats: Dict[str, Dict[str, int]]) -> None:
        """
        stats: mapping {muscle_key: {"normal": int, "corrective": int}}
        """
        self._stats = dict(stats or {})
        self.canvas.set_muscle_stats(self._stats)
        self._rebuild_bars()
        self.stats_updated.emit(self.active_muscle_count())

    def _update_toggle_styles(self) -> None:
        tok = get_studio_tokens()
        cur = self.canvas.current_view
        active_qss = f"""
            QPushButton {{
                background-color: {tok["accent"]};
                color: {tok["accent_fg"]};
                border: none;
                border-radius: 5px;
                font-size: 10px;
                font-weight: bold;
                padding: 0px 7px;
            }}
        """
        idle_qss = f"""
            QPushButton {{
                background-color: transparent;
                color: {tok["text_soft"]};
                border: none;
                border-radius: 5px;
                font-size: 10px;
                font-weight: bold;
                padding: 0px 7px;
            }}
            QPushButton:hover {{
                background-color: {tok["surface3"]};
                color: {tok["text"]};
            }}
        """
        self.btn_front.setStyleSheet(active_qss if cur == "front" else idle_qss)
        self.btn_back.setStyleSheet(active_qss if cur == "back" else idle_qss)

    def _apply_theme(self) -> None:
        tok = get_studio_tokens()
        self.setStyleSheet(f"""
            QFrame#workout_anatomy_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 13px;
            }}
            QLabel#anatomy_title {{
                color: {tok["text"]};
                font-size: 12px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QFrame#anatomy_view_toggle {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 7px;
            }}
        """)
        self._dot_norm_ico.set_color("#EF4444")
        self._dot_norm.setStyleSheet(f"color: {tok['text_soft']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._dot_corr_ico.set_color(str(tok["emerald"]))
        self._dot_corr.setStyleSheet(f"color: {tok['text_soft']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._update_toggle_styles()

    def _rebuild_bars(self) -> None:
        tok = get_studio_tokens()
        _clear_layout_immediate(self._bars_layout)

        rows = []
        for m_key, data in self._stats.items():
            n_s = int(data.get("normal", 0))
            c_s = int(data.get("corrective", 0))
            tot = n_s + c_s
            if tot > 0:
                rows.append((m_key, _muscle_label_from_key(m_key), n_s, c_s, tot))
        rows.sort(key=lambda x: x[4], reverse=True)

        if not rows:
            empty = QLabel("هنوز حرکتی در این روز ثبت نشده است", self._bars_wrap)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; background: transparent; border: none; padding: 4px 0px;")
            self._bars_layout.addWidget(empty)
            return

        max_tot = max(r[4] for r in rows)
        for m_key, label, n_s, c_s, tot in rows[:6]:
            row_w = QWidget(self._bars_wrap)
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(6)

            lbl = QLabel(label, row_w)
            lbl.setFixedWidth(56)
            lbl.setStyleSheet(f"color: {tok['text_soft']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")

            bar_color = None
            if m_key in ("neck", "cardio", "stretch") and m_key in MUSCLE_FILTER_BY_KEY:
                bar_color = str(MUSCLE_FILTER_BY_KEY[m_key].get("color") or "") or None
            track = _VolumeBarWidget(n_s, c_s, max_tot, row_w, bar_color=bar_color)
            track.setFixedHeight(7)

            num = QLabel(f"{to_fa_digits(tot)} ست", row_w)
            num.setFixedWidth(36)
            num.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            num.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")

            rl.addWidget(lbl)
            rl.addWidget(track, 1)
            rl.addWidget(num)
            self._bars_layout.addWidget(row_w)


class _VolumeBarWidget(QWidget):
    """Crisp rounded volume bar: red (normal), emerald (corrective), category accent, or split gradient (mixed)."""

    def __init__(self, normal_sets: int, corrective_sets: int, max_sets: int, parent=None, bar_color: Optional[str] = None):
        super().__init__(parent)
        self._n = max(0, int(normal_sets))
        self._c = max(0, int(corrective_sets))
        self._max = max(1, int(max_sets))
        self._bar_color = bar_color

    def paintEvent(self, _event):
        tok = get_studio_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        r = h / 2.0
        p.setBrush(QColor(str(tok["surface3"])))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(0.0, 0.0, w, h), r, r)

        tot = self._n + self._c
        if tot <= 0:
            p.end()
            return
        fill_w = max(h, w * (tot / self._max))
        # RTL: fill from right edge inward
        x0 = w - fill_w
        normal_col = QColor(self._bar_color) if self._bar_color else QColor("#EF4444")
        if self._c > 0 and self._n == 0:
            p.setBrush(QColor(str(tok["emerald"])))
            p.drawRoundedRect(QRectF(x0, 0.0, fill_w, h), r, r)
        elif self._n > 0 and self._c == 0:
            p.setBrush(normal_col)
            p.drawRoundedRect(QRectF(x0, 0.0, fill_w, h), r, r)
        else:
            from PyQt6.QtGui import QLinearGradient
            grad = QLinearGradient(QPointF(w, 0.0), QPointF(x0, 0.0))
            split = max(0.15, min(0.85, self._n / tot))
            grad.setColorAt(0.0, normal_col)
            grad.setColorAt(max(0.0, split - 0.05), normal_col)
            grad.setColorAt(min(1.0, split + 0.05), QColor(str(tok["emerald"])))
            grad.setColorAt(1.0, QColor(str(tok["emerald"])))
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(x0, 0.0, fill_w, h), r, r)
        p.end()


# =========================================================================
# 5. QuickExerciseLibraryRail (Search + 4x3 Filter + Ordered Queue + Batch Bar)
# =========================================================================

class _ExerciseLibraryModel(QAbstractListModel):
    """Lightweight model backing the virtualized QuickExerciseLibraryRail QListView."""

    ROLE_DATA = Qt.ItemDataRole.UserRole + 1
    ROLE_QUEUE_ORDER = Qt.ItemDataRole.UserRole + 2
    ROLE_FLASHING = Qt.ItemDataRole.UserRole + 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: List[dict] = []
        self._id_to_row: Dict[int, int] = {}
        self._queue_map: Dict[int, int] = {}
        self._flashing_ids: set[int] = set()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._items):
            return None
        ex = self._items[row]
        if role == self.ROLE_DATA:
            return ex
        if role == self.ROLE_QUEUE_ORDER:
            return self._queue_map.get(int(ex["id"]), 0)
        if role == self.ROLE_FLASHING:
            return int(ex["id"]) in self._flashing_ids
        if role == Qt.ItemDataRole.DisplayRole:
            return ex.get("name_fa", "")
        return None

    def item_at(self, row: int) -> Optional[dict]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def set_items(self, items: List[dict], queue_ids: List[int]) -> None:
        self.beginResetModel()
        self._items = list(items or [])
        self._id_to_row = {int(ex["id"]): idx for idx, ex in enumerate(self._items)}
        self._queue_map = {int(qid): idx + 1 for idx, qid in enumerate(queue_ids or [])}
        self.endResetModel()

    def update_queue(self, queue_ids: List[int]) -> None:
        old_map = self._queue_map
        new_map = {int(qid): idx + 1 for idx, qid in enumerate(queue_ids or [])}
        changed_ids = {eid for eid in (old_map.keys() | new_map.keys()) if old_map.get(eid, 0) != new_map.get(eid, 0)}
        self._queue_map = new_map
        for eid in changed_ids:
            row = self._id_to_row.get(eid)
            if row is not None:
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [self.ROLE_QUEUE_ORDER])

    def set_flashing(self, ex_id: int, flashing: bool) -> None:
        eid = int(ex_id)
        had = eid in self._flashing_ids
        if flashing:
            self._flashing_ids.add(eid)
        else:
            self._flashing_ids.discard(eid)
        if had != bool(flashing):
            row = self._id_to_row.get(eid)
            if row is not None:
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [self.ROLE_FLASHING])

    def is_flashing(self, ex_id: int) -> bool:
        return int(ex_id) in self._flashing_ids


class _ExerciseCardDelegate(QStyledItemDelegate):
    """Paints compact virtualized library exercise cards matching the approved Dark/Light design."""

    ROW_HEIGHT = 56
    CARD_GAP = 4

    def __init__(self, list_view: "_VirtualizedExerciseListView"):
        super().__init__(list_view)
        self._list_view = list_view

        self._font_name = QFont("Vazirmatn")
        self._font_name.setPixelSize(11)
        self._font_name.setBold(True)

        self._font_meta = QFont("Vazirmatn")
        self._font_meta.setPixelSize(10)

        self._font_badge = QFont("Vazirmatn")
        self._font_badge.setPixelSize(9)
        self._font_badge.setBold(True)

        self._font_order = QFont("Vazirmatn")
        self._font_order.setPixelSize(11)
        self._font_order.setBold(True)

        self._fm_name = QFontMetrics(self._font_name)
        self._fm_meta = QFontMetrics(self._font_meta)
        self._fm_badge = QFontMetrics(self._font_badge)

        self._rtl_text_opt = QTextOption(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self._rtl_text_opt.setTextDirection(Qt.LayoutDirection.RightToLeft)
        self._rtl_text_opt.setWrapMode(QTextOption.WrapMode.NoWrap)

    def sizeHint(self, _option, _index: QModelIndex) -> QSize:
        return QSize(0, self.ROW_HEIGHT)

    @classmethod
    def _card_rect(cls, item_rect: QRect) -> QRect:
        # Leave 4px bottom gap between cards and 2px right/left breathing room
        return QRect(item_rect.left() + 1, item_rect.top(), max(40, item_rect.width() - 3), max(24, item_rect.height() - cls.CARD_GAP))

    @classmethod
    def check_rect(cls, item_rect: QRect) -> QRect:
        # RTL start (right edge): 22x22 rounded square
        cr = cls._card_rect(item_rect)
        sz = 22
        x = cr.right() - 7 - sz + 1
        y = cr.top() + (cr.height() - sz) // 2
        return QRect(x, y, sz, sz)

    @classmethod
    def add_rect(cls, item_rect: QRect) -> QRect:
        # RTL end (left edge): 26x26 rounded '+' button
        cr = cls._card_rect(item_rect)
        sz = 26
        x = cr.left() + 7
        y = cr.top() + (cr.height() - sz) // 2
        return QRect(x, y, sz, sz)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        ex_data = index.data(_ExerciseLibraryModel.ROLE_DATA)
        if not ex_data:
            return
        row = index.row()
        queue_order = int(index.data(_ExerciseLibraryModel.ROLE_QUEUE_ORDER) or 0)
        flashing = bool(index.data(_ExerciseLibraryModel.ROLE_FLASHING))
        queued = queue_order > 0

        hover_row, hover_part = self._list_view.hover_state()
        is_row_hover = (hover_row == row)

        tok = get_studio_tokens()
        cr = QRectF(self._card_rect(option.rect))
        chk_r = QRectF(self.check_rect(option.rect))
        add_r = QRectF(self.add_rect(option.rect))

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # Card background & solid border
        if queued:
            card_bg = _qcolor(str(tok["accent_bg"]))
            card_bd = _qcolor(str(tok["accent_bd"]))
        else:
            card_bg = _qcolor(str(tok["surface2"]))
            card_bd = _qcolor(str(tok["border_strong"] if is_row_hover else tok["border"]))
        painter.setBrush(card_bg)
        painter.setPen(QPen(card_bd, 1.0))
        painter.drawRoundedRect(cr.adjusted(0.5, 0.5, -0.5, -0.5), 8.0, 8.0)

        # Right ordered multi-select square (22x22, solid border)
        if queued:
            painter.setBrush(_qcolor(str(tok["accent"])))
            painter.setPen(QPen(_qcolor(str(tok["accent"])), 1.5))
            painter.drawRoundedRect(chk_r.adjusted(0.75, 0.75, -0.75, -0.75), 6.0, 6.0)
            painter.setFont(self._font_order)
            painter.setPen(_qcolor(str(tok["accent_fg"])))
            painter.drawText(chk_r, int(Qt.AlignmentFlag.AlignCenter), to_fa_digits(queue_order))
        else:
            chk_bd = tok["accent"] if (is_row_hover and hover_part == "check") else tok["border_strong"]
            painter.setBrush(_qcolor(str(tok["surface"])))
            painter.setPen(QPen(_qcolor(str(chk_bd)), 1.5))
            painter.drawRoundedRect(chk_r.adjusted(0.75, 0.75, -0.75, -0.75), 6.0, 6.0)

        # Left 1-click '+' button (26x26, flashes emerald checkmark)
        if flashing:
            painter.setBrush(_qcolor(str(tok["emerald"])))
            painter.setPen(QPen(_qcolor(str(tok["emerald"])), 1.0))
            painter.drawRoundedRect(add_r.adjusted(0.5, 0.5, -0.5, -0.5), 7.0, 7.0)
            pm = _make_vector_pixmap(_draw_check_mark, 13, "#FFFFFF")
        elif is_row_hover and hover_part == "add":
            painter.setBrush(_qcolor(str(tok["accent"])))
            painter.setPen(QPen(_qcolor(str(tok["accent"])), 1.0))
            painter.drawRoundedRect(add_r.adjusted(0.5, 0.5, -0.5, -0.5), 7.0, 7.0)
            pm = _make_vector_pixmap(_draw_plus, 13, str(tok["accent_fg"]))
        else:
            painter.setBrush(_qcolor(str(tok["accent_bg"])))
            painter.setPen(QPen(_qcolor(str(tok["accent_bd"])), 1.0))
            painter.drawRoundedRect(add_r.adjusted(0.5, 0.5, -0.5, -0.5), 7.0, 7.0)
            plus_col = "#FB7185" if tok["is_dark"] else str(tok["crimson"])
            pm = _make_vector_pixmap(_draw_plus, 13, plus_col)
        ix = add_r.center().x() - 6.5
        iy = add_r.center().y() - 6.5
        painter.drawPixmap(QRectF(ix, iy, 13.0, 13.0), pm, QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))

        # Center text bounds (between add_rect on left and check_rect on right)
        text_left = add_r.right() + 7.0
        text_right = chk_r.left() - 7.0
        text_w = max(20.0, text_right - text_left)

        # Line 1: Persian exercise name (right-aligned, elided cleanly)
        name_fa = str(ex_data.get("name_fa") or "")
        painter.setFont(self._font_name)
        painter.setPen(_qcolor(str(tok["text"])))
        name_elided = self._fm_name.elidedText(name_fa, Qt.TextElideMode.ElideRight, int(text_w))
        line1_r = QRectF(text_left, cr.top() + 8.0, text_w, 18.0)
        painter.drawText(line1_r, name_elided, self._rtl_text_opt)

        # Line 2: "{muscle_label} • {equipment}" flush right + emerald "اصلاحی" pill beside it
        m_lbl = _muscle_label_from_key(ex_data.get("muscle_key") or "chest")
        equip = str(ex_data.get("equipment") or "").strip()
        equip_lbl = EQUIPMENT_LABEL_BY_KEY.get(equip.lower(), equip) if equip else ""
        equip_tok = (
            f"\u2066{equip_lbl}\u2069"
            if equip_lbl and any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in equip_lbl)
            else equip_lbl
        )
        meta = f"\u2067{m_lbl} • {equip_tok}\u2069" if equip_lbl and equip_lbl != "سایر" else m_lbl
        is_corr = bool(ex_data.get("is_corrective"))
        line2_y = cr.top() + 28.0
        line2_h = 16.0

        badge_w = 0.0
        badge_gap = 5.0
        if is_corr:
            badge_txt = "اصلاحی"
            badge_w = float(self._fm_badge.horizontalAdvance(badge_txt) + 12)
        avail_meta_w = max(16.0, text_w - (badge_w + badge_gap if is_corr else 0.0))

        painter.setFont(self._font_meta)
        painter.setPen(_qcolor(str(tok["muted"])))
        meta_elided = self._fm_meta.elidedText(meta, Qt.TextElideMode.ElideRight, int(avail_meta_w))
        meta_drawn_w = min(avail_meta_w, float(self._fm_meta.horizontalAdvance(meta_elided)))
        meta_r = QRectF(text_right - meta_drawn_w, line2_y, meta_drawn_w + 1.0, line2_h)
        painter.drawText(meta_r, meta_elided, self._rtl_text_opt)

        if is_corr:
            bx = text_right - meta_drawn_w - badge_gap - badge_w
            if bx >= text_left - 2.0:
                b_r = QRectF(bx, line2_y + 0.5, badge_w, 15.0)
                painter.setBrush(_qcolor(str(tok["emerald_bg"])))
                painter.setPen(QPen(_qcolor(str(tok["emerald_bd"])), 1.0))
                painter.drawRoundedRect(b_r, 7.0, 7.0)
                painter.setFont(self._font_badge)
                painter.setPen(_qcolor(str(tok["emerald"])))
                painter.drawText(b_r, int(Qt.AlignmentFlag.AlignCenter), "اصلاحی")

        painter.restore()

    def helpEvent(self, event, view, option, index: QModelIndex) -> bool:
        if event is not None and event.type() == QEvent.Type.ToolTip and index.isValid():
            ex_data = index.data(_ExerciseLibraryModel.ROLE_DATA)
            if ex_data:
                pos = event.pos()
                if self.check_rect(option.rect).contains(pos):
                    QToolTip.showText(event.globalPos(), "افزودن به صف انتخاب ترتیبی", view)
                    return True
                if self.add_rect(option.rect).contains(pos):
                    QToolTip.showText(event.globalPos(), "افزودن فوری این حرکت به روز فعال", view)
                    return True
                name_fa = str(ex_data.get("name_fa") or "")
                name_en = str(ex_data.get("name_en") or "").strip()
                tip = f"{name_fa}\n{name_en}" if name_en else name_fa
                QToolTip.showText(event.globalPos(), tip, view)
                return True
        return super().helpEvent(event, view, option, index)


class _VirtualizedExerciseListView(QListView):
    """High-speed virtualized QListView rendering 1,000+ exercises at 60 FPS with a single flash timer."""

    queue_toggled = pyqtSignal(int)
    add_clicked = pyqtSignal(dict)

    def __init__(self, model: _ExerciseLibraryModel, parent=None):
        super().__init__(parent)
        self.setObjectName("lib_virtual_list")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setModel(model)
        self._model = model
        self._delegate = _ExerciseCardDelegate(self)
        self.setItemDelegate(self._delegate)

        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSelectionMode(QListView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setSpacing(0)

        self._hover_row: int = -1
        self._hover_part: str = ""
        self._flash_until: Dict[int, int] = {}
        self._tick_ms: int = 0
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._cleanup_flashes)

    @property
    def delegate(self) -> _ExerciseCardDelegate:
        return self._delegate

    def hover_state(self) -> Tuple[int, str]:
        return (self._hover_row, self._hover_part)

    def _hit_part(self, index: QModelIndex, pos: QPoint) -> str:
        rect = self.visualRect(index)
        if self._delegate.check_rect(rect).contains(pos):
            return "check"
        if self._delegate.add_rect(rect).contains(pos):
            return "add"
        return "card"

    def _update_hover(self, new_row: int, new_part: str) -> None:
        if new_row == self._hover_row and new_part == self._hover_part:
            return
        old_row = self._hover_row
        self._hover_row = new_row
        self._hover_part = new_part
        self.viewport().setCursor(
            Qt.CursorShape.PointingHandCursor if new_part in ("check", "add") else Qt.CursorShape.ArrowCursor
        )
        if old_row >= 0:
            self.viewport().update(self.visualRect(self._model.index(old_row, 0)))
        if new_row >= 0 and new_row != old_row:
            self.viewport().update(self.visualRect(self._model.index(new_row, 0)))

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        if idx.isValid():
            self._update_hover(idx.row(), self._hit_part(idx, pos))
        else:
            self._update_hover(-1, "")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._update_hover(-1, "")
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            idx = self.indexAt(pos)
            if idx.isValid():
                ex_data = idx.data(_ExerciseLibraryModel.ROLE_DATA)
                if ex_data:
                    part = self._hit_part(idx, pos)
                    ex_id = int(ex_data["id"])
                    if part == "check":
                        self.queue_toggled.emit(ex_id)
                        event.accept()
                        return
                    if part == "add":
                        self.trigger_flash(ex_id)
                        self.add_clicked.emit(ex_data)
                        event.accept()
                        return
        super().mouseReleaseEvent(event)

    def trigger_flash(self, ex_id: int, duration_ms: int = 700) -> None:
        import time
        eid = int(ex_id)
        now_ms = int(time.monotonic() * 1000)
        self._flash_until[eid] = now_ms + int(duration_ms)
        self._model.set_flashing(eid, True)
        self._schedule_next_flash_cleanup(now_ms)

    def _schedule_next_flash_cleanup(self, now_ms: int) -> None:
        if not self._flash_until:
            self._flash_timer.stop()
            return
        soonest = min(self._flash_until.values())
        delay = max(16, soonest - now_ms)
        self._flash_timer.start(delay)

    def _cleanup_flashes(self) -> None:
        import time
        now_ms = int(time.monotonic() * 1000)
        expired = [eid for eid, until in self._flash_until.items() if until <= now_ms]
        for eid in expired:
            self._flash_until.pop(eid, None)
            self._model.set_flashing(eid, False)
        self._schedule_next_flash_cleanup(now_ms)


class _RailModeSwitcher(QFrame):
    """Animated dual-tab switcher at top of the right side rail ('کتابخانه حرکات' | 'آناتومی روز')."""

    mode_changed = pyqtSignal(str)  # "lib" | "anat"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("rail_mode_switcher")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

        self._mode = "lib"
        self._thumb_pos = 0.0  # 0.0 = lib (right half in RTL), 1.0 = anat (left half in RTL)
        self._hover_side: Optional[str] = None
        self._lib_count = 0
        self._anat_count = 0

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_tick)

        ThemeManager.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _key: str):
        try:
            self.update()
        except RuntimeError:
            pass

    def apply_theme(self) -> None:
        self.update()

    @property
    def current_mode(self) -> str:
        return self._mode

    def set_counts(self, lib_count: int, active_muscles: int) -> None:
        self._lib_count = max(0, int(lib_count))
        self._anat_count = max(0, int(active_muscles))
        self.update()

    def set_mode(self, mode: str, animate: bool = True, emit_signal: bool = False) -> None:
        target = "anat" if mode == "anat" else "lib"
        changed = target != self._mode
        self._mode = target
        end_pos = 1.0 if target == "anat" else 0.0
        self._anim.stop()
        if not animate:
            self._thumb_pos = end_pos
            self.update()
        else:
            self._anim.setStartValue(self._thumb_pos)
            self._anim.setEndValue(end_pos)
            self._anim.start()
        if emit_signal and changed:
            self.mode_changed.emit(target)

    def _on_anim_tick(self, val):
        self._thumb_pos = float(val)
        self.update()

    def _lib_rect(self) -> QRectF:
        pad = 3.0
        w = max(40.0, self.width() - pad * 2.0)
        half = w * 0.52
        return QRectF(pad + (w - half), pad, half, self.height() - pad * 2.0)

    def _anat_rect(self) -> QRectF:
        pad = 3.0
        w = max(40.0, self.width() - pad * 2.0)
        half = w * 0.48
        return QRectF(pad, pad, half, self.height() - pad * 2.0)

    def _side_at_x(self, x: float) -> str:
        return "lib" if x >= self._anat_rect().right() else "anat"

    def mouseMoveEvent(self, event):
        side = self._side_at_x(event.position().x())
        if side != self._hover_side:
            self._hover_side = side
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_side = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_mode(self._side_at_x(event.position().x()), animate=True, emit_signal=True)
            event.accept()
            return
        super().mousePressEvent(event)

    def _draw_tab_content(self, p: QPainter, rect: QRectF, label: str, badge: str, active: bool, tok: dict) -> None:
        fg = QColor(str(tok["accent_fg"])) if active else QColor(str(tok["text_soft"]))
        f_lbl = QFont("Vazirmatn")
        f_lbl.setPixelSize(11)
        f_lbl.setBold(True)
        f_cnt = QFont("Vazirmatn")
        f_cnt.setPixelSize(9)
        f_cnt.setBold(True)

        fm_l = QFontMetrics(f_lbl)
        fm_c = QFontMetrics(f_cnt)
        lw = fm_l.horizontalAdvance(label)
        bw = fm_c.horizontalAdvance(badge) + 10.0
        gap = 5.0
        total_w = lw + gap + bw
        start_x = rect.center().x() + total_w / 2.0  # RTL start (right edge)

        lbl_rect = QRectF(start_x - lw, rect.top(), lw, rect.height())
        badge_h = 17.0
        badge_rect = QRectF(lbl_rect.left() - gap - bw, rect.center().y() - badge_h / 2.0, bw, badge_h)

        if active:
            b_bg = QColor(255, 255, 255, 58)
            b_fg = QColor("#FFFFFF")
        else:
            b_bg = QColor(str(tok["surface3"]))
            b_fg = QColor(str(tok["muted"]))

        p.setPen(fg)
        p.setFont(f_lbl)
        p.drawText(lbl_rect, int(Qt.AlignmentFlag.AlignCenter), label)

        p.setBrush(b_bg)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(badge_rect, badge_h / 2.0, badge_h / 2.0)
        p.setPen(b_fg)
        p.setFont(f_cnt)
        p.drawText(badge_rect, int(Qt.AlignmentFlag.AlignCenter), badge)

    def paintEvent(self, _event):
        tok = get_studio_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        outer = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QColor(str(tok["surface2"])))
        p.setPen(QPen(QColor(str(tok["border"])), 1.0))
        p.drawRoundedRect(outer, 10.0, 10.0)

        r_lib = self._lib_rect()
        r_anat = self._anat_rect()
        t = self._thumb_pos
        thumb = QRectF(
            r_lib.x() + (r_anat.x() - r_lib.x()) * t,
            r_lib.y(),
            r_lib.width() + (r_anat.width() - r_lib.width()) * t,
            r_lib.height(),
        )

        if self._hover_side == "lib" and self._mode != "lib":
            p.setBrush(QColor(str(tok["surface3"])))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r_lib, 7.0, 7.0)
        elif self._hover_side == "anat" and self._mode != "anat":
            p.setBrush(QColor(str(tok["surface3"])))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r_anat, 7.0, 7.0)

        p.setBrush(QColor(str(tok["accent"])))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(thumb, 7.0, 7.0)

        anat_badge = f"\u2067{to_fa_digits(self._anat_count)} عضله\u2069" if self._anat_count > 0 else "۰"
        self._draw_tab_content(p, r_lib, "بانک حرکات", to_fa_digits(self._lib_count), self._thumb_pos < 0.5, tok)
        self._draw_tab_content(p, r_anat, "آناتومی روز", anat_badge, self._thumb_pos >= 0.5, tok)
        p.end()


class QuickExerciseLibraryRail(QWidget):
    """
    Collapsible right side rail (~296px) using Model 1 animated dual-tab switcher:
    - Tab 'lib': full-height Quick Exercise Library (search + 4x3 muscle grid + ordered queue + batch bar + custom add).
    - Tab 'anat': full-height WorkoutAnatomyMiniWidget (180° animated flip Front/Back + red/emerald overlays + volume bars).
    """

    add_single_requested = pyqtSignal(dict)
    batch_add_requested = pyqtSignal(list)  # list[dict] in exact queued order
    add_custom_requested = pyqtSignal(str)  # suggested name (current search text)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("quick_exercise_rail")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedWidth(296)

        self._exercises: List[dict] = []
        self._by_id: Dict[int, dict] = {}
        self._active_filter: Optional[str] = None
        self._queue: List[int] = []
        self._typing_from_user: bool = False
        self.filter_buttons: Dict[str, QPushButton] = {}

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(70)
        self._search_timer.timeout.connect(self._rebuild_list)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---- Top Dual-Tab Switcher (Model 1) ----
        self.rail_switcher = _RailModeSwitcher(self)
        self.rail_switcher.mode_changed.connect(
            lambda m: self.rail_stack.setCurrentIndex(1 if m == "anat" else 0)
        )
        root.addWidget(self.rail_switcher)

        self.rail_stack = QStackedWidget(self)
        self.rail_stack.setObjectName("quick_rail_stack")
        root.addWidget(self.rail_stack, 1)

        # ---- Page 0: Full-Height Quick Exercise Library ----
        self.lib_card = QFrame(self.rail_stack)
        self.lib_card.setObjectName("quick_lib_card")
        ll = QVBoxLayout(self.lib_card)
        ll.setContentsMargins(10, 10, 10, 10)
        ll.setSpacing(7)

        # Redundant sub-header removed (title & count are already shown in top tab switcher)
        self._lbl_lib_title = QLabel("بانک حرکات", self.lib_card)
        self._lbl_lib_title.setObjectName("lib_title")
        self._lbl_lib_title.hide()
        self._lbl_lib_count = QLabel("۰ حرکت", self.lib_card)
        self._lbl_lib_count.setObjectName("lib_count")
        self._lbl_lib_count.hide()

        self.txt_search = QLineEdit(self.lib_card)
        self.txt_search.setObjectName("lib_search_input")
        self.txt_search.setFixedHeight(32)
        self.txt_search.setPlaceholderText("جستجوی نام حرکت فارسی یا انگلیسی")
        self.txt_search.textEdited.connect(self._on_search_user_edited)
        self.txt_search.textChanged.connect(self._on_search_text_changed)
        ll.addWidget(self.txt_search)

        # Exact 4x3 muscle filter grid (NO 'همه' button!)
        self._grid_wrap = QWidget(self.lib_card)
        self._grid_wrap.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        grid = QGridLayout(self._grid_wrap)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        for idx, entry in enumerate(MUSCLE_FILTERS):
            m_key = entry["key"]
            btn = QPushButton(entry["label"], self._grid_wrap)
            btn.setObjectName(f"mf_btn_{m_key}")
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pm = load_muscle_thumb_pixmap(m_key, size=18, circular=True)
            if not pm.isNull():
                btn.setIcon(QIcon(pm))
                btn.setIconSize(QSize(18, 18))
            btn.setToolTip(f"فیلتر بر اساس {entry['label']} (کلیک مجدد برای نمایش همه)")
            btn.clicked.connect(lambda _=False, k=m_key: self.toggle_muscle_filter(k))
            self.filter_buttons[m_key] = btn
            grid.addWidget(btn, idx // 3, idx % 3)
        ll.addWidget(self._grid_wrap)

        # Virtualized exercise list stack (Page 0 = QListView, Page 1 = reusable empty card)
        self._list_stack = QStackedWidget(self.lib_card)
        self._list_stack.setObjectName("lib_list_stack")
        self._list_stack.setMinimumHeight(110)

        self.list_model = _ExerciseLibraryModel(self._list_stack)
        self.list_view = _VirtualizedExerciseListView(self.list_model, self._list_stack)
        self.list_view.queue_toggled.connect(self.toggle_queue)
        self.list_view.add_clicked.connect(self.add_single_requested.emit)
        self._list_stack.addWidget(self.list_view)

        empty_page = QWidget(self._list_stack)
        ep_lay = QVBoxLayout(empty_page)
        ep_lay.setContentsMargins(0, 0, 0, 0)
        ep_lay.setSpacing(0)
        self._empty_box = QFrame(empty_page)
        self._empty_box.setObjectName("lib_empty_box")
        el = QVBoxLayout(self._empty_box)
        el.setContentsMargins(10, 14, 10, 14)
        el.setSpacing(6)
        self._empty_label = QLabel("حرکتی با این فیلتر پیدا نشد", self._empty_box)
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_btn = QPushButton("افزودن حرکت دلخواه", self._empty_box)
        self._empty_btn.setFixedHeight(28)
        self._empty_btn.setIconSize(QSize(11, 11))
        self._empty_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._empty_btn.clicked.connect(lambda: self.add_custom_requested.emit(self.txt_search.text().strip()))
        el.addWidget(self._empty_label)
        el.addWidget(self._empty_btn)
        ep_lay.addWidget(self._empty_box)
        ep_lay.addStretch(1)
        self._list_stack.addWidget(empty_page)
        self._list_stack.setCurrentIndex(0)

        # Compatibility alias so callers inspecting rail.scroll_area.geometry() keep working
        self.scroll_area = self._list_stack
        ll.addWidget(self._list_stack, 1)

        # Contextual animated batch-add bar (hidden when queue is empty!)
        self.batch_bar = QFrame(self.lib_card)
        self.batch_bar.setObjectName("lib_batch_bar")
        self.batch_bar.setMaximumHeight(0)
        self.batch_bar.hide()
        bl = QHBoxLayout(self.batch_bar)
        bl.setContentsMargins(0, 6, 0, 0)
        bl.setSpacing(5)

        self.btn_batch_add = QPushButton("افزودن به روز فعال", self.batch_bar)
        self.btn_batch_add.setObjectName("lib_batch_add_btn")
        self.btn_batch_add.setFixedHeight(32)
        self.btn_batch_add.setIconSize(QSize(13, 13))
        self.btn_batch_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_batch_add.clicked.connect(self._on_batch_add_clicked)

        self.btn_batch_clear = QPushButton(self.batch_bar)
        self.btn_batch_clear.setObjectName("lib_batch_clear_btn")
        self.btn_batch_clear.setFixedSize(32, 32)
        self.btn_batch_clear.setIconSize(QSize(13, 13))
        self.btn_batch_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_batch_clear.setToolTip("پاک کردن صف انتخاب")
        self.btn_batch_clear.clicked.connect(self.clear_queue)

        bl.addWidget(self.btn_batch_add, 1)
        bl.addWidget(self.btn_batch_clear)
        ll.addWidget(self.batch_bar)

        # Compact custom/unlisted exercise button
        self.btn_add_custom = QPushButton("افزودن حرکت دلخواه", self.lib_card)
        self.btn_add_custom.setObjectName("lib_add_custom_btn")
        self.btn_add_custom.setFixedHeight(29)
        self.btn_add_custom.setIconSize(QSize(12, 12))
        self.btn_add_custom.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_custom.setToolTip("افزودن حرکت خارج از بانک حرکات (امکان ثبت یا نگهداری بدون ثبت هنگام ذخیره)")
        self.btn_add_custom.clicked.connect(lambda: self.add_custom_requested.emit(self.txt_search.text().strip()))
        ll.addWidget(self.btn_add_custom)

        self.rail_stack.addWidget(self.lib_card)

        # ---- Page 1: Full-Height Live Anatomy Mini Mannequin ----
        self.anatomy_widget = WorkoutAnatomyMiniWidget(self.rail_stack)
        self.anatomy_widget.stats_updated.connect(self._on_anatomy_stats_updated)
        self.rail_stack.addWidget(self.anatomy_widget)
        self.rail_stack.setCurrentIndex(0)

        self._batch_anim = QVariantAnimation(self)
        self._batch_anim.setDuration(220)
        self._batch_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._batch_anim.valueChanged.connect(lambda v: self.batch_bar.setMaximumHeight(max(0, int(round(float(v))))))
        self._batch_anim.finished.connect(self._on_batch_anim_done)

        ThemeManager.theme_changed.connect(self._on_theme_changed)
        self._apply_theme()

    @property
    def active_rail_tab(self) -> str:
        return "anat" if self.rail_stack.currentIndex() == 1 else "lib"

    def set_rail_tab(self, mode: str, animate: bool = True) -> None:
        target = "anat" if mode == "anat" else "lib"
        self.rail_switcher.set_mode(target, animate=animate, emit_signal=False)
        self.rail_stack.setCurrentIndex(1 if target == "anat" else 0)

    def _on_anatomy_stats_updated(self, active_muscles: int) -> None:
        self.rail_switcher.set_counts(len(self._exercises), active_muscles)

    def update_anatomy_stats(self, stats: Dict[str, Dict[str, int]]) -> None:
        self.anatomy_widget.update_muscle_stats(stats)

    def _on_theme_changed(self, _key: str):
        try:
            self._apply_theme()
            self.rail_switcher.apply_theme()
            self._refresh_filter_styles()
            self._refresh_queue_badges()
        except RuntimeError:
            pass

    def _on_batch_anim_done(self) -> None:
        if not self._queue:
            self.batch_bar.hide()
            self.batch_bar.setMaximumHeight(0)
        else:
            self.batch_bar.setMaximumHeight(42)

    def _apply_theme(self) -> None:
        tok = get_studio_tokens()
        self.lib_card.setStyleSheet(f"""
            QFrame#quick_lib_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 13px;
            }}
            QLabel#lib_title {{
                color: {tok["text"]};
                font-size: 12px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLabel#lib_count {{
                color: {tok["muted"]};
                font-size: 10px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLineEdit#lib_search_input {{
                background-color: {tok["input_bg"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 8px;
                color: {tok["text"]};
                font-size: 11px;
                padding: 0px 9px;
            }}
            QLineEdit#lib_search_input:focus {{
                border-color: {tok["accent_bd"]};
            }}
            QStackedWidget#lib_list_stack {{
                background: transparent;
                border: none;
            }}
            QListView#lib_virtual_list {{
                background: transparent;
                border: none;
                outline: none;
            }}
            QFrame#lib_empty_box {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 9px;
            }}
            {_slim_scrollbar_qss(tok)}
            QFrame#lib_batch_bar {{
                background: transparent;
                border: none;
                border-top: 1px solid {tok["border"]};
            }}
            QPushButton#lib_batch_add_btn {{
                background-color: {tok["accent"]};
                border: none;
                border-radius: 8px;
                color: {tok["accent_fg"]};
                font-size: 11px;
                font-weight: bold;
                padding: 0px 10px;
            }}
            QPushButton#lib_batch_add_btn:hover {{
                background-color: {tok["accent_hover"]};
            }}
            QPushButton#lib_batch_clear_btn {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 8px;
                padding: 0px;
            }}
            QPushButton#lib_batch_clear_btn:hover {{
                border-color: {tok["crimson_bd"]};
            }}
            QPushButton#lib_add_custom_btn {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 8px;
                color: {tok["text_soft"]};
                font-size: 11px;
                font-weight: bold;
                padding: 0px 8px;
            }}
            QPushButton#lib_add_custom_btn:hover {{
                border-color: {tok["accent_bd"]};
                color: {tok["accent"]};
                background-color: {tok["accent_bg"]};
            }}
        """)
        self._empty_label.setStyleSheet(f"color: {tok['muted']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        empty_fg = QColor(str(tok["accent"])).lighter(150).name() if tok["is_dark"] else str(tok["accent"])
        self._empty_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {tok["accent_bg"]};
                border: 1px solid {tok["accent_bd"]};
                border-radius: 7px;
                color: {empty_fg};
                font-size: 10px;
                font-weight: bold;
                padding: 0px 8px;
            }}
            QPushButton:hover {{
                border-color: {tok["accent"]};
                background-color: {tok["crimson_bg"]};
            }}
        """)
        self._empty_btn.setIcon(_make_vector_icon(_draw_plus, 11, empty_fg))
        self.btn_batch_add.setIcon(_make_vector_icon(_draw_plus, 13, str(tok["accent_fg"])))
        self.btn_add_custom.setIcon(_make_vector_icon(_draw_plus, 12, str(tok["text_soft"])))
        self.btn_batch_clear.setIcon(_make_vector_icon(_draw_close, 13, str(tok["muted"])))
        self.list_view.viewport().update()
        self._refresh_filter_styles()

    def _refresh_filter_styles(self) -> None:
        tok = get_studio_tokens()
        for m_key, btn in self.filter_buttons.items():
            active = (self._active_filter == m_key)
            if active and m_key == "corrective":
                btn.setStyleSheet(f"""
                    QPushButton#mf_btn_{m_key} {{
                        background-color: {tok["emerald_bg"]};
                        border: 1px solid {tok["emerald_bd"]};
                        border-radius: 8px;
                        color: {tok["emerald"]};
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 5px;
                    }}
                """)
            elif active:
                btn.setStyleSheet(f"""
                    QPushButton#mf_btn_{m_key} {{
                        background-color: {tok["accent_bg"]};
                        border: 1px solid {tok["accent_bd"]};
                        border-radius: 8px;
                        color: {tok["accent"]};
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 5px;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton#mf_btn_{m_key} {{
                        background-color: {tok["surface2"]};
                        border: 1px solid {tok["border"]};
                        border-radius: 8px;
                        color: {tok["text_soft"]};
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 5px;
                    }}
                    QPushButton#mf_btn_{m_key}:hover {{
                        border-color: {tok["border_strong"]};
                        color: {tok["text"]};
                    }}
                """)

    def set_exercises(self, exercises_list: Iterable[object]) -> None:
        """Accepts ORM Exercise objects or pre-normalized dicts and precomputes _haystack once."""
        norm = []
        by_id = {}
        for ex in exercises_list or []:
            if isinstance(ex, dict):
                eid = ex.get("id")
                if eid is None:
                    continue
                if "_haystack" in ex and "muscle_key" in ex:
                    d = ex
                else:
                    name_fa = str(ex.get("name_fa") or "")
                    name_en = str(ex.get("name_en") or "")
                    pm = str(ex.get("primary_muscle") or "")
                    eq = str(ex.get("equipment") or "")
                    is_corr = bool(ex.get("is_corrective", False))
                    desc = str(ex.get("description") or "")
                    contra = str(ex.get("contraindications") or "")
                    d = {
                        "id": int(eid),
                        "name_fa": name_fa,
                        "name_en": name_en,
                        "primary_muscle": pm,
                        "muscle_key": ex.get("muscle_key") or map_exercise_to_muscle_key(pm, is_corrective=False) or ("corrective" if is_corr else "chest"),
                        "equipment": eq,
                        "is_corrective": is_corr,
                        "description": desc,
                        "contraindications": contra,
                        "_haystack": self._norm_q(f"{name_fa} {name_en} {pm} {eq}"),
                    }
            else:
                eid = getattr(ex, "id", None)
                if eid is None:
                    continue
                name_fa = str(getattr(ex, "name_fa", "") or "")
                name_en = str(getattr(ex, "name_en", "") or "")
                pm = str(getattr(ex, "primary_muscle", "") or "")
                eq = str(getattr(ex, "equipment", "") or "")
                is_corr = bool(getattr(ex, "is_corrective", False))
                desc = str(getattr(ex, "description", "") or "")
                contra = str(getattr(ex, "contraindications", "") or "")
                d = {
                    "id": int(eid),
                    "name_fa": name_fa,
                    "name_en": name_en,
                    "primary_muscle": pm,
                    "muscle_key": map_exercise_to_muscle_key(pm, is_corrective=False) or ("corrective" if is_corr else "chest"),
                    "equipment": eq,
                    "is_corrective": is_corr,
                    "description": desc,
                    "contraindications": contra,
                    "_haystack": self._norm_q(f"{name_fa} {name_en} {pm} {eq}"),
                }
            norm.append(d)
            by_id[int(d["id"])] = d
        self._exercises = norm
        self._by_id = by_id
        # Drop any queued ids that no longer exist
        self._queue = [qid for qid in self._queue if qid in self._by_id]
        self.rail_switcher.set_counts(len(self._exercises), self.anatomy_widget.active_muscle_count())
        self._rebuild_list()
        self._sync_batch_bar()

    def _on_search_user_edited(self, _text: str) -> None:
        self._typing_from_user = True
        self._search_timer.start()

    def _on_search_text_changed(self, _text: str) -> None:
        if self._typing_from_user:
            self._typing_from_user = False
            return
        # Programmatic setText() updates synchronously for instant deterministic callers/tests
        self._search_timer.stop()
        self._rebuild_list()

    def get_queue_order_text(self, ex_id: int) -> str:
        eid = int(ex_id)
        try:
            pos = self._queue.index(eid) + 1
            return to_fa_digits(pos)
        except ValueError:
            return ""

    def visible_exercise_count(self) -> int:
        return self.list_model.rowCount()

    def get_visible_exercises(self) -> List[dict]:
        return list(self.list_model._items)

    def is_flashing(self, ex_id: int) -> bool:
        return self.list_model.is_flashing(ex_id)

    @property
    def active_filter(self) -> Optional[str]:
        return self._active_filter

    def toggle_muscle_filter(self, muscle_key: str) -> None:
        self._active_filter = None if self._active_filter == muscle_key else muscle_key
        self._refresh_filter_styles()
        self._rebuild_list()

    def get_queued_ids(self) -> List[int]:
        return list(self._queue)

    def toggle_queue(self, ex_id: int) -> None:
        eid = int(ex_id)
        if eid in self._queue:
            self._queue.remove(eid)
        else:
            self._queue.append(eid)
        self._refresh_queue_badges()
        self._sync_batch_bar()

    def clear_queue(self) -> None:
        if not self._queue:
            return
        self._queue.clear()
        self._refresh_queue_badges()
        self._sync_batch_bar()

    def _on_batch_add_clicked(self) -> None:
        if not self._queue:
            return
        ordered = [self._by_id[qid] for qid in self._queue if qid in self._by_id]
        self._queue.clear()
        self._refresh_queue_badges()
        self._sync_batch_bar()
        if ordered:
            self.batch_add_requested.emit(ordered)

    def _sync_batch_bar(self) -> None:
        n = len(self._queue)
        self._batch_anim.stop()
        if n > 0:
            self.btn_batch_add.setText(f"افزودن {to_fa_digits(n)} حرکت به روز فعال")
            self.batch_bar.show()
            self._batch_anim.setStartValue(float(max(0, self.batch_bar.maximumHeight())))
            self._batch_anim.setEndValue(40.0)
            self._batch_anim.start()
        else:
            if self.batch_bar.isVisible() and self.batch_bar.maximumHeight() > 0:
                self._batch_anim.setStartValue(float(self.batch_bar.maximumHeight()))
                self._batch_anim.setEndValue(0.0)
                self._batch_anim.start()
            else:
                self.batch_bar.setMaximumHeight(0)
                self.batch_bar.hide()

    def _refresh_queue_badges(self) -> None:
        self.list_model.update_queue(self._queue)

    @staticmethod
    def _norm_q(s: str) -> str:
        return (
            str(s or "")
            .replace("\u064a", "\u06cc")
            .replace("\u0649", "\u06cc")
            .replace("\u0643", "\u06a9")
            .replace("\u200c", " ")
            .strip()
            .lower()
        )

    def _filtered_exercises(self) -> List[dict]:
        q = self._norm_q(self.txt_search.text())
        active_f = self._active_filter
        out = []
        for ex in self._exercises:
            if active_f:
                if active_f == "corrective":
                    if not ex["is_corrective"]:
                        continue
                elif ex["muscle_key"] != active_f:
                    continue
            if q and q not in ex.get("_haystack", ""):
                continue
            out.append(ex)
        return out

    def _rebuild_list(self) -> None:
        filtered = self._filtered_exercises()
        self._lbl_lib_count.setText(f"{to_fa_digits(len(filtered))} حرکت")
        self.list_model.set_items(filtered, self._queue)
        if not filtered:
            q_txt = self.txt_search.text().strip()
            self._empty_btn.setText(f"\u2067افزودن «\u2068{q_txt}\u2069» به روز فعال\u2069" if q_txt else "افزودن حرکت دلخواه")
            self._list_stack.setCurrentIndex(1)
        else:
            self._list_stack.setCurrentIndex(0)


# =========================================================================
# 6. DraggableDayTabBar
# =========================================================================

class _DayTabPill(QFrame):
    """Draggable day tab pill with grip, day label, exercise count badge, and delete '×'."""

    clicked = pyqtSignal(int)
    delete_clicked = pyqtSignal(int)
    dropped = pyqtSignal(int, int)

    def __init__(self, index: int, label: str, ex_count: int, active: bool, can_delete: bool, compact: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("day_tab_pill")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(32)
        self.index = int(index)
        self._ex_count = int(ex_count)
        self._active = bool(active)
        self._compact = False
        self._drag_over = False
        self._press_pos: Optional[QPoint] = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 5, 0)
        lay.setSpacing(4)

        self.lbl_grip = QLabel(self)
        self.lbl_grip.setFixedSize(9, 14)
        self.lbl_grip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_grip)

        self.lbl_name = QLabel(label, self)
        self.lbl_name.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.lbl_name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.lbl_name)

        self.btn_del = QPushButton("×", self)
        self.btn_del.setObjectName("day_tab_del_btn")
        self.btn_del.setFixedSize(16, 16)
        self.btn_del.setEnabled(bool(can_delete))
        self.btn_del.setToolTip("حذف این روز" if can_delete else "حداقل یک روز باید در برنامه باقی بماند")
        self.btn_del.setCursor(Qt.CursorShape.PointingHandCursor if can_delete else Qt.CursorShape.ArrowCursor)
        self.btn_del.clicked.connect(lambda: self.delete_clicked.emit(self.index))
        lay.addWidget(self.btn_del)

        self._apply_style()

    def _apply_style(self) -> None:
        tok = get_studio_tokens()
        is_dark_low_accent = bool(tok.get("is_dark")) and QColor(str(tok["accent"])).lightness() < 110
        active_fg = str(tok["rose"]) if is_dark_low_accent else str(tok["accent"])
        active_bg = str(tok["crimson_bg"]) if is_dark_low_accent else str(tok["accent_bg"])
        active_bd = str(tok["crimson_bd"]) if is_dark_low_accent else str(tok["accent_bd"])
        self.lbl_grip.setPixmap(_draw_grip_pixmap(active_fg if self._active else str(tok["muted"])))
        if self._drag_over:
            self.setStyleSheet(f"""
                QFrame#day_tab_pill {{
                    background-color: {active_bg};
                    border: 2px solid {active_fg};
                    border-radius: 9px;
                }}
            """)
        elif self._active:
            self.setStyleSheet(f"""
                QFrame#day_tab_pill {{
                    background-color: {active_bg};
                    border: 1px solid {active_bd};
                    border-radius: 9px;
                }}
            """)
        else:
            self.setStyleSheet(f"""
                QFrame#day_tab_pill {{
                    background-color: {tok["surface2"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 9px;
                }}
                QFrame#day_tab_pill:hover {{
                    border-color: {tok["border_strong"]};
                }}
            """)
        self.lbl_name.setStyleSheet(f"""
            color: {active_fg if self._active else tok["text_soft"]};
            font-size: 11px; font-weight: bold; background: transparent; border: none;
        """)
        self.btn_del.setStyleSheet(f"""
            QPushButton#day_tab_del_btn {{
                background: transparent;
                border: none;
                border-radius: 5px;
                color: {tok["muted"]};
                font-size: 14px;
                font-weight: bold;
                padding: 0px;
            }}
            QPushButton#day_tab_del_btn:hover:enabled {{
                background-color: {tok["crimson"]};
                color: #FFFFFF;
            }}
            QPushButton#day_tab_del_btn:disabled {{
                color: {_rgba(str(tok["muted"]), 0.35)};
            }}
        """)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self.clicked.emit(self.index)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._press_pos is not None:
            if (event.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(MIME_DAY_TAB, str(self.index).encode("utf-8"))
                drag.setMimeData(mime)
                drag.setPixmap(self.grab())
                drag.setHotSpot(self._press_pos)
                self._press_pos = None
                drag.exec(Qt.DropAction.MoveAction)
                return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME_DAY_TAB):
            src = int(bytes(event.mimeData().data(MIME_DAY_TAB)).decode("utf-8"))
            if src != self.index:
                self._drag_over = True
                self._apply_style()
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, _event):
        self._drag_over = False
        self._apply_style()

    def dropEvent(self, event):
        self._drag_over = False
        self._apply_style()
        if event.mimeData().hasFormat(MIME_DAY_TAB):
            src = int(bytes(event.mimeData().data(MIME_DAY_TAB)).decode("utf-8"))
            if src != self.index:
                self.dropped.emit(src, self.index)
            event.acceptProposedAction()
            return
        event.ignore()


class DraggableDayTabBar(QWidget):
    """Horizontal container of draggable day pills with reorder/select/delete signals."""

    day_selected = pyqtSignal(int)
    day_moved = pyqtSignal(int, int)
    day_delete_requested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("draggable_day_tab_bar")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self._days_summary: List[Tuple[str, int, str]] = []
        self._active_idx = 0
        self._pills: List[_DayTabPill] = []

        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(4)
        ThemeManager.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _key: str):
        try:
            for pill in self._pills:
                pill._apply_style()
        except RuntimeError:
            pass

    def count(self) -> int:
        return len(self._pills)

    def currentIndex(self) -> int:
        return self._active_idx

    def set_days(self, days_summary: List[Tuple], active_idx: int) -> None:
        """
        days_summary: list of (tab_label, ex_count[, tooltip_title])
        """
        norm = []
        for item in days_summary or []:
            if len(item) >= 3:
                norm.append((str(item[0]), int(item[1]), str(item[2] or "")))
            else:
                norm.append((str(item[0]), int(item[1]), ""))
        self._days_summary = norm
        self._active_idx = max(0, min(len(norm) - 1, int(active_idx))) if norm else 0
        self._rebuild()

    def _rebuild(self) -> None:
        _clear_layout_immediate(self._lay)
        self._pills.clear()

        can_delete = len(self._days_summary) > 1
        self._lay.setSpacing(4)
        for i, (label, ex_cnt, tip) in enumerate(self._days_summary):
            pill = _DayTabPill(i, label, ex_cnt, active=(i == self._active_idx), can_delete=can_delete, compact=False, parent=self)
            if tip:
                pill.setToolTip(tip)
            pill.clicked.connect(self.day_selected.emit)
            pill.delete_clicked.connect(self.day_delete_requested.emit)
            pill.dropped.connect(self.day_moved.emit)
            self._pills.append(pill)
            self._lay.addWidget(pill)
        self._lay.addStretch(1)


# =========================================================================
# 7. WorkoutTableHeader + WorkoutExerciseRowCard
# =========================================================================

_ROW_COL_WIDTHS = {
    "idx": 38,
    "set_type": 120,
    "sets": 44,
    "reps": 60,
    "weight": 54,
    "rest": 54,
    "tempo": 62,
    "actions": 102,
}


class WorkoutTableHeader(QFrame):
    """Fixed column header aligned 1:1 with WorkoutExerciseRowCard."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("workout_table_header")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(32)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(5)

        specs = [
            ("#", _ROW_COL_WIDTHS["idx"], Qt.AlignmentFlag.AlignCenter),
            ("نام حرکت و گروه عضلانی", 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter),
            ("سیستم ست", _ROW_COL_WIDTHS["set_type"], Qt.AlignmentFlag.AlignCenter),
            ("ست", _ROW_COL_WIDTHS["sets"], Qt.AlignmentFlag.AlignCenter),
            ("تکرار", _ROW_COL_WIDTHS["reps"], Qt.AlignmentFlag.AlignCenter),
            ("وزنه", _ROW_COL_WIDTHS["weight"], Qt.AlignmentFlag.AlignCenter),
            ("استراحت", _ROW_COL_WIDTHS["rest"], Qt.AlignmentFlag.AlignCenter),
            ("ریتم", _ROW_COL_WIDTHS["tempo"], Qt.AlignmentFlag.AlignCenter),
            ("عملیات", _ROW_COL_WIDTHS["actions"], Qt.AlignmentFlag.AlignCenter),
        ]
        self._labels = []
        for text, width, align in specs:
            lbl = QLabel(text, self)
            lbl.setAlignment(align)
            if width > 0:
                lbl.setFixedWidth(width)
                lay.addWidget(lbl)
            else:
                lay.addWidget(lbl, 1)
            self._labels.append(lbl)

        ThemeManager.theme_changed.connect(self._on_theme_changed)
        self._apply_theme()

    def _on_theme_changed(self, _key: str):
        try:
            self._apply_theme()
        except RuntimeError:
            pass

    def _apply_theme(self) -> None:
        tok = get_studio_tokens()
        self.setStyleSheet(f"""
            QFrame#workout_table_header {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 9px;
            }}
        """)
        for lbl in self._labels:
            lbl.setStyleSheet(f"color: {tok['muted']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")


class _CenteredSetTypeCombo(NoWheelComboBox):
    """NoWheelComboBox that horizontally & vertically centers its closed display text without colliding with the dropdown arrow."""

    def paintEvent(self, event):
        painter = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        arrow_r = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, opt, QStyle.SubControl.SC_ComboBoxArrow, self
        )
        r = self.rect()
        if arrow_r.isValid() and arrow_r.center().x() > r.center().x():
            text_r = r.adjusted(4, 0, -(r.right() - arrow_r.left() + 2), 0)
        elif arrow_r.isValid():
            text_r = r.adjusted(arrow_r.right() + 2, 0, -4, 0)
        else:
            text_r = r.adjusted(6, 0, -6, 0)
        fm = painter.fontMetrics()
        elided = fm.elidedText(self.currentText(), Qt.TextElideMode.ElideRight, max(10, text_r.width()))
        painter.drawText(text_r, int(Qt.AlignmentFlag.AlignCenter), elided)


class WorkoutExerciseRowCard(QFrame):
    """
    Compact single-row exercise card featuring:
    - Drag grip + row index '#' (drag-and-drop reorder inside day).
    - Static Exercise Name + muscle/corrective badge + vector caution chip.
    - Color-coded Persian NoWheelComboBox for set_type (or '↳ متصل به بالایی' badge if paired).
    - Sets (allows '0'), Reps, Weight, Rest, Tempo pill inputs with NoWheelEventFilter.
    - Compact vector actions: Note toggle, Up, Down, Delete.
    - Smart inline note bar directly beneath the row (auto-open when note non-empty).
    - Visual emerald/purple right-edge connector border for Superset/Triset groups.
    """

    changed = pyqtSignal()
    set_type_changed = pyqtSignal(int, str)
    move_requested = pyqtSignal(int, int)   # (row_idx, delta)
    delete_requested = pyqtSignal(int)      # (row_idx)
    row_dropped = pyqtSignal(int, int)      # (from_idx, to_idx)
    field_edited = pyqtSignal(str)          # target_key e.g. 'sets:0:1'

    def __init__(
        self,
        day_idx: int,
        row_idx: int,
        total_rows: int,
        ex_data: dict,
        role_info: dict,
        group_pos: str = "single",  # "single" | "start" | "mid" | "end"
        caution_text: Optional[str] = None,
        wheel_filter: Optional[QObject] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("workout_ex_row_card")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setAcceptDrops(True)

        self.day_idx = int(day_idx)
        self.row_idx = int(row_idx)
        self.total_rows = int(total_rows)
        self.ex_data = dict(ex_data)
        self.role_info = dict(role_info or {})
        self.group_pos = group_pos
        self.caution_text = caution_text
        self._wheel_filter = wheel_filter
        self._drag_over = False
        self._press_pos: Optional[QPoint] = None
        self._field_states: Dict[str, str] = {}
        self._corner_radii: Tuple[int, int, int, int] = (10, 10, 10, 10)
        self._accent_stripe_color: Optional[str] = None
        self._drag_top_color: Optional[str] = None

        note_val = str(self.ex_data.get("trainer_notes") or "").strip()
        self._note_open = bool(note_val)

        self._init_ui()
        self._apply_theme()

    def _init_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- Main Single Row ----
        row_w = QWidget(self)
        row_w.setObjectName("ex_row_transparent_wrap")
        rl = QHBoxLayout(row_w)
        rl.setContentsMargins(10, 6, 10, 6)
        rl.setSpacing(5)

        # Col 0: Grip + Index
        idx_w = QWidget(row_w)
        idx_w.setObjectName("ex_row_transparent_wrap")
        idx_w.setFixedWidth(_ROW_COL_WIDTHS["idx"])
        idx_w.setCursor(Qt.CursorShape.OpenHandCursor)
        il = QHBoxLayout(idx_w)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(3)
        self._lbl_grip = QLabel(idx_w)
        self._lbl_grip.setFixedSize(10, 16)
        self._lbl_idx = QLabel(to_fa_digits(self.row_idx + 1), idx_w)
        self._lbl_idx.setAlignment(Qt.AlignmentFlag.AlignCenter)
        il.addWidget(self._lbl_grip)
        il.addWidget(self._lbl_idx)
        rl.addWidget(idx_w)

        # Col 1: Static Exercise Name + muscle pill + vector caution chip + subtitle
        name_w = QWidget(row_w)
        name_w.setObjectName("ex_row_transparent_wrap")
        name_w.setMinimumWidth(135)
        name_w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        nl = QVBoxLayout(name_w)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(1)
        nl.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        top_l = QHBoxLayout()
        top_l.setContentsMargins(0, 0, 0, 0)
        top_l.setSpacing(5)
        ex_name = str(self.ex_data.get("exercise_text") or self.ex_data.get("custom_exercise_name") or "حرکت ورزشی")
        self.lbl_name = QLabel(ex_name, name_w)
        self.lbl_name.setObjectName("ex_row_title")
        self.lbl_name.setWordWrap(False)
        self.lbl_name.setAlignment(
            Qt.AlignmentFlag.AlignRight
            | Qt.AlignmentFlag.AlignAbsolute
            | Qt.AlignmentFlag.AlignVCenter
        )
        self.lbl_name.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.lbl_name.setToolTip(ex_name)
        top_l.addWidget(self.lbl_name)

        is_corr = bool(self.ex_data.get("is_corrective"))
        m_label = _muscle_label_from_key(self.ex_data.get("muscle_key") or "chest")
        self._lbl_muscle = QLabel("اصلاحی" if is_corr else m_label, name_w)
        self._lbl_muscle.setObjectName("ex_muscle_badge")
        top_l.addWidget(self._lbl_muscle)
        top_l.addStretch(1)
        nl.addLayout(top_l)

        # Optional subtitle line (paired hint / English name / equipment / caution chip — never crowds Exercise Name!)
        sub_l = QHBoxLayout()
        sub_l.setContentsMargins(0, 0, 0, 0)
        sub_l.setSpacing(5)
        self._caution_chip = None
        if self.caution_text:
            self._caution_chip = QFrame(name_w)
            self._caution_chip.setObjectName("ex_caution_chip")
            self._caution_chip.setFixedHeight(19)
            cl = QHBoxLayout(self._caution_chip)
            cl.setContentsMargins(5, 0, 5, 0)
            cl.setSpacing(3)
            self._caution_ico = QLabel(self._caution_chip)
            self._caution_ico.setFixedSize(11, 11)
            self._caution_lbl = QLabel(f"احتیاط: {self.caution_text}", self._caution_chip)
            self._caution_lbl.setToolTip(f"تداخل احتمالی با پرونده سلامت: {self.caution_text}")
            cl.addWidget(self._caution_ico)
            cl.addWidget(self._caution_lbl)
            sub_l.addWidget(self._caution_chip)

        sub_parts = []
        raw_sub_parts = []
        role = self.role_info.get("role", "single")
        kind = self.role_info.get("kind", "single")
        name_en = str(self.ex_data.get("name_en") or "").strip()
        equip = str(self.ex_data.get("equipment") or "").strip()
        if name_en:
            sub_parts.append(f"\u2066{name_en}\u2069")
            raw_sub_parts.append(name_en)
        if equip and equip != "سایر":
            if any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in equip):
                sub_parts.append(f"\u2066{equip}\u2069")
            else:
                sub_parts.append(equip)
            raw_sub_parts.append(equip)
        if role == "paired":
            pair_word = "تری‌ست" if kind == "triset" else "سوپرست"
            sub_parts.append(f"{pair_word} با حرکت بالایی")
            raw_sub_parts.append(f"{pair_word} با حرکت بالایی")
        self._lbl_sub = None
        if sub_parts:
            full_sub = "\u2067" + " • ".join(sub_parts) + "\u2069"
            self._lbl_sub = _ElidedLabel(full_sub, name_w, Qt.TextElideMode.ElideRight)
            self._lbl_sub.setObjectName("ex_row_sub")
            self._lbl_sub.setAlignment(
                Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignAbsolute
                | Qt.AlignmentFlag.AlignVCenter
            )
            tip_raw = " • ".join(raw_sub_parts)
            tip_sub = f"{tip_raw} (بدون استراحت بین دو حرکت)" if role == "paired" else tip_raw
            self._lbl_sub.setToolTip(tip_sub)
            sub_l.addWidget(self._lbl_sub, 1)
        else:
            sub_l.addStretch(1)
        if self._caution_chip is not None or self._lbl_sub is not None:
            nl.addLayout(sub_l)
        rl.addWidget(name_w, 1)

        # Col 2: Set Type Combo OR Paired Read-Only Badge
        st_wrap = QWidget(row_w)
        st_wrap.setObjectName("ex_row_transparent_wrap")
        st_wrap.setFixedWidth(_ROW_COL_WIDTHS["set_type"])
        sl = QHBoxLayout(st_wrap)
        sl.setContentsMargins(0, 0, 0, 0)
        self.combo_set_type: Optional[NoWheelComboBox] = None
        self.lbl_paired: Optional[QLabel] = None
        if role == "paired":
            self.lbl_paired = _PairedSetBadge(st_wrap, "متصل به بالایی")
            pair_word = "تری‌ست" if kind == "triset" else "سوپرست"
            self.lbl_paired.setToolTip(f"این حرکت به‌صورت {pair_word} به حرکت بالایی متصل است")
            sl.addWidget(self.lbl_paired)
        else:
            cmb = _CenteredSetTypeCombo(st_wrap)
            cmb.setFixedHeight(28)
            cmb.setCursor(Qt.CursorShape.PointingHandCursor)
            for st in SET_TYPES:
                cmb.addItem(st["label"], st["id"])
                cmb.setItemData(
                    cmb.count() - 1,
                    Qt.AlignmentFlag.AlignCenter,
                    Qt.ItemDataRole.TextAlignmentRole,
                )
            cur_st = normalize_set_type(self.ex_data.get("set_type"))
            idx_st = cmb.findData(cur_st)
            if idx_st >= 0:
                cmb.setCurrentIndex(idx_st)
            cmb.currentIndexChanged.connect(self._on_set_type_combo_changed)
            if self._wheel_filter is not None:
                cmb.installEventFilter(self._wheel_filter)
            self.combo_set_type = cmb
            sl.addWidget(cmb)
        rl.addWidget(st_wrap)

        # Cols 3-7: Numeric pill inputs
        self.txt_sets = self._make_input(row_w, str(self.ex_data.get("sets", "3")), _ROW_COL_WIDTHS["sets"], "sets", "مثلاً: 3")
        self.txt_reps = self._make_input(row_w, str(self.ex_data.get("reps", "10-12")), _ROW_COL_WIDTHS["reps"], "reps", "10-12")
        self.txt_weight = self._make_input(row_w, str(self.ex_data.get("weight", "-")), _ROW_COL_WIDTHS["weight"], "weight", "وزن یا -")
        self.txt_rest = self._make_input(row_w, str(self.ex_data.get("rest", "60")), _ROW_COL_WIDTHS["rest"], "rest", "ثانیه")
        self.txt_tempo = self._make_input(row_w, str(self.ex_data.get("tempo", "2-0-2-0")), _ROW_COL_WIDTHS["tempo"], "tempo", "2-0-2-0")
        rl.addWidget(self.txt_sets)
        rl.addWidget(self.txt_reps)
        rl.addWidget(self.txt_weight)
        rl.addWidget(self.txt_rest)
        rl.addWidget(self.txt_tempo)

        # Col 8: Compact action buttons
        act_w = QWidget(row_w)
        act_w.setObjectName("ex_row_transparent_wrap")
        act_w.setFixedWidth(_ROW_COL_WIDTHS["actions"])
        al = QHBoxLayout(act_w)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(3)
        al.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_notes = self._make_icon_btn(act_w, "یادداشت اختصاصی مربی")
        self.btn_notes.clicked.connect(self._toggle_note_bar)

        self.btn_up = self._make_icon_btn(act_w, "جابه‌جایی به بالا")
        self.btn_up.setEnabled(self.row_idx > 0)
        self.btn_up.clicked.connect(lambda: self.move_requested.emit(self.row_idx, -1))

        self.btn_down = self._make_icon_btn(act_w, "جابه‌جایی به پایین")
        self.btn_down.setEnabled(self.row_idx < self.total_rows - 1)
        self.btn_down.clicked.connect(lambda: self.move_requested.emit(self.row_idx, +1))

        self.btn_delete = self._make_icon_btn(act_w, "حذف حرکت از این روز")
        self.btn_delete.clicked.connect(lambda: self.delete_requested.emit(self.row_idx))

        al.addWidget(self.btn_notes)
        al.addWidget(self.btn_up)
        al.addWidget(self.btn_down)
        al.addWidget(self.btn_delete)
        rl.addWidget(act_w)

        outer.addWidget(row_w)

        # ---- Smart Inline Note Bar (toggled, auto-open if non-empty) ----
        self.note_bar = QFrame(self)
        self.note_bar.setObjectName("ex_inline_note_bar")
        nbl = QHBoxLayout(self.note_bar)
        nbl.setContentsMargins(12, 5, 12, 6)
        nbl.setSpacing(7)
        self._lbl_note_title = QLabel("یادداشت مربی:", self.note_bar)
        self.txt_inline_note = QLineEdit(str(self.ex_data.get("trainer_notes") or ""), self.note_bar)
        self.txt_inline_note.setFixedHeight(26)
        self.txt_inline_note.setPlaceholderText("نکته فنی اجرا، دامنه حرکت یا احتیاط ویژه این برنامه")
        self.txt_inline_note.textChanged.connect(self._on_note_changed)
        nbl.addWidget(self._lbl_note_title)
        nbl.addWidget(self.txt_inline_note, 1)
        self.note_bar.setVisible(self._note_open)
        outer.addWidget(self.note_bar)

    def _make_input(self, parent: QWidget, value: str, width: int, field_key: str, placeholder: str) -> QLineEdit:
        le = QLineEdit(value, parent)
        le.setFixedSize(width, 28)
        le.setAlignment(Qt.AlignmentFlag.AlignCenter)
        le.setPlaceholderText(placeholder)
        if self._wheel_filter is not None:
            le.installEventFilter(self._wheel_filter)

        def _on_edit(txt: str, k=field_key):
            self.ex_data[k] = txt
            self.field_edited.emit(f"{k}:{self.day_idx}:{self.row_idx}")
            self.changed.emit()

        le.textEdited.connect(_on_edit)
        return le

    @staticmethod
    def _make_icon_btn(parent: QWidget, tooltip: str) -> QPushButton:
        b = QPushButton(parent)
        b.setFixedSize(24, 24)
        b.setIconSize(QSize(13, 13))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tooltip)
        return b

    def _on_set_type_combo_changed(self) -> None:
        if self.combo_set_type is None:
            return
        st = normalize_set_type(self.combo_set_type.currentData())
        self.ex_data["set_type"] = st
        self.field_edited.emit(f"set_type:{self.day_idx}:{self.row_idx}")
        self.set_type_changed.emit(self.row_idx, st)

    def _on_note_changed(self, text: str) -> None:
        self.ex_data["trainer_notes"] = text
        self.ex_data["is_custom"] = bool(text.strip())
        self._apply_note_btn_style()
        self.changed.emit()

    def _toggle_note_bar(self) -> None:
        self._note_open = not self._note_open
        self.note_bar.setVisible(self._note_open)
        self._apply_note_btn_style()
        if self._note_open:
            self.txt_inline_note.setFocus()

    def get_field_widget(self, field_name: str) -> Optional[QWidget]:
        return {
            "sets": self.txt_sets,
            "reps": self.txt_reps,
            "weight": self.txt_weight,
            "rest": self.txt_rest,
            "tempo": self.txt_tempo,
            "set_type": self.combo_set_type or self.lbl_paired,
            "note": self.txt_inline_note,
        }.get(field_name)

    def set_field_state(self, field_name: str, state: Optional[str]) -> None:
        if state:
            self._field_states[field_name] = state
        else:
            self._field_states.pop(field_name, None)
        self._apply_input_styles()

    def _apply_input_styles(self) -> None:
        tok = get_studio_tokens()
        mapping = {
            "sets": self.txt_sets,
            "reps": self.txt_reps,
            "weight": self.txt_weight,
            "rest": self.txt_rest,
            "tempo": self.txt_tempo,
        }
        for key, le in mapping.items():
            st = self._field_states.get(key)
            if st == "error":
                bd = str(tok["crimson"])
                bg = str(tok["crimson_bg"])
                bw = "2px"
            elif st == "fixed":
                bd = str(tok["emerald"])
                bg = str(tok["emerald_bg"])
                bw = "2px"
            else:
                bd = str(tok["border"])
                bg = str(tok["surface"])
                bw = "1px"
            le.setStyleSheet(f"""
                QLineEdit {{
                    background-color: {bg};
                    border: {bw} solid {bd};
                    border-radius: 7px;
                    color: {tok["text"]};
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0px 4px;
                }}
                QLineEdit:focus {{
                    border-color: {bd if st in ("error", "fixed") else tok["accent_bd"]};
                }}
            """)

        if self.combo_set_type is not None:
            st_val = normalize_set_type(self.combo_set_type.currentData())
            st_bg, st_bd, st_fg = _set_type_style_colors(st_val, tok)
            if self._field_states.get("set_type") == "error":
                st_bd = str(tok["crimson"])
                bw = "2px"
            elif self._field_states.get("set_type") == "fixed":
                st_bd = str(tok["emerald"])
                bw = "2px"
            else:
                bw = "1px"
            self.combo_set_type.setStyleSheet(f"""
                QComboBox {{
                    background-color: {st_bg};
                    border: {bw} solid {st_bd};
                    border-radius: 7px;
                    color: {st_fg};
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 6px;
                }}
                QComboBox::drop-down {{
                    subcontrol-origin: padding;
                    subcontrol-position: top left;
                    border: none;
                    background: transparent;
                    background-color: transparent;
                    width: 18px;
                }}
                QComboBox QAbstractItemView {{
                    background-color: {tok["surface"]};
                    color: {tok["text"]};
                    border: 1px solid {tok["border_strong"]};
                    selection-background-color: {tok["accent_bg"]};
                    selection-color: {tok["accent"]};
                }}
            """)

    def _apply_note_btn_style(self) -> None:
        tok = get_studio_tokens()
        has_note = bool(self.txt_inline_note.text().strip()) or self._note_open
        if has_note:
            self.btn_notes.setIcon(_make_vector_icon(_draw_note, 13, str(tok["amber"])))
            self.btn_notes.setStyleSheet(f"""
                QPushButton {{
                    background-color: {tok["amber_bg"]};
                    border: 1px solid {tok["amber_bd"]};
                    border-radius: 6px;
                    padding: 0px;
                }}
            """)
        else:
            self.btn_notes.setIcon(_make_vector_icon(_draw_note, 13, str(tok["muted"])))
            self.btn_notes.setStyleSheet(f"""
                QPushButton {{
                    background-color: {tok["surface"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 6px;
                    padding: 0px;
                }}
                QPushButton:hover {{
                    border-color: {tok["border_strong"]};
                }}
            """)

    def _apply_theme(self) -> None:
        tok = get_studio_tokens()
        kind = self.role_info.get("kind", "single")
        role = self.role_info.get("role", "single")

        tl, tr, bl, br = 10, 10, 10, 10
        if self.group_pos == "start":
            bl, br = 4, 4
        elif self.group_pos == "mid":
            tl, tr, bl, br = 4, 4, 4, 4
        elif self.group_pos == "end":
            tl, tr = 4, 4

        is_super = (kind == "superset" and role in ("leader", "paired"))
        is_tri = (kind == "triset" and role in ("leader", "paired"))
        self._corner_radii = (tl, tr, bl, br)
        if self._drag_over:
            bd_col = str(tok["border_strong"])
            self._drag_top_color = str(tok["accent"])
            self._accent_stripe_color = None
            bg_col = str(tok["surface2"])
        elif is_super:
            bd_col = str(tok["emerald_bd"])
            self._accent_stripe_color = str(tok["emerald"])
            self._drag_top_color = None
            bg_col = str(tok["surface2"])
        elif is_tri:
            bd_col = str(tok["purple_bd"])
            self._accent_stripe_color = str(tok["purple"])
            self._drag_top_color = None
            bg_col = str(tok["surface2"])
        else:
            bd_col = str(tok["border"])
            self._accent_stripe_color = None
            self._drag_top_color = None
            bg_col = str(tok["surface2"] if self.row_idx % 2 == 0 else tok["surface"])

        self.setStyleSheet(f"""
            QFrame#workout_ex_row_card {{
                background-color: {bg_col};
                border: 1px solid {bd_col};
                border-top-left-radius: {tl}px;
                border-top-right-radius: {tr}px;
                border-bottom-left-radius: {bl}px;
                border-bottom-right-radius: {br}px;
            }}
            QWidget#ex_row_transparent_wrap {{
                background: transparent;
                border: none;
            }}
        """)
        self.update()

        self._lbl_grip.setPixmap(_draw_grip_pixmap(str(tok["muted"])))
        self._lbl_idx.setStyleSheet(f"color: {tok['muted']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self.lbl_name.setStyleSheet(f"color: {tok['text']}; font-size: 12px; font-weight: bold; background: transparent; border: none;")

        if bool(self.ex_data.get("is_corrective")):
            self._lbl_muscle.setStyleSheet(f"""
                QLabel#ex_muscle_badge {{
                    background-color: {tok["emerald_bg"]};
                    border: 1px solid {tok["emerald_bd"]};
                    border-radius: 8px;
                    color: {tok["emerald"]};
                    font-size: 9px;
                    font-weight: bold;
                    padding: 1px 6px;
                }}
            """)
        else:
            self._lbl_muscle.setStyleSheet(f"""
                QLabel#ex_muscle_badge {{
                    background-color: {tok["surface3"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 8px;
                    color: {tok["text_soft"]};
                    font-size: 9px;
                    font-weight: bold;
                    padding: 1px 6px;
                }}
            """)

        if self._caution_chip is not None:
            self._caution_chip.setStyleSheet(f"""
                QFrame#ex_caution_chip {{
                    background-color: {tok["amber_bg"]};
                    border: 1px solid {tok["amber_bd"]};
                    border-radius: 8px;
                }}
            """)
            self._caution_ico.setPixmap(_make_vector_icon(_draw_warning_triangle, 11, str(tok["amber"])).pixmap(11, 11))
            self._caution_lbl.setStyleSheet(f"color: {tok['amber']}; font-size: 9px; font-weight: bold; background: transparent; border: none;")

        if self._lbl_sub is not None:
            sub_col = tok["purple"] if (role == "paired" and kind == "triset") else (tok["emerald"] if role == "paired" else tok["muted"])
            self._lbl_sub.setStyleSheet(f"color: {sub_col}; font-size: 10px; background: transparent; border: none;")

        if self.lbl_paired is not None:
            p_bg = tok["purple_bg"] if kind == "triset" else tok["emerald_bg"]
            p_bd = tok["purple_bd"] if kind == "triset" else tok["emerald_bd"]
            p_fg = tok["purple"] if kind == "triset" else tok["emerald"]
            self.lbl_paired.apply_colors(str(p_bg), str(p_bd), str(p_fg))

        self._apply_input_styles()
        self._apply_note_btn_style()

        arrow_qss = f"""
            QPushButton {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 6px;
                padding: 0px;
            }}
            QPushButton:hover:enabled {{
                border-color: {tok["border_strong"]};
            }}
        """
        up_col = str(tok["text_soft"] if self.btn_up.isEnabled() else tok["border_strong"])
        dn_col = str(tok["text_soft"] if self.btn_down.isEnabled() else tok["border_strong"])
        self.btn_up.setIcon(_make_vector_icon(_draw_chevron_up, 13, up_col))
        self.btn_up.setStyleSheet(arrow_qss)
        self.btn_down.setIcon(_make_vector_icon(_draw_chevron_down, 13, dn_col))
        self.btn_down.setStyleSheet(arrow_qss)

        self.btn_delete.setIcon(_make_vector_icon(_draw_trash, 13, str(tok["muted"])))
        self.btn_delete.setStyleSheet(f"""
            QPushButton {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 6px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background-color: {tok["crimson_bg"]};
                border-color: {tok["crimson_bd"]};
            }}
        """)

        self.note_bar.setStyleSheet(f"""
            QFrame#ex_inline_note_bar {{
                background-color: {tok["note_bg"]};
                border: none;
                border-top: 1px solid {tok["border"]};
                border-bottom-left-radius: {bl - 1}px;
                border-bottom-right-radius: {br - 1}px;
            }}
        """)
        self._lbl_note_title.setStyleSheet(f"color: {tok['amber']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self.txt_inline_note.setStyleSheet(f"""
            QLineEdit {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 6px;
                color: {tok["text"]};
                font-size: 11px;
                padding: 0px 8px;
            }}
            QLineEdit:focus {{
                border-color: {tok["amber_bd"]};
            }}
        """)

    # Drag-and-drop row reordering
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._press_pos is not None:
            if (event.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(MIME_ROW_IDX, str(self.row_idx).encode("utf-8"))
                drag.setMimeData(mime)
                drag.setPixmap(self.grab())
                drag.setHotSpot(QPoint(min(self._press_pos.x(), self.width() // 2), min(self._press_pos.y(), 20)))
                self._press_pos = None
                drag.exec(Qt.DropAction.MoveAction)
                return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME_ROW_IDX):
            src = int(bytes(event.mimeData().data(MIME_ROW_IDX)).decode("utf-8"))
            if src != self.row_idx:
                self._drag_over = True
                self._apply_theme()
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, _event):
        self._drag_over = False
        self._apply_theme()

    def dropEvent(self, event):
        self._drag_over = False
        self._apply_theme()
        if event.mimeData().hasFormat(MIME_ROW_IDX):
            src = int(bytes(event.mimeData().data(MIME_ROW_IDX)).decode("utf-8"))
            if src != self.row_idx:
                self.row_dropped.emit(src, self.row_idx)
            event.acceptProposedAction()
            return
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._accent_stripe_color and not self._drag_top_color:
            return
        r = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        tl, tr, bl, br = (max(0.0, float(v) - 1.0) for v in self._corner_radii)
        path = QPainterPath()
        path.moveTo(r.left() + tl, r.top())
        path.lineTo(r.right() - tr, r.top())
        if tr > 0:
            path.arcTo(QRectF(r.right() - 2.0 * tr, r.top(), 2.0 * tr, 2.0 * tr), 90.0, -90.0)
        path.lineTo(r.right(), r.bottom() - br)
        if br > 0:
            path.arcTo(QRectF(r.right() - 2.0 * br, r.bottom() - 2.0 * br, 2.0 * br, 2.0 * br), 0.0, -90.0)
        path.lineTo(r.left() + bl, r.bottom())
        if bl > 0:
            path.arcTo(QRectF(r.left(), r.bottom() - 2.0 * bl, 2.0 * bl, 2.0 * bl), 270.0, -90.0)
        path.lineTo(r.left(), r.top() + tl)
        if tl > 0:
            path.arcTo(QRectF(r.left(), r.top(), 2.0 * tl, 2.0 * tl), 180.0, -90.0)
        path.closeSubpath()

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setClipPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        if self._accent_stripe_color:
            p.fillRect(QRectF(float(self.width()) - 5.0, 0.0, 5.0, float(self.height())), QColor(self._accent_stripe_color))
        if self._drag_top_color:
            p.fillRect(QRectF(0.0, 0.0, float(self.width()), 3.0), QColor(self._drag_top_color))
        p.end()


# =========================================================================
# 8. WeeklyKanbanBoardWidget (Approved Option A)
# =========================================================================

class _KanbanExerciseCard(QFrame):
    """Draggable exercise card inside a Weekly Kanban day column."""

    dropped_on_card = pyqtSignal(int, int, int, int)  # from_day, from_ex, to_day, to_ex

    def __init__(self, day_idx: int, ex_idx: int, ex_data: dict, role_info: dict, parent=None):
        super().__init__(parent)
        self.setObjectName("kanban_ex_card")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self.day_idx = int(day_idx)
        self.ex_idx = int(ex_idx)
        self.ex_data = ex_data
        self.role_info = role_info or {}
        self._press_pos: Optional[QPoint] = None
        self._drag_over = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(4)
        self._lbl_grip = QLabel(self)
        self._lbl_grip.setFixedSize(8, 14)
        name = str(ex_data.get("exercise_text") or ex_data.get("custom_exercise_name") or "حرکت")
        self._lbl_name = QLabel(name, self)
        self._lbl_name.setWordWrap(False)
        self._lbl_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._lbl_name.setToolTip(name)

        role = self.role_info.get("role", "single")
        kind = self.role_info.get("kind", "single")
        badge_txt = "متصل" if role == "paired" else get_set_type_label(kind, short=True)
        self._lbl_badge = QLabel(badge_txt, self)
        self._lbl_badge.setFixedHeight(18)

        top.addWidget(self._lbl_grip)
        top.addWidget(self._lbl_name, 1)
        if kind != "single" or role == "paired":
            top.addWidget(self._lbl_badge)
        else:
            self._lbl_badge.hide()
        lay.addLayout(top)

        sub = QHBoxLayout()
        sub.setSpacing(6)
        sets_s = to_fa_digits(ex_data.get("sets", "3"))
        reps_s = str(ex_data.get("reps", "10-12"))
        rest_s = to_fa_digits(ex_data.get("rest", "60"))
        self._lbl_meta = _ElidedLabel(f"\u2067{sets_s} ست × \u2066{reps_s}\u2069 • \u2067{rest_s} ث\u2069\u2069", self, Qt.TextElideMode.ElideRight)
        self._lbl_meta.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_meta.setToolTip(f"{sets_s} ست × \u2066{reps_s}\u2069 • استراحت {rest_s} ثانیه")
        sub.addWidget(self._lbl_meta, 1)
        self._lbl_corr = None
        if bool(ex_data.get("is_corrective")):
            self._lbl_corr = QLabel("اصلاحی", self)
            sub.addWidget(self._lbl_corr)
        lay.addLayout(sub)

        self._apply_style()

    def _apply_style(self) -> None:
        tok = get_studio_tokens()
        kind = self.role_info.get("kind", "single")
        role = self.role_info.get("role", "single")
        is_super = (kind == "superset" and role in ("leader", "paired"))
        is_tri = (kind == "triset" and role in ("leader", "paired"))

        if self._drag_over:
            bd = f"border: 1px solid {tok['border']}; border-top: 2px solid {tok['emerald']};"
        elif is_super:
            bd = f"border: 1px solid {tok['border']}; border-right: 3px solid {tok['emerald']};"
        elif is_tri:
            bd = f"border: 1px solid {tok['border']}; border-right: 3px solid {tok['purple']};"
        else:
            bd = f"border: 1px solid {tok['border']};"

        self.setStyleSheet(f"""
            QFrame#kanban_ex_card {{
                background-color: {tok["surface"]};
                {bd}
                border-radius: 8px;
            }}
        """)
        self._lbl_grip.setPixmap(_draw_grip_pixmap(str(tok["muted"]), 8, 14))
        self._lbl_name.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self._lbl_meta.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; background: transparent; border: none;")
        b_bg, b_bd, b_fg = _set_type_style_colors(kind, tok)
        self._lbl_badge.setStyleSheet(f"""
            background-color: {b_bg}; color: {b_fg}; border: 1px solid {b_bd};
            border-radius: 8px; padding: 0px 5px; font-size: 9px; font-weight: bold;
        """)
        if self._lbl_corr is not None:
            self._lbl_corr.setStyleSheet(f"""
                background-color: {tok["emerald_bg"]}; color: {tok["emerald"]}; border: 1px solid {tok["emerald_bd"]};
                border-radius: 7px; padding: 0px 5px; font-size: 9px; font-weight: bold;
            """)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._press_pos is not None:
            if (event.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(MIME_BOARD_EX, f"{self.day_idx}:{self.ex_idx}".encode("utf-8"))
                drag.setMimeData(mime)
                drag.setPixmap(self.grab())
                self._press_pos = None
                drag.exec(Qt.DropAction.MoveAction)
                return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME_BOARD_EX):
            self._drag_over = True
            self._apply_style()
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, _event):
        self._drag_over = False
        self._apply_style()

    def dropEvent(self, event):
        self._drag_over = False
        self._apply_style()
        if event.mimeData().hasFormat(MIME_BOARD_EX):
            raw = bytes(event.mimeData().data(MIME_BOARD_EX)).decode("utf-8")
            try:
                f_day, f_ex = (int(x) for x in raw.split(":", 1))
                self.dropped_on_card.emit(f_day, f_ex, self.day_idx, self.ex_idx)
            except Exception:
                pass
            event.acceptProposedAction()
            return
        event.ignore()


class _KanbanDayColumn(QFrame):
    """Single day column in WeeklyKanbanBoardWidget supporting day & cross-day exercise DnD."""

    selected = pyqtSignal(int)
    edit_requested = pyqtSignal(int)
    day_dropped = pyqtSignal(int, int)
    exercise_dropped = pyqtSignal(int, int, int, int)

    def __init__(self, day_idx: int, day_data: dict, active: bool, parent=None):
        super().__init__(parent)
        self.setObjectName("kanban_day_col")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setAcceptDrops(True)
        self.setMinimumWidth(185)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self.day_idx = int(day_idx)
        self._active = bool(active)
        self._day_drag_over = False
        self._ex_drag_over = False
        self._press_pos: Optional[QPoint] = None

        exercises = list(day_data.get("exercises") or [])
        roles = compute_set_group_roles(exercises)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 9)
        lay.setSpacing(6)

        # Column Header
        hdr = QWidget(self)
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(0, 0, 0, 4)
        hl.setSpacing(5)
        self._hdr_line = QFrame(self)
        self._hdr_line.setFixedHeight(1)

        self._lbl_grip = QLabel(hdr)
        self._lbl_grip.setFixedSize(10, 16)
        raw_title = str(day_data.get("day_title") or "").strip()
        if raw_title:
            hdr_title = format_workout_day_header(day_idx + 1, raw_title)
            self._is_untitled = False
        else:
            hdr_title = f"روز {to_fa_digits(day_idx + 1)}: بدون عنوان"
            self._is_untitled = True
        self._lbl_title = QLabel(hdr_title, hdr)
        self._lbl_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._lbl_title.setToolTip(hdr_title)
        self._lbl_cnt = QLabel(f"{to_fa_digits(len(exercises))} حرکت", hdr)
        hl.addWidget(self._lbl_grip)
        hl.addWidget(self._lbl_title, 1)
        hl.addWidget(self._lbl_cnt)
        lay.addWidget(hdr)
        lay.addWidget(self._hdr_line)

        # Exercise cards
        total_sets = 0
        if not exercises:
            self._lbl_empty = QLabel("بدون حرکت", self)
            self._lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(self._lbl_empty)
        else:
            self._lbl_empty = None
            for e_idx, ex in enumerate(exercises):
                try:
                    s_val = int(str(ex.get("sets", "0")).strip() or "0")
                except ValueError:
                    s_val = 0
                total_sets += max(0, s_val)
                card = _KanbanExerciseCard(day_idx, e_idx, ex, roles[e_idx], parent=self)
                card.dropped_on_card.connect(self.exercise_dropped.emit)
                lay.addWidget(card)

        lay.addStretch(1)

        # Footer bar inside column
        self._ftr_line = QFrame(self)
        self._ftr_line.setFixedHeight(1)
        lay.addWidget(self._ftr_line)

        ftr = QHBoxLayout()
        ftr.setContentsMargins(0, 2, 0, 0)
        ftr.setSpacing(6)
        self._lbl_sets = QLabel(f"{to_fa_digits(total_sets)} ست کل", self)
        self.btn_edit = QPushButton("ویرایش دقیق", self)
        self.btn_edit.setObjectName("kanban_edit_day_btn")
        self.btn_edit.setFixedHeight(24)
        self.btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit.clicked.connect(lambda: self.edit_requested.emit(self.day_idx))
        ftr.addWidget(self._lbl_sets, 1)
        ftr.addWidget(self.btn_edit)
        lay.addLayout(ftr)

        self._apply_style()

    def _apply_style(self) -> None:
        tok = get_studio_tokens()
        if self._day_drag_over:
            bd = f"border: 2px solid {tok['accent']};"
        elif self._ex_drag_over:
            bd = f"border: 2px solid {tok['emerald']};"
        elif self._active:
            bd = f"border: 1.5px solid {tok['accent']};"
        else:
            bd = f"border: 1px solid {tok['border']};"

        self.setStyleSheet(f"""
            QFrame#kanban_day_col {{
                background-color: {tok["surface2"]};
                {bd}
                border-radius: 12px;
            }}
        """)
        self._lbl_grip.setPixmap(_draw_grip_pixmap(str(tok["accent"] if self._active else tok["muted"])))
        t_col = tok["amber"] if self._is_untitled else (tok["accent"] if self._active else tok["text"])
        self._lbl_title.setStyleSheet(f"color: {t_col}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self._lbl_cnt.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._hdr_line.setStyleSheet(f"background-color: {tok['border']}; border: none;")
        self._ftr_line.setStyleSheet(f"background-color: {tok['border']}; border: none;")
        self._lbl_sets.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        if self._lbl_empty is not None:
            self._lbl_empty.setStyleSheet(f"color: {tok['muted']}; font-size: 11px; padding: 18px 4px; background: transparent; border: none;")
        self.btn_edit.setStyleSheet(f"""
            QPushButton#kanban_edit_day_btn {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 6px;
                color: {tok["text_soft"]};
                font-size: 10px;
                font-weight: bold;
                padding: 0px 9px;
            }}
            QPushButton#kanban_edit_day_btn:hover {{
                border-color: {tok["accent_bd"]};
                color: {tok["accent"]};
                background-color: {tok["accent_bg"]};
            }}
        """)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self.selected.emit(self.day_idx)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.edit_requested.emit(self.day_idx)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._press_pos is not None:
            if (event.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance() + 6:
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(MIME_BOARD_DAY, str(self.day_idx).encode("utf-8"))
                drag.setMimeData(mime)
                drag.setPixmap(self.grab().scaledToWidth(min(220, self.width()), Qt.TransformationMode.SmoothTransformation))
                self._press_pos = None
                drag.exec(Qt.DropAction.MoveAction)
                return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME_BOARD_DAY):
            src = int(bytes(event.mimeData().data(MIME_BOARD_DAY)).decode("utf-8"))
            if src != self.day_idx:
                self._day_drag_over = True
                self._apply_style()
                event.acceptProposedAction()
                return
        if event.mimeData().hasFormat(MIME_BOARD_EX):
            self._ex_drag_over = True
            self._apply_style()
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, _event):
        self._day_drag_over = False
        self._ex_drag_over = False
        self._apply_style()

    def dropEvent(self, event):
        self._day_drag_over = False
        self._ex_drag_over = False
        self._apply_style()
        if event.mimeData().hasFormat(MIME_BOARD_DAY):
            src = int(bytes(event.mimeData().data(MIME_BOARD_DAY)).decode("utf-8"))
            if src != self.day_idx:
                self.day_dropped.emit(src, self.day_idx)
            event.acceptProposedAction()
            return
        if event.mimeData().hasFormat(MIME_BOARD_EX):
            raw = bytes(event.mimeData().data(MIME_BOARD_EX)).decode("utf-8")
            try:
                f_day, f_ex = (int(x) for x in raw.split(":", 1))
                # Append to end of target day column
                self.exercise_dropped.emit(f_day, f_ex, self.day_idx, -1)
            except Exception:
                pass
            event.acceptProposedAction()
            return
        event.ignore()


class WeeklyKanbanBoardWidget(QWidget):
    """
    Approved Option A Weekly Kanban Board:
    - Horizontal columns stretching flush with side rail height.
    - Single click stays in Board View and selects active day (border + KPIs + mannequin).
    - Double-click or 'ویرایش دقیق' switches to Single-Day View.
    - Slim ~44px bottom summary bar 'خلاصه کل هفته' + muscle volume balance chips.
    """

    day_selected = pyqtSignal(int)
    edit_day_requested = pyqtSignal(int)
    day_moved = pyqtSignal(int, int)
    exercise_moved = pyqtSignal(int, int, int, int)  # from_day, from_ex, to_day, to_ex

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("weekly_kanban_board")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self._days_data: List[dict] = []
        self._active_idx = 0
        self._columns: List[_KanbanDayColumn] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("kanban_scroll_area")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._cols_host = QWidget()
        self._cols_host.setObjectName("kanban_cols_host")
        self._cols_layout = QHBoxLayout(self._cols_host)
        self._cols_layout.setContentsMargins(0, 0, 0, 0)
        self._cols_layout.setSpacing(10)
        self.scroll_area.setWidget(self._cols_host)
        root.addWidget(self.scroll_area, 1)

        # Slim ~44px Bottom Weekly Summary Bar
        self.summary_bar = QFrame(self)
        self.summary_bar.setObjectName("weekly_summary_bar")
        self.summary_bar.setMinimumHeight(44)
        self._sum_layout = QHBoxLayout(self.summary_bar)
        self._sum_layout.setContentsMargins(12, 6, 12, 6)
        self._sum_layout.setSpacing(8)
        root.addWidget(self.summary_bar)

        ThemeManager.theme_changed.connect(self._on_theme_changed)
        self._apply_theme()

    def _on_theme_changed(self, _key: str):
        try:
            self._apply_theme()
            for c in self._columns:
                c._apply_style()
            self._rebuild_summary_bar()
        except RuntimeError:
            pass

    def _apply_theme(self) -> None:
        tok = get_studio_tokens()
        self.scroll_area.setStyleSheet(f"QScrollArea#kanban_scroll_area {{ background: transparent; border: none; }} {_slim_scrollbar_qss(tok)}")
        self._cols_host.setStyleSheet("QWidget#kanban_cols_host { background: transparent; }")
        self.summary_bar.setStyleSheet(f"""
            QFrame#weekly_summary_bar {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 11px;
            }}
        """)

    def set_days_data(self, days_data: List[dict], active_idx: int) -> None:
        self._days_data = list(days_data or [])
        self._active_idx = max(0, min(len(self._days_data) - 1, int(active_idx))) if self._days_data else 0
        self._rebuild_columns()
        self._rebuild_summary_bar()

    def _rebuild_columns(self) -> None:
        _clear_layout_immediate(self._cols_layout)
        self._columns.clear()

        for i, d in enumerate(self._days_data):
            col = _KanbanDayColumn(i, d, active=(i == self._active_idx), parent=self._cols_host)
            col.selected.connect(self.day_selected.emit)
            col.edit_requested.connect(self.edit_day_requested.emit)
            col.day_dropped.connect(self.day_moved.emit)
            col.exercise_dropped.connect(self.exercise_moved.emit)
            self._columns.append(col)
            self._cols_layout.addWidget(col, 1)

    def _rebuild_summary_bar(self) -> None:
        tok = get_studio_tokens()
        _clear_layout_immediate(self._sum_layout)

        wm = calc_week_metrics(self._days_data)
        day_cnt = wm["day_count"]
        total_ex = wm["total_exercises"]
        total_sets = wm["total_sets"]
        est_int = wm["total_mins"]
        top_muscles = wm["top_muscles"]
        corr_sets = wm["corrective_sets"]

        lbl_wk = QLabel(
            f"خلاصه کل هفته ({to_fa_digits(day_cnt)} روز):  "
            f"<b>{to_fa_digits(total_ex)}</b> حرکت  |  "
            f"<b>{to_fa_digits(total_sets)}</b> ست  |  "
            f"<b>~{to_fa_digits(est_int)}</b> دقیقه",
            self.summary_bar,
        )
        lbl_wk.setStyleSheet(f"color: {tok['text']}; font-size: 11px; background: transparent; border: none;")
        self._sum_layout.addWidget(lbl_wk)
        self._sum_layout.addStretch(1)

        if top_muscles or corr_sets > 0:
            lbl_bal = QLabel("تعادل حجم هفته:", self.summary_bar)
            lbl_bal.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
            self._sum_layout.addWidget(lbl_bal)

            for _mk, m_label, cnt in top_muscles:
                if cnt <= 0:
                    continue
                chip = QLabel(f"{m_label} {to_fa_digits(cnt)}", self.summary_bar)
                chip.setStyleSheet(f"""
                    background-color: {tok["surface"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 10px;
                    color: {tok["text_soft"]};
                    font-size: 10px;
                    font-weight: bold;
                    padding: 2px 8px;
                """)
                self._sum_layout.addWidget(chip)

            if corr_sets > 0:
                cchip = QLabel(f"اصلاحی {to_fa_digits(corr_sets)}", self.summary_bar)
                cchip.setStyleSheet(f"""
                    background-color: {tok["emerald_bg"]};
                    border: 1px solid {tok["emerald_bd"]};
                    border-radius: 10px;
                    color: {tok["emerald"]};
                    font-size: 10px;
                    font-weight: bold;
                    padding: 2px 8px;
                """)
                self._sum_layout.addWidget(cchip)


# =========================================================================
# 9. SmartValidationCallout (Anchored Floating Overlay w/ 3-slot footer)
# =========================================================================

class SmartValidationCallout(QWidget):
    """
    Floating anchored overlay pointed at the offending control.
    3-slot footer keeps emerald '✓ اصلاح خطا' dead center:
    - '→ خطای قبلی' (hidden on index 0, retains space)
    - '✓ اصلاح خطا' (hidden until field is fixed; turns emerald ready state!)
    - 'خطای بعدی ←' (hidden on last error, retains space)
    """

    prev_clicked = pyqtSignal()
    next_clicked = pyqtSignal()
    fix_confirmed = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("smart_validation_callout")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedWidth(346)
        self._pos_above = False
        self._arrow_x = 173.0
        self._is_fixed = False
        self._target: Optional[QWidget] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(8)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.lbl_badge = QLabel("خطای ۱ از ۱", self)
        self.btn_close = QPushButton(self)
        self.btn_close.setFixedSize(20, 20)
        self.btn_close.setIconSize(QSize(11, 11))
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self._on_close)
        hdr.addWidget(self.lbl_badge)
        hdr.addStretch(1)
        hdr.addWidget(self.btn_close)
        lay.addLayout(hdr)

        # Message
        self.lbl_msg = QLabel("", self)
        self.lbl_msg.setWordWrap(True)
        lay.addWidget(self.lbl_msg)

        # Separator
        self._sep = QFrame(self)
        self._sep.setFixedHeight(1)
        lay.addWidget(self._sep)

        # 3-slot footer
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(6)

        self.btn_prev = QPushButton("خطای قبلی", self)
        self.btn_prev.setFixedHeight(26)
        self.btn_prev.setIconSize(QSize(12, 12))
        self.btn_prev.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.btn_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev.clicked.connect(self.prev_clicked.emit)

        self.btn_fix = QPushButton("اصلاح خطا", self)
        self.btn_fix.setFixedHeight(27)
        self.btn_fix.setIconSize(QSize(12, 12))
        self.btn_fix.setIcon(_make_vector_icon(_draw_check_mark, 12, "#FFFFFF"))
        self.btn_fix.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fix.clicked.connect(self.fix_confirmed.emit)

        self.btn_next = QPushButton("خطای بعدی", self)
        self.btn_next.setFixedHeight(26)
        self.btn_next.setIconSize(QSize(12, 12))
        self.btn_next.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.btn_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next.clicked.connect(self.next_clicked.emit)

        for b in (self.btn_prev, self.btn_fix, self.btn_next):
            sp = b.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            b.setSizePolicy(sp)

        foot.addWidget(self.btn_prev, 1, Qt.AlignmentFlag.AlignRight)
        foot.addWidget(self.btn_fix, 0, Qt.AlignmentFlag.AlignCenter)
        foot.addWidget(self.btn_next, 1, Qt.AlignmentFlag.AlignLeft)
        lay.addLayout(foot)

        self.hide()
        ThemeManager.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _key: str):
        try:
            self._apply_style()
            self.update()
        except RuntimeError:
            pass

    def _on_close(self) -> None:
        self.hide()
        self.closed.emit()

    @property
    def is_fixed_state(self) -> bool:
        return self._is_fixed

    def show_for_target(
        self,
        target: QWidget,
        msg: str,
        index: int,
        total: int,
        is_fixed: bool = False,
    ) -> None:
        self._target = target
        self._is_fixed = bool(is_fixed)
        total = max(1, int(total))
        index = max(0, min(total - 1, int(index)))

        if self._is_fixed:
            self.lbl_badge.setText(f"اصلاح شد ({to_fa_digits(index + 1)} از {to_fa_digits(total)})")
            self.lbl_msg.setText("این مورد اصلاح شد — برای تایید و ادامه روی «اصلاح خطا» بزنید یا \u2066Enter\u2069 را فشار دهید")
        else:
            self.lbl_badge.setText(f"خطای {to_fa_digits(index + 1)} از {to_fa_digits(total)}")
            self.lbl_msg.setText(str(msg or ""))

        self.btn_prev.setVisible(index > 0)
        self.btn_next.setVisible(index < total - 1)
        self.btn_fix.setVisible(self._is_fixed)

        self._apply_style()
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()

    def reposition(self) -> None:
        host = self.parentWidget()
        t = self._target
        if host is None or t is None or not t.isVisible():
            return
        pt_tl = t.mapTo(host, QPoint(0, 0))
        t_rect = QRect(pt_tl, t.size())
        cw, ch = self.width(), max(112, self.sizeHint().height())
        self.resize(cw, ch)

        x = int(t_rect.center().x() - cw / 2)
        x = max(10, min(host.width() - cw - 10, x))

        below_y = t_rect.bottom() + 6
        above_y = t_rect.top() - ch - 6
        if below_y + ch <= host.height() - 10:
            y = below_y
            self._pos_above = False
        elif above_y >= 10:
            y = above_y
            self._pos_above = True
        else:
            y = max(10, host.height() - ch - 10)
            self._pos_above = False

        self._arrow_x = max(22.0, min(float(cw - 22), float(t_rect.center().x() - x)))
        self.move(x, y)
        self.update()

    def _apply_style(self) -> None:
        tok = get_studio_tokens()
        if self._is_fixed:
            fg = str(tok["callout_ok_fg"])
            bd = str(tok["emerald"])
            badge_bg = str(tok["emerald_bg"])
            badge_bd = str(tok["emerald_bd"])
            sep_col = _rgba("#10B981", 0.30)
            nav_bg = str(tok["surface2"])
            nav_bd = str(tok["border_strong"])
        else:
            fg = str(tok["callout_err_fg"])
            bd = str(tok["crimson"])
            badge_bg = str(tok["crimson_bg"])
            badge_bd = str(tok["crimson_bd"])
            sep_col = _rgba("#E11D48", 0.28)
            nav_bg = str(tok["crimson_bg"])
            nav_bd = str(tok["crimson_bd"])

        self.lbl_badge.setStyleSheet(f"""
            background-color: {badge_bg};
            border: 1px solid {badge_bd};
            border-radius: 9px;
            color: {fg};
            font-size: 10px;
            font-weight: bold;
            padding: 2px 8px;
        """)
        self.lbl_msg.setStyleSheet(f"color: {fg}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self._sep.setStyleSheet(f"background-color: {sep_col}; border: none;")
        self.btn_close.setIcon(_make_vector_icon(_draw_close, 11, fg))
        self.btn_close.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                border: 1px solid {bd};
                border-radius: 6px;
                padding: 0px;
            }}
        """)
        nav_qss = f"""
            QPushButton {{
                background-color: {nav_bg};
                border: 1px solid {nav_bd};
                border-radius: 7px;
                color: {fg};
                font-size: 10px;
                font-weight: bold;
                padding: 0px 9px;
            }}
            QPushButton:hover {{
                border-color: {bd};
            }}
        """
        self.btn_prev.setIcon(_make_vector_icon(_draw_arrow_right, 12, fg))
        self.btn_prev.setStyleSheet(nav_qss)
        self.btn_next.setIcon(_make_vector_icon(_draw_arrow_left, 12, fg))
        self.btn_next.setStyleSheet(nav_qss)
        self.btn_fix.setStyleSheet(f"""
            QPushButton {{
                background-color: {tok["emerald"]};
                border: 1px solid {tok["emerald"]};
                border-radius: 7px;
                color: #FFFFFF;
                font-size: 11px;
                font-weight: bold;
                padding: 0px 12px;
            }}
            QPushButton:hover {{
                background-color: #059669;
            }}
        """)

    def paintEvent(self, _event):
        tok = get_studio_tokens()
        bg = QColor(str(tok["callout_ok_bg"] if self._is_fixed else tok["callout_err_bg"]))
        bd = QColor(str(tok["emerald"] if self._is_fixed else tok["crimson"]))

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        arrow_h = 8.0
        top = 1.0 if self._pos_above else arrow_h
        bot = h - arrow_h if self._pos_above else h - 1.0
        ax = self._arrow_x

        path = QPainterPath()
        r = 10.0
        body = QRectF(1.0, top, w - 2.0, bot - top)
        path.addRoundedRect(body, r, r)
        tri = QPolygonF()
        if self._pos_above:
            tri.append(QPointF(ax - 7.0, bot - 0.5))
            tri.append(QPointF(ax, bot + arrow_h - 1.0))
            tri.append(QPointF(ax + 7.0, bot - 0.5))
        else:
            tri.append(QPointF(ax - 7.0, top + 0.5))
            tri.append(QPointF(ax, 1.0))
            tri.append(QPointF(ax + 7.0, top + 0.5))
        tri_path = QPainterPath()
        tri_path.addPolygon(tri)
        full = path.united(tri_path)

        p.setBrush(bg)
        p.setPen(QPen(bd, 1.5))
        p.drawPath(full)
        p.end()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._is_fixed:
            self.fix_confirmed.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._on_close()
            event.accept()
            return
        super().keyPressEvent(event)


def _make_double_chevron_icon(angle_deg: float, color_hex: str, size: int = 13) -> QIcon:
    """Renders a crisp @2x DPR vector double-chevron rotated smoothly by angle_deg (0='»', 180='«')."""
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.translate(size / 2.0, size / 2.0)
    p.rotate(float(angle_deg))
    p.translate(-size / 2.0, -size / 2.0)
    pen = QPen(
        QColor(color_hex),
        1.7,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    cy = size / 2.0
    for ox in (4.5, 8.5):
        p.drawLine(QPointF(ox - 1.6, cy - 3.2), QPointF(ox + 1.8, cy))
        p.drawLine(QPointF(ox + 1.8, cy), QPointF(ox - 1.6, cy + 3.2))
    p.end()
    return QIcon(pm)


class AnimatedRailToggleButton(QPushButton):
    """Side-rail toggle button with a smoothly rotating 180° double-chevron icon."""

    def __init__(self, parent=None):
        super().__init__("پنل کناری", parent)
        self.setObjectName("studio_rail_toggle_btn")
        self.setFixedHeight(32)
        self.setIconSize(QSize(13, 13))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("نمایش یا مخفی کردن پنل کناری (کتابخانه حرکات و آناتومی)")

        self._angle: float = 0.0  # 0.0 = open ('»'), 180.0 = closed ('«')
        self._icon_color: str = "#FFFFFF"
        self._chevron_anim = QVariantAnimation(self)
        self._chevron_anim.setDuration(240)
        self._chevron_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._chevron_anim.valueChanged.connect(self._on_angle_tick)
        self._refresh_icon()

    def current_angle(self) -> float:
        return self._angle

    def set_icon_color(self, color_hex: str) -> None:
        self._icon_color = str(color_hex)
        self._refresh_icon()

    def set_panel_open(self, is_open: bool, animate: bool = True) -> None:
        target = 0.0 if is_open else 180.0
        if self._chevron_anim.state() == QVariantAnimation.State.Running:
            self._chevron_anim.stop()
        if not animate or abs(self._angle - target) < 0.1:
            self._angle = target
            self._refresh_icon()
            return
        self._chevron_anim.setStartValue(self._angle)
        self._chevron_anim.setEndValue(target)
        self._chevron_anim.start()

    def _on_angle_tick(self, value) -> None:
        self._angle = float(value)
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        self.setIcon(_make_double_chevron_icon(self._angle, self._icon_color, 13))
