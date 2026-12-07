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


class SubscriptionHeaderBar(QFrame):
    """Slim top status strip showing plan star, remaining days, grace day, and renew CTA."""

    manage_account_requested = pyqtSignal()
    renew_requested = pyqtSignal()
    refresh_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("subscription_header_bar")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedHeight(38)
        self._last_state: dict[str, Any] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 4, 14, 4)
        layout.setSpacing(10)

        self.star_widget = StarBadgeWidget("none", size=18)
        layout.addWidget(self.star_widget)

        self.lbl_status = QLabel("وضعیت اشتراک: در حال بررسی...")
        self.lbl_status.setObjectName("lbl_sub_status")
        layout.addWidget(self.lbl_status)

        layout.addStretch()

        self.btn_refresh = QPushButton()
        self.btn_refresh.setFixedSize(26, 26)
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setToolTip("بررسی مجدد اشتراک از سرور")
        self.btn_refresh.clicked.connect(self.refresh_requested.emit)
        layout.addWidget(self.btn_refresh)

        self.btn_action = QPushButton("حساب اشتراک")
        self.btn_action.setFixedHeight(26)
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
        pm = QPixmap(18, 18)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color_hex), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(QRectF(3.0, 3.0, 12.0, 12.0), 40 * 16, 290 * 16)
        arrow = QPainterPath()
        arrow.moveTo(13.8, 3.0)
        arrow.lineTo(15.2, 6.8)
        arrow.lineTo(11.3, 6.2)
        arrow.closeSubpath()
        p.setBrush(QColor(color_hex))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(arrow)
        p.end()
        return QIcon(pm)

    def _on_action_clicked(self) -> None:
        st_name = self._last_state.get("state", "")
        if st_name in ("expired_readonly", "no_subscription", "unactivated_strict"):
            self.renew_requested.emit()
        else:
            self.manage_account_requested.emit()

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

        if state == "developer":
            text = "حساب توسعه‌دهنده • دسترسی کامل"
            btn_text = "مدیریت لایسنس"
            tone = "neutral"
        elif state == "unactivated_soft":
            text = "نسخه آماده فعال‌سازی • ۵ روز تست رایگان سطح طلایی"
            btn_text = "فعال‌سازی اشتراک"
            tone = "info"
        elif state == "trial":
            text = f"دوره تست طلایی • {_fa_num(days_rem)} روز مانده"
            btn_text = "خرید اشتراک" if days_rem <= 2 else "حساب اشتراک"
            tone = "danger" if days_rem <= 2 else ("warn" if days_rem <= 3 else "ok")
        elif state == "active":
            text = f"{_fa_num(days_rem)} روز مانده • پلن {plan_title}"
            btn_text = "تمدید زودهنگام" if warning in ("7_days", "3_days") else "حساب اشتراک"
            tone = "danger" if warning == "3_days" else ("warn" if warning == "7_days" else "ok")
        elif state == "grace_day":
            text = f"۱ روز مهلت ارفاقی ({_fa_num(grace_hrs)} ساعت مانده) • پلن {plan_title}"
            btn_text = "تمدید فوری اشتراک"
            tone = "warn"
        else:
            text = "اشتراک منقضی شده (حالت فقط خواندنی — داده‌های شما محفوظ است)"
            btn_text = "تمدید اشتراک"
            tone = "danger"

        if phone and state not in ("developer", "unactivated_soft"):
            text += f"  |  {_fa_num(phone)}"
        if clock_tampered:
            text += "  |  ⚠️ ساعت سیستم نامعتبر"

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
                padding: 2px 10px;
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
