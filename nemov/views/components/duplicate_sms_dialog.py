"""Modal warning dialog for duplicate SMS recipients with per-row opt-in."""

from __future__ import annotations

import re
from typing import Optional

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nemov.services.sms_service import SmsService
from nemov.utils.theme_manager import ThemeManager
from nemov.utils.ui_scaling import compute_responsive_size

_PERSIAN_DIGIT_TRANS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_ASCII_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_FALLBACK_LABELS_FA = {
    "tuition": "یادآوری شهریه",
    "birthday": "تبریک تولد",
    "welcome": "خوش‌آمدگویی",
    "holiday": "تعطیلی و مناسبت",
    "hours": "تغییر ساعات کاری",
    "custom": "پیام آزاد",
}


def _to_fa_digits(value: int | str) -> str:
    return str(value).translate(_PERSIAN_DIGIT_TRANS)


def _normalize_phone(raw: object) -> str:
    """Normalizes Iranian mobile numbers consistently across Persian/Arabic/ASCII inputs."""
    helper = getattr(SmsService, "normalize_phone_number", None)
    if callable(helper):
        try:
            res = str(helper(raw) or "").strip()
            if res:
                return res
        except Exception:
            pass
    cleaned = str(raw if raw is not None else "").translate(_ASCII_DIGIT_TRANS).strip()
    digits = re.sub(r"\D", "", cleaned)
    if digits.startswith("0098") and len(digits) == 14:
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    return digits


def _resolve_topic_label_fa(message_type: str, sample_dup: Optional[dict] = None) -> str:
    if isinstance(sample_dup, dict) and sample_dup.get("message_type_fa"):
        return str(sample_dup["message_type_fa"]).strip()
    helper = getattr(SmsService, "get_message_type_label_fa", None)
    if callable(helper):
        try:
            label = str(helper(message_type) or "").strip()
            if label:
                return label
        except Exception:
            pass
    return _FALLBACK_LABELS_FA.get((message_type or "").strip().lower(), "پیامک")


def _resolve_window_hours(message_type: str, sample_dup: Optional[dict] = None) -> int:
    if isinstance(sample_dup, dict) and sample_dup.get("window_hours"):
        try:
            val = int(sample_dup["window_hours"])
            if val > 0:
                return val
        except (TypeError, ValueError):
            pass
    helper = getattr(SmsService, "get_duplicate_window_hours", None)
    if callable(helper):
        try:
            val = int(helper(message_type))
            if val > 0:
                return val
        except Exception:
            pass
    return 168 if (message_type or "").strip().lower() == "tuition" else 24


def _format_window_text_fa(hours: int) -> str:
    if hours > 0 and hours % 24 == 0:
        days = hours // 24
        if days == 7:
            return "۷ روز گذشته"
        if days == 1:
            return "۲۴ ساعت گذشته"
        return f"{_to_fa_digits(days)} روز گذشته"
    return f"{_to_fa_digits(hours)} ساعت گذشته"


def _render_vector_pixmap(kind: str, color_hex: str, size: int) -> QPixmap:
    """Renders crisp 2x DPR vector icons via QPainter matching icon size 1:1."""
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(
        QColor(color_hex),
        1.9,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    if kind == "warning":
        path = QPainterPath()
        path.moveTo(s * 0.50, s * 0.12)
        path.lineTo(s * 0.89, s * 0.84)
        path.lineTo(s * 0.11, s * 0.84)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.36)), int(round(s * 0.50)), int(round(s * 0.59)))
        p.setBrush(QColor(color_hex))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(s * 0.445, s * 0.675, s * 0.11, s * 0.11))
    elif kind == "send":
        path = QPainterPath()
        path.moveTo(s * 0.86, s * 0.50)
        path.lineTo(s * 0.20, s * 0.18)
        path.lineTo(s * 0.32, s * 0.50)
        path.lineTo(s * 0.20, s * 0.82)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(int(round(s * 0.32)), int(round(s * 0.50)), int(round(s * 0.62)), int(round(s * 0.50)))
    elif kind == "check_all":
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.54)
        path.lineTo(s * 0.38, s * 0.78)
        path.lineTo(s * 0.86, s * 0.24)
        p.drawPath(path)
    elif kind == "clear_all":
        p.drawLine(int(round(s * 0.22)), int(round(s * 0.22)), int(round(s * 0.78)), int(round(s * 0.78)))
        p.drawLine(int(round(s * 0.78)), int(round(s * 0.22)), int(round(s * 0.22)), int(round(s * 0.78)))
    p.end()
    return pm


class _TickCheckBox(QCheckBox):
    """QCheckBox drawing an unclipped 18x18 rounded square inside a 24x24 canvas."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._bg_color = QColor("#18181B")
        self._border_color = QColor("#94A3B8")
        self._hover_border_color = QColor("#3B82F6")

    def set_theme_colors(self, bg: str, border: str, hover_border: str) -> None:
        self._bg_color = QColor(bg)
        self._border_color = QColor(border)
        self._hover_border_color = QColor(hover_border)
        self.update()

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        box_size = 18.0
        box = QRectF(
            (self.width() - box_size) / 2.0,
            (self.height() - box_size) / 2.0,
            box_size,
            box_size,
        )

        if self.isChecked():
            fill_color = QColor("#10B981")
            border_color = QColor("#059669")
        else:
            fill_color = self._bg_color
            border_color = self._hover_border_color if self.underMouse() else self._border_color

        p.setBrush(fill_color)
        p.setPen(QPen(border_color, 1.5, Qt.PenStyle.SolidLine))
        p.drawRoundedRect(box, 5.0, 5.0)

        if self.isChecked():
            pen = QPen(
                QColor("#FFFFFF"),
                2.1,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            center = box.center()
            cx = center.x()
            cy = center.y()
            path = QPainterPath()
            path.moveTo(cx - 4.2, cy + 0.3)
            path.lineTo(cx - 1.2, cy + 3.4)
            path.lineTo(cx + 4.4, cy - 3.0)
            p.drawPath(path)
        p.end()


class DuplicateSmsWarningDialog(QDialog):
    """Warns coach before re-sending the exact same SMS topic within the dedup window."""

    def __init__(
        self,
        duplicates: list[dict],
        total_selected: int,
        message_type: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.message_type = str(message_type or "custom").strip().lower()
        self.duplicates = self._dedupe_rows(duplicates or [])
        self.total_selected = max(int(total_selected or 0), len(self.duplicates))
        self.row_checkboxes: list[QCheckBox] = []
        self._row_phones: list[str] = []
        self._theme_connected = False

        sample_dup = self.duplicates[0] if self.duplicates else None
        self._topic_label_fa = _resolve_topic_label_fa(self.message_type, sample_dup)
        self._window_hours = _resolve_window_hours(self.message_type, sample_dup)

        self.setWindowTitle("هشدار ارسال پیامک تکراری")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setModal(True)

        w, h = compute_responsive_size(
            760,
            500,
            widget=parent,
            min_w=640,
            min_h=430,
        )
        self.resize(w, h)
        self.setMinimumSize(640, 430)

        self._init_ui()
        self._populate_table()
        self.apply_theme()
        self._update_summary_and_cta()
        self._connect_theme_signal()

    @staticmethod
    def _dedupe_rows(items: list[dict]) -> list[dict]:
        seen: set[str] = set()
        result: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            norm = _normalize_phone(item.get("normalized_phone") or item.get("phone") or "")
            if norm and norm in seen:
                continue
            if norm:
                seen.add(norm)
            result.append(item)
        return result

    def _connect_theme_signal(self) -> None:
        if not self._theme_connected:
            try:
                ThemeManager.theme_changed.connect(self._on_theme_changed)
                self._theme_connected = True
            except Exception:
                pass

    def _disconnect_theme_signal(self) -> None:
        if self._theme_connected:
            try:
                ThemeManager.theme_changed.disconnect(self._on_theme_changed)
            except (TypeError, RuntimeError):
                pass
            self._theme_connected = False

    def closeEvent(self, event) -> None:
        self._disconnect_theme_signal()
        super().closeEvent(event)

    def _on_theme_changed(self, _theme_key: str) -> None:
        try:
            self.apply_theme()
        except RuntimeError:
            self._disconnect_theme_signal()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        # 1) Amber Alert Banner
        self.alert_banner = QFrame()
        self.alert_banner.setObjectName("dupAlertBanner")
        banner_lay = QHBoxLayout(self.alert_banner)
        banner_lay.setContentsMargins(14, 12, 14, 12)
        banner_lay.setSpacing(12)

        self.lbl_alert_icon = QLabel()
        self.lbl_alert_icon.setFixedSize(26, 26)
        self.lbl_alert_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_alert_icon.setStyleSheet("background: transparent; border: none;")

        banner_text_col = QVBoxLayout()
        banner_text_col.setSpacing(3)

        dup_count_fa = _to_fa_digits(len(self.duplicates))
        window_fa = _format_window_text_fa(self._window_hours)

        self.lbl_alert_title = QLabel(
            f"توجه: برای {dup_count_fa} ورزشکار، پیامک «{self._topic_label_fa}» در {window_fa} ارسال شده است"
        )
        self.lbl_alert_title.setWordWrap(True)

        self.lbl_alert_desc = QLabel(
            "به‌صورت پیش‌فرض این افراد از لیست ارسال حذف شده‌اند. برای ارسال مجدد به هر نفر، تیک ستون «ارسال مجدد» را فعال کنید."
        )
        self.lbl_alert_desc.setWordWrap(True)

        banner_text_col.addWidget(self.lbl_alert_title)
        banner_text_col.addWidget(self.lbl_alert_desc)

        banner_lay.addWidget(self.lbl_alert_icon, 0, Qt.AlignmentFlag.AlignTop)
        banner_lay.addLayout(banner_text_col, 1)
        root.addWidget(self.alert_banner)

        # 2) Quick Actions & Live Summary Bar
        self.actions_bar = QFrame()
        self.actions_bar.setObjectName("dupActionsBar")
        act_lay = QHBoxLayout(self.actions_bar)
        act_lay.setContentsMargins(10, 8, 10, 8)
        act_lay.setSpacing(8)

        self.btn_uncheck_all = QPushButton("لغو همه تکراری‌ها")
        self.btn_uncheck_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_uncheck_all.setFixedHeight(32)
        self.btn_uncheck_all.setIconSize(QSize(13, 13))
        self.btn_uncheck_all.clicked.connect(self._uncheck_all_duplicates)

        self.btn_check_all = QPushButton("انتخاب همه تکراری‌ها")
        self.btn_check_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_all.setFixedHeight(32)
        self.btn_check_all.setIconSize(QSize(13, 13))
        self.btn_check_all.clicked.connect(self._check_all_duplicates)

        self.lbl_summary = QLabel()
        self.lbl_summary.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_summary.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        act_lay.addWidget(self.btn_uncheck_all)
        act_lay.addWidget(self.btn_check_all)
        act_lay.addStretch(1)
        act_lay.addWidget(self.lbl_summary)
        root.addWidget(self.actions_bar)

        # 3) 4-Column RTL Table
        self.table = QTableWidget(0, 4)
        self.table.setObjectName("dupTable")
        self.table.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.table.setHorizontalHeaderLabels([
            "ارسال مجدد",
            "نام ورزشکار",
            "شماره تماس",
            "آخرین ارسال (تاریخ و ساعت)",
        ])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setAlternatingRowColors(True)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)

        hdr = self.table.horizontalHeader()
        hdr.setHighlightSections(False)
        hdr.setFixedHeight(38)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 96)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(2, 140)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(3, 185)

        root.addWidget(self.table, 1)

        # 4) Always-Visible Footer Buttons
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(10)

        self.btn_confirm = QPushButton()
        self.btn_confirm.setObjectName("dupConfirmBtn")
        self.btn_confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_confirm.setMinimumHeight(40)
        self.btn_confirm.setMinimumWidth(250)
        self.btn_confirm.setIconSize(QSize(16, 16))
        self.btn_confirm.clicked.connect(self.accept)

        self.btn_cancel = QPushButton("انصراف")
        self.btn_cancel.setObjectName("dupCancelBtn")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.setMinimumHeight(40)
        self.btn_cancel.setMinimumWidth(110)
        self.btn_cancel.clicked.connect(self.reject)

        footer.addWidget(self.btn_confirm, 1)
        footer.addWidget(self.btn_cancel)
        root.addLayout(footer)

    def _populate_table(self) -> None:
        self.table.setRowCount(0)
        self.row_checkboxes.clear()
        self._row_phones.clear()

        for row_idx, dup in enumerate(self.duplicates):
            self.table.insertRow(row_idx)
            name = str(dup.get("name") or "ورزشکار").strip() or "ورزشکار"
            raw_phone = str(dup.get("phone") or "").strip()
            norm_phone = _normalize_phone(dup.get("normalized_phone") or raw_phone)
            last_sent = str(
                dup.get("last_sent_display")
                or dup.get("last_sent_shamsi")
                or "-"
            ).strip() or "-"

            # Col 0: Centered Checkbox (UNCHECKED by default)
            chk = _TickCheckBox()
            chk.setFixedSize(24, 24)
            chk.setChecked(False)
            chk.setCursor(Qt.CursorShape.PointingHandCursor)
            chk.setToolTip("انتخاب برای ارسال مجدد پیامک به این ورزشکار")
            chk.stateChanged.connect(self._on_row_checkbox_changed)

            chk_container = QWidget()
            chk_container.setStyleSheet("background: transparent;")
            chk_lay = QHBoxLayout(chk_container)
            chk_lay.setContentsMargins(0, 0, 0, 0)
            chk_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chk_lay.addWidget(chk)

            self.row_checkboxes.append(chk)
            self._row_phones.append(norm_phone)

            # Col 1: Athlete Name
            item_name = QTableWidgetItem(name)
            item_name.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item_name.setData(Qt.ItemDataRole.UserRole, norm_phone)

            # Col 2: Phone Number (isolate LTR direction so numbers never reverse)
            display_phone = raw_phone or norm_phone or "-"
            item_phone = QTableWidgetItem(f"\u200e{display_phone}\u200e")
            item_phone.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            # Col 3: Last Sent Date & Time
            item_date = QTableWidgetItem(f"\u200e{last_sent}\u200e")
            item_date.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.table.setCellWidget(row_idx, 0, chk_container)
            self.table.setItem(row_idx, 1, item_name)
            self.table.setItem(row_idx, 2, item_phone)
            self.table.setItem(row_idx, 3, item_date)

    def _on_row_checkbox_changed(self, _state: int) -> None:
        self._update_summary_and_cta()

    def _set_all_checkboxes(self, checked: bool) -> None:
        for chk in self.row_checkboxes:
            chk.blockSignals(True)
            chk.setChecked(checked)
            chk.blockSignals(False)
        self._update_summary_and_cta()

    def _check_all_duplicates(self) -> None:
        self._set_all_checkboxes(True)

    def _uncheck_all_duplicates(self) -> None:
        self._set_all_checkboxes(False)

    def _update_summary_and_cta(self) -> None:
        total = int(self.total_selected)
        dup_count = len(self.duplicates)
        final_count = self.get_final_send_count()

        self.lbl_summary.setText(
            f"تعداد کل منتخب: {_to_fa_digits(total)}  |  "
            f"تکراری: {_to_fa_digits(dup_count)}  |  "
            f"ارسال نهایی: {_to_fa_digits(final_count)} نفر"
        )
        self.btn_confirm.setText(
            f"  ادامه و ارسال به {_to_fa_digits(final_count)} ورزشکار تاییدشده"
        )
        self.btn_confirm.setEnabled(final_count > 0)

        pal = ThemeManager.get_current_palette()
        ico_color = "#FFFFFF" if final_count > 0 else pal.text_muted
        self.btn_confirm.setIcon(QIcon(_render_vector_pixmap("send", ico_color, 16)))

    def apply_theme(self) -> None:
        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))
        amb_bg, amb_fg, amb_bd, _ = ThemeManager.get_tone_colors("amber", pal)

        dialog_bg = pal.bg_dialog or pal.bg_base
        self.setStyleSheet(
            f"DuplicateSmsWarningDialog {{ background-color: {dialog_bg}; color: {pal.text_primary}; }}"
        )

        # Amber Alert Banner (solid border, zero dashed)
        accent_bar = "#F59E0B" if is_dark else "#D97706"
        banner_bg = "rgba(245, 158, 11, 0.12)" if is_dark else amb_bg
        banner_bd = "#D97706" if is_dark else amb_bd
        self.alert_banner.setStyleSheet(
            f"QFrame#dupAlertBanner {{ "
            f"background-color: {banner_bg}; "
            f"border: 1.5px solid {banner_bd}; "
            f"border-radius: 12px; "
            f"}}"
        )
        self.lbl_alert_icon.setPixmap(_render_vector_pixmap("warning", accent_bar, 24))
        self.lbl_alert_title.setStyleSheet(
            f"color: {amb_fg}; font-size: 13.5px; font-weight: bold; background: transparent; border: none;"
        )
        desc_color = "#FEF3C7" if is_dark else "#78350F"
        self.lbl_alert_desc.setStyleSheet(
            f"color: {desc_color}; font-size: 12px; background: transparent; border: none;"
        )

        # Actions Bar
        self.actions_bar.setStyleSheet(
            f"QFrame#dupActionsBar {{ "
            f"background-color: {pal.bg_card}; "
            f"border: 1px solid {pal.border}; "
            f"border-radius: 10px; "
            f"}}"
        )
        self.lbl_summary.setStyleSheet(
            f"color: {pal.text_primary}; font-size: 12px; font-weight: bold; background: transparent; border: none;"
        )

        sec_btn_qss = (
            f"QPushButton {{ "
            f"background-color: {pal.bg_surface}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; border-radius: 8px; "
            f"padding: 4px 12px; font-size: 12px; font-weight: bold; "
            f"}} "
            f"QPushButton:hover {{ border: 1px solid {pal.primary}; background-color: {pal.bg_card}; }}"
        )
        self.btn_uncheck_all.setStyleSheet(sec_btn_qss)
        self.btn_check_all.setStyleSheet(sec_btn_qss)
        self.btn_uncheck_all.setIcon(QIcon(_render_vector_pixmap("clear_all", "#EF4444" if is_dark else "#DC2626", 13)))
        self.btn_check_all.setIcon(QIcon(_render_vector_pixmap("check_all", "#10B981" if is_dark else "#059669", 13)))

        # Table Styling (solid borders, clean alt rows)
        alt_bg = pal.bg_surface if is_dark else "#F8FAFC"
        hdr_bg = pal.bg_surface
        self.table.setStyleSheet(
            f"QTableWidget#dupTable {{ "
            f"background-color: {pal.bg_card}; "
            f"alternate-background-color: {alt_bg}; "
            f"color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; "
            f"border-radius: 10px; "
            f"font-size: 12.5px; "
            f"}} "
            f"QTableWidget#dupTable::item {{ "
            f"padding: 4px 10px; "
            f"border-bottom: 1px solid {pal.border}; "
            f"}} "
            f"QHeaderView::section {{ "
            f"background-color: {hdr_bg}; "
            f"color: {pal.text_primary}; "
            f"font-size: 12px; font-weight: bold; "
            f"border: none; border-bottom: 1.5px solid {pal.header_border or pal.border}; "
            f"padding: 6px 8px; "
            f"}}"
        )

        # Checkbox Styling (custom-painted 18x18 inside 24x24 canvas, zero clipping)
        chk_bg = pal.bg_base
        chk_bd = pal.text_muted if is_dark else "#94A3B8"
        for chk in self.row_checkboxes:
            chk.setStyleSheet("background: transparent; border: none;")
            if isinstance(chk, _TickCheckBox):
                chk.set_theme_colors(chk_bg, chk_bd, pal.primary)

        # Primary Confirm CTA & Cancel Button
        self.btn_confirm.setStyleSheet(
            f"QPushButton#dupConfirmBtn {{ "
            f"background-color: #10B981; color: #FFFFFF; "
            f"border: 1px solid #059669; border-radius: 9px; "
            f"font-size: 13px; font-weight: bold; padding: 6px 16px; "
            f"}} "
            f"QPushButton#dupConfirmBtn:hover {{ background-color: #059669; }} "
            f"QPushButton#dupConfirmBtn:disabled {{ "
            f"background-color: {pal.bg_surface}; color: {pal.text_muted}; "
            f"border: 1px solid {pal.border}; "
            f"}}"
        )
        self.btn_cancel.setStyleSheet(
            f"QPushButton#dupCancelBtn {{ "
            f"background-color: {pal.btn_sec_bg or pal.bg_surface}; "
            f"color: {pal.btn_sec_text or pal.text_primary}; "
            f"border: 1px solid {pal.btn_sec_border or pal.border}; "
            f"border-radius: 9px; font-size: 13px; font-weight: bold; padding: 6px 16px; "
            f"}} "
            f"QPushButton#dupCancelBtn:hover {{ border: 1px solid {pal.text_secondary}; }}"
        )

        final_count = self.get_final_send_count()
        ico_color = "#FFFFFF" if final_count > 0 else pal.text_muted
        self.btn_confirm.setIcon(QIcon(_render_vector_pixmap("send", ico_color, 16)))

    def get_included_duplicate_phones(self) -> set[str]:
        """Returns normalized phone numbers of duplicate rows checked by the coach."""
        return {
            phone
            for chk, phone in zip(self.row_checkboxes, self._row_phones)
            if chk.isChecked() and phone
        }

    def get_excluded_duplicate_phones(self) -> set[str]:
        """Returns normalized phone numbers of duplicate rows left unchecked."""
        return {
            phone
            for chk, phone in zip(self.row_checkboxes, self._row_phones)
            if not chk.isChecked() and phone
        }

    def get_final_send_count(self) -> int:
        """Computes final recipient count: non-duplicates + checked duplicates."""
        non_duplicates = max(0, self.total_selected - len(self.duplicates))
        checked_duplicates = sum(1 for chk in self.row_checkboxes if chk.isChecked())
        return non_duplicates + checked_duplicates

    def filter_recipients(self, recipients: list[dict]) -> list[dict]:
        """Filters out recipients whose normalized phone is in excluded duplicate phones."""
        excluded = self.get_excluded_duplicate_phones()
        if not excluded:
            return list(recipients)
        filtered: list[dict] = []
        for rec in recipients:
            if not isinstance(rec, dict):
                continue
            norm = _normalize_phone(rec.get("normalized_phone") or rec.get("phone") or "")
            if norm and norm in excluded:
                continue
            filtered.append(rec)
        return filtered
