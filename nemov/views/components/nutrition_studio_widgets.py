# -*- coding: utf-8 -*-
"""
nemov/views/components/nutrition_studio_widgets.py
Reusable PyQt6 widgets for the redesigned Nemov Nutrition Studio
(Model 3 Final + Weekly Kanban).

Follows strict Qt6 hygiene:
- Solid borders only on all rounded widgets (never dashed).
- Zero `#RRGGBBAA` 8-digit hex strings in QSS (uses rgba(...) or #RRGGBB).
- All custom vector icons rendered via QPainter at @2x DPR matching iconSize 1:1.
- Full RTL/BiDi Persian layout with LTR-isolated numeric/unit tokens.
- Live Dark/Light theme adaptation via get_studio_tokens() and apply_theme(tokens).
"""
from __future__ import annotations

import math
import re
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from PyQt6.QtCore import (
    QAbstractListModel,
    QEasingCurve,
    QEvent,
    QMimeData,
    QModelIndex,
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
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextOption,
)
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDoubleSpinBox,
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
    QStyledItemDelegate,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from nemov.utils.nutrition_helpers import (
    FOOD_CATEGORIES,
    FOOD_CATEGORY_LABEL_BY_KEY,
    MEAL_SLOT_BY_KEY,
    MEAL_SLOTS,
    NUTRITION_GOAL_BY_KEY,
    NUTRITION_GOAL_OPTIONS,
    calc_day_metrics,
    calc_food_macros,
    calc_meal_metrics,
    calc_remaining_macros,
    calc_week_metrics,
    find_gap_filler_candidates,
    format_amount_unit,
    get_food_health_badges,
    parse_nutrition_amount,
    resolve_food_categories,
    to_fa_digits,
)
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.workout_studio_widgets import (
    AnimatedRailToggleButton,
    DraggableDayTabBar,
    HealthSeverityHeaderWidget,
    NoWheelComboBox,
    NoWheelEventFilter,
    SlidingViewSwitcher,
    SmartValidationCallout,
    _clear_layout_immediate,
    _DotIndicator,
    _draw_check_mark,
    _draw_chevron_down,
    _draw_chevron_up,
    _draw_close,
    _draw_grip_pixmap,
    _draw_note,
    _draw_plus,
    _draw_trash,
    _ElidedLabel,
    _make_vector_icon,
    _make_vector_pixmap,
    _qcolor,
    _rgba,
    _slim_scrollbar_qss,
    get_studio_tokens,
)

MIME_NUTR_MEAL = "application/x-nemov-nutr-meal"
MIME_NUTR_DAY = "application/x-nemov-day"
MIME_NUTR_FOOD_ROW = "application/x-nemov-nutr-food-row"

_NUTR_ROW_COLS: Dict[str, int] = {
    "idx": 34,
    "qty": 160,
    "kcal": 88,
    "p": 60,
    "c": 66,
    "f": 60,
    "del": 34,
}

__all__ = [
    # Reused studio primitives
    "AnimatedRailToggleButton",
    "DraggableDayTabBar",
    "HealthSeverityHeaderWidget",
    "NoWheelComboBox",
    "NoWheelEventFilter",
    "SlidingViewSwitcher",
    "SmartValidationCallout",
    "get_studio_tokens",
    # Constants
    "MIME_NUTR_MEAL",
    "MIME_NUTR_DAY",
    "MIME_NUTR_FOOD_ROW",
    "_NUTR_ROW_COLS",
    # Nutrition Studio widgets
    "MacroRingGaugeWidget",
    "CollapsibleMacroRingsCard",
    "ScalableCategoryStripWidget",
    "NutritionRailModeSwitcher",
    "QuickFoodLibraryRail",
    "NutritionTableHeader",
    "NutritionFoodRowCard",
    "MealPillTabBar",
    "MealAccordionCard",
    "NutritionWeeklyKanbanWidget",
    "WaterAndGeneralNotesDialog",
]


# =========================================================================
# FORMATTING, DATA NORMALIZATION & MACRO PALETTE HELPERS
# =========================================================================

def _ltr(text: str) -> str:
    """Wraps LTR numeric/unit strings in Unicode isolates to prevent Qt6 RTL flips."""
    return f"\u2066{text}\u2069"


def _fmt_int(value: float) -> str:
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return "0"


def _fmt_num(value: float) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "0"
    if abs(v - round(v)) < 0.05:
        return str(int(round(v)))
    return f"{v:.1f}"


def _short_unit_label(unit: str) -> str:
    u = str(unit or "").strip()
    if not u:
        return "واحد"
    low = u.lower()
    if "گرم" in u:
        return "گرم"
    if "میلی" in u or "ml" in low:
        return "میلی‌لیتر"
    if "لیتر" in u:
        return "لیتر"
    if "عدد" in u:
        return "عدد"
    if "قاشق غذا" in u:
        return "ق.غ"
    if "قاشق چای" in u:
        return "ق.چ"
    if "قاشق" in u:
        return "قاشق"
    if "کفگیر" in u:
        return "کفگیر"
    if "لیوان" in u:
        return "لیوان"
    if "پیمانه" in u or "اسکوپ" in u:
        return "اسکوپ"
    if "برش" in u:
        return "برش"
    if "کف دست" in u:
        return "کف دست"
    return u[:10]


_FA_AR_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_BASE_GRAMS_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*گرم\b")


def _unit_base_grams(unit: str) -> Optional[float]:
    """Returns base gram size when unit is e.g. '100 گرم' or '30 گرم', else None."""
    norm = str(unit or "").translate(_FA_AR_DIGITS).strip()
    m = _BASE_GRAMS_RE.match(norm)
    if m:
        try:
            g = float(m.group(1))
            if g > 0:
                return g
        except ValueError:
            return None
    return None


def _step_for_unit(unit: str, current: float, base_grams: Optional[float] = None) -> float:
    """Returns ergonomic display-space step for stepper +/- buttons."""
    if base_grams is not None:
        return 10.0 if base_grams >= 50.0 else 5.0
    u = str(unit or "").strip().lower()
    if u in ("گرم", "میلی‌لیتر", "میلی لیتر", "ml", "cc"):
        return 10.0 if current >= 20.0 or current == 0.0 else 5.0
    if "عدد" in u or "قاشق" in u or "اسکوپ" in u or "پیمانه" in u:
        return 1.0
    return 0.5


def _food_to_dict(food: Any) -> dict:
    """Normalizes either a dict or ORM FoodItem/SimpleNamespace into a plain dict."""
    if food is None:
        return {}
    if isinstance(food, dict):
        return {
            "id": int(food.get("id") or 0),
            "name_fa": str(food.get("name_fa") or food.get("name") or ""),
            "category": str(food.get("category") or "other"),
            "unit": str(food.get("unit") or "100 گرم"),
            "calories": float(food.get("calories") or 0.0),
            "protein_g": float(food.get("protein_g") or 0.0),
            "carbs_g": float(food.get("carbs_g") or 0.0),
            "fat_g": float(food.get("fat_g") or 0.0),
            "is_custom": bool(food.get("is_custom", False)),
            "is_unlisted": bool(food.get("is_unlisted", False)),
        }
    return {
        "id": int(getattr(food, "id", 0) or 0),
        "name_fa": str(getattr(food, "name_fa", "") or ""),
        "category": str(getattr(food, "category", "other") or "other"),
        "unit": str(getattr(food, "unit", "100 گرم") or "100 گرم"),
        "calories": float(getattr(food, "calories", 0.0) or 0.0),
        "protein_g": float(getattr(food, "protein_g", 0.0) or 0.0),
        "carbs_g": float(getattr(food, "carbs_g", 0.0) or 0.0),
        "fat_g": float(getattr(food, "fat_g", 0.0) or 0.0),
        "is_custom": bool(getattr(food, "is_custom", False)),
        "is_unlisted": bool(getattr(food, "is_unlisted", False)),
    }


def _resolve_item_macros(item: dict, food_lookup: Optional[Dict[int, Any]]) -> Dict[str, float]:
    """Resolves exact item macros using food_lookup when available, or item's embedded fields."""
    if not isinstance(item, dict):
        return {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}
    amt = parse_nutrition_amount(item.get("amount", 1.0), default=0.0)
    fid = item.get("food_id")
    food = None
    if food_lookup and fid is not None:
        try:
            food = food_lookup.get(int(fid))
        except (TypeError, ValueError):
            food = food_lookup.get(fid)
    if food is not None:
        return calc_food_macros(food, amt)
    if isinstance(item.get("food"), dict) or hasattr(item.get("food"), "calories"):
        return calc_food_macros(item["food"], amt)
    return {
        "calories": max(0.0, float(item.get("calories") or 0.0)),
        "protein_g": max(0.0, float(item.get("protein_g") or 0.0)),
        "carbs_g": max(0.0, float(item.get("carbs_g") or 0.0)),
        "fat_g": max(0.0, float(item.get("fat_g") or 0.0)),
    }


def _sum_items_macros(items: List[dict], food_lookup: Optional[Dict[int, Any]]) -> Dict[str, float]:
    cal = p = c = f = 0.0
    for it in items or []:
        m = _resolve_item_macros(it, food_lookup)
        cal += float(m.get("calories", 0.0))
        p += float(m.get("protein_g", 0.0))
        c += float(m.get("carbs_g", 0.0))
        f += float(m.get("fat_g", 0.0))
    return {
        "count": len(items or []),
        "calories": round(cal, 1),
        "protein_g": round(p, 1),
        "carbs_g": round(c, 1),
        "fat_g": round(f, 1),
    }


def _resolve_item_name(item: dict, food_lookup: Optional[Dict[int, Any]]) -> str:
    custom = str(item.get("custom_food_name") or item.get("food_text") or "").strip()
    fid = item.get("food_id")
    food = None
    if food_lookup and fid is not None:
        try:
            food = food_lookup.get(int(fid))
        except (TypeError, ValueError):
            food = food_lookup.get(fid)
    if food is not None:
        f_name = str(food.get("name_fa") if isinstance(food, dict) else getattr(food, "name_fa", "") or "").strip()
        if f_name:
            return f_name
    return custom or str(item.get("name_fa") or item.get("name") or "ماده غذایی")


def _resolve_item_unit(item: dict, food_lookup: Optional[Dict[int, Any]]) -> str:
    u = str(item.get("unit") or "").strip()
    if u:
        return u
    fid = item.get("food_id")
    food = None
    if food_lookup and fid is not None:
        try:
            food = food_lookup.get(int(fid))
        except (TypeError, ValueError):
            food = food_lookup.get(fid)
    if food is not None:
        return str(food.get("unit") if isinstance(food, dict) else getattr(food, "unit", "") or "100 گرم")
    return "واحد"


def _macro_colors(tok: Dict[str, object]) -> Dict[str, Dict[str, str]]:
    """Returns crisp Dark/Light adapted colors for Protein, Carbs, Fat, and Calories."""
    is_dark = bool(tok.get("is_dark", True))
    if is_dark:
        return {
            "protein": {
                "ring": "#3B82F6",
                "fg": "#60A5FA",
                "bg": _rgba("#3B82F6", 0.16),
                "bd": _rgba("#3B82F6", 0.44),
            },
            "carbs": {
                "ring": "#F59E0B",
                "fg": "#FBBF24",
                "bg": _rgba("#F59E0B", 0.16),
                "bd": _rgba("#F59E0B", 0.44),
            },
            "fat": {
                "ring": "#A855F7",
                "fg": "#C084FC",
                "bg": _rgba("#A855F7", 0.16),
                "bd": _rgba("#A855F7", 0.44),
            },
            "kcal": {
                "ring": "#10B981",
                "fg": "#FBBF24",
                "bg": _rgba("#F59E0B", 0.12),
                "bd": _rgba("#F59E0B", 0.38),
            },
        }
    return {
        "protein": {
            "ring": "#2563EB",
            "fg": "#1D4ED8",
            "bg": _rgba("#2563EB", 0.10),
            "bd": _rgba("#2563EB", 0.38),
        },
        "carbs": {
            "ring": "#D97706",
            "fg": "#B45309",
            "bg": _rgba("#D97706", 0.11),
            "bd": _rgba("#D97706", 0.40),
        },
        "fat": {
            "ring": "#9333EA",
            "fg": "#7E22CE",
            "bg": _rgba("#9333EA", 0.10),
            "bd": _rgba("#9333EA", 0.38),
        },
        "kcal": {
            "ring": "#059669",
            "fg": "#B45309",
            "bg": _rgba("#D97706", 0.10),
            "bd": _rgba("#D97706", 0.38),
        },
    }


def _default_amount_for_food(_food: dict) -> float:
    """Food macros in FoodItem are per 1.0 unit (e.g. 1.0 × '100 گرم')."""
    return 1.0


# =========================================================================
# @2x DPR NUTRITION VECTOR ICONS
# =========================================================================

def _draw_chevron_left(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    path = QPainterPath()
    path.moveTo(s * 0.64, s * 0.22)
    path.lineTo(s * 0.34, s * 0.50)
    path.lineTo(s * 0.64, s * 0.78)
    p.drawPath(path)


def _draw_chevron_right(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    path = QPainterPath()
    path.moveTo(s * 0.36, s * 0.22)
    path.lineTo(s * 0.66, s * 0.50)
    path.lineTo(s * 0.36, s * 0.78)
    p.drawPath(path)


def _draw_minus(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(s * 0.20, s * 0.50), QPointF(s * 0.80, s * 0.50))


def _draw_utensils(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    # Fork (left)
    p.drawLine(QPointF(s * 0.28, s * 0.16), QPointF(s * 0.28, s * 0.44))
    p.drawLine(QPointF(s * 0.18, s * 0.16), QPointF(s * 0.18, s * 0.38))
    p.drawLine(QPointF(s * 0.38, s * 0.16), QPointF(s * 0.38, s * 0.38))
    p.drawArc(QRectF(s * 0.18, s * 0.28, s * 0.20, s * 0.20), 180 * 16, 180 * 16)
    p.drawLine(QPointF(s * 0.28, s * 0.48), QPointF(s * 0.28, s * 0.86))
    # Knife (right)
    path = QPainterPath()
    path.moveTo(s * 0.68, s * 0.86)
    path.lineTo(s * 0.68, s * 0.16)
    path.quadTo(s * 0.86, s * 0.26, s * 0.82, s * 0.54)
    path.lineTo(s * 0.68, s * 0.54)
    p.drawPath(path)


def _draw_bulb(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(s * 0.22, s * 0.12, s * 0.56, s * 0.56), -40 * 16, 260 * 16)
    p.drawLine(QPointF(s * 0.34, s * 0.58), QPointF(s * 0.38, s * 0.72))
    p.drawLine(QPointF(s * 0.66, s * 0.58), QPointF(s * 0.62, s * 0.72))
    p.drawLine(QPointF(s * 0.38, s * 0.72), QPointF(s * 0.62, s * 0.72))
    p.drawLine(QPointF(s * 0.41, s * 0.84), QPointF(s * 0.59, s * 0.84))


def _draw_sunrise(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(s * 0.12, s * 0.74), QPointF(s * 0.88, s * 0.74))
    p.drawArc(QRectF(s * 0.26, s * 0.48, s * 0.48, s * 0.48), 0, 180 * 16)
    p.drawLine(QPointF(s * 0.50, s * 0.18), QPointF(s * 0.50, s * 0.32))
    p.drawLine(QPointF(s * 0.22, s * 0.36), QPointF(s * 0.31, s * 0.44))
    p.drawLine(QPointF(s * 0.78, s * 0.36), QPointF(s * 0.69, s * 0.44))


def _draw_apple(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(s * 0.50, s * 0.32)
    path.cubicTo(s * 0.72, s * 0.22, s * 0.88, s * 0.40, s * 0.78, s * 0.68)
    path.cubicTo(s * 0.72, s * 0.86, s * 0.58, s * 0.88, s * 0.50, s * 0.80)
    path.cubicTo(s * 0.42, s * 0.88, s * 0.28, s * 0.86, s * 0.22, s * 0.68)
    path.cubicTo(s * 0.12, s * 0.40, s * 0.28, s * 0.22, s * 0.50, s * 0.32)
    p.drawPath(path)
    p.drawLine(QPointF(s * 0.50, s * 0.31), QPointF(s * 0.56, s * 0.14))


def _draw_sun(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(s * 0.30, s * 0.30, s * 0.40, s * 0.40))
    for deg in range(0, 360, 45):
        rad = math.radians(deg)
        p.drawLine(
            QPointF(s * 0.50 + math.cos(rad) * s * 0.31, s * 0.50 + math.sin(rad) * s * 0.31),
            QPointF(s * 0.50 + math.cos(rad) * s * 0.41, s * 0.50 + math.sin(rad) * s * 0.41),
        )


def _draw_coffee(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(s * 0.18, s * 0.32, s * 0.50, s * 0.46), 2.0, 2.0)
    p.drawArc(QRectF(s * 0.56, s * 0.40, s * 0.24, s * 0.24), -90 * 16, 180 * 16)
    p.drawLine(QPointF(s * 0.32, s * 0.14), QPointF(s * 0.32, s * 0.24))
    p.drawLine(QPointF(s * 0.50, s * 0.14), QPointF(s * 0.50, s * 0.24))


def _draw_moon(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(s * 0.64, s * 0.16)
    path.arcTo(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), 65, 225)
    path.cubicTo(s * 0.44, s * 0.72, s * 0.36, s * 0.38, s * 0.64, s * 0.16)
    p.drawPath(path)


def _draw_bed(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(s * 0.14, s * 0.26), QPointF(s * 0.14, s * 0.80))
    p.drawLine(QPointF(s * 0.14, s * 0.60), QPointF(s * 0.86, s * 0.60))
    p.drawLine(QPointF(s * 0.86, s * 0.60), QPointF(s * 0.86, s * 0.80))
    p.drawRoundedRect(QRectF(s * 0.22, s * 0.42, s * 0.24, s * 0.16), 1.5, 1.5)
    p.drawLine(QPointF(s * 0.50, s * 0.44), QPointF(s * 0.84, s * 0.44))


def _draw_edit_pen(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(s * 0.18, s * 0.82)
    path.lineTo(s * 0.24, s * 0.62)
    path.lineTo(s * 0.70, s * 0.16)
    path.lineTo(s * 0.84, s * 0.30)
    path.lineTo(s * 0.38, s * 0.76)
    path.closeSubpath()
    p.drawPath(path)


def _draw_droplet(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(s * 0.50, s * 0.12)
    path.cubicTo(s * 0.78, s * 0.48, s * 0.82, s * 0.86, s * 0.50, s * 0.86)
    path.cubicTo(s * 0.18, s * 0.86, s * 0.22, s * 0.48, s * 0.50, s * 0.12)
    p.drawPath(path)


def _draw_search(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.50, s * 0.50))
    p.drawLine(QPointF(s * 0.60, s * 0.60), QPointF(s * 0.84, s * 0.84))


def _draw_chart_bars(p: QPainter, s: float, col: QColor) -> None:
    pen = QPen(col, 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(s * 0.22, s * 0.82), QPointF(s * 0.22, s * 0.52))
    p.drawLine(QPointF(s * 0.50, s * 0.82), QPointF(s * 0.50, s * 0.22))
    p.drawLine(QPointF(s * 0.78, s * 0.82), QPointF(s * 0.78, s * 0.38))


_MEAL_ICON_DRAWERS: Dict[str, Callable[[QPainter, float, QColor], None]] = {
    "sunrise": _draw_sunrise,
    "apple": _draw_apple,
    "sun": _draw_sun,
    "coffee": _draw_coffee,
    "moon": _draw_moon,
    "bed": _draw_bed,
}


# =========================================================================
# 1. MacroRingGaugeWidget
# =========================================================================

class MacroRingGaugeWidget(QWidget):
    """Smooth animated circular macro/calorie progress ring rendered via QPainter."""

    def __init__(self, diameter: int = 96, stroke_width: int = 8, parent=None):
        super().__init__(parent)
        self._diameter = max(36, int(diameter))
        self._stroke_width = max(3, int(stroke_width))
        self.setFixedSize(self._diameter, self._diameter)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self._current = 0.0
        self._target = 0.0
        self._display_ratio = 0.0
        self._center_title = "0"
        self._center_sub = ""
        self._accent_color = "#10B981"
        self._show_pct_badge = False
        self._tok = get_studio_tokens()

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)

    def _on_anim_value(self, val) -> None:
        self._display_ratio = max(0.0, min(1.0, float(val)))
        self.update()

    def set_values(
        self,
        current: float,
        target: float,
        center_title: str = "",
        center_sub: str = "",
        accent_color: str = "#10B981",
        show_pct_badge: bool = False,
    ) -> None:
        try:
            cur = max(0.0, float(current or 0.0))
        except (TypeError, ValueError):
            cur = 0.0
        try:
            tgt = max(0.0, float(target or 0.0))
        except (TypeError, ValueError):
            tgt = 0.0

        self._current = cur
        self._target = tgt
        self._center_title = str(center_title or "")
        self._center_sub = str(center_sub or "")
        self._accent_color = str(accent_color or "#10B981")
        self._show_pct_badge = bool(show_pct_badge)

        new_ratio = min(1.0, cur / tgt) if tgt > 0.0 else 0.0
        self._anim.stop()
        if self.isVisible() and abs(new_ratio - self._display_ratio) > 0.004:
            self._anim.setStartValue(self._display_ratio)
            self._anim.setEndValue(new_ratio)
            self._anim.start()
        else:
            self._display_ratio = new_ratio
            self.update()

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        self._tok = tokens if tokens is not None else get_studio_tokens()
        self.update()

    def current_ratio(self) -> float:
        return self._display_ratio

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        tok = self._tok or get_studio_tokens()
        is_dark = bool(tok.get("is_dark", True))
        sw = float(self._stroke_width)
        margin = sw / 2.0 + 1.5
        rect = QRectF(margin, margin, float(self.width()) - margin * 2.0, float(self.height()) - margin * 2.0)

        # Background track ring
        track_col = QColor(255, 255, 255, 22) if is_dark else QColor(15, 23, 42, 24)
        track_pen = QPen(track_col, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)

        # Active progress arc
        accent = _qcolor(self._accent_color)
        if self._display_ratio > 0.001:
            span = int(round(-self._display_ratio * 360.0 * 16.0))
            arc_pen = QPen(accent, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            p.drawArc(rect, 90 * 16, span)

        pct = int(round((self._current / self._target) * 100.0)) if self._target > 0.0 else 0
        inner_d = max(16.0, float(min(self.width(), self.height())) - sw * 2.0 - 6.0)
        cx = float(self.width()) / 2.0
        cy = float(self.height()) / 2.0

        text_col = _qcolor(str(tok["text"]))
        muted_col = _qcolor(str(tok["muted"]))

        if self._diameter >= 72:
            # Hero ring: bold value, muted sub, optional clean borderless percentage
            is_large = self._diameter >= 108
            f_title = QFont("Vazirmatn")
            f_title.setBold(True)
            title_px = 20 if is_large else (18 if self._diameter >= 92 else 15)
            title_txt = self._center_title or _fmt_int(self._current)
            while title_px > 10:
                f_title.setPixelSize(title_px)
                if QFontMetrics(f_title).horizontalAdvance(title_txt) <= inner_d * 0.90:
                    break
                title_px -= 1
            p.setFont(f_title)
            p.setPen(text_col)
            if is_large:
                top_shift = -12.0 if self._show_pct_badge else (-6.0 if self._center_sub else 0.0)
                p.drawText(QRectF(cx - inner_d / 2.0, cy - 14.0 + top_shift, inner_d, 24.0), int(Qt.AlignmentFlag.AlignCenter), title_txt)
            else:
                top_shift = -9.0 if self._show_pct_badge else (-6.0 if self._center_sub else 0.0)
                p.drawText(QRectF(cx - inner_d / 2.0, cy - 13.0 + top_shift, inner_d, 24.0), int(Qt.AlignmentFlag.AlignCenter), title_txt)

            if self._center_sub:
                f_sub = QFont("Vazirmatn")
                f_sub.setPixelSize(10 if is_large else 9)
                p.setFont(f_sub)
                p.setPen(muted_col)
                sub_y = (cy - 2.0) if (is_large and self._show_pct_badge) else (cy + 9.0 + top_shift)
                p.drawText(QRectF(cx - inner_d / 2.0, sub_y, inner_d, 15.0), int(Qt.AlignmentFlag.AlignCenter), self._center_sub)

            if self._show_pct_badge:
                badge_txt = f"{pct}%"
                f_badge = QFont("Vazirmatn")
                f_badge.setPixelSize(11 if is_large else 10)
                f_badge.setBold(True)
                by = cy + (15.0 if is_large else (13.0 if self._diameter >= 92 else 11.0))
                br = QRectF(cx - inner_d / 2.0, by, inner_d, 16.0)
                p.setFont(f_badge)
                p.setPen(accent)
                p.drawText(br, int(Qt.AlignmentFlag.AlignCenter), badge_txt)
        else:
            # Mini ring: single crisp centered percentage / title
            txt = self._center_title if self._center_title else f"{pct}%"
            f_mini = QFont("Vazirmatn")
            f_mini.setBold(True)
            px = 12 if self._diameter >= 58 else (11 if self._diameter >= 48 else 9)
            while px > 7:
                f_mini.setPixelSize(px)
                if QFontMetrics(f_mini).horizontalAdvance(txt) <= inner_d * 0.92:
                    break
                px -= 1
            p.setFont(f_mini)
            p.setPen(text_col)
            p.drawText(QRectF(cx - inner_d / 2.0, cy - 10.0, inner_d, 20.0), int(Qt.AlignmentFlag.AlignCenter), txt)

        p.end()


# =========================================================================
# 2. CollapsibleMacroRingsCard
# =========================================================================

class _MealBreakdownBar(QWidget):
    """Crisp 6px RTL horizontal proportional progress bar for meal calorie breakdown."""

    def __init__(self, color: str = "#F59E0B", parent=None):
        super().__init__(parent)
        self.setFixedHeight(6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._ratio = 0.0
        self._color = str(color)
        self._track_color = QColor(255, 255, 255, 22)

    def set_bar(self, ratio: float, color: str, track_color: QColor) -> None:
        self._ratio = max(0.0, min(1.0, float(ratio)))
        self._color = str(color)
        self._track_color = QColor(track_color)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        r = h / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._track_color)
        p.drawRoundedRect(QRectF(0.0, 0.0, w, h), r, r)
        if self._ratio > 0.005:
            fw = max(h, w * self._ratio)
            p.setBrush(_qcolor(self._color))
            p.drawRoundedRect(QRectF(w - fw, 0.0, fw, h), r, r)
        p.end()


class CollapsibleMacroRingsCard(QFrame):
    """Macro & calorie rings card with inline TDEE/factor/suggestion drawers and meal breakdown."""

    tdee_adjusted = pyqtSignal(int)
    tdee_edited = pyqtSignal(str)
    apply_target_to_tdee_clicked = pyqtSignal()
    target_macro_edited = pyqtSignal(str, str)
    factor_macro_edited = pyqtSignal(str, str)
    suggestion_requested = pyqtSignal(str, object)
    collapsed_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("collapsible_macro_rings_card")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self._collapsed = False
        self._active_tab = 0
        self._tok = get_studio_tokens()
        self._last_consumed: Dict[str, float] = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}
        self._last_targets: Dict[str, float] = {"calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}
        self._last_weight_kg = 0.0
        self._last_day_label = "روز فعال"
        self._has_member = True
        self._deficit_macro = "protein"
        self._meal_kcal_map: Dict[str, float] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # ---- Header Bar ----
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self._hdr_dot = _DotIndicator("#10B981", diameter=8, parent=self)
        self._lbl_title = QLabel("تحلیل کالری و ماکروها (روز فعال)", self)
        self._lbl_title.setObjectName("rings_card_title")
        self._lbl_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.btn_toggle_collapse = QPushButton("جمع کردن نمودار", self)
        self.btn_toggle_collapse.setObjectName("rings_collapse_btn")
        self.btn_toggle_collapse.setFixedHeight(24)
        self.btn_toggle_collapse.setIconSize(QSize(12, 12))
        self.btn_toggle_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_collapse.clicked.connect(lambda: self.set_collapsed(not self._collapsed))
        # Hidden on the dedicated Rings tab; attribute & set_collapsed() preserved for backward compatibility.
        self.btn_toggle_collapse.hide()

        hdr.addWidget(self._hdr_dot)
        hdr.addWidget(self._lbl_title, 1)
        hdr.addWidget(self.btn_toggle_collapse)
        root.addLayout(hdr)

        # ---- Collapsed 1-line Summary Bar ----
        self._collapsed_bar = QFrame(self)
        self._collapsed_bar.setObjectName("rings_collapsed_bar")
        self._collapsed_bar.setFixedHeight(30)
        cb_lay = QHBoxLayout(self._collapsed_bar)
        cb_lay.setContentsMargins(6, 0, 6, 0)
        cb_lay.setSpacing(5)

        self._lbl_col_pct = QLabel("0%", self._collapsed_bar)
        self._lbl_col_kcal = QLabel(_ltr("0 / 0 kcal"), self._collapsed_bar)
        self._lbl_col_p = QLabel(_ltr("P:0"), self._collapsed_bar)
        self._lbl_col_c = QLabel(_ltr("C:0"), self._collapsed_bar)
        self._lbl_col_f = QLabel(_ltr("F:0"), self._collapsed_bar)
        cb_lay.addWidget(self._lbl_col_pct)
        cb_lay.addWidget(self._lbl_col_kcal, 1)
        cb_lay.addWidget(self._lbl_col_p)
        cb_lay.addWidget(self._lbl_col_c)
        cb_lay.addWidget(self._lbl_col_f)
        self._collapsed_bar.hide()
        root.addWidget(self._collapsed_bar)

        # ---- Expanded Body ----
        self._expanded_body = QWidget(self)
        eb = QVBoxLayout(self._expanded_body)
        eb.setContentsMargins(0, 0, 0, 0)
        eb.setSpacing(7)

        # Hero Ring + KPI stats
        hero_row = QHBoxLayout()
        hero_row.setSpacing(10)

        self.hero_ring = MacroRingGaugeWidget(diameter=92, stroke_width=8, parent=self._expanded_body)

        stats_grid = QGridLayout()
        stats_grid.setContentsMargins(0, 2, 0, 2)
        stats_grid.setHorizontalSpacing(8)
        stats_grid.setVerticalSpacing(4)

        self._lbl_st_k = QLabel("وضعیت", self._expanded_body)
        self._lbl_status_pill = QLabel("بدون هدف", self._expanded_body)
        self._lbl_status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_status_pill.setFixedHeight(20)

        self._lbl_tgt_k = QLabel("هدف روزانه", self._expanded_body)
        self._lbl_tgt_v = QLabel(_ltr("0 kcal"), self._expanded_body)
        self._lbl_tgt_v.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)

        self._lbl_rem_k = QLabel("باقی‌مانده", self._expanded_body)
        self._lbl_rem_v = QLabel(_ltr("0 kcal"), self._expanded_body)
        self._lbl_rem_v.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)

        self._lbl_wt_k = QLabel("مبنای محاسبه", self._expanded_body)
        self._lbl_wt_v = QLabel(_ltr("0 kg"), self._expanded_body)
        self._lbl_wt_v.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)

        stats_grid.addWidget(self._lbl_st_k, 0, 0)
        stats_grid.addWidget(self._lbl_status_pill, 0, 1, Qt.AlignmentFlag.AlignLeft)
        stats_grid.addWidget(self._lbl_tgt_k, 1, 0)
        stats_grid.addWidget(self._lbl_tgt_v, 1, 1)
        stats_grid.addWidget(self._lbl_rem_k, 2, 0)
        stats_grid.addWidget(self._lbl_rem_v, 2, 1)
        stats_grid.addWidget(self._lbl_wt_k, 3, 0)
        stats_grid.addWidget(self._lbl_wt_v, 3, 1)
        stats_grid.setColumnStretch(1, 1)

        hero_row.addWidget(self.hero_ring)
        hero_row.addLayout(stats_grid, 1)
        eb.addLayout(hero_row)

        # 3 Mini Rings Row (compact laptop-friendly height with zero 0/0g vs 0% overlap)
        mini_row = QHBoxLayout()
        mini_row.setSpacing(6)
        self._mini_widgets: Dict[str, Dict[str, Any]] = {}
        for m_key, m_label, m_col in (
            ("protein", "پروتئین", "#3B82F6"),
            ("carbs", "کربوهیدرات", "#F59E0B"),
            ("fat", "چربی", "#A855F7"),
        ):
            box = QFrame(self._expanded_body)
            box.setObjectName(f"mini_ring_box_{m_key}")
            box.setMinimumHeight(112)
            bl = QVBoxLayout(box)
            bl.setContentsMargins(4, 5, 4, 5)
            bl.setSpacing(3)

            t_row = QHBoxLayout()
            t_row.setSpacing(3)
            t_row.addStretch(1)
            dot = _DotIndicator(m_col, diameter=6, parent=box)
            t_lbl = QLabel(m_label, box)
            t_lbl.setFixedHeight(15)
            t_row.addWidget(dot)
            t_row.addWidget(t_lbl)
            t_row.addStretch(1)
            bl.addLayout(t_row)

            ring = MacroRingGaugeWidget(diameter=50, stroke_width=5, parent=box)
            bl.addWidget(ring, 0, Qt.AlignmentFlag.AlignHCenter)

            val_lbl = QLabel(_ltr("0/0g"), box)
            val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            val_lbl.setFixedHeight(15)
            sub_lbl = QLabel(_ltr("0.0 g/kg"), box)
            sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sub_lbl.setFixedHeight(13)
            bl.addWidget(val_lbl)
            bl.addWidget(sub_lbl)

            self._mini_widgets[m_key] = {
                "box": box,
                "dot": dot,
                "title": t_lbl,
                "ring": ring,
                "val": val_lbl,
                "sub": sub_lbl,
            }
            mini_row.addWidget(box, 1)
        eb.addLayout(mini_row)

        # 4-Tab Segmented Switcher
        self._tab_track = QFrame(self._expanded_body)
        self._tab_track.setObjectName("rings_tab_track")
        self._tab_track.setFixedHeight(28)
        tt_lay = QHBoxLayout(self._tab_track)
        tt_lay.setContentsMargins(3, 3, 3, 3)
        tt_lay.setSpacing(4)

        self._tab_buttons: List[QPushButton] = []
        tab_labels = (
            "خلاصه",
            "TDEE \u200e±\u200e",
            f"ضرایب {_ltr('g/kg')}",
            "پیشنهاد",
        )
        for i, lbl in enumerate(tab_labels):
            b = QPushButton(lbl, self._tab_track)
            b.setObjectName(f"rings_seg_tab_{i}")
            if i == 1:
                b.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            b.setCheckable(True)
            b.setFixedHeight(22)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, idx=i: self.set_active_tab(idx))
            self._tab_buttons.append(b)
            tt_lay.addWidget(b, 1)
        eb.addWidget(self._tab_track)

        # Stacked Sub-Tab Drawer
        self._tabs_stack = QStackedWidget(self._expanded_body)
        self._tabs_stack.setObjectName("rings_tabs_stack")
        self._tabs_stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)

        # Page 0: Summary (quick TDEE delta buttons + smart gap-filler button)
        pg0 = QWidget(self._tabs_stack)
        pg0_lay = QHBoxLayout(pg0)
        pg0_lay.setContentsMargins(0, 2, 0, 0)
        pg0_lay.setSpacing(3)

        self.btn_tdee_m500 = QPushButton(_ltr("-500"), pg0)
        self.btn_tdee_m300 = QPushButton(_ltr("-300"), pg0)
        self.btn_tdee_p300 = QPushButton(_ltr("+300"), pg0)
        self.btn_tdee_p500 = QPushButton(_ltr("+500"), pg0)
        for b, delta, tip in (
            (self.btn_tdee_m500, -500, "کاهش 500 کیلوکالری از TDEE"),
            (self.btn_tdee_m300, -300, "کاهش 300 کیلوکالری از TDEE"),
            (self.btn_tdee_p300, 300, "افزایش 300 کیلوکالری به TDEE"),
            (self.btn_tdee_p500, 500, "افزایش 500 کیلوکالری به TDEE"),
        ):
            b.setObjectName(f"btn_tdee_{'p' if delta > 0 else 'm'}{abs(delta)}")
            b.setFixedSize(44, 27)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, d=delta: self.tdee_adjusted.emit(d))
            pg0_lay.addWidget(b)

        self.btn_suggest_gap = QPushButton("پیشنهاد تکمیل کمبود", pg0)
        self.btn_suggest_gap.setObjectName("btn_suggest_gap")
        self.btn_suggest_gap.setFixedHeight(27)
        self.btn_suggest_gap.setIconSize(QSize(13, 13))
        self.btn_suggest_gap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_suggest_gap.setToolTip("پیشنهاد غذای مناسب برای پر کردن بیشترین کمبود ماکرو")
        self.btn_suggest_gap.clicked.connect(
            lambda: self.suggestion_requested.emit(self._deficit_macro, self.btn_suggest_gap)
        )
        pg0_lay.addSpacing(2)
        pg0_lay.addWidget(self.btn_suggest_gap, 1)
        self._tabs_stack.addWidget(pg0)

        # Page 1: TDEE ± Editor (clean 2-row fit with zero horizontal crowding)
        pg1 = QWidget(self._tabs_stack)
        pg1_lay = QVBoxLayout(pg1)
        pg1_lay.setContentsMargins(2, 2, 2, 0)
        pg1_lay.setSpacing(5)
        p1_row = QHBoxLayout()
        p1_row.setSpacing(6)
        self._lbl_tdee_field = QLabel(_ltr("TDEE:"), pg1)
        self.txt_member_tdee = QLineEdit("0", pg1)
        self.txt_member_tdee.setObjectName("txt_member_tdee")
        self.txt_member_tdee.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_member_tdee.setMinimumWidth(138)
        self.txt_member_tdee.setFixedHeight(28)
        self.txt_member_tdee.setToolTip("کالری هدف روزانه ورزشکار (قابل ویرایش دستی)")
        self.txt_member_tdee.textEdited.connect(self.tdee_edited.emit)

        p1_row.addWidget(self._lbl_tdee_field)
        p1_row.addWidget(self.txt_member_tdee, 1)
        pg1_lay.addLayout(p1_row)

        p1_bot = QHBoxLayout()
        p1_bot.setSpacing(6)
        self._lbl_tdee_macro_sum = QLabel("", pg1)
        self._lbl_tdee_macro_sum.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.btn_apply_tdee = QPushButton("اعمال از ماکرو", pg1)
        self.btn_apply_tdee.setObjectName("btn_apply_tdee")
        self.btn_apply_tdee.setFixedHeight(24)
        self.btn_apply_tdee.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply_tdee.setToolTip("همسان‌سازی هدف TDEE با مجموع کالری ماکروهای روز")
        self.btn_apply_tdee.clicked.connect(self.apply_target_to_tdee_clicked.emit)
        p1_bot.addWidget(self._lbl_tdee_macro_sum, 1)
        p1_bot.addWidget(self.btn_apply_tdee)
        pg1_lay.addLayout(p1_bot)
        self._tabs_stack.addWidget(pg1)

        # Page 2: Macro Factors g/kg & Targets g
        pg2 = QWidget(self._tabs_stack)
        pg2_lay = QGridLayout(pg2)
        pg2_lay.setContentsMargins(2, 2, 2, 0)
        pg2_lay.setHorizontalSpacing(6)
        pg2_lay.setVerticalSpacing(4)

        self._factor_labels: Dict[str, QLabel] = {}
        self._factor_units: List[QLabel] = []
        for col, (m_key, m_lbl) in enumerate((("protein", "پروتئین"), ("carbs", "کربوهیدرات"), ("fat", "چربی"))):
            h_lbl = QLabel(m_lbl, pg2)
            h_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._factor_labels[m_key] = h_lbl
            pg2_lay.addWidget(h_lbl, 0, col)
            pg2_lay.setColumnStretch(col, 1)

        self.txt_target_p = QLineEdit("0", pg2)
        self.txt_target_c = QLineEdit("0", pg2)
        self.txt_target_f = QLineEdit("0", pg2)
        self.txt_factor_p = QLineEdit("2.2", pg2)
        self.txt_factor_c = QLineEdit("5.0", pg2)
        self.txt_factor_f = QLineEdit("1.0", pg2)

        for col, (m_key, tgt_w, fac_w) in enumerate((
            ("protein", self.txt_target_p, self.txt_factor_p),
            ("carbs", self.txt_target_c, self.txt_factor_c),
            ("fat", self.txt_target_f, self.txt_factor_f),
        )):
            tgt_w.setObjectName(f"txt_target_{m_key[0]}")
            fac_w.setObjectName(f"txt_factor_{m_key[0]}")
            for le, suf, tip, sig in (
                (tgt_w, "g", f"هدف روزانه ({m_key}) به گرم", self.target_macro_edited),
                (fac_w, "g/kg", "ضریب گرم به ازای هر کیلوگرم وزن بدن", self.factor_macro_edited),
            ):
                le.setAlignment(Qt.AlignmentFlag.AlignCenter)
                le.setMinimumWidth(42)
                le.setFixedHeight(24)
                le.setToolTip(tip)
                le.textEdited.connect(lambda txt, k=m_key, s=sig: s.emit(k, txt))

            row_t = QHBoxLayout()
            row_t.setSpacing(2)
            ul_t = QLabel(_ltr("g"), pg2)
            self._factor_units.append(ul_t)
            row_t.addWidget(tgt_w, 1)
            row_t.addWidget(ul_t)
            pg2_lay.addLayout(row_t, 1, col)

            row_f = QHBoxLayout()
            row_f.setSpacing(2)
            ul_f = QLabel(_ltr("g/kg"), pg2)
            self._factor_units.append(ul_f)
            row_f.addWidget(fac_w, 1)
            row_f.addWidget(ul_f)
            pg2_lay.addLayout(row_f, 2, col)

        self._tabs_stack.addWidget(pg2)

        # Page 3: Per-Macro Suggestions
        pg3 = QWidget(self._tabs_stack)
        pg3_lay = QHBoxLayout(pg3)
        pg3_lay.setContentsMargins(0, 2, 0, 0)
        pg3_lay.setSpacing(5)
        self.btn_suggest_p = QPushButton("پروتئین", pg3)
        self.btn_suggest_c = QPushButton("کربوهیدرات", pg3)
        self.btn_suggest_f = QPushButton("چربی", pg3)
        for m_key, btn, tip in (
            ("protein", self.btn_suggest_p, "پیشنهاد مواد غذایی پرپروتئین"),
            ("carbs", self.btn_suggest_c, "پیشنهاد مواد غذایی کربوهیدرات پاک"),
            ("fat", self.btn_suggest_f, "پیشنهاد منابع چربی مفید"),
        ):
            btn.setObjectName(f"btn_suggest_{m_key[0]}")
            btn.setFixedHeight(28)
            btn.setIconSize(QSize(13, 13))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, k=m_key, w=btn: self.suggestion_requested.emit(k, w))
            pg3_lay.addWidget(btn, 1)
        self._tabs_stack.addWidget(pg3)

        eb.addWidget(self._tabs_stack)

        # ---- Today's Meal Calorie Breakdown Card (Compact, No-Scroll Laptop Fit) ----
        self._meal_breakdown_card = QFrame(self._expanded_body)
        self._meal_breakdown_card.setObjectName("rings_meal_breakdown_card")
        mb_lay = QVBoxLayout(self._meal_breakdown_card)
        mb_lay.setContentsMargins(10, 7, 10, 8)
        mb_lay.setSpacing(6)

        mb_hdr_lay = QHBoxLayout()
        mb_hdr_lay.setContentsMargins(0, 0, 0, 0)
        mb_hdr_lay.setSpacing(6)
        self._lbl_mb_title = QLabel("تفکیک کالری وعده‌های امروز", self._meal_breakdown_card)
        self._lbl_mb_total = QLabel(_ltr("0 kcal"), self._meal_breakdown_card)
        self._lbl_mb_total.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        mb_hdr_lay.addWidget(self._lbl_mb_title, 1)
        mb_hdr_lay.addWidget(self._lbl_mb_total)
        mb_lay.addLayout(mb_hdr_lay)

        rows_lay = QVBoxLayout()
        rows_lay.setContentsMargins(0, 0, 0, 0)
        rows_lay.setSpacing(5)
        self._mb_rows: Dict[str, Dict[str, Any]] = {}
        for slot in MEAL_SLOTS:
            mk = str(slot["key"])
            ml = str(slot["label"])
            r_lay = QHBoxLayout()
            r_lay.setContentsMargins(0, 0, 0, 0)
            r_lay.setSpacing(6)

            lbl_name = QLabel(ml, self._meal_breakdown_card)
            lbl_name.setFixedWidth(78)
            lbl_name.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)

            bar = _MealBreakdownBar(parent=self._meal_breakdown_card)

            lbl_kcal = QLabel(_ltr("0 kcal"), self._meal_breakdown_card)
            lbl_kcal.setFixedWidth(56)
            lbl_kcal.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)

            r_lay.addWidget(lbl_name)
            r_lay.addWidget(bar, 1)
            r_lay.addWidget(lbl_kcal)
            rows_lay.addLayout(r_lay)

            self._mb_rows[mk] = {
                "label": lbl_name,
                "bar": bar,
                "kcal": lbl_kcal,
            }
        mb_lay.addLayout(rows_lay)

        # Hidden backward-compatibility attributes (total moved to card header to avoid scroll on laptop)
        self._mb_divider = QFrame(self._meal_breakdown_card)
        self._mb_divider.setFixedHeight(1)
        self._mb_divider.hide()
        self._lbl_mb_sum_k = QLabel("مجموع وعده‌های امروز (۶ وعده):", self._meal_breakdown_card)
        self._lbl_mb_sum_k.hide()

        eb.addWidget(self._meal_breakdown_card)
        root.addWidget(self._expanded_body)
        root.addStretch(1)

        self.set_active_tab(0)
        self.apply_theme(self._tok)

    def _breakdown_slot_colors(self, tok: Dict[str, object]) -> Dict[str, str]:
        is_dark = bool(tok.get("is_dark", True))
        mc = _macro_colors(tok)
        return {
            "breakfast": str(tok["amber"]),
            "morning_snack": str(tok["sky"]),
            "lunch": str(tok["rose"]) if is_dark else str(tok["crimson"]),
            "afternoon_snack": str(tok["emerald"]),
            "dinner": mc["protein"]["ring"],
            "evening_snack": mc["fat"]["ring"],
        }

    def set_meal_breakdown(self, meal_kcal_map: Dict[str, float]) -> None:
        """Updates the 6-slot calorie breakdown bars and daily sum footer."""
        self._meal_kcal_map = {str(k): max(0.0, float(v or 0.0)) for k, v in (meal_kcal_map or {}).items()}
        self._refresh_meal_breakdown_ui()

    def _refresh_meal_breakdown_ui(self) -> None:
        tok = self._tok or get_studio_tokens()
        is_dark = bool(tok.get("is_dark", True))
        track_col = QColor(255, 255, 255, 22) if is_dark else QColor(15, 23, 42, 22)
        slot_colors = self._breakdown_slot_colors(tok)

        values = {str(s["key"]): max(0.0, float(self._meal_kcal_map.get(str(s["key"]), 0.0))) for s in MEAL_SLOTS}
        total = int(round(sum(values.values())))
        max_val = max(values.values(), default=0.0)
        tgt_cal = float(self._last_targets.get("calories", 0.0))
        denom = max(max_val, tgt_cal * 0.40, 1.0) if total > 0 else 1.0

        for mk, rw in self._mb_rows.items():
            val = values.get(mk, 0.0)
            ratio = (val / denom) if val > 0.0 else 0.0
            rw["bar"].set_bar(ratio, slot_colors.get(mk, str(tok["emerald"])), track_col)
            rw["kcal"].setText(_ltr(f"{_fmt_int(val)} kcal"))

        self._lbl_mb_total.setText(_ltr(f"{total:,} kcal"))

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool, emit_signal: bool = True) -> None:
        self._collapsed = bool(collapsed)
        self._expanded_body.setVisible(not self._collapsed)
        self._collapsed_bar.setVisible(self._collapsed)
        self.btn_toggle_collapse.setText("نمایش نمودار" if self._collapsed else "جمع کردن نمودار")
        self._update_collapse_icon()
        if emit_signal:
            self.collapsed_changed.emit(self._collapsed)

    def set_active_tab(self, idx: int) -> None:
        clamped = max(0, min(len(self._tab_buttons) - 1, int(idx)))
        self._active_tab = clamped
        self._tabs_stack.setCurrentIndex(clamped)
        self._tabs_stack.setFixedHeight(31 if clamped in (0, 3) else 64)
        for i, btn in enumerate(self._tab_buttons):
            btn.setChecked(i == clamped)
        self._refresh_tab_styles()

    def _update_collapse_icon(self) -> None:
        tok = self._tok or get_studio_tokens()
        fn = _draw_chevron_down if self._collapsed else _draw_chevron_up
        self.btn_toggle_collapse.setIcon(_make_vector_icon(fn, 12, str(tok["text_soft"])))

    def _refresh_tab_styles(self) -> None:
        tok = self._tok or get_studio_tokens()
        for btn in self._tab_buttons:
            if btn.isChecked():
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {tok["surface3"]};
                        border: 1px solid {tok["border_strong"]};
                        border-radius: 6px;
                        color: {tok["text"]};
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 4px;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: transparent;
                        border: 1px solid transparent;
                        border-radius: 6px;
                        color: {tok["muted"]};
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 4px;
                    }}
                    QPushButton:hover {{
                        color: {tok["text_soft"]};
                        background-color: {tok["row_alt"]};
                    }}
                """)

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok
        mc = _macro_colors(tok)

        self.setStyleSheet(f"""
            QFrame#collapsible_macro_rings_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 12px;
            }}
        """)
        self._lbl_title.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self.btn_toggle_collapse.setStyleSheet(f"""
            QPushButton#rings_collapse_btn {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 6px;
                color: {tok["text_soft"]};
                font-size: 10px;
                font-weight: bold;
                padding: 0px 7px;
            }}
            QPushButton#rings_collapse_btn:hover {{
                border-color: {tok["border_strong"]};
                color: {tok["text"]};
            }}
        """)
        self._update_collapse_icon()

        self._collapsed_bar.setStyleSheet(f"""
            QFrame#rings_collapsed_bar {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 8px;
            }}
        """)
        self._lbl_col_pct.setStyleSheet(f"""
            background-color: {tok["emerald_bg"]};
            color: {tok["emerald"]};
            border: 1px solid {tok["emerald_bd"]};
            border-radius: 6px;
            padding: 1px 6px;
            font-size: 10px;
            font-weight: bold;
        """)
        self._lbl_col_kcal.setStyleSheet(f"color: {tok['text']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        for lbl, key in ((self._lbl_col_p, "protein"), (self._lbl_col_c, "carbs"), (self._lbl_col_f, "fat")):
            lbl.setStyleSheet(f"""
                background-color: {mc[key]["bg"]};
                color: {mc[key]["fg"]};
                border: 1px solid {mc[key]["bd"]};
                border-radius: 6px;
                padding: 1px 5px;
                font-size: 9px;
                font-weight: bold;
            """)

        for lbl in (self._lbl_st_k, self._lbl_tgt_k, self._lbl_rem_k, self._lbl_wt_k):
            lbl.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; background: transparent; border: none;")
        self._lbl_tgt_v.setStyleSheet(f"color: {tok['text']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._lbl_wt_v.setStyleSheet(f"color: {tok['text']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")

        self.hero_ring.apply_theme(tok)
        for m_key, mw in self._mini_widgets.items():
            mw["box"].setStyleSheet(f"""
                QFrame#mini_ring_box_{m_key} {{
                    background-color: {tok["surface2"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 9px;
                }}
            """)
            mw["dot"].set_color(mc[m_key]["ring"])
            mw["title"].setStyleSheet(f"color: {mc[m_key]['fg']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
            mw["val"].setStyleSheet(f"color: {tok['text']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
            mw["sub"].setStyleSheet(f"color: {tok['muted']}; font-size: 9px; background: transparent; border: none;")
            mw["ring"].apply_theme(tok)

        self._tab_track.setStyleSheet(f"""
            QFrame#rings_tab_track {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 8px;
            }}
        """)
        self._refresh_tab_styles()

        # Quick delta buttons
        for b in (self.btn_tdee_m500, self.btn_tdee_m300):
            b.setStyleSheet(f"""
                QPushButton {{
                    background-color: {tok["rose_bg"]};
                    color: {tok["rose"]};
                    border: 1px solid {tok["rose_bd"]};
                    border-radius: 6px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 2px;
                }}
                QPushButton:hover {{
                    background-color: {tok["crimson"]};
                    color: #FFFFFF;
                    border-color: {tok["crimson"]};
                }}
            """)
        for b in (self.btn_tdee_p300, self.btn_tdee_p500):
            b.setStyleSheet(f"""
                QPushButton {{
                    background-color: {tok["emerald_bg"]};
                    color: {tok["emerald"]};
                    border: 1px solid {tok["emerald_bd"]};
                    border-radius: 6px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 2px;
                }}
                QPushButton:hover {{
                    background-color: {tok["emerald"]};
                    color: #FFFFFF;
                    border-color: {tok["emerald"]};
                }}
            """)

        self.btn_suggest_gap.setIcon(_make_vector_icon(_draw_bulb, 13, str(tok["amber"])))
        self.btn_suggest_gap.setStyleSheet(f"""
            QPushButton#btn_suggest_gap {{
                background-color: {tok["amber_bg"]};
                color: {tok["amber"]};
                border: 1px solid {tok["amber_bd"]};
                border-radius: 6px;
                font-size: 9px;
                font-weight: bold;
                padding: 0px 4px;
            }}
            QPushButton#btn_suggest_gap:hover {{
                background-color: {tok["amber"]};
                color: #0F172A;
            }}
        """)

        # Page 1 TDEE input (preserves input_bg in stylesheet for test compatibility)
        self._lbl_tdee_field.setStyleSheet(f"color: {tok['text_soft']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        tdee_fg = "#FBBF24" if tok["is_dark"] else "#B45309"
        self.txt_member_tdee.setStyleSheet(f"""
            QLineEdit#txt_member_tdee {{
                background-color: {tok["input_bg"]};
                color: {tdee_fg};
                border: 1px solid {tok["input_border"]};
                border-radius: 6px;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 6px;
            }}
            QLineEdit#txt_member_tdee:focus {{
                border-color: {tok["amber"]};
            }}
        """)
        self.btn_apply_tdee.setStyleSheet(f"""
            QPushButton#btn_apply_tdee {{
                background-color: {tok["surface2"]};
                color: {tok["text"]};
                border: 1px solid {tok["border_strong"]};
                border-radius: 6px;
                font-size: 10px;
                font-weight: bold;
                padding: 0px 8px;
            }}
            QPushButton#btn_apply_tdee:hover {{
                border-color: {tok["accent_bd"]};
                color: {tok["accent"]};
                background-color: {tok["accent_bg"]};
            }}
        """)
        self._lbl_tdee_macro_sum.setStyleSheet(f"color: {tok['muted']}; font-size: 9px; background: transparent; border: none;")

        # Page 2 Factors & Targets
        for m_key, lbl in self._factor_labels.items():
            lbl.setStyleSheet(f"color: {mc[m_key]['fg']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        for ul in self._factor_units:
            ul.setStyleSheet(f"color: {tok['muted']}; font-size: 9px; background: transparent; border: none;")
        input_qss = f"""
            QLineEdit {{
                background-color: {tok["input_bg"]};
                color: {tok["text"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 5px;
                font-size: 10px;
                font-weight: bold;
                padding: 0px 3px;
            }}
            QLineEdit:focus {{
                border-color: {tok["accent"]};
            }}
        """
        for le in (self.txt_target_p, self.txt_target_c, self.txt_target_f, self.txt_factor_p, self.txt_factor_c, self.txt_factor_f):
            le.setStyleSheet(input_qss)

        # Page 3 Per-macro suggestions
        for m_key, btn in (("protein", self.btn_suggest_p), ("carbs", self.btn_suggest_c), ("fat", self.btn_suggest_f)):
            c = mc[m_key]
            btn.setIcon(_make_vector_icon(_draw_bulb, 13, c["fg"]))
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {c["bg"]};
                    color: {c["fg"]};
                    border: 1px solid {c["bd"]};
                    border-radius: 6px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 6px;
                }}
                QPushButton:hover {{
                    border-color: {c["ring"]};
                }}
            """)

        # Meal breakdown card theming
        self._meal_breakdown_card.setStyleSheet(f"""
            QFrame#rings_meal_breakdown_card {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 10px;
            }}
        """)
        self._lbl_mb_title.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        for rw in self._mb_rows.values():
            rw["label"].setStyleSheet(f"color: {tok['text_soft']}; font-size: 10px; background: transparent; border: none;")
            rw["kcal"].setStyleSheet(f"color: {tok['text']}; font-size: 9px; font-weight: bold; background: transparent; border: none;")
        self._mb_divider.setStyleSheet(f"background-color: {tok['border']}; border: none;")
        self._lbl_mb_sum_k.setStyleSheet(f"color: {tok['text_soft']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._lbl_mb_total.setStyleSheet(f"color: {tok['emerald']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")

        self.update_metrics(self._last_consumed, self._last_targets, self._last_weight_kg, self._last_day_label, self._has_member)
        self._refresh_meal_breakdown_ui()

    def update_metrics(
        self,
        consumed: dict,
        targets: dict,
        weight_kg: float,
        day_label: str = "",
        has_member: bool = True,
    ) -> None:
        self._last_consumed = dict(consumed or {})
        self._last_targets = dict(targets or {})
        self._last_weight_kg = max(0.0, float(weight_kg or 0.0))
        if day_label:
            self._last_day_label = str(day_label)
        self._has_member = bool(has_member)

        tok = self._tok or get_studio_tokens()
        mc = _macro_colors(tok)

        cur_cal = float(self._last_consumed.get("calories", 0.0))
        cur_p = float(self._last_consumed.get("protein_g", 0.0))
        cur_c = float(self._last_consumed.get("carbs_g", 0.0))
        cur_f = float(self._last_consumed.get("fat_g", 0.0))

        tgt_cal = float(self._last_targets.get("calories", 0.0))
        tgt_p = float(self._last_targets.get("protein_g", 0.0))
        tgt_c = float(self._last_targets.get("carbs_g", 0.0))
        tgt_f = float(self._last_targets.get("fat_g", 0.0))

        rem = calc_remaining_macros(
            {"calories": cur_cal, "protein_g": cur_p, "carbs_g": cur_c, "fat_g": cur_f},
            {"calories": tgt_cal, "protein_g": tgt_p, "carbs_g": tgt_c, "fat_g": tgt_f},
        )
        rem_cal = float(rem.get("calories", tgt_cal - cur_cal))

        self._lbl_title.setText(f"تحلیل کالری و ماکروها ({self._last_day_label})")

        pct = int(round((cur_cal / tgt_cal) * 100.0)) if tgt_cal > 0.0 else 0
        if tgt_cal <= 0.0:
            ring_col = str(tok["muted"])
            status_txt = "بدون ورزشکار" if not self._has_member else "بدون هدف"
            st_bg, st_bd, st_fg = str(tok["surface2"]), str(tok["border"]), str(tok["muted"])
            rem_fg = str(tok["muted"])
            self._lbl_rem_k.setText("باقی‌مانده")
            self._lbl_rem_v.setText(_ltr("—"))
        elif rem_cal < -50.0:
            ring_col = str(tok["rose"])
            status_txt = "مازاد کالری"
            st_bg, st_bd, st_fg = str(tok["rose_bg"]), str(tok["rose_bd"]), str(tok["rose"])
            rem_fg = str(tok["rose"])
            self._lbl_rem_k.setText("مازاد")
            self._lbl_rem_v.setText(_ltr(f"+{_fmt_int(abs(rem_cal))} kcal"))
        elif cur_cal >= tgt_cal * 0.80:
            ring_col = str(tok["emerald"])
            status_txt = "در مسیر هدف"
            st_bg, st_bd, st_fg = str(tok["emerald_bg"]), str(tok["emerald_bd"]), str(tok["emerald"])
            rem_fg = str(tok["emerald"])
            self._lbl_rem_k.setText("باقی‌مانده")
            self._lbl_rem_v.setText(_ltr(f"{_fmt_int(max(0.0, rem_cal))} kcal"))
        else:
            ring_col = str(tok["amber"])
            status_txt = "کمبود دریافتی"
            st_bg, st_bd, st_fg = str(tok["amber_bg"]), str(tok["amber_bd"]), str(tok["amber"])
            rem_fg = str(tok["amber"])
            self._lbl_rem_k.setText("باقی‌مانده")
            self._lbl_rem_v.setText(_ltr(f"{_fmt_int(rem_cal)} kcal"))

        self._hdr_dot.set_color(ring_col)
        self._lbl_status_pill.setText(status_txt)
        self._lbl_status_pill.setStyleSheet(f"""
            background-color: {st_bg};
            color: {st_fg};
            border: 1px solid {st_bd};
            border-radius: 10px;
            padding: 0px 8px;
            font-size: 9px;
            font-weight: bold;
        """)
        self._lbl_tgt_v.setText(_ltr(f"{_fmt_int(tgt_cal)} kcal"))
        self._lbl_rem_v.setStyleSheet(f"color: {rem_fg}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        wt_txt = f"{_fmt_num(self._last_weight_kg)} kg" if self._last_weight_kg > 0 else "—"
        self._lbl_wt_v.setText(_ltr(wt_txt))

        self.hero_ring.set_values(
            cur_cal,
            tgt_cal,
            center_title=_fmt_int(cur_cal),
            center_sub=f"از {_fmt_int(tgt_cal)}" if tgt_cal > 0 else "بدون هدف",
            accent_color=ring_col,
            show_pct_badge=(tgt_cal > 0),
        )

        # Collapsed summary bar
        self._lbl_col_pct.setText(_ltr(f"{pct}%"))
        self._lbl_col_pct.setStyleSheet(f"""
            background-color: {st_bg};
            color: {st_fg};
            border: 1px solid {st_bd};
            border-radius: 6px;
            padding: 1px 6px;
            font-size: 10px;
            font-weight: bold;
        """)
        self._lbl_col_kcal.setText(_ltr(f"{_fmt_int(cur_cal)} / {_fmt_int(tgt_cal)} kcal"))
        self._lbl_col_p.setText(_ltr(f"P:{_fmt_int(cur_p)}"))
        self._lbl_col_c.setText(_ltr(f"C:{_fmt_int(cur_c)}"))
        self._lbl_col_f.setText(_ltr(f"F:{_fmt_int(cur_f)}"))

        # Macro kcal sum hint in TDEE sub-tab
        macro_kcal_sum = int(round(tgt_p * 4.0 + tgt_c * 4.0 + tgt_f * 9.0))
        self._lbl_tdee_macro_sum.setText(f"مجموع کالری ماکروهای هدف: {_ltr(f'{macro_kcal_sum:,} kcal')}")

        # Mini rings & pick largest deficit macro for smart gap button
        largest_gap = -1.0
        best_macro = "protein"
        for m_key, cur_v, tgt_v in (("protein", cur_p, tgt_p), ("carbs", cur_c, tgt_c), ("fat", cur_f, tgt_f)):
            mw = self._mini_widgets[m_key]
            m_pct = int(round((cur_v / tgt_v) * 100.0)) if tgt_v > 0.0 else 0
            mw["ring"].set_values(cur_v, tgt_v, center_title=_ltr(f"{m_pct}%"), accent_color=mc[m_key]["ring"])
            mw["val"].setText(_ltr(f"{_fmt_int(cur_v)}/{_fmt_int(tgt_v)}g"))
            delta = cur_v - tgt_v
            if self._last_weight_kg > 0 and tgt_v > 0:
                g_per_kg = tgt_v / self._last_weight_kg
                d_str = f"+{_fmt_int(delta)}g" if delta >= 0 else f"{_fmt_int(delta)}g"
                mw["sub"].setText(_ltr(f"{g_per_kg:.1f} g/kg • {d_str}"))
            elif tgt_v > 0:
                d_str = f"+{_fmt_int(delta)}g" if delta >= 0 else f"{_fmt_int(delta)}g"
                mw["sub"].setText(_ltr(d_str))
            else:
                mw["sub"].setText(_ltr("—"))

            gap_g = tgt_v - cur_v
            if gap_g > largest_gap:
                largest_gap = gap_g
                best_macro = m_key

        self._deficit_macro = best_macro


# =========================================================================
# 3. ScalableCategoryStripWidget (32px pill strip, dynamic arrows + fade)
# =========================================================================

class _StripFadeOverlay(QWidget):
    """Transparent overlay painting theme-matched left/right edge fade gradients."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._fade_left = False
        self._fade_right = False
        self._bg_color = QColor("#111827")

    def configure(self, bg_color: QColor, fade_left: bool, fade_right: bool) -> None:
        self._bg_color = QColor(bg_color)
        self._fade_left = bool(fade_left)
        self._fade_right = bool(fade_right)
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._fade_left and not self._fade_right:
            return
        p = QPainter(self)
        h = float(self.height())
        w = float(self.width())
        fade_w = min(30.0, w * 0.25)

        solid = QColor(self._bg_color)
        solid.setAlpha(255)
        trans = QColor(self._bg_color)
        trans.setAlpha(0)

        if self._fade_left:
            grad_l = QLinearGradient(0.0, 0.0, fade_w, 0.0)
            grad_l.setColorAt(0.0, solid)
            grad_l.setColorAt(0.45, solid)
            grad_l.setColorAt(1.0, trans)
            p.fillRect(QRectF(0.0, 0.0, fade_w, h), grad_l)

        if self._fade_right:
            grad_r = QLinearGradient(w, 0.0, w - fade_w, 0.0)
            grad_r.setColorAt(0.0, solid)
            grad_r.setColorAt(0.45, solid)
            grad_r.setColorAt(1.0, trans)
            p.fillRect(QRectF(w - fade_w, 0.0, fade_w, h), grad_r)

        p.end()


class ScalableCategoryStripWidget(QWidget):
    """Fixed 32px horizontal scrolling category pill strip with dynamic edge arrows & fade."""

    category_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("scalable_category_strip")
        # Outer coordinate system stays LTR so x=0 is ALWAYS the left edge for arrows/fade!
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._tok = get_studio_tokens()
        self._categories: List[Dict[str, str]] = []
        self._active_key = "all"
        self._buttons: Dict[str, QPushButton] = {}
        self._initialized_scroll = False
        self._user_scrolled = False

        # Internal scroll area stays LTR so min=left, max=right deterministically
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("cat_strip_scroll")
        self._scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setProperty("nemov_no_smooth_scroll", True)
        self._scroll.viewport().setProperty("nemov_no_smooth_scroll", True)
        self._scroll.viewport().installEventFilter(self)

        # Pill host uses RTL so 'همه' anchors cleanly at the right edge!
        self._pills_host = QWidget(self._scroll)
        self._pills_host.setObjectName("cat_strip_host")
        self._pills_host.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._pills_lay = QHBoxLayout(self._pills_host)
        self._pills_lay.setContentsMargins(2, 3, 2, 3)
        self._pills_lay.setSpacing(5)
        self._scroll.setWidget(self._pills_host)

        self._scroll.horizontalScrollBar().valueChanged.connect(lambda _v: self._update_arrows_and_fade())
        self._scroll.horizontalScrollBar().rangeChanged.connect(self._on_range_changed)

        self._scroll_anim = QVariantAnimation(self)
        self._scroll_anim.setDuration(160)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll_anim.valueChanged.connect(lambda v: self._scroll.horizontalScrollBar().setValue(int(round(float(v)))))

        # Fade overlay + floating edge arrows positioned manually in resizeEvent
        self._overlay = _StripFadeOverlay(self)
        self._btn_left = QPushButton(self)
        self._btn_left.setObjectName("cat_strip_btn_left")
        self._btn_left.setFixedSize(24, 24)
        self._btn_left.setIconSize(QSize(12, 12))
        self._btn_left.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_left.setToolTip("مشاهده دسته‌های بیشتر")
        self._btn_left.clicked.connect(lambda: self._scroll_by(-140))

        self._btn_right = QPushButton(self)
        self._btn_right.setObjectName("cat_strip_btn_right")
        self._btn_right.setFixedSize(24, 24)
        self._btn_right.setIconSize(QSize(12, 12))
        self._btn_right.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_right.setToolTip("بازگشت به دسته‌های قبلی")
        self._btn_right.clicked.connect(lambda: self._scroll_by(140))

        self._overlay.raise_()
        self._btn_left.raise_()
        self._btn_right.raise_()

        self.apply_theme(self._tok)
        self.set_categories(list(FOOD_CATEGORIES))

    def active_category(self) -> str:
        return self._active_key

    def set_categories(self, categories: List[Dict[str, str]]) -> None:
        self._categories = list(categories or FOOD_CATEGORIES)
        if not any(c.get("key") == self._active_key for c in self._categories):
            self._active_key = str(self._categories[0]["key"]) if self._categories else "all"

        _clear_layout_immediate(self._pills_lay)
        self._buttons.clear()
        self._pills_lay.addStretch(1)
        for cat in self._categories:
            key = str(cat.get("key") or "")
            label = str(cat.get("label") or key)
            btn = QPushButton(label, self._pills_host)
            btn.setObjectName(f"cat_pill_{key}")
            btn.setFixedHeight(25)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _=False, k=key: self.set_active_category(k, emit_signal=True))
            self._buttons[key] = btn
            self._pills_lay.addWidget(btn)

        self._initialized_scroll = False
        self._user_scrolled = False
        self._refresh_pill_styles()
        QTimer.singleShot(0, self._scroll_to_rtl_start)

    def set_active_category(self, key: str, emit_signal: bool = False) -> None:
        k = str(key or "all")
        if k not in self._buttons and self._categories:
            k = str(self._categories[0]["key"])
        changed = (k != self._active_key)
        self._active_key = k
        self._refresh_pill_styles()
        if emit_signal and changed:
            self.category_selected.emit(k)
        elif emit_signal:
            self.category_selected.emit(k)

    def _scroll_to_rtl_start(self) -> None:
        hsb = self._scroll.horizontalScrollBar()
        if hsb.maximum() > hsb.minimum():
            hsb.setValue(hsb.maximum())
            self._initialized_scroll = True
        self._update_arrows_and_fade()

    def _on_range_changed(self, min_v: int, max_v: int) -> None:
        if max_v <= min_v:
            # Qt may temporarily reset range to 0..0 during show/layout; re-pin once restored.
            self._initialized_scroll = False
        elif not self._initialized_scroll or not self._user_scrolled:
            self._scroll.horizontalScrollBar().setValue(max_v)
            self._initialized_scroll = True
        self._update_arrows_and_fade()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._user_scrolled:
            QTimer.singleShot(0, self._scroll_to_rtl_start)

    def _scroll_by(self, delta_px: int) -> None:
        self._user_scrolled = True
        hsb = self._scroll.horizontalScrollBar()
        start = hsb.value()
        end = max(hsb.minimum(), min(hsb.maximum(), start + int(delta_px)))
        if end == start:
            return
        self._scroll_anim.stop()
        self._scroll_anim.setStartValue(float(start))
        self._scroll_anim.setEndValue(float(end))
        self._scroll_anim.start()

    def eventFilter(self, obj, event):
        scroll = getattr(self, "_scroll", None)
        if scroll is not None and event is not None and event.type() == QEvent.Type.Wheel:
            try:
                if obj is scroll.viewport():
                    hsb = scroll.horizontalScrollBar()
                    if hsb.maximum() > hsb.minimum():
                        dx = event.angleDelta().x()
                        dy = event.angleDelta().y()
                        delta = dx if abs(dx) > abs(dy) else dy
                        if delta != 0:
                            self._scroll_by(-int(delta * 0.9))
                            event.accept()
                            return True
            except RuntimeError:
                return False
        return super().eventFilter(obj, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        w = max(1, self.width())
        h = max(1, self.height())
        self._scroll.setGeometry(0, 0, w, h)
        self._overlay.setGeometry(0, 0, w, h)
        self._btn_left.move(0, (h - self._btn_left.height()) // 2)
        self._btn_right.move(max(0, w - self._btn_right.width()), (h - self._btn_right.height()) // 2)
        self._overlay.raise_()
        self._btn_left.raise_()
        self._btn_right.raise_()
        if not self._initialized_scroll or not self._user_scrolled:
            self._scroll_to_rtl_start()
        else:
            self._update_arrows_and_fade()

    def _update_arrows_and_fade(self) -> None:
        tok = self._tok or get_studio_tokens()
        hsb = self._scroll.horizontalScrollBar()
        has_overflow = hsb.maximum() > hsb.minimum() + 1
        can_left = has_overflow and (hsb.value() > hsb.minimum() + 1)
        can_right = has_overflow and (hsb.value() < hsb.maximum() - 1)
        self._btn_left.setVisible(can_left)
        self._btn_right.setVisible(can_right)
        self._overlay.configure(_qcolor(str(tok["surface"])), can_left, can_right)

    def _refresh_pill_styles(self) -> None:
        tok = self._tok or get_studio_tokens()
        for key, btn in self._buttons.items():
            if key == self._active_key:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {tok["accent"]};
                        color: {tok["accent_fg"]};
                        border: 1px solid {tok["accent"]};
                        border-radius: 12px;
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 10px;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {tok["surface2"]};
                        color: {tok["text_soft"]};
                        border: 1px solid {tok["border"]};
                        border-radius: 12px;
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 10px;
                    }}
                    QPushButton:hover {{
                        border-color: {tok["accent_bd"]};
                        color: {tok["text"]};
                    }}
                """)

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok
        self._scroll.setStyleSheet("QScrollArea#cat_strip_scroll { background: transparent; border: none; }")
        self._pills_host.setStyleSheet("QWidget#cat_strip_host { background: transparent; }")

        arrow_qss = f"""
            QPushButton {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border_strong"]};
                border-radius: 12px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background-color: {tok["surface3"]};
                border-color: {tok["accent_bd"]};
            }}
        """
        self._btn_left.setStyleSheet(arrow_qss)
        self._btn_right.setStyleSheet(arrow_qss)
        self._btn_left.setIcon(_make_vector_icon(_draw_chevron_left, 12, str(tok["text"])))
        self._btn_right.setIcon(_make_vector_icon(_draw_chevron_right, 12, str(tok["text"])))

        self._refresh_pill_styles()
        self._update_arrows_and_fade()


# =========================================================================
# 4. QuickFoodLibraryRail (Rings + Virtualized Food Bank w/ Multi-Select)
# =========================================================================

class _FoodLibraryModel(QAbstractListModel):
    """Lightweight model backing the virtualized QuickFoodLibraryRail QListView."""

    ROLE_DATA = Qt.ItemDataRole.UserRole + 1
    ROLE_QUEUE_ORDER = Qt.ItemDataRole.UserRole + 2
    ROLE_FLASHING = Qt.ItemDataRole.UserRole + 3
    ROLE_BADGES = Qt.ItemDataRole.UserRole + 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: List[dict] = []
        self._id_to_row: Dict[int, int] = {}
        self._queue_map: Dict[int, int] = {}
        self._flashing_ids: set[int] = set()
        self._health_alerts: List[dict] = []
        self._badge_cache: Dict[int, List[Dict[str, str]]] = {}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._items):
            return None
        food = self._items[row]
        fid = int(food["id"])
        if role == self.ROLE_DATA:
            return food
        if role == self.ROLE_QUEUE_ORDER:
            return self._queue_map.get(fid, 0)
        if role == self.ROLE_FLASHING:
            return fid in self._flashing_ids
        if role == self.ROLE_BADGES:
            return self._badge_cache.get(fid, [])
        if role == Qt.ItemDataRole.DisplayRole:
            return food.get("name_fa", "")
        return None

    def set_items(self, items: List[dict], queue_ids: List[int], health_alerts: List[dict]) -> None:
        self.beginResetModel()
        self._items = list(items or [])
        self._health_alerts = list(health_alerts or [])
        self._id_to_row = {int(f["id"]): idx for idx, f in enumerate(self._items)}
        self._queue_map = {int(qid): idx + 1 for idx, qid in enumerate(queue_ids or [])}
        self._badge_cache = {
            int(f["id"]): (get_food_health_badges(f, self._health_alerts) or []) if self._health_alerts else []
            for f in self._items
        }
        self.endResetModel()

    def update_queue(self, queue_ids: List[int]) -> None:
        old_map = self._queue_map
        new_map = {int(qid): idx + 1 for idx, qid in enumerate(queue_ids or [])}
        changed_ids = {fid for fid in (old_map.keys() | new_map.keys()) if old_map.get(fid, 0) != new_map.get(fid, 0)}
        self._queue_map = new_map
        for fid in changed_ids:
            row = self._id_to_row.get(fid)
            if row is not None:
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [self.ROLE_QUEUE_ORDER])

    def update_health_alerts(self, alerts: List[dict]) -> None:
        self._health_alerts = list(alerts or [])
        self._badge_cache = {
            int(f["id"]): (get_food_health_badges(f, self._health_alerts) or []) if self._health_alerts else []
            for f in self._items
        }
        if self._items:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._items) - 1, 0), [self.ROLE_BADGES])

    def set_flashing(self, food_id: int, flashing: bool) -> None:
        fid = int(food_id)
        had = fid in self._flashing_ids
        if flashing:
            self._flashing_ids.add(fid)
        else:
            self._flashing_ids.discard(fid)
        if had != bool(flashing):
            row = self._id_to_row.get(fid)
            if row is not None:
                idx = self.index(row, 0)
                self.dataChanged.emit(idx, idx, [self.ROLE_FLASHING])


def _format_food_card_title(name_raw: str, unit_short: str) -> str:
    """Formats food name + unit for library cards without ever producing nested parens."""
    n = str(name_raw or "").strip()
    u = str(unit_short or "").strip()
    if not u:
        return n
    if "(" in u or ")" in u or "(" in n or ")" in n:
        return f"{n} · {u}"
    return f"{n} ({u})"


class _FoodLibraryDelegate(QStyledItemDelegate):
    """Paints crisp virtualized food cards with health badges, macro pills, checkbox, and '+' button."""

    ROW_HEIGHT = 58
    CARD_GAP = 5

    def __init__(self, list_view: "_VirtualizedFoodListView"):
        super().__init__(list_view)
        self._list_view = list_view

        self._font_name = QFont("Vazirmatn")
        self._font_name.setPixelSize(11)
        self._font_name.setBold(True)

        self._font_meta = QFont("Vazirmatn")
        self._font_meta.setPixelSize(10)

        self._font_kcal = QFont("Vazirmatn")
        self._font_kcal.setPixelSize(10)
        self._font_kcal.setBold(True)

        self._font_badge = QFont("Vazirmatn")
        self._font_badge.setPixelSize(9)
        self._font_badge.setBold(True)

        self._font_order = QFont("Vazirmatn")
        self._font_order.setPixelSize(10)
        self._font_order.setBold(True)

        self._fm_name = QFontMetrics(self._font_name)
        self._fm_meta = QFontMetrics(self._font_meta)
        self._fm_kcal = QFontMetrics(self._font_kcal)
        self._fm_badge = QFontMetrics(self._font_badge)

        self._rtl_opt = QTextOption(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self._rtl_opt.setTextDirection(Qt.LayoutDirection.RightToLeft)
        self._rtl_opt.setWrapMode(QTextOption.WrapMode.NoWrap)

        self._ltr_opt = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self._ltr_opt.setTextDirection(Qt.LayoutDirection.LeftToRight)
        self._ltr_opt.setWrapMode(QTextOption.WrapMode.NoWrap)

    def sizeHint(self, _option, _index: QModelIndex) -> QSize:
        return QSize(0, self.ROW_HEIGHT)

    @classmethod
    def _card_rect(cls, item_rect: QRect) -> QRect:
        return QRect(
            item_rect.left() + 6,
            item_rect.top() + 1,
            max(40, item_rect.width() - 8),
            max(28, item_rect.height() - cls.CARD_GAP - 1),
        )

    @classmethod
    def check_rect(cls, item_rect: QRect) -> QRect:
        cr = cls._card_rect(item_rect)
        sz = 20
        return QRect(cr.right() - 7 - sz + 1, cr.top() + (cr.height() - sz) // 2, sz, sz)

    @classmethod
    def add_rect(cls, item_rect: QRect) -> QRect:
        cr = cls._card_rect(item_rect)
        sz = 28
        return QRect(cr.left() + 7, cr.top() + (cr.height() - sz) // 2, sz, sz)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        food = index.data(_FoodLibraryModel.ROLE_DATA)
        if not food:
            return
        row = index.row()
        queue_order = int(index.data(_FoodLibraryModel.ROLE_QUEUE_ORDER) or 0)
        flashing = bool(index.data(_FoodLibraryModel.ROLE_FLASHING))
        badges = index.data(_FoodLibraryModel.ROLE_BADGES) or []
        queued = queue_order > 0

        hover_row, hover_part = self._list_view.hover_state()
        is_hover = (hover_row == row)
        tok = self._list_view.tokens()
        mc = _macro_colors(tok)

        cr = QRectF(self._card_rect(option.rect))
        chk_r = QRectF(self.check_rect(option.rect))
        add_r = QRectF(self.add_rect(option.rect))

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        # Card surface
        if queued:
            bg = _qcolor(str(tok["accent_bg"]))
            bd = _qcolor(str(tok["accent_bd"]))
        else:
            bg = _qcolor(str(tok["surface2"]))
            bd = _qcolor(str(tok["border_strong"] if is_hover else tok["border"]))
        painter.setBrush(bg)
        painter.setPen(QPen(bd, 1.0))
        painter.drawRoundedRect(cr.adjusted(0.5, 0.5, -0.5, -0.5), 8.0, 8.0)

        # Right ordered multi-select checkbox
        if queued:
            painter.setBrush(_qcolor(str(tok["accent"])))
            painter.setPen(QPen(_qcolor(str(tok["accent"])), 1.4))
            painter.drawRoundedRect(chk_r.adjusted(0.7, 0.7, -0.7, -0.7), 5.0, 5.0)
            painter.setFont(self._font_order)
            painter.setPen(_qcolor(str(tok["accent_fg"])))
            painter.drawText(chk_r, int(Qt.AlignmentFlag.AlignCenter), str(queue_order))
        else:
            c_bd = tok["accent"] if (is_hover and hover_part == "check") else tok["border_strong"]
            painter.setBrush(_qcolor(str(tok["surface"])))
            painter.setPen(QPen(_qcolor(str(c_bd)), 1.4))
            painter.drawRoundedRect(chk_r.adjusted(0.7, 0.7, -0.7, -0.7), 5.0, 5.0)

        # Left quick-add '+' button
        if flashing:
            painter.setBrush(_qcolor(str(tok["emerald"])))
            painter.setPen(QPen(_qcolor(str(tok["emerald"])), 1.0))
            painter.drawRoundedRect(add_r.adjusted(0.5, 0.5, -0.5, -0.5), 7.0, 7.0)
            pm = _make_vector_pixmap(_draw_check_mark, 13, "#FFFFFF")
        elif is_hover and hover_part == "add":
            painter.setBrush(_qcolor(str(tok["emerald"])))
            painter.setPen(QPen(_qcolor(str(tok["emerald"])), 1.0))
            painter.drawRoundedRect(add_r.adjusted(0.5, 0.5, -0.5, -0.5), 7.0, 7.0)
            pm = _make_vector_pixmap(_draw_plus, 13, "#FFFFFF")
        else:
            painter.setBrush(_qcolor(str(tok["emerald_bg"])))
            painter.setPen(QPen(_qcolor(str(tok["emerald_bd"])), 1.0))
            painter.drawRoundedRect(add_r.adjusted(0.5, 0.5, -0.5, -0.5), 7.0, 7.0)
            pm = _make_vector_pixmap(_draw_plus, 13, str(tok["emerald"]))
        painter.drawPixmap(
            QRectF(add_r.center().x() - 6.5, add_r.center().y() - 6.5, 13.0, 13.0),
            pm,
            QRectF(0.0, 0.0, float(pm.width()), float(pm.height())),
        )

        # Content region
        text_left = add_r.right() + 7.0
        text_right = chk_r.left() - 7.0
        text_w = max(24.0, text_right - text_left)

        # Line 1: Food name (right) + up to 1 health badge (left side of line 1)
        badge_total_w = 0.0
        draw_badges = []
        for b in badges[:2]:
            bt = str(b.get("text") or "").strip()
            if not bt:
                continue
            bw = float(self._fm_badge.horizontalAdvance(bt) + 10)
            if badge_total_w + bw + 4.0 <= text_w * 0.48:
                draw_badges.append((bt, str(b.get("kind") or "safe"), bw))
                badge_total_w += bw + 4.0

        bx_cursor = text_left
        for bt, bkind, bw in draw_badges:
            if bkind == "danger":
                bbg, bbd, bfg = tok["rose_bg"], tok["rose_bd"], tok["rose"]
            elif bkind == "warn":
                bbg, bbd, bfg = tok["amber_bg"], tok["amber_bd"], tok["amber"]
            else:
                bbg, bbd, bfg = tok["emerald_bg"], tok["emerald_bd"], tok["emerald"]
            br = QRectF(bx_cursor, cr.top() + 8.5, bw, 15.0)
            painter.setBrush(_qcolor(str(bbg)))
            painter.setPen(QPen(_qcolor(str(bbd)), 1.0))
            painter.drawRoundedRect(br, 6.0, 6.0)
            painter.setFont(self._font_badge)
            painter.setPen(_qcolor(str(bfg)))
            painter.drawText(br, int(Qt.AlignmentFlag.AlignCenter), bt)
            bx_cursor += bw + 4.0

        name_w = max(20.0, text_w - badge_total_w)
        name_raw = str(food.get("name_fa") or "")
        unit_short = str(food.get("unit") or "").strip()
        full_title = _format_food_card_title(name_raw, unit_short)
        painter.setFont(self._font_name)
        painter.setPen(_qcolor(str(tok["text"])))
        name_elided = self._fm_name.elidedText(full_title, Qt.TextElideMode.ElideRight, int(name_w))
        painter.drawText(QRectF(text_right - name_w, cr.top() + 7.0, name_w, 18.0), name_elided, self._rtl_opt)

        # Line 2: Amber kcal (left) + P / C / F mini readouts (right)
        cal_txt = f"{_fmt_int(food.get('calories', 0))} kcal"
        painter.setFont(self._font_kcal)
        cal_w = float(self._fm_kcal.horizontalAdvance(cal_txt) + 2)
        painter.setPen(_qcolor(mc["kcal"]["fg"]))
        painter.drawText(QRectF(text_left, cr.top() + 29.0, cal_w + 4.0, 16.0), cal_txt, self._ltr_opt)

        macros_txt = f"P:{_fmt_num(food.get('protein_g', 0))}  C:{_fmt_num(food.get('carbs_g', 0))}  F:{_fmt_num(food.get('fat_g', 0))}"
        painter.setFont(self._font_meta)
        painter.setPen(_qcolor(str(tok["muted"])))
        m_avail = max(20.0, text_w - cal_w - 8.0)
        m_w = min(m_avail, float(self._fm_meta.horizontalAdvance(macros_txt) + 4))
        painter.drawText(QRectF(text_right - m_w, cr.top() + 29.0, m_w, 16.0), macros_txt, self._ltr_opt)

        painter.restore()

    def helpEvent(self, event, view, option, index: QModelIndex) -> bool:
        if event is not None and event.type() == QEvent.Type.ToolTip and index.isValid():
            food = index.data(_FoodLibraryModel.ROLE_DATA)
            if food:
                pos = event.pos()
                if self.check_rect(option.rect).contains(pos):
                    QToolTip.showText(event.globalPos(), "افزودن به صف انتخاب چندتایی", view)
                    return True
                if self.add_rect(option.rect).contains(pos):
                    QToolTip.showText(event.globalPos(), "افزودن سریع این ماده غذایی به وعده فعال", view)
                    return True
                tip = (
                    f"{food.get('name_fa', '')}\n"
                    f"واحد: {food.get('unit', '')} • "
                    f"{_fmt_int(food.get('calories', 0))} kcal "
                    f"(P:{_fmt_num(food.get('protein_g', 0))} C:{_fmt_num(food.get('carbs_g', 0))} F:{_fmt_num(food.get('fat_g', 0))})"
                )
                QToolTip.showText(event.globalPos(), tip, view)
                return True
        return super().helpEvent(event, view, option, index)


class _VirtualizedFoodListView(QListView):
    """High-speed virtualized QListView supporting single '+' click and persistent multi-select."""

    queue_toggled = pyqtSignal(int)
    add_clicked = pyqtSignal(dict)

    def __init__(self, model: _FoodLibraryModel, parent=None):
        super().__init__(parent)
        self.setObjectName("food_lib_virtual_list")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setModel(model)
        self._model = model
        self._tok = get_studio_tokens()
        self._delegate = _FoodLibraryDelegate(self)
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

        self._hover_row = -1
        self._hover_part = ""
        self._flash_until: Dict[int, int] = {}
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._cleanup_flashes)

    def tokens(self) -> Dict[str, object]:
        return self._tok

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        self._tok = tokens if tokens is not None else get_studio_tokens()
        self.setStyleSheet(f"""
            QListView#food_lib_virtual_list {{
                background: transparent;
                border: none;
            }}
            {_slim_scrollbar_qss(self._tok)}
        """)
        self.viewport().update()

    def hover_state(self) -> Tuple[int, str]:
        return (self._hover_row, self._hover_part)

    def _hit_part(self, index: QModelIndex, pos: QPoint) -> str:
        rect = self.visualRect(index)
        if self._delegate.add_rect(rect).contains(pos):
            return "add"
        if self._delegate.check_rect(rect).contains(pos):
            return "check"
        return "card"

    def _update_hover(self, row: int, part: str) -> None:
        if row == self._hover_row and part == self._hover_part:
            return
        old_row = self._hover_row
        self._hover_row = row
        self._hover_part = part
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if row >= 0 else Qt.CursorShape.ArrowCursor)
        if old_row >= 0:
            self.viewport().update(self.visualRect(self._model.index(old_row, 0)))
        if row >= 0 and row != old_row:
            self.viewport().update(self.visualRect(self._model.index(row, 0)))

    def mouseMoveEvent(self, event) -> None:
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        if idx.isValid():
            self._update_hover(idx.row(), self._hit_part(idx, pos))
        else:
            self._update_hover(-1, "")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._update_hover(-1, "")
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            idx = self.indexAt(pos)
            if idx.isValid():
                food = idx.data(_FoodLibraryModel.ROLE_DATA)
                if food:
                    part = self._hit_part(idx, pos)
                    fid = int(food["id"])
                    if part == "add":
                        self.trigger_flash(fid)
                        self.add_clicked.emit(dict(food))
                    else:
                        # Clicking card body or checkbox toggles persistent multi-select queue
                        self.queue_toggled.emit(fid)
                    event.accept()
                    return
        super().mouseReleaseEvent(event)

    def trigger_flash(self, food_id: int, duration_ms: int = 650) -> None:
        fid = int(food_id)
        now_ms = int(time.monotonic() * 1000)
        self._flash_until[fid] = now_ms + int(duration_ms)
        self._model.set_flashing(fid, True)
        self._schedule_cleanup(now_ms)

    def _schedule_cleanup(self, now_ms: int) -> None:
        if not self._flash_until:
            self._flash_timer.stop()
            return
        self._flash_timer.start(max(16, min(self._flash_until.values()) - now_ms))

    def _cleanup_flashes(self) -> None:
        now_ms = int(time.monotonic() * 1000)
        expired = [fid for fid, until in self._flash_until.items() if until <= now_ms]
        for fid in expired:
            self._flash_until.pop(fid, None)
            self._model.set_flashing(fid, False)
        self._schedule_cleanup(now_ms)


class NutritionRailModeSwitcher(QFrame):
    """Animated dual-tab switcher at top of the Nutrition side rail ('بانک مواد غذایی' | 'تحلیل ماکروها')."""

    mode_changed = pyqtSignal(str)  # "food" | "rings"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("nutrition_rail_mode_switcher")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

        self._tok = get_studio_tokens()
        self._mode = "food"
        self._thumb_pos = 0.0  # 0.0 = food (right ~52% in RTL), 1.0 = rings (left ~48% in RTL)
        self._hover_side: Optional[str] = None
        self._food_count = 0
        self._kcal_pct = 0

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_tick)

        ThemeManager.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _key: str) -> None:
        try:
            self._tok = get_studio_tokens()
            self.update()
        except RuntimeError:
            pass

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        self._tok = tokens if tokens is not None else get_studio_tokens()
        self.update()

    @property
    def current_mode(self) -> str:
        return self._mode

    def set_counts(self, food_count: int, pct: int) -> None:
        self._food_count = max(0, int(food_count))
        self._kcal_pct = max(0, int(round(float(pct))))
        self.update()

    def set_mode(self, mode: str, animate: bool = True, emit_signal: bool = False) -> None:
        target = "rings" if mode == "rings" else "food"
        changed = target != self._mode
        self._mode = target
        end_pos = 1.0 if target == "rings" else 0.0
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

    def _on_anim_tick(self, val) -> None:
        self._thumb_pos = float(val)
        self.update()

    def _food_rect(self) -> QRectF:
        pad = 3.0
        w = max(40.0, self.width() - pad * 2.0)
        half = w * 0.52
        return QRectF(pad + (w - half), pad, half, self.height() - pad * 2.0)

    def _rings_rect(self) -> QRectF:
        pad = 3.0
        w = max(40.0, self.width() - pad * 2.0)
        half = w * 0.48
        return QRectF(pad, pad, half, self.height() - pad * 2.0)

    def _side_at_x(self, x: float) -> str:
        return "food" if x >= self._rings_rect().right() else "rings"

    def mouseMoveEvent(self, event) -> None:
        side = self._side_at_x(event.position().x())
        if side != self._hover_side:
            self._hover_side = side
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover_side = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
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
        bw = max(26.0, fm_c.horizontalAdvance(badge) + 14.0)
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

    def paintEvent(self, _event) -> None:
        tok = self._tok or get_studio_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        outer = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setBrush(QColor(str(tok["surface2"])))
        p.setPen(QPen(QColor(str(tok["border"])), 1.0))
        p.drawRoundedRect(outer, 10.0, 10.0)

        r_food = self._food_rect()
        r_rings = self._rings_rect()
        t = self._thumb_pos
        thumb = QRectF(
            r_food.x() + (r_rings.x() - r_food.x()) * t,
            r_food.y(),
            r_food.width() + (r_rings.width() - r_food.width()) * t,
            r_food.height(),
        )

        if self._hover_side == "food" and self._mode != "food":
            p.setBrush(QColor(str(tok["surface3"])))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r_food, 7.0, 7.0)
        elif self._hover_side == "rings" and self._mode != "rings":
            p.setBrush(QColor(str(tok["surface3"])))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(r_rings, 7.0, 7.0)

        p.setBrush(QColor(str(tok["accent"])))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(thumb, 7.0, 7.0)

        food_badge = to_fa_digits(self._food_count)
        rings_badge = f"\u2066{self._kcal_pct}%\u2069"
        self._draw_tab_content(p, r_food, "بانک مواد غذایی", food_badge, self._thumb_pos < 0.5, tok)
        self._draw_tab_content(p, r_rings, "تحلیل ماکروها", rings_badge, self._thumb_pos >= 0.5, tok)
        p.end()


class _SlidingStackOverlay(QWidget):
    """Lightweight pixmap slide + crossfade overlay for QStackedWidget (no QGraphicsEffect)."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hide()

        self._old_pm: Optional[QPixmap] = None
        self._new_pm: Optional[QPixmap] = None
        self._direction = -1  # -1 = slide left (food -> rings), +1 = slide right (rings -> food)
        self._progress = 0.0
        self._bg_color = QColor("#111827")

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_tick)
        self._anim.finished.connect(self._on_finished)

    def _on_tick(self, val) -> None:
        try:
            self._progress = max(0.0, min(1.0, float(val)))
            self.update()
        except RuntimeError:
            pass

    def _on_finished(self) -> None:
        self.cancel()

    def start(self, old_pm: QPixmap, new_pm: QPixmap, direction: int, bg_color: Optional[QColor] = None) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self._anim.stop()
        self._old_pm = old_pm
        self._new_pm = new_pm
        self._direction = -1 if direction < 0 else 1
        self._progress = 0.0
        if bg_color is not None:
            self._bg_color = QColor(bg_color)
        self.setGeometry(parent.rect())
        self.show()
        self.raise_()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def cancel(self) -> None:
        try:
            self._anim.stop()
            self._old_pm = None
            self._new_pm = None
            self._progress = 0.0
            self.hide()
        except RuntimeError:
            pass

    def paintEvent(self, _event) -> None:
        if self._old_pm is None and self._new_pm is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), self._bg_color)

        t = self._progress
        slide_px = min(44.0, float(max(1, self.width())) * 0.14)

        if self._old_pm is not None and not self._old_pm.isNull():
            ox = self._direction * slide_px * t
            p.setOpacity(max(0.0, 1.0 - t))
            p.drawPixmap(QPointF(ox, 0.0), self._old_pm)

        if self._new_pm is not None and not self._new_pm.isNull():
            nx = -self._direction * slide_px * (1.0 - t)
            p.setOpacity(min(1.0, t))
            p.drawPixmap(QPointF(nx, 0.0), self._new_pm)

        p.end()


class QuickFoodLibraryRail(QFrame):
    """Fixed 340px 2-tab animated side rail housing Virtualized Food Bank + Calorie Rings."""

    food_add_requested = pyqtSignal(dict)
    batch_add_requested = pyqtSignal(list)
    custom_food_requested = pyqtSignal()
    rail_mode_changed = pyqtSignal(str)  # "food" | "rings"

    # Forwarded rings card signals
    tdee_adjusted = pyqtSignal(int)
    tdee_edited = pyqtSignal(str)
    apply_target_to_tdee_clicked = pyqtSignal()
    target_macro_edited = pyqtSignal(str, str)
    factor_macro_edited = pyqtSignal(str, str)
    suggestion_requested = pyqtSignal(str, object)
    rings_collapsed_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("quick_food_library_rail")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedWidth(340)

        self._tok = get_studio_tokens()
        self._all_foods: List[dict] = []
        self._food_by_id: Dict[int, dict] = {}
        self._health_alerts: List[dict] = []
        self._selected_queue: List[int] = []
        self._active_meal_label = "صبحانه"
        self._filtered_count = 0

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(70)
        self._search_timer.timeout.connect(self._rebuild_filtered_list)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # ---- Top: Animated 2-Tab Rail Switcher ----
        self.rail_switcher = NutritionRailModeSwitcher(self)
        self.rail_switcher.mode_changed.connect(
            lambda m: self.set_rail_mode(m, animate=True, emit_signal=True)
        )
        root.addWidget(self.rail_switcher)

        # Kept hidden for backward compatibility with callers referencing rail._divider
        self._divider = QFrame(self)
        self._divider.setFixedHeight(1)
        self._divider.hide()

        # ---- Body: Animated QStackedWidget ----
        self.rail_stack = QStackedWidget(self)
        self.rail_stack.setObjectName("nutrition_rail_stack")
        root.addWidget(self.rail_stack, 1)
        self._slide_overlay = _SlidingStackOverlay(self.rail_stack)

        # ---- Page 0: Full-Height Quick Food Bank Card ----
        self.food_bank_card = QFrame(self.rail_stack)
        self.food_bank_card.setObjectName("quick_food_bank_card")
        fb = QVBoxLayout(self.food_bank_card)
        fb.setContentsMargins(10, 9, 10, 9)
        fb.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(5)
        self._lbl_bank_icon = QLabel(self.food_bank_card)
        self._lbl_bank_icon.setFixedSize(14, 14)
        self._lbl_bank_title = QLabel("انتخاب سریع مواد غذایی", self.food_bank_card)
        self._lbl_total_count = QLabel(_ltr("0 ماده"), self.food_bank_card)
        self._lbl_total_count.hide()
        self._lbl_active_meal = QLabel(f"افزودن به: {self._active_meal_label}", self.food_bank_card)
        self._lbl_active_meal.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        hdr.addWidget(self._lbl_bank_icon)
        hdr.addWidget(self._lbl_bank_title)
        hdr.addStretch(1)
        hdr.addWidget(self._lbl_active_meal)
        fb.addLayout(hdr)

        self.txt_search = QLineEdit(self.food_bank_card)
        self.txt_search.setObjectName("food_lib_search_input")
        self.txt_search.setFixedHeight(30)
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setPlaceholderText("جستجو در مواد غذایی")
        self._search_action = self.txt_search.addAction(
            _make_vector_icon(_draw_search, 13, str(self._tok["muted"])),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.txt_search.textChanged.connect(lambda _t: self._search_timer.start())
        fb.addWidget(self.txt_search)

        self.category_strip = ScalableCategoryStripWidget(self.food_bank_card)
        self.category_strip.category_selected.connect(lambda _k: self._rebuild_filtered_list())
        fb.addWidget(self.category_strip)

        # Virtualized list stack
        self._list_stack = QStackedWidget(self.food_bank_card)
        self.food_model = _FoodLibraryModel(self._list_stack)
        self.food_list_view = _VirtualizedFoodListView(self.food_model, self._list_stack)
        self.food_list_view.queue_toggled.connect(self._toggle_queue_id)
        self.food_list_view.add_clicked.connect(self.food_add_requested.emit)
        self._list_stack.addWidget(self.food_list_view)

        empty_w = QWidget(self._list_stack)
        ew_lay = QVBoxLayout(empty_w)
        ew_lay.setContentsMargins(8, 18, 8, 18)
        ew_lay.setSpacing(8)
        self._lbl_empty = QLabel("ماده غذایی با این فیلتر پیدا نشد", empty_w)
        self._lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._btn_empty_custom = QPushButton("افزودن غذای سفارشی", empty_w)
        self._btn_empty_custom.setFixedHeight(28)
        self._btn_empty_custom.setIconSize(QSize(12, 12))
        self._btn_empty_custom.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_empty_custom.clicked.connect(self.custom_food_requested.emit)
        ew_lay.addWidget(self._lbl_empty)
        ew_lay.addWidget(self._btn_empty_custom, 0, Qt.AlignmentFlag.AlignHCenter)
        ew_lay.addStretch(1)
        self._list_stack.addWidget(empty_w)
        fb.addWidget(self._list_stack, 1)

        # Contextual Multi-Select Batch-Add Bar
        self.batch_bar = QFrame(self.food_bank_card)
        self.batch_bar.setObjectName("food_batch_add_bar")
        bb_lay = QHBoxLayout(self.batch_bar)
        bb_lay.setContentsMargins(4, 4, 4, 4)
        bb_lay.setSpacing(5)
        self.btn_batch_add = QPushButton("افزودن موارد انتخابی", self.batch_bar)
        self.btn_batch_add.setObjectName("btn_food_batch_add")
        self.btn_batch_add.setFixedHeight(28)
        self.btn_batch_add.setIconSize(QSize(12, 12))
        self.btn_batch_add.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_batch_add.clicked.connect(self._on_batch_add)

        self.btn_batch_clear = QPushButton("پاک کردن", self.batch_bar)
        self.btn_batch_clear.setObjectName("btn_food_batch_clear")
        self.btn_batch_clear.setFixedHeight(28)
        self.btn_batch_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_batch_clear.clicked.connect(self.clear_selection)

        bb_lay.addWidget(self.btn_batch_add, 1)
        bb_lay.addWidget(self.btn_batch_clear)
        self.batch_bar.hide()
        fb.addWidget(self.batch_bar)

        # Footer hint + custom food button
        self._lbl_shown_count = QLabel(_ltr("نمایش 0 از 0 ماده"), self.food_bank_card)
        self._lbl_shown_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_shown_count.setContentsMargins(0, 3, 0, 0)
        fb.addWidget(self._lbl_shown_count)

        self.btn_custom_food = QPushButton("غذای سفارشی", self.food_bank_card)
        self.btn_custom_food.setObjectName("btn_custom_food")
        self.btn_custom_food.setFixedHeight(30)
        self.btn_custom_food.setIconSize(QSize(12, 12))
        self.btn_custom_food.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_custom_food.clicked.connect(self.custom_food_requested.emit)
        fb.addWidget(self.btn_custom_food)

        self.rail_stack.addWidget(self.food_bank_card)

        # ---- Page 1: Scrollable Calorie Rings Card ----
        self._rings_scroll = QScrollArea(self.rail_stack)
        self._rings_scroll.setObjectName("nutrition_rings_scroll")
        self._rings_scroll.setWidgetResizable(True)
        self._rings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._rings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._rings_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._rings_scroll.viewport().setStyleSheet("background: transparent;")

        self.rings_card = CollapsibleMacroRingsCard(self._rings_scroll)
        self.rings_card.tdee_adjusted.connect(self.tdee_adjusted.emit)
        self.rings_card.tdee_edited.connect(self.tdee_edited.emit)
        self.rings_card.apply_target_to_tdee_clicked.connect(self.apply_target_to_tdee_clicked.emit)
        self.rings_card.target_macro_edited.connect(self.target_macro_edited.emit)
        self.rings_card.factor_macro_edited.connect(self.factor_macro_edited.emit)
        self.rings_card.suggestion_requested.connect(self.suggestion_requested.emit)
        self.rings_card.collapsed_changed.connect(self.rings_collapsed_changed.emit)
        self._rings_scroll.setWidget(self.rings_card)

        self.rail_stack.addWidget(self._rings_scroll)
        self.rail_stack.setCurrentIndex(0)

        self.apply_theme(self._tok)

    @property
    def current_rail_mode(self) -> str:
        return "rings" if self.rail_stack.currentIndex() == 1 else "food"

    def set_rail_mode(self, mode: str, animate: bool = True, emit_signal: bool = False) -> None:
        target = "rings" if mode == "rings" else "food"
        new_idx = 1 if target == "rings" else 0
        old_idx = self.rail_stack.currentIndex()

        self.rail_switcher.set_mode(target, animate=animate, emit_signal=False)
        if new_idx != old_idx:
            if animate and self.isVisible() and self.rail_stack.width() > 40:
                old_w = self.rail_stack.currentWidget()
                old_pm = old_w.grab() if old_w is not None else QPixmap()
                self.rail_stack.setCurrentIndex(new_idx)
                new_w = self.rail_stack.currentWidget()
                if new_w is not None:
                    new_w.resize(self.rail_stack.size())
                    new_pm = new_w.grab()
                else:
                    new_pm = QPixmap()
                direction = -1 if new_idx == 1 else 1
                tok = self._tok or get_studio_tokens()
                self._slide_overlay.start(old_pm, new_pm, direction=direction, bg_color=_qcolor(str(tok["bg"])))
            else:
                self._slide_overlay.cancel()
                self.rail_stack.setCurrentIndex(new_idx)
            if emit_signal:
                self.rail_mode_changed.emit(target)

    def update_switcher_counts(self, food_count: int, pct: int) -> None:
        self.rail_switcher.set_counts(food_count, pct)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if getattr(self, "_slide_overlay", None) is not None and self._slide_overlay.isVisible():
            self._slide_overlay.setGeometry(self.rail_stack.rect())

    def set_foods(self, foods: List[Any]) -> None:
        self._all_foods = [_food_to_dict(f) for f in (foods or []) if f is not None]
        self._food_by_id = {int(f["id"]): f for f in self._all_foods}
        self._selected_queue = [fid for fid in self._selected_queue if fid in self._food_by_id]
        cats = resolve_food_categories(self._all_foods)
        self.category_strip.set_categories(cats)
        self._lbl_total_count.setText(f"{len(self._all_foods)} ماده")
        self.rail_switcher.set_counts(len(self._all_foods), self.rail_switcher._kcal_pct)
        self._rebuild_filtered_list()
        self._sync_batch_bar()

    def set_health_alerts(self, alerts: Optional[List[dict]]) -> None:
        self._health_alerts = list(alerts or [])
        self.food_model.update_health_alerts(self._health_alerts)

    def set_active_meal_label(self, label: str) -> None:
        self._active_meal_label = str(label or "وعده فعال").strip()
        self._lbl_active_meal.setText(f"افزودن به: {self._active_meal_label}")
        self._sync_batch_bar()

    def clear_selection(self) -> None:
        self._selected_queue.clear()
        self.food_model.update_queue([])
        self._sync_batch_bar()

    def get_selected_foods(self) -> List[dict]:
        return [dict(self._food_by_id[fid]) for fid in self._selected_queue if fid in self._food_by_id]

    def _toggle_queue_id(self, food_id: int) -> None:
        fid = int(food_id)
        if fid in self._selected_queue:
            self._selected_queue.remove(fid)
        elif fid in self._food_by_id:
            self._selected_queue.append(fid)
        self.food_model.update_queue(self._selected_queue)
        self._sync_batch_bar()

    def _on_batch_add(self) -> None:
        selected = self.get_selected_foods()
        if selected:
            self.batch_add_requested.emit(selected)
            self.clear_selection()

    def _sync_batch_bar(self) -> None:
        cnt = len(self._selected_queue)
        if cnt > 0:
            self.btn_batch_add.setText(f"افزودن {cnt} مورد به {self._active_meal_label}")
            self.batch_bar.show()
        else:
            self.batch_bar.hide()

    def _rebuild_filtered_list(self) -> None:
        cat_key = self.category_strip.active_category()
        query = (self.txt_search.text() or "").strip().lower()
        filtered: List[dict] = []
        for f in self._all_foods:
            if cat_key and cat_key != "all":
                if str(f.get("category") or "other").lower() != cat_key.lower():
                    continue
            if query:
                name_l = str(f.get("name_fa") or "").lower()
                cat_l = str(FOOD_CATEGORY_LABEL_BY_KEY.get(str(f.get("category") or ""), "")).lower()
                if query not in name_l and query not in cat_l:
                    continue
            filtered.append(f)

        self._filtered_count = len(filtered)
        self.food_model.set_items(filtered, self._selected_queue, self._health_alerts)
        self._list_stack.setCurrentIndex(0 if filtered else 1)
        self._lbl_shown_count.setText(f"نمایش {len(filtered)} از {len(self._all_foods)} ماده")

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok

        self.setStyleSheet("QFrame#quick_food_library_rail { background: transparent; border: none; }")
        self._divider.setStyleSheet(f"background-color: {tok['border']}; border: none;")

        self.rail_switcher.apply_theme(tok)
        self._rings_scroll.setStyleSheet(f"""
            QScrollArea#nutrition_rings_scroll {{
                background: transparent;
                border: none;
            }}
            {_slim_scrollbar_qss(tok)}
        """)
        self._rings_scroll.viewport().setStyleSheet("background: transparent;")
        self.rings_card.apply_theme(tok)
        self.food_bank_card.setStyleSheet(f"""
            QFrame#quick_food_bank_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 12px;
            }}
        """)
        self._lbl_bank_icon.setPixmap(_make_vector_pixmap(_draw_utensils, 14, str(tok["emerald"])))
        self._lbl_bank_title.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self._lbl_total_count.setStyleSheet(f"""
            background-color: {tok["emerald_bg"]};
            color: {tok["emerald"]};
            border: 1px solid {tok["emerald_bd"]};
            border-radius: 9px;
            padding: 1px 6px;
            font-size: 9px;
            font-weight: bold;
        """)
        crimson_fg = str(tok["rose"]) if tok.get("is_dark") else str(tok["crimson"])
        self._lbl_active_meal.setStyleSheet(f"""
            background-color: {tok["crimson_bg"]};
            color: {crimson_fg};
            border: 1px solid {tok["crimson_bd"]};
            border-radius: 9px;
            padding: 1px 7px;
            font-size: 9px;
            font-weight: bold;
        """)
        self.txt_search.setStyleSheet(f"""
            QLineEdit#food_lib_search_input {{
                background-color: {tok["input_bg"]};
                color: {tok["text"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 8px;
                padding: 0px 8px;
                font-size: 11px;
            }}
            QLineEdit#food_lib_search_input:focus {{
                border-color: {tok["accent_bd"]};
            }}
        """)
        self._search_action.setIcon(_make_vector_icon(_draw_search, 13, str(tok["muted"])))

        self.category_strip.apply_theme(tok)
        self.food_list_view.apply_theme(tok)

        self._lbl_empty.setStyleSheet(f"color: {tok['muted']}; font-size: 11px; background: transparent; border: none;")
        self._btn_empty_custom.setIcon(_make_vector_icon(_draw_plus, 12, str(tok["text"])))
        self._btn_empty_custom.setStyleSheet(f"""
            QPushButton {{
                background-color: {tok["surface2"]};
                color: {tok["text"]};
                border: 1px solid {tok["border_strong"]};
                border-radius: 7px;
                padding: 0px 12px;
                font-size: 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                border-color: {tok["accent_bd"]};
                color: {tok["accent"]};
            }}
        """)

        self.batch_bar.setStyleSheet(f"""
            QFrame#food_batch_add_bar {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["emerald_bd"]};
                border-radius: 8px;
            }}
        """)
        self.btn_batch_add.setIcon(_make_vector_icon(_draw_plus, 12, "#FFFFFF"))
        self.btn_batch_add.setStyleSheet(f"""
            QPushButton#btn_food_batch_add {{
                background-color: {tok["emerald"]};
                color: #FFFFFF;
                border: 1px solid {tok["emerald"]};
                border-radius: 6px;
                font-size: 10px;
                font-weight: bold;
                padding: 0px 8px;
            }}
            QPushButton#btn_food_batch_add:hover {{
                background-color: {tok["accent"]};
                border-color: {tok["accent"]};
            }}
        """)
        self.btn_batch_clear.setStyleSheet(f"""
            QPushButton#btn_food_batch_clear {{
                background-color: {tok["surface"]};
                color: {tok["text_soft"]};
                border: 1px solid {tok["border"]};
                border-radius: 6px;
                font-size: 10px;
                font-weight: bold;
                padding: 0px 8px;
            }}
            QPushButton#btn_food_batch_clear:hover {{
                border-color: {tok["rose_bd"]};
                color: {tok["rose"]};
            }}
        """)
        self._lbl_shown_count.setStyleSheet(f"color: {tok['muted']}; font-size: 9px; background: transparent; border: none;")
        self.btn_custom_food.setIcon(_make_vector_icon(_draw_plus, 12, str(tok["text_soft"])))
        self.btn_custom_food.setStyleSheet(f"""
            QPushButton#btn_custom_food {{
                background-color: {tok["surface2"]};
                color: {tok["text"]};
                border: 1px solid {tok["border_strong"]};
                border-radius: 8px;
                font-size: 11px;
                font-weight: bold;
            }}
            QPushButton#btn_custom_food:hover {{
                border-color: {tok["accent_bd"]};
                background-color: {tok["accent_bg"]};
                color: {tok["accent"]};
            }}
        """)


# =========================================================================
# 5. NutritionTableHeader, NutritionFoodRowCard & MealPillTabBar
# =========================================================================

class NutritionTableHeader(QFrame):
    """Unified column header matching _NUTR_ROW_COLS pixel-for-pixel above NutritionFoodRowCard rows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("nutrition_table_header")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(32)

        self._tok = get_studio_tokens()
        self._labels: List[QLabel] = []

        lay = QHBoxLayout(self)
        # 19px side inset aligns exactly with rows_box (8px padding + 1px border) + row card (10px padding)
        lay.setContentsMargins(19, 0, 19, 0)
        lay.setSpacing(7)

        cols = (
            ("#", _NUTR_ROW_COLS["idx"], Qt.AlignmentFlag.AlignCenter, 0),
            ("نام ماده غذایی", 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter, 1),
            ("مقدار و واحد", _NUTR_ROW_COLS["qty"], Qt.AlignmentFlag.AlignCenter, 0),
            ("کالری", _NUTR_ROW_COLS["kcal"], Qt.AlignmentFlag.AlignCenter, 0),
            ("پروتئین", _NUTR_ROW_COLS["p"], Qt.AlignmentFlag.AlignCenter, 0),
            ("کربوهیدرات", _NUTR_ROW_COLS["c"], Qt.AlignmentFlag.AlignCenter, 0),
            ("چربی", _NUTR_ROW_COLS["f"], Qt.AlignmentFlag.AlignCenter, 0),
            ("حذف", _NUTR_ROW_COLS["del"], Qt.AlignmentFlag.AlignCenter, 0),
        )
        for text, width, align, stretch in cols:
            lbl = QLabel(text, self)
            lbl.setAlignment(align)
            if width > 0:
                lbl.setFixedWidth(width)
            self._labels.append(lbl)
            lay.addWidget(lbl, stretch)

        self.apply_theme(self._tok)

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok
        self.setStyleSheet(f"""
            QFrame#nutrition_table_header {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 9px;
            }}
        """)
        lbl_qss = f"color: {tok['muted']}; font-size: 10px; font-weight: bold; background: transparent; border: none;"
        for lbl in self._labels:
            lbl.setStyleSheet(lbl_qss)


class NutritionFoodRowCard(QFrame):
    """Single-line food item row with index, elided name, wheel-safe stepper, kcal, P/C/F pills, delete."""

    amount_changed = pyqtSignal(float)
    remove_clicked = pyqtSignal()
    row_selected = pyqtSignal()
    row_moved = pyqtSignal(int, int)

    def __init__(self, row_index: int, item_data: dict, food_lookup: Optional[Dict[int, Any]] = None, parent=None):
        super().__init__(parent)
        self.setObjectName("nutrition_food_row_card")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(44)
        self.setAcceptDrops(True)
        self.setToolTip("برای تغییر ترتیب، ردیف را بکشید و روی ردیف دیگر رها کنید")

        self._row_index = int(row_index)
        self._drag_start_pos: Optional[QPoint] = None
        self._drag_over: bool = False
        self._tok = get_studio_tokens()
        self._item_data = dict(item_data or {})
        self._food_lookup = food_lookup or {}
        self._unit = _resolve_item_unit(self._item_data, self._food_lookup)
        self._name = _resolve_item_name(self._item_data, self._food_lookup)
        self._base_grams = _unit_base_grams(self._unit)
        self._amount = parse_nutrition_amount(self._item_data.get("amount", _default_amount_for_food({"unit": self._unit})), default=1.0)
        self._item_data["amount"] = self._amount
        self._item_data.setdefault("unit", self._unit)
        self._wheel_filter = NoWheelEventFilter(self)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(7)

        self._lbl_idx = QLabel(str(row_index + 1), self)
        self._lbl_idx.setFixedSize(_NUTR_ROW_COLS["idx"], 24)
        self._lbl_idx.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._lbl_name = _ElidedLabel(self._name, self, Qt.TextElideMode.ElideRight)
        self._lbl_name.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        legacy_note = str(self._item_data.get("notes") or "").strip()
        qty_summary = format_amount_unit(self._amount, self._unit)
        tip = f"{self._name} ({qty_summary})\nیادداشت آیتم: {legacy_note}" if legacy_note else f"{self._name} ({qty_summary})"
        self._lbl_name.setToolTip(tip)

        # Compact wheel-safe stepper (- [amount] [unit] +)
        self._stepper = QFrame(self)
        self._stepper.setObjectName("food_row_stepper")
        self._stepper.setFixedSize(_NUTR_ROW_COLS["qty"], 28)
        self._stepper.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        st_lay = QHBoxLayout(self._stepper)
        st_lay.setContentsMargins(2, 1, 2, 1)
        st_lay.setSpacing(3)

        self.btn_minus = QPushButton(self._stepper)
        self.btn_minus.setObjectName("stepper_minus_btn")
        self.btn_minus.setFixedSize(24, 24)
        self.btn_minus.setIconSize(QSize(11, 11))
        self.btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_minus.clicked.connect(lambda: self._nudge_amount(-1))

        init_disp = (self._amount * self._base_grams) if self._base_grams is not None else self._amount
        self.txt_amount = QLineEdit(_fmt_num(init_disp), self._stepper)
        self.txt_amount.setObjectName("stepper_amount_input")
        self.txt_amount.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_amount.setFixedSize(50, 22)
        self.txt_amount.installEventFilter(self._wheel_filter)
        self.txt_amount.textEdited.connect(self._on_amount_text_edited)

        unit_lbl_txt = "گرم" if self._base_grams is not None else _short_unit_label(self._unit)
        self._lbl_unit = QLabel(unit_lbl_txt, self._stepper)
        self._lbl_unit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_unit.setMinimumWidth(26)
        self._lbl_unit.setToolTip(f"واحد پایه: {self._unit}" if self._base_grams is not None else self._unit)

        self.btn_plus = QPushButton(self._stepper)
        self.btn_plus.setObjectName("stepper_plus_btn")
        self.btn_plus.setFixedSize(24, 24)
        self.btn_plus.setIconSize(QSize(11, 11))
        self.btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_plus.clicked.connect(lambda: self._nudge_amount(1))

        st_lay.addWidget(self.btn_minus)
        st_lay.addWidget(self.txt_amount)
        st_lay.addWidget(self._lbl_unit, 1)
        st_lay.addWidget(self.btn_plus)

        # kcal & macro mini pills
        self._lbl_kcal = QLabel(_ltr("0 kcal"), self)
        self._lbl_kcal.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_kcal.setFixedSize(_NUTR_ROW_COLS["kcal"], 24)

        self._lbl_p = QLabel(_ltr("P:0"), self)
        self._lbl_c = QLabel(_ltr("C:0"), self)
        self._lbl_f = QLabel(_ltr("F:0"), self)
        for lbl, col_k in ((self._lbl_p, "p"), (self._lbl_c, "c"), (self._lbl_f, "f")):
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setFixedSize(_NUTR_ROW_COLS[col_k], 24)

        self.btn_remove = QPushButton(self)
        self.btn_remove.setObjectName("food_row_delete_btn")
        self.btn_remove.setFixedSize(_NUTR_ROW_COLS["del"], 28)
        self.btn_remove.setIconSize(QSize(13, 13))
        self.btn_remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove.setToolTip("حذف ماده غذایی")
        self.btn_remove.clicked.connect(self.remove_clicked.emit)

        lay.addWidget(self._lbl_idx)
        lay.addWidget(self._lbl_name, 1)
        lay.addWidget(self._stepper)
        lay.addWidget(self._lbl_kcal)
        lay.addWidget(self._lbl_p)
        lay.addWidget(self._lbl_c)
        lay.addWidget(self._lbl_f)
        lay.addWidget(self.btn_remove)

        self.update_macros_display(_resolve_item_macros(self._item_data, self._food_lookup))
        self.apply_theme(self._tok)

    def get_item_data(self) -> dict:
        out = dict(self._item_data)
        out["amount"] = self._amount
        return out

    def update_index(self, idx: int) -> None:
        self._row_index = int(idx)
        self._lbl_idx.setText(str(int(idx) + 1))

    def _nudge_amount(self, direction: int) -> None:
        cur_disp = (self._amount * self._base_grams) if self._base_grams is not None else self._amount
        step = _step_for_unit(self._unit, cur_disp, self._base_grams)
        new_disp = max(0.0, round(cur_disp + direction * step, 2))
        new_amt = round(new_disp / self._base_grams, 4) if self._base_grams is not None else new_disp
        self._amount = new_amt
        self._item_data["amount"] = new_amt
        self.txt_amount.blockSignals(True)
        self.txt_amount.setText(_fmt_num(new_disp))
        self.txt_amount.blockSignals(False)
        self.update_macros_display(_resolve_item_macros(self._item_data, self._food_lookup))
        self.amount_changed.emit(new_amt)

    def _on_amount_text_edited(self, text: str) -> None:
        disp_val = max(0.0, parse_nutrition_amount(text, default=0.0))
        new_amt = round(disp_val / self._base_grams, 4) if self._base_grams is not None else disp_val
        self._amount = new_amt
        self._item_data["amount"] = new_amt
        self.update_macros_display(_resolve_item_macros(self._item_data, self._food_lookup))
        self.amount_changed.emit(new_amt)

    def update_macros_display(self, macros: dict) -> None:
        m = macros or {}
        self._lbl_kcal.setText(_ltr(f"{_fmt_int(m.get('calories', 0))} kcal"))
        self._lbl_p.setText(_ltr(f"P:{_fmt_int(m.get('protein_g', 0))}"))
        self._lbl_c.setText(_ltr(f"C:{_fmt_int(m.get('carbs_g', 0))}"))
        self._lbl_f.setText(_ltr(f"F:{_fmt_int(m.get('fat_g', 0))}"))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.row_selected.emit()
            pos = event.position().toPoint()
            child = self.childAt(pos)
            interactive = (self.txt_amount, self.btn_minus, self.btn_plus, self.btn_remove)
            is_interactive = any(child is w or (child is not None and w.isAncestorOf(child)) for w in interactive)
            if not is_interactive:
                self._drag_start_pos = pos
            else:
                self._drag_start_pos = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._drag_start_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._drag_start_pos = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_NUTR_FOOD_ROW, str(self._row_index).encode("utf-8"))
            drag.setMimeData(mime)
            drag.setPixmap(self.grab())
            drag.setHotSpot(event.position().toPoint())
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_NUTR_FOOD_ROW):
            try:
                src_idx = int(bytes(event.mimeData().data(MIME_NUTR_FOOD_ROW)).decode("utf-8"))
            except ValueError:
                event.ignore()
                return
            if src_idx != self._row_index:
                self._drag_over = True
                self.apply_theme(self._tok)
                event.acceptProposedAction()
                return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_NUTR_FOOD_ROW):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        if self._drag_over:
            self._drag_over = False
            self.apply_theme(self._tok)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        if self._drag_over:
            self._drag_over = False
            self.apply_theme(self._tok)
        if event.mimeData().hasFormat(MIME_NUTR_FOOD_ROW):
            try:
                src_idx = int(bytes(event.mimeData().data(MIME_NUTR_FOOD_ROW)).decode("utf-8"))
            except ValueError:
                event.ignore()
                return
            if src_idx != self._row_index:
                self.row_moved.emit(src_idx, self._row_index)
                event.acceptProposedAction()
                return
        event.ignore()

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok
        mc = _macro_colors(tok)

        if self._drag_over:
            bd_css = f"2px solid {tok['accent']}"
            bg_css = tok["surface2"]
        else:
            bd_css = f"1px solid {tok['border']}"
            bg_css = tok["surface"]

        self.setStyleSheet(f"""
            QFrame#nutrition_food_row_card {{
                background-color: {bg_css};
                border: {bd_css};
                border-radius: 9px;
            }}
            QFrame#nutrition_food_row_card:hover {{
                border-color: {tok["accent"] if self._drag_over else tok["border_strong"]};
            }}
        """)
        self._lbl_idx.setStyleSheet(f"""
            background-color: {tok["surface2"]};
            color: {tok["muted"]};
            border: 1px solid {tok["border"]};
            border-radius: 6px;
            font-size: 10px;
            font-weight: bold;
        """)
        self._lbl_name.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")

        self._stepper.setStyleSheet(f"""
            QFrame#food_row_stepper {{
                background-color: {tok["input_bg"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 7px;
            }}
        """)
        s_btn_qss = f"""
            QPushButton {{
                background-color: transparent;
                border: none;
                border-radius: 5px;
                padding: 0px;
            }}
            QPushButton:hover {{
                background-color: {tok["surface3"]};
            }}
        """
        self.btn_minus.setStyleSheet(s_btn_qss)
        self.btn_plus.setStyleSheet(s_btn_qss)
        self.btn_minus.setIcon(_make_vector_icon(_draw_minus, 11, str(tok["text_soft"])))
        self.btn_plus.setIcon(_make_vector_icon(_draw_plus, 11, str(tok["text_soft"])))

        self.txt_amount.setStyleSheet(f"""
            QLineEdit#stepper_amount_input {{
                background: transparent;
                color: {tok["text"]};
                border: none;
                font-size: 11px;
                font-weight: bold;
                padding: 0px;
            }}
        """)
        self._lbl_unit.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; background: transparent; border: none;")

        self._lbl_kcal.setStyleSheet(f"""
            background-color: {mc["kcal"]["bg"]};
            color: {mc["kcal"]["fg"]};
            border: 1px solid {mc["kcal"]["bd"]};
            border-radius: 6px;
            font-size: 10px;
            font-weight: bold;
        """)
        for lbl, key in ((self._lbl_p, "protein"), (self._lbl_c, "carbs"), (self._lbl_f, "fat")):
            lbl.setStyleSheet(f"""
                background-color: {mc[key]["bg"]};
                color: {mc[key]["fg"]};
                border: 1px solid {mc[key]["bd"]};
                border-radius: 6px;
                font-size: 10px;
                font-weight: bold;
            """)

        self.btn_remove.setIcon(_make_vector_icon(_draw_trash, 13, str(tok["muted"])))
        self.btn_remove.setStyleSheet(f"""
            QPushButton#food_row_delete_btn {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 6px;
                padding: 0px;
            }}
            QPushButton#food_row_delete_btn:hover {{
                background-color: {tok["rose_bg"]};
                border-color: {tok["rose_bd"]};
            }}
        """)


class _MealPillButton(QFrame):
    """Single clickable & draggable meal pill showing optional note dot, meal title, and live kcal."""

    clicked = pyqtSignal(str)
    meal_moved = pyqtSignal(str, str)
    meal_copied = pyqtSignal(str, str)

    def __init__(self, meal_key: str, label: str, parent=None):
        super().__init__(parent)
        self.meal_key = str(meal_key)
        self.setObjectName(f"meal_pill_{self.meal_key}")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAcceptDrops(True)
        self.setToolTip("کلیک: انتخاب وعده | کشیدن و رها کردن: جابه‌جایی وعده‌ها | Ctrl+کشیدن: کپی وعده")

        self._active = False
        self._kcal = 0.0
        self._has_note = False
        self._drag_start_pos: Optional[QPoint] = None
        self._drag_over: bool = False
        self._tok = get_studio_tokens()

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 8, 0)
        lay.setSpacing(4)

        self._note_dot = _DotIndicator("#F59E0B", diameter=5, parent=self)
        self._note_dot.hide()

        self._lbl_name = QLabel(str(label), self)
        self._lbl_kcal = QLabel(_ltr("0"), self)

        lay.addWidget(self._note_dot)
        lay.addWidget(self._lbl_name)
        lay.addWidget(self._lbl_kcal)

        self.apply_theme(self._tok)

    def set_state(self, active: bool, kcal: float, has_note: bool, tok: Optional[dict] = None) -> None:
        self._active = bool(active)
        self._kcal = max(0.0, float(kcal or 0.0))
        self._has_note = bool(has_note)
        self._note_dot.setVisible(self._has_note)
        self._lbl_kcal.setText(_ltr(_fmt_int(self._kcal)))
        self.apply_theme(tok if tok is not None else self._tok)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.position().toPoint()
            self.clicked.emit(self.meal_key)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._drag_start_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._drag_start_pos = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_NUTR_MEAL, self.meal_key.encode("utf-8"))
            drag.setMimeData(mime)
            drag.setPixmap(self.grab())
            drag.setHotSpot(event.position().toPoint())
            drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def _parse_meal_drop_key(self, mime_data) -> str:
        raw = bytes(mime_data.data(MIME_NUTR_MEAL)).decode("utf-8", errors="ignore").strip()
        if ":" in raw:
            return raw.split(":", 1)[1].strip()
        return raw

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_NUTR_MEAL):
            src_key = self._parse_meal_drop_key(event.mimeData())
            if src_key and src_key != self.meal_key:
                self._drag_over = True
                self.apply_theme(self._tok)
                event.acceptProposedAction()
                return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_NUTR_MEAL):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        if self._drag_over:
            self._drag_over = False
            self.apply_theme(self._tok)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        if self._drag_over:
            self._drag_over = False
            self.apply_theme(self._tok)
        if event.mimeData().hasFormat(MIME_NUTR_MEAL):
            src_key = self._parse_meal_drop_key(event.mimeData())
            if src_key and src_key != self.meal_key:
                if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    self.meal_copied.emit(src_key, self.meal_key)
                else:
                    self.meal_moved.emit(src_key, self.meal_key)
                event.acceptProposedAction()
                return
        event.ignore()

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok
        is_dark = bool(tok.get("is_dark", True))
        self._note_dot.set_color(str(tok["amber"]))

        if self._drag_over:
            bg = tok["accent_bg"] if not is_dark else tok["surface3"]
            bd = tok["accent"]
            fg = tok["accent"] if not is_dark else tok["text"]
            self.setStyleSheet(f"""
                QFrame#meal_pill_{self.meal_key} {{
                    background-color: {bg};
                    border: 2px solid {bd};
                    border-radius: 9px;
                }}
            """)
            self._lbl_name.setStyleSheet(f"color: {fg}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
            self._lbl_kcal.setStyleSheet(f"color: {fg}; font-size: 9px; font-weight: bold; background: transparent; border: none;")
        elif self._active:
            if is_dark:
                bg, bd, fg = tok["crimson_bg"], tok["crimson_bd"], tok["rose"]
            else:
                bg, bd, fg = tok["accent_bg"], tok["accent_bd"], tok["accent"]
            self.setStyleSheet(f"""
                QFrame#meal_pill_{self.meal_key} {{
                    background-color: {bg};
                    border: 1.5px solid {bd};
                    border-radius: 9px;
                }}
            """)
            self._lbl_name.setStyleSheet(f"color: {fg}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
            self._lbl_kcal.setStyleSheet(f"color: {fg}; font-size: 9px; font-weight: bold; background: transparent; border: none;")
        else:
            self.setStyleSheet(f"""
                QFrame#meal_pill_{self.meal_key} {{
                    background-color: {tok["surface2"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 9px;
                }}
                QFrame#meal_pill_{self.meal_key}:hover {{
                    border-color: {tok["border_strong"]};
                    background-color: {tok["surface3"]};
                }}
            """)
            self._lbl_name.setStyleSheet(f"color: {tok['text_soft']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
            self._lbl_kcal.setStyleSheet(f"color: {tok['muted']}; font-size: 9px; font-weight: bold; background: transparent; border: none;")


class MealPillTabBar(QWidget):
    """Horizontal strip of 6 clickable & draggable meal pills with live kcal and amber note indicators."""

    meal_selected = pyqtSignal(str)
    meal_moved = pyqtSignal(str, str)
    meal_copied = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("meal_pill_tab_bar")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(32)

        self._tok = get_studio_tokens()
        self._active_key = str(MEAL_SLOTS[0]["key"]) if MEAL_SLOTS else "breakfast"
        self._kcal_map: Dict[str, float] = {}
        self._has_note_map: Dict[str, bool] = {}
        self._pills: Dict[str, _MealPillButton] = {}

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 1, 0, 1)
        lay.setSpacing(5)

        for slot in MEAL_SLOTS:
            mk = str(slot["key"])
            pill = _MealPillButton(mk, str(slot["label"]), parent=self)
            pill.clicked.connect(self._on_pill_clicked)
            pill.meal_moved.connect(self.meal_moved.emit)
            pill.meal_copied.connect(self.meal_copied.emit)
            self._pills[mk] = pill
            lay.addWidget(pill)

        self.set_meals_state(self._active_key, self._kcal_map, self._has_note_map)

    @property
    def current_meal_key(self) -> str:
        return self._active_key

    def _on_pill_clicked(self, meal_key: str) -> None:
        self._active_key = str(meal_key)
        self._sync_pills()
        self.meal_selected.emit(self._active_key)

    def set_meals_state(
        self,
        active_key: str,
        kcal_map: Dict[str, float],
        has_note_map: Dict[str, bool],
    ) -> None:
        if active_key and str(active_key) in self._pills:
            self._active_key = str(active_key)
        self._kcal_map = {str(k): max(0.0, float(v or 0.0)) for k, v in (kcal_map or {}).items()}
        self._has_note_map = {str(k): bool(v) for k, v in (has_note_map or {}).items()}
        self._sync_pills()

    def _sync_pills(self) -> None:
        tok = self._tok or get_studio_tokens()
        for mk, pill in self._pills.items():
            pill.set_state(
                active=(mk == self._active_key),
                kcal=self._kcal_map.get(mk, 0.0),
                has_note=self._has_note_map.get(mk, False),
                tok=tok,
            )

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        self._tok = tokens if tokens is not None else get_studio_tokens()
        self._sync_pills()


# =========================================================================
# 6. MealAccordionCard (Active meal + expandable meal-level coach note)
# =========================================================================

class _ClickableMealHeader(QFrame):
    """Header widget forwarding left-clicks to activate the meal card."""

    clicked = pyqtSignal()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class MealAccordionCard(QFrame):
    """Collapsible meal card with meal-level note box, active crimson highlight, and food rows."""

    activated = pyqtSignal(str)
    add_food_clicked = pyqtSignal(str)
    note_changed = pyqtSignal(str, str)
    item_amount_changed = pyqtSignal(str, int, float)
    item_removed = pyqtSignal(str, int)
    collapse_toggled = pyqtSignal(str, bool)

    def __init__(self, meal_key: str, title: str, icon_name: str = "sun", parent=None):
        super().__init__(parent)
        self.setObjectName("meal_accordion_card")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self.meal_key = str(meal_key)
        self.title = str(title)
        self._icon_name = str(icon_name or "sun")
        self._tok = get_studio_tokens()
        self._expanded = True
        self._active = False
        self._note_open = False
        self._note_text = ""
        self._items: List[dict] = []
        self._food_lookup: Dict[int, Any] = {}
        self._row_cards: List[NutritionFoodRowCard] = []
        self._metrics: Dict[str, float] = {"count": 0, "calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Header Bar ----
        self._header = _ClickableMealHeader(self)
        self._header.setObjectName("meal_accordion_header")
        self._header.setFixedHeight(40)
        self._header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._header.clicked.connect(lambda: self.activated.emit(self.meal_key))

        hl = QHBoxLayout(self._header)
        hl.setContentsMargins(9, 2, 9, 2)
        hl.setSpacing(6)

        self._btn_chevron = QPushButton(self._header)
        self._btn_chevron.setObjectName("meal_chevron_btn")
        self._btn_chevron.setFixedSize(22, 22)
        self._btn_chevron.setIconSize(QSize(12, 12))
        self._btn_chevron.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_chevron.clicked.connect(lambda: self.set_expanded(not self._expanded, emit_signal=True))

        self._lbl_icon = QLabel(self._header)
        self._lbl_icon.setFixedSize(16, 16)

        self._lbl_title = QLabel(self.title, self._header)
        self._lbl_count = QLabel("0 قلم", self._header)

        self._lbl_active_pill = QLabel("وعده فعال", self._header)
        self._lbl_active_pill.setFixedHeight(20)
        self._lbl_active_pill.hide()

        self._lbl_preview = _ElidedLabel("", self._header, Qt.TextElideMode.ElideRight)
        self._lbl_preview.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_preview.hide()

        self._hdr_spacer = QWidget(self._header)
        self._hdr_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._hdr_spacer.setStyleSheet("background: transparent; border: none;")

        self.btn_note_toggle = QPushButton("یادداشت", self._header)
        self.btn_note_toggle.setObjectName("meal_note_toggle_btn")
        self.btn_note_toggle.setFixedHeight(23)
        self.btn_note_toggle.setIconSize(QSize(12, 12))
        self.btn_note_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_note_toggle.setToolTip("باز یا بسته کردن یادداشت سطح وعده")
        self.btn_note_toggle.clicked.connect(lambda: self.set_note_open(not self._note_open))

        self._lbl_kcal = QLabel(_ltr("0 kcal"), self._header)
        self._lbl_kcal.setFixedHeight(22)
        self._lbl_kcal.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._lbl_p = QLabel(_ltr("P:0g"), self._header)
        self._lbl_c = QLabel(_ltr("C:0g"), self._header)
        self._lbl_f = QLabel(_ltr("F:0g"), self._header)
        for lbl in (self._lbl_p, self._lbl_c, self._lbl_f):
            lbl.setFixedHeight(22)
            lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        self.btn_add_food = QPushButton("افزودن غذا", self._header)
        self.btn_add_food.setObjectName("meal_add_food_btn")
        self.btn_add_food.setFixedHeight(24)
        self.btn_add_food.setIconSize(QSize(11, 11))
        self.btn_add_food.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_food.clicked.connect(lambda: self.add_food_clicked.emit(self.meal_key))

        hl.addWidget(self._btn_chevron)
        hl.addWidget(self._lbl_icon)
        hl.addWidget(self._lbl_title)
        hl.addWidget(self._lbl_active_pill)
        hl.addWidget(self._lbl_count)
        hl.addWidget(self._lbl_preview, 1)
        hl.addWidget(self._hdr_spacer, 1)
        hl.addWidget(self.btn_note_toggle)
        hl.addWidget(self._lbl_kcal)
        hl.addWidget(self._lbl_p)
        hl.addWidget(self._lbl_c)
        hl.addWidget(self._lbl_f)
        hl.addWidget(self.btn_add_food)
        root.addWidget(self._header)

        # ---- Expandable Meal-Level Note Box (0px height when hidden!) ----
        self._note_wrap = QWidget(self)
        self._note_wrap.setStyleSheet("background: transparent; border: none;")
        nw_lay = QHBoxLayout(self._note_wrap)
        nw_lay.setContentsMargins(9, 0, 9, 6)
        nw_lay.setSpacing(0)

        self._note_box = QFrame(self._note_wrap)
        self._note_box.setObjectName("meal_note_box")
        nb_lay = QHBoxLayout(self._note_box)
        nb_lay.setContentsMargins(8, 3, 8, 3)
        nb_lay.setSpacing(6)

        self._lbl_note_pen = QLabel(self._note_box)
        self._lbl_note_pen.setFixedSize(13, 13)

        self.txt_note = QTextEdit(self._note_box)
        self.txt_note.setObjectName("meal_note_edit")
        self.txt_note.setPlaceholderText("یادداشت مربی برای این وعده غذایی")
        self.txt_note.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.txt_note.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.txt_note.setFixedHeight(28)
        self.txt_note.textChanged.connect(self._on_note_text_changed)

        nb_lay.addWidget(self._lbl_note_pen)
        nb_lay.addWidget(self.txt_note, 1)
        nw_lay.addWidget(self._note_box)
        self._note_wrap.hide()
        root.addWidget(self._note_wrap)

        # ---- Body Container (Food Rows) ----
        self._body = QWidget(self)
        self._body.setStyleSheet("background: transparent; border: none;")
        self._body_lay = QVBoxLayout(self._body)
        self._body_lay.setContentsMargins(9, 2, 9, 9)
        self._body_lay.setSpacing(5)
        root.addWidget(self._body)

        self._sync_note_button()
        self._sync_expanded_state()
        self.apply_theme(self._tok)

    def get_note(self) -> str:
        return self._note_text

    def set_note(self, text: str) -> None:
        self._note_text = str(text or "")
        self.txt_note.blockSignals(True)
        self.txt_note.setPlainText(self._note_text)
        self.txt_note.blockSignals(False)
        self._adjust_note_height()
        self._sync_note_button()

    def is_note_open(self) -> bool:
        return self._note_open

    def set_note_open(self, open_: bool) -> None:
        self._note_open = bool(open_)
        self._note_wrap.setVisible(self._note_open)
        if self._note_open:
            self._adjust_note_height()
        self._sync_note_button()

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, exp: bool, emit_signal: bool = False) -> None:
        self._expanded = bool(exp)
        self._sync_expanded_state()
        if emit_signal:
            self.collapse_toggled.emit(self.meal_key, self._expanded)

    def is_active(self) -> bool:
        return self._active

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self._lbl_active_pill.setVisible(self._active)
        self._apply_frame_border()

    def get_metrics(self) -> Dict[str, float]:
        return dict(self._metrics)

    def set_items(self, items: List[dict], food_lookup: Optional[Dict[int, Any]] = None) -> None:
        self._items = [dict(it) for it in (items or [])]
        if food_lookup is not None:
            self._food_lookup = food_lookup
        self._rebuild_rows()
        self._recalc_header_metrics()

    def _rebuild_rows(self) -> None:
        _clear_layout_immediate(self._body_lay)
        self._row_cards.clear()

        if not self._items:
            empty_lbl = QLabel("ماده غذایی ثبت نشده — از بانک سریع یا دکمه افزودن استفاده کنید", self._body)
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_lbl.setStyleSheet(f"color: {self._tok['muted']}; font-size: 10px; padding: 10px; background: transparent; border: none;")
            self._body_lay.addWidget(empty_lbl)
            return

        for idx, it in enumerate(self._items):
            rc = NutritionFoodRowCard(idx, it, self._food_lookup, parent=self._body)
            rc.amount_changed.connect(lambda amt, i=idx: self._on_row_amount_changed(i, amt))
            rc.remove_clicked.connect(lambda i=idx: self.item_removed.emit(self.meal_key, i))
            rc.row_selected.connect(lambda: self.activated.emit(self.meal_key))
            rc.apply_theme(self._tok)
            self._row_cards.append(rc)
            self._body_lay.addWidget(rc)

    def _on_row_amount_changed(self, row_idx: int, amount: float) -> None:
        if 0 <= row_idx < len(self._items):
            self._items[row_idx]["amount"] = amount
        self._recalc_header_metrics()
        self.item_amount_changed.emit(self.meal_key, row_idx, amount)

    def _recalc_header_metrics(self) -> None:
        m = _sum_items_macros(self._items, self._food_lookup)
        self._metrics = m
        self._lbl_count.setText(f"{int(m['count'])} قلم")
        self._lbl_kcal.setText(_ltr(f"{_fmt_int(m['calories'])} kcal"))
        self._lbl_p.setText(_ltr(f"P:{_fmt_int(m['protein_g'])}g"))
        self._lbl_c.setText(_ltr(f"C:{_fmt_int(m['carbs_g'])}g"))
        self._lbl_f.setText(_ltr(f"F:{_fmt_int(m['fat_g'])}g"))

        if self._items:
            names = [_resolve_item_name(it, self._food_lookup) for it in self._items[:3]]
            self._lbl_preview.setText(f"• {' + '.join(names)}")
        else:
            self._lbl_preview.setText("")

    def _on_note_text_changed(self) -> None:
        self._note_text = self.txt_note.toPlainText()
        self._adjust_note_height()
        self._sync_note_button()
        self.note_changed.emit(self.meal_key, self._note_text)

    def _adjust_note_height(self) -> None:
        lines = max(1, self._note_text.count("\n") + 1)
        self.txt_note.setFixedHeight(min(72, 28 + (lines - 1) * 18))

    def _sync_expanded_state(self) -> None:
        self._body.setVisible(self._expanded)
        self._lbl_preview.setVisible(not self._expanded)
        self._hdr_spacer.setVisible(self._expanded)
        self._btn_chevron.setIcon(
            _make_vector_icon(
                _draw_chevron_down if self._expanded else _draw_chevron_left,
                12,
                str(self._tok["text_soft"]),
            )
        )
        self.btn_add_food.setText("افزودن غذا" if self._expanded else "")
        self.btn_add_food.setFixedWidth(86 if self._expanded else 26)
        self.btn_add_food.setToolTip("افزودن غذا به این وعده")

    def _sync_note_button(self) -> None:
        tok = self._tok or get_studio_tokens()
        has_note = bool(self._note_text.strip())
        if self._note_open:
            self.btn_note_toggle.setText("یادداشت وعده")
            self.btn_note_toggle.setIcon(_make_vector_icon(_draw_chevron_up, 12, str(tok["amber"])))
            self.btn_note_toggle.setStyleSheet(f"""
                QPushButton#meal_note_toggle_btn {{
                    background-color: {tok["amber_bg"]};
                    color: {tok["amber"]};
                    border: 1px solid {tok["amber_bd"]};
                    border-radius: 6px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 8px;
                }}
            """)
        elif has_note:
            self.btn_note_toggle.setText("یادداشت • 1")
            self.btn_note_toggle.setIcon(_make_vector_icon(_draw_note, 12, str(tok["amber"])))
            self.btn_note_toggle.setStyleSheet(f"""
                QPushButton#meal_note_toggle_btn {{
                    background-color: transparent;
                    color: {tok["amber"]};
                    border: 1px solid {tok["amber_bd"]};
                    border-radius: 6px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 8px;
                }}
                QPushButton#meal_note_toggle_btn:hover {{
                    background-color: {tok["amber_bg"]};
                }}
            """)
        else:
            self.btn_note_toggle.setText("یادداشت")
            self.btn_note_toggle.setIcon(_make_vector_icon(_draw_note, 12, str(tok["muted"])))
            self.btn_note_toggle.setStyleSheet(f"""
                QPushButton#meal_note_toggle_btn {{
                    background-color: transparent;
                    color: {tok["muted"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 6px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 8px;
                }}
                QPushButton#meal_note_toggle_btn:hover {{
                    color: {tok["text"]};
                    border-color: {tok["border_strong"]};
                }}
            """)

    def _apply_frame_border(self) -> None:
        tok = self._tok or get_studio_tokens()
        if self._active:
            bd = f"2px solid {tok['crimson']}"
            bg = tok["surface"]
        else:
            bd = f"1px solid {tok['border']}"
            bg = tok["surface"]
        self.setStyleSheet(f"""
            QFrame#meal_accordion_card {{
                background-color: {bg};
                border: {bd};
                border-radius: 10px;
            }}
        """)

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok
        mc = _macro_colors(tok)
        crimson_fg = str(tok["rose"]) if tok.get("is_dark") else str(tok["crimson"])

        self._apply_frame_border()
        self._header.setStyleSheet("QFrame#meal_accordion_header { background: transparent; border: none; }")
        self._btn_chevron.setStyleSheet(f"""
            QPushButton#meal_chevron_btn {{
                background: transparent;
                border: none;
                border-radius: 5px;
                padding: 0px;
            }}
            QPushButton#meal_chevron_btn:hover {{
                background-color: {tok["surface2"]};
            }}
        """)
        icon_fn = _MEAL_ICON_DRAWERS.get(self._icon_name, _draw_sun)
        icon_col = crimson_fg if self._active else str(tok["amber"])
        self._lbl_icon.setPixmap(_make_vector_pixmap(icon_fn, 16, icon_col))
        self._lbl_title.setStyleSheet(f"color: {tok['text']}; font-size: 12px; font-weight: bold; background: transparent; border: none;")
        self._lbl_count.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; background: transparent; border: none;")
        self._lbl_preview.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; background: transparent; border: none;")
        self._lbl_active_pill.setStyleSheet(f"""
            background-color: {tok["crimson_bg"]};
            color: {crimson_fg};
            border: 1px solid {tok["crimson_bd"]};
            border-radius: 9px;
            padding: 0px 7px;
            font-size: 9px;
            font-weight: bold;
        """)

        self._lbl_kcal.setStyleSheet(f"""
            background-color: {tok["surface2"]};
            color: {tok["text"]};
            border: 1px solid {tok["border_strong"]};
            border-radius: 6px;
            padding: 0px 7px;
            font-size: 10px;
            font-weight: bold;
        """)
        for lbl, key in ((self._lbl_p, "protein"), (self._lbl_c, "carbs"), (self._lbl_f, "fat")):
            lbl.setStyleSheet(f"""
                background-color: {mc[key]["bg"]};
                color: {mc[key]["fg"]};
                border: 1px solid {mc[key]["bd"]};
                border-radius: 6px;
                padding: 0px 6px;
                font-size: 10px;
                font-weight: bold;
            """)

        self.btn_add_food.setIcon(_make_vector_icon(_draw_plus, 11, crimson_fg))
        self.btn_add_food.setStyleSheet(f"""
            QPushButton#meal_add_food_btn {{
                background-color: {tok["crimson_bg"]};
                color: {crimson_fg};
                border: 1px solid {tok["crimson_bd"]};
                border-radius: 6px;
                font-size: 10px;
                font-weight: bold;
                padding: 0px 6px;
            }}
            QPushButton#meal_add_food_btn:hover {{
                background-color: {tok["crimson"]};
                color: #FFFFFF;
                border-color: {tok["crimson"]};
            }}
        """)

        self._note_box.setStyleSheet(f"""
            QFrame#meal_note_box {{
                background-color: {tok["note_bg"]};
                border: 1px solid {tok["amber_bd"]};
                border-radius: 7px;
            }}
        """)
        self._lbl_note_pen.setPixmap(_make_vector_pixmap(_draw_edit_pen, 13, str(tok["amber"])))
        self.txt_note.setStyleSheet(f"""
            QTextEdit#meal_note_edit {{
                background: transparent;
                color: {tok["text"]};
                border: none;
                font-size: 10px;
                padding: 2px 0px;
            }}
        """)

        self._sync_expanded_state()
        self._sync_note_button()
        for rc in self._row_cards:
            rc.apply_theme(tok)


# =========================================================================
# 7. NutritionWeeklyKanbanWidget (7-day cross-day meal DnD + summary bar)
# =========================================================================

class _MacroStackedBar(QWidget):
    """Thin horizontal calorie bar + stacked P/C/F distribution bar (zero circular rings in Kanban)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(12)
        self._cal_ratio = 0.0
        self._cal_color = "#10B981"
        self._p = 0.0
        self._c = 0.0
        self._f = 0.0
        self._tok = get_studio_tokens()

    def set_data(self, cal: float, cal_tgt: float, p: float, c: float, f: float, cal_color: str, tok: dict) -> None:
        self._cal_ratio = min(1.0, max(0.0, cal / cal_tgt)) if cal_tgt > 0 else 0.0
        self._cal_color = cal_color
        self._p = max(0.0, p) * 4.0
        self._c = max(0.0, c) * 4.0
        self._f = max(0.0, f) * 9.0
        self._tok = tok
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        is_dark = bool(self._tok.get("is_dark", True))
        mc = _macro_colors(self._tok)

        track = QColor(255, 255, 255, 24) if is_dark else QColor(15, 23, 42, 24)

        # Top 5px calorie progress bar (right-aligned for RTL)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0.0, 0.0, w, 5.0), 2.5, 2.5)
        if self._cal_ratio > 0.005:
            fw = max(4.0, w * self._cal_ratio)
            p.setBrush(_qcolor(self._cal_color))
            p.drawRoundedRect(QRectF(w - fw, 0.0, fw, 5.0), 2.5, 2.5)

        # Bottom 4px stacked P/C/F bar
        y2 = 8.0
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0.0, y2, w, 4.0), 2.0, 2.0)
        total = self._p + self._c + self._f
        if total > 0.0:
            x = w
            for val, mkey in ((self._p, "protein"), (self._c, "carbs"), (self._f, "fat")):
                seg_w = w * (val / total)
                if seg_w >= 1.0:
                    x -= seg_w
                    p.setBrush(_qcolor(mc[mkey]["ring"]))
                    p.drawRect(QRectF(max(0.0, x), y2, seg_w, 4.0))
        p.end()


class _KanbanMealMiniCard(QFrame):
    """Draggable meal mini-card inside a Kanban day column (Move default, Ctrl=Copy)."""

    meal_dropped = pyqtSignal(int, str, int, str, bool)  # from_day, from_meal, to_day, to_meal, is_copy

    def __init__(self, day_idx: int, meal_key: str, meal_title: str, items: List[dict], note_text: str, food_lookup: dict, parent=None):
        super().__init__(parent)
        self.setObjectName("kanban_meal_mini_card")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self.day_idx = int(day_idx)
        self.meal_key = str(meal_key)
        self._items = list(items or [])
        self._note_text = str(note_text or "").strip()
        self._food_lookup = food_lookup or {}
        self._tok = get_studio_tokens()
        self._drag_over = False
        self._press_pos: Optional[QPoint] = None

        m = _sum_items_macros(self._items, self._food_lookup)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(5, 4, 5, 4)
        lay.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(3)
        self._lbl_grip = QLabel(self)
        self._lbl_grip.setFixedSize(8, 12)
        self._lbl_title = _ElidedLabel(meal_title, self, Qt.TextElideMode.ElideRight)
        self._note_dot = _DotIndicator("#F59E0B", diameter=6, parent=self)
        self._note_dot.setToolTip(f"یادداشت: {self._note_text}" if self._note_text else "")
        self._note_dot.setVisible(bool(self._note_text))
        self._lbl_kcal = QLabel(_ltr(f"{_fmt_int(m['calories'])}"), self)
        self._lbl_kcal.setFixedHeight(17)
        top.addWidget(self._lbl_grip)
        top.addWidget(self._lbl_title, 1)
        top.addWidget(self._lbl_kcal)
        lay.addLayout(top)

        if self._items:
            names = [_resolve_item_name(it, self._food_lookup) for it in self._items[:3]]
            summary_txt = " + ".join(names)
        else:
            summary_txt = "بدون غذا"
        self._lbl_summary = _ElidedLabel(summary_txt, self, Qt.TextElideMode.ElideRight)
        self._lbl_summary.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_summary.setToolTip(summary_txt)
        lay.addWidget(self._lbl_summary)

        bot = QHBoxLayout()
        bot.setSpacing(4)
        self._lbl_p = QLabel(_ltr(f"P:{_fmt_int(m['protein_g'])}"), self)
        self._lbl_c = QLabel(_ltr(f"C:{_fmt_int(m['carbs_g'])}"), self)
        self._lbl_f = QLabel(_ltr(f"F:{_fmt_int(m['fat_g'])}"), self)
        bot.addWidget(self._note_dot)
        bot.addStretch(1)
        bot.addWidget(self._lbl_p)
        bot.addWidget(self._lbl_c)
        bot.addWidget(self._lbl_f)
        lay.addLayout(bot)

        self.apply_theme(self._tok)

    def apply_theme(self, tok: Dict[str, object]) -> None:
        self._tok = tok
        mc = _macro_colors(tok)
        if self._drag_over:
            bd = f"2px solid {tok['sky']}"
            bg = tok["sky_bg"]
        else:
            bd = f"1px solid {tok['border']}"
            bg = tok["surface"]
        self.setStyleSheet(f"""
            QFrame#kanban_meal_mini_card {{
                background-color: {bg};
                border: {bd};
                border-radius: 8px;
            }}
        """)
        self._lbl_grip.setPixmap(_draw_grip_pixmap(str(tok["muted"]), 8, 12))
        self._lbl_title.setStyleSheet(f"color: {tok['text']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._lbl_kcal.setStyleSheet(f"""
            background-color: {mc["kcal"]["bg"]};
            color: {mc["kcal"]["fg"]};
            border: 1px solid {mc["kcal"]["bd"]};
            border-radius: 5px;
            padding: 0px 4px;
            font-size: 9px;
            font-weight: bold;
        """)
        self._lbl_summary.setStyleSheet(f"color: {tok['muted']}; font-size: 9px; background: transparent; border: none;")
        for lbl, key in ((self._lbl_p, "protein"), (self._lbl_c, "carbs"), (self._lbl_f, "fat")):
            lbl.setStyleSheet(f"color: {mc[key]['fg']}; font-size: 9px; font-weight: bold; background: transparent; border: none;")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._press_pos is not None:
            if (event.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(MIME_NUTR_MEAL, f"{self.day_idx}:{self.meal_key}".encode("utf-8"))
                drag.setMimeData(mime)
                drag.setPixmap(self.grab())
                self._press_pos = None
                is_copy = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
                drag.exec(Qt.DropAction.CopyAction if is_copy else Qt.DropAction.MoveAction)
                return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_NUTR_MEAL):
            self._drag_over = True
            self.apply_theme(self._tok)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self._drag_over = False
        self.apply_theme(self._tok)

    def dropEvent(self, event) -> None:
        self._drag_over = False
        self.apply_theme(self._tok)
        if event.mimeData().hasFormat(MIME_NUTR_MEAL):
            raw = bytes(event.mimeData().data(MIME_NUTR_MEAL)).decode("utf-8", errors="ignore")
            if ":" in raw:
                d_s, m_k = raw.split(":", 1)
                try:
                    src_day = int(d_s)
                    is_copy = bool(
                        (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                        or (QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
                    )
                    if src_day != self.day_idx or m_k != self.meal_key or is_copy:
                        self.meal_dropped.emit(src_day, m_k, self.day_idx, self.meal_key, is_copy)
                except ValueError:
                    pass
            event.acceptProposedAction()
            return
        event.ignore()


class _NutritionKanbanDayColumn(QFrame):
    """Equal-width Kanban column for one nutrition day with horizontal bars & 6 meal mini-cards."""

    day_clicked = pyqtSignal(int)
    meal_dropped = pyqtSignal(int, str, int, str, bool)
    day_reordered = pyqtSignal(int, int)

    def __init__(self, day_idx: int, day_data: dict, targets: dict, food_lookup: dict, active: bool, parent=None):
        super().__init__(parent)
        self.setObjectName("nutr_kanban_day_col")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setAcceptDrops(True)
        self.setMinimumWidth(122)

        self.day_idx = int(day_idx)
        self._active = bool(active)
        self._day_drag_over = False
        self._press_pos: Optional[QPoint] = None
        self._tok = get_studio_tokens()

        day_name = str(day_data.get("name") or day_data.get("day_name") or day_data.get("title") or f"روز {day_idx + 1}")
        meals_raw = day_data.get("meals") or {}
        meal_notes_map = day_data.get("meal_notes") or {}

        total_cal = total_p = total_c = total_f = 0.0
        parsed_meals: Dict[str, Tuple[List[dict], str]] = {}
        for slot in MEAL_SLOTS:
            mk = slot["key"]
            entry = meals_raw.get(mk) if isinstance(meals_raw, dict) else None
            if isinstance(entry, dict):
                it_list = list(entry.get("items") or [])
                m_note = str(entry.get("notes") or meal_notes_map.get(mk) or "")
            else:
                it_list = list(entry or []) if isinstance(entry, (list, tuple)) else []
                m_note = str(meal_notes_map.get(mk) or "")
            parsed_meals[mk] = (it_list, m_note)
            mm = _sum_items_macros(it_list, food_lookup)
            total_cal += mm["calories"]
            total_p += mm["protein_g"]
            total_c += mm["carbs_g"]
            total_f += mm["fat_g"]

        self._day_metrics = {
            "calories": total_cal,
            "protein_g": total_p,
            "carbs_g": total_c,
            "fat_g": total_f,
        }
        self._targets = dict(targets or {})

        lay = QVBoxLayout(self)
        lay.setContentsMargins(5, 7, 5, 6)
        lay.setSpacing(5)

        # Header
        self._hdr = QFrame(self)
        self._hdr.setCursor(Qt.CursorShape.PointingHandCursor)
        hl = QVBoxLayout(self._hdr)
        hl.setContentsMargins(0, 0, 0, 2)
        hl.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(4)
        self._lbl_grip = QLabel(self._hdr)
        self._lbl_grip.setFixedSize(8, 12)
        self._lbl_day = _ElidedLabel(day_name, self._hdr, Qt.TextElideMode.ElideRight)
        tgt_cal = float(self._targets.get("calories", 0.0))
        pct = int(round((total_cal / tgt_cal) * 100.0)) if tgt_cal > 0 else 0
        self._pct = pct
        self._lbl_pct = QLabel(_ltr(f"{pct}%"), self._hdr)
        self._lbl_pct.setFixedHeight(17)
        top.addWidget(self._lbl_grip)
        top.addWidget(self._lbl_day, 1)
        top.addWidget(self._lbl_pct)
        hl.addLayout(top)

        cal_row = QHBoxLayout()
        cal_row.setSpacing(4)
        self._lbl_cal = QLabel(_ltr(f"{_fmt_int(total_cal)} kcal"), self._hdr)
        self._lbl_cal_tgt = QLabel(_ltr(f"از {_fmt_int(tgt_cal)}"), self._hdr)
        cal_row.addWidget(self._lbl_cal)
        cal_row.addStretch(1)
        cal_row.addWidget(self._lbl_cal_tgt)
        hl.addLayout(cal_row)

        self._macro_bar = _MacroStackedBar(self._hdr)
        hl.addWidget(self._macro_bar)

        mp_row = QHBoxLayout()
        mp_row.setSpacing(4)
        self._lbl_mp = QLabel(_ltr(f"P:{_fmt_int(total_p)}"), self._hdr)
        self._lbl_mc = QLabel(_ltr(f"C:{_fmt_int(total_c)}"), self._hdr)
        self._lbl_mf = QLabel(_ltr(f"F:{_fmt_int(total_f)}"), self._hdr)
        mp_row.addWidget(self._lbl_mp)
        mp_row.addStretch(1)
        mp_row.addWidget(self._lbl_mc)
        mp_row.addStretch(1)
        mp_row.addWidget(self._lbl_mf)
        hl.addLayout(mp_row)

        lay.addWidget(self._hdr)

        self._hdr_line = QFrame(self)
        self._hdr_line.setFixedHeight(1)
        lay.addWidget(self._hdr_line)

        self._meal_cards: List[_KanbanMealMiniCard] = []
        for slot in MEAL_SLOTS:
            mk = slot["key"]
            it_list, m_note = parsed_meals[mk]
            card = _KanbanMealMiniCard(day_idx, mk, slot["label"], it_list, m_note, food_lookup, parent=self)
            card.meal_dropped.connect(self.meal_dropped.emit)
            self._meal_cards.append(card)
            lay.addWidget(card)

        lay.addStretch(1)
        self.apply_theme(self._tok)

    def apply_theme(self, tok: Dict[str, object]) -> None:
        self._tok = tok
        mc = _macro_colors(tok)
        if self._day_drag_over:
            bd = f"2px solid {tok['sky']}"
        elif self._active:
            bd = f"1.5px solid {tok['crimson']}"
        else:
            bd = f"1px solid {tok['border']}"
        self.setStyleSheet(f"""
            QFrame#nutr_kanban_day_col {{
                background-color: {tok["surface2"]};
                border: {bd};
                border-radius: 11px;
            }}
        """)
        self._hdr.setStyleSheet("background: transparent; border: none;")
        self._lbl_grip.setPixmap(_draw_grip_pixmap(str(tok["crimson"] if self._active else tok["muted"]), 8, 12))
        self._lbl_day.setStyleSheet(f"color: {tok['crimson'] if self._active else tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self._lbl_cal.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self._lbl_cal_tgt.setStyleSheet(f"color: {tok['muted']}; font-size: 9px; background: transparent; border: none;")
        self._hdr_line.setStyleSheet(f"background-color: {tok['border']}; border: none;")

        if self._pct >= 90 and self._pct <= 110:
            pbg, pbd, pfg, bar_c = tok["emerald_bg"], tok["emerald_bd"], tok["emerald"], str(tok["emerald"])
        elif self._pct > 110:
            pbg, pbd, pfg, bar_c = tok["rose_bg"], tok["rose_bd"], tok["rose"], str(tok["rose"])
        else:
            pbg, pbd, pfg, bar_c = tok["amber_bg"], tok["amber_bd"], tok["amber"], str(tok["amber"])
        self._lbl_pct.setStyleSheet(f"""
            background-color: {pbg};
            color: {pfg};
            border: 1px solid {pbd};
            border-radius: 6px;
            padding: 0px 5px;
            font-size: 9px;
            font-weight: bold;
        """)
        self._macro_bar.set_data(
            self._day_metrics["calories"],
            float(self._targets.get("calories", 0.0)),
            self._day_metrics["protein_g"],
            self._day_metrics["carbs_g"],
            self._day_metrics["fat_g"],
            bar_c,
            tok,
        )
        for lbl, key in ((self._lbl_mp, "protein"), (self._lbl_mc, "carbs"), (self._lbl_mf, "fat")):
            lbl.setStyleSheet(f"color: {mc[key]['fg']}; font-size: 9px; font-weight: bold; background: transparent; border: none;")

        for card in self._meal_cards:
            card.apply_theme(tok)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self.day_clicked.emit(self.day_idx)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (event.buttons() & Qt.MouseButton.LeftButton) and self._press_pos is not None:
            if (event.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance() + 8:
                drag = QDrag(self)
                mime = QMimeData()
                mime.setData(MIME_NUTR_DAY, str(self.day_idx).encode("utf-8"))
                drag.setMimeData(mime)
                drag.setPixmap(self.grab().scaledToWidth(min(180, self.width()), Qt.TransformationMode.SmoothTransformation))
                self._press_pos = None
                drag.exec(Qt.DropAction.MoveAction)
                return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_NUTR_DAY):
            try:
                src = int(bytes(event.mimeData().data(MIME_NUTR_DAY)).decode("utf-8"))
                if src != self.day_idx:
                    self._day_drag_over = True
                    self.apply_theme(self._tok)
                    event.acceptProposedAction()
                    return
            except ValueError:
                pass
        event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self._day_drag_over = False
        self.apply_theme(self._tok)

    def dropEvent(self, event) -> None:
        self._day_drag_over = False
        self.apply_theme(self._tok)
        if event.mimeData().hasFormat(MIME_NUTR_DAY):
            try:
                src = int(bytes(event.mimeData().data(MIME_NUTR_DAY)).decode("utf-8"))
                if src != self.day_idx:
                    self.day_reordered.emit(src, self.day_idx)
            except ValueError:
                pass
            event.acceptProposedAction()
            return
        event.ignore()


class NutritionWeeklyKanbanWidget(QWidget):
    """Equal-width 7-day Nutrition Kanban board with cross-day meal Drag & Drop and weekly summary."""

    day_clicked = pyqtSignal(int)
    meal_moved = pyqtSignal(int, str, int, str)
    meal_copied = pyqtSignal(int, str, int, str)
    days_reordered = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("nutrition_weekly_kanban")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self._tok = get_studio_tokens()
        self._days_data: List[dict] = []
        self._targets: Dict[str, float] = {}
        self._food_lookup: Dict[int, Any] = {}
        self._active_day_idx = 0
        self._columns: List[_NutritionKanbanDayColumn] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Compact Top Header Strip
        self._top_bar = QFrame(self)
        self._top_bar.setObjectName("nutr_kanban_topbar")
        self._top_bar.setFixedHeight(32)
        tb_lay = QHBoxLayout(self._top_bar)
        tb_lay.setContentsMargins(10, 0, 10, 0)
        tb_lay.setSpacing(8)
        self._lbl_board_title = QLabel("نمای هفتگی برنامه تغذیه", self._top_bar)
        self._lbl_tgt_pill = QLabel(_ltr("هدف روزانه: 0 kcal"), self._top_bar)
        self._lbl_legend_p = QLabel("● پروتئین", self._top_bar)
        self._lbl_legend_c = QLabel("● کربوهیدرات", self._top_bar)
        self._lbl_legend_f = QLabel("● چربی", self._top_bar)
        self._lbl_drag_hint = QLabel("کشیدن و رها کردن برای جابه‌جایی وعده (Ctrl برای کپی)", self._top_bar)
        tb_lay.addWidget(self._lbl_board_title)
        tb_lay.addWidget(self._lbl_tgt_pill)
        tb_lay.addStretch(1)
        tb_lay.addWidget(self._lbl_drag_hint)
        tb_lay.addSpacing(8)
        tb_lay.addWidget(self._lbl_legend_p)
        tb_lay.addWidget(self._lbl_legend_c)
        tb_lay.addWidget(self._lbl_legend_f)
        root.addWidget(self._top_bar)

        # Horizontal Columns ScrollArea
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("nutr_kanban_scroll")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._cols_host = QWidget(self.scroll_area)
        self._cols_host.setObjectName("nutr_kanban_cols_host")
        self._cols_lay = QHBoxLayout(self._cols_host)
        self._cols_lay.setContentsMargins(0, 0, 0, 0)
        self._cols_lay.setSpacing(6)
        self.scroll_area.setWidget(self._cols_host)
        root.addWidget(self.scroll_area, 1)

        # Bottom Weekly Average Summary Bar
        self.summary_bar = QFrame(self)
        self.summary_bar.setObjectName("nutr_weekly_summary_bar")
        self.summary_bar.setFixedHeight(40)
        sb_lay = QHBoxLayout(self.summary_bar)
        sb_lay.setContentsMargins(12, 0, 12, 0)
        sb_lay.setSpacing(8)

        self._lbl_sum_icon = QLabel(self.summary_bar)
        self._lbl_sum_icon.setFixedSize(14, 14)
        self._lbl_sum_title = QLabel("میانگین هفتگی:", self.summary_bar)
        self._lbl_sum_kcal = QLabel(_ltr("0 kcal"), self.summary_bar)
        self._lbl_sum_p = QLabel(_ltr("پروتئین 0g"), self.summary_bar)
        self._lbl_sum_c = QLabel(_ltr("کربوهیدرات 0g"), self.summary_bar)
        self._lbl_sum_f = QLabel(_ltr("چربی 0g"), self.summary_bar)
        self._lbl_sum_meals = QLabel("تعداد وعده ثبت‌شده: 0", self.summary_bar)

        sb_lay.addWidget(self._lbl_sum_icon)
        sb_lay.addWidget(self._lbl_sum_title)
        sb_lay.addWidget(self._lbl_sum_kcal)
        sb_lay.addWidget(self._lbl_sum_p)
        sb_lay.addWidget(self._lbl_sum_c)
        sb_lay.addWidget(self._lbl_sum_f)
        sb_lay.addStretch(1)
        sb_lay.addWidget(self._lbl_sum_meals)
        root.addWidget(self.summary_bar)

        self.apply_theme(self._tok)

    def set_days_data(
        self,
        days_data: List[dict],
        targets: dict,
        food_lookup: dict,
        active_day_idx: int = 0,
    ) -> None:
        self._days_data = list(days_data or [])
        self._targets = dict(targets or {})
        self._food_lookup = food_lookup or {}
        self._active_day_idx = max(0, min(len(self._days_data) - 1, int(active_day_idx))) if self._days_data else 0

        self._lbl_board_title.setText(f"نمای هفتگی — {len(self._days_data)} روزه")
        self._lbl_tgt_pill.setText(f"هدف روزانه: {_ltr(_fmt_int(self._targets.get('calories', 0)) + ' kcal')}")

        _clear_layout_immediate(self._cols_lay)
        self._columns.clear()
        for i, d in enumerate(self._days_data):
            col = _NutritionKanbanDayColumn(i, d, self._targets, self._food_lookup, active=(i == self._active_day_idx), parent=self._cols_host)
            col.day_clicked.connect(self.day_clicked.emit)
            col.meal_dropped.connect(self._on_meal_dropped)
            col.day_reordered.connect(self.days_reordered.emit)
            col.apply_theme(self._tok)
            self._columns.append(col)
            self._cols_lay.addWidget(col, 1)

        self._refresh_weekly_summary()

    def _on_meal_dropped(self, f_day: int, f_meal: str, t_day: int, t_meal: str, is_copy: bool) -> None:
        if is_copy:
            self.meal_copied.emit(f_day, f_meal, t_day, t_meal)
        else:
            self.meal_moved.emit(f_day, f_meal, t_day, t_meal)

    def _refresh_weekly_summary(self) -> None:
        n_days = len(self._days_data)
        if n_days == 0:
            self._lbl_sum_kcal.setText(_ltr("0 kcal"))
            self._lbl_sum_p.setText(_ltr("پروتئین 0g"))
            self._lbl_sum_c.setText(_ltr("کربوهیدرات 0g"))
            self._lbl_sum_f.setText(_ltr("چربی 0g"))
            self._lbl_sum_meals.setText("تعداد وعده ثبت‌شده: 0")
            return

        tot_cal = tot_p = tot_c = tot_f = 0.0
        meals_with_items = 0
        for d in self._days_data:
            meals_raw = d.get("meals") or {}
            if isinstance(meals_raw, dict):
                for entry in meals_raw.values():
                    it_list = entry.get("items") if isinstance(entry, dict) else entry
                    if it_list:
                        meals_with_items += 1
                        mm = _sum_items_macros(list(it_list), self._food_lookup)
                        tot_cal += mm["calories"]
                        tot_p += mm["protein_g"]
                        tot_c += mm["carbs_g"]
                        tot_f += mm["fat_g"]

        self._lbl_sum_kcal.setText(_ltr(f"{_fmt_int(tot_cal / n_days)} kcal"))
        self._lbl_sum_p.setText(f"پروتئین {_ltr(f'{_fmt_int(tot_p / n_days)}g')}")
        self._lbl_sum_c.setText(f"کربوهیدرات {_ltr(f'{_fmt_int(tot_c / n_days)}g')}")
        self._lbl_sum_f.setText(f"چربی {_ltr(f'{_fmt_int(tot_f / n_days)}g')}")
        self._lbl_sum_meals.setText(f"تعداد وعده ثبت‌شده: {meals_with_items}")

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok
        mc = _macro_colors(tok)

        self._top_bar.setStyleSheet(f"""
            QFrame#nutr_kanban_topbar {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 9px;
            }}
        """)
        self._lbl_board_title.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self._lbl_tgt_pill.setStyleSheet(f"""
            background-color: {tok["emerald_bg"]};
            color: {tok["emerald"]};
            border: 1px solid {tok["emerald_bd"]};
            border-radius: 8px;
            padding: 1px 8px;
            font-size: 10px;
            font-weight: bold;
        """)
        self._lbl_drag_hint.setStyleSheet(f"color: {tok['muted']}; font-size: 9px; background: transparent; border: none;")
        self._lbl_legend_p.setStyleSheet(f"color: {mc['protein']['fg']}; font-size: 9px; font-weight: bold; background: transparent; border: none;")
        self._lbl_legend_c.setStyleSheet(f"color: {mc['carbs']['fg']}; font-size: 9px; font-weight: bold; background: transparent; border: none;")
        self._lbl_legend_f.setStyleSheet(f"color: {mc['fat']['fg']}; font-size: 9px; font-weight: bold; background: transparent; border: none;")

        self.scroll_area.setStyleSheet(f"QScrollArea#nutr_kanban_scroll {{ background: transparent; border: none; }} {_slim_scrollbar_qss(tok)}")
        self._cols_host.setStyleSheet("QWidget#nutr_kanban_cols_host { background: transparent; }")

        self.summary_bar.setStyleSheet(f"""
            QFrame#nutr_weekly_summary_bar {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 10px;
            }}
        """)
        self._lbl_sum_icon.setPixmap(_make_vector_pixmap(_draw_chart_bars, 14, str(tok["emerald"])))
        self._lbl_sum_title.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")
        self._lbl_sum_kcal.setStyleSheet(f"""
            background-color: {tok["emerald_bg"]};
            color: {tok["emerald"]};
            border: 1px solid {tok["emerald_bd"]};
            border-radius: 8px;
            padding: 1px 8px;
            font-size: 10px;
            font-weight: bold;
        """)
        self._lbl_sum_p.setStyleSheet(f"color: {mc['protein']['fg']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._lbl_sum_c.setStyleSheet(f"color: {mc['carbs']['fg']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._lbl_sum_f.setStyleSheet(f"color: {mc['fat']['fg']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
        self._lbl_sum_meals.setStyleSheet(f"color: {tok['text_soft']}; font-size: 10px; font-weight: bold; background: transparent; border: none;")

        for col in self._columns:
            col.apply_theme(tok)


# =========================================================================
# 8. WaterAndGeneralNotesDialog
# =========================================================================

class WaterAndGeneralNotesDialog(QDialog):
    """RTL dialog for optional daily water target (liters) and general nutrition plan notes."""

    def __init__(
        self,
        water_target_liters: Optional[float] = None,
        general_notes: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("water_and_notes_dialog")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setWindowTitle("هدف آب و یادداشت کلی رژیم")
        self.setMinimumWidth(420)
        self.setModal(True)

        self._tok = get_studio_tokens()
        self._preset_buttons: Dict[float, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        # ---- Water Target Section ----
        water_hdr = QHBoxLayout()
        water_hdr.setSpacing(6)
        self._lbl_water_icon = QLabel(self)
        self._lbl_water_icon.setFixedSize(16, 16)
        self._lbl_water_title = QLabel("هدف مصرف آب روزانه (لیتر)", self)
        water_hdr.addWidget(self._lbl_water_icon)
        water_hdr.addWidget(self._lbl_water_title, 1)
        root.addLayout(water_hdr)

        w_row = QHBoxLayout()
        w_row.setSpacing(8)
        self.spin_water = QDoubleSpinBox(self)
        self.spin_water.setObjectName("spin_water_target")
        self.spin_water.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.spin_water.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin_water.setRange(0.0, 15.0)
        self.spin_water.setSingleStep(0.5)
        self.spin_water.setDecimals(1)
        self.spin_water.setSpecialValueText("ثبت‌نشده")
        self.spin_water.setSuffix(" لیتر")
        self.spin_water.setFixedHeight(32)
        self.spin_water.setMinimumWidth(142)
        self.spin_water.setValue(float(water_target_liters) if water_target_liters and water_target_liters > 0 else 0.0)
        self.spin_water.valueChanged.connect(lambda _v: self._refresh_preset_styles())
        w_row.addWidget(self.spin_water)

        for val in (2.0, 2.5, 3.0, 3.5, 4.0):
            lbl = _fmt_num(val)
            b = QPushButton(f"{_ltr(lbl)} لیتر", self)
            b.setObjectName(f"water_preset_{str(val).replace('.', '_')}")
            b.setFixedHeight(28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=val: self.spin_water.setValue(v))
            self._preset_buttons[val] = b
            w_row.addWidget(b)
        root.addLayout(w_row)

        # ---- General Notes Section ----
        notes_hdr = QHBoxLayout()
        notes_hdr.setSpacing(6)
        self._lbl_notes_icon = QLabel(self)
        self._lbl_notes_icon.setFixedSize(15, 15)
        self._lbl_notes_title = QLabel("یادداشت کلی رژیم غذایی", self)
        notes_hdr.addWidget(self._lbl_notes_icon)
        notes_hdr.addWidget(self._lbl_notes_title, 1)
        root.addLayout(notes_hdr)

        self.txt_notes = QTextEdit(self)
        self.txt_notes.setObjectName("txt_general_plan_notes")
        self.txt_notes.setPlaceholderText("توضیحات، زمان‌بندی یا نکات کلی برنامه برای ورزشکار")
        self.txt_notes.setMinimumHeight(112)
        self.txt_notes.setPlainText(str(general_notes or ""))
        root.addWidget(self.txt_notes, 1)

        # ---- Footer Buttons ----
        ftr = QHBoxLayout()
        ftr.setSpacing(8)
        self.btn_clear_water = QPushButton("حذف هدف آب", self)
        self.btn_clear_water.setFixedHeight(32)
        self.btn_clear_water.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_water.clicked.connect(lambda: self.spin_water.setValue(0.0))

        self.btn_cancel = QPushButton("انصراف", self)
        self.btn_cancel.setObjectName("water_dlg_cancel_btn")
        self.btn_cancel.setFixedHeight(34)
        self.btn_cancel.setMinimumWidth(88)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_save = QPushButton("ثبت تنظیمات", self)
        self.btn_save.setObjectName("water_dlg_save_btn")
        self.btn_save.setFixedHeight(34)
        self.btn_save.setMinimumWidth(116)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self.accept)

        ftr.addWidget(self.btn_clear_water)
        ftr.addStretch(1)
        ftr.addWidget(self.btn_cancel)
        ftr.addWidget(self.btn_save)
        root.addLayout(ftr)

        self.btn_save.setDefault(True)
        self.btn_save.setFocus()
        self.apply_theme(self._tok)

    def get_values(self) -> Tuple[Optional[float], str]:
        w = round(float(self.spin_water.value()), 2)
        water_opt: Optional[float] = w if w > 0.0 else None
        return water_opt, self.txt_notes.toPlainText().strip()

    def _refresh_preset_styles(self) -> None:
        tok = self._tok or get_studio_tokens()
        cur = float(self.spin_water.value())
        for val, btn in self._preset_buttons.items():
            is_sel = abs(cur - val) < 0.05
            if is_sel:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {tok["sky_bg"]};
                        color: {tok["sky"]};
                        border: 1px solid {tok["sky_bd"]};
                        border-radius: 7px;
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 7px;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {tok["surface2"]};
                        color: {tok["text_soft"]};
                        border: 1px solid {tok["border"]};
                        border-radius: 7px;
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 7px;
                    }}
                    QPushButton:hover {{
                        border-color: {tok["sky_bd"]};
                        color: {tok["sky"]};
                    }}
                """)

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        self._tok = tok
        self.setStyleSheet(f"""
            QDialog#water_and_notes_dialog {{
                background-color: {tok["surface"]};
                color: {tok["text"]};
            }}
        """)
        self._lbl_water_icon.setPixmap(_make_vector_pixmap(_draw_droplet, 16, str(tok["sky"])))
        self._lbl_water_title.setStyleSheet(f"color: {tok['text']}; font-size: 12px; font-weight: bold; background: transparent; border: none;")
        self._lbl_notes_icon.setPixmap(_make_vector_pixmap(_draw_note, 15, str(tok["amber"])))
        self._lbl_notes_title.setStyleSheet(f"color: {tok['text']}; font-size: 12px; font-weight: bold; background: transparent; border: none;")

        self.spin_water.setStyleSheet(f"""
            QDoubleSpinBox#spin_water_target {{
                background-color: {tok["input_bg"]};
                color: {tok["text"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 7px;
                padding: 2px 28px 2px 8px;
                font-size: 11px;
                font-weight: bold;
            }}
            QDoubleSpinBox#spin_water_target:focus {{
                border-color: {tok["sky"]};
            }}
            QDoubleSpinBox#spin_water_target::up-button {{
                subcontrol-origin: border;
                subcontrol-position: top right;
                width: 22px;
                margin-top: 2px;
                margin-right: 2px;
                background-color: {tok["surface2"]};
                border: none;
                border-top-right-radius: 5px;
            }}
            QDoubleSpinBox#spin_water_target::down-button {{
                subcontrol-origin: border;
                subcontrol-position: bottom right;
                width: 22px;
                margin-bottom: 2px;
                margin-right: 2px;
                background-color: {tok["surface2"]};
                border: none;
                border-bottom-right-radius: 5px;
            }}
            QDoubleSpinBox#spin_water_target::up-button:hover,
            QDoubleSpinBox#spin_water_target::down-button:hover {{
                background-color: {tok["surface3"]};
            }}
        """)
        self.txt_notes.setStyleSheet(f"""
            QTextEdit#txt_general_plan_notes {{
                background-color: {tok["input_bg"]};
                color: {tok["text"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 8px;
                padding: 8px;
                font-size: 11px;
            }}
            QTextEdit#txt_general_plan_notes:focus {{
                border-color: {tok["accent_bd"]};
            }}
        """)
        self.btn_clear_water.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {tok["muted"]};
                border: 1px solid {tok["border"]};
                border-radius: 7px;
                font-size: 10px;
                padding: 0px 10px;
            }}
            QPushButton:hover {{
                color: {tok["rose"]};
                border-color: {tok["rose_bd"]};
            }}
        """)
        self.btn_cancel.setStyleSheet(f"""
            QPushButton#water_dlg_cancel_btn {{
                background-color: {tok["surface2"]};
                color: {tok["text_soft"]};
                border: 1px solid {tok["border_strong"]};
                border-radius: 8px;
                font-size: 11px;
                font-weight: bold;
                padding: 0px 14px;
            }}
            QPushButton#water_dlg_cancel_btn:hover {{
                color: {tok["text"]};
            }}
        """)
        self.btn_save.setStyleSheet(f"""
            QPushButton#water_dlg_save_btn {{
                background-color: {tok["crimson"]};
                color: #FFFFFF;
                border: 1px solid {tok["crimson"]};
                border-radius: 8px;
                font-size: 11px;
                font-weight: bold;
                padding: 0px 16px;
            }}
            QPushButton#water_dlg_save_btn:hover {{
                background-color: {tok["accent_hover"]};
            }}
        """)
        self._refresh_preset_styles()
