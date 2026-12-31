from typing import Tuple

from PyQt6.QtCore import Qt, QEvent, QModelIndex, QPointF, QRect, QRectF, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QHelpEvent, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QStyleOptionViewItem,
    QStyledItemDelegate, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout,
    QWidget,
)

from nemov.services.nutrition_service import NutritionService
from nemov.views.components.table_delegates import CenteredCheckboxDelegate
from nemov.views.components.undo_delete_banner import UndoDeleteBanner
from nemov.views.food_library_dialog import FoodFormDialog


class FoodOperationsDelegate(QStyledItemDelegate):
    """Lightweight delegate painting Edit and Delete action buttons in FoodLibraryView column 9."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hover_row = -1
        self.hover_btn = 0  # 0: none, 1: edit, 2: delete

    def _get_button_rects(self, rect: QRect) -> Tuple[QRect, QRect]:
        total_w = 120
        start_x = rect.left() + max(0, (rect.width() - total_w) // 2)
        y = rect.top() + max(0, (rect.height() - 30) // 2)
        del_rect = QRect(start_x, y, 32, 30)
        edit_rect = QRect(start_x + 38, y, 82, 30)
        return edit_rect, del_rect

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex):
        super().paint(painter, option, index)
        food = index.data(Qt.ItemDataRole.UserRole)
        if not food:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        edit_rect, del_rect = self._get_button_rects(option.rect)
        r = index.row()

        # Edit button (right side in RTL cell)
        edit_font = QFont(option.font)
        edit_font.setPixelSize(11)
        edit_font.setBold(True)
        painter.setFont(edit_font)
        edit_bg = QColor("#B45309") if (self.hover_row == r and self.hover_btn == 1) else QColor("#D97706")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(edit_bg)
        painter.drawRoundedRect(edit_rect, 6, 6)

        # Crisp vector pencil icon + "ویرایش" centered inside edit_rect
        label = "ویرایش"
        fm = painter.fontMetrics()
        text_w = fm.horizontalAdvance(label)
        icon_w = 12
        gap = 5
        content_w = icon_w + gap + text_w
        content_x = edit_rect.left() + (edit_rect.width() - content_w) / 2.0
        # Text on left, pencil on right (RTL visual reading order)
        text_rect = QRectF(content_x, edit_rect.top(), text_w + 2, edit_rect.height())
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, label)

        px = content_x + text_w + gap
        py = edit_rect.top() + (edit_rect.height() - 12) / 2.0
        pen_icon = QPen(QColor("#FFFFFF"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen_icon)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(QPolygonF([
            QPointF(px + 2.0, py + 10.5),
            QPointF(px + 2.5, py + 7.5),
            QPointF(px + 8.5, py + 1.5),
            QPointF(px + 11.0, py + 4.0),
            QPointF(px + 5.0, py + 10.0),
        ]))
        painter.drawLine(QPointF(px + 7.2, py + 2.8), QPointF(px + 9.7, py + 5.3))

        # Delete button (left side in RTL cell)
        del_bg = QColor("#B71C1C") if (self.hover_row == r and self.hover_btn == 2) else QColor("#D32F2F")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(del_bg)
        painter.drawRoundedRect(del_rect, 6, 6)

        # Crisp vector trash icon centered inside del_rect
        tx = del_rect.left() + (del_rect.width() - 12) / 2.0
        ty = del_rect.top() + (del_rect.height() - 14) / 2.0
        painter.setPen(pen_icon)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        # Lid + handle
        painter.drawLine(QPointF(tx + 0.5, ty + 3.0), QPointF(tx + 11.5, ty + 3.0))
        painter.drawLine(QPointF(tx + 4.0, ty + 1.0), QPointF(tx + 8.0, ty + 1.0))
        painter.drawLine(QPointF(tx + 4.0, ty + 1.0), QPointF(tx + 3.5, ty + 3.0))
        painter.drawLine(QPointF(tx + 8.0, ty + 1.0), QPointF(tx + 8.5, ty + 3.0))
        # Bin body
        painter.drawPolygon(QPolygonF([
            QPointF(tx + 2.0, ty + 3.5),
            QPointF(tx + 10.0, ty + 3.5),
            QPointF(tx + 9.2, ty + 13.0),
            QPointF(tx + 2.8, ty + 13.0),
        ]))
        # Vertical slats
        painter.drawLine(QPointF(tx + 4.8, ty + 6.0), QPointF(tx + 4.8, ty + 10.8))
        painter.drawLine(QPointF(tx + 7.2, ty + 6.0), QPointF(tx + 7.2, ty + 10.8))

        painter.restore()

    def editorEvent(self, event: QEvent, model, option: QStyleOptionViewItem, index: QModelIndex) -> bool:
        food = index.data(Qt.ItemDataRole.UserRole)
        if not food:
            return False

        edit_rect, del_rect = self._get_button_rects(option.rect)
        pos = event.position().toPoint() if hasattr(event, "position") else None

        if event.type() == QEvent.Type.MouseMove and pos is not None:
            btn = 0
            if edit_rect.contains(pos):
                btn = 1
            elif del_rect.contains(pos):
                btn = 2

            r = index.row()
            if self.hover_row != r or self.hover_btn != btn:
                self.hover_row = r
                self.hover_btn = btn
                if option.widget:
                    option.widget.viewport().update()

            if option.widget:
                if btn != 0:
                    option.widget.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    option.widget.viewport().unsetCursor()
            return True

        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            if hasattr(event, "button") and event.button() == Qt.MouseButton.LeftButton and pos is not None:
                if edit_rect.contains(pos) or del_rect.contains(pos):
                    if event.type() == QEvent.Type.MouseButtonRelease:
                        parent_view = self.parent()
                        if edit_rect.contains(pos):
                            if hasattr(parent_view, "open_edit_dialog"):
                                parent_view.open_edit_dialog(food)
                        elif del_rect.contains(pos):
                            if hasattr(parent_view, "delete_food"):
                                parent_view.delete_food(food)
                    return True

        return super().editorEvent(event, model, option, index)

    def helpEvent(
        self,
        event: QHelpEvent,
        view: QAbstractItemView,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            _, del_rect = self._get_button_rects(option.rect)
            if del_rect.contains(event.pos()):
                QToolTip.showText(event.globalPos(), "حذف ماده غذایی", view)
                return True
            QToolTip.hideText()
        return super().helpEvent(event, view, option, index)


class FoodLibraryView(QWidget):
    back_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._foods_filter_cache = {}
        self._last_loaded_filter = None
        self._cached_foods_version = None
        self.init_ui()
        try:
            from nemov.utils.theme_manager import ThemeManager
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass
        self._apply_theme_style()

    def _on_theme_changed(self, _theme_key: str):
        self._apply_theme_style()
        if hasattr(self, "table"):
            self.table.viewport().update()

    def _apply_theme_style(self):
        try:
            from nemov.utils.theme_manager import ThemeManager
            palette = ThemeManager.get_current_palette()
            if hasattr(self, "btn_bulk_delete"):
                self.btn_bulk_delete.setStyleSheet(ThemeManager.get_bulk_delete_qss(palette))
        except Exception:
            pass

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(15)

        # Header Bar
        header = QHBoxLayout()
        btn_back = QPushButton("⬅️ بازگشت به صفحه قبل")
        btn_back.setObjectName("back_button")
        btn_back.clicked.connect(self.back_requested.emit)

        title = QLabel("🥗 بانک مواد غذایی و ارزش تغذیه‌ای")
        title.setObjectName("h1")

        btn_add = QPushButton("➕ افزودن ماده غذایی جدید")
        btn_add.setFixedHeight(36)
        btn_add.clicked.connect(self.open_add_dialog)

        header.addWidget(btn_back)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(btn_add)
        layout.addLayout(header)

        # Search & Filter Controls
        controls = QHBoxLayout()
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("جستجو در نام مواد غذایی")
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(180)
        self._search_timer.timeout.connect(self.load_foods)
        self.txt_search.textChanged.connect(self._search_timer.start)

        self.combo_cat = QComboBox()
        self.combo_cat.addItem("همه دسته‌بندی‌ها", "all")
        self.combo_cat.addItem("برنج و نان (کربوهیدرات)", "rice")
        self.combo_cat.addItem("گوشت و مرغ و ماهی (پروتئین)", "meat")
        self.combo_cat.addItem("حبوبات", "legumes")
        self.combo_cat.addItem("لبنیات", "dairy")
        self.combo_cat.addItem("میوه و سبزیجات", "fruits")
        self.combo_cat.addItem("مغزها و چربی‌های مفید", "nuts")
        self.combo_cat.addItem("مکمل‌های ورزشی", "supplements")
        self.combo_cat.addItem("چای و نوشیدنی", "beverages")
        self.combo_cat.currentIndexChanged.connect(lambda: self.load_foods())

        self.chk_select_all = QCheckBox("انتخاب همه")
        self.chk_select_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_select_all.toggled.connect(self.toggle_select_all)

        self.btn_bulk_delete = QPushButton("🗑️ حذف انتخاب‌شده‌ها")
        self.btn_bulk_delete.setFixedHeight(32)
        self.btn_bulk_delete.setEnabled(False)
        self.btn_bulk_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bulk_delete.clicked.connect(self.bulk_delete_foods)

        controls.addWidget(QLabel("جستجو:"))
        controls.addWidget(self.txt_search)
        controls.addWidget(QLabel("دسته‌بندی:"))
        controls.addWidget(self.combo_cat)
        controls.addSpacing(10)
        controls.addWidget(self.chk_select_all)
        controls.addWidget(self.btn_bulk_delete)
        layout.addLayout(controls)

        # Foods Table
        self.table = QTableWidget()
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels([
            "انتخاب", "ردیف", "نام ماده غذایی", "دسته‌بندی",
            "واحد اندازه‌گیری", "کالری (kcal)", "پروتئین (g)", "کربوهیدرات (g)", "چربی (g)", "عملیات"
        ])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(52)

        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(40)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 60)   # انتخاب
        self.table.setColumnWidth(1, 54)   # ردیف
        self.table.setColumnWidth(3, 120)  # دسته‌بندی
        self.table.setColumnWidth(4, 210)  # واحد اندازه‌گیری
        self.table.setColumnWidth(5, 95)   # کالری (kcal)
        self.table.setColumnWidth(6, 85)   # پروتئین (g)
        self.table.setColumnWidth(7, 105)  # کربوهیدرات (g)
        self.table.setColumnWidth(8, 85)   # چربی (g)
        self.table.setColumnWidth(9, 158)  # عملیات

        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._chk_delegate = CenteredCheckboxDelegate(self.table, on_toggled=self.on_row_checkbox_toggled)
        self._ops_delegate = FoodOperationsDelegate(self)
        self.table.setItemDelegateForColumn(0, self._chk_delegate)
        self.table.setItemDelegateForColumn(9, self._ops_delegate)
        self.table.setMouseTracking(True)
        self.table.viewport().setMouseTracking(True)

        layout.addWidget(self.table, 1)

        self.undo_banner = UndoDeleteBanner(self)
        layout.addWidget(self.undo_banner)

        self.load_foods()

    def reload_foods(self):
        self._foods_filter_cache.clear()
        self._last_loaded_filter = None
        self.load_foods(force=True)

    def load_foods(self, force: bool = False):
        if hasattr(self, "_search_timer") and self._search_timer.isActive():
            self._search_timer.stop()

        search_query = self.txt_search.text().strip()
        category = self.combo_cat.currentData()
        version = NutritionService._foods_version
        current_filter = (search_query, category, version)
        if not force and self._last_loaded_filter == current_filter:
            return

        if self._cached_foods_version != version:
            self._foods_filter_cache.clear()
            self._cached_foods_version = version

        self._last_loaded_filter = current_filter

        if not force and current_filter in self._foods_filter_cache:
            foods = self._foods_filter_cache[current_filter]
        else:
            foods = NutritionService.get_all_foods(category=category, search_query=search_query)
            self._foods_filter_cache[current_filter] = foods

        cat_map = {
            "rice": "برنج و نان", "meat": "پروتئین‌ها", "legumes": "حبوبات",
            "dairy": "لبنیات", "fruits": "میوه و سبزیجات", "nuts": "مغزها",
            "supplements": "مکمل‌ها", "beverages": "چای و نوشیدنی"
        }
        fa_trans = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

        self.chk_select_all.blockSignals(True)
        self.chk_select_all.setChecked(False)
        self.chk_select_all.blockSignals(False)
        self.btn_bulk_delete.setText("🗑️ حذف انتخاب‌شده‌ها")
        self.btn_bulk_delete.setEnabled(False)

        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(foods))
            chk_flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            for row, f in enumerate(foods):
                self.table.setRowHidden(row, False)

                # Column 0: Checkbox data item (rendered by CenteredCheckboxDelegate)
                it_chk = self.table.item(row, 0)
                if not it_chk:
                    it_chk = QTableWidgetItem("")
                    it_chk.setFlags(chk_flags)
                    self.table.setItem(row, 0, it_chk)
                else:
                    it_chk.setFlags(chk_flags)
                it_chk.setData(Qt.ItemDataRole.CheckStateRole, Qt.CheckState.Unchecked)
                it_chk.setData(Qt.ItemDataRole.UserRole, f.id)
                it_chk.setData(Qt.ItemDataRole.UserRole + 1, f.name_fa)

                # Column 1: Row number (Persian numerals, centered)
                fa_idx = str(row + 1).translate(fa_trans)
                it_idx = self.table.item(row, 1)
                if not it_idx:
                    it_idx = QTableWidgetItem("")
                    it_idx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.table.setItem(row, 1, it_idx)
                it_idx.setText(fa_idx)

                # Columns 2..8: Text cells (reusing QTableWidgetItem instances)
                row_values = (
                    f.name_fa or "",
                    cat_map.get(f.category, f.category or ""),
                    f.unit or "-",
                    f"{int(f.calories or 0)} kcal",
                    f"{int(f.protein_g or 0)}g",
                    f"{int(f.carbs_g or 0)}g",
                    f"{int(f.fat_g or 0)}g",
                )
                for col_offset, val in enumerate(row_values):
                    col = 2 + col_offset
                    it = self.table.item(row, col)
                    if not it:
                        it = QTableWidgetItem("")
                        self.table.setItem(row, col, it)
                    it.setText(val)

                # Column 9: Operations delegate data item
                it_ops = self.table.item(row, 9)
                if not it_ops:
                    it_ops = QTableWidgetItem("")
                    self.table.setItem(row, 9, it_ops)
                it_ops.setData(Qt.ItemDataRole.UserRole, f)
        finally:
            self.table.setUpdatesEnabled(True)

    def set_row_checked(self, row: int, checked: bool, emit: bool = True) -> None:
        it = self.table.item(row, 0)
        if not it:
            return
        new_state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        it.setData(Qt.ItemDataRole.CheckStateRole, new_state)
        if emit:
            if hasattr(self, "_chk_delegate"):
                self._chk_delegate.toggled.emit(row, bool(checked))
            self.on_row_checkbox_toggled()
        self.table.viewport().update()

    def is_row_checked(self, row: int) -> bool:
        it = self.table.item(row, 0)
        if not it:
            return False
        return it.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked

    def toggle_select_all(self, checked):
        new_state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it:
                it.setData(Qt.ItemDataRole.CheckStateRole, new_state)
        self.on_row_checkbox_toggled()
        self.table.viewport().update()

    def on_row_checkbox_toggled(self):
        count = len(self.get_selected_food_ids())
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

    def get_selected_food_ids(self):
        selected_ids = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked:
                selected_ids.append(it.data(Qt.ItemDataRole.UserRole))
        return selected_ids

    def bulk_delete_foods(self):
        selected_ids = self.get_selected_food_ids()
        if not selected_ids:
            return

        count = len(selected_ids)
        fa_count = str(count).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))
        reply = QMessageBox.question(
            self, "تایید حذف گروهی",
            f"آیا از حذف {fa_count} ماده غذایی انتخاب‌شده اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._hide_rows_by_ids(selected_ids)

        def commit_delete(ids):
            for fid in ids:
                NutritionService.delete_food(fid)
            self.reload_foods()

        def undo_delete(ids):
            self.reload_foods()
            QMessageBox.information(self, "بازگردانی", "مواد غذایی با موفقیت بازگردانده شدند.")

        self.undo_banner.start_countdown(count, selected_ids, commit_delete, undo_delete, "ماده غذایی")

    def _hide_rows_by_ids(self, ids_to_hide):
        ids_set = set(ids_to_hide)
        for r in range(self.table.rowCount() - 1, -1, -1):
            it = self.table.item(r, 0)
            if it and it.data(Qt.ItemDataRole.UserRole) in ids_set:
                it.setData(Qt.ItemDataRole.CheckStateRole, Qt.CheckState.Unchecked)
                self.table.hideRow(r)
        self.btn_bulk_delete.setText("🗑️ حذف انتخاب‌شده‌ها")
        self.btn_bulk_delete.setEnabled(False)
        self.chk_select_all.blockSignals(True)
        self.chk_select_all.setChecked(False)
        self.chk_select_all.blockSignals(False)

    def delete_food(self, food):
        reply = QMessageBox.question(
            self, "تایید حذف ماده غذایی",
            f"آیا از حذف ماده غذایی '{food.name_fa}' از بانک مطمئن هستید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._hide_rows_by_ids([food.id])

            def commit_single(ids):
                for fid in ids:
                    NutritionService.delete_food(fid)
                self.reload_foods()

            self.undo_banner.start_countdown(
                1, [food.id],
                on_commit=commit_single,
                on_undo=lambda ids: self.reload_foods(),
                item_label="ماده غذایی"
            )

    def open_add_dialog(self):
        dlg = FoodFormDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            NutritionService.create_food(data)
            self.reload_foods()
            QMessageBox.information(self, "موفقیت", "ماده غذایی جدید با موفقیت اضافه شد.")

    def open_edit_dialog(self, food):
        dlg = FoodFormDialog(self, food_data=food)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            NutritionService.update_food(food.id, data)
            self.reload_foods()
            QMessageBox.information(self, "موفقیت", "ماده غذایی با موفقیت ویرایش شد.")
