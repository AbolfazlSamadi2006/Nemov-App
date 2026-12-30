import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QComboBox, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QDialog, QCheckBox, QSizePolicy
)
from PyQt6.QtCore import pyqtSignal, Qt, QTimer
from PyQt6.QtGui import QPixmap
from nemov.services.member_service import MemberService
from nemov.views.member_form_dialog import MemberFormDialog
from nemov.utils.image_utils import (
    get_cached_circular_avatar,
    get_circular_pixmap,
    get_gender_default_avatar,
    normalize_gender_key,
    resolve_image_path,
)
from nemov.utils.jalali_date import days_until_expire
from nemov.views.components.circular_image_preview_dialog import CircularImagePreviewDialog
from nemov.views.components.undo_delete_banner import UndoDeleteBanner

_FA_DIGITS_TRANS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')

_MEMBERSHIP_TYPE_MAP = {
    "12_sessions": "۱۲ جلسه در ماه",
    "8_sessions": "۸ جلسه در ماه",
    "16_sessions": "۱۶ جلسه در ماه",
    "20_sessions": "۲۰ جلسه در ماه",
    "daily_access": "همه روزه",
}

_BTN_TUITION_STYLE = """
                QPushButton {
                    background-color: #10B981; color: #FFFFFF; font-weight: bold; border: none; border-radius: 6px; padding: 2px 7px; font-size: 11px;
                }
                QPushButton:hover { background-color: #059669; }
            """

_BTN_VIEW_STYLE = """
                QPushButton {
                    background-color: #2563EB; color: #FFFFFF; font-weight: bold; border: none; border-radius: 6px; padding: 2px 7px; font-size: 11px;
                }
                QPushButton:hover { background-color: #1D4ED8; }
            """

_BTN_EDIT_STYLE = """
                QPushButton {
                    background-color: #D97706; color: #FFFFFF; font-weight: bold; border: none; border-radius: 6px; padding: 2px 7px; font-size: 11px;
                }
                QPushButton:hover { background-color: #B45309; }
            """

_BTN_DELETE_STYLE = """
                QPushButton {
                    background-color: #DC2626; color: #FFFFFF; font-weight: bold; border: none; border-radius: 6px; padding: 2px 7px; font-size: 11px;
                }
                QPushButton:hover { background-color: #B91C1C; }
            """

class MemberListView(QWidget):
    open_member_detail = pyqtSignal(int) # Member ID

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.init_ui()
        try:
            from nemov.utils.theme_manager import ThemeManager
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(15)

        # Header Title & Actions
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        self.lbl_title = QLabel("👥 مدیریت اعضای باشگاه")
        self.lbl_title.setObjectName("h1")

        self._member_sync_worker = None
        self.btn_sync_server = QPushButton("همگام‌سازی با سرور")
        self.btn_sync_server.setObjectName("btn_sync_server")
        self.btn_sync_server.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sync_server.setToolTip("همگام‌سازی دوطرفه اعضای باشگاه و تنظیمات پیامک خودکار با سرور و ربات تلگرام")
        self.btn_sync_server.clicked.connect(self.sync_with_server)
        self._apply_sync_server_btn_style()

        self.btn_add_member = QPushButton("➕ ثبت ورزشکار جدید")
        self.btn_add_member.setObjectName("primary_button")
        self.btn_add_member.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_member.clicked.connect(self.open_add_dialog)

        header.addWidget(self.lbl_title)
        header.addStretch()
        header.addWidget(self.btn_sync_server)
        header.addWidget(self.btn_add_member)
        layout.addLayout(header)

        # Search & Filter Controls Bar
        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)
        
        self._cached_total_members_count = None
        self._search_debounce_timer = QTimer(self)
        self._search_debounce_timer.setSingleShot(True)
        self._search_debounce_timer.setInterval(180)
        self._search_debounce_timer.timeout.connect(self._on_search_debounced)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("جستجو بر اساس نام یا شماره تلفن")
        self.txt_search.textChanged.connect(self._schedule_search_load)
        self.txt_search.returnPressed.connect(self._flush_search_load)

        self.combo_status = QComboBox()
        self.combo_status.addItem("همه اعضا", "all")
        self.combo_status.addItem("اعضای فعال", "active")
        self.combo_status.addItem("اعضای در آستانه انقضا", "expiring_soon")
        self.combo_status.addItem("اعضای انقضا یافته", "expired")
        self.combo_status.addItem("اعضای آرشیو شده", "archived")
        self.combo_status.currentIndexChanged.connect(self._on_status_filter_changed)

        self.chk_select_all = QCheckBox("انتخاب همه")
        self.chk_select_all.toggled.connect(self.toggle_select_all)

        self._bulk_archive_mode = "archive"
        self.btn_bulk_archive = QPushButton("📦 آرشیو انتخاب‌شده‌ها")
        self.btn_bulk_archive.setObjectName("btn_bulk_archive")
        self.btn_bulk_archive.setEnabled(False)
        self.btn_bulk_archive.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bulk_archive.setToolTip("انتقال اعضای انتخاب‌شده به آرشیو یا بازگردانی از آرشیو")
        self.btn_bulk_archive.clicked.connect(self.bulk_toggle_archive_members)
        self._apply_bulk_archive_btn_style("archive")

        self.btn_bulk_delete = QPushButton("🗑️ حذف انتخاب‌شده‌ها")
        self.btn_bulk_delete.setEnabled(False)
        self._apply_bulk_delete_btn_style()
        self.btn_bulk_delete.clicked.connect(self.bulk_delete_members)

        controls.addWidget(QLabel("جستجو:"))
        controls.addWidget(self.txt_search, 1)
        controls.addWidget(QLabel("وضعیت:"))
        controls.addWidget(self.combo_status)
        controls.addWidget(self.chk_select_all)
        controls.addWidget(self.btn_bulk_archive)
        controls.addWidget(self.btn_bulk_delete)
        layout.addLayout(controls)
        self._sync_action_buttons_geometry()

        # Members Table
        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels([
            "انتخاب", "ورزشکار", "مربی مربوطه", "شماره تماس", "نوع عضویت", "تاریخ انقضا", "وضعیت", "عملیات"
        ])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(52)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(20)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 60)

        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(2, 110)

        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(3, 105)

        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(4, 105)

        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(5, 95)

        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(6, 160)

        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(7, 304)

        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        layout.addWidget(self.table, 1)

        self.undo_banner = UndoDeleteBanner(self)
        layout.addWidget(self.undo_banner)

        self.load_members()

    def _adjust_table_columns(self):
        """Proportionally scales columns based on available table width so the table fills 100% of the screen with ZERO void."""
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 60)
        self.table.setColumnWidth(7, 304)

        vw = self.table.viewport().width()
        if vw <= 100:
            vw = max(960, self.width() - 40)

        col0_w = 60
        col2_w = 110
        col3_w = 105
        col4_w = 105
        col5_w = 95
        col6_w = 160
        col7_w = 304
        min_col1_w = 110
        min_total = col0_w + min_col1_w + col2_w + col3_w + col4_w + col5_w + col6_w + col7_w  # 1049px

        if vw >= min_total:
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            extra = vw - min_total
            c2 = min(135, col2_w + int(extra * 0.05))
            c3 = min(120, col3_w + int(extra * 0.04))
            c4 = min(120, col4_w + int(extra * 0.04))
            c5 = min(110, col5_w + int(extra * 0.03))
            c6 = min(178, col6_w + int(extra * 0.06))
            self.table.setColumnWidth(2, c2)
            self.table.setColumnWidth(3, c3)
            self.table.setColumnWidth(4, c4)
            self.table.setColumnWidth(5, c5)
            self.table.setColumnWidth(6, c6)
            self.table.setColumnWidth(7, col7_w)
        elif vw >= 956:
            # Compact tier for 1024px viewports (vw ≈ 986px): zero horizontal scroll, zero clipped headers/values/buttons
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            self.table.setColumnWidth(0, 58)
            self.table.setColumnWidth(2, 90)
            self.table.setColumnWidth(3, 108)
            self.table.setColumnWidth(4, 108)
            self.table.setColumnWidth(5, 98)
            self.table.setColumnWidth(6, 152)
            self.table.setColumnWidth(7, 236)
        else:
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(0, 58)
            self.table.setColumnWidth(1, min_col1_w)
            self.table.setColumnWidth(2, 90)
            self.table.setColumnWidth(3, 108)
            self.table.setColumnWidth(4, 108)
            self.table.setColumnWidth(5, 98)
            self.table.setColumnWidth(6, 152)
            self.table.setColumnWidth(7, 236)

    def showEvent(self, event):
        super().showEvent(event)
        self._adjust_table_columns()
        QTimer.singleShot(0, self._adjust_table_columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adjust_table_columns()

    def open_avatar_preview(self, photo_path: str, member_name: str):
        """Opens a circular animated popup zoom of athlete's photo."""
        resolved = resolve_image_path(photo_path)
        if resolved:
            dlg = CircularImagePreviewDialog(resolved, title=member_name, parent=self)
            dlg.exec()

    def _schedule_search_load(self, _text: str = "") -> None:
        self._search_debounce_timer.start()

    def _on_search_debounced(self) -> None:
        self.load_members(refresh_total=False)

    def _flush_search_load(self) -> None:
        if self._search_debounce_timer.isActive():
            self._search_debounce_timer.stop()
        self.load_members(refresh_total=False)

    def _on_status_filter_changed(self, _index: int = 0) -> None:
        if self._search_debounce_timer.isActive():
            self._search_debounce_timer.stop()
        self.load_members(refresh_total=False)

    def load_members(self, *_args, refresh_total: bool = True):
        if hasattr(self, "_search_debounce_timer") and self._search_debounce_timer.isActive():
            self._search_debounce_timer.stop()

        search_query = self.txt_search.text().strip()
        status_filter = self.combo_status.currentData()
        members = MemberService.get_all_members(search_query=search_query, status_filter=status_filter)

        if not search_query and status_filter == "all":
            total_count = len(members)
            self._cached_total_members_count = total_count
        elif refresh_total or self._cached_total_members_count is None:
            total_members = MemberService.get_all_members(status_filter="all")
            total_count = len(total_members)
            self._cached_total_members_count = total_count
        else:
            total_count = max(self._cached_total_members_count, len(members))

        fa_total = str(total_count).translate(_FA_DIGITS_TRANS)
        if hasattr(self, 'lbl_title'):
            if search_query or status_filter != "all":
                fa_filtered = str(len(members)).translate(_FA_DIGITS_TRANS)
                self.lbl_title.setText(f"👥 مدیریت اعضای باشگاه ({fa_filtered} از {fa_total} نفر)")
            else:
                self.lbl_title.setText(f"👥 مدیریت اعضای باشگاه ({fa_total} نفر)")

        self.chk_select_all.blockSignals(True)
        self.chk_select_all.setChecked(False)
        self.chk_select_all.blockSignals(False)
        self.btn_bulk_delete.setText("🗑️ حذف انتخاب‌شده‌ها")
        self.btn_bulk_delete.setEnabled(False)

        try:
            from nemov.utils.theme_manager import ThemeManager
            palette = ThemeManager.get_current_palette()
        except Exception:
            palette = None

        border_col = palette.primary if palette else "#DC2626"
        name_col = palette.text_primary if palette else "#FFFFFF"

        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(0)
            self.table.setRowCount(len(members))
            for row, m in enumerate(members):
                # Column 0: Checkbox
                chk_w = QWidget()
                chk_w.setStyleSheet("background: transparent;")
                chk_l = QHBoxLayout(chk_w)
                chk_l.setContentsMargins(0, 0, 0, 0)
                chk_l.setAlignment(Qt.AlignmentFlag.AlignCenter)
                chk = QCheckBox()
                chk.setProperty("item_id", m.id)
                chk.setProperty("item_name", m.full_name)
                chk.setProperty("item_status", m.status or "active")
                chk.toggled.connect(self.on_row_checkbox_toggled)
                chk_l.addWidget(chk)
                self.table.setCellWidget(row, 0, chk_w)

                # Column 1: Circular Avatar + Name
                cell_w = QWidget()
                cell_w.setStyleSheet("background: transparent;")
                cell_l = QHBoxLayout(cell_w)
                cell_l.setContentsMargins(4, 2, 4, 2)
                cell_l.setSpacing(6)
                cell_l.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                lbl_avatar = QLabel()
                lbl_avatar.setFixedSize(34, 34)
                lbl_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)

                has_valid_photo = False
                resolved_photo, circ_pix = get_cached_circular_avatar(
                    m.photo_path, size=34, border_color=border_col, border_width=2
                )
                if resolved_photo and circ_pix is not None and not circ_pix.isNull():
                    lbl_avatar.setObjectName("member_avatar_photo")
                    lbl_avatar.setProperty("avatar_photo_path", resolved_photo)
                    lbl_avatar.setPixmap(circ_pix)
                    lbl_avatar.setCursor(Qt.CursorShape.PointingHandCursor)
                    lbl_avatar.setToolTip(f"برای مشاهده تصویر بزرگ‌تر «{m.full_name}» کلیک کنید")
                    lbl_avatar.mousePressEvent = lambda e, p=resolved_photo, n=m.full_name: self.open_avatar_preview(p, n)
                    has_valid_photo = True

                if not has_valid_photo:
                    lbl_avatar.setObjectName("member_avatar_placeholder")
                    lbl_avatar.setProperty("avatar_gender", normalize_gender_key(getattr(m, "gender", "male")))
                    self._style_avatar_placeholder(lbl_avatar, palette)

                lbl_name = QLabel(m.full_name)
                lbl_name.setObjectName("member_name_label")
                lbl_name.setStyleSheet(f"color: {name_col}; font-size: 13px; font-weight: bold; background: transparent;")
                lbl_name.setToolTip(m.full_name)
                cell_w.setToolTip(m.full_name)

                cell_l.addWidget(lbl_avatar)
                cell_l.addWidget(lbl_name)
                cell_l.addStretch()

                self.table.setCellWidget(row, 1, cell_w)

                # Column 2: Trainer
                item_trainer = QTableWidgetItem(m.trainer_name or "-")
                item_trainer.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 2, item_trainer)

                # Column 3: Phone
                item_phone = QTableWidgetItem(m.phone or "-")
                item_phone.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 3, item_phone)

                # Column 4: Membership Type
                m_type_fa = _MEMBERSHIP_TYPE_MAP.get(m.membership_type, m.membership_type or "-")
                item_type = QTableWidgetItem(m_type_fa)
                item_type.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 4, item_type)

                # Column 5: Expiration Date
                item_exp = QTableWidgetItem(m.membership_expire_shamsi or "-")
                item_exp.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 5, item_exp)

                # Column 6: Status (Synced with DashboardView)
                days_left = days_until_expire(m.membership_expire_shamsi)
                if m.status == "archived":
                    status_text = "آرشیو شده ⚪"
                    status_item = QTableWidgetItem(status_text)
                    status_item.setForeground(Qt.GlobalColor.gray)
                elif days_left < 0 or m.status == "expired":
                    status_text = "انقضا یافته 🔴"
                    status_item = QTableWidgetItem(status_text)
                    status_item.setForeground(Qt.GlobalColor.red)
                elif 0 <= days_left <= 5:
                    fa_days = str(days_left).translate(_FA_DIGITS_TRANS)
                    status_text = f"در آستانه انقضا ({fa_days} روز) 🟡"
                    status_item = QTableWidgetItem(status_text)
                    status_item.setForeground(Qt.GlobalColor.yellow)
                else:
                    fa_days = str(days_left).translate(_FA_DIGITS_TRANS)
                    status_text = f"فعال ({fa_days} روز) 🟢"
                    status_item = QTableWidgetItem(status_text)
                    status_item.setForeground(Qt.GlobalColor.green)
                status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 6, status_item)

                # Column 7: Actions Button Widget (Index 7: Tuition, View File, Edit, Delete)
                btn_container = QWidget()
                btn_container.setStyleSheet("background: transparent;")
                btn_layout = QHBoxLayout(btn_container)
                btn_layout.setContentsMargins(4, 2, 4, 2)
                btn_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                btn_layout.setSpacing(4)

                btn_tuition = QPushButton("💰 شهریه")
                btn_tuition.setFixedHeight(30)
                btn_tuition.setToolTip(f"ثبت سریع پرداخت و تمدید شهریه برای {m.full_name}")
                btn_tuition.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_tuition.setStyleSheet(_BTN_TUITION_STYLE)
                btn_tuition.clicked.connect(lambda _, mid=m.id: self.open_tuition_dialog(mid))

                btn_view = QPushButton("📋 پرونده")
                btn_view.setFixedHeight(30)
                btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_view.setStyleSheet(_BTN_VIEW_STYLE)
                btn_view.clicked.connect(lambda _, mid=m.id: self.open_member_detail.emit(mid))

                btn_edit = QPushButton("✏️ ویرایش")
                btn_edit.setFixedHeight(30)
                btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_edit.setStyleSheet(_BTN_EDIT_STYLE)
                btn_edit.clicked.connect(lambda _, member=m: self.open_edit_dialog(member))

                btn_delete = QPushButton("🗑️ حذف")
                btn_delete.setFixedHeight(30)
                btn_delete.setToolTip("حذف پرونده ورزشکار")
                btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_delete.setStyleSheet(_BTN_DELETE_STYLE)
                btn_delete.clicked.connect(lambda _, member=m: self.delete_member(member))

                btn_layout.addWidget(btn_tuition)
                btn_layout.addWidget(btn_view)
                btn_layout.addWidget(btn_edit)
                btn_layout.addWidget(btn_delete)

                self.table.setCellWidget(row, 7, btn_container)

            self._adjust_table_columns()
        finally:
            self.table.setUpdatesEnabled(True)

        self._update_bulk_archive_button()

    def open_tuition_dialog(self, member_id: int):
        try:
            from nemov.views.components.tuition_payment_dialog import TuitionPaymentDialog
            dlg = TuitionPaymentDialog(self, member_id=member_id)
            if dlg.exec():
                self.load_members()
                parent_win = self.window()
                if hasattr(parent_win, 'view_dashboard') and hasattr(parent_win.view_dashboard, 'refresh_dashboard'):
                    parent_win.view_dashboard.refresh_dashboard()
                if hasattr(parent_win, 'view_accounting') and hasattr(parent_win.view_accounting, 'load_data'):
                    parent_win.view_accounting.load_data()
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطا در باز کردن پنجره ثبت شهریه: {str(e)}")

    def toggle_select_all(self, checked):
        for r in range(self.table.rowCount()):
            cell_w = self.table.cellWidget(r, 0)
            if cell_w:
                chk = cell_w.findChild(QCheckBox)
                if chk:
                    chk.blockSignals(True)
                    chk.setChecked(checked)
                    chk.blockSignals(False)
        self.on_row_checkbox_toggled()

    def on_row_checkbox_toggled(self):
        count = len(self.get_selected_member_ids())
        total = self.table.rowCount()
        self.chk_select_all.blockSignals(True)
        self.chk_select_all.setChecked(count == total if total > 0 else False)
        self.chk_select_all.blockSignals(False)

        if count > 0:
            fa_num = str(count).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))
            self.btn_bulk_delete.setText(f"🗑️ حذف انتخاب‌شده‌ها ({fa_num})")
            self.btn_bulk_delete.setEnabled(True)
        else:
            self.btn_bulk_delete.setText("🗑️ حذف انتخاب‌شده‌ها")
            self.btn_bulk_delete.setEnabled(False)

        self._update_bulk_archive_button()

    def get_selected_member_ids(self):
        selected_ids = []
        for r in range(self.table.rowCount()):
            cell_w = self.table.cellWidget(r, 0)
            if cell_w:
                chk = cell_w.findChild(QCheckBox)
                if chk and chk.isChecked():
                    selected_ids.append(chk.property("item_id"))
        return selected_ids

    def get_selected_members_meta(self):
        selected = []
        for r in range(self.table.rowCount()):
            cell_w = self.table.cellWidget(r, 0)
            if cell_w:
                chk = cell_w.findChild(QCheckBox)
                if chk and chk.isChecked():
                    selected.append((chk.property("item_id"), chk.property("item_status") or "active"))
        return selected

    def _apply_bulk_archive_btn_style(self, mode: str, palette=None) -> None:
        explicit_palette = palette is not None
        if palette is None:
            try:
                from nemov.utils.theme_manager import ThemeManager
                palette = ThemeManager.get_current_palette()
            except Exception:
                palette = None
        is_dark = bool(getattr(palette, "is_dark", True)) if palette is not None else True

        if mode == "unarchive":
            bg = "#059669"
            hover_bg = "#047857"
        else:
            mode = "archive"
            bg = "#475569"
            hover_bg = "#334155"

        if is_dark:
            disabled_bg = "#4B5563"
            disabled_text = "#9CA3AF"
        else:
            disabled_bg = "#CBD5E1"
            disabled_text = "#64748B"

        self._bulk_archive_mode = mode
        if not hasattr(self, "btn_bulk_archive") or self.btn_bulk_archive is None:
            return

        style_key = (mode, is_dark)
        if explicit_palette or getattr(self, "_bulk_archive_style_key", None) != style_key:
            self._bulk_archive_style_key = style_key
            self.btn_bulk_archive.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg};
                    color: #FFFFFF;
                    font-weight: bold;
                    border: 1px solid {bg};
                    border-radius: 6px;
                    padding: 4px 10px;
                }}
                QPushButton:hover {{
                    background-color: {hover_bg};
                    border-color: {hover_bg};
                }}
                QPushButton:disabled {{
                    background-color: {disabled_bg};
                    border-color: {disabled_bg};
                    color: {disabled_text};
                }}
            """)

    def _update_bulk_archive_button(self) -> None:
        if not hasattr(self, "btn_bulk_archive"):
            return
        selected = self.get_selected_members_meta()
        count = len(selected)
        status_filter = self.combo_status.currentData()
        is_unarchive = (status_filter == "archived") or (
            count > 0 and all(st == "archived" for _, st in selected)
        )
        mode = "unarchive" if is_unarchive else "archive"

        if count > 0:
            fa_num = str(count).translate(_FA_DIGITS_TRANS)
            label = f"♻️ خروج از آرشیو ({fa_num})" if is_unarchive else f"📦 آرشیو انتخاب‌شده‌ها ({fa_num})"
            self.btn_bulk_archive.setText(label)
            self.btn_bulk_archive.setEnabled(True)
        else:
            label = "♻️ خروج از آرشیو" if is_unarchive else "📦 آرشیو انتخاب‌شده‌ها"
            self.btn_bulk_archive.setText(label)
            self.btn_bulk_archive.setEnabled(False)

        self._apply_bulk_archive_btn_style(mode)

    def _refresh_related_views(self) -> None:
        parent_win = self.window()
        if hasattr(parent_win, "view_dashboard") and hasattr(parent_win.view_dashboard, "refresh_dashboard"):
            parent_win.view_dashboard.refresh_dashboard()

    def bulk_toggle_archive_members(self):
        selected = self.get_selected_members_meta()
        if not selected:
            return

        count = len(selected)
        fa_count = str(count).translate(_FA_DIGITS_TRANS)
        status_filter = self.combo_status.currentData()
        is_unarchive = (status_filter == "archived") or all(st == "archived" for _, st in selected)

        if is_unarchive:
            title = "تایید خروج گروهی از آرشیو"
            body = (
                f"آیا از خروج {fa_count} ورزشکار انتخاب‌شده از آرشیو اطمینان دارید؟\n\n"
                "وضعیت فعال یا منقضی آن‌ها بر اساس تاریخ انقضا محاسبه می‌شود."
            )
        else:
            title = "تایید آرشیو گروهی اعضا"
            body = (
                f"آیا از انتقال {fa_count} ورزشکار انتخاب‌شده به آرشیو اطمینان دارید؟\n\n"
                "اطلاعات و سوابق آن‌ها حذف نمی‌شود و هر زمان قابل بازگردانی است."
            )

        reply = QMessageBox.question(
            self,
            title,
            body,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        errors = []
        for mid in [m_id for m_id, _ in selected]:
            try:
                if is_unarchive:
                    MemberService.unarchive_member(mid)
                else:
                    MemberService.archive_member(mid)
            except Exception as e:
                errors.append(str(e))

        if errors:
            action_label = "خروج از آرشیو" if is_unarchive else "آرشیو"
            QMessageBox.warning(
                self,
                "هشدار",
                f"برخی از عملیات‌های {action_label} با خطا مواجه شد:\n" + "\n".join(errors),
            )

        self.load_members()
        self._refresh_related_views()

    def _hide_rows_by_ids(self, ids):
        id_set = set(ids)
        for r in range(self.table.rowCount() - 1, -1, -1):
            cell_w = self.table.cellWidget(r, 0)
            if cell_w:
                chk = cell_w.findChild(QCheckBox)
                if chk and chk.property("item_id") in id_set:
                    self.table.hideRow(r)

    def bulk_delete_members(self):
        selected_ids = self.get_selected_member_ids()
        if not selected_ids:
            return

        count = len(selected_ids)
        fa_count = str(count).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))
        reply = QMessageBox.question(
            self, "تایید حذف گروهی اعضای باشگاه",
            f"آیا از حذف کامل پرونده {fa_count} ورزشکار انتخاب‌شده اطمینان دارید؟ تمام سوابق پزشکی و برنامه‌های آنان نیز پاک خواهد شد.\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._hide_rows_by_ids(selected_ids)

        def commit_delete(ids):
            for mid in ids:
                try:
                    MemberService.delete_member(mid)
                except Exception:
                    pass
            self.load_members()

        def undo_delete(ids):
            self.load_members()

        self.undo_banner.start_countdown(
            item_count=count,
            pending_items=selected_ids,
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label="ورزشکار"
        )

    def delete_member(self, member):
        reply = QMessageBox.question(
            self, "تایید حذف ورزشکار",
            f"آیا از حذف کامل پرونده ورزشکار «{member.full_name}» اطمینان دارید؟ تمام سوابق پزشکی و برنامه‌های وی نیز پاک خواهد شد.\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._hide_rows_by_ids([member.id])

        def commit_delete(ids):
            for mid in ids:
                try:
                    MemberService.delete_member(mid)
                except Exception as e:
                    QMessageBox.critical(self, "خطا", f"خطا در حذف ورزشکار: {str(e)}")
            self.load_members()

        def undo_delete(ids):
            self.load_members()

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[member.id],
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label=f"«{member.full_name}»"
        )

    def open_add_dialog(self):
        try:
            dialog = MemberFormDialog(self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.load_members()
                self._refresh_related_views()
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطایی رخ داد: {str(e)}")

    def open_edit_dialog(self, member):
        try:
            dialog = MemberFormDialog(self, member_data=member)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.load_members()
                self._refresh_related_views()
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطایی رخ داد: {str(e)}")

    def _style_avatar_placeholder(self, lbl_avatar: QLabel, palette) -> None:
        is_dark = bool(getattr(palette, "is_dark", True)) if palette else True
        gender_key = normalize_gender_key(lbl_avatar.property("avatar_gender") or "male")
        lbl_avatar.setText("")
        lbl_avatar.setStyleSheet("background: transparent; border: none;")
        lbl_avatar.setPixmap(get_gender_default_avatar(gender=gender_key, size=34, is_dark=is_dark))

    def _apply_member_cells_theme(self, palette) -> None:
        if not hasattr(self, "table") or not self.table:
            return
        name_col = palette.text_primary
        border_col = palette.primary
        for row in range(self.table.rowCount()):
            cell_w = self.table.cellWidget(row, 1)
            if not cell_w:
                continue
            lbl_name = cell_w.findChild(QLabel, "member_name_label")
            if lbl_name:
                lbl_name.setStyleSheet(f"color: {name_col}; font-size: 13px; font-weight: bold; background: transparent;")
            lbl_placeholder = cell_w.findChild(QLabel, "member_avatar_placeholder")
            if lbl_placeholder:
                self._style_avatar_placeholder(lbl_placeholder, palette)
            lbl_photo = cell_w.findChild(QLabel, "member_avatar_photo")
            if lbl_photo:
                photo_path = lbl_photo.property("avatar_photo_path")
                if photo_path and os.path.exists(photo_path):
                    _, circ_pix = get_cached_circular_avatar(
                        photo_path, size=34, border_color=border_col, border_width=2
                    )
                    if circ_pix is not None and not circ_pix.isNull():
                        lbl_photo.setPixmap(circ_pix)

    def _apply_bulk_delete_btn_style(self, palette=None) -> None:
        if palette is None:
            try:
                from nemov.utils.theme_manager import ThemeManager
                palette = ThemeManager.get_current_palette()
            except Exception:
                palette = None
        is_dark = bool(getattr(palette, "is_dark", True)) if palette is not None else True
        if is_dark:
            disabled_bg = "#4B5563"
            disabled_text = "#9CA3AF"
        else:
            disabled_bg = "#CBD5E1"
            disabled_text = "#64748B"
        if not hasattr(self, "btn_bulk_delete") or self.btn_bulk_delete is None:
            return
        self.btn_bulk_delete.setStyleSheet(f"""
            QPushButton {{
                background-color: #DC2626;
                color: #FFFFFF;
                font-weight: bold;
                border: 1px solid #DC2626;
                border-radius: 6px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{
                background-color: #B91C1C;
                border-color: #B91C1C;
            }}
            QPushButton:disabled {{
                background-color: {disabled_bg};
                border-color: {disabled_bg};
                color: {disabled_text};
            }}
        """)

    def _sync_action_buttons_geometry(self) -> None:
        """Aligns the 2x2 action buttons (top pair & bottom bulk pair) to identical width and 34px height."""
        buttons = [
            getattr(self, "btn_sync_server", None),
            getattr(self, "btn_add_member", None),
            getattr(self, "btn_bulk_archive", None),
            getattr(self, "btn_bulk_delete", None),
        ]
        buttons = [b for b in buttons if b is not None]
        if not buttons:
            return
        candidates = [
            "همگام‌سازی با سرور",
            "در حال همگام‌سازی...",
            "➕ ثبت ورزشکار جدید",
            "📦 آرشیو انتخاب‌شده‌ها (۹۹)",
            "♻️ خروج از آرشیو (۹۹)",
            "🗑️ حذف انتخاب‌شده‌ها (۹۹)",
        ]
        max_text_w = 0
        for b in buttons:
            fm = b.fontMetrics()
            for txt in candidates:
                max_text_w = max(max_text_w, fm.horizontalAdvance(txt))
        btn_w = max(172, max_text_w + 26)
        for b in buttons:
            b.setFixedSize(btn_w, 34)

    def _apply_sync_server_btn_style(self, palette=None) -> None:
        if not hasattr(self, "btn_sync_server") or self.btn_sync_server is None:
            return
        if palette is None:
            try:
                from nemov.utils.theme_manager import ThemeManager
                palette = ThemeManager.get_current_palette()
            except Exception:
                palette = None
        is_dark = bool(getattr(palette, "is_dark", True)) if palette is not None else True
        if is_dark:
            bg, fg, bd, hov_bg = "#1E293B", "#38BDF8", "#334155", "#334155"
            dis_bg, dis_fg = "#4B5563", "#9CA3AF"
        else:
            bg, fg, bd, hov_bg = "#EFF6FF", "#0369A1", "#BAE6FD", "#DBEAFE"
            dis_bg, dis_fg = "#CBD5E1", "#64748B"
        self.btn_sync_server.setStyleSheet(f"""
            QPushButton {{
                background-color: {bg};
                color: {fg};
                font-weight: bold;
                border: 1px solid {bd};
                border-radius: 6px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{
                background-color: {hov_bg};
                border-color: {bd};
            }}
            QPushButton:disabled {{
                background-color: {dis_bg};
                border-color: {dis_bg};
                color: {dis_fg};
            }}
        """)

    def sync_with_server(self) -> None:
        """Runs non-blocking bidirectional member & auto-SMS settings sync with cloud server."""
        worker = getattr(self, "_member_sync_worker", None)
        if worker is not None and worker.isRunning():
            return
        self.btn_sync_server.setEnabled(False)
        self.btn_sync_server.setText("در حال همگام‌سازی...")
        try:
            from nemov.services.member_cloud_sync_service import MemberCloudSyncWorker
            self._member_sync_worker = MemberCloudSyncWorker(mode="all", parent=self)
            self._member_sync_worker.finished_signal.connect(self._on_member_sync_finished)
            self._member_sync_worker.start()
        except Exception as e:
            self.btn_sync_server.setEnabled(True)
            self.btn_sync_server.setText("همگام‌سازی با سرور")
            QMessageBox.information(self, "همگام‌سازی با سرور", f"همگام‌سازی در حال حاضر انجام نشد:\n{e}")

    def _on_member_sync_finished(self, res: dict) -> None:
        try:
            self.btn_sync_server.setEnabled(True)
            self.btn_sync_server.setText("همگام‌سازی با سرور")
            self.load_members()
            self._refresh_related_views()
        except RuntimeError:
            return

        if not isinstance(res, dict):
            QMessageBox.information(self, "همگام‌سازی با سرور", "همگام‌سازی در حال حاضر انجام نشد.")
            return

        if res.get("success"):
            pulled_new = int(res.get("pulled_new") or 0)
            pulled_updated = int(res.get("pulled_updated") or 0)
            pulled_deleted = int(res.get("pulled_deleted") or 0)
            if pulled_new > 0:
                fa_new = str(pulled_new).translate(_FA_DIGITS_TRANS)
                parts = [f"{fa_new} ورزشکار جدید از ربات تلگرام به لیست اضافه شد."]
                if pulled_updated > 0:
                    fa_upd = str(pulled_updated).translate(_FA_DIGITS_TRANS)
                    parts.append(f"{fa_upd} پرونده به‌روزرسانی شد.")
                if pulled_deleted > 0:
                    fa_del = str(pulled_deleted).translate(_FA_DIGITS_TRANS)
                    parts.append(f"{fa_del} پرونده حذف‌شده همگام‌سازی شد.")
                msg = "همگام‌سازی با موفقیت انجام شد.\n" + "\n".join(parts)
            elif pulled_updated > 0 or pulled_deleted > 0:
                fa_upd = str(pulled_updated).translate(_FA_DIGITS_TRANS)
                fa_del = str(pulled_deleted).translate(_FA_DIGITS_TRANS)
                msg = (
                    "همگام‌سازی با موفقیت انجام شد.\n"
                    f"به‌روزرسانی‌شده: {fa_upd} مورد\n"
                    f"حذف‌شده: {fa_del} مورد"
                )
            else:
                msg = "همگام‌سازی با موفقیت انجام شد.\nاطلاعات اعضای باشگاه و تنظیمات پیامک خودکار با سرور به‌روز است."
            QMessageBox.information(self, "همگام‌سازی با سرور", msg)
        elif res.get("offline"):
            QMessageBox.information(
                self,
                "حالت آفلاین",
                "اتصال به سرور برقرار نشد.\nلطفاً اتصال اینترنت خود را بررسی کنید و دوباره تلاش نمایید.",
            )
        else:
            detail = str(res.get("detail") or "همگام‌سازی در حال حاضر انجام نشد.").strip()
            QMessageBox.information(self, "همگام‌سازی با سرور", detail)

    def _apply_theme_style(self) -> None:
        try:
            from nemov.utils.theme_manager import ThemeManager
            palette = ThemeManager.get_current_palette()
        except Exception:
            return
        self._apply_member_cells_theme(palette)
        self._apply_sync_server_btn_style(palette)
        self._apply_bulk_archive_btn_style(getattr(self, "_bulk_archive_mode", "archive"), palette)
        self._apply_bulk_delete_btn_style(palette)
        self._sync_action_buttons_geometry()

    def _on_theme_changed(self, theme_key: str):
        try:
            self._apply_theme_style()
        except RuntimeError:
            pass

