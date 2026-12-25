import webbrowser
from typing import Any, Dict, Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QSequentialAnimationGroup,
    QThread,
    QTimer,
    QUrl,
    QVariantAnimation,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QDesktopServices, QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from nemov.services.sms_service import SmsService
from nemov.utils.theme_manager import ThemeManager
from nemov.utils.ui_scaling import compute_responsive_size, create_transparent_scroll_area
from nemov.views.components.sms_recharge_dialog import (
    SmsRechargeDialog,
    _TopBadgeLabel,
    _parse_sms_count_input,
    _to_persian_num,
)


class CreateWalletTopupWorker(QThread):
    finished_signal = pyqtSignal(dict)

    def __init__(self, amount_toman: int, trainer_phone: Optional[str] = None):
        super().__init__()
        self.amount_toman = int(amount_toman)
        self.trainer_phone = trainer_phone

    def run(self):
        try:
            res = SmsService.create_wallet_topup_order(
                amount_toman=self.amount_toman,
                trainer_phone=self.trainer_phone,
            )
        except Exception as exc:
            res = {"success": False, "detail": f"خطا در ثبت سفارش شارژ کیف پول: {exc}"}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "detail": "پاسخ نامعتبر از سرور"})


class CheckWalletTopupStatusWorker(QThread):
    finished_signal = pyqtSignal(dict)

    def __init__(self, tx_id: str):
        super().__init__()
        self.tx_id = str(tx_id or "").strip()

    def run(self):
        try:
            res = SmsService.check_wallet_topup_status(tx_id=self.tx_id)
        except Exception as exc:
            res = {"success": False, "detail": f"خطا در استعلام وضعیت پرداخت: {exc}"}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "detail": "پاسخ نامعتبر از سرور"})


class WalletTopupDialog(QDialog):
    """
    Animated, physics-driven wallet top-up dialog backed by Zibal gateway.
    No discount code input; clean range hint only (10,000..1,000,000 Toman).
    3-page QStackedWidget:
      0 - Select amount & launch Zibal checkout
      1 - Waiting & live status polling (every 3s)
      2 - Payment success receipt (emits topup_completed(new_balance))
    """

    MIN_WALLET_TOMAN = 10_000
    MAX_WALLET_TOMAN = 1_000_000
    SLIDER_STEP_TOMAN = 10_000
    PRESET_AMOUNTS = (50_000, 100_000, 250_000, 500_000, 750_000)

    BOUNCE_KEYFRAMES = (1_000_000, 900_000, 1_000_000, 950_000, 1_000_000, 975_000, 1_000_000)
    BOUNCE_DURATIONS = (90, 110, 100, 95, 85, 80, 75)

    DEFAULT_HELPER_TEXT = "حداقل ۱۰,۰۰۰ و حداکثر ۱,۰۰۰,۰۰۰ تومان"

    topup_completed = pyqtSignal(int)

    def __init__(self, parent=None, current_balance: int = 0):
        super().__init__(parent)
        self.setWindowTitle("شارژ کیف پول")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        try:
            self.current_balance = max(0, int(current_balance or 0))
        except (TypeError, ValueError):
            self.current_balance = 0

        self.current_amount = 100_000
        self.is_valid = True
        self._badge_mode = "valid"
        self._displayed_amount = self.current_amount
        self.target_amount = self.current_amount
        self._current_order: Dict[str, Any] = {}
        self._has_emitted_topup = False

        # Animation & feedback-loop guards
        self._syncing_input = False
        self._animating_slider = False
        self._bouncing = False

        # Background workers & polling timer
        self._create_worker: Optional[CreateWalletTopupWorker] = None
        self._poll_worker: Optional[CheckWalletTopupStatusWorker] = None
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3000)
        self._poll_timer.timeout.connect(self._poll_payment_status)

        dlg_w, dlg_h = compute_responsive_size(580, 525, widget=self, min_w=380, min_h=380)
        self.resize(dlg_w, dlg_h)
        self.setMinimumSize(min(380, dlg_w), min(380, dlg_h))

        self._build_ui()
        self._setup_animations()
        self._apply_theme()

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

        self._sync_ui_for_valid_amount(100_000, animate_slider=False, animate_total=False, update_text=True)

    # =========================================================================
    # UI Construction
    # =========================================================================

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.stack = QStackedWidget(self)
        self.stack.setObjectName("walletTopupStack")

        self.page_select = self._build_select_page()
        self.page_waiting = self._build_waiting_page()
        self.page_success = self._build_success_page()

        self.stack.addWidget(self.page_select)
        self.stack.addWidget(self.page_waiting)
        self.stack.addWidget(self.page_success)

        root.addWidget(self.stack)

    def _build_select_page(self) -> QWidget:
        page = QWidget()
        page_lay = QVBoxLayout(page)
        page_lay.setContentsMargins(20, 14, 20, 16)
        page_lay.setSpacing(10)

        content = QWidget()
        content.setObjectName("walletTopupContent")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(11)

        # Header
        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(2)
        self.lbl_title = QLabel("شارژ کیف پول")
        self.lbl_subtitle = QLabel("افزایش اعتبار نقدی جهت خرید آنی بسته‌های پیامکی از طریق درگاه زیبال")
        hdr_col.addWidget(self.lbl_title)
        hdr_col.addWidget(self.lbl_subtitle)
        lay.addLayout(hdr_col)

        # Balance Preview Card
        self.balance_card = QFrame()
        self.balance_card.setObjectName("walletBalancePreviewCard")
        bal_lay = QHBoxLayout(self.balance_card)
        bal_lay.setContentsMargins(14, 10, 14, 10)
        bal_lay.setSpacing(8)
        self.lbl_balance_title = QLabel("موجودی کیف پول:")
        self.lbl_balance_preview = QLabel("")
        self.lbl_balance_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bal_lay.addWidget(self.lbl_balance_title)
        bal_lay.addStretch()
        bal_lay.addWidget(self.lbl_balance_preview)
        lay.addWidget(self.balance_card)

        # Selector Card
        self.selector_card = QFrame()
        self.selector_card.setObjectName("walletSelectorCard")
        sel_lay = QVBoxLayout(self.selector_card)
        sel_lay.setContentsMargins(16, 12, 16, 12)
        sel_lay.setSpacing(10)

        badge_row = QHBoxLayout()
        badge_row.addStretch()
        self.lbl_top_badge = _TopBadgeLabel("۱۰۰,۰۰۰ تومان")
        self.lbl_top_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_top_badge.setMinimumWidth(168)
        self.lbl_top_badge.setFixedHeight(32)
        badge_row.addWidget(self.lbl_top_badge)
        badge_row.addStretch()
        sel_lay.addLayout(badge_row)

        # Explicit LTR slider container
        slider_box = QWidget()
        slider_box.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        slider_box.setStyleSheet("background: transparent;")
        slider_box_lay = QVBoxLayout(slider_box)
        slider_box_lay.setContentsMargins(0, 0, 0, 0)
        slider_box_lay.setSpacing(4)

        slider_row = QHBoxLayout()
        slider_row.setContentsMargins(0, 0, 0, 0)
        slider_row.setSpacing(10)

        self.btn_minus = QPushButton("−۱۰,۰۰۰")
        self.btn_minus.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.btn_minus.setFixedSize(82, 34)
        self.btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_minus.setToolTip("کاهش ۱۰,۰۰۰ تومان")
        self.btn_minus.clicked.connect(self._on_step_minus)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.slider.setRange(self.MIN_WALLET_TOMAN, self.MAX_WALLET_TOMAN)
        self.slider.setSingleStep(self.SLIDER_STEP_TOMAN)
        self.slider.setPageStep(50_000)
        self.slider.setValue(self.current_amount)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.setFixedHeight(28)
        self.slider.valueChanged.connect(self._on_slider_value_changed)

        self.btn_plus = QPushButton("+۱۰,۰۰۰")
        self.btn_plus.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.btn_plus.setFixedSize(82, 34)
        self.btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_plus.setToolTip("افزایش ۱۰,۰۰۰ تومان")
        self.btn_plus.clicked.connect(self._on_step_plus)

        slider_row.addWidget(self.btn_minus)
        slider_row.addWidget(self.slider, 1)
        slider_row.addWidget(self.btn_plus)
        slider_box_lay.addLayout(slider_row)

        scale_row = QHBoxLayout()
        scale_row.setContentsMargins(88, 0, 88, 0)
        self.lbl_scale_min = QLabel("۱۰,۰۰۰")
        self.lbl_scale_max = QLabel("۱,۰۰۰,۰۰۰")
        scale_row.addWidget(self.lbl_scale_min)
        scale_row.addStretch()
        scale_row.addWidget(self.lbl_scale_max)
        slider_box_lay.addLayout(scale_row)

        sel_lay.addWidget(slider_box)

        # Manual numeric input (Persian & English digits accepted, NO discount field)
        input_row = QHBoxLayout()
        input_row.setSpacing(10)
        self.lbl_input_caption = QLabel("مبلغ دلخواه:")
        self.txt_amount = QLineEdit()
        self.txt_amount.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_amount.setPlaceholderText("مثلاً ۱۰۰,۰۰۰")
        self.txt_amount.setFixedHeight(36)
        self.txt_amount.setMaximumWidth(200)
        self.txt_amount.textChanged.connect(self._on_manual_text_changed)
        self.lbl_input_suffix = QLabel("تومان")
        input_row.addWidget(self.lbl_input_caption)
        input_row.addWidget(self.txt_amount, 1)
        input_row.addWidget(self.lbl_input_suffix)
        input_row.addStretch()
        sel_lay.addLayout(input_row)

        # Clean range hint ONLY (no extra disclaimer text)
        self.lbl_helper = QLabel(self.DEFAULT_HELPER_TEXT)
        self.lbl_helper.setWordWrap(True)
        sel_lay.addWidget(self.lbl_helper)

        # 5 Quick Preset Chips
        chips_row = QHBoxLayout()
        chips_row.setSpacing(7)
        self.chip_buttons: Dict[int, QPushButton] = {}
        for val in self.PRESET_AMOUNTS:
            btn = QPushButton(_to_persian_num(val))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(32)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _checked=False, v=val: self._on_chip_clicked(v))
            self.chip_buttons[val] = btn
            chips_row.addWidget(btn)
        sel_lay.addLayout(chips_row)

        lay.addWidget(self.selector_card)

        # Total Card
        self.amount_card = QFrame()
        self.amount_card.setObjectName("walletAmountCard")
        amt_lay = QHBoxLayout(self.amount_card)
        amt_lay.setContentsMargins(16, 12, 16, 12)
        amt_lay.setSpacing(10)

        self.lbl_amount_title = QLabel("مبلغ قابل پرداخت")
        amt_lay.addWidget(self.lbl_amount_title)
        amt_lay.addStretch()

        self.lbl_amount_display = QLabel("۱۰۰,۰۰۰ تومان")
        self.lbl_amount_display.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        font_p = QFont()
        font_p.setPointSize(16)
        font_p.setBold(True)
        self.lbl_amount_display.setFont(font_p)
        amt_lay.addWidget(self.lbl_amount_display)
        lay.addWidget(self.amount_card)

        # Inline API Error Banner
        self.lbl_api_error = QLabel("")
        self.lbl_api_error.setWordWrap(True)
        self.lbl_api_error.setVisible(False)
        lay.addWidget(self.lbl_api_error)

        lay.addStretch(1)

        scroll = create_transparent_scroll_area(content, "wallet_topup_p0")
        page_lay.addWidget(scroll, 1)

        self.btn_pay = QPushButton("💳 پرداخت آنلاین با زیبال")
        self.btn_pay.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pay.setFixedHeight(44)
        self.btn_pay.clicked.connect(self._on_pay_clicked)
        page_lay.addWidget(self.btn_pay)

        return page

    def _build_waiting_page(self) -> QWidget:
        page = QWidget()
        page_lay = QVBoxLayout(page)
        page_lay.setContentsMargins(24, 20, 24, 18)
        page_lay.setSpacing(14)

        self.lbl_wait_badge = QLabel("در انتظار پرداخت")
        self.lbl_wait_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_wait_badge.setFixedHeight(32)
        self.lbl_wait_badge.setMinimumWidth(148)
        page_lay.addWidget(self.lbl_wait_badge, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_wait_title = QLabel("درگاه پرداخت زیبال در مرورگر باز شد")
        self.lbl_wait_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_lay.addWidget(self.lbl_wait_title)

        self.lbl_wait_desc = QLabel(
            "پس از تکمیل پرداخت در مرورگر، موجودی کیف پول شما به‌صورت خودکار به‌روزرسانی می‌شود."
        )
        self.lbl_wait_desc.setWordWrap(True)
        self.lbl_wait_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_lay.addWidget(self.lbl_wait_desc)

        self.wait_progress = QProgressBar()
        self.wait_progress.setRange(0, 0)
        self.wait_progress.setTextVisible(False)
        self.wait_progress.setFixedHeight(8)
        page_lay.addWidget(self.wait_progress)

        self.wait_card = QFrame()
        self.wait_card.setObjectName("walletWaitCard")
        wc_lay = QVBoxLayout(self.wait_card)
        wc_lay.setContentsMargins(16, 14, 16, 14)
        wc_lay.setSpacing(10)

        self.lbl_wait_tx_id = self._add_detail_row(wc_lay, "شناسه تراکنش:")
        self.lbl_wait_track_id = self._add_detail_row(wc_lay, "کد پیگیری زیبال (Track ID):")
        self.lbl_wait_amount = self._add_detail_row(wc_lay, "مبلغ شارژ:")
        page_lay.addWidget(self.wait_card)

        self.lbl_wait_status = QLabel("در حال بررسی خودکار وضعیت پرداخت هر ۳ ثانیه...")
        self.lbl_wait_status.setWordWrap(True)
        self.lbl_wait_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_lay.addWidget(self.lbl_wait_status)

        page_lay.addStretch(1)

        btn_row_top = QHBoxLayout()
        btn_row_top.setSpacing(10)
        self.btn_check_status = QPushButton("بررسی مجدد وضعیت پرداخت")
        self.btn_check_status.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_status.setFixedHeight(40)
        self.btn_check_status.clicked.connect(self._on_manual_check_status)

        self.btn_reopen_gateway = QPushButton("باز کردن دوباره درگاه")
        self.btn_reopen_gateway.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reopen_gateway.setFixedHeight(40)
        self.btn_reopen_gateway.clicked.connect(self._reopen_payment_url)

        btn_row_top.addWidget(self.btn_check_status, 1)
        btn_row_top.addWidget(self.btn_reopen_gateway, 1)
        page_lay.addLayout(btn_row_top)

        self.btn_cancel_wait = QPushButton("بازگشت / انصراف")
        self.btn_cancel_wait.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel_wait.setFixedHeight(38)
        self.btn_cancel_wait.clicked.connect(self._on_cancel_waiting)
        page_lay.addWidget(self.btn_cancel_wait)

        return page

    def _build_success_page(self) -> QWidget:
        page = QWidget()
        page_lay = QVBoxLayout(page)
        page_lay.setContentsMargins(24, 24, 24, 18)
        page_lay.setSpacing(13)

        self.lbl_success_icon = QLabel("")
        self.lbl_success_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_success_icon.setFixedSize(64, 64)
        page_lay.addWidget(self.lbl_success_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_success_title = QLabel("شارژ کیف پول با موفقیت انجام شد!")
        self.lbl_success_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_lay.addWidget(self.lbl_success_title)

        self.lbl_success_sub = QLabel("مبلغ واریزی به‌صورت آنی به کیف پول شما اضافه گردید.")
        self.lbl_success_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_success_sub.setWordWrap(True)
        page_lay.addWidget(self.lbl_success_sub)

        self.receipt_card = QFrame()
        self.receipt_card.setObjectName("walletReceiptCard")
        rc_lay = QVBoxLayout(self.receipt_card)
        rc_lay.setContentsMargins(16, 14, 16, 14)
        rc_lay.setSpacing(10)

        self.lbl_rc_ref_id = self._add_detail_row(rc_lay, "شماره رسید بانک (Ref ID):")
        self.lbl_rc_track_id = self._add_detail_row(rc_lay, "کد پیگیری زیبال (Track ID):")
        self.lbl_rc_amount = self._add_detail_row(rc_lay, "مبلغ شارژ:")
        self.lbl_rc_new_balance = self._add_detail_row(rc_lay, "موجودی جدید کیف پول:")
        self.lbl_rc_date = self._add_detail_row(rc_lay, "تاریخ و ساعت پرداخت:")
        page_lay.addWidget(self.receipt_card)

        page_lay.addStretch(1)

        self.btn_close_success = QPushButton("بستن و بازگشت")
        self.btn_close_success.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close_success.setFixedHeight(44)
        self.btn_close_success.clicked.connect(self.accept)
        page_lay.addWidget(self.btn_close_success)

        return page

    def _add_detail_row(self, parent_layout: QVBoxLayout, label_text: str) -> QLabel:
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl_k = QLabel(label_text)
        lbl_k.setProperty("walletDetailKey", True)
        lbl_v = QLabel("—")
        lbl_v.setProperty("walletDetailVal", True)
        lbl_v.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(lbl_k)
        row.addStretch()
        row.addWidget(lbl_v)
        parent_layout.addLayout(row)
        return lbl_v

    # =========================================================================
    # Animations (QVariantAnimation slider + damped collision bounce)
    # =========================================================================

    def _setup_animations(self):
        self.slide_anim = QVariantAnimation(self)
        self.slide_anim.setDuration(200)
        self.slide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide_anim.valueChanged.connect(self._on_slide_anim_tick)
        self.slide_anim.finished.connect(self._on_slide_anim_finished)

        self.total_anim = QVariantAnimation(self)
        self.total_anim.setDuration(190)
        self.total_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.total_anim.valueChanged.connect(self._on_total_anim_tick)
        self.total_anim.finished.connect(self._on_total_anim_finished)

        self.bounce_anim = QSequentialAnimationGroup(self)
        self._populate_bounce_keyframes(self.slider.value())
        self.bounce_anim.finished.connect(self._on_bounce_finished)

    def _populate_bounce_keyframes(self, start_val: int):
        self.bounce_anim.clear()
        prev_val = int(start_val)
        for idx, (kf, dur) in enumerate(zip(self.BOUNCE_KEYFRAMES, self.BOUNCE_DURATIONS)):
            seg = QPropertyAnimation(self.slider, b"value", self.bounce_anim)
            seg.setDuration(dur)
            seg.setStartValue(prev_val)
            seg.setEndValue(kf)
            seg.setEasingCurve(QEasingCurve.Type.OutQuad if idx % 2 == 1 else QEasingCurve.Type.InOutQuad)
            self.bounce_anim.addAnimation(seg)
            prev_val = kf

    def _animate_slider_to(self, target_val: int, *, duration: int = 200):
        target = max(self.MIN_WALLET_TOMAN, min(self.MAX_WALLET_TOMAN, int(target_val)))
        if self.bounce_anim.state() == QSequentialAnimationGroup.State.Running:
            self.bounce_anim.stop()
        self._bouncing = False

        if self.slide_anim.state() == QVariantAnimation.State.Running:
            self.slide_anim.stop()

        start_val = self.slider.value()
        if start_val == target:
            self._animating_slider = False
            return

        self._animating_slider = True
        self.slide_anim.setDuration(duration)
        self.slide_anim.setStartValue(start_val)
        self.slide_anim.setEndValue(target)
        self.slide_anim.start()

    def _on_slide_anim_tick(self, value):
        try:
            int_val = int(round(float(value)))
        except (TypeError, ValueError):
            return
        self.slider.blockSignals(True)
        self.slider.setValue(max(self.MIN_WALLET_TOMAN, min(self.MAX_WALLET_TOMAN, int_val)))
        self.slider.blockSignals(False)

    def _on_slide_anim_finished(self):
        self._animating_slider = False

    def _trigger_max_bounce(self):
        if self.slide_anim.state() == QVariantAnimation.State.Running:
            self.slide_anim.stop()
        self._animating_slider = False

        if self.bounce_anim.state() == QSequentialAnimationGroup.State.Running:
            self.bounce_anim.stop()

        self._bouncing = True
        self._populate_bounce_keyframes(self.slider.value())
        self.bounce_anim.start()

    def _on_bounce_finished(self):
        self._bouncing = False

    def _animate_total_to(self, target_amount: int):
        target = max(0, int(target_amount))
        self.target_amount = target
        if self.total_anim.state() == QVariantAnimation.State.Running:
            self.total_anim.stop()

        start = int(self._displayed_amount)
        if start == target:
            self.lbl_amount_display.setText(f"{_to_persian_num(target)} تومان")
            return

        self.total_anim.setStartValue(start)
        self.total_anim.setEndValue(target)
        self.total_anim.start()

    def _on_total_anim_tick(self, value):
        if not self.is_valid:
            return
        try:
            int_val = int(round(float(value)))
        except (TypeError, ValueError):
            return
        self._displayed_amount = int_val
        self.lbl_amount_display.setText(f"{_to_persian_num(int_val)} تومان")

    def _on_total_anim_finished(self):
        if not self.is_valid:
            return
        self._displayed_amount = int(self.target_amount)
        self.lbl_amount_display.setText(f"{_to_persian_num(self._displayed_amount)} تومان")

    # =========================================================================
    # State Sync & Handlers
    # =========================================================================

    def _sync_ui_for_valid_amount(
        self,
        amount: int,
        *,
        animate_slider: bool,
        animate_total: bool,
        update_text: bool,
    ):
        amount = max(self.MIN_WALLET_TOMAN, min(self.MAX_WALLET_TOMAN, int(amount)))
        self.current_amount = amount
        self.is_valid = True
        self._badge_mode = "valid"

        if update_text:
            self._syncing_input = True
            self.txt_amount.setText(_to_persian_num(amount, use_commas=True))
            self._syncing_input = False

        if animate_slider:
            self._animate_slider_to(amount)
        else:
            if self.bounce_anim.state() == QSequentialAnimationGroup.State.Running:
                self.bounce_anim.stop()
            if self.slide_anim.state() == QVariantAnimation.State.Running:
                self.slide_anim.stop()
            self._bouncing = False
            self._animating_slider = False
            self.slider.blockSignals(True)
            self.slider.setValue(amount)
            self.slider.blockSignals(False)

        self.lbl_top_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_top_badge.setText(f"{_to_persian_num(amount)} تومان")
        self.lbl_helper.setText(self.DEFAULT_HELPER_TEXT)
        self.lbl_api_error.setVisible(False)

        self.target_amount = amount
        if animate_total:
            self._animate_total_to(amount)
        else:
            if self.total_anim.state() == QVariantAnimation.State.Running:
                self.total_anim.stop()
            self._displayed_amount = amount
            self.lbl_amount_display.setText(f"{_to_persian_num(amount)} تومان")

        new_bal = self.current_balance + amount
        self.lbl_balance_preview.setText(
            f"{_to_persian_num(self.current_balance)} به {_to_persian_num(new_bal)} تومان"
        )

        self.btn_pay.setEnabled(True)
        self._update_chip_styles(active_value=amount)
        self._apply_dynamic_validation_styles()

    def _set_invalid_state(self, mode: str, parsed_value: Optional[int] = None):
        self.is_valid = False
        self._badge_mode = mode
        self.btn_pay.setEnabled(False)
        self.lbl_api_error.setVisible(False)

        if self.total_anim.state() == QVariantAnimation.State.Running:
            self.total_anim.stop()
        self.target_amount = 0
        self.lbl_amount_display.setText("— تومان")
        self.lbl_balance_preview.setText(
            f"فعلی: {_to_persian_num(self.current_balance)} تومان"
        )

        if mode == "error_max":
            val_txt = _to_persian_num(parsed_value or 0)
            self.lbl_top_badge.setTextFormat(Qt.TextFormat.PlainText)
            self.lbl_top_badge.setText(f"✕ {val_txt} — حداکثر ۱,۰۰۰,۰۰۰ تومان")
            self.lbl_helper.setText(self.DEFAULT_HELPER_TEXT)
            self._trigger_max_bounce()
        elif mode == "error_min":
            val_txt = _to_persian_num(parsed_value if parsed_value is not None else 0)
            self.lbl_top_badge.setTextFormat(Qt.TextFormat.PlainText)
            self.lbl_top_badge.setText(f"✕ {val_txt} — حداقل ۱۰,۰۰۰ تومان")
            self.lbl_helper.setText(self.DEFAULT_HELPER_TEXT)
            self._animate_slider_to(self.MIN_WALLET_TOMAN, duration=180)
        else:
            self.lbl_top_badge.setTextFormat(Qt.TextFormat.PlainText)
            self.lbl_top_badge.setText("✕ مقدار نامعتبر")
            self.lbl_helper.setText(self.DEFAULT_HELPER_TEXT)
            self._animate_slider_to(self.MIN_WALLET_TOMAN, duration=180)

        self._update_chip_styles(active_value=None)
        self._apply_dynamic_validation_styles()

    def _on_slider_value_changed(self, value: int):
        if self._bouncing or self._animating_slider or self._syncing_input:
            return
        snapped = max(
            self.MIN_WALLET_TOMAN,
            min(self.MAX_WALLET_TOMAN, round(value / self.SLIDER_STEP_TOMAN) * self.SLIDER_STEP_TOMAN),
        )
        if snapped != value:
            self.slider.blockSignals(True)
            self.slider.setValue(snapped)
            self.slider.blockSignals(False)
        self._sync_ui_for_valid_amount(snapped, animate_slider=False, animate_total=True, update_text=True)

    def _on_manual_text_changed(self, text: str):
        if self._syncing_input:
            return

        parsed = _parse_sms_count_input(text)
        if parsed is None:
            self._set_invalid_state("error_invalid", None)
            return
        if parsed > self.MAX_WALLET_TOMAN:
            self._set_invalid_state("error_max", parsed)
            return
        if parsed < self.MIN_WALLET_TOMAN:
            self._set_invalid_state("error_min", parsed)
            return

        self._sync_ui_for_valid_amount(parsed, animate_slider=True, animate_total=True, update_text=False)

    def _on_step_minus(self):
        if not self.is_valid:
            target = self.MAX_WALLET_TOMAN if self._badge_mode == "error_max" else self.MIN_WALLET_TOMAN
        elif self.current_amount % self.SLIDER_STEP_TOMAN == 0:
            target = max(self.MIN_WALLET_TOMAN, self.current_amount - self.SLIDER_STEP_TOMAN)
        else:
            target = max(self.MIN_WALLET_TOMAN, (self.current_amount // self.SLIDER_STEP_TOMAN) * self.SLIDER_STEP_TOMAN)
        self._sync_ui_for_valid_amount(target, animate_slider=True, animate_total=True, update_text=True)

    def _on_step_plus(self):
        if not self.is_valid:
            target = self.MAX_WALLET_TOMAN if self._badge_mode == "error_max" else self.MIN_WALLET_TOMAN
        elif self.current_amount % self.SLIDER_STEP_TOMAN == 0:
            target = min(self.MAX_WALLET_TOMAN, self.current_amount + self.SLIDER_STEP_TOMAN)
        else:
            target = min(self.MAX_WALLET_TOMAN, ((self.current_amount // self.SLIDER_STEP_TOMAN) + 1) * self.SLIDER_STEP_TOMAN)
        self._sync_ui_for_valid_amount(target, animate_slider=True, animate_total=True, update_text=True)

    def _on_chip_clicked(self, value: int):
        self._sync_ui_for_valid_amount(value, animate_slider=True, animate_total=True, update_text=True)

    # =========================================================================
    # Payment Flow
    # =========================================================================

    def _on_pay_clicked(self):
        if not self.is_valid:
            return
        if self._create_worker is not None and self._create_worker.isRunning():
            return

        self.lbl_api_error.setVisible(False)
        self.btn_pay.setEnabled(False)
        self.btn_pay.setText("در حال اتصال به درگاه زیبال...")

        self._create_worker = CreateWalletTopupWorker(amount_toman=self.current_amount)
        self._create_worker.finished_signal.connect(self._on_order_created)
        self._create_worker.start()

    def _on_order_created(self, res: dict):
        self.btn_pay.setText("💳 پرداخت آنلاین با زیبال")
        if not res.get("success"):
            self.btn_pay.setEnabled(self.is_valid)
            detail = str(res.get("detail") or res.get("message") or "خطا در ایجاد سفارش شارژ کیف پول.")
            self.lbl_api_error.setText(detail)
            self.lbl_api_error.setVisible(True)
            return

        self._current_order = dict(res)
        self._has_emitted_topup = False
        tx_id = str(res.get("tx_id") or "-")
        track_id = str(res.get("track_id") or "-")
        amount_toman = int(res.get("amount_toman") or self.current_amount)
        payment_url = str(res.get("payment_url") or "")

        self.lbl_wait_tx_id.setText(tx_id)
        self.lbl_wait_track_id.setText(track_id)
        self.lbl_wait_amount.setText(f"{_to_persian_num(amount_toman)} تومان")
        self.lbl_wait_status.setText("در حال بررسی خودکار وضعیت پرداخت هر ۳ ثانیه...")
        self.wait_progress.setRange(0, 0)
        self.wait_progress.setVisible(True)

        self.stack.setCurrentIndex(1)
        if payment_url:
            self._open_url_safely(payment_url)

        self._poll_timer.start()

    def _open_url_safely(self, url: str):
        try:
            if not QDesktopServices.openUrl(QUrl(url)):
                webbrowser.open(url)
        except Exception:
            try:
                webbrowser.open(url)
            except Exception:
                pass

    def _reopen_payment_url(self):
        payment_url = str(self._current_order.get("payment_url") or "")
        if payment_url:
            self._open_url_safely(payment_url)

    def _on_manual_check_status(self):
        self.lbl_wait_status.setText("در حال استعلام لحظه‌ای از سرور...")
        self._poll_payment_status(force=True)

    def _poll_payment_status(self, force: bool = False):
        tx_id = str(self._current_order.get("tx_id") or "").strip()
        if not tx_id:
            return
        if self._poll_worker is not None and self._poll_worker.isRunning():
            return
        if self.stack.currentIndex() != 1 and not force:
            return

        self._poll_worker = CheckWalletTopupStatusWorker(tx_id=tx_id)
        self._poll_worker.finished_signal.connect(self._on_status_checked)
        self._poll_worker.start()

    def _on_status_checked(self, res: dict):
        if self.stack.currentIndex() != 1:
            return
        if not res.get("success"):
            detail = str(res.get("detail") or "ارتباط با سرور موقتاً برقرار نشد.")
            self.lbl_wait_status.setText(detail)
            return

        status = str(res.get("status") or "pending").lower()
        if status == "paid":
            self._show_success_receipt(res)
            return
        if status == "failed":
            self._poll_timer.stop()
            self.wait_progress.setVisible(False)
            self.lbl_wait_status.setText("تراکنش ناموفق بود یا لغو شد.")
            return

        self.lbl_wait_status.setText("پرداخت هنوز تایید نشده است — در حال انتظار...")

    def _show_success_receipt(self, data: dict):
        self._poll_timer.stop()
        self.wait_progress.setVisible(False)

        ref_id = str(data.get("ref_id") or "-")
        track_id = str(data.get("track_id") or self._current_order.get("track_id") or "-")
        amount_toman = int(data.get("amount_toman") or self._current_order.get("amount_toman") or self.current_amount)
        new_balance = int(
            data.get("balance_toman")
            if data.get("balance_toman") is not None
            else (self.current_balance + amount_toman)
        )
        paid_at = str(data.get("paid_at_shamsi") or "-")

        self.lbl_rc_ref_id.setText(ref_id)
        self.lbl_rc_track_id.setText(track_id)
        self.lbl_rc_amount.setText(f"{_to_persian_num(amount_toman)} تومان")
        self.lbl_rc_new_balance.setText(f"{_to_persian_num(new_balance)} تومان")
        self.lbl_rc_date.setText(paid_at)

        self.current_balance = new_balance
        self.stack.setCurrentIndex(2)

        if not self._has_emitted_topup:
            self._has_emitted_topup = True
            self.topup_completed.emit(new_balance)

    def _on_cancel_waiting(self):
        self._poll_timer.stop()
        self.btn_pay.setEnabled(self.is_valid)
        self.btn_pay.setText("💳 پرداخت آنلاین با زیبال")
        self.stack.setCurrentIndex(0)

    # =========================================================================
    # Theming
    # =========================================================================

    def _on_theme_changed(self, _theme_key: str):
        self._apply_theme()

    def _apply_theme(self):
        pal = ThemeManager.get_current_palette()
        e_bg, e_fg, e_bd, e_hv = ThemeManager.get_tone_colors("emerald", pal)
        b_bg, b_fg, b_bd, _ = ThemeManager.get_tone_colors("blue", pal)
        a_bg, a_fg, a_bd, _ = ThemeManager.get_tone_colors("amber", pal)
        r_bg, r_fg, r_bd, _ = ThemeManager.get_tone_colors("rose", pal)

        self.setStyleSheet(f"QDialog {{ background-color: {pal.bg_dialog}; color: {pal.text_primary}; }}")
        self.lbl_title.setStyleSheet(
            f"font-size: 16px; font-weight: bold; color: {pal.text_primary}; background: transparent;"
        )
        self.lbl_subtitle.setStyleSheet(
            f"font-size: 11px; color: {pal.text_muted}; background: transparent;"
        )

        self.balance_card.setStyleSheet(f"""
            QFrame#walletBalancePreviewCard {{
                background-color: {pal.bg_surface};
                border: 1px solid {pal.border_light};
                border-radius: 10px;
            }}
        """)
        self.lbl_balance_title.setStyleSheet(
            f"font-size: 12px; font-weight: bold; color: {pal.text_secondary}; background: transparent; border: none;"
        )
        self.lbl_balance_preview.setStyleSheet(
            f"font-size: 12px; font-weight: bold; color: {e_fg}; background: transparent; border: none;"
        )

        self.selector_card.setStyleSheet(f"""
            QFrame#walletSelectorCard {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border};
                border-radius: 12px;
            }}
        """)

        track_bg = "#2A2E35" if pal.is_dark else "#CBD5E1"
        handle_bg = "#10B981" if pal.is_dark else "#059669"
        handle_bd = "#ECFDF5" if pal.is_dark else "#FFFFFF"
        self.slider.setStyleSheet(f"""
            QSlider {{ background: transparent; border: none; }}
            QSlider::groove:horizontal {{ background: {track_bg}; height: 8px; border-radius: 4px; }}
            QSlider::sub-page:horizontal {{ background: {handle_bg}; height: 8px; border-radius: 4px; }}
            QSlider::handle:horizontal {{
                background: {handle_bg};
                border: 2px solid {handle_bd};
                width: 20px;
                height: 20px;
                margin: -7px 0;
                border-radius: 11px;
            }}
            QSlider::handle:horizontal:hover {{ background: #047857; }}
        """)

        step_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 8px;
                font-size: 11px;
                font-weight: bold;
                padding: 0 6px;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
                border-color: {e_bd};
            }}
        """
        self.btn_minus.setStyleSheet(step_btn_qss)
        self.btn_plus.setStyleSheet(step_btn_qss)

        for lbl in (self.lbl_scale_min, self.lbl_scale_max):
            lbl.setStyleSheet(f"font-size: 10px; color: {pal.text_muted}; background: transparent; border: none;")

        self.lbl_input_caption.setStyleSheet(
            f"font-size: 12px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
        )
        self.lbl_input_suffix.setStyleSheet(
            f"font-size: 12px; color: {pal.text_secondary}; background: transparent; border: none;"
        )
        self.lbl_amount_title.setStyleSheet(
            f"font-size: 13px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
        )

        self.lbl_api_error.setStyleSheet(f"""
            QLabel {{
                background-color: {r_bg};
                color: {r_fg};
                border: 1px solid {r_bd};
                border-radius: 8px;
                padding: 8px 12px;
                font-size: 12px;
                font-weight: bold;
            }}
        """)

        self.btn_pay.setStyleSheet(f"""
            QPushButton {{
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                font-size: 14px;
                font-weight: bold;
                padding: 0 20px;
            }}
            QPushButton:hover {{ background-color: #047857; }}
            QPushButton:pressed {{ background-color: #065F46; }}
            QPushButton:disabled {{
                background-color: {pal.btn_sec_bg};
                color: {pal.text_muted};
                border: 1px solid {pal.border_light};
            }}
        """)

        # Page 1 Waiting
        self.lbl_wait_badge.setStyleSheet(f"""
            QLabel {{
                background-color: {a_bg};
                color: {a_fg};
                border: 1px solid {a_bd};
                border-radius: 16px;
                padding: 4px 16px;
                font-size: 12px;
                font-weight: bold;
            }}
        """)
        self.lbl_wait_title.setStyleSheet(
            f"font-size: 16px; font-weight: bold; color: {pal.text_primary}; background: transparent;"
        )
        self.lbl_wait_desc.setStyleSheet(
            f"font-size: 12px; color: {pal.text_secondary}; background: transparent;"
        )
        self.wait_progress.setStyleSheet(f"""
            QProgressBar {{ background-color: {pal.border}; border: none; border-radius: 4px; }}
            QProgressBar::chunk {{ background-color: {e_hv}; border-radius: 4px; }}
        """)
        self.wait_card.setStyleSheet(f"""
            QFrame#walletWaitCard {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border};
                border-radius: 12px;
            }}
        """)
        self.lbl_wait_status.setStyleSheet(
            f"font-size: 12px; font-weight: bold; color: {a_fg}; background: transparent;"
        )
        sec_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 8px;
                font-size: 12px;
                font-weight: bold;
                padding: 0 12px;
            }}
            QPushButton:hover {{ background-color: {pal.btn_sec_hover}; color: {pal.text_primary}; }}
        """
        self.btn_check_status.setStyleSheet(f"""
            QPushButton {{
                background-color: {b_bg};
                color: {b_fg};
                border: 1px solid {b_bd};
                border-radius: 8px;
                font-size: 12px;
                font-weight: bold;
                padding: 0 12px;
            }}
            QPushButton:hover {{ background-color: {b_bd}; color: #FFFFFF; }}
        """)
        self.btn_reopen_gateway.setStyleSheet(sec_btn_qss)
        self.btn_cancel_wait.setStyleSheet(sec_btn_qss)

        # Page 2 Success
        self.lbl_success_icon.setStyleSheet("background: transparent; border: none;")
        self.lbl_success_icon.setPixmap(SmsRechargeDialog._render_success_check_pixmap(64, e_bg, e_bd, e_fg))
        self.lbl_success_title.setStyleSheet(
            f"font-size: 17px; font-weight: bold; color: {e_fg}; background: transparent;"
        )
        self.lbl_success_sub.setStyleSheet(
            f"font-size: 12px; color: {pal.text_secondary}; background: transparent;"
        )
        self.receipt_card.setStyleSheet(f"""
            QFrame#walletReceiptCard {{
                background-color: {pal.bg_card};
                border: 1px solid {e_bd};
                border-radius: 12px;
            }}
        """)
        self.btn_close_success.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #047857; }
        """)

        for lbl in self.findChildren(QLabel):
            if lbl.property("walletDetailKey"):
                lbl.setStyleSheet(
                    f"font-size: 12px; color: {pal.text_muted}; background: transparent; border: none;"
                )
            elif lbl.property("walletDetailVal"):
                lbl.setStyleSheet(
                    f"font-size: 12px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
                )

        self._apply_dynamic_validation_styles()
        self._update_chip_styles(active_value=self.current_amount if self.is_valid else None)

    def _apply_dynamic_validation_styles(self):
        pal = ThemeManager.get_current_palette()
        e_bg, e_fg, e_bd, _ = ThemeManager.get_tone_colors("emerald", pal)
        r_bg, r_fg, r_bd, _ = ThemeManager.get_tone_colors("rose", pal)

        if self.is_valid:
            self.lbl_top_badge.setStyleSheet(f"""
                QLabel {{
                    background-color: {e_bg};
                    color: {e_fg};
                    border: 1px solid {e_bd};
                    border-radius: 16px;
                    padding: 4px 18px;
                    font-size: 13px;
                    font-weight: bold;
                }}
            """)
            self.txt_amount.setStyleSheet(f"""
                QLineEdit {{
                    background-color: {pal.input_bg};
                    color: {pal.text_primary};
                    border: 1px solid {pal.input_border};
                    border-radius: 8px;
                    padding: 4px 10px;
                    font-size: 14px;
                    font-weight: bold;
                }}
                QLineEdit:focus {{ border: 1px solid {e_bd}; }}
            """)
            self.lbl_helper.setStyleSheet(
                f"font-size: 11px; color: {pal.text_muted}; background: transparent; border: none;"
            )
            self.lbl_amount_display.setStyleSheet(
                f"font-size: 20px; font-weight: bold; color: {e_fg}; background: transparent; border: none;"
            )
            self.amount_card.setStyleSheet(f"""
                QFrame#walletAmountCard {{
                    background-color: {e_bg};
                    border: 1px solid {e_bd};
                    border-radius: 12px;
                }}
            """)
        else:
            self.lbl_top_badge.set_error_color(r_fg)
            self.lbl_top_badge.setStyleSheet(f"""
                QLabel {{
                    background-color: {r_bg};
                    color: {r_fg};
                    border: 1px solid {r_bd};
                    border-radius: 16px;
                    padding: 4px 16px;
                    font-size: 12px;
                    font-weight: bold;
                }}
            """)
            self.txt_amount.setStyleSheet(f"""
                QLineEdit {{
                    background-color: {pal.input_bg};
                    color: {r_fg};
                    border: 2px solid {r_bd};
                    border-radius: 8px;
                    padding: 4px 10px;
                    font-size: 14px;
                    font-weight: bold;
                }}
            """)
            self.lbl_helper.setStyleSheet(
                f"font-size: 11px; font-weight: bold; color: {r_fg}; background: transparent; border: none;"
            )
            self.lbl_amount_display.setStyleSheet(
                f"font-size: 19px; font-weight: bold; color: {pal.text_muted}; background: transparent; border: none;"
            )
            self.amount_card.setStyleSheet(f"""
                QFrame#walletAmountCard {{
                    background-color: {pal.bg_surface};
                    border: 1px solid {pal.border_light};
                    border-radius: 12px;
                }}
            """)

    def _update_chip_styles(self, active_value: Optional[int]):
        pal = ThemeManager.get_current_palette()
        e_bg, e_fg, e_bd, _ = ThemeManager.get_tone_colors("emerald", pal)
        for val, btn in self.chip_buttons.items():
            if active_value is not None and val == active_value:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {e_bg};
                        color: {e_fg};
                        border: 1.5px solid {e_bd};
                        border-radius: 8px;
                        font-size: 11px;
                        font-weight: bold;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background-color: {pal.btn_sec_bg};
                        color: {pal.btn_sec_text};
                        border: 1px solid {pal.btn_sec_border};
                        border-radius: 8px;
                        font-size: 11px;
                        font-weight: bold;
                    }}
                    QPushButton:hover {{
                        background-color: {pal.btn_sec_hover};
                        color: {pal.text_primary};
                        border-color: {e_bd};
                    }}
                """)

    # =========================================================================
    # Cleanup Lifecycle
    # =========================================================================

    def _cleanup_resources(self):
        self._poll_timer.stop()
        for anim in (self.slide_anim, self.total_anim, self.bounce_anim):
            try:
                anim.stop()
            except Exception:
                pass
        try:
            ThemeManager.theme_changed.disconnect(self._on_theme_changed)
        except Exception:
            pass
        for worker in (self._create_worker, self._poll_worker):
            if worker is not None and worker.isRunning():
                worker.wait(1500)

    def reject(self):
        self._cleanup_resources()
        super().reject()

    def closeEvent(self, event):
        self._cleanup_resources()
        super().closeEvent(event)
