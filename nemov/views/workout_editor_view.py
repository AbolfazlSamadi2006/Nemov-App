# -*- coding: utf-8 -*-
"""
nemov/views/workout_editor_view.py
Redesigned Nemov Workout Studio combining:
- Unified Smart Header (Title, unified SearchableComboBox Athlete picker, Template loader,
  Level, Undo/Redo Rocker, 6 Goal pills, adaptive HealthSeverityHeaderWidget + animated
  3-column drawer, 3 live KPI pills).
- Collapsible QuickExerciseLibraryRail (instant Persian/English search, 3x3 muscle filter grid,
  ordered multi-select queue with animated batch-add bar, custom exercise entry, and clean
  Front/Back flip anatomy mannequin with red/emerald shading & volume bars).
- Single-Day Detail View (compact WorkoutExerciseRowCard rows, Superset/Triset right-edge
  connectors, Persian set_type selector, inline note bar, drag-and-drop reordering).
- Approved Option A Weekly Kanban Board View (cross-day exercise DnD, column DnD, slim
  weekly summary bar flush with side rail).
- SmartValidationCallout anchored overlay with live emerald fix confirmation.
- 5-second UndoDeleteBanner for non-empty day deletion.
- Full API compatibility with MainWindow, DraftService, templates, and existing adapters.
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
    QInputDialog,
    QLabel,
    QLineEdit,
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
from nemov.services.workout_service import WorkoutService
from nemov.utils.theme_manager import ThemeManager
from nemov.utils.workout_helpers import (
    GOAL_OPTIONS,
    calc_day_metrics,
    classify_member_health_alerts,
    collect_workout_validation_errors,
    compute_set_group_roles,
    format_workout_day_header,
    get_exercise_health_caution,
    map_exercise_to_muscle_key,
    normalize_set_type,
    to_fa_digits,
)
from nemov.views.components.day_management_dialogs import (
    DayIncreaseChoiceDialog,
    DaySelectionReductionDialog,
)
from nemov.views.components.draft_banner import DraftBanner
from nemov.views.components.field_validator import (
    validate_workout_reps,
    validate_workout_rest,
    validate_workout_sets,
    validate_workout_weight,
)
from nemov.views.components.searchable_combo_box import SearchableComboBox
from nemov.views.components.undo_delete_banner import UndoDeleteBanner
from nemov.views.components.undo_redo_rocker import UndoRedoRockerWidget
from nemov.views.components.unregistered_items_dialog import UnregisteredItemsDialog
from nemov.views.components.workout_studio_widgets import (
    AnimatedRailToggleButton,
    DraggableDayTabBar,
    HealthSeverityHeaderWidget,
    NoWheelComboBox,
    NoWheelEventFilter,
    QuickExerciseLibraryRail,
    SlidingViewSwitcher,
    SmartValidationCallout,
    WeeklyKanbanBoardWidget,
    WorkoutExerciseRowCard,
    WorkoutTableHeader,
    _clear_layout_immediate,
    _draw_check_mark,
    _draw_plus,
    _make_vector_icon,
    _slim_scrollbar_qss,
    get_studio_tokens,
)


# =========================================================================
# COMPATIBILITY DIALOGS (Preserved public API)
# =========================================================================

class ExerciseNotesDialog(QDialog):
    def __init__(self, exercise_name: str, current_notes: str, default_bank_notes: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("توضیحات و نکات حرکت ورزشی")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(520, 370)
        self.result_notes = current_notes or ""
        self.default_bank_notes = default_bank_notes or ""

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        lbl_title = QLabel(f"توضیحات حرکت: <b>{exercise_name}</b>")
        lbl_title.setObjectName("h2")
        layout.addWidget(lbl_title)

        lbl_hint = QLabel(
            "این توضیحات ویژه این برنامه تمرینی است. ویرایش آن تغییری در توضیحات پایه در «بانک حرکات ورزشی» ایجاد نمی‌کند."
        )
        lbl_hint.setWordWrap(True)
        lbl_hint.setObjectName("muted_text")
        layout.addWidget(lbl_hint)

        self.txt_notes = QTextEdit()
        self.txt_notes.setPlaceholderText("نکات اختصاصی مربی برای این حرکت، شیوه اجرا، دامنه حرکت و احتیاط‌ها")
        self.txt_notes.setText(self.result_notes)
        self.txt_notes.setStyleSheet("font-size: 12px; padding: 8px; border-radius: 6px;")
        layout.addWidget(self.txt_notes)

        btn_row_mid = QHBoxLayout()
        if self.default_bank_notes:
            btn_reset_bank = QPushButton("بازنشانی به توضیحات پیش‌فرض بانک")
            btn_reset_bank.setObjectName("secondary_button")
            btn_reset_bank.setFixedHeight(34)
            btn_reset_bank.setStyleSheet("font-size: 11px; padding: 4px 12px;")
            btn_reset_bank.clicked.connect(self._reset_to_bank)
            btn_row_mid.addWidget(btn_reset_bank)
        btn_row_mid.addStretch()
        layout.addLayout(btn_row_mid)

        btn_box = QHBoxLayout()
        btn_save = QPushButton("ثبت توضیحات")
        btn_save.setObjectName("primary_button")
        btn_save.setFixedHeight(36)
        btn_save.clicked.connect(self._on_save)

        btn_cancel = QPushButton("انصراف")
        btn_cancel.setObjectName("secondary_button")
        btn_cancel.setFixedHeight(36)
        btn_cancel.clicked.connect(self.reject)

        btn_box.addWidget(btn_save)
        btn_box.addStretch()
        btn_box.addWidget(btn_cancel)
        layout.addLayout(btn_box)

    def _reset_to_bank(self):
        self.txt_notes.setText(self.default_bank_notes)

    def _on_save(self):
        self.result_notes = self.txt_notes.toPlainText().strip()
        self.accept()


class IncompletePlanWarningDialog(QDialog):
    """Warning modal when one or more training days have no exercises."""

    def __init__(self, empty_days: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("هشدار تکمیل نبودن روزهای برنامه")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedSize(520, 290)
        palette = ThemeManager.get_current_palette()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(12)
        lbl_header = QLabel("برخی از روزهای برنامه تمرینی فاقد حرکت هستند!")
        lbl_header.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {palette.primary};")
        lbl_header.setWordWrap(True)
        header_layout.addWidget(lbl_header, 1)
        layout.addLayout(header_layout)

        lbl_desc_top = QLabel("روزهای زیر هنوز تکمیل نشده‌اند و هیچ حرکتی در آن‌ها تعریف نشده است:")
        lbl_desc_top.setWordWrap(True)
        lbl_desc_top.setObjectName("muted_text")
        layout.addWidget(lbl_desc_top)

        days_names = " ، ".join([title for _, title in empty_days])
        lbl_days_badge = QLabel(f"◀  {days_names}")
        lbl_days_badge.setWordWrap(True)
        lbl_days_badge.setStyleSheet(f"""
            color: {palette.primary};
            font-size: 13px;
            font-weight: bold;
            background-color: {palette.bg_surface};
            border: 1px solid {palette.border};
            border-radius: 6px;
            padding: 8px 12px;
        """)
        layout.addWidget(lbl_days_badge)

        lbl_desc_bottom = QLabel("آیا مایلید عملیات را لغو کرده و برنامه را تکمیل کنید، یا برنامه به همین صورت ناقص ثبت شود؟")
        lbl_desc_bottom.setWordWrap(True)
        lbl_desc_bottom.setObjectName("muted_text")
        layout.addWidget(lbl_desc_bottom)

        layout.addStretch()

        btn_box = QHBoxLayout()
        btn_box.setSpacing(12)

        self.btn_cancel_and_complete = QPushButton("لغو و تکمیل برنامه")
        self.btn_cancel_and_complete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel_and_complete.setFixedHeight(40)
        self.btn_cancel_and_complete.setDefault(True)
        self.btn_cancel_and_complete.setObjectName("danger_button")
        self.btn_cancel_and_complete.clicked.connect(self.reject)

        self.btn_proceed_incomplete = QPushButton("ادامه و ثبت ناقص")
        self.btn_proceed_incomplete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_proceed_incomplete.setFixedHeight(40)
        self.btn_proceed_incomplete.setObjectName("secondary_button")
        self.btn_proceed_incomplete.clicked.connect(self.accept)

        btn_box.addWidget(self.btn_cancel_and_complete, 2)
        btn_box.addWidget(self.btn_proceed_incomplete, 2)
        layout.addLayout(btn_box)
        self.btn_cancel_and_complete.setFocus()


# =========================================================================
# LIGHTWEIGHT COMPATIBILITY ADAPTERS (For existing callers & tests)
# =========================================================================

class _DayTitleProxy:
    """QLineEdit-like proxy referencing a single day's title inside WorkoutEditorView._days_data."""

    def __init__(self, editor: "WorkoutEditorView", day_idx: int):
        self._editor = editor
        self._day_idx = day_idx

    def text(self) -> str:
        if 0 <= self._day_idx < len(self._editor._days_data):
            return str(self._editor._days_data[self._day_idx].get("day_title") or "")
        return ""

    def setText(self, val: str) -> None:
        if 0 <= self._day_idx < len(self._editor._days_data):
            self._editor._days_data[self._day_idx]["day_title"] = str(val or "")
            if self._day_idx == self._editor._active_day_idx:
                self._editor.txt_day_title.blockSignals(True)
                self._editor.txt_day_title.setText(str(val or ""))
                self._editor.txt_day_title.blockSignals(False)
            self._editor._refresh_views()


class _ExerciseCellComboProxy:
    """Minimal QComboBox-like adapter for col 0 of _DayTableAdapter."""

    def __init__(self, editor: "WorkoutEditorView", day_idx: int, row_idx: int):
        self._editor = editor
        self._day_idx = day_idx
        self._row_idx = row_idx

    def _row_dict(self) -> Optional[dict]:
        if 0 <= self._day_idx < len(self._editor._days_data):
            exs = self._editor._days_data[self._day_idx].get("exercises") or []
            if 0 <= self._row_idx < len(exs):
                return exs[self._row_idx]
        return None

    def currentData(self):
        d = self._row_dict()
        return d.get("exercise_id") if d else None

    def currentText(self) -> str:
        d = self._row_dict()
        if not d:
            return ""
        return str(d.get("exercise_text") or d.get("custom_exercise_name") or "")

    def currentIndex(self) -> int:
        d = self._row_dict()
        if not d or not d.get("exercise_id"):
            return -1
        for i, ex in enumerate(self._editor._exercises_cache):
            if int(ex.get("id", -1)) == int(d["exercise_id"]):
                return i
        return -1

    def setCurrentIndex(self, idx: int) -> None:
        d = self._row_dict()
        if d is None or idx < 0 or idx >= len(self._editor._exercises_cache):
            return
        ex = self._editor._exercises_cache[idx]
        d["exercise_id"] = ex["id"]
        d["exercise_text"] = ex["name_fa"]
        d["custom_exercise_name"] = None
        d["name_en"] = ex.get("name_en", "")
        d["primary_muscle"] = ex.get("primary_muscle", "")
        d["muscle_key"] = ex.get("muscle_key", "")
        d["equipment"] = ex.get("equipment", "")
        d["is_corrective"] = bool(ex.get("is_corrective", False))
        d["contraindications"] = ex.get("contraindications", "")
        d["default_bank_notes"] = ex.get("description", "")
        self._editor._snapshot_change()
        self._editor._refresh_views()

    def setEditText(self, text: str) -> None:
        d = self._row_dict()
        if d is None:
            return
        clean = str(text or "").strip()
        d["exercise_id"] = None
        d["exercise_text"] = clean
        d["custom_exercise_name"] = clean
        self._editor._snapshot_change()
        self._editor._refresh_views()


class _RowTextProxy:
    """Minimal QLineEdit-like adapter for numeric columns in _DayTableAdapter."""

    def __init__(self, editor: "WorkoutEditorView", day_idx: int, row_idx: int, key: str):
        self._editor = editor
        self._day_idx = day_idx
        self._row_idx = row_idx
        self._key = key

    def _row_dict(self) -> Optional[dict]:
        if 0 <= self._day_idx < len(self._editor._days_data):
            exs = self._editor._days_data[self._day_idx].get("exercises") or []
            if 0 <= self._row_idx < len(exs):
                return exs[self._row_idx]
        return None

    def text(self) -> str:
        d = self._row_dict()
        return str(d.get(self._key, "")) if d else ""

    def setText(self, val: str) -> None:
        d = self._row_dict()
        if d is None:
            return
        d[self._key] = str(val)
        if self._day_idx == self._editor._active_day_idx and self._row_idx < len(self._editor._row_cards):
            w = self._editor._row_cards[self._row_idx].get_field_widget(self._key)
            if isinstance(w, QLineEdit):
                w.blockSignals(True)
                w.setText(str(val))
                w.blockSignals(False)
        self._editor._snapshot_change()
        self._editor._refresh_metrics_and_anatomy()


class _RowNoteProxy:
    """Minimal property-holder adapter matching legacy btn_notes cellWidget(r, 6)."""

    def __init__(self, editor: "WorkoutEditorView", day_idx: int, row_idx: int):
        self._editor = editor
        self._day_idx = day_idx
        self._row_idx = row_idx

    def property(self, name: str):
        if 0 <= self._day_idx < len(self._editor._days_data):
            exs = self._editor._days_data[self._day_idx].get("exercises") or []
            if 0 <= self._row_idx < len(exs):
                return exs[self._row_idx].get(name)
        return None

    def setProperty(self, name: str, val) -> None:
        if 0 <= self._day_idx < len(self._editor._days_data):
            exs = self._editor._days_data[self._day_idx].get("exercises") or []
            if 0 <= self._row_idx < len(exs):
                exs[self._row_idx][name] = val


class _RowDeleteHandle:
    """Minimal token adapter matching legacy btn_del cellWidget(r, 7)."""

    def __init__(self, day_idx: int, row_idx: int):
        self.day_idx = day_idx
        self.row_idx = row_idx

    def __eq__(self, other) -> bool:
        return isinstance(other, _RowDeleteHandle) and self.day_idx == other.day_idx and self.row_idx == other.row_idx


class _DayTableAdapter:
    """QTableWidget-like compatibility facade over a day's canonical list of exercise dicts."""

    def __init__(self, editor: "WorkoutEditorView", day_idx: int):
        self._editor = editor
        self.day_idx = day_idx

    def rowCount(self) -> int:
        if 0 <= self.day_idx < len(self._editor._days_data):
            return len(self._editor._days_data[self.day_idx].get("exercises") or [])
        return 0

    def setRowCount(self, count: int) -> None:
        if 0 <= self.day_idx < len(self._editor._days_data) and count == 0:
            self._editor._days_data[self.day_idx]["exercises"] = []
            self._editor._refresh_views()

    def insertRow(self, idx: int) -> None:
        if 0 <= self.day_idx < len(self._editor._days_data):
            exs = self._editor._days_data[self.day_idx].setdefault("exercises", [])
            exs.insert(max(0, min(len(exs), idx)), self._editor._blank_exercise_dict())

    def removeRow(self, idx: int) -> None:
        if 0 <= self.day_idx < len(self._editor._days_data):
            exs = self._editor._days_data[self.day_idx].get("exercises") or []
            if 0 <= idx < len(exs):
                exs.pop(idx)
                self._editor._refresh_views()

    def cellWidget(self, row: int, col: int):
        if row < 0 or row >= self.rowCount():
            return None
        if col == 0:
            return _ExerciseCellComboProxy(self._editor, self.day_idx, row)
        if col == 1:
            return _RowTextProxy(self._editor, self.day_idx, row, "sets")
        if col == 2:
            return _RowTextProxy(self._editor, self.day_idx, row, "reps")
        if col == 3:
            return _RowTextProxy(self._editor, self.day_idx, row, "weight")
        if col == 4:
            return _RowTextProxy(self._editor, self.day_idx, row, "rest")
        if col == 5:
            return _RowTextProxy(self._editor, self.day_idx, row, "tempo")
        if col == 6:
            return _RowNoteProxy(self._editor, self.day_idx, row)
        if col == 7:
            return _RowDeleteHandle(self.day_idx, row)
        return None


class _DayTabsAdapter:
    """Lightweight QTabWidget-like compatibility adapter for self.tabs."""

    def __init__(self, editor: "WorkoutEditorView"):
        self._editor = editor

    def count(self) -> int:
        return len(self._editor._days_data)

    def currentIndex(self) -> int:
        return self._editor._active_day_idx

    def setCurrentIndex(self, idx: int) -> None:
        self._editor._select_day(idx, switch_to_day_view=False)

    def widget(self, _idx: int) -> QWidget:
        return self._editor.main_card

    def setTabText(self, _idx: int, _text: str) -> None:
        self._editor._rebuild_day_tabs()


class _EnterConfirmFilter(QObject):
    """Confirms fixed SmartValidationCallout when user presses Enter inside an input."""

    def __init__(self, editor: "WorkoutEditorView"):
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
# MAIN WORKOUT EDITOR VIEW
# =========================================================================

class WorkoutEditorView(QWidget):
    manage_templates_requested = pyqtSignal()
    open_exercise_bank_requested = pyqtSignal()
    back_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("workout_studio_root")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self.editing_plan_id: Optional[int] = None
        self._days_data: List[dict] = [{"day_title": "", "exercises": []} for _ in range(3)]
        self._active_day_idx: int = 0
        self._days_cache: Dict[int, list] = {}
        self._prev_num_days: int = 3
        self._view_mode: str = "day"  # "day" | "board"
        self._rail_visible: bool = True

        self._exercises_cache: List[dict] = []
        self._exercises_by_id: Dict[int, dict] = {}
        self._last_exercises_signature: Optional[tuple] = None
        self._health_summary: Dict[str, Any] = {
            "total": 0, "critical": [], "joint": [], "other": [], "all": [], "caution_tokens": set()
        }

        self._undo_stack: List[dict] = []
        self._redo_stack: List[dict] = []
        self._undo_buttons: List[Any] = []
        self._redo_buttons: List[Any] = []
        self._is_undoing_redoing: bool = False
        self._loading_plan: bool = False
        self._last_synced_member_id: Optional[int] = None
        self._row_cards: List[WorkoutExerciseRowCard] = []
        self.day_tables: List[Tuple[_DayTitleProxy, _DayTableAdapter]] = []
        self.goal_buttons: Dict[str, QPushButton] = {}

        # Smart Validation state
        self._val_errors: List[dict] = []
        self._val_idx: int = 0
        self._val_mode: str = "assign"
        self._val_active_target: Optional[QWidget] = None
        self._val_active_field_info: Optional[Tuple[int, int, str]] = None

        self._wheel_filter = NoWheelEventFilter(self)
        self._enter_filter = _EnterConfirmFilter(self)

        self.init_ui()
        self.tabs = _DayTabsAdapter(self)
        self._reload_exercises_cache()
        self._rebuild_day_adapters()
        self._refresh_views()
        self._apply_theme()

        self._last_state = self._capture_state()
        self._baseline_state = self._comparable_draft_state(self._capture_draft_payload())
        self._empty_comparable_state = dict(self._baseline_state)
        self._update_undo_redo_ui()

        self._draft_binder = DebouncedDraftBinder(
            parent=self,
            section="workout_editor",
            section_title="برنامه‌ریزی تمرینی",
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

        ThemeManager.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _key: str):
        try:
            self._apply_theme()
            self._refresh_views()
        except RuntimeError:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        self.load_members_dropdown()
        self.load_template_dropdown()
        self._reload_exercises_cache(force=False)
        self._refresh_member_health()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "validation_callout") and self.validation_callout.isVisible():
            self.validation_callout.reposition()
        if hasattr(self, "_toast_lbl") and self._toast_lbl.isVisible():
            self._position_toast()

    # =====================================================================
    # UI CONSTRUCTION
    # =====================================================================

    def init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(9)

        # ---- Top Action Bar ----
        top_bar = QHBoxLayout()
        top_bar.setSpacing(7)

        self.btn_back = QPushButton("بازگشت به صفحه قبل")
        self.btn_back.setObjectName("back_button")
        self.btn_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_back.clicked.connect(self.back_requested.emit)

        self.lbl_header_title = QLabel("برنامه‌ریزی تمرینی")
        self.lbl_header_title.setObjectName("h1")

        self.btn_reset = QPushButton("بازنشانی تغییرات")
        self.btn_reset.setObjectName("secondary_button")
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.setEnabled(False)
        self.btn_reset.clicked.connect(self.revert_changes)

        self.btn_new_plan = QPushButton("برنامه جدید")
        self.btn_new_plan.setObjectName("secondary_button")
        self.btn_new_plan.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_plan.clicked.connect(lambda: self.reset_to_new_plan())

        self.btn_manage_tpl = QPushButton("مدیریت و مشاهده الگوها")
        self.btn_manage_tpl.setObjectName("secondary_button")
        self.btn_manage_tpl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manage_tpl.clicked.connect(self.manage_templates_requested.emit)

        self.btn_exercise_bank = QPushButton("بانک حرکات ورزشی")
        self.btn_exercise_bank.setObjectName("secondary_button")
        self.btn_exercise_bank.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_exercise_bank.clicked.connect(self.open_exercise_bank_requested.emit)

        top_bar.addWidget(self.btn_back)
        top_bar.addWidget(self.lbl_header_title)
        top_bar.addStretch(1)
        top_bar.addWidget(self.btn_reset)
        top_bar.addWidget(self.btn_new_plan)
        top_bar.addWidget(self.btn_manage_tpl)
        top_bar.addWidget(self.btn_exercise_bank)
        root.addLayout(top_bar)

        # ---- Banners (Draft + 5-sec Undo Day Delete) ----
        self.draft_banner = DraftBanner(self)
        self.draft_banner.discard_clicked.connect(self._discard_active_draft)
        root.addWidget(self.draft_banner)

        self.undo_delete_banner = UndoDeleteBanner(self)
        root.addWidget(self.undo_delete_banner)

        # ---- Unified Smart Header Card ----
        self.header_card = QFrame(self)
        self.header_card.setObjectName("studio_header_card")
        hdr_lay = QVBoxLayout(self.header_card)
        hdr_lay.setContentsMargins(12, 10, 12, 10)
        hdr_lay.setSpacing(8)

        # Row 1: Title | Unified Athlete | Template | Level | Undo/Redo Rocker
        r1 = QHBoxLayout()
        r1.setSpacing(8)

        def _field_box(lbl_text: str, widget: QWidget, stretch: int = 0) -> QVBoxLayout:
            vbox = QVBoxLayout()
            vbox.setContentsMargins(0, 0, 0, 0)
            vbox.setSpacing(3)
            lbl = QLabel(lbl_text, self.header_card)
            lbl.setObjectName("studio_field_label")
            vbox.addWidget(lbl)
            vbox.addWidget(widget)
            r1.addLayout(vbox, stretch)
            return vbox

        self.txt_title = QLineEdit(self.header_card)
        self.txt_title.setObjectName("studio_title_input")
        self.txt_title.setFixedHeight(34)
        self.txt_title.setMinimumWidth(220)
        self.txt_title.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.txt_title.setPlaceholderText("مثلاً: برنامه هایپرتروفی ۳ روزه")
        self.txt_title.installEventFilter(self._enter_filter)
        self.txt_title.textEdited.connect(self._on_title_edited)
        _field_box("عنوان برنامه تمرینی", self.txt_title, stretch=3)

        self.combo_member = SearchableComboBox(self.header_card, placeholder="جستجو یا تایپ نام ورزشکار")
        self.combo_member.setObjectName("studio_member_combo")
        self.combo_member.setFixedHeight(34)
        self.combo_member.setMinimumWidth(200)
        self.combo_member.installEventFilter(self._wheel_filter)
        self.combo_member.currentIndexChanged.connect(self._on_member_changed)
        self.combo_member.currentTextChanged.connect(lambda t: self._on_member_text_matched(self.combo_member, t))
        # Unified single athlete selector alias for legacy code/tests
        self.combo_member_top = self.combo_member
        _field_box("ورزشکار (انتخابگر یکپارچه)", self.combo_member, stretch=2)

        self.combo_templates = NoWheelComboBox(self.header_card)
        self.combo_templates.setObjectName("studio_templates_combo")
        self.combo_templates.setFixedHeight(34)
        self.combo_templates.setMinimumWidth(180)
        self.combo_templates.view().setMinimumWidth(250)
        self.combo_templates.installEventFilter(self._wheel_filter)
        self.combo_templates.currentIndexChanged.connect(self.on_template_selected)
        _field_box("الگوهای آماده:", self.combo_templates, stretch=2)

        self.combo_level = NoWheelComboBox(self.header_card)
        self.combo_level.setObjectName("studio_level_combo")
        self.combo_level.setFixedHeight(34)
        self.combo_level.setMinimumWidth(98)
        self.combo_level.setMaximumWidth(122)
        self.combo_level.addItem("مبتدی", "beginner")
        self.combo_level.addItem("متوسط", "intermediate")
        self.combo_level.addItem("پیشرفته", "advanced")
        self.combo_level.installEventFilter(self._wheel_filter)
        self.combo_level.currentIndexChanged.connect(lambda: self._snapshot_change())
        _field_box("سطح تمرین", self.combo_level, stretch=0)

        rocker_box = QVBoxLayout()
        rocker_box.setContentsMargins(0, 0, 0, 0)
        rocker_box.setSpacing(3)
        lbl_rocker_pad = QLabel("تاریخچه", self.header_card)
        lbl_rocker_pad.setObjectName("studio_field_label")
        self.undo_redo_rocker = UndoRedoRockerWidget(height=34, width=148, parent=self.header_card)
        self.undo_redo_rocker.undo_clicked.connect(self.undo)
        self.undo_redo_rocker.redo_clicked.connect(self.redo)
        self._undo_buttons.append(self.undo_redo_rocker.undo_proxy)
        self._redo_buttons.append(self.undo_redo_rocker.redo_proxy)
        rocker_box.addWidget(lbl_rocker_pad)
        rocker_box.addWidget(self.undo_redo_rocker)
        r1.addLayout(rocker_box)

        hdr_lay.addLayout(r1)

        # Hidden compatibility adapter combos (synced with Goal pills & Day tabs)
        self.combo_goal = NoWheelComboBox(self.header_card)
        for g_id, g_label in GOAL_OPTIONS:
            self.combo_goal.addItem(g_label, g_id)
        self.combo_goal.currentIndexChanged.connect(self._on_goal_combo_changed)
        self.combo_goal.hide()

        self.combo_days = NoWheelComboBox(self.header_card)
        for d in range(1, 8):
            self.combo_days.addItem(f"{to_fa_digits(d)} روز در هفته", d)
        self.combo_days.setCurrentIndex(2)  # 3 days default
        self.combo_days.currentIndexChanged.connect(self.on_days_changed)
        self.combo_days.hide()

        # Separator line between Row 1 and Row 2
        self._hdr_sep = QFrame(self.header_card)
        self._hdr_sep.setFixedHeight(1)
        hdr_lay.addWidget(self._hdr_sep)

        # Row 2: 6 Goal Pills | HealthSeverityHeaderWidget | 3 KPI Pills
        r2 = QHBoxLayout()
        r2.setSpacing(6)

        goal_wrap = QHBoxLayout()
        goal_wrap.setSpacing(4)
        for g_id, g_label in GOAL_OPTIONS:
            btn = QPushButton(g_label, self.header_card)
            btn.setObjectName(f"goal_pill_{g_id}")
            btn.setFixedHeight(27)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, gid=g_id: self._select_goal(gid))
            self.goal_buttons[g_id] = btn
            goal_wrap.addWidget(btn)
        r2.addLayout(goal_wrap)
        r2.addStretch(1)

        self.health_header = HealthSeverityHeaderWidget(self.header_card)
        r2.addWidget(self.health_header)
        r2.addStretch(1)

        # 3 Live KPI pills
        self._kpi_exercises = self._make_kpi_pill("تعداد حرکات:", "۰")
        self._kpi_sets = self._make_kpi_pill("مجموع ست:", "۰")
        self._kpi_mins = self._make_kpi_pill("زمان تقریبی:", "۰ دقیقه")
        r2.addWidget(self._kpi_exercises[0])
        r2.addWidget(self._kpi_sets[0])
        r2.addWidget(self._kpi_mins[0])
        hdr_lay.addLayout(r2)

        # Animated 3-column Health Detail Drawer directly under Row 2
        hdr_lay.addWidget(self.health_header.drawer)

        root.addWidget(self.header_card)

        # ---- Main Workspace: Collapsible Right Side Rail + Main Card ----
        workspace = QHBoxLayout()
        workspace.setSpacing(10)
        self._workspace_lay = workspace

        self._rail_host = QWidget(self)
        self._rail_host.setObjectName("studio_rail_host")
        self._rail_host.setFixedWidth(296)
        rh_lay = QHBoxLayout(self._rail_host)
        rh_lay.setContentsMargins(0, 0, 0, 0)
        rh_lay.setSpacing(0)
        rh_lay.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.library_rail = QuickExerciseLibraryRail(self._rail_host)
        self.library_rail.add_single_requested.connect(self._on_library_add_single)
        self.library_rail.batch_add_requested.connect(self._on_library_batch_add)
        self.library_rail.add_custom_requested.connect(self._on_library_add_custom)
        rh_lay.addWidget(self.library_rail)
        workspace.addWidget(self._rail_host)

        self._rail_anim = QVariantAnimation(self)
        self._rail_anim.setDuration(240)
        self._rail_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._rail_anim.valueChanged.connect(self._on_rail_anim_tick)
        self._rail_anim.finished.connect(self._on_rail_anim_finished)

        # Main Card (Fixed Shared Toolbar + Single-Day / Weekly Board Stack)
        self.main_card = QFrame(self)
        self.main_card.setObjectName("studio_main_card")
        mc_lay = QVBoxLayout(self.main_card)
        mc_lay.setContentsMargins(12, 10, 12, 10)
        mc_lay.setSpacing(9)

        # Shared Fixed Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(5)

        self.btn_toggle_rail = AnimatedRailToggleButton(self.main_card)
        self.btn_toggle_rail.clicked.connect(lambda: self.toggle_side_rail(animate=True))
        toolbar.addWidget(self.btn_toggle_rail)

        self._tabs_scroll = QScrollArea(self.main_card)
        self._tabs_scroll.setObjectName("day_tabs_scroll")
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

        self.lbl_board_hdr = QLabel("نمای برد هفتگی • روزها و حرکات را برای جابه‌جایی بکشید", self.main_card)
        self.lbl_board_hdr.setObjectName("board_hdr_label")
        self.lbl_board_hdr.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_board_hdr.hide()
        toolbar.addWidget(self.lbl_board_hdr, 1)

        self.view_switcher = SlidingViewSwitcher(self.main_card)
        self.view_switcher.view_changed.connect(self._set_view_mode)
        toolbar.addWidget(self.view_switcher)

        self._tb_sep = QFrame(self.main_card)
        self._tb_sep.setFixedSize(1, 20)
        toolbar.addWidget(self._tb_sep)

        self.btn_add_day = QPushButton("افزودن روز", self.main_card)
        self.btn_add_day.setObjectName("studio_add_day_btn")
        self.btn_add_day.setFixedHeight(32)
        self.btn_add_day.setIconSize(QSize(12, 12))
        self.btn_add_day.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_day.clicked.connect(self.add_day)
        toolbar.addWidget(self.btn_add_day)

        mc_lay.addLayout(toolbar)

        # Stacked content: Page 0 = Single-Day View, Page 1 = Weekly Kanban Board View
        self.content_stack = QStackedWidget(self.main_card)
        self.content_stack.setObjectName("studio_content_stack")

        # --- Page 0: Single-Day Detail View ---
        day_page = QWidget(self.content_stack)
        day_page.setObjectName("studio_day_page")
        dp_lay = QVBoxLayout(day_page)
        dp_lay.setContentsMargins(0, 0, 0, 0)
        dp_lay.setSpacing(7)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(7)
        self.lbl_day_title = QLabel("عنوان جلسه (روز ۱):", day_page)
        self.lbl_day_title.setObjectName("day_meta_label")
        self.txt_day_title = QLineEdit(day_page)
        self.txt_day_title.setObjectName("studio_day_title_input")
        self.txt_day_title.setFixedHeight(32)
        self.txt_day_title.setFixedWidth(340)
        self.txt_day_title.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.txt_day_title.setPlaceholderText("مثلاً: تمرین عضلات سینه و پشت‌بازو")
        self.txt_day_title.installEventFilter(self._enter_filter)
        self.txt_day_title.textEdited.connect(self._on_day_title_edited)
        self.lbl_day_summary = QLabel("۰ حرکت • ۰ ست • ۰ دقیقه", day_page)
        self.lbl_day_summary.setObjectName("day_summary_label")
        meta_row.addWidget(self.lbl_day_title)
        meta_row.addWidget(self.txt_day_title)
        meta_row.addStretch(1)
        meta_row.addWidget(self.lbl_day_summary)
        dp_lay.addLayout(meta_row)

        self.table_header = WorkoutTableHeader(day_page)
        dp_lay.addWidget(self.table_header)

        self.rows_scroll = QScrollArea(day_page)
        self.rows_scroll.setObjectName("workout_rows_scroll")
        self.rows_scroll.setWidgetResizable(True)
        self.rows_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.rows_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.rows_scroll.verticalScrollBar().valueChanged.connect(self._on_rows_scrolled)
        self.rows_scroll.viewport().setObjectName("workout_rows_viewport")

        self._rows_host = QWidget()
        self._rows_host.setObjectName("workout_rows_host")
        self._rows_layout = QVBoxLayout(self._rows_host)
        self._rows_layout.setContentsMargins(0, 0, 0, 2)
        self._rows_layout.setSpacing(5)
        self.rows_scroll.setWidget(self._rows_host)
        dp_lay.addWidget(self.rows_scroll, 1)

        self.content_stack.addWidget(day_page)

        # --- Page 1: Weekly Kanban Board View (Option A) ---
        self.kanban_board = WeeklyKanbanBoardWidget(self.content_stack)
        self.kanban_board.day_selected.connect(lambda idx: self._select_day(idx, switch_to_day_view=False))
        self.kanban_board.edit_day_requested.connect(lambda idx: self._select_day(idx, switch_to_day_view=True))
        self.kanban_board.day_moved.connect(self._on_day_moved)
        self.kanban_board.exercise_moved.connect(self._on_board_exercise_moved)
        self.content_stack.addWidget(self.kanban_board)

        mc_lay.addWidget(self.content_stack, 1)
        workspace.addWidget(self.main_card, 1)
        root.addLayout(workspace, 1)

        # ---- Bottom Action Footer Bar ----
        self.footer_card = QFrame(self)
        self.footer_card.setObjectName("studio_footer_card")
        ftr_lay = QHBoxLayout(self.footer_card)
        ftr_lay.setContentsMargins(14, 9, 14, 9)
        ftr_lay.setSpacing(10)

        self.lbl_footer_summary = QLabel("ورزشکار انتخابی: انتخاب نشده  •  تعداد روزهای برنامه: ۳ روز", self.footer_card)
        self.lbl_footer_summary.setObjectName("studio_footer_summary")

        self.btn_save = QPushButton("ذخیره الگو در بانک", self.footer_card)
        self.btn_save.setObjectName("secondary_button")
        self.btn_save.setFixedHeight(36)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self.save_plan)

        self.btn_assign = QPushButton("تخصیص و صدور برنامه", self.footer_card)
        self.btn_assign.setObjectName("studio_assign_primary_btn")
        self.btn_assign.setFixedHeight(36)
        self.btn_assign.setIconSize(QSize(14, 14))
        self.btn_assign.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_assign.clicked.connect(self.assign_plan)

        ftr_lay.addWidget(self.lbl_footer_summary, 1)
        ftr_lay.addWidget(self.btn_save)
        ftr_lay.addWidget(self.btn_assign)
        root.addWidget(self.footer_card)

        # Load dropdown data now that widgets exist (constructor skips redundant showEvent work)
        self.load_members_dropdown()
        self.load_template_dropdown()

        # Floating Smart Validation Callout + Toast Banner
        self.validation_callout = SmartValidationCallout(self)
        self.validation_callout.prev_clicked.connect(lambda: self._focus_validation_error(self._val_idx - 1))
        self.validation_callout.next_clicked.connect(lambda: self._focus_validation_error(self._val_idx + 1))
        self.validation_callout.fix_confirmed.connect(self._confirm_current_validation_fix)
        self.validation_callout.closed.connect(self._clear_validation_highlights)

        self._toast_lbl = QLabel("", self)
        self._toast_lbl.setObjectName("studio_toast_lbl")
        self._toast_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._toast_lbl.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(2600)
        self._toast_timer.timeout.connect(self._toast_lbl.hide)

    def _make_kpi_pill(self, label_text: str, value_text: str) -> Tuple[QFrame, QLabel, QLabel]:
        f = QFrame(self.header_card)
        f.setObjectName("studio_kpi_pill")
        f.setFixedHeight(27)
        hl = QHBoxLayout(f)
        hl.setContentsMargins(9, 0, 9, 0)
        hl.setSpacing(4)
        lk = QLabel(label_text, f)
        lv = QLabel(value_text, f)
        hl.addWidget(lk)
        hl.addWidget(lv)
        return (f, lk, lv)

    def _apply_theme(self) -> None:
        tok = get_studio_tokens()
        self.header_card.setStyleSheet(f"""
            QFrame#studio_header_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 13px;
            }}
            QLabel#studio_field_label {{
                color: {tok["muted"]};
                font-size: 10px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLineEdit#studio_title_input,
            QComboBox#studio_member_combo,
            QComboBox#studio_templates_combo,
            QComboBox#studio_level_combo {{
                background-color: {tok["input_bg"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 8px;
                color: {tok["text"]};
                font-size: 12px;
                font-weight: bold;
                padding: 0px 9px;
            }}
            QLineEdit#studio_title_input:focus,
            QComboBox#studio_member_combo:focus,
            QComboBox#studio_templates_combo:focus,
            QComboBox#studio_level_combo:focus {{
                border-color: {tok["accent_bd"]};
            }}
            QFrame#studio_kpi_pill {{
                background-color: {tok["surface2"]};
                border: 1px solid {tok["border"]};
                border-radius: 8px;
            }}
        """)
        self._hdr_sep.setStyleSheet(f"background-color: {tok['border']}; border: none;")

        for _f, lk, lv in (self._kpi_exercises, self._kpi_sets, self._kpi_mins):
            lk.setStyleSheet(f"color: {tok['muted']}; font-size: 10px; background: transparent; border: none;")
            lv.setStyleSheet(f"color: {tok['text']}; font-size: 11px; font-weight: bold; background: transparent; border: none;")

        self._refresh_goal_pill_styles()

        self.main_card.setStyleSheet(f"""
            QFrame#studio_main_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 13px;
            }}
            QScrollArea#day_tabs_scroll,
            QScrollArea#workout_rows_scroll,
            QStackedWidget#studio_content_stack,
            QWidget#studio_day_page,
            QWidget#workout_rows_viewport {{
                background: transparent;
                border: none;
            }}
            {_slim_scrollbar_qss(tok)}
            QWidget#workout_rows_host {{
                background: transparent;
            }}
            QLabel#board_hdr_label {{
                color: {tok["text_soft"]};
                font-size: 12px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLabel#day_meta_label {{
                color: {tok["muted"]};
                font-size: 11px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLineEdit#studio_day_title_input {{
                background-color: {tok["input_bg"]};
                border: 1px solid {tok["input_border"]};
                border-radius: 8px;
                color: {tok["text"]};
                font-size: 12px;
                font-weight: bold;
                padding: 0px 10px;
            }}
            QLineEdit#studio_day_title_input:focus {{
                border-color: {tok["accent_bd"]};
            }}
            QLabel#day_summary_label {{
                color: {tok["muted"]};
                font-size: 11px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QPushButton#studio_add_day_btn {{
                background-color: {tok["accent_bg"]};
                border: 1px solid {tok["accent_bd"]};
                border-radius: 8px;
                color: {tok["accent"]};
                font-size: 11px;
                font-weight: bold;
                padding: 0px 8px;
            }}
            QPushButton#studio_add_day_btn:hover {{
                background-color: {tok["accent"]};
                color: {tok["accent_fg"]};
            }}
        """)
        self._tb_sep.setStyleSheet(f"background-color: {tok['border']}; border: none;")
        self.btn_add_day.setIcon(_make_vector_icon(_draw_plus, 12, str(tok["accent"])))
        self._update_rail_toggle_style()

        self.footer_card.setStyleSheet(f"""
            QFrame#studio_footer_card {{
                background-color: {tok["surface"]};
                border: 1px solid {tok["border"]};
                border-radius: 13px;
            }}
            QLabel#studio_footer_summary {{
                color: {tok["text_soft"]};
                font-size: 11px;
                background: transparent;
                border: none;
            }}
            QPushButton#studio_assign_primary_btn {{
                background-color: {tok["accent"]};
                border: 1px solid {tok["accent"]};
                border-radius: 9px;
                color: {tok["accent_fg"]};
                font-size: 12px;
                font-weight: bold;
                padding: 0px 18px;
            }}
            QPushButton#studio_assign_primary_btn:hover {{
                background-color: {tok["accent_hover"]};
            }}
        """)
        self.btn_assign.setIcon(_make_vector_icon(_draw_check_mark, 14, str(tok["accent_fg"])))

        self._toast_lbl.setStyleSheet(f"""
            QLabel#studio_toast_lbl {{
                background-color: {tok["emerald"]};
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                padding: 8px 18px;
                font-size: 12px;
                font-weight: bold;
            }}
        """)

    def _update_rail_toggle_style(self) -> None:
        tok = get_studio_tokens()
        if self._rail_visible:
            self.btn_toggle_rail.set_icon_color(str(tok["accent"]))
            self.btn_toggle_rail.setStyleSheet(f"""
                QPushButton#studio_rail_toggle_btn {{
                    background-color: {tok["accent_bg"]};
                    border: 1px solid {tok["accent_bd"]};
                    border-radius: 8px;
                    color: {tok["accent"]};
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0px 8px;
                }}
            """)
        else:
            self.btn_toggle_rail.set_icon_color(str(tok["text_soft"]))
            self.btn_toggle_rail.setStyleSheet(f"""
                QPushButton#studio_rail_toggle_btn {{
                    background-color: {tok["surface2"]};
                    border: 1px solid {tok["border_strong"]};
                    border-radius: 8px;
                    color: {tok["text_soft"]};
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0px 8px;
                }}
                QPushButton#studio_rail_toggle_btn:hover {{
                    border-color: {tok["accent_bd"]};
                    color: {tok["text"]};
                }}
            """)

    def _refresh_goal_pill_styles(self) -> None:
        tok = get_studio_tokens()
        cur_goal = self.combo_goal.currentData() or "hypertrophy"
        for gid, btn in self.goal_buttons.items():
            active = (gid == cur_goal)
            if active:
                btn.setStyleSheet(f"""
                    QPushButton#goal_pill_{gid} {{
                        background-color: {tok["accent_bg"]};
                        border: 1px solid {tok["accent_bd"]};
                        border-radius: 13px;
                        color: {tok["accent"]};
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 9px;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton#goal_pill_{gid} {{
                        background-color: {tok["surface2"]};
                        border: 1px solid {tok["border"]};
                        border-radius: 13px;
                        color: {tok["text_soft"]};
                        font-size: 10px;
                        font-weight: bold;
                        padding: 0px 9px;
                    }}
                    QPushButton#goal_pill_{gid}:hover {{
                        border-color: {tok["border_strong"]};
                        color: {tok["text"]};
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
        self._toast_lbl.move((self.width() - w) // 2, max(12, self.height() - h - 62))

    # =====================================================================
    # DATA & EXERCISE HELPERS
    # =====================================================================

    def _reload_exercises_cache(self, force: bool = False) -> None:
        sig = None
        if hasattr(WorkoutService, "get_exercises_cache_signature"):
            try:
                sig = WorkoutService.get_exercises_cache_signature()
            except Exception:
                sig = None
        if not force and sig is not None and sig == self._last_exercises_signature and self._exercises_cache:
            return
        try:
            raw_list = WorkoutService.get_all_exercises()
        except Exception:
            raw_list = []
        if sig is None and hasattr(WorkoutService, "get_exercises_cache_signature"):
            try:
                sig = WorkoutService.get_exercises_cache_signature()
            except Exception:
                sig = None
        self._last_exercises_signature = sig
        norm = []
        by_id = {}
        norm_fn = QuickExerciseLibraryRail._norm_q
        for ex in raw_list or []:
            eid = getattr(ex, "id", None)
            if eid is None:
                continue
            name_fa = str(getattr(ex, "name_fa", "") or "")
            name_en = str(getattr(ex, "name_en", "") or "")
            pm = str(getattr(ex, "primary_muscle", "") or "")
            eq = str(getattr(ex, "equipment", "") or "")
            is_corr = bool(getattr(ex, "is_corrective", False))
            d = {
                "id": int(eid),
                "name_fa": name_fa,
                "name_en": name_en,
                "primary_muscle": pm,
                "muscle_key": map_exercise_to_muscle_key(pm, is_corrective=False) or ("corrective" if is_corr else "chest"),
                "equipment": eq,
                "is_corrective": is_corr,
                "description": str(getattr(ex, "description", "") or ""),
                "contraindications": str(getattr(ex, "contraindications", "") or ""),
                "_haystack": norm_fn(f"{name_fa} {name_en} {pm} {eq}"),
            }
            norm.append(d)
            by_id[d["id"]] = d
        self._exercises_cache = norm
        self._exercises_by_id = by_id
        self.library_rail.set_exercises(self._exercises_cache)

    @staticmethod
    def _blank_exercise_dict() -> dict:
        return {
            "exercise_id": None,
            "exercise_text": "",
            "custom_exercise_name": None,
            "name_en": "",
            "primary_muscle": "",
            "muscle_key": "",
            "equipment": "",
            "is_corrective": False,
            "contraindications": "",
            "sets": "3",
            "reps": "10-12",
            "weight": "-",
            "rest": "60",
            "tempo": "2-0-2-0",
            "set_type": "single",
            "trainer_notes": "",
            "is_custom": False,
            "default_bank_notes": "",
        }

    def _build_exercise_dict_from_source(self, src: Any) -> dict:
        if isinstance(src, dict):
            eid = src.get("exercise_id") or src.get("id")
            if eid is not None and int(eid) in self._exercises_by_id and not src.get("name_fa") and not src.get("exercise_text"):
                bank = self._exercises_by_id[int(eid)]
            else:
                bank = self._exercises_by_id.get(int(eid), {}) if eid is not None else {}
            name_fa = src.get("exercise_text") or src.get("name_fa") or src.get("custom_exercise_name") or bank.get("name_fa") or ""
            custom_name = src.get("custom_exercise_name")
            is_corr = bool(src.get("is_corrective", bank.get("is_corrective", False)))
            pm = src.get("primary_muscle") or bank.get("primary_muscle") or ""
            mk = src.get("muscle_key") or map_exercise_to_muscle_key(pm, is_corrective=False) or ("corrective" if is_corr else "chest")
            notes = src.get("trainer_notes")
            if notes is None:
                notes = ""
            return {
                "exercise_id": int(eid) if eid is not None else None,
                "exercise_text": str(name_fa),
                "custom_exercise_name": str(custom_name) if custom_name else None,
                "name_en": str(src.get("name_en") or bank.get("name_en") or ""),
                "primary_muscle": str(pm),
                "muscle_key": str(mk),
                "equipment": str(src.get("equipment") or bank.get("equipment") or ""),
                "is_corrective": is_corr,
                "contraindications": str(src.get("contraindications") or bank.get("contraindications") or ""),
                "sets": str(src.get("sets", "3")),
                "reps": str(src.get("reps", "10-12")),
                "weight": str(src.get("weight", src.get("weight_suggestion", "-")) or "-"),
                "rest": str(src.get("rest", src.get("rest_seconds", "60"))),
                "tempo": str(src.get("tempo", "2-0-2-0") or "2-0-2-0"),
                "set_type": normalize_set_type(src.get("set_type")),
                "trainer_notes": str(notes),
                "is_custom": bool(src.get("is_custom", bool(str(notes).strip()))),
                "default_bank_notes": str(src.get("default_bank_notes") or bank.get("description") or ""),
            }
        # ORM Exercise object
        eid = getattr(src, "id", None)
        pm = getattr(src, "primary_muscle", "") or ""
        is_corr = bool(getattr(src, "is_corrective", False))
        return {
            "exercise_id": int(eid) if eid is not None else None,
            "exercise_text": str(getattr(src, "name_fa", "") or ""),
            "custom_exercise_name": None,
            "name_en": str(getattr(src, "name_en", "") or ""),
            "primary_muscle": str(pm),
            "muscle_key": map_exercise_to_muscle_key(pm, is_corrective=False) or ("corrective" if is_corr else "chest"),
            "equipment": str(getattr(src, "equipment", "") or ""),
            "is_corrective": is_corr,
            "contraindications": str(getattr(src, "contraindications", "") or ""),
            "sets": "3",
            "reps": "10-12",
            "weight": "-",
            "rest": "60",
            "tempo": "2-0-2-0",
            "set_type": "single",
            "trainer_notes": "",
            "is_custom": False,
            "default_bank_notes": str(getattr(src, "description", "") or ""),
        }

    def _rebuild_day_adapters(self) -> None:
        self.day_tables = [(_DayTitleProxy(self, i), _DayTableAdapter(self, i)) for i in range(len(self._days_data))]

    def _sync_combo_days_silently(self) -> None:
        n = len(self._days_data)
        self.combo_days.blockSignals(True)
        idx = self.combo_days.findData(n)
        if idx < 0:
            self.combo_days.addItem(f"{to_fa_digits(n)} روز در هفته", n)
            idx = self.combo_days.findData(n)
        if idx >= 0:
            self.combo_days.setCurrentIndex(idx)
        self.combo_days.blockSignals(False)
        self._prev_num_days = n

    # =====================================================================
    # VIEW / RAIL / GOAL / DAY INTERACTIONS
    # =====================================================================

    def _on_rail_anim_tick(self, value) -> None:
        w = max(0, int(round(float(value))))
        self._rail_host.setFixedWidth(w)
        self._workspace_lay.setSpacing(int(round(10.0 * w / 296.0)))
        if self.validation_callout.isVisible():
            self.validation_callout.reposition()

    def _on_rail_anim_finished(self) -> None:
        if not self._rail_visible:
            self._rail_host.hide()
            self.library_rail.hide()
            self._workspace_lay.setSpacing(0)
        else:
            self._rail_host.setFixedWidth(296)
            self._workspace_lay.setSpacing(10)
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
            self._rail_host.setFixedWidth(296 if target else 0)
            self._rail_host.setVisible(target)
            self.library_rail.setVisible(target)
            self._workspace_lay.setSpacing(10 if target else 0)
            if self.validation_callout.isVisible():
                self.validation_callout.reposition()
            return

        start_w = self._rail_host.width() if self._rail_host.isVisible() else 0
        end_w = 296 if target else 0
        if target:
            self._rail_host.setFixedWidth(start_w)
            self._rail_host.show()
            self.library_rail.show()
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
            self.kanban_board.set_days_data(self._days_data, self._active_day_idx)
        else:
            self.lbl_board_hdr.hide()
            self._tabs_scroll.show()
            self.content_stack.setCurrentIndex(0)
            self._rebuild_active_day_rows()
        if self.validation_callout.isVisible():
            self.validation_callout.reposition()

    def _select_goal(self, goal_id: str) -> None:
        idx = self.combo_goal.findData(goal_id)
        if idx >= 0:
            self.combo_goal.setCurrentIndex(idx)
        self._refresh_goal_pill_styles()

    def _on_goal_combo_changed(self) -> None:
        self._refresh_goal_pill_styles()
        self._snapshot_change()

    def _select_day(self, day_idx: int, switch_to_day_view: bool = False) -> None:
        if not self._days_data:
            return
        clamped = max(0, min(len(self._days_data) - 1, int(day_idx)))
        self._active_day_idx = clamped
        if switch_to_day_view and self._view_mode != "day":
            self._set_view_mode("day")
            self._rebuild_day_tabs()
            self._refresh_metrics_and_anatomy()
            return
        self._refresh_views()

    def add_day(self) -> None:
        if len(self._days_data) >= 7:
            self._show_toast("حداکثر ۷ روز تمرینی مجاز است")
            return
        self._days_data.append({"day_title": "", "exercises": []})
        self._active_day_idx = len(self._days_data) - 1
        self._sync_combo_days_silently()
        self._rebuild_day_adapters()
        self._snapshot_change()
        self._refresh_views()
        self._on_validation_field_edited(f"day_title:{self._active_day_idx}")

    def _on_day_moved(self, from_idx: int, to_idx: int) -> None:
        if from_idx == to_idx:
            return
        if not (0 <= from_idx < len(self._days_data) and 0 <= to_idx < len(self._days_data)):
            return
        moved = self._days_data.pop(from_idx)
        self._days_data.insert(to_idx, moved)
        if self._active_day_idx == from_idx:
            self._active_day_idx = to_idx
        elif from_idx < self._active_day_idx <= to_idx:
            self._active_day_idx -= 1
        elif to_idx <= self._active_day_idx < from_idx:
            self._active_day_idx += 1
        self._rebuild_day_adapters()
        self._snapshot_change()
        self._refresh_views()

    def _on_day_delete_requested(self, day_idx: int) -> None:
        if len(self._days_data) <= 1 or not (0 <= day_idx < len(self._days_data)):
            return
        removed = self._days_data[day_idx]
        ex_count = len(removed.get("exercises") or [])
        day_lbl = format_workout_day_header(day_idx + 1, removed.get("day_title"))

        if ex_count == 0:
            self._days_data.pop(day_idx)
            self._active_day_idx = max(0, min(len(self._days_data) - 1, self._active_day_idx))
            self._sync_combo_days_silently()
            self._rebuild_day_adapters()
            self._snapshot_change()
            self._refresh_views()
            return

        # Non-empty day -> remove with 5-second UndoDeleteBanner!
        removed_copy = copy.deepcopy(removed)
        self._days_data.pop(day_idx)
        self._active_day_idx = max(0, min(len(self._days_data) - 1, self._active_day_idx))
        self._sync_combo_days_silently()
        self._rebuild_day_adapters()
        self._refresh_views()

        self.undo_delete_banner.start_countdown(
            item_count=1,
            pending_items=[(day_idx, removed_copy)],
            on_commit=lambda _items: self._snapshot_change(),
            on_undo=self._restore_deleted_day,
            item_label=f"روز تمرینی ({day_lbl})",
            duration_seconds=5,
        )

    def _restore_deleted_day(self, pending_items: list) -> None:
        if not pending_items:
            return
        orig_idx, day_dict = pending_items[0]
        insert_at = max(0, min(len(self._days_data), int(orig_idx)))
        self._days_data.insert(insert_at, copy.deepcopy(day_dict))
        self._active_day_idx = insert_at
        self._sync_combo_days_silently()
        self._rebuild_day_adapters()
        self._refresh_views()
        self._show_toast("روز تمرینی با موفقیت بازگردانی شد")

    def _on_board_exercise_moved(self, from_day: int, from_ex: int, to_day: int, to_ex: int) -> None:
        if not (0 <= from_day < len(self._days_data) and 0 <= to_day < len(self._days_data)):
            return
        src_list = self._days_data[from_day].setdefault("exercises", [])
        if not (0 <= from_ex < len(src_list)):
            return
        item = src_list.pop(from_ex)
        dst_list = self._days_data[to_day].setdefault("exercises", [])
        if to_ex < 0 or to_ex > len(dst_list):
            dst_list.append(item)
        else:
            adj = to_ex
            if from_day == to_day and from_ex < to_ex:
                adj = max(0, to_ex - 1)
            dst_list.insert(adj, item)
        self._active_day_idx = to_day
        self._snapshot_change()
        self._refresh_views()

    def _on_title_edited(self, _text: str) -> None:
        self._snapshot_change()
        self._on_validation_field_edited("plan_title")

    def _on_day_title_edited(self, text: str) -> None:
        if 0 <= self._active_day_idx < len(self._days_data):
            self._days_data[self._active_day_idx]["day_title"] = text
            self._rebuild_day_tabs()
            if self._view_mode == "board":
                self.kanban_board.set_days_data(self._days_data, self._active_day_idx)
            self._snapshot_change()
            self._on_validation_field_edited(f"day_title:{self._active_day_idx}")

    # =====================================================================
    # LIBRARY & EXERCISE ROW MUTATIONS
    # =====================================================================

    def _on_library_add_single(self, ex_dict: dict) -> None:
        if not self._days_data:
            return
        self._days_data[self._active_day_idx].setdefault("exercises", []).append(
            self._build_exercise_dict_from_source(ex_dict)
        )
        self._snapshot_change()
        self._refresh_views()
        self._on_validation_field_edited(f"day_empty:{self._active_day_idx}")

    def _on_library_batch_add(self, ordered_exercises: list) -> None:
        """Inserts all queued exercises in exact order as ONE SINGLE Undo step."""
        if not ordered_exercises or not self._days_data:
            return
        target = self._days_data[self._active_day_idx].setdefault("exercises", [])
        for ex_dict in ordered_exercises:
            target.append(self._build_exercise_dict_from_source(ex_dict))
        self._snapshot_change()
        self._refresh_views()
        self._on_validation_field_edited(f"day_empty:{self._active_day_idx}")
        self._show_toast(f"{to_fa_digits(len(ordered_exercises))} حرکت به روز فعال اضافه شد")

    def _on_library_add_custom(self, suggested_name: str) -> None:
        default_val = (suggested_name or "").strip()
        name, ok = QInputDialog.getText(
            self,
            "افزودن حرکت دلخواه",
            "نام حرکت ورزشی خارج از بانک را وارد کنید:",
            QLineEdit.EchoMode.Normal,
            default_val,
        )
        if not ok:
            return
        clean = (name or "").strip()
        if not clean:
            return
        item = self._blank_exercise_dict()
        item["exercise_id"] = None
        item["exercise_text"] = clean
        item["custom_exercise_name"] = clean
        item["primary_muscle"] = "سایر"
        item["muscle_key"] = ""
        self._days_data[self._active_day_idx].setdefault("exercises", []).append(item)
        self._snapshot_change()
        self._refresh_views()
        self._on_validation_field_edited(f"day_empty:{self._active_day_idx}")

    def _on_row_set_type_changed(self, row_idx: int, new_type: str) -> None:
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        exs = self._days_data[self._active_day_idx].get("exercises") or []
        if 0 <= row_idx < len(exs):
            exs[row_idx]["set_type"] = normalize_set_type(new_type)
            self._snapshot_change()
            self._refresh_views()
            self._on_validation_field_edited(f"set_type:{self._active_day_idx}:{row_idx}")

    def _on_row_move_requested(self, row_idx: int, delta: int) -> None:
        exs = self._days_data[self._active_day_idx].get("exercises") or []
        new_idx = row_idx + delta
        if not (0 <= row_idx < len(exs) and 0 <= new_idx < len(exs)):
            return
        exs[row_idx], exs[new_idx] = exs[new_idx], exs[row_idx]
        self._snapshot_change()
        self._refresh_views()

    def _on_row_dropped(self, from_idx: int, to_idx: int) -> None:
        exs = self._days_data[self._active_day_idx].get("exercises") or []
        if from_idx == to_idx or not (0 <= from_idx < len(exs) and 0 <= to_idx < len(exs)):
            return
        item = exs.pop(from_idx)
        exs.insert(to_idx, item)
        self._snapshot_change()
        self._refresh_views()

    def _on_row_delete_requested(self, row_idx: int) -> None:
        exs = self._days_data[self._active_day_idx].get("exercises") or []
        if 0 <= row_idx < len(exs):
            exs.pop(row_idx)
            self._snapshot_change()
            self._refresh_views()

    def add_exercise_row(self, table: Any = None, exercises_list: list = None, ex_data: dict = None) -> None:
        """Compatibility helper accepting _DayTableAdapter, int day_idx, or None."""
        if isinstance(table, _DayTableAdapter):
            d_idx = table.day_idx
        elif isinstance(table, int):
            d_idx = table
        else:
            d_idx = self._active_day_idx
        if not (0 <= d_idx < len(self._days_data)):
            return
        if ex_data:
            row = self._build_exercise_dict_from_source(ex_data)
        elif exercises_list:
            row = self._build_exercise_dict_from_source(exercises_list[0])
        elif self._exercises_cache:
            row = self._build_exercise_dict_from_source(self._exercises_cache[0])
        else:
            row = self._blank_exercise_dict()
        self._days_data[d_idx].setdefault("exercises", []).append(row)
        self._snapshot_change()
        self._refresh_views()

    def remove_exercise_row(self, table: Any, btn: Any) -> None:
        """Compatibility helper for removing a row via _DayTableAdapter and _RowDeleteHandle."""
        if isinstance(table, _DayTableAdapter) and isinstance(btn, _RowDeleteHandle):
            if 0 <= table.day_idx < len(self._days_data):
                exs = self._days_data[table.day_idx].get("exercises") or []
                if 0 <= btn.row_idx < len(exs):
                    exs.pop(btn.row_idx)
                    self._snapshot_change()
                    self._refresh_views()

    # =====================================================================
    # REFRESH & RENDERING
    # =====================================================================

    def _refresh_views(self) -> None:
        self._rebuild_day_tabs()
        self._sync_day_title_widget()
        if self._view_mode == "board":
            self.kanban_board.set_days_data(self._days_data, self._active_day_idx)
        else:
            self._rebuild_active_day_rows()
        self._refresh_metrics_and_anatomy()
        self._update_footer_summary()

    def _rebuild_day_tabs(self) -> None:
        summary = []
        for idx, d in enumerate(self._days_data):
            cnt = len(d.get("exercises") or [])
            tip = format_workout_day_header(idx + 1, d.get("day_title"))
            summary.append((f"روز {to_fa_digits(idx + 1)}", cnt, tip))
        self.day_tabs_bar.set_days(summary, self._active_day_idx)

    def _sync_day_title_widget(self) -> None:
        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        self.lbl_day_title.setText(f"عنوان جلسه (روز {to_fa_digits(self._active_day_idx + 1)}):")
        cur_t = str(self._days_data[self._active_day_idx].get("day_title") or "")
        self.txt_day_title.blockSignals(True)
        if self.txt_day_title.text() != cur_t:
            self.txt_day_title.setText(cur_t)
        self.txt_day_title.blockSignals(False)

    def _compute_group_positions(self, roles: List[dict]) -> List[str]:
        n = len(roles)
        out = []
        for i, r in enumerate(roles):
            if r.get("group_index") is None or int(r.get("group_size", 1)) <= 1:
                out.append("single")
            else:
                pos = int(r.get("position_in_group", 1))
                size = int(r.get("group_size", 1))
                if pos == 1:
                    out.append("start")
                elif pos >= size:
                    out.append("end")
                else:
                    out.append("mid")
        return out

    def _rebuild_active_day_rows(self) -> None:
        tok = get_studio_tokens()
        _clear_layout_immediate(self._rows_layout)
        self._row_cards.clear()

        if not (0 <= self._active_day_idx < len(self._days_data)):
            return
        exs = self._days_data[self._active_day_idx].get("exercises") or []

        if not exs:
            empty = QFrame(self._rows_host)
            empty.setObjectName("empty_day_card")
            empty.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            empty.setStyleSheet(f"""
                QFrame#empty_day_card {{
                    background-color: {tok["surface2"]};
                    border: 1px solid {tok["border"]};
                    border-radius: 11px;
                }}
            """)
            el = QVBoxLayout(empty)
            el.setContentsMargins(20, 34, 20, 34)
            el.setSpacing(6)
            el.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t1 = QLabel("هنوز حرکتی در این روز اضافه نشده است", empty)
            t1.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t1.setStyleSheet(f"color: {tok['text_soft']}; font-size: 13px; font-weight: bold; background: transparent; border: none;")
            t2 = QLabel("از کتابخانه سریع حرکات در سمت راست با یک کلیک (+) یا انتخاب ترتیبی (۱، ۲، ۳) حرکات را بیفزایید", empty)
            t2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t2.setStyleSheet(f"color: {tok['muted']}; font-size: 11px; background: transparent; border: none;")
            el.addWidget(t1)
            el.addWidget(t2)
            self._rows_layout.addWidget(empty, 1)
            return

        roles = compute_set_group_roles(exs)
        positions = self._compute_group_positions(roles)

        for r_idx, ex in enumerate(exs):
            caution = get_exercise_health_caution(
                {
                    "name_fa": ex.get("exercise_text") or ex.get("custom_exercise_name") or "",
                    "contraindications": ex.get("contraindications") or "",
                    "is_corrective": bool(ex.get("is_corrective")),
                },
                self._health_summary,
            )
            card = WorkoutExerciseRowCard(
                day_idx=self._active_day_idx,
                row_idx=r_idx,
                total_rows=len(exs),
                ex_data=ex,
                role_info=roles[r_idx],
                group_pos=positions[r_idx],
                caution_text=caution or None,
                wheel_filter=self._wheel_filter,
                parent=self._rows_host,
            )
            for fname in ("sets", "reps", "weight", "rest", "tempo"):
                fw = card.get_field_widget(fname)
                if fw is not None:
                    fw.installEventFilter(self._enter_filter)
            card.changed.connect(self._on_row_data_changed)
            card.field_edited.connect(self._on_validation_field_edited)
            card.set_type_changed.connect(self._on_row_set_type_changed)
            card.move_requested.connect(self._on_row_move_requested)
            card.delete_requested.connect(self._on_row_delete_requested)
            card.row_dropped.connect(self._on_row_dropped)
            self._row_cards.append(card)
            self._rows_layout.addWidget(card)
        self._rows_layout.addStretch(1)

    def _on_row_data_changed(self) -> None:
        self._snapshot_change()
        self._refresh_metrics_and_anatomy()
        if self._view_mode == "board":
            self.kanban_board.set_days_data(self._days_data, self._active_day_idx)

    def _refresh_metrics_and_anatomy(self) -> None:
        exs = self._days_data[self._active_day_idx].get("exercises") or [] if 0 <= self._active_day_idx < len(self._days_data) else []
        dm = calc_day_metrics(exs)
        self._kpi_exercises[2].setText(to_fa_digits(dm["count"]))
        self._kpi_sets[2].setText(to_fa_digits(dm["total_sets"]))
        self._kpi_mins[2].setText(f"~{to_fa_digits(dm['mins'])} دقیقه" if dm["mins"] > 0 else "۰ دقیقه")
        self.lbl_day_summary.setText(
            f"{to_fa_digits(dm['count'])} حرکت • {to_fa_digits(dm['total_sets'])} ست • ~{to_fa_digits(dm['mins'])} دقیقه"
        )

        # Build {muscle_key: {"normal": int, "corrective": int}} for anatomy mannequin
        stats: Dict[str, Dict[str, int]] = {}
        for mk, sv in (dm.get("normal_sets") or {}).items():
            stats.setdefault(mk, {"normal": 0, "corrective": 0})["normal"] += int(sv)
        for mk, sv in (dm.get("corrective_sets") or {}).items():
            stats.setdefault(mk, {"normal": 0, "corrective": 0})["corrective"] += int(sv)
        self.library_rail.update_anatomy_stats(stats)

    def _update_footer_summary(self) -> None:
        m_id = self.combo_member.currentData()
        m_name = self.combo_member.currentText().strip() if m_id else "انتخاب نشده"
        self.lbl_footer_summary.setText(
            f"ورزشکار انتخابی: <b>{m_name}</b>  •  تعداد روزهای برنامه: <b>{to_fa_digits(len(self._days_data))} روز</b>"
        )

    def _on_rows_scrolled(self) -> None:
        if self.validation_callout.isVisible():
            self.validation_callout.reposition()

    # =====================================================================
    # SMART CONTEXTUAL VALIDATION (SmartValidationCallout)
    # =====================================================================

    def _clear_validation_highlights(self) -> None:
        tok = get_studio_tokens()
        if self._val_active_field_info is not None:
            _d_idx, e_idx, fname = self._val_active_field_info
            if 0 <= e_idx < len(self._row_cards):
                self._row_cards[e_idx].set_field_state(fname, None)
            self._val_active_field_info = None
        if self._val_active_target is not None:
            t = self._val_active_target
            if t is self.txt_title:
                t.setStyleSheet("")
            elif t is self.txt_day_title:
                t.setStyleSheet("")
            elif t is self.combo_member:
                t.setStyleSheet("")
            self._val_active_target = None
        self._apply_theme()
        _ = tok

    def _set_header_target_border(self, widget: QWidget, state: Optional[str]) -> None:
        tok = get_studio_tokens()
        if state == "error":
            bd = str(tok["crimson"])
            bg = str(tok["crimson_bg"])
            bw = "2px"
        elif state == "fixed":
            bd = str(tok["emerald"])
            bg = str(tok["emerald_bg"])
            bw = "2px"
        else:
            widget.setStyleSheet("")
            return
        cls_name = "QComboBox" if isinstance(widget, SearchableComboBox) else "QLineEdit"
        widget.setStyleSheet(f"""
            {cls_name} {{
                background-color: {bg};
                border: {bw} solid {bd};
                border-radius: 8px;
                color: {tok["text"]};
                font-size: 12px;
                font-weight: bold;
                padding: 0px 9px;
            }}
        """)

    def _resolve_target_widget(self, err: dict) -> Optional[QWidget]:
        rule = err.get("rule")
        if rule == "plan_title":
            return self.txt_title
        if rule == "athlete":
            return self.combo_member
        if rule == "day_title":
            return self.txt_day_title
        if rule == "day_empty":
            if not self._rail_visible:
                self.set_side_rail_visible(True, animate=False)
            self.library_rail.set_rail_tab("lib", animate=False)
            return self.library_rail.txt_search
        e_idx = err.get("ex_idx")
        field = rule if rule in ("sets", "reps", "weight", "rest") else "set_type"
        if e_idx is not None and 0 <= e_idx < len(self._row_cards):
            return self._row_cards[e_idx].get_field_widget(field)
        return None

    def _current_error_is_fixed(self, err: dict) -> bool:
        member_id = self.combo_member.resolve_current_data()
        remaining = collect_workout_validation_errors(
            self.txt_title.text(),
            self._days_data,
            mode=self._val_mode,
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
            self._rebuild_day_tabs()
            self._sync_day_title_widget()
            self._rebuild_active_day_rows()
            self._refresh_metrics_and_anatomy()

        target = self._resolve_target_widget(err)
        if target is None:
            return
        is_fixed = self._current_error_is_fixed(err)
        st = "fixed" if is_fixed else "error"

        rule = err.get("rule")
        if rule in ("plan_title", "athlete", "day_title"):
            self._set_header_target_border(target, st)
            self._val_active_target = target
        elif rule == "day_empty":
            self._val_active_target = target
        else:
            e_idx = int(err.get("ex_idx") or 0)
            fname = rule if rule in ("sets", "reps", "weight", "rest") else "set_type"
            if 0 <= e_idx < len(self._row_cards):
                self._row_cards[e_idx].set_field_state(fname, st)
                self._val_active_field_info = (self._active_day_idx, e_idx, fname)
            self.rows_scroll.ensureWidgetVisible(target, 20, 100)

        # Force ancestor layout activation so target.mapTo(self, (0, 0)) yields exact coordinates immediately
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
        if err.get("target_key") != target_key:
            return
        is_fixed = self._current_error_is_fixed(err)
        st = "fixed" if is_fixed else "error"
        target = self._resolve_target_widget(err)
        if target is None:
            return
        rule = err.get("rule")
        if rule in ("plan_title", "athlete", "day_title"):
            self._set_header_target_border(target, st)
        elif rule != "day_empty":
            e_idx = int(err.get("ex_idx") or 0)
            fname = rule if rule in ("sets", "reps", "weight", "rest") else "set_type"
            if 0 <= e_idx < len(self._row_cards):
                self._row_cards[e_idx].set_field_state(fname, st)
        self.validation_callout.show_for_target(
            target=target,
            msg=err.get("msg", ""),
            index=self._val_idx,
            total=len(self._val_errors),
            is_fixed=is_fixed,
        )

    def _confirm_current_validation_fix(self) -> None:
        member_id = self.combo_member.resolve_current_data()
        remaining = collect_workout_validation_errors(
            self.txt_title.text(),
            self._days_data,
            mode=self._val_mode,
            member_id=member_id,
        )
        self._clear_validation_highlights()
        if not remaining:
            self._val_errors = []
            self._val_idx = 0
            self.validation_callout.hide()
            self._show_toast("همه خطاها اصلاح شد — برنامه آماده ثبت و تخصیص است")
            return
        next_idx = self._val_idx if self._val_idx < len(remaining) else 0
        self._val_errors = remaining
        self._focus_validation_error(next_idx)

    # =====================================================================
    # MEMBER SELECTION & HEALTH ALERTS
    # =====================================================================

    def _get_member_combos(self) -> list:
        return [self.combo_member]

    def _sync_member_combos(self, member_id, apply_days: bool = True) -> None:
        self._last_synced_member_id = member_id
        self.combo_member.blockSignals(True)
        if member_id is not None:
            idx = self.combo_member.findData(member_id)
            if idx >= 0:
                self.combo_member.setCurrentIndex(idx)
            else:
                self.combo_member.set_empty()
        else:
            self.combo_member.set_empty()
        self.combo_member.blockSignals(False)

        if apply_days and member_id:
            self.apply_member_membership_days(member_id)
        self._refresh_member_health()
        self._update_footer_summary()
        self._on_validation_field_edited("athlete")

    def _on_member_changed(self, _index: int = None) -> None:
        member_id = self.combo_member.currentData()
        self._sync_member_combos(member_id, apply_days=True)
        if hasattr(self, "_draft_binder"):
            self._draft_binder.schedule()

    def _on_member_text_matched(self, combo, text: str) -> None:
        clean = (text or "").strip()
        if not clean:
            if combo.currentIndex() != -1:
                self._sync_member_combos(None, apply_days=False)
            return
        idx = combo.find_normalized_index(clean, allow_partial=False)
        if idx >= 0:
            m_id = combo.itemData(idx)
            if m_id != getattr(self, "_last_synced_member_id", None):
                self._sync_member_combos(m_id, apply_days=True)
        else:
            self._on_validation_field_edited("athlete")

    def _refresh_member_health(self) -> None:
        member_id = self.combo_member.currentData()
        m_name = self.combo_member.currentText().strip() if member_id else ""
        health_rec = None
        if member_id:
            try:
                health_rec = MemberService.get_health_record(member_id)
            except Exception:
                health_rec = None
        new_summary = classify_member_health_alerts(health_rec)
        changed = (
            new_summary.get("total") != self._health_summary.get("total")
            or new_summary.get("all") != self._health_summary.get("all")
        )
        self._health_summary = new_summary
        self.health_header.set_alerts(self._health_summary, member_name=m_name)
        if changed and self._view_mode == "day":
            self._rebuild_active_day_rows()

    def load_members_dropdown(self) -> None:
        cur = self.combo_member.currentData()
        typed_text = self.combo_member.currentText()
        try:
            members = MemberService.get_all_members()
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

        self.combo_member.blockSignals(True)
        self.combo_member.clear()
        for m in active_or_selected:
            self.combo_member.addItem(m.full_name, m.id)
        if sel_member:
            self.combo_member.addItem(sel_member.full_name, sel_member.id)
        if cur is not None:
            idx = self.combo_member.findData(cur)
            if idx >= 0:
                self.combo_member.setCurrentIndex(idx)
            else:
                self.combo_member.set_empty()
        elif typed_text and typed_text.strip():
            self.combo_member.setCurrentIndex(-1)
            self.combo_member.setEditText(typed_text)
        else:
            self.combo_member.set_empty()
        self.combo_member.blockSignals(False)

    @staticmethod
    def _get_membership_days(membership_type: str) -> int:
        mapping = {
            "8_sessions": 2,
            "12_sessions": 3,
            "16_sessions": 4,
            "20_sessions": 5,
            "daily_access": 6,
        }
        if membership_type in mapping:
            return mapping[membership_type]
        if membership_type:
            m_str = str(membership_type).strip()
            if m_str.isdigit():
                val = int(m_str)
                if val in (2, 3, 4, 5, 6):
                    return val
                if val == 8:
                    return 2
                if val == 12:
                    return 3
                if val == 16:
                    return 4
                if val == 20:
                    return 5
                if val >= 24:
                    return 6
        return 3

    def apply_member_membership_days(self, member_id: int) -> None:
        if not member_id or getattr(self, "editing_plan_id", None) is not None:
            return
        try:
            member = MemberService.get_member_by_id(member_id)
        except Exception:
            return
        if not member:
            return
        target_days = self._get_membership_days(getattr(member, "membership_type", None))
        cur_days = len(self._days_data)
        if cur_days == target_days:
            return
        if not self._has_non_empty_days(self._days_data):
            self._days_data = [{"day_title": "", "exercises": []} for _ in range(target_days)]
            self._active_day_idx = 0
            self._sync_combo_days_silently()
            self._rebuild_day_adapters()
            self._snapshot_change()
            self._refresh_views()

    def set_selected_member(self, member_id: int) -> None:
        self.load_members_dropdown()
        if member_id and self.combo_member.findData(member_id) < 0:
            try:
                m = MemberService.get_member_by_id(member_id)
            except Exception:
                m = None
            if m:
                self.combo_member.blockSignals(True)
                self.combo_member.addItem(m.full_name, m.id)
                self.combo_member.blockSignals(False)
        self._sync_member_combos(member_id, apply_days=True)

    # =====================================================================
    # DAY COUNT CHANGE ADAPTER (For compatibility with combo_days callers)
    # =====================================================================

    @staticmethod
    def _count_day_exercises(day_data: dict) -> int:
        if not isinstance(day_data, dict):
            return 0
        return len([
            e for e in (day_data.get("exercises") or [])
            if e.get("exercise_id") or (e.get("exercise_text") or "").strip() or (e.get("custom_exercise_name") or "").strip()
        ])

    def _has_any_exercises(self, days_data: list) -> bool:
        return bool(days_data and any(self._count_day_exercises(d) > 0 for d in days_data))

    def _has_non_empty_days(self, days_data: list) -> bool:
        if not days_data:
            return False
        for d in days_data:
            if self._count_day_exercises(d) > 0:
                return True
            if (d.get("day_title") or "").strip():
                return True
        return False

    def on_days_changed(self) -> None:
        new_days = self.combo_days.currentData() or 3
        old_days = getattr(self, "_prev_num_days", len(self._days_data))
        if new_days == old_days:
            return
        current_days = self._extract_current_days_data()
        self._days_cache[old_days] = copy.deepcopy(current_days)
        selected_days = None

        if new_days < old_days:
            dropped_has_content = any(self._count_day_exercises(d) > 0 for d in current_days[new_days:])
            if not self._has_any_exercises(current_days) or not dropped_has_content:
                selected_days = current_days[:new_days]
            else:
                summary = [
                    (idx, format_workout_day_header(idx + 1, d.get("day_title")), f"{self._count_day_exercises(d)} حرکت", self._count_day_exercises(d))
                    for idx, d in enumerate(current_days)
                ]
                dlg = DaySelectionReductionDialog(summary, new_days, self, is_nutrition=False)
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    self._sync_combo_days_silently()
                    return
                selected_days = [] if dlg.start_fresh else [current_days[i] for i in dlg.selected_indices if i < len(current_days)]
        else:
            cached = self._days_cache.get(new_days)
            if not (cached and self._has_any_exercises(cached)):
                selected_days = current_days
            else:
                dlg = DayIncreaseChoiceDialog(new_days, old_days, self, is_nutrition=False, has_cached_plan=True)
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    self._sync_combo_days_silently()
                    return
                selected_days = cached if dlg.choice == "restore" else ([] if dlg.choice == "fresh" else current_days)

        new_list = []
        for i in range(new_days):
            if i < len(selected_days):
                new_list.append(copy.deepcopy(selected_days[i]))
            else:
                new_list.append({"day_title": "", "exercises": []})
        self._days_data = new_list
        self._active_day_idx = max(0, min(len(self._days_data) - 1, self._active_day_idx))
        self._prev_num_days = new_days
        self._rebuild_day_adapters()
        self._snapshot_change()
        self._refresh_views()

    # =====================================================================
    # STATE, UNDO / REDO & DRAFT PERSISTENCE
    # =====================================================================

    def _extract_current_days_data(self) -> list:
        out = []
        for d in self._days_data:
            ex_out = []
            for ex in (d.get("exercises") or []):
                ex_out.append({
                    "exercise_id": ex.get("exercise_id"),
                    "exercise_text": ex.get("exercise_text", ""),
                    "custom_exercise_name": ex.get("custom_exercise_name"),
                    "name_en": ex.get("name_en", ""),
                    "primary_muscle": ex.get("primary_muscle", ""),
                    "muscle_key": ex.get("muscle_key", ""),
                    "equipment": ex.get("equipment", ""),
                    "is_corrective": bool(ex.get("is_corrective", False)),
                    "contraindications": ex.get("contraindications", ""),
                    "sets": str(ex.get("sets", "3")),
                    "reps": str(ex.get("reps", "10-12")),
                    "weight": str(ex.get("weight", "-")),
                    "rest": str(ex.get("rest", "60")),
                    "tempo": str(ex.get("tempo", "2-0-2-0")),
                    "set_type": normalize_set_type(ex.get("set_type")),
                    "trainer_notes": str(ex.get("trainer_notes", "")),
                    "is_custom": bool(ex.get("is_custom", False)),
                    "default_bank_notes": str(ex.get("default_bank_notes", "")),
                })
            out.append({"day_title": str(d.get("day_title") or ""), "exercises": ex_out})
        return out

    def _capture_state(self) -> dict:
        return {
            "title": self.txt_title.text(),
            "goal": self.combo_goal.currentData(),
            "days_per_week": len(self._days_data),
            "level": self.combo_level.currentData(),
            "tab_index": self._active_day_idx,
            "days": self._extract_current_days_data(),
        }

    def _restore_state(self, state: dict) -> None:
        self._is_undoing_redoing = True
        try:
            self.txt_title.setText(str(state.get("title") or ""))
            idx_g = self.combo_goal.findData(state.get("goal"))
            if idx_g >= 0:
                self.combo_goal.setCurrentIndex(idx_g)
            self._refresh_goal_pill_styles()

            idx_l = self.combo_level.findData(state.get("level"))
            if idx_l >= 0:
                self.combo_level.setCurrentIndex(idx_l)

            raw_days = state.get("days") or [{"day_title": "", "exercises": []}]
            self._days_data = [
                {
                    "day_title": str(d.get("day_title") or ""),
                    "exercises": [self._build_exercise_dict_from_source(ex) for ex in (d.get("exercises") or [])],
                }
                for d in raw_days
            ]
            if not self._days_data:
                self._days_data = [{"day_title": "", "exercises": []}]
            self._active_day_idx = max(0, min(len(self._days_data) - 1, int(state.get("tab_index", 0) or 0)))
            self._sync_combo_days_silently()
            self._rebuild_day_adapters()
            self._refresh_views()
        finally:
            self._is_undoing_redoing = False

    def _snapshot_change(self) -> None:
        if self._is_undoing_redoing or self._loading_plan:
            return
        new_state = self._capture_state()
        if not hasattr(self, "_last_state") or self._last_state is None:
            self._last_state = new_state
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
        for b in self._undo_buttons:
            b.setEnabled(can_undo)
        for b in self._redo_buttons:
            b.setEnabled(can_redo)
        self.btn_reset.setEnabled(can_undo)

    @staticmethod
    def _comparable_draft_state(payload: dict) -> dict:
        cmp_d = dict(payload or {})
        cmp_d.pop("tab_index", None)
        return cmp_d

    def _capture_draft_payload(self) -> dict:
        st = self._capture_state()
        st["member_id"] = self.combo_member.currentData()
        st["editing_plan_id"] = self.editing_plan_id
        return st

    def has_unfinished_work(self) -> bool:
        if not hasattr(self, "_baseline_state"):
            return False
        return self._comparable_draft_state(self._capture_draft_payload()) != self._baseline_state

    def get_active_draft_id(self) -> str:
        return self._draft_binder.draft_id if hasattr(self, "_draft_binder") else ""

    def get_unfinished_summary(self) -> str:
        return self._get_draft_meta().get("title", "برنامه تمرینی جاری")

    def _sync_draft_banner(self, active: bool = None) -> None:
        binder = getattr(self, "_draft_binder", None)
        if active is None:
            active = bool(binder and binder.should_show_banner())
        if active:
            meta = self._get_draft_meta()
            ex_count = sum(len(d.get("exercises") or []) for d in self._days_data)
            self.draft_banner.show_banner(
                title=meta.get("title", ""),
                summary=f"{to_fa_digits(ex_count)} حرکت",
                time_label=binder.get_time_label() if binder else "",
            )
        else:
            self.draft_banner.hide_banner()

    def _discard_active_draft(self) -> None:
        if self.editing_plan_id:
            self.load_plan_for_edit(self.editing_plan_id)
        else:
            self.reset_to_new_plan(clear_draft=True)
        self._sync_draft_banner(False)

    def _get_draft_meta(self) -> dict:
        m_id = self.combo_member.currentData()
        m_name = self.combo_member.currentText().strip() if m_id else ""
        plan_title = self.txt_title.text().strip()
        ex_count = sum(len(d.get("exercises") or []) for d in self._days_data)
        title_parts = [f"برنامه تمرینی «{plan_title}»" if plan_title else "برنامه تمرینی"]
        if m_name:
            title_parts.append(f"({m_name})")
        summary_parts = [f"{to_fa_digits(ex_count)} حرکت ورزشی"]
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
                self.lbl_header_title.setText(f"ویرایش الگوی تمرینی: {payload.get('title', '')}")
            else:
                self.lbl_header_title.setText("برنامه‌ریزی تمرینی")
            self._days_cache.clear()
            self._restore_state(payload)
            self._sync_member_combos(payload.get("member_id"), apply_days=False)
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
    # TEMPLATES, LOAD / SAVE / ASSIGN
    # =====================================================================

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
        self._reload_exercises_cache(force=True)
        self._refresh_member_health()

    def load_template_dropdown(self) -> None:
        cur = self.combo_templates.currentData()
        self.combo_templates.blockSignals(True)
        self.combo_templates.clear()
        self.combo_templates.addItem("انتخاب و بارگذاری الگوی آماده", None)
        goal_names = dict(GOAL_OPTIONS)
        try:
            plans = WorkoutService.get_all_plans()
        except Exception:
            plans = []
        for p in plans:
            g_name = goal_names.get(p.goal, p.goal)
            self.combo_templates.addItem(f"{p.title} ({g_name} - {to_fa_digits(p.days_per_week)} روزه)", p.id)
        if cur is not None:
            idx = self.combo_templates.findData(cur)
            if idx >= 0:
                self.combo_templates.setCurrentIndex(idx)
        self.combo_templates.blockSignals(False)

    def _load_plan_data_to_form(self, plan) -> None:
        self._loading_plan = True
        try:
            self.txt_title.setText(plan.title or "")
            idx_g = self.combo_goal.findData(plan.goal)
            if idx_g >= 0:
                self.combo_goal.setCurrentIndex(idx_g)
            self._refresh_goal_pill_styles()

            idx_l = self.combo_level.findData(plan.training_level)
            if idx_l >= 0:
                self.combo_level.setCurrentIndex(idx_l)

            days_loaded = []
            for w_day in (plan.days or []):
                exs = []
                for we in (w_day.workout_exercises or []):
                    ex_obj = we.exercise
                    pm = getattr(ex_obj, "primary_muscle", "") if ex_obj else ""
                    is_corr = bool(getattr(ex_obj, "is_corrective", False)) if ex_obj else False
                    exs.append(self._build_exercise_dict_from_source({
                        "exercise_id": we.exercise_id,
                        "exercise_text": (ex_obj.name_fa if ex_obj else None) or getattr(we, "custom_exercise_name", None) or "",
                        "custom_exercise_name": getattr(we, "custom_exercise_name", None),
                        "name_en": getattr(ex_obj, "name_en", "") if ex_obj else "",
                        "primary_muscle": pm,
                        "muscle_key": map_exercise_to_muscle_key(pm, is_corrective=False) or ("corrective" if is_corr else ""),
                        "equipment": getattr(ex_obj, "equipment", "") if ex_obj else "",
                        "is_corrective": is_corr,
                        "contraindications": getattr(ex_obj, "contraindications", "") if ex_obj else "",
                        "sets": we.sets if we.sets is not None else 3,
                        "reps": we.reps or "10-12",
                        "weight": we.weight_suggestion or "-",
                        "rest": we.rest_seconds if we.rest_seconds is not None else 60,
                        "tempo": we.tempo or "2-0-2-0",
                        "set_type": normalize_set_type(getattr(we, "set_type", "single")),
                        "trainer_notes": we.trainer_notes or "",
                        "is_custom": bool(we.trainer_notes and str(we.trainer_notes).strip()),
                        "default_bank_notes": getattr(ex_obj, "description", "") if ex_obj else "",
                    }))
                days_loaded.append({"day_title": w_day.day_title or "", "exercises": exs})

            target_cnt = max(int(plan.days_per_week or 3), len(days_loaded), 1)
            while len(days_loaded) < target_cnt:
                days_loaded.append({"day_title": "", "exercises": []})

            self._days_data = days_loaded
            self._active_day_idx = 0
            self._sync_combo_days_silently()
            self._rebuild_day_adapters()
            self._refresh_views()
            self._undo_stack.clear()
            self._redo_stack.clear()
            self._last_state = copy.deepcopy(self._capture_state())
            self._update_undo_redo_ui()
        finally:
            self._loading_plan = False

    def on_template_selected(self, _index: int) -> None:
        try:
            plan_id = self.combo_templates.currentData()
            if not plan_id:
                return
            plan = WorkoutService.get_plan_by_id(plan_id)
            if not plan:
                return
            self._load_plan_data_to_form(plan)
            if not getattr(self, "_suppress_loaded_alert", False):
                QMessageBox.information(self, "موفقیت", f"الگوی «{plan.title}» با موفقیت در فرم بارگذاری شد.")
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطا در بارگذاری الگوی تمرینی: {e}")

    def revert_changes(self) -> None:
        if self.editing_plan_id:
            self.load_plan_for_edit(self.editing_plan_id)
            QMessageBox.information(self, "بازنشانی", "تغییرات لغو شد و برنامه تمرینی به حالت ذخیره‌شده اولیه بازگشت.")
        else:
            self.reset_to_new_plan()
            QMessageBox.information(self, "بازنشانی", "فرم برنامه تمرینی بازنشانی شد.")

    def reset_to_new_plan(self, clear_draft: bool = True) -> None:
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
            self.lbl_header_title.setText("برنامه‌ریزی تمرینی")
            self.txt_title.clear()
            self.combo_goal.setCurrentIndex(0)
            self._refresh_goal_pill_styles()
            self.combo_level.setCurrentIndex(0)
            self.combo_templates.blockSignals(True)
            self.combo_templates.setCurrentIndex(0)
            self.combo_templates.blockSignals(False)
            self._days_data = [{"day_title": "", "exercises": []} for _ in range(3)]
            self._active_day_idx = 0
            self._sync_combo_days_silently()
            self._rebuild_day_adapters()
            self.library_rail.clear_queue()
            self._sync_member_combos(None, apply_days=False)
            self._refresh_views()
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
            plan = WorkoutService.get_plan_by_id(plan_id)
            if plan:
                self._prev_num_days = plan.days_per_week
                self.lbl_header_title.setText(f"ویرایش الگوی تمرینی: {plan.title}")
                self._load_plan_data_to_form(plan)
                self._baseline_state = self._comparable_draft_state(self._capture_draft_payload())
        finally:
            if ctx:
                ctx.__exit__(None, None, None)
            self._suppress_loaded_alert = False
        if binder:
            binder.clear_draft(rotate_id=True)

    def get_plan_data(self):
        title = self.txt_title.text().strip()
        bank_exercises = WorkoutService.get_all_exercises(include_unlisted=False)
        bank_by_name = {ex.name_fa.strip().lower(): ex.id for ex in bank_exercises if ex.name_fa}

        days_out = []
        for idx, d in enumerate(self._days_data, start=1):
            ex_list = []
            for ex in (d.get("exercises") or []):
                raw_text = str(ex.get("exercise_text") or ex.get("custom_exercise_name") or "").strip()
                if not raw_text:
                    continue
                ex_id = ex.get("exercise_id")
                custom_name = ex.get("custom_exercise_name")
                if not ex_id:
                    lower_t = raw_text.lower()
                    if lower_t in bank_by_name:
                        ex_id = bank_by_name[lower_t]
                        custom_name = None
                    else:
                        custom_name = raw_text

                sets_str = str(ex.get("sets", "3")).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).strip()
                rest_str = str(ex.get("rest", "60")).translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")).strip()
                ex_list.append({
                    "exercise_id": ex_id,
                    "custom_exercise_name": custom_name,
                    "sets": int(sets_str) if sets_str.isdigit() else 0,
                    "reps": str(ex.get("reps", "10-12")).strip(),
                    "weight_suggestion": str(ex.get("weight", "-")).strip(),
                    "rest_seconds": int(rest_str) if rest_str.isdigit() else 60,
                    "tempo": str(ex.get("tempo", "2-0-2-0")).strip(),
                    "set_type": normalize_set_type(ex.get("set_type")),
                    "trainer_notes": str(ex.get("trainer_notes") or "").strip(),
                })

            days_out.append({
                "day_number": idx,
                "day_title": str(d.get("day_title") or "").strip(),
                "exercises": ex_list,
            })

        plan_info = {
            "title": title,
            "goal": self.combo_goal.currentData(),
            "days_per_week": len(self._days_data),
            "training_level": self.combo_level.currentData(),
        }
        return plan_info, days_out

    def _handle_unregistered_exercises(self, days_data: list, mode: str = "assign") -> bool:
        unregistered_names = []
        for d in days_data:
            for ex in d.get("exercises", []):
                if not ex.get("exercise_id") and ex.get("custom_exercise_name"):
                    name = ex["custom_exercise_name"]
                    if name not in unregistered_names:
                        unregistered_names.append(name)

        if not unregistered_names:
            return True

        dlg = UnregisteredItemsDialog(
            item_type="exercise",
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
        name_to_id = {}
        for name in unregistered_names:
            created_ex = WorkoutService.create_exercise({
                "name_fa": name,
                "primary_muscle": "سایر",
                "equipment": "سایر",
                "is_custom": True,
                "is_unlisted": is_unlisted,
            })
            name_to_id[name] = created_ex.id

        for d in days_data:
            for ex in d.get("exercises", []):
                c_name = ex.get("custom_exercise_name")
                if not ex.get("exercise_id") and c_name in name_to_id:
                    ex["exercise_id"] = name_to_id[c_name]
                    if not is_unlisted:
                        ex["custom_exercise_name"] = None

        if not is_unlisted:
            self.refresh_editor()
        return True

    def save_plan(self):
        errors = collect_workout_validation_errors(
            self.txt_title.text(),
            self._days_data,
            mode="save",
            member_id=None,
        )
        if errors:
            self._val_errors = errors
            self._val_mode = "save"
            self._focus_validation_error(0)
            return None

        plan_info, days_data = self.get_plan_data()

        # Check duplicate template title in workout plans bank
        title = plan_info["title"].strip()
        all_plans = WorkoutService.get_all_plans()
        other_titles = [p.title for p in all_plans if not (self.editing_plan_id and p.id == self.editing_plan_id) and p.title]
        if any(t.strip().lower() == title.lower() for t in other_titles):
            from nemov.utils.duplicate_helper import get_next_numbered_name
            suggested_title = get_next_numbered_name(title, other_titles)
            reply = QMessageBox.question(
                self,
                "هشدار عنوان تکراری",
                f"الگوی تمرینی دیگری با عنوان «{title}» از قبل در بانک الگوها ثبت شده است.\n\nدر صورت تایید، این الگو با عنوان «{suggested_title}» ذخیره خواهد شد.\nآیا مایل به ذخیره هستید؟",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.txt_title.setFocus()
                return None
            plan_info["title"] = suggested_title
            self.txt_title.setText(suggested_title)

        if not self._handle_unregistered_exercises(days_data, mode="save"):
            return None

        try:
            if self.editing_plan_id:
                plan = WorkoutService.update_workout_plan(self.editing_plan_id, plan_info, days_data)
                self.load_template_dropdown()
                from nemov.utils.logger import log_info
                log_info(f"Updated workout template: '{plan.title}' (ID: {plan.id})")
                QMessageBox.information(self, "موفقیت", f"الگوی تمرینی «{plan.title}» با موفقیت به‌روزرسانی شد.")
            else:
                plan = WorkoutService.create_workout_plan(plan_info, days_data)
                self.load_template_dropdown()
                from nemov.utils.logger import log_info
                log_info(f"Created workout template: '{plan.title}' (ID: {plan.id})")
                QMessageBox.information(self, "موفقیت", "الگوی برنامه تمرینی در بانک ذخیره گردید.")
            if hasattr(self, "_draft_binder"):
                self._draft_binder.clear_draft(rotate_id=True)
            self._baseline_state = self._comparable_draft_state(self._capture_draft_payload())
            return plan
        except Exception as e:
            tb = traceback.format_exc()
            from nemov.utils.logger import log_error
            from nemov.views.components.error_dialog import show_error_dialog
            log_error(f"Error saving workout template: {e}\n{tb}")
            show_error_dialog(
                parent=self,
                message="متاسفانه در ذخیره‌سازی الگوی تمرینی خطایی رخ داد.",
                technical_details=tb,
                title="خطا در ذخیره برنامه",
            )
            return None

    def assign_plan(self):
        member_id = self.combo_member.resolve_current_data()
        errors = collect_workout_validation_errors(
            self.txt_title.text(),
            self._days_data,
            mode="assign",
            member_id=member_id,
        )
        if errors:
            self._val_errors = errors
            self._val_mode = "assign"
            self._focus_validation_error(0)
            return

        plan_info, days_data = self.get_plan_data()

        # Check duplicate workout plan for this member
        title = plan_info["title"].strip()
        existing_asgns = WorkoutService.get_member_assignments(member_id)
        if existing_asgns:
            member = MemberService.get_member_by_id(member_id)
            member_name = member.full_name if member else "این ورزشکار"
            other_titles = [asgn.plan.title for asgn in existing_asgns if asgn.plan and asgn.plan.title]
            if any(t.strip().lower() == title.lower() for t in other_titles):
                from nemov.utils.duplicate_helper import get_next_numbered_name
                suggested_title = get_next_numbered_name(title, other_titles)
                reply = QMessageBox.question(
                    self,
                    "هشدار برنامه تکراری برای ورزشکار",
                    f"برای ورزشکار «{member_name}» قبلاً برنامه تمرینی با عنوان «{title}» صادر شده است.\n\nدر صورت تایید، این برنامه با عنوان «{suggested_title}» برای ایشان صادر خواهد شد.\nآیا مطمئن هستید؟",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    self.txt_title.setFocus()
                    return
                plan_info["title"] = suggested_title
                self.txt_title.setText(suggested_title)

        # Medical warning confirmation (after smart validation passes)
        health_rec = MemberService.get_health_record(member_id)
        summary = classify_member_health_alerts(health_rec)
        warnings = []
        if summary.get("total", 0) > 0:
            for item in summary.get("critical", []) + summary.get("joint", []):
                warnings.append(item["title"])
        if warnings:
            msg = "هشدارهای پزشکی ورزشکار:\n• " + "\n• ".join(warnings) + "\n\nآیا مایل به تخصیص برنامه هستید؟"
            reply = QMessageBox.question(
                self,
                "هشدار پزشکی",
                msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        if not self._handle_unregistered_exercises(days_data, mode="assign"):
            return

        try:
            plan = WorkoutService.create_workout_plan(plan_info, days_data)
            WorkoutService.assign_plan_to_member(member_id, plan.id)
            from nemov.utils.logger import log_info
            log_info(f"Assigned workout plan '{plan.title}' to member ID {member_id}")
            QMessageBox.information(self, "موفقیت", "برنامه تمرینی با موفقیت به ورزشکار تخصیص یافت.")
            self.reset_to_new_plan()
        except Exception as e:
            tb = traceback.format_exc()
            from nemov.utils.logger import log_error
            from nemov.views.components.error_dialog import show_error_dialog
            log_error(f"Error assigning workout plan: {e}\n{tb}")
            show_error_dialog(
                parent=self,
                message="متاسفانه در تخصیص برنامه تمرینی به ورزشکار خطایی رخ داد.",
                technical_details=tb,
                title="خطا در تخصیص برنامه",
            )
