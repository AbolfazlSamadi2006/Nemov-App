import os
import sys
from pathlib import Path

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QTextEdit,
    QPushButton, QMessageBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QDialog, QLineEdit, QFileDialog, QScrollArea, QGraphicsView,
    QGraphicsScene, QGraphicsPixmapItem, QFrame, QSizePolicy,
)
from PyQt6.QtGui import (
    QPixmap, QKeySequence, QShortcut, QPainter, QPainterPath, QColor, QPen,
)
from PyQt6.QtCore import Qt, QTimer, QRectF, QSize

import config
from nemov.services.member_service import MemberService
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

    def closeEvent(self, event):
        self._disconnect_theme_signal()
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
        self.lbl_med_hint = QLabel("با کلیک روی آلرژی یا محدودیت دارویی، کادر توضیحاتش باز می‌شود")
        med_hdr.addWidget(self.lbl_med_icon)
        med_hdr.addWidget(self.lbl_med_title)
        med_hdr.addStretch()
        med_hdr.addWidget(self.lbl_med_hint)
        med_lay.addLayout(med_hdr)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(10)
        self.chk_hypertension = self._make_toggle_chip("فشار خون", "red")
        self.chk_diabetes = self._make_toggle_chip("دیابت", "amber")
        self.chk_heart = self._make_toggle_chip("مشکل قلبی", "red")
        self.chk_allergy = self._make_toggle_chip("آلرژی / حساسیت", "amber")
        self.chk_medication = self._make_toggle_chip("محدودیت دارویی", "red")

        # Backward-compatible aliases for legacy references
        self.cb_hypertension = self.chk_hypertension
        self.cb_diabetes = self.chk_diabetes
        self.cb_heart = self.chk_heart
        self.cb_allergy = self.chk_allergy
        self.cb_medication_restriction = self.chk_medication

        from PyQt6.QtGui import QIcon
        for chip in (self.chk_hypertension, self.chk_diabetes, self.chk_heart, self.chk_allergy, self.chk_medication):
            chips_row.addWidget(chip, 1)
        med_lay.addLayout(chips_row)

        self.details_row_widget = QWidget()
        self.details_row_widget.setStyleSheet("background: transparent;")
        details_row = QHBoxLayout(self.details_row_widget)
        details_row.setContentsMargins(0, 0, 0, 0)
        details_row.setSpacing(10)

        self.box_allergy = QFrame()
        ba_lay = QVBoxLayout(self.box_allergy)
        ba_lay.setContentsMargins(10, 6, 10, 6)
        ba_lay.setSpacing(4)
        self.lbl_allergy_title = QLabel("جزئیات آلرژی / حساسیت:")
        self.txt_allergy = QTextEdit()
        self.txt_allergy.setPlaceholderText("مثلاً: حساسیت غذایی به لاکتوز یا بادام‌زمینی")
        self.txt_allergy.setFixedHeight(42)
        ba_lay.addWidget(self.lbl_allergy_title)
        ba_lay.addWidget(self.txt_allergy)

        self.box_medication = QFrame()
        bm_lay = QVBoxLayout(self.box_medication)
        bm_lay.setContentsMargins(10, 6, 10, 6)
        bm_lay.setSpacing(4)
        self.lbl_medication_title = QLabel("جزئیات محدودیت دارویی:")
        self.txt_medication_restriction = QTextEdit()
        self.txt_medication_restriction.setPlaceholderText("مثلاً: منع مصرف مکمل خاص یا تداخل دارویی")
        self.txt_medication_restriction.setFixedHeight(42)
        bm_lay.addWidget(self.lbl_medication_title)
        bm_lay.addWidget(self.txt_medication_restriction)

        details_row.addWidget(self.box_allergy, 1)
        details_row.addWidget(self.box_medication, 1)
        self.box_allergy.setVisible(False)
        self.box_medication.setVisible(False)
        self.details_row_widget.setVisible(False)
        med_lay.addWidget(self.details_row_widget)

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

        # Signal wiring (using bound slots for clean state & risk updates)
        from PyQt6.QtGui import QIcon
        for chip in (self.chk_hypertension, self.chk_diabetes, self.chk_heart, self.chk_allergy, self.chk_medication):
            chip.toggled.connect(self._on_chip_toggled)

        self.txt_allergy.textChanged.connect(self._on_allergy_text_changed)
        self.txt_medication_restriction.textChanged.connect(self._on_medication_text_changed)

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

    def _on_chip_toggled(self, _checked: bool):
        self._style_toggle_chips()
        self._style_medical_detail_boxes()
        self._update_risk_summary()
        self._check_dirty_state()

    def _on_allergy_text_changed(self):
        self._sync_checkbox_from_text(self.txt_allergy, self.chk_allergy)

    def _on_medication_text_changed(self):
        self._sync_checkbox_from_text(self.txt_medication_restriction, self.chk_medication)

    def _on_form_field_changed(self):
        self._update_risk_summary()
        self._check_dirty_state()

    def _sync_checkbox_from_text(self, text_edit: QTextEdit, checkbox: QPushButton):
        if text_edit.toPlainText().strip() and not checkbox.isChecked():
            checkbox.blockSignals(True)
            checkbox.setChecked(True)
            checkbox.blockSignals(False)
        self._style_toggle_chips()
        self._style_medical_detail_boxes()
        self._update_risk_summary()
        self._check_dirty_state()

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
            self.txt_allergy,
            self.txt_medication_restriction,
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
        self._update_risk_summary()

    def _style_toggle_chips(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))
        from PyQt6.QtGui import QIcon
        for chip in (self.chk_hypertension, self.chk_diabetes, self.chk_heart, self.chk_allergy, self.chk_medication):
            tone = chip.property("chip_tone") or "amber"
            base_lbl = chip.property("chip_base_label") or ""
            checked = chip.isChecked()
            if checked:
                if tone == "red":
                    bg, fg, bd = ("rgba(239, 68, 68, 0.16)", "#FCA5A5", "#EF4444") if is_dark else ("#FEE2E2", "#B91C1C", "#DC2626")
                else:
                    bg, fg, bd = ("rgba(245, 158, 11, 0.16)", "#FCD34D", "#F59E0B") if is_dark else ("#FEF3C7", "#B45309", "#D97706")
                chip.setText(base_lbl)
                chip.setIcon(QIcon(_render_vector_pixmap("check_circle", fg, 15)))
                chip.setStyleSheet(
                    f"QPushButton {{ background-color: {bg}; color: {fg}; border: 1.5px solid {bd}; "
                    f"border-radius: 10px; font-size: 13px; font-weight: bold; padding: 6px 12px; }}"
                )
            else:
                chip.setText(base_lbl)
                chip.setIcon(QIcon())
                chip.setStyleSheet(
                    f"QPushButton {{ background-color: {pal.bg_surface}; color: {pal.text_primary}; "
                    f"border: 1px solid {pal.border}; border-radius: 10px; font-size: 13px; font-weight: 500; padding: 6px 12px; }} "
                    f"QPushButton:hover {{ border: 1px solid {pal.text_secondary}; background-color: {pal.bg_card}; }}"
                )

    def _style_medical_detail_boxes(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))

        show_allergy = self.chk_allergy.isChecked() or bool(self.txt_allergy.toPlainText().strip())
        show_med = self.chk_medication.isChecked() or bool(self.txt_medication_restriction.toPlainText().strip())

        self.box_allergy.setVisible(show_allergy)
        self.box_medication.setVisible(show_med)
        self.details_row_widget.setVisible(show_allergy or show_med)

        if show_allergy:
            bg, bd, title_fg = ("rgba(245, 158, 11, 0.10)", "#F59E0B", "#FCD34D") if is_dark else ("#FFFBEB", "#D97706", "#B45309")
        else:
            bg, bd, title_fg = pal.bg_surface, pal.border, pal.text_primary
        self.box_allergy.setStyleSheet(f"QFrame {{ background-color: {bg}; border: 1.2px solid {bd}; border-radius: 10px; }}")
        self.lbl_allergy_title.setStyleSheet(f"color: {title_fg}; font-size: 12px; font-weight: bold; border: none; background: transparent;")

        if show_med:
            bg_m, bd_m, fg_m = ("rgba(239, 68, 68, 0.10)", "#EF4444", "#FCA5A5") if is_dark else ("#FEF2F2", "#DC2626", "#B91C1C")
        else:
            bg_m, bd_m, fg_m = pal.bg_surface, pal.border, pal.text_primary
        self.box_medication.setStyleSheet(f"QFrame {{ background-color: {bg_m}; border: 1.2px solid {bd_m}; border-radius: 10px; }}")
        self.lbl_medication_title.setStyleSheet(f"color: {fg_m}; font-size: 12px; font-weight: bold; border: none; background: transparent;")

        if show_allergy or show_med:
            self.lbl_med_hint.setText("جزئیات آلرژی و دارو پس از فعال‌سازی باز شده است")
        else:
            self.lbl_med_hint.setText("با کلیک روی آلرژی یا محدودیت دارویی، کادر توضیحاتش باز می‌شود")

    def _count_active_medical_alerts(self) -> int:
        count = 0
        from PyQt6.QtGui import QIcon
        for chip in (self.chk_hypertension, self.chk_diabetes, self.chk_heart, self.chk_allergy, self.chk_medication):
            if chip.isChecked():
                count += 1
        return count

    def _count_active_joint_injuries(self) -> int:
        return sum(1 for key in ("knee", "back", "shoulder", "wrist") if self._joint_inputs[key].toPlainText().strip())

    def _update_risk_summary(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(getattr(pal, "is_dark", True))

        med_count = self._count_active_medical_alerts()
        joint_count = self._count_active_joint_injuries()
        total_alerts = med_count + joint_count

        if total_alerts == 0:
            bar_bg = "rgba(16, 185, 129, 0.08)" if is_dark else "#ECFDF5"
            bar_bd = "#10B981"
            accent_c = "#10B981" if is_dark else "#059669"
            self.lbl_risk_icon.setPixmap(_render_vector_pixmap("check_circle", accent_c, 26))
        else:
            if joint_count > 0 or med_count >= 2:
                bar_bg = "rgba(245, 158, 11, 0.08)" if is_dark else "#FFFBEB"
                bar_bd = "#F59E0B"
                accent_c = "#F59E0B" if is_dark else "#D97706"
            else:
                bar_bg = "rgba(245, 158, 11, 0.06)" if is_dark else "#FFFBEB"
                bar_bd = "#F59E0B"
                accent_c = "#F59E0B" if is_dark else "#D97706"
            self.lbl_risk_icon.setPixmap(_render_vector_pixmap("warning", accent_c, 26))

        self.risk_bar.setStyleSheet(
            f"QFrame#hrRiskBar {{ "
            f"background-color: {bar_bg}; border: 1.5px solid {bar_bd}; "
            f"border-right: 5px solid {accent_c}; border-radius: 12px; }}"
        )

        # Medical alerts badge
        self.lbl_med_alerts_badge.setText(f"{_to_fa_digits(med_count)} هشدار پزشکی")
        if med_count > 0:
            mb_bg, mb_fg, mb_bd = ("rgba(245, 158, 11, 0.16)", "#FCD34D", "#F59E0B") if is_dark else ("#FEF3C7", "#B45309", "#D97706")
        else:
            mb_bg, mb_fg, mb_bd = ("rgba(16, 185, 129, 0.14)", "#6EE7B7", "#10B981") if is_dark else ("#D1FAE5", "#047857", "#10B981")
        self.lbl_med_alerts_badge.setStyleSheet(
            f"background-color: {mb_bg}; color: {mb_fg}; border: 1px solid {mb_bd}; "
            f"border-radius: 12px; padding: 0px 10px; font-size: 11px; font-weight: bold;"
        )

        # Joint injuries badge
        self.lbl_joint_alerts_badge.setText(f"{_to_fa_digits(joint_count)} آسیب مفصلی")
        if joint_count > 0:
            jb_bg, jb_fg, jb_bd = ("rgba(239, 68, 68, 0.16)", "#FCA5A5", "#EF4444") if is_dark else ("#FEE2E2", "#B91C1C", "#DC2626")
        else:
            jb_bg, jb_fg, jb_bd = ("rgba(16, 185, 129, 0.14)", "#6EE7B7", "#10B981") if is_dark else ("#D1FAE5", "#047857", "#10B981")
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
        for cb in (self.chk_hypertension, self.chk_diabetes, self.chk_heart, self.chk_allergy, self.chk_medication):
            cb.blockSignals(block)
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
        return {
            "has_hypertension": bool(self.chk_hypertension.isChecked()),
            "has_diabetes": bool(self.chk_diabetes.isChecked()),
            "has_heart_issue": bool(self.chk_heart.isChecked()),
            "has_allergy": bool(self.chk_allergy.isChecked()),
            "has_medication_restriction": bool(self.chk_medication.isChecked()),
            "allergy_details": self.txt_allergy.toPlainText().strip(),
            "medication_restriction_details": self.txt_medication_restriction.toPlainText().strip(),
            "other_medical": self.txt_other_med.toPlainText().strip(),
            "knee_injury": self.txt_knee.toPlainText().strip(),
            "back_injury": self.txt_back.toPlainText().strip(),
            "shoulder_injury": self.txt_shoulder.toPlainText().strip(),
            "wrist_injury": self.txt_wrist.toPlainText().strip(),
            "other_injuries": self.txt_other_injuries.toPlainText().strip(),
            "exercise_limitations": self.txt_limitations.toPlainText().strip(),
            "trainer_notes": self.txt_notes.toPlainText().strip(),
        }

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
        self._block_form_signals(True)
        try:
            self.chk_hypertension.setChecked(bool(payload.get("has_hypertension", False)))
            self.chk_diabetes.setChecked(bool(payload.get("has_diabetes", False)))
            self.chk_heart.setChecked(bool(payload.get("has_heart_issue", False)))
            self.chk_allergy.setChecked(bool(payload.get("has_allergy", False)))
            self.chk_medication.setChecked(bool(payload.get("has_medication_restriction", False)))
            self.txt_allergy.setText(payload.get("allergy_details", "") or "")
            self.txt_medication_restriction.setText(payload.get("medication_restriction_details", "") or "")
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
            if ctx:
                ctx.__exit__(None, None, None)
        self._style_toggle_chips()
        self._style_medical_detail_boxes()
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
        self._block_form_signals(True)
        try:
            self.chk_hypertension.setChecked(bool(rec.has_hypertension) if rec else False)
            self.chk_diabetes.setChecked(bool(rec.has_diabetes) if rec else False)
            self.chk_heart.setChecked(bool(rec.has_heart_issue) if rec else False)
            self.chk_allergy.setChecked(bool(getattr(rec, "has_allergy", False)) if rec else False)
            self.chk_medication.setChecked(bool(getattr(rec, "has_medication_restriction", False)) if rec else False)
            self.txt_allergy.setText((getattr(rec, "allergy_details", None) or "") if rec else "")
            self.txt_medication_restriction.setText((getattr(rec, "medication_restriction_details", None) or "") if rec else "")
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
            if ctx:
                ctx.__exit__(None, None, None)

        self.saved_data = self._get_current_form_data()
        self.btn_save.setEnabled(False)
        self.btn_reset.setEnabled(False)
        self._style_toggle_chips()
        self._style_medical_detail_boxes()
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
                lines.append(f"  • فشار خون بالا: {'بله' if rec and rec.has_hypertension else 'خیر'}")
                lines.append(f"  • دیابت: {'بله' if rec and rec.has_diabetes else 'خیر'}")
                lines.append(f"  • بیماری قلبی-عروقی: {'بله' if rec and rec.has_heart_issue else 'خیر'}")
                lines.append(f"  • آلرژی / حساسیت: {'بله' if rec and getattr(rec, 'has_allergy', False) else 'خیر'} ({getattr(rec, 'allergy_details', None) or 'بدون توضیح'})")
                lines.append(f"  • محدودیت دارویی: {'بله' if rec and getattr(rec, 'has_medication_restriction', False) else 'خیر'} ({getattr(rec, 'medication_restriction_details', None) or 'بدون توضیح'})")
                lines.append(f"  • سایر بیماری‌ها، حساسیت‌ها یا داروهای خاص: {(rec.other_medical if rec and rec.other_medical else 'موردی ثبت نشده است')}")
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
