# -*- coding: utf-8 -*-
"""
nemov/views/nutrition_editor_view.py
Redesigned Nemov Nutrition Studio (Model 3 Final + Weekly Kanban).

Features:
- Compact Top Bar with UndoRedoRockerWidget, Reset, New Plan, Templates, Food Bank.
- Unified Smart Header (title, single unified athlete picker, templates, goal, days mode,
  adaptive HealthSeverityHeaderWidget + collapsible 3-column drawer, and collapsed-rail
  macro summary pill visible only when the right rail is collapsed).
- Workspace strip with AnimatedRailToggleButton (right of Day 1), DraggableDayTabBar,
  and SlidingViewSwitcher (Single-Day / Weekly Kanban).
- Collapsible QuickFoodLibraryRail (340px) housing CollapsibleMacroRingsCard + virtualized
  Food Bank with category strip, health badges, ordered multi-select batch add, and custom food.
- Single-Day view with 6 consecutive MealAccordionCards (active meal highlighted, expandable
  meal-level coach note boxes closed by default, silent preservation of legacy item.notes).
- Weekly Kanban view with cross-day meal drag-and-drop (Move / Ctrl=Copy), day reorder,
  horizontal calorie & P/C/F stacked bars, and weekly average summary bar.
- Footer with WaterAndGeneralNotesDialog trigger pill, Save Template, and Assign Plan
  (zero duplicate athlete dropdown in footer).
- Full API continuity for MainWindow, DraftService, templates, undo/redo, and legacy callers.
"""
from __future__ import annotations

import copy
import traceback
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nemov.services.draft_service import DebouncedDraftBinder
from nemov.services.member_service import MemberService
from nemov.services.nutrition_service import NutritionService
from nemov.utils.nutrition_helpers import (
    DAYS_MODE_OPTIONS,
    MEAL_SLOT_BY_KEY,
    MEAL_SLOTS,
    NUTRITION_GOAL_BY_KEY,
    NUTRITION_GOAL_OPTIONS,
    collect_nutrition_validation_errors,
    find_gap_filler_candidates,
    format_meal_db_name,
    get_day_names_for_mode,
    parse_meal_db_name,
    parse_nutrition_amount,
    to_fa_digits,
)
from nemov.utils.theme_manager import ThemeManager
from nemov.utils.workout_helpers import classify_member_health_alerts
from nemov.views.components.day_management_dialogs import (
    DayIncreaseChoiceDialog,
    DaySelectionReductionDialog,
)
from nemov.views.components.draft_banner import DraftBanner
from nemov.views.components.nutrition_studio_widgets import (
    AnimatedRailToggleButton,
    DraggableDayTabBar,
    HealthSeverityHeaderWidget,
    MealPillTabBar,
    NoWheelComboBox,
    NoWheelEventFilter,
    NutritionFoodRowCard,
    NutritionTableHeader,
    NutritionWeeklyKanbanWidget,
    QuickFoodLibraryRail,
    SlidingViewSwitcher,
    SmartValidationCallout,
    WaterAndGeneralNotesDialog,
    _draw_droplet,
    _food_to_dict,
    _ltr,
    _macro_colors,
    _sum_items_macros,
    get_studio_tokens,
)
from nemov.views.components.searchable_combo_box import SearchableComboBox
from nemov.views.components.undo_delete_banner import UndoDeleteBanner
from nemov.views.components.undo_redo_rocker import UndoRedoRockerWidget
from nemov.views.components.unregistered_items_dialog import UnregisteredItemsDialog
from nemov.views.components.workout_studio_widgets import (
    _clear_layout_immediate,
    _draw_check_mark,
    _draw_chevron_up,
    _draw_note,
    _draw_plus,
    _make_vector_icon,
    _slim_scrollbar_qss,
)

_RAIL_WIDTH = 340
_FA_AR_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_MEAL_KEYS: Tuple[str, ...] = tuple(s["key"] for s in MEAL_SLOTS)
_GOAL_PILL_OPTIONS: Tuple[Tuple[str, str], ...] = (
    ("muscle_gain", "عضله‌سازی"),
    ("weight_loss", "چربی‌سوزی"),
    ("weight_gain", "افزایش وزن"),
    ("maintenance", "تثبیت وزن"),
)


def _fmt_int_plain(value: float) -> str:
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return "0"


def _fmt_water(value: float) -> str:
    v = float(value)
    if abs(v - round(v)) < 0.05:
        return str(int(round(v)))
    return f"{v:.1f}"


def _extract_digits_int(text: str) -> int:
    raw = str(text or "").translate(_FA_AR_DIGITS)
    digits = "".join(ch for ch in raw if ch.isdigit())
    try:
        return int(digits) if digits else 0
    except ValueError:
        return 0


def _empty_day_dict(day_name: str) -> Dict[str, Any]:
    return {
        "name": str(day_name or ""),
        "meals": {mk: {"items": [], "notes": ""} for mk in _MEAL_KEYS},
    }


def _day_item_count(day_data: dict) -> int:
    if not isinstance(day_data, dict):
        return 0
    meals = day_data.get("meals") or {}
    total = 0
    if isinstance(meals, dict):
        for entry in meals.values():
            items = entry.get("items") if isinstance(entry, dict) else entry
            if isinstance(items, (list, tuple)):
                total += len(items)
    elif isinstance(meals, list):
        for entry in meals:
            items = entry.get("items") if isinstance(entry, dict) else []
            if isinstance(items, (list, tuple)):
                total += len(items)
    return total


def _day_has_content(day_data: dict) -> bool:
    if not isinstance(day_data, dict):
        return False
    meals = day_data.get("meals") or {}
    if isinstance(meals, dict):
        for entry in meals.values():
            if isinstance(entry, dict):
                if entry.get("items") or str(entry.get("notes") or "").strip():
                    return True
            elif entry:
                return True
    return False


# =========================================================================
# LIGHTWEIGHT COMPATIBILITY ADAPTERS (For external callers & tests)
# =========================================================================

class _MealItemFieldProxy:
    """Minimal widget-like proxy reading/writing a field on a meal item dict."""

    def __init__(self, editor: "NutritionEditorView", day_idx: int, meal_key: str, row_idx: int, field: str):
        self._editor = editor
        self._day_idx = day_idx
        self._meal_key = meal_key
        self._row_idx = row_idx
        self._field = field

    def _item(self) -> Optional[dict]:
        if 0 <= self._day_idx < len(self._editor._days_data):
            entry = (self._editor._days_data[self._day_idx].get("meals") or {}).get(self._meal_key)
            if isinstance(entry, dict):
                items = entry.get("items") or []
                if 0 <= self._row_idx < len(items):
                    return items[self._row_idx]
        return None

    def currentData(self):
        it = self._item()
        return it.get("food_id") if it else None

    def currentText(self) -> str:
        it = self._item()
        if not it:
            return ""
        return str(it.get("food_text") or it.get("custom_food_name") or "")

    def text(self) -> str:
        it = self._item()
        if not it:
            return ""
        if self._field == "amount":
            return str(it.get("amount", 1.0))
        return str(it.get(self._field, "") or "")

    def setText(self, val: str) -> None:
        it = self._item()
        if it is None:
            return
        if self._field == "amount":
            it["amount"] = parse_nutrition_amount(val, default=0.0)
        else:
            it[self._field] = str(val or "")
        self._editor._snapshot_change()
        self._editor._refresh_views()


class _MealTableAdapter:
    """QTableWidget-like compatibility facade over a single meal's canonical item list."""

    def __init__(self, editor: "NutritionEditorView", day_idx: int, meal_key: str):
        self._editor = editor
        self.day_idx = int(day_idx)
        self.meal_key = str(meal_key)

    def _entry(self) -> Optional[dict]:
        if 0 <= self.day_idx < len(self._editor._days_data):
            return self._editor._days_data[self.day_idx].setdefault("meals", {}).setdefault(
                self.meal_key, {"items": [], "notes": ""}
            )
        return None

    def rowCount(self) -> int:
        entry = self._entry()
        return len(entry.get("items") or []) if entry else 0

    def setRowCount(self, count: int) -> None:
        entry = self._entry()
        if entry is not None and count == 0:
            entry["items"] = []
            self._editor._refresh_views()

    def insertRow(self, idx: int) -> None:
        entry = self._entry()
        if entry is not None:
            items = entry.setdefault("items", [])
            items.insert(max(0, min(len(items), idx)), self._editor._blank_item_dict())

    def removeRow(self, idx: int) -> None:
        entry = self._entry()
        if entry is not None:
            items = entry.get("items") or []
            if 0 <= idx < len(items):
                items.pop(idx)
                self._editor._snapshot_change()
                self._editor._refresh_views()

    def cellWidget(self, row: int, col: int):
        if row < 0 or row >= self.rowCount():
            return None
        field = {0: "food", 1: "amount", 2: "calories", 3: "notes"}.get(col)
        if not field:
            return None
        return _MealItemFieldProxy(self._editor, self.day_idx, self.meal_key, row, field)


class _NutritionTabsAdapter:
    """Lightweight QTabWidget-like compatibility adapter for self.tabs."""

    def __init__(self, editor: "NutritionEditorView"):
        self._editor = editor

    def count(self) -> int:
        return len(self._editor._days_data)

    def currentIndex(self) -> int:
        return self._editor._active_day_idx

    def setCurrentIndex(self, idx: int) -> None:
        self._editor._select_day(idx, switch_to_day_view=False)

    def tabText(self, idx: int) -> str:
        if 0 <= idx < len(self._editor._days_data):
            return str(self._editor._days_data[idx].get("name") or "")
        return ""

    def setTabText(self, idx: int, text: str) -> None:
        if 0 <= idx < len(self._editor._days_data):
            self._editor._days_data[idx]["name"] = str(text or "").replace("📅", "").strip()
            self._editor._rebuild_day_tabs()


class _EnterConfirmFilter(QObject):
    """Confirms fixed SmartValidationCallout when user presses Enter inside an input."""

    def __init__(self, editor: "NutritionEditorView"):
        super().__init__(editor)
        self._editor = editor

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            callout = getattr(self._editor, "validation_callout", None)
            if callout is not None and callout.isVisible() and callout.is_fixed_state:
                self._editor._confirm_current_validation_fix()
                return True
        return super().eventFilter(obj, event)


# =========================================================================
# MAIN NUTRITION EDITOR VIEW (Model 3 Final + Weekly Kanban)
# =========================================================================

class NutritionEditorView(QWidget):
    manage_templates_requested = pyqtSignal()
    open_food_bank_requested = pyqtSignal()
    back_requested = pyqtSignal()

    GOAL_MACRO_FACTORS: Dict[str, Dict[str, float]] = {
        g["key"]: {
            "protein": float(g["protein_factor"]),
            "carbs": float(g["carbs_factor"]),
            "fat": float(g["fat_factor"]),
        }
        for g in NUTRITION_GOAL_OPTIONS
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("nutrition_studio_root")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self.editing_plan_id: Optional[int] = None
        self._prev_days_mode: str = "7_days"
        self._days_data: List[Dict[str, Any]] = [
            _empty_day_dict(name) for name in get_day_names_for_mode(self._prev_days_mode)
        ]
        self._days_cache: Dict[str, list] = {}
        self._active_day_idx: int = 0
        self._active_meal_key: str = "breakfast"
        self._view_mode: str = "day"  # "day" | "board"
        self._rail_visible: bool = True

        self._water_target_liters: Optional[float] = None
        self._general_notes: str = ""
        self._current_member_tdee: int = 0
        self._current_member_weight_kg: float = 0.0
        self._last_synced_member_id: Optional[int] = None

        self._foods_cache: List[dict] = []
        self._foods_by_id: Dict[int, dict] = {}
        self._foods_cache_by_id: Dict[int, Any] = {}
        self._health_summary: Dict[str, Any] = {
            "total": 0, "critical": [], "joint": [], "other": [], "all": [], "caution_tokens": set()
        }

        self._undo_stack: List[dict] = []
        self._redo_stack: List[dict] = []
        self._undo_buttons: List[Any] = []
        self._redo_buttons: List[Any] = []
        self._is_undoing_redoing: bool = False
        self._loading_plan: bool = False
        self._syncing_cards: bool = False

        self.meal_cards: Dict[str, Any] = {}
        self.goal_buttons: Dict[str, QPushButton] = {}
        self._active_row_cards: List[NutritionFoodRowCard] = []
        self._meal_note_open_by_key: Dict[str, bool] = {}
        self.meal_tables: List[Tuple[str, _MealTableAdapter]] = []
        self._meal_expanded_state: Dict[str, bool] = {mk: (mk == "breakfast") for mk in _MEAL_KEYS}

        # Smart Validation state
        self._val_errors: List[dict] = []
        self._val_idx: int = 0
        self._val_mode: str = "assign"
        self._val_active_target: Optional[QWidget] = None

        self._wheel_filter = NoWheelEventFilter(self)
        self._enter_filter = _EnterConfirmFilter(self)

        self.init_ui()
        self.tabs = _NutritionTabsAdapter(self)
        self._reload_foods_cache()
        self._rebuild_meal_adapters()
        self._refresh_views()
        self.apply_theme()

        self._last_state = self._capture_state()
        self._baseline_state = self._comparable_draft_state(self._capture_draft_payload())
        self._empty_comparable_state = dict(self._baseline_state)
        self._update_undo_redo_ui()

        self._draft_binder = DebouncedDraftBinder(
            parent=self,
            section="nutrition_editor",
            section_title="برنامه‌ریزی تغذیه",
            get_payload_fn=self._capture_draft_payload,
            is_dirty_fn=self.has_unfinished_work,
            get_meta_fn=self._get_draft_meta,
            debounce_ms=3000,
        )
        self._draft_binder.banner_state_changed.connect(self._sync_draft_banner)
        self.draft_banner.dismiss_clicked.connect(self._draft_binder.dismiss_banner)

        QShortcut(QKeySequence("Ctrl+Z"), self, self.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self.redo)

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    def _on_theme_changed(self, _theme_key: str) -> None:
        try:
            self.apply_theme()
        except RuntimeError:
            pass

    def _apply_theme_style(self) -> None:
        self.apply_theme()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.load_members_dropdown()
        self.load_template_dropdown()
        self._reload_foods_cache()
        self._refresh_member_health()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "validation_callout") and self.validation_callout.isVisible():
            self.validation_callout.reposition()
        if hasattr(self, "_toast_lbl") and self._toast_lbl.isVisible():
            self._position_toast()

    # =====================================================================
    # UI CONSTRUCTION
    # =====================================================================

    def init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(8)

        # ---- Top Bar (Compact) ----
        top_bar = QHBoxLayout()
        top_bar.setSpacing(7)

        self.btn_back = QPushButton("بازگشت به صفحه قبل", self)
        self.btn_back.setObjectName("back_button")
        self.btn_back.setFixedHeight(32)
        self.btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back.clicked.connect(self.back_requested.emit)

        self.lbl_header_title = QLabel("برنامه‌ریزی تغذیه", self)
        self.lbl_header_title.setObjectName("h1")

        self.btn_reset = QPushButton("بازنشانی تغییرات", self)
        self.btn_reset.setObjectName("secondary_button")
        self.btn_reset.setFixedHeight(32)
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.setEnabled(False)
        self.btn_reset.clicked.connect(self.revert_changes)

        self.btn_new_plan = QPushButton("رژیم جدید", self)
        self.btn_new_plan.setObjectName("secondary_button")
        self.btn_new_plan.setFixedHeight(32)
        self.btn_new_plan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_plan.clicked.connect(lambda: self.reset_form(clear_draft=True))

        self.btn_manage_tpl = QPushButton("مدیریت الگوها", self)
        self.btn_manage_tpl.setObjectName("secondary_button")
        self.btn_manage_tpl.setFixedHeight(32)
        self.btn_manage_tpl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manage_tpl.clicked.connect(self.manage_templates_requested.emit)

        self.btn_food_bank = QPushButton("بانک مواد غذایی", self)
        self.btn_food_bank.setObjectName("secondary_button")
        self.btn_food_bank.setFixedHeight(32)
        self.btn_food_bank.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_food_bank.clicked.connect(self.open_food_bank_requested.emit)

        top_bar.addWidget(self.btn_back)
        top_bar.addWidget(self.lbl_header_title)
        top_bar.addStretch(1)
        top_bar.addWidget(self.btn_reset)
        top_bar.addWidget(self.btn_new_plan)
        top_bar.addWidget(self.btn_manage_tpl)
        top_bar.addWidget(self.btn_food_bank)
        root.addLayout(top_bar)

        # ---- Banners ----
        self.draft_banner = DraftBanner(self)
        self.draft_banner.discard_clicked.connect(self._discard_active_draft)
        root.addWidget(self.draft_banner)

        self.undo_delete_banner = UndoDeleteBanner(self)
        root.addWidget(self.undo_delete_banner)

        # ---- Unified Smart Header (Workout-inspired 2-row layout) ----
        self.header_card = QFrame(self)
        self.header_card.setObjectName("nutr_header_card")
        hdr_lay = QVBoxLayout(self.header_card)
        hdr_lay.setContentsMargins(11, 8, 11, 8)
        hdr_lay.setSpacing(6)

        # Row 1: 4 roomy inputs (NO visible goal dropdown!)
        r1 = QHBoxLayout()
        r1.setSpacing(7)

        lbl_title = QLabel("عنوان:", self.header_card)
        lbl_title.setObjectName("nutr_field_label")
        self.txt_title = QLineEdit(self.header_card)
        self.txt_title.setObjectName("nutr_title_input")
        self.txt_title.setFixedHeight(32)
        self.txt_title.setMinimumWidth(145)
        self.txt_title.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.txt_title.setPlaceholderText("رژیم افزایش حجم پاک — ۱۲ هفته‌ای")
        self.txt_title.installEventFilter(self._enter_filter)
        self.txt_title.textEdited.connect(self._on_title_edited)

        lbl_member = QLabel("ورزشکار:", self.header_card)
        lbl_member.setObjectName("nutr_field_label")
        self.combo_member_top = SearchableComboBox(self.header_card, placeholder="انتخاب ورزشکار")
        self.combo_member_top.setObjectName("nutr_member_combo")
        self.combo_member_top.setFixedHeight(32)
        self.combo_member_top.setMinimumWidth(135)
        self.combo_member_top.installEventFilter(self._wheel_filter)
        self.combo_member_top.currentIndexChanged.connect(self._on_top_member_changed)
        self.combo_member_top.currentTextChanged.connect(lambda t: self._on_member_text_matched(self.combo_member_top, t))
        # Single unified athlete picker (attribute alias only — NO duplicate footer dropdown!)
        self.combo_member = self.combo_member_top

        lbl_tpl = QLabel("الگو:", self.header_card)
        lbl_tpl.setObjectName("nutr_field_label")
        self.combo_templates = NoWheelComboBox(self.header_card)
        self.combo_templates.setObjectName("nutr_templates_combo")
        self.combo_templates.setFixedHeight(32)
        self.combo_templates.setMinimumWidth(135)
        self.combo_templates.view().setMinimumWidth(240)
        self.combo_templates.installEventFilter(self._wheel_filter)
        self.combo_templates.currentIndexChanged.connect(self.on_template_selected)

        # Hidden compatibility adapter combo bidirectionally synced with Row 2 Goal Pills
        self.combo_goal = NoWheelComboBox(self.header_card)
        self.combo_goal.setObjectName("nutr_goal_combo")
        for g in NUTRITION_GOAL_OPTIONS:
            self.combo_goal.addItem(g["label"], g["key"])
        self.combo_goal.currentIndexChanged.connect(self._on_goal_changed)
        self.combo_goal.hide()

        lbl_days = QLabel("روزها:", self.header_card)
        lbl_days.setObjectName("nutr_field_label")
        self.combo_days = NoWheelComboBox(self.header_card)
        self.combo_days.setObjectName("nutr_days_combo")
        self.combo_days.setFixedHeight(32)
        self.combo_days.setFixedWidth(176)
        self.combo_days.view().setMinimumWidth(210)
        self.combo_days.installEventFilter(self._wheel_filter)
        for mode_key, mode_label in DAYS_MODE_OPTIONS:
            self.combo_days.addItem(f"\u200f{mode_label}", mode_key)
        self.combo_days.currentIndexChanged.connect(self.on_days_pattern_changed)

        r1.addWidget(lbl_title)
        r1.addWidget(self.txt_title, 3)
        r1.addWidget(lbl_member)
        r1.addWidget(self.combo_member_top, 2)
        r1.addWidget(lbl_tpl)
        r1.addWidget(self.combo_templates, 2)
        r1.addWidget(lbl_days)
        r1.addWidget(self.combo_days)
        hdr_lay.addLayout(r1)

        self._hdr_sep = QFrame(self.header_card)
        self._hdr_sep.setFixedHeight(1)
        hdr_lay.addWidget(self._hdr_sep)

        # Row 2: 4 Goal Pills | HealthSeverityHeaderWidget | Borderless Floating Macro Pills
        r2 = QHBoxLayout()
        r2.setSpacing(6)

        goal_wrap = QHBoxLayout()
        goal_wrap.setSpacing(5)
        for g_key, g_label in _GOAL_PILL_OPTIONS:
            btn = QPushButton(g_label, self.header_card)
            btn.setObjectName(f"nutr_goal_pill_{g_key}")
            btn.setFixedHeight(27)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, gk=g_key: self._select_goal(gk))
            self.goal_buttons[g_key] = btn
            goal_wrap.addWidget(btn)
        r2.addLayout(goal_wrap)
        r2.addStretch(1)

        self.health_header = HealthSeverityHeaderWidget(self.header_card)
        r2.addWidget(self.health_header)
        r2.addStretch(1)

        # Borderless floating macro pills (always visible in Row 2 so header never jumps)
        self.collapsed_macro_pill = QFrame(self.header_card)
        self.collapsed_macro_pill.setObjectName("collapsed_macro_summary_pill")
        self.collapsed_macro_pill.setFixedHeight(26)
        self.collapsed_macro_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        cmp_lay = QHBoxLayout(self.collapsed_macro_pill)
        cmp_lay.setContentsMargins(0, 0, 0, 0)
        cmp_lay.setSpacing(5)
        cmp_lay.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self._lbl_cmp_pct = QLabel(_ltr("0%"), self.collapsed_macro_pill)
        self._lbl_cmp_kcal = QLabel(_ltr("0 / 0 kcal"), self.collapsed_macro_pill)
        self._lbl_cmp_p = QLabel(_ltr("P:0/0g"), self.collapsed_macro_pill)
        self._lbl_cmp_c = QLabel(_ltr("C:0/0g"), self.collapsed_macro_pill)
        self._lbl_cmp_f = QLabel(_ltr("F:0/0g"), self.collapsed_macro_pill)
        for lbl in (
            self._lbl_cmp_pct,
            self._lbl_cmp_kcal,
            self._lbl_cmp_p,
            self._lbl_cmp_c,
            self._lbl_cmp_f,
        ):
            lbl.setFixedHeight(26)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            cmp_lay.addWidget(lbl)
        r2.addWidget(self.collapsed_macro_pill)

        # Undo/Redo rocker placed at far left of Header Row 2 (Option 2)
        self.undo_redo_rocker = UndoRedoRockerWidget(height=26, width=132, parent=self.header_card)
        self.undo_redo_rocker.undo_clicked.connect(self.undo)
        self.undo_redo_rocker.redo_clicked.connect(self.redo)
        self.btn_undo = self.undo_redo_rocker.undo_proxy
        self.btn_redo = self.undo_redo_rocker.redo_proxy
        self._undo_buttons = [self.btn_undo]
        self._redo_buttons = [self.btn_redo]
        r2.addWidget(self.undo_redo_rocker)
        hdr_lay.addLayout(r2)

        # Collapsible 3-column medical alerts drawer
        hdr_lay.addWidget(self.health_header.drawer)
        root.addWidget(self.header_card)

        # ---- Split Body (RTL: Right = QuickFoodLibraryRail 340px, Left = Unified Main Card) ----
        workspace = QHBoxLayout()
        workspace.setSpacing(10)
        self._workspace_lay = workspace

        self._rail_host = QWidget(self)
        self._rail_host.setObjectName("nutr_rail_host")
        self._rail_host.setFixedWidth(_RAIL_WIDTH)
        rh_lay = QHBoxLayout(self._rail_host)
        rh_lay.setContentsMargins(0, 0, 0, 0)
        rh_lay.setSpacing(0)
        rh_lay.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.food_rail = QuickFoodLibraryRail(self._rail_host)
        self.food_rail.food_add_requested.connect(self._on_rail_add_single)
        self.food_rail.batch_add_requested.connect(self._on_rail_batch_add)
        self.food_rail.custom_food_requested.connect(self._on_custom_food_requested)
        self.food_rail.tdee_adjusted.connect(self.adjust_tdee)
        self.food_rail.tdee_edited.connect(self._on_manual_tdee_edited)
        self.food_rail.apply_target_to_tdee_clicked.connect(self._sync_tdee_with_macro_target)
        self.food_rail.target_macro_edited.connect(self._on_target_macro_edited)
        self.food_rail.factor_macro_edited.connect(self._on_factor_macro_edited)
        self.food_rail.suggestion_requested.connect(self.show_macro_suggestions)
        self.food_rail.rail_mode_changed.connect(self._on_rail_mode_changed)
        self.food_rail.set_rail_mode("food", animate=False)
        rh_lay.addWidget(self.food_rail)
        workspace.addWidget(self._rail_host)

        # Direct compatibility aliases exposed on NutritionEditorView
        self.rings_card = self.food_rail.rings_card
        self.txt_member_tdee = self.rings_card.txt_member_tdee
        self.btn_tdee_p300 = self.rings_card.btn_tdee_p300
        self.btn_tdee_p500 = self.rings_card.btn_tdee_p500
        self.btn_tdee_m300 = self.rings_card.btn_tdee_m300
        self.btn_tdee_m500 = self.rings_card.btn_tdee_m500
        self.txt_target_p = self.rings_card.txt_target_p
        self.txt_target_c = self.rings_card.txt_target_c
        self.txt_target_f = self.rings_card.txt_target_f
        self.txt_factor_p = self.rings_card.txt_factor_p
        self.txt_factor_c = self.rings_card.txt_factor_c
        self.txt_factor_f = self.rings_card.txt_factor_f
        self.btn_apply_tdee = self.rings_card.btn_apply_tdee
        self.btn_sync_tdee = self.btn_apply_tdee
        self.btn_suggest_gap = self.rings_card.btn_suggest_gap
        self.btn_suggest_p = self.rings_card.btn_suggest_p
        self.btn_suggest_c = self.rings_card.btn_suggest_c
        self.btn_suggest_f = self.rings_card.btn_suggest_f
        self.txt_member_tdee.installEventFilter(self._enter_filter)

        self._rail_anim = QVariantAnimation(self)
        self._rail_anim.setDuration(240)
        self._rail_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._rail_anim.valueChanged.connect(self._on_rail_anim_tick)
        self._rail_anim.finished.connect(self._on_rail_anim_finished)

        # Unified Center Main Card (Shared Toolbar + Single-Day Table / Weekly Kanban Stack)
        self.main_card = QFrame(self)
        self.main_card.setObjectName("studio_main_card")
        mc_lay = QVBoxLayout(self.main_card)
        mc_lay.setContentsMargins(11, 10, 11, 10)
        mc_lay.setSpacing(8)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        self.btn_toggle_rail = AnimatedRailToggleButton(self.main_card)
        self.btn_toggle_rail.setToolTip("نمایش یا مخفی کردن پنل کناری (بانک مواد غذایی و حلقه‌های ماکرو)")
        self.btn_toggle_rail.clicked.connect(lambda: self.toggle_side_rail(animate=True))
        toolbar.addWidget(self.btn_toggle_rail)

        self._tabs_scroll = QScrollArea(self.main_card)
        self._tabs_scroll.setObjectName("nutr_day_tabs_scroll")
        self._tabs_scroll.setWidgetResizable(True)
        self._tabs_scroll.setFixedHeight(36)
        self._tabs_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._tabs_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._tabs_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.day_tabs_bar = DraggableDayTabBar(self._tabs_scroll)
        self.day_tabs_bar.day_selected.connect(lambda idx: self._select_day(idx, switch_to_day_view=False))
        self.day_tabs_bar.day_moved.connect(self._on_day_moved)
        self.day_tabs_bar.day_delete_requested.connect(self._on_day_delete_requested)
        self._tabs_scroll.setWidget(self.day_tabs_bar)
        toolbar.addWidget(self._tabs_scroll, 1)

        self.lbl_board_hdr = QLabel("نمای هفتگی • وعده‌ها را بین روزها بکشید (Ctrl برای کپی)", self.main_card)
        self.lbl_board_hdr.setObjectName("nutr_board_hdr_label")
        self.lbl_board_hdr.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_board_hdr.hide()
        toolbar.addWidget(self.lbl_board_hdr, 1)

        self.view_switcher = SlidingViewSwitcher(self.main_card)
        self.view_switcher.view_changed.connect(self._set_view_mode)
        toolbar.addWidget(self.view_switcher)
        mc_lay.addLayout(toolbar)

        self._main_sep = QFrame(self.main_card)
        self._main_sep.setFixedHeight(1)
        mc_lay.addWidget(self._main_sep)

        self.content_stack = QStackedWidget(self.main_card)
        self.content_stack.setObjectName("nutr_content_stack")

        # --- Page 0: Single-Day Table Workspace ---
        self._day_page = QWidget(self.content_stack)
        self._day_page.setObjectName("nutr_day_page")
        dp_lay = QVBoxLayout(self._day_page)
        dp_lay.setContentsMargins(0, 0, 0, 0)
        dp_lay.setSpacing(7)

        # Meal Bar Row: scrollable MealPillTabBar + Note Toggle + Add Food
        meal_bar = QHBoxLayout()
        meal_bar.setContentsMargins(0, 0, 0, 0)
        meal_bar.setSpacing(6)

        self._meal_pills_scroll = QScrollArea(self._day_page)
        self._meal_pills_scroll.setObjectName("nutr_meal_pills_scroll")
        self._meal_pills_scroll.setWidgetResizable(True)
        self._meal_pills_scroll.setFixedHeight(34)
        self._meal_pills_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._meal_pills_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._meal_pills_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._meal_pills_host = QWidget(self._meal_pills_scroll)
        self._meal_pills_host.setObjectName("nutr_meal_pills_host")
        mph_lay = QHBoxLayout(self._meal_pills_host)
        mph_lay.setContentsMargins(0, 0, 0, 0)
        mph_lay.setSpacing(0)
        self.meal_pill_bar = MealPillTabBar(self._meal_pills_host)
        self.meal_pill_bar.meal_selected.connect(self._on_meal_activated)
        self.meal_pill_bar.meal_moved.connect(
            lambda src, dst: self._on_kanban_meal_moved(self._active_day_idx, src, self._active_day_idx, dst)
        )
        self.meal_pill_bar.meal_copied.connect(
            lambda src, dst: self._on_kanban_meal_copied(self._active_day_idx, src, self._active_day_idx, dst)
        )
        mph_lay.addWidget(self.meal_pill_bar)
        mph_lay.addStretch(1)
        self._meal_pills_scroll.setWidget(self._meal_pills_host)
        meal_bar.addWidget(self._meal_pills_scroll, 1)

        self.btn_meal_note_toggle = QPushButton("یادداشت وعده", self._day_page)
        self.btn_meal_note_toggle.setObjectName("meal_note_toggle_btn")
        self.btn_meal_note_toggle.setFixedHeight(30)
        self.btn_meal_note_toggle.setMinimumWidth(116)
        self.btn_meal_note_toggle.setIconSize(QSize(12, 12))
        self.btn_meal_note_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_meal_note_toggle.setToolTip("مشاهده یا ویرایش یادداشت مربی برای وعده فعال")
        self.btn_meal_note_toggle.clicked.connect(self._toggle_active_meal_note)
        meal_bar.addWidget(self.btn_meal_note_toggle)

        self.btn_meal_add_food = QPushButton("افزودن غذا", self._day_page)
        self.btn_meal_add_food.setObjectName("meal_add_food_btn")
        self.btn_meal_add_food.setFixedHeight(30)
        self.btn_meal_add_food.setMinimumWidth(96)
        self.btn_meal_add_food.setIconSize(QSize(12, 12))
        self.btn_meal_add_food.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_meal_add_food.setToolTip("افزودن غذا به وعده فعال")
        self.btn_meal_add_food.clicked.connect(lambda: self._on_meal_add_food_clicked(self._active_meal_key))
        meal_bar.addWidget(self.btn_meal_add_food)
        dp_lay.addLayout(meal_bar)

        # Collapsible Amber Meal Note Strip (hidden by default)
        self._meal_note_wrap = QWidget(self._day_page)
        self._meal_note_wrap.setObjectName("meal_note_wrap")
        mnw_lay = QVBoxLayout(self._meal_note_wrap)
        mnw_lay.setContentsMargins(0, 0, 0, 0)
        mnw_lay.setSpacing(0)

        self._meal_note_box = QFrame(self._meal_note_wrap)
        self._meal_note_box.setObjectName("meal_note_box")
        mnb_lay = QVBoxLayout(self._meal_note_box)
        mnb_lay.setContentsMargins(8, 5, 8, 5)
        mnb_lay.setSpacing(3)

        self._lbl_meal_note_caption = QLabel("یادداشت مربی برای این وعده:", self._meal_note_box)
        self._lbl_meal_note_caption.setObjectName("meal_note_caption")
        self.txt_meal_note = QTextEdit(self._meal_note_box)
        self.txt_meal_note.setObjectName("meal_note_input")
        self.txt_meal_note.setFixedHeight(34)
        self.txt_meal_note.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.txt_meal_note.setPlaceholderText("نکته یا جایگزین پیشنهادی برای کل این وعده")
        self.txt_meal_note.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.txt_meal_note.textChanged.connect(self._on_active_meal_note_text_changed)
        mnb_lay.addWidget(self._lbl_meal_note_caption)
        mnb_lay.addWidget(self.txt_meal_note)
        mnw_lay.addWidget(self._meal_note_box)
        self._meal_note_wrap.hide()
        dp_lay.addWidget(self._meal_note_wrap)

        # Fixed Column Header
        self.table_header = NutritionTableHeader(self._day_page)
        dp_lay.addWidget(self.table_header)

        # Seamless Scrollable Rows Container
        self._rows_box = QFrame(self._day_page)
        self._rows_box.setObjectName("nutr_rows_box")
        rb_lay = QVBoxLayout(self._rows_box)
        rb_lay.setContentsMargins(8, 8, 8, 8)
        rb_lay.setSpacing(0)

        self.meals_scroll = QScrollArea(self._rows_box)
        self.meals_scroll.setObjectName("nutr_meals_scroll")
        self.meals_scroll.setWidgetResizable(True)
        self.meals_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.meals_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.meals_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.meals_scroll.verticalScrollBar().valueChanged.connect(self._on_meals_scrolled)

        self._meals_host = QWidget(self.meals_scroll)
        self._meals_host.setObjectName("nutr_meals_host")
        self._meals_lay = QVBoxLayout(self._meals_host)
        self._meals_lay.setContentsMargins(0, 0, 0, 0)
        self._meals_lay.setSpacing(6)
        self.meals_scroll.setWidget(self._meals_host)
        rb_lay.addWidget(self.meals_scroll, 1)
        dp_lay.addWidget(self._rows_box, 1)

        # Bottom Meal Summary Footer
        self._meal_sum_bar = QFrame(self._day_page)
        self._meal_sum_bar.setObjectName("nutr_meal_summary_bar")
        self._meal_sum_bar.setFixedHeight(34)
        ms_lay = QHBoxLayout(self._meal_sum_bar)
        ms_lay.setContentsMargins(10, 0, 10, 0)
        ms_lay.setSpacing(6)

        self._lbl_meal_sum_title = QLabel("مجموع وعده ناهار (شنبه): 0 قلم", self._meal_sum_bar)
        self._lbl_meal_sum_title.setObjectName("nutr_meal_sum_title")
        self._lbl_meal_sum_title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._lbl_meal_sum_kcal = QLabel(_ltr("0 kcal"), self._meal_sum_bar)
        self._lbl_meal_sum_p = QLabel(_ltr("P:0g"), self._meal_sum_bar)
        self._lbl_meal_sum_c = QLabel(_ltr("C:0g"), self._meal_sum_bar)
        self._lbl_meal_sum_f = QLabel(_ltr("F:0g"), self._meal_sum_bar)
        for lbl in (
            self._lbl_meal_sum_kcal,
            self._lbl_meal_sum_p,
            self._lbl_meal_sum_c,
            self._lbl_meal_sum_f,
        ):
            lbl.setFixedHeight(24)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        ms_lay.addWidget(self._lbl_meal_sum_title)
        ms_lay.addStretch(1)
        ms_lay.addWidget(self._lbl_meal_sum_kcal)
        ms_lay.addWidget(self._lbl_meal_sum_p)
        ms_lay.addWidget(self._lbl_meal_sum_c)
        ms_lay.addWidget(self._lbl_meal_sum_f)
        dp_lay.addWidget(self._meal_sum_bar)

        self.content_stack.addWidget(self._day_page)

        # --- Page 1: Weekly Kanban View ---
        self.kanban_board = NutritionWeeklyKanbanWidget(self.content_stack)
        self.kanban_board.day_clicked.connect(lambda idx: self._select_day(idx, switch_to_day_view=True))
        self.kanban_board.meal_moved.connect(self._on_kanban_meal_moved)
        self.kanban_board.meal_copied.connect(self._on_kanban_meal_copied)
        self.kanban_board.days_reordered.connect(self._on_day_moved)
        self.content_stack.addWidget(self.kanban_board)

        mc_lay.addWidget(self.content_stack, 1)
        workspace.addWidget(self.main_card, 1)
        root.addLayout(workspace, 1)
        self._sync_collapsed_macro_pill_visibility()

        # ---- Fixed Footer Action Bar (ZERO duplicate athlete dropdown!) ----
        self.footer_card = QFrame(self)
        self.footer_card.setObjectName("nutr_footer_card")
        ftr_lay = QHBoxLayout(self.footer_card)
        ftr_lay.setContentsMargins(12, 8, 12, 8)
        ftr_lay.setSpacing(9)

        self.btn_water_notes = QPushButton("هدف آب و یادداشت کلی رژیم", self.footer_card)
        self.btn_water_notes.setObjectName("btn_water_notes")
        self.btn_water_notes.setFixedHeight(34)
        self.btn_water_notes.setIconSize(QSize(13, 13))
        self.btn_water_notes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_water_notes.setToolTip("تنظیم هدف مصرف آب روزانه و یادداشت کلی برنامه غذایی")
        self.btn_water_notes.clicked.connect(self._open_water_and_notes_dialog)

        self.btn_save_template = QPushButton("ذخیره الگوی رژیم در بانک", self.footer_card)
        self.btn_save_template.setObjectName("secondary_button")
        self.btn_save_template.setFixedHeight(36)
        self.btn_save_template.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_template.clicked.connect(lambda: self.save_plan(auto_reset=True))
        self.btn_save = self.btn_save_template

        self.btn_assign = QPushButton("تخصیص به ورزشکار", self.footer_card)
        self.btn_assign.setObjectName("nutrition_assign_primary_btn")
        self.btn_assign.setFixedHeight(36)
        self.btn_assign.setIconSize(QSize(14, 14))
        self.btn_assign.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_assign.clicked.connect(self.assign_plan)

        ftr_lay.addWidget(self.btn_water_notes)
        ftr_lay.addStretch(1)
        ftr_lay.addWidget(self.btn_save_template)
        ftr_lay.addWidget(self.btn_assign)
        root.addWidget(self.footer_card)

        # Load dropdown data
        self.load_members_dropdown()
        self.load_template_dropdown()

        # Floating Smart Validation Callout & Toast
        self.validation_callout = SmartValidationCallout(self)
        self.validation_callout.prev_clicked.connect(lambda: self._focus_validation_error(self._val_idx - 1))
        self.validation_callout.next_clicked.connect(lambda: self._focus_validation_error(self._val_idx + 1))
        self.validation_callout.fix_confirmed.connect(self._confirm_current_validation_fix)
        self.validation_callout.closed.connect(self._clear_validation_highlights)

        self._toast_lbl = QLabel("", self)
        self._toast_lbl.setObjectName("nutr_toast_lbl")
        self._toast_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._toast_lbl.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(2600)
        self._toast_timer.timeout.connect(self._toast_lbl.hide)

    # =====================================================================
    # THEME STYLING (Dark & Light live switching, Rule 10 compliant)
    # =====================================================================

    def apply_theme(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        mc = _macro_colors(tok)

        self.header_card.setStyleSheet(f"""
            QFrame#nutr_header_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 12px;
            }}
            QLabel#nutr_field_label {{
                color: {tok["muted"]};
                font-size: 11px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLineEdit#nutr_title_input,
            QComboBox#nutr_member_combo,
            QComboBox#nutr_templates_combo,
            QComboBox#nutr_goal_combo,
            QComboBox#nutr_days_combo {{
                background-color: {tok["input_bg"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 8px;
                color: {tok["text"]};
                font-size: 11px;
                font-weight: bold;
                padding: 0px 8px;
            }}
            QLineEdit#nutr_title_input:focus,
            QComboBox#nutr_member_combo:focus,
            QComboBox#nutr_templates_combo:focus,
            QComboBox#nutr_goal_combo:focus,
            QComboBox#nutr_days_combo:focus {{
                border-color: {tok["accent_bd"]};
            }}
            QFrame#collapsed_macro_summary_pill {{
                background: transparent;
                border: none;
            }}
        """)
        self._hdr_sep.setStyleSheet(f"background-color: {tok['border']}; border: none;")
        self._sync_goal_pill_styles(tok)

        self._lbl_cmp_kcal.setStyleSheet(f"""
            background-color: {tok["surface2"]};
            color: {tok["text"]};
            border: 1px solid {tok["border_strong"]};
            border-radius: 8px;
            padding: 0px 8px;
            font-size: 10px;
            font-weight: bold;
        """)
        for lbl, mkey in ((self._lbl_cmp_p, "protein"), (self._lbl_cmp_c, "carbs"), (self._lbl_cmp_f, "fat")):
            lbl.setStyleSheet(f"""
                background-color: {mc[mkey]["bg"]};
                color: {mc[mkey]["fg"]};
                border: 1px solid {mc[mkey]["bd"]};
                border-radius: 8px;
                padding: 0px 8px;
                font-size: 10px;
                font-weight: bold;
            """)

        self.main_card.setStyleSheet(f"""
            QFrame#studio_main_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 12px;
            }}
        """)
        self._main_sep.setStyleSheet(f"background-color: {tok['border']}; border: none;")

        self._tabs_scroll.setStyleSheet(
            f"QScrollArea#nutr_day_tabs_scroll {{ background: transparent; border: none; }} {_slim_scrollbar_qss(tok)}"
        )
        self.lbl_board_hdr.setStyleSheet(
            f"color: {tok['text_soft']}; font-size: 11px; font-weight: bold; background: transparent; border: none;"
        )
        self.content_stack.setStyleSheet("QStackedWidget#nutr_content_stack { background: transparent; border: none; }")
        self._day_page.setStyleSheet("QWidget#nutr_day_page { background: transparent; border: none; }")
        self._meal_pills_scroll.setStyleSheet(
            f"QScrollArea#nutr_meal_pills_scroll {{ background: transparent; border: none; }} {_slim_scrollbar_qss(tok)}"
        )
        self._meal_pills_host.setStyleSheet("QWidget#nutr_meal_pills_host { background: transparent; border: none; }")
        self._meal_note_wrap.setStyleSheet("QWidget#meal_note_wrap { background: transparent; border: none; }")
        self._meal_note_box.setStyleSheet(f"""
            QFrame#meal_note_box {{
                background-color: {tok["amber_bg"]};
                border: 1px solid {tok["amber_bd"]};
                border-radius: 8px;
            }}
        """)
        self._lbl_meal_note_caption.setStyleSheet(
            f"color: {tok['amber']}; font-size: 10px; font-weight: bold; background: transparent; border: none;"
        )
        self.txt_meal_note.setStyleSheet(f"""
            QTextEdit#meal_note_input {{
                background-color: {tok["input_bg"]};
                color: {tok["text"]};
                border: 1px solid {tok["amber_bd"]};
                border-radius: 6px;
                font-size: 11px;
                padding: 3px 7px;
            }}
            QTextEdit#meal_note_input:focus {{
                border-color: {tok["amber"]};
            }}
        """)
        self.btn_meal_add_food.setIcon(_make_vector_icon(_draw_plus, 12, str(tok["accent_fg"])))
        self.btn_meal_add_food.setStyleSheet(f"""
            QPushButton#meal_add_food_btn {{
                background-color: {tok["accent"]};
                border: 1px solid {tok["accent"]};
                border-radius: 8px;
                color: {tok["accent_fg"]};
                font-size: 11px;
                font-weight: bold;
                padding: 0px 11px;
            }}
            QPushButton#meal_add_food_btn:hover {{
                background-color: {tok["accent_hover"]};
            }}
        """)
        self._rows_box.setStyleSheet(f"""
            QFrame#nutr_rows_box {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 10px;
            }}
        """)
        self.meals_scroll.setStyleSheet(
            f"QScrollArea#nutr_meals_scroll {{ background: transparent; border: none; }} {_slim_scrollbar_qss(tok)}"
        )
        self._meals_host.setStyleSheet("QWidget#nutr_meals_host { background: transparent; border: none; }")
        self._meal_sum_bar.setStyleSheet(f"""
            QFrame#nutr_meal_summary_bar {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 9px;
            }}
        """)
        self._lbl_meal_sum_title.setStyleSheet(
            f"color: {tok['text_soft']}; font-size: 11px; font-weight: bold; background: transparent; border: none;"
        )
        self._lbl_meal_sum_kcal.setStyleSheet(f"""
            background-color: {mc["kcal"]["bg"]};
            color: {mc["kcal"]["fg"]};
            border: 1px solid {mc["kcal"]["bd"]};
            border-radius: 7px;
            padding: 0px 8px;
            font-size: 10px;
            font-weight: bold;
        """)
        for lbl, mkey in (
            (self._lbl_meal_sum_p, "protein"),
            (self._lbl_meal_sum_c, "carbs"),
            (self._lbl_meal_sum_f, "fat"),
        ):
            lbl.setStyleSheet(f"""
                background-color: {mc[mkey]["bg"]};
                color: {mc[mkey]["fg"]};
                border: 1px solid {mc[mkey]["bd"]};
                border-radius: 7px;
                padding: 0px 8px;
                font-size: 10px;
                font-weight: bold;
            """)

        self._update_rail_toggle_style(tok)
        self.food_rail.apply_theme(tok)
        self.meal_pill_bar.apply_theme(tok)
        self.table_header.apply_theme(tok)
        for rc in self._active_row_cards:
            rc.apply_theme(tok)
        if getattr(self, "_empty_meal_lbl", None) is not None:
            try:
                self._empty_meal_lbl.setStyleSheet(
                    f"color: {tok['muted']}; font-size: 11px; background: transparent; border: none; padding: 28px 16px;"
                )
            except RuntimeError:
                self._empty_meal_lbl = None
        self._sync_meal_note_ui(tok)
        for card in self.meal_cards.values():
            card.apply_theme(tok)
        self.kanban_board.apply_theme(tok)

        self.footer_card.setStyleSheet(f"""
            QFrame#nutr_footer_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 12px;
            }}
            QPushButton#nutrition_assign_primary_btn {{
                background-color: {tok["accent"]};
                border: 1px solid {tok["accent"]};
                border-radius: 9px;
                color: {tok["accent_fg"]};
                font-size: 12px;
                font-weight: bold;
                padding: 0px 18px;
            }}
            QPushButton#nutrition_assign_primary_btn:hover {{
                background-color: {tok["accent_hover"]};
            }}
        """)
        self.btn_assign.setIcon(_make_vector_icon(_draw_check_mark, 14, str(tok["accent_fg"])))
        self._style_water_notes_button(tok)

        self._toast_lbl.setStyleSheet(f"""
            QLabel#nutr_toast_lbl {{
                background-color: {tok["emerald"]};
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                padding: 8px 18px;
                font-size: 12px;
                font-weight: bold;
            }}
        """)
        self._refresh_macro_displays(tok)

    def _select_goal(self, goal_key: str) -> None:
        idx = self.combo_goal.findData(goal_key)
        if idx >= 0:
            if self.combo_goal.currentIndex() != idx:
                self.combo_goal.setCurrentIndex(idx)
            else:
                self._sync_goal_pill_styles()

    def _sync_goal_pill_styles(self, tok: Optional[dict] = None) -> None:
        t = tok if tok is not None else get_studio_tokens()
        cur_goal = self.combo_goal.currentData() or "muscle_gain"
        is_dark = bool(t.get("is_dark", True))
        btn_pad = "0px 10px"
        for gk, btn in self.goal_buttons.items():
            active = (gk == cur_goal)
            if active:
                if is_dark:
                    bg, bd, fg = t["crimson_bg"], t["crimson_bd"], t["rose"]
                else:
                    bg, bd, fg = t["accent_bg"], t["accent_bd"], t["accent"]
                btn.setStyleSheet(f"""
                    QPushButton#nutr_goal_pill_{gk} {{
                        background-color: {bg};
                        border: 1px solid {bd};
                        border-radius: 13px;
                        color: {fg};
                        font-size: 11px;
                        font-weight: bold;
                        padding: {btn_pad};
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton#nutr_goal_pill_{gk} {{
                        background-color: {t["surface2"]};
                        border: 1px solid {t["border_strong"]};
                        border-radius: 13px;
                        color: {t["text_soft"]};
                        font-size: 11px;
                        font-weight: bold;
                        padding: {btn_pad};
                    }}
                    QPushButton#nutr_goal_pill_{gk}:hover {{
                        border-color: {t["accent_bd"]};
                        color: {t["text"]};
                    }}
                """)

    def _sync_collapsed_macro_pill_visibility(self) -> None:
        if not hasattr(self, "collapsed_macro_pill"):
            return
        self.collapsed_macro_pill.setVisible(True)

    def _on_rail_mode_changed(self, _mode: str) -> None:
        self._sync_collapsed_macro_pill_visibility()
        if hasattr(self, "validation_callout") and self.validation_callout.isVisible():
            self.validation_callout.reposition()

    def _style_water_notes_button(self, tok: Optional[dict] = None) -> None:
        t = tok if tok is not None else get_studio_tokens()
        has_water = bool(self._water_target_liters and self._water_target_liters > 0)
        has_notes = bool(self._general_notes.strip())
        if has_water or has_notes:
            bg, fg, bd = t["sky_bg"], t["sky"], t["sky_bd"]
            icon_c = str(t["sky"])
        else:
            bg, fg, bd = t["surface2"], t["text_soft"], t["border_strong"]
            icon_c = str(t["sky"])
        self.btn_water_notes.setIcon(_make_vector_icon(_draw_droplet, 13, icon_c))
        self.btn_water_notes.setStyleSheet(f"""
            QPushButton#btn_water_notes {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {bd};
                border-radius: 17px;
                font-size: 11px;
                font-weight: bold;
                padding: 0px 14px;
            }}
            QPushButton#btn_water_notes:hover {{
                border-color: {t["sky"]};
                color: {t["text"]};
            }}
        """)

    def _update_rail_toggle_style(self, tok: Optional[dict] = None) -> None:
        t = tok if tok is not None else get_studio_tokens()
        if self._rail_visible:
            # Ensure crisp contrast when dark-theme accent is deep crimson (e.g. #8B0000 in crimson_fury)
            if t.get("is_dark") and QColor(str(t["accent"])).lightness() < 110:
                fg = str(t["rose"])
                bg = str(t["crimson_bg"])
                bd = str(t["crimson_bd"])
            else:
                fg = str(t["accent"])
                bg = str(t["accent_bg"])
                bd = str(t["accent_bd"])
            self.btn_toggle_rail.set_icon_color(fg)
            self.btn_toggle_rail.setStyleSheet(f"""
                QPushButton#studio_rail_toggle_btn {{
                    background-color: {bg};
                    border: 1px solid {bd};
                    border-radius: 8px;
                    color: {fg};
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0px 8px;
                }}
            """)
        else:
            self.btn_toggle_rail.set_icon_color(str(t["text_soft"]))
            self.btn_toggle_rail.setStyleSheet(f"""
                QPushButton#studio_rail_toggle_btn {{
                    background-color: {t["surface2"]};
                    border: 1px solid {t["border_strong"]};
                    border-radius: 8px;
                    color: {t["text_soft"]};
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0px 8px;
                }}
                QPushButton#studio_rail_toggle_btn:hover {{
                    border-color: {t["accent_bd"]};
                    color: {t["text"]};
                }}
            """)

    def _show_toast(self, message: str) -> None:
        self._toast_lbl.setText(message)
        self._toast_lbl.adjustSize()
        self._position_toast()
        self._toast_lbl.show()
        self._toast_lbl.raise_()
        self._toast_timer.start()

    def _position_toast(self) -> None:
        w = max(220, self._toast_lbl.sizeHint().width() + 28)
        h = 36
        self._toast_lbl.resize(w, h)
        # Clear both footer card (~62px) and Kanban weekly summary bar (~48px)
        self._toast_lbl.move((self.width() - w) // 2, max(12, self.height() - h - 118))

    # =====================================================================
    # RAIL COLLAPSE ANIMATION & VIEW SWITCHER
    # =====================================================================

    def _on_rail_anim_tick(self, value) -> None:
        w = max(0, int(round(float(value))))
        self._rail_host.setFixedWidth(w)
        self._workspace_lay.setSpacing(int(round(10.0 * w / float(_RAIL_WIDTH))))
        if self.validation_callout.isVisible():
            self.validation_callout.reposition()

    def _on_rail_anim_finished(self) -> None:
        if not self._rail_visible:
            self._rail_host.hide()
            self.food_rail.hide()
            self._workspace_lay.setSpacing(0)
        else:
            self._rail_host.setFixedWidth(_RAIL_WIDTH)
            self._workspace_lay.setSpacing(10)
        self._sync_collapsed_macro_pill_visibility()
        if self.validation_callout.isVisible():
            self.validation_callout.reposition()

    def set_side_rail_visible(self, visible: bool, animate: bool = True) -> None:
        target = bool(visible)
        if self._rail_anim.state() == QVariantAnimation.State.Running:
            self._rail_anim.stop()
        self._rail_visible = target
        self._update_rail_toggle_style()
        self.btn_toggle_rail.set_panel_open(target, animate=animate)

        if not animate:
            self._rail_host.setFixedWidth(_RAIL_WIDTH if target else 0)
            self._rail_host.setVisible(target)
            self.food_rail.setVisible(target)
            self._workspace_lay.setSpacing(10 if target else 0)
            self._sync_collapsed_macro_pill_visibility()
            if self.validation_callout.isVisible():
                self.validation_callout.reposition()
            return

        start_w = self._rail_host.width() if self._rail_host.isVisible() else 0
        end_w = _RAIL_WIDTH if target else 0
        if target:
            self._rail_host.setFixedWidth(start_w)
            self._rail_host.show()
            self.food_rail.show()
        self._sync_collapsed_macro_pill_visibility()
        self._rail_anim.setStartValue(float(start_w))
        self._rail_anim.setEndValue(float(end_w))
        self._rail_anim.start()

    def toggle_side_rail(self, animate: bool = True) -> None:
        self.set_side_rail_visible(not self._rail_visible, animate=animate)

    def _set_view_mode(self, mode: str) -> None:
        target = "board" if mode == "board" else "day"
        self._view_mode = target
        self.view_switcher.set_view(target, animate=True, emit_signal=False)
        if target == "board":
            self._tabs_scroll.hide()
            self.lbl_board_hdr.show()
            self.content_stack.setCurrentIndex(1)
            self.kanban_board.set_days_data(
                self._days_data, self._get_macro_targets_dict(), self._foods_by_id, self._active_day_idx
            )
        else:
            self.lbl_board_hdr.hide()
            self._tabs_scroll.show()
            self.content_stack.setCurrentIndex(0)
            self._sync_meal_cards_from_active_day()
        if self.validation_callout.isVisible():
            self.validation_callout.reposition()

    # =====================================================================
    # FOODS, MEMBERS & HEALTH DATA
    # =====================================================================

    def _reload_foods_cache(self) -> None:
        try:
            listed = list(NutritionService.get_all_foods(include_unlisted=False) or [])
        except Exception:
            listed = []

        self._foods_cache = []
        by_id_dict: Dict[int, dict] = {}
        by_id_orm: Dict[int, Any] = {}
        for f in listed:
            d = _food_to_dict(f)
            fid = int(d.get("id") or 0)
            if fid <= 0:
                continue
            self._foods_cache.append(d)
            by_id_dict[fid] = d
            by_id_orm[fid] = f

        # Preserve any already-cached unlisted foods referenced by items in the current plan
        for fid, fd in self._foods_by_id.items():
            if fid not in by_id_dict and fd.get("is_unlisted"):
                by_id_dict[fid] = fd
        for fid, fobj in self._foods_cache_by_id.items():
            if fid not in by_id_orm:
                by_id_orm[fid] = fobj

        self._foods_by_id = by_id_dict
        self._foods_cache_by_id = by_id_orm
        self.food_rail.set_foods(self._foods_cache)

    def _blank_item_dict(self) -> Dict[str, Any]:
        return {
            "food_id": None,
            "custom_food_name": None,
            "food_text": "",
            "amount": 1.0,
            "unit": "واحد",
            "notes": "",
        }

    def _item_from_food(self, food: Any, amount: float = 1.0, notes: str = "") -> Dict[str, Any]:
        fd = _food_to_dict(food)
        fid = int(fd.get("id") or 0) or None
        if fid is not None:
            self._foods_by_id[fid] = fd
        return {
            "food_id": fid,
            "custom_food_name": None,
            "food_text": fd.get("name_fa", ""),
            "amount": max(0.0, float(amount)),
            "unit": fd.get("unit") or "100 گرم",
            "notes": str(notes or ""),
            "calories": float(fd.get("calories") or 0.0),
            "protein_g": float(fd.get("protein_g") or 0.0),
            "carbs_g": float(fd.get("carbs_g") or 0.0),
            "fat_g": float(fd.get("fat_g") or 0.0),
        }

    def _on_member_text_matched(self, combo: QComboBox, text: str) -> None:
        clean = (text or "").strip()
        if not clean:
            if combo.currentIndex() != -1:
                self._sync_member_combos(None)
            return
        idx = (
            combo.find_normalized_index(clean, allow_partial=False)
            if hasattr(combo, "find_normalized_index")
            else combo.findText(clean, Qt.MatchFlag.MatchExactly)
        )
        if idx >= 0:
            m_id = combo.itemData(idx)
            if m_id != getattr(self, "_last_synced_member_id", None):
                self._sync_member_combos(m_id)
        else:
            self._on_validation_field_edited("member")

    def _sync_member_combos(self, member_id: Any, recalculate_macros: bool = True) -> None:
        self._last_synced_member_id = member_id
        self.combo_member_top.blockSignals(True)
        if member_id is not None:
            idx = self.combo_member_top.findData(member_id)
            if idx >= 0:
                self.combo_member_top.setCurrentIndex(idx)
            else:
                self.combo_member_top.set_empty()
        else:
            self.combo_member_top.set_empty()
        self.combo_member_top.blockSignals(False)

        self.update_member_tdee_display(member_id, recalculate_macros=recalculate_macros)
        self._refresh_member_health()
        self._on_validation_field_edited("member")

    def _on_top_member_changed(self, _index: int = 0) -> None:
        member_id = self.combo_member_top.currentData()
        self._sync_member_combos(member_id)
        self._snapshot_change()

    def _refresh_member_health(self) -> None:
        member_id = self.combo_member_top.currentData()
        m_name = self.combo_member_top.currentText().strip() if member_id else ""
        health_rec = None
        if member_id:
            try:
                health_rec = MemberService.get_health_record(member_id)
            except Exception:
                health_rec = None
        summary = classify_member_health_alerts(health_rec)
        self._health_summary = summary
        self.health_header.set_alerts(summary, member_name=m_name)
        self.food_rail.set_health_alerts(summary.get("all") or [])

    def load_members_dropdown(self) -> None:
        cur = self.combo_member_top.currentData()
        typed_text = self.combo_member_top.currentText()
        try:
            members = MemberService.get_all_members() or []
        except Exception:
            members = []
        active_or_selected = [
            m for m in members
            if getattr(m, "status", "active") != "archived" or (cur is not None and m.id == cur)
        ]
        sel_member = None
        if cur is not None and all(m.id != cur for m in active_or_selected):
            try:
                sel_member = MemberService.get_member_by_id(cur)
            except Exception:
                sel_member = None

        self.combo_member_top.blockSignals(True)
        self.combo_member_top.clear()
        for m in active_or_selected:
            self.combo_member_top.addItem(m.full_name, m.id)
        if sel_member:
            self.combo_member_top.addItem(sel_member.full_name, sel_member.id)
        if cur is not None:
            idx = self.combo_member_top.findData(cur)
            if idx >= 0:
                self.combo_member_top.setCurrentIndex(idx)
            else:
                self.combo_member_top.set_empty()
        elif typed_text and typed_text.strip():
            self.combo_member_top.setCurrentIndex(-1)
            self.combo_member_top.setEditText(typed_text)
        else:
            self.combo_member_top.set_empty()
        self.combo_member_top.blockSignals(False)
        self.update_member_tdee_display(cur, recalculate_macros=False)

    def set_selected_member(self, member_id: int) -> None:
        self.load_members_dropdown()
        if member_id and self.combo_member_top.findData(member_id) < 0:
            try:
                m = MemberService.get_member_by_id(member_id)
            except Exception:
                m = None
            if m:
                self.combo_member_top.blockSignals(True)
                self.combo_member_top.addItem(m.full_name, m.id)
                self.combo_member_top.blockSignals(False)
        self._sync_member_combos(member_id)

    def load_template_dropdown(self) -> None:
        cur = self.combo_templates.currentData()
        self.combo_templates.blockSignals(True)
        self.combo_templates.clear()
        self.combo_templates.addItem("انتخاب الگوی آماده رژیم", None)
        try:
            plans = NutritionService.get_all_plans() or []
        except Exception:
            plans = []
        for p in plans:
            goal_meta = NUTRITION_GOAL_BY_KEY.get(p.goal)
            goal_title = goal_meta["label"] if goal_meta else str(p.goal or "")
            self.combo_templates.addItem(f"{p.title} ({goal_title})", p.id)
        if cur is not None:
            idx = self.combo_templates.findData(cur)
            if idx >= 0:
                self.combo_templates.setCurrentIndex(idx)
        else:
            self.combo_templates.setCurrentIndex(0)
        self.combo_templates.blockSignals(False)

    # =====================================================================
    # TDEE & MACRONUTRIENT TARGET ENGINE
    # =====================================================================

    def _on_manual_tdee_edited(self, text: str) -> None:
        self._current_member_tdee = _extract_digits_int(text)
        self.update_dynamic_calories()
        self._snapshot_change()
        self._on_validation_field_edited("target_calories")

    def adjust_tdee(self, delta: int) -> None:
        cur_val = _extract_digits_int(self.txt_member_tdee.text())
        base_val = cur_val if cur_val > 0 else (getattr(self, "_current_member_tdee", 0) or 0)
        new_val = max(0, base_val + int(delta))
        self._current_member_tdee = new_val
        self.txt_member_tdee.blockSignals(True)
        self.txt_member_tdee.setText(f"\u200f{new_val:,} کیلوکالری")
        self.txt_member_tdee.blockSignals(False)
        self.update_dynamic_calories()
        self._snapshot_change()
        self._on_validation_field_edited("target_calories")

    def update_member_tdee_display(self, member_id=None, recalculate_macros: bool = True) -> None:
        if member_id is None:
            member_id = self.combo_member_top.currentData()
        if not member_id:
            self._current_member_tdee = 0
            self._current_member_weight_kg = 0.0
            self.txt_member_tdee.blockSignals(True)
            self.txt_member_tdee.setText("0")
            self.txt_member_tdee.blockSignals(False)
            self.txt_member_tdee.setToolTip("با انتخاب ورزشکار، مقدار TDEE به صورت خودکار محاسبه و درج می‌شود.")
            if recalculate_macros:
                self._recalculate_target_macros_from_weight()
            self.update_dynamic_calories()
            return

        from nemov.utils.bmr_calculator import calculate_age_from_shamsi, calculate_bmr_tdee

        try:
            member = MemberService.get_member_by_id(member_id)
        except Exception:
            member = None
        if not member:
            self._current_member_tdee = 0
            self._current_member_weight_kg = 0.0
            self.txt_member_tdee.blockSignals(True)
            self.txt_member_tdee.setText("0")
            self.txt_member_tdee.blockSignals(False)
            if recalculate_macros:
                self._recalculate_target_macros_from_weight()
            self.update_dynamic_calories()
            return

        h_cm = float(getattr(member, "height_cm", None) or 0.0)
        w_kg = float(getattr(member, "initial_weight_kg", None) or 0.0)
        stored_tdee = 0
        stored_bmr = 0
        try:
            from nemov.services.assessment_service import AssessmentService
            recs = AssessmentService.get_member_assessments(member_id)
            if recs:
                latest = recs[0]
                if getattr(latest, "weight_kg", None) and float(latest.weight_kg) > 0:
                    w_kg = float(latest.weight_kg)
                if h_cm <= 0 and getattr(latest, "height_cm", None) and float(latest.height_cm) > 0:
                    h_cm = float(latest.height_cm)
                if getattr(latest, "tdee", None) and float(latest.tdee) > 0:
                    stored_tdee = int(round(float(latest.tdee)))
                if getattr(latest, "bmr", None) and float(latest.bmr) > 0:
                    stored_bmr = int(round(float(latest.bmr)))
        except Exception:
            pass

        self._current_member_weight_kg = w_kg
        if recalculate_macros:
            self._recalculate_target_macros_from_weight()

        age = calculate_age_from_shamsi(getattr(member, "birth_date_shamsi", None))
        act_level = getattr(member, "activity_level", None) or "moderately_active"
        bmr, tdee, pal, act_title, _ = calculate_bmr_tdee(h_cm, w_kg, age, getattr(member, "gender", "male"), act_level)
        if stored_tdee > 0:
            tdee = stored_tdee
        if stored_bmr > 0:
            bmr = stored_bmr

        self._current_member_tdee = int(tdee or 0)
        self.txt_member_tdee.blockSignals(True)
        if self._current_member_tdee > 0:
            self.txt_member_tdee.setText(f"\u200f{self._current_member_tdee:,} کیلوکالری")
            self.txt_member_tdee.setToolTip(
                f"ورزشکار: {member.full_name} | BMR: {bmr:,} کیلوکالری | "
                f"سطح فعالیت: {act_title} (ضریب {pal}) | TDEE: {self._current_member_tdee:,} کیلوکالری"
            )
        else:
            self.txt_member_tdee.setText("\u200fنامشخص (قد/وزن؟)")
            self.txt_member_tdee.setToolTip("قد یا وزن ورزشکار در پرونده ثبت نشده است.")
        self.txt_member_tdee.blockSignals(False)
        self.update_dynamic_calories()

    def _on_goal_changed(self, _index: int = 0) -> None:
        self._sync_goal_pill_styles()
        goal_key = self.combo_goal.currentData()
        factors = self.GOAL_MACRO_FACTORS.get(goal_key, self.GOAL_MACRO_FACTORS["maintenance"])
        for w, val in (
            (self.txt_factor_p, factors["protein"]),
            (self.txt_factor_c, factors["carbs"]),
            (self.txt_factor_f, factors["fat"]),
        ):
            w.blockSignals(True)
            w.setText(f"{val:.1f}")
            w.blockSignals(False)
        self._recalculate_target_macros_from_weight()
        self.update_dynamic_calories()
        self._snapshot_change()

    def _get_factor_macro(self, macro_key: str) -> float:
        fld = {"protein": self.txt_factor_p, "carbs": self.txt_factor_c, "fat": self.txt_factor_f}.get(macro_key)
        goal_key = self.combo_goal.currentData()
        fallback = self.GOAL_MACRO_FACTORS.get(goal_key, self.GOAL_MACRO_FACTORS["maintenance"]).get(macro_key, 2.0)
        if fld is None:
            return float(fallback)
        val = parse_nutrition_amount(fld.text(), default=0.0)
        return val if val > 0 else float(fallback)

    def _on_factor_macro_edited(self, macro_key: str, _text: str = "") -> None:
        self._on_factor_edited(macro_key)

    def _on_factor_edited(self, macro_key: str) -> None:
        w_kg = self._current_member_weight_kg or 0.0
        factor = self._get_factor_macro(macro_key)
        tgt_fld = {"protein": self.txt_target_p, "carbs": self.txt_target_c, "fat": self.txt_target_f}.get(macro_key)
        if tgt_fld is not None and w_kg > 0:
            tgt_fld.blockSignals(True)
            tgt_fld.setText(str(int(round(w_kg * factor))))
            tgt_fld.blockSignals(False)
        self.update_dynamic_calories()
        self._snapshot_change()

    def _on_target_macro_edited(self, macro_key: str, _text: str = "") -> None:
        w_kg = self._current_member_weight_kg or 0.0
        tgt_val = self._get_target_macro(macro_key)
        factor_fld = {"protein": self.txt_factor_p, "carbs": self.txt_factor_c, "fat": self.txt_factor_f}.get(macro_key)
        if factor_fld is not None and w_kg > 0 and tgt_val > 0:
            rev = tgt_val / w_kg
            factor_fld.blockSignals(True)
            factor_fld.setText(f"{rev:.2f}" if abs(rev - round(rev, 1)) > 0.03 else f"{rev:.1f}")
            factor_fld.blockSignals(False)
        self.update_dynamic_calories()
        self._snapshot_change()

    def _recalculate_target_macros_from_weight(self) -> None:
        w_kg = self._current_member_weight_kg or 0.0
        pairs = (
            (self.txt_target_p, 0 if w_kg <= 0 else int(round(w_kg * self._get_factor_macro("protein")))),
            (self.txt_target_c, 0 if w_kg <= 0 else int(round(w_kg * self._get_factor_macro("carbs")))),
            (self.txt_target_f, 0 if w_kg <= 0 else int(round(w_kg * self._get_factor_macro("fat")))),
        )
        for fld, val in pairs:
            fld.blockSignals(True)
            fld.setText(str(val))
            fld.blockSignals(False)

    def _get_target_macro(self, macro_key: str) -> int:
        fld = {"protein": self.txt_target_p, "carbs": self.txt_target_c, "fat": self.txt_target_f}.get(macro_key)
        return _extract_digits_int(fld.text()) if fld is not None else 0

    def _get_target_protein(self) -> int:
        return self._get_target_macro("protein")

    def _get_target_carbs(self) -> int:
        return self._get_target_macro("carbs")

    def _get_target_fat(self) -> int:
        return self._get_target_macro("fat")

    def _get_target_calories(self) -> int:
        macro_cals = self._get_target_protein() * 4 + self._get_target_carbs() * 4 + self._get_target_fat() * 9
        if macro_cals > 0:
            return macro_cals
        return int(self._current_member_tdee or 0)

    def _get_macro_targets_dict(self) -> Dict[str, float]:
        return {
            "calories": float(self._current_member_tdee if self._current_member_tdee > 0 else self._get_target_calories()),
            "protein_g": float(self._get_target_protein()),
            "carbs_g": float(self._get_target_carbs()),
            "fat_g": float(self._get_target_fat()),
        }

    def _sync_tdee_with_macro_target(self) -> None:
        macro_cals = self._get_target_protein() * 4 + self._get_target_carbs() * 4 + self._get_target_fat() * 9
        if macro_cals > 0:
            self._current_member_tdee = macro_cals
            self.txt_member_tdee.blockSignals(True)
            self.txt_member_tdee.setText(f"\u200f{macro_cals:,} کیلوکالری")
            self.txt_member_tdee.blockSignals(False)
            self.update_dynamic_calories()
            self._snapshot_change()
            self._on_validation_field_edited("target_calories")

    def _active_day_consumed_metrics(self) -> Dict[str, float]:
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return {"count": 0, "calories": 0.0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}
        meals = self._days_data[self._active_day_idx].get("meals") or {}
        all_items: List[dict] = []
        for mk in _MEAL_KEYS:
            entry = meals.get(mk)
            if isinstance(entry, dict):
                all_items.extend(entry.get("items") or [])
        return _sum_items_macros(all_items, self._foods_by_id)

    def update_dynamic_calories(self) -> None:
        self._refresh_macro_displays()

    def _active_day_meal_maps(self) -> Tuple[Dict[str, float], Dict[str, bool]]:
        kcal_map: Dict[str, float] = {}
        has_note_map: Dict[str, bool] = {}
        day_meals = (
            self._days_data[self._active_day_idx].get("meals") or {}
            if 0 <= self._active_day_idx < len(self._days_data)
            else {}
        )
        for mk in _MEAL_KEYS:
            entry = day_meals.get(mk) or {}
            items = entry.get("items") or [] if isinstance(entry, dict) else []
            note = str(entry.get("notes") or "") if isinstance(entry, dict) else ""
            kcal_map[mk] = float(_sum_items_macros(items, self._foods_by_id).get("calories", 0.0))
            has_note_map[mk] = bool(note.strip())
        return kcal_map, has_note_map

    def _update_meal_summary_footer(self) -> None:
        if not hasattr(self, "_lbl_meal_sum_title"):
            return
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        day = self._days_data[self._active_day_idx]
        day_name = str(day.get("name") or f"روز {to_fa_digits(self._active_day_idx + 1)}")
        slot = MEAL_SLOT_BY_KEY.get(self._active_meal_key)
        slot_label = slot["label"] if slot else "وعده"
        entry = (day.get("meals") or {}).get(self._active_meal_key) or {}
        items = entry.get("items") or [] if isinstance(entry, dict) else []
        m = _sum_items_macros(items, self._foods_by_id)
        self._lbl_meal_sum_title.setText(f"مجموع وعده {slot_label} ({day_name}): {int(m['count'])} قلم")
        self._lbl_meal_sum_kcal.setText(_ltr(f"{_fmt_int_plain(m['calories'])} kcal"))
        self._lbl_meal_sum_p.setText(_ltr(f"P:{_fmt_int_plain(m['protein_g'])}g"))
        self._lbl_meal_sum_c.setText(_ltr(f"C:{_fmt_int_plain(m['carbs_g'])}g"))
        self._lbl_meal_sum_f.setText(_ltr(f"F:{_fmt_int_plain(m['fat_g'])}g"))
        self._lbl_meal_sum_title.updateGeometry()

    def _refresh_macro_displays(self, tokens: Optional[dict] = None) -> None:
        tok = tokens if tokens is not None else get_studio_tokens()
        consumed = self._active_day_consumed_metrics()
        targets = self._get_macro_targets_dict()
        day_label = (
            str(self._days_data[self._active_day_idx].get("name") or "روز فعال")
            if 0 <= self._active_day_idx < len(self._days_data)
            else "روز فعال"
        )
        has_member = bool(self.combo_member_top.currentData())
        meal_kcal_map, meal_has_note_map = self._active_day_meal_maps()

        self.rings_card.update_metrics(
            consumed=consumed,
            targets=targets,
            weight_kg=self._current_member_weight_kg,
            day_label=day_label,
            has_member=has_member,
        )
        self.rings_card.set_meal_breakdown(meal_kcal_map)

        # Floating macro summary pills
        cur_cal = float(consumed.get("calories", 0.0))
        tgt_cal = float(targets.get("calories", 0.0))
        pct = int(round((cur_cal / tgt_cal) * 100.0)) if tgt_cal > 0 else 0
        rem_cal = tgt_cal - cur_cal
        if tgt_cal <= 0:
            pbg, pbd, pfg = tok["emerald_bg"], tok["emerald_bd"], tok["emerald"]
        elif rem_cal < -50:
            pbg, pbd, pfg = tok["rose_bg"], tok["rose_bd"], tok["rose"]
        elif cur_cal >= tgt_cal * 0.80:
            pbg, pbd, pfg = tok["emerald_bg"], tok["emerald_bd"], tok["emerald"]
        else:
            pbg, pbd, pfg = tok["amber_bg"], tok["amber_bd"], tok["amber"]

        self.food_rail.update_switcher_counts(len(self._foods_cache), pct)
        self.meal_pill_bar.set_meals_state(self._active_meal_key, meal_kcal_map, meal_has_note_map)
        self._update_meal_summary_footer()

        self._lbl_cmp_pct.setText(_ltr(f"{pct}%"))
        self._lbl_cmp_pct.setStyleSheet(f"""
            background-color: {pbg};
            color: {pfg};
            border: 1px solid {pbd};
            border-radius: 8px;
            padding: 0px 8px;
            font-size: 10px;
            font-weight: bold;
        """)
        self._lbl_cmp_kcal.setText(_ltr(f"{_fmt_int_plain(cur_cal)} / {_fmt_int_plain(tgt_cal)} kcal"))
        self._lbl_cmp_p.setText(_ltr(f"P:{_fmt_int_plain(consumed['protein_g'])}/{_fmt_int_plain(targets['protein_g'])}g"))
        self._lbl_cmp_c.setText(_ltr(f"C:{_fmt_int_plain(consumed['carbs_g'])}/{_fmt_int_plain(targets['carbs_g'])}g"))
        self._lbl_cmp_f.setText(_ltr(f"F:{_fmt_int_plain(consumed['fat_g'])}/{_fmt_int_plain(targets['fat_g'])}g"))
        for lbl in (
            self._lbl_cmp_pct,
            self._lbl_cmp_kcal,
            self._lbl_cmp_p,
            self._lbl_cmp_c,
            self._lbl_cmp_f,
        ):
            lbl.updateGeometry()
        self.collapsed_macro_pill.updateGeometry()
        self.meal_pill_bar.updateGeometry()

    # =====================================================================
    # GAP-FILLER POPOVER (Health-Alert Aware!)
    # =====================================================================

    def show_macro_suggestions(self, macro_key: str, btn: QWidget) -> None:
        norm_short = {
            "protein": "protein", "protein_g": "protein",
            "carbs": "carbs", "carbs_g": "carbs",
            "fat": "fat", "fat_g": "fat",
        }.get(str(macro_key or "").strip().lower(), "protein")
        norm_field = f"{norm_short}_g"

        consumed = self._active_day_consumed_metrics()
        targets = self._get_macro_targets_dict()
        tgt_g = float(targets.get(norm_field, 0.0))
        gap = round(tgt_g - float(consumed.get(norm_field, 0.0)), 1)

        name_fa = {"protein": "پروتئین", "carbs": "کربوهیدرات", "fat": "چربی مفید"}[norm_short]
        day_title = (
            str(self._days_data[self._active_day_idx].get("name") or "")
            if 0 <= self._active_day_idx < len(self._days_data)
            else ""
        )
        suffix = f" در {day_title}" if day_title else ""

        if gap <= 0:
            if tgt_g <= 0:
                msg = f"هدف مشخصی برای {name_fa} تعیین نشده است. لطفاً ابتدا هدف را در بخش ضرایب وارد کنید."
            elif abs(gap) < 0.5:
                msg = f"سهمیه {name_fa}{suffix} دقیقاً تکمیل است."
            else:
                msg = f"سهمیه {name_fa}{suffix} تکمیل شده و {abs(int(round(gap)))} گرم مازاد دارد."
            QMessageBox.information(self, f"وضعیت سهمیه {name_fa}", msg)
            return

        if not self._foods_cache:
            self._reload_foods_cache()

        candidates = find_gap_filler_candidates(
            self._foods_cache,
            norm_field,
            float(gap),
            health_alerts=self._health_summary,
            limit=6,
        )
        if not candidates:
            QMessageBox.information(
                self,
                "عدم یافتن مورد مناسب",
                f"ماده غذایی با خلوص مناسب برای تامین {int(round(gap))} گرم {name_fa} در بانک یافت نشد.",
            )
            return

        menu = QMenu(self)
        menu.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        menu.setStyleSheet(ThemeManager.get_popup_menu_qss())

        header_act = menu.addAction(f"پیشنهاد هوشمند برای کسری {int(round(gap))} گرم {name_fa}{suffix}:")
        header_act.setEnabled(False)
        menu.addSeparator()

        for cand in candidates:
            badges = cand.get("badges") or []
            badge_tag = ""
            if badges:
                kinds = {b["kind"] for b in badges}
                if "danger" in kinds:
                    badge_tag = f"  [{badges[0]['text']}]"
                elif "warn" in kinds:
                    badge_tag = f"  [{badges[0]['text']}]"
                elif "safe" in kinds:
                    badge_tag = f"  [{badges[0]['text']}]"
            cal_int = int(round(float(cand.get("calories") or 0.0)))
            text = (
                f"+ {cand['name_fa']}: {cand['amount_display']} "
                f"({cal_int:,} kcal){badge_tag}"
            )
            act = menu.addAction(text)
            act.triggered.connect(
                lambda _checked=False, c=cand: self._apply_gap_suggestion(
                    c["food_id"], float(c["amount"]), ""
                )
            )

        anchor = btn if isinstance(btn, QWidget) else self.btn_suggest_gap
        menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))

    def _apply_gap_suggestion(self, food_id: int, amount: float, notes_text: str = "") -> None:
        food = self._foods_by_id.get(int(food_id)) if food_id is not None else None
        if food is None:
            return
        self._append_items_to_meal(
            self._active_day_idx,
            self._active_meal_key,
            [self._item_from_food(food, amount=amount, notes=notes_text)],
            toast_msg=f"«{food['name_fa']}» به {MEAL_SLOT_BY_KEY[self._active_meal_key]['label']} اضافه شد",
        )

    # =====================================================================
    # DAY / MEAL MUTATIONS & KANBAN HANDLERS
    # =====================================================================

    def _rebuild_meal_adapters(self) -> None:
        self.meal_tables = []
        days_mode = self.combo_days.currentData() or "all_days"
        for d_idx, day in enumerate(self._days_data):
            d_name = str(day.get("name") or "")
            for slot in MEAL_SLOTS:
                mk = slot["key"]
                key = format_meal_db_name(d_name, mk, days_mode)
                self.meal_tables.append((key, _MealTableAdapter(self, d_idx, mk)))

    def _refresh_views(self) -> None:
        self._rebuild_day_tabs()
        self._sync_meal_cards_from_active_day()
        if self._view_mode == "board":
            self.kanban_board.set_days_data(
                self._days_data, self._get_macro_targets_dict(), self._foods_by_id, self._active_day_idx
            )
        self._refresh_macro_displays()
        self._update_water_notes_button()

    def _rebuild_day_tabs(self) -> None:
        days_mode = self.combo_days.currentData() or "all_days"
        summary = []
        for idx, d in enumerate(self._days_data):
            name = str(d.get("name") or f"روز {to_fa_digits(idx + 1)}")
            cnt = _day_item_count(d)
            meals = d.get("meals") or {}
            items_all: List[dict] = []
            for mk in _MEAL_KEYS:
                e = meals.get(mk)
                if isinstance(e, dict):
                    items_all.extend(e.get("items") or [])
            kcal = int(round(_sum_items_macros(items_all, self._foods_by_id)["calories"]))
            label = "کلیه روزها" if days_mode == "all_days" else name
            tip = f"{name} • {cnt} قلم • {kcal:,} kcal"
            summary.append((label, cnt, tip))
        self.day_tabs_bar.set_days(summary, self._active_day_idx)

    def _sync_meal_note_ui(self, tok: Optional[dict] = None) -> None:
        if not hasattr(self, "btn_meal_note_toggle"):
            return
        t = tok if tok is not None else get_studio_tokens()
        note_text = ""
        if 0 <= self._active_day_idx < len(self._days_data):
            entry = (self._days_data[self._active_day_idx].get("meals") or {}).get(self._active_meal_key) or {}
            note_text = str(entry.get("notes") or "")
        is_open = bool(self._meal_note_open_by_key.get(self._active_meal_key, False))
        has_note = bool(note_text.strip())

        self._meal_note_wrap.setVisible(is_open)
        if self.txt_meal_note.toPlainText() != note_text:
            self.txt_meal_note.blockSignals(True)
            self.txt_meal_note.setPlainText(note_text)
            self.txt_meal_note.blockSignals(False)
        lines = max(1, note_text.count("\n") + 1)
        self.txt_meal_note.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if lines > 2 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.txt_meal_note.setFixedHeight(min(72, 34 + (lines - 1) * 18))

        if is_open:
            self.btn_meal_note_toggle.setText("یادداشت وعده")
            self.btn_meal_note_toggle.setIcon(_make_vector_icon(_draw_chevron_up, 12, str(t["amber"])))
            self.btn_meal_note_toggle.setStyleSheet(f"""
                QPushButton#meal_note_toggle_btn {{
                    background-color: {t["amber_bg"]};
                    color: {t["amber"]};
                    border: 1px solid {t["amber_bd"]};
                    border-radius: 8px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 10px;
                }}
            """)
        elif has_note:
            self.btn_meal_note_toggle.setText("یادداشت • 1")
            self.btn_meal_note_toggle.setIcon(_make_vector_icon(_draw_note, 12, str(t["amber"])))
            self.btn_meal_note_toggle.setStyleSheet(f"""
                QPushButton#meal_note_toggle_btn {{
                    background-color: transparent;
                    color: {t["amber"]};
                    border: 1px solid {t["amber_bd"]};
                    border-radius: 8px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 10px;
                }}
                QPushButton#meal_note_toggle_btn:hover {{
                    background-color: {t["amber_bg"]};
                }}
            """)
        else:
            self.btn_meal_note_toggle.setText("یادداشت وعده")
            self.btn_meal_note_toggle.setIcon(_make_vector_icon(_draw_note, 12, str(t["muted"])))
            self.btn_meal_note_toggle.setStyleSheet(f"""
                QPushButton#meal_note_toggle_btn {{
                    background-color: transparent;
                    color: {t["muted"]};
                    border: 1px solid {t["border_strong"]};
                    border-radius: 8px;
                    font-size: 10px;
                    font-weight: bold;
                    padding: 0px 10px;
                }}
                QPushButton#meal_note_toggle_btn:hover {{
                    color: {t["text"]};
                    border-color: {t["amber_bd"]};
                }}
            """)

    def _toggle_active_meal_note(self) -> None:
        mk = self._active_meal_key
        new_open = not bool(self._meal_note_open_by_key.get(mk, False))
        self._meal_note_open_by_key[mk] = new_open
        self._sync_meal_note_ui()
        if new_open:
            self.txt_meal_note.setFocus()

    def _on_active_meal_note_text_changed(self) -> None:
        if self._syncing_cards or self._is_undoing_redoing or self._loading_plan:
            return
        text = self.txt_meal_note.toPlainText()
        self._on_meal_note_changed(self._active_meal_key, text)
        lines = max(1, text.count("\n") + 1)
        self.txt_meal_note.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if lines > 2 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.txt_meal_note.setFixedHeight(min(72, 34 + (lines - 1) * 18))
        meal_kcal_map, meal_has_note_map = self._active_day_meal_maps()
        self.meal_pill_bar.set_meals_state(self._active_meal_key, meal_kcal_map, meal_has_note_map)

    def _sync_meal_cards_from_active_day(self) -> None:
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        self._syncing_cards = True
        try:
            tok = get_studio_tokens()
            day_meals = self._days_data[self._active_day_idx].get("meals") or {}
            mk = self._active_meal_key if self._active_meal_key in _MEAL_KEYS else "breakfast"
            self._active_meal_key = mk
            entry = day_meals.get(mk) or {"items": [], "notes": ""}
            items = entry.get("items") or []

            _clear_layout_immediate(self._meals_lay)
            self._active_row_cards = []
            self._empty_meal_lbl = None

            if items:
                for idx, itm in enumerate(items):
                    rc = NutritionFoodRowCard(idx, itm, self._foods_by_id, parent=self._meals_host)
                    rc.amount_changed.connect(
                        lambda amt, mkey=mk, ri=idx: self._on_meal_item_amount_changed(mkey, ri, amt)
                    )
                    rc.remove_clicked.connect(
                        lambda mkey=mk, ri=idx: self._on_meal_item_removed(mkey, ri)
                    )
                    rc.row_moved.connect(
                        lambda src_i, dst_i, mkey=mk: self._on_meal_item_moved(mkey, src_i, dst_i)
                    )
                    rc.apply_theme(tok)
                    self._active_row_cards.append(rc)
                    self._meals_lay.addWidget(rc)
                self._meals_lay.addStretch(1)
            else:
                slot = MEAL_SLOT_BY_KEY.get(mk)
                slot_lbl = slot["label"] if slot else "وعده فعال"
                lbl_empty = QLabel(
                    f"برای افزودن غذای جدید به «{slot_lbl}»، از پنل سمت راست (+) بزنید یا چند مورد را هم‌زمان انتخاب کنید",
                    self._meals_host,
                )
                lbl_empty.setObjectName("nutr_empty_meal_lbl")
                lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl_empty.setWordWrap(True)
                lbl_empty.setStyleSheet(
                    f"color: {tok['muted']}; font-size: 11px; background: transparent; border: none; padding: 28px 16px;"
                )
                self._empty_meal_lbl = lbl_empty
                self._meals_lay.addStretch(1)
                self._meals_lay.addWidget(lbl_empty)
                self._meals_lay.addStretch(1)

            meal_kcal_map, meal_has_note_map = self._active_day_meal_maps()
            self.meal_pill_bar.set_meals_state(mk, meal_kcal_map, meal_has_note_map)
            self._sync_meal_note_ui(tok)
            self._update_meal_summary_footer()

            active_slot = MEAL_SLOT_BY_KEY.get(mk)
            self.food_rail.set_active_meal_label(active_slot["label"] if active_slot else "وعده فعال")
        finally:
            self._syncing_cards = False

    def _select_day(self, day_idx: int, switch_to_day_view: bool = False) -> None:
        if not self._days_data:
            return
        self._active_day_idx = max(0, min(len(self._days_data) - 1, int(day_idx)))
        if switch_to_day_view and self._view_mode != "day":
            self._set_view_mode("day")
            self._rebuild_day_tabs()
            self._refresh_macro_displays()
            return
        self._refresh_views()

    def _on_meal_activated(self, meal_key: str) -> None:
        if meal_key not in _MEAL_KEYS:
            return
        self._active_meal_key = meal_key
        self._meal_expanded_state[meal_key] = True
        self._sync_meal_cards_from_active_day()
        slot = MEAL_SLOT_BY_KEY.get(meal_key)
        self.food_rail.set_active_meal_label(slot["label"] if slot else "وعده فعال")

    def _on_meal_collapse_toggled(self, meal_key: str, expanded: bool) -> None:
        self._meal_expanded_state[meal_key] = bool(expanded)

    def _on_meal_add_food_clicked(self, meal_key: str) -> None:
        self._on_meal_activated(meal_key)
        if not self._rail_visible:
            self.set_side_rail_visible(True, animate=True)
        if self.food_rail.current_rail_mode != "food":
            self.food_rail.set_rail_mode("food", animate=True, emit_signal=True)
        self.food_rail.txt_search.setFocus()
        self.food_rail.txt_search.selectAll()

    def _on_meal_note_changed(self, meal_key: str, text: str) -> None:
        if self._syncing_cards or self._is_undoing_redoing or self._loading_plan:
            return
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        entry = self._days_data[self._active_day_idx]["meals"].setdefault(meal_key, {"items": [], "notes": ""})
        entry["notes"] = str(text or "")
        self._snapshot_change()

    def _on_meal_item_amount_changed(self, meal_key: str, row_idx: int, new_amount: float) -> None:
        if self._syncing_cards or self._is_undoing_redoing or self._loading_plan:
            return
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        items = self._days_data[self._active_day_idx]["meals"].get(meal_key, {}).get("items") or []
        if 0 <= row_idx < len(items):
            # Update ONLY amount so legacy item["notes"] stays untouched!
            items[row_idx]["amount"] = max(0.0, float(new_amount))
        self._rebuild_day_tabs()
        self._refresh_macro_displays()
        self._snapshot_change()
        self._on_validation_field_edited(f"amount:{self._active_day_idx}:{meal_key}:{row_idx}")

    def _on_meal_item_removed(self, meal_key: str, row_idx: int) -> None:
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        items = self._days_data[self._active_day_idx]["meals"].get(meal_key, {}).get("items") or []
        if 0 <= row_idx < len(items):
            items.pop(row_idx)
            self._snapshot_change()
            self._refresh_views()

    def _on_meal_item_moved(self, meal_key: str, from_idx: int, to_idx: int) -> None:
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        if meal_key not in _MEAL_KEYS:
            return
        items = self._days_data[self._active_day_idx]["meals"].get(meal_key, {}).get("items") or []
        if from_idx == to_idx or not (0 <= from_idx < len(items) and 0 <= to_idx < len(items)):
            return
        moved = items.pop(from_idx)
        items.insert(to_idx, moved)
        self._snapshot_change()
        self._sync_meal_cards_from_active_day()
        self._refresh_macro_displays()
        self._show_toast("ترتیب ماده غذایی تغییر کرد")

    def _append_items_to_meal(self, day_idx: int, meal_key: str, new_items: List[dict], toast_msg: str = "") -> None:
        if not new_items or not (0 <= day_idx < len(self._days_data)):
            return
        entry = self._days_data[day_idx]["meals"].setdefault(meal_key, {"items": [], "notes": ""})
        entry.setdefault("items", []).extend(new_items)
        self._meal_expanded_state[meal_key] = True
        self._active_meal_key = meal_key
        self._snapshot_change()
        self._refresh_views()
        self._on_validation_field_edited("empty_plan")
        if toast_msg:
            self._show_toast(toast_msg)

    def _on_rail_add_single(self, food_dict: dict) -> None:
        if not food_dict:
            return
        slot = MEAL_SLOT_BY_KEY.get(self._active_meal_key)
        slot_lbl = slot["label"] if slot else "وعده فعال"
        self._append_items_to_meal(
            self._active_day_idx,
            self._active_meal_key,
            [self._item_from_food(food_dict, amount=1.0)],
            toast_msg=f"«{food_dict.get('name_fa', '')}» به {slot_lbl} اضافه شد",
        )

    def _on_rail_batch_add(self, foods_list: list) -> None:
        if not foods_list:
            return
        items = [self._item_from_food(f, amount=1.0) for f in foods_list]
        slot = MEAL_SLOT_BY_KEY.get(self._active_meal_key)
        slot_lbl = slot["label"] if slot else "وعده فعال"
        self._append_items_to_meal(
            self._active_day_idx,
            self._active_meal_key,
            items,
            toast_msg=f"{to_fa_digits(len(items))} مورد به {slot_lbl} اضافه شد",
        )

    def _on_custom_food_requested(self) -> None:
        from nemov.views.food_library_dialog import FoodFormDialog

        dlg = FoodFormDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        data = dlg.get_data()
        data["is_custom"] = True
        data["is_unlisted"] = False
        try:
            created = NutritionService.add_custom_food(data)
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطا در ثبت غذای سفارشی: {e}")
            return
        self._reload_foods_cache()
        self._on_rail_add_single(_food_to_dict(created))

    def on_add_food_clicked(self) -> None:
        """Compatibility helper: adds first food or opens rail search when active."""
        if self._foods_cache:
            self._on_rail_add_single(self._foods_cache[0])
        else:
            self._on_meal_add_food_clicked(self._active_meal_key)

    def _on_day_moved(self, from_idx: int, to_idx: int) -> None:
        if from_idx == to_idx:
            return
        if not (0 <= from_idx < len(self._days_data) and 0 <= to_idx < len(self._days_data)):
            return
        days_mode = self.combo_days.currentData() or "all_days"
        if days_mode == "all_days":
            return
        moved = self._days_data.pop(from_idx)
        self._days_data.insert(to_idx, moved)
        names = get_day_names_for_mode(days_mode)
        for i, d in enumerate(self._days_data):
            if i < len(names):
                d["name"] = names[i]

        if self._active_day_idx == from_idx:
            self._active_day_idx = to_idx
        elif from_idx < self._active_day_idx <= to_idx:
            self._active_day_idx -= 1
        elif to_idx <= self._active_day_idx < from_idx:
            self._active_day_idx += 1

        self._rebuild_meal_adapters()
        self._snapshot_change()
        self._refresh_views()

    def _on_day_delete_requested(self, day_idx: int) -> None:
        if len(self._days_data) <= 1 or not (0 <= day_idx < len(self._days_data)):
            return
        day_obj = self._days_data[day_idx]
        day_name = str(day_obj.get("name") or f"روز {to_fa_digits(day_idx + 1)}")
        if not _day_has_content(day_obj):
            self._show_toast(f"روز {day_name} از قبل خالی است")
            return

        backup_copy = copy.deepcopy(day_obj)
        self._days_data[day_idx] = _empty_day_dict(day_name)
        self._refresh_views()

        self.undo_delete_banner.start_countdown(
            item_count=1,
            pending_items=[(day_idx, backup_copy)],
            on_commit=lambda _items: self._snapshot_change(),
            on_undo=self._restore_cleared_day,
            item_label=f"محتوای روز {day_name}",
            duration_seconds=5,
        )

    def _restore_cleared_day(self, pending_items: list) -> None:
        if not pending_items:
            return
        idx, backup_copy = pending_items[0]
        if 0 <= idx < len(self._days_data):
            self._days_data[idx] = copy.deepcopy(backup_copy)
            self._active_day_idx = idx
            self._refresh_views()
            self._show_toast("محتوای روز با موفقیت بازگردانی شد")

    def _on_kanban_meal_moved(self, from_day: int, from_meal: str, to_day: int, to_meal: str) -> None:
        if not (0 <= from_day < len(self._days_data) and 0 <= to_day < len(self._days_data)):
            return
        if from_meal not in _MEAL_KEYS or to_meal not in _MEAL_KEYS:
            return
        if from_day == to_day and from_meal == to_meal:
            return

        src_entry = self._days_data[from_day]["meals"][from_meal]
        dst_entry = self._days_data[to_day]["meals"][to_meal]
        dst_has_data = bool(dst_entry.get("items") or str(dst_entry.get("notes") or "").strip())

        src_copy = copy.deepcopy(src_entry)
        if dst_has_data:
            self._days_data[from_day]["meals"][from_meal] = copy.deepcopy(dst_entry)
            self._days_data[to_day]["meals"][to_meal] = src_copy
            toast = "وعده‌ها جابه‌جا شدند"
        else:
            self._days_data[to_day]["meals"][to_meal] = src_copy
            self._days_data[from_day]["meals"][from_meal] = {"items": [], "notes": ""}
            toast = "وعده منتقل شد"

        self._active_day_idx = to_day
        self._active_meal_key = to_meal
        self._snapshot_change()
        self._refresh_views()
        self._show_toast(toast)

    def _on_kanban_meal_copied(self, from_day: int, from_meal: str, to_day: int, to_meal: str) -> None:
        if not (0 <= from_day < len(self._days_data) and 0 <= to_day < len(self._days_data)):
            return
        if from_meal not in _MEAL_KEYS or to_meal not in _MEAL_KEYS:
            return

        src_entry = self._days_data[from_day]["meals"][from_meal]
        dst_entry = self._days_data[to_day]["meals"][to_meal]
        dst_entry.setdefault("items", []).extend(copy.deepcopy(src_entry.get("items") or []))
        src_note = str(src_entry.get("notes") or "").strip()
        dst_note = str(dst_entry.get("notes") or "").strip()
        if src_note:
            if dst_note and src_note not in dst_note:
                dst_entry["notes"] = f"{dst_note}\n{src_note}"
            elif not dst_note:
                dst_entry["notes"] = src_note

        self._active_day_idx = to_day
        self._active_meal_key = to_meal
        self._snapshot_change()
        self._refresh_views()
        self._show_toast("وعده کپی شد")

    def _open_water_and_notes_dialog(self) -> None:
        dlg = WaterAndGeneralNotesDialog(
            water_target_liters=self._water_target_liters,
            general_notes=self._general_notes,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            water_opt, notes_str = dlg.get_values()
            self._water_target_liters = water_opt
            self._general_notes = notes_str
            self._update_water_notes_button()
            self._snapshot_change()

    def _update_water_notes_button(self) -> None:
        has_water = bool(self._water_target_liters and self._water_target_liters > 0)
        has_notes = bool(self._general_notes.strip())
        if has_water and has_notes:
            w_txt = _fmt_water(self._water_target_liters)
            self.btn_water_notes.setText(f"هدف آب: {w_txt} لیتر • یادداشت کلی رژیم")
        elif has_water:
            w_txt = _fmt_water(self._water_target_liters)
            self.btn_water_notes.setText(f"هدف آب: {w_txt} لیتر")
        elif has_notes:
            self.btn_water_notes.setText("یادداشت کلی رژیم • ثبت‌شده")
        else:
            self.btn_water_notes.setText("هدف آب و یادداشت کلی رژیم")
        self._style_water_notes_button()

    # =====================================================================
    # DAYS MODE SWITCHING & TAB SETUP
    # =====================================================================

    def setup_meal_tabs(self) -> None:
        days_mode = self.combo_days.currentData() or "all_days"
        self.setup_meal_tabs_with_data(days_mode, None)

    def setup_meal_tabs_with_data(self, days_mode: str, days_data: Optional[list] = None) -> None:
        day_names = get_day_names_for_mode(days_mode)
        new_days: List[Dict[str, Any]] = []
        src_list = list(days_data or [])
        for idx, d_name in enumerate(day_names):
            new_day = _empty_day_dict(d_name)
            if idx < len(src_list) and isinstance(src_list[idx], dict):
                raw_meals = src_list[idx].get("meals")
                if isinstance(raw_meals, dict):
                    for mk in _MEAL_KEYS:
                        entry = raw_meals.get(mk)
                        if isinstance(entry, dict):
                            new_day["meals"][mk] = {
                                "items": copy.deepcopy(entry.get("items") or []),
                                "notes": str(entry.get("notes") or ""),
                            }
                        elif isinstance(entry, list):
                            new_day["meals"][mk] = {
                                "items": copy.deepcopy(entry),
                                "notes": "",
                            }
                elif isinstance(raw_meals, list):
                    for m_idx, m in enumerate(raw_meals):
                        raw_title = m.get("meal_title") or m.get("meal_name") or ""
                        _, parsed_slot = parse_meal_db_name(raw_title)
                        slot_key = parsed_slot if parsed_slot in _MEAL_KEYS else (_MEAL_KEYS[m_idx] if m_idx < len(_MEAL_KEYS) else "")
                        if slot_key:
                            new_day["meals"][slot_key]["items"].extend(copy.deepcopy(m.get("items") or []))
                            mn = str(m.get("notes") or "")
                            if mn:
                                cur_n = new_day["meals"][slot_key]["notes"]
                                new_day["meals"][slot_key]["notes"] = f"{cur_n}\n{mn}".strip() if cur_n else mn
            new_days.append(new_day)

        self._days_data = new_days
        self._active_day_idx = max(0, min(len(self._days_data) - 1, self._active_day_idx)) if self._days_data else 0
        self._prev_days_mode = days_mode
        self._rebuild_meal_adapters()
        self._refresh_views()

    def on_days_pattern_changed(self) -> None:
        new_mode = self.combo_days.currentData() or "all_days"
        old_mode = getattr(self, "_prev_days_mode", "7_days")
        if new_mode == old_mode:
            return

        old_count = len(get_day_names_for_mode(old_mode))
        new_count = len(get_day_names_for_mode(new_mode))
        current_days = copy.deepcopy(self._days_data)
        self._days_cache[old_mode] = current_days

        selected_days = None
        if new_count < old_count:
            dropped_has_content = any(_day_has_content(d) for d in current_days[new_count:])
            if not any(_day_has_content(d) for d in current_days) or not dropped_has_content:
                selected_days = current_days[:new_count]
            else:
                summary = [
                    (idx, d.get("name", f"روز {idx + 1}"), f"{_day_item_count(d)} ماده غذایی", _day_item_count(d))
                    for idx, d in enumerate(current_days)
                ]
                dlg = DaySelectionReductionDialog(summary, new_count, self, is_nutrition=True)
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    self.combo_days.blockSignals(True)
                    idx = self.combo_days.findData(old_mode)
                    if idx >= 0:
                        self.combo_days.setCurrentIndex(idx)
                    self.combo_days.blockSignals(False)
                    return
                selected_days = [] if dlg.start_fresh else [current_days[i] for i in dlg.selected_indices if i < len(current_days)]
        elif new_count > old_count:
            cached = self._days_cache.get(new_mode)
            has_cached = bool(cached and any(_day_has_content(d) for d in cached))
            if not has_cached:
                selected_days = current_days
            else:
                dlg = DayIncreaseChoiceDialog(new_count, old_count, self, is_nutrition=True, has_cached_plan=True)
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    self.combo_days.blockSignals(True)
                    idx = self.combo_days.findData(old_mode)
                    if idx >= 0:
                        self.combo_days.setCurrentIndex(idx)
                    self.combo_days.blockSignals(False)
                    return
                if dlg.choice == "restore" and cached:
                    selected_days = cached
                elif dlg.choice == "fresh":
                    selected_days = []
                else:
                    selected_days = current_days
        else:
            cached = self._days_cache.get(new_mode)
            selected_days = cached if (cached and any(_day_has_content(d) for d in cached)) else current_days

        self.setup_meal_tabs_with_data(new_mode, selected_days)
        self._snapshot_change()

    # =====================================================================
    # UNDO / REDO & DRAFT PERSISTENCE
    # =====================================================================

    def _capture_state(self) -> Dict[str, Any]:
        return {
            "title": self.txt_title.text(),
            "goal": self.combo_goal.currentData(),
            "days_pattern": self.combo_days.currentData(),
            "tab_index": self._active_day_idx,
            "active_meal_key": self._active_meal_key,
            "target_p": self.txt_target_p.text(),
            "target_c": self.txt_target_c.text(),
            "target_f": self.txt_target_f.text(),
            "member_id": self.combo_member_top.currentData(),
            "tdee": int(self._current_member_tdee or 0),
            "water_target_liters": self._water_target_liters,
            "general_notes": self._general_notes,
            "days": copy.deepcopy(self._days_data),
        }

    def _restore_state(self, state: dict) -> None:
        self._is_undoing_redoing = True
        try:
            self.txt_title.setText(str(state.get("title") or ""))

            for fld, key in ((self.txt_target_p, "target_p"), (self.txt_target_c, "target_c"), (self.txt_target_f, "target_f")):
                if key in state:
                    fld.blockSignals(True)
                    fld.setText(str(state[key]))
                    fld.blockSignals(False)

            st_member_id = state.get("member_id")
            self._sync_member_combos(st_member_id, recalculate_macros=False)

            if "tdee" in state:
                tdee_val = int(state.get("tdee") or 0)
                self._current_member_tdee = tdee_val
                self.txt_member_tdee.blockSignals(True)
                self.txt_member_tdee.setText(f"\u200f{tdee_val:,} کیلوکالری" if tdee_val > 0 else "0")
                self.txt_member_tdee.blockSignals(False)

            idx_g = self.combo_goal.findData(state.get("goal"))
            if idx_g >= 0:
                self.combo_goal.blockSignals(True)
                self.combo_goal.setCurrentIndex(idx_g)
                self.combo_goal.blockSignals(False)
            self._sync_goal_pill_styles()

            pattern = state.get("days_pattern", "7_days")
            self._prev_days_mode = pattern
            idx_d = self.combo_days.findData(pattern)
            if idx_d >= 0:
                self.combo_days.blockSignals(True)
                self.combo_days.setCurrentIndex(idx_d)
                self.combo_days.blockSignals(False)

            raw_w = state.get("water_target_liters")
            self._water_target_liters = float(raw_w) if raw_w is not None and float(raw_w) > 0 else None
            self._general_notes = str(state.get("general_notes") or "")

            if "days" in state and isinstance(state["days"], list):
                self._days_data = copy.deepcopy(state["days"])
            elif "meals" in state and isinstance(state["meals"], list):
                # Support restoring legacy flat-meals drafts cleanly!
                self._restore_legacy_meals_into_days(pattern, state["meals"])

            if not self._days_data:
                self._days_data = [_empty_day_dict(n) for n in get_day_names_for_mode(pattern)]

            self._active_day_idx = max(0, min(len(self._days_data) - 1, int(state.get("tab_index", 0) or 0)))
            ak = state.get("active_meal_key")
            if ak in _MEAL_KEYS:
                self._active_meal_key = ak

            self._rebuild_meal_adapters()
            self._refresh_views()
        finally:
            self._is_undoing_redoing = False

    def _restore_legacy_meals_into_days(self, pattern: str, legacy_meals: list) -> None:
        names = get_day_names_for_mode(pattern)
        days = [_empty_day_dict(n) for n in names]
        for m in legacy_meals:
            raw_k = m.get("meal_key") or m.get("meal_name") or ""
            d_name, s_key = parse_meal_db_name(raw_k)
            if s_key not in _MEAL_KEYS:
                continue
            d_idx = 0
            if d_name:
                for i, nm in enumerate(names):
                    if d_name in nm or nm in d_name:
                        d_idx = i
                        break
            target = days[d_idx]["meals"][s_key]
            for itm in (m.get("items") or []):
                f_id = itm.get("food_id")
                food = self._foods_by_id.get(int(f_id)) if f_id else None
                target["items"].append({
                    "food_id": int(f_id) if f_id else None,
                    "custom_food_name": None if f_id else (itm.get("food_text") or itm.get("custom_food_name")),
                    "food_text": (food["name_fa"] if food else None) or itm.get("food_text") or itm.get("custom_food_name") or "",
                    "amount": parse_nutrition_amount(itm.get("amount", 1.0), default=1.0),
                    "unit": itm.get("unit") or (food["unit"] if food else "واحد"),
                    "notes": str(itm.get("notes") or ""),
                })
            if m.get("notes"):
                target["notes"] = str(m["notes"])
        self._days_data = days

    def _snapshot_change(self) -> None:
        if self._is_undoing_redoing or self._loading_plan:
            return
        new_state = self._capture_state()
        if not hasattr(self, "_last_state") or self._last_state is None:
            self._last_state = copy.deepcopy(new_state)
            return
        if self._last_state == new_state:
            return
        self._undo_stack.append(copy.deepcopy(self._last_state))
        if len(self._undo_stack) > 60:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._last_state = copy.deepcopy(new_state)
        self._update_undo_redo_ui()
        if hasattr(self, "_draft_binder"):
            self._draft_binder.schedule()

    def _push_undo_state(self) -> None:
        self._snapshot_change()

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(copy.deepcopy(self._capture_state()))
        prev = self._undo_stack.pop()
        self._restore_state(prev)
        self._last_state = copy.deepcopy(prev)
        self._update_undo_redo_ui()

    def redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(copy.deepcopy(self._capture_state()))
        nxt = self._redo_stack.pop()
        self._restore_state(nxt)
        self._last_state = copy.deepcopy(nxt)
        self._update_undo_redo_ui()

    def _update_undo_redo_ui(self) -> None:
        can_undo = len(self._undo_stack) > 0
        can_redo = len(self._redo_stack) > 0
        for btn in self._undo_buttons:
            btn.setEnabled(can_undo)
        for btn in self._redo_buttons:
            btn.setEnabled(can_redo)
        if hasattr(self, "btn_reset") and self.btn_reset:
            self.btn_reset.setEnabled(can_undo)

    @staticmethod
    def _comparable_draft_state(payload: dict) -> dict:
        cmp_d = dict(payload or {})
        cmp_d.pop("tab_index", None)
        cmp_d.pop("active_meal_key", None)
        return cmp_d

    def _capture_draft_payload(self) -> dict:
        st = self._capture_state()
        st["editing_plan_id"] = self.editing_plan_id
        return st

    def has_unfinished_work(self) -> bool:
        if not hasattr(self, "_baseline_state"):
            return False
        return self._comparable_draft_state(self._capture_draft_payload()) != self._baseline_state

    def get_active_draft_id(self) -> str:
        return self._draft_binder.draft_id if hasattr(self, "_draft_binder") else ""

    def get_unfinished_summary(self) -> str:
        return self._get_draft_meta().get("title", "برنامه غذایی جاری")

    def _sync_draft_banner(self, active: Optional[bool] = None) -> None:
        binder = getattr(self, "_draft_binder", None)
        if active is None:
            active = bool(binder and binder.should_show_banner())
        if active:
            meta = self._get_draft_meta()
            items_count = sum(_day_item_count(d) for d in self._days_data)
            self.draft_banner.show_banner(
                title=meta.get("title", ""),
                summary=f"{to_fa_digits(items_count)} ماده غذایی",
                time_label=binder.get_time_label() if binder else "",
            )
        else:
            self.draft_banner.hide_banner()

    def _discard_active_draft(self) -> None:
        if self.editing_plan_id:
            self.load_plan_for_edit(self.editing_plan_id)
        else:
            self.reset_form(clear_draft=True)
        self._sync_draft_banner(False)

    def _get_draft_meta(self) -> dict:
        m_id = self.combo_member_top.currentData()
        m_name = self.combo_member_top.currentText().strip() if m_id else ""
        plan_title = self.txt_title.text().strip()
        items_count = sum(_day_item_count(d) for d in self._days_data)
        title_parts = [f"رژیم «{plan_title}»" if plan_title else "برنامه غذایی"]
        if m_name:
            title_parts.append(f"({m_name})")
        summary_parts = [f"{to_fa_digits(items_count)} ماده غذایی"]
        if m_name:
            summary_parts.append(f"ورزشکار: {m_name}")
        return {
            "title": " ".join(title_parts),
            "summary": " • ".join(summary_parts),
            "member_id": m_id,
            "member_name": m_name,
            "entity_id": self.editing_plan_id,
        }

    def restore_draft(self, draft: dict) -> None:
        if not isinstance(draft, dict):
            return
        payload = draft.get("payload") or {}
        binder = getattr(self, "_draft_binder", None)
        self._loading_plan = True
        ctx = binder.suspended() if binder else None
        if ctx:
            ctx.__enter__()
        try:
            self.editing_plan_id = payload.get("editing_plan_id")
            if self.editing_plan_id:
                self.lbl_header_title.setText(f"ویرایش الگوی غذایی: {payload.get('title', '')}")
            else:
                self.lbl_header_title.setText("برنامه‌ریزی تغذیه")
            self._days_cache.clear()
            self._restore_state(payload)
            self._baseline_state = dict(getattr(self, "_empty_comparable_state", {}))
            self._undo_stack.clear()
            self._redo_stack.clear()
            self._last_state = copy.deepcopy(self._capture_state())
            self._update_undo_redo_ui()
            if binder:
                binder.set_draft_id(draft["draft_id"])
        finally:
            if ctx:
                ctx.__exit__(None, None, None)
            self._loading_plan = False
        if binder:
            binder.mark_restored(draft.get("updated_at"))
        else:
            self._sync_draft_banner(True)

    # =====================================================================
    # TEMPLATE LOADING, REFRESH, SAVE, ASSIGN & RESET
    # =====================================================================

    def _detect_days_mode_for_plan(self, plan) -> str:
        meals = list(getattr(plan, "meals", None) or [])
        if not meals:
            return "all_days"

        day_names_7 = set(get_day_names_for_mode("7_days"))
        has_7 = False
        has_tr = False
        max_day_num = 0
        word_map = {
            "روز اول": 1, "روز دوم": 2, "روز سوم": 3, "روز چهارم": 4,
            "روز پنجم": 5, "روز ششم": 6, "روز هفتم": 7,
        }
        for m in meals:
            m_name = str(getattr(m, "meal_name", "") or "")
            if any(d in m_name for d in day_names_7):
                has_7 = True
            if "تمرین" in m_name or "استراحت" in m_name:
                has_tr = True
            for word, n in word_map.items():
                if word in m_name and n > max_day_num:
                    max_day_num = n
            for n in range(1, 8):
                if f"روز {n}" in m_name and n > max_day_num:
                    max_day_num = n

        if has_tr:
            return "training_rest"
        if has_7:
            return "7_days"
        if max_day_num in (2, 3, 4, 5, 6):
            return f"{max_day_num}_days"
        return "all_days"

    def _load_plan_data_to_form(self, plan) -> None:
        if not plan:
            return
        self._loading_plan = True
        try:
            self.txt_title.setText(str(getattr(plan, "title", "") or ""))

            idx_g = self.combo_goal.findData(getattr(plan, "goal", "muscle_gain"))
            if idx_g >= 0:
                self.combo_goal.blockSignals(True)
                self.combo_goal.setCurrentIndex(idx_g)
                self.combo_goal.blockSignals(False)
            self._sync_goal_pill_styles()

            tp = float(getattr(plan, "target_protein", 0) or 0)
            tc = float(getattr(plan, "target_carbs", 0) or 0)
            tf = float(getattr(plan, "target_fat", 0) or 0)
            tcal = float(getattr(plan, "target_calories", 0) or 0)
            if tp > 0:
                self.txt_target_p.setText(str(int(round(tp))))
            if tc > 0:
                self.txt_target_c.setText(str(int(round(tc))))
            if tf > 0:
                self.txt_target_f.setText(str(int(round(tf))))

            w_kg = self._current_member_weight_kg or 0.0
            if w_kg > 0:
                if tp > 0:
                    self.txt_factor_p.setText(f"{tp / w_kg:.1f}")
                if tc > 0:
                    self.txt_factor_c.setText(f"{tc / w_kg:.1f}")
                if tf > 0:
                    self.txt_factor_f.setText(f"{tf / w_kg:.1f}")

            if tcal > 0:
                self._current_member_tdee = int(round(tcal))
                self.txt_member_tdee.blockSignals(True)
                self.txt_member_tdee.setText(f"\u200f{self._current_member_tdee:,} کیلوکالری")
                self.txt_member_tdee.blockSignals(False)

            raw_water = getattr(plan, "water_target_liters", None)
            self._water_target_liters = float(raw_water) if raw_water is not None and float(raw_water) > 0 else None
            self._general_notes = str(getattr(plan, "notes", "") or "")

            self._days_cache.clear()
            pattern_key = self._detect_days_mode_for_plan(plan)
            self._prev_days_mode = pattern_key
            idx_d = self.combo_days.findData(pattern_key)
            if idx_d >= 0:
                self.combo_days.blockSignals(True)
                self.combo_days.setCurrentIndex(idx_d)
                self.combo_days.blockSignals(False)

            self._reload_foods_cache()
            day_names = get_day_names_for_mode(pattern_key)
            new_days = [_empty_day_dict(n) for n in day_names]

            for m in (getattr(plan, "meals", None) or []):
                d_name, slot_key = parse_meal_db_name(getattr(m, "meal_name", "") or "")
                if slot_key not in _MEAL_KEYS:
                    continue

                d_idx = 0
                if pattern_key != "all_days" and d_name:
                    norm_d = d_name.replace("روزهای", "").strip()
                    matched_idx = None
                    for i, cand_name in enumerate(day_names):
                        if d_name == cand_name or d_name in cand_name or (norm_d and norm_d in cand_name):
                            matched_idx = i
                            break
                    if matched_idx is not None:
                        d_idx = matched_idx

                entry = new_days[d_idx]["meals"][slot_key]
                m_note = str(getattr(m, "notes", None) or "")
                if m_note:
                    cur_n = entry["notes"]
                    entry["notes"] = f"{cur_n}\n{m_note}".strip() if cur_n else m_note

                for item in (getattr(m, "items", None) or []):
                    food_obj = getattr(item, "food", None)
                    fid = getattr(item, "food_id", None)
                    if food_obj is not None and fid is not None:
                        fd = _food_to_dict(food_obj)
                        self._foods_by_id[int(fid)] = fd
                        self._foods_cache_by_id[int(fid)] = food_obj
                    elif fid is not None and int(fid) in self._foods_by_id:
                        fd = self._foods_by_id[int(fid)]
                    else:
                        fd = {}

                    c_name = getattr(item, "custom_food_name", None)
                    f_text = fd.get("name_fa") or c_name or ""
                    unit_str = getattr(item, "unit", None) or fd.get("unit") or "واحد"
                    amt = parse_nutrition_amount(getattr(item, "amount", 1.0), default=1.0)
                    legacy_note = str(getattr(item, "notes", None) or "")
                    entry["items"].append({
                        "food_id": int(fid) if fid is not None else None,
                        "custom_food_name": c_name,
                        "food_text": f_text,
                        "amount": amt,
                        "unit": unit_str,
                        "notes": legacy_note,
                        "calories": float(fd.get("calories") or 0.0),
                        "protein_g": float(fd.get("protein_g") or 0.0),
                        "carbs_g": float(fd.get("carbs_g") or 0.0),
                        "fat_g": float(fd.get("fat_g") or 0.0),
                    })

            self._days_data = new_days
            self._active_day_idx = 0

            # Default active meal: lunch if populated, else first populated meal, else lunch
            d0_meals = new_days[0]["meals"]
            if d0_meals["lunch"]["items"]:
                active_mk = "lunch"
            else:
                active_mk = next((mk for mk in _MEAL_KEYS if d0_meals[mk]["items"]), "lunch")
            self._active_meal_key = active_mk
            self._meal_expanded_state = {
                mk: (mk == active_mk or bool(d0_meals[mk]["items"])) for mk in _MEAL_KEYS
            }

            self._meal_note_open_by_key.clear()
            self._rebuild_meal_adapters()
            self._refresh_views()
            # Ensure all meal-level note boxes start closed on load (badge shows یادداشت • 1)
            for card in self.meal_cards.values():
                card.set_note_open(False)

            self._undo_stack.clear()
            self._redo_stack.clear()
            self._last_state = copy.deepcopy(self._capture_state())
            self._update_undo_redo_ui()
        finally:
            self._loading_plan = False

    def on_template_selected(self, _index: int = 0) -> None:
        try:
            plan_id = self.combo_templates.currentData()
            if not plan_id:
                return
            plan = NutritionService.get_plan_by_id(plan_id)
            if not plan:
                return
            self._load_plan_data_to_form(plan)
            if not getattr(self, "_suppress_loaded_alert", False):
                QMessageBox.information(self, "موفقیت", f"الگوی رژیم «{plan.title}» با موفقیت در فرم بارگذاری شد.")
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطا در بارگذاری الگوی رژیم: {e}")

    def refresh_editor(self) -> None:
        self.load_members_dropdown()
        cur_tpl = self.combo_templates.currentData()
        self.load_template_dropdown()
        if cur_tpl is not None:
            idx = self.combo_templates.findData(cur_tpl)
            if idx >= 0:
                self.combo_templates.blockSignals(True)
                self.combo_templates.setCurrentIndex(idx)
                self.combo_templates.blockSignals(False)
        self._reload_foods_cache()
        self._refresh_member_health()
        self._refresh_views()

    def get_plan_data(self) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        title = self.txt_title.text().strip() or "برنامه غذایی ایرانی"
        days_mode = self.combo_days.currentData() or "all_days"
        days_count = max(1, len(self._days_data))

        bank_foods = NutritionService.get_all_foods(include_unlisted=False)
        bank_by_name = {f.name_fa.strip().lower(): f for f in bank_foods if getattr(f, "name_fa", None)}

        meals_data: List[Dict[str, Any]] = []
        total_cal = total_p = total_c = total_f = 0.0
        order_idx = 0

        for day in self._days_data:
            d_name = str(day.get("name") or "")
            day_meals = day.get("meals") or {}
            for slot in MEAL_SLOTS:
                mk = slot["key"]
                order_idx += 1
                entry = day_meals.get(mk) or {"items": [], "notes": ""}
                meal_note = str(entry.get("notes") or "")
                items_out: List[Dict[str, Any]] = []

                for itm in (entry.get("items") or []):
                    raw_text = str(itm.get("food_text") or itm.get("custom_food_name") or "").strip()
                    food_id = itm.get("food_id")
                    custom_name = itm.get("custom_food_name")

                    if not food_id:
                        if not raw_text:
                            continue
                        matched = bank_by_name.get(raw_text.lower())
                        if matched:
                            food_id = matched.id
                            custom_name = None
                        else:
                            custom_name = custom_name or raw_text

                    amount = parse_nutrition_amount(itm.get("amount", 1.0), default=1.0)
                    if amount <= 0:
                        amount = 1.0

                    fd = self._foods_by_id.get(int(food_id)) if food_id else None
                    if fd:
                        total_cal += float(fd.get("calories") or 0.0) * amount
                        total_p += float(fd.get("protein_g") or 0.0) * amount
                        total_c += float(fd.get("carbs_g") or 0.0) * amount
                        total_f += float(fd.get("fat_g") or 0.0) * amount

                    items_out.append({
                        "food_id": int(food_id) if food_id else None,
                        "custom_food_name": custom_name,
                        "amount": float(amount),
                        "unit": str(itm.get("unit") or (fd.get("unit") if fd else "") or "واحد"),
                        "notes": str(itm.get("notes") or ""),
                    })

                meals_data.append({
                    "meal_name": format_meal_db_name(d_name, mk, days_mode),
                    "order_index": order_idx,
                    "notes": meal_note if meal_note.strip() else None,
                    "items": items_out,
                })

        p_tgt = float(self._get_target_protein())
        c_tgt = float(self._get_target_carbs())
        f_tgt = float(self._get_target_fat())
        macro_cal_tgt = (p_tgt * 4.0) + (c_tgt * 4.0) + (f_tgt * 9.0)
        fallback_cal = round(total_cal / days_count, 1) if total_cal > 0 else float(self._current_member_tdee or 0.0)

        plan_info = {
            "title": title,
            "goal": self.combo_goal.currentData(),
            "target_calories": macro_cal_tgt if macro_cal_tgt > 0 else fallback_cal,
            "target_protein": p_tgt if p_tgt > 0 else round(total_p / days_count, 1),
            "target_carbs": c_tgt if c_tgt > 0 else round(total_c / days_count, 1),
            "target_fat": f_tgt if f_tgt > 0 else round(total_f / days_count, 1),
            "water_target_liters": self._water_target_liters,
            "notes": self._general_notes.strip() if self._general_notes.strip() else None,
        }
        return plan_info, meals_data

    def _handle_unregistered_foods(self, meals_data: list, mode: str = "assign") -> bool:
        unregistered_names: List[str] = []
        for m in meals_data:
            for itm in m.get("items", []):
                if not itm.get("food_id") and itm.get("custom_food_name"):
                    name = itm["custom_food_name"]
                    if name not in unregistered_names:
                        unregistered_names.append(name)

        if not unregistered_names:
            return True

        dlg = UnregisteredItemsDialog(
            item_type="food",
            unregistered_items=unregistered_names,
            mode=mode,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return False

        action = dlg.action_result
        if action == UnregisteredItemsDialog.ACTION_CANCEL:
            return False

        is_unlisted = (action == UnregisteredItemsDialog.ACTION_UNLISTED)
        name_to_id: Dict[str, int] = {}
        for name in unregistered_names:
            created = NutritionService.add_custom_food({
                "name_fa": name,
                "category": "other",
                "unit": "واحد",
                "calories": 0.0,
                "protein_g": 0.0,
                "carbs_g": 0.0,
                "fat_g": 0.0,
                "is_custom": True,
                "is_unlisted": is_unlisted,
            })
            name_to_id[name] = created.id

        for m in meals_data:
            for itm in m.get("items", []):
                c_name = itm.get("custom_food_name")
                if not itm.get("food_id") and c_name in name_to_id:
                    itm["food_id"] = name_to_id[c_name]
                    if not is_unlisted:
                        itm["custom_food_name"] = None

        if not is_unlisted:
            self._reload_foods_cache()
        return True

    def _days_for_validation(self) -> List[Dict[str, Any]]:
        """Normalizes canonical meal entries ({items, notes}) to {meal_key: [items]} for nutrition_helpers."""
        out: List[Dict[str, Any]] = []
        for d in self._days_data:
            meals_flat: Dict[str, list] = {}
            for mk, entry in (d.get("meals") or {}).items():
                if isinstance(entry, dict):
                    meals_flat[mk] = list(entry.get("items") or [])
                elif isinstance(entry, list):
                    meals_flat[mk] = list(entry)
                else:
                    meals_flat[mk] = []
            out.append({"name": d.get("name", ""), "meals": meals_flat})
        return out

    def save_plan(self, auto_reset: bool = True):
        errors = collect_nutrition_validation_errors(
            self.txt_title.text(),
            self._days_for_validation(),
            target_calories=self._get_target_calories(),
            require_member=False,
            member_id=None,
        )
        if errors:
            self._val_errors = errors
            self._val_mode = "save"
            self._focus_validation_error(0)
            return None

        plan_info, meals_data = self.get_plan_data()

        title = plan_info["title"].strip()
        all_plans = NutritionService.get_all_plans()
        other_titles = [
            p.title for p in all_plans
            if not (self.editing_plan_id and p.id == self.editing_plan_id) and p.title
        ]
        if any(t.strip().lower() == title.lower() for t in other_titles):
            from nemov.utils.duplicate_helper import get_next_numbered_name
            suggested = get_next_numbered_name(title, other_titles)
            reply = QMessageBox.question(
                self,
                "هشدار عنوان تکراری",
                f"الگوی برنامه غذایی دیگری با عنوان «{title}» از قبل در بانک الگوها ثبت شده است.\n\n"
                f"در صورت تایید، این الگو با عنوان «{suggested}» ذخیره خواهد شد.\nآیا مایل به ذخیره هستید؟",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.txt_title.setFocus()
                return None
            plan_info["title"] = suggested
            self.txt_title.setText(suggested)

        if not self._handle_unregistered_foods(meals_data, mode="save"):
            return None

        try:
            from nemov.utils.logger import log_info
            if self.editing_plan_id:
                plan = NutritionService.update_nutrition_plan(self.editing_plan_id, plan_info, meals_data)
                if auto_reset:
                    self.reset_form()
                else:
                    self.load_template_dropdown()
                log_info(f"Updated nutrition plan template: '{plan.title}' (ID: {plan.id})")
                QMessageBox.information(self, "موفقیت", f"الگوی برنامه غذایی «{plan.title}» با موفقیت به‌روزرسانی شد.")
            else:
                plan = NutritionService.create_nutrition_plan(plan_info, meals_data)
                if auto_reset:
                    self.reset_form(clear_draft=False)
                self.load_template_dropdown()
                log_info(f"Created nutrition plan template: '{plan.title}' (ID: {plan.id})")
                QMessageBox.information(self, "موفقیت", "الگوی برنامه غذایی با موفقیت در بانک ذخیره شد.")
            if hasattr(self, "_draft_binder"):
                self._draft_binder.clear_draft(rotate_id=True)
            self._baseline_state = self._comparable_draft_state(self._capture_draft_payload())
            return plan
        except Exception as e:
            tb = traceback.format_exc()
            from nemov.utils.logger import log_error
            from nemov.views.components.error_dialog import show_error_dialog
            log_error(f"Error saving nutrition template: {e}\n{tb}")
            show_error_dialog(
                parent=self,
                message="متاسفانه در ذخیره‌سازی الگوی برنامه غذایی خطایی رخ داد.",
                technical_details=tb,
                title="خطا در ذخیره برنامه غذایی",
            )
            return None

    def assign_plan(self):
        member_id = self.combo_member_top.resolve_current_data()
        errors = collect_nutrition_validation_errors(
            self.txt_title.text(),
            self._days_for_validation(),
            target_calories=self._get_target_calories(),
            require_member=True,
            member_id=member_id,
        )
        if errors:
            self._val_errors = errors
            self._val_mode = "assign"
            self._focus_validation_error(0)
            return None

        plan_info, meals_data = self.get_plan_data()

        title = plan_info["title"].strip()
        existing_asgns = NutritionService.get_member_assignments(member_id)
        if existing_asgns:
            member = MemberService.get_member_by_id(member_id)
            member_name = member.full_name if member else "این ورزشکار"
            other_titles = [asgn.plan.title for asgn in existing_asgns if asgn.plan and asgn.plan.title]
            if any(t.strip().lower() == title.lower() for t in other_titles):
                from nemov.utils.duplicate_helper import get_next_numbered_name
                suggested = get_next_numbered_name(title, other_titles)
                reply = QMessageBox.question(
                    self,
                    "هشدار برنامه تکراری برای ورزشکار",
                    f"برای ورزشکار «{member_name}» قبلاً برنامه غذایی با عنوان «{title}» صادر شده است.\n\n"
                    f"در صورت تایید، این برنامه با عنوان «{suggested}» برای ایشان صادر خواهد شد.\nآیا مطمئن هستید؟",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    self.txt_title.setFocus()
                    return None
                plan_info["title"] = suggested
                self.txt_title.setText(suggested)

        if not self._handle_unregistered_foods(meals_data, mode="assign"):
            return None

        try:
            plan = NutritionService.create_nutrition_plan(plan_info, meals_data)
            NutritionService.assign_nutrition_plan(member_id, plan.id)
            from nemov.utils.logger import log_info
            log_info(f"Assigned nutrition plan '{plan.title}' to member ID {member_id}")
            QMessageBox.information(self, "موفقیت", "برنامه غذایی با موفقیت به ورزشکار تخصیص یافت.")
            self.reset_form()
            return plan
        except Exception as e:
            tb = traceback.format_exc()
            from nemov.utils.logger import log_error
            from nemov.views.components.error_dialog import show_error_dialog
            log_error(f"Error assigning nutrition plan: {e}\n{tb}")
            show_error_dialog(
                parent=self,
                message="متاسفانه در تخصیص برنامه غذایی به ورزشکار خطایی رخ داد.",
                technical_details=tb,
                title="خطا در تخصیص برنامه غذایی",
            )
            return None

    def revert_changes(self) -> None:
        if self.editing_plan_id:
            self.load_plan_for_edit(self.editing_plan_id)
            QMessageBox.information(self, "بازنشانی", "تغییرات لغو شد و برنامه غذایی به حالت ذخیره‌شده اولیه بازگشت.")
        else:
            self.reset_form()
            QMessageBox.information(self, "بازنشانی", "فرم برنامه غذایی بازنشانی شد.")

    def reset_form(self, clear_draft: bool = True) -> None:
        binder = getattr(self, "_draft_binder", None)
        ctx = binder.suspended() if binder else None
        if ctx:
            ctx.__enter__()
        try:
            self.editing_plan_id = None
            self._days_cache.clear()
            self._clear_validation_highlights()
            self.validation_callout.hide()
            self.undo_delete_banner.hide()
            if self.undo_delete_banner.timer.isActive():
                self.undo_delete_banner.timer.stop()
            if self.undo_delete_banner._anim_timer.isActive():
                self.undo_delete_banner._anim_timer.stop()

            self._prev_days_mode = "7_days"
            self._water_target_liters = None
            self._general_notes = ""
            self._active_day_idx = 0
            self._active_meal_key = "breakfast"
            self._meal_expanded_state = {mk: (mk == "breakfast") for mk in _MEAL_KEYS}
            self.lbl_header_title.setText("برنامه‌ریزی تغذیه")

            for w in (
                self.txt_title, self.combo_goal, self.combo_days, self.combo_templates,
                self.txt_target_p, self.txt_target_c, self.txt_target_f,
                self.txt_factor_p, self.txt_factor_c, self.txt_factor_f,
            ):
                w.blockSignals(True)
            self.txt_title.clear()
            self.combo_goal.setCurrentIndex(0)
            self.combo_days.setCurrentIndex(0)
            if self.combo_templates.count() > 0:
                self.combo_templates.setCurrentIndex(0)
            self.txt_target_p.setText("0")
            self.txt_target_c.setText("0")
            self.txt_target_f.setText("0")
            init_goal = self.combo_goal.itemData(0) or "muscle_gain"
            facs = self.GOAL_MACRO_FACTORS.get(init_goal, self.GOAL_MACRO_FACTORS["maintenance"])
            self.txt_factor_p.setText(f"{facs['protein']:.1f}")
            self.txt_factor_c.setText(f"{facs['carbs']:.1f}")
            self.txt_factor_f.setText(f"{facs['fat']:.1f}")
            for w in (
                self.txt_title, self.combo_goal, self.combo_days, self.combo_templates,
                self.txt_target_p, self.txt_target_c, self.txt_target_f,
                self.txt_factor_p, self.txt_factor_c, self.txt_factor_f,
            ):
                w.blockSignals(False)

            self.food_rail.clear_selection()
            self._sync_member_combos(None, recalculate_macros=False)
            self._days_data = [_empty_day_dict(n) for n in get_day_names_for_mode("7_days")]
            self._meal_note_open_by_key.clear()
            self._sync_goal_pill_styles()
            self._rebuild_meal_adapters()
            self._refresh_views()
            for card in self.meal_cards.values():
                card.set_note_open(False)

            self._undo_stack.clear()
            self._redo_stack.clear()
            self._last_state = copy.deepcopy(self._capture_state())
            self._baseline_state = self._comparable_draft_state(self._capture_draft_payload())
            self._empty_comparable_state = dict(self._baseline_state)
            self._update_undo_redo_ui()
        finally:
            if ctx:
                ctx.__exit__(None, None, None)
        if clear_draft and binder:
            binder.clear_draft(rotate_id=True)

    def load_plan_for_edit(self, plan_id: int) -> None:
        self._suppress_loaded_alert = True
        binder = getattr(self, "_draft_binder", None)
        ctx = binder.suspended() if binder else None
        if ctx:
            ctx.__enter__()
        try:
            self.editing_plan_id = plan_id
            self._days_cache.clear()
            self._clear_validation_highlights()
            self.validation_callout.hide()
            plan = NutritionService.get_plan_by_id(plan_id)
            if plan:
                self.lbl_header_title.setText(f"ویرایش الگوی غذایی: {plan.title}")
                self._load_plan_data_to_form(plan)
                self._baseline_state = self._comparable_draft_state(self._capture_draft_payload())
        finally:
            if ctx:
                ctx.__exit__(None, None, None)
            self._suppress_loaded_alert = False
        if binder:
            binder.clear_draft(rotate_id=True)

    # =====================================================================
    # SMART CONTEXTUAL VALIDATION (SmartValidationCallout)
    # =====================================================================

    def _on_title_edited(self, _text: str) -> None:
        self._snapshot_change()
        self._on_validation_field_edited("title")

    def _on_meals_scrolled(self) -> None:
        if self.validation_callout.isVisible():
            self.validation_callout.reposition()

    def _clear_validation_highlights(self) -> None:
        if self._val_active_target is not None:
            self._val_active_target.setStyleSheet("")
            self._val_active_target = None
        self.apply_theme()

    def _set_target_highlight(self, widget: QWidget, state: Optional[str]) -> None:
        tok = get_studio_tokens()
        if state == "error":
            bd, bg = str(tok["crimson"]), str(tok["crimson_bg"])
        elif state == "fixed":
            bd, bg = str(tok["emerald"]), str(tok["emerald_bg"])
        else:
            widget.setStyleSheet("")
            return
        cls_name = "QComboBox" if isinstance(widget, SearchableComboBox) else "QLineEdit"
        widget.setStyleSheet(f"""
            {cls_name} {{
                background-color: {bg};
                border: 2px solid {bd};
                border-radius: 8px;
                color: {tok["text"]};
                font-size: 11px;
                font-weight: bold;
                padding: 0px 8px;
            }}
        """)

    def _resolve_target_widget(self, err: dict) -> Optional[QWidget]:
        rule = err.get("rule")
        if rule == "title":
            return self.txt_title
        if rule == "member":
            return self.combo_member_top
        if rule == "target_calories":
            if not self._rail_visible:
                self.set_side_rail_visible(True, animate=False)
            self.food_rail.set_rail_mode("rings", animate=False, emit_signal=True)
            self.rings_card.set_collapsed(False)
            self.rings_card.set_active_tab(1)
            return self.txt_member_tdee
        if rule == "empty_plan":
            if not self._rail_visible:
                self.set_side_rail_visible(True, animate=False)
            self.food_rail.set_rail_mode("food", animate=False, emit_signal=True)
            return self.food_rail.txt_search
        if rule == "item_amount":
            tkey = str(err.get("target_key") or "")
            parts = tkey.split(":")
            if len(parts) == 4:
                mk = parts[2]
                try:
                    item_idx = int(parts[3])
                except ValueError:
                    item_idx = 0
                if mk == self._active_meal_key and 0 <= item_idx < len(self._active_row_cards):
                    return self._active_row_cards[item_idx].txt_amount
                card = self.meal_cards.get(mk)
                if card and 0 <= item_idx < len(card._row_cards):
                    return card._row_cards[item_idx].txt_amount
        return self.txt_title

    def _current_error_is_fixed(self, err: dict) -> bool:
        member_id = self.combo_member_top.resolve_current_data()
        remaining = collect_nutrition_validation_errors(
            self.txt_title.text(),
            self._days_for_validation(),
            target_calories=self._get_target_calories(),
            require_member=(self._val_mode == "assign"),
            member_id=member_id,
        )
        tkey = err.get("target_key")
        return all(r.get("target_key") != tkey for r in remaining)

    def _focus_validation_error(self, idx: int) -> None:
        if not self._val_errors:
            self.validation_callout.hide()
            self._clear_validation_highlights()
            return
        self._clear_validation_highlights()
        self._val_idx = max(0, min(len(self._val_errors) - 1, int(idx)))
        err = self._val_errors[self._val_idx]

        d_idx = err.get("day_idx")
        if d_idx is not None:
            if self._view_mode != "day":
                self._set_view_mode("day")
            self._active_day_idx = max(0, min(len(self._days_data) - 1, int(d_idx)))
            mk = err.get("meal_key")
            if mk in _MEAL_KEYS:
                self._active_meal_key = mk
                self._meal_expanded_state[mk] = True
            self._refresh_views()

        target = self._resolve_target_widget(err)
        if target is None:
            return
        is_fixed = self._current_error_is_fixed(err)
        st = "fixed" if is_fixed else "error"
        rule = err.get("rule")
        if rule in ("title", "member", "target_calories", "item_amount"):
            self._set_target_highlight(target, st)
            self._val_active_target = target
        if rule == "item_amount":
            self.meals_scroll.ensureWidgetVisible(target, 24, 90)

        node = target
        while node is not None and node is not self:
            if node.layout() is not None:
                node.layout().activate()
            node = node.parentWidget()
        if self.layout() is not None:
            self.layout().activate()

        self.validation_callout.show_for_target(
            target=target,
            msg=err.get("msg", ""),
            index=self._val_idx,
            total=len(self._val_errors),
            is_fixed=is_fixed,
        )
        QTimer.singleShot(0, self.validation_callout.reposition)
        target.setFocus()

    def _on_validation_field_edited(self, target_key: str) -> None:
        if not self.validation_callout.isVisible() or not self._val_errors:
            return
        err = self._val_errors[self._val_idx]
        if err.get("target_key") != target_key and not (
            target_key == "empty_plan" and err.get("rule") == "empty_plan"
        ):
            return
        is_fixed = self._current_error_is_fixed(err)
        st = "fixed" if is_fixed else "error"
        target = self._resolve_target_widget(err)
        if target is None:
            return
        if err.get("rule") in ("title", "member", "target_calories", "item_amount"):
            self._set_target_highlight(target, st)
        self.validation_callout.show_for_target(
            target=target,
            msg=err.get("msg", ""),
            index=self._val_idx,
            total=len(self._val_errors),
            is_fixed=is_fixed,
        )

    def _confirm_current_validation_fix(self) -> None:
        member_id = self.combo_member_top.resolve_current_data()
        remaining = collect_nutrition_validation_errors(
            self.txt_title.text(),
            self._days_for_validation(),
            target_calories=self._get_target_calories(),
            require_member=(self._val_mode == "assign"),
            member_id=member_id,
        )
        self._clear_validation_highlights()
        if not remaining:
            self._val_errors = []
            self._val_idx = 0
            self.validation_callout.hide()
            self._show_toast("همه خطاها اصلاح شد — برنامه آماده ثبت است")
            return
        next_idx = self._val_idx if self._val_idx < len(remaining) else 0
        self._val_errors = remaining
        self._focus_validation_error(next_idx)
