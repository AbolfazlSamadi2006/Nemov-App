#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Modal dialog for securely changing the coach's mobile number via SMS OTP verification."""

from __future__ import annotations

import re

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from nemov.services.sms_service import SmsService
from nemov.utils.rate_limiter import get_remaining_cooldown
from nemov.utils.theme_manager import ThemeManager
from nemov.utils.ui_scaling import compute_responsive_size

_PERSIAN_TRANS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_ASCII_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _to_fa_digits(val: object) -> str:
    return str(val if val is not None else "").translate(_PERSIAN_TRANS)


def _normalize_digits(val: object) -> str:
    return str(val if val is not None else "").translate(_ASCII_TRANS)


class _SendPhoneOtpWorker(QThread):
    """Background worker dispatching OTP SMS via SmsService without freezing the UI."""

    finished_signal = pyqtSignal(bool, str, str)  # ok, message, normalized_phone

    def __init__(self, phone: str, trainer_name: str, parent=None):
        super().__init__(parent)
        self.phone = phone
        self.trainer_name = trainer_name or "مربی"

    def run(self):
        ok, msg = SmsService.send_otp_sms(
            recipient_phone=self.phone,
            recipient_name=self.trainer_name,
        )
        self.finished_signal.emit(bool(ok), str(msg or ""), self.phone)


class ChangePhoneDialog(QDialog):
    """Guides the coach through entering a new mobile number and verifying it via 5-digit OTP."""

    def __init__(self, current_phone: str = "", trainer_name: str = "مربی", parent=None):
        super().__init__(parent)
        self.setWindowTitle("تغییر و تایید شماره موبایل مربی")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setModal(True)

        self.current_phone = SmsService.normalize_phone_number(current_phone or "")
        self._current_display = self.current_phone or (str(current_phone).strip() if current_phone else "") or "ثبت نشده"
        self.trainer_name = (trainer_name or "مربی").strip()
        self.verified_phone: str = ""

        self._sent_phone: str = ""
        self._in_flight: bool = False
        self._has_sent_once: bool = False
        self._cooldown_remaining: int = 0
        self._worker: _SendPhoneOtpWorker | None = None

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(1000)
        self._countdown_timer.timeout.connect(self._on_countdown_tick)

        dlg_w, dlg_h = compute_responsive_size(490, 445, widget=self, min_w=380, min_h=390)
        self.setFixedSize(dlg_w, dlg_h)

        self._build_ui()
        self._apply_theme()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 18)
        outer.setSpacing(12)

        # Current phone info strip
        self.curr_card = QFrame()
        self.curr_card.setObjectName("changePhoneCurrCard")
        curr_layout = QHBoxLayout(self.curr_card)
        curr_layout.setContentsMargins(12, 9, 12, 9)
        self.lbl_curr_caption = QLabel("شماره فعلی ثبت‌شده:")
        self.lbl_curr_value = QLabel(self._current_display)
        self.lbl_curr_value.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        curr_layout.addWidget(self.lbl_curr_caption)
        curr_layout.addStretch()
        curr_layout.addWidget(self.lbl_curr_value)
        outer.addWidget(self.curr_card)

        # New phone + Send OTP button
        self.lbl_new_phone = QLabel("شماره موبایل جدید:")
        outer.addWidget(self.lbl_new_phone)

        new_row = QHBoxLayout()
        new_row.setSpacing(8)
        self.txt_new_phone = QLineEdit()
        self.txt_new_phone.setFixedHeight(38)
        self.txt_new_phone.setMaxLength(11)
        self.txt_new_phone.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_new_phone.setPlaceholderText("مثال: 09123456789")
        self.txt_new_phone.textChanged.connect(self._on_phone_text_changed)

        self.btn_send_otp = QPushButton("ارسال کد تایید")
        self.btn_send_otp.setFixedHeight(38)
        self.btn_send_otp.setFixedWidth(172)
        self.btn_send_otp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send_otp.clicked.connect(self._on_send_otp_clicked)

        new_row.addWidget(self.txt_new_phone, 1)
        new_row.addWidget(self.btn_send_otp, 0)
        outer.addLayout(new_row)

        # Status / feedback banner
        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setVisible(False)
        outer.addWidget(self.lbl_status)

        # 5-digit OTP input
        self.lbl_otp = QLabel("کد تایید ۵ رقمی ارسال‌شده:")
        outer.addWidget(self.lbl_otp)

        self.txt_otp = QLineEdit()
        self.txt_otp.setFixedHeight(42)
        self.txt_otp.setMaxLength(5)
        self.txt_otp.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_otp.setPlaceholderText("کد ۵ رقمی")
        self.txt_otp.setEnabled(False)
        self.txt_otp.textChanged.connect(self._sync_verify_enabled)
        self.txt_otp.returnPressed.connect(self._on_verify_clicked)
        outer.addWidget(self.txt_otp)

        self.lbl_hint = QLabel("تا زمانی که کد ۵ رقمی تایید نشود، شماره قبلی تغییر نمی‌کند.")
        self.lbl_hint.setWordWrap(True)
        outer.addWidget(self.lbl_hint)

        outer.addStretch()

        # Action row
        act_row = QHBoxLayout()
        act_row.setSpacing(10)

        self.btn_verify = QPushButton("✓ تایید و ثبت شماره جدید")
        self.btn_verify.setFixedHeight(40)
        self.btn_verify.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_verify.setEnabled(False)
        self.btn_verify.clicked.connect(self._on_verify_clicked)

        self.btn_cancel = QPushButton("انصراف")
        self.btn_cancel.setFixedHeight(40)
        self.btn_cancel.setFixedWidth(100)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)

        act_row.addWidget(self.btn_verify, 1)
        act_row.addWidget(self.btn_cancel, 0)
        outer.addLayout(act_row)

    def _apply_theme(self):
        pal = ThemeManager.get_current_palette()
        _, _, b_bd, _ = ThemeManager.get_tone_colors("blue", pal)

        self.setStyleSheet(
            f"QDialog {{ background-color: {pal.bg_card}; color: {pal.text_primary}; font-family: Vazirmatn; }}"
        )
        self.curr_card.setStyleSheet(
            f"QFrame#changePhoneCurrCard {{ background-color: {pal.bg_surface}; "
            f"border: 1px solid {pal.border}; border-radius: 8px; }}"
        )
        self.lbl_curr_caption.setStyleSheet(
            f"font-size: 12px; color: {pal.text_secondary}; background: transparent; border: none;"
        )
        self.lbl_curr_value.setStyleSheet(
            f"font-size: 12.5px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
        )
        lbl_style = f"font-size: 12px; font-weight: bold; color: {pal.text_secondary}; background: transparent;"
        self.lbl_new_phone.setStyleSheet(lbl_style)
        self.lbl_otp.setStyleSheet(lbl_style)
        self.lbl_hint.setStyleSheet(f"font-size: 11px; color: {pal.text_muted}; background: transparent;")

        self.txt_new_phone.setStyleSheet(
            f"QLineEdit {{ background-color: {pal.input_bg}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.input_border}; border-radius: 7px; padding: 0 10px; font-size: 13px; }}"
            f"QLineEdit:focus {{ border-color: {pal.input_focus_border}; }}"
        )
        self.txt_otp.setStyleSheet(
            f"QLineEdit {{ background-color: {pal.input_bg}; color: {pal.text_primary}; "
            f"border: 1.5px solid {b_bd}; border-radius: 8px; font-size: 17px; font-weight: bold; }}"
            f"QLineEdit:disabled {{ background-color: {pal.bg_surface}; color: {pal.text_muted}; border-color: {pal.border}; }}"
        )
        self._style_send_button()
        self.btn_verify.setStyleSheet(
            "QPushButton { background-color: #10B981; color: #FFFFFF; border: none; "
            "border-radius: 8px; font-size: 12.5px; font-weight: bold; padding: 0 16px; }"
            "QPushButton:hover { background-color: #059669; }"
            f"QPushButton:disabled {{ background-color: {pal.bg_surface}; color: {pal.text_muted}; "
            f"border: 1px solid {pal.border_light}; }}"
        )
        self.btn_cancel.setStyleSheet(
            f"QPushButton {{ background-color: {pal.btn_sec_bg}; color: {pal.btn_sec_text}; "
            f"border: 1px solid {pal.btn_sec_border}; border-radius: 8px; font-size: 12px; font-weight: bold; }}"
            f"QPushButton:hover {{ background-color: {pal.btn_sec_hover}; color: {pal.text_primary}; }}"
        )

    def _style_send_button(self):
        pal = ThemeManager.get_current_palette()
        self.btn_send_otp.setStyleSheet(
            f"QPushButton {{ background-color: {pal.primary}; color: #FFFFFF; border: none; "
            f"border-radius: 7px; font-size: 11.5px; font-weight: bold; padding: 0 10px; }}"
            f"QPushButton:hover {{ opacity: 0.92; }}"
            f"QPushButton:disabled {{ background-color: {pal.bg_surface}; color: {pal.text_muted}; "
            f"border: 1px solid {pal.border_light}; }}"
        )

    def _show_status(self, message: str, tone: str = "info"):
        pal = ThemeManager.get_current_palette()
        bg, fg, bd, _ = ThemeManager.get_tone_colors(tone, pal)
        self.lbl_status.setText(_to_fa_digits(message))
        self.lbl_status.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            f"border-radius: 7px; padding: 7px 11px; font-size: 11.5px; font-weight: bold;"
        )
        self.lbl_status.setVisible(True)

    def _start_countdown(self, seconds: int):
        sec = max(1, int(seconds))
        self._cooldown_remaining = sec
        self.btn_send_otp.setEnabled(False)
        self.btn_send_otp.setText(f"ارسال مجدد کد ({_to_fa_digits(sec)} ثانیه)")
        if not self._countdown_timer.isActive():
            self._countdown_timer.start()

    def _stop_countdown(self, reset_label: bool = True):
        if self._countdown_timer.isActive():
            self._countdown_timer.stop()
        self._cooldown_remaining = 0
        if not self._in_flight:
            self.btn_send_otp.setEnabled(True)
            if reset_label:
                self.btn_send_otp.setText("ارسال مجدد کد" if self._has_sent_once else "ارسال کد تایید")

    def _on_countdown_tick(self):
        if self._in_flight:
            return
        self._cooldown_remaining -= 1
        if self._cooldown_remaining > 0:
            self.btn_send_otp.setEnabled(False)
            self.btn_send_otp.setText(f"ارسال مجدد کد ({_to_fa_digits(self._cooldown_remaining)} ثانیه)")
        else:
            self._stop_countdown(reset_label=True)

    def _on_phone_text_changed(self, _text: str):
        clean = SmsService.normalize_phone_number(self.txt_new_phone.text())
        if not self._sent_phone or clean != self._sent_phone:
            self.txt_otp.setEnabled(False)
            self.btn_verify.setEnabled(False)
            self._has_sent_once = False
            if not self._in_flight:
                rem = int(get_remaining_cooldown(f"otp:{clean}") or 0) if (len(clean) == 11 and clean.startswith("09")) else 0
                if rem > 0:
                    self._has_sent_once = True
                    self._start_countdown(rem)
                else:
                    self._stop_countdown(reset_label=True)
        else:
            self.txt_otp.setEnabled(True)
            self._sync_verify_enabled()

    def _sync_verify_enabled(self):
        code_digits = re.sub(r"\D", "", _normalize_digits(self.txt_otp.text()))
        clean_current = SmsService.normalize_phone_number(self.txt_new_phone.text())
        can_verify = bool(self._sent_phone and clean_current == self._sent_phone and len(code_digits) == 5)
        self.btn_verify.setEnabled(can_verify)

    def _extract_cooldown_seconds(self, phone: str, msg: str) -> int:
        rem = int(get_remaining_cooldown(f"otp:{phone}") or 0)
        if rem > 0:
            return rem
        norm = _normalize_digits(msg)
        if "ثانیه" in norm:
            m = re.search(r"(\d+)", norm)
            if m:
                return int(m.group(1))
        return 0

    def _on_send_otp_clicked(self):
        if self._in_flight or self._cooldown_remaining > 0:
            return

        raw = self.txt_new_phone.text().strip()
        if not raw:
            self._show_status("لطفاً شماره موبایل جدید را وارد کنید.", "rose")
            self.txt_new_phone.setFocus()
            return

        clean_phone = SmsService.normalize_phone_number(raw)
        if not clean_phone or not clean_phone.startswith("09") or len(clean_phone) != 11:
            self._show_status("شماره موبایل معتبر نیست (مثال صحیح: 09123456789).", "rose")
            self.txt_new_phone.setFocus()
            return

        if self.current_phone and clean_phone == self.current_phone:
            self._show_status("شماره جدید نمی‌تواند با شماره فعلی یکسان باشد.", "rose")
            self.txt_new_phone.setFocus()
            return

        self._in_flight = True
        self.btn_send_otp.setEnabled(False)
        self.btn_send_otp.setText("در حال ارسال کد...")

        self._worker = _SendPhoneOtpWorker(clean_phone, self.trainer_name, self)
        self._worker.finished_signal.connect(self._on_send_otp_finished)
        self._worker.start()

    def _on_send_otp_finished(self, ok: bool, msg: str, sent_phone: str):
        self._in_flight = False
        if ok:
            self._sent_phone = sent_phone
            self._has_sent_once = True
            self.txt_otp.setEnabled(True)
            self.txt_otp.clear()
            self.txt_otp.setFocus()
            self._show_status(f"✓ کد تایید ۵ رقمی به شماره {sent_phone} پیامک شد.", "emerald")
            rem = int(get_remaining_cooldown(f"otp:{sent_phone}") or 0)
            self._start_countdown(rem if rem > 0 else 60)
            self._sync_verify_enabled()
            return

        rem = self._extract_cooldown_seconds(sent_phone, msg)
        if rem > 0:
            self._has_sent_once = True
            self._start_countdown(rem)
        else:
            self._stop_countdown(reset_label=True)
        self._show_status(msg or "ارسال کد تایید ناموفق بود. لطفاً دوباره تلاش کنید.", "rose")

    def _on_verify_clicked(self):
        if not self._sent_phone:
            self._show_status("ابتدا کد تایید را به شماره جدید ارسال کنید.", "rose")
            return
        code = _normalize_digits(self.txt_otp.text()).strip()
        if len(code) != 5 or not code.isdigit():
            self._show_status("لطفاً کد تایید ۵ رقمی را کامل وارد کنید.", "rose")
            self.txt_otp.setFocus()
            return

        ok, msg = SmsService.verify_otp(self._sent_phone, code)
        if ok:
            self.verified_phone = self._sent_phone
            self.accept()
            return
        self._show_status(msg or "کد تایید نامعتبر است.", "rose")
        self.txt_otp.setFocus()
        self.txt_otp.selectAll()

    def done(self, result: int):
        if self._countdown_timer.isActive():
            self._countdown_timer.stop()
        super().done(result)

    def closeEvent(self, event):
        if self._countdown_timer.isActive():
            self._countdown_timer.stop()
        super().closeEvent(event)
