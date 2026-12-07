"""Gold-tier multi-version cloud backup history browser & restore dialog."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nemov.utils.theme_manager import ThemeManager

_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _fa_num(val) -> str:
    return str(val).translate(_PERSIAN_DIGITS)


class CloudHistoryDialog(QDialog):
    """Displays up to 10 versioned cloud database snapshots and lets Gold coaches restore any version."""

    restored_signal = pyqtSignal(int)

    def __init__(
        self,
        phone: str,
        server_url: str | None = None,
        items: list[dict] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.phone = (phone or "").strip()
        self.server_url = server_url
        self._injected_items = items
        self._items: list[dict] = []

        self.setWindowTitle("تاریخچه چندنسخه‌ای بکاپ ابری (پلن طلایی)")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(700, 450)
        self.setMinimumSize(580, 380)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self._init_ui()
        self._apply_theme_style()
        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

        self.load_history(initial=True)

    def _on_theme_changed(self, _theme_key: str) -> None:
        self._apply_theme_style()
        self._populate_table()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.header_card = QFrame()
        self.header_card.setObjectName("cloudHistHeader")
        hl = QVBoxLayout(self.header_card)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(4)

        self.lbl_title = QLabel("★ تاریخچه نسخه‌های پشتیبان ابری (مخصوص پلن طلایی)")
        self.lbl_desc = QLabel(
            "تا ۱۰ نسخه اخیر پایگاه‌داده شما همراه با تاریخ و نام دستگاه ذخیره می‌شود. "
            "می‌توانید در هر لحظه به هر یک از نسخه‌های قبلی بازگردید."
        )
        self.lbl_desc.setWordWrap(True)
        hl.addWidget(self.lbl_title)
        hl.addWidget(self.lbl_desc)
        root.addWidget(self.header_card)

        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        root.addWidget(self.lbl_status)

        self.table = QTableWidget(0, 5)
        self.table.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.table.setHorizontalHeaderLabels(
            ["شماره نسخه", "تاریخ و ساعت شمسی", "دستگاه ذخیره‌کننده", "حجم فایل", "بازگردانی"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(4, 130)
        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.btn_refresh = QPushButton("بروزرسانی لیست")
        self.btn_refresh.setFixedHeight(36)
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.clicked.connect(lambda: self.load_history(initial=False))

        self.btn_close = QPushButton("بستن")
        self.btn_close.setFixedHeight(36)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.reject)

        footer.addWidget(self.btn_refresh)
        footer.addStretch(1)
        footer.addWidget(self.btn_close)
        root.addLayout(footer)

    def _apply_theme_style(self) -> None:
        pal = ThemeManager.get_current_palette()
        self.setStyleSheet(
            f"QDialog {{ background-color: {pal.bg_dialog}; color: {pal.text_primary}; font-family: 'Vazirmatn', sans-serif; }}"
        )
        self.header_card.setStyleSheet(
            f"""
            QFrame#cloudHistHeader {{
                background-color: {pal.bg_card};
                border: 1.5px solid #FACC15;
                border-radius: 10px;
            }}
            """
        )
        self.lbl_title.setStyleSheet(
            f"color: {'#FACC15' if pal.is_dark else '#B45309'}; font-size: 14px; font-weight: bold; background: transparent;"
        )
        self.lbl_desc.setStyleSheet(
            f"color: {pal.text_secondary}; font-size: 11px; background: transparent;"
        )
        self.lbl_status.setStyleSheet(
            f"color: {pal.text_muted}; font-size: 11px; background: transparent;"
        )
        self.table.setStyleSheet(
            f"""
            QTableWidget {{
                background-color: {pal.bg_card};
                alternate-background-color: {pal.bg_surface};
                color: {pal.text_primary};
                border: 1px solid {pal.border};
                border-radius: 8px;
                gridline-color: {pal.border};
                font-size: 12px;
            }}
            QHeaderView::section {{
                background-color: {pal.bg_surface};
                color: {pal.text_primary};
                border: none;
                border-bottom: 1px solid {pal.border};
                padding: 8px 6px;
                font-weight: bold;
                font-size: 12px;
            }}
            """
        )
        sec_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 8px;
                font-weight: bold;
                font-size: 12px;
                padding: 0 16px;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
        """
        self.btn_refresh.setStyleSheet(sec_qss)
        self.btn_close.setStyleSheet(sec_qss)

    def load_history(self, initial: bool = False) -> None:
        if initial and self._injected_items is not None:
            self._items = list(self._injected_items)
            err = ""
            ok = True
        else:
            from nemov.services.cloud_sync_service import list_cloud_backup_history
            ok, items, err = list_cloud_backup_history(self.phone, server_url=self.server_url)
            self._items = items if ok else []

        if ok:
            cnt = _fa_num(len(self._items))
            self.lbl_status.setText(
                f"تعداد {cnt} نسخه در ابر نِمو موجود است." if self._items else "هنوز تاریخچه ابری ثبت نشده است."
            )
        else:
            self.lbl_status.setText(err or "خطا در دریافت تاریخچه ابری.")
        self._populate_table()

    def _populate_table(self) -> None:
        pal = ThemeManager.get_current_palette()
        self.table.clearSpans()
        self.table.setRowCount(0)

        if not self._items:
            self.table.setRowCount(1)
            empty = QTableWidgetItem("نسخه‌ای در تاریخچه ابری یافت نشد.")
            empty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setSpan(0, 0, 1, 5)
            self.table.setItem(0, 0, empty)
            self.table.setRowHeight(0, 56)
            return

        self.table.setRowCount(len(self._items))
        for row_idx, item in enumerate(self._items):
            rev = int(item.get("revision") or 0)
            shamsi = str(item.get("created_at_shamsi") or "-")
            device = str(item.get("device_name") or "کامپیوتر مربی") or "کامپیوتر مربی"
            size_mb = float(item.get("file_size_mb") or 0.0)

            it_rev = QTableWidgetItem(f"نسخه {_fa_num(rev)}")
            it_date = QTableWidgetItem(_fa_num(shamsi))
            it_dev = QTableWidgetItem(device)
            it_size = QTableWidgetItem(f"{size_mb:.2f} MB")

            for c_idx, it in enumerate((it_rev, it_date, it_dev, it_size)):
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row_idx, c_idx, it)

            host = QWidget()
            host.setStyleSheet("background: transparent;")
            hl = QHBoxLayout(host)
            hl.setContentsMargins(8, 4, 8, 4)
            hl.setAlignment(Qt.AlignmentFlag.AlignCenter)

            btn_rest = QPushButton("بازگردانی")
            btn_rest.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_rest.setFixedHeight(28)
            btn_rest.setMinimumWidth(94)
            btn_rest.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: #DC2626;
                    color: #FFFFFF;
                    border: none;
                    border-radius: 6px;
                    font-weight: bold;
                    font-size: 11px;
                    padding: 0 12px;
                }}
                QPushButton:hover {{
                    background-color: #B91C1C;
                }}
                QPushButton:disabled {{
                    background-color: {pal.bg_surface};
                    color: {pal.text_muted};
                }}
                """
            )
            btn_rest.clicked.connect(lambda _chk=False, r=rev: self._on_restore_clicked(r))
            hl.addWidget(btn_rest)
            self.table.setCellWidget(row_idx, 4, host)
            self.table.setRowHeight(row_idx, 44)

    def _on_restore_clicked(self, revision: int) -> None:
        ans = QMessageBox.question(
            self,
            "تایید بازگردانی نسخه ابری",
            f"آیا مطمئن هستید که می‌خواهید اطلاعات نرم‌افزار به «نسخه {_fa_num(revision)}» بازگردانده شود؟\n"
            "(قبل از جایگزینی، یک کپی ایمن محلی از وضعیت فعلی ذخیره می‌شود.)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        from nemov.services.cloud_sync_service import restore_cloud_backup_revision
        ok, msg = restore_cloud_backup_revision(self.phone, revision, server_url=self.server_url)
        if ok:
            QMessageBox.information(self, "بازگردانی موفق", msg)
            self.restored_signal.emit(revision)
            self.accept()
        else:
            QMessageBox.warning(self, "خطا در بازگردانی", msg)
