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
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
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


_PERSIAN_DIGITS_MAP = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
_ASCII_DIGITS_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _to_ascii_digits(text: str) -> str:
    return str(text or "").translate(_ASCII_DIGITS_MAP)


def _to_persian_num(value: int, *, use_commas: bool = True) -> str:
    formatted = f"{int(value):,}" if use_commas else str(int(value))
    return formatted.translate(_PERSIAN_DIGITS_MAP)


def _parse_sms_count_input(raw_text: str) -> Optional[int]:
    """Parses Persian/Arabic/English integer input, stripping spaces & commas. Returns None if invalid."""
    cleaned = _to_ascii_digits(raw_text)
    for sep in (",", "٬", "،", " ", "\u200c", "\u200f", "\u200e", "_"):
        cleaned = cleaned.replace(sep, "")
    if not cleaned:
        return None
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]
    if not cleaned or not cleaned.isdigit():
        return None
    try:
        return int(cleaned)
    except (TypeError, ValueError):
        return None


class CreateRechargeOrderWorker(QThread):
    finished_signal = pyqtSignal(dict)

    def __init__(self, sms_count: int, trainer_phone: Optional[str] = None):
        super().__init__()
        self.sms_count = int(sms_count)
        self.trainer_phone = trainer_phone

    def run(self):
        try:
            res = SmsService.create_recharge_order(
                sms_count=self.sms_count,
                trainer_phone=self.trainer_phone,
            )
        except Exception as exc:
            res = {"success": False, "detail": f"خطا در ثبت سفارش پرداخت: {exc}"}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "detail": "پاسخ نامعتبر از سرور"})


class CheckRechargeStatusWorker(QThread):
    finished_signal = pyqtSignal(dict)

    def __init__(self, order_id: str):
        super().__init__()
        self.order_id = str(order_id or "").strip()

    def run(self):
        try:
            res = SmsService.check_recharge_status(order_id=self.order_id)
        except Exception as exc:
            res = {"success": False, "detail": f"خطا در استعلام وضعیت پرداخت: {exc}"}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "detail": "پاسخ نامعتبر از سرور"})


class FetchWalletBalanceWorker(QThread):
    finished_signal = pyqtSignal(dict)

    def run(self):
        try:
            res = SmsService.get_wallet_balance()
        except Exception as exc:
            res = {"success": False, "balance_toman": 0, "detail": str(exc)}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "balance_toman": 0})


class PaySmsWalletWorker(QThread):
    finished_signal = pyqtSignal(dict)

    def __init__(self, sms_count: int, discount_code: str = "", trainer_phone: Optional[str] = None):
        super().__init__()
        self.sms_count = int(sms_count)
        self.discount_code = str(discount_code or "").strip()
        self.trainer_phone = trainer_phone

    def run(self):
        try:
            res = SmsService.pay_sms_recharge_with_wallet(
                sms_count=self.sms_count,
                trainer_phone=self.trainer_phone,
                discount_code=self.discount_code,
            )
        except Exception as exc:
            res = {"success": False, "detail": f"خطا در پرداخت از کیف پول: {exc}"}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "detail": "پاسخ نامعتبر از سرور"})


class _TopBadgeLabel(QLabel):
    """Pill badge label that renders a crisp vector ✕ icon instead of missing font glyphs."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._error_fg = QColor("#F87171")

    def set_error_color(self, hex_color: str):
        self._error_fg = QColor(hex_color)
        self.update()

    def paintEvent(self, event):
        raw = self.text()
        if not raw.startswith("✕ "):
            super().paintEvent(event)
            return

        # Let Qt draw the styled QLabel background/border without the text
        clean_text = raw[2:]
        saved_text = raw
        self.blockSignals(True)
        super().setText("")
        self.blockSignals(False)
        super().paintEvent(event)
        self.blockSignals(True)
        super().setText(saved_text)
        self.blockSignals(False)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(self.font())
        painter.setPen(self._error_fg)

        fm = painter.fontMetrics()
        icon_size = 10
        gap = 6
        text_w = fm.horizontalAdvance(clean_text)
        total_w = text_w + gap + icon_size
        rect = self.contentsRect()
        start_x = rect.center().x() - total_w // 2

        # Draw text first (left) using explicit RTL direction so `✕ ۱,۵۰۰ — حداکثر ۱,۰۰۰ مجاز است` orders naturally
        text_rect = rect.adjusted(0, 0, 0, 0)
        text_rect.setLeft(start_x)
        text_rect.setWidth(text_w + 4)
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            "\u200f" + clean_text,
        )

        ix = start_x + text_w + gap
        iy = rect.center().y() - icon_size // 2
        pen = QPen(self._error_fg, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(ix, iy, ix + icon_size, iy + icon_size)
        painter.drawLine(ix + icon_size, iy, ix, iy + icon_size)
        painter.end()


class SmsRechargeDialog(QDialog):
    """
    Animated, physics-driven SMS package recharge dialog backed by Zibal gateway.
    3-page QStackedWidget:
      0 - Select count & launch Zibal checkout
      1 - Waiting & live status polling
      2 - Payment success digital receipt
    """

    MIN_SMS = 50
    MAX_SMS = 1000
    STEP_SMS = 50
    UNIT_PRICE_TOMAN = 300
    QUICK_CHIPS = (50, 100, 250, 500, 1000)

    BOUNCE_KEYFRAMES = (1000, 900, 1000, 950, 1000, 975, 1000)
    BOUNCE_DURATIONS = (90, 110, 100, 95, 85, 80, 75)

    DEFAULT_HELPER_TEXT = "حداکثر مقدار قابل قبول برای خرید بسته پیامکی ۱,۰۰۰ عدد می‌باشد."
    TELEGRAM_SUPPORT_URL = "https://t.me/AqaSamadi"

    recharged_signal = pyqtSignal(int)
    recharge_completed = pyqtSignal(int)
    wallet_balance_updated = pyqtSignal(int)

    def __init__(
        self,
        parent=None,
        current_balance: int = 0,
        wallet_balance_toman: Optional[int] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("شارژ آنلاین بسته پیامکی")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        try:
            self.current_balance = max(0, int(current_balance or 0))
        except (TypeError, ValueError):
            self.current_balance = 0

        if wallet_balance_toman is None:
            self.wallet_balance_toman = 0
            self._wallet_balance_loaded = False
        else:
            try:
                self.wallet_balance_toman = max(0, int(wallet_balance_toman or 0))
            except (TypeError, ValueError):
                self.wallet_balance_toman = 0
            self._wallet_balance_loaded = True

        self.current_count = 100
        self.is_valid = True
        self._badge_mode = "valid"  # valid | error_max | error_min | error_invalid
        self._displayed_price = self.current_count * self.UNIT_PRICE_TOMAN
        self.target_price = self._displayed_price
        self._current_order: Dict[str, Any] = {}
        self._has_emitted_recharge = False

        # Re-entrancy / animation guards
        self._syncing_input = False
        self._animating_slider = False
        self._bouncing = False

        # Workers & timers
        self._create_worker: Optional[CreateRechargeOrderWorker] = None
        self._poll_worker: Optional[CheckRechargeStatusWorker] = None
        self._wallet_fetch_worker: Optional[FetchWalletBalanceWorker] = None
        self._wallet_pay_worker: Optional[PaySmsWalletWorker] = None
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3000)
        self._poll_timer.timeout.connect(self._poll_payment_status)

        dlg_w, dlg_h = compute_responsive_size(580, 610, widget=self, min_w=380, min_h=380)
        self.resize(dlg_w, dlg_h)
        self.setMinimumSize(min(380, dlg_w), min(380, dlg_h))

        self._build_ui()
        self._setup_animations()
        self._apply_theme()

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

        # Ensure initial UI reflects default valid value (100) cleanly
        self._update_wallet_pill_text()
        self._sync_ui_for_valid_count(100, animate_slider=False, animate_price=False, update_text=True)

        if not self._wallet_balance_loaded:
            self._fetch_wallet_balance_async()

    # =========================================================================
    # UI Construction
    # =========================================================================

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.stack = QStackedWidget(self)
        self.stack.setObjectName("smsRechargeStack")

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
        page_lay.setContentsMargins(20, 14, 20, 14)
        page_lay.setSpacing(10)

        # Scrollable content area for safe small-screen fit
        content = QWidget()
        content.setObjectName("smsRechargeContent")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(9)

        # Title header
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self.lbl_title = QLabel("شارژ آنلاین بسته پیامکی")
        self.lbl_title.setObjectName("smsDlgTitle")
        self.lbl_subtitle = QLabel("انتخاب تعداد دلخواه و پرداخت آنی از طریق درگاه امن زیبال")
        self.lbl_subtitle.setObjectName("smsDlgSubtitle")
        title_col.addWidget(self.lbl_title)
        title_col.addWidget(self.lbl_subtitle)
        hdr_row.addLayout(title_col, 1)

        self.lbl_unit_pill = QLabel(f"هر پیامک: {_to_persian_num(self.UNIT_PRICE_TOMAN)} تومان")
        self.lbl_unit_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hdr_row.addWidget(self.lbl_unit_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(hdr_row)

        # Balance Preview Card (SMS balance + Wallet balance pill)
        self.balance_card = QFrame()
        self.balance_card.setObjectName("smsBalancePreviewCard")
        bal_lay = QHBoxLayout(self.balance_card)
        bal_lay.setContentsMargins(14, 9, 14, 9)
        bal_lay.setSpacing(8)
        self.lbl_balance_title = QLabel("وضعیت اعتبار:")
        self.lbl_balance_preview = QLabel("")
        self.lbl_balance_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_wallet_pill = QLabel("کیف پول: ۰ تومان")
        self.lbl_wallet_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bal_lay.addWidget(self.lbl_balance_title)
        bal_lay.addWidget(self.lbl_balance_preview)
        bal_lay.addStretch()
        bal_lay.addWidget(self.lbl_wallet_pill)
        lay.addWidget(self.balance_card)

        # Slider + Live Top Badge Card
        self.selector_card = QFrame()
        self.selector_card.setObjectName("smsSelectorCard")
        sel_lay = QVBoxLayout(self.selector_card)
        sel_lay.setContentsMargins(16, 12, 16, 12)
        sel_lay.setSpacing(9)

        # Top live pill badge directly above slider
        badge_row = QHBoxLayout()
        badge_row.addStretch()
        self.lbl_top_badge = _TopBadgeLabel("۱۰۰ پیامک")
        self.lbl_top_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_top_badge.setMinimumWidth(148)
        self.lbl_top_badge.setFixedHeight(32)
        badge_row.addWidget(self.lbl_top_badge)
        badge_row.addStretch()
        sel_lay.addLayout(badge_row)

        # Explicit LTR container so [-50] sits on the LEFT (50) and [+50] sits on the RIGHT (1,000)
        slider_box = QWidget()
        slider_box.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        slider_box.setStyleSheet("background: transparent;")
        slider_box_lay = QVBoxLayout(slider_box)
        slider_box_lay.setContentsMargins(0, 0, 0, 0)
        slider_box_lay.setSpacing(4)

        slider_row = QHBoxLayout()
        slider_row.setContentsMargins(0, 0, 0, 0)
        slider_row.setSpacing(10)

        self.btn_minus = QPushButton("−۵۰")
        self.btn_minus.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.btn_minus.setFixedSize(56, 34)
        self.btn_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_minus.setToolTip("کاهش ۵۰ پیامک")
        self.btn_minus.clicked.connect(self._on_step_minus)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.slider.setRange(self.MIN_SMS, self.MAX_SMS)
        self.slider.setSingleStep(self.STEP_SMS)
        self.slider.setPageStep(self.STEP_SMS)
        self.slider.setValue(self.current_count)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.slider.setFixedHeight(28)
        self.slider.valueChanged.connect(self._on_slider_value_changed)

        self.btn_plus = QPushButton("+۵۰")
        self.btn_plus.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.btn_plus.setFixedSize(56, 34)
        self.btn_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_plus.setToolTip("افزایش ۵۰ پیامک")
        self.btn_plus.clicked.connect(self._on_step_plus)

        slider_row.addWidget(self.btn_minus)
        slider_row.addWidget(self.slider, 1)
        slider_row.addWidget(self.btn_plus)
        slider_box_lay.addLayout(slider_row)

        # Subtle min/max scale captions beneath slider aligned strictly to LTR track ends
        scale_row = QHBoxLayout()
        scale_row.setContentsMargins(66, 0, 66, 0)
        self.lbl_scale_min = QLabel("۵۰")
        self.lbl_scale_max = QLabel("۱,۰۰۰")
        scale_row.addWidget(self.lbl_scale_min)
        scale_row.addStretch()
        scale_row.addWidget(self.lbl_scale_max)
        slider_box_lay.addLayout(scale_row)

        sel_lay.addWidget(slider_box)

        # Manual Input Row (no confirm button!)
        input_row = QHBoxLayout()
        input_row.setSpacing(10)
        self.lbl_input_caption = QLabel("تعداد دلخواه:")
        self.txt_count = QLineEdit()
        self.txt_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_count.setPlaceholderText("مثلاً ۹۹ یا ۵۰۰")
        self.txt_count.setFixedHeight(36)
        self.txt_count.setMaximumWidth(180)
        self.txt_count.textChanged.connect(self._on_manual_text_changed)
        self.lbl_input_suffix = QLabel("پیامک خدماتی")
        input_row.addWidget(self.lbl_input_caption)
        input_row.addWidget(self.txt_count, 1)
        input_row.addWidget(self.lbl_input_suffix)
        input_row.addStretch()
        sel_lay.addLayout(input_row)

        # Helper / Validation note
        self.lbl_helper = QLabel(self.DEFAULT_HELPER_TEXT)
        self.lbl_helper.setWordWrap(True)
        sel_lay.addWidget(self.lbl_helper)

        # 5 Quick Chips Row
        chips_row = QHBoxLayout()
        chips_row.setSpacing(7)
        self.chip_buttons: Dict[int, QPushButton] = {}
        for val in self.QUICK_CHIPS:
            btn = QPushButton(_to_persian_num(val))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(32)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _checked=False, v=val: self._on_chip_clicked(v))
            self.chip_buttons[val] = btn
            chips_row.addWidget(btn)
        sel_lay.addLayout(chips_row)

        lay.addWidget(self.selector_card)

        # Animated Total Price Card
        self.price_card = QFrame()
        self.price_card.setObjectName("smsPriceCard")
        price_lay = QHBoxLayout(self.price_card)
        price_lay.setContentsMargins(16, 12, 16, 12)
        price_lay.setSpacing(10)

        price_meta = QVBoxLayout()
        price_meta.setSpacing(2)
        self.lbl_price_title = QLabel("مبلغ قابل پرداخت")
        self.lbl_price_formula = QLabel("هر پیامک خدماتی: ۳۰۰ تومان")
        price_meta.addWidget(self.lbl_price_title)
        price_meta.addWidget(self.lbl_price_formula)
        price_lay.addLayout(price_meta, 1)

        self.lbl_price = QLabel("۳۰,۰۰۰ تومان")
        self.lbl_price.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        font_p = QFont()
        font_p.setPointSize(16)
        font_p.setBold(True)
        self.lbl_price.setFont(font_p)
        price_lay.addWidget(self.lbl_price)
        lay.addWidget(self.price_card)

        # Inline error banner (hidden until API error)
        self.lbl_api_error = QLabel("")
        self.lbl_api_error.setWordWrap(True)
        self.lbl_api_error.setVisible(False)
        lay.addWidget(self.lbl_api_error)

        lay.addStretch(1)

        scroll = create_transparent_scroll_area(content, "sms_recharge_p0")
        page_lay.addWidget(scroll, 1)

        # Inline wallet deficit notice + quick top-up button (always visible above CTAs when triggered)
        self.wallet_deficit_frame = QFrame()
        self.wallet_deficit_frame.setObjectName("smsWalletDeficitFrame")
        self.wallet_deficit_frame.setVisible(False)
        wd_lay = QHBoxLayout(self.wallet_deficit_frame)
        wd_lay.setContentsMargins(12, 8, 12, 8)
        wd_lay.setSpacing(10)
        self.lbl_wallet_deficit = QLabel("")
        self.lbl_wallet_deficit.setWordWrap(True)
        self.btn_topup_wallet = QPushButton("➕ شارژ کیف پول")
        self.btn_topup_wallet.setFixedHeight(32)
        self.btn_topup_wallet.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_topup_wallet.clicked.connect(self._on_open_wallet_topup)
        wd_lay.addWidget(self.lbl_wallet_deficit, 1)
        wd_lay.addWidget(self.btn_topup_wallet)
        page_lay.addWidget(self.wallet_deficit_frame)

        # Side-by-side Payment CTAs: Instant Wallet Pay + Direct Zibal Gateway
        cta_row = QHBoxLayout()
        cta_row.setSpacing(10)

        self.btn_pay_wallet = QPushButton("⚡ پرداخت آنی از کیف پول")
        self.btn_pay_wallet.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pay_wallet.setFixedHeight(44)
        self.btn_pay_wallet.clicked.connect(self._on_pay_wallet_clicked)

        self.btn_pay = QPushButton("💳 پرداخت مستقیم از درگاه زیبال")
        self.btn_pay.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pay.setFixedHeight(44)
        self.btn_pay.clicked.connect(self._on_pay_clicked)

        cta_row.addWidget(self.btn_pay_wallet, 1)
        cta_row.addWidget(self.btn_pay, 1)
        page_lay.addLayout(cta_row)

        # Minimal footer with Telegram support link only
        footer_row = QHBoxLayout()
        footer_row.setSpacing(6)
        footer_row.addStretch()
        self.lbl_footer_note = QLabel("پشتیبانی در تلگرام:")
        self.lbl_telegram_link = QLabel(
            f'<a href="{self.TELEGRAM_SUPPORT_URL}" style="text-decoration:none; font-weight:bold;">@AqaSamadi</a>'
        )
        self.lbl_telegram_link.setOpenExternalLinks(True)
        self.lbl_telegram_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        footer_row.addWidget(self.lbl_footer_note)
        footer_row.addWidget(self.lbl_telegram_link)
        footer_row.addStretch()
        page_lay.addLayout(footer_row)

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
            "پس از تکمیل پرداخت در مرورگر، این پنجره به‌صورت خودکار وضعیت تراکنش را تایید کرده "
            "و اعتبار پیامک شما را شارژ می‌کند."
        )
        self.lbl_wait_desc.setWordWrap(True)
        self.lbl_wait_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_lay.addWidget(self.lbl_wait_desc)

        self.wait_progress = QProgressBar()
        self.wait_progress.setRange(0, 0)
        self.wait_progress.setTextVisible(False)
        self.wait_progress.setFixedHeight(8)
        page_lay.addWidget(self.wait_progress)

        # Order Details Card
        self.wait_card = QFrame()
        self.wait_card.setObjectName("smsWaitCard")
        wc_lay = QVBoxLayout(self.wait_card)
        wc_lay.setContentsMargins(16, 14, 16, 14)
        wc_lay.setSpacing(10)

        self.lbl_wait_order_id = self._add_detail_row(wc_lay, "شماره سفارش:")
        self.lbl_wait_track_id = self._add_detail_row(wc_lay, "کد پیگیری زیبال (Track ID):")
        self.lbl_wait_sms_count = self._add_detail_row(wc_lay, "تعداد پیامک:")
        self.lbl_wait_amount = self._add_detail_row(wc_lay, "مبلغ سفارش:")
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

        self.lbl_success_icon = QLabel("✓")
        self.lbl_success_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_success_icon.setFixedSize(64, 64)
        page_lay.addWidget(self.lbl_success_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_success_title = QLabel("پرداخت موفق و شارژ پیامک انجام شد!")
        self.lbl_success_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_lay.addWidget(self.lbl_success_title)

        self.lbl_success_sub = QLabel("اعتبار خریداری‌شده به‌صورت آنی به پنل پیامکی شما اضافه گردید.")
        self.lbl_success_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_success_sub.setWordWrap(True)
        page_lay.addWidget(self.lbl_success_sub)

        self.receipt_card = QFrame()
        self.receipt_card.setObjectName("smsReceiptCard")
        rc_lay = QVBoxLayout(self.receipt_card)
        rc_lay.setContentsMargins(16, 14, 16, 14)
        rc_lay.setSpacing(10)

        self.lbl_rc_ref_id = self._add_detail_row(rc_lay, "شماره رسید بانک (Ref ID):")
        self.lbl_rc_track_id = self._add_detail_row(rc_lay, "کد پیگیری زیبال (Track ID):")
        self.lbl_rc_sms_count = self._add_detail_row(rc_lay, "تعداد پیامک افزوده‌شده:")
        self.lbl_rc_amount = self._add_detail_row(rc_lay, "مبلغ پرداختی:")
        self.lbl_rc_new_balance = self._add_detail_row(rc_lay, "موجودی جدید پیامک:")
        self.lbl_rc_wallet_balance = self._add_detail_row(rc_lay, "موجودی جدید کیف پول:")
        self.lbl_rc_wallet_row_key = rc_lay.itemAt(rc_lay.count() - 1).layout().itemAt(0).widget()
        self.lbl_rc_wallet_row_key.setVisible(False)
        self.lbl_rc_wallet_balance.setVisible(False)
        self.lbl_rc_date = self._add_detail_row(rc_lay, "تاریخ و ساعت پرداخت:")
        page_lay.addWidget(self.receipt_card)

        page_lay.addStretch(1)

        self.btn_close_success = QPushButton("بستن و بازگشت به پنل پیامک")
        self.btn_close_success.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close_success.setFixedHeight(44)
        self.btn_close_success.clicked.connect(self.accept)
        page_lay.addWidget(self.btn_close_success)

        return page

    def _add_detail_row(self, parent_layout: QVBoxLayout, label_text: str) -> QLabel:
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl_k = QLabel(label_text)
        lbl_k.setProperty("smsDetailKey", True)
        lbl_v = QLabel("—")
        lbl_v.setProperty("smsDetailVal", True)
        lbl_v.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(lbl_k)
        row.addStretch()
        row.addWidget(lbl_v)
        parent_layout.addLayout(row)
        return lbl_v

    # =========================================================================
    # Animations
    # =========================================================================

    def _setup_animations(self):
        self.slide_anim = QPropertyAnimation(self.slider, b"value", self)
        self.slide_anim.setDuration(200)
        self.slide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide_anim.finished.connect(self._on_slide_anim_finished)

        self.price_anim = QVariantAnimation(self)
        self.price_anim.setDuration(190)
        self.price_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.price_anim.valueChanged.connect(self._on_price_anim_tick)
        self.price_anim.finished.connect(self._on_price_anim_finished)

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
        target = max(self.MIN_SMS, min(self.MAX_SMS, int(target_val)))
        if self.bounce_anim.state() == QSequentialAnimationGroup.State.Running:
            self.bounce_anim.stop()
        self._bouncing = False

        if self.slide_anim.state() == QPropertyAnimation.State.Running:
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

    def _trigger_max_bounce(self):
        if self.slide_anim.state() == QPropertyAnimation.State.Running:
            self.slide_anim.stop()
        self._animating_slider = False

        if self.bounce_anim.state() == QSequentialAnimationGroup.State.Running:
            self.bounce_anim.stop()

        self._bouncing = True
        self._populate_bounce_keyframes(self.slider.value())
        self.bounce_anim.start()

    def _on_slide_anim_finished(self):
        self._animating_slider = False

    def _on_bounce_finished(self):
        self._bouncing = False

    def _animate_price_to(self, target_price: int):
        target = max(0, int(target_price))
        self.target_price = target
        if self.price_anim.state() == QVariantAnimation.State.Running:
            self.price_anim.stop()

        start = int(self._displayed_price)
        if start == target:
            self.lbl_price.setText(f"{_to_persian_num(target)} تومان")
            return

        self.price_anim.setStartValue(start)
        self.price_anim.setEndValue(target)
        self.price_anim.start()

    def _on_price_anim_tick(self, value):
        if not self.is_valid:
            return
        try:
            int_val = int(round(float(value)))
        except (TypeError, ValueError):
            return
        self._displayed_price = int_val
        self.lbl_price.setText(f"{_to_persian_num(int_val)} تومان")

    def _on_price_anim_finished(self):
        if not self.is_valid:
            return
        self._displayed_price = int(self.target_price)
        self.lbl_price.setText(f"{_to_persian_num(self._displayed_price)} تومان")

    # =========================================================================
    # State Sync & Input Handlers
    # =========================================================================

    def _sync_ui_for_valid_count(
        self,
        count: int,
        *,
        animate_slider: bool,
        animate_price: bool,
        update_text: bool,
    ):
        count = max(self.MIN_SMS, min(self.MAX_SMS, int(count)))
        self.current_count = count
        self.is_valid = True
        self._badge_mode = "valid"

        if update_text:
            self._syncing_input = True
            self.txt_count.setText(_to_persian_num(count, use_commas=False))
            self._syncing_input = False

        if animate_slider:
            self._animate_slider_to(count)
        else:
            if self.bounce_anim.state() == QSequentialAnimationGroup.State.Running:
                self.bounce_anim.stop()
            if self.slide_anim.state() == QPropertyAnimation.State.Running:
                self.slide_anim.stop()
            self._bouncing = False
            self._animating_slider = False
            self.slider.blockSignals(True)
            self.slider.setValue(count)
            self.slider.blockSignals(False)

        self.lbl_top_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_top_badge.setText(f"{_to_persian_num(count)} پیامک")
        self.lbl_helper.setText(self.DEFAULT_HELPER_TEXT)
        self.lbl_api_error.setVisible(False)

        total_price = count * self.UNIT_PRICE_TOMAN
        self.target_price = total_price
        if animate_price:
            self._animate_price_to(total_price)
        else:
            if self.price_anim.state() == QVariantAnimation.State.Running:
                self.price_anim.stop()
            self._displayed_price = total_price
            self.lbl_price.setText(f"{_to_persian_num(total_price)} تومان")

        new_bal = self.current_balance + count
        self.lbl_balance_preview.setText(
            f"{_to_persian_num(self.current_balance)} به {_to_persian_num(new_bal)} پیامک"
        )

        self.btn_pay.setEnabled(True)
        self.btn_pay_wallet.setEnabled(True)
        if self._wallet_balance_loaded and self.wallet_balance_toman >= total_price:
            self.wallet_deficit_frame.setVisible(False)
        self._update_chip_styles(active_value=count)
        self._apply_dynamic_validation_styles()

    def _set_invalid_state(self, mode: str, parsed_value: Optional[int] = None):
        self.is_valid = False
        self._badge_mode = mode
        self.btn_pay.setEnabled(False)
        self.btn_pay_wallet.setEnabled(False)
        self.lbl_api_error.setVisible(False)
        self.wallet_deficit_frame.setVisible(False)

        if self.price_anim.state() == QVariantAnimation.State.Running:
            self.price_anim.stop()
        self.target_price = 0
        self.lbl_price.setText("— تومان")
        self.lbl_balance_preview.setText(
            f"موجودی فعلی: {_to_persian_num(self.current_balance)} پیامک"
        )

        if mode == "error_max":
            val_txt = _to_persian_num(parsed_value or 0)
            self.lbl_top_badge.setTextFormat(Qt.TextFormat.PlainText)
            self.lbl_top_badge.setText(f"✕ {val_txt} — حداکثر ۱,۰۰۰ مجاز است")
            self.lbl_helper.setText(self.DEFAULT_HELPER_TEXT)
            self._trigger_max_bounce()
        elif mode == "error_min":
            val_txt = _to_persian_num(parsed_value if parsed_value is not None else 0)
            self.lbl_top_badge.setTextFormat(Qt.TextFormat.PlainText)
            self.lbl_top_badge.setText(f"✕ {val_txt} — حداقل ۵۰ پیامک")
            self.lbl_helper.setText("حداقل مقدار قابل قبول برای خرید بسته پیامکی ۵۰ عدد می‌باشد. (حداکثر ۱,۰۰۰ عدد)")
            self._animate_slider_to(self.MIN_SMS, duration=180)
        else:
            self.lbl_top_badge.setTextFormat(Qt.TextFormat.PlainText)
            self.lbl_top_badge.setText("✕ مقدار نامعتبر")
            self.lbl_helper.setText("لطفاً عددی بین ۵۰ تا ۱,۰۰۰ وارد نمایید.")
            self._animate_slider_to(self.MIN_SMS, duration=180)

        self._update_chip_styles(active_value=None)
        self._apply_dynamic_validation_styles()

    def _on_slider_value_changed(self, value: int):
        if self._bouncing or self._animating_slider or self._syncing_input:
            return
        snapped = max(self.MIN_SMS, min(self.MAX_SMS, round(value / self.STEP_SMS) * self.STEP_SMS))
        if snapped != value:
            self.slider.blockSignals(True)
            self.slider.setValue(snapped)
            self.slider.blockSignals(False)
        self._sync_ui_for_valid_count(snapped, animate_slider=False, animate_price=True, update_text=True)

    def _on_manual_text_changed(self, text: str):
        if self._syncing_input:
            return

        parsed = _parse_sms_count_input(text)
        if parsed is None:
            self._set_invalid_state("error_invalid", None)
            return

        if parsed > self.MAX_SMS:
            self._set_invalid_state("error_max", parsed)
            return

        if parsed < self.MIN_SMS:
            self._set_invalid_state("error_min", parsed)
            return

        self._sync_ui_for_valid_count(parsed, animate_slider=True, animate_price=True, update_text=False)

    def _on_step_minus(self):
        if not self.is_valid:
            target = self.MAX_SMS if self._badge_mode == "error_max" else self.MIN_SMS
        elif self.current_count % self.STEP_SMS == 0:
            target = max(self.MIN_SMS, self.current_count - self.STEP_SMS)
        else:
            target = max(self.MIN_SMS, (self.current_count // self.STEP_SMS) * self.STEP_SMS)
        self._sync_ui_for_valid_count(target, animate_slider=True, animate_price=True, update_text=True)

    def _on_step_plus(self):
        if not self.is_valid:
            target = self.MAX_SMS if self._badge_mode == "error_max" else self.MIN_SMS
        elif self.current_count % self.STEP_SMS == 0:
            target = min(self.MAX_SMS, self.current_count + self.STEP_SMS)
        else:
            target = min(self.MAX_SMS, ((self.current_count // self.STEP_SMS) + 1) * self.STEP_SMS)
        self._sync_ui_for_valid_count(target, animate_slider=True, animate_price=True, update_text=True)

    def _on_chip_clicked(self, value: int):
        self._sync_ui_for_valid_count(value, animate_slider=True, animate_price=True, update_text=True)

    # =========================================================================
    # Wallet Integration Helpers
    # =========================================================================

    def _fetch_wallet_balance_async(self):
        if self._wallet_fetch_worker is not None and self._wallet_fetch_worker.isRunning():
            return
        self._wallet_fetch_worker = FetchWalletBalanceWorker()
        self._wallet_fetch_worker.finished_signal.connect(self._on_wallet_balance_fetched)
        self._wallet_fetch_worker.start()

    def _on_wallet_balance_fetched(self, res: dict):
        if isinstance(res, dict) and res.get("success"):
            try:
                self.wallet_balance_toman = max(0, int(res.get("balance_toman") or 0))
            except (TypeError, ValueError):
                self.wallet_balance_toman = 0
            self._wallet_balance_loaded = True
            self._update_wallet_pill_text()
            if self.is_valid and self.wallet_balance_toman >= self.current_count * self.UNIT_PRICE_TOMAN:
                self.wallet_deficit_frame.setVisible(False)

    def _update_wallet_pill_text(self):
        if not hasattr(self, "lbl_wallet_pill"):
            return
        if self._wallet_balance_loaded:
            self.lbl_wallet_pill.setText(f"کیف پول: {_to_persian_num(self.wallet_balance_toman)} تومان")
        else:
            self.lbl_wallet_pill.setText("کیف پول: ...")

    def _get_discount_code(self) -> str:
        return ""

    def _show_wallet_deficit(self, wallet_bal: int, required: int, deficit: int):
        self.wallet_balance_toman = max(0, int(wallet_bal))
        self._wallet_balance_loaded = True
        self._update_wallet_pill_text()
        self.lbl_api_error.setVisible(False)
        self.lbl_wallet_deficit.setText(
            f"موجودی کیف پول کافی نیست — کسری: {_to_persian_num(max(0, int(deficit)))} تومان"
        )
        self.wallet_deficit_frame.setVisible(True)

    def _on_open_wallet_topup(self):
        from nemov.views.components.wallet_topup_dialog import WalletTopupDialog

        dlg = WalletTopupDialog(self, current_balance=self.wallet_balance_toman)
        dlg.topup_completed.connect(self._on_embedded_topup_completed)
        dlg.exec()

    def _on_embedded_topup_completed(self, new_wallet_balance: int):
        try:
            bal = max(0, int(new_wallet_balance or 0))
        except (TypeError, ValueError):
            bal = 0
        self.wallet_balance_toman = bal
        self._wallet_balance_loaded = True
        self._update_wallet_pill_text()
        self.wallet_balance_updated.emit(bal)
        if self.is_valid and bal >= self.current_count * self.UNIT_PRICE_TOMAN:
            self.wallet_deficit_frame.setVisible(False)

    def _on_pay_wallet_clicked(self):
        if not self.is_valid:
            return
        if self._wallet_pay_worker is not None and self._wallet_pay_worker.isRunning():
            return

        required = self.current_count * self.UNIT_PRICE_TOMAN
        if self._wallet_balance_loaded and self.wallet_balance_toman < required:
            self._show_wallet_deficit(self.wallet_balance_toman, required, required - self.wallet_balance_toman)
            return

        self.lbl_api_error.setVisible(False)
        self.wallet_deficit_frame.setVisible(False)
        self.btn_pay_wallet.setEnabled(False)
        self.btn_pay.setEnabled(False)
        self.btn_pay_wallet.setText("در حال کسر از کیف پول...")

        self._wallet_pay_worker = PaySmsWalletWorker(
            sms_count=self.current_count,
            discount_code=self._get_discount_code(),
        )
        self._wallet_pay_worker.finished_signal.connect(self._on_wallet_pay_finished)
        self._wallet_pay_worker.start()

    def _on_wallet_pay_finished(self, res: dict):
        self.btn_pay_wallet.setText("⚡ پرداخت آنی از کیف پول")
        self.btn_pay_wallet.setEnabled(self.is_valid)
        self.btn_pay.setEnabled(self.is_valid)

        if not res.get("success"):
            if res.get("error_code") == "INSUFFICIENT_WALLET_BALANCE":
                w_bal = int(res.get("wallet_balance_toman") if res.get("wallet_balance_toman") is not None else self.wallet_balance_toman)
                req = int(res.get("required_toman") if res.get("required_toman") is not None else (self.current_count * self.UNIT_PRICE_TOMAN))
                deficit = int(res.get("deficit_toman") if res.get("deficit_toman") is not None else max(0, req - w_bal))
                self._show_wallet_deficit(w_bal, req, deficit)
                return
            detail = str(res.get("detail") or res.get("message") or "خطا در پرداخت از کیف پول.")
            self.lbl_api_error.setText(detail)
            self.lbl_api_error.setVisible(True)
            return

        new_wallet_bal = int(
            res.get("new_wallet_balance")
            if res.get("new_wallet_balance") is not None
            else max(0, self.wallet_balance_toman - int(res.get("amount_toman") or 0))
        )
        self.wallet_balance_toman = new_wallet_bal
        self._wallet_balance_loaded = True
        self._update_wallet_pill_text()
        self.wallet_balance_updated.emit(new_wallet_bal)
        self._show_success_receipt(res, from_wallet=True)

    # =========================================================================
    # Payment Flow (Create Order -> Poll Status -> Receipt)
    # =========================================================================

    def _on_pay_clicked(self):
        if not self.is_valid:
            return
        if self._create_worker is not None and self._create_worker.isRunning():
            return

        self.lbl_api_error.setVisible(False)
        self.wallet_deficit_frame.setVisible(False)
        self.btn_pay.setEnabled(False)
        self.btn_pay_wallet.setEnabled(False)
        self.btn_pay.setText("در حال اتصال به درگاه زیبال...")

        self._create_worker = CreateRechargeOrderWorker(sms_count=self.current_count)
        self._create_worker.finished_signal.connect(self._on_order_created)
        self._create_worker.start()

    def _on_order_created(self, res: dict):
        self.btn_pay.setText("💳 پرداخت مستقیم از درگاه زیبال")
        if not res.get("success"):
            self.btn_pay.setEnabled(self.is_valid)
            self.btn_pay_wallet.setEnabled(self.is_valid)
            detail = str(res.get("detail") or "خطا در ایجاد سفارش پرداخت.")
            self.lbl_api_error.setText(detail)
            self.lbl_api_error.setVisible(True)
            return

        self._current_order = dict(res)
        self._has_emitted_recharge = False
        order_id = str(res.get("order_id") or "-")
        track_id = str(res.get("track_id") or "-")
        sms_count = int(res.get("sms_count") or self.current_count)
        amount_toman = int(res.get("amount_toman") or (sms_count * self.UNIT_PRICE_TOMAN))
        payment_url = str(res.get("payment_url") or "")

        self.lbl_wait_order_id.setText(order_id)
        self.lbl_wait_track_id.setText(track_id)
        self.lbl_wait_sms_count.setText(f"{_to_persian_num(sms_count)} پیامک")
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
            opened = QDesktopServices.openUrl(QUrl(url))
            if not opened:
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
        order_id = str(self._current_order.get("order_id") or "").strip()
        if not order_id:
            return
        if self._poll_worker is not None and self._poll_worker.isRunning():
            return
        if self.stack.currentIndex() != 1 and not force:
            return

        self._poll_worker = CheckRechargeStatusWorker(order_id=order_id)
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
        credited = bool(res.get("credited"))

        if credited or status == "paid":
            self._show_success_receipt(res)
            return

        if status == "failed":
            self._poll_timer.stop()
            self.wait_progress.setVisible(False)
            self.lbl_wait_status.setText(
                "تراکنش ناموفق بود یا لغو شد. در صورت کسر وجه، مبلغ طبق قوانین شاپرک ظرف حداکثر ۷۲ ساعت کاری خودکار برگشت داده می‌شود."
            )
            return

        self.lbl_wait_status.setText("پرداخت هنوز تایید نشده است — در حال انتظار...")

    def _show_success_receipt(self, data: dict, *, from_wallet: bool = False):
        self._poll_timer.stop()
        self.wait_progress.setVisible(False)

        ref_id = str(data.get("ref_id") or ("WALLET" if from_wallet else "-"))
        track_id = str(data.get("track_id") or data.get("tx_id") or self._current_order.get("track_id") or "-")
        sms_count = int(data.get("sms_count") or self._current_order.get("sms_count") or self.current_count)
        amount_toman = int(data.get("amount_toman") or self._current_order.get("amount_toman") or (sms_count * self.UNIT_PRICE_TOMAN))
        new_balance = int(
            data.get("new_sms_balance")
            if data.get("new_sms_balance") is not None
            else (
                data.get("new_balance")
                if data.get("new_balance") is not None
                else (self.current_balance + sms_count)
            )
        )
        paid_at = str(data.get("paid_at_shamsi") or "همین لحظه")

        self.lbl_rc_ref_id.setText("کیف پول (پرداخت آنی)" if from_wallet else ref_id)
        self.lbl_rc_track_id.setText(track_id)
        self.lbl_rc_sms_count.setText(f"{_to_persian_num(sms_count)} پیامک")
        self.lbl_rc_amount.setText(f"{_to_persian_num(amount_toman)} تومان")
        self.lbl_rc_new_balance.setText(f"{_to_persian_num(new_balance)} پیامک")
        if from_wallet and data.get("new_wallet_balance") is not None:
            new_w_bal = int(data.get("new_wallet_balance"))
            self.lbl_rc_wallet_balance.setText(f"{_to_persian_num(new_w_bal)} تومان")
            self.lbl_rc_wallet_row_key.setVisible(True)
            self.lbl_rc_wallet_balance.setVisible(True)
        else:
            self.lbl_rc_wallet_row_key.setVisible(False)
            self.lbl_rc_wallet_balance.setVisible(False)
        self.lbl_rc_date.setText(paid_at)

        self.current_balance = new_balance
        self.stack.setCurrentIndex(2)

        if not self._has_emitted_recharge:
            self._has_emitted_recharge = True
            self.recharged_signal.emit(new_balance)
            self.recharge_completed.emit(new_balance)

    def _on_cancel_waiting(self):
        self._poll_timer.stop()
        self.btn_pay.setEnabled(self.is_valid)
        self.btn_pay_wallet.setEnabled(self.is_valid)
        self.btn_pay.setText("💳 پرداخت مستقیم از درگاه زیبال")
        self.stack.setCurrentIndex(0)

    # =========================================================================
    # Theming (Dark & Light ThemeManager)
    # =========================================================================

    def _on_theme_changed(self, _theme_key: str):
        self._apply_theme()

    def _apply_theme(self):
        pal = ThemeManager.get_current_palette()
        e_bg, e_fg, e_bd, e_hv = ThemeManager.get_tone_colors("emerald", pal)
        b_bg, b_fg, b_bd, _ = ThemeManager.get_tone_colors("blue", pal)
        a_bg, a_fg, a_bd, _ = ThemeManager.get_tone_colors("amber", pal)
        r_bg, r_fg, r_bd, _ = ThemeManager.get_tone_colors("rose", pal)

        self.setStyleSheet(f"""
            QDialog {{
                background-color: {pal.bg_dialog};
                color: {pal.text_primary};
            }}
        """)

        self.lbl_title.setStyleSheet(
            f"font-size: 16px; font-weight: bold; color: {pal.text_primary}; background: transparent;"
        )
        self.lbl_subtitle.setStyleSheet(
            f"font-size: 11px; color: {pal.text_muted}; background: transparent;"
        )
        self.lbl_unit_pill.setStyleSheet(f"""
            QLabel {{
                background-color: {b_bg};
                color: {b_fg};
                border: 1px solid {b_bd};
                border-radius: 13px;
                padding: 4px 12px;
                min-height: 18px;
                font-size: 11px;
                font-weight: bold;
            }}
        """)

        # Balance preview card
        self.balance_card.setStyleSheet(f"""
            QFrame#smsBalancePreviewCard {{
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
        self.lbl_wallet_pill.setStyleSheet(f"""
            QLabel {{
                background-color: {a_bg};
                color: {a_fg};
                border: 1px solid {a_bd};
                border-radius: 10px;
                padding: 3px 10px;
                font-size: 11px;
                font-weight: bold;
            }}
        """)

        # Main selector card
        self.selector_card.setStyleSheet(f"""
            QFrame#smsSelectorCard {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border};
                border-radius: 12px;
            }}
        """)

        # Slider QSS (explicit transparent background prevents box artifact inside cards)
        track_bg = "#2A2E35" if pal.is_dark else "#CBD5E1"
        handle_bg = "#10B981" if pal.is_dark else "#059669"
        handle_bd = "#ECFDF5" if pal.is_dark else "#FFFFFF"
        self.slider.setStyleSheet(f"""
            QSlider {{
                background: transparent;
                border: none;
            }}
            QSlider::groove:horizontal {{
                background: {track_bg};
                height: 8px;
                border-radius: 4px;
            }}
            QSlider::sub-page:horizontal {{
                background: {handle_bg};
                height: 8px;
                border-radius: 4px;
            }}
            QSlider::handle:horizontal {{
                background: {handle_bg};
                border: 2px solid {handle_bd};
                width: 20px;
                height: 20px;
                margin: -7px 0;
                border-radius: 11px;
            }}
            QSlider::handle:horizontal:hover {{
                background: #047857;
            }}
        """)

        step_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 8px;
                font-size: 12px;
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

        # Price card
        self.price_card.setStyleSheet(f"""
            QFrame#smsPriceCard {{
                background-color: {e_bg};
                border: 1px solid {e_bd};
                border-radius: 12px;
            }}
        """)
        self.lbl_price_title.setStyleSheet(
            f"font-size: 13px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
        )
        self.lbl_price_formula.setStyleSheet(
            f"font-size: 11px; color: {pal.text_secondary}; background: transparent; border: none;"
        )
        self.lbl_price.setStyleSheet(
            f"font-size: 20px; font-weight: bold; color: {e_fg}; background: transparent; border: none;"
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

        # Inline wallet deficit notice + quick top-up button
        self.wallet_deficit_frame.setStyleSheet(f"""
            QFrame#smsWalletDeficitFrame {{
                background-color: {r_bg};
                border: 1px solid {r_bd};
                border-radius: 9px;
            }}
        """)
        self.lbl_wallet_deficit.setStyleSheet(
            f"font-size: 12px; font-weight: bold; color: {r_fg}; background: transparent; border: none;"
        )
        self.btn_topup_wallet.setStyleSheet(f"""
            QPushButton {{
                background-color: {e_bg};
                color: {e_fg};
                border: 1px solid {e_bd};
                border-radius: 7px;
                padding: 0 12px;
                font-size: 11px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: #059669;
                color: #FFFFFF;
                border-color: #059669;
            }}
        """)

        # Side-by-side payment buttons
        self.btn_pay_wallet.setStyleSheet(f"""
            QPushButton {{
                background-color: {a_bg};
                color: {a_fg};
                border: 1.5px solid {a_bd};
                border-radius: 10px;
                font-size: 13px;
                font-weight: bold;
                padding: 0 12px;
            }}
            QPushButton:hover {{
                background-color: {a_bd};
                color: #FFFFFF;
            }}
            QPushButton:disabled {{
                background-color: {pal.btn_sec_bg};
                color: {pal.text_muted};
                border: 1px solid {pal.border_light};
            }}
        """)

        # Primary Zibal pay button
        self.btn_pay.setStyleSheet(f"""
            QPushButton {{
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                font-size: 13px;
                font-weight: bold;
                padding: 0 12px;
            }}
            QPushButton:hover {{
                background-color: #047857;
            }}
            QPushButton:pressed {{
                background-color: #065F46;
            }}
            QPushButton:disabled {{
                background-color: {pal.btn_sec_bg};
                color: {pal.text_muted};
                border: 1px solid {pal.border_light};
            }}
        """)

        # Footer
        link_col = "#38BDF8" if pal.is_dark else "#0284C7"
        self.lbl_footer_note.setStyleSheet(
            f"font-size: 11px; color: {pal.text_muted}; background: transparent;"
        )
        self.lbl_telegram_link.setText(
            f'<a href="{self.TELEGRAM_SUPPORT_URL}" style="color:{link_col}; text-decoration:none; font-weight:bold;">@AqaSamadi</a>'
        )
        self.lbl_telegram_link.setStyleSheet("font-size: 11px; background: transparent;")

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
            QProgressBar {{
                background-color: {pal.border};
                border: none;
                border-radius: 4px;
            }}
            QProgressBar::chunk {{
                background-color: {e_hv};
                border-radius: 4px;
            }}
        """)
        self.wait_card.setStyleSheet(f"""
            QFrame#smsWaitCard {{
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
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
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
            QPushButton:hover {{
                background-color: {b_bd};
                color: #FFFFFF;
            }}
        """)
        self.btn_reopen_gateway.setStyleSheet(sec_btn_qss)
        self.btn_cancel_wait.setStyleSheet(sec_btn_qss)

        # Page 2 Success (vector anti-aliased checkmark so it never depends on font glyphs)
        self.lbl_success_icon.setStyleSheet("background: transparent; border: none;")
        self.lbl_success_icon.setPixmap(self._render_success_check_pixmap(64, e_bg, e_bd, e_fg))
        self.lbl_success_title.setStyleSheet(
            f"font-size: 17px; font-weight: bold; color: {e_fg}; background: transparent;"
        )
        self.lbl_success_sub.setStyleSheet(
            f"font-size: 12px; color: {pal.text_secondary}; background: transparent;"
        )
        self.receipt_card.setStyleSheet(f"""
            QFrame#smsReceiptCard {{
                background-color: {pal.bg_card};
                border: 1px solid {e_bd};
                border-radius: 12px;
            }}
        """)
        self.btn_close_success.setStyleSheet(f"""
            QPushButton {{
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                font-size: 13px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: #047857;
            }}
        """)

        for lbl in self.findChildren(QLabel):
            if lbl.property("smsDetailKey"):
                lbl.setStyleSheet(
                    f"font-size: 12px; color: {pal.text_muted}; background: transparent; border: none;"
                )
            elif lbl.property("smsDetailVal"):
                lbl.setStyleSheet(
                    f"font-size: 12px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
                )

        # Dynamic badge/input/helper/chip styling
        self._apply_dynamic_validation_styles()
        self._update_chip_styles(active_value=self.current_count if self.is_valid else None)

    @staticmethod
    def _render_success_check_pixmap(size: int, bg_hex: str, border_hex: str, fg_hex: str) -> QPixmap:
        dpr = 2
        px = QPixmap(size * dpr, size * dpr)
        px.setDevicePixelRatio(dpr)
        px.fill(Qt.GlobalColor.transparent)
        painter = QPainter(px)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(QColor(bg_hex))
        painter.setPen(QPen(QColor(border_hex), 2.2))
        painter.drawEllipse(3, 3, size - 6, size - 6)
        check_pen = QPen(QColor(fg_hex), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(check_pen)
        painter.drawLine(int(size * 0.30), int(size * 0.52), int(size * 0.44), int(size * 0.66))
        painter.drawLine(int(size * 0.44), int(size * 0.66), int(size * 0.71), int(size * 0.35))
        painter.end()
        return px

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
            self.txt_count.setStyleSheet(f"""
                QLineEdit {{
                    background-color: {pal.input_bg};
                    color: {pal.text_primary};
                    border: 1px solid {pal.input_border};
                    border-radius: 8px;
                    padding: 4px 10px;
                    font-size: 14px;
                    font-weight: bold;
                }}
                QLineEdit:focus {{
                    border: 1px solid {e_bd};
                }}
            """)
            self.lbl_helper.setStyleSheet(
                f"font-size: 11px; color: {pal.text_muted}; background: transparent; border: none;"
            )
            self.lbl_price.setStyleSheet(
                f"font-size: 20px; font-weight: bold; color: {e_fg}; background: transparent; border: none;"
            )
            self.price_card.setStyleSheet(f"""
                QFrame#smsPriceCard {{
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
            self.txt_count.setStyleSheet(f"""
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
            self.lbl_price.setStyleSheet(
                f"font-size: 19px; font-weight: bold; color: {pal.text_muted}; background: transparent; border: none;"
            )
            self.price_card.setStyleSheet(f"""
                QFrame#smsPriceCard {{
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
                        font-size: 12px;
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
                        font-size: 12px;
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
        for anim in (self.slide_anim, self.price_anim, self.bounce_anim):
            try:
                anim.stop()
            except Exception:
                pass
        try:
            ThemeManager.theme_changed.disconnect(self._on_theme_changed)
        except Exception:
            pass
        for worker in (self._create_worker, self._poll_worker, self._wallet_fetch_worker, self._wallet_pay_worker):
            if worker is not None and worker.isRunning():
                worker.wait(1500)

    def reject(self):
        self._cleanup_resources()
        super().reject()

    def closeEvent(self, event):
        self._cleanup_resources()
        super().closeEvent(event)
