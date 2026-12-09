"""Top-right/header Subscription Status Strip with Bronze/Silver/Gold Star & Expiry Warnings."""

import math
from typing import Any, Optional

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from nemov.utils.theme_manager import ThemeManager

_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

_STAR_COLORS: dict[str, tuple[str, str]] = {
    "bronze": ("#F59E0B", "#92400E"),
    "silver": ("#F8FAFC", "#64748B"),
    "gold": ("#FEF08A", "#CA8A04"),
}


def _fa_num(val: Any) -> str:
    return str(val).translate(_PERSIAN_DIGITS)


class StarBadgeWidget(QWidget):
    """Crisp vector 5-point Bronze, Silver, or Gold star painted via QPainter."""

    def __init__(self, star_color: str = "gold", size: int = 20, parent=None):
        super().__init__(parent)
        self._star_color = star_color
        self.setFixedSize(size, size)

    def set_star_color(self, star_color: str) -> None:
        self._star_color = star_color
        self.setVisible(star_color in _STAR_COLORS)
        self.update()

    def paintEvent(self, event):
        if self._star_color not in _STAR_COLORS:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        c_top, c_bot = _STAR_COLORS[self._star_color]
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0.0, QColor(c_top))
        grad.setColorAt(1.0, QColor(c_bot))

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r_outer = min(cx, cy) - 1.5
        r_inner = r_outer * 0.43
        path = QPainterPath()
        for i in range(10):
            angle = -math.pi / 2.0 + (i * math.pi / 5.0)
            r = r_outer if i % 2 == 0 else r_inner
            pt = QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle))
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()

        painter.setBrush(grad)
        painter.setPen(QPen(QColor(c_top), 1.0))
        painter.drawPath(path)

    @staticmethod
    def build_star_icon(
        star_color: str,
        fallback_color: str = "#60A5FA",
        size: int = 16,
    ) -> QIcon:
        """Builds a crisp @2x vector 5-point star icon for compact/collapsed buttons."""
        dpr = 2
        pm = QPixmap(size * dpr, size * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = size / 2.0
        cy = size / 2.0
        r_outer = min(cx, cy) - 1.5
        r_inner = r_outer * 0.43
        path = QPainterPath()
        for i in range(10):
            angle = -math.pi / 2.0 + (i * math.pi / 5.0)
            r = r_outer if i % 2 == 0 else r_inner
            pt = QPointF(cx + r * math.cos(angle), cy + r * math.sin(angle))
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()

        if star_color in _STAR_COLORS:
            c_top, c_bot = _STAR_COLORS[star_color]
            grad = QLinearGradient(0, 0, size, size)
            grad.setColorAt(0.0, QColor(c_top))
            grad.setColorAt(1.0, QColor(c_bot))
            painter.setBrush(grad)
            painter.setPen(QPen(QColor(c_top), 1.0))
        else:
            col = QColor(fallback_color)
            painter.setBrush(col)
            painter.setPen(QPen(col.lighter(120), 0.9))
        painter.drawPath(path)
        painter.end()
        return QIcon(pm)


class SubscriptionHeaderBar(QFrame):
    """Slim top status strip showing plan star, remaining days, grace day, and renew CTA."""

    manage_account_requested = pyqtSignal()
    renew_requested = pyqtSignal()
    refresh_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("subscription_header_bar")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(32)
        self._last_state: dict[str, Any] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 3, 14, 3)
        layout.setSpacing(10)

        self.star_widget = StarBadgeWidget("none", size=16)
        layout.addWidget(self.star_widget)

        self.lbl_status = QLabel("وضعیت اشتراک: در حال بررسی...")
        self.lbl_status.setObjectName("lbl_sub_status")
        layout.addWidget(self.lbl_status)

        layout.addStretch()

        self.btn_refresh = QPushButton()
        self.btn_refresh.setFixedSize(24, 24)
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setToolTip("بررسی مجدد اشتراک از سرور")
        self.btn_refresh.clicked.connect(self.refresh_requested.emit)
        layout.addWidget(self.btn_refresh)

        self.btn_action = QPushButton("حساب اشتراک")
        self.btn_action.setFixedHeight(24)
        self.btn_action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_action.clicked.connect(self._on_action_clicked)
        layout.addWidget(self.btn_action)

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    def _on_theme_changed(self, _theme_key: str = "") -> None:
        self.apply_state(self._last_state)

    @staticmethod
    def _build_refresh_icon(color_hex: str) -> QIcon:
        dpr = 2
        size = 16
        pm = QPixmap(size * dpr, size * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(color_hex), 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        # Dual circular refresh arcs (upper-left to right & lower-right to left)
        rect = QRectF(2.5, 2.5, size - 5.0, size - 5.0)
        p.drawArc(rect, 35 * 16, 130 * 16)
        p.drawArc(rect, 215 * 16, 130 * 16)

        p.setBrush(QColor(color_hex))
        p.setPen(Qt.PenStyle.NoPen)
        top_arrow = QPainterPath()
        top_arrow.moveTo(13.2, 4.9)
        top_arrow.lineTo(13.4, 8.2)
        top_arrow.lineTo(10.1, 7.2)
        top_arrow.closeSubpath()
        p.drawPath(top_arrow)

        bot_arrow = QPainterPath()
        bot_arrow.moveTo(2.8, 11.1)
        bot_arrow.lineTo(2.6, 7.8)
        bot_arrow.lineTo(5.9, 8.8)
        bot_arrow.closeSubpath()
        p.drawPath(bot_arrow)
        p.end()
        return QIcon(pm)

    def _on_action_clicked(self) -> None:
        st_name = self._last_state.get("state", "")
        if st_name in ("expired_readonly", "no_subscription", "unactivated_strict"):
            self.renew_requested.emit()
        else:
            self.manage_account_requested.emit()

    @staticmethod
    def is_urgent_state(sub_state: Optional[dict[str, Any]]) -> bool:
        """Returns True only when the top warning banner must appear above workspace pages."""
        st = sub_state or {}
        state = st.get("state", "unactivated_soft")
        days_rem = int(st.get("days_remaining") or 0)
        warning = st.get("warning_level", "none")
        clock_tampered = bool(st.get("clock_tampered", False))

        if clock_tampered:
            return True
        if state in ("expired_readonly", "no_subscription", "unactivated_strict", "grace_day"):
            return True
        if state == "active" and (warning == "3_days" or days_rem <= 3):
            return True
        if state == "trial" and days_rem <= 2:
            return True
        return False

    def apply_state(self, sub_state: Optional[dict[str, Any]]) -> None:
        """Updates visual badge, star color, warning tint, and CTA from effective LicenseService state."""
        st = sub_state or {}
        self._last_state = dict(st)

        state = st.get("state", "unactivated_soft")
        plan_title = st.get("plan_title_fa", "")
        star_color = st.get("star_color", "none")
        days_rem = int(st.get("days_remaining") or 0)
        grace_hrs = int(st.get("grace_hours_remaining") or 0)
        warning = st.get("warning_level", "none")
        clock_tampered = bool(st.get("clock_tampered", False))
        phone = st.get("phone", "")

        self.star_widget.set_star_color(star_color)

        urgent_banner_mode = False
        if state == "developer":
            text = "حساب توسعه‌دهنده • دسترسی کامل"
            btn_text = "مدیریت لایسنس"
            tone = "neutral"
        elif state == "unactivated_soft":
            text = "نسخه آماده فعال‌سازی • ۵ روز تست رایگان سطح طلایی"
            btn_text = "فعال‌سازی اشتراک"
            tone = "info"
        elif state == "trial":
            if days_rem <= 2:
                text = (
                    f"⚠️  تنها {_fa_num(days_rem)} روز از دوره تست رایگان شما باقی مانده است"
                    " — برای ادامه کار اشتراک تهیه کنید"
                )
                btn_text = "خرید اشتراک"
                tone = "danger"
                urgent_banner_mode = True
            else:
                text = f"دوره تست طلایی • {_fa_num(days_rem)} روز مانده"
                btn_text = "حساب اشتراک"
                tone = "warn" if days_rem <= 3 else "ok"
        elif state == "active":
            if warning == "3_days" or days_rem <= 3:
                text = (
                    f"⚠️  تنها {_fa_num(days_rem)} روز تا پایان اشتراک «{plan_title}» باقی مانده است"
                    " — برای جلوگیری از محدود شدن دسترسی تمدید کنید"
                )
                btn_text = "تمدید اشتراک"
                tone = "danger"
                urgent_banner_mode = True
            else:
                text = f"{_fa_num(days_rem)} روز مانده • پلن {plan_title}"
                btn_text = "تمدید زودهنگام" if warning == "7_days" else "حساب اشتراک"
                tone = "warn" if warning == "7_days" else "ok"
        elif state == "grace_day":
            text = (
                f"⏳  اشتراک «{plan_title}» به پایان رسیده است"
                f" ({_fa_num(grace_hrs)} ساعت مهلت ارفاقی باقی‌مانده) — لطفاً هرچه سریع‌تر تمدید کنید"
            )
            btn_text = "تمدید فوری"
            tone = "warn"
            urgent_banner_mode = True
        else:
            text = (
                "🔒  اشتراک شما منقضی شده است؛ اطلاعات شما کاملاً محفوظ است"
                " ولی برای ثبت اطلاعات جدید باید تمدید کنید"
            )
            btn_text = "تمدید اشتراک"
            tone = "danger"
            urgent_banner_mode = True

        if phone and state not in ("developer", "unactivated_soft") and not urgent_banner_mode:
            text += f"  |  {_fa_num(phone)}"
        if clock_tampered:
            if tone not in ("danger", "warn") and not urgent_banner_mode:
                text = (
                    "⚠️  تاریخ و ساعت سیستم شما نادرست است!"
                    " لطفاً ساعت ویندوز را تنظیم کنید تا وضعیت اشتراک بررسی شود."
                )
                tone = "danger"
            else:
                text += "  |  ⚠️ تاریخ و ساعت سیستم نادرست است"

        self.lbl_status.setText(text)
        self.btn_action.setText(btn_text)
        self._apply_tone_style(tone)

    def _apply_tone_style(self, tone: str) -> None:
        try:
            palette = ThemeManager.get_current_palette()
            is_dark = bool(getattr(palette, "is_dark", True))
            base_bg = getattr(palette, "bg_surface", "#161922")
            base_border = getattr(palette, "border", "#2B3040")
            base_text = getattr(palette, "text_primary", "#F8FAFC")
            sec_bg = getattr(palette, "btn_sec_bg", "#232836")
            sec_text = getattr(palette, "btn_sec_text", "#F8FAFC")
        except Exception:
            is_dark = True
            base_bg, base_border, base_text = "#161922", "#2B3040", "#F8FAFC"
            sec_bg, sec_text = "#232836", "#F8FAFC"

        if tone == "danger":
            bg = "#450A0A" if is_dark else "#FEF2F2"
            border = "#DC2626"
            fg = "#FECACA" if is_dark else "#991B1B"
            btn_bg, btn_fg = "#DC2626", "#FFFFFF"
        elif tone == "warn":
            bg = "#451A03" if is_dark else "#FFFBEB"
            border = "#D97706"
            fg = "#FDE68A" if is_dark else "#92400E"
            btn_bg, btn_fg = "#D97706", "#FFFFFF"
        elif tone == "ok":
            bg = "#052E16" if is_dark else "#F0FDF4"
            border = "#16A34A"
            fg = "#BBF7D0" if is_dark else "#166534"
            btn_bg, btn_fg = sec_bg, sec_text
        elif tone == "info":
            bg = "#172554" if is_dark else "#EFF6FF"
            border = "#2563EB"
            fg = "#BFDBFE" if is_dark else "#1E40AF"
            btn_bg, btn_fg = "#2563EB", "#FFFFFF"
        else:
            bg, border, fg = base_bg, base_border, base_text
            btn_bg, btn_fg = sec_bg, sec_text

        self.setStyleSheet(f"""
            QFrame#subscription_header_bar {{
                background-color: {bg};
                border-bottom: 1px solid {border};
            }}
            QLabel#lbl_sub_status {{
                color: {fg};
                font-size: 12px;
                font-weight: bold;
                background: transparent;
            }}
        """)
        btn_style = f"""
            QPushButton {{
                background-color: {btn_bg};
                color: {btn_fg};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 1px 10px;
                font-size: 11px;
                font-weight: bold;
            }}
        """
        self.btn_action.setStyleSheet(btn_style)
        self.btn_refresh.setIcon(self._build_refresh_icon(sec_text))
        self.btn_refresh.setStyleSheet(f"""
            QPushButton {{
                background-color: {sec_bg};
                color: {sec_text};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 2px;
            }}
        """)
