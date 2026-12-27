import os
import sys
from pathlib import Path

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLayout, QLabel, QTextEdit,
    QPushButton, QMessageBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QDialog, QLineEdit, QFileDialog, QScrollArea, QGraphicsView,
    QGraphicsScene, QGraphicsPixmapItem, QGraphicsOpacityEffect, QFrame, QSizePolicy,
)
from PyQt6.QtGui import (
    QPixmap, QIcon, QKeySequence, QShortcut, QPainter, QPainterPath, QColor, QPen,
)
from PyQt6.QtCore import (
    Qt, QTimer, QRect, QRectF, QPoint, QSize, pyqtSignal,
    QEasingCurve, QParallelAnimationGroup, QPropertyAnimation,
)

import config
from nemov.services.member_service import MemberService
from nemov.utils.medical_conditions import (
    CATALOG_BY_ID,
    MEDICAL_CONDITION_CATALOG,
    deserialize_health_record_conditions,
    evaluate_medical_risk,
    format_conditions_report_lines,
    get_chip_sub_summary,
    get_condition_severity,
    serialize_conditions_to_fields,
)
from nemov.views.components.undo_delete_banner import UndoDeleteBanner
from nemov.views.components.draft_banner import DraftBanner
from nemov.utils.theme_manager import ThemeManager


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    """Converts #RRGGBB to CSS rgba(r, g, b, a) string (never 8-digit hex)."""
    c = QColor(hex_color)
    if not c.isValid():
        c = QColor("#64748B")
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.2f})"


def _anatomy_asset_path(filename: str) -> Path:
    """Resolves anatomy asset path cleanly for both source and frozen PyInstaller builds."""
    candidates = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "resources" / "images" / "anatomy" / filename)
    candidates.append(Path(config.BASE_DIR) / "resources" / "images" / "anatomy" / filename)
    candidates.append(Path(__file__).resolve().parent.parent.parent / "resources" / "images" / "anatomy" / filename)
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]


def _make_vector_icon_label(icon_kind: str, color_hex: str, size: int = 20) -> QLabel:
    """Renders crisp 2x DPR QPainter vector icon into a transparent QLabel (zero blank emoji boxes)."""
    lbl = QLabel()
    lbl.setFixedSize(size, size)
    lbl.setStyleSheet("background: transparent; border: none;")
    pm = _render_vector_pixmap(icon_kind, color_hex, size)
    lbl.setPixmap(pm)
    return lbl


def _render_vector_pixmap(icon_kind: str, color_hex: str, size: int = 20) -> QPixmap:
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color_hex), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    if icon_kind == "warning":
        path = QPainterPath()
        path.moveTo(s * 0.50, s * 0.14)
        path.lineTo(s * 0.88, s * 0.82)
        path.lineTo(s * 0.12, s * 0.82)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.38)), int(round(s * 0.50)), int(round(s * 0.60)))
        p.setBrush(QColor(color_hex))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(s * 0.45, s * 0.68, s * 0.10, s * 0.10))
    elif icon_kind == "check_circle":
        p.drawEllipse(QRectF(s * 0.12, s * 0.12, s * 0.76, s * 0.76))
        path = QPainterPath()
        path.moveTo(s * 0.30, s * 0.52)
        path.lineTo(s * 0.44, s * 0.66)
        path.lineTo(s * 0.72, s * 0.36)
        p.drawPath(path)
    elif icon_kind == "heart":
        path = QPainterPath()
        path.moveTo(s * 0.50, s * 0.82)
        path.cubicTo(s * 0.14, s * 0.58, s * 0.12, s * 0.24, s * 0.34, s * 0.22)
        path.cubicTo(s * 0.44, s * 0.21, s * 0.49, s * 0.29, s * 0.50, s * 0.34)
        path.cubicTo(s * 0.51, s * 0.29, s * 0.56, s * 0.21, s * 0.66, s * 0.22)
        path.cubicTo(s * 0.88, s * 0.24, s * 0.86, s * 0.58, s * 0.50, s * 0.82)
        p.drawPath(path)
        pulse = QPainterPath()
        pulse.moveTo(s * 0.30, s * 0.52)
        pulse.lineTo(s * 0.41, s * 0.52)
        pulse.lineTo(s * 0.46, s * 0.40)
        pulse.lineTo(s * 0.53, s * 0.61)
        pulse.lineTo(s * 0.58, s * 0.52)
        pulse.lineTo(s * 0.70, s * 0.52)
        p.drawPath(pulse)
    elif icon_kind == "save":
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), 2.5, 2.5)
        p.drawRect(QRectF(s * 0.30, s * 0.16, s * 0.40, s * 0.24))
        p.drawRect(QRectF(s * 0.28, s * 0.52, s * 0.44, s * 0.32))
    elif icon_kind == "doc":
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.12, s * 0.60, s * 0.76), 2.2, 2.2)
        p.drawLine(int(round(s * 0.34)), int(round(s * 0.36)), int(round(s * 0.66)), int(round(s * 0.36)))
        p.drawLine(int(round(s * 0.34)), int(round(s * 0.52)), int(round(s * 0.66)), int(round(s * 0.52)))
        p.drawLine(int(round(s * 0.34)), int(round(s * 0.68)), int(round(s * 0.56)), int(round(s * 0.68)))
    elif icon_kind == "eye":
        path = QPainterPath()
        path.moveTo(s * 0.10, s * 0.50)
        path.quadTo(s * 0.50, s * 0.16, s * 0.90, s * 0.50)
        path.quadTo(s * 0.50, s * 0.84, s * 0.10, s * 0.50)
        p.drawPath(path)
        p.drawEllipse(QRectF(s * 0.39, s * 0.39, s * 0.22, s * 0.22))
    elif icon_kind == "trash":
        p.drawLine(int(round(s * 0.20)), int(round(s * 0.28)), int(round(s * 0.80)), int(round(s * 0.28)))
        p.drawLine(int(round(s * 0.38)), int(round(s * 0.18)), int(round(s * 0.62)), int(round(s * 0.18)))
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.28, s * 0.48, s * 0.56), 2.0, 2.0)
        p.drawLine(int(round(s * 0.42)), int(round(s * 0.42)), int(round(s * 0.42)), int(round(s * 0.70)))
        p.drawLine(int(round(s * 0.58)), int(round(s * 0.42)), int(round(s * 0.58)), int(round(s * 0.70)))
    elif icon_kind == "plus":
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.20)), int(round(s * 0.50)), int(round(s * 0.80)))
        p.drawLine(int(round(s * 0.20)), int(round(s * 0.50)), int(round(s * 0.80)), int(round(s * 0.50)))
    elif icon_kind == "archive":
        p.drawRoundedRect(QRectF(s * 0.14, s * 0.20, s * 0.72, s * 0.20), 2.0, 2.0)
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.40, s * 0.60, s * 0.44), 2.0, 2.0)
        p.drawLine(int(round(s * 0.40)), int(round(s * 0.58)), int(round(s * 0.60)), int(round(s * 0.58)))
    elif icon_kind == "shield":
        path = QPainterPath()
        path.moveTo(s * 0.50, s * 0.12)
        path.lineTo(s * 0.84, s * 0.26)
        path.lineTo(s * 0.80, s * 0.58)
        path.quadTo(s * 0.68, s * 0.78, s * 0.50, s * 0.88)
        path.quadTo(s * 0.32, s * 0.78, s * 0.20, s * 0.58)
        path.lineTo(s * 0.16, s * 0.26)
        path.closeSubpath()
        p.drawPath(path)
    elif icon_kind == "gauge":
        p.drawArc(QRectF(s * 0.14, s * 0.22, s * 0.72, s * 0.72), 180 * 16, -180 * 16)
        p.drawLine(int(round(s * 0.14)), int(round(s * 0.74)), int(round(s * 0.86)), int(round(s * 0.74)))
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.64)), int(round(s * 0.70)), int(round(s * 0.38)))
        p.setBrush(QColor(color_hex))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(s * 0.43, s * 0.57, s * 0.14, s * 0.14))
    elif icon_kind == "drop":
        path = QPainterPath()
        path.moveTo(s * 0.50, s * 0.12)
        path.cubicTo(s * 0.82, s * 0.52, s * 0.84, s * 0.86, s * 0.50, s * 0.86)
        path.cubicTo(s * 0.16, s * 0.86, s * 0.18, s * 0.52, s * 0.50, s * 0.12)
        p.drawPath(path)
    elif icon_kind == "lungs":
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.14)), int(round(s * 0.50)), int(round(s * 0.46)))
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.42)), int(round(s * 0.36)), int(round(s * 0.50)))
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.42)), int(round(s * 0.64)), int(round(s * 0.50)))
        left = QPainterPath()
        left.moveTo(s * 0.40, s * 0.34)
        left.cubicTo(s * 0.18, s * 0.32, s * 0.12, s * 0.62, s * 0.18, s * 0.80)
        left.quadTo(s * 0.30, s * 0.86, s * 0.42, s * 0.72)
        left.closeSubpath()
        right = QPainterPath()
        right.moveTo(s * 0.60, s * 0.34)
        right.cubicTo(s * 0.82, s * 0.32, s * 0.88, s * 0.62, s * 0.82, s * 0.80)
        right.quadTo(s * 0.70, s * 0.86, s * 0.58, s * 0.72)
        right.closeSubpath()
        p.drawPath(left)
        p.drawPath(right)
    elif icon_kind == "bolt":
        path = QPainterPath()
        path.moveTo(s * 0.56, s * 0.12)
        path.lineTo(s * 0.24, s * 0.54)
        path.lineTo(s * 0.49, s * 0.54)
        path.lineTo(s * 0.42, s * 0.88)
        path.lineTo(s * 0.76, s * 0.44)
        path.lineTo(s * 0.51, s * 0.44)
        path.closeSubpath()
        p.drawPath(path)
    elif icon_kind == "brain":
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.22)), int(round(s * 0.50)), int(round(s * 0.78)))
        left = QPainterPath()
        left.moveTo(s * 0.50, s * 0.24)
        left.cubicTo(s * 0.26, s * 0.14, s * 0.14, s * 0.34, s * 0.20, s * 0.50)
        left.cubicTo(s * 0.14, s * 0.68, s * 0.28, s * 0.86, s * 0.50, s * 0.76)
        right = QPainterPath()
        right.moveTo(s * 0.50, s * 0.24)
        right.cubicTo(s * 0.74, s * 0.14, s * 0.86, s * 0.34, s * 0.80, s * 0.50)
        right.cubicTo(s * 0.86, s * 0.68, s * 0.72, s * 0.86, s * 0.50, s * 0.76)
        p.drawPath(left)
        p.drawPath(right)
    elif icon_kind == "thyroid":
        p.drawLine(int(round(s * 0.50)), int(round(s * 0.16)), int(round(s * 0.50)), int(round(s * 0.82)))
        left = QPainterPath()
        left.moveTo(s * 0.44, s * 0.48)
        left.cubicTo(s * 0.20, s * 0.22, s * 0.12, s * 0.62, s * 0.28, s * 0.78)
        left.quadTo(s * 0.42, s * 0.80, s * 0.44, s * 0.60)
        right = QPainterPath()
        right.moveTo(s * 0.56, s * 0.48)
        right.cubicTo(s * 0.80, s * 0.22, s * 0.88, s * 0.62, s * 0.72, s * 0.78)
        right.quadTo(s * 0.58, s * 0.80, s * 0.56, s * 0.60)
        p.drawPath(left)
        p.drawPath(right)
    elif icon_kind == "organ":
        path = QPainterPath()
        path.moveTo(s * 0.42, s * 0.18)
        path.cubicTo(s * 0.18, s * 0.14, s * 0.14, s * 0.50, s * 0.22, s * 0.72)
        path.cubicTo(s * 0.28, s * 0.90, s * 0.58, s * 0.88, s * 0.60, s * 0.68)
        path.cubicTo(s * 0.60, s * 0.58, s * 0.48, s * 0.56, s * 0.48, s * 0.48)
        path.cubicTo(s * 0.48, s * 0.40, s * 0.64, s * 0.34, s * 0.58, s * 0.22)
        path.quadTo(s * 0.52, s * 0.16, s * 0.42, s * 0.18)
        p.drawPath(path)
        p.drawEllipse(QRectF(s * 0.64, s * 0.44, s * 0.20, s * 0.28))
    elif icon_kind == "cell":
        p.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72))
        p.drawEllipse(QRectF(s * 0.34, s * 0.34, s * 0.32, s * 0.32))
    elif icon_kind == "stomach":
        path = QPainterPath()
        path.moveTo(s * 0.44, s * 0.14)
        path.lineTo(s * 0.44, s * 0.34)
        path.cubicTo(s * 0.18, s * 0.40, s * 0.16, s * 0.80, s * 0.48, s * 0.84)
        path.cubicTo(s * 0.80, s * 0.86, s * 0.86, s * 0.42, s * 0.62, s * 0.28)
        path.quadTo(s * 0.52, s * 0.24, s * 0.52, s * 0.38)
        p.drawPath(path)
    elif icon_kind == "pill":
        p.save()
        p.translate(s / 2.0, s / 2.0)
        p.rotate(-45.0)
        rect = QRectF(-s * 0.36, -s * 0.18, s * 0.72, s * 0.36)
        p.drawRoundedRect(rect, s * 0.18, s * 0.18)
        p.drawLine(0, int(round(-s * 0.18)), 0, int(round(s * 0.18)))
        p.restore()
    elif icon_kind == "check_sm":
        path = QPainterPath()
        path.moveTo(s * 0.20, s * 0.52)
        path.lineTo(s * 0.42, s * 0.74)
        path.lineTo(s * 0.82, s * 0.28)
        p.drawPath(path)
    p.end()
    return pm


def _render_radio_dot_pixmap(active: bool, active_hex: str, muted_hex: str, size: int = 12) -> QPixmap:
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)
    outer = QRectF(1.4, 1.4, s - 2.8, s - 2.8)
    if active:
        p.setPen(QPen(QColor(active_hex), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(outer)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(active_hex))
        r = s * 0.24
        p.drawEllipse(QRectF(s / 2.0 - r, s / 2.0 - r, r * 2.0, r * 2.0))
    else:
        p.setPen(QPen(QColor(muted_hex), 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(outer)
    p.end()
    return pm


def _render_checkbox_pixmap(checked: bool, fill_hex: str, muted_hex: str, size: int = 14) -> QPixmap:
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)
    rect = QRectF(1.2, 1.2, s - 2.4, s - 2.4)
    if checked:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(fill_hex))
        p.drawRoundedRect(rect, 3.0, 3.0)
        pen = QPen(QColor("#FFFFFF"), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(s * 0.27, s * 0.52)
        path.lineTo(s * 0.44, s * 0.70)
        path.lineTo(s * 0.75, s * 0.34)
        p.drawPath(path)
    else:
        p.setPen(QPen(QColor(muted_hex), 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 3.0, 3.0)
    p.end()
    return pm


def _build_circular_anatomy_thumb(filename: str, size: int, ring_color: str, bg_color: str) -> QPixmap:
    """Loads an anatomy PNG and renders a crisp 2x circular medical-grade thumbnail with colored ring."""
    dpr = 2.0
    out = QPixmap(int(size * dpr), int(size * dpr))
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)

    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    pad = 2.5
    circle_rect = QRectF(pad, pad, size - 2 * pad, size - 2 * pad)

    p.setBrush(QColor(bg_color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(circle_rect)

    clip_path = QPainterPath()
    clip_path.addEllipse(circle_rect.adjusted(1.5, 1.5, -1.5, -1.5))
    p.setClipPath(clip_path)

    asset_path = _anatomy_asset_path(filename)
    src = QPixmap(str(asset_path)) if asset_path.exists() else QPixmap()
    if not src.isNull():
        inner = circle_rect.adjusted(2.0, 2.0, -2.0, -2.0)
        scaled = src.scaled(
            int(inner.width() * dpr),
            int(inner.height() * dpr),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(dpr)
        sw = scaled.width() / dpr
        sh = scaled.height() / dpr
        p.drawPixmap(
            int(round(inner.x() + (inner.width() - sw) / 2.0)),
            int(round(inner.y() + (inner.height() - sh) / 2.0)),
            scaled,
        )

    p.setClipping(False)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(ring_color), 2.2))
    p.drawEllipse(circle_rect)
    p.end()
    return out


class ZoomableGraphicsView(QGraphicsView):
    """
    Custom QGraphicsView supporting smooth mouse wheel zooming and click-and-drag panning.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setRenderHint(self.renderHints())
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        palette = ThemeManager.get_current_palette()
        self.setStyleSheet(f"background-color: {palette.bg_card}; border: 1px solid {palette.border}; border-radius: 8px;")

    def wheelEvent(self, event):
        if event.angleDelta().y() > 0:
            self.scale(1.15, 1.15)
        else:
            self.scale(0.85, 0.85)


class MedicalDocumentViewerDialog(QDialog):
    """
    Advanced viewer dialog for medical document images with:
    - Multi-page navigation (Next/Prev buttons & page indicator)
    - Interactive Zooming (Zoom In, Zoom Out, Reset, Fit View, Mouse Wheel)
    - Click-and-drag Panning
    """
    def __init__(self, title: str, file_paths: list, notes: str = None, parent=None):
        super().__init__(parent)
        self.title_str = title
        self.file_paths = [p for p in file_paths if p and os.path.exists(p)]
        self.notes_str = notes
        self.current_index = 0

        self.setWindowTitle(f"مشاهده مدرک پزشکی: {title}")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(850, 680)
        self.init_ui()
        self.load_current_page()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(40, self.fit_in_view)

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(10)

        header = QHBoxLayout()
        lbl_title = QLabel(f"📑 {self.title_str}")
        lbl_title.setObjectName("h2")

        pal = ThemeManager.get_current_palette()
        e_bg, e_fg, e_bd, _ = ThemeManager.get_tone_colors("emerald", pal)
        self.lbl_page_info = QLabel("صفحه ۱ از ۱")
        self.lbl_page_info.setStyleSheet(
            f"font-size: 13px; font-weight: bold; color: {e_fg}; background: {e_bg}; "
            f"border: 1px solid {e_bd}; padding: 4px 12px; border-radius: 12px;"
        )

        header.addWidget(lbl_title)
        header.addStretch()
        header.addWidget(self.lbl_page_info)
        layout.addLayout(header)

        toolbar = QFrame()
        toolbar.setStyleSheet(
            f"background-color: {pal.bg_card}; border: 1px solid {pal.border}; border-radius: 8px; padding: 4px;"
        )
        layout_tool = QHBoxLayout(toolbar)
        layout_tool.setSpacing(8)

        btn_zoom_in = QPushButton("🔍➕ بزرگ‌نمایی")
        btn_zoom_in.setObjectName("secondary_button")
        btn_zoom_in.clicked.connect(self.zoom_in)

        btn_zoom_out = QPushButton("🔍➖ کوچک‌نمایی")
        btn_zoom_out.setObjectName("secondary_button")
        btn_zoom_out.clicked.connect(self.zoom_out)

        btn_zoom_fit = QPushButton("↔️ تنظیم در کادر")
        btn_zoom_fit.setObjectName("secondary_button")
        btn_zoom_fit.clicked.connect(self.fit_in_view)

        self.btn_prev = QPushButton("◀️ صفحه قبلی")
        self.btn_prev.setObjectName("secondary_button")
        self.btn_prev.clicked.connect(self.prev_page)

        self.btn_next = QPushButton("صفحه بعدی ▶️")
        self.btn_next.setObjectName("secondary_button")
        self.btn_next.clicked.connect(self.next_page)

        layout_tool.addWidget(btn_zoom_in)
        layout_tool.addWidget(btn_zoom_out)
        layout_tool.addWidget(btn_zoom_fit)
        layout_tool.addSpacing(15)
        layout_tool.addWidget(self.btn_prev)
        layout_tool.addWidget(self.btn_next)
        layout_tool.addStretch()

        layout.addWidget(toolbar)

        self.scene = QGraphicsScene(self)
        self.view = ZoomableGraphicsView(self)
        self.view.setScene(self.scene)
        self.pixmap_item = QGraphicsPixmapItem()
        self.scene.addItem(self.pixmap_item)

        layout.addWidget(self.view)

        if self.notes_str:
            lbl_notes = QLabel(f"💬 توضیحات مربی: {self.notes_str}")
            lbl_notes.setWordWrap(True)
            lbl_notes.setStyleSheet(
                f"color: {pal.text_primary}; font-size: 12px; background-color: {pal.bg_surface}; "
                f"border: 1px solid {pal.border_light}; padding: 8px 12px; border-radius: 6px;"
            )
            layout.addWidget(lbl_notes)

        footer = QHBoxLayout()
        btn_close = QPushButton("بستن")
        btn_close.setObjectName("secondary_button")
        btn_close.setFixedWidth(100)
        btn_close.clicked.connect(self.accept)

        footer.addStretch()
        footer.addWidget(btn_close)
        layout.addLayout(footer)

        QShortcut(QKeySequence(Qt.Key.Key_Right), self, self.prev_page)
        QShortcut(QKeySequence(Qt.Key.Key_Left), self, self.next_page)

    def load_current_page(self):
        if not self.file_paths:
            self.lbl_page_info.setText("هیچ فایلی یافت نشد")
            self.scene.clear()
            lbl_err = self.scene.addText("❌ فایل مدرک در مسیر ذخیره‌شده یافت نشد.")
            lbl_err.setDefaultTextColor(Qt.GlobalColor.red)
            return

        current_path = self.file_paths[self.current_index]
        pixmap = QPixmap(current_path)

        if not pixmap.isNull():
            self.pixmap_item.setPixmap(pixmap)
            self.scene.setSceneRect(0, 0, pixmap.width(), pixmap.height())
            QTimer.singleShot(20, self.fit_in_view)
        else:
            self.scene.clear()
            lbl_err = self.scene.addText(f"❌ امکان خواندن فایل صفحه {self.current_index + 1} وجود ندارد.")
            lbl_err.setDefaultTextColor(Qt.GlobalColor.red)

        total = len(self.file_paths)
        self.lbl_page_info.setText(f"صفحه {self.current_index + 1} از {total}")
        self.btn_prev.setEnabled(self.current_index > 0)
        self.btn_next.setEnabled(self.current_index < total - 1)

    def zoom_in(self):
        self.view.scale(1.25, 1.25)

    def zoom_out(self):
        self.view.scale(0.8, 0.8)

    def fit_in_view(self):
        self.view.resetTransform()
        if self.pixmap_item and self.pixmap_item.pixmap() and not self.pixmap_item.pixmap().isNull():
            self.view.fitInView(self.pixmap_item, Qt.AspectRatioMode.KeepAspectRatio)

    def prev_page(self):
        if self.current_index > 0:
            self.current_index -= 1
            self.load_current_page()

    def next_page(self):
        if self.current_index < len(self.file_paths) - 1:
            self.current_index += 1
            self.load_current_page()


class AddMedicalDocumentDialog(QDialog):
    """
    Dialog for adding medical documents with support for multiple pages/photos per document.
    """
    def __init__(self, member_id: int, parent=None):
        super().__init__(parent)
        self.member_id = member_id
        self.selected_files = []
        self.setWindowTitle("افزودن مدرک / آزمایش پزشکی جدید")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(520, 480)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        lbl_title = QLabel("عنوان مدرک یا آزمایش:")
        self.txt_title = QLineEdit()
        self.txt_title.setPlaceholderText("مثلاً: آزمایش خون کامل یا گزارش تصویربرداری زانو")

        lbl_file = QLabel("فایل‌ها / عکس‌های مدرک پزشکی:")

        row_file_btn = QHBoxLayout()
        btn_choose = QPushButton("📂 انتخاب عکس‌ها / صفحات مدرک")
        btn_choose.setObjectName("secondary_button")
        btn_choose.clicked.connect(self.choose_files)
        row_file_btn.addWidget(btn_choose)
        row_file_btn.addStretch()

        self.table_pages = QTableWidget(0, 3)
        self.table_pages.setHorizontalHeaderLabels(["صفحه", "نام فایل", "حذف"])
        self.table_pages.verticalHeader().setVisible(False)
        self.table_pages.verticalHeader().setDefaultSectionSize(44)

        header_p = self.table_pages.horizontalHeader()
        header_p.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table_pages.setColumnWidth(0, 80)
        header_p.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_p.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table_pages.setColumnWidth(2, 65)

        lbl_notes = QLabel("توضیحات تکمیلی مربی (اختیاری):")
        self.txt_notes = QTextEdit()
        self.txt_notes.setPlaceholderText("توضیحات مربی در مورد نتیجه آزمایش یا مدرک")
        self.txt_notes.setMaximumHeight(65)

        layout.addWidget(lbl_title)
        layout.addWidget(self.txt_title)
        layout.addWidget(lbl_file)
        layout.addLayout(row_file_btn)
        layout.addWidget(self.table_pages)

        self.undo_banner = UndoDeleteBanner(self)
        layout.addWidget(self.undo_banner)

        layout.addWidget(lbl_notes)
        layout.addWidget(self.txt_notes)

        btn_box = QHBoxLayout()
        btn_save = QPushButton("💾 ثبت و ذخیره مدرک")
        btn_save.setFixedHeight(38)
        btn_save.clicked.connect(self.save)

        btn_cancel = QPushButton("انصراف")
        btn_cancel.setObjectName("secondary_button")
        btn_cancel.setFixedHeight(38)
        btn_cancel.clicked.connect(self.reject)

        btn_box.addWidget(btn_save)
        btn_box.addWidget(btn_cancel)
        layout.addLayout(btn_box)

    def choose_files(self):
        from nemov.utils.image_source_chooser import ImageSourceChoiceDialog
        choice_dlg = ImageSourceChoiceDialog(self, title="انتخاب روش افزودن مدرک پزشکی")
        if choice_dlg.exec() == QDialog.DialogCode.Accepted:
            choice = choice_dlg.selected_choice
            if choice == 'file':
                filepaths, _ = QFileDialog.getOpenFileNames(
                    self,
                    "انتخاب یک یا چند عکس/صفحه برای مدرک پزشکی",
                    "",
                    "تصاویر و مدارک (*.png *.jpg *.jpeg *.bmp *.webp *.pdf *.gif)"
                )
                if filepaths:
                    for p in filepaths:
                        if p not in self.selected_files:
                            self.selected_files.append(p)
                    self.refresh_pages_table()
            elif choice == 'camera':
                from nemov.views.camera_dialog import CameraCaptureDialog
                cam_dlg = CameraCaptureDialog(self, title="عکس‌برداری از مدرک پزشکی با دوربین")
                if cam_dlg.exec() == QDialog.DialogCode.Accepted:
                    p = cam_dlg.captured_file_path
                    if p and p not in self.selected_files:
                        self.selected_files.append(p)
                        self.refresh_pages_table()

    def refresh_pages_table(self):
        self.table_pages.setRowCount(0)
        for idx, filepath in enumerate(self.selected_files, start=1):
            row = self.table_pages.rowCount()
            self.table_pages.insertRow(row)

            item_page = QTableWidgetItem(f"صفحه {idx}")
            item_page.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            item_name = QTableWidgetItem(os.path.basename(filepath))
            item_name.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            btn_del = QPushButton("🗑️")
            btn_del.setToolTip("حذف این صفحه")
            btn_del.setFixedSize(32, 30)
            btn_del.setStyleSheet("background-color: #DC2626; color: #FFFFFF; font-weight: bold; border-radius: 6px; font-size: 12px;")
            btn_del.clicked.connect(lambda _, path=filepath: self.remove_file(path))

            del_widget = QWidget()
            del_widget.setStyleSheet("background: transparent;")
            del_layout = QHBoxLayout(del_widget)
            del_layout.setContentsMargins(0, 0, 0, 0)
            del_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            del_layout.addWidget(btn_del)

            self.table_pages.setItem(row, 0, item_page)
            self.table_pages.setItem(row, 1, item_name)
            self.table_pages.setCellWidget(row, 2, del_widget)

    def remove_file(self, filepath: str):
        if filepath not in self.selected_files:
            return
        fname = os.path.basename(filepath)
        reply = QMessageBox.question(
            self,
            "تایید حذف صفحه مدرک",
            f"آیا از حذف صفحه «{fname}» از این مدرک اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        orig_idx = self.selected_files.index(filepath)
        self.selected_files.remove(filepath)
        self.refresh_pages_table()

        def undo_restore(items):
            if not items:
                return
            idx, path = items[0]
            if path not in self.selected_files:
                insert_pos = min(idx, len(self.selected_files))
                self.selected_files.insert(insert_pos, path)
                self.refresh_pages_table()

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[(orig_idx, filepath)],
            on_commit=lambda _items: None,
            on_undo=undo_restore,
            item_label=f"صفحه «{fname}»",
            duration_seconds=5,
        )

    def save(self):
        if hasattr(self, "undo_banner") and self.undo_banner.timer.isActive():
            self.undo_banner.commit_now()
        title = self.txt_title.text().strip()
        if not title:
            QMessageBox.warning(self, "خطا", "لطفاً عنوان مدرک یا آزمایش را وارد کنید.")
            return

        if not self.selected_files:
            QMessageBox.warning(self, "خطا", "لطفاً حداقل یک عکس یا صفحه برای مدرک پزشکی انتخاب کنید.")
            return

        try:
            notes = self.txt_notes.toPlainText().strip()
            MemberService.add_medical_document(self.member_id, title, self.selected_files, notes)
            QMessageBox.information(self, "موفقیت", f"مدرک پزشکی '{title}' با {len(self.selected_files)} صفحه با موفقیت ثبت شد.")
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطا در ثبت مدرک: {str(e)}")


def _to_fa_digits(value: int | str) -> str:
    return str(value).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


class _FlowLayout(QLayout):
    """RTL-aware wrapping flow layout so multi-select check-chips wrap cleanly on narrower widths."""

    def __init__(self, parent=None, h_spacing: int = 6, v_spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        sz = QSize()
        for item in self._items:
            sz = sz.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        sz += QSize(m.left() + m.right(), m.top() + m.bottom())
        return sz

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        parent_w = eff.width()
        if parent_w <= 0:
            parent_w = 600

        # Group items into wrapped rows first so RTL lays each row from right to left
        rows = []
        cur_row = []
        cur_w = 0
        line_h = 0
        for item in self._items:
            sz = item.sizeHint()
            next_w = sz.width() if not cur_row else cur_w + self._h_space + sz.width()
            if cur_row and next_w > parent_w:
                rows.append((cur_row, line_h))
                cur_row = [(item, sz)]
                cur_w = sz.width()
                line_h = sz.height()
            else:
                cur_row.append((item, sz))
                cur_w = next_w
                line_h = max(line_h, sz.height())
        if cur_row:
            rows.append((cur_row, line_h))

        y = eff.y()
        is_rtl = True
        pw = self.parentWidget()
        if pw is not None:
            is_rtl = pw.layoutDirection() == Qt.LayoutDirection.RightToLeft

        for row_items, rh in rows:
            if not test_only:
                if is_rtl:
                    x = eff.right() + 1
                    for item, sz in row_items:
                        x -= sz.width()
                        item.setGeometry(QRect(QPoint(x, y + (rh - sz.height()) // 2), sz))
                        x -= self._h_space
                else:
                    x = eff.x()
                    for item, sz in row_items:
                        item.setGeometry(QRect(QPoint(x, y + (rh - sz.height()) // 2), sz))
                        x += sz.width() + self._h_space
            y += rh + self._v_space

        total_h = (y - self._v_space - eff.y()) if rows else 0
        return total_h + m.top() + m.bottom()


class _MedicalConditionChip(QPushButton):
    """Compact 2x6 catalog condition chip with @2x vector icon and live sub-selection summary."""

    def __init__(self, cond_spec: dict, parent=None):
        super().__init__(parent)
        self.cond_spec = cond_spec
        self.cond_id = cond_spec["id"]
        self._severity = "none"
        self.setCheckable(True)
        self.setFixedHeight(48)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setObjectName(f"medChip_{self.cond_id}")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(7)

        self.icon_box = QLabel(self)
        self.icon_box.setFixedSize(24, 24)
        self.icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_box.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        text_wrap = QWidget(self)
        text_wrap.setStyleSheet("background: transparent; border: none;")
        text_wrap.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        tw_lay = QVBoxLayout(text_wrap)
        tw_lay.setContentsMargins(0, 0, 0, 0)
        tw_lay.setSpacing(1)
        tw_lay.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        self.lbl_title = QLabel(cond_spec["short"], text_wrap)
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.lbl_sub = QLabel("", text_wrap)
        self.lbl_sub.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_sub.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.lbl_sub.setVisible(False)

        tw_lay.addWidget(self.lbl_title)
        tw_lay.addWidget(self.lbl_sub)

        lay.addWidget(self.icon_box, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(text_wrap, 1, Qt.AlignmentFlag.AlignVCenter)

    def apply_visual(self, pal, severity: str, sub_summary: str):
        is_dark = bool(getattr(pal, "is_dark", True))
        self._severity = severity
        icon_key = self.cond_spec.get("icon", "heart")

        if severity == "crit":
            bg = _hex_to_rgba("#EF4444", 0.16) if is_dark else "#FEF2F2"
            bd = "#EF4444" if is_dark else "#DC2626"
            fg = "#FCA5A5" if is_dark else "#B91C1C"
            ico_bg = _hex_to_rgba("#EF4444", 0.24) if is_dark else "#FEE2E2"
            ico_fg = "#FCA5A5" if is_dark else "#DC2626"
            sub_fg = "#F87171" if is_dark else "#DC2626"
            self.setStyleSheet(
                f"QPushButton#medChip_{self.cond_id} {{ "
                f"background-color: {bg}; border: 1.5px solid {bd}; border-radius: 10px; }}"
            )
            self.lbl_title.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: bold; background: transparent; border: none;")
        elif severity == "warn":
            bg = _hex_to_rgba("#F59E0B", 0.14) if is_dark else "#FFFBEB"
            bd = "#F59E0B" if is_dark else "#D97706"
            fg = "#FCD34D" if is_dark else "#B45309"
            ico_bg = _hex_to_rgba("#F59E0B", 0.22) if is_dark else "#FEF3C7"
            ico_fg = "#FCD34D" if is_dark else "#D97706"
            sub_fg = "#FBBF24" if is_dark else "#D97706"
            self.setStyleSheet(
                f"QPushButton#medChip_{self.cond_id} {{ "
                f"background-color: {bg}; border: 1.5px solid {bd}; border-radius: 10px; }}"
            )
            self.lbl_title.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: bold; background: transparent; border: none;")
        else:
            ico_bg = _hex_to_rgba(pal.text_secondary, 0.14) if is_dark else "#E2E8F0"
            ico_fg = pal.text_secondary
            sub_fg = pal.text_secondary
            self.setStyleSheet(
                f"QPushButton#medChip_{self.cond_id} {{ "
                f"background-color: {pal.bg_surface}; border: 1px solid {pal.border}; border-radius: 10px; }} "
                f"QPushButton#medChip_{self.cond_id}:hover {{ "
                f"background-color: {pal.bg_card}; border: 1px solid {pal.text_secondary}; }}"
            )
            self.lbl_title.setStyleSheet(f"color: {pal.text_primary}; font-size: 12px; font-weight: 500; background: transparent; border: none;")

        self.icon_box.setStyleSheet(f"background-color: {ico_bg}; border-radius: 7px; border: none;")
        self.icon_box.setPixmap(_render_vector_pixmap(icon_key, ico_fg, 14))

        if severity != "none" and sub_summary:
            self.lbl_sub.setText(sub_summary)
            self.lbl_sub.setStyleSheet(f"color: {sub_fg}; font-size: 10px; font-weight: bold; background: transparent; border: none;")
            self.lbl_sub.setVisible(True)
        else:
            self.lbl_sub.setVisible(False)


class _AnimatedMedicalDrawer(QFrame):
    """Compact single-column animated drawer (Solution 1: zero single/multi text badges)."""

    EXPAND_DURATION_MS = 600
    COLLAPSE_DURATION_MS = 450

    state_changed = pyqtSignal(str)
    remove_requested = pyqtSignal(str)

    def __init__(self, cond_spec: dict, initial_entry: dict, parent=None):
        super().__init__(parent)
        self.cond_spec = cond_spec
        self.cond_id = cond_spec["id"]
        self.is_multi = bool(cond_spec.get("multi", False))
        self._selected_subs: list[str] = list(initial_entry.get("subs") or [])
        self._anim_group: QParallelAnimationGroup | None = None
        self._is_collapsing = False
        self._syncing_note = False
        self._option_buttons: dict[str, QPushButton] = {}
        self._opt_meta: dict[str, dict] = {o["id"]: o for o in cond_spec["options"]}

        self.setObjectName(f"medDrawer_{self.cond_id}")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 12, 10)
        outer.setSpacing(8)

        # Row 1: Fixed 136px Title + Sub-Options (Segmented or Check-Chips) + Remove
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(12)

        self.title_col = QWidget(self)
        self.title_col.setFixedWidth(136)
        self.title_col.setStyleSheet("background: transparent; border: none;")
        tc_lay = QHBoxLayout(self.title_col)
        tc_lay.setContentsMargins(0, 0, 0, 0)
        tc_lay.setSpacing(7)

        self.icon_box = QLabel(self.title_col)
        self.icon_box.setFixedSize(24, 24)
        self.icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_title = QLabel(cond_spec["title"], self.title_col)
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        tc_lay.addWidget(self.icon_box, 0, Qt.AlignmentFlag.AlignVCenter)
        tc_lay.addWidget(self.lbl_title, 0, Qt.AlignmentFlag.AlignVCenter)
        tc_lay.addStretch(1)

        top_row.addWidget(self.title_col, 0, Qt.AlignmentFlag.AlignVCenter)

        if not self.is_multi:
            # Single-select Segmented Control
            seg_outer = QWidget(self)
            seg_outer.setStyleSheet("background: transparent; border: none;")
            seg_outer_lay = QHBoxLayout(seg_outer)
            seg_outer_lay.setContentsMargins(0, 0, 0, 0)
            seg_outer_lay.setSpacing(0)

            self.seg_frame = QFrame(seg_outer)
            self.seg_frame.setObjectName(f"medSeg_{self.cond_id}")
            seg_lay = QHBoxLayout(self.seg_frame)
            seg_lay.setContentsMargins(2, 2, 2, 2)
            seg_lay.setSpacing(2)
            for opt in cond_spec["options"]:
                btn = QPushButton(opt["label"], self.seg_frame)
                btn.setCheckable(True)
                btn.setFixedHeight(28)
                btn.setIconSize(QSize(12, 12))
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setChecked(opt["id"] in self._selected_subs)
                btn.clicked.connect(lambda _chk=False, oid=opt["id"]: self._on_option_clicked(oid))
                seg_lay.addWidget(btn)
                self._option_buttons[opt["id"]] = btn
            seg_outer_lay.addWidget(self.seg_frame, 0, Qt.AlignmentFlag.AlignVCenter)
            seg_outer_lay.addStretch(1)
            top_row.addWidget(seg_outer, 1, Qt.AlignmentFlag.AlignVCenter)
        else:
            # Multi-select independent Check-Chips with wrapping FlowLayout
            self.chips_wrap = QWidget(self)
            self.chips_wrap.setStyleSheet("background: transparent; border: none;")
            flow = _FlowLayout(self.chips_wrap, h_spacing=6, v_spacing=6)
            for opt in cond_spec["options"]:
                btn = QPushButton(opt["label"], self.chips_wrap)
                btn.setCheckable(True)
                btn.setFixedHeight(30)
                btn.setIconSize(QSize(14, 14))
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setChecked(opt["id"] in self._selected_subs)
                btn.clicked.connect(lambda _chk=False, oid=opt["id"]: self._on_option_clicked(oid))
                flow.addWidget(btn)
                self._option_buttons[opt["id"]] = btn
            top_row.addWidget(self.chips_wrap, 1, Qt.AlignmentFlag.AlignVCenter)

        self.btn_remove = QPushButton("حذف", self)
        self.btn_remove.setFixedHeight(28)
        self.btn_remove.setFixedWidth(56)
        self.btn_remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove.clicked.connect(lambda: self.remove_requested.emit(self.cond_id))
        top_row.addWidget(self.btn_remove, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(top_row)

        # Row 2: Exact 136px aligned label + single-line RTL QLineEdit
        note_row = QHBoxLayout()
        note_row.setContentsMargins(0, 0, 0, 0)
        note_row.setSpacing(12)

        self.lbl_note = QLabel("توضیح کوتاه:", self)
        self.lbl_note.setFixedWidth(136)
        self.lbl_note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)

        self.txt_note = QLineEdit(self)
        self.txt_note.setFixedHeight(30)
        self.txt_note.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.txt_note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        self.txt_note.setPlaceholderText(cond_spec.get("note_placeholder", ""))
        self.txt_note.setText(str(initial_entry.get("note") or ""))
        self.txt_note.textChanged.connect(self._on_note_text_changed)

        note_row.addWidget(self.lbl_note, 0, Qt.AlignmentFlag.AlignVCenter)
        note_row.addWidget(self.txt_note, 1, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(note_row)

        self.apply_theme(ThemeManager.get_current_palette())

    def get_entry(self) -> dict:
        ordered = [o["id"] for o in self.cond_spec["options"] if o["id"] in self._selected_subs]
        if not self.is_multi:
            ordered = ordered[:1]
        return {"subs": ordered, "note": self.txt_note.text().strip()}

    def set_entry(self, entry: dict):
        self._selected_subs = list(entry.get("subs") or [])
        if not self.is_multi:
            self._selected_subs = self._selected_subs[:1]
        for oid, btn in self._option_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(oid in self._selected_subs)
            btn.blockSignals(False)
        self._syncing_note = True
        try:
            new_note = str(entry.get("note") or "")
            if self.txt_note.text() != new_note:
                self.txt_note.setText(new_note)
        finally:
            self._syncing_note = False
        self.apply_theme(ThemeManager.get_current_palette())

    def _on_option_clicked(self, opt_id: str):
        if not self.is_multi:
            self._selected_subs = [opt_id]
            for oid, btn in self._option_buttons.items():
                btn.blockSignals(True)
                btn.setChecked(oid == opt_id)
                btn.blockSignals(False)
        else:
            btn = self._option_buttons.get(opt_id)
            if btn and btn.isChecked():
                if opt_id not in self._selected_subs:
                    self._selected_subs.append(opt_id)
            else:
                self._selected_subs = [s for s in self._selected_subs if s != opt_id]
        self.apply_theme(ThemeManager.get_current_palette())
        self.state_changed.emit(self.cond_id)

    def _on_note_text_changed(self, _text: str):
        if not self._syncing_note:
            self.state_changed.emit(self.cond_id)

    def apply_theme(self, pal):
        is_dark = bool(getattr(pal, "is_dark", True))
        sev = get_condition_severity(self.cond_id, self.get_entry())
        if sev == "crit":
            bg = _hex_to_rgba("#EF4444", 0.08) if is_dark else "#FEF2F2"
            bd = _hex_to_rgba("#EF4444", 0.42) if is_dark else "#FECACA"
            accent = "#EF4444" if is_dark else "#DC2626"
            title_fg = "#FCA5A5" if is_dark else "#B91C1C"
            ico_bg = _hex_to_rgba("#EF4444", 0.22) if is_dark else "#FEE2E2"
        else:
            bg = _hex_to_rgba("#F59E0B", 0.07) if is_dark else "#FFFBEB"
            bd = _hex_to_rgba("#F59E0B", 0.40) if is_dark else "#FDE68A"
            accent = "#F59E0B" if is_dark else "#D97706"
            title_fg = "#FCD34D" if is_dark else "#B45309"
            ico_bg = _hex_to_rgba("#F59E0B", 0.20) if is_dark else "#FEF3C7"

        self.setStyleSheet(
            f"QFrame#medDrawer_{self.cond_id} {{ "
            f"background-color: {bg}; border: 1px solid {bd}; "
            f"border-right: 4px solid {accent}; border-radius: 10px; }}"
        )
        self.icon_box.setStyleSheet(f"background-color: {ico_bg}; border-radius: 7px; border: none;")
        self.icon_box.setPixmap(_render_vector_pixmap(self.cond_spec.get("icon", "heart"), accent, 14))
        self.lbl_title.setStyleSheet(
            f"color: {title_fg}; font-size: 13px; font-weight: bold; background: transparent; border: none;"
        )
        self.lbl_note.setStyleSheet(
            f"color: {pal.text_secondary}; font-size: 12px; background: transparent; border: none;"
        )
        self.txt_note.setStyleSheet(
            f"QLineEdit {{ background-color: {pal.bg_base}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; border-radius: 8px; padding: 0px 10px; font-size: 12px; }} "
            f"QLineEdit:focus {{ border: 1px solid {accent}; }}"
        )
        self.btn_remove.setStyleSheet(
            f"QPushButton {{ background-color: {pal.bg_surface}; color: {pal.text_secondary}; "
            f"border: 1px solid {pal.border}; border-radius: 7px; font-size: 11px; font-weight: bold; padding: 0px 8px; }} "
            f"QPushButton:hover {{ color: #FFFFFF; background-color: #DC2626; border: 1px solid #DC2626; }}"
        )

        if not self.is_multi and hasattr(self, "seg_frame"):
            seg_bg = pal.bg_base if is_dark else "#FFFFFF"
            self.seg_frame.setStyleSheet(
                f"QFrame#medSeg_{self.cond_id} {{ "
                f"background-color: {seg_bg}; border: 1px solid {pal.border}; border-radius: 9px; }}"
            )
            for oid, btn in self._option_buttons.items():
                opt = self._opt_meta[oid]
                active = oid in self._selected_subs
                is_crit = opt.get("severity") == "crit"
                a_hex = ("#EF4444" if is_dark else "#DC2626") if is_crit else ("#F59E0B" if is_dark else "#D97706")
                if active:
                    a_bg = _hex_to_rgba(a_hex, 0.20 if is_dark else 0.14)
                    a_fg = ("#FCA5A5" if is_dark else "#B91C1C") if is_crit else ("#FCD34D" if is_dark else "#B45309")
                    btn.setIcon(QIcon(_render_radio_dot_pixmap(True, a_hex, pal.text_secondary, 12)))
                    btn.setStyleSheet(
                        f"QPushButton {{ background-color: {a_bg}; color: {a_fg}; "
                        f"border: 1px solid {a_hex}; border-radius: 7px; padding: 0px 11px; "
                        f"font-size: 12px; font-weight: bold; }}"
                    )
                else:
                    btn.setIcon(QIcon(_render_radio_dot_pixmap(False, a_hex, pal.text_secondary, 12)))
                    btn.setStyleSheet(
                        f"QPushButton {{ background: transparent; color: {pal.text_secondary}; "
                        f"border: 1px solid transparent; border-radius: 7px; padding: 0px 11px; "
                        f"font-size: 12px; font-weight: 500; }} "
                        f"QPushButton:hover {{ color: {pal.text_primary}; background-color: {pal.bg_surface}; }}"
                    )
        else:
            chip_idle_bg = pal.bg_base if is_dark else "#FFFFFF"
            for oid, btn in self._option_buttons.items():
                opt = self._opt_meta[oid]
                active = oid in self._selected_subs
                is_crit = opt.get("severity") == "crit"
                a_hex = ("#EF4444" if is_dark else "#DC2626") if is_crit else ("#F59E0B" if is_dark else "#D97706")
                if active:
                    a_bg = _hex_to_rgba(a_hex, 0.18 if is_dark else 0.12)
                    a_fg = ("#FCA5A5" if is_dark else "#B91C1C") if is_crit else ("#FCD34D" if is_dark else "#B45309")
                    btn.setIcon(QIcon(_render_checkbox_pixmap(True, a_hex, pal.text_secondary, 14)))
                    btn.setStyleSheet(
                        f"QPushButton {{ background-color: {a_bg}; color: {a_fg}; "
                        f"border: 1px solid {a_hex}; border-radius: 8px; padding: 0px 10px; "
                        f"font-size: 12px; font-weight: bold; }}"
                    )
                else:
                    btn.setIcon(QIcon(_render_checkbox_pixmap(False, a_hex, pal.text_secondary, 14)))
                    btn.setStyleSheet(
                        f"QPushButton {{ background-color: {chip_idle_bg}; color: {pal.text_secondary}; "
                        f"border: 1px solid {pal.border}; border-radius: 8px; padding: 0px 10px; "
                        f"font-size: 12px; font-weight: 500; }} "
                        f"QPushButton:hover {{ color: {pal.text_primary}; border: 1px solid {pal.text_secondary}; }}"
                    )

    def _measure_target_height(self) -> int:
        pw = self.parentWidget()
        ref_w = pw.width() if (pw is not None and pw.width() > 200) else 920
        lay = self.layout()
        if lay is not None:
            lay.activate()
            if lay.hasHeightForWidth():
                h = lay.totalHeightForWidth(ref_w)
                if h > 0:
                    return h + 4
        return max(88, self.sizeHint().height())

    def _stop_anim(self):
        if self._anim_group is not None:
            try:
                self._anim_group.stop()
            except RuntimeError:
                pass
            self._anim_group = None

    def expand_animated(self, animate: bool = True):
        self._stop_anim()
        self._is_collapsing = False
        self.show()

        if not animate:
            self.setMaximumHeight(16777215)
            self.setGraphicsEffect(None)
            return

        target_h = self._measure_target_height()
        cur_max = self.maximumHeight()
        start_h = max(0, self.height()) if cur_max < 16777215 else 0
        eff = self.graphicsEffect()
        if not isinstance(eff, QGraphicsOpacityEffect):
            eff = QGraphicsOpacityEffect(self)
            self.setGraphicsEffect(eff)
        start_op = eff.opacity() if start_h > 0 else 0.0

        self.setMaximumHeight(start_h)
        eff.setOpacity(start_op)

        anim_h = QPropertyAnimation(self, b"maximumHeight", self)
        anim_h.setDuration(self.EXPAND_DURATION_MS)
        anim_h.setStartValue(start_h)
        anim_h.setEndValue(target_h)
        anim_h.setEasingCurve(QEasingCurve.Type.OutCubic)

        anim_op = QPropertyAnimation(eff, b"opacity", self)
        anim_op.setDuration(self.EXPAND_DURATION_MS)
        anim_op.setStartValue(start_op)
        anim_op.setEndValue(1.0)
        anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)

        grp = QParallelAnimationGroup(self)
        grp.addAnimation(anim_h)
        grp.addAnimation(anim_op)
        self._anim_group = grp

        def _on_done():
            if self._anim_group is grp and not self._is_collapsing:
                try:
                    self.setMaximumHeight(16777215)
                    self.setGraphicsEffect(None)
                except RuntimeError:
                    pass
                self._anim_group = None

        grp.finished.connect(_on_done)
        grp.start()

    def collapse_animated(self, on_finished=None, animate: bool = True):
        self._stop_anim()
        self._is_collapsing = True

        if not animate:
            if callable(on_finished):
                on_finished()
            self.hide()
            self.deleteLater()
            return

        cur_h = max(1, self.height() if self.height() > 0 else self._measure_target_height())
        eff = self.graphicsEffect()
        if not isinstance(eff, QGraphicsOpacityEffect):
            eff = QGraphicsOpacityEffect(self)
            self.setGraphicsEffect(eff)
        start_op = eff.opacity() if eff.opacity() > 0 else 1.0

        self.setMaximumHeight(cur_h)
        eff.setOpacity(start_op)

        anim_h = QPropertyAnimation(self, b"maximumHeight", self)
        anim_h.setDuration(self.COLLAPSE_DURATION_MS)
        anim_h.setStartValue(cur_h)
        anim_h.setEndValue(0)
        anim_h.setEasingCurve(QEasingCurve.Type.InCubic)

        anim_op = QPropertyAnimation(eff, b"opacity", self)
        anim_op.setDuration(self.COLLAPSE_DURATION_MS)
        anim_op.setStartValue(start_op)
        anim_op.setEndValue(0.0)
        anim_op.setEasingCurve(QEasingCurve.Type.InCubic)

        grp = QParallelAnimationGroup(self)
        grp.addAnimation(anim_h)
        grp.addAnimation(anim_op)
        self._anim_group = grp

        def _on_done():
            if self._anim_group is grp and self._is_collapsing:
                self._anim_group = None
                try:
                    if callable(on_finished):
                        on_finished()
                    self.hide()
                    self.deleteLater()
                except RuntimeError:
                    pass

        grp.finished.connect(_on_done)
        grp.start()


class _ConditionNoteProxy(QTextEdit):
    """Hidden QTextEdit adapter preserving legacy `txt_allergy` / `txt_medication_restriction` API."""

    def __init__(self, cond_id: str, owner_view, parent=None):
        super().__init__(parent)
        self._cond_id = cond_id
        self._owner = owner_view
        self.setFixedHeight(30)
        self.setVisible(False)
        self.textChanged.connect(self._on_proxy_changed)

    def _on_proxy_changed(self):
        if self._owner is not None:
            self._owner._on_note_proxy_changed(self._cond_id, self.toPlainText())


class HealthRecordView(QWidget):
    """Redesigned medical history, joint injury anatomy cards, and documents view."""

    _JOINT_SPECS = (
        ("knee", "زانو و لگن", "bHip-and-Knee.png", "مثلاً: درد یا کشیدگی زانو", "amber_or_red", "red"),
        ("back", "کمر و ستون فقرات", "bLumbar-Thoracic.png", "مثلاً: دیسک کمر یا کمردرد مزمن", "amber", "amber"),
        ("shoulder", "شانه و کتف", "bShoulder.png", "بدون سابقه آسیب‌دیدگی یا درد", "red", "red"),
        ("wrist", "مچ دست و آرنج", "bElbow-and-Hand.png", "بدون سابقه آسیب‌دیدگی یا محدودیت حرکتی", "red", "red"),
    )

    def __init__(self, member_id: int, parent=None):
        super().__init__(parent)
        self.member_id = member_id
        self.saved_data = {}
        self._member_name = ""
        self._docs_cache = []
        self._hidden_doc_ids = set()
        self._theme_connected = False
        self._medical_state: dict[str, dict] = {}
        self._condition_chips: dict[str, _MedicalConditionChip] = {}
        self._drawers: dict[str, _AnimatedMedicalDrawer] = {}
        self._syncing_medical_ui = False
        self._suppress_drawer_anim = False
        self._hidden_allergy_stub = QFrame(self)
        self._hidden_allergy_stub.setVisible(False)
        self._hidden_medication_stub = QFrame(self)
        self._hidden_medication_stub.setVisible(False)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        try:
            member = MemberService.get_member_by_id(self.member_id)
            if member and getattr(member, "full_name", None):
                self._member_name = member.full_name
        except Exception:
            pass

        from nemov.services.draft_service import DebouncedDraftBinder
        self._draft_binder = DebouncedDraftBinder(
            parent=self,
            section="health_record",
            section_title="پرونده سلامت و پزشکی",
            get_payload_fn=self._get_current_form_data,
            is_dirty_fn=self.has_unfinished_work,
            get_meta_fn=self._get_draft_meta,
            draft_id=f"health_record_m{member_id}",
            debounce_ms=3000,
        )
        self.init_ui()
        self._draft_binder.banner_state_changed.connect(self._sync_draft_banner)
        self.apply_theme()
        self._connect_theme_signal()
        self.load_data()
        self.load_documents()

    def _connect_theme_signal(self):
        if not self._theme_connected:
            try:
                ThemeManager.theme_changed.connect(self._on_theme_changed)
                self._theme_connected = True
            except Exception:
                pass

    def _disconnect_theme_signal(self):
        if self._theme_connected:
            try:
                ThemeManager.theme_changed.disconnect(self._on_theme_changed)
            except (TypeError, RuntimeError):
                pass
            self._theme_connected = False

    @property
    def box_allergy(self) -> QFrame:
        return self._drawers.get("allergy", self._hidden_allergy_stub)

    @property
    def box_medication(self) -> QFrame:
        return self._drawers.get("medication", self._hidden_medication_stub)

    def closeEvent(self, event):
        self._disconnect_theme_signal()
        for drw in list(self._drawers.values()):
            try:
                drw._stop_anim()
            except RuntimeError:
                pass
        super().closeEvent(event)

    def _on_theme_changed(self, _theme_key: str):
        try:
            self.apply_theme()
            self._update_risk_summary()
            self._render_documents_list()
        except RuntimeError:
            self._disconnect_theme_signal()

    def _make_toggle_chip(self, label_text: str, tone: str) -> QPushButton:
        btn = QPushButton(label_text)
        btn.setCheckable(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setMinimumHeight(36)
        btn.setIconSize(QSize(15, 15))
        btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        btn.setProperty("chip_tone", tone)
        btn.setProperty("chip_base_label", label_text)
        return btn

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        self.container = QWidget()
        self.container.setObjectName("hrContainer")
        layout = QVBoxLayout(self.container)
        layout.setSpacing(10)
        layout.setContentsMargins(14, 10, 14, 12)

        self.draft_banner = DraftBanner(self)
        self.draft_banner.discard_clicked.connect(self.revert_changes)
        self.draft_banner.dismiss_clicked.connect(self._draft_binder.dismiss_banner)
        layout.addWidget(self.draft_banner)

        # --------------------------------------------------------------
        # Top Live Risk Summary Bar
        # --------------------------------------------------------------
        self.risk_bar = QFrame()
        self.risk_bar.setObjectName("hrRiskBar")
        risk_lay = QHBoxLayout(self.risk_bar)
        risk_lay.setContentsMargins(14, 8, 14, 8)
        risk_lay.setSpacing(10)

        self.lbl_risk_icon = QLabel()
        self.lbl_risk_icon.setFixedSize(26, 26)
        self.lbl_risk_icon.setStyleSheet("background: transparent; border: none;")

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        header_name = f" – {self._member_name}" if self._member_name else ""
        self.lbl_risk_title = QLabel(f"پرونده سلامت و آسیب‌دیدگی{header_name}")
        self.lbl_risk_subtitle = QLabel("قبل از طراحی برنامه تمرینی یا تغذیه، موارد هشداردار پایین را بررسی کنید.")

        self.lbl_med_alerts_badge = QLabel("۰ هشدار پزشکی")
        self.lbl_med_alerts_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_med_alerts_badge.setFixedHeight(24)

        self.lbl_joint_alerts_badge = QLabel("۰ آسیب مفصلی")
        self.lbl_joint_alerts_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_joint_alerts_badge.setFixedHeight(24)

        title_row.addWidget(self.lbl_risk_title)
        title_row.addWidget(self.lbl_med_alerts_badge)
        title_row.addWidget(self.lbl_joint_alerts_badge)
        title_row.addStretch()

        title_col.addLayout(title_row)
        title_col.addWidget(self.lbl_risk_subtitle)

        self.btn_reset = QPushButton("بازنشانی")
        self.btn_reset.setObjectName("secondary_button")
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.setFixedHeight(36)
        self.btn_reset.setMinimumWidth(90)
        self.btn_reset.setEnabled(False)
        self.btn_reset.clicked.connect(self.revert_changes)

        self.btn_save = QPushButton("ذخیره پرونده سلامت")
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.setFixedHeight(36)
        self.btn_save.setMinimumWidth(155)
        self.btn_save.setIconSize(QSize(16, 16))
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self.save_data)

        risk_lay.addWidget(self.lbl_risk_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        risk_lay.addLayout(title_col, 1)
        risk_lay.addWidget(self.btn_reset, 0, Qt.AlignmentFlag.AlignVCenter)
        risk_lay.addWidget(self.btn_save, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.risk_bar)

        # --------------------------------------------------------------
        # Card 1: Medical Conditions & Toggle Chips
        # --------------------------------------------------------------
        self.card_medical = QFrame()
        self.card_medical.setObjectName("hrSectionCard")
        med_lay = QVBoxLayout(self.card_medical)
        med_lay.setContentsMargins(14, 10, 14, 10)
        med_lay.setSpacing(8)

        med_hdr = QHBoxLayout()
        med_hdr.setSpacing(8)
        self.lbl_med_icon = QLabel()
        self.lbl_med_icon.setFixedSize(20, 20)
        self.lbl_med_icon.setStyleSheet("background: transparent; border: none;")
        self.lbl_med_title = QLabel("۱. بیماری‌های زمینه‌ای و شرایط پزشکی")
        self.lbl_med_hint = QLabel("با انتخاب هر مورد، پنل جزئیات آن با انیمیشن نرم باز می‌شود")
        med_hdr.addWidget(self.lbl_med_icon)
        med_hdr.addWidget(self.lbl_med_title)
        med_hdr.addStretch()
        med_hdr.addWidget(self.lbl_med_hint)
        med_lay.addLayout(med_hdr)

        # 2×6 Smart Condition Chips Grid
        chips_grid = QGridLayout()
        chips_grid.setContentsMargins(0, 0, 0, 0)
        chips_grid.setSpacing(8)
        for col in range(6):
            chips_grid.setColumnStretch(col, 1)

        for idx, cond in enumerate(MEDICAL_CONDITION_CATALOG):
            chip = _MedicalConditionChip(cond, self.card_medical)
            self._condition_chips[cond["id"]] = chip
            chips_grid.addWidget(chip, idx // 6, idx % 6)
        med_lay.addLayout(chips_grid)

        # Backward-compatible aliases for legacy callers & tests
        self.chk_hypertension = self.cb_hypertension = self._condition_chips["bp"]
        self.chk_diabetes = self.cb_diabetes = self._condition_chips["diabetes"]
        self.chk_heart = self.cb_heart = self._condition_chips["heart"]
        self.chk_allergy = self.cb_allergy = self._condition_chips["allergy"]
        self.chk_medication = self.cb_medication_restriction = self._condition_chips["medication"]

        # Single-column animated drawers container (hidden when 0 drawers open)
        self.medical_drawers_widget = QWidget(self.card_medical)
        self.medical_drawers_widget.setStyleSheet("background: transparent; border: none;")
        self.medical_drawers_layout = QVBoxLayout(self.medical_drawers_widget)
        self.medical_drawers_layout.setContentsMargins(0, 0, 0, 0)
        self.medical_drawers_layout.setSpacing(8)
        self.medical_drawers_widget.setVisible(False)
        self.details_row_widget = self.medical_drawers_widget
        med_lay.addWidget(self.medical_drawers_widget)

        # Hidden backward-compatible proxies for legacy txt_allergy / txt_medication_restriction API
        self.txt_allergy = _ConditionNoteProxy("allergy", self, self)
        self.txt_medication_restriction = _ConditionNoteProxy("medication", self, self)

        self.box_other_med = QFrame()
        self.box_other_med.setFixedHeight(36)
        bo_lay = QHBoxLayout(self.box_other_med)
        bo_lay.setContentsMargins(12, 2, 12, 2)
        bo_lay.setSpacing(8)
        self.lbl_other_med_title = QLabel("سایر موارد پزشکی:")
        self.lbl_other_med_title.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self.txt_other_med = QTextEdit()
        self.txt_other_med.setPlaceholderText("ندارد")
        self.txt_other_med.setFixedHeight(28)
        self.txt_other_med.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bo_lay.addWidget(self.lbl_other_med_title, 0, Qt.AlignmentFlag.AlignVCenter)
        bo_lay.addWidget(self.txt_other_med, 1, Qt.AlignmentFlag.AlignVCenter)
        med_lay.addWidget(self.box_other_med)
        layout.addWidget(self.card_medical)

        # --------------------------------------------------------------
        # Card 2: Joint & Skeletal Injuries with Anatomy Thumbnails
        # --------------------------------------------------------------
        self.card_injuries = QFrame()
        self.card_injuries.setObjectName("hrSectionCard")
        inj_lay = QVBoxLayout(self.card_injuries)
        inj_lay.setContentsMargins(14, 10, 14, 10)
        inj_lay.setSpacing(8)

        self.lbl_inj_title = QLabel("۲. آسیب‌دیدگی‌های مفصلی و اسکلتی")
        inj_lay.addWidget(self.lbl_inj_title)

        inj_grid = QGridLayout()
        inj_grid.setSpacing(8)

        self._joint_cards = {}
        self._joint_thumbs = {}
        self._joint_badges = {}
        self._joint_titles = {}
        self._joint_inputs = {}

        for idx, (key, title_fa, img_name, placeholder, _unused, tone) in enumerate(self._JOINT_SPECS):
            card = QFrame()
            c_lay = QHBoxLayout(card)
            c_lay.setContentsMargins(10, 6, 10, 6)
            c_lay.setSpacing(10)

            lbl_thumb = QLabel()
            lbl_thumb.setFixedSize(48, 48)
            lbl_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_thumb.setStyleSheet("background: transparent; border: none;")

            right_col = QVBoxLayout()
            right_col.setSpacing(4)
            top_row = QHBoxLayout()
            top_row.setSpacing(6)
            lbl_jt = QLabel(title_fa)
            lbl_badge = QLabel("سالم")
            lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_badge.setMinimumWidth(62)
            lbl_badge.setFixedHeight(22)
            top_row.addWidget(lbl_jt)
            top_row.addStretch()
            top_row.addWidget(lbl_badge)

            txt = QTextEdit()
            txt.setPlaceholderText(placeholder)
            txt.setFixedHeight(34)
            txt.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            right_col.addLayout(top_row)
            right_col.addWidget(txt)

            c_lay.addWidget(lbl_thumb)
            c_lay.addLayout(right_col, 1)

            inj_grid.addWidget(card, idx // 2, idx % 2)
            self._joint_cards[key] = card
            self._joint_thumbs[key] = (lbl_thumb, img_name, tone)
            self._joint_badges[key] = lbl_badge
            self._joint_titles[key] = lbl_jt
            self._joint_inputs[key] = txt

        self.txt_knee = self._joint_inputs["knee"]
        self.txt_back = self._joint_inputs["back"]
        self.txt_shoulder = self._joint_inputs["shoulder"]
        self.txt_wrist = self._joint_inputs["wrist"]

        inj_lay.addLayout(inj_grid)

        self.box_other_inj = QFrame()
        self.box_other_inj.setFixedHeight(36)
        oi_lay = QHBoxLayout(self.box_other_inj)
        oi_lay.setContentsMargins(12, 2, 12, 2)
        oi_lay.setSpacing(8)
        self.lbl_other_inj_title = QLabel("سایر آسیب‌دیدگی‌ها:")
        self.lbl_other_inj_title.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self.txt_other_injuries = QTextEdit()
        self.txt_other_injuries.setPlaceholderText("مثال: آسیب مچ پا یا سابقه جراحی قبلی")
        self.txt_other_injuries.setFixedHeight(28)
        self.txt_other_injuries.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        oi_lay.addWidget(self.lbl_other_inj_title, 0, Qt.AlignmentFlag.AlignVCenter)
        oi_lay.addWidget(self.txt_other_injuries, 1, Qt.AlignmentFlag.AlignVCenter)
        inj_lay.addWidget(self.box_other_inj)
        layout.addWidget(self.card_injuries)

        # --------------------------------------------------------------
        # Cards 3 & 4: Side-by-side Limitations/Notes & Documents Gallery
        # --------------------------------------------------------------
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(12)

        # Card 3: Limitations & Trainer Notes
        self.card_notes = QFrame()
        self.card_notes.setObjectName("hrSectionCard")
        n_lay = QVBoxLayout(self.card_notes)
        n_lay.setContentsMargins(14, 10, 14, 10)
        n_lay.setSpacing(8)

        self.lbl_notes_title = QLabel("۳. محدودیت‌های تمرینی و یادداشت مربی")
        n_lay.addWidget(self.lbl_notes_title)

        notes_pair = QHBoxLayout()
        notes_pair.setSpacing(8)

        self.box_limitations = QFrame()
        bl_lay = QVBoxLayout(self.box_limitations)
        bl_lay.setContentsMargins(8, 6, 8, 6)
        bl_lay.setSpacing(4)
        self.lbl_lim_title = QLabel("محدودیت‌های تمرینی:")
        self.txt_limitations = QTextEdit()
        self.txt_limitations.setPlaceholderText("حرکاتی که نباید تجویز شوند")
        self.txt_limitations.setFixedHeight(56)
        bl_lay.addWidget(self.lbl_lim_title)
        bl_lay.addWidget(self.txt_limitations)

        self.box_trainer_notes = QFrame()
        btn_n_lay = QVBoxLayout(self.box_trainer_notes)
        btn_n_lay.setContentsMargins(8, 6, 8, 6)
        btn_n_lay.setSpacing(4)
        self.lbl_trainer_notes_title = QLabel("یادداشت خصوصی مربی:")
        self.txt_notes = QTextEdit()
        self.txt_notes.setPlaceholderText("نکات تکمیلی برای بازبینی دوره‌ای")
        self.txt_notes.setFixedHeight(56)
        btn_n_lay.addWidget(self.lbl_trainer_notes_title)
        btn_n_lay.addWidget(self.txt_notes)

        notes_pair.addWidget(self.box_limitations, 1)
        notes_pair.addWidget(self.box_trainer_notes, 1)
        n_lay.addLayout(notes_pair)
        n_lay.addStretch()

        # Card 4: Medical Documents Gallery
        self.card_docs = QFrame()
        self.card_docs.setObjectName("hrSectionCard")
        d_lay = QVBoxLayout(self.card_docs)
        d_lay.setContentsMargins(14, 10, 14, 10)
        d_lay.setSpacing(8)

        docs_hdr = QHBoxLayout()
        docs_hdr.setSpacing(8)
        self.lbl_docs_count = QLabel("۴. مدارک و آزمایش‌های پزشکی")

        self.btn_export_zip = QPushButton("خروجی ZIP")
        self.btn_export_zip.setObjectName("secondary_button")
        self.btn_export_zip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_zip.setFixedHeight(30)
        self.btn_export_zip.setIconSize(QSize(14, 14))
        self.btn_export_zip.clicked.connect(self.export_medical_package)

        self.btn_add_doc = QPushButton("افزودن مدرک")
        self.btn_add_doc.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_doc.setFixedHeight(30)
        self.btn_add_doc.setIconSize(QSize(14, 14))
        self.btn_add_doc.clicked.connect(self.open_add_doc_dialog)

        docs_hdr.addWidget(self.lbl_docs_count)
        docs_hdr.addStretch()
        docs_hdr.addWidget(self.btn_export_zip)
        docs_hdr.addWidget(self.btn_add_doc)
        d_lay.addLayout(docs_hdr)

        self.undo_banner = UndoDeleteBanner(self)
        d_lay.addWidget(self.undo_banner)

        self.docs_list_widget = QWidget()
        self.docs_list_widget.setStyleSheet("background: transparent;")
        self.docs_list_layout = QVBoxLayout(self.docs_list_widget)
        self.docs_list_layout.setContentsMargins(0, 0, 0, 0)
        self.docs_list_layout.setSpacing(8)
        d_lay.addWidget(self.docs_list_widget)
        d_lay.addStretch()

        bottom_row.addWidget(self.card_notes, 1)
        bottom_row.addWidget(self.card_docs, 1)
        layout.addLayout(bottom_row)

        self.scroll_area.setWidget(self.container)
        main_layout.addWidget(self.scroll_area)

        # Signal wiring (using bound slots for clean state, animated drawers & risk updates)
        for cond_id, chip in self._condition_chips.items():
            chip.toggled.connect(lambda checked, cid=cond_id: self._on_condition_chip_toggled(cid, checked))

        for txt in (
            self.txt_other_med,
            self.txt_knee,
            self.txt_back,
            self.txt_shoulder,
            self.txt_wrist,
            self.txt_other_injuries,
            self.txt_limitations,
            self.txt_notes,
        ):
            txt.textChanged.connect(self._on_form_field_changed)

    def _rtl_text_option(self):
        from PyQt6.QtGui import QTextOption
        opt = QTextOption()
        opt.setTextDirection(Qt.LayoutDirection.RightToLeft)
        opt.setAlignment(Qt.AlignmentFlag.AlignRight)
        return opt

    def _sync_note_proxies_from_state(self):
        for cid, proxy in (("allergy", self.txt_allergy), ("medication", self.txt_medication_restriction)):
            target_txt = self._medical_state.get(cid, {}).get("note", "")
            if proxy.toPlainText() != target_txt:
                proxy.blockSignals(True)
                proxy.setPlainText(target_txt)
                proxy.blockSignals(False)

    def _on_note_proxy_changed(self, cond_id: str, new_text: str):
        if self._syncing_medical_ui:
            return
        cleaned = str(new_text or "").strip()
        self._syncing_medical_ui = True
        try:
            if cleaned and cond_id not in self._medical_state:
                spec = CATALOG_BY_ID[cond_id]
                default_subs = [spec["options"][0]["id"]] if spec["options"] else []
                self._medical_state[cond_id] = {"subs": default_subs, "note": cleaned}
                chip = self._condition_chips[cond_id]
                chip.blockSignals(True)
                chip.setChecked(True)
                chip.blockSignals(False)
                self._ensure_drawer(cond_id, animate=False)
            elif cond_id in self._medical_state:
                self._medical_state[cond_id]["note"] = cleaned
                drw = self._drawers.get(cond_id)
                if drw is not None:
                    drw.set_entry(self._medical_state[cond_id])
        finally:
            self._syncing_medical_ui = False
        self._style_toggle_chips()
        self._update_medical_hint()
        self._update_risk_summary()
        self._check_dirty_state()

    def _drawer_insert_index(self, cond_id: str) -> int:
        order = [c["id"] for c in MEDICAL_CONDITION_CATALOG]
        target_pos = order.index(cond_id) if cond_id in order else len(order)
        idx = 0
        for i in range(self.medical_drawers_layout.count()):
            item = self.medical_drawers_layout.itemAt(i)
            w = item.widget() if item else None
            if isinstance(w, _AnimatedMedicalDrawer):
                w_pos = order.index(w.cond_id) if w.cond_id in order else len(order)
                if w_pos < target_pos:
                    idx += 1
        return idx

    def _ensure_drawer(self, cond_id: str, animate: bool = True) -> _AnimatedMedicalDrawer:
        existing = self._drawers.get(cond_id)
        if existing is not None:
            existing.set_entry(self._medical_state[cond_id])
            self.medical_drawers_widget.setVisible(True)
            existing.expand_animated(animate=animate)
            return existing

        spec = CATALOG_BY_ID[cond_id]
        drw = _AnimatedMedicalDrawer(spec, self._medical_state[cond_id], self.medical_drawers_widget)
        drw.state_changed.connect(self._on_drawer_state_changed)
        drw.remove_requested.connect(self._on_drawer_remove_requested)
        self._drawers[cond_id] = drw
        insert_idx = self._drawer_insert_index(cond_id)
        self.medical_drawers_layout.insertWidget(insert_idx, drw)
        self.medical_drawers_widget.setVisible(True)
        drw.expand_animated(animate=animate)
        return drw

    def _remove_drawer(self, cond_id: str, animate: bool = True):
        drw = self._drawers.get(cond_id)
        if drw is None:
            self.medical_drawers_widget.setVisible(bool(self._drawers))
            return

        def _cleanup():
            if self._drawers.get(cond_id) is drw:
                self._drawers.pop(cond_id, None)
            try:
                self.medical_drawers_layout.removeWidget(drw)
            except RuntimeError:
                pass
            self.medical_drawers_widget.setVisible(bool(self._drawers))

        drw.collapse_animated(on_finished=_cleanup, animate=animate)

    def _on_condition_chip_toggled(self, cond_id: str, checked: bool):
        if self._syncing_medical_ui:
            return
        animate = not self._suppress_drawer_anim
        self._syncing_medical_ui = True
        try:
            if checked:
                if cond_id not in self._medical_state:
                    spec = CATALOG_BY_ID[cond_id]
                    default_subs = [spec["options"][0]["id"]] if spec["options"] else []
                    self._medical_state[cond_id] = {"subs": default_subs, "note": ""}
                self._ensure_drawer(cond_id, animate=animate)
            else:
                self._medical_state.pop(cond_id, None)
                self._remove_drawer(cond_id, animate=animate)
            self._sync_note_proxies_from_state()
        finally:
            self._syncing_medical_ui = False

        self._style_toggle_chips()
        self._update_medical_hint()
        self._update_risk_summary()
        self._check_dirty_state()

    def _on_drawer_state_changed(self, cond_id: str):
        if self._syncing_medical_ui:
            return
        drw = self._drawers.get(cond_id)
        if drw is None or cond_id not in self._medical_state:
            return
        self._syncing_medical_ui = True
        try:
            self._medical_state[cond_id] = drw.get_entry()
            self._sync_note_proxies_from_state()
        finally:
            self._syncing_medical_ui = False
        self._style_toggle_chips()
        self._update_risk_summary()
        self._check_dirty_state()

    def _on_drawer_remove_requested(self, cond_id: str):
        chip = self._condition_chips.get(cond_id)
        if chip is not None and chip.isChecked():
            chip.setChecked(False)
        else:
            self._on_condition_chip_toggled(cond_id, False)

    def _rebuild_drawers_from_state(self, animate: bool = False):
        # Stop & remove existing drawers instantly when reloading/restoring/resetting
        for cid, drw in list(self._drawers.items()):
            try:
                drw._stop_anim()
                self.medical_drawers_layout.removeWidget(drw)
                drw.hide()
                drw.deleteLater()
            except RuntimeError:
                pass
        self._drawers.clear()

        for cond in MEDICAL_CONDITION_CATALOG:
            cid = cond["id"]
            chip = self._condition_chips[cid]
            active = cid in self._medical_state
            chip.blockSignals(True)
            chip.setChecked(active)
            chip.blockSignals(False)
            if active:
                self._ensure_drawer(cid, animate=animate)

        self.medical_drawers_widget.setVisible(bool(self._drawers))
        self._sync_note_proxies_from_state()

    def _on_form_field_changed(self):
        self._update_risk_summary()
        self._check_dirty_state()

    def _update_medical_hint(self):
        count = len(self._medical_state)
        if count > 0:
            self.lbl_med_hint.setText(f"{_to_fa_digits(count)} مورد فعال — می‌توانید نوع دقیق و توضیح کوتاه ثبت کنید")
        else:
            self.lbl_med_hint.setText("با انتخاب هر مورد، پنل جزئیات آن با انیمیشن نرم باز می‌شود")

    def apply_theme(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))
        e_bg, e_fg, e_bd, e_hv = ThemeManager.get_tone_colors("emerald", pal)
        b_bg, b_fg, b_bd, b_hv = ThemeManager.get_tone_colors("blue", pal)

        # Right-aligned text inside QTextEdit boxes & crisp light/dark scrollbar/container bg
        self.container.setStyleSheet(f"QWidget#hrContainer {{ background-color: {pal.bg_base}; color: {pal.text_primary}; }}")

        section_css = (
            f"QFrame#hrSectionCard {{ "
            f"background-color: {pal.bg_card}; "
            f"border: 1px solid {pal.border}; "
            f"border-radius: 14px; "
            f"}}"
        )
        for card in (self.card_medical, self.card_injuries, self.card_notes, self.card_docs):
            card.setStyleSheet(section_css)

        title_css = f"color: {pal.text_primary}; font-size: 14px; font-weight: bold; border: none; background: transparent;"
        self.lbl_med_title.setStyleSheet(title_css)
        self.lbl_inj_title.setStyleSheet(title_css)
        self.lbl_notes_title.setStyleSheet(title_css)
        self.lbl_docs_count.setStyleSheet(title_css)
        self.lbl_med_hint.setStyleSheet(f"color: {pal.text_secondary}; font-size: 11px; border: none; background: transparent;")
        self.lbl_med_icon.setPixmap(_render_vector_pixmap("heart", "#EF4444" if is_dark else "#DC2626", 20))

        self.btn_save.setStyleSheet(
            f"QPushButton {{ "
            f"background-color: #10B981; color: #FFFFFF; font-weight: bold; font-size: 13px; "
            f"border: 1px solid #059669; border-radius: 9px; padding: 0px 16px; "
            f"}} "
            f"QPushButton:hover {{ background-color: #059669; }} "
            f"QPushButton:disabled {{ background-color: {pal.bg_surface}; color: {pal.text_secondary}; border: 1px solid {pal.border}; }}"
        )
        from PyQt6.QtGui import QIcon
        save_ico_color = "#FFFFFF" if self.btn_save.isEnabled() else pal.text_secondary
        self.btn_save.setIcon(QIcon(_render_vector_pixmap("save", save_ico_color, 16)))

        self.btn_add_doc.setStyleSheet(
            f"QPushButton {{ "
            f"background-color: #0EA5E9; color: #FFFFFF; font-weight: bold; font-size: 12px; "
            f"border: 1px solid #0284C7; border-radius: 8px; padding: 4px 12px; "
            f"}} "
            f"QPushButton:hover {{ background-color: #0284C7; }}"
        )
        self.btn_add_doc.setIcon(QIcon(_render_vector_pixmap("plus", "#FFFFFF", 14)))
        self.btn_export_zip.setIcon(QIcon(_render_vector_pixmap("archive", pal.text_primary, 14)))

        input_css = (
            f"QTextEdit {{ "
            f"background-color: {pal.bg_base}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; border-radius: 8px; padding: 6px 8px; font-size: 12px; "
            f"}} "
            f"QTextEdit:focus {{ border: 1px solid {pal.primary}; }}"
        )
        for txt in (
            self.txt_knee,
            self.txt_back,
            self.txt_shoulder,
            self.txt_wrist,
            self.txt_limitations,
            self.txt_notes,
        ):
            txt.setStyleSheet(input_css)
            txt.document().setDefaultTextOption(self._rtl_text_option())
        # Inline compact borderless style for single-row QTextEdit inside pill boxes
        inline_css = (
            f"QTextEdit {{ "
            f"background: transparent; color: {pal.text_primary}; "
            f"border: none; padding: 3px 4px; font-size: 12px; }}"
        )
        for txt in (self.txt_other_med, self.txt_other_injuries):
            txt.setStyleSheet(inline_css)
            txt.document().setDefaultTextOption(self._rtl_text_option())

        plain_box_css = (
            f"QFrame {{ background-color: {pal.bg_surface}; border: 1px solid {pal.border}; border-radius: 10px; }}"
        )
        plain_lbl_css = f"color: {pal.text_primary}; font-size: 12px; font-weight: bold; border: none; background: transparent;"
        for box in (self.box_other_med, self.box_other_inj, self.box_limitations, self.box_trainer_notes):
            box.setStyleSheet(plain_box_css)
        for lbl in (self.lbl_other_med_title, self.lbl_other_inj_title, self.lbl_lim_title, self.lbl_trainer_notes_title):
            lbl.setStyleSheet(plain_lbl_css)

        self.lbl_risk_title.setStyleSheet(f"color: {pal.text_primary}; font-size: 15px; font-weight: bold; border: none; background: transparent;")
        self.lbl_risk_subtitle.setStyleSheet(f"color: {pal.text_secondary}; font-size: 12px; border: none; background: transparent;")

        self.btn_reset.setStyleSheet(
            f"QPushButton {{ background-color: {pal.bg_surface}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; border-radius: 9px; padding: 0px 14px; font-size: 12px; font-weight: bold; }} "
            f"QPushButton:hover {{ border: 1px solid {pal.text_secondary}; }} "
            f"QPushButton:disabled {{ background-color: {pal.bg_surface}; color: {pal.text_secondary}; border: 1px solid {pal.border}; }}"
        )
        self.btn_export_zip.setStyleSheet(
            f"QPushButton {{ background-color: {pal.bg_surface}; color: {pal.text_primary}; "
            f"border: 1px solid {pal.border}; border-radius: 8px; padding: 4px 12px; font-size: 12px; font-weight: bold; }} "
            f"QPushButton:hover {{ border: 1px solid {pal.primary}; }}"
        )

        self._style_toggle_chips()
        self._style_medical_detail_boxes()
        self._update_medical_hint()
        self._update_risk_summary()

    def _style_toggle_chips(self):
        pal = ThemeManager.get_current_palette()
        for cond_id, chip in self._condition_chips.items():
            entry = self._medical_state.get(cond_id)
            sev = get_condition_severity(cond_id, entry)
            sub_txt = get_chip_sub_summary(cond_id, entry)
            chip.apply_visual(pal, sev, sub_txt)

    def _style_medical_detail_boxes(self):
        pal = ThemeManager.get_current_palette()
        for drw in list(self._drawers.values()):
            try:
                drw.apply_theme(pal)
            except RuntimeError:
                pass

    def _count_active_medical_alerts(self) -> int:
        return len(self._medical_state)

    def _count_active_joint_injuries(self) -> int:
        return sum(1 for key in ("knee", "back", "shoulder", "wrist") if self._joint_inputs[key].toPlainText().strip())

    def _update_risk_summary(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))

        med_count, crit_count, med_level = evaluate_medical_risk(self._medical_state)
        joint_count = self._count_active_joint_injuries()
        total_alerts = med_count + joint_count

        if total_alerts == 0:
            bar_bg = _hex_to_rgba("#10B981", 0.08) if is_dark else "#ECFDF5"
            bar_bd = "#10B981"
            accent_c = "#10B981" if is_dark else "#059669"
            self.lbl_risk_icon.setPixmap(_render_vector_pixmap("check_circle", accent_c, 26))
            self.lbl_risk_subtitle.setText("وضعیت ایمن است؛ مورد پزشکی یا آسیب مفصلی فعالی ثبت نشده است.")
        elif med_level == "crit":
            bar_bg = _hex_to_rgba("#EF4444", 0.10) if is_dark else "#FEF2F2"
            bar_bd = "#EF4444" if is_dark else "#DC2626"
            accent_c = "#EF4444" if is_dark else "#DC2626"
            self.lbl_risk_icon.setPixmap(_render_vector_pixmap("warning", accent_c, 26))
            self.lbl_risk_subtitle.setText(
                f"هشدار پرخطر ({_to_fa_digits(crit_count)} مورد حیاتی) — پیش از تجویز برنامه تمرینی یا تغذیه حتماً بررسی شود."
            )
        else:
            bar_bg = _hex_to_rgba("#F59E0B", 0.08) if is_dark else "#FFFBEB"
            bar_bd = "#F59E0B" if is_dark else "#D97706"
            accent_c = "#F59E0B" if is_dark else "#D97706"
            self.lbl_risk_icon.setPixmap(_render_vector_pixmap("warning", accent_c, 26))
            self.lbl_risk_subtitle.setText("قبل از طراحی برنامه تمرینی یا تغذیه، موارد هشداردار پایین را بررسی کنید.")

        self.risk_bar.setStyleSheet(
            f"QFrame#hrRiskBar {{ "
            f"background-color: {bar_bg}; border: 1.5px solid {bar_bd}; "
            f"border-right: 5px solid {accent_c}; border-radius: 12px; }}"
        )

        # Medical alerts badge
        self.lbl_med_alerts_badge.setText(f"{_to_fa_digits(med_count)} هشدار پزشکی")
        if med_level == "crit":
            mb_bg, mb_fg, mb_bd = (
                (_hex_to_rgba("#EF4444", 0.18), "#FCA5A5", "#EF4444")
                if is_dark
                else ("#FEE2E2", "#B91C1C", "#DC2626")
            )
        elif med_count > 0:
            mb_bg, mb_fg, mb_bd = (
                (_hex_to_rgba("#F59E0B", 0.16), "#FCD34D", "#F59E0B")
                if is_dark
                else ("#FEF3C7", "#B45309", "#D97706")
            )
        else:
            mb_bg, mb_fg, mb_bd = (
                (_hex_to_rgba("#10B981", 0.14), "#6EE7B7", "#10B981")
                if is_dark
                else ("#D1FAE5", "#047857", "#10B981")
            )
        self.lbl_med_alerts_badge.setStyleSheet(
            f"background-color: {mb_bg}; color: {mb_fg}; border: 1px solid {mb_bd}; "
            f"border-radius: 12px; padding: 0px 10px; font-size: 11px; font-weight: bold;"
        )

        # Joint injuries badge
        self.lbl_joint_alerts_badge.setText(f"{_to_fa_digits(joint_count)} آسیب مفصلی")
        if joint_count > 0:
            jb_bg, jb_fg, jb_bd = (
                (_hex_to_rgba("#EF4444", 0.16), "#FCA5A5", "#EF4444")
                if is_dark
                else ("#FEE2E2", "#B91C1C", "#DC2626")
            )
        else:
            jb_bg, jb_fg, jb_bd = (
                (_hex_to_rgba("#10B981", 0.14), "#6EE7B7", "#10B981")
                if is_dark
                else ("#D1FAE5", "#047857", "#10B981")
            )
        self.lbl_joint_alerts_badge.setStyleSheet(
            f"background-color: {jb_bg}; color: {jb_fg}; border: 1px solid {jb_bd}; "
            f"border-radius: 12px; padding: 0px 10px; font-size: 11px; font-weight: bold;"
        )

        # Update each joint card, circular thumbnail ring, and status badge
        for key, (_title, img_name, tone) in zip(
            ("knee", "back", "shoulder", "wrist"),
            ((s[1], s[2], s[5]) for s in self._JOINT_SPECS),
        ):
            txt = self._joint_inputs[key]
            card = self._joint_cards[key]
            badge = self._joint_badges[key]
            lbl_title = self._joint_titles[key]
            lbl_thumb, _, _ = self._joint_thumbs[key]
            active = bool(txt.toPlainText().strip())

            if active:
                if tone == "amber":
                    c_bg, c_bd, b_bg, b_fg = ("rgba(245, 158, 11, 0.08)", "#F59E0B", "rgba(245, 158, 11, 0.18)", "#FCD34D") if is_dark else ("#FFFBEB", "#D97706", "#FEF3C7", "#B45309")
                    ring_col = "#F59E0B"
                    thumb_bg = "#3B2F12" if is_dark else "#FEF3C7"
                else:
                    c_bg, c_bd, b_bg, b_fg = ("rgba(239, 68, 68, 0.08)", "#EF4444", "rgba(239, 68, 68, 0.18)", "#FCA5A5") if is_dark else ("#FEF2F2", "#DC2626", "#FEE2E2", "#B91C1C")
                    ring_col = "#EF4444"
                    thumb_bg = "#3B181A" if is_dark else "#FEE2E2"
                badge.setText("آسیب فعال")
            else:
                c_bg = pal.bg_surface
                c_bd = pal.border
                b_bg, b_fg = ("rgba(16, 185, 129, 0.14)", "#6EE7B7") if is_dark else ("#D1FAE5", "#047857")
                ring_col = "#10B981" if is_dark else "#059669"
                thumb_bg = "#E2E8F0" if is_dark else "#F1F5F9"
                badge.setText("سالم")

            card.setStyleSheet(f"QFrame {{ background-color: {c_bg}; border: 1.2px solid {c_bd}; border-radius: 12px; }}")
            lbl_title.setStyleSheet(f"color: {pal.text_primary}; font-size: 13px; font-weight: bold; border: none; background: transparent;")
            badge.setStyleSheet(
                f"background-color: {b_bg}; color: {b_fg}; border: 1px solid {ring_col}; "
                f"border-radius: 7px; font-size: 11px; font-weight: bold; padding: 2px 8px;"
            )
            lbl_thumb.setPixmap(_build_circular_anatomy_thumb(img_name, 46, ring_col, thumb_bg))

    def _block_form_signals(self, block: bool):
        for chip in self._condition_chips.values():
            chip.blockSignals(block)
        for txt in (
            self.txt_allergy,
            self.txt_medication_restriction,
            self.txt_other_med,
            self.txt_knee,
            self.txt_back,
            self.txt_shoulder,
            self.txt_wrist,
            self.txt_other_injuries,
            self.txt_limitations,
            self.txt_notes,
        ):
            txt.blockSignals(block)

    def _get_current_form_data(self) -> dict:
        cond_fields = serialize_conditions_to_fields(self._medical_state)
        cond_fields.update({
            "other_medical": self.txt_other_med.toPlainText().strip(),
            "knee_injury": self.txt_knee.toPlainText().strip(),
            "back_injury": self.txt_back.toPlainText().strip(),
            "shoulder_injury": self.txt_shoulder.toPlainText().strip(),
            "wrist_injury": self.txt_wrist.toPlainText().strip(),
            "other_injuries": self.txt_other_injuries.toPlainText().strip(),
            "exercise_limitations": self.txt_limitations.toPlainText().strip(),
            "trainer_notes": self.txt_notes.toPlainText().strip(),
        })
        return cond_fields

    def has_unfinished_work(self) -> bool:
        if not getattr(self, "saved_data", None):
            return False
        return self._get_current_form_data() != self.saved_data

    def get_active_draft_id(self) -> str:
        return self._draft_binder.draft_id if hasattr(self, "_draft_binder") else f"health_record_m{self.member_id}"

    def _get_draft_meta(self) -> dict:
        m_name = self._member_name
        if not m_name:
            try:
                m = MemberService.get_member_by_id(self.member_id)
                if m and getattr(m, "full_name", None):
                    m_name = m.full_name
            except Exception:
                pass
        title = f"پرونده سلامت ({m_name})" if m_name else "پرونده سلامت ورزشکار"
        return {
            "title": title,
            "summary": f"سوابق پزشکی و آسیب‌دیدگی {m_name}".strip(),
            "member_id": self.member_id,
            "member_name": m_name,
            "entity_id": self.member_id,
        }

    def _sync_draft_banner(self, active: bool = None):
        if not hasattr(self, "draft_banner"):
            return
        binder = getattr(self, "_draft_binder", None)
        if active is None:
            active = bool(binder and binder.should_show_banner())
        if active:
            meta = self._get_draft_meta()
            time_label = binder.get_time_label() if binder else ""
            self.draft_banner.show_banner(
                title=meta.get("title", ""),
                summary="",
                time_label=time_label,
            )
        else:
            self.draft_banner.hide_banner()

    def revert_changes(self):
        self.load_data()
        if hasattr(self, "_draft_binder"):
            self._draft_binder.clear_draft(rotate_id=False)
        self._sync_draft_banner(False)

    def restore_draft(self, draft: dict):
        if not isinstance(draft, dict):
            return
        payload = draft.get("payload") or {}
        binder = getattr(self, "_draft_binder", None)
        ctx = binder.suspended() if binder else None
        if ctx:
            ctx.__enter__()
        self._syncing_medical_ui = True
        self._suppress_drawer_anim = True
        self._block_form_signals(True)
        try:
            self._medical_state = deserialize_health_record_conditions(payload)
            self._rebuild_drawers_from_state(animate=False)
            self.txt_other_med.setText(payload.get("other_medical", "") or "")
            self.txt_knee.setText(payload.get("knee_injury", "") or "")
            self.txt_back.setText(payload.get("back_injury", "") or "")
            self.txt_shoulder.setText(payload.get("shoulder_injury", "") or "")
            self.txt_wrist.setText(payload.get("wrist_injury", "") or "")
            self.txt_other_injuries.setText(payload.get("other_injuries", "") or "")
            self.txt_limitations.setText(payload.get("exercise_limitations", "") or "")
            self.txt_notes.setText(payload.get("trainer_notes", "") or "")
        finally:
            self._block_form_signals(False)
            self._suppress_drawer_anim = False
            self._syncing_medical_ui = False
            if ctx:
                ctx.__exit__(None, None, None)
        self._style_toggle_chips()
        self._style_medical_detail_boxes()
        self._update_medical_hint()
        self._update_risk_summary()
        self._check_dirty_state()
        if binder:
            binder.set_draft_id(draft.get("draft_id") or binder.draft_id)
            binder.mark_restored(draft.get("updated_at"))
        else:
            self._sync_draft_banner(True)

    def _check_dirty_state(self):
        if not hasattr(self, "saved_data") or not hasattr(self, "btn_save") or not hasattr(self, "btn_reset"):
            return
        is_dirty = (self._get_current_form_data() != self.saved_data)
        self.btn_save.setEnabled(is_dirty)
        self.btn_reset.setEnabled(is_dirty)
        from PyQt6.QtGui import QIcon
        pal = ThemeManager.get_current_palette()
        self.btn_save.setIcon(QIcon(_render_vector_pixmap("save", "#FFFFFF" if is_dirty else pal.text_secondary, 16)))
        if hasattr(self, "_draft_binder"):
            self._draft_binder.schedule()

    def load_data(self):
        rec = MemberService.get_health_record(self.member_id)
        binder = getattr(self, "_draft_binder", None)
        ctx = binder.suspended() if binder else None
        if ctx:
            ctx.__enter__()
        self._syncing_medical_ui = True
        self._suppress_drawer_anim = True
        self._block_form_signals(True)
        try:
            self._medical_state = deserialize_health_record_conditions(rec)
            self._rebuild_drawers_from_state(animate=False)
            self.txt_other_med.setText((rec.other_medical or "") if rec else "")
            self.txt_knee.setText((rec.knee_injury or "") if rec else "")
            self.txt_back.setText((rec.back_injury or "") if rec else "")
            self.txt_shoulder.setText((rec.shoulder_injury or "") if rec else "")
            self.txt_wrist.setText((rec.wrist_injury or "") if rec else "")
            self.txt_other_injuries.setText((getattr(rec, "other_injuries", None) or "") if rec else "")
            self.txt_limitations.setText((rec.exercise_limitations or "") if rec else "")
            self.txt_notes.setText((getattr(rec, "trainer_notes", None) or "") if rec else "")
        finally:
            self._block_form_signals(False)
            self._suppress_drawer_anim = False
            self._syncing_medical_ui = False
            if ctx:
                ctx.__exit__(None, None, None)

        self.saved_data = self._get_current_form_data()
        self.btn_save.setEnabled(False)
        self.btn_reset.setEnabled(False)
        self._style_toggle_chips()
        self._style_medical_detail_boxes()
        self._update_medical_hint()
        self._update_risk_summary()

    def load_documents(self):
        self._docs_cache = list(MemberService.get_medical_documents(self.member_id) or [])
        self._hidden_doc_ids.clear()
        self._render_documents_list()

    def _clear_docs_layout(self):
        while self.docs_list_layout.count():
            item = self.docs_list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render_documents_list(self):
        self._clear_docs_layout()
        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))
        visible_docs = [d for d in self._docs_cache if d.id not in self._hidden_doc_ids]
        self.lbl_docs_count.setText(f"۴. مدارک و آزمایش‌های پزشکی ({_to_fa_digits(len(visible_docs))})")

        if not visible_docs:
            empty_frame = QFrame()
            empty_frame.setStyleSheet(
                f"QFrame {{ background-color: {pal.bg_surface}; border: 1px solid {pal.border}; border-radius: 10px; }}"
            )
            ef_lay = QVBoxLayout(empty_frame)
            ef_lay.setContentsMargins(14, 18, 14, 18)
            ef_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_e = QLabel("هنوز مدرک یا آزمایش پزشکی برای این ورزشکار ثبت نشده است.")
            lbl_e.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_e.setStyleSheet(f"color: {pal.text_secondary}; font-size: 12px; border: none; background: transparent;")
            ef_lay.addWidget(lbl_e)
            self.docs_list_layout.addWidget(empty_frame)
            return

        from PyQt6.QtGui import QIcon
        for doc in visible_docs:
            card = QFrame()
            card.setStyleSheet(
                f"QFrame {{ background-color: {pal.bg_surface}; border: 1px solid {pal.border}; border-radius: 10px; }}"
            )
            c_lay = QHBoxLayout(card)
            c_lay.setContentsMargins(12, 10, 12, 10)
            c_lay.setSpacing(10)

            ico_bg = "rgba(14, 165, 233, 0.16)" if is_dark else "#E0F2FE"
            ico_box = QLabel()
            ico_box.setFixedSize(36, 36)
            ico_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ico_box.setStyleSheet(f"background-color: {ico_bg}; border: 1px solid #0EA5E9; border-radius: 8px;")
            ico_box.setPixmap(_render_vector_pixmap("doc", "#38BDF8" if is_dark else "#0284C7", 18))

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            pages_count = len(doc.file_paths_list)
            lbl_t = QLabel(doc.title)
            lbl_t.setStyleSheet(f"color: {pal.text_primary}; font-size: 13px; font-weight: bold; border: none; background: transparent;")
            meta_parts = [doc.created_at_shamsi or "-", f"{_to_fa_digits(pages_count)} تصویر"]
            if doc.notes:
                meta_parts.append(doc.notes[:45])
            lbl_m = QLabel(" • ".join(meta_parts))
            lbl_m.setStyleSheet(f"color: {pal.text_secondary}; font-size: 11px; border: none; background: transparent;")
            info_col.addWidget(lbl_t)
            info_col.addWidget(lbl_m)

            btn_view = QPushButton("مشاهده")
            btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_view.setFixedHeight(30)
            btn_view.setMinimumWidth(82)
            btn_view.setIconSize(QSize(14, 14))
            btn_view.setIcon(QIcon(_render_vector_pixmap("eye", pal.text_primary, 14)))
            btn_view.setStyleSheet(
                f"QPushButton {{ background-color: {pal.bg_card}; color: {pal.text_primary}; "
                f"border: 1px solid {pal.border}; border-radius: 8px; padding: 4px 10px; font-size: 12px; font-weight: bold; }} "
                f"QPushButton:hover {{ border: 1px solid {pal.primary}; }}"
            )
            btn_view.clicked.connect(lambda _chk=False, d=doc: self.view_document(d))

            btn_del = QPushButton()
            btn_del.setToolTip("حذف مدرک پزشکی")
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setFixedSize(32, 30)
            btn_del.setIconSize(QSize(15, 15))
            btn_del.setIcon(QIcon(_render_vector_pixmap("trash", "#FCA5A5" if is_dark else "#DC2626", 15)))
            del_bg = "rgba(239, 68, 68, 0.14)" if is_dark else "#FEE2E2"
            btn_del.setStyleSheet(
                f"QPushButton {{ background-color: {del_bg}; border: 1px solid #EF4444; border-radius: 8px; }} "
                f"QPushButton:hover {{ background-color: {'rgba(239, 68, 68, 0.28)' if is_dark else '#FECACA'}; }}"
            )
            btn_del.clicked.connect(lambda _chk=False, did=doc.id: self.delete_document(did))

            c_lay.addWidget(ico_box)
            c_lay.addLayout(info_col, 1)
            c_lay.addWidget(btn_view)
            c_lay.addWidget(btn_del)
            self.docs_list_layout.addWidget(card)

    def open_add_doc_dialog(self):
        dlg = AddMedicalDocumentDialog(self.member_id, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.load_documents()

    def view_document(self, doc):
        paths = doc.file_paths_list
        if not paths:
            QMessageBox.warning(self, "خطا", "هیچ فایلی برای این مدرک ثبت نشده است.")
            return

        dlg = MedicalDocumentViewerDialog(doc.title, paths, doc.notes, self)
        dlg.exec()

    def delete_document(self, doc_id: int):
        reply = QMessageBox.question(
            self,
            "تأیید حذف",
            "آیا از حذف این مدرک پزشکی اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        doc_title = "مدرک پزشکی"
        for d in self._docs_cache:
            if d.id == doc_id:
                doc_title = d.title or doc_title
                break

        self._hidden_doc_ids.add(doc_id)
        self._render_documents_list()

        def commit_delete(ids):
            for did in ids:
                try:
                    MemberService.delete_medical_document(did)
                except Exception as e:
                    QMessageBox.critical(self, "خطا", f"خطا در حذف مدرک پزشکی: {str(e)}")
            self.load_documents()

        def undo_delete(ids):
            for did in ids:
                self._hidden_doc_ids.discard(did)
            self._render_documents_list()

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[doc_id],
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label=f"«{doc_title}»",
            duration_seconds=5,
        )

    def save_data(self):
        data = self._get_current_form_data()
        MemberService.update_health_record(self.member_id, data)
        self.saved_data = data
        self._check_dirty_state()
        if hasattr(self, "_draft_binder"):
            self._draft_binder.clear_draft(rotate_id=False)
        QMessageBox.information(self, "موفقیت", "پرونده سلامت با موفقیت ذخیره شد.")

    def export_medical_package(self):
        import zipfile
        import re
        from nemov.utils.jalali_date import get_today_shamsi

        member = MemberService.get_member_by_id(self.member_id)
        if not member:
            QMessageBox.warning(self, "خطا", "اطلاعات ورزشکار یافت نشد.")
            return

        rec = MemberService.get_health_record(self.member_id)
        docs = MemberService.get_medical_documents(self.member_id)

        default_filename = f"پرونده_{member.full_name}.zip"

        from nemov.utils.export_utils import resolve_athlete_export_path
        save_path, _ = resolve_athlete_export_path(
            member,
            default_filename,
            self,
            "ذخیره پکیج مدارک و نظرات پزشکی",
            "ZIP Files (*.zip)"
        )
        if not save_path:
            return

        try:
            with zipfile.ZipFile(save_path, 'w', compression=zipfile.ZIP_DEFLATED) as zip_file:
                lines = []
                lines.append("=" * 60)
                from nemov.services.branding_service import BrandingService
                club_name = BrandingService.get_active_club_name()
                lines.append(f"پرونده پزشکی، سوابق آسیب‌دیدگی و نظرات مربی {club_name}")
                lines.append("=" * 60)
                lines.append(f"نام و نام خانوادگی ورزشکار: {member.full_name}")
                lines.append(f"کد عضویت: {member.id}")
                lines.append(f"شماره تماس: {member.phone or '-'}")
                lines.append(f"تاریخ گزارش: {get_today_shamsi()}")
                lines.append("-" * 60)
                lines.append("◄ وضعیت بیماری‌های زمینه‌ای:")
                cond_map = deserialize_health_record_conditions(rec)
                report_lines = format_conditions_report_lines(
                    cond_map,
                    (rec.other_medical if rec and rec.other_medical else ""),
                )
                if report_lines:
                    lines.extend(report_lines)
                else:
                    lines.append("  • موردی ثبت نشده است")
                lines.append("")
                lines.append("◄ سوابق آسیب‌دیدگی‌های مفصلی و اسکلتی-عضلانی:")
                lines.append(f"  • آسیب زانو: {(rec.knee_injury if rec and rec.knee_injury else 'موردی ثبت نشده است')}")
                lines.append(f"  • دیسک، ستون فقرات و کمر: {(rec.back_injury if rec and rec.back_injury else 'موردی ثبت نشده است')}")
                lines.append(f"  • آسیب شانه و کتف: {(rec.shoulder_injury if rec and rec.shoulder_injury else 'موردی ثبت نشده است')}")
                lines.append(f"  • آسیب مچ و دست: {(rec.wrist_injury if rec and rec.wrist_injury else 'موردی ثبت نشده است')}")
                lines.append(f"  • سایر آسیب‌دیدگی‌ها: {(getattr(rec, 'other_injuries', None) if rec and getattr(rec, 'other_injuries', None) else 'موردی ثبت نشده است')}")
                lines.append("")
                lines.append("◄ محدودیت‌های صریح حرکتی و هشدارهای مربی:")
                lines.append(f"  {(rec.exercise_limitations if rec and rec.exercise_limitations else 'محدودیت خاصی توسط مربی ثبت نشده است')}")
                lines.append("")
                lines.append("◄ یادداشت خصوصی مربی:")
                lines.append(f"  {(getattr(rec, 'trainer_notes', None) if rec and getattr(rec, 'trainer_notes', None) else 'موردی ثبت نشده است')}")
                lines.append("")
                lines.append("=" * 60)
                lines.append(f"◄ لیست اسناد، آزمایش‌ها و مدارک پزشکی پیوست شده (تعداد کل مدارک: {len(docs)}):")
                lines.append("=" * 60)

                doc_idx = 1
                for doc in docs:
                    lines.append(f"{doc_idx}. عنوان مدرک: {doc.title}")
                    lines.append(f"   تاریخ ثبت: {doc.created_at_shamsi or '-'}")
                    lines.append(f"   تعداد صفحات / عکس‌ها: {len(doc.file_paths_list)}")
                    lines.append(f"   توضیحات و یادداشت مربی: {doc.notes or 'بدون توضیح'}")
                    lines.append("")

                    for page_idx, fpath in enumerate(doc.file_paths_list, start=1):
                        if fpath and os.path.exists(fpath):
                            ext = os.path.splitext(fpath)[1]
                            clean_title = re.sub(r'[\\/*?:"<>|]', "", doc.title).strip().replace(" ", "_")
                            zip_internal_name = f"مدارک_پزشکی/{doc_idx}_{clean_title}_صفحه_{page_idx}{ext}"
                            zip_file.write(fpath, arcname=zip_internal_name)
                    doc_idx += 1

                lines.append("-" * 60)
                lines.append(BrandingService.get_active_club_name() or "نرم‌افزار مدیریت ورزشی نِمُو")
                lines.append("=" * 60)

                txt_content = "\n".join(lines)
                zip_file.writestr("نظرات_و_سوابق_پزشکی_مربی.txt", txt_content.encode("utf-8-sig"))

            QMessageBox.information(
                self,
                "موفقیت",
                f"پکیج جامع پرونده و مدارک پزشکی «{member.full_name}» با موفقیت در فایل زیپ زیر ایجاد شد:\n\n{save_path}"
            )
        except Exception as e:
            QMessageBox.critical(self, "خطا در فشرده‌سازی", f"خطایی رخ داد: {str(e)}")
