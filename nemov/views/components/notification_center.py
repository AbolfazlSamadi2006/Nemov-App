import time
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _to_fa(val: Any) -> str:
    return str(val).translate(_PERSIAN_DIGITS)


def _rgba(hex_color: str, alpha: float) -> str:
    c = QColor(str(hex_color))
    if not c.isValid():
        c = QColor("#888888")
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.3f})"


def _get_palette():
    try:
        from nemov.utils.theme_manager import ThemeManager
        return ThemeManager.get_current_palette()
    except Exception:
        return None


def _get_category_style(category: str, palette=None) -> Dict[str, str]:
    """Returns clean Dark/Light accent colors and default Persian label for each category."""
    is_dark = palette.is_dark if palette is not None else True
    cat = str(category or "").lower()
    if cat == "expiration":
        return {
            "label": "شهریه",
            "accent": "#F59E0B" if is_dark else "#D97706",
            "pill_bg": _rgba("#F59E0B", 0.18 if is_dark else 0.14),
            "pill_fg": "#FDE68A" if is_dark else "#B45309",
            "pill_bd": "#D97706" if is_dark else "#FCD34D",
        }
    if cat == "birthday":
        return {
            "label": "تولد",
            "accent": "#A855F7" if is_dark else "#7E22CE",
            "pill_bg": _rgba("#A855F7", 0.20 if is_dark else 0.12),
            "pill_fg": "#E9D5FF" if is_dark else "#6B21A8",
            "pill_bd": "#9333EA" if is_dark else "#D8B4FE",
        }
    if cat == "draft":
        return {
            "label": "پیش‌نویس",
            "accent": "#3B82F6" if is_dark else "#2563EB",
            "pill_bg": _rgba("#3B82F6", 0.18 if is_dark else 0.12),
            "pill_fg": "#BFDBFE" if is_dark else "#1D4ED8",
            "pill_bd": "#2563EB" if is_dark else "#93C5FD",
        }
    return {
        "label": "آپدیت جدید",
        "accent": "#10B981" if is_dark else "#059669",
        "pill_bg": _rgba("#10B981", 0.18 if is_dark else 0.12),
        "pill_fg": "#A7F3D0" if is_dark else "#047857",
        "pill_bd": "#059669" if is_dark else "#6EE7B7",
    }


# =============================================================================
# Vector Icons (@2x DPR QPainter — zero missing unicode glyphs)
# =============================================================================

def _make_check_icon(color_hex: str, size: int = 14) -> QIcon:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(color_hex), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(size * 0.18, size * 0.54), QPointF(size * 0.41, size * 0.77))
    p.drawLine(QPointF(size * 0.41, size * 0.77), QPointF(size * 0.84, size * 0.25))
    p.end()
    return QIcon(pm)


def _make_close_x_icon(color_hex: str, size: int = 10) -> QIcon:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(color_hex), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    pad = 2.0
    p.drawLine(QPointF(pad, pad), QPointF(size - pad, size - pad))
    p.drawLine(QPointF(size - pad, pad), QPointF(pad, size - pad))
    p.end()
    return QIcon(pm)


def _make_history_icon(color_hex: str, size: int = 14) -> QIcon:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(color_hex), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawEllipse(QRectF(2.0, 2.0, size - 4.0, size - 4.0))
    cx, cy = size / 2.0, size / 2.0
    p.drawLine(QPointF(cx, cy), QPointF(cx, cy - 3.3))
    p.drawLine(QPointF(cx, cy), QPointF(cx + 2.6, cy + 1.4))
    p.end()
    return QIcon(pm)


def _make_arrow_left_icon(color_hex: str, size: int = 12) -> QIcon:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(color_hex), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    cy = size / 2.0
    p.drawLine(QPointF(size * 0.65, cy - 3.2), QPointF(size * 0.30, cy))
    p.drawLine(QPointF(size * 0.30, cy), QPointF(size * 0.65, cy + 3.2))
    p.end()
    return QIcon(pm)


def _paint_bell_vector(painter: QPainter, rect: QRectF, color: QColor):
    """Draws a crisp symmetrical notification bell centered inside rect."""
    cx = rect.center().x()
    cy = rect.center().y()
    s = min(rect.width(), rect.height())

    pen = QPen(color, 1.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    # Top tiny loop
    painter.drawArc(QRectF(cx - s * 0.08, cy - s * 0.44, s * 0.16, s * 0.14), 0, 180 * 16)

    # Bell body path
    body = QPainterPath()
    body.moveTo(cx - s * 0.33, cy + s * 0.19)
    body.cubicTo(
        cx - s * 0.25, cy + s * 0.08,
        cx - s * 0.26, cy - s * 0.31,
        cx, cy - s * 0.31,
    )
    body.cubicTo(
        cx + s * 0.26, cy - s * 0.31,
        cx + s * 0.25, cy + s * 0.08,
        cx + s * 0.33, cy + s * 0.19,
    )
    body.closeSubpath()
    painter.drawPath(body)

    # Clapper dot below base
    painter.setBrush(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(cx, cy + s * 0.29), s * 0.085, s * 0.085)


# =============================================================================
# 1. NotificationBellButton
# =============================================================================

class _FloatingBellBadge(QWidget):
    """Floating red unread badge positioned cleanly outside the bell button corner."""

    def __init__(self, host_parent: QWidget, bell_btn: "NotificationBellButton"):
        super().__init__(host_parent)
        self._bell_btn = bell_btn
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.hide()

    def sync(self):
        try:
            b_txt = self._bell_btn.badge_text()
            if not b_txt or not self._bell_btn.isVisible():
                self.hide()
                return
            parent = self.parentWidget()
            if parent is None:
                self.hide()
                return
        except RuntimeError:
            return
        f = QFont("Vazirmatn")
        f.setPixelSize(9)
        f.setBold(True)
        fm = QFontMetrics(f)
        bh = 16
        bw = max(16, fm.horizontalAdvance(b_txt) + 7)
        self.setFixedSize(bw, bh)
        origin = self._bell_btn.mapTo(parent, QPoint(0, 0))
        factor = 0.42 if getattr(self._bell_btn, "_ghost", False) else 0.56
        x = max(1, origin.x() - int(bw * factor))
        y = max(1, origin.y() - int(bh * factor))
        self.move(x, y)
        self.raise_()
        self.show()
        self.update()

    def paintEvent(self, event):
        b_txt = self._bell_btn.badge_text()
        if not b_txt:
            return
        pal = self._bell_btn._palette or _get_palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        badge_rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
        p.setBrush(QColor("#DC2626"))
        p.setPen(QPen(QColor(pal.bg_sidebar if pal else "#161616"), 1.5))
        p.drawRoundedRect(badge_rect, badge_rect.height() / 2.0, badge_rect.height() / 2.0)

        f = QFont("Vazirmatn")
        f.setPixelSize(9)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(badge_rect, int(Qt.AlignmentFlag.AlignCenter), b_txt)
        p.end()


class NotificationBellButton(QPushButton):
    """
    Sidebar header bell button with crisp vector bell icon and a floating outer red unread
    counter badge (top-left). Badge is completely hidden when unread_count == 0.
    """

    def __init__(self, parent=None, size: int = 28, ghost: bool = False):
        super().__init__(parent)
        self._unread_count: int = 0
        self._open_state: bool = False
        self._hovered: bool = False
        self._ghost: bool = bool(ghost)
        self._palette = _get_palette()
        self._badge_overlay: Optional[_FloatingBellBadge] = None
        self.setObjectName("notifBellBtn")
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("اعلان‌ها و یادآوری‌ها")
        self.setAccessibleName("اعلان‌ها و یادآوری‌ها")

    def _find_badge_host(self) -> Optional[QWidget]:
        """Use Sidebar ancestor (or immediate parent) so badge sits cleanly outside the bell corner."""
        cur = self.parentWidget()
        while cur is not None:
            if cur.objectName() in ("Sidebar", "sidebar"):
                return cur
            if cur.parentWidget() is None:
                return cur
            cur = cur.parentWidget()
        return self.parentWidget()

    def _ensure_badge_overlay(self) -> Optional[_FloatingBellBadge]:
        host = self._find_badge_host()
        if host is None:
            return None
        if self._badge_overlay is None or self._badge_overlay.parentWidget() is not host:
            if self._badge_overlay is not None:
                self._badge_overlay.deleteLater()
            self._badge_overlay = _FloatingBellBadge(host, self)
        return self._badge_overlay

    def _sync_badge(self):
        try:
            ov = self._ensure_badge_overlay()
            if ov is not None:
                ov.sync()
        except RuntimeError:
            return

    @property
    def unread_count(self) -> int:
        return self._unread_count

    @property
    def open_state(self) -> bool:
        return self._open_state

    def badge_text(self) -> str:
        if self._unread_count <= 0:
            return ""
        if self._unread_count >= 100:
            return "۹۹+"
        return _to_fa(self._unread_count)

    def set_unread_count(self, count: int):
        try:
            clean = max(0, int(count or 0))
        except (TypeError, ValueError):
            clean = 0
        self._unread_count = clean
        if clean > 0:
            self.setToolTip(f"اعلان‌ها و یادآوری‌ها ({self.badge_text()} خوانده‌نشده)")
        else:
            self.setToolTip("اعلان‌ها و یادآوری‌ها")
        self.setProperty("unread_count", clean)
        self._sync_badge()
        self.update()

    def set_open_state(self, is_open: bool):
        self._open_state = bool(is_open)
        self.setProperty("open_state", self._open_state)
        self.update()

    def apply_theme(self, palette):
        self._palette = palette
        self._sync_badge()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_badge()
        QTimer.singleShot(0, self._sync_badge)

    def hideEvent(self, event):
        super().hideEvent(event)
        if self._badge_overlay is not None:
            self._badge_overlay.hide()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._sync_badge()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_badge()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        pal = self._palette or _get_palette()
        is_dark = pal.is_dark if pal is not None else True

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Rounded button surface
        w, h = self.width(), self.height()
        bg_rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        if self._open_state:
            accent = QColor(pal.primary if pal else "#DC2626")
            fill = QColor(accent.red(), accent.green(), accent.blue(), 46 if is_dark else 26)
            border = accent
            icon_col = QColor(pal.primary_hover if (pal and is_dark) else (pal.primary if pal else "#DC2626"))
            p.setBrush(fill)
            p.setPen(QPen(border, 1.0))
            p.drawRoundedRect(bg_rect, 7.0, 7.0)
        elif self._ghost:
            if self._hovered:
                fill = QColor(pal.btn_sec_hover if pal else "#303030")
                p.setBrush(fill)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(bg_rect, 7.0, 7.0)
                icon_col = QColor(pal.text_primary if pal else "#FFFFFF")
            else:
                icon_col = QColor(pal.text_primary if (pal and is_dark) else (pal.text_secondary if pal else "#E0E0E0"))
        elif self._hovered:
            fill = QColor(pal.btn_sec_hover if pal else "#303030")
            border = QColor(pal.border_light if pal else "#444444")
            icon_col = QColor(pal.text_primary if pal else "#FFFFFF")
            p.setBrush(fill)
            p.setPen(QPen(border, 1.0))
            p.drawRoundedRect(bg_rect, 7.0, 7.0)
        else:
            fill = QColor(pal.btn_sec_bg if pal else "#252525")
            border = QColor(pal.btn_sec_border if pal else "#3D3D3D")
            icon_col = QColor(pal.text_secondary if pal else "#E0E0E0")
            p.setBrush(fill)
            p.setPen(QPen(border, 1.0))
            p.drawRoundedRect(bg_rect, 7.0, 7.0)

        # Crisp vector bell icon centered — 100% unobstructed by floating outer badge
        bell_size = min(w, h) * 0.64
        bell_rect = QRectF((w - bell_size) / 2.0, (h - bell_size) / 2.0 + 0.5, bell_size, bell_size)
        _paint_bell_vector(p, bell_rect, icon_col)

        p.end()


# =============================================================================
# 2. NotificationPopover
# =============================================================================

class NotificationPopover(QFrame):
    """
    Compact frameless RTL popup anchored to NotificationBellButton with smooth
    150ms fade-in/fade-out, mark-all-read action, scrollable cards, and history footer.
    """

    POPOVER_WIDTH = 356
    MAX_HEIGHT = 420

    item_clicked = pyqtSignal(dict)
    draft_discard_requested = pyqtSignal(str)
    mark_all_read_requested = pyqtSignal()
    history_requested = pyqtSignal()
    closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("notifPopover")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setFixedWidth(self.POPOVER_WIDTH)

        self._items: List[Dict[str, Any]] = []
        self._palette = _get_palette()
        self._anchor_btn: Optional[NotificationBellButton] = None
        self._is_closing = False
        self._closed_at = 0.0
        self._closed_by_btn = False

        # Smooth opacity animation (150ms OutCubic / InCubic)
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(150)
        self._fade_anim.finished.connect(self._on_fade_finished)

        self._build_ui()
        self.apply_theme(self._palette)
        self.set_items([])

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        self.header_frame = QFrame()
        self.header_frame.setObjectName("notifPopHeader")
        h_lay = QHBoxLayout(self.header_frame)
        h_lay.setContentsMargins(12, 10, 12, 10)
        h_lay.setSpacing(8)

        self.lbl_title = QLabel("اعلان‌ها و یادآوری‌ها")
        h_lay.addWidget(self.lbl_title)

        self.lbl_unread_pill = QLabel("")
        self.lbl_unread_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_unread_pill.setFixedHeight(20)
        self.lbl_unread_pill.setVisible(False)
        h_lay.addWidget(self.lbl_unread_pill)

        h_lay.addStretch(1)

        self.btn_mark_all_read = QPushButton("همه خوانده شد")
        self.btn_mark_all_read.setObjectName("notifMarkAllReadBtn")
        self.btn_mark_all_read.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mark_all_read.setFixedHeight(26)
        self.btn_mark_all_read.setIconSize(QSize(12, 12))
        self.btn_mark_all_read.clicked.connect(self.mark_all_read_requested.emit)
        h_lay.addWidget(self.btn_mark_all_read)

        root.addWidget(self.header_frame)

        # Scrollable cards body
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("notifPopScroll")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.body_widget = QWidget()
        self.body_widget.setObjectName("notifPopBody")
        self.cards_layout = QVBoxLayout(self.body_widget)
        self.cards_layout.setContentsMargins(10, 8, 10, 8)
        self.cards_layout.setSpacing(8)
        self.cards_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.lbl_empty = QLabel("هیچ اعلان خوانده‌نشده‌ای وجود ندارد")
        self.lbl_empty.setObjectName("notifPopEmpty")
        self.lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_empty.setWordWrap(True)
        self.lbl_empty.setMinimumHeight(88)
        self.cards_layout.addWidget(self.lbl_empty)

        self.scroll_area.setWidget(self.body_widget)
        root.addWidget(self.scroll_area, 1)

        # Footer
        self.footer_frame = QFrame()
        self.footer_frame.setObjectName("notifPopFooter")
        f_lay = QHBoxLayout(self.footer_frame)
        f_lay.setContentsMargins(10, 8, 10, 8)
        f_lay.setSpacing(6)

        self.btn_history = QPushButton("مشاهده تاریخچه کامل اعلانات")
        self.btn_history.setObjectName("notifHistoryBtn")
        self.btn_history.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_history.setFixedHeight(32)
        self.btn_history.setIconSize(QSize(13, 13))
        self.btn_history.clicked.connect(self._on_history_clicked)
        f_lay.addWidget(self.btn_history, 1)

        root.addWidget(self.footer_frame)

    def _on_history_clicked(self):
        self.close_animated(animate=False)
        self.history_requested.emit()

    def set_items(self, items: List[Dict[str, Any]]):
        self._items = list(items or [])

        # Clear existing card widgets (keep self.lbl_empty alive without detaching to top-level window)
        while self.cards_layout.count() > 0:
            it = self.cards_layout.takeAt(0)
            w = it.widget()
            if w is self.lbl_empty:
                w.setVisible(False)
            elif w is not None:
                w.hide()
                w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
                w.deleteLater()

        count = len(self._items)
        if count > 0:
            badge_txt = "۹۹+" if count >= 100 else _to_fa(count)
            self.lbl_unread_pill.setText(badge_txt)
            self.lbl_unread_pill.setVisible(True)
            self.btn_mark_all_read.setVisible(True)
            self.lbl_empty.setVisible(False)
            for item in self._items:
                card = self._build_card_widget(item)
                self.cards_layout.addWidget(card)
        else:
            self.lbl_unread_pill.setVisible(False)
            self.btn_mark_all_read.setVisible(False)
            self.lbl_empty.setVisible(True)
            self.cards_layout.addWidget(self.lbl_empty)

        self._adjust_popover_height()

    def _build_card_widget(self, item: Dict[str, Any]) -> QFrame:
        pal = self._palette or _get_palette()
        is_dark = pal.is_dark if pal is not None else True
        category = str(item.get("category") or "update").lower()
        cat_st = _get_category_style(category, pal)

        card = QFrame()
        card.setObjectName("notifItemCard")
        card_bg = pal.bg_surface if pal else "#1A1D21"
        card_bd = pal.border if pal else "#2E3238"
        card.setStyleSheet(f"""
            QFrame#notifItemCard {{
                background-color: {card_bg};
                border: 1px solid {card_bd};
                border-right: 3px solid {cat_st['accent']};
                border-radius: 8px;
            }}
        """)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(5)

        # Top row: colored reason pill + optional draft discard × button
        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        badge_text = str(item.get("badge_text") or cat_st["label"])
        lbl_pill = QLabel(badge_text)
        lbl_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_pill.setStyleSheet(f"""
            QLabel {{
                background-color: {cat_st['pill_bg']};
                color: {cat_st['pill_fg']};
                border: 1px solid {cat_st['pill_bd']};
                border-radius: 8px;
                padding: 1px 8px;
                font-size: 10px;
                font-weight: bold;
            }}
        """)
        top_row.addWidget(lbl_pill)
        top_row.addStretch(1)

        if category == "draft":
            did = str(item.get("target_id") or "")
            btn_discard = QPushButton()
            btn_discard.setFixedSize(20, 20)
            btn_discard.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_discard.setToolTip("حذف پیش‌نویس ناتمام")
            btn_discard.setIcon(_make_close_x_icon("#F87171" if is_dark else "#B91C1C", 9))
            btn_discard.setIconSize(QSize(9, 9))
            btn_discard.setStyleSheet(f"""
                QPushButton {{
                    background-color: {_rgba('#EF4444', 0.14)};
                    border: 1px solid {_rgba('#EF4444', 0.40)};
                    border-radius: 5px;
                    padding: 0;
                }}
                QPushButton:hover {{
                    background-color: #DC2626;
                    border-color: #DC2626;
                }}
            """)
            btn_discard.clicked.connect(lambda _c=False, target_id=did: self.draft_discard_requested.emit(target_id))
            top_row.addWidget(btn_discard)

        lay.addLayout(top_row)

        # Full wrapped notification text
        lbl_msg = QLabel(str(item.get("text") or ""))
        lbl_msg.setWordWrap(True)
        txt_col = pal.text_primary if pal else "#FFFFFF"
        lbl_msg.setStyleSheet(
            f"font-size: 11.5px; font-weight: 500; color: {txt_col}; background: transparent; border: none;"
        )
        lay.addWidget(lbl_msg)

        # Bottom row: section subtitle + action CTA
        bot_row = QHBoxLayout()
        bot_row.setSpacing(6)
        sec_title = str(item.get("section_title") or "داشبورد")
        lbl_sec = QLabel(f"بخش: {sec_title}")
        sec_col = pal.text_muted if pal else "#94A3B8"
        lbl_sec.setStyleSheet(
            f"font-size: 10px; color: {sec_col}; background: transparent; border: none;"
        )
        bot_row.addWidget(lbl_sec, 1)

        action_label = str(item.get("action_label") or ("ادامه برنامه" if category == "draft" else "رفتن به بخش"))
        btn_go = QPushButton(action_label)
        btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_go.setFixedHeight(24)
        btn_go.setIcon(_make_arrow_left_icon(cat_st["pill_fg"], 11))
        btn_go.setIconSize(QSize(11, 11))
        btn_go.setStyleSheet(f"""
            QPushButton {{
                background-color: {cat_st['pill_bg']};
                color: {cat_st['pill_fg']};
                border: 1px solid {cat_st['pill_bd']};
                border-radius: 6px;
                padding: 0 8px;
                font-size: 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {cat_st['accent']};
                color: #FFFFFF;
                border-color: {cat_st['accent']};
            }}
        """)
        btn_go.clicked.connect(lambda _c=False, payload=dict(item): self._on_card_action(payload))
        bot_row.addWidget(btn_go)
        lay.addLayout(bot_row)

        return card

    def _on_card_action(self, payload: Dict[str, Any]):
        self.close_animated(animate=False)
        self.item_clicked.emit(payload)

    def _adjust_popover_height(self):
        self.body_widget.adjustSize()
        self.cards_layout.activate()
        content_h = max(104, self.cards_layout.sizeHint().height())
        # Header (~46) + footer (~48) + border (2) = 96
        desired = min(self.MAX_HEIGHT, content_h + 98)
        self.setFixedHeight(max(198, desired))

    def apply_theme(self, palette):
        self._palette = palette
        pal = palette
        is_dark = pal.is_dark if pal is not None else True
        bg = pal.bg_card if pal else "#1E1E1E"
        hdr_bg = pal.bg_elevated if pal else "#181818"
        bd = pal.border_light if pal else "#333333"
        txt = pal.text_primary if pal else "#FFFFFF"
        muted = pal.text_muted if pal else "#94A3B8"
        e_fg = "#A7F3D0" if is_dark else "#047857"
        e_bd = "#059669" if is_dark else "#6EE7B7"
        e_bg = _rgba("#10B981", 0.16 if is_dark else 0.12)

        self.setStyleSheet(f"""
            QFrame#notifPopover {{
                background-color: {bg};
                border: 1px solid {bd};
                border-radius: 12px;
            }}
            QFrame#notifPopHeader {{
                background-color: {hdr_bg};
                border: none;
                border-bottom: 1px solid {bd};
                border-top-left-radius: 11px;
                border-top-right-radius: 11px;
            }}
            QFrame#notifPopFooter {{
                background-color: {hdr_bg};
                border: none;
                border-top: 1px solid {bd};
                border-bottom-left-radius: 11px;
                border-bottom-right-radius: 11px;
            }}
            QScrollArea#notifPopScroll {{
                background: transparent;
                border: none;
            }}
            QWidget#notifPopBody {{
                background: transparent;
            }}
            QScrollArea#notifPopScroll QScrollBar:vertical {{
                background: transparent;
                width: 5px;
                margin: 2px;
            }}
            QScrollArea#notifPopScroll QScrollBar::handle:vertical {{
                background-color: {pal.scrollbar_handle if pal else '#444'};
                border-radius: 2px;
                min-height: 20px;
            }}
            QScrollArea#notifPopScroll QScrollBar::add-line:vertical,
            QScrollArea#notifPopScroll QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
        """)

        self.lbl_title.setStyleSheet(
            f"font-size: 13px; font-weight: bold; color: {txt}; background: transparent; border: none;"
        )
        self.lbl_unread_pill.setStyleSheet(f"""
            QLabel {{
                background-color: #DC2626;
                color: #FFFFFF;
                border-radius: 10px;
                padding: 0 7px;
                font-size: 10px;
                font-weight: bold;
                border: none;
            }}
        """)
        self.lbl_empty.setStyleSheet(
            f"font-size: 12px; color: {muted}; background: transparent; border: none;"
        )
        self.btn_mark_all_read.setIcon(_make_check_icon(e_fg, 12))
        self.btn_mark_all_read.setStyleSheet(f"""
            QPushButton#notifMarkAllReadBtn {{
                background-color: {e_bg};
                color: {e_fg};
                border: 1px solid {e_bd};
                border-radius: 7px;
                padding: 0 9px;
                font-size: 10.5px;
                font-weight: bold;
            }}
            QPushButton#notifMarkAllReadBtn:hover {{
                background-color: #059669;
                color: #FFFFFF;
                border-color: #059669;
            }}
        """)
        sec_fg = pal.btn_sec_text if pal else "#E0E0E0"
        self.btn_history.setIcon(_make_history_icon(sec_fg, 13))
        self.btn_history.setStyleSheet(f"""
            QPushButton#notifHistoryBtn {{
                background-color: {pal.btn_sec_bg if pal else '#252525'};
                color: {sec_fg};
                border: 1px solid {pal.btn_sec_border if pal else '#3D3D3D'};
                border-radius: 8px;
                font-size: 11.5px;
                font-weight: bold;
            }}
            QPushButton#notifHistoryBtn:hover {{
                background-color: {pal.btn_sec_hover if pal else '#303030'};
                color: {txt};
                border-color: {pal.primary if pal else '#DC2626'};
            }}
        """)

        if self._items:
            self.set_items(self._items)

    def toggle_for_button(self, anchor_btn: NotificationBellButton, animate: bool = True):
        if self.isVisible() and not self._is_closing:
            self.close_animated(animate=animate)
            return
        if self._closed_by_btn and (time.monotonic() - self._closed_at) < 0.35:
            self._closed_by_btn = False
            return
        self.open_for_button(anchor_btn, animate=animate)

    def open_for_button(self, anchor_btn: NotificationBellButton, animate: bool = True):
        self._anchor_btn = anchor_btn
        self._closed_by_btn = False
        self._is_closing = False
        self._adjust_popover_height()

        # Position just below and left-aligned with the bell (so it extends comfortably leftward inside RTL window)
        btn_global = anchor_btn.mapToGlobal(QPoint(0, anchor_btn.height() + 6))
        target_x = btn_global.x() - self.width() + anchor_btn.width()
        target_y = btn_global.y()

        # Keep strictly inside available screen bounds when screen info exists
        try:
            screen = anchor_btn.screen()
            if screen is not None:
                avail = screen.availableGeometry()
                if target_x < avail.left() + 8:
                    target_x = avail.left() + 8
                if target_x + self.width() > avail.right() - 8:
                    target_x = avail.right() - self.width() - 8
                if target_y + self.height() > avail.bottom() - 8:
                    target_y = max(avail.top() + 8, anchor_btn.mapToGlobal(QPoint(0, -self.height() - 6)).y())
        except Exception:
            pass

        self.move(target_x, target_y)
        self._fade_anim.stop()
        if animate:
            self.setWindowOpacity(0.0)
            self.show()
            self.raise_()
            anchor_btn.set_open_state(True)
            self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        else:
            self.setWindowOpacity(1.0)
            self.show()
            self.raise_()
            anchor_btn.set_open_state(True)

    def close_animated(self, animate: bool = True):
        if not self.isVisible():
            return
        self._fade_anim.stop()
        if not animate:
            self._is_closing = False
            self.hide()
            return
        self._is_closing = True
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _on_fade_finished(self):
        if self._is_closing:
            self._is_closing = False
            self.hide()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close_animated(animate=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event):
        self._is_closing = False
        self._closed_at = time.monotonic()
        if self._anchor_btn is not None:
            try:
                local_pos = self._anchor_btn.mapFromGlobal(QCursor.pos())
                self._closed_by_btn = self._anchor_btn.rect().contains(local_pos)
            except Exception:
                self._closed_by_btn = False
            self._anchor_btn.set_open_state(False)
        else:
            self._closed_by_btn = False
        self.closed.emit()
        super().hideEvent(event)


# =============================================================================
# 3. NotificationToastCard & NotificationToastManager
# =============================================================================

class NotificationToastCard(QFrame):
    """
    Individual bottom-left bubble toast card with 220ms OutBack slide-up + opacity
    pop-in, 3000ms lifetime progress bar with hover pause/resume, and 180ms InCubic fade-out.
    """

    TOAST_WIDTH = 320
    LIFETIME_MS = 3000
    TICK_MS = 40

    clicked = pyqtSignal(dict)
    dismissed = pyqtSignal(str)

    def __init__(self, item: Dict[str, Any], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.item = dict(item or {})
        self.notif_id = str(self.item.get("id") or "")
        self.setObjectName("notifToastCard")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setFixedWidth(self.TOAST_WIDTH)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._palette = _get_palette()
        self._remaining_ms = self.LIFETIME_MS
        self._paused = False
        self._dismissing = False

        # Opacity effect for bubble pop-in & smooth fade-out
        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)

        # Countdown timer
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(self.TICK_MS)
        self._tick_timer.timeout.connect(self._on_tick)

        # Animations
        self.enter_anim = QParallelAnimationGroup(self)
        self.enter_pos_anim = QPropertyAnimation(self, b"pos", self.enter_anim)
        self.enter_pos_anim.setDuration(220)
        self.enter_pos_anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self.enter_fade_anim = QPropertyAnimation(self._opacity, b"opacity", self.enter_anim)
        self.enter_fade_anim.setDuration(220)
        self.enter_fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.enter_anim.addAnimation(self.enter_pos_anim)
        self.enter_anim.addAnimation(self.enter_fade_anim)

        self.exit_anim = QPropertyAnimation(self._opacity, b"opacity", self)
        self.exit_anim.setDuration(180)
        self.exit_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self.exit_anim.finished.connect(self._on_exit_finished)

        self._build_ui()
        self.apply_theme(self._palette)
        self.adjustSize()

    @property
    def remaining_ms(self) -> int:
        return self._remaining_ms

    @property
    def is_paused(self) -> bool:
        return self._paused

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        b_lay = QVBoxLayout(body)
        b_lay.setContentsMargins(12, 9, 12, 8)
        b_lay.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self.lbl_pill = QLabel("")
        self.lbl_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_row.addWidget(self.lbl_pill)
        top_row.addStretch(1)

        self.btn_close = QPushButton()
        self.btn_close.setFixedSize(18, 18)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setIconSize(QSize(9, 9))
        self.btn_close.clicked.connect(lambda: self.dismiss(animate=True))
        top_row.addWidget(self.btn_close)
        b_lay.addLayout(top_row)

        self.lbl_text = QLabel(str(self.item.get("text") or ""))
        self.lbl_text.setWordWrap(True)
        b_lay.addWidget(self.lbl_text)

        sec = str(self.item.get("section_title") or "")
        self.lbl_sec = QLabel(f"بخش: {sec}" if sec else "")
        self.lbl_sec.setVisible(bool(sec))
        b_lay.addWidget(self.lbl_sec)

        root.addWidget(body)

        # Live bottom countdown progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, self.LIFETIME_MS)
        self.progress_bar.setValue(self.LIFETIME_MS)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(3)
        root.addWidget(self.progress_bar)

    def apply_theme(self, palette):
        self._palette = palette
        pal = palette
        is_dark = pal.is_dark if pal is not None else True
        cat_st = _get_category_style(str(self.item.get("category") or "update"), pal)

        bg = pal.bg_card if pal else "#1E1E1E"
        bd = pal.border_light if pal else "#333333"
        txt = pal.text_primary if pal else "#FFFFFF"
        muted = pal.text_muted if pal else "#94A3B8"

        self.setStyleSheet(f"""
            QFrame#notifToastCard {{
                background-color: {bg};
                border: 1px solid {bd};
                border-right: 3.5px solid {cat_st['accent']};
                border-radius: 10px;
            }}
        """)
        self.lbl_pill.setText(str(self.item.get("badge_text") or cat_st["label"]))
        self.lbl_pill.setStyleSheet(f"""
            QLabel {{
                background-color: {cat_st['pill_bg']};
                color: {cat_st['pill_fg']};
                border: 1px solid {cat_st['pill_bd']};
                border-radius: 7px;
                padding: 1px 7px;
                font-size: 9.5px;
                font-weight: bold;
            }}
        """)
        self.btn_close.setIcon(_make_close_x_icon(muted, 9))
        self.btn_close.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                border: none;
                border-radius: 4px;
                padding: 0;
            }}
            QPushButton:hover {{
                background-color: {_rgba('#EF4444', 0.22)};
            }}
        """)
        self.lbl_text.setStyleSheet(
            f"font-size: 11px; font-weight: 500; color: {txt}; background: transparent; border: none;"
        )
        self.lbl_sec.setStyleSheet(
            f"font-size: 9.5px; color: {muted}; background: transparent; border: none;"
        )
        track = _rgba("#FFFFFF", 0.08) if is_dark else _rgba("#0F172A", 0.08)
        self.progress_bar.setStyleSheet(f"""
            QProgressBar {{
                background-color: {track};
                border: none;
                min-height: 3px;
                max-height: 3px;
                border-bottom-left-radius: 9px;
                border-bottom-right-radius: 9px;
            }}
            QProgressBar::chunk {{
                background-color: {cat_st['accent']};
                border-bottom-left-radius: 9px;
                border-bottom-right-radius: 9px;
            }}
        """)

    def show_at(self, target_pos: QPoint, *, animate: bool = True):
        self._remaining_ms = self.LIFETIME_MS
        self.progress_bar.setValue(self.LIFETIME_MS)
        self._dismissing = False
        self.enter_anim.stop()
        self.exit_anim.stop()

        if animate:
            self.move(target_pos.x(), target_pos.y() + 20)
            self._opacity.setOpacity(0.0)
            self.show()
            self.raise_()
            self.enter_pos_anim.setStartValue(QPoint(target_pos.x(), target_pos.y() + 20))
            self.enter_pos_anim.setEndValue(target_pos)
            self.enter_fade_anim.setStartValue(0.0)
            self.enter_fade_anim.setEndValue(1.0)
            self.enter_anim.start()
        else:
            self.move(target_pos)
            self._opacity.setOpacity(1.0)
            self.show()
            self.raise_()

        if not self._paused:
            self._tick_timer.start()

    def move_to(self, target_pos: QPoint):
        if self.enter_anim.state() == QParallelAnimationGroup.State.Running:
            self.enter_pos_anim.setEndValue(target_pos)
        else:
            self.move(target_pos)

    def _on_tick(self):
        if self._paused or self._dismissing:
            return
        self._remaining_ms = max(0, self._remaining_ms - self.TICK_MS)
        self.progress_bar.setValue(self._remaining_ms)
        if self._remaining_ms <= 0:
            self._tick_timer.stop()
            self.dismiss(animate=True)

    def enterEvent(self, event):
        self._paused = True
        self._tick_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._paused = False
        if not self._dismissing and self._remaining_ms > 0:
            self._tick_timer.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self._dismissing:
            payload = dict(self.item)
            self.dismiss(animate=False)
            self.clicked.emit(payload)
            event.accept()
            return
        super().mousePressEvent(event)

    def dismiss(self, *, animate: bool = True):
        if self._dismissing:
            return
        self._dismissing = True
        self._tick_timer.stop()
        self.enter_anim.stop()
        if not animate:
            self.hide()
            self.dismissed.emit(self.notif_id)
            return
        self.exit_anim.setStartValue(self._opacity.opacity())
        self.exit_anim.setEndValue(0.0)
        self.exit_anim.start()

    def _on_exit_finished(self):
        self.hide()
        self.dismissed.emit(self.notif_id)


class NotificationToastManager(QObject):
    """
    Manages up to 3 stacked bottom-left toast cards anchored inside MainWindow,
    plus a clickable overflow pill (+N اعلان دیگر به زنگوله اضافه شد) when 4+ arrive.
    """

    MAX_VISIBLE = 3
    MARGIN_LEFT = 16
    MARGIN_BOTTOM = 16
    STACK_GAP = 10

    item_clicked = pyqtSignal(dict)
    overflow_clicked = pyqtSignal()

    def __init__(self, host_window: QWidget):
        super().__init__(host_window)
        self.host_window = host_window
        self.visible_cards: List[NotificationToastCard] = []
        self.overflow_count: int = 0
        self._palette = _get_palette()

        self.overflow_pill = QPushButton("", host_window)
        self.overflow_pill.setObjectName("notifToastOverflowPill")
        self.overflow_pill.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.overflow_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.overflow_pill.setFixedHeight(28)
        self.overflow_pill.setVisible(False)
        self.overflow_pill.clicked.connect(self._on_overflow_clicked)

        host_window.installEventFilter(self)
        self.apply_theme(self._palette)

    def _on_overflow_clicked(self):
        self.overflow_clicked.emit()

    def eventFilter(self, obj, event):
        try:
            host = getattr(self, "host_window", None)
            if host is not None and obj is host and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
                self.reposition()
            return super().eventFilter(obj, event)
        except (AttributeError, RuntimeError):
            return False

    def push_notifications(self, items: List[Dict[str, Any]], *, animate: bool = True):
        if not items:
            return
        # Deduplicate against already visible IDs
        existing_ids = {c.notif_id for c in self.visible_cards}
        incoming = [dict(it) for it in items if str(it.get("id") or "") not in existing_ids]
        if not incoming:
            return

        # Keep newest MAX_VISIBLE cards; overflow counts displaced + extra incoming
        all_items = [c.item for c in self.visible_cards] + incoming
        if len(all_items) > self.MAX_VISIBLE:
            self.overflow_count += len(all_items) - self.MAX_VISIBLE
            # Clear older displaced cards synchronously
            to_drop = len(self.visible_cards) + len(incoming) - self.MAX_VISIBLE
            for _ in range(min(to_drop, len(self.visible_cards))):
                old = self.visible_cards.pop(0)
                old._tick_timer.stop()
                old.hide()
                old.deleteLater()
            # If incoming alone exceeds MAX_VISIBLE, display the newest MAX_VISIBLE
            if len(incoming) > self.MAX_VISIBLE:
                incoming = incoming[-self.MAX_VISIBLE:]
        else:
            self.overflow_count = 0

        for it in incoming:
            card = NotificationToastCard(it, parent=self.host_window)
            card.apply_theme(self._palette)
            card.clicked.connect(self.item_clicked.emit)
            card.dismissed.connect(lambda _nid, ref=card: self._on_card_dismissed(ref))
            self.visible_cards.append(card)
            card.adjustSize()

        self._update_overflow_pill()
        self.reposition(animate_new=animate)

    def _on_card_dismissed(self, card: NotificationToastCard):
        if card in self.visible_cards:
            self.visible_cards.remove(card)
        card.deleteLater()
        if not self.visible_cards:
            self.overflow_count = 0
        self._update_overflow_pill()
        self.reposition(animate_new=False)

    def _update_overflow_pill(self):
        if self.overflow_count > 0 and self.visible_cards:
            self.overflow_pill.setText(f"تعداد {_to_fa(self.overflow_count)} اعلان دیگر به زنگوله اضافه شد")
            self.overflow_pill.adjustSize()
            self.overflow_pill.setFixedWidth(max(NotificationToastCard.TOAST_WIDTH, self.overflow_pill.sizeHint().width() + 18))
            self.overflow_pill.setVisible(True)
            self.overflow_pill.raise_()
        else:
            self.overflow_pill.setVisible(False)

    def reposition(self, *, animate_new: bool = False):
        if not self.host_window:
            return
        host_h = self.host_window.height()
        x = self.MARGIN_LEFT
        cur_bottom = host_h - self.MARGIN_BOTTOM

        # Stack newest cards at bottom upward
        for card in reversed(self.visible_cards):
            card.adjustSize()
            ch = card.sizeHint().height()
            card.setFixedHeight(ch)
            target = QPoint(x, max(12, cur_bottom - ch))
            if not card.isVisible():
                card.show_at(target, animate=animate_new)
            else:
                card.move_to(target)
                card.raise_()
            cur_bottom = target.y() - self.STACK_GAP

        if self.overflow_pill.isVisible():
            px = x
            py = max(12, cur_bottom - self.overflow_pill.height())
            self.overflow_pill.move(px, py)
            self.overflow_pill.raise_()

    def clear_all(self, animate: bool = False):
        cards = list(self.visible_cards)
        self.visible_cards.clear()
        self.overflow_count = 0
        self.overflow_pill.setVisible(False)
        for card in cards:
            card._tick_timer.stop()
            if animate:
                card.dismiss(animate=True)
            else:
                card.hide()
                card.deleteLater()

    def on_theme_changed(self, _theme_key: str = ""):
        self.apply_theme()

    def apply_theme(self, palette=None):
        self._palette = palette or _get_palette()
        pal = self._palette
        is_dark = pal.is_dark if pal is not None else True
        bg = pal.bg_elevated if pal else "#181818"
        fg = "#FDE68A" if is_dark else "#B45309"
        bd = "#D97706" if is_dark else "#F59E0B"
        try:
            self.overflow_pill.setStyleSheet(f"""
                QPushButton#notifToastOverflowPill {{
                    background-color: {bg};
                    color: {fg};
                    border: 1px solid {bd};
                    border-radius: 14px;
                    padding: 0 12px;
                    font-size: 10.5px;
                    font-weight: bold;
                }}
                QPushButton#notifToastOverflowPill:hover {{
                    background-color: {bd};
                    color: #FFFFFF;
                }}
            """)
        except RuntimeError:
            return
        for card in list(self.visible_cards):
            try:
                card.apply_theme(pal)
            except RuntimeError:
                continue
