"""Smart Telegram Assistant dialog, shared vector icons, and tg:// launcher."""

from __future__ import annotations

import sys
from typing import Optional

from PyQt6.QtCore import QRectF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from nemov.services.sms_service import SmsService
from nemov.utils.qr_generator import render_qr_pixmap
from nemov.utils.theme_manager import ThemeManager
from nemov.utils.ui_scaling import compute_responsive_size

DEFAULT_BOT_USERNAME = getattr(SmsService, "TELEGRAM_BOT_USERNAME", "nemovapp_bot") or "nemovapp_bot"
_TELEGRAM_BLUE = "#229ED9"
_TELEGRAM_BLUE_HOVER = "#1A8EC6"
_EMERALD = "#10B981"
_AMBER = "#F59E0B"
_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _to_fa_digits(value: str) -> str:
    return str(value or "").translate(_PERSIAN_DIGITS)


def _render_telegram_pixmap(color_hex: str, size: int = 18) -> QPixmap:
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    s = float(size)
    plane = QPainterPath()
    plane.moveTo(s * 0.88, s * 0.16)
    plane.lineTo(s * 0.10, s * 0.48)
    plane.lineTo(s * 0.38, s * 0.59)
    plane.lineTo(s * 0.72, s * 0.31)
    plane.lineTo(s * 0.47, s * 0.65)
    plane.lineTo(s * 0.71, s * 0.84)
    plane.closeSubpath()

    p.setBrush(QColor(color_hex))
    p.setPen(
        QPen(
            QColor(color_hex),
            0.9,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    p.drawPath(plane)
    p.end()
    return pm


def _render_refresh_pixmap(color_hex: str, size: int = 18) -> QPixmap:
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(
        QColor(color_hex),
        1.8,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    rect = QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64)
    p.drawArc(rect, 35 * 16, 290 * 16)

    # Arrowhead at top-right arc end
    head = QPainterPath()
    head.moveTo(s * 0.68, s * 0.12)
    head.lineTo(s * 0.79, s * 0.28)
    head.lineTo(s * 0.61, s * 0.31)
    p.drawPath(head)
    p.end()
    return pm


def _render_small_icon(kind: str, color_hex: str, size: int = 14) -> QPixmap:
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(
        QColor(color_hex),
        1.7,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    s = float(size)

    if kind == "check":
        path = QPainterPath()
        path.moveTo(s * 0.18, s * 0.54)
        path.lineTo(s * 0.40, s * 0.76)
        path.lineTo(s * 0.84, s * 0.26)
        p.drawPath(path)
    elif kind == "copy":
        p.drawRoundedRect(QRectF(s * 0.32, s * 0.16, s * 0.52, s * 0.56), 1.8, 1.8)
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.32, s * 0.50, s * 0.54), 1.8, 1.8)
    elif kind == "wallet":
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.24, s * 0.72, s * 0.54), 2.0, 2.0)
        p.drawLine(int(round(s * 0.60)), int(round(s * 0.51)), int(round(s * 0.84)), int(round(s * 0.51)))
    elif kind == "backup":
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64), 2.0, 2.0)
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.32)), int(round(s * 0.50)), int(round(s * 0.64)))
        head = QPainterPath()
        head.moveTo(s * 0.36, s * 0.52)
        head.lineTo(s * 0.50, s * 0.66)
        head.lineTo(s * 0.64, s * 0.52)
        p.drawPath(head)
    elif kind == "bell":
        p.drawArc(QRectF(s * 0.24, s * 0.16, s * 0.52, s * 0.52), 0, 180 * 16)
        p.drawLine(int(round(s * 0.24)), int(round(s * 0.42)), int(round(s * 0.18)), int(round(s * 0.68)))
        p.drawLine(int(round(s * 0.76)), int(round(s * 0.42)), int(round(s * 0.82)), int(round(s * 0.68)))
        p.drawLine(int(round(s * 0.16)), int(round(s * 0.68)), int(round(s * 0.84)), int(round(s * 0.68)))
        p.drawArc(QRectF(s * 0.40, s * 0.68, s * 0.20, s * 0.16), 180 * 16, 180 * 16)
    elif kind == "support":
        p.drawArc(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.56), 0, 180 * 16)
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.46, s * 0.18, s * 0.28), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.68, s * 0.46, s * 0.18, s * 0.28), 1.5, 1.5)
    elif kind == "globe":
        p.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72))
        p.drawEllipse(QRectF(s * 0.34, s * 0.14, s * 0.32, s * 0.72))
        p.drawLine(int(round(s * 0.14)), int(round(s * 0.50)), int(round(s * 0.86)), int(round(s * 0.50)))
    elif kind == "dot":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color_hex))
        p.drawEllipse(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60))
    p.end()
    return pm


def make_telegram_icon(color_hex: str, size: int = 18) -> QIcon:
    """Returns a crisp @2x DPR Telegram paper-plane QIcon."""
    return QIcon(_render_telegram_pixmap(color_hex, size=size))


def make_refresh_icon(color_hex: str, size: int = 18) -> QIcon:
    """Returns a crisp @2x DPR circular refresh QIcon."""
    return QIcon(_render_refresh_pixmap(color_hex, size=size))


def is_telegram_desktop_installed() -> bool:
    """Returns True when Telegram Desktop (`tg://` protocol handler) is registered on Windows."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"tg\shell\open\command") as key:
            val, _ = winreg.QueryValueEx(key, "")
            return bool(str(val or "").strip())
    except Exception:
        return False


def build_telegram_open_url(
    bot_username: str = DEFAULT_BOT_USERNAME,
    start_param: str = "",
    desktop_installed: Optional[bool] = None,
) -> tuple[str, bool]:
    """Builds either `tg://resolve?...` (Desktop installed) or `https://t.me/...` (Web fallback)."""
    clean_bot = str(bot_username or DEFAULT_BOT_USERNAME).strip().lstrip("@") or DEFAULT_BOT_USERNAME
    clean_start = str(start_param or "").strip()
    use_desktop = is_telegram_desktop_installed() if desktop_installed is None else bool(desktop_installed)
    if use_desktop:
        if clean_start:
            return f"tg://resolve?domain={clean_bot}&start={clean_start}", True
        return f"tg://resolve?domain={clean_bot}", True
    if clean_start:
        return f"https://t.me/{clean_bot}?start={clean_start}", False
    return f"https://t.me/{clean_bot}", False


def open_telegram_smart(
    bot_username: str = DEFAULT_BOT_USERNAME,
    start_param: str = "",
) -> tuple[bool, str, bool]:
    """Opens the Nemov Telegram bot via Desktop `tg://` when installed, else browser `https://t.me/`."""
    url, used_desktop = build_telegram_open_url(bot_username=bot_username, start_param=start_param)
    try:
        opened = bool(QDesktopServices.openUrl(QUrl(url)))
    except Exception:
        opened = False
    if not opened and used_desktop:
        fallback_url, _ = build_telegram_open_url(
            bot_username=bot_username,
            start_param=start_param,
            desktop_installed=False,
        )
        try:
            opened = bool(QDesktopServices.openUrl(QUrl(fallback_url)))
            return opened, fallback_url, False
        except Exception:
            return False, fallback_url, False
    return opened, url, used_desktop


class TelegramIconButton(QPushButton):
    """Compact 38x38 Telegram assistant icon button with optional emerald connected dot."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._connected = False
        self._ring_color = "#111827"
        self.setFixedSize(38, 38)
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("دستیار هوشمند تلگرام نمو")
        self.apply_theme()

    def set_connected(self, connected: bool) -> None:
        self._connected = bool(connected)
        self.update()

    def is_connected(self) -> bool:
        return self._connected

    def apply_theme(self, pal=None) -> None:
        palette = pal or ThemeManager.get_current_palette()
        is_dark = bool(getattr(palette, "is_dark", True))
        self._ring_color = palette.bg_card if is_dark else "#FFFFFF"
        bg = palette.bg_surface if is_dark else "#F0F9FF"
        bd = palette.border if is_dark else "#BAE6FD"
        hover_bg = "rgba(34, 158, 217, 0.16)" if is_dark else "#E0F2FE"
        self.setStyleSheet(
            f"QPushButton {{ "
            f"background-color: {bg}; border: 1px solid {bd}; border-radius: 9px; padding: 0px; "
            f"}} "
            f"QPushButton:hover {{ "
            f"background-color: {hover_bg}; border: 1px solid {_TELEGRAM_BLUE}; "
            f"}}"
        )
        self.setIcon(make_telegram_icon(_TELEGRAM_BLUE, size=18))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._connected:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dot_d = 9.0
        ring_d = 12.6
        cx = float(self.width()) - 8.5
        cy = 8.5
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._ring_color))
        p.drawEllipse(QRectF(cx - ring_d / 2.0, cy - ring_d / 2.0, ring_d, ring_d))
        p.setBrush(QColor(_EMERALD))
        p.drawEllipse(QRectF(cx - dot_d / 2.0, cy - dot_d / 2.0, dot_d, dot_d))
        p.end()


class _TelegramLinkWorker(QThread):
    finished_signal = pyqtSignal(dict)

    def __init__(self, phone: str, trainer_name: str) -> None:
        super().__init__()
        self.phone = phone
        self.trainer_name = trainer_name

    def run(self) -> None:
        try:
            res = SmsService.get_telegram_link_info(
                phone=self.phone or None,
                trainer_name=self.trainer_name or None,
            )
        except Exception:
            res = {
                "success": False,
                "offline": True,
                "phone": self.phone,
                "bot_username": DEFAULT_BOT_USERNAME,
                "deep_link": f"https://t.me/{DEFAULT_BOT_USERNAME}",
                "start_param": "",
                "connected": False,
                "telegram_username": "",
            }
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "offline": True})


class TelegramAssistantDialog(QDialog):
    """Balanced v2 QR & deep-link dialog for Nemov's Telegram Assistant bot."""

    connection_status_changed = pyqtSignal(bool)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        auto_fetch: bool = True,
        initial_info: Optional[dict] = None,
    ) -> None:
        super().__init__(parent)
        self._theme_connected = False
        self._closing = False
        self._worker: Optional[_TelegramLinkWorker] = None
        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button_label)

        # Read REAL trainer phone/name dynamically (never hardcoded)
        try:
            real_phone = str(SmsService.get_trainer_phone() or "").strip()
        except Exception:
            real_phone = ""
        try:
            real_name = str(SmsService.get_trainer_name() or "").strip()
        except Exception:
            real_name = ""

        self._phone = "" if real_phone == "-" else real_phone
        self._trainer_name = real_name
        self._bot_username = DEFAULT_BOT_USERNAME
        self._start_param = ""
        self._deep_link = f"https://t.me/{DEFAULT_BOT_USERNAME}"
        self._connected = False
        self._tg_username = ""
        self._offline = False

        self.setWindowTitle("دستیار هوشمند تلگرام نمو")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setModal(True)

        w, h = compute_responsive_size(540, 476, widget=parent, min_w=510, min_h=460)
        self.resize(w, h)
        self.setMinimumSize(510, 460)

        self._init_ui()
        if isinstance(initial_info, dict):
            self._apply_link_info(initial_info, emit_signal=False)
        else:
            self._refresh_qr_and_status_ui()
        self.apply_theme()
        self._connect_theme_signal()

        if auto_fetch and self._phone:
            QTimer.singleShot(30, self.refresh_connection)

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

    def _on_theme_changed(self, _theme_key: str) -> None:
        try:
            self.apply_theme()
        except RuntimeError:
            self._disconnect_theme_signal()

    def closeEvent(self, event) -> None:
        self._closing = True
        self._copy_reset_timer.stop()
        self._disconnect_theme_signal()
        worker = self._worker
        if worker is not None and worker.isRunning():
            try:
                worker.finished_signal.disconnect(self._on_worker_finished)
            except (TypeError, RuntimeError):
                pass
            worker.wait(500)
        super().closeEvent(event)

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # 1) Header Row
        header_row = QHBoxLayout()
        header_row.setSpacing(10)

        self.lbl_brand_badge = QLabel()
        self.lbl_brand_badge.setFixedSize(40, 40)
        self.lbl_brand_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_brand_badge.setPixmap(_render_telegram_pixmap("#FFFFFF", size=22))
        self.lbl_brand_badge.setStyleSheet(
            f"background-color: {_TELEGRAM_BLUE}; border-radius: 11px; border: none;"
        )

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.lbl_title = QLabel("دستیار هوشمند تلگرام نمو")
        self.lbl_subtitle = QLabel("مدیریت سریع اشتراک، کیف پول، پیامک و بکاپ از موبایل")
        title_col.addWidget(self.lbl_title)
        title_col.addWidget(self.lbl_subtitle)

        self.lbl_header_status = QLabel("آماده اتصال")
        self.lbl_header_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_header_status.setFixedHeight(28)
        self.lbl_header_status.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        header_row.addWidget(self.lbl_brand_badge)
        header_row.addLayout(title_col, 1)
        header_row.addWidget(self.lbl_header_status, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(header_row)

        # 2) Balanced 2-Column Mid-Section (244px pixel-aligned heights)
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        # Right card (first in RTL): QR card (178 x 244)
        self.qr_card = QFrame()
        self.qr_card.setObjectName("tgQrCard")
        self.qr_card.setFixedSize(178, 244)
        qr_lay = QVBoxLayout(self.qr_card)
        qr_lay.setContentsMargins(12, 12, 12, 10)
        qr_lay.setSpacing(6)
        qr_lay.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

        self.lbl_qr = QLabel()
        self.lbl_qr.setFixedSize(148, 148)
        self.lbl_qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_qr.setStyleSheet("background: #FFFFFF; border-radius: 8px; border: none;")

        self.lbl_qr_title = QLabel("اسکن با دوربین گوشی")
        self.lbl_qr_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_qr_sub = QLabel("اتصال یک‌کلیکی بدون پیامک تایید")
        self.lbl_qr_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_qr_sub.setWordWrap(True)

        qr_lay.addWidget(self.lbl_qr, 0, Qt.AlignmentFlag.AlignHCenter)
        qr_lay.addWidget(self.lbl_qr_title)
        qr_lay.addWidget(self.lbl_qr_sub)

        # Left column (244px tall, completely transparent so Light theme stays spotless)
        self.left_col_widget = QWidget()
        self.left_col_widget.setFixedHeight(244)
        self.left_col_widget.setStyleSheet("background: transparent; border: none;")
        left_lay = QVBoxLayout(self.left_col_widget)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(7)

        # 2a) Copyable handle bar (38px)
        self.handle_bar = QFrame()
        self.handle_bar.setObjectName("tgHandleBar")
        self.handle_bar.setFixedHeight(38)
        h_lay = QHBoxLayout(self.handle_bar)
        h_lay.setContentsMargins(8, 4, 10, 4)
        h_lay.setSpacing(8)

        self.lbl_handle = QLabel(f"@{self._bot_username}")
        self.lbl_handle.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.lbl_handle.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.btn_copy_id = QPushButton("کپی آیدی")
        self.btn_copy_id.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_id.setFixedHeight(26)
        self.btn_copy_id.setIconSize(QSize(13, 13))
        self.btn_copy_id.clicked.connect(self._copy_bot_handle)

        h_lay.addWidget(self.lbl_handle, 1)
        h_lay.addWidget(self.btn_copy_id)
        left_lay.addWidget(self.handle_bar)

        # 2b) 4 concise feature pills (33px each)
        self._feature_pills: list[tuple[QFrame, QLabel, QLabel, str]] = []
        features = (
            ("wallet", "شارژ سریع پیامک و کیف پول از موبایل"),
            ("backup", "دریافت فوری آخرین بکاپ ابری باشگاه"),
            ("bell", "دریافت رسیدها، هشدار تمدید و کدهای تخفیف"),
            ("support", "تمدید اشتراک و پشتیبانی مستقیم از موبایل"),
        )
        for ico_kind, feat_text in features:
            pill = QFrame()
            pill.setFixedHeight(33)
            p_lay = QHBoxLayout(pill)
            p_lay.setContentsMargins(10, 3, 10, 3)
            p_lay.setSpacing(8)
            ico_lbl = QLabel()
            ico_lbl.setFixedSize(16, 16)
            ico_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ico_lbl.setStyleSheet("background: transparent; border: none;")
            txt_lbl = QLabel(feat_text)
            txt_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            p_lay.addWidget(ico_lbl)
            p_lay.addWidget(txt_lbl, 1)
            left_lay.addWidget(pill)
            self._feature_pills.append((pill, ico_lbl, txt_lbl, ico_kind))

        left_lay.addStretch(1)

        # 2c) Live Connection Status Strip (38px, flush with QR card bottom)
        self.status_strip = QFrame()
        self.status_strip.setObjectName("tgStatusStrip")
        self.status_strip.setFixedHeight(38)
        s_lay = QHBoxLayout(self.status_strip)
        s_lay.setContentsMargins(8, 4, 10, 4)
        s_lay.setSpacing(6)

        self.lbl_status_dot = QLabel()
        self.lbl_status_dot.setFixedSize(10, 10)
        self.lbl_status_dot.setStyleSheet("background: transparent; border: none;")

        self.lbl_status_text = QLabel()
        self.lbl_status_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # Separate LTR QLabel so "@username" NEVER flips to "username@" in RTL Qt6
        self.lbl_connected_username = QLabel("")
        self.lbl_connected_username.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.lbl_connected_username.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_connected_username.setVisible(False)

        self.btn_check_conn = QPushButton("بررسی اتصال")
        self.btn_check_conn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_conn.setFixedHeight(26)
        self.btn_check_conn.setIconSize(QSize(13, 13))
        self.btn_check_conn.clicked.connect(self.refresh_connection)

        s_lay.addWidget(self.lbl_status_dot)
        s_lay.addWidget(self.lbl_status_text, 1)
        s_lay.addWidget(self.lbl_connected_username)
        s_lay.addWidget(self.btn_check_conn)
        left_lay.addWidget(self.status_strip)

        mid_row.addWidget(self.qr_card)
        mid_row.addWidget(self.left_col_widget, 1)
        root.addLayout(mid_row)

        # 3) Iran VPN / Proxy Note Card
        self.vpn_note_card = QFrame()
        self.vpn_note_card.setObjectName("tgVpnCard")
        v_lay = QHBoxLayout(self.vpn_note_card)
        v_lay.setContentsMargins(12, 8, 12, 8)
        v_lay.setSpacing(8)

        self.lbl_vpn_icon = QLabel()
        self.lbl_vpn_icon.setFixedSize(16, 16)
        self.lbl_vpn_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_vpn_icon.setStyleSheet("background: transparent; border: none;")

        self.lbl_vpn_text = QLabel(
            f"در صورت خاموش بودن فیلترشکن روی سیستم، کد QR بالا را با گوشی اسکن کنید "
            f"یا آیدی \u2066@{self._bot_username}\u2069 را در تلگرام جستجو نمایید."
        )
        self.lbl_vpn_text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_vpn_text.setWordWrap(True)

        self.lbl_vpn_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v_lay.addWidget(self.lbl_vpn_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        v_lay.addWidget(self.lbl_vpn_text, 1)
        root.addWidget(self.vpn_note_card)

        # 4) Footer Action Buttons
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(10)

        self.btn_open_telegram = QPushButton("  باز کردن در تلگرام")
        self.btn_open_telegram.setObjectName("tgOpenBtn")
        self.btn_open_telegram.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_telegram.setMinimumHeight(40)
        self.btn_open_telegram.setIconSize(QSize(17, 17))
        self.btn_open_telegram.setIcon(make_telegram_icon("#FFFFFF", size=17))
        self.btn_open_telegram.clicked.connect(self._on_open_telegram_clicked)

        self.btn_close = QPushButton("بستن")
        self.btn_close.setObjectName("tgCloseBtn")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setMinimumHeight(40)
        self.btn_close.setMinimumWidth(100)
        self.btn_close.clicked.connect(self.accept)

        footer.addWidget(self.btn_open_telegram, 1)
        footer.addWidget(self.btn_close)
        root.addLayout(footer)

    def _copy_bot_handle(self) -> None:
        handle = f"@{self._bot_username}"
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(handle)
        self.btn_copy_id.setText("کپی شد")
        pal = ThemeManager.get_current_palette()
        self.btn_copy_id.setIcon(QIcon(_render_small_icon("check", _EMERALD, size=13)))
        self._copy_reset_timer.start(2000)
        if not pal:
            return

    def _reset_copy_button_label(self) -> None:
        if self._closing:
            return
        try:
            self.btn_copy_id.setText("کپی آیدی")
            pal = ThemeManager.get_current_palette()
            self.btn_copy_id.setIcon(QIcon(_render_small_icon("copy", pal.text_primary, size=13)))
        except RuntimeError:
            pass

    def _on_open_telegram_clicked(self) -> None:
        open_telegram_smart(bot_username=self._bot_username, start_param=self._start_param)

    def refresh_connection(self) -> None:
        """Fetches fresh deep-link token & connection status in a background QThread."""
        if self._closing:
            return
        if not self._phone:
            self._offline = False
            self._connected = False
            self._refresh_qr_and_status_ui()
            self.apply_theme()
            return
        if self._worker is not None and self._worker.isRunning():
            return
        self.btn_check_conn.setEnabled(False)
        self._worker = _TelegramLinkWorker(phone=self._phone, trainer_name=self._trainer_name)
        self._worker.finished_signal.connect(self._on_worker_finished)
        self._worker.start()

    def _on_worker_finished(self, info: dict) -> None:
        if self._closing:
            return
        try:
            self.btn_check_conn.setEnabled(True)
            self._apply_link_info(info, emit_signal=True)
        except RuntimeError:
            pass

    def _apply_link_info(self, info: dict, emit_signal: bool = True) -> None:
        if not isinstance(info, dict):
            return
        bot_u = str(info.get("bot_username") or DEFAULT_BOT_USERNAME).strip().lstrip("@") or DEFAULT_BOT_USERNAME
        self._bot_username = bot_u
        self._offline = bool(info.get("offline"))
        raw_phone = str(info.get("phone") or self._phone or "").strip()
        if raw_phone == "-":
            raw_phone = ""
        self._phone = raw_phone
        self._start_param = str(info.get("start_param") or "").strip()
        deep = str(info.get("deep_link") or "").strip()
        self._deep_link = deep or (
            f"https://t.me/{bot_u}?start={self._start_param}" if self._start_param else f"https://t.me/{bot_u}"
        )
        new_connected = bool(info.get("connected"))
        prev_connected = self._connected
        self._connected = new_connected
        self._tg_username = str(info.get("telegram_username") or "").strip().lstrip("@")

        self.lbl_handle.setText(f"@{self._bot_username}")
        self._refresh_qr_and_status_ui()
        self.apply_theme()
        if emit_signal or new_connected != prev_connected:
            self.connection_status_changed.emit(self._connected)

    def _refresh_qr_and_status_ui(self) -> None:
        qr_url = self._deep_link or f"https://t.me/{self._bot_username}"
        if not self._phone:
            qr_url = f"https://t.me/{self._bot_username}"
        try:
            self.lbl_qr.setPixmap(render_qr_pixmap(qr_url, size=148, with_telegram_badge=True))
        except Exception:
            self.lbl_qr.setText("QR")

        if not self._phone:
            self.lbl_header_status.setText("شماره ثبت نشده")
            self.lbl_qr_sub.setText("ابتدا شماره موبایل را در مشخصات مربی ثبت کنید")
            self.lbl_status_text.setText("شماره موبایل ثبت نشده")
            self.lbl_status_text.setToolTip("برای اتصال یک‌کلیکی، شماره موبایل را در مشخصات مربی ثبت نمایید.")
            self.lbl_connected_username.setVisible(False)
            self.btn_check_conn.setVisible(False)
        elif self._connected:
            self.lbl_header_status.setText("متصل")
            self.lbl_qr_sub.setText("حساب شما با موفقیت متصل است")
            self.lbl_status_text.setText("متصل به تلگرام")
            self.lbl_status_text.setToolTip("")
            if self._tg_username:
                self.lbl_connected_username.setText(f"@{self._tg_username}")
                self.lbl_connected_username.setVisible(True)
            else:
                self.lbl_connected_username.setVisible(False)
            self.btn_check_conn.setText("")
            self.btn_check_conn.setFixedWidth(28)
            self.btn_check_conn.setToolTip("بررسی مجدد وضعیت اتصال")
            self.btn_check_conn.setVisible(True)
        else:
            self.lbl_header_status.setText("آفلاین" if self._offline else "آماده اتصال")
            self.lbl_qr_sub.setText(
                "اتصال به سرور برقرار نشد" if self._offline else "اتصال یک‌کلیکی بدون پیامک تایید"
            )
            self.lbl_status_text.setText(f"شماره موبایل: \u200e{_to_fa_digits(self._phone)}\u200e")
            self.lbl_status_text.setToolTip("")
            self.lbl_connected_username.setVisible(False)
            self.btn_check_conn.setText("بررسی اتصال")
            self.btn_check_conn.setMinimumWidth(86)
            self.btn_check_conn.setMaximumWidth(120)
            self.btn_check_conn.setToolTip("دریافت مجدد لینک و بررسی اتصال")
            self.btn_check_conn.setVisible(True)

    def apply_theme(self) -> None:
        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))
        amb_bg, amb_fg, amb_bd, _ = ThemeManager.get_tone_colors("amber", pal)

        dialog_bg = pal.bg_dialog or pal.bg_base
        self.setStyleSheet(
            f"TelegramAssistantDialog {{ background-color: {dialog_bg}; color: {pal.text_primary}; }}"
        )

        self.lbl_title.setStyleSheet(
            f"color: {pal.text_primary}; font-size: 15px; font-weight: bold; background: transparent; border: none;"
        )
        self.lbl_subtitle.setStyleSheet(
            f"color: {pal.text_secondary}; font-size: 11.5px; background: transparent; border: none;"
        )

        if self._connected:
            hs_bg, hs_fg, hs_bd = ("rgba(16, 185, 129, 0.16)", "#6EE7B7", _EMERALD) if is_dark else ("#D1FAE5", "#047857", _EMERALD)
        else:
            hs_bg, hs_fg, hs_bd = ("rgba(245, 158, 11, 0.14)", "#FCD34D", _AMBER) if is_dark else (amb_bg, amb_fg, amb_bd)
        self.lbl_header_status.setStyleSheet(
            f"background-color: {hs_bg}; color: {hs_fg}; border: 1px solid {hs_bd}; "
            f"border-radius: 14px; padding: 2px 12px; font-size: 11.5px; font-weight: bold;"
        )

        # QR Card
        self.qr_card.setStyleSheet(
            f"QFrame#tgQrCard {{ background-color: {pal.bg_card}; border: 1px solid {pal.border}; border-radius: 12px; }}"
        )
        self.lbl_qr_title.setStyleSheet(
            f"color: {pal.text_primary}; font-size: 12px; font-weight: bold; background: transparent; border: none;"
        )
        self.lbl_qr_sub.setStyleSheet(
            f"color: {pal.text_secondary}; font-size: 10.5px; background: transparent; border: none;"
        )

        # Handle Bar
        self.handle_bar.setStyleSheet(
            f"QFrame#tgHandleBar {{ background-color: {pal.bg_card}; border: 1px solid {pal.border}; border-radius: 9px; }}"
        )
        self.lbl_handle.setStyleSheet(
            f"color: {_TELEGRAM_BLUE}; font-size: 12.5px; font-weight: bold; background: transparent; border: none;"
        )
        self.btn_copy_id.setStyleSheet(
            f"QPushButton {{ background-color: {pal.bg_surface}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; border-radius: 7px; padding: 2px 10px; font-size: 11px; font-weight: bold; }} "
            f"QPushButton:hover {{ border: 1px solid {_TELEGRAM_BLUE}; }}"
        )
        self.btn_copy_id.setIcon(QIcon(_render_small_icon("copy", pal.text_primary, size=13)))

        # 4 Feature Pills
        pill_bg = pal.bg_card if is_dark else "#F8FAFC"
        ico_col = _TELEGRAM_BLUE if is_dark else "#0284C7"
        for pill, ico_lbl, txt_lbl, ico_kind in self._feature_pills:
            pill.setStyleSheet(
                f"QFrame {{ background-color: {pill_bg}; border: 1px solid {pal.border}; border-radius: 8px; }}"
            )
            ico_lbl.setPixmap(_render_small_icon(ico_kind, ico_col, size=14))
            txt_lbl.setStyleSheet(
                f"color: {pal.text_primary}; font-size: 11.5px; background: transparent; border: none;"
            )

        # Live Status Strip
        if self._connected:
            st_bg, st_bd, st_fg, dot_col = (
                ("rgba(16, 185, 129, 0.14)", _EMERALD, "#6EE7B7", _EMERALD)
                if is_dark
                else ("#ECFDF5", _EMERALD, "#047857", "#059669")
            )
            user_fg = "#A7F3D0" if is_dark else "#065F46"
        else:
            st_bg, st_bd, st_fg, dot_col = (
                ("rgba(245, 158, 11, 0.10)", "#D97706", "#FDE68A", _AMBER)
                if is_dark
                else (amb_bg, amb_bd, amb_fg, "#D97706")
            )
            user_fg = st_fg

        self.status_strip.setStyleSheet(
            f"QFrame#tgStatusStrip {{ background-color: {st_bg}; border: 1px solid {st_bd}; border-radius: 9px; }}"
        )
        self.lbl_status_dot.setPixmap(_render_small_icon("dot", dot_col, size=10))
        self.lbl_status_text.setStyleSheet(
            f"color: {st_fg}; font-size: 11.5px; font-weight: bold; background: transparent; border: none;"
        )
        self.lbl_connected_username.setStyleSheet(
            f"color: {user_fg}; font-size: 11.5px; font-weight: bold; background: transparent; border: none;"
        )
        self.btn_check_conn.setStyleSheet(
            f"QPushButton {{ background-color: {pal.bg_card}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; border-radius: 7px; padding: 2px 8px; font-size: 11px; font-weight: bold; }} "
            f"QPushButton:hover {{ border: 1px solid {_TELEGRAM_BLUE}; }}"
        )
        self.btn_check_conn.setIcon(make_refresh_icon(pal.text_primary, size=13))

        # VPN Note Card
        vpn_bg = "rgba(245, 158, 11, 0.08)" if is_dark else "#FFFBEB"
        vpn_bd = "#B45309" if is_dark else "#FCD34D"
        vpn_fg = "#FDE68A" if is_dark else "#92400E"
        self.vpn_note_card.setStyleSheet(
            f"QFrame#tgVpnCard {{ background-color: {vpn_bg}; border: 1px solid {vpn_bd}; border-radius: 10px; }}"
        )
        self.lbl_vpn_icon.setPixmap(_render_small_icon("globe", _AMBER if is_dark else "#D97706", size=14))
        self.lbl_vpn_text.setStyleSheet(
            f"color: {vpn_fg}; font-size: 11px; background: transparent; border: none;"
        )

        # Footer Buttons
        self.btn_open_telegram.setStyleSheet(
            f"QPushButton#tgOpenBtn {{ "
            f"background-color: {_TELEGRAM_BLUE}; color: #FFFFFF; border: 1px solid {_TELEGRAM_BLUE_HOVER}; "
            f"border-radius: 9px; font-size: 13px; font-weight: bold; padding: 6px 16px; }} "
            f"QPushButton#tgOpenBtn:hover {{ background-color: {_TELEGRAM_BLUE_HOVER}; }}"
        )
        self.btn_close.setStyleSheet(
            f"QPushButton#tgCloseBtn {{ "
            f"background-color: {pal.btn_sec_bg or pal.bg_surface}; color: {pal.btn_sec_text or pal.text_primary}; "
            f"border: 1px solid {pal.btn_sec_border or pal.border}; border-radius: 9px; "
            f"font-size: 13px; font-weight: bold; padding: 6px 16px; }} "
            f"QPushButton#tgCloseBtn:hover {{ border: 1px solid {pal.text_secondary}; }}"
        )
