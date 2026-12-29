import os
import time
from pathlib import Path
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QMessageBox, QGroupBox, QGridLayout, QFrame, QDialog, QScrollArea, QProgressBar, QInputDialog, QCheckBox, QAbstractItemView, QTabWidget
)
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QTimer, QThread, QPoint
from PyQt6.QtGui import QPixmap, QColor, QBrush
try:
    from PyQt6 import sip as _sip
except ImportError:
    _sip = None
import config
from nemov.services.backup_service import BackupService
from nemov.auth.authentication import (
    CurrentUser, update_trainer_profile, delete_trainer_account, get_all_trainers
)
from nemov.views.components.jalali_calendar_widget import JalaliDatePicker
from nemov.views.components.undo_delete_banner import UndoDeleteBanner
from nemov.utils.image_utils import get_circular_pixmap, resolve_image_path
from nemov.utils.theme_manager import ThemeManager
from nemov.views.trainer_register_dialog import _make_eye_icon
from nemov.views.components.telegram_assistant_dialog import (
    TelegramAssistantDialog,
    make_telegram_icon,
)


class CloudBackupThread(QThread):
    progress_signal = pyqtSignal(int, str)
    finished_signal = pyqtSignal(bool, str)

    def __init__(self, phone: str, trainer_name: str, sync_videos: bool = False):
        super().__init__()
        self.phone = phone
        self.trainer_name = trainer_name
        self.sync_videos = sync_videos

    def run(self):
        try:
            from nemov.services.cloud_sync_service import can_use_cloud_media, sync_database_with_cloud

            succ = 0
            if self.sync_videos and can_use_cloud_media():
                self.progress_signal.emit(10, "در حال بررسی ویدیوها و رسانه‌های جدید...")
                from nemov.services.cloud_sync_service import sync_all_pending_exercise_media

                def on_sync_progress(idx, total, name):
                    pct = 12 + int((idx / max(1, total)) * 55)
                    self.progress_signal.emit(pct, f"در حال بارگذاری ویدیوی «{name}» ({idx}/{total})...")

                succ, fail, errors = sync_all_pending_exercise_media(progress_callback=on_sync_progress)
                time.sleep(0.2)
                self.progress_signal.emit(70, "در حال اتصال به سرور جهت همگام‌سازی پایگاه‌داده...")
            else:
                self.progress_signal.emit(15, "در حال آماده‌سازی و استخراج پایگاه‌داده...")
                time.sleep(0.2)
                self.progress_signal.emit(45, "در حال بررسی همگام‌سازی با سرور نِمُو...")

            time.sleep(0.2)
            self.progress_signal.emit(75, "در حال همگام‌سازی و بارگذاری اطلاعات در سرور...")
            res = sync_database_with_cloud(
                trainer_phone=self.phone,
                trainer_name=self.trainer_name,
                mode="push",
            )
            success = bool(res.get("ok"))
            msg = str(res.get("message") or "")
            if success:
                final_msg = f"همگام‌سازی {succ} ویدیو انجام شد و {msg}" if (self.sync_videos and succ > 0) else msg
                self.progress_signal.emit(100, "همگام‌سازی ابری با موفقیت تکمیل شد.")
                self.finished_signal.emit(True, final_msg)
            else:
                self.finished_signal.emit(False, msg or "خطا در همگام‌سازی ابری.")
        except Exception as e:
            self.finished_signal.emit(False, str(e))


class BackupView(QWidget):
    account_deleted_signal = pyqtSignal()
    back_requested = pyqtSignal()
    notifications_changed_signal = pyqtSignal()
    branding_changed_signal = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.selected_photo_path = None
        self._prog_state = "running"
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.timeout.connect(self._relayout_theme_grids)
        self.init_ui()
        self._apply_theme_style()
        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    def _schedule_relayout_theme_grids(self):
        if _sip is not None and _sip.isdeleted(self):
            return
        if hasattr(self, "_relayout_timer"):
            self._relayout_timer.start(0)

    def _on_theme_changed(self, _theme_key: str):
        if _sip is not None and _sip.isdeleted(self):
            return
        self._apply_theme_style()
        if hasattr(self, "theme_cards") and _theme_key:
            for cid, c_card in self.theme_cards.items():
                if c_card.is_selected != (cid == _theme_key):
                    c_card.set_selected(cid == _theme_key)
        self._schedule_relayout_theme_grids()

    def _apply_progress_theme(self, pal=None):
        if pal is None:
            pal = ThemeManager.get_current_palette()
        state = getattr(self, "_prog_state", "running")
        if hasattr(self, "progress_card"):
            self.progress_card.setStyleSheet(f"""
                QFrame#progressCard {{
                    background-color: {pal.bg_surface};
                    border: 1.5px solid #DC2626;
                    border-radius: 8px;
                    padding: 8px 12px;
                }}
            """)
        if hasattr(self, "lbl_prog_title"):
            if state == "success":
                t_col = "#10B981" if pal.is_dark else "#047857"
            elif state == "error":
                t_col = "#EF4444" if pal.is_dark else "#B91C1C"
            else:
                t_col = "#F87171" if pal.is_dark else "#B91C1C"
            self.lbl_prog_title.setStyleSheet(
                f"font-weight: bold; font-size: 13px; color: {t_col}; "
                "font-family: 'Segoe UI Emoji', 'Noto Color Emoji', 'Vazirmatn', sans-serif;"
            )
        if hasattr(self, "btn_prog_close"):
            self.btn_prog_close.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {pal.text_muted}; border: none; font-size: 13px; font-weight: bold; padding: 0px; margin: 0px; }} "
                f"QPushButton:hover {{ color: {pal.text_primary}; }}"
            )
        if hasattr(self, "lbl_prog_detail"):
            self.lbl_prog_detail.setStyleSheet(f"color: {pal.text_secondary}; font-size: 11px;")
        if hasattr(self, "lbl_prog_notice"):
            self.lbl_prog_notice.setStyleSheet(f"color: {pal.text_muted}; font-size: 10px;")
        if hasattr(self, "backup_progress_bar"):
            if state == "success":
                self.backup_progress_bar.setStyleSheet(f"""
                    QProgressBar {{ border: 1px solid #059669; border-radius: 6px; background-color: {pal.bg_card}; text-align: center; color: {pal.text_primary}; font-weight: bold; font-size: 11px; }}
                    QProgressBar::chunk {{ background-color: #10B981; border-radius: 5px; }}
                """)
            else:
                self.backup_progress_bar.setStyleSheet(f"""
                    QProgressBar {{
                        border: 1px solid {pal.border};
                        border-radius: 6px;
                        background-color: {pal.bg_card};
                        text-align: center;
                        color: {pal.text_primary};
                        font-weight: bold;
                        font-size: 11px;
                    }}
                    QProgressBar::chunk {{
                        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #991B1B, stop:0.5 #DC2626, stop:1 #EF4444);
                        border-radius: 5px;
                    }}
                """)

    def _apply_theme_style(self):
        pal = ThemeManager.get_current_palette()
        sec_btn_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 6px;
                font-weight: bold;
                font-size: 12px;
                padding: 0 12px;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
            QPushButton:disabled {{
                background-color: {pal.bg_surface};
                color: {pal.text_muted};
                border: 1px solid {pal.border_light};
            }}
        """
        card_frame_qss = f"""
            QFrame {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border};
                border-radius: 8px;
                padding: 4px;
            }}
        """
        b_bg, b_fg, b_bd, b_hv = ThemeManager.get_tone_colors("blue", pal)
        r_bg, r_fg, r_bd, r_hv = ThemeManager.get_tone_colors("rose", pal)
        e_bg, e_fg, _, _ = ThemeManager.get_tone_colors("emerald", pal)

        del_sel_qss = f"""
            QPushButton {{
                background-color: {r_bg};
                color: {r_fg};
                border: 1px solid {r_bd};
                border-radius: 6px;
                font-weight: bold;
                font-size: 12px;
                padding: 0 10px;
            }}
            QPushButton:hover {{
                background-color: {r_hv};
                color: #FFFFFF;
            }}
        """
        del_all_fg = "#EF4444" if pal.is_dark else "#DC2626"
        del_all_qss = f"""
            QPushButton {{
                background-color: transparent;
                color: {del_all_fg};
                border: 1px solid #DC2626;
                border-radius: 6px;
                font-weight: bold;
                font-size: 12px;
                padding: 0 10px;
            }}
            QPushButton:hover {{
                background-color: #DC2626;
                color: #FFFFFF;
            }}
        """

        # Tab 1: Profile
        if hasattr(self, "lbl_trainer_photo") and not self.selected_photo_path:
            self.lbl_trainer_photo.setStyleSheet(
                f"border: 1px solid {pal.border}; border-radius: 36px; color: {pal.text_muted}; "
                f"font-size: 11px; font-weight: bold; padding: 4px;"
            )
        if hasattr(self, "lbl_adm_desc"):
            self.lbl_adm_desc.setStyleSheet(f"color: {pal.text_secondary}; font-size: 13px;")
        if hasattr(self, "telegram_assistant_card"):
            tg_bg = "#0C2130" if pal.is_dark else "#F0F9FF"
            tg_bd = "#1E5B7D" if pal.is_dark else "#BAE6FD"
            self.telegram_assistant_card.setStyleSheet(
                f"QFrame#telegramAssistantCard {{ background-color: {tg_bg}; border: 1px solid {tg_bd}; border-radius: 10px; }}"
            )
            if hasattr(self, "lbl_tg_title"):
                self.lbl_tg_title.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;")
            if hasattr(self, "lbl_tg_sub"):
                self.lbl_tg_sub.setStyleSheet(f"font-size: 12px; color: {pal.text_secondary}; background: transparent; border: none;")
            if hasattr(self, "btn_telegram_assistant"):
                self.btn_telegram_assistant.setIcon(make_telegram_icon("#FFFFFF", 16))
                self.btn_telegram_assistant.setIconSize(QSize(16, 16))
                self.btn_telegram_assistant.setStyleSheet("""
                    QPushButton {
                        background-color: #229ED9;
                        color: #FFFFFF;
                        border: none;
                        border-radius: 8px;
                        padding: 0px 14px;
                        font-size: 12px;
                        font-weight: bold;
                    }
                    QPushButton:hover {
                        background-color: #1B87BA;
                    }
                    QPushButton:pressed {
                        background-color: #15709C;
                    }
                """)
            self._refresh_tg_status_pill(pal)

        # Tab 2: Backup
        for fr in (getattr(self, "backup_toolbar_frame", None), getattr(self, "backup_table_header_frame", None)):
            if fr is not None:
                fr.setStyleSheet(card_frame_qss)
        if hasattr(self, "btn_restore_cloud"):
            self.btn_restore_cloud.setStyleSheet(f"""
                QPushButton {{
                    background-color: {b_bg};
                    color: {b_fg};
                    border: 1px solid {b_bd};
                    border-radius: 6px;
                    padding: 0 12px;
                    font-weight: bold;
                    font-size: 12px;
                }}
                QPushButton:hover {{
                    background-color: {b_hv};
                    color: #FFFFFF;
                }}
            """)
        if hasattr(self, "btn_cloud_history"):
            self.btn_cloud_history.setStyleSheet(sec_btn_qss)
        if hasattr(self, "btn_restore_file"):
            self.btn_restore_file.setStyleSheet(sec_btn_qss)
        if hasattr(self, "chk_autosave"):
            self.chk_autosave.setStyleSheet(f"""
                QCheckBox {{
                    color: {b_fg};
                    font-weight: bold;
                    font-size: 11px;
                    font-family: 'Segoe UI Emoji', 'Noto Color Emoji', 'Vazirmatn', sans-serif;
                }}
                QCheckBox::indicator {{
                    width: 16px;
                    height: 16px;
                }}
            """)
        self._apply_progress_theme(pal)
        if hasattr(self, "lbl_backup_table_title"):
            self.lbl_backup_table_title.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;")
        if hasattr(self, "txt_phone"):
            self.txt_phone.setStyleSheet(
                f"QLineEdit {{ background-color: {pal.bg_surface}; color: {pal.text_primary}; "
                f"border: 1px solid {pal.border_light}; border-radius: 6px; padding: 0 8px; "
                f"font-weight: bold; }}"
            )
        if hasattr(self, "btn_change_phone"):
            self.btn_change_phone.setStyleSheet(
                f"QPushButton {{ background-color: {pal.primary}; color: #FFFFFF; "
                f"border: none; border-radius: 6px; padding: 0 10px; "
                f"font-size: 11.5px; font-weight: bold; }}"
                f"QPushButton:hover {{ opacity: 0.92; }}"
            )
        if hasattr(self, "btn_select_all_backups"):
            self.btn_select_all_backups.setStyleSheet(sec_btn_qss)
        if hasattr(self, "btn_delete_selected_backups"):
            self.btn_delete_selected_backups.setStyleSheet(del_sel_qss)
        if hasattr(self, "btn_delete_all_backups"):
            self.btn_delete_all_backups.setStyleSheet(del_all_qss)

        # Tab 3: Logs & Notifications
        for fr in (getattr(self, "logs_card", None), getattr(self, "notif_header_frame", None)):
            if fr is not None:
                fr.setStyleSheet(card_frame_qss)
        if hasattr(self, "lbl_logs_title"):
            self.lbl_logs_title.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;")
        if hasattr(self, "lbl_logs_desc"):
            self.lbl_logs_desc.setStyleSheet(f"color: {pal.text_secondary}; font-size: 11px; background: transparent; border: none;")
        for b in (getattr(self, "btn_open_logs_folder", None), getattr(self, "btn_copy_last_err", None), getattr(self, "btn_select_all_notifs", None)):
            if b is not None:
                b.setStyleSheet(sec_btn_qss)
        if hasattr(self, "lbl_notif_title"):
            self.lbl_notif_title.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;")
        if hasattr(self, "btn_delete_selected_notifs"):
            self.btn_delete_selected_notifs.setStyleSheet(del_sel_qss)
        if hasattr(self, "btn_delete_all_notifs"):
            self.btn_delete_all_notifs.setStyleSheet(del_all_qss)

        # Tab 4: Appearance & Branding
        for lbl in (getattr(self, "lbl_club_name", None), getattr(self, "lbl_club_phone", None), getattr(self, "lbl_club_address", None)):
            if lbl is not None:
                lbl.setStyleSheet(f"color: {pal.text_primary}; font-size: 12px; font-weight: bold;")
        if hasattr(self, "lbl_club_save_status"):
            self.lbl_club_save_status.setStyleSheet(f"color: {e_fg}; font-size: 11px; font-weight: bold;")
        if hasattr(self, "lbl_logo_preview"):
            self.lbl_logo_preview.setStyleSheet(f"""
                QLabel#logo_preview_box {{
                    background-color: {pal.bg_surface};
                    border: 2px solid {pal.border_light};
                    border-radius: 12px;
                    color: {pal.text_muted};
                    font-size: 26px;
                }}
            """)
        for lbl in (getattr(self, "lbl_logo_desc", None), getattr(self, "lbl_theme_desc", None)):
            if lbl is not None:
                lbl.setStyleSheet(f"color: {pal.text_secondary}; font-size: 11px;")
        for b in (getattr(self, "btn_upload_logo", None), getattr(self, "btn_reset_logo", None)):
            if b is not None:
                b.setStyleSheet(sec_btn_qss)
        for lbl in (getattr(self, "lbl_dark_section", None), getattr(self, "lbl_light_section", None)):
            if lbl is not None:
                margin_top = "12px" if lbl is getattr(self, "lbl_light_section", None) else "6px"
                lbl.setStyleSheet(f"font-size: 13px; font-weight: bold; margin-top: {margin_top}; color: {pal.text_primary};")
        if hasattr(self, "theme_filter_frame"):
            self.theme_filter_frame.setStyleSheet(f"""
                QFrame#themeFilterBar {{
                    background-color: {pal.bg_surface};
                    border: 1px solid {pal.border_light};
                    border-radius: 9px;
                    padding: 3px;
                }}
                QFrame#themeFilterBar QPushButton {{
                    background-color: transparent;
                    color: {pal.text_secondary};
                    border: none;
                    border-radius: 6px;
                    padding: 5px 14px;
                    font-size: 12px;
                    font-weight: bold;
                }}
                QFrame#themeFilterBar QPushButton:hover {{
                    background-color: {pal.btn_sec_hover};
                    color: {pal.text_primary};
                }}
                QFrame#themeFilterBar QPushButton:checked {{
                    background-color: {pal.primary};
                    color: {pal.primary_text};
                }}
            """)
        if hasattr(self, "theme_undo_banner"):
            self.theme_undo_banner.setStyleSheet(f"""
                QFrame#themeUndoBanner {{
                    background-color: {pal.bg_card};
                    border: 1.5px solid {pal.primary};
                    border-radius: 9px;
                }}
                QFrame#themeUndoBanner QLabel {{
                    color: {pal.text_primary};
                    font-size: 12px;
                    font-weight: bold;
                    background: transparent;
                }}
                QPushButton#btnThemeUndo {{
                    background-color: {pal.primary};
                    color: {pal.primary_text};
                    border: none;
                    border-radius: 6px;
                    padding: 5px 12px;
                    font-size: 12px;
                    font-weight: bold;
                }}
                QPushButton#btnThemeUndo:hover {{
                    background-color: {pal.primary_hover};
                }}
                QPushButton#btnThemeUndoClose {{
                    background-color: transparent;
                    color: {pal.text_muted};
                    border: none;
                    border-radius: 6px;
                    font-size: 13px;
                    font-weight: bold;
                    padding: 2px 6px;
                }}
                QPushButton#btnThemeUndoClose:hover {{
                    background-color: {pal.btn_sec_hover};
                    color: {pal.text_primary};
                }}
            """)
        self._refresh_logo_preview()

    def showEvent(self, event):
        super().showEvent(event)
        self.load_all_data()
        self._relayout_theme_grids()
        self._schedule_relayout_theme_grids()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout_theme_grids()

    def _on_tab_changed(self, _index: int):
        if hasattr(self, "tabs") and hasattr(self, "tab_appearance") and self.tabs.currentWidget() is self.tab_appearance:
            self._relayout_theme_grids()
            self._schedule_relayout_theme_grids()

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(10)

        # Header Title and Actions
        header_frame = QFrame()
        header_frame.setObjectName("backupHeaderCard")
        header_layout = QHBoxLayout(header_frame)
        header_layout.setContentsMargins(10, 6, 10, 6)
        header_layout.setSpacing(14)

        btn_back = QPushButton("⬅️ بازگشت به صفحه قبل")
        btn_back.setObjectName("back_button")
        btn_back.setFixedHeight(36)
        btn_back.clicked.connect(self.back_requested.emit)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("⚙️ تنظیمات سیستم، برندینگ و پشتیبان‌گیری")
        title.setObjectName("h1")
        title.setStyleSheet("font-size: 17px; font-weight: bold;")
        subtitle = QLabel("مدیریت مشخصات و امنیت مربی، تنظیمات ظاهری و برندینگ باشگاه، مرکز آرشیو و بازگردانی پشتیبان، تاریخچه اعلانات")
        subtitle.setObjectName("muted_text")
        subtitle.setStyleSheet("font-size: 11px;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)

        header_layout.addWidget(btn_back)
        header_layout.addLayout(title_box, 1)
        header_layout.addStretch()
        main_layout.addWidget(header_frame)

        self.undo_banner = UndoDeleteBanner(self)
        main_layout.addWidget(self.undo_banner)

        # Tabs
        self.tabs = QTabWidget()

        self.tab_profile = self._create_profile_tab()
        self.tab_backup = self._create_backup_tab()
        self.tab_logs_notifs = self._create_logs_notifs_tab()
        self.tab_branding = self._create_branding_tab()
        self.tab_appearance = self._create_appearance_tab()

        self.tabs.addTab(self.tab_profile, "👤  مشخصات مربی و امنیت حساب")
        self.tabs.addTab(self.tab_backup, "💾  مرکز پشتیبان‌گیری و بازگردانی دیتابیس")
        self.tabs.addTab(self.tab_logs_notifs, "🔔  تاریخچه اعلانات و لاگ‌های سیستم")
        self.tabs.addTab(self.tab_branding, "🏢  برندینگ باشگاه")
        self.tabs.addTab(self.tab_appearance, "🎨  تنظیمات ظاهری")
        self.tabs.currentChanged.connect(self._on_tab_changed)

        main_layout.addWidget(self.tabs, 1)

        # Compact Theme Undo Banner (appears briefly after switching themes)
        self._undo_prev_theme_id = None
        self._theme_undo_timer = QTimer(self)
        self._theme_undo_timer.setSingleShot(True)
        self._theme_undo_timer.setInterval(6000)
        self._theme_undo_timer.timeout.connect(self._hide_theme_undo_banner)

        self.theme_undo_banner = QFrame(self)
        self.theme_undo_banner.setObjectName("themeUndoBanner")
        undo_bar_lay = QHBoxLayout(self.theme_undo_banner)
        undo_bar_lay.setContentsMargins(14, 8, 14, 8)
        undo_bar_lay.setSpacing(10)

        self.lbl_theme_undo_msg = QLabel("")
        self.btn_theme_undo = QPushButton("↩️ بازگشت به تم قبلی")
        self.btn_theme_undo.setObjectName("btnThemeUndo")
        self.btn_theme_undo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme_undo.clicked.connect(self._on_theme_undo_clicked)

        self.btn_theme_undo_close = QPushButton("✕")
        self.btn_theme_undo_close.setObjectName("btnThemeUndoClose")
        self.btn_theme_undo_close.setFixedSize(26, 26)
        self.btn_theme_undo_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme_undo_close.setToolTip("بستن")
        self.btn_theme_undo_close.clicked.connect(self._hide_theme_undo_banner)

        undo_bar_lay.addWidget(self.lbl_theme_undo_msg, 1)
        undo_bar_lay.addWidget(self.btn_theme_undo)
        undo_bar_lay.addWidget(self.btn_theme_undo_close)
        self.theme_undo_banner.hide()
        main_layout.addWidget(self.theme_undo_banner)

        self.load_all_data()

    def _create_branding_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background-color: transparent; border: none; }")

        container = QWidget()
        container.setObjectName("branding_scroll_container")
        container.setStyleSheet("QWidget#branding_scroll_container { background: transparent; }")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(16)

        # -------------------------------------------------------------
        # GROUP 1: مشخصات باشگاه و مجموعه ورزشی
        # -------------------------------------------------------------
        club_box = QGroupBox("🏢 مشخصات باشگاه و مجموعه ورزشی")
        layout_club = QVBoxLayout(club_box)
        layout_club.setContentsMargins(16, 14, 16, 14)
        layout_club.setSpacing(10)

        grid_club = QGridLayout()
        grid_club.setHorizontalSpacing(14)
        grid_club.setVerticalSpacing(10)

        self.lbl_club_name = QLabel("نام مجموعه ورزشی:")
        self.txt_club_name = QLineEdit()
        self.txt_club_name.setPlaceholderText("مثال: باشگاه ورزشی نِمو (پیش‌فرض: نرم‌افزار مدیریت ورزشی نِمُو)")
        self.txt_club_name.setFixedHeight(34)

        self.lbl_club_phone = QLabel("شماره تماس باشگاه:")
        self.txt_club_phone = QLineEdit()
        self.txt_club_phone.setPlaceholderText("مثال: 09111234567 یا 01133221100")
        self.txt_club_phone.setFixedHeight(34)

        self.lbl_club_address = QLabel("آدرس کامل مجموعه:")
        self.txt_club_address = QLineEdit()
        self.txt_club_address.setPlaceholderText("مثال: تهران، خیابان ولیعصر، پلاک ۱۲۳")
        self.txt_club_address.setFixedHeight(34)

        grid_club.addWidget(self.lbl_club_name, 0, 0)
        grid_club.addWidget(self.txt_club_name, 0, 1)
        grid_club.addWidget(self.lbl_club_phone, 0, 2)
        grid_club.addWidget(self.txt_club_phone, 0, 3)
        grid_club.addWidget(self.lbl_club_address, 1, 0)
        grid_club.addWidget(self.txt_club_address, 1, 1, 1, 3)

        layout_club.addLayout(grid_club)

        # Action button and status row
        row_club_actions = QHBoxLayout()
        row_club_actions.setSpacing(12)

        self.btn_save_club_info = QPushButton("💾 ذخیره مشخصات باشگاه")
        self.btn_save_club_info.setObjectName("primary_button")
        self.btn_save_club_info.setFixedHeight(36)
        self.btn_save_club_info.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_club_info.clicked.connect(self.save_club_info_action)

        self.lbl_club_save_status = QLabel("")
        self.lbl_club_save_status.setStyleSheet("color: #34D399; font-size: 11px; font-weight: bold;")

        row_club_actions.addWidget(self.btn_save_club_info)
        row_club_actions.addWidget(self.lbl_club_save_status)
        row_club_actions.addStretch()
        layout_club.addLayout(row_club_actions)

        layout.addWidget(club_box)

        # -------------------------------------------------------------
        # GROUP 2: لوگوی اختصاصی باشگاه (Custom Club Logo)
        # -------------------------------------------------------------
        logo_box = QGroupBox("🖼️ لوگوی اختصاصی باشگاه و نشان تجاری")
        layout_logo = QHBoxLayout(logo_box)
        layout_logo.setContentsMargins(16, 14, 16, 14)
        layout_logo.setSpacing(20)

        # Logo Preview Box
        self.lbl_logo_preview = QLabel("🖼️")
        self.lbl_logo_preview.setObjectName("logo_preview_box")
        self.lbl_logo_preview.setFixedSize(92, 92)
        self.lbl_logo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout_logo.addWidget(self.lbl_logo_preview)

        # Details and Action Controls
        details_layout = QVBoxLayout()
        details_layout.setSpacing(8)

        self.lbl_logo_status = QLabel("لوگوی پیش‌فرض نِمُو فعال است")
        details_layout.addWidget(self.lbl_logo_status)

        self.lbl_logo_desc = QLabel("این لوگو در سربرگ شناسنامه تمرینی، رژیم‌های غذایی، خروجی‌های PDF چاپی و بالای سایدبار نرم‌افزار نمایش می‌یابد. فرمت‌های مجاز: PNG و JPG.")
        self.lbl_logo_desc.setWordWrap(True)
        details_layout.addWidget(self.lbl_logo_desc)

        btn_row_logo = QHBoxLayout()
        btn_row_logo.setSpacing(10)

        self.btn_upload_logo = QPushButton("📁 آپلود لوگوی جدید")
        self.btn_upload_logo.setFixedHeight(34)
        self.btn_upload_logo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_upload_logo.clicked.connect(self.upload_custom_logo_action)

        self.btn_reset_logo = QPushButton("🔄 بازنشانی به لوگوی پیش‌فرض نِمُو")
        self.btn_reset_logo.setFixedHeight(34)
        self.btn_reset_logo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_logo.clicked.connect(self.reset_to_default_logo_action)

        btn_row_logo.addWidget(self.btn_upload_logo)
        btn_row_logo.addWidget(self.btn_reset_logo)
        btn_row_logo.addStretch()
        details_layout.addLayout(btn_row_logo)

        layout_logo.addLayout(details_layout, 1)
        layout.addWidget(logo_box)
        layout.addStretch(1)

        scroll.setWidget(container)
        return scroll

    def _create_appearance_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background-color: transparent; border: none; }")

        container = QWidget()
        container.setObjectName("appearance_scroll_container")
        container.setStyleSheet("QWidget#appearance_scroll_container { background: transparent; }")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(16)

        # -------------------------------------------------------------
        # انتخاب تم و پالت رنگی نرم‌افزار
        # -------------------------------------------------------------
        from nemov.views.components.theme_card import ThemePaletteCard, PALETTES_METADATA

        theme_box = QGroupBox("🎨 انتخاب تم و پالت رنگی نرم‌افزار")
        layout_theme = QVBoxLayout(theme_box)
        layout_theme.setContentsMargins(16, 14, 16, 14)
        layout_theme.setSpacing(14)

        self.lbl_theme_desc = QLabel("پالت رنگی مورد نظر خود را انتخاب کنید تا ظاهر پنجره‌ها، دکمه‌ها و سربرگ‌های نرم‌افزار به‌صورت آنی هماهنگ شود:")
        layout_theme.addWidget(self.lbl_theme_desc)

        dark_palettes = [p for p in PALETTES_METADATA if p.get("is_dark", True)]
        light_palettes = [p for p in PALETTES_METADATA if not p.get("is_dark", True)]

        # Segmented Theme Filter Bar: همه | 🌙 دارک | ☀️ لایت
        filter_row = QHBoxLayout()
        filter_row.setContentsMargins(0, 0, 0, 0)
        self.theme_filter_frame = QFrame()
        self.theme_filter_frame.setObjectName("themeFilterBar")
        seg_lay = QHBoxLayout(self.theme_filter_frame)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(4)

        self.btn_filter_all = QPushButton(f"همه ({len(PALETTES_METADATA)})")
        self.btn_filter_dark = QPushButton(f"🌙 دارک ({len(dark_palettes)})")
        self.btn_filter_light = QPushButton(f"☀️ لایت ({len(light_palettes)})")
        for mode_key, btn in (
            ("all", self.btn_filter_all),
            ("dark", self.btn_filter_dark),
            ("light", self.btn_filter_light),
        ):
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, m=mode_key: self._set_theme_filter(m))
            seg_lay.addWidget(btn)
        self.btn_filter_all.setChecked(True)
        self._theme_filter_mode = "all"

        filter_row.addWidget(self.theme_filter_frame)
        filter_row.addStretch(1)
        layout_theme.addLayout(filter_row)

        self.theme_cards = {}

        # Sub-section: 🌙 تم‌های دارک مدرن
        self.dark_section_widget = QWidget()
        self.dark_section_widget.setStyleSheet("background: transparent;")
        dark_sec_lay = QVBoxLayout(self.dark_section_widget)
        dark_sec_lay.setContentsMargins(0, 0, 0, 0)
        dark_sec_lay.setSpacing(10)

        self.lbl_dark_section = QLabel(f"🌙 تم‌های دارک مدرن ({len(dark_palettes)} پالت)")
        dark_sec_lay.addWidget(self.lbl_dark_section)

        self.grid_dark = QGridLayout()
        self.grid_dark.setHorizontalSpacing(10)
        self.grid_dark.setVerticalSpacing(10)

        self._dark_cards = []
        for idx, p_data in enumerate(dark_palettes):
            card = ThemePaletteCard(p_data)
            card.clicked.connect(self._on_theme_card_clicked)
            card.pair_picker_requested.connect(self._on_dark_card_pair_picker)
            self.theme_cards[p_data["id"]] = card
            self._dark_cards.append(card)
            self.grid_dark.addWidget(card, idx // 4, idx % 4)

        dark_sec_lay.addLayout(self.grid_dark)
        layout_theme.addWidget(self.dark_section_widget)

        # Sub-section: ☀️ تم‌های لایت اختصاصی
        self.light_section_widget = QWidget()
        self.light_section_widget.setStyleSheet("background: transparent;")
        light_sec_lay = QVBoxLayout(self.light_section_widget)
        light_sec_lay.setContentsMargins(0, 0, 0, 0)
        light_sec_lay.setSpacing(10)

        self.lbl_light_section = QLabel(f"☀️ تم‌های لایت اختصاصی ({len(light_palettes)} پالت)")
        light_sec_lay.addWidget(self.lbl_light_section)

        self.grid_light = QGridLayout()
        self.grid_light.setHorizontalSpacing(10)
        self.grid_light.setVerticalSpacing(10)

        self._light_cards = []
        for idx, p_data in enumerate(light_palettes):
            card = ThemePaletteCard(p_data)
            card.clicked.connect(self._on_theme_card_clicked)
            self.theme_cards[p_data["id"]] = card
            self._light_cards.append(card)
            self.grid_light.addWidget(card, idx // 4, idx % 4)

        light_sec_lay.addLayout(self.grid_light)
        layout_theme.addWidget(self.light_section_widget)
        self._theme_grid_cols = None
        self._relayout_theme_grids()

        layout.addWidget(theme_box)
        layout.addStretch(1)

        scroll.setWidget(container)
        return scroll

    def _relayout_theme_grids(self):
        """Reflows dark and light theme cards across available width (4 cols on standard laptops, up to 6-8 on TVs)."""
        if _sip is not None and _sip.isdeleted(self):
            return
        if not hasattr(self, "grid_dark") or not hasattr(self, "_dark_cards"):
            return
        avail_w = 0
        try:
            if (
                hasattr(self, "tab_appearance")
                and getattr(self, "tabs", None) is not None
                and self.tabs.currentWidget() is self.tab_appearance
                and self.tab_appearance.isVisible()
                and self.tab_appearance.viewport()
            ):
                avail_w = self.tab_appearance.viewport().width() - 96
            elif hasattr(self, "tabs") and self.tabs.isVisible() and self.tabs.width() > 200:
                avail_w = self.tabs.width() - 110
            elif self.isVisible() and self.width() > 200:
                avail_w = self.width() - 120
            else:
                avail_w = 900
        except Exception:
            avail_w = 900
        if avail_w <= 200:
            avail_w = max(780, self.width() - 120) if self.isVisible() else 900

        if avail_w >= 1350:
            cols = max(5, min(6, avail_w // 220))
        elif avail_w < 820:
            cols = max(2, avail_w // 210)
        else:
            cols = 4

        if getattr(self, "_theme_grid_cols", None) == cols:
            return
        self._theme_grid_cols = cols

        for grid, cards in ((self.grid_dark, self._dark_cards), (self.grid_light, self._light_cards)):
            while grid.count():
                grid.takeAt(0)
            row_cols = min(cols, len(cards)) if cols > 4 else cols
            for c in range(8):
                grid.setColumnStretch(c, 1 if c < row_cols else 0)
                grid.setColumnMinimumWidth(c, 0)
            for idx, card in enumerate(cards):
                grid.addWidget(card, idx // row_cols, idx % row_cols)

    def _create_profile_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background-color: transparent; border: none; }")

        container = QWidget()
        container.setObjectName("profile_scroll_container")
        container.setStyleSheet("QWidget#profile_scroll_container { background: transparent; }")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(14)

        # BOX 1: Trainer Profile & Credentials Settings
        profile_box = QGroupBox("👤 اطلاعات شخص مربی و تنظیمات ورود")
        layout_prof = QVBoxLayout(profile_box)
        layout_prof.setSpacing(12)

        grid_prof = QGridLayout()
        grid_prof.setHorizontalSpacing(15)
        grid_prof.setVerticalSpacing(10)

        # Row 0: Photo & Names
        self.lbl_trainer_photo = QLabel("بدون\nعکس")
        self.lbl_trainer_photo.setFixedSize(72, 72)
        self.lbl_trainer_photo.setWordWrap(True)
        self.lbl_trainer_photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_trainer_photo.setStyleSheet(
            "border: 1px solid #666; border-radius: 36px; color: #888; "
            "font-size: 11px; font-weight: bold; padding: 4px;"
        )

        btn_change_photo = QPushButton("📷 تغییر عکس مربی")
        btn_change_photo.setFixedHeight(36)
        btn_change_photo.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_change_photo.clicked.connect(self.choose_trainer_photo)

        self.btn_remove_photo = QPushButton("🗑️ حذف عکس")
        self.btn_remove_photo.setFixedHeight(28)
        self.btn_remove_photo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_remove_photo.setStyleSheet("""
            QPushButton {
                background-color: #DC2626;
                color: #FFFFFF;
                border: 1px solid #B91C1C;
                border-radius: 4px;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 6px;
            }
            QPushButton:hover {
                background-color: #B91C1C;
                color: #FFFFFF;
            }
            QPushButton:pressed {
                background-color: #991B1B;
            }
        """)
        self.btn_remove_photo.clicked.connect(self.remove_trainer_photo)
        self.btn_remove_photo.setVisible(False)

        photo_layout = QVBoxLayout()
        photo_layout.addWidget(self.lbl_trainer_photo, alignment=Qt.AlignmentFlag.AlignCenter)
        photo_layout.addWidget(btn_change_photo)
        photo_layout.addWidget(self.btn_remove_photo)

        grid_prof.addLayout(photo_layout, 0, 0, 2, 1)

        # Name fields
        self.txt_first_name = QLineEdit()
        self.txt_first_name.setFixedHeight(36)
        self.txt_first_name.setPlaceholderText("نام")

        self.txt_last_name = QLineEdit()
        self.txt_last_name.setFixedHeight(36)
        self.txt_last_name.setPlaceholderText("نام خانوادگی")

        grid_prof.addWidget(QLabel("نام مربی:"), 0, 1)
        grid_prof.addWidget(self.txt_first_name, 0, 2)
        grid_prof.addWidget(QLabel("نام خانوادگی:"), 0, 3)
        grid_prof.addWidget(self.txt_last_name, 0, 4)

        # Phone & Birthdate
        self.txt_phone = QLineEdit()
        self.txt_phone.setFixedHeight(36)
        self.txt_phone.setPlaceholderText("شماره همراه ثبت نشده")
        self.txt_phone.setMaxLength(11)
        self.txt_phone.setReadOnly(True)
        self.txt_phone.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_change_phone = QPushButton("تغییر شماره")
        self.btn_change_phone.setFixedHeight(36)
        self.btn_change_phone.setFixedWidth(98)
        self.btn_change_phone.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_change_phone.setToolTip("تغییر شماره همراه مربی با تایید پیامکی (OTP)")
        self.btn_change_phone.clicked.connect(self.open_change_phone_dialog)

        phone_box = QHBoxLayout()
        phone_box.setSpacing(6)
        phone_box.addWidget(self.txt_phone, 1)
        phone_box.addWidget(self.btn_change_phone, 0)

        self.picker_birth_date = JalaliDatePicker(default_today=False)
        self.picker_birth_date.setFixedHeight(36)

        grid_prof.addWidget(QLabel("شماره همراه:"), 1, 1)
        grid_prof.addLayout(phone_box, 1, 2)
        grid_prof.addWidget(QLabel("تاریخ تولد:"), 1, 3)
        grid_prof.addWidget(self.picker_birth_date, 1, 4)

        # Username, Passwords & Secret Recovery Code
        self.txt_username = QLineEdit()
        self.txt_username.setFixedHeight(36)
        self.txt_username.setPlaceholderText("نام کاربری مربی")

        self.txt_password = QLineEdit()
        self.txt_password.setFixedHeight(36)
        self.txt_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_password.setPlaceholderText("کلمه عبور جدید (اختیاری)")

        EYE_STYLE = """
            QPushButton {
                background-color: #DC2626;
                color: #FFFFFF;
                border: 1px solid #B91C1C;
                border-radius: 6px;
                font-size: 16px;
                font-family: "Segoe UI Emoji", "Noto Color Emoji", "Apple Color Emoji", sans-serif;
                padding: 0px;
                margin: 0px;
            }
            QPushButton:hover {
                background-color: #B91C1C;
            }
            QPushButton:pressed {
                background-color: #991B1B;
            }
        """

        self.btn_eye_pass = QPushButton("")
        self.btn_eye_pass.setFixedSize(42, 36)
        self.btn_eye_pass.setIconSize(QSize(18, 18))
        self.btn_eye_pass.setIcon(_make_eye_icon("#FFFFFF", crossed=False, size=18))
        self.btn_eye_pass.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eye_pass.setStyleSheet(EYE_STYLE)
        self.btn_eye_pass.clicked.connect(lambda: self.toggle_eye(self.txt_password, self.btn_eye_pass))
        pass_box = QHBoxLayout()
        pass_box.setSpacing(4)
        pass_box.addWidget(self.txt_password)
        pass_box.addWidget(self.btn_eye_pass)

        self.txt_recovery_code = QLineEdit()
        self.txt_recovery_code.setFixedHeight(36)
        self.txt_recovery_code.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_recovery_code.setPlaceholderText("رمز ریکاوری مخفی مربی")

        self.btn_eye_rec = QPushButton("")
        self.btn_eye_rec.setFixedSize(42, 36)
        self.btn_eye_rec.setIconSize(QSize(18, 18))
        self.btn_eye_rec.setIcon(_make_eye_icon("#FFFFFF", crossed=False, size=18))
        self.btn_eye_rec.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eye_rec.setStyleSheet(EYE_STYLE)
        self.btn_eye_rec.clicked.connect(lambda: self.toggle_eye(self.txt_recovery_code, self.btn_eye_rec))

        rec_box = QHBoxLayout()
        rec_box.setSpacing(4)
        rec_box.addWidget(self.txt_recovery_code)
        rec_box.addWidget(self.btn_eye_rec)

        grid_prof.addWidget(QLabel("نام کاربری:"), 2, 1)
        grid_prof.addWidget(self.txt_username, 2, 2)
        grid_prof.addWidget(QLabel("کلمه عبور جدید:"), 2, 3)
        grid_prof.addLayout(pass_box, 2, 4)

        grid_prof.addWidget(QLabel("رمز ریکاوری مخفی:"), 3, 1)
        grid_prof.addLayout(rec_box, 3, 2, 1, 3)

        # Row 4: Email Address
        self.txt_email = QLineEdit()
        self.txt_email.setFixedHeight(36)
        self.txt_email.setPlaceholderText("ایمیل مربی (اختیاری)")

        grid_prof.addWidget(QLabel("ایمیل مربی:"), 4, 1)
        grid_prof.addWidget(self.txt_email, 4, 2, 1, 3)

        layout_prof.addLayout(grid_prof)

        # Action Buttons for Profile
        row_prof_actions = QHBoxLayout()
        row_prof_actions.setSpacing(12)

        self.btn_save_prof = QPushButton("💾 ذخیره مشخصات مربی")
        self.btn_save_prof.setObjectName("primary_button")
        self.btn_save_prof.setFixedHeight(40)
        self.btn_save_prof.setFixedWidth(200)
        self.btn_save_prof.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_prof.setEnabled(False)
        self.btn_save_prof.clicked.connect(self.save_trainer_profile)
        row_prof_actions.addWidget(self.btn_save_prof)

        self.btn_reset_prof = QPushButton("🔄 بازنشانی / لغو تغییرات")
        self.btn_reset_prof.setFixedHeight(40)
        self.btn_reset_prof.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_prof.setObjectName("secondary_button")
        self.btn_reset_prof.setEnabled(False)
        self.btn_reset_prof.clicked.connect(self.revert_profile_changes)
        row_prof_actions.addWidget(self.btn_reset_prof)

        # Connect listeners to detect profile changes
        self.txt_first_name.textChanged.connect(self.check_profile_dirty)
        self.txt_last_name.textChanged.connect(self.check_profile_dirty)
        self.txt_phone.textChanged.connect(self.check_profile_dirty)
        self.picker_birth_date.line_edit.textChanged.connect(self.check_profile_dirty)
        self.txt_username.textChanged.connect(self.check_profile_dirty)
        self.txt_password.textChanged.connect(self.check_profile_dirty)
        self.txt_recovery_code.textChanged.connect(self.check_profile_dirty)
        self.txt_email.textChanged.connect(self.check_profile_dirty)

        self.btn_del_account = QPushButton("🗑️ حذف حساب مربی و کلیه شاگردان")
        self.btn_del_account.setFixedHeight(40)
        self.btn_del_account.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_del_account.setStyleSheet("""
            QPushButton {
                background-color: #DC2626;
                color: #FFFFFF;
                border: 1px solid #B91C1C;
                border-radius: 6px;
                font-weight: bold;
                padding: 0 16px;
            }
            QPushButton:hover {
                background-color: #B91C1C;
                color: #FFFFFF;
            }
            QPushButton:pressed {
                background-color: #991B1B;
            }
        """)
        self.btn_del_account.clicked.connect(self.delete_current_trainer_account)
        row_prof_actions.addWidget(self.btn_del_account)
        row_prof_actions.addStretch()

        layout_prof.addLayout(row_prof_actions)
        layout.addWidget(profile_box)

        # Compact Telegram Assistant card directly below profile_box
        self._tg_connected = False
        self.telegram_assistant_card = QFrame()
        self.telegram_assistant_card.setObjectName("telegramAssistantCard")
        tg_card_lay = QHBoxLayout(self.telegram_assistant_card)
        tg_card_lay.setContentsMargins(16, 12, 16, 12)
        tg_card_lay.setSpacing(12)

        tg_icon_lbl = QLabel()
        tg_icon_lbl.setFixedSize(40, 40)
        tg_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tg_icon_lbl.setStyleSheet("background-color: #229ED9; border-radius: 10px; border: none;")
        tg_icon_lbl.setPixmap(make_telegram_icon("#FFFFFF", 22).pixmap(QSize(22, 22)))
        tg_card_lay.addWidget(tg_icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        tg_text_col = QVBoxLayout()
        tg_text_col.setSpacing(2)
        self.lbl_tg_title = QLabel("دستیار هوشمند تلگرام نمو")
        self.lbl_tg_sub = QLabel("اتصال یک‌کلیکی با کد QR برای مدیریت اشتراک، کیف پول، پیامک و بکاپ از موبایل")
        self.lbl_tg_sub.setWordWrap(True)
        tg_text_col.addWidget(self.lbl_tg_title)
        tg_text_col.addWidget(self.lbl_tg_sub)
        tg_card_lay.addLayout(tg_text_col, 1)

        self.lbl_tg_status = QLabel("متصل نشده")
        self.lbl_tg_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_tg_status.setFixedHeight(26)
        tg_card_lay.addWidget(self.lbl_tg_status, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_telegram_assistant = QPushButton(" اتصال / مدیریت ربات تلگرام")
        self.btn_telegram_assistant.setFixedHeight(36)
        self.btn_telegram_assistant.setIconSize(QSize(16, 16))
        self.btn_telegram_assistant.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_telegram_assistant.clicked.connect(self.open_telegram_assistant)
        tg_card_lay.addWidget(self.btn_telegram_assistant, 0, Qt.AlignmentFlag.AlignVCenter)

        layout.addWidget(self.telegram_assistant_card)

        # BOX 2: Admin Trainers Management & Account Deletion (Admin Only)
        self.box_admin_trainers = QGroupBox("👥 مدیریت مربیان و حذف حساب‌ها (مخصوص مدیر ارشد سیستم)")
        layout_adm = QVBoxLayout(self.box_admin_trainers)
        layout_adm.setSpacing(10)

        self.lbl_adm_desc = QLabel("به عنوان مدیر ارشد سیستم، می‌توانید حساب هر مربی را به همراه کلیه شاگردان، سوابق و برنامه‌هایش به صورت یکجا حذف کنید.")
        layout_adm.addWidget(self.lbl_adm_desc)

        self.table_trainers = QTableWidget()
        self.table_trainers.setColumnCount(7)
        self.table_trainers.setHorizontalHeaderLabels(["ردیف", "نام و نام خانوادگی مربی", "نام کاربری", "رمز عبور", "شماره تماس", "تعداد شاگردان", "عملیات"])
        header_tr = self.table_trainers.horizontalHeader()
        header_tr.setMinimumSectionSize(44)
        header_tr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table_trainers.setColumnWidth(0, 44)
        header_tr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table_trainers.setColumnWidth(2, 110)
        self.table_trainers.setColumnWidth(3, 105)
        self.table_trainers.setColumnWidth(4, 110)
        self.table_trainers.setColumnWidth(5, 90)
        self.table_trainers.setColumnWidth(6, 245)
        self.table_trainers.verticalHeader().setVisible(False)
        self.table_trainers.verticalHeader().setDefaultSectionSize(62)
        self.table_trainers.setStyleSheet("QTableWidget::item { padding: 0px 8px; }")
        self.table_trainers.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table_trainers.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table_trainers.setMinimumHeight(200)
        layout_adm.addWidget(self.table_trainers)

        layout.addWidget(self.box_admin_trainers)
        layout.addStretch()

        scroll.setWidget(container)
        return scroll

    def _create_backup_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # Top Control Card / Backup & Restore Actions
        self.backup_toolbar_frame = QFrame()
        toolbar_layout = QHBoxLayout(self.backup_toolbar_frame)
        toolbar_layout.setContentsMargins(12, 8, 12, 8)
        toolbar_layout.setSpacing(10)

        btn_create = QPushButton("⚡ ایجاد فایل پشتیبان جدید")
        btn_create.setObjectName("primary_button")
        btn_create.setFixedHeight(36)
        btn_create.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_create.setToolTip("ایجاد نسخه پشتیبان جدید از پایگاه داده و تصاویر")
        btn_create.clicked.connect(self.create_backup)
        toolbar_layout.addWidget(btn_create)

        self.btn_restore_cloud = QPushButton("☁️ بازگردانی از سرور")
        self.btn_restore_cloud.setFixedHeight(36)
        self.btn_restore_cloud.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore_cloud.setToolTip("بازگردانی آخرین نسخه پشتیبان از سرور ابری نِمُو (رانفلر و ابر آروان)")
        self.btn_restore_cloud.clicked.connect(self.open_cloud_restore_dialog)
        toolbar_layout.addWidget(self.btn_restore_cloud)

        self.btn_cloud_history = QPushButton("🕘 تاریخچه ابری")
        self.btn_cloud_history.setFixedHeight(36)
        self.btn_cloud_history.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cloud_history.setToolTip("مشاهده و بازگردانی از بین ۱۰ نسخه اخیر در ابر نِمو (مخصوص پلن طلایی)")
        self.btn_cloud_history.clicked.connect(self.open_cloud_history_dialog)
        toolbar_layout.addWidget(self.btn_cloud_history)

        self.btn_restore_file = QPushButton("📁 بازگردانی از فایل خارجی")
        self.btn_restore_file.setFixedHeight(36)
        self.btn_restore_file.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore_file.setToolTip("بازگردانی نسخه پشتیبان از فایل خارجی در سیستم")
        self.btn_restore_file.clicked.connect(self.restore_from_file)
        toolbar_layout.addWidget(self.btn_restore_file)

        toolbar_layout.addStretch()

        self.chk_autosave = QCheckBox("☁️ ذخیره خودکار در سرور رانفلر (AutoSave)")
        self.chk_autosave.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_autosave.setToolTip("همگام‌سازی سبک پایگاه‌داده هر ۵ دقیقه روی سرور رانفلر (ذخیره محلی هر ۳ دقیقه و هنگام خروج همیشه به‌صورت خودکار و مخفی فعال است)")
        self.chk_autosave.toggled.connect(self._on_autosave_toggled)
        toolbar_layout.addWidget(self.chk_autosave)

        layout.addWidget(self.backup_toolbar_frame)

        # Non-blocking Backup Progress Card
        self.progress_card = QFrame()
        self.progress_card.setObjectName("progressCard")
        prog_layout = QVBoxLayout(self.progress_card)
        prog_layout.setContentsMargins(12, 10, 12, 10)
        prog_layout.setSpacing(6)

        header_prog = QHBoxLayout()
        self.lbl_prog_title = QLabel("⏳ در حال پردازش نسخه پشتیبان...")
        header_prog.addWidget(self.lbl_prog_title)
        header_prog.addStretch()

        self.btn_prog_close = QPushButton("✕")
        self.btn_prog_close.setFixedSize(26, 26)
        self.btn_prog_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prog_close.clicked.connect(lambda: self.progress_card.setVisible(False))
        self.btn_prog_close.setVisible(False)
        header_prog.addWidget(self.btn_prog_close)
        prog_layout.addLayout(header_prog)

        self.lbl_prog_detail = QLabel("در حال شروع فرآیند...")
        prog_layout.addWidget(self.lbl_prog_detail)

        self.backup_progress_bar = QProgressBar()
        self.backup_progress_bar.setFixedHeight(18)
        self.backup_progress_bar.setTextVisible(True)
        prog_layout.addWidget(self.backup_progress_bar)

        self.lbl_prog_notice = QLabel("💡 این عملیات در پس‌زمینه انجام می‌شود و مانع کار با سایر بخش‌های برنامه نخواهد بود.")
        prog_layout.addWidget(self.lbl_prog_notice)

        layout.addWidget(self.progress_card)
        self.progress_card.setVisible(False)

        # Archive List Header Frame (Title on Right, Selection/Deletion Buttons on Left - matching Notification History)
        self.backup_table_header_frame = QFrame()
        th_layout = QHBoxLayout(self.backup_table_header_frame)
        th_layout.setContentsMargins(12, 6, 12, 6)
        th_layout.setSpacing(10)

        self.lbl_backup_table_title = QLabel("📋 لیست آرشیوهای پشتیبان موجود")
        th_layout.addWidget(self.lbl_backup_table_title)
        th_layout.addStretch()

        self.btn_select_all_backups = QPushButton("☑️ انتخاب همه")
        self.btn_select_all_backups.setFixedHeight(34)
        self.btn_select_all_backups.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_select_all_backups.setToolTip("انتخاب یا لغو انتخاب تمام ردیف‌های جدول")
        self.btn_select_all_backups.clicked.connect(self.toggle_select_all_backups)
        th_layout.addWidget(self.btn_select_all_backups)

        self.btn_delete_selected_backups = QPushButton("🗑️ حذف انتخاب‌شده")
        self.btn_delete_selected_backups.setFixedHeight(34)
        self.btn_delete_selected_backups.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete_selected_backups.setToolTip("حذف موارد انتخاب‌شده در جدول")
        self.btn_delete_selected_backups.clicked.connect(self.delete_selected_backups)
        th_layout.addWidget(self.btn_delete_selected_backups)

        self.btn_delete_all_backups = QPushButton("🧹 حذف همگانی")
        self.btn_delete_all_backups.setFixedHeight(34)
        self.btn_delete_all_backups.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete_all_backups.setToolTip("حذف کلیه نسخه‌های پشتیبان موجود در آرشیو")
        self.btn_delete_all_backups.clicked.connect(self.delete_all_backups_history)
        th_layout.addWidget(self.btn_delete_all_backups)

        layout.addWidget(self.backup_table_header_frame)

        # Backups Table
        self.table = QTableWidget()
        self.table.setColumnCount(7)
        self.table.setHorizontalHeaderLabels([
            "انتخاب", "ردیف", "نام فایل پشتیبان", "مسیر ذخیره‌سازی فایل", "تاریخ و زمان ثبت (شمسی)", "حجم فایل", "عملیات"
        ])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 60)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 54)
        self.table.setColumnWidth(2, 250)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(4, 150)
        self.table.setColumnWidth(5, 82)
        self.table.setColumnWidth(6, 230)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(52)
        self.table.setStyleSheet("QTableWidget::item { padding: 0px 8px; }")
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        layout.addWidget(self.table, 1)

        return widget

    def _create_logs_notifs_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(10)

        # Top Card: System Error Logs & Diagnostics
        self.logs_card = QFrame()
        logs_layout = QHBoxLayout(self.logs_card)
        logs_layout.setContentsMargins(12, 8, 12, 8)
        logs_layout.setSpacing(12)

        desc_box = QVBoxLayout()
        desc_box.setSpacing(2)
        self.lbl_logs_title = QLabel("🛠️ گزارش وقایع و لاگ‌های تشخیصی سیستم")
        self.lbl_logs_desc = QLabel("کلیه وقایع و خطاهای احتمالی ثبت می‌شوند. در صورت نیاز می‌توانید گزارش لاگ را مشاهده یا ارسال فرمایید.")
        desc_box.addWidget(self.lbl_logs_title)
        desc_box.addWidget(self.lbl_logs_desc)
        logs_layout.addLayout(desc_box, 1)

        btn_view_logs = QPushButton("👁️ مشاهده لاگ‌ها")
        btn_view_logs.setFixedHeight(36)
        btn_view_logs.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_view_logs.setToolTip("مشاهده کامل گزارش وقایع و خطاهای سیستم")
        btn_view_logs.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border-radius: 6px;
                font-weight: bold;
                font-size: 12px;
                padding: 0 12px;
            }
            QPushButton:hover {
                background-color: #1D4ED8;
            }
        """)
        btn_view_logs.clicked.connect(self.open_log_viewer_dialog)
        logs_layout.addWidget(btn_view_logs)

        self.btn_open_logs_folder = QPushButton("📁 پوشه لاگ‌ها")
        self.btn_open_logs_folder.setFixedHeight(36)
        self.btn_open_logs_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_logs_folder.setToolTip("باز کردن پوشه حاوی فایل‌های لاگ در ویندوز")
        self.btn_open_logs_folder.clicked.connect(self.open_logs_folder_action)
        logs_layout.addWidget(self.btn_open_logs_folder)

        self.btn_copy_last_err = QPushButton("📋 کپی آخرین خطا")
        self.btn_copy_last_err.setFixedHeight(36)
        self.btn_copy_last_err.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_last_err.setToolTip("کپی متن آخرین خطای رخ‌داده در کلیپ‌بورد")
        self.btn_copy_last_err.clicked.connect(self.copy_last_error_action)
        logs_layout.addWidget(self.btn_copy_last_err)

        layout.addWidget(self.logs_card)

        # Bottom Section: Notification History
        self.notif_header_frame = QFrame()
        notif_top_layout = QHBoxLayout(self.notif_header_frame)
        notif_top_layout.setContentsMargins(12, 6, 12, 6)
        notif_top_layout.setSpacing(10)

        self.lbl_notif_title = QLabel("🔔 تاریخچه اعلانات و یادآوری‌ها")
        notif_top_layout.addWidget(self.lbl_notif_title)
        notif_top_layout.addStretch()

        self.btn_select_all_notifs = QPushButton("☑️ انتخاب همه")
        self.btn_select_all_notifs.setFixedHeight(34)
        self.btn_select_all_notifs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_select_all_notifs.setToolTip("انتخاب یا لغو انتخاب تمام ردیف‌های جدول")
        self.btn_select_all_notifs.clicked.connect(self.toggle_select_all_notifications)
        notif_top_layout.addWidget(self.btn_select_all_notifs)

        self.btn_delete_selected_notifs = QPushButton("🗑️ حذف انتخاب‌شده")
        self.btn_delete_selected_notifs.setFixedHeight(34)
        self.btn_delete_selected_notifs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete_selected_notifs.setToolTip("حذف موارد انتخاب‌شده در جدول")
        self.btn_delete_selected_notifs.clicked.connect(self.delete_selected_notifications)
        notif_top_layout.addWidget(self.btn_delete_selected_notifs)

        self.btn_delete_all_notifs = QPushButton("🧹 حذف همگانی")
        self.btn_delete_all_notifs.setFixedHeight(34)
        self.btn_delete_all_notifs.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete_all_notifs.setToolTip("حذف کلیه اعلانات موجود در تاریخچه")
        self.btn_delete_all_notifs.clicked.connect(self.delete_all_notifications_history)
        notif_top_layout.addWidget(self.btn_delete_all_notifs)

        layout.addWidget(self.notif_header_frame)

        self.table_notif_history = QTableWidget()
        self.table_notif_history.setColumnCount(7)
        self.table_notif_history.setHorizontalHeaderLabels([
            "انتخاب", "ردیف", "عنوان اعلان", "شرح کامل اعلان", "تاریخ ثبت", "وضعیت", "عملیات"
        ])
        nh_header = self.table_notif_history.horizontalHeader()
        nh_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        nh_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table_notif_history.setColumnWidth(0, 60)
        nh_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table_notif_history.setColumnWidth(1, 54)
        self.table_notif_history.setColumnWidth(2, 210)
        nh_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table_notif_history.setColumnWidth(4, 145)
        self.table_notif_history.setColumnWidth(5, 130)
        self.table_notif_history.setColumnWidth(6, 105)
        self.table_notif_history.verticalHeader().setVisible(False)
        self.table_notif_history.verticalHeader().setDefaultSectionSize(52)
        self.table_notif_history.setStyleSheet("QTableWidget::item { padding: 0px 8px; }")
        self.table_notif_history.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table_notif_history.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table_notif_history.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        layout.addWidget(self.table_notif_history, 1)

        return widget

    def open_log_viewer_dialog(self):
        from nemov.views.components.error_dialog import LogViewerDialog
        dlg = LogViewerDialog(parent=self.window())
        dlg.exec()

    def open_logs_folder_action(self):
        from nemov.utils.logger import open_logs_folder
        open_logs_folder()

    def copy_last_error_action(self):
        from nemov.utils.logger import get_last_error_snippet
        from PyQt6.QtWidgets import QApplication
        err_snippet = get_last_error_snippet()
        QApplication.clipboard().setText(err_snippet)
        self.btn_copy_last_err.setText("کپی شد! ✓")
        QTimer.singleShot(2500, lambda: self.btn_copy_last_err.setText("📋 کپی آخرین گزارش خطا"))

    def toggle_eye(self, field: QLineEdit, button: QPushButton):
        if field.echoMode() == QLineEdit.EchoMode.Password:
            field.setEchoMode(QLineEdit.EchoMode.Normal)
            button.setText("")
            button.setIcon(_make_eye_icon("#FFFFFF", crossed=True, size=18))
        else:
            field.setEchoMode(QLineEdit.EchoMode.Password)
            button.setText("")
            button.setIcon(_make_eye_icon("#FFFFFF", crossed=False, size=18))

    def choose_trainer_photo(self):
        from nemov.utils.image_source_chooser import get_image_file_path
        temp_path = get_image_file_path(
            self,
            dialog_title="انتخاب یا ثبت تصویر مربی",
            file_filter="فایل‌های تصویری (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if temp_path and os.path.exists(temp_path):
            dest_dir = config.PROFILE_PHOTOS_DIR
            dest_dir.mkdir(parents=True, exist_ok=True)
            ext = Path(temp_path).suffix or ".jpg"
            import uuid
            filename = f"trainer_{uuid.uuid4().hex[:8]}{ext}"
            dest_path = dest_dir / filename
            import shutil
            shutil.copy2(temp_path, dest_path)

            # Mirror to APPDATA_DATA_DIR as well for persistent multi-install safety
            try:
                appdata_dest = config.APPDATA_DATA_DIR / "uploads" / "profile-photos" / filename
                appdata_dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(temp_path, appdata_dest)
            except Exception:
                pass

            # Store the relative filename for universal portability
            self.selected_photo_path = filename
            self.display_photo(filename)

            # Auto-save immediately to database so user never loses it
            u = CurrentUser.get()
            if u:
                try:
                    update_trainer_profile(
                        user_id=u.id,
                        first_name=u.first_name,
                        last_name=u.last_name,
                        phone=u.phone,
                        email=u.email,
                        birth_date_shamsi=u.birth_date_shamsi,
                        photo_path=filename,
                        username=u.username
                    )
                    u.photo_path = filename
                    if hasattr(self, "_baseline_profile"):
                        self._baseline_profile["photo_path"] = filename
                    QMessageBox.information(self, "موفقیت", "تصویر مربی با موفقیت انتخاب و در سیستم ذخیره شد.")
                except Exception as ex:
                    print(f"Auto-save trainer photo error: {ex}")

            self.check_profile_dirty()

    def remove_trainer_photo(self):
        reply = QMessageBox.question(
            self,
            "حذف عکس مربی",
            "آیا از حذف عکس پروفایل مربی اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        u = CurrentUser.get()
        if not u:
            return

        old_photo_path = getattr(self, "selected_photo_path", "") or getattr(u, "photo_path", "") or ""
        self.selected_photo_path = ""
        self.display_photo("")

        def commit_remove(_items):
            curr = CurrentUser.get()
            if not curr:
                return
            try:
                update_trainer_profile(
                    user_id=curr.id,
                    first_name=curr.first_name,
                    last_name=curr.last_name,
                    phone=curr.phone,
                    email=curr.email,
                    birth_date_shamsi=curr.birth_date_shamsi,
                    photo_path="",
                    username=curr.username
                )
                curr.photo_path = ""
                self.selected_photo_path = ""
                if hasattr(self, "_baseline_profile"):
                    self._baseline_profile["photo_path"] = ""
                self.display_photo("")
                self.check_profile_dirty()
            except Exception as ex:
                QMessageBox.critical(self, "خطا", f"خطا در حذف عکس: {str(ex)}")

        def undo_remove(items):
            prev_path = items[0] if items else ""
            self.selected_photo_path = prev_path
            self.display_photo(prev_path)
            self.check_profile_dirty()

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[old_photo_path],
            on_commit=commit_remove,
            on_undo=undo_remove,
            item_label="عکس پروفایل مربی",
            duration_seconds=5,
        )

    def display_photo(self, photo_path: str):
        resolved = resolve_image_path(photo_path)
        if resolved:
            pixmap = QPixmap(resolved)
            circ = get_circular_pixmap(pixmap, 72)
            self.lbl_trainer_photo.setPixmap(circ)
            self.lbl_trainer_photo.setText("")
            self.lbl_trainer_photo.setStyleSheet("border: none; background: transparent;")
            if hasattr(self, "btn_remove_photo"):
                self.btn_remove_photo.setVisible(True)
        else:
            pal = ThemeManager.get_current_palette()
            self.lbl_trainer_photo.setPixmap(QPixmap())
            self.lbl_trainer_photo.setText("بدون\nعکس")
            self.lbl_trainer_photo.setStyleSheet(
                f"border: 1px solid {pal.border}; border-radius: 36px; color: {pal.text_muted}; "
                f"font-size: 11px; font-weight: bold; padding: 4px;"
            )
            if hasattr(self, "btn_remove_photo"):
                self.btn_remove_photo.setVisible(False)

    def check_profile_dirty(self):
        if getattr(self, "_loading_profile", False):
            return

        current = {
            "first_name": self.txt_first_name.text().strip(),
            "last_name": self.txt_last_name.text().strip(),
            "phone": self.txt_phone.text().strip(),
            "email": self.txt_email.text().strip(),
            "birth_date": self.picker_birth_date.get_date().strip(),
            "username": self.txt_username.text().strip(),
            "recovery_code": self.txt_recovery_code.text().strip(),
            "photo_path": self.selected_photo_path or ""
        }
        new_pass = self.txt_password.text().strip()
        is_dirty = bool(new_pass) or (current != getattr(self, "_baseline_profile", {}))
        self.btn_save_prof.setEnabled(is_dirty)
        if hasattr(self, "btn_reset_prof"):
            self.btn_reset_prof.setEnabled(is_dirty)

    def revert_profile_changes(self):
        base = getattr(self, "_baseline_profile", {})
        if not base:
            return
        self._loading_profile = True
        self.txt_first_name.setText(base.get("first_name", ""))
        self.txt_last_name.setText(base.get("last_name", ""))
        self.txt_phone.setText(base.get("phone", ""))
        self.txt_email.setText(base.get("email", ""))
        self.picker_birth_date.set_date(base.get("birth_date", ""))
        self.txt_username.setText(base.get("username", ""))
        self.txt_password.clear()
        self.txt_recovery_code.setText(base.get("recovery_code", ""))
        self.selected_photo_path = base.get("photo_path", "")
        self.display_photo(self.selected_photo_path)
        self._loading_profile = False
        self.btn_save_prof.setEnabled(False)
        if hasattr(self, "btn_reset_prof"):
            self.btn_reset_prof.setEnabled(False)

    def load_all_data(self):
        # 1. Current trainer profile
        u = CurrentUser.get()
        if u:
            self._loading_profile = True
            self.txt_first_name.setText(u.first_name or "")
            self.txt_last_name.setText(u.last_name or "")
            self.txt_phone.setText(u.phone or "")
            email_val = (u.email or "").strip()
            system_support_emails = {
                addr for addr in (
                    getattr(config, "SUPPORT_EMAIL_ADDRESS", "").strip().lower(),
                    getattr(config, "SUPPORT_EMAIL_DISPLAY_ADDRESS", "").strip().lower(),
                )
                if addr
            }
            if email_val.lower() in system_support_emails:
                email_val = ""
            self.txt_email.setText(email_val)
            self.picker_birth_date.set_date(u.birth_date_shamsi or "")
            self.txt_username.setText(u.username or "")
            self.txt_password.clear()
            self.txt_recovery_code.setText(u.recovery_code or "")
            self.selected_photo_path = u.photo_path
            self.display_photo(u.photo_path)

            self._baseline_profile = {
                "first_name": (u.first_name or "").strip(),
                "last_name": (u.last_name or "").strip(),
                "phone": (u.phone or "").strip(),
                "email": email_val,
                "birth_date": (u.birth_date_shamsi or "").strip(),
                "username": (u.username or "").strip(),
                "recovery_code": (u.recovery_code or "").strip(),
                "photo_path": u.photo_path or ""
            }
            self._loading_profile = False
            self.btn_save_prof.setEnabled(False)
            if hasattr(self, "btn_reset_prof"):
                self.btn_reset_prof.setEnabled(False)

        # 2. Admin Trainers Box visibility
        if CurrentUser.is_admin():
            self.box_admin_trainers.setVisible(True)
            self.load_trainers_for_admin()
        else:
            self.box_admin_trainers.setVisible(False)

        # 3. Backups & AutoSave
        try:
            from nemov.services.autosave_service import is_autosave_enabled
            if hasattr(self, "chk_autosave"):
                self.chk_autosave.blockSignals(True)
                self.chk_autosave.setChecked(is_autosave_enabled())
                self.chk_autosave.blockSignals(False)
        except Exception:
            pass

        self.load_backups()

        # 4. Notification History
        self.load_notification_history()

        # 5. Appearance & Branding Settings
        self.load_appearance_data()

    def load_appearance_data(self):
        """Loads club branding information, logo preview, and selected theme palette."""
        try:
            from nemov.services.branding_service import BrandingService
            info = BrandingService.get_club_info()

            if hasattr(self, "txt_club_name"):
                self.txt_club_name.setText(info.get("club_name") or "")
            if hasattr(self, "txt_club_phone"):
                self.txt_club_phone.setText(info.get("club_phone") or "")
            if hasattr(self, "txt_club_address"):
                self.txt_club_address.setText(info.get("club_address") or "")

            self._refresh_logo_preview()

            active_theme = BrandingService.get_selected_theme_id()
            if hasattr(self, "theme_cards"):
                for cid, card in self.theme_cards.items():
                    card.set_selected(cid == active_theme)
        except Exception:
            pass

    def _refresh_logo_preview(self):
        """Updates the logo preview image and status badge in the Appearance tab."""
        if not hasattr(self, "lbl_logo_preview"):
            return
        try:
            from nemov.services.branding_service import BrandingService
            info = BrandingService.get_club_info()
            custom_logo = (info.get("club_logo_path") or "").strip()
            active_logo = BrandingService.get_active_logo_path()

            pal = ThemeManager.get_current_palette()
            _, e_fg, _, _ = ThemeManager.get_tone_colors("emerald", pal)
            _, b_fg, _, _ = ThemeManager.get_tone_colors("blue", pal)

            if custom_logo:
                self.lbl_logo_status.setText("✨ لوگوی اختصاصی باشگاه فعال است")
                self.lbl_logo_status.setStyleSheet(f"color: {e_fg}; font-weight: bold; font-size: 12px;")
                self.btn_reset_logo.setEnabled(True)
            else:
                self.lbl_logo_status.setText("🛡️ لوگوی پیش‌فرض نِمُو فعال است")
                self.lbl_logo_status.setStyleSheet(f"color: {b_fg}; font-weight: bold; font-size: 12px;")
                self.btn_reset_logo.setEnabled(False)

            if active_logo and os.path.exists(active_logo):
                pix = QPixmap(active_logo).scaled(
                    84, 84, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                )
                if not pix.isNull():
                    self.lbl_logo_preview.setPixmap(pix)
                else:
                    self.lbl_logo_preview.setText("🖼️")
            else:
                self.lbl_logo_preview.setText("🖼️")
            self._refresh_logo_theme_recommendation(custom_logo=custom_logo, active_logo=active_logo)
        except Exception:
            pass

    def _refresh_logo_theme_recommendation(self, custom_logo: str = "", active_logo: str = ""):
        """Marks the closest theme card matching the uploaded custom club logo's dominant color."""
        if not hasattr(self, "theme_cards") or not self.theme_cards:
            return
        matched_id = None
        try:
            if custom_logo and active_logo and os.path.exists(active_logo):
                from nemov.utils.color_utils import extract_dominant_brand_color, find_closest_theme_for_color
                dom_hex = extract_dominant_brand_color(active_logo)
                if dom_hex:
                    is_dark_mode = bool(ThemeManager.get_current_palette().is_dark)
                    matched_id = find_closest_theme_for_color(dom_hex, is_dark=is_dark_mode)
        except Exception:
            matched_id = None

        for cid, card in self.theme_cards.items():
            if hasattr(card, "set_logo_match"):
                card.set_logo_match(cid == matched_id)

    def save_club_info_action(self):
        """Saves club name, phone, and address into database."""
        try:
            from nemov.services.branding_service import BrandingService
            name = self.txt_club_name.text().strip()
            phone = self.txt_club_phone.text().strip()
            address = self.txt_club_address.text().strip()

            BrandingService.save_club_info(name=name, phone=phone, address=address)
            self.lbl_club_save_status.setText("✓ مشخصات باشگاه با موفقیت ذخیره شد")
            if not hasattr(self, "_club_save_status_timer") or self._club_save_status_timer is None:
                self._club_save_status_timer = QTimer(self)
                self._club_save_status_timer.setSingleShot(True)
                self._club_save_status_timer.timeout.connect(
                    lambda: self.lbl_club_save_status.setText("") if hasattr(self, "lbl_club_save_status") else None
                )
            self._club_save_status_timer.start(3000)
            self.branding_changed_signal.emit()
        except Exception as e:
            QMessageBox.critical(self, "خطا در ذخیره‌سازی", f"ذخیره مشخصات باشگاه با خطا مواجه شد:\n{e}")

    def upload_custom_logo_action(self):
        """Opens file dialog for trainer to upload custom club logo (PNG/JPG)."""
        try:
            from nemov.services.branding_service import BrandingService
            from nemov.utils.image_source_chooser import get_image_file_path

            chosen_path = get_image_file_path(
                self,
                dialog_title="انتخاب لوگوی اختصاصی باشگاه",
                file_filter="فایل‌های تصویری (*.png *.jpg *.jpeg *.bmp *.webp)"
            )
            if chosen_path and os.path.exists(chosen_path):
                BrandingService.save_custom_logo(chosen_path)
                self._refresh_logo_preview()
                self.branding_changed_signal.emit()
                QMessageBox.information(
                    self,
                    "بارگذاری لوگو",
                    "لوگوی اختصاصی باشگاه با موفقیت بارگذاری و فعال شد.\nاین لوگو در سربرگ پرینت‌ها و سایدبار اعمال گردید."
                )
        except Exception as e:
            QMessageBox.critical(self, "خطای بارگذاری", f"بارگذاری لوگو با خطا مواجه شد:\n{e}")

    def reset_to_default_logo_action(self):
        """Restores official Nemov default logo and clears custom club logo with 5s undo."""
        try:
            from nemov.services.branding_service import BrandingService
            reply = QMessageBox.question(
                self,
                "تایید بازنشانی لوگو",
                "آیا مطمئن هستید که می‌خواهید لوگوی اختصاصی را حذف کرده و به لوگوی پیش‌فرض نِمُو بازگردید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

            _, b_fg, _, _ = ThemeManager.get_tone_colors("blue")
            self.lbl_logo_status.setText("🛡️ لوگوی پیش‌فرض نِمُو در حال اعمال...")
            self.lbl_logo_status.setStyleSheet(f"color: {b_fg}; font-weight: bold; font-size: 12px;")
            self.btn_reset_logo.setEnabled(False)

            def commit_reset(_items):
                try:
                    BrandingService.reset_to_default_logo()
                    self._refresh_logo_preview()
                    self.branding_changed_signal.emit()
                except Exception as ex:
                    QMessageBox.critical(self, "خطا", f"بازنشانی لوگو با خطا مواجه شد:\n{ex}")

            def undo_reset(_items):
                self._refresh_logo_preview()

            self.undo_banner.start_countdown(
                item_count=1,
                pending_items=["custom_logo"],
                on_commit=commit_reset,
                on_undo=undo_reset,
                item_label="لوگوی اختصاصی باشگاه",
                duration_seconds=5,
            )
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"بازنشانی لوگو با خطا مواجه شد:\n{e}")

    def _set_theme_filter(self, mode: str):
        """Filters visible theme palette sections ('all', 'dark', 'light')."""
        if mode not in ("all", "dark", "light"):
            mode = "all"
        self._theme_filter_mode = mode
        if hasattr(self, "btn_filter_all"):
            self.btn_filter_all.setChecked(mode == "all")
        if hasattr(self, "btn_filter_dark"):
            self.btn_filter_dark.setChecked(mode == "dark")
        if hasattr(self, "btn_filter_light"):
            self.btn_filter_light.setChecked(mode == "light")
        if hasattr(self, "dark_section_widget"):
            self.dark_section_widget.setVisible(mode in ("all", "dark"))
        if hasattr(self, "light_section_widget"):
            self.light_section_widget.setVisible(mode in ("all", "light"))
        self._relayout_theme_grids()

    def _show_theme_undo_banner(self, prev_theme_id: str, new_theme_id: str):
        if not hasattr(self, "theme_undo_banner"):
            return
        self._undo_prev_theme_id = prev_theme_id
        prev_pal = ThemeManager.PALETTES.get(prev_theme_id)
        new_pal = ThemeManager.PALETTES.get(new_theme_id)
        prev_name = prev_pal.name_fa if prev_pal else prev_theme_id
        new_name = new_pal.name_fa if new_pal else new_theme_id
        self.lbl_theme_undo_msg.setText(f"🎨 تم «{new_name}» اعمال شد")
        self.btn_theme_undo.setText(f"↩️ بازگشت به «{prev_name}»")
        self.theme_undo_banner.show()
        self._theme_undo_timer.start()

    def _hide_theme_undo_banner(self):
        if hasattr(self, "_theme_undo_timer"):
            self._theme_undo_timer.stop()
        self._undo_prev_theme_id = None
        if hasattr(self, "theme_undo_banner"):
            self.theme_undo_banner.hide()

    def _on_theme_undo_clicked(self):
        prev_id = self._undo_prev_theme_id
        self._hide_theme_undo_banner()
        if prev_id:
            self._on_theme_card_clicked(prev_id, record_undo=False)

    def _on_dark_card_pair_picker(self, dark_theme_id: str):
        """Opens a popup menu on a Dark card to pick or reset its paired Light theme for Day/Night toggle."""
        try:
            from PyQt6.QtWidgets import QMenu
            from nemov.services.branding_service import BrandingService

            card = self.theme_cards.get(dark_theme_id)
            if card is None:
                return
            dark_pal = ThemeManager.PALETTES.get(dark_theme_id)
            dark_name = dark_pal.name_fa if dark_pal else dark_theme_id
            active_pair = BrandingService.get_light_pair_for_dark(dark_theme_id)
            default_pair = ThemeManager.DEFAULT_DARK_TO_LIGHT_PAIR.get(dark_theme_id, "crimson_light")

            menu = QMenu(self)
            menu.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            menu.setStyleSheet(ThemeManager.get_popup_menu_qss())
            hdr = menu.addAction(f"☀️ جفت روز برای «{dark_name}»")
            hdr.setEnabled(False)
            menu.addSeparator()

            for key, pal in ThemeManager.PALETTES.items():
                if not pal.is_dark:
                    prefix = "✓ " if key == active_pair else "   "
                    suffix = " (پیش‌فرض)" if key == default_pair else ""
                    act = menu.addAction(f"{prefix}{pal.name_fa}{suffix}")
                    act.triggered.connect(
                        lambda _c=False, did=dark_theme_id, lid=key: BrandingService.set_light_pair_for_dark(did, lid)
                    )

            menu.addSeparator()
            act_reset = menu.addAction("↩️ بازنشانی به جفت پیش‌فرض")
            act_reset.triggered.connect(
                lambda _c=False, did=dark_theme_id: BrandingService.reset_light_pair_for_dark(did)
            )
            anchor = getattr(card, "btn_pair_picker", None) or card
            menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height())))
        except Exception:
            pass

    def _on_theme_card_clicked(self, theme_id: str, record_undo: bool = True):
        """Handles selection of a theme palette card with instant, rock-solid switching."""
        try:
            from nemov.utils.theme_manager import ThemeManager
            from nemov.services.branding_service import BrandingService

            prev_id = ThemeManager.get_current_theme_key()

            # 1. Update card selection badges immediately
            if hasattr(self, "theme_cards"):
                for cid, c_card in self.theme_cards.items():
                    c_card.set_selected(cid == theme_id)

            # 2. Apply theme live to QApplication and all open windows
            ThemeManager.apply_theme(theme_id)

            # 3. Update logo preview box & theme-matched official logo
            if hasattr(self, "lbl_logo_preview"):
                p = ThemeManager.get_current_palette()
                self.lbl_logo_preview.setStyleSheet(f"""
                    QLabel#logo_preview_box {{
                        background-color: {p.bg_surface};
                        border: 2px solid {p.border_light};
                        border-radius: 12px;
                        color: {p.text_muted};
                        font-size: 26px;
                    }}
                """)
            self._refresh_logo_preview()

            # 4. Save selected theme & update per-dark-theme Day/Night pair memory
            BrandingService.save_selected_theme_id(theme_id)
            new_pal = ThemeManager.PALETTES.get(theme_id)
            prev_pal = ThemeManager.PALETTES.get(prev_id)
            if new_pal is not None:
                if new_pal.is_dark:
                    BrandingService.set_last_dark_theme_id(theme_id)
                elif record_undo and prev_pal is not None and prev_pal.is_dark and prev_id != theme_id:
                    BrandingService.set_last_dark_theme_id(prev_id)
                    BrandingService.set_light_pair_for_dark(prev_id, theme_id)

            self.branding_changed_signal.emit()

            # 5. Show brief Undo banner when switching to a distinct theme
            if record_undo and prev_id and prev_id != theme_id:
                self._show_theme_undo_banner(prev_id, theme_id)
            elif not record_undo:
                self._hide_theme_undo_banner()

        except Exception:
            pass

    def load_notification_history(self):
        if not hasattr(self, "table_notif_history"):
            return
        from nemov.services.notification_service import NotificationService
        records = NotificationService.get_history()
        self.table_notif_history.setRowCount(0)
        self._notif_checkboxes = []

        if not records:
            self.table_notif_history.setRowCount(1)
            empty_item = QTableWidgetItem("هیچ اعلانی در تاریخچه ثبت نشده است.")
            empty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_item.setForeground(QBrush(QColor("#888888")))
            self.table_notif_history.setSpan(0, 0, 1, 7)
            self.table_notif_history.setItem(0, 0, empty_item)
            return

        self.table_notif_history.clearSpans()
        self.table_notif_history.setRowCount(len(records))

        for row, rec in enumerate(records):
            # 0: Checkbox for multi-select
            chk_container = QWidget()
            chk_container.setStyleSheet("background: transparent;")
            chk_layout = QHBoxLayout(chk_container)
            chk_layout.setContentsMargins(0, 0, 0, 0)
            chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chk = QCheckBox()
            chk.setCursor(Qt.CursorShape.PointingHandCursor)
            chk.setProperty("notif_id", rec.id)
            chk_layout.addWidget(chk)
            self.table_notif_history.setCellWidget(row, 0, chk_container)
            self._notif_checkboxes.append(chk)

            # 1: Row Index (Persian digits)
            fa_idx = str(row + 1).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
            it_idx = QTableWidgetItem(fa_idx)
            it_idx.setData(Qt.ItemDataRole.UserRole, rec.id)
            it_idx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_notif_history.setItem(row, 1, it_idx)

            # 2: Title
            pal = ThemeManager.get_current_palette()
            it_title = QTableWidgetItem(rec.title or "-")
            it_title.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if "موعد" in (rec.title or "") or "سررسید" in (rec.title or ""):
                it_title.setForeground(QBrush(QColor("#FCA5A5" if pal.is_dark else "#DC2626")))
            else:
                it_title.setForeground(QBrush(QColor("#FDE68A" if pal.is_dark else "#B45309")))
            self.table_notif_history.setItem(row, 2, it_title)

            # 3: Description
            fa_desc = str(rec.description or rec.title or "-").translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
            it_desc = QTableWidgetItem(fa_desc)
            it_desc.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_notif_history.setItem(row, 3, it_desc)

            # 4: Date
            fa_date = str(rec.date_shamsi or "-").translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
            it_date = QTableWidgetItem(fa_date)
            it_date.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_notif_history.setItem(row, 4, it_date)

            # 5: Read Status
            is_read = bool(rec.is_read)
            status_str = "🟢 خوانده شده" if is_read else "🔴 خوانده نشده"
            it_status = QTableWidgetItem(status_str)
            it_status.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_status.setForeground(QBrush(QColor("#10B981" if is_read else "#F87171")))
            self.table_notif_history.setItem(row, 5, it_status)

            # 6: Single Delete Action Button (centered vertically & horizontally)
            act_widget = QWidget()
            act_widget.setStyleSheet("background: transparent;")
            act_layout = QHBoxLayout(act_widget)
            act_layout.setContentsMargins(4, 0, 4, 0)
            act_layout.setSpacing(6)
            act_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

            btn_del_one = QPushButton("🗑️ حذف")
            btn_del_one.setFixedSize(76, 30)
            btn_del_one.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del_one.setStyleSheet("""
                QPushButton {
                    background-color: #DC2626;
                    color: #FFFFFF;
                    border: none;
                    border-radius: 6px;
                    font-weight: bold;
                    font-size: 11.5px;
                    padding: 0px;
                }
                QPushButton:hover {
                    background-color: #B91C1C;
                }
            """)
            btn_del_one.clicked.connect(lambda _, nid=rec.id: self.delete_single_notification(nid))
            act_layout.addWidget(btn_del_one)
            self.table_notif_history.setCellWidget(row, 6, act_widget)

    def _get_selected_notification_ids(self) -> list:
        selected_ids = set()
        for chk in getattr(self, "_notif_checkboxes", []):
            if chk.isChecked():
                nid = chk.property("notif_id")
                if nid is not None:
                    selected_ids.add(int(nid))
        for idx in self.table_notif_history.selectionModel().selectedRows():
            row = idx.row()
            it = self.table_notif_history.item(row, 1)
            if it:
                nid = it.data(Qt.ItemDataRole.UserRole)
                if nid is not None:
                    selected_ids.add(int(nid))
        return list(selected_ids)

    def toggle_select_all_notifications(self):
        checkboxes = getattr(self, "_notif_checkboxes", [])
        if not checkboxes:
            return
        any_unchecked = any(not c.isChecked() for c in checkboxes)
        for c in checkboxes:
            c.setChecked(any_unchecked)
        if any_unchecked:
            self.table_notif_history.selectAll()
        else:
            self.table_notif_history.clearSelection()

    def _hide_table_rows_by_ids(self, table: QTableWidget, item_col: int, target_ids: list):
        id_set = set(target_ids)
        for r in range(table.rowCount() - 1, -1, -1):
            it = table.item(r, item_col)
            if it and it.data(Qt.ItemDataRole.UserRole) in id_set:
                table.hideRow(r)

    def delete_single_notification(self, notif_id: int):
        reply = QMessageBox.question(
            self,
            "تایید حذف اعلان",
            "آیا از حذف این اعلان از تاریخچه اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._hide_table_rows_by_ids(self.table_notif_history, 1, [notif_id])

        def commit_delete(ids):
            from nemov.services.notification_service import NotificationService
            NotificationService.delete_by_ids(ids)
            self.load_notification_history()
            self.notifications_changed_signal.emit()

        def undo_delete(_ids):
            self.load_notification_history()

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[notif_id],
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label="اعلان",
            duration_seconds=5,
        )

    def delete_selected_notifications(self):
        ids = self._get_selected_notification_ids()
        if not ids:
            QMessageBox.information(self, "انتخاب موارد", "لطفاً ابتدا یک یا چند اعلان را از لیست انتخاب (تیک) نمایید.")
            return
        fa_cnt = str(len(ids)).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        reply = QMessageBox.question(
            self,
            "حذف اعلانات انتخاب‌شده",
            f"آیا از حذف {fa_cnt} اعلان انتخاب‌شده از تاریخچه اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._hide_table_rows_by_ids(self.table_notif_history, 1, ids)

        def commit_delete(del_ids):
            from nemov.services.notification_service import NotificationService
            NotificationService.delete_by_ids(del_ids)
            self.load_notification_history()
            self.notifications_changed_signal.emit()

        def undo_delete(_del_ids):
            self.load_notification_history()

        self.undo_banner.start_countdown(
            item_count=len(ids),
            pending_items=ids,
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label="اعلان",
            duration_seconds=5,
        )

    def delete_all_notifications_history(self):
        checkboxes = getattr(self, "_notif_checkboxes", [])
        if not checkboxes:
            QMessageBox.information(self, "تاریخچه خالی", "هیچ اعلانی در تاریخچه برای حذف وجود ندارد.")
            return
        reply = QMessageBox.warning(
            self,
            "حذف همگانی تاریخچه اعلانات",
            "آیا از پاک کردن تمامی اعلانات موجود در تاریخچه اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        total_count = len(checkboxes)
        for r in range(self.table_notif_history.rowCount()):
            self.table_notif_history.hideRow(r)

        def commit_delete(_items):
            from nemov.services.notification_service import NotificationService
            NotificationService.delete_all_history()
            self.load_notification_history()
            self.notifications_changed_signal.emit()

        def undo_delete(_items):
            self.load_notification_history()

        self.undo_banner.start_countdown(
            item_count=total_count,
            pending_items=["all_notifications"],
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label="اعلان تاریخچه",
            duration_seconds=5,
        )

    def load_trainers_for_admin(self):
        trainers = get_all_trainers()
        self.table_trainers.setRowCount(len(trainers))

        for row, t in enumerate(trainers):
            it_row_num = QTableWidgetItem(str(row + 1))
            it_row_num.setData(Qt.ItemDataRole.UserRole, t["id"])
            self.table_trainers.setItem(row, 0, it_row_num)
            self.table_trainers.setItem(row, 1, QTableWidgetItem(t["full_name"]))
            self.table_trainers.setItem(row, 2, QTableWidgetItem(t["username"]))
            
            pass_val = t.get("password") or "-"
            item_pass = QTableWidgetItem(pass_val)
            if pass_val != "-":
                item_pass.setToolTip("رمز عبور مربی (جهت ورود به سیستم)")
            else:
                item_pass.setToolTip("رمز این مربی در نسخه‌های قبل ثبت شده است. برای مشاهده، از دکمه 'مشخصات مربی' یک رمز جدید برای او ثبت کنید.")
            self.table_trainers.setItem(row, 3, item_pass)

            self.table_trainers.setItem(row, 4, QTableWidgetItem(t["phone"]))
            self.table_trainers.setItem(row, 5, QTableWidgetItem(f"{t['member_count']} نفر"))

            for c in (0, 2, 3, 4, 5):
                item = self.table_trainers.item(row, c)
                if item:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            action_w = QWidget()
            action_w.setStyleSheet("background: transparent;")
            action_l = QHBoxLayout(action_w)
            action_l.setContentsMargins(4, 0, 4, 0)
            action_l.setSpacing(6)
            action_l.setAlignment(Qt.AlignmentFlag.AlignCenter)

            pal = ThemeManager.get_current_palette()
            b_bg, b_fg, b_bd, b_hv = ThemeManager.get_tone_colors("blue", pal)
            btn_details = QPushButton("👁️ مشخصات مربی")
            btn_details.setToolTip("مشاهده مشخصات کامل، رمز ریکاوری و تغییر رمز این مربی")
            btn_details.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_details.setFixedHeight(34)
            btn_details.setStyleSheet(f"""
                QPushButton {{
                    background-color: {b_bg};
                    color: {b_fg};
                    border: 1px solid {b_bd};
                    border-radius: 6px;
                    font-weight: bold;
                    padding: 2px 10px;
                    font-size: 11px;
                }}
                QPushButton:hover {{
                    background-color: {b_hv};
                    color: #FFFFFF;
                }}
            """)
            btn_details.clicked.connect(lambda _, tr=t: self.open_trainer_details(tr))

            btn_del = QPushButton("🗑️ حذف مربی")
            btn_del.setToolTip("حذف کامل حساب مربی به همراه تمام شاگردان، سوابق و برنامه‌ها")
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setFixedHeight(34)
            btn_del.setStyleSheet("""
                QPushButton {
                    background-color: transparent;
                    color: #EF4444;
                    border: 1px solid #DC2626;
                    border-radius: 6px;
                    font-weight: bold;
                    padding: 2px 10px;
                    font-size: 11px;
                }
                QPushButton:hover {
                    background-color: #DC2626;
                    color: #FFFFFF;
                }
            """)
            btn_del.clicked.connect(lambda _, t_id=t["id"], t_name=t["full_name"], m_cnt=t["member_count"]: self.admin_delete_trainer(t_id, t_name, m_cnt))
            action_l.addWidget(btn_details)
            action_l.addWidget(btn_del)
            self.table_trainers.setRowHeight(row, 62)
            self.table_trainers.setCellWidget(row, 6, action_w)

    def open_trainer_details(self, trainer_data: dict):
        from nemov.views.components.trainer_details_dialog import TrainerDetailsDialog
        dlg = TrainerDetailsDialog(self, trainer_data=trainer_data)
        dlg.exec()
        self.load_trainers_for_admin()

    def admin_delete_trainer(self, trainer_id: int, trainer_name: str, member_count: int):
        reply1 = QMessageBox.warning(
            self,
            "⚠️ تایید حذف مربی توسط مدیر ارشد",
            f"آیا مطمئن هستید که می‌خواهید مربی «{trainer_name}» را به همراه کلیه {member_count} شاگرد، سوابق و برنامه‌های ایشان حذف کنید؟\n\nاین عملیات غیرقابل بازگشت است!",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply1 != QMessageBox.StandardButton.Yes:
            return

        reply2 = QMessageBox.critical(
            self,
            "🔴 تایید نهایی حذف",
            f"تمامی اطلاعات مربی «{trainer_name}» از دیتابیس و فضای ابری پاک خواهد شد. آیا تایید می‌کنید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply2 != QMessageBox.StandardButton.Yes:
            return

        self._hide_table_rows_by_ids(self.table_trainers, 0, [trainer_id])

        def commit_delete(ids):
            for tid in ids:
                try:
                    delete_trainer_account(tid)
                except Exception as e:
                    QMessageBox.critical(self, "خطا", f"خطا در حذف مربی: {str(e)}")
            self.load_all_data()

        def undo_delete(_ids):
            self.load_trainers_for_admin()

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[trainer_id],
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label=f"مربی «{trainer_name}»",
            duration_seconds=5,
        )

    def open_change_phone_dialog(self):
        """Opens OTP verification modal to securely change the logged-in coach's phone number."""
        u = CurrentUser.get()
        if not u:
            return
        from nemov.views.components.change_phone_dialog import ChangePhoneDialog

        dlg = ChangePhoneDialog(
            current_phone=u.phone or "",
            trainer_name=u.full_name or u.username or "مربی",
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.verified_phone:
            try:
                update_trainer_profile(
                    user_id=u.id,
                    first_name=u.first_name or "",
                    last_name=u.last_name or "",
                    phone=dlg.verified_phone,
                    email=u.email,
                    birth_date_shamsi=u.birth_date_shamsi or "",
                    photo_path=u.photo_path,
                    username=u.username,
                )
                self.load_all_data()
                QMessageBox.information(
                    self,
                    "موفقیت",
                    f"شماره موبایل مربی با موفقیت به {dlg.verified_phone} تغییر یافت.",
                )
            except Exception as e:
                QMessageBox.critical(self, "خطا", f"خطا در ثبت شماره موبایل جدید: {str(e)}")

    def save_trainer_profile(self):
        u = CurrentUser.get()
        if not u:
            return

        username = self.txt_username.text().strip()
        first_name = self.txt_first_name.text().strip()
        last_name = self.txt_last_name.text().strip()
        phone = self.txt_phone.text().strip()
        email = self.txt_email.text().strip()
        birth_date = self.picker_birth_date.get_date()
        password = self.txt_password.text().strip()
        recovery_code = self.txt_recovery_code.text().strip()

        if not username:
            QMessageBox.warning(self, "خطا", "لطفاً نام کاربری را وارد کنید.")
            return

        if email:
            if "@" not in email or "." not in email:
                QMessageBox.warning(
                    self,
                    "خطا در آدرس ایمیل",
                    "لطفاً آدرس ایمیل را در قالب صحیح وارد کنید (مثال: coach@example.com)."
                )
                self.txt_email.setFocus()
                return

        from nemov.services.sms_service import SmsService

        current_norm = SmsService.normalize_phone_number(u.phone or "")
        entered_norm = SmsService.normalize_phone_number(phone)
        if entered_norm != current_norm:
            QMessageBox.warning(
                self,
                "نیاز به تایید پیامکی",
                "برای تغییر شماره موبایل مربی، لطفاً از دکمه «تغییر شماره» استفاده کنید تا کد تایید پیامکی ارسال شود.",
            )
            self.txt_phone.setText(u.phone or "")
            return

        phone = u.phone or ""

        photo_to_save = self.selected_photo_path if self.selected_photo_path is not None else u.photo_path
        try:
            update_trainer_profile(
                user_id=u.id,
                first_name=first_name,
                last_name=last_name,
                phone=phone,
                email=email,
                birth_date_shamsi=birth_date,
                photo_path=photo_to_save,
                username=username,
                password=password if password else None,
                recovery_code=recovery_code if recovery_code else None
            )
            QMessageBox.information(self, "موفقیت", "اطلاعات مربی با موفقیت به‌روزرسانی شد.")
            self.load_all_data()
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطا در ویرایش اطلاعات مربی: {str(e)}")


    def load_backups(self):
        backups = BackupService.get_all_backups()
        self.table.setRowCount(0)
        self._backup_checkboxes = []

        if not backups:
            self.table.setRowCount(1)
            empty_item = QTableWidgetItem("هیچ نسخه پشتیبانی در آرشیو ثبت نشده است.")
            empty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_item.setForeground(QBrush(QColor("#888888")))
            self.table.setSpan(0, 0, 1, 7)
            self.table.setItem(0, 0, empty_item)
            return

        self.table.clearSpans()
        self.table.setRowCount(len(backups))

        for row, b in enumerate(backups):
            # 0: Checkbox for multi-select
            chk_container = QWidget()
            chk_container.setStyleSheet("background: transparent;")
            chk_layout = QHBoxLayout(chk_container)
            chk_layout.setContentsMargins(0, 0, 0, 0)
            chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chk = QCheckBox()
            chk.setCursor(Qt.CursorShape.PointingHandCursor)
            chk.setProperty("backup_id", b.id)
            chk_layout.addWidget(chk)
            self.table.setCellWidget(row, 0, chk_container)
            self._backup_checkboxes.append(chk)

            # 1: Row number
            fa_idx = str(row + 1).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
            it_idx = QTableWidgetItem(fa_idx)
            it_idx.setData(Qt.ItemDataRole.UserRole, b.id)
            it_idx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 1, it_idx)

            # 2: File name
            item_name = QTableWidgetItem(b.file_name)
            item_name.setToolTip(b.file_name)
            self.table.setItem(row, 2, item_name)

            # 3: File Path / Location
            item_path = QTableWidgetItem(b.file_path or "-")
            item_path.setToolTip(b.file_path or "-")
            self.table.setItem(row, 3, item_path)

            # 4: Shamsi Date & Time
            self.table.setItem(row, 4, QTableWidgetItem(b.backup_date_shamsi))

            # 5: File Size
            self.table.setItem(row, 5, QTableWidgetItem(f"{b.backup_size_mb} MB"))

            for c in (1, 4, 5):
                item = self.table.item(row, c)
                if item:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            action_w = QWidget()
            action_w.setStyleSheet("background: transparent;")
            action_l = QHBoxLayout(action_w)
            action_l.setContentsMargins(4, 0, 4, 0)
            action_l.setSpacing(6)
            action_l.setAlignment(Qt.AlignmentFlag.AlignCenter)

            btn_restore = QPushButton("🔄 بازگردانی")
            btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_restore.setFixedHeight(29)
            btn_restore.setStyleSheet("background-color: #D97706; color: #FFFFFF; font-weight: bold; border-radius: 4px; min-height: 29px; max-height: 29px; padding: 0px 8px; font-size: 11px;")
            btn_restore.clicked.connect(lambda _, fp=b.file_path: self.restore_backup(fp))

            btn_delete = QPushButton("🗑️ حذف")
            btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_delete.setFixedHeight(29)
            btn_delete.setStyleSheet("background-color: #DC2626; color: #FFFFFF; font-weight: bold; border-radius: 4px; min-height: 29px; max-height: 29px; padding: 0px 8px; font-size: 11px;")
            btn_delete.clicked.connect(lambda _, b_id=b.id, fn=b.file_name: self.delete_backup_item(b_id, fn))

            action_l.addWidget(btn_restore)

            # If local file exists, add Open Folder button
            if b.file_path and not b.file_path.startswith("☁️") and not b.file_path.startswith("📧"):
                btn_open_folder = QPushButton("📂 پوشه")
                btn_open_folder.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_open_folder.setFixedHeight(29)
                btn_open_folder.setStyleSheet("background-color: #2563EB; color: #FFFFFF; font-weight: bold; border-radius: 4px; min-height: 29px; max-height: 29px; padding: 0px 8px; font-size: 11px;")
                btn_open_folder.clicked.connect(lambda _, fp=b.file_path: self.open_backup_folder(fp))
                action_l.addWidget(btn_open_folder)

            action_l.addWidget(btn_delete)
            self.table.setRowHeight(row, 46)
            self.table.setCellWidget(row, 6, action_w)

    def _get_selected_backup_ids(self) -> list:
        selected_ids = set()
        for chk in getattr(self, "_backup_checkboxes", []):
            if chk.isChecked():
                bid = chk.property("backup_id")
                if bid is not None:
                    selected_ids.add(int(bid))
        for idx in self.table.selectionModel().selectedRows():
            row = idx.row()
            it = self.table.item(row, 1)
            if it:
                bid = it.data(Qt.ItemDataRole.UserRole)
                if bid is not None:
                    selected_ids.add(int(bid))
        return list(selected_ids)

    def toggle_select_all_backups(self):
        checkboxes = getattr(self, "_backup_checkboxes", [])
        if not checkboxes:
            return
        any_unchecked = any(not c.isChecked() for c in checkboxes)
        for c in checkboxes:
            c.setChecked(any_unchecked)
        if any_unchecked:
            self.table.selectAll()
        else:
            self.table.clearSelection()

    def delete_selected_backups(self):
        ids = self._get_selected_backup_ids()
        if not ids:
            QMessageBox.information(self, "انتخاب موارد", "لطفاً ابتدا یک یا چند فایل پشتیبان را از لیست انتخاب (تیک) نمایید.")
            return
        fa_cnt = str(len(ids)).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        reply = QMessageBox.warning(
            self,
            "⚠️ حذف نسخه‌های پشتیبان انتخاب‌شده",
            f"آیا از حذف {fa_cnt} نسخه پشتیبان انتخاب‌شده اطمینان دارید؟\nفایل‌های انتخاب‌شده از روی حافظه سیستم پاک خواهند شد.\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._hide_table_rows_by_ids(self.table, 1, ids)

        def commit_delete(del_ids):
            try:
                for bid in del_ids:
                    BackupService.delete_backup(bid)
                self.load_backups()
            except Exception as e:
                QMessageBox.critical(self, "خطا", f"خطا در حذف نسخه‌های پشتیبان: {str(e)}")

        def undo_delete(_del_ids):
            self.load_backups()

        self.undo_banner.start_countdown(
            item_count=len(ids),
            pending_items=ids,
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label="نسخه پشتیبان",
            duration_seconds=5,
        )

    def delete_all_backups_history(self):
        checkboxes = getattr(self, "_backup_checkboxes", [])
        if not checkboxes:
            QMessageBox.information(self, "آرشیو خالی", "هیچ نسخه پشتیبانی در آرشیو برای حذف وجود ندارد.")
            return
        reply = QMessageBox.warning(
            self,
            "⚠️ حذف همگانی آرشیو پشتیبان",
            "آیا از پاک کردن تمامی نسخه‌های پشتیبان موجود در آرشیو اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        backup_ids = [b.id for b in BackupService.get_all_backups()]
        for r in range(self.table.rowCount()):
            self.table.hideRow(r)

        def commit_delete(del_ids):
            try:
                for bid in del_ids:
                    BackupService.delete_backup(bid)
                self.load_backups()
            except Exception as e:
                QMessageBox.critical(self, "خطا", f"خطا در حذف همگانی نسخه‌های پشتیبان: {str(e)}")

        def undo_delete(_del_ids):
            self.load_backups()

        self.undo_banner.start_countdown(
            item_count=len(backup_ids) or len(checkboxes),
            pending_items=backup_ids,
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label="نسخه پشتیبان آرشیو",
            duration_seconds=5,
        )

    def open_backup_folder(self, filepath: str):
        if not filepath or filepath.startswith("☁️") or filepath.startswith("📧"):
            return
        p = Path(filepath)
        folder = p.parent if p.suffix else p
        if not folder.exists():
            QMessageBox.warning(self, "خطا", f"پوشه مورد نظر در حافظه سیستم یافت نشد:\n{folder}")
            return
        try:
            import subprocess
            if p.exists() and p.is_file():
                subprocess.Popen(f'explorer /select,"{os.path.normpath(str(p))}"')
            else:
                os.startfile(os.path.normpath(str(folder)))
        except Exception as e:
            QMessageBox.warning(self, "خطا", f"خطا در باز کردن پوشه: {e}")

    def delete_backup_item(self, backup_id: int, file_name: str):
        reply = QMessageBox.warning(
            self,
            "⚠️ تایید حذف نسخه پشتیبان",
            f"آیا مطمئن هستید که می‌خواهید فایل پشتیبان «{file_name}» را حذف کنید؟\nاین فایل از روی حافظه سیستم پاک خواهد شد.\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._hide_table_rows_by_ids(self.table, 1, [backup_id])

        def commit_delete(ids):
            try:
                for bid in ids:
                    if not BackupService.delete_backup(bid):
                        QMessageBox.warning(self, "خطا", "یافتن یا حذف فایل پشتیبان با خطا مواجه شد.")
                self.load_backups()
            except Exception as e:
                QMessageBox.critical(self, "خطا", f"خطا در حذف فایل پشتیبان: {str(e)}")

        def undo_delete(_ids):
            self.load_backups()

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[backup_id],
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label=f"فایل «{file_name}»",
            duration_seconds=5,
        )

    def create_backup(self):
        from nemov.views.components.backup_destination_dialog import BackupDestinationDialog
        from datetime import datetime
        from nemov.utils.jalali_date import gregorian_to_shamsi

        dlg = BackupDestinationDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.selected_choice:
            return

        choice = dlg.selected_choice

        if choice == BackupDestinationDialog.CHOICE_SYSTEM:
            now = datetime.now()
            shamsi_date = gregorian_to_shamsi(now.date()).replace("/", "-")
            time_str = now.strftime("%H-%M-%S")
            default_filename = f"nemov_backup_{shamsi_date}_{time_str}.zip"

            from nemov.utils.export_utils import resolve_gym_export_path
            chosen_file, gym_folder_name = resolve_gym_export_path(
                default_filename,
                self,
                "انتخاب محل ذخیره نسخه پشتیبان در سیستم",
                "فایل فشرده پشتیبان (*.zip)"
            )
            if not chosen_file:
                return

            try:
                filepath = BackupService.create_backup(target_filepath=chosen_file)
                self.load_backups()
                from nemov.utils.logger import log_info
                log_info(f"Local backup created: {filepath}")
                QMessageBox.information(
                    self,
                    "موفقیت",
                    f"✅ نسخه پشتیبان با موفقیت در پوشه اختصاصی «{gym_folder_name}» ذخیره گردید:\n\n{filepath}"
                )
            except Exception as e:
                import traceback
                tb = traceback.format_exc()
                from nemov.utils.logger import log_error
                from nemov.views.components.error_dialog import show_error_dialog
                log_error(f"Error creating local backup: {e}\n{tb}")
                show_error_dialog(
                    parent=self.window(),
                    message="متاسفانه در ایجاد نسخه پشتیبان خطایی رخ داد.",
                    technical_details=tb,
                    title="خطا در پشتیبان‌گیری"
                )

        elif choice == BackupDestinationDialog.CHOICE_SERVER:
            u = CurrentUser.get()
            try:
                from nemov.services.license_service import LicenseService
                acct_phone = (LicenseService.get_instance().get_account_summary().get("phone") or "").strip()
            except Exception:
                acct_phone = ""
            phone = acct_phone or (u.phone if (u and u.phone) else "09336427711")
            trainer_name = u.full_name if u else "مربی محترم"

            from nemov.services.cloud_sync_service import can_use_cloud_media, get_pending_sync_count
            sync_videos = False
            if can_use_cloud_media():
                pending_count = get_pending_sync_count()
                if pending_count > 0:
                    from nemov.views.components.cloud_backup_choice_dialog import CloudBackupChoiceDialog
                    dlg_choice = CloudBackupChoiceDialog(pending_count=pending_count, parent=self)
                    if dlg_choice.exec() != QDialog.DialogCode.Accepted:
                        return
                    if dlg_choice.selected_choice == CloudBackupChoiceDialog.CHOICE_CANCEL:
                        return
                    elif dlg_choice.selected_choice == CloudBackupChoiceDialog.CHOICE_SYNC_AND_BACKUP:
                        sync_videos = True
                    else:
                        sync_videos = False

            self._start_cloud_backup_async(phone, trainer_name, sync_videos=sync_videos)

        elif choice == BackupDestinationDialog.CHOICE_INSTALL_DIR:
            try:
                filepath = BackupService.create_backup()
                self.load_backups()
                from nemov.utils.logger import log_info
                log_info(f"Local install dir backup created: {filepath}")
                QMessageBox.information(
                    self,
                    "موفقیت",
                    f"✅ نسخه پشتیبان با موفقیت در پوشه پیش‌فرض نصب نرم‌افزار ایجاد گردید:\n\n{filepath}"
                )
            except Exception as e:
                import traceback
                tb = traceback.format_exc()
                from nemov.utils.logger import log_error
                from nemov.views.components.error_dialog import show_error_dialog
                log_error(f"Error creating install dir backup: {e}\n{tb}")
                show_error_dialog(
                    parent=self.window(),
                    message="متاسفانه در ایجاد نسخه پشتیبان در پوشه پیش‌فرض نصب خطایی رخ داد.",
                    technical_details=tb,
                    title="خطا در پشتیبان‌گیری"
                )

    def _start_cloud_backup_async(self, phone: str, trainer_name: str, sync_videos: bool = False):
        self.progress_card.setVisible(True)
        self.btn_prog_close.setVisible(False)
        self.lbl_prog_title.setText("☁️ در حال ارسال نسخه پشتیبان به سرور...")
        self.lbl_prog_detail.setText("در حال برقراری ارتباط با سرور نِمُو...")
        self.backup_progress_bar.setValue(10)
        self._prog_state = "running"
        self._apply_progress_theme()

        self.cloud_worker = CloudBackupThread(phone, trainer_name, sync_videos=sync_videos)
        self.cloud_worker.progress_signal.connect(self._on_backup_progress)
        self.cloud_worker.finished_signal.connect(lambda ok, msg: self._on_cloud_backup_finished(ok, msg, phone))
        self.cloud_worker.start()

    def _on_backup_progress(self, percent: int, detail_msg: str):
        self.backup_progress_bar.setValue(percent)
        self.lbl_prog_detail.setText(detail_msg)

    def _on_autosave_toggled(self, checked: bool):
        try:
            from nemov.services.autosave_service import set_autosave_enabled, AutoSaveManager
            set_autosave_enabled(checked)
            mgr = AutoSaveManager.get_instance()
            if checked:
                mgr.start_cloud()
            else:
                mgr.stop_cloud()
        except Exception as e:
            print(f"Error toggling autosave: {e}")

    def _on_cloud_backup_finished(self, success: bool, msg: str, phone: str):
        self.btn_prog_close.setVisible(True)
        if success:
            BackupService.record_cloud_backup(phone)
            self.load_backups()
            try:
                from nemov.services.autosave_service import AutoSaveManager
                AutoSaveManager.get_instance().record_manual_backup_done()
            except Exception:
                pass
            try:
                main_w = self.window()
                if hasattr(main_w, "_view_exercises") and main_w._view_exercises is not None:
                    main_w._view_exercises.update_sync_button_state()
            except Exception:
                pass
            self.lbl_prog_title.setText("✅ پشتیبان‌گیری در سرور با موفقیت تکمیل شد!")
            self.lbl_prog_detail.setText(msg)
            self.backup_progress_bar.setValue(100)
            self._prog_state = "success"
            self._apply_progress_theme()
            QTimer.singleShot(6000, lambda: self.progress_card.setVisible(False))
        else:
            self.lbl_prog_title.setText("❌ خطا در پشتیبان‌گیری ابری")
            self._prog_state = "error"
            self._apply_progress_theme()
            self.lbl_prog_detail.setText(f"خطا: {msg}")

    def open_cloud_restore_dialog(self):
        from nemov.views.cloud_restore_dialog import CloudRestoreDialog
        u = CurrentUser.get()
        init_phone = u.phone if u else ""
        dlg = CloudRestoreDialog(self, initial_phone=init_phone)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.load_all_data()

    def open_cloud_history_dialog(self):
        from nemov.services.cloud_sync_service import can_use_cloud_history
        if not can_use_cloud_history():
            import webbrowser
            from nemov.services.license_service import LicenseService
            box = QMessageBox(self)
            box.setWindowTitle("ویژه پلن طلایی")
            box.setIcon(QMessageBox.Icon.Information)
            box.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            box.setText(
                "تاریخچه چندنسخه‌ای بکاپ ابری (نگهداری و بازگردانی تا ۱۰ نسخه قبلی) اختصاصی پلن طلایی است.\n"
                "در پلن‌های برنزی و نقره‌ای آخرین نسخه اطلاعات همیشه در ابر ذخیره و همگام‌سازی می‌شود."
            )
            btn_up = box.addButton("ارتقا به پلن طلایی", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("بستن", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() == btn_up:
                webbrowser.open(f"{LicenseService.get_instance().server_url}/checkout?plan=gold")
            return

        from nemov.views.components.cloud_history_dialog import CloudHistoryDialog
        u = CurrentUser.get()
        try:
            from nemov.services.license_service import LicenseService
            acct_phone = (LicenseService.get_instance().get_account_summary().get("phone") or "").strip()
        except Exception:
            acct_phone = ""
        phone = acct_phone or (u.phone if (u and u.phone) else "")
        if not phone:
            QMessageBox.information(self, "شماره مربی", "لطفاً ابتدا حساب اشتراک نِمو یا شماره موبایل مربی را در پروفایل ثبت کنید.")
            return
        dlg = CloudHistoryDialog(phone=phone, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.load_all_data()

    def restore_from_file(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self,
            "انتخاب فایل پشتیبان",
            "",
            "فایل‌های پشتیبان (*.db *.zip *.nemov_bak);;پایگاه‌داده SQLite (*.db);;فایل فشرده (*.zip)"
        )
        if filepath:
            self.restore_backup(filepath)

    def restore_backup(self, filepath: str):
        if not filepath:
            return
        if filepath.startswith("☁️"):
            self.open_cloud_restore_dialog()
            return
        if filepath.startswith("📧"):
            QMessageBox.information(
                self,
                "نسخه ارسالی به ایمیل",
                "این نسخه پشتیبان به ایمیل مربی ارسال شده است.\nجهت بازگردانی، فایل پیوست ارسال‌شده به ایمیلتان را دانلود نموده و از طریق دکمه «📁 بازگردانی از فایل خارجی...» آن را انتخاب کنید."
            )
            return

        reply = QMessageBox.warning(
            self,
            "تایید بازگردانی اطلاعات",
            "⚠️ آیا مطمئن هستید؟ با بازگردانی اطلاعات، تمام داده‌های فعلی جایگزین خواهند شد.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                BackupService.restore_backup(filepath)
                QMessageBox.information(self, "موفقیت", "اطلاعات دیتابیس و تصاویر با موفقیت بازگردانی شد. لطفا برنامه را یکبار باز و بست کنید.")
            except Exception as e:
                QMessageBox.critical(self, "خطا", f"خطا در بازگردانی: {str(e)}")

    def _refresh_tg_status_pill(self, pal=None):
        if not hasattr(self, "lbl_tg_status"):
            return
        if pal is None:
            pal = ThemeManager.get_current_palette()
        if getattr(self, "_tg_connected", False):
            bg, fg, bd, _ = ThemeManager.get_tone_colors("emerald", pal)
            self.lbl_tg_status.setText("متصل")
            self.lbl_tg_status.setStyleSheet(
                f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
                f"border-radius: 13px; padding: 0px 12px; font-size: 11px; font-weight: bold;"
            )
        else:
            bg = "#1E293B" if pal.is_dark else "#E2E8F0"
            fg = "#94A3B8" if pal.is_dark else "#475569"
            bd = "#334155" if pal.is_dark else "#CBD5E1"
            self.lbl_tg_status.setText("متصل نشده")
            self.lbl_tg_status.setStyleSheet(
                f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
                f"border-radius: 13px; padding: 0px 12px; font-size: 11px; font-weight: bold;"
            )

    def _set_tg_status_connected(self, connected: bool):
        self._tg_connected = bool(connected)
        try:
            self._refresh_tg_status_pill()
        except RuntimeError:
            pass

    def open_telegram_assistant(self):
        dlg = TelegramAssistantDialog(parent=self)
        dlg.connection_status_changed.connect(self._set_tg_status_connected)
        dlg.exec()

    def delete_current_trainer_account(self):
        u = CurrentUser.get()
        if not u:
            return

        if u.username == "admin" or u.role == "admin":
            QMessageBox.warning(self, "خطا", "حساب کاربری مدیر ارشد سیستم قابل حذف نمی‌باشد.")
            return

        reply1 = QMessageBox.warning(
            self,
            "⚠️ هشدار حذف کامل حساب کاربری مربی",
            f"آیا مطمئن هستید که می‌خواهید حساب کاربری «{u.display_name}» را به همراه کلیه شاگردان، سوابق و برنامه‌ها حذف کنید؟\n\nاین عملیات غیرقابل بازگشت است!",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply1 != QMessageBox.StandardButton.Yes:
            return

        reply2 = QMessageBox.critical(
            self,
            "🔴 تایید نهایی حذف",
            "کلیه اطلاعات این مربی از حافظه سیستم و سرور پاک خواهد شد. آیا تایید نهایی را صادر می‌کنید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply2 != QMessageBox.StandardButton.Yes:
            return

        user_id = u.id
        display_name = u.display_name
        if hasattr(self, "btn_del_account"):
            self.btn_del_account.setEnabled(False)

        def commit_delete(ids):
            for uid in ids:
                try:
                    delete_trainer_account(uid)
                    CurrentUser.logout()
                    self.account_deleted_signal.emit()
                except Exception as e:
                    if hasattr(self, "btn_del_account"):
                        self.btn_del_account.setEnabled(True)
                    QMessageBox.critical(self, "خطا", f"خطا در حذف حساب کاربری: {str(e)}")

        def undo_delete(_ids):
            if hasattr(self, "btn_del_account"):
                self.btn_del_account.setEnabled(True)

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[user_id],
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label=f"حساب مربی «{display_name}»",
            duration_seconds=5,
        )

