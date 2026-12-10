import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QTextEdit, QPushButton,
    QMessageBox, QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView, QDialog, QLineEdit, QFileDialog, QScrollArea,
    QGraphicsView, QGraphicsScene, QGraphicsPixmapItem, QFrame
)
from PyQt6.QtGui import QPixmap, QKeySequence, QShortcut
from PyQt6.QtCore import Qt, QTimer
from nemov.services.member_service import MemberService
from nemov.views.components.undo_delete_banner import UndoDeleteBanner
from nemov.views.components.draft_banner import DraftBanner
from nemov.utils.theme_manager import ThemeManager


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
        from nemov.utils.theme_manager import ThemeManager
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

        # Header Row: Title & Page Indicator
        header = QHBoxLayout()
        lbl_title = QLabel(f"📑 {self.title_str}")
        lbl_title.setObjectName("h2")

        pal = ThemeManager.get_current_palette()
        e_bg, e_fg, e_bd, _ = ThemeManager.get_tone_colors("emerald", pal)
        self.lbl_page_info = QLabel("صفحه ۱ از ۱")
        self.lbl_page_info.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {e_fg}; background: {e_bg}; border: 1px solid {e_bd}; padding: 4px 12px; border-radius: 12px;")

        header.addWidget(lbl_title)
        header.addStretch()
        header.addWidget(self.lbl_page_info)
        layout.addLayout(header)

        # Toolbar Row: Zoom & Page Navigation Controls
        toolbar = QFrame()
        toolbar.setStyleSheet(f"background-color: {pal.bg_card}; border: 1px solid {pal.border}; border-radius: 8px; padding: 4px;")
        layout_tool = QHBoxLayout(toolbar)
        layout_tool.setSpacing(8)

        # Zoom Controls
        btn_zoom_in = QPushButton("🔍➕ بزرگ‌نمایی")
        btn_zoom_in.setObjectName("secondary_button")
        btn_zoom_in.clicked.connect(self.zoom_in)

        btn_zoom_out = QPushButton("🔍➖ کوچک‌نمایی")
        btn_zoom_out.setObjectName("secondary_button")
        btn_zoom_out.clicked.connect(self.zoom_out)

        btn_zoom_fit = QPushButton("↔️ تنظیم در کادر")
        btn_zoom_fit.setObjectName("secondary_button")
        btn_zoom_fit.clicked.connect(self.fit_in_view)

        # Navigation Controls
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

        # Graphics View Area for Image Display
        self.scene = QGraphicsScene(self)
        self.view = ZoomableGraphicsView(self)
        self.view.setScene(self.scene)
        self.pixmap_item = QGraphicsPixmapItem()
        self.scene.addItem(self.pixmap_item)

        layout.addWidget(self.view)

        # Notes Row (if any)
        if self.notes_str:
            lbl_notes = QLabel(f"💬 توضیحات مربی: {self.notes_str}")
            lbl_notes.setWordWrap(True)
            lbl_notes.setStyleSheet(f"color: {pal.text_primary}; font-size: 12px; background-color: {pal.bg_surface}; border: 1px solid {pal.border_light}; padding: 8px 12px; border-radius: 6px;")
            layout.addWidget(lbl_notes)

        # Footer Row with Close Button
        footer = QHBoxLayout()
        btn_close = QPushButton("بستن")
        btn_close.setObjectName("secondary_button")
        btn_close.setFixedWidth(100)
        btn_close.clicked.connect(self.accept)

        footer.addStretch()
        footer.addWidget(btn_close)
        layout.addLayout(footer)

        # Shortcuts for Next/Prev page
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
        self.selected_files = []  # List of selected file paths
        self.setWindowTitle("افزودن مدرک / آزمایش پزشکی جدید")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(520, 480)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        # Title Input
        lbl_title = QLabel("عنوان مدرک یا آزمایش:")
        self.txt_title = QLineEdit()
        self.txt_title.setPlaceholderText("مثلاً: آزمایش خون کامل CBC (۲ صفحه)، MRI زانو...")

        # File Selection Area
        lbl_file = QLabel("فایل‌ها / عکس‌های مدرک پزشکی:")
        
        row_file_btn = QHBoxLayout()
        btn_choose = QPushButton("📂 انتخاب عکس‌ها / صفحات مدرک")
        btn_choose.setObjectName("secondary_button")
        btn_choose.clicked.connect(self.choose_files)
        row_file_btn.addWidget(btn_choose)
        row_file_btn.addStretch()

        # Selected Pages Table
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

        # Notes Input
        lbl_notes = QLabel("توضیحات تکمیلی مربی (اختیاری):")
        self.txt_notes = QTextEdit()
        self.txt_notes.setPlaceholderText("توضیحات مربی در مورد نتیجه آزمایش یا مدرک...")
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

        # Buttons Row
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


class HealthRecordView(QWidget):
    def __init__(self, member_id: int, parent=None):
        super().__init__(parent)
        self.member_id = member_id
        self.saved_data = {}
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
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
        self.load_data()
        self.load_documents()

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)

        # Scroll Area Container
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setSpacing(15)
        layout.setContentsMargins(15, 15, 15, 15)

        self.draft_banner = DraftBanner(self)
        self.draft_banner.discard_clicked.connect(self.revert_changes)
        self.draft_banner.dismiss_clicked.connect(self._draft_binder.dismiss_banner)
        layout.addWidget(self.draft_banner)

        # Medical History Group
        group_med = QGroupBox("📋 سابقه پزشکی و بیماری‌های خاص")
        layout_med = QVBoxLayout(group_med)
        
        row_cb = QHBoxLayout()
        self.cb_hypertension = QCheckBox("فشار خون بالا")
        self.cb_diabetes = QCheckBox("دیابت")
        self.cb_heart = QCheckBox("مشکلات قلبی-عروقی")
        self.cb_allergy = QCheckBox("آلرژی / حساسیت")
        self.cb_medication_restriction = QCheckBox("محدودیت دارویی")
        row_cb.addWidget(self.cb_hypertension)
        row_cb.addWidget(self.cb_diabetes)
        row_cb.addWidget(self.cb_heart)
        row_cb.addWidget(self.cb_allergy)
        row_cb.addWidget(self.cb_medication_restriction)
        layout_med.addLayout(row_cb)

        row_allergy_med = QHBoxLayout()
        self.txt_allergy = QTextEdit()
        self.txt_allergy.setPlaceholderText("مثلاً: حساسیت به لاکتوز، بادام‌زمینی، دارو یا گرده...")
        self.txt_allergy.setMaximumHeight(55)

        self.txt_medication_restriction = QTextEdit()
        self.txt_medication_restriction.setPlaceholderText("مثلاً: منع مصرف کافئین/مکمل خاص، تداخل با دارو...")
        self.txt_medication_restriction.setMaximumHeight(55)

        row_allergy_med.addWidget(QLabel("جزئیات آلرژی:"))
        row_allergy_med.addWidget(self.txt_allergy)
        row_allergy_med.addWidget(QLabel("محدودیت دارویی:"))
        row_allergy_med.addWidget(self.txt_medication_restriction)
        layout_med.addLayout(row_allergy_med)

        layout_med.addWidget(QLabel("توضیحات سایر بیماری‌ها:"))
        self.txt_other_med = QTextEdit()
        self.txt_other_med.setMaximumHeight(60)
        layout_med.addWidget(self.txt_other_med)
        layout.addWidget(group_med)

        # Injury History Group
        group_inj = QGroupBox("⚠️ سابقه آسیب‌دیدگی مفاصل و عضلات")
        layout_inj = QVBoxLayout(group_inj)

        row_inj1 = QHBoxLayout()
        self.txt_knee = QTextEdit()
        self.txt_knee.setPlaceholderText("مثلاً: آسیب رباط صلیبی زانوی راست...")
        self.txt_knee.setMaximumHeight(50)
        
        self.txt_back = QTextEdit()
        self.txt_back.setPlaceholderText("مثلاً: فتق دیسک مهره L4-L5...")
        self.txt_back.setMaximumHeight(50)

        row_inj1.addWidget(QLabel("آسیب زانو:"))
        row_inj1.addWidget(self.txt_knee)
        row_inj1.addWidget(QLabel("دیسک و کمر:"))
        row_inj1.addWidget(self.txt_back)
        layout_inj.addLayout(row_inj1)

        row_inj2 = QHBoxLayout()
        self.txt_shoulder = QTextEdit()
        self.txt_shoulder.setPlaceholderText("مثلاً: التهاب تاندون شانه چپ...")
        self.txt_shoulder.setMaximumHeight(50)

        self.txt_wrist = QTextEdit()
        self.txt_wrist.setPlaceholderText("مثلاً: سندروم تونل کارپال مچ...")
        self.txt_wrist.setMaximumHeight(50)

        row_inj2.addWidget(QLabel("آسیب شانه:"))
        row_inj2.addWidget(self.txt_shoulder)
        row_inj2.addWidget(QLabel("آسیب مچ:"))
        row_inj2.addWidget(self.txt_wrist)
        layout_inj.addLayout(row_inj2)

        layout.addWidget(group_inj)

        # Limitations & Warnings
        group_lim = QGroupBox("🛑 محدودیت‌های ورزشی و هشدارهای مربی")
        layout_lim = QVBoxLayout(group_lim)
        
        self.txt_limitations = QTextEdit()
        self.txt_limitations.setPlaceholderText("حرکاتی که به هیچ عنوان نباید تجویز شوند...")
        self.txt_limitations.setMaximumHeight(60)
        
        layout_lim.addWidget(QLabel("محدودیت‌های صریح حرکتی:"))
        layout_lim.addWidget(self.txt_limitations)
        layout.addWidget(group_lim)

        # Save & Revert Health Record Buttons
        row_save = QHBoxLayout()
        row_save.setSpacing(12)

        self.btn_save = QPushButton("💾 ثبت و بروزرسانی سوابق پزشکی")
        self.btn_save.setFixedHeight(40)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self.save_data)
        row_save.addWidget(self.btn_save)

        self.btn_reset = QPushButton("🔄 بازنشانی / لغو تغییرات")
        self.btn_reset.setFixedHeight(40)
        self.btn_reset.setObjectName("secondary_button")
        self.btn_reset.setEnabled(False)
        self.btn_reset.clicked.connect(self.revert_changes)
        row_save.addWidget(self.btn_reset)
        row_save.addStretch()

        layout.addLayout(row_save)

        # Connect signals for tracking changes (dirty state)
        self.cb_hypertension.stateChanged.connect(self._check_dirty_state)
        self.cb_diabetes.stateChanged.connect(self._check_dirty_state)
        self.cb_heart.stateChanged.connect(self._check_dirty_state)
        self.cb_allergy.stateChanged.connect(self._check_dirty_state)
        self.cb_medication_restriction.stateChanged.connect(self._check_dirty_state)

        self.txt_allergy.textChanged.connect(lambda: self._sync_checkbox_from_text(self.txt_allergy, self.cb_allergy))
        self.txt_medication_restriction.textChanged.connect(
            lambda: self._sync_checkbox_from_text(self.txt_medication_restriction, self.cb_medication_restriction)
        )

        self.txt_other_med.textChanged.connect(self._check_dirty_state)
        self.txt_knee.textChanged.connect(self._check_dirty_state)
        self.txt_back.textChanged.connect(self._check_dirty_state)
        self.txt_shoulder.textChanged.connect(self._check_dirty_state)
        self.txt_wrist.textChanged.connect(self._check_dirty_state)
        self.txt_limitations.textChanged.connect(self._check_dirty_state)

        # Medical Documents & Tests Group
        group_docs = QGroupBox("📁 اسناد، آزمایش‌ها و مدارک پزشکی ثبت‌شده")
        layout_docs = QVBoxLayout(group_docs)

        row_docs_top = QHBoxLayout()
        self.lbl_docs_count = QLabel("مدارک پزشکی ثبت‌شده:")
        self.lbl_docs_count.setStyleSheet("font-weight: bold;")

        btn_export_zip = QPushButton("📦 خروجی مدارک و نظرات (ZIP)")
        btn_export_zip.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                font-weight: bold;
                padding: 8px 16px;
                border-radius: 6px;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #047857;
            }
        """)
        btn_export_zip.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_export_zip.setFixedHeight(36)
        btn_export_zip.setFixedWidth(230)
        btn_export_zip.clicked.connect(self.export_medical_package)

        btn_add_doc = QPushButton("➕ افزودن مدرک / آزمایش جدید")
        btn_add_doc.setObjectName("secondary_button")
        btn_add_doc.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_doc.setFixedHeight(36)
        btn_add_doc.setFixedWidth(230)
        btn_add_doc.clicked.connect(self.open_add_doc_dialog)

        row_docs_top.addWidget(self.lbl_docs_count)
        row_docs_top.addStretch()
        row_docs_top.addWidget(btn_export_zip)
        row_docs_top.addWidget(btn_add_doc)
        layout_docs.addLayout(row_docs_top)

        self.undo_banner = UndoDeleteBanner(self)
        layout_docs.addWidget(self.undo_banner)

        # Table for Medical Documents
        self.table_docs = QTableWidget(0, 5)
        self.table_docs.setHorizontalHeaderLabels(["عنوان مدرک / آزمایش", "تاریخ ثبت", "توضیحات تکمیلی", "مشاهده مدرک", "حذف"])
        self.table_docs.verticalHeader().setDefaultSectionSize(45)
        self.table_docs.setMinimumHeight(200)

        header_d = self.table_docs.horizontalHeader()
        header_d.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table_docs.setColumnWidth(0, 220)
        header_d.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.table_docs.setColumnWidth(1, 100)
        header_d.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header_d.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table_docs.setColumnWidth(3, 110)
        header_d.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table_docs.setColumnWidth(4, 70)

        layout_docs.addWidget(self.table_docs)
        layout.addWidget(group_docs)

        scroll_area.setWidget(container)
        main_layout.addWidget(scroll_area)

    def _sync_checkbox_from_text(self, text_edit: QTextEdit, checkbox: QCheckBox):
        if text_edit.toPlainText().strip() and not checkbox.isChecked():
            checkbox.blockSignals(True)
            checkbox.setChecked(True)
            checkbox.blockSignals(False)
        self._check_dirty_state()

    def _block_form_signals(self, block: bool):
        for cb in (self.cb_hypertension, self.cb_diabetes, self.cb_heart, self.cb_allergy, self.cb_medication_restriction):
            cb.blockSignals(block)
        for txt in (self.txt_allergy, self.txt_medication_restriction, self.txt_other_med, self.txt_knee, self.txt_back, self.txt_shoulder, self.txt_wrist, self.txt_limitations):
            txt.blockSignals(block)

    def _get_current_form_data(self) -> dict:
        return {
            "has_hypertension": bool(self.cb_hypertension.isChecked()),
            "has_diabetes": bool(self.cb_diabetes.isChecked()),
            "has_heart_issue": bool(self.cb_heart.isChecked()),
            "has_allergy": bool(self.cb_allergy.isChecked()),
            "has_medication_restriction": bool(self.cb_medication_restriction.isChecked()),
            "allergy_details": self.txt_allergy.toPlainText().strip(),
            "medication_restriction_details": self.txt_medication_restriction.toPlainText().strip(),
            "other_medical": self.txt_other_med.toPlainText().strip(),
            "knee_injury": self.txt_knee.toPlainText().strip(),
            "back_injury": self.txt_back.toPlainText().strip(),
            "shoulder_injury": self.txt_shoulder.toPlainText().strip(),
            "wrist_injury": self.txt_wrist.toPlainText().strip(),
            "exercise_limitations": self.txt_limitations.toPlainText().strip()
        }

    def has_unfinished_work(self) -> bool:
        if not getattr(self, "saved_data", None):
            return False
        return self._get_current_form_data() != self.saved_data

    def get_active_draft_id(self) -> str:
        return self._draft_binder.draft_id if hasattr(self, "_draft_binder") else f"health_record_m{self.member_id}"

    def _get_draft_meta(self) -> dict:
        m_name = ""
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
            self.cb_hypertension.setChecked(bool(payload.get("has_hypertension", False)))
            self.cb_diabetes.setChecked(bool(payload.get("has_diabetes", False)))
            self.cb_heart.setChecked(bool(payload.get("has_heart_issue", False)))
            self.cb_allergy.setChecked(bool(payload.get("has_allergy", False)))
            self.cb_medication_restriction.setChecked(bool(payload.get("has_medication_restriction", False)))
            self.txt_allergy.setText(payload.get("allergy_details", "") or "")
            self.txt_medication_restriction.setText(payload.get("medication_restriction_details", "") or "")
            self.txt_other_med.setText(payload.get("other_medical", "") or "")
            self.txt_knee.setText(payload.get("knee_injury", "") or "")
            self.txt_back.setText(payload.get("back_injury", "") or "")
            self.txt_shoulder.setText(payload.get("shoulder_injury", "") or "")
            self.txt_wrist.setText(payload.get("wrist_injury", "") or "")
            self.txt_limitations.setText(payload.get("exercise_limitations", "") or "")
        finally:
            self._block_form_signals(False)
            if ctx:
                ctx.__exit__(None, None, None)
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
            self.cb_hypertension.setChecked(bool(rec.has_hypertension) if rec else False)
            self.cb_diabetes.setChecked(bool(rec.has_diabetes) if rec else False)
            self.cb_heart.setChecked(bool(rec.has_heart_issue) if rec else False)
            self.cb_allergy.setChecked(bool(getattr(rec, "has_allergy", False)) if rec else False)
            self.cb_medication_restriction.setChecked(bool(getattr(rec, "has_medication_restriction", False)) if rec else False)
            self.txt_allergy.setText((getattr(rec, "allergy_details", None) or "") if rec else "")
            self.txt_medication_restriction.setText((getattr(rec, "medication_restriction_details", None) or "") if rec else "")
            self.txt_other_med.setText((rec.other_medical or "") if rec else "")
            self.txt_knee.setText((rec.knee_injury or "") if rec else "")
            self.txt_back.setText((rec.back_injury or "") if rec else "")
            self.txt_shoulder.setText((rec.shoulder_injury or "") if rec else "")
            self.txt_wrist.setText((rec.wrist_injury or "") if rec else "")
            self.txt_limitations.setText((rec.exercise_limitations or "") if rec else "")
        finally:
            self._block_form_signals(False)
            if ctx:
                ctx.__exit__(None, None, None)

        self.saved_data = self._get_current_form_data()
        is_dirty = False
        self.btn_save.setEnabled(is_dirty)
        self.btn_reset.setEnabled(is_dirty)

    def load_documents(self):
        docs = MemberService.get_medical_documents(self.member_id)
        self.lbl_docs_count.setText(f"مدارک پزشکی ثبت‌شده: ({len(docs)} مورد)")
        self.table_docs.setRowCount(0)

        for doc in docs:
            row = self.table_docs.rowCount()
            self.table_docs.insertRow(row)

            pages_count = len(doc.file_paths_list)
            title_text = f"{doc.title} ({pages_count} صفحه)" if pages_count > 1 else doc.title

            # Title
            item_title = QTableWidgetItem(title_text)
            item_title.setData(Qt.ItemDataRole.UserRole, doc.id)
            item_title.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

            # Date
            item_date = QTableWidgetItem(doc.created_at_shamsi or "-")
            item_date.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            # Notes
            item_notes = QTableWidgetItem(doc.notes or "-")
            item_notes.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

            # View Media Button
            btn_view = QPushButton("👁️ مشاهده")
            btn_view.setFixedWidth(90)
            btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_view.clicked.connect(lambda _, d=doc: self.view_document(d))

            # Delete Button
            btn_del = QPushButton("🗑️")
            btn_del.setObjectName("danger_button")
            btn_del.setFixedWidth(50)
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.clicked.connect(lambda _, d=doc: self.delete_document(d.id))

            self.table_docs.setItem(row, 0, item_title)
            self.table_docs.setItem(row, 1, item_date)
            self.table_docs.setItem(row, 2, item_notes)
            self.table_docs.setCellWidget(row, 3, btn_view)
            self.table_docs.setCellWidget(row, 4, btn_del)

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
        for r in range(self.table_docs.rowCount() - 1, -1, -1):
            it = self.table_docs.item(r, 0)
            if it and it.data(Qt.ItemDataRole.UserRole) == doc_id:
                doc_title = it.text() or doc_title
                self.table_docs.hideRow(r)

        def commit_delete(ids):
            for did in ids:
                try:
                    MemberService.delete_medical_document(did)
                except Exception as e:
                    QMessageBox.critical(self, "خطا", f"خطا در حذف مدرک پزشکی: {str(e)}")
            self.load_documents()

        def undo_delete(_ids):
            self.load_documents()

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
                lines.append("")
                lines.append("◄ محدودیت‌های صریح حرکتی و هشدارهای مربی:")
                lines.append(f"  {(rec.exercise_limitations if rec and rec.exercise_limitations else 'محدودیت خاصی توسط مربی ثبت نشده است')}")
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

                from nemov.services.branding_service import BrandingService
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
