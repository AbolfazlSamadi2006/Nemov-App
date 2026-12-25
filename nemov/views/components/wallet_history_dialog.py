from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)


class _ColoredTextDelegate(QStyledItemDelegate):
    """Paints cell text explicitly with UserRole hex color so global QSS never overrides green/red."""

    def paint(self, painter, option, index):
        hex_color = index.data(Qt.ItemDataRole.UserRole)
        if not hex_color:
            super().paint(painter, option, index)
            return

        # Draw cell background / selection cleanly via style without item text
        opt_bg = option
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.save()
        if opt_bg.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(opt_bg.rect, opt_bg.palette.highlight())
        elif option.features & option.ViewItemFeature.Alternate:
            painter.fillRect(opt_bg.rect, opt_bg.palette.alternateBase())
        else:
            painter.fillRect(opt_bg.rect, opt_bg.palette.base())

        font = index.data(Qt.ItemDataRole.FontRole) or option.font
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(str(hex_color)))
        painter.drawText(opt_bg.rect, int(Qt.AlignmentFlag.AlignCenter), text)
        painter.restore()

from nemov.services.sms_service import SmsService
from nemov.utils.theme_manager import ThemeManager
from nemov.utils.ui_scaling import compute_responsive_size
from nemov.views.components.sms_recharge_dialog import _to_persian_num


class WalletHistoryWorker(QThread):
    finished_signal = pyqtSignal(dict)

    def __init__(self, limit: int = 50):
        super().__init__()
        self.limit = max(1, min(200, int(limit or 50)))

    def run(self):
        try:
            res = SmsService.get_wallet_transactions(limit=self.limit)
        except Exception as exc:
            res = {"success": False, "balance_toman": 0, "items": [], "detail": f"خطا در دریافت سوابق: {exc}"}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "items": []})


class WalletHistoryDialog(QDialog):
    """
    RTL Dark/Light themed dialog displaying the coach's wallet balance and
    financial transaction ledger (deposits, SMS purchases, admin adjustments).
    """

    wallet_balance_updated = pyqtSignal(int)

    def __init__(self, parent=None, current_balance: int = 0, auto_load: bool = True):
        super().__init__(parent)
        self.setWindowTitle("سوابق مالی کیف پول")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        try:
            self.current_balance = max(0, int(current_balance or 0))
        except (TypeError, ValueError):
            self.current_balance = 0

        self._items: List[Dict[str, Any]] = []
        self._worker: Optional[WalletHistoryWorker] = None

        dlg_w, dlg_h = compute_responsive_size(760, 520, widget=self, min_w=460, min_h=340)
        self.resize(dlg_w, dlg_h)
        self.setMinimumSize(min(460, dlg_w), min(340, dlg_h))

        self._build_ui()
        self._apply_theme()
        self._update_balance_display(self.current_balance)

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

        if auto_load:
            self.load_transactions()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # Header card with balance + Refresh + Top-up CTA
        self.header_card = QFrame()
        self.header_card.setObjectName("walletHistHeaderCard")
        hdr_lay = QHBoxLayout(self.header_card)
        hdr_lay.setContentsMargins(14, 10, 14, 10)
        hdr_lay.setSpacing(10)

        bal_col = QVBoxLayout()
        bal_col.setSpacing(2)
        self.lbl_title = QLabel("سوابق مالی کیف پول")
        self.lbl_balance_val = QLabel("")
        bal_col.addWidget(self.lbl_title)
        bal_col.addWidget(self.lbl_balance_val)
        hdr_lay.addLayout(bal_col, 1)

        self.btn_refresh = QPushButton("🔄 بازخوانی")
        self.btn_refresh.setFixedHeight(36)
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.clicked.connect(self.load_transactions)

        self.btn_topup = QPushButton("➕ شارژ کیف پول")
        self.btn_topup.setFixedHeight(36)
        self.btn_topup.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_topup.clicked.connect(self._on_topup_clicked)

        hdr_lay.addWidget(self.btn_refresh)
        hdr_lay.addWidget(self.btn_topup)
        root.addWidget(self.header_card)

        # Status / empty feedback line
        self.lbl_status = QLabel("")
        self.lbl_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_status.setVisible(False)
        root.addWidget(self.lbl_status)

        # 5-column transaction ledger table
        self.table_history = QTableWidget(0, 5)
        self.table_history.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._colored_delegate = _ColoredTextDelegate(self.table_history)
        self.table_history.setItemDelegateForColumn(2, self._colored_delegate)
        self.table_history.setItemDelegateForColumn(3, self._colored_delegate)
        self.table_history.setHorizontalHeaderLabels([
            "ردیف",
            "تاریخ و ساعت",
            "نوع",
            "مبلغ (تومان)",
            "توضیحات",
        ])
        self.table_history.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_history.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_history.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table_history.setAlternatingRowColors(True)
        self.table_history.verticalHeader().setVisible(False)
        self.table_history.verticalHeader().setDefaultSectionSize(38)

        hdr = self.table_history.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table_history, 1)

        # Close button row
        footer = QHBoxLayout()
        footer.addStretch()
        self.btn_close = QPushButton("بستن")
        self.btn_close.setFixedSize(110, 36)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.accept)
        footer.addWidget(self.btn_close)
        root.addLayout(footer)

    def _update_balance_display(self, balance_toman: int):
        try:
            bal = max(0, int(balance_toman or 0))
        except (TypeError, ValueError):
            bal = 0
        self.current_balance = bal
        self.lbl_balance_val.setText(f"موجودی فعلی: {_to_persian_num(bal)} تومان")

    def load_transactions(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("در حال دریافت...")
        self.lbl_status.setVisible(False)

        self._worker = WalletHistoryWorker(limit=50)
        self._worker.finished_signal.connect(self._on_transactions_loaded)
        self._worker.start()

    def _on_transactions_loaded(self, res: dict):
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("🔄 بازخوانی")

        if not res.get("success"):
            detail = str(res.get("detail") or "خطا در دریافت سوابق مالی کیف پول.")
            self.lbl_status.setText(detail)
            self.lbl_status.setVisible(True)
            return

        bal = res.get("balance_toman")
        items = res.get("items") or []
        self.populate_transactions(items, balance_toman=bal)
        if bal is not None:
            self.wallet_balance_updated.emit(self.current_balance)

    def populate_transactions(self, items: List[Dict[str, Any]], balance_toman: Optional[int] = None):
        """Populates the 5-column transaction table deterministically (used by loader & tests)."""
        if balance_toman is not None:
            self._update_balance_display(balance_toman)

        self._items = list(items or [])
        self.table_history.setRowCount(len(self._items))

        pal = ThemeManager.get_current_palette()
        _, e_fg, _, _ = ThemeManager.get_tone_colors("emerald", pal)
        _, r_fg, _, _ = ThemeManager.get_tone_colors("rose", pal)
        _, b_fg, _, _ = ThemeManager.get_tone_colors("blue", pal)

        if not self._items:
            self.lbl_status.setText("هنوز تراکنشی برای کیف پول شما ثبت نشده است.")
            self.lbl_status.setVisible(True)
            return
        self.lbl_status.setVisible(False)

        for row, tx in enumerate(self._items):
            tx_type = str(tx.get("tx_type") or "").lower()
            raw_amount = int(tx.get("amount_toman") or 0)
            abs_amount = abs(raw_amount)
            date_str = str(tx.get("paid_at_shamsi") or tx.get("created_at_shamsi") or "-")
            if date_str in ("", "None"):
                date_str = "-"

            desc = str(tx.get("description") or "").strip()
            if not desc:
                if tx_type == "deposit":
                    ref_id = str(tx.get("ref_id") or "-")
                    desc = f"شماره پیگیری: {ref_id}"
                elif tx_type == "withdraw":
                    sms_count = int(tx.get("sms_count") or 0)
                    desc = f"بابت خرید {_to_persian_num(sms_count)} بسته پیامکی"
                else:
                    desc = "تنظیم موجودی توسط مدیر"

            if tx_type == "deposit":
                type_label = "واریز"
                type_color = e_fg
                amount_text = f"+{_to_persian_num(abs_amount)}"
            elif tx_type == "withdraw":
                type_label = "برداشت"
                type_color = r_fg
                amount_text = f"−{_to_persian_num(abs_amount)}"
            elif raw_amount >= 0:
                type_label = "واریز"
                type_color = b_fg
                amount_text = f"+{_to_persian_num(abs_amount)}"
            else:
                type_label = "برداشت"
                type_color = r_fg
                amount_text = f"−{_to_persian_num(abs_amount)}"

            it_idx = QTableWidgetItem(_to_persian_num(row + 1, use_commas=False))
            it_idx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_idx.setForeground(QBrush(QColor(pal.text_primary)))

            it_date = QTableWidgetItem(date_str)
            it_date.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_date.setForeground(QBrush(QColor(pal.text_primary)))

            it_type = QTableWidgetItem(type_label)
            it_type.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_type.setForeground(QBrush(QColor(type_color)))
            it_type.setData(Qt.ItemDataRole.UserRole, type_color)
            f_bold = it_type.font()
            f_bold.setBold(True)
            it_type.setFont(f_bold)

            it_amt = QTableWidgetItem(amount_text)
            it_amt.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_amt.setForeground(QBrush(QColor(type_color)))
            it_amt.setData(Qt.ItemDataRole.UserRole, type_color)
            it_amt.setFont(f_bold)

            it_desc = QTableWidgetItem(desc)
            it_desc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_desc.setForeground(QBrush(QColor(pal.text_primary)))

            self.table_history.setItem(row, 0, it_idx)
            self.table_history.setItem(row, 1, it_date)
            self.table_history.setItem(row, 2, it_type)
            self.table_history.setItem(row, 3, it_amt)
            self.table_history.setItem(row, 4, it_desc)

    def _on_topup_clicked(self):
        from nemov.views.components.wallet_topup_dialog import WalletTopupDialog

        dlg = WalletTopupDialog(self, current_balance=self.current_balance)
        dlg.topup_completed.connect(self._on_topup_completed)
        dlg.exec()

    def _on_topup_completed(self, new_balance: int):
        self._update_balance_display(new_balance)
        self.wallet_balance_updated.emit(self.current_balance)
        self.load_transactions()

    # =========================================================================
    # Theming
    # =========================================================================

    def _on_theme_changed(self, _theme_key: str):
        self._apply_theme()
        if self._items:
            self.populate_transactions(self._items)

    def _apply_theme(self):
        pal = ThemeManager.get_current_palette()
        e_bg, e_fg, e_bd, _ = ThemeManager.get_tone_colors("emerald", pal)

        self.setStyleSheet(f"QDialog {{ background-color: {pal.bg_dialog}; color: {pal.text_primary}; }}")
        self.header_card.setStyleSheet(f"""
            QFrame#walletHistHeaderCard {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border};
                border-radius: 10px;
            }}
        """)
        self.lbl_title.setStyleSheet(
            f"font-size: 15px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
        )
        self.lbl_balance_val.setStyleSheet(
            f"font-size: 12px; font-weight: bold; color: {e_fg}; background: transparent; border: none;"
        )
        self.lbl_status.setStyleSheet(
            f"font-size: 12px; color: {pal.text_muted}; background: transparent; padding: 4px 0;"
        )

        sec_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 8px;
                padding: 0 14px;
                font-size: 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{ background-color: {pal.btn_sec_hover}; color: {pal.text_primary}; }}
            QPushButton:disabled {{
                background-color: {pal.bg_surface};
                color: {pal.text_muted};
                border: 1px solid {pal.border_light};
            }}
        """
        self.btn_refresh.setStyleSheet(sec_btn_qss)
        self.btn_close.setStyleSheet(sec_btn_qss)
        self.btn_topup.setStyleSheet(f"""
            QPushButton {{
                background-color: {e_bg};
                color: {e_fg};
                border: 1px solid {e_bd};
                border-radius: 8px;
                padding: 0 14px;
                font-size: 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{ background-color: #059669; color: #FFFFFF; border-color: #059669; }}
        """)

        alt_bg = pal.bg_surface if pal.is_dark else "#F8FAFC"
        self.table_history.setStyleSheet(f"""
            QTableWidget {{
                background-color: {pal.table_bg};
                alternate-background-color: {alt_bg};
                gridline-color: {pal.table_grid};
                border: 1px solid {pal.border};
                border-radius: 8px;
                font-size: 12px;
            }}
            QTableWidget::item {{ padding: 6px 8px; }}
            QTableWidget::item:selected {{
                background-color: {pal.table_item_selected};
            }}
            QHeaderView::section {{
                background-color: {pal.table_header_bg};
                color: {pal.table_header_text};
                border: none;
                border-bottom: 1px solid {pal.border_light};
                padding: 8px 6px;
                font-size: 12px;
                font-weight: bold;
            }}
        """)

    # =========================================================================
    # Cleanup Lifecycle
    # =========================================================================

    def _cleanup_resources(self):
        try:
            ThemeManager.theme_changed.disconnect(self._on_theme_changed)
        except Exception:
            pass
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(1500)

    def reject(self):
        self._cleanup_resources()
        super().reject()

    def closeEvent(self, event):
        self._cleanup_resources()
        super().closeEvent(event)
