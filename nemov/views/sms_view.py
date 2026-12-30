import os
import re
import time
from datetime import datetime
from typing import Optional
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QComboBox,
    QLineEdit, QTextEdit, QTableWidget, QTableWidgetItem, QHeaderView, QFrame,
    QMessageBox, QTabWidget, QRadioButton, QButtonGroup, QCheckBox, QAbstractItemView,
    QProgressBar, QScrollArea, QDialog, QSizePolicy, QApplication, QCompleter, QMenu,
    QStyledItemDelegate, QStyle
)
from PyQt6.QtCore import (
    Qt, pyqtSignal, QThread, QTimer, QPoint, QRectF, QSize, QPropertyAnimation, QVariantAnimation, QEasingCurve
)
from PyQt6.QtGui import QColor, QBrush, QFont, QCursor, QIcon, QPainter, QPen, QPixmap

import config
from nemov.services.sms_service import SmsService, DEFAULT_SMS_TEMPLATES
from nemov.services.member_service import MemberService
from nemov.database.connection import SessionLocal
from nemov.models.database_models import Member, SystemSetting
from nemov.utils.jalali_date import get_today_shamsi, is_membership_active
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.telegram_assistant_dialog import (
    TelegramAssistantDialog,
    TelegramIconButton,
    make_refresh_icon,
)


class _TelegramStatusThread(QThread):
    finished_signal = pyqtSignal(dict)

    def __init__(self, phone: str):
        super().__init__()
        self.phone = phone

    def run(self):
        try:
            res = SmsService.get_telegram_connection_status(self.phone)
        except Exception:
            res = {"success": False, "connected": False}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "connected": False})


class SmsBalanceThread(QThread):
    finished_signal = pyqtSignal(dict)

    def run(self):
        res = SmsService.get_balance()
        self.finished_signal.emit(res)


class _SmoothWalletMenu(QMenu):
    """QMenu subclass with matching smooth fade-in and fade-out animations."""

    closing_started = pyqtSignal(bool)  # True when closed by clicking toggle button
    ANIM_DURATION_MS = 150

    def __init__(self, parent=None, toggle_button: Optional[QPushButton] = None):
        super().__init__(parent)
        self._toggle_button = toggle_button
        self._closing = False
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.finished.connect(self._on_fade_finished)

    def _on_fade_finished(self):
        if self._closing:
            self._closing = False
            super().hide()
            self.setWindowOpacity(1.0)

    def animated_popup(self, pos: QPoint):
        if self._fade_anim.state() == QPropertyAnimation.State.Running:
            self._fade_anim.stop()
        self._closing = False
        self.setWindowOpacity(0.0)
        self.popup(pos)
        self._fade_anim.setDuration(self.ANIM_DURATION_MS)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()

    def animated_close(self, by_toggle_button: bool = False):
        if self._closing or not self.isVisible():
            return
        self._closing = True
        self.closing_started.emit(by_toggle_button)
        start_val = max(0.0, min(1.0, float(self.windowOpacity())))
        if self._fade_anim.state() == QPropertyAnimation.State.Running:
            self._fade_anim.stop()
        self._fade_anim.setDuration(self.ANIM_DURATION_MS)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._fade_anim.setStartValue(start_val)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _is_on_toggle_button(self, global_pos: QPoint) -> bool:
        if self._toggle_button is None:
            return False
        try:
            local = self._toggle_button.mapFromGlobal(global_pos)
            return self._toggle_button.rect().contains(local)
        except Exception:
            return False

    def mousePressEvent(self, event):
        if not self.rect().contains(event.pos()):
            try:
                gpos = event.globalPosition().toPoint()
            except Exception:
                gpos = QCursor.pos()
            on_btn = self._is_on_toggle_button(gpos)
            self.animated_close(by_toggle_button=on_btn)
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.animated_close(by_toggle_button=False)
            event.accept()
            return
        super().keyPressEvent(event)


class WalletBalanceThread(QThread):
    finished_signal = pyqtSignal(dict)

    def run(self):
        res = SmsService.get_wallet_balance()
        self.finished_signal.emit(res)


class _SmsStatusBadgeDelegate(QStyledItemDelegate):
    """Paints crisp theme-aware rounded status pills (bypasses QSS item foreground override)."""

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Draw row background / selection state matching table QSS
        pal = ThemeManager.get_current_palette()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(pal.table_item_selected))

        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        code = str(index.data(Qt.ItemDataRole.UserRole) or "").strip().lower()

        if code in ("active", "sent", "ok"):
            bg, fg, bd, _ = ThemeManager.get_tone_colors("emerald", pal)
        elif code in ("expired", "failed", "error"):
            bg, fg, bd, _ = ThemeManager.get_tone_colors("rose", pal)
        elif code in ("simulated", "sandbox"):
            bg, fg, bd, _ = ThemeManager.get_tone_colors("blue", pal)
        else:  # archived / muted
            bg = "#1E293B" if pal.is_dark else "#F1F5F9"
            fg = "#94A3B8" if pal.is_dark else "#475569"
            bd = "#475569" if pal.is_dark else "#CBD5E1"

        font = painter.font()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)

        fm = painter.fontMetrics()
        pill_w = min(option.rect.width() - 12, max(64, fm.horizontalAdvance(text) + 20))
        pill_h = min(option.rect.height() - 10, 24)
        rx = option.rect.x() + (option.rect.width() - pill_w) / 2.0
        ry = option.rect.y() + (option.rect.height() - pill_h) / 2.0
        rect = QRectF(rx, ry, pill_w, pill_h)

        painter.setBrush(QColor(bg))
        painter.setPen(QPen(QColor(bd), 1))
        painter.drawRoundedRect(rect, 11, 11)

        painter.setPen(QColor(fg))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class _SmoothScrollTableWidget(QTableWidget):
    """QTableWidget with pixel-level smooth animated vertical wheel scrolling."""

    SCROLL_ANIM_MS = 140
    WHEEL_STEP_PX = 60

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._target_scroll = 0
        self._scroll_anim = QVariantAnimation(self)
        self._scroll_anim.setDuration(self.SCROLL_ANIM_MS)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll_anim.valueChanged.connect(self._on_scroll_anim_value)

    def _on_scroll_anim_value(self, value):
        try:
            sb = self.verticalScrollBar()
            if sb is not None:
                sb.setValue(int(round(value)))
        except RuntimeError:
            pass

    def stop_smooth_scroll(self):
        try:
            if self._scroll_anim.state() == QVariantAnimation.State.Running:
                self._scroll_anim.stop()
        except RuntimeError:
            pass

    def wheelEvent(self, event):
        try:
            sb = self.verticalScrollBar()
            if sb is None or sb.maximum() <= sb.minimum():
                super().wheelEvent(event)
                return

            pixel_y = event.pixelDelta().y()
            angle_y = event.angleDelta().y()
            if pixel_y == 0 and angle_y == 0:
                super().wheelEvent(event)
                return

            if pixel_y != 0:
                delta_px = -pixel_y
            else:
                delta_px = int(round((-angle_y / 120.0) * self.WHEEL_STEP_PX))

            current = sb.value()
            base = self._target_scroll if self._scroll_anim.state() == QVariantAnimation.State.Running else current
            target = max(sb.minimum(), min(sb.maximum(), base + delta_px))
            self._target_scroll = target

            self._scroll_anim.stop()
            self._scroll_anim.setStartValue(current)
            self._scroll_anim.setEndValue(target)
            self._scroll_anim.start()
            event.accept()
        except RuntimeError:
            event.ignore()

    def hideEvent(self, event):
        self.stop_smooth_scroll()
        super().hideEvent(event)


class SmsHistoryThread(QThread):
    finished_signal = pyqtSignal(list)

    def __init__(self, limit: int = 200, sync_cloud: bool = True):
        super().__init__()
        self.limit = limit
        self.sync_cloud = sync_cloud

    def run(self):
        try:
            if hasattr(SmsService, "get_unified_history"):
                logs = SmsService.get_unified_history(limit=self.limit, sync_cloud=self.sync_cloud)
            else:
                logs = SmsService.get_history()
        except Exception:
            logs = []
        self.finished_signal.emit(logs or [])


class SmsSendBatchThread(QThread):
    progress_signal = pyqtSignal(int, int, str) # current, total, member_name
    finished_signal = pyqtSignal(int, int, int) # success_count, fail_count, final_balance

    def __init__(self, recipients, template_id, parameters_builder, message_text, message_type, message_builder=None):
        super().__init__()
        self.recipients = recipients # list of dict: { phone, name, expire_shamsi }
        self.template_id = template_id
        self.parameters_builder = parameters_builder
        self.message_builder = message_builder
        self.message_text = message_text
        self.message_type = message_type

    def run(self):
        success_count = 0
        fail_count = 0
        rem_balance = 0
        total = len(self.recipients)

        for idx, rec in enumerate(self.recipients):
            p_phone = rec.get("phone", "")
            p_name = rec.get("name", "ورزشکار")
            params = self.parameters_builder(rec) if callable(self.parameters_builder) else []
            msg_body = (
                self.message_builder(rec)
                if callable(self.message_builder)
                else self.message_text.replace("#NAME#", p_name)
            )

            self.progress_signal.emit(idx + 1, total, p_name)
            ok, msg, rem = SmsService.send_single_sms(
                recipient_phone=p_phone,
                template_id=self.template_id,
                parameters=params,
                message_text=msg_body,
                member_name=p_name,
                message_type=self.message_type,
                member_id=rec.get("member_id"),
            )
            rem_balance = rem
            if ok:
                success_count += 1
            else:
                fail_count += 1
                if rem <= 0 and "اعتبار" in msg:
                    break # Stop when completely depleted

        self.finished_signal.emit(success_count, fail_count, rem_balance)


class RechargeInfoDialog(QDialog):
    """Modal dialog displaying instructions for recharging SMS balance via card-to-card."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("⚡ راهنمای خرید و شارژ بسته پیامک")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        from nemov.utils.ui_scaling import compute_responsive_size, create_transparent_scroll_area
        dlg_w, dlg_h = compute_responsive_size(580, 570, widget=self, min_w=360, min_h=340)
        self.setFixedSize(dlg_w, dlg_h)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(24, 16, 24, 16)
        outer_layout.setSpacing(10)

        content_widget = QWidget()
        layout = QVBoxLayout(content_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("💳 تعرفه بسته‌ها و اطلاعات واریز کارت‌به‌کارت")
        title.setObjectName("h2")
        layout.addWidget(title)

        desc = QLabel(
            "جهت شارژ اعتبار پیامک، مربی گرامی می‌تواند یکی از بسته‌های زیر را انتخاب و مبلغ آن را واریز نماید. "
            "مشخصات شما با اتصال اینترنت به صورت خودکار در سامانه ثبت می‌شود و پس از واریز فعال خواهد شد:"
        )
        desc.setWordWrap(True)
        desc.setObjectName("muted_text")
        layout.addWidget(desc)

        # Packages Card
        pkg_card = QFrame()
        pkg_card.setObjectName("card")
        pkg_layout = QVBoxLayout(pkg_card)
        pkg_layout.setContentsMargins(16, 12, 16, 12)
        pkg_layout.setSpacing(8)

        packages = [
            ("🥉 بسته برنزی: ۱۰۰ پیامک خدماتی", "۳۰,۰۰۰ تومان"),
            ("🥈 بسته نقره‌ای: ۲۵۰ پیامک خدماتی", "۷۵,۰۰۰ تومان"),
            ("🥇 بسته طلایی: ۵۰۰ پیامک خدماتی", "۱۵۰,۰۰۰ تومان"),
            ("💎 بسته الماس: ۱۰۰۰ پیامک خدماتی", "۳۰۰,۰۰۰ تومان"),
        ]
        pal = ThemeManager.get_current_palette()
        b_bg, b_fg, b_bd, _ = ThemeManager.get_tone_colors("blue", pal)
        e_bg, e_fg, e_bd, _ = ThemeManager.get_tone_colors("emerald", pal)
        a_bg, a_fg, a_bd, _ = ThemeManager.get_tone_colors("amber", pal)
        i_bg, i_fg, i_bd, _ = ThemeManager.get_tone_colors("indigo", pal)

        for title_txt, price_txt in packages:
            row = QHBoxLayout()
            lbl_title = QLabel(title_txt)
            lbl_title.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {pal.text_primary}; background: transparent;")
            lbl_price = QLabel(price_txt)
            lbl_price.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {e_fg}; background: transparent;")
            row.addWidget(lbl_title)
            row.addStretch()
            row.addWidget(lbl_price)
            pkg_layout.addLayout(row)

        layout.addWidget(pkg_card)

        # Bank & Contact Card with Copy Buttons
        bank_card = QFrame()
        bank_card.setObjectName("bankCard")
        bank_card.setStyleSheet(f"""
            QFrame#bankCard {{
                background-color: {pal.bg_card};
                border: 1px solid {b_bd};
                border-radius: 8px;
            }}
        """)
        bank_layout = QVBoxLayout(bank_card)
        bank_layout.setContentsMargins(16, 12, 16, 12)
        bank_layout.setSpacing(10)

        sec_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
        """

        # Card row
        card_row = QHBoxLayout()
        card_row.setSpacing(8)
        lbl_card_title = QLabel("💳 شماره کارت:")
        lbl_card_title.setStyleSheet(f"color: {b_fg}; font-size: 12px; font-weight: bold; background: transparent;")
        lbl_card_val = QLabel("6280 - 2313 - 2802 - 6199")
        lbl_card_val.setStyleSheet(f"color: {a_fg}; font-family: monospace; font-size: 14px; font-weight: bold; direction: ltr; background: transparent;")
        self.btn_copy_card = QPushButton("📋 کپی شماره کارت")
        self.btn_copy_card.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_card.setStyleSheet(sec_btn_qss)
        self.btn_copy_card.clicked.connect(lambda: self.copy_to_clipboard("6280231328026199", self.btn_copy_card, "📋 کپی شماره کارت"))
        card_row.addWidget(lbl_card_title)
        card_row.addWidget(lbl_card_val)
        card_row.addStretch()
        card_row.addWidget(self.btn_copy_card)
        bank_layout.addLayout(card_row)

        # Phone row
        phone_row = QHBoxLayout()
        phone_row.setSpacing(8)
        lbl_phone_title = QLabel("📞 تماس و پیامک:")
        lbl_phone_title.setStyleSheet(f"color: {b_fg}; font-size: 12px; font-weight: bold; background: transparent;")
        lbl_phone_val = QLabel("09336427711")
        lbl_phone_val.setStyleSheet(f"color: {e_fg}; font-family: monospace; font-size: 14px; font-weight: bold; direction: ltr; background: transparent;")
        self.btn_copy_phone = QPushButton("📋 کپی شماره تماس")
        self.btn_copy_phone.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_phone.setStyleSheet(sec_btn_qss)
        self.btn_copy_phone.clicked.connect(lambda: self.copy_to_clipboard("09336427711", self.btn_copy_phone, "📋 کپی شماره تماس"))
        phone_row.addWidget(lbl_phone_title)
        phone_row.addWidget(lbl_phone_val)
        phone_row.addStretch()
        phone_row.addWidget(self.btn_copy_phone)
        bank_layout.addLayout(phone_row)

        layout.addWidget(bank_card)

        # Contact Info & Notice
        contact_card = QFrame()
        contact_card.setObjectName("contactCard")
        contact_card.setStyleSheet(f"""
            QFrame#contactCard {{
                background-color: {pal.bg_surface};
                border: 1px solid {i_bd};
                border-radius: 8px;
            }}
        """)
        contact_layout = QVBoxLayout(contact_card)
        contact_layout.setContentsMargins(14, 10, 14, 10)
        contact_layout.setSpacing(6)
        phone = SmsService.get_trainer_phone() or "شماره ثبت‌نشده"
        name = SmsService.get_trainer_name()
        lbl_acc = QLabel(f"📱 شناسه شما در سامانه پیامکی: {phone} ({name})")
        lbl_acc.setStyleSheet(f"color: {i_fg}; font-weight: bold; background: transparent; border: none; font-size: 12px;")
        lbl_notice = QLabel("⚡ پس از واریز، تصویر فیش را ارسال فرمایید یا جهت شارژ سریع‌تر با پیامک یا تماس اطلاع دهید.")
        lbl_notice.setStyleSheet(f"color: {a_fg}; font-weight: bold; background: transparent; border: none; font-size: 12px;")
        lbl_notice.setWordWrap(True)
        contact_layout.addWidget(lbl_acc)
        contact_layout.addWidget(lbl_notice)
        layout.addWidget(contact_card)

        layout.addStretch()

        scroll_area = create_transparent_scroll_area(content_widget, "recharge_info")
        outer_layout.addWidget(scroll_area, 1)

        btn_close = QPushButton("متوجه شدم")
        btn_close.setObjectName("primary_button")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        outer_layout.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignCenter)

    def copy_to_clipboard(self, text: str, btn: QPushButton, original_text: str):
        clipboard = QApplication.clipboard()
        if clipboard:
            clipboard.setText(text)
        btn.setText("کپی شد! ✅")
        e_bg, e_fg, e_bd, _ = ThemeManager.get_tone_colors("emerald")
        btn.setStyleSheet(f"background-color: {e_bg}; color: {e_fg}; border: 1px solid {e_bd}; border-radius: 6px; padding: 4px 10px; font-size: 11px; font-weight: bold;")
        QTimer.singleShot(2000, lambda: self.reset_copy_btn(btn, original_text))

    def reset_copy_btn(self, btn: QPushButton, original_text: str):
        btn.setText(original_text)
        pal = ThemeManager.get_current_palette()
        btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
        """)


class SmsView(QWidget):
    """
    Main SMS Center view providing wallet balance, broadcast notices,
    holiday announcements, template preview, and automated rules.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self._balance_data = {"remaining": 0, "status": "unknown"}
        self._balance_state = "loading"
        self._wallet_balance_toman = 0
        self._wallet_loaded = False
        self._wallet_menu_open = False
        self._wallet_menu_closed_at = 0.0
        self._wallet_menu_closed_by_btn = False
        self._wallet_menu: Optional[QMenu] = None
        self._all_members = []
        self._selected_member_ids = set()
        self._chip_buttons = []
        self._syncing_member_filter = False

        self.init_ui()
        self._apply_theme_style()
        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass
        self.load_members()
        self.refresh_balance()
        self.load_auto_settings()

    def _on_theme_changed(self, _theme_key: str):
        try:
            self._apply_theme_style()
            self._refresh_member_status_colors()
        except RuntimeError:
            pass

    def closeEvent(self, event):
        try:
            ThemeManager.theme_changed.disconnect(self._on_theme_changed)
        except (RuntimeError, TypeError):
            pass
        tg_thr = getattr(self, "_tg_status_thread", None)
        if tg_thr is not None:
            try:
                tg_thr.finished_signal.disconnect(self._on_tg_status_received)
            except (RuntimeError, TypeError):
                pass
        for w_attr in ("_auto_settings_pull_worker", "_auto_settings_push_worker"):
            w = getattr(self, w_attr, None)
            if w is not None:
                try:
                    w.finished_signal.disconnect(self._on_auto_settings_cloud_synced)
                except (RuntimeError, TypeError):
                    pass
        for tbl_attr in ("table_members", "table_history"):
            tbl = getattr(self, tbl_attr, None)
            if tbl is not None and hasattr(tbl, "stop_smooth_scroll"):
                tbl.stop_smooth_scroll()
        super().closeEvent(event)

    def _apply_balance_card_style(self, pal=None):
        if pal is None:
            pal = ThemeManager.get_current_palette()
        state = getattr(self, "_balance_state", "loading")

        if state == "positive":
            bg, fg, bd, _ = ThemeManager.get_tone_colors("emerald", pal)
            cap_col = fg
            self.card_balance.setStyleSheet(f"QFrame#cardBalance {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 9px; }}")
            self.lbl_balance_val.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {fg}; background: transparent; border: none;")
        elif state == "zero_wait":
            bg, fg, bd, _ = ThemeManager.get_tone_colors("amber", pal)
            cap_col = fg
            self.card_balance.setStyleSheet(f"QFrame#cardBalance {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 9px; }}")
            self.lbl_balance_val.setStyleSheet(f"font-size: 12px; font-weight: bold; color: {fg}; background: transparent; border: none;")
        elif state == "zero_expired":
            bg, fg, bd, _ = ThemeManager.get_tone_colors("rose", pal)
            cap_col = fg
            self.card_balance.setStyleSheet(f"QFrame#cardBalance {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 9px; }}")
            self.lbl_balance_val.setStyleSheet(f"font-size: 12px; font-weight: bold; color: {fg}; background: transparent; border: none;")
        elif state == "offline":
            cap_col = pal.text_muted
            self.card_balance.setStyleSheet(f"QFrame#cardBalance {{ background-color: {pal.bg_surface}; border: 1px solid {pal.border_light}; border-radius: 9px; }}")
            self.lbl_balance_val.setStyleSheet(f"font-size: 12px; color: {pal.text_muted}; background: transparent; border: none;")
        else:
            _, b_fg, _, _ = ThemeManager.get_tone_colors("blue", pal)
            cap_col = b_fg
            self.card_balance.setStyleSheet(f"QFrame#cardBalance {{ background-color: {pal.bg_surface}; border: 1px solid {pal.border_light}; border-radius: 9px; }}")
            self.lbl_balance_val.setStyleSheet(f"font-size: 12px; font-weight: bold; color: {b_fg}; background: transparent; border: none;")

        if hasattr(self, "lbl_b_caption"):
            self.lbl_b_caption.setStyleSheet(f"font-size: 12px; font-weight: 500; color: {cap_col}; background: transparent; border: none;")

    def _apply_theme_style(self):
        pal = ThemeManager.get_current_palette()
        sec_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 6px;
                padding: 6px 14px;
                font-size: 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
            QPushButton:disabled {{
                background-color: {pal.bg_surface};
                color: {pal.text_muted};
                border: 1px solid {pal.border_light};
            }}
        """
        refresh_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 8px;
                padding: 0px 14px;
                font-size: 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
            QPushButton:disabled {{
                background-color: {pal.bg_surface};
                color: {pal.text_muted};
                border: 1px solid {pal.border_light};
            }}
        """
        if hasattr(self, "card_balance"):
            self._apply_balance_card_style(pal)
        if hasattr(self, "btn_wallet"):
            a_bg, a_fg, a_bd, _ = ThemeManager.get_tone_colors("amber", pal)
            self.btn_wallet.setStyleSheet(f"""
                QPushButton {{
                    background-color: {a_bg};
                    color: {a_fg};
                    border: 1px solid {a_bd};
                    border-radius: 8px;
                    padding: 0px 12px;
                    font-size: 12px;
                    font-weight: bold;
                }}
                QPushButton:hover {{
                    background-color: {pal.btn_sec_hover};
                    color: {pal.text_primary};
                    border-color: {a_bd};
                }}
            """)
            self._update_wallet_button_text()
        if hasattr(self, "btn_refresh_bal"):
            self.btn_refresh_bal.setStyleSheet(f"""
                QPushButton {{
                    background-color: {pal.btn_sec_bg};
                    color: {pal.btn_sec_text};
                    border: 1px solid {pal.btn_sec_border};
                    border-radius: 9px;
                    padding: 0px;
                }}
                QPushButton:hover {{
                    background-color: {pal.btn_sec_hover};
                    border-color: {pal.input_focus_border};
                }}
                QPushButton:disabled {{
                    background-color: {pal.bg_surface};
                    border: 1px solid {pal.border_light};
                }}
            """)
            self.btn_refresh_bal.setIcon(make_refresh_icon(pal.btn_sec_text, 18))
            self.btn_refresh_bal.setIconSize(QSize(18, 18))
        if hasattr(self, "btn_telegram_bot"):
            self.btn_telegram_bot.apply_theme(pal)
        if hasattr(self, "btn_refresh_history"):
            self.btn_refresh_history.setStyleSheet(sec_btn_qss)
        if hasattr(self, "btn_run_check_now"):
            self.btn_run_check_now.setStyleSheet(f"""
                QPushButton {{
                    background-color: {pal.btn_sec_bg};
                    color: {pal.btn_sec_text};
                    border: 1px solid {pal.btn_sec_border};
                    border-radius: 6px;
                    padding: 10px 18px;
                    font-size: 12px;
                    font-weight: bold;
                }}
                QPushButton:hover {{
                    background-color: {pal.btn_sec_hover};
                    color: {pal.text_primary};
                }}
            """)

        # Tab 1: Broadcast
        for attr in ("lbl_tpl", "lbl_recip", "lbl_phone_title"):
            lbl = getattr(self, attr, None)
            if lbl is not None:
                lbl.setStyleSheet(f"font-weight: bold; font-size: 13px; color: {pal.text_primary};")

        combo_bold_qss = f"""
            QComboBox {{
                background-color: {pal.input_bg};
                border: 1px solid {pal.input_border};
                border-radius: 6px;
                color: {pal.text_primary};
                padding: 8px 12px;
                font-size: 13px;
                font-weight: bold;
            }}
            QComboBox:hover {{
                border-color: {pal.input_focus_border};
            }}
        """
        if hasattr(self, "combo_templates"):
            self.combo_templates.setStyleSheet(combo_bold_qss)

        if hasattr(self, "dynamic_frame"):
            self.dynamic_frame.setStyleSheet(f"""
                QFrame#sms_dynamic_card {{
                    background-color: {pal.bg_base};
                    border: 1px solid {pal.border};
                    border-radius: 8px;
                }}
            """)
        chip_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 11px;
                padding: 3px 9px;
                font-size: 11px;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
                border-color: {pal.primary};
            }}
        """
        for cb in getattr(self, "_chip_buttons", []):
            cb.setStyleSheet(chip_btn_qss)

        for attr in ("lbl_dyn_date", "lbl_dyn_reason", "lbl_h_days", "lbl_h_note", "lbl_tui_date"):
            lbl = getattr(self, attr, None)
            if lbl is not None:
                lbl.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {pal.text_secondary}; background: transparent;")
        for attr in ("lbl_hol_chips", "lbl_hc", "lbl_tui_hint"):
            lbl = getattr(self, attr, None)
            if lbl is not None:
                lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_muted}; background: transparent;")
        if hasattr(self, "lbl_personal_info"):
            self.lbl_personal_info.setStyleSheet(f"font-size: 12px; color: {pal.text_secondary}; line-height: 1.5; background: transparent;")
        if hasattr(self, "lbl_h_women"):
            w_col = "#F472B6" if pal.is_dark else "#BE185D"
            self.lbl_h_women.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {w_col}; background: transparent;")
        if hasattr(self, "lbl_h_men"):
            m_col = "#60A5FA" if pal.is_dark else "#1D4ED8"
            self.lbl_h_men.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {m_col}; background: transparent;")

        hours_combo_qss = f"""
            QComboBox {{
                background-color: {pal.input_bg};
                border: 1px solid {pal.input_border};
                border-radius: 6px;
                color: {pal.text_primary};
                padding: 5px 8px;
                font-size: 12px;
            }}
        """
        for attr in ("combo_hours_days", "combo_hours_women", "combo_hours_men"):
            c = getattr(self, attr, None)
            if c is not None:
                c.setStyleSheet(hours_combo_qss)

        if hasattr(self, "lbl_selection_summary"):
            a_bg, a_fg, a_bd, _ = ThemeManager.get_tone_colors("amber", pal)
            self.lbl_selection_summary.setStyleSheet(f"""
                QLabel {{
                    font-size: 12px;
                    font-weight: bold;
                    color: {a_fg};
                    background-color: {a_bg};
                    border: 1px solid {a_bd};
                    border-radius: 9px;
                    padding: 1px 8px;
                }}
            """)
        if hasattr(self, "combo_member_filter"):
            self.combo_member_filter.setStyleSheet(f"""
                QComboBox {{
                    background-color: {pal.input_bg};
                    border: 1px solid {pal.input_border};
                    border-radius: 6px;
                    color: {pal.text_primary};
                    padding: 4px 10px;
                    font-size: 12px;
                    font-weight: bold;
                    min-width: 138px;
                    min-height: 28px;
                }}
                QComboBox:hover {{
                    border-color: {pal.input_focus_border};
                }}
                QComboBox QAbstractItemView {{
                    background-color: {pal.bg_card};
                    color: {pal.text_primary};
                    border: 1px solid {pal.border_light};
                    selection-background-color: {pal.primary};
                    selection-color: {pal.text_on_primary};
                    outline: none;
                }}
            """)
        if hasattr(self, "btn_deselect_all"):
            r_bg, r_fg, r_bd, r_hv = ThemeManager.get_tone_colors("rose", pal)
            self.btn_deselect_all.setStyleSheet(f"""
                QPushButton {{
                    background-color: {r_bg};
                    color: {r_fg};
                    border: 1px solid {r_bd};
                    border-radius: 6px;
                    padding: 5px 14px;
                    font-size: 11px;
                    font-weight: bold;
                }}
                QPushButton:hover {{
                    background-color: {r_hv};
                    color: #FFFFFF;
                    border-color: {r_hv};
                }}
                QPushButton:pressed {{
                    background-color: {r_bd};
                    color: #FFFFFF;
                }}
            """)
        if hasattr(self, "input_search_member"):
            self.input_search_member.setStyleSheet(
                f"background-color: {pal.input_bg}; border: 1px solid {pal.input_border}; "
                f"border-radius: 6px; padding: 6px 12px; color: {pal.text_primary}; font-size: 12px;"
            )

        # Smartphone preview: keep sleek bezel, adapt inner screen & SMS bubble to Light/Dark
        if hasattr(self, "phone_mockup"):
            screen_bg = "#0A0A0C" if pal.is_dark else "#F8FAFC"
            bezel_bd = "#27272A" if pal.is_dark else "#334155"
            bar_col = "#3F3F46" if pal.is_dark else "#94A3B8"
            hdr_col = "#9CA3AF" if pal.is_dark else "#475569"
            bubble_bg = "#1E293B" if pal.is_dark else "#E2E8F0"
            bubble_bd = "#334155" if pal.is_dark else "#CBD5E1"
            msg_col = "#F1F5F9" if pal.is_dark else "#0F172A"
            time_col = "#64748B"

            self.phone_mockup.setStyleSheet(f"""
                QFrame#smsPhoneMockup {{
                    background-color: {screen_bg};
                    border: 3px solid {bezel_bd};
                    border-radius: 28px;
                    padding: 6px;
                }}
            """)
            if hasattr(self, "phone_notch"):
                self.phone_notch.setStyleSheet(f"background-color: {bar_col}; border-radius: 2px; border: none;")
            if hasattr(self, "phone_hdr"):
                self.phone_hdr.setStyleSheet(f"font-size: 11px; color: {hdr_col}; margin-bottom: 2px; background: transparent; border: none;")
            if hasattr(self, "chat_bubble"):
                self.chat_bubble.setStyleSheet(f"""
                    QFrame#smsChatBubble {{
                        background-color: {bubble_bg};
                        border: 1px solid {bubble_bd};
                        border-radius: 12px;
                        padding: 4px;
                    }}
                """)
            if hasattr(self, "lbl_preview_msg"):
                self.lbl_preview_msg.setStyleSheet(f"font-size: 12px; color: {msg_col}; line-height: 1.5; background: transparent; border: none;")
            if hasattr(self, "lbl_preview_time"):
                self.lbl_preview_time.setStyleSheet(f"font-size: 10px; color: {time_col}; background: transparent; border: none;")
            if hasattr(self, "phone_home_bar"):
                self.phone_home_bar.setStyleSheet(f"background-color: {bar_col}; border-radius: 1px; border: none;")

        if hasattr(self, "progress_bar"):
            self.progress_bar.setStyleSheet(f"""
                QProgressBar {{
                    background-color: {pal.border};
                    border-radius: 4px;
                    height: 8px;
                    text-align: center;
                }}
                QProgressBar::chunk {{
                    background-color: #10B981;
                    border-radius: 4px;
                }}
            """)

        # Tab 2: Automated SMS
        if hasattr(self, "lbl_auto_head"):
            self.lbl_auto_head.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {pal.text_primary};")
        if hasattr(self, "lbl_auto_desc"):
            self.lbl_auto_desc.setStyleSheet(f"font-size: 12px; color: {pal.text_secondary}; line-height: 1.6;")
        if hasattr(self, "card_cloud_schedule"):
            _, c_fg, c_bd, _ = ThemeManager.get_tone_colors("blue", pal)
            card_bg = "#132033" if pal.is_dark else "#F8FBFF"
            self.card_cloud_schedule.setStyleSheet(f"""
                QFrame#cardCloudSchedule {{
                    background-color: {card_bg};
                    border: 1px solid {c_bd};
                    border-radius: 10px;
                }}
            """)
            if hasattr(self, "lbl_cloud_schedule_title"):
                self.lbl_cloud_schedule_title.setStyleSheet(
                    f"font-size: 14px; font-weight: bold; color: {c_fg}; background: transparent; border: none;"
                )
            if hasattr(self, "lbl_send_hour"):
                self.lbl_send_hour.setStyleSheet(
                    f"font-size: 12px; color: {pal.text_secondary}; font-weight: bold; background: transparent; border: none;"
                )
            if hasattr(self, "lbl_cloud_sync_note"):
                self.lbl_cloud_sync_note.setStyleSheet(
                    f"font-size: 12px; color: {pal.text_muted}; background: transparent; border: none;"
                )
            if hasattr(self, "combo_send_hour"):
                self.combo_send_hour.setStyleSheet(f"""
                    QComboBox {{
                        background-color: {pal.input_bg};
                        color: {pal.text_primary};
                        border: 1px solid {pal.input_border};
                        border-radius: 6px;
                        padding: 5px 30px 5px 12px;
                        font-size: 12px;
                        font-weight: bold;
                        min-height: 32px;
                        min-width: 170px;
                    }}
                    QComboBox:hover {{
                        border-color: {pal.input_focus_border};
                    }}
                """)
            self._apply_cloud_sync_pill_style(pal)
        card_qss = f"""
            QFrame {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border};
                border-radius: 10px;
            }}
        """
        for card in getattr(self, "_auto_cards", []):
            card.setStyleSheet(card_qss)
        tpl_box_qss = f"""
            QFrame {{
                background-color: {pal.bg_surface};
                border: 1px solid {pal.border_light};
                border-radius: 6px;
            }}
        """
        for tb in getattr(self, "_auto_tpl_boxes", []):
            tb.setStyleSheet(tpl_box_qss)
        chk_qss = f"""
            QCheckBox {{
                font-size: 13px;
                font-weight: bold;
                color: {pal.text_primary};
                background: transparent;
                border: none;
                spacing: 10px;
                min-height: 28px;
            }}
            QCheckBox::indicator {{
                width: 18px;
                height: 18px;
            }}
        """
        for chk in (
            getattr(self, "chk_auto_welcome", None),
            getattr(self, "chk_auto_birthday", None),
            getattr(self, "chk_auto_tuition", None),
        ):
            if chk is not None:
                chk.setStyleSheet(chk_qss)

        _, b_fg, _, _ = ThemeManager.get_tone_colors("blue", pal)
        _, pu_fg, _, _ = ThemeManager.get_tone_colors("purple", pal)
        _, am_fg, _, _ = ThemeManager.get_tone_colors("amber", pal)
        if hasattr(self, "lbl_wel_title"):
            self.lbl_wel_title.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {b_fg}; background: transparent; border: none;")
        if hasattr(self, "lbl_bday_title"):
            self.lbl_bday_title.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {pu_fg}; background: transparent; border: none;")
        if hasattr(self, "lbl_tui_title"):
            self.lbl_tui_title.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {am_fg}; background: transparent; border: none;")
        if hasattr(self, "lbl_tuition_days"):
            self.lbl_tuition_days.setStyleSheet(f"font-size: 12px; color: {pal.text_secondary}; font-weight: bold; background: transparent; border: none;")
        if hasattr(self, "combo_tuition_days"):
            self.combo_tuition_days.setStyleSheet(f"""
                QComboBox {{
                    background-color: {pal.input_bg};
                    color: {pal.text_primary};
                    border: 1px solid {pal.input_border};
                    border-radius: 6px;
                    padding: 5px 30px 5px 12px;
                    font-size: 12px;
                    font-weight: bold;
                    min-height: 32px;
                    min-width: 170px;
                }}
                QComboBox:hover {{
                    border-color: {pal.input_focus_border};
                }}
            """)
        for lbl in getattr(self, "_auto_tag_labels", []):
            lbl.setStyleSheet(f"font-size: 11px; font-weight: bold; color: {pal.text_muted}; background: transparent; border: none;")
        for lbl in getattr(self, "_auto_tpl_labels", []):
            lbl.setStyleSheet(f"font-size: 12px; color: {pal.text_primary}; line-height: 1.5; background: transparent; border: none;")

        # Tab 3: History
        if hasattr(self, "lbl_h_title"):
            self.lbl_h_title.setStyleSheet(f"font-size: 15px; font-weight: bold; color: {pal.text_primary};")

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_branding()
        QTimer.singleShot(0, self._adjust_responsive_phone_size)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adjust_responsive_phone_size()
        QTimer.singleShot(0, self._adjust_responsive_phone_size)

    def _adjust_responsive_phone_size(self):
        if not hasattr(self, "phone_mockup"):
            return
        vp = self.tab_broadcast.viewport() if hasattr(self, "tab_broadcast") else None
        avail_h = vp.height() if (vp and vp.height() > 100) else max(320, self.height() - 150)
        progress_vis = hasattr(self, "progress_bar") and self.progress_bar.isVisible()
        # Account for container top/bottom margins (8px), lbl_phone_title (22px),
        # vertical spacing (12px), send button (40px), optional progress_bar (18px), + buffer (8px)
        chrome_h = 90 + (18 if progress_vis else 0)
        ph = max(270, min(560, avail_h - chrome_h))
        pw = 310 if (self.width() >= 1700 and ph >= 480) else 280
        if self.phone_mockup.width() != pw or self.phone_mockup.height() != ph:
            self.phone_mockup.setFixedSize(pw, ph)
        if hasattr(self, "btn_send_broadcast") and self.btn_send_broadcast.width() != pw:
            self.btn_send_broadcast.setFixedWidth(pw)
        if hasattr(self, "progress_bar") and self.progress_bar.width() != pw:
            self.progress_bar.setFixedWidth(pw)

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 10, 16, 10)
        main_layout.setSpacing(8)

        # =====================================================================
        # 1. Header & Wallet Status Card
        # =====================================================================
        header_frame = QFrame()
        header_frame.setObjectName("card")
        header_layout = QHBoxLayout(header_frame)
        header_layout.setContentsMargins(14, 8, 14, 8)
        header_layout.setSpacing(12)

        # Title & Description
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        lbl_title = QLabel("📱 سامانه هوشمند پیامک و اطلاع‌رسانی باشگاه")
        lbl_title.setObjectName("h1")
        lbl_sub = QLabel("ارسال پیام‌های گروهی، اعلام تعطیلی باشگاه و ارسال خودکار پیام‌های تبریک تولد و شهریه")
        lbl_sub.setObjectName("muted_text")
        lbl_sub.setWordWrap(True)
        lbl_sub.setMinimumWidth(0)
        lbl_sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)
        header_layout.addLayout(title_box, 1)

        # Wallet & SMS Unified Header Controls (Model 1 Option A)
        wallet_box = QHBoxLayout()
        wallet_box.setSpacing(8)

        self.card_balance = QFrame()
        self.card_balance.setObjectName("cardBalance")
        self.card_balance.setFixedHeight(38)
        self.card_balance.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        cb_layout = QHBoxLayout(self.card_balance)
        cb_layout.setContentsMargins(4, 4, 12, 4)
        cb_layout.setSpacing(10)
        cb_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        self.lbl_b_caption = QLabel("پیامک:")
        self.lbl_b_caption.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.lbl_balance_val = QLabel("در حال دریافت")
        self.lbl_balance_val.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        self.btn_buy_pkg = QPushButton("+ شارژ")
        self.btn_buy_pkg.setFixedHeight(28)
        self.btn_buy_pkg.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_buy_pkg.setToolTip("خرید و شارژ بسته پیامکی")
        self.btn_buy_pkg.setStyleSheet("""
            QPushButton {
                background-color: #10B981;
                color: #FFFFFF;
                border: none;
                border-radius: 7px;
                padding: 0px 12px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #059669;
            }
            QPushButton:pressed {
                background-color: #047857;
            }
        """)
        self.btn_buy_pkg.clicked.connect(self.show_recharge_dialog)

        cb_layout.addWidget(self.lbl_b_caption, 0, Qt.AlignmentFlag.AlignVCenter)
        cb_layout.addWidget(self.lbl_balance_val, 0, Qt.AlignmentFlag.AlignVCenter)
        cb_layout.addWidget(self.btn_buy_pkg, 0, Qt.AlignmentFlag.AlignVCenter)
        wallet_box.addWidget(self.card_balance, 0, Qt.AlignmentFlag.AlignVCenter)

        # Compact Wallet balance pill button with dropdown menu (Top-up & History)
        self.btn_wallet = QPushButton("کیف پول: ۰ تومان")
        self.btn_wallet.setObjectName("btnWalletMenu")
        self.btn_wallet.setFixedHeight(38)
        self.btn_wallet.setIconSize(QSize(12, 12))
        self.btn_wallet.setProperty("wallet_arrow", "down")
        self.btn_wallet.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wallet.setToolTip("مشاهده و مدیریت اعتبار کیف پول")
        self.btn_wallet.clicked.connect(self._show_wallet_menu)
        wallet_box.addWidget(self.btn_wallet, 0, Qt.AlignmentFlag.AlignVCenter)

        # Compact Icon Buttons: Refresh & Telegram Assistant (uniform 38x38)
        btn_box = QHBoxLayout()
        btn_box.setSpacing(8)

        self.btn_refresh_bal = QPushButton("")
        self.btn_refresh_bal.setFixedSize(38, 38)
        self.btn_refresh_bal.setIconSize(QSize(18, 18))
        self.btn_refresh_bal.setToolTip("به‌روزرسانی موجودی پیامک و کیف پول")
        self.btn_refresh_bal.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh_bal.clicked.connect(self.refresh_balance)

        self.btn_telegram_bot = TelegramIconButton(self)
        self.btn_telegram_bot.setToolTip("دستیار هوشمند تلگرام نمو")
        self.btn_telegram_bot.clicked.connect(self.show_telegram_assistant_dialog)

        btn_box.addWidget(self.btn_refresh_bal, 0, Qt.AlignmentFlag.AlignVCenter)
        btn_box.addWidget(self.btn_telegram_bot, 0, Qt.AlignmentFlag.AlignVCenter)
        wallet_box.addLayout(btn_box)

        header_layout.addLayout(wallet_box)
        main_layout.addWidget(header_frame)

        # =====================================================================
        # 2. Main Tab Widget
        # =====================================================================
        self.tabs = QTabWidget()

        self.tab_broadcast = QScrollArea()
        self.tab_broadcast.setWidgetResizable(True)
        self.tab_broadcast.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self.tab_automated = QScrollArea()
        self.tab_automated.setWidgetResizable(True)
        self.tab_automated.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.tab_history = QWidget()

        self.setup_broadcast_tab()
        self.setup_automated_tab()
        self.setup_history_tab()
        self.refresh_branding()

        self.tabs.addTab(self.tab_broadcast, "🚀  ارسال پیامک جدید و تعطیلی باشگاه")
        self.tabs.addTab(self.tab_automated, "⚙️  تنظیمات ارسال خودکار (خوش‌آمدگویی، تولد و شهریه)")
        self.tabs.addTab(self.tab_history, "📜  تاریخچه پیامک‌های ارسالی")
        self.tabs.currentChanged.connect(self.on_tab_changed)

        main_layout.addWidget(self.tabs, 1)

    # =========================================================================
    # Tab 1: Broadcast & Manual SMS
    # =========================================================================
    def setup_broadcast_tab(self):
        container = QWidget()
        container.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(12)

        # Right Column: Editor & Members Selection
        right_panel = QVBoxLayout()
        right_panel.setSpacing(6)

        # 1. Template Selector
        tpl_row = QHBoxLayout()
        self.lbl_tpl = QLabel("انتخاب الگوی پیامک:")
        self.combo_templates = QComboBox()
        self.combo_templates.addItem("🏖️  اعلام تعطیلی باشگاه", "holiday")
        self.combo_templates.addItem("⏰  تغییر ساعت و سانس‌های باشگاه", "hours")
        self.combo_templates.addItem("🚨  یادآوری سررسید دوره عضویت / شهریه", "tuition")
        self.combo_templates.addItem("🤝  خوش‌آمدگویی و تایید ثبت‌نام", "welcome")
        self.combo_templates.addItem("🎂  تبریک سالروز تولد ورزشکار", "birthday")
        self.combo_templates.currentIndexChanged.connect(self.on_template_changed)
        tpl_row.addWidget(self.lbl_tpl)
        tpl_row.addWidget(self.combo_templates, 1)
        right_panel.addLayout(tpl_row)

        # 2. Dynamic Input Fields for template
        self.dynamic_frame = QFrame()
        self.dynamic_frame.setObjectName("sms_dynamic_card")
        self.dyn_layout = QVBoxLayout(self.dynamic_frame)
        self.dyn_layout.setContentsMargins(12, 8, 12, 8)
        self.dyn_layout.setSpacing(6)

        # ---------------------------------------------------------------------
        # Panel 1: Holiday
        # ---------------------------------------------------------------------
        self.panel_holiday = QWidget()
        self.panel_holiday.setObjectName("sms_panel_holiday")
        self.panel_holiday.setStyleSheet("QWidget#sms_panel_holiday { background: transparent; }")
        l_hol = QVBoxLayout(self.panel_holiday)
        l_hol.setContentsMargins(0, 0, 0, 0)
        l_hol.setSpacing(8)

        hol_row1 = QHBoxLayout()
        hol_row1.setSpacing(10)

        col_date = QVBoxLayout()
        col_date.setSpacing(4)
        self.lbl_dyn_date = QLabel("📅 تاریخ تعطیلی:")
        self.input_dyn_date = QLineEdit()
        self.input_dyn_date.setPlaceholderText("مثال: فردا چهارشنبه ۲ مهر یا ۲ الی ۴ مهر")
        self.input_dyn_date.setText(f"امروز ({get_today_shamsi()})")
        self.input_dyn_date.textChanged.connect(self.update_preview)
        col_date.addWidget(self.lbl_dyn_date)
        col_date.addWidget(self.input_dyn_date)

        col_reason = QVBoxLayout()
        col_reason.setSpacing(4)
        self.lbl_dyn_reason = QLabel("🛑 علت تعطیلی باشگاه:")
        self.input_dyn_reason = QLineEdit()
        self.input_dyn_reason.setPlaceholderText("مثال: تعطیلات رسمی / تعمیرات سالن و سرویس تجهیزات")
        self.input_dyn_reason.setText("تعطیلات رسمی")
        self.input_dyn_reason.textChanged.connect(self.update_preview)
        col_reason.addWidget(self.lbl_dyn_reason)
        col_reason.addWidget(self.input_dyn_reason)

        hol_row1.addLayout(col_date, 1)
        hol_row1.addLayout(col_reason, 1)
        l_hol.addLayout(hol_row1)

        hol_chips_row = QHBoxLayout()
        hol_chips_row.setSpacing(6)
        self.lbl_hol_chips = QLabel("علت‌های پرتکرار:")
        hol_chips_row.addWidget(self.lbl_hol_chips)

        for r_chip_text, r_chip_val in [
            ("تعطیلات رسمی", "تعطیلات رسمی"),
            ("تعمیرات سالن", "تعمیرات سالن و بهسازی"),
            ("سرویس تجهیزات", "سرویس دوره‌ای تجهیزات و دستگاه‌ها"),
            ("برودت هوا", "برودت هوا و یخبندان معابر"),
            ("ایام سوگواری", "ایام سوگواری رسمی"),
        ]:
            btn_c = QPushButton(r_chip_text)
            btn_c.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_c.clicked.connect(lambda _, v=r_chip_val: self.set_holiday_reason_preset(v))
            self._chip_buttons.append(btn_c)
            hol_chips_row.addWidget(btn_c)

        hol_chips_row.addStretch()
        l_hol.addLayout(hol_chips_row)
        self.dyn_layout.addWidget(self.panel_holiday)

        # ---------------------------------------------------------------------
        # Panel 2: Working Hours (Template ID: 385003)
        # ---------------------------------------------------------------------
        self.panel_hours = QWidget()
        self.panel_hours.setObjectName("sms_panel_hours")
        self.panel_hours.setStyleSheet("QWidget#sms_panel_hours { background: transparent; }")
        l_hours = QVBoxLayout(self.panel_hours)
        l_hours.setContentsMargins(0, 0, 0, 0)
        l_hours.setSpacing(8)

        hours_row1 = QHBoxLayout()
        hours_row1.setSpacing(10)

        col_h_days = QVBoxLayout()
        col_h_days.setSpacing(4)
        self.lbl_h_days = QLabel("🗓️ روزها:")
        self.combo_hours_days = QComboBox()
        self.combo_hours_days.setEditable(True)
        for day_opt in [
            "شنبه تا پنجشنبه",
            "همه روزه (شنبه تا پنجشنبه)",
            "شنبه، دوشنبه، چهارشنبه",
            "یکشنبه، سه‌شنبه، پنجشنبه",
            "جمعه‌ها و روزهای تعطیل",
        ]:
            self.combo_hours_days.addItem(day_opt)
        self.combo_hours_days.currentTextChanged.connect(self.update_preview)
        col_h_days.addWidget(self.lbl_h_days)
        col_h_days.addWidget(self.combo_hours_days)

        col_h_women = QVBoxLayout()
        col_h_women.setSpacing(4)
        self.lbl_h_women = QLabel("👩 سانس بانوان:")
        self.combo_hours_women = QComboBox()
        self.combo_hours_women.setEditable(True)
        for w_opt in [
            "۸ الی ۱۲ و ۱۵ الی ۱۹",
            "۰۸:۰۰ الی ۱۲:۰۰ و ۱۵:۰۰ الی ۱۹:۰۰",
            "۰۸:۰۰ الی ۱۲:۰۰ (صبح)",
            "۱۵:۰۰ الی ۱۹:۰۰ (عصر)",
            "بدون تغییر",
        ]:
            self.combo_hours_women.addItem(w_opt)
        self.combo_hours_women.setCurrentText("۸ الی ۱۲ و ۱۵ الی ۱۹")
        self.combo_hours_women.currentTextChanged.connect(self.update_preview)
        col_h_women.addWidget(self.lbl_h_women)
        col_h_women.addWidget(self.combo_hours_women)

        col_h_men = QVBoxLayout()
        col_h_men.setSpacing(4)
        self.lbl_h_men = QLabel("👨 سانس آقایان:")
        self.combo_hours_men = QComboBox()
        self.combo_hours_men.setEditable(True)
        for m_opt in [
            "۱۲ الی ۱۵ و ۱۹ الی ۲۳",
            "۱۲:۰۰ الی ۱۵:۰۰ و ۱۹:۰۰ الی ۲۳:۰۰",
            "۱۲:۰۰ الی ۱۵:۰۰ (ظهر)",
            "۱۹:۰۰ الی ۲۳:۰۰ (شب)",
            "بدون تغییر",
        ]:
            self.combo_hours_men.addItem(m_opt)
        self.combo_hours_men.setCurrentText("۱۲ الی ۱۵ و ۱۹ الی ۲۳")
        self.combo_hours_men.currentTextChanged.connect(self.update_preview)
        col_h_men.addWidget(self.lbl_h_men)
        col_h_men.addWidget(self.combo_hours_men)

        hours_row1.addLayout(col_h_days, 2)
        hours_row1.addLayout(col_h_women, 2)
        hours_row1.addLayout(col_h_men, 2)
        l_hours.addLayout(hours_row1)

        hours_row2 = QHBoxLayout()
        hours_row2.setSpacing(10)
        self.lbl_h_note = QLabel("توضیحات تکمیلی (اختیاری):")
        self.input_hours_note = QLineEdit()
        self.input_hours_note.setPlaceholderText("مثال: جمعه‌ها سالن تعطیل است / پذیرش تا ۲۱:۳۰")
        self.input_hours_note.setText("جمعه‌ها سالن تعطیل است")
        self.input_hours_note.textChanged.connect(self.update_preview)
        hours_row2.addWidget(self.lbl_h_note)
        hours_row2.addWidget(self.input_hours_note, 1)
        l_hours.addLayout(hours_row2)

        hours_chips_row = QHBoxLayout()
        hours_chips_row.setSpacing(6)
        self.lbl_hc = QLabel("تنظیم سریع:")
        hours_chips_row.addWidget(self.lbl_hc)

        btn_default = QPushButton("ساعات کاری پیش‌فرض")
        btn_default.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_default.clicked.connect(lambda: self.set_hours_preset(
            "شنبه تا پنجشنبه", "۸ الی ۱۲ و ۱۵ الی ۱۹", "۱۲ الی ۱۵ و ۱۹ الی ۲۳", "جمعه‌ها سالن تعطیل است"
        ))
        self._chip_buttons.append(btn_default)
        hours_chips_row.addWidget(btn_default)

        btn_women = QPushButton("تغییر سانس بانوان")
        btn_women.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_women.clicked.connect(lambda: self.set_hours_preset(
            "شنبه تا پنجشنبه", "۰۸:۰۰ الی ۱۲:۰۰ و ۱۵:۰۰ الی ۱۹:۰۰", "بدون تغییر", "شیفت جدید بانوان"
        ))
        self._chip_buttons.append(btn_women)
        hours_chips_row.addWidget(btn_women)

        btn_men = QPushButton("تغییر سانس آقایان")
        btn_men.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_men.clicked.connect(lambda: self.set_hours_preset(
            "شنبه تا پنجشنبه", "بدون تغییر", "۱۲:۰۰ الی ۱۵:۰۰ و ۱۹:۰۰ الی ۲۳:۰۰", "شیفت جدید آقایان"
        ))
        self._chip_buttons.append(btn_men)
        hours_chips_row.addWidget(btn_men)

        btn_friday = QPushButton("جمعه‌ها و تعطیلات")
        btn_friday.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_friday.clicked.connect(lambda: self.set_hours_preset(
            "جمعه‌ها و ایام تعطیل", "۱۰:۰۰ الی ۱۴:۰۰", "۱۴:۰۰ الی ۱۹:۰۰", "پذیرش آخرین شیفت ساعت ۱۸:۳۰"
        ))
        self._chip_buttons.append(btn_friday)
        hours_chips_row.addWidget(btn_friday)

        hours_chips_row.addStretch()
        l_hours.addLayout(hours_chips_row)
        self.dyn_layout.addWidget(self.panel_hours)

        # ---------------------------------------------------------------------
        # Panel 3: Tuition Reminder (Template ID: 183344)
        # ---------------------------------------------------------------------
        self.panel_tuition = QWidget()
        self.panel_tuition.setObjectName("sms_panel_tuition")
        self.panel_tuition.setStyleSheet("QWidget#sms_panel_tuition { background: transparent; }")
        l_tui = QVBoxLayout(self.panel_tuition)
        l_tui.setContentsMargins(0, 0, 0, 0)
        l_tui.setSpacing(6)

        self.lbl_tui_date = QLabel("📅 تاریخ سررسید دوره (اختیاری):")
        self.input_tuition_date = QLineEdit()
        self.input_tuition_date.setPlaceholderText("خالی بگذارید تا تاریخ انقضای واقعی هر ورزشکار خودکار درج شود (مثلاً ۱۴۰۵/۱۰/۲۰)")
        self.input_tuition_date.textChanged.connect(self.update_preview)
        self.lbl_tui_hint = QLabel("نام هر ورزشکار و تاریخ انقضای ثبت‌شده او همراه با نام باشگاه شما (از بخش برندینگ) به‌صورت خودکار در پیامک قرار می‌گیرد.")
        self.lbl_tui_hint.setWordWrap(True)
        l_tui.addWidget(self.lbl_tui_date)
        l_tui.addWidget(self.input_tuition_date)
        l_tui.addWidget(self.lbl_tui_hint)
        self.dyn_layout.addWidget(self.panel_tuition)

        # ---------------------------------------------------------------------
        # Panel 4: Welcome & Birthday Personal Templates (676700 / 875172)
        # ---------------------------------------------------------------------
        self.panel_personal_info = QWidget()
        self.panel_personal_info.setObjectName("sms_panel_personal")
        self.panel_personal_info.setStyleSheet("QWidget#sms_panel_personal { background: transparent; }")
        l_pers = QVBoxLayout(self.panel_personal_info)
        l_pers.setContentsMargins(0, 0, 0, 0)
        l_pers.setSpacing(4)
        self.lbl_personal_info = QLabel("")
        self.lbl_personal_info.setWordWrap(True)
        l_pers.addWidget(self.lbl_personal_info)
        self.dyn_layout.addWidget(self.panel_personal_info)

        right_panel.addWidget(self.dynamic_frame)

        # 3. Recipients Selector
        recip_head = QHBoxLayout()
        recip_head.setSpacing(8)
        self.lbl_recip = QLabel("👥 انتخاب دریافت‌کنندگان پیامک:")
        recip_head.addWidget(self.lbl_recip)

        self.lbl_selection_summary = QLabel("")
        self.lbl_selection_summary.setVisible(False)
        recip_head.addWidget(self.lbl_selection_summary)

        # Filter dropdown replacing visible radio buttons
        self.combo_member_filter = QComboBox()
        self.combo_member_filter.setCursor(Qt.CursorShape.PointingHandCursor)
        self.combo_member_filter.addItem("تمام ورزشکاران", "all")
        self.combo_member_filter.addItem("فقط فعال", "active")
        self.combo_member_filter.addItem("فقط منقضی", "expired")
        self.combo_member_filter.addItem("انتخاب دستی", "custom")
        self.combo_member_filter.currentIndexChanged.connect(self.on_member_filter_changed)

        # Hidden synced proxy radio buttons for backward compatibility with existing tests
        self._proxy_radio_host = QWidget(self)
        self._proxy_radio_host.setVisible(False)
        self.rb_all = QRadioButton("تمام ورزشکاران", self._proxy_radio_host)
        self.rb_active = QRadioButton("فقط فعال", self._proxy_radio_host)
        self.rb_expired = QRadioButton("فقط منقضی", self._proxy_radio_host)
        self.rb_custom = QRadioButton("انتخاب دستی", self._proxy_radio_host)
        self.rb_all.setChecked(True)
        for rb in (self.rb_all, self.rb_active, self.rb_expired, self.rb_custom):
            rb.setVisible(False)
            rb.toggled.connect(self.filter_members_selection)

        self.bg_recip = QButtonGroup(self)
        self.bg_recip.addButton(self.rb_all)
        self.bg_recip.addButton(self.rb_active)
        self.bg_recip.addButton(self.rb_expired)
        self.bg_recip.addButton(self.rb_custom)

        self.btn_deselect_all = QPushButton("لغو انتخاب همه")
        self.btn_deselect_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_deselect_all.setToolTip("لغو انتخاب تمام شاگردان جهت انتخاب دستی ۱ یا چند نفر")
        self.btn_deselect_all.clicked.connect(self.deselect_all_members)

        recip_head.addStretch()
        recip_head.addWidget(self.combo_member_filter)
        recip_head.addWidget(self.btn_deselect_all)
        right_panel.addLayout(recip_head)

        # Search Bar
        self.input_search_member = QLineEdit()
        self.input_search_member.setPlaceholderText("🔍 جستجوی نام یا شماره ورزشکار")
        self.input_search_member.textChanged.connect(self.search_members_table)
        right_panel.addWidget(self.input_search_member)

        # Members Selection Table (Expanded height + smooth pixel scroll)
        self.table_members = _SmoothScrollTableWidget()
        self.table_members.setColumnCount(4)
        self.table_members.setHorizontalHeaderLabels(["انتخاب", "نام و نام خانوادگی", "شماره تماس", "وضعیت عضویت"])
        self.table_members.horizontalHeader().setMinimumSectionSize(40)
        self.table_members.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table_members.setColumnWidth(0, 60)
        self.table_members.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table_members.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table_members.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table_members.verticalHeader().setVisible(False)
        self.table_members.verticalHeader().setDefaultSectionSize(52)
        self.table_members.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_members.setMinimumHeight(120)
        self.table_members.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self._member_status_delegate = _SmsStatusBadgeDelegate(self.table_members)
        self.table_members.setItemDelegateForColumn(3, self._member_status_delegate)
        right_panel.addWidget(self.table_members, 1)

        layout.addLayout(right_panel, 1)

        # =====================================================================
        # Left Column: Smartphone Live Preview Container
        # =====================================================================
        phone_container = QVBoxLayout()
        phone_container.setSpacing(6)
        phone_container.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.lbl_phone_title = QLabel("📱 پیش‌نمایش در صفحه گوشی شاگرد:")
        self.lbl_phone_title.setFixedHeight(22)
        phone_container.addWidget(self.lbl_phone_title)

        # Mock Smartphone Frame
        self.phone_mockup = QFrame()
        self.phone_mockup.setObjectName("smsPhoneMockup")
        self.phone_mockup.setFixedWidth(280)
        self.phone_mockup.setFixedHeight(360)
        mock_layout = QVBoxLayout(self.phone_mockup)
        mock_layout.setContentsMargins(6, 6, 6, 6)
        mock_layout.setSpacing(6)

        # Speaker Notch
        self.phone_notch = QFrame()
        self.phone_notch.setFixedSize(60, 4)
        mock_layout.addWidget(self.phone_notch, alignment=Qt.AlignmentFlag.AlignCenter)

        # Phone Header
        self.phone_hdr = QLabel(f"پیامک از: {SmsService.get_gym_name()}")
        self.phone_hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mock_layout.addWidget(self.phone_hdr)

        # Chat Bubble
        self.chat_bubble = QFrame()
        self.chat_bubble.setObjectName("smsChatBubble")
        bubble_layout = QVBoxLayout(self.chat_bubble)
        bubble_layout.setContentsMargins(6, 6, 6, 6)
        bubble_layout.setSpacing(4)

        self.lbl_preview_msg = QLabel("متن پیامک اینجا نمایش داده می‌شود...")
        self.lbl_preview_msg.setWordWrap(True)
        bubble_layout.addWidget(self.lbl_preview_msg)

        self.lbl_preview_time = QLabel("هم‌اکنون • ۱۰۰٪ خدماتی")
        self.lbl_preview_time.setAlignment(Qt.AlignmentFlag.AlignLeft)
        bubble_layout.addWidget(self.lbl_preview_time)

        mock_layout.addWidget(self.chat_bubble)
        mock_layout.addStretch()

        # Phone Home Bar
        self.phone_home_bar = QFrame()
        self.phone_home_bar.setFixedSize(70, 3)
        mock_layout.addWidget(self.phone_home_bar, alignment=Qt.AlignmentFlag.AlignCenter)

        phone_container.addWidget(self.phone_mockup)

        # Send Broadcast Button (placed directly under phone preview frame)
        self.btn_send_broadcast = QPushButton("🚀  ارسال پیامک به دریافت‌کنندگان")
        self.btn_send_broadcast.setObjectName("primary_button")
        self.btn_send_broadcast.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send_broadcast.setFixedWidth(280)
        self.btn_send_broadcast.setFixedHeight(40)
        self.btn_send_broadcast.setStyleSheet("padding: 8px 14px; font-size: 13px; font-weight: bold; border-radius: 8px;")
        self.btn_send_broadcast.clicked.connect(self.execute_broadcast_send)
        phone_container.addWidget(self.btn_send_broadcast)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setFixedWidth(280)
        phone_container.addWidget(self.progress_bar)

        phone_container.addStretch()
        layout.addLayout(phone_container, 0)

        self.tab_broadcast.setWidget(container)

        # Trigger initial preview
        self.on_template_changed(0)

    # =========================================================================
    # Tab 2: Automated Triggers
    # =========================================================================
    def setup_automated_tab(self):
        container = QWidget()
        container.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(16)

        self.lbl_auto_head = QLabel("⚙️ سیستم ارسال خودکار پیام‌های هوشمند")
        layout.addWidget(self.lbl_auto_head)

        self.lbl_auto_desc = QLabel(
            "با فعال‌سازی این گزینه‌ها، پیام‌های خوش‌آمدگویی، تبریک تولد و یادآوری شهریه به صورت کاملاً خودکار برای ورزشکاران ارسال می‌شوند. "
            "برنامه مجهز به سیستم ضدتکرار است و از ارسال پیامک مجدد در یک روز به یک شاگرد جلوگیری می‌نماید."
        )
        self.lbl_auto_desc.setWordWrap(True)
        layout.addWidget(self.lbl_auto_desc)

        # Cloud Auto-SMS Schedule Card
        self._cloud_sync_active = False
        self.card_cloud_schedule = QFrame()
        self.card_cloud_schedule.setObjectName("cardCloudSchedule")
        l_cloud = QVBoxLayout(self.card_cloud_schedule)
        l_cloud.setContentsMargins(18, 14, 18, 14)
        l_cloud.setSpacing(12)

        cloud_top = QHBoxLayout()
        cloud_top.setSpacing(12)
        self.lbl_cloud_schedule_title = QLabel("زمان‌بندی ارسال ابری پیامک‌های خودکار (تولد و یادآوری شهریه)")
        self.lbl_cloud_schedule_title.setWordWrap(True)
        self.lbl_cloud_sync_pill = QLabel("در انتظار همگام‌سازی با سرور")
        self.lbl_cloud_sync_pill.setObjectName("lblCloudSyncPill")
        self.lbl_cloud_sync_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cloud_top.addWidget(self.lbl_cloud_schedule_title, 1)
        cloud_top.addWidget(self.lbl_cloud_sync_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        l_cloud.addLayout(cloud_top)

        cloud_bottom = QHBoxLayout()
        cloud_bottom.setSpacing(12)
        self.lbl_send_hour = QLabel("ساعت ارسال روزانه (به وقت ایران):")
        self.combo_send_hour = QComboBox()
        self.combo_send_hour.setCursor(Qt.CursorShape.PointingHandCursor)
        _fa_digits = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
        for hour in range(7, 22):
            if hour < 12:
                period = "صبح"
            elif hour == 12:
                period = "ظهر"
            elif hour < 16:
                period = "بعدازظهر"
            elif hour < 19:
                period = "عصر"
            else:
                period = "شب"
            fa_h = f"{hour:02d}".translate(_fa_digits)
            time_ltr = f"\u200e{fa_h}:۰۰\u200e"
            label = f"ساعت {time_ltr} {period} (پیش‌فرض)" if hour == 9 else f"ساعت {time_ltr} {period}"
            self.combo_send_hour.addItem(label, str(hour))
        default_hour_idx = self.combo_send_hour.findData("9")
        if default_hour_idx >= 0:
            self.combo_send_hour.setCurrentIndex(default_hour_idx)

        self.lbl_cloud_sync_note = QLabel("تغییرات شما به‌صورت خودکار با سرور و ربات تلگرام همگام‌سازی می‌شود.")
        self.lbl_cloud_sync_note.setWordWrap(True)
        self.lbl_cloud_sync_note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)

        cloud_bottom.addWidget(self.lbl_send_hour, 0, Qt.AlignmentFlag.AlignVCenter)
        cloud_bottom.addWidget(self.combo_send_hour, 0, Qt.AlignmentFlag.AlignVCenter)
        cloud_bottom.addSpacing(8)
        cloud_bottom.addWidget(self.lbl_cloud_sync_note, 1, Qt.AlignmentFlag.AlignVCenter)
        l_cloud.addLayout(cloud_bottom)
        layout.addWidget(self.card_cloud_schedule)

        self._auto_cards = []
        self._auto_tpl_boxes = []
        self._auto_tag_labels = []
        self._auto_tpl_labels = []

        # Card 1: Welcome New Member
        card_welcome = QFrame()
        card_welcome.setObjectName("cardWelcome")
        self._auto_cards.append(card_welcome)
        l_wel = QVBoxLayout(card_welcome)
        l_wel.setContentsMargins(18, 16, 18, 16)
        l_wel.setSpacing(12)

        self.lbl_wel_title = QLabel("🤝 پیامک خودکار خوش‌آمدگویی و تایید ثبت‌نام")
        l_wel.addWidget(self.lbl_wel_title)

        self.chk_auto_welcome = QCheckBox("فعال‌سازی ارسال خودکار پیامک خوش‌آمدگویی بلافاصله پس از ثبت‌نام ورزشکار جدید")
        self.chk_auto_welcome.setCursor(Qt.CursorShape.PointingHandCursor)
        l_wel.addWidget(self.chk_auto_welcome)

        tpl_box_wel = QFrame()
        self._auto_tpl_boxes.append(tpl_box_wel)
        l_tpl_w = QVBoxLayout(tpl_box_wel)
        l_tpl_w.setContentsMargins(12, 10, 12, 10)
        l_tpl_w.setSpacing(4)
        lbl_tag_w = QLabel("📋 متن الگوی خدماتی ثبت‌شده در سامانه (شناسه ۶۷۶۷۰۰):")
        self._auto_tag_labels.append(lbl_tag_w)
        l_tpl_w.addWidget(lbl_tag_w)
        self.lbl_wel_tpl = QLabel(f"ورزشکار گرامی #NAME#، ثبت‌نام شما در باشگاه {SmsService.get_gym_name()} با موفقیت انجام شد. از همراهی شما سپاسگزاریم")
        self.lbl_wel_tpl.setWordWrap(True)
        self._auto_tpl_labels.append(self.lbl_wel_tpl)
        l_tpl_w.addWidget(self.lbl_wel_tpl)
        l_wel.addWidget(tpl_box_wel)
        layout.addWidget(card_welcome)

        # Card 2: Birthday
        card_bday = QFrame()
        card_bday.setObjectName("cardBday")
        self._auto_cards.append(card_bday)
        l_bday = QVBoxLayout(card_bday)
        l_bday.setContentsMargins(18, 16, 18, 16)
        l_bday.setSpacing(12)

        self.lbl_bday_title = QLabel("🎂 پیامک تبریک سالروز تولد")
        l_bday.addWidget(self.lbl_bday_title)

        self.chk_auto_birthday = QCheckBox("فعال‌سازی ارسال خودکار تبریک تولد به ورزشکاران در روز تولدشان")
        self.chk_auto_birthday.setCursor(Qt.CursorShape.PointingHandCursor)
        l_bday.addWidget(self.chk_auto_birthday)

        tpl_box_bday = QFrame()
        self._auto_tpl_boxes.append(tpl_box_bday)
        l_tpl_b = QVBoxLayout(tpl_box_bday)
        l_tpl_b.setContentsMargins(12, 10, 12, 10)
        l_tpl_b.setSpacing(4)
        lbl_tag_b = QLabel("📋 متن الگوی خدماتی ثبت‌شده در سامانه (شناسه ۸۷۵۱۷۲):")
        self._auto_tag_labels.append(lbl_tag_b)
        l_tpl_b.addWidget(lbl_tag_b)
        self.lbl_bday_tpl = QLabel(f"ورزشکار گرامی #NAME#، زادروزتان خجسته باد! با آرزوی تندرستی، باشگاه ورزشی {SmsService.get_gym_name()}")
        self.lbl_bday_tpl.setWordWrap(True)
        self._auto_tpl_labels.append(self.lbl_bday_tpl)
        l_tpl_b.addWidget(self.lbl_bday_tpl)
        l_bday.addWidget(tpl_box_bday)
        layout.addWidget(card_bday)

        # Card 3: Tuition (Clear, spacious, zero-overlap layout)
        card_tuition = QFrame()
        card_tuition.setObjectName("cardTuition")
        self._auto_cards.append(card_tuition)
        l_tuition = QVBoxLayout(card_tuition)
        l_tuition.setContentsMargins(18, 16, 18, 16)
        l_tuition.setSpacing(12)

        self.lbl_tui_title = QLabel("🚨 یادآوری سررسید دوره عضویت (شهریه)")
        l_tuition.addWidget(self.lbl_tui_title)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(16)

        self.chk_auto_tuition = QCheckBox("فعال‌سازی ارسال خودکار یادآوری سررسید دوره عضویت")
        self.chk_auto_tuition.setCursor(Qt.CursorShape.PointingHandCursor)
        ctrl_row.addWidget(self.chk_auto_tuition)
        ctrl_row.addStretch()

        self.lbl_tuition_days = QLabel("زمان ارسال پیامک یادآوری:")
        ctrl_row.addWidget(self.lbl_tuition_days)

        self.combo_tuition_days = QComboBox()
        self.combo_tuition_days.setCursor(Qt.CursorShape.PointingHandCursor)
        self.combo_tuition_days.addItem("دقیقاً در روز پایان دوره", "0")
        self.combo_tuition_days.addItem("۱ روز قبل از انقضا", "1")
        self.combo_tuition_days.addItem("۲ روز قبل از انقضا", "2")
        self.combo_tuition_days.addItem("۳ روز قبل از انقضا", "3")
        ctrl_row.addWidget(self.combo_tuition_days)
        l_tuition.addLayout(ctrl_row)

        self.chk_auto_tuition.toggled.connect(self._on_tuition_chk_toggled)

        tpl_box_tuition = QFrame()
        self._auto_tpl_boxes.append(tpl_box_tuition)
        l_tpl_t = QVBoxLayout(tpl_box_tuition)
        l_tpl_t.setContentsMargins(12, 10, 12, 10)
        l_tpl_t.setSpacing(4)
        lbl_tag_t = QLabel("📋 متن الگوی خدماتی ثبت‌شده در سامانه (شناسه ۱۸۳۳۴۴):")
        self._auto_tag_labels.append(lbl_tag_t)
        l_tpl_t.addWidget(lbl_tag_t)
        self.lbl_tui_tpl = QLabel(f"ورزشکار گرامی #NAME#، اعتبار دوره عضویت شما در تاریخ #DATE# به پایان می‌رسد. جهت تمدید دوره، به مدیریت باشگاه مراجعه فرمایید. باشگاه {SmsService.get_gym_name()}")
        self.lbl_tui_tpl.setWordWrap(True)
        self._auto_tpl_labels.append(self.lbl_tui_tpl)
        l_tpl_t.addWidget(self.lbl_tui_tpl)
        l_tuition.addWidget(tpl_box_tuition)
        layout.addWidget(card_tuition)

        # Buttons Row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        self.btn_save_settings = QPushButton("💾  ذخیره تنظیمات خودکار")
        self.btn_save_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_settings.setStyleSheet("""
            QPushButton {
                background-color: #10B981;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 10px 20px;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #059669;
            }
        """)
        self.btn_save_settings.clicked.connect(self.save_auto_settings)
        btn_row.addWidget(self.btn_save_settings)

        self.btn_run_check_now = QPushButton("⚡  بررسی و ارسال پیام‌های امروز هم‌اکنون")
        self.btn_run_check_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_run_check_now.clicked.connect(self.run_automated_check_now)
        btn_row.addWidget(self.btn_run_check_now)
        btn_row.addStretch()

        layout.addLayout(btn_row)
        layout.addStretch()

        self.tab_automated.setWidget(container)

    def _on_tuition_chk_toggled(self, checked: bool):
        if hasattr(self, "combo_tuition_days"):
            self.combo_tuition_days.setEnabled(checked)
        if hasattr(self, "lbl_tuition_days"):
            self.lbl_tuition_days.setEnabled(checked)

    # =========================================================================
    # Tab 3: SMS History Log
    # =========================================================================
    def setup_history_tab(self):
        layout = QVBoxLayout(self.tab_history)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        h_row = QHBoxLayout()
        self.lbl_h_title = QLabel("📜 گزارش آخرین پیامک‌های تحویل‌داده‌شده")
        h_row.addWidget(self.lbl_h_title)
        h_row.addStretch()

        self.btn_refresh_history = QPushButton("🔄 بازخوانی گزارش‌ها")
        self.btn_refresh_history.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh_history.clicked.connect(self.load_history)
        h_row.addWidget(self.btn_refresh_history)
        layout.addLayout(h_row)

        self.table_history = _SmoothScrollTableWidget()
        self.table_history.setColumnCount(6)
        self.table_history.setHorizontalHeaderLabels(["ردیف", "تاریخ و ساعت", "نام ورزشکار", "شماره موبایل", "نوع پیامک", "وضعیت"])
        self.table_history.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table_history.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table_history.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table_history.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table_history.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table_history.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table_history.setColumnWidth(5, 118)
        self.table_history.verticalHeader().setVisible(False)
        self._history_status_delegate = _SmsStatusBadgeDelegate(self.table_history)
        self.table_history.setItemDelegateForColumn(5, self._history_status_delegate)
        layout.addWidget(self.table_history, 1)

    # =========================================================================
    # Event Handlers & Logics
    # =========================================================================

    def refresh_balance(self):
        self.lbl_balance_val.setText("در حال استعلام")
        self._balance_state = "loading"
        self._apply_balance_card_style()
        self.btn_refresh_bal.setEnabled(False)

        self.bal_thread = SmsBalanceThread()
        self.bal_thread.finished_signal.connect(self.on_balance_received)
        self.bal_thread.start()

        self.wallet_bal_thread = WalletBalanceThread()
        self.wallet_bal_thread.finished_signal.connect(self.on_wallet_balance_received)
        self.wallet_bal_thread.start()

        # Non-blocking check for Telegram connection status dot (only if phone configured)
        try:
            phone = str(SmsService.get_trainer_phone() or "").strip()
        except Exception:
            phone = ""
        if phone and phone != "-" and hasattr(self, "btn_telegram_bot"):
            prev_thr = getattr(self, "_tg_status_thread", None)
            if prev_thr is None or not prev_thr.isRunning():
                self._tg_status_thread = _TelegramStatusThread(phone)
                self._tg_status_thread.finished_signal.connect(self._on_tg_status_received)
                self._tg_status_thread.start()

    def _on_tg_status_received(self, res: dict):
        try:
            if hasattr(self, "btn_telegram_bot") and isinstance(res, dict) and res.get("success"):
                self.btn_telegram_bot.set_connected(bool(res.get("connected")))
        except RuntimeError:
            pass

    def show_telegram_assistant_dialog(self):
        dlg = TelegramAssistantDialog(parent=self)
        if hasattr(self, "btn_telegram_bot"):
            dlg.connection_status_changed.connect(self.btn_telegram_bot.set_connected)
        dlg.exec()

    def on_wallet_balance_received(self, res: dict):
        if isinstance(res, dict) and res.get("success"):
            try:
                bal = max(0, int(res.get("balance_toman") or 0))
            except (TypeError, ValueError):
                bal = 0
            self._wallet_balance_toman = bal
            self._wallet_loaded = True
            self._update_wallet_button_text()

    def _on_wallet_balance_updated(self, new_balance_toman: int):
        try:
            bal = max(0, int(new_balance_toman or 0))
        except (TypeError, ValueError):
            bal = 0
        self._wallet_balance_toman = bal
        self._wallet_loaded = True
        self._update_wallet_button_text()

    @staticmethod
    def _make_wallet_chevron_icon(color_hex: str, pointing_up: bool = False) -> QIcon:
        size = 12
        dpr = 2
        px = QPixmap(size * dpr, size * dpr)
        px.setDevicePixelRatio(dpr)
        px.fill(Qt.GlobalColor.transparent)
        painter = QPainter(px)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(color_hex), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        if pointing_up:
            painter.drawLine(2, 8, 6, 4)
            painter.drawLine(6, 4, 10, 8)
        else:
            painter.drawLine(2, 4, 6, 8)
            painter.drawLine(6, 8, 10, 4)
        painter.end()
        return QIcon(px)

    def _update_wallet_button_text(self):
        if not hasattr(self, "btn_wallet"):
            return
        formatted = f"{int(self._wallet_balance_toman):,}".translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        is_open = bool(getattr(self, "_wallet_menu_open", False))
        pal = ThemeManager.get_current_palette()
        _, a_fg, _, _ = ThemeManager.get_tone_colors("amber", pal)
        self.btn_wallet.setText(f" کیف پول: {formatted} تومان")
        self.btn_wallet.setIcon(self._make_wallet_chevron_icon(a_fg, pointing_up=is_open))
        self.btn_wallet.setIconSize(QSize(12, 12))
        self.btn_wallet.setProperty("wallet_arrow", "up" if is_open else "down")

    def _on_wallet_menu_about_to_show(self):
        self._wallet_menu_open = True
        self._wallet_menu_closed_by_btn = False
        self._update_wallet_button_text()

    def _on_wallet_menu_closing_started(self, by_toggle_button: bool = False):
        self._wallet_menu_open = False
        self._wallet_menu_closed_at = time.monotonic()
        self._wallet_menu_closed_by_btn = bool(by_toggle_button)
        self._update_wallet_button_text()

    def _on_wallet_menu_about_to_hide(self):
        self._wallet_menu_open = False
        self._wallet_menu_closed_at = time.monotonic()
        if not self._wallet_menu_closed_by_btn:
            try:
                local_pos = self.btn_wallet.mapFromGlobal(QCursor.pos())
                self._wallet_menu_closed_by_btn = self.btn_wallet.rect().contains(local_pos)
            except Exception:
                self._wallet_menu_closed_by_btn = False
        self._update_wallet_button_text()

    def _build_wallet_menu(self) -> _SmoothWalletMenu:
        pal = ThemeManager.get_current_palette()
        menu = _SmoothWalletMenu(self, toggle_button=self.btn_wallet)
        menu.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        menu.aboutToShow.connect(self._on_wallet_menu_about_to_show)
        menu.closing_started.connect(self._on_wallet_menu_closing_started)
        menu.aboutToHide.connect(self._on_wallet_menu_about_to_hide)
        try:
            menu.setStyleSheet(ThemeManager.get_popup_menu_qss(pal))
        except Exception:
            pass
        act_topup = menu.addAction("➕ شارژ کیف پول")
        act_topup.triggered.connect(self.show_wallet_topup_dialog)
        act_history = menu.addAction("📜 سوابق مالی کیف پول")
        act_history.triggered.connect(self.show_wallet_history_dialog)
        return menu

    def _show_wallet_menu(self):
        if self._wallet_menu is not None and getattr(self._wallet_menu, "_closing", False):
            return
        if self._wallet_menu_open:
            if self._wallet_menu is not None:
                self._wallet_menu.animated_close(by_toggle_button=True)
            return
        if self._wallet_menu_closed_by_btn and (time.monotonic() - self._wallet_menu_closed_at) < 0.35:
            self._wallet_menu_closed_by_btn = False
            return
        self._wallet_menu_closed_by_btn = False
        menu = self._build_wallet_menu()
        self._wallet_menu = menu
        menu.adjustSize()
        pos = self.btn_wallet.mapToGlobal(
            QPoint(self.btn_wallet.width() - menu.sizeHint().width(), self.btn_wallet.height() + 4)
        )
        menu.animated_popup(pos)

    def show_wallet_topup_dialog(self):
        from nemov.views.components.wallet_topup_dialog import WalletTopupDialog

        dlg = WalletTopupDialog(self, current_balance=self._wallet_balance_toman)
        dlg.topup_completed.connect(self._on_wallet_balance_updated)
        dlg.exec()

    def show_wallet_history_dialog(self):
        from nemov.views.components.wallet_history_dialog import WalletHistoryDialog

        dlg = WalletHistoryDialog(self, current_balance=self._wallet_balance_toman)
        dlg.wallet_balance_updated.connect(self._on_wallet_balance_updated)
        dlg.exec()

    def on_balance_received(self, res: dict):
        self.btn_refresh_bal.setEnabled(True)
        rem = res.get("remaining", 0)
        total_cred = res.get("total_credited", 0)
        self._balance_data = res

        if res.get("success"):
            if rem > 0:
                self.lbl_balance_val.setText(f"{rem:,} عدد")
                self._balance_state = "positive"
            elif total_cred == 0:
                self.lbl_balance_val.setText("۰ عدد (در انتظار شارژ)")
                self._balance_state = "zero_wait"
            else:
                self.lbl_balance_val.setText("۰ عدد (پایان اعتبار)")
                self._balance_state = "zero_expired"
        else:
            self.lbl_balance_val.setText("عدم اتصال به اینترنت")
            self._balance_state = "offline"
        self._apply_balance_card_style()

    def show_recharge_dialog(self):
        from nemov.views.components.sms_recharge_dialog import SmsRechargeDialog
        current_bal = 0
        try:
            current_bal = int((self._balance_data or {}).get("remaining") or 0)
        except (TypeError, ValueError):
            current_bal = 0
        wallet_bal = self._wallet_balance_toman if self._wallet_loaded else None
        dlg = SmsRechargeDialog(self, current_balance=current_bal, wallet_balance_toman=wallet_bal)
        dlg.recharged_signal.connect(self._on_recharge_completed)
        dlg.wallet_balance_updated.connect(self._on_wallet_balance_updated)
        dlg.exec()

    def _on_recharge_completed(self, new_balance: int):
        try:
            bal = max(0, int(new_balance))
        except (TypeError, ValueError):
            bal = 0
        if not isinstance(self._balance_data, dict):
            self._balance_data = {}
        self._balance_data["success"] = True
        self._balance_data["remaining"] = bal
        self._balance_data["total_credited"] = max(int(self._balance_data.get("total_credited") or 0), bal)
        self.lbl_balance_val.setText(f"{bal:,} عدد" if bal > 0 else "۰ عدد (در انتظار شارژ)")
        self._balance_state = "positive" if bal > 0 else "zero_wait"
        self._apply_balance_card_style()
        self.refresh_balance()

    def set_holiday_reason_preset(self, reason: str):
        self.input_dyn_reason.setText(reason)

    def set_hours_preset(self, days: str, women: str, men: str, note: str = ""):
        self.combo_hours_days.setCurrentText(days)
        self.combo_hours_women.setCurrentText(women)
        self.combo_hours_men.setCurrentText(men)
        self.input_hours_note.setText(note)

    def refresh_branding(self):
        """Refreshes active club branding name across all SMS previews and template cards."""
        gym_name = SmsService.get_gym_name()
        if hasattr(self, "phone_hdr"):
            self.phone_hdr.setText(f"پیامک از: {gym_name}")
        if hasattr(self, "lbl_wel_tpl"):
            self.lbl_wel_tpl.setText(
                f"ورزشکار گرامی #NAME#، ثبت‌نام شما در باشگاه {gym_name} با موفقیت انجام شد. از همراهی شما سپاسگزاریم"
            )
        if hasattr(self, "lbl_bday_tpl"):
            self.lbl_bday_tpl.setText(
                f"ورزشکار گرامی #NAME#، زادروزتان خجسته باد! با آرزوی تندرستی، باشگاه ورزشی {gym_name}"
            )
        if hasattr(self, "lbl_tui_tpl"):
            self.lbl_tui_tpl.setText(
                f"ورزشکار گرامی #NAME#، اعتبار دوره عضویت شما در تاریخ #DATE# به پایان می‌رسد. جهت تمدید دوره، به مدیریت باشگاه مراجعه فرمایید. باشگاه {gym_name}"
            )
        if hasattr(self, "lbl_tui_hint"):
            self.lbl_tui_hint.setText(
                f"نام هر ورزشکار و تاریخ انقضای ثبت‌شده او همراه با نام باشگاه شما («{gym_name}») به‌صورت خودکار در پیامک قرار می‌گیرد."
            )
        if hasattr(self, "lbl_personal_info"):
            self.lbl_personal_info.setText(
                f"نام هر ورزشکار انتخاب‌شده و نام باشگاه شما («{gym_name}») به‌صورت خودکار در الگوی تاییدشده سامانه پیامکی جایگذاری می‌شود."
            )
        if hasattr(self, "lbl_preview_msg"):
            self.update_preview()

    def on_template_changed(self, idx):
        tpl_key = self.combo_templates.currentData()

        self.panel_holiday.setVisible(tpl_key == "holiday")
        self.panel_hours.setVisible(tpl_key == "hours")
        if hasattr(self, "panel_tuition"):
            self.panel_tuition.setVisible(tpl_key == "tuition")
        if hasattr(self, "panel_personal_info"):
            self.panel_personal_info.setVisible(tpl_key in ("welcome", "birthday"))

        # Guard against accidental mass-blasts when switching to personal/auto templates
        if tpl_key in ("tuition", "welcome", "birthday") and hasattr(self, "table_members"):
            if hasattr(self, "rb_custom") and not self.rb_custom.isChecked() and self.table_members.rowCount() > 0:
                self.deselect_all_members()
                return

        self.update_preview()

    def update_preview(self):
        if not hasattr(self, "lbl_preview_msg"):
            return
        tpl_key = self.combo_templates.currentData()
        gym_name = SmsService.get_gym_name()
        if hasattr(self, "phone_hdr"):
            self.phone_hdr.setText(f"پیامک از: {gym_name}")

        selected = self.get_selected_recipients() if hasattr(self, "table_members") else []
        sample_name = selected[0]["name"] if selected else "نام ورزشکار"
        sample_expire = (selected[0].get("expire_shamsi") if selected else "") or get_today_shamsi()

        if tpl_key == "holiday":
            d_val = self.input_dyn_date.text().strip() or "فردا"
            r_val = self.input_dyn_reason.text().strip() or "تعطیلات رسمی"
            msg = f"ورزشکار محترم باشگاه {gym_name}، به اطلاع می‌رساند باشگاه در تاریخ {d_val} به علت {r_val} تعطیل می‌باشد."
        elif tpl_key == "tuition":
            custom_date = self.input_tuition_date.text().strip() if hasattr(self, "input_tuition_date") else ""
            d_val = custom_date or sample_expire
            msg = (
                f"ورزشکار گرامی {sample_name}، اعتبار دوره عضویت شما در تاریخ {d_val} به پایان می‌رسد. "
                f"جهت تمدید دوره، به مدیریت باشگاه مراجعه فرمایید. باشگاه {gym_name}"
            )
        elif tpl_key == "welcome":
            msg = (
                f"ورزشکار گرامی {sample_name}، ثبت‌نام شما در باشگاه {gym_name} با موفقیت انجام شد. "
                f"از همراهی شما سپاسگزاریم"
            )
        elif tpl_key == "birthday":
            msg = f"ورزشکار گرامی {sample_name}، زادروزتان خجسته باد! با آرزوی تندرستی، باشگاه ورزشی {gym_name}"
        else: # hours
            days_val = self.combo_hours_days.currentText().strip() or "شنبه تا پنجشنبه"
            women_val = self.combo_hours_women.currentText().strip() or "۸ الی ۱۲ و ۱۵ الی ۱۹"
            men_val = self.combo_hours_men.currentText().strip() or "۱۲ الی ۱۵ و ۱۹ الی ۲۳"
            note_val = self.input_hours_note.text().strip() or "-"
            msg = (
                f"ورزشکار محترم، زمان‌بندی جدید سانس‌های باشگاه ورزشی {gym_name}:\n"
                f"روزها: {days_val}\n"
                f"بانوان: {women_val}\n"
                f"آقایان: {men_val}\n"
                f"توضیحات: {note_val}"
            )

        self.lbl_preview_msg.setText(msg)

    def _resolve_member_status(self, m) -> str:
        """
        Determines canonical member status: 'archived', 'active', or 'expired'.
        Uses explicit status and safe Jalali parsing (handles Persian digits and single-digit month/day).
        """
        raw_status = str(getattr(m, "status", "") or "").strip().lower()
        if raw_status == "archived":
            return "archived"
        if raw_status == "expired":
            return "expired"

        exp_shamsi = getattr(m, "membership_expire_shamsi", None)
        if exp_shamsi and str(exp_shamsi).strip():
            return "active" if is_membership_active(str(exp_shamsi)) else "expired"

        return "expired"

    def _status_display_meta(self, status_code: str, pal=None):
        if pal is None:
            pal = ThemeManager.get_current_palette()
        if status_code == "active":
            return "فعال", ("#34D399" if pal.is_dark else "#059669")
        if status_code == "archived":
            return "بایگانی", ("#94A3B8" if pal.is_dark else "#475569")
        return "منقضی", ("#F87171" if pal.is_dark else "#DC2626")

    def _refresh_member_status_colors(self):
        if not hasattr(self, "table_members"):
            return
        pal = ThemeManager.get_current_palette()
        for row in range(self.table_members.rowCount()):
            st_item = self.table_members.item(row, 3)
            if st_item is not None:
                code = str(st_item.data(Qt.ItemDataRole.UserRole) or "expired")
                label, color = self._status_display_meta(code, pal)
                st_item.setText(label)
                st_item.setForeground(QBrush(QColor(color)))

    def _get_active_filter_mode(self) -> str:
        if hasattr(self, "combo_member_filter"):
            data = self.combo_member_filter.currentData()
            if data in ("all", "active", "expired", "custom"):
                return data
        if hasattr(self, "rb_active") and self.rb_active.isChecked():
            return "active"
        if hasattr(self, "rb_expired") and self.rb_expired.isChecked():
            return "expired"
        if hasattr(self, "rb_custom") and self.rb_custom.isChecked():
            return "custom"
        return "all"

    def _sync_proxy_radios(self, mode: str):
        mapping = {
            "all": getattr(self, "rb_all", None),
            "active": getattr(self, "rb_active", None),
            "expired": getattr(self, "rb_expired", None),
            "custom": getattr(self, "rb_custom", None),
        }
        target = mapping.get(mode)
        if target is None or target.isChecked():
            return
        for rb in mapping.values():
            if rb is not None:
                rb.blockSignals(True)
        target.setChecked(True)
        for rb in mapping.values():
            if rb is not None:
                rb.blockSignals(False)

    def _set_member_filter_silent(self, mode: str):
        self._syncing_member_filter = True
        try:
            if hasattr(self, "combo_member_filter"):
                idx = self.combo_member_filter.findData(mode)
                if idx >= 0 and self.combo_member_filter.currentIndex() != idx:
                    self.combo_member_filter.blockSignals(True)
                    self.combo_member_filter.setCurrentIndex(idx)
                    self.combo_member_filter.blockSignals(False)
            self._sync_proxy_radios(mode)
        finally:
            self._syncing_member_filter = False

    def _apply_member_filter_mode(self, mode: str, uncheck_on_custom: bool = False):
        if not hasattr(self, "table_members"):
            return
        for row in range(self.table_members.rowCount()):
            cell_w = self.table_members.cellWidget(row, 0)
            if not cell_w:
                continue
            chk = cell_w.findChild(QCheckBox)
            if not chk:
                continue

            st_item = self.table_members.item(row, 3)
            st_code = str(st_item.data(Qt.ItemDataRole.UserRole) or "expired") if st_item else "expired"

            if mode == "all":
                chk.blockSignals(True)
                chk.setChecked(True)
                chk.blockSignals(False)
            elif mode == "active":
                chk.blockSignals(True)
                chk.setChecked(st_code == "active")
                chk.blockSignals(False)
            elif mode == "expired":
                chk.blockSignals(True)
                chk.setChecked(st_code == "expired")
                chk.blockSignals(False)
            elif mode == "custom" and uncheck_on_custom:
                chk.blockSignals(True)
                chk.setChecked(False)
                chk.blockSignals(False)

        self.update_selection_summary()

    def on_member_filter_changed(self, _index: int = -1):
        if getattr(self, "_syncing_member_filter", False):
            return
        mode = self._get_active_filter_mode()
        self._syncing_member_filter = True
        try:
            self._sync_proxy_radios(mode)
        finally:
            self._syncing_member_filter = False
        self._apply_member_filter_mode(mode, uncheck_on_custom=(mode == "custom"))

    def load_members(self):
        self._all_members = MemberService.get_all_members() or []
        self.populate_members_table(self._all_members)

    def populate_members_table(self, members):
        # Clean up any existing cell widgets to prevent duplicate or floating orphaned widgets
        for r in range(self.table_members.rowCount()):
            w = self.table_members.cellWidget(r, 0)
            if w:
                w.setParent(None)
                w.deleteLater()
            self.table_members.removeCellWidget(r, 0)
        self.table_members.clearContents()
        self.table_members.setRowCount(len(members))
        pal = ThemeManager.get_current_palette()
        mode = self._get_active_filter_mode()

        for row, m in enumerate(members):
            chk = QCheckBox()
            status_code = self._resolve_member_status(m)
            if mode == "active":
                should_check = status_code == "active"
            elif mode == "expired":
                should_check = status_code == "expired"
            elif mode == "custom":
                should_check = False
            else:
                should_check = True

            chk.setCursor(Qt.CursorShape.PointingHandCursor)
            chk.setChecked(should_check)
            chk.stateChanged.connect(lambda _, mid=m.id: self.on_member_check_changed(mid))

            chk_w = QWidget()
            chk_w.setStyleSheet("background: transparent;")
            ch_lay = QHBoxLayout(chk_w)
            ch_lay.setContentsMargins(0, 0, 0, 0)
            ch_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ch_lay.addWidget(chk)

            self.table_members.setCellWidget(row, 0, chk_w)

            name_item = QTableWidgetItem(m.full_name or "-")
            name_item.setData(Qt.ItemDataRole.UserRole, m.membership_expire_shamsi or "")
            name_item.setData(Qt.ItemDataRole.UserRole + 1, getattr(m, "id", None))
            name_item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            self.table_members.setItem(row, 1, name_item)

            phone_item = QTableWidgetItem(m.phone or "-")
            phone_item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            phone_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_members.setItem(row, 2, phone_item)

            status_str, status_color = self._status_display_meta(status_code, pal)
            st_item = QTableWidgetItem(status_str)
            st_item.setData(Qt.ItemDataRole.UserRole, status_code)
            st_item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            st_item.setForeground(QBrush(QColor(status_color)))
            self.table_members.setItem(row, 3, st_item)

        self.update_selection_summary()

    def filter_members_selection(self, checked: bool = True):
        if getattr(self, "_syncing_member_filter", False):
            return
        sender = self.sender()
        if isinstance(sender, QRadioButton) and not checked:
            return
        if self.rb_all.isChecked():
            mode = "all"
        elif self.rb_active.isChecked():
            mode = "active"
        elif getattr(self, "rb_expired", None) is not None and self.rb_expired.isChecked():
            mode = "expired"
        else:
            mode = "custom"
        self._set_member_filter_silent(mode)
        self._apply_member_filter_mode(mode, uncheck_on_custom=False)

    def deselect_all_members(self):
        """Unchecks all members in the table and activates custom mode for selective manual picking."""
        self._set_member_filter_silent("custom")
        self._apply_member_filter_mode("custom", uncheck_on_custom=True)

    def on_member_check_changed(self, mid):
        # Toggling any individual row switches filter silently to 'custom' without clearing other rows
        if self._get_active_filter_mode() != "custom" or not self.rb_custom.isChecked():
            self._set_member_filter_silent("custom")
        self.update_selection_summary()

    def update_selection_summary(self):
        selected_count = 0
        for row in range(self.table_members.rowCount()):
            cell_w = self.table_members.cellWidget(row, 0)
            if cell_w:
                chk = cell_w.findChild(QCheckBox)
                if chk and chk.isChecked():
                    selected_count += 1

        if selected_count == 1:
            self.lbl_selection_summary.setText("۱ نفر")
            self.lbl_selection_summary.setVisible(True)
            self.btn_send_broadcast.setText("🚀  ارسال پیامک به ۱ ورزشکار")
            self.btn_send_broadcast.setEnabled(True)
        elif selected_count > 1:
            self.lbl_selection_summary.setText(f"{selected_count} نفر")
            self.lbl_selection_summary.setVisible(True)
            self.btn_send_broadcast.setText(f"🚀  ارسال پیامک گروهی به {selected_count} ورزشکار")
            self.btn_send_broadcast.setEnabled(True)
        else:
            self.lbl_selection_summary.setText("")
            self.lbl_selection_summary.setVisible(False)
            self.btn_send_broadcast.setText("🚀  ارسال پیامک")
            self.btn_send_broadcast.setEnabled(False)
        self.update_preview()

    def search_members_table(self, query):
        q = query.strip().lower()
        for row in range(self.table_members.rowCount()):
            name_it = self.table_members.item(row, 1)
            phone_it = self.table_members.item(row, 2)
            name_txt = name_it.text().lower() if name_it else ""
            phone_txt = phone_it.text().lower() if phone_it else ""
            matched = (q in name_txt or q in phone_txt) if q else True
            self.table_members.setRowHidden(row, not matched)

    def get_selected_recipients(self):
        recipients = []
        for row in range(self.table_members.rowCount()):
            if self.table_members.isRowHidden(row):
                continue
            cell_w = self.table_members.cellWidget(row, 0)
            if not cell_w:
                continue
            chk = cell_w.findChild(QCheckBox)
            if chk and chk.isChecked():
                name_it = self.table_members.item(row, 1)
                phone_it = self.table_members.item(row, 2)
                if name_it and phone_it and phone_it.text().strip():
                    recipients.append({
                        "member_id": name_it.data(Qt.ItemDataRole.UserRole + 1),
                        "name": name_it.text().strip(),
                        "phone": phone_it.text().strip(),
                        "expire_shamsi": str(name_it.data(Qt.ItemDataRole.UserRole) or "").strip(),
                    })
        return recipients

    def execute_broadcast_send(self):
        recipients = self.get_selected_recipients()
        if not recipients:
            QMessageBox.warning(self, "خطا", "هیچ ورزشکاری برای ارسال پیامک انتخاب نشده است.")
            return

        tpl_key = self.combo_templates.currentData() or "custom"

        # Smart duplicate SMS guard BEFORE balance check and final confirmation
        duplicates = []
        if hasattr(SmsService, "find_recent_duplicate_recipients"):
            try:
                duplicates = SmsService.find_recent_duplicate_recipients(recipients, tpl_key) or []
            except Exception:
                duplicates = []

        if duplicates:
            from nemov.views.components.duplicate_sms_dialog import DuplicateSmsWarningDialog
            dlg = DuplicateSmsWarningDialog(
                duplicates=duplicates,
                total_selected=len(recipients),
                message_type=tpl_key,
                parent=self,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            recipients = dlg.filter_recipients(recipients)
            if not recipients:
                QMessageBox.information(
                    self,
                    "لغو ارسال",
                    "تمام ورزشکاران انتخاب‌شده پیامک تکراری داشتند و برای ارسال تایید نشدند.",
                )
                return

        balance = self._balance_data.get("remaining", 0)
        needed = len(recipients)
        if balance < needed:
            QMessageBox.warning(
                self,
                "عدم موجودی کافی",
                f"اعتبار باقیمانده شما {balance} پیامک است اما برای ارسال به {needed} نفر نیاز به شارژ دارید.\n"
                "لطفاً نسبت به شارژ بسته پیامکی اقدام فرمایید."
            )
            return

        confirm = QMessageBox.question(
            self,
            "تایید نهایی ارسال پیامک",
            f"آیا از ارسال پیامک به {needed} نفر از ورزشکاران اطمینان دارید؟\n"
            f"پس از ارسال، تعداد {needed} عدد از موجودی پیامک شما کسر خواهد شد.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        tpl_info = DEFAULT_SMS_TEMPLATES.get(tpl_key, DEFAULT_SMS_TEMPLATES.get("holiday", {}))
        template_id = tpl_info.get("template_id")
        gym_name = SmsService.get_gym_name()
        today_shamsi = get_today_shamsi()
        custom_tui_date = self.input_tuition_date.text().strip() if hasattr(self, "input_tuition_date") else ""

        # Parameter builder for verify endpoint
        def build_params(rec):
            m_name = rec.get("name", "ورزشکار") if isinstance(rec, dict) else str(rec)
            m_exp = (rec.get("expire_shamsi", "") if isinstance(rec, dict) else "") or today_shamsi
            if tpl_key == "holiday":
                return [
                    {"name": "GYM", "value": gym_name},
                    {"name": "DATE", "value": self.input_dyn_date.text().strip() or "فردا"},
                    {"name": "REASON", "value": self.input_dyn_reason.text().strip() or "تعطیلات رسمی"}
                ]
            if tpl_key == "tuition":
                return [
                    {"name": "NAME", "value": m_name},
                    {"name": "DATE", "value": custom_tui_date or m_exp},
                    {"name": "GYM", "value": gym_name},
                ]
            if tpl_key in ("welcome", "birthday"):
                return [
                    {"name": "NAME", "value": m_name},
                    {"name": "GYM", "value": gym_name},
                ]
            # hours
            days_val = self.combo_hours_days.currentText().strip() or "شنبه تا پنجشنبه"
            women_val = self.combo_hours_women.currentText().strip() or "۸ الی ۱۲ و ۱۵ الی ۱۹"
            men_val = self.combo_hours_men.currentText().strip() or "۱۲ الی ۱۵ و ۱۹ الی ۲۳"
            note_val = self.input_hours_note.text().strip() or "-"
            return [
                {"name": "GYM", "value": gym_name},
                {"name": "DAYS", "value": days_val},
                {"name": "WOMEN", "value": women_val},
                {"name": "MEN", "value": men_val},
                {"name": "NOTE", "value": note_val}
            ]

        def build_message(rec):
            m_name = rec.get("name", "ورزشکار") if isinstance(rec, dict) else str(rec)
            m_exp = (rec.get("expire_shamsi", "") if isinstance(rec, dict) else "") or today_shamsi
            if tpl_key == "holiday":
                d_val = self.input_dyn_date.text().strip() or "فردا"
                r_val = self.input_dyn_reason.text().strip() or "تعطیلات رسمی"
                return f"ورزشکار محترم باشگاه {gym_name}، به اطلاع می‌رساند باشگاه در تاریخ {d_val} به علت {r_val} تعطیل می‌باشد."
            if tpl_key == "tuition":
                return (
                    f"ورزشکار گرامی {m_name}، اعتبار دوره عضویت شما در تاریخ {custom_tui_date or m_exp} به پایان می‌رسد. "
                    f"جهت تمدید دوره، به مدیریت باشگاه مراجعه فرمایید. باشگاه {gym_name}"
                )
            if tpl_key == "welcome":
                return (
                    f"ورزشکار گرامی {m_name}، ثبت‌نام شما در باشگاه {gym_name} با موفقیت انجام شد. "
                    f"از همراهی شما سپاسگزاریم"
                )
            if tpl_key == "birthday":
                return f"ورزشکار گرامی {m_name}، زادروزتان خجسته باد! با آرزوی تندرستی، باشگاه ورزشی {gym_name}"
            days_val = self.combo_hours_days.currentText().strip() or "شنبه تا پنجشنبه"
            women_val = self.combo_hours_women.currentText().strip() or "۸ الی ۱۲ و ۱۵ الی ۱۹"
            men_val = self.combo_hours_men.currentText().strip() or "۱۲ الی ۱۵ و ۱۹ الی ۲۳"
            note_val = self.input_hours_note.text().strip() or "-"
            return (
                f"ورزشکار محترم، زمان‌بندی جدید سانس‌های باشگاه ورزشی {gym_name}:\n"
                f"روزها: {days_val}\n"
                f"بانوان: {women_val}\n"
                f"آقایان: {men_val}\n"
                f"توضیحات: {note_val}"
            )

        msg_text = self.lbl_preview_msg.text()

        self.btn_send_broadcast.setEnabled(False)
        self.progress_bar.setVisible(True)
        self._adjust_responsive_phone_size()
        self.progress_bar.setMaximum(len(recipients))
        self.progress_bar.setValue(0)

        self.send_thread = SmsSendBatchThread(
            recipients=recipients,
            template_id=template_id,
            parameters_builder=build_params,
            message_text=msg_text,
            message_type=tpl_key,
            message_builder=build_message,
        )
        self.send_thread.progress_signal.connect(self.on_send_progress)
        self.send_thread.finished_signal.connect(self.on_send_finished)
        self.send_thread.start()

    def on_send_progress(self, curr, total, name):
        self.progress_bar.setValue(curr)
        self.btn_send_broadcast.setText(f"در حال ارسال ({curr}/{total})...")

    def on_send_finished(self, succ, fail, rem_balance):
        self.progress_bar.setVisible(False)
        self._adjust_responsive_phone_size()
        self.btn_send_broadcast.setEnabled(True)
        self.update_selection_summary()
        self.refresh_balance()
        self.load_history()

        if fail == 0:
            QMessageBox.information(self, "موفقیت", f"✅ پیامک با موفقیت به تمام {succ} ورزشکار ارسال گردید.")
        else:
            QMessageBox.warning(self, "گزارش ارسال", f"ارسال به {succ} نفر موفق و به {fail} نفر ناموفق بود.\nاعتبار باقیمانده: {rem_balance}")

    # =========================================================================
    # Automated Settings Persistence
    # =========================================================================

    @staticmethod
    def _is_cloud_sync_allowed_in_env() -> bool:
        return not (
            os.environ.get("NEMOV_TEST_DB_PATH")
            and os.environ.get("NEMOV_ENABLE_CLOUD_SYNC_IN_TESTS") != "1"
        )

    def _apply_cloud_sync_pill_style(self, pal=None) -> None:
        if not hasattr(self, "lbl_cloud_sync_pill") or self.lbl_cloud_sync_pill is None:
            return
        if pal is None:
            pal = ThemeManager.get_current_palette()
        if getattr(self, "_cloud_sync_active", False):
            bg, fg, bd, _ = ThemeManager.get_tone_colors("emerald", pal)
        else:
            bg, fg, bd, _ = ThemeManager.get_tone_colors("amber", pal)
        self.lbl_cloud_sync_pill.setStyleSheet(f"""
            QLabel#lblCloudSyncPill {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {bd};
                border-radius: 12px;
                padding: 4px 12px;
                font-size: 11px;
                font-weight: bold;
            }}
        """)

    def _refresh_cloud_sync_pill(self, last_ok_utc: str = "") -> None:
        self._cloud_sync_active = bool(str(last_ok_utc or "").strip())
        if not hasattr(self, "lbl_cloud_sync_pill") or self.lbl_cloud_sync_pill is None:
            return
        if self._cloud_sync_active:
            self.lbl_cloud_sync_pill.setText("همگام با سرور • ارسال خودکار حتی هنگام خاموشی لپ‌تاپ")
        else:
            self.lbl_cloud_sync_pill.setText("در انتظار همگام‌سازی با سرور")
        self._apply_cloud_sync_pill_style()

    def _load_auto_settings_from_db(self) -> None:
        session = SessionLocal()
        try:
            w_flag = session.query(SystemSetting).filter_by(key="sms_auto_welcome_enabled").first()
            self.chk_auto_welcome.setChecked(bool(w_flag and w_flag.value == "1"))

            b_flag = session.query(SystemSetting).filter_by(key="sms_auto_birthday_enabled").first()
            self.chk_auto_birthday.setChecked(bool(b_flag and b_flag.value == "1"))

            t_flag = session.query(SystemSetting).filter_by(key="sms_auto_tuition_enabled").first()
            self.chk_auto_tuition.setChecked(bool(t_flag and t_flag.value == "1"))

            t_days = session.query(SystemSetting).filter_by(key="sms_auto_tuition_days").first()
            if t_days and t_days.value:
                idx = self.combo_tuition_days.findData(t_days.value)
                if idx >= 0:
                    self.combo_tuition_days.setCurrentIndex(idx)

            send_hour = session.query(SystemSetting).filter_by(key="sms_auto_send_hour").first()
            if hasattr(self, "combo_send_hour"):
                target_hour = str(send_hour.value).strip() if (send_hour and send_hour.value) else "9"
                h_idx = self.combo_send_hour.findData(target_hour)
                if h_idx < 0:
                    h_idx = self.combo_send_hour.findData("9")
                if h_idx >= 0:
                    self.combo_send_hour.setCurrentIndex(h_idx)

            last_ok = session.query(SystemSetting).filter_by(key="sms_cloud_sync_last_ok_utc").first()
            self._refresh_cloud_sync_pill(last_ok.value if last_ok else "")
        except Exception:
            pass
        finally:
            session.close()

    def _on_auto_settings_cloud_synced(self, res: dict) -> None:
        try:
            if isinstance(res, dict) and res.get("success"):
                self._load_auto_settings_from_db()
        except RuntimeError:
            pass

    def load_auto_settings(self):
        self._load_auto_settings_from_db()
        if not self._is_cloud_sync_allowed_in_env():
            return
        prev_worker = getattr(self, "_auto_settings_pull_worker", None)
        if prev_worker is not None and prev_worker.isRunning():
            return
        try:
            from nemov.services.member_cloud_sync_service import MemberCloudSyncWorker
            self._auto_settings_pull_worker = MemberCloudSyncWorker(
                mode="settings",
                push_local=False,
                parent=self,
            )
            self._auto_settings_pull_worker.finished_signal.connect(self._on_auto_settings_cloud_synced)
            self._auto_settings_pull_worker.start()
        except Exception:
            pass

    def save_auto_settings(self):
        session = SessionLocal()
        try:
            from nemov.services.member_cloud_sync_service import get_iso_utc
            w_val = "1" if self.chk_auto_welcome.isChecked() else "0"
            b_val = "1" if self.chk_auto_birthday.isChecked() else "0"
            t_val = "1" if self.chk_auto_tuition.isChecked() else "0"
            days_val = str(self.combo_tuition_days.currentData() or "1")
            hour_val = str(self.combo_send_hour.currentData() or "9") if hasattr(self, "combo_send_hour") else "9"
            updated_at_utc = get_iso_utc()

            for k, v in [
                ("sms_auto_welcome_enabled", w_val),
                ("sms_auto_birthday_enabled", b_val),
                ("sms_auto_tuition_enabled", t_val),
                ("sms_auto_tuition_days", days_val),
                ("sms_auto_send_hour", hour_val),
                ("sms_auto_settings_updated_at_utc", updated_at_utc),
            ]:
                s = session.query(SystemSetting).filter_by(key=k).first()
                if s:
                    s.value = v
                else:
                    session.add(SystemSetting(key=k, value=v))

            session.commit()
            if self._is_cloud_sync_allowed_in_env():
                try:
                    from nemov.services.member_cloud_sync_service import MemberCloudSyncWorker
                    prev_push = getattr(self, "_auto_settings_push_worker", None)
                    if prev_push is None or not prev_push.isRunning():
                        self._auto_settings_push_worker = MemberCloudSyncWorker(
                            mode="settings",
                            push_local=True,
                            parent=self,
                        )
                        self._auto_settings_push_worker.finished_signal.connect(self._on_auto_settings_cloud_synced)
                        self._auto_settings_push_worker.start()
                except Exception:
                    pass
            QMessageBox.information(self, "موفقیت", "تنظیمات ارسال خودکار پیامک با موفقیت ذخیره شد.")
        except Exception as e:
            session.rollback()
            QMessageBox.critical(self, "خطا", f"خطا در ذخیره تنظیمات: {e}")
        finally:
            session.close()

    def run_automated_check_now(self):
        self.btn_run_check_now.setEnabled(False)
        self.btn_run_check_now.setText("در حال بررسی...")

        b_count = 0
        t_count = 0
        failed_low_credit = 0
        offline_delegated = False

        try:
            if SmsService.is_cloud_auto_sms_active():
                cloud_res = SmsService.trigger_cloud_auto_sms_now()
                if isinstance(cloud_res, dict) and cloud_res.get("success"):
                    try:
                        if hasattr(SmsService, "sync_cloud_history_to_local"):
                            SmsService.sync_cloud_history_to_local()
                    except Exception:
                        pass
                    b_count = int(cloud_res.get("birthday_sent") or 0)
                    t_count = int(cloud_res.get("tuition_sent") or 0)
                    failed_low_credit = int(cloud_res.get("failed_low_credit") or 0)
                else:
                    r_bday = SmsService.check_and_send_automated_birthdays()
                    r_tui = SmsService.check_and_send_automated_tuitions()
                    if r_bday.get("delegated_to_cloud") or r_tui.get("delegated_to_cloud"):
                        offline_delegated = True
                    else:
                        b_count = int(r_bday.get("sent_count", 0) or 0)
                        t_count = int(r_tui.get("sent_count", 0) or 0)
            else:
                r_bday = SmsService.check_and_send_automated_birthdays()
                r_tui = SmsService.check_and_send_automated_tuitions()
                b_count = int(r_bday.get("sent_count", 0) or 0)
                t_count = int(r_tui.get("sent_count", 0) or 0)
        finally:
            self.btn_run_check_now.setEnabled(True)
            self.btn_run_check_now.setText("⚡  بررسی و ارسال پیام‌های امروز هم‌اکنون")

        self.refresh_balance()

        if offline_delegated:
            QMessageBox.information(
                self,
                "نتیجه بررسی خودکار",
                "اتصال به سرور برای بررسی ابری برقرار نشد.\n"
                "ارسال خودکار بر عهده سرور است؛ پس از اتصال اینترنت دوباره تلاش کنید یا منتظر اجرای خودکار سرور بمانید.",
            )
            return

        msg = (
            f"بررسی با موفقیت انجام شد:\n"
            f"• پیامک‌های تبریک تولد امروز: {b_count} عدد\n"
            f"• پیامک‌های سررسید شهریه امروز: {t_count} عدد"
        )
        if failed_low_credit > 0:
            msg += f"\n• پیامک‌های ارسال‌نشده به علت کمبود اعتبار: {failed_low_credit} عدد"
        QMessageBox.information(self, "نتیجه بررسی خودکار", msg)

    def on_tab_changed(self, index: int):
        if index == 2:  # Tab 3: SMS History
            self.load_history()

    # =========================================================================
    # History Log Loader
    # =========================================================================

    def load_history(self):
        # Show instant local unified history first, then refresh with cloud sync in background
        if hasattr(SmsService, "get_unified_history"):
            try:
                local_logs = SmsService.get_unified_history(limit=200, sync_cloud=False)
                if local_logs:
                    self.populate_history_table(local_logs)
            except Exception:
                pass
        self.btn_refresh_history.setEnabled(False)
        self.btn_refresh_history.setText("در حال دریافت")
        self.hist_thread = SmsHistoryThread(limit=200, sync_cloud=True)
        self.hist_thread.finished_signal.connect(self.on_history_received)
        self.hist_thread.start()

    def on_history_received(self, logs: list):
        self.btn_refresh_history.setEnabled(True)
        self.btn_refresh_history.setText("🔄 بازخوانی گزارش‌ها")
        self.populate_history_table(logs)

    def populate_history_table(self, logs: list):
        self.table_history.setRowCount(len(logs))
        pal = ThemeManager.get_current_palette()
        sim_col = "#60A5FA" if pal.is_dark else "#2563EB"
        ok_col = "#34D399" if pal.is_dark else "#059669"
        fail_col = "#F87171" if pal.is_dark else "#DC2626"

        for row, l in enumerate(logs):
            item_idx = QTableWidgetItem(str(row + 1))
            item_idx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_history.setItem(row, 0, item_idx)

            date_display = str(l.get("sent_at_display") or l.get("date_shamsi") or l.get("sent_at_shamsi") or "-").strip() or "-"
            date_item_text = f"\u200e{date_display}\u200e" if date_display != "-" else "-"
            item_date = QTableWidgetItem(date_item_text)
            item_date.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_history.setItem(row, 1, item_date)

            name_val = l.get("member_name") or l.get("recipient_name") or "-"
            item_name = QTableWidgetItem(str(name_val))
            item_name.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_history.setItem(row, 2, item_name)

            phone_val = str(l.get("recipient") or l.get("recipient_phone") or "-").strip() or "-"
            phone_item_text = f"\u200e{phone_val}\u200e" if phone_val != "-" else "-"
            item_phone = QTableWidgetItem(phone_item_text)
            item_phone.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_history.setItem(row, 3, item_phone)

            m_type = l.get("message_type") or l.get("type") or "custom"
            type_label = l.get("message_type_fa") or (
                SmsService.get_message_type_label_fa(m_type)
                if hasattr(SmsService, "get_message_type_label_fa")
                else ""
            )
            if not type_label:
                if m_type == "birthday":
                    type_label = "تبریک تولد"
                elif m_type == "tuition":
                    type_label = "یادآوری شهریه"
                elif m_type == "holiday":
                    type_label = "اعلام تعطیلی باشگاه"
                elif m_type == "hours":
                    type_label = "تغییر ساعات کاری"
                elif m_type == "welcome":
                    type_label = "خوش‌آمدگویی"
                else:
                    type_label = "پیام آزاد"

            item_type = QTableWidgetItem(str(type_label))
            item_type.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_history.setItem(row, 4, item_type)

            detail = str(l.get("detail") or "")
            raw_status = str(l.get("status") or "sent").strip().lower()
            is_sim = "آزمایشی" in detail or "شبیه‌ساز" in detail or raw_status in ("simulated", "sandbox")
            is_fail = raw_status in ("failed", "error")
            if is_sim:
                status_text = "آزمایشی"
                st_code = "simulated"
                st_col = sim_col
            elif is_fail:
                status_text = "ناموفق"
                st_code = "failed"
                st_col = fail_col
            else:
                status_text = "ارسال موفق"
                st_code = "sent"
                st_col = ok_col
            st_item = QTableWidgetItem(status_text)
            st_item.setData(Qt.ItemDataRole.UserRole, st_code)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            st_item.setForeground(QBrush(QColor(st_col)))
            self.table_history.setItem(row, 5, st_item)
