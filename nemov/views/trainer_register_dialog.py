import math
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import config
from nemov.auth.authentication import CurrentUser, check_username_exists, register_trainer
from nemov.utils.image_utils import (
    get_circular_pixmap,
    get_gender_default_avatar,
    normalize_gender_key,
)
from nemov.utils.security import normalize_digits
from nemov.utils.theme_manager import ThemeManager
from nemov.utils.ui_scaling import compute_responsive_size, create_transparent_scroll_area
from nemov.views.components.field_validator import (
    MicroWarningLabel,
    validate_birthdate_age,
    validate_phone,
)
from nemov.views.components.jalali_calendar_widget import JalaliDatePicker


def _rgba(hex_color: str, alpha: float) -> str:
    c = QColor(str(hex_color))
    if not c.isValid():
        c = QColor("#888888")
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.3f})"


# =============================================================================
# @2x DPR Vector Icons (QPainter — zero missing unicode glyphs or emoji boxes)
# =============================================================================

def _new_icon_canvas(size: int) -> Tuple[QPixmap, QPainter]:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pm, p


def _make_camera_icon(color_hex: str, size: int = 13) -> QIcon:
    pm, p = _new_icon_canvas(size)
    col = QColor(color_hex)
    p.setPen(QPen(col, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(1.4, 3.4, size - 2.8, size - 5.2), 2.0, 2.0)
    top_notch = QPainterPath()
    top_notch.moveTo(size * 0.34, 3.4)
    top_notch.lineTo(size * 0.42, 1.8)
    top_notch.lineTo(size * 0.58, 1.8)
    top_notch.lineTo(size * 0.66, 3.4)
    p.drawPath(top_notch)
    p.drawEllipse(QPointF(size / 2.0, size * 0.58), size * 0.17, size * 0.17)
    p.end()
    return QIcon(pm)


def _make_eye_icon(color_hex: str, crossed: bool = False, size: int = 18) -> QIcon:
    pm, p = _new_icon_canvas(size)
    col = QColor(color_hex)
    p.setPen(QPen(col, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    cx, cy = size / 2.0, size / 2.0
    rx, ry = size * 0.39, size * 0.25
    eye = QPainterPath()
    eye.moveTo(cx - rx, cy)
    eye.quadTo(cx, cy - ry * 1.65, cx + rx, cy)
    eye.quadTo(cx, cy + ry * 1.65, cx - rx, cy)
    p.drawPath(eye)
    p.setBrush(col)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(cx, cy), size * 0.11, size * 0.11)
    if crossed:
        p.setPen(QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx - rx * 0.82, cy + ry * 1.25), QPointF(cx + rx * 0.82, cy - ry * 1.25))
    p.end()
    return QIcon(pm)


def _make_gender_icon(gender: str, color_hex: str, size: int = 16) -> QIcon:
    pm, p = _new_icon_canvas(size)
    col = QColor(color_hex)
    p.setPen(QPen(col, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if normalize_gender_key(gender) == "female":
        cx, cy, r = size * 0.50, size * 0.38, size * 0.24
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.drawLine(QPointF(cx, cy + r), QPointF(cx, size * 0.89))
        p.drawLine(QPointF(cx - size * 0.18, size * 0.74), QPointF(cx + size * 0.18, size * 0.74))
    else:
        cx, cy, r = size * 0.41, size * 0.58, size * 0.24
        p.drawEllipse(QPointF(cx, cy), r, r)
        sx = cx + r * math.cos(math.radians(-45))
        sy = cy + r * math.sin(math.radians(-45))
        ex, ey = size * 0.82, size * 0.19
        p.drawLine(QPointF(sx, sy), QPointF(ex, ey))
        p.drawLine(QPointF(ex - size * 0.22, ey), QPointF(ex, ey))
        p.drawLine(QPointF(ex, ey + size * 0.22), QPointF(ex, ey))
    p.end()
    return QIcon(pm)


def _make_check_icon(color_hex: str, size: int = 13) -> QIcon:
    pm, p = _new_icon_canvas(size)
    p.setPen(QPen(QColor(color_hex), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(size * 0.18, size * 0.54), QPointF(size * 0.42, size * 0.77))
    p.drawLine(QPointF(size * 0.42, size * 0.77), QPointF(size * 0.84, size * 0.25))
    p.end()
    return QIcon(pm)


def _make_arrow_icon(direction: str, color_hex: str, size: int = 14) -> QIcon:
    pm, p = _new_icon_canvas(size)
    p.setPen(QPen(QColor(color_hex), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    cy = size / 2.0
    p.drawLine(QPointF(size * 0.22, cy), QPointF(size * 0.78, cy))
    if direction == "left":
        p.drawLine(QPointF(size * 0.44, cy - 3.6), QPointF(size * 0.20, cy))
        p.drawLine(QPointF(size * 0.20, cy), QPointF(size * 0.44, cy + 3.6))
    else:
        p.drawLine(QPointF(size * 0.56, cy - 3.6), QPointF(size * 0.80, cy))
        p.drawLine(QPointF(size * 0.80, cy), QPointF(size * 0.56, cy + 3.6))
    p.end()
    return QIcon(pm)


def _make_shield_icon(color_hex: str, size: int = 16) -> QIcon:
    pm, p = _new_icon_canvas(size)
    p.setPen(QPen(QColor(color_hex), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    cx = size / 2.0
    sh = QPainterPath()
    sh.moveTo(cx, size * 0.12)
    sh.lineTo(size * 0.83, size * 0.24)
    sh.lineTo(size * 0.83, size * 0.51)
    sh.cubicTo(size * 0.83, size * 0.72, cx, size * 0.89, cx, size * 0.89)
    sh.cubicTo(cx, size * 0.89, size * 0.17, size * 0.72, size * 0.17, size * 0.51)
    sh.lineTo(size * 0.17, size * 0.24)
    sh.closeSubpath()
    p.drawPath(sh)
    p.end()
    return QIcon(pm)


def _make_cloud_icon(color_hex: str, size: int = 16) -> QIcon:
    pm, p = _new_icon_canvas(size)
    p.setPen(QPen(QColor(color_hex), 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(size * 0.26, size * 0.73)
    path.lineTo(size * 0.75, size * 0.73)
    path.cubicTo(size * 0.88, size * 0.73, size * 0.90, size * 0.50, size * 0.74, size * 0.47)
    path.cubicTo(size * 0.74, size * 0.24, size * 0.44, size * 0.19, size * 0.36, size * 0.39)
    path.cubicTo(size * 0.16, size * 0.36, size * 0.10, size * 0.73, size * 0.26, size * 0.73)
    p.drawPath(path)
    p.end()
    return QIcon(pm)


def _make_check_circle_pixmap(bg_hex: str, fg_hex: str, size: int = 24) -> QPixmap:
    pm, p = _new_icon_canvas(size)
    p.setBrush(QColor(bg_hex))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(0.0, 0.0, size, size))
    p.setPen(QPen(QColor(fg_hex), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(size * 0.27, size * 0.53), QPointF(size * 0.44, size * 0.70))
    p.drawLine(QPointF(size * 0.44, size * 0.70), QPointF(size * 0.75, size * 0.33))
    p.end()
    return pm


class _ClickableAvatarLabel(QLabel):
    clicked = pyqtSignal()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class TrainerRegisterDialog(QDialog):
    """
    Model 1 redesigned 2-step trainer registration dialog:
      - Shared Hero Header with live name, gender badge, circular avatar + camera overlay
      - 2-Step clickable Stepper Bar
      - Page 0: Personal info, gender toggle, contact/birthdate, email, cloud restore
      - Page 1: Username w/ availability check, password + 4-bar strength meter, recovery card
    """

    registration_success = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ثبت‌نام مربی جدید - نرم‌افزار مدیریت ورزشی نِمُو (Nemov)")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        dlg_w, dlg_h = compute_responsive_size(560, 675, widget=self, min_w=380, min_h=380)
        self.resize(dlg_w, dlg_h)
        self.setMinimumSize(min(380, dlg_w), min(380, dlg_h))

        self.selected_photo_path: Optional[str] = None
        self._selected_gender: str = "male"
        self._current_step: int = 0
        self._eye_bindings = []
        self._theme_connected = False

        self.init_ui()
        self._apply_theme_styles()
        self._refresh_hero_header()
        self._refresh_stepper()
        self._update_password_strength()

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
            self._theme_connected = True
        except Exception:
            self._theme_connected = False

    # =========================================================================
    # Public Properties & Helpers
    # =========================================================================

    @property
    def selected_gender(self) -> str:
        return self._selected_gender

    def set_gender(self, gender: str):
        norm = normalize_gender_key(gender)
        self._selected_gender = norm
        self._refresh_hero_header()
        self._apply_gender_toggle_styles()

    @staticmethod
    def calculate_password_strength(password: str) -> Tuple[int, str, str]:
        """Returns (score 0..4, Persian label, hex color) for password strength meter."""
        pw = str(password or "")
        if not pw:
            return 0, "", "#475569"
        pts = 0
        if len(pw) >= 6:
            pts += 1
        if len(pw) >= 8:
            pts += 1
        has_upper = bool(re.search(r"[A-Z]", pw))
        has_lower = bool(re.search(r"[a-z]", pw))
        has_digit = bool(re.search(r"[0-9۰-۹٠-٩]", pw))
        has_sym = bool(re.search(r"[^A-Za-z0-9۰-۹٠-٩\s]", pw))
        if (has_upper and has_lower) or (has_digit and (has_upper or has_lower)):
            pts += 1
        if has_sym or (has_upper and has_lower and has_digit):
            pts += 1
        score = max(1, min(4, pts))
        mapping = {
            1: ("ضعیف", "#EF4444"),
            2: ("متوسط", "#F59E0B"),
            3: ("خوب", "#3B82F6"),
            4: ("قوی (عالی)", "#10B981"),
        }
        label, color = mapping[score]
        return score, label, color

    def go_to_step(self, index: int):
        idx = 0 if int(index) <= 0 else 1
        self._current_step = idx
        self.stack.setCurrentIndex(idx)
        self._refresh_stepper()
        self._refresh_hero_header()

    # =========================================================================
    # UI Construction
    # =========================================================================

    def init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(10)

        # Shared Hero Header Card
        self.hero_card = QFrame()
        self.hero_card.setObjectName("regHeroCard")
        hero_lay = QHBoxLayout(self.hero_card)
        hero_lay.setContentsMargins(16, 12, 16, 12)
        hero_lay.setSpacing(14)

        # Avatar host with overlaid circular camera button
        self.avatar_host = QWidget()
        self.avatar_host.setFixedSize(76, 76)
        self.avatar_host.setStyleSheet("background: transparent;")

        self.lbl_photo_preview = _ClickableAvatarLabel(self.avatar_host)
        self.lbl_photo_preview.setFixedSize(72, 72)
        self.lbl_photo_preview.move(2, 2)
        self.lbl_photo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_photo_preview.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_photo_preview.setToolTip("کلیک برای انتخاب یا ثبت تصویر مربی")
        self.lbl_photo_preview.clicked.connect(self.choose_photo)

        self.btn_camera_badge = QPushButton(self.avatar_host)
        self.btn_camera_badge.setObjectName("regCameraBadge")
        self.btn_camera_badge.setFixedSize(26, 26)
        self.btn_camera_badge.move(0, 48)
        self.btn_camera_badge.setIconSize(QSize(13, 13))
        self.btn_camera_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_camera_badge.setToolTip("انتخاب عکس شخصی")
        self.btn_camera_badge.setAutoDefault(False)
        self.btn_camera_badge.clicked.connect(self.choose_photo)

        hero_lay.addWidget(self.avatar_host, 0, Qt.AlignmentFlag.AlignVCenter)

        # Hero text column
        hero_info = QVBoxLayout()
        hero_info.setSpacing(4)

        self.lbl_hero_name = QLabel("مربی جدید")
        hero_info.addWidget(self.lbl_hero_name)

        self.lbl_hero_hint = QLabel("برای انتخاب عکس شخصی روی آواتار کلیک کنید")
        hero_info.addWidget(self.lbl_hero_hint)

        pills_row = QHBoxLayout()
        pills_row.setSpacing(8)
        self.lbl_gender_pill = QLabel("مربی آقا")
        self.lbl_gender_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_gender_pill.setFixedHeight(24)
        pills_row.addWidget(self.lbl_gender_pill)

        self.lbl_hero_username = QLabel("")
        self.lbl_hero_username.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_hero_username.setFixedHeight(24)
        self.lbl_hero_username.setVisible(False)
        pills_row.addWidget(self.lbl_hero_username)
        pills_row.addStretch(1)
        hero_info.addLayout(pills_row)

        hero_lay.addLayout(hero_info, 1)
        root.addWidget(self.hero_card)

        # 2-Step Stepper Bar
        self.stepper_card = QFrame()
        self.stepper_card.setObjectName("regStepperCard")
        st_lay = QHBoxLayout(self.stepper_card)
        st_lay.setContentsMargins(10, 8, 10, 8)
        st_lay.setSpacing(8)

        self.btn_step1 = QPushButton()
        self.btn_step1.setObjectName("regStep1Btn")
        self.btn_step1.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_step1.setFixedHeight(32)
        self.btn_step1.setAutoDefault(False)
        self.btn_step1.clicked.connect(lambda: self.go_to_step(0))
        s1_lay = QHBoxLayout(self.btn_step1)
        s1_lay.setContentsMargins(8, 0, 8, 0)
        s1_lay.setSpacing(6)
        self.lbl_step1_num = QLabel("۱")
        self.lbl_step1_num.setFixedSize(22, 22)
        self.lbl_step1_num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_step1_txt = QLabel("گام ۱: مشخصات فردی و تماس")
        s1_lay.addWidget(self.lbl_step1_num)
        s1_lay.addWidget(self.lbl_step1_txt)
        st_lay.addWidget(self.btn_step1, 1)

        self.stepper_line = QFrame()
        self.stepper_line.setFixedSize(28, 2)
        st_lay.addWidget(self.stepper_line, 0, Qt.AlignmentFlag.AlignVCenter)

        self.step2_chip = QFrame()
        self.step2_chip.setObjectName("regStep2Chip")
        self.step2_chip.setFixedHeight(32)
        s2_lay = QHBoxLayout(self.step2_chip)
        s2_lay.setContentsMargins(8, 0, 8, 0)
        s2_lay.setSpacing(6)
        self.lbl_step2_num = QLabel("۲")
        self.lbl_step2_num.setFixedSize(22, 22)
        self.lbl_step2_num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_step2_txt = QLabel("گام ۲: حساب کاربری و امنیت")
        s2_lay.addWidget(self.lbl_step2_num)
        s2_lay.addWidget(self.lbl_step2_txt)
        st_lay.addWidget(self.step2_chip, 1)

        root.addWidget(self.stepper_card)

        # 2-Page Stacked Widget
        self.stack = QStackedWidget()
        self.stack.setObjectName("regStack")
        self.page_step1 = self._build_step1_page()
        self.page_step2 = self._build_step2_page()
        self.stack.addWidget(self.page_step1)
        self.stack.addWidget(self.page_step2)
        root.addWidget(self.stack, 1)

    def _build_step1_page(self) -> QWidget:
        page = QWidget()
        p_lay = QVBoxLayout(page)
        p_lay.setContentsMargins(0, 0, 0, 0)
        p_lay.setSpacing(10)

        content = QWidget()
        content.setObjectName("regStep1Content")
        c_lay = QVBoxLayout(content)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(10)

        self.step1_card = QFrame()
        self.step1_card.setObjectName("regFormCard")
        f_lay = QVBoxLayout(self.step1_card)
        f_lay.setContentsMargins(16, 12, 16, 12)
        f_lay.setSpacing(9)

        self.lbl_s1_heading = QLabel("مشخصات فردی و راه‌های ارتباطی")
        f_lay.addWidget(self.lbl_s1_heading)

        # Row 1: First Name & Last Name
        row_name = QHBoxLayout()
        row_name.setSpacing(10)

        v_fn = QVBoxLayout()
        v_fn.setSpacing(4)
        self.lbl_fn = QLabel("نام مربی:")
        self.txt_first_name = QLineEdit()
        self.txt_first_name.setFixedHeight(36)
        self.txt_first_name.setPlaceholderText("نام")
        self.txt_first_name.textChanged.connect(self._refresh_hero_header)
        v_fn.addWidget(self.lbl_fn)
        v_fn.addWidget(self.txt_first_name)

        v_ln = QVBoxLayout()
        v_ln.setSpacing(4)
        self.lbl_ln = QLabel("نام خانوادگی:")
        self.txt_last_name = QLineEdit()
        self.txt_last_name.setFixedHeight(36)
        self.txt_last_name.setPlaceholderText("نام خانوادگی")
        self.txt_last_name.textChanged.connect(self._refresh_hero_header)
        v_ln.addWidget(self.lbl_ln)
        v_ln.addWidget(self.txt_last_name)

        row_name.addLayout(v_fn, 1)
        row_name.addLayout(v_ln, 1)
        f_lay.addLayout(row_name)

        # Row 2: Gender Segmented Toggle
        v_gen = QVBoxLayout()
        v_gen.setSpacing(4)
        self.lbl_gender_caption = QLabel("جنسیت مربی:")
        v_gen.addWidget(self.lbl_gender_caption)

        gen_row = QHBoxLayout()
        gen_row.setSpacing(10)

        self.btn_gender_male = QPushButton(" آقا")
        self.btn_gender_male.setObjectName("regGenderMaleBtn")
        self.btn_gender_male.setFixedHeight(36)
        self.btn_gender_male.setIconSize(QSize(16, 16))
        self.btn_gender_male.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_gender_male.setAutoDefault(False)
        self.btn_gender_male.clicked.connect(lambda: self.set_gender("male"))

        self.btn_gender_female = QPushButton(" خانم")
        self.btn_gender_female.setObjectName("regGenderFemaleBtn")
        self.btn_gender_female.setFixedHeight(36)
        self.btn_gender_female.setIconSize(QSize(16, 16))
        self.btn_gender_female.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_gender_female.setAutoDefault(False)
        self.btn_gender_female.clicked.connect(lambda: self.set_gender("female"))

        gen_row.addWidget(self.btn_gender_male, 1)
        gen_row.addWidget(self.btn_gender_female, 1)
        v_gen.addLayout(gen_row)
        f_lay.addLayout(v_gen)

        # Row 3: Phone & Birthdate
        row_contact = QHBoxLayout()
        row_contact.setSpacing(10)

        v_ph = QVBoxLayout()
        v_ph.setSpacing(3)
        self.lbl_phone = QLabel("شماره همراه:")
        self.txt_phone = QLineEdit()
        self.txt_phone.setFixedHeight(36)
        self.txt_phone.setPlaceholderText("09123456789")
        self.txt_phone.setMaxLength(11)
        self.txt_phone.editingFinished.connect(self._validate_phone)
        self.lbl_phone_warn = MicroWarningLabel()
        v_ph.addWidget(self.lbl_phone)
        v_ph.addWidget(self.txt_phone)
        v_ph.addWidget(self.lbl_phone_warn)

        v_bd = QVBoxLayout()
        v_bd.setSpacing(3)
        self.lbl_birth = QLabel("تاریخ تولد (شمسی):")
        self.picker_birth_date = JalaliDatePicker(default_today=False)
        self.picker_birth_date.setFixedHeight(36)
        self.picker_birth_date.date_changed.connect(self._validate_birth)
        self.lbl_birth_warn = MicroWarningLabel()
        v_bd.addWidget(self.lbl_birth)
        v_bd.addWidget(self.picker_birth_date)
        v_bd.addWidget(self.lbl_birth_warn)

        row_contact.addLayout(v_ph, 1)
        row_contact.addLayout(v_bd, 1)
        f_lay.addLayout(row_contact)

        # Row 4: Optional Email
        v_em = QVBoxLayout()
        v_em.setSpacing(4)
        self.lbl_email = QLabel("آدرس ایمیل (اختیاری):")
        self.txt_email = QLineEdit()
        self.txt_email.setFixedHeight(36)
        self.txt_email.setPlaceholderText("مثال: coach@example.com")
        v_em.addWidget(self.lbl_email)
        v_em.addWidget(self.txt_email)
        f_lay.addLayout(v_em)

        c_lay.addWidget(self.step1_card)

        # Subtle Cloud Restore Banner
        self.cloud_banner = QFrame()
        self.cloud_banner.setObjectName("regCloudBanner")
        cb_lay = QHBoxLayout(self.cloud_banner)
        cb_lay.setContentsMargins(12, 8, 12, 8)
        cb_lay.setSpacing(8)
        self.lbl_cloud_icon = QLabel()
        self.lbl_cloud_icon.setFixedSize(18, 18)
        self.lbl_cloud_text = QLabel("قبلاً در سیستم دیگری حساب داشته‌اید؟")
        self.btn_cloud_help = QPushButton("بازیابی با شماره موبایل")
        self.btn_cloud_help.setObjectName("regCloudRestoreBtn")
        self.btn_cloud_help.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cloud_help.setAutoDefault(False)
        self.btn_cloud_help.clicked.connect(self.restore_from_cloud_dialog)
        cb_lay.addWidget(self.lbl_cloud_icon)
        cb_lay.addWidget(self.lbl_cloud_text, 1)
        cb_lay.addWidget(self.btn_cloud_help)
        c_lay.addWidget(self.cloud_banner)

        c_lay.addStretch(1)
        scroll = create_transparent_scroll_area(content, "trainer_reg_s1")
        p_lay.addWidget(scroll, 1)

        # Footer Row
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.btn_cancel = QPushButton("انصراف")
        self.btn_cancel.setObjectName("regCancelBtn")
        self.btn_cancel.setFixedSize(96, 42)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.setAutoDefault(False)
        self.btn_cancel.clicked.connect(self.reject)

        self.btn_next_step = QPushButton("مرحله بعد: حساب کاربری و امنیت ")
        self.btn_next_step.setObjectName("regNextStepBtn")
        self.btn_next_step.setFixedHeight(42)
        self.btn_next_step.setIconSize(QSize(14, 14))
        self.btn_next_step.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.btn_next_step.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next_step.setAutoDefault(False)
        self.btn_next_step.clicked.connect(self._on_next_step_clicked)

        foot.addWidget(self.btn_cancel)
        foot.addWidget(self.btn_next_step, 1)
        p_lay.addLayout(foot)

        return page

    @staticmethod
    def _reserve_inline_slot(lbl: QLabel, height: int = 18) -> None:
        """Reserves fixed vertical space even while hidden so cards never shift vertically."""
        lbl.setFixedHeight(height)
        sp = lbl.sizePolicy()
        sp.setRetainSizeWhenHidden(True)
        lbl.setSizePolicy(sp)

    def _build_step2_page(self) -> QWidget:
        page = QWidget()
        p_lay = QVBoxLayout(page)
        p_lay.setContentsMargins(0, 0, 0, 0)
        p_lay.setSpacing(10)

        content = QWidget()
        content.setObjectName("regStep2Content")
        c_lay = QVBoxLayout(content)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(10)

        # Main Credentials Card
        self.step2_card = QFrame()
        self.step2_card.setObjectName("regFormCard")
        f_lay = QVBoxLayout(self.step2_card)
        f_lay.setContentsMargins(16, 10, 16, 10)
        f_lay.setSpacing(7)

        self.lbl_s2_heading = QLabel("اطلاعات ورود به برنامه")
        f_lay.addWidget(self.lbl_s2_heading)

        # Username + Live Availability Hint
        v_user = QVBoxLayout()
        v_user.setSpacing(3)
        self.lbl_username = QLabel("نام کاربری انگلیسی (جهت ورود):")
        self.txt_username = QLineEdit()
        self.txt_username.setFixedHeight(36)
        self.txt_username.setPlaceholderText("مثلاً: coach_ali")
        self.txt_username.textChanged.connect(self._on_username_changed)
        self.lbl_username_hint = QLabel("")
        self._reserve_inline_slot(self.lbl_username_hint, 18)
        self.lbl_username_hint.setVisible(False)
        v_user.addWidget(self.lbl_username)
        v_user.addWidget(self.txt_username)
        v_user.addWidget(self.lbl_username_hint)
        f_lay.addLayout(v_user)

        # Password + Confirm Password (2-col)
        row_pass = QHBoxLayout()
        row_pass.setSpacing(10)

        v_p1 = QVBoxLayout()
        v_p1.setSpacing(4)
        self.lbl_pass1 = QLabel("کلمه عبور:")
        p1_box = QHBoxLayout()
        p1_box.setSpacing(5)
        self.txt_password = QLineEdit()
        self.txt_password.setFixedHeight(36)
        self.txt_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_password.setPlaceholderText("کلمه عبور جدید")
        self.txt_password.textChanged.connect(self.clear_pass_confirm_error)
        self.txt_password.textChanged.connect(self._update_password_strength)
        self.btn_eye1 = self._create_eye_button(self.txt_password)
        p1_box.addWidget(self.txt_password, 1)
        p1_box.addWidget(self.btn_eye1)
        v_p1.addWidget(self.lbl_pass1)
        v_p1.addLayout(p1_box)

        v_p2 = QVBoxLayout()
        v_p2.setSpacing(4)
        self.lbl_pass2 = QLabel("تکرار کلمه عبور:")
        p2_box = QHBoxLayout()
        p2_box.setSpacing(5)
        self.txt_password_confirm = QLineEdit()
        self.txt_password_confirm.setFixedHeight(36)
        self.txt_password_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_password_confirm.setPlaceholderText("تکرار کلمه عبور")
        self.txt_password_confirm.textChanged.connect(self.clear_pass_confirm_error)
        self.btn_eye2 = self._create_eye_button(self.txt_password_confirm)
        p2_box.addWidget(self.txt_password_confirm, 1)
        p2_box.addWidget(self.btn_eye2)
        v_p2.addWidget(self.lbl_pass2)
        v_p2.addLayout(p2_box)

        row_pass.addLayout(v_p1, 1)
        row_pass.addLayout(v_p2, 1)
        f_lay.addLayout(row_pass)

        self.lbl_pass_confirm_error = QLabel()
        self.lbl_pass_confirm_error.setWordWrap(True)
        self._reserve_inline_slot(self.lbl_pass_confirm_error, 18)
        self.lbl_pass_confirm_error.setVisible(False)
        f_lay.addWidget(self.lbl_pass_confirm_error)

        # 4-Segment Password Strength Meter
        st_hdr = QHBoxLayout()
        self.lbl_strength_caption = QLabel("میزان امنیت کلمه عبور:")
        self.lbl_strength_text = QLabel("")
        st_hdr.addWidget(self.lbl_strength_caption)
        st_hdr.addStretch(1)
        st_hdr.addWidget(self.lbl_strength_text)
        f_lay.addLayout(st_hdr)

        bars_row = QHBoxLayout()
        bars_row.setSpacing(6)
        self._strength_bars = []
        for _ in range(4):
            bar = QFrame()
            bar.setFixedHeight(5)
            self._strength_bars.append(bar)
            bars_row.addWidget(bar, 1)
        f_lay.addLayout(bars_row)

        c_lay.addWidget(self.step2_card)

        # Dedicated Amber Recovery Code Card
        self.recovery_card = QFrame()
        self.recovery_card.setObjectName("regRecoveryCard")
        r_lay = QVBoxLayout(self.recovery_card)
        r_lay.setContentsMargins(16, 10, 16, 10)
        r_lay.setSpacing(6)

        rec_title_row = QHBoxLayout()
        rec_title_row.setSpacing(6)
        self.lbl_shield_icon = QLabel()
        self.lbl_shield_icon.setFixedSize(18, 18)
        self.lbl_rec_title = QLabel("رمز ریکاوری مخفی (بازیابی در صورت فراموشی رمز)")
        rec_title_row.addWidget(self.lbl_shield_icon)
        rec_title_row.addWidget(self.lbl_rec_title, 1)
        r_lay.addLayout(rec_title_row)

        self.lbl_rec_hint = QLabel(
            "این رمز یا PIN را در جای امنی یادداشت کنید تا بدون نیاز به اینترنت حسابتان را بازیابی کنید."
        )
        self.lbl_rec_hint.setWordWrap(True)
        r_lay.addWidget(self.lbl_rec_hint)

        row_rec = QHBoxLayout()
        row_rec.setSpacing(10)

        v_r1 = QVBoxLayout()
        v_r1.setSpacing(4)
        self.lbl_rec1 = QLabel("رمز ریکاوری مخفی:")
        r1_box = QHBoxLayout()
        r1_box.setSpacing(5)
        self.txt_recovery_code = QLineEdit()
        self.txt_recovery_code.setFixedHeight(36)
        self.txt_recovery_code.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_recovery_code.setPlaceholderText("PIN یا رمز مخفی")
        self.txt_recovery_code.textChanged.connect(self.clear_rec_confirm_error)
        self.btn_eye3 = self._create_eye_button(self.txt_recovery_code)
        r1_box.addWidget(self.txt_recovery_code, 1)
        r1_box.addWidget(self.btn_eye3)
        v_r1.addWidget(self.lbl_rec1)
        v_r1.addLayout(r1_box)

        v_r2 = QVBoxLayout()
        v_r2.setSpacing(4)
        self.lbl_rec2 = QLabel("تکرار رمز ریکاوری:")
        r2_box = QHBoxLayout()
        r2_box.setSpacing(5)
        self.txt_recovery_confirm = QLineEdit()
        self.txt_recovery_confirm.setFixedHeight(36)
        self.txt_recovery_confirm.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_recovery_confirm.setPlaceholderText("تکرار رمز مخفی")
        self.txt_recovery_confirm.textChanged.connect(self.clear_rec_confirm_error)
        self.btn_eye4 = self._create_eye_button(self.txt_recovery_confirm)
        r2_box.addWidget(self.txt_recovery_confirm, 1)
        r2_box.addWidget(self.btn_eye4)
        v_r2.addWidget(self.lbl_rec2)
        v_r2.addLayout(r2_box)

        row_rec.addLayout(v_r1, 1)
        row_rec.addLayout(v_r2, 1)
        r_lay.addLayout(row_rec)

        self.lbl_rec_confirm_error = QLabel()
        self.lbl_rec_confirm_error.setWordWrap(True)
        self._reserve_inline_slot(self.lbl_rec_confirm_error, 18)
        self.lbl_rec_confirm_error.setVisible(False)
        r_lay.addWidget(self.lbl_rec_confirm_error)

        c_lay.addWidget(self.recovery_card)

        c_lay.addStretch(1)
        scroll = create_transparent_scroll_area(content, "trainer_reg_s2")
        p_lay.addWidget(scroll, 1)

        # Footer Row
        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.btn_prev_step = QPushButton(" مرحله قبل")
        self.btn_prev_step.setObjectName("regPrevStepBtn")
        self.btn_prev_step.setFixedSize(118, 42)
        self.btn_prev_step.setIconSize(QSize(14, 14))
        self.btn_prev_step.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev_step.setAutoDefault(False)
        self.btn_prev_step.clicked.connect(lambda: self.go_to_step(0))

        self.btn_submit = QPushButton(" تکمیل و ثبت‌نام مربی")
        self.btn_submit.setObjectName("regSubmitBtn")
        self.btn_submit.setFixedHeight(42)
        self.btn_submit.setIconSize(QSize(14, 14))
        self.btn_submit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_submit.setAutoDefault(False)
        self.btn_submit.clicked.connect(self.do_register)

        foot.addWidget(self.btn_prev_step)
        foot.addWidget(self.btn_submit, 1)
        p_lay.addLayout(foot)

        return page

    # =========================================================================
    # Eye Toggle Buttons (2x Vector Icon)
    # =========================================================================

    def _create_eye_button(self, field: QLineEdit) -> QPushButton:
        btn = QPushButton()
        btn.setObjectName("eye_button")
        btn.setFixedSize(38, 36)
        btn.setIconSize(QSize(18, 18))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip("نمایش / پنهان‌سازی")
        btn.setAutoDefault(False)
        btn.setDefault(False)
        btn.clicked.connect(lambda _c=False, f=field, b=btn: self.toggle_eye(f, b))
        self._eye_bindings.append((btn, field))
        return btn

    def toggle_eye(self, field: QLineEdit, btn: QPushButton):
        pal = ThemeManager.get_current_palette()
        icon_col = pal.text_primary if pal.is_dark else pal.text_secondary
        if field.echoMode() == QLineEdit.EchoMode.Password:
            field.setEchoMode(QLineEdit.EchoMode.Normal)
            btn.setIcon(_make_eye_icon(icon_col, crossed=True, size=18))
        else:
            field.setEchoMode(QLineEdit.EchoMode.Password)
            btn.setIcon(_make_eye_icon(icon_col, crossed=False, size=18))

    # =========================================================================
    # Live Hero, Stepper & Validation
    # =========================================================================

    def _gender_accent(self, pal) -> Tuple[str, str, str]:
        """Returns (accent, pill_bg, pill_fg) for current gender & theme."""
        is_dark = bool(pal.is_dark)
        if self._selected_gender == "female":
            accent = "#FB7185" if is_dark else "#E11D48"
            return accent, _rgba(accent, 0.16 if is_dark else 0.11), accent
        accent = "#38BDF8" if is_dark else "#2563EB"
        return accent, _rgba(accent, 0.16 if is_dark else 0.11), accent

    def _refresh_hero_header(self):
        try:
            pal = ThemeManager.get_current_palette()
            accent, pill_bg, pill_fg = self._gender_accent(pal)

            # Avatar (preserve user custom photo when toggling gender!)
            if self.selected_photo_path and os.path.exists(self.selected_photo_path):
                pm = QPixmap(str(self.selected_photo_path))
                circ = get_circular_pixmap(pm, 72, border_color=accent, border_width=3)
            else:
                circ = get_gender_default_avatar(
                    gender=self._selected_gender, size=72, is_dark=bool(pal.is_dark)
                )
            self.lbl_photo_preview.setPixmap(circ)
            self.lbl_photo_preview.setText("")
            self.lbl_photo_preview.setStyleSheet("border: none; background: transparent;")

            # Live full name
            fn = self.txt_first_name.text().strip() if hasattr(self, "txt_first_name") else ""
            ln = self.txt_last_name.text().strip() if hasattr(self, "txt_last_name") else ""
            self.lbl_hero_name.setText(f"{fn} {ln}".strip() or "مربی جدید")

            # Gender pill
            pill_txt = "مربی خانم" if self._selected_gender == "female" else "مربی آقا"
            self.lbl_gender_pill.setText(pill_txt)
            self.lbl_gender_pill.setStyleSheet(f"""
                QLabel {{
                    background-color: {pill_bg};
                    color: {pill_fg};
                    border: 1px solid {accent};
                    border-radius: 12px;
                    padding: 0 12px;
                    font-size: 11px;
                    font-weight: bold;
                }}
            """)

            # Username pill (Step 2 when non-empty)
            uname = self.txt_username.text().strip() if hasattr(self, "txt_username") else ""
            show_upill = (self._current_step == 1) and bool(uname)
            self.lbl_hero_username.setVisible(show_upill)
            if show_upill:
                self.lbl_hero_username.setText(f"نام کاربری: {uname}")
        except RuntimeError:
            pass

    def _refresh_stepper(self):
        try:
            pal = ThemeManager.get_current_palette()
            is_dark = bool(pal.is_dark)
            on_step2 = self._current_step == 1

            em_fg = "#34D399" if is_dark else "#059669"
            em_bg = _rgba("#10B981", 0.16 if is_dark else 0.12)
            em_bd = _rgba("#10B981", 0.45)

            act_bg = _rgba(pal.primary, 0.22 if is_dark else 0.12)
            act_bd = _rgba(pal.primary, 0.55)
            idle_bg = pal.bg_surface if is_dark else "#E2E8F0"
            idle_fg = pal.text_muted

            if on_step2:
                # Step 1 done (emerald check), Step 2 active
                self.btn_step1.setStyleSheet(f"""
                    QPushButton#regStep1Btn {{
                        background-color: {em_bg};
                        border: 1px solid {em_bd};
                        border-radius: 8px;
                        padding: 0;
                    }}
                    QPushButton#regStep1Btn:hover {{
                        background-color: {_rgba('#10B981', 0.24)};
                    }}
                """)
                self.lbl_step1_num.setText("")
                self.lbl_step1_num.setPixmap(_make_check_circle_pixmap("#10B981", "#FFFFFF", 22))
                self.lbl_step1_num.setStyleSheet("border: none; background: transparent;")
                self.lbl_step1_txt.setStyleSheet(
                    f"font-size: 11.5px; font-weight: bold; color: {em_fg}; background: transparent; border: none;"
                )
                self.stepper_line.setStyleSheet("background-color: #10B981; border-radius: 1px;")
                self.step2_chip.setStyleSheet(f"""
                    QFrame#regStep2Chip {{
                        background-color: {act_bg};
                        border: 1px solid {act_bd};
                        border-radius: 8px;
                    }}
                """)
                self.lbl_step2_num.setStyleSheet(f"""
                    QLabel {{
                        background-color: {pal.primary};
                        color: {pal.primary_text};
                        border-radius: 11px;
                        font-size: 11px;
                        font-weight: bold;
                    }}
                """)
                self.lbl_step2_txt.setStyleSheet(
                    f"font-size: 11.5px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
                )
            else:
                # Step 1 active, Step 2 pending
                self.btn_step1.setStyleSheet(f"""
                    QPushButton#regStep1Btn {{
                        background-color: {act_bg};
                        border: 1px solid {act_bd};
                        border-radius: 8px;
                        padding: 0;
                    }}
                """)
                self.lbl_step1_num.setPixmap(QPixmap())
                self.lbl_step1_num.setText("۱")
                self.lbl_step1_num.setStyleSheet(f"""
                    QLabel {{
                        background-color: {pal.primary};
                        color: {pal.primary_text};
                        border-radius: 11px;
                        font-size: 11px;
                        font-weight: bold;
                    }}
                """)
                self.lbl_step1_txt.setStyleSheet(
                    f"font-size: 11.5px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
                )
                self.stepper_line.setStyleSheet(f"background-color: {pal.border_light}; border-radius: 1px;")
                self.step2_chip.setStyleSheet("QFrame#regStep2Chip { background: transparent; border: none; }")
                self.lbl_step2_num.setStyleSheet(f"""
                    QLabel {{
                        background-color: {idle_bg};
                        color: {idle_fg};
                        border-radius: 11px;
                        font-size: 11px;
                        font-weight: bold;
                    }}
                """)
                self.lbl_step2_txt.setStyleSheet(
                    f"font-size: 11.5px; color: {idle_fg}; background: transparent; border: none;"
                )
        except RuntimeError:
            pass

    def _on_username_changed(self, text: str):
        self._refresh_hero_header()
        uname = str(text or "").strip()
        if not uname:
            self.lbl_username_hint.setVisible(False)
            return
        pal = ThemeManager.get_current_palette()
        ok_col = "#34D399" if pal.is_dark else "#059669"
        err_col = "#F87171" if pal.is_dark else "#DC2626"
        if not re.match(r"^[A-Za-z0-9_.\-]{3,}$", uname):
            self.lbl_username_hint.setText("حداقل ۳ کاراکتر انگلیسی، عدد یا خط زیر وارد کنید.")
            self.lbl_username_hint.setStyleSheet(f"color: {err_col}; font-size: 10.5px; font-weight: bold;")
            self.lbl_username_hint.setVisible(True)
            return
        try:
            taken = check_username_exists(uname)
        except Exception:
            taken = False
        if taken:
            self.lbl_username_hint.setText("این نام کاربری قبلاً ثبت شده است.")
            self.lbl_username_hint.setStyleSheet(f"color: {err_col}; font-size: 10.5px; font-weight: bold;")
        else:
            self.lbl_username_hint.setText("نام کاربری آزاد و معتبر است")
            self.lbl_username_hint.setStyleSheet(f"color: {ok_col}; font-size: 10.5px; font-weight: bold;")
        self.lbl_username_hint.setVisible(True)

    def _update_password_strength(self):
        try:
            score, label, color = self.calculate_password_strength(self.txt_password.text())
            pal = ThemeManager.get_current_palette()
            empty_bar = pal.border_light if pal.is_dark else "#CBD5E1"
            self.lbl_strength_text.setText(label)
            self.lbl_strength_text.setStyleSheet(
                f"font-size: 11px; font-weight: bold; color: {color if score else pal.text_muted}; background: transparent;"
            )
            for idx, bar in enumerate(self._strength_bars):
                bar_col = color if idx < score else empty_bar
                bar.setStyleSheet(f"background-color: {bar_col}; border-radius: 2px; border: none;")
        except RuntimeError:
            pass

    def _validate_step1(self, show_message: bool = True) -> bool:
        self._validate_phone()
        self._validate_birth()
        fn = self.txt_first_name.text().strip()
        ln = self.txt_last_name.text().strip()
        phone = self.txt_phone.text().strip()
        if not fn or not ln or not phone:
            if show_message:
                QMessageBox.warning(
                    self,
                    "تکمیل مشخصات فردی",
                    "لطفاً نام، نام خانوادگی و شماره همراه مربی را وارد نمایید.",
                )
            return False
        phone_digits = "".join(filter(str.isdigit, normalize_digits(phone)))
        if len(phone_digits) > 11:
            if show_message:
                QMessageBox.warning(self, "خطا در شماره تلفن", "شماره تماس نمی‌تواند بیشتر از ۱۱ رقم باشد.")
            self.txt_phone.setFocus()
            return False
        return True

    def _on_next_step_clicked(self):
        if not self._validate_step1(show_message=True):
            return
        self.go_to_step(1)

    def _validate_phone(self):
        err = validate_phone(self.txt_phone.text())
        self.lbl_phone_warn.show_warning(err)
        return err is None

    def _validate_birth(self):
        err = validate_birthdate_age(self.picker_birth_date.text())
        self.lbl_birth_warn.show_warning(err)
        return err is None

    def choose_photo(self):
        from nemov.utils.image_source_chooser import get_image_file_path

        temp_path = get_image_file_path(
            self,
            dialog_title="انتخاب یا ثبت تصویر مربی",
            file_filter="فایل‌های تصویری (*.png *.jpg *.jpeg *.bmp *.webp)",
            is_square_default=True,
        )
        if temp_path and os.path.exists(temp_path):
            dest_dir = config.PROFILE_PHOTOS_DIR
            dest_dir.mkdir(parents=True, exist_ok=True)
            ext = Path(temp_path).suffix or ".jpg"
            dest_path = dest_dir / f"trainer_{uuid.uuid4().hex[:8]}{ext}"
            shutil.copy2(temp_path, dest_path)
            self.selected_photo_path = str(dest_path)
            self._refresh_hero_header()

    def restore_from_cloud_dialog(self):
        from nemov.views.cloud_restore_dialog import CloudRestoreDialog

        dlg = CloudRestoreDialog(self, initial_phone=self.txt_phone.text().strip())
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.registration_success.emit()
            self.accept()

    def clear_pass_confirm_error(self):
        self.txt_password_confirm.setStyleSheet("")
        self.lbl_pass_confirm_error.setText("")
        self.lbl_pass_confirm_error.setVisible(False)

    def clear_rec_confirm_error(self):
        self.txt_recovery_confirm.setStyleSheet("")
        self.lbl_rec_confirm_error.setText("")
        self.lbl_rec_confirm_error.setVisible(False)

    def do_register(self):
        self._validate_phone()
        self._validate_birth()
        try:
            self.clear_pass_confirm_error()
            self.clear_rec_confirm_error()

            first_name = self.txt_first_name.text().strip()
            last_name = self.txt_last_name.text().strip()
            phone = self.txt_phone.text().strip()
            birth_date = self.picker_birth_date.get_date()
            username = self.txt_username.text().strip()
            password = self.txt_password.text().strip()
            confirm_password = self.txt_password_confirm.text().strip()
            recovery_code = self.txt_recovery_code.text().strip()
            confirm_recovery = self.txt_recovery_confirm.text().strip()

            if not first_name or not last_name or not phone or not username or not password or not recovery_code:
                QMessageBox.warning(
                    self,
                    "خطا در فرم ثبت‌نام",
                    "لطفاً تمامی فیلدهای نام، نام خانوادگی، شماره موبایل، نام کاربری، کلمه عبور و رمز ریکاوری را تکمیل کنید.",
                )
                return

            phone_digits = "".join(filter(str.isdigit, normalize_digits(phone)))
            if len(phone_digits) > 11:
                self.go_to_step(0)
                QMessageBox.warning(self, "خطا در شماره تلفن", "شماره تماس نمی‌تواند بیشتر از ۱۱ رقم باشد.")
                self.txt_phone.setFocus()
                return

            pal = ThemeManager.get_current_palette()
            err_bg = "#2D1515" if pal.is_dark else "#FEF2F2"
            err_fg = "#FFAAAA" if pal.is_dark else "#991B1B"
            err_bd = "#EF4444" if pal.is_dark else "#DC2626"
            err_qss = f"""
                QLineEdit {{
                    background-color: {err_bg};
                    color: {err_fg};
                    border: 1.5px solid {err_bd};
                    border-radius: 6px;
                    padding: 6px 10px;
                    font-size: 13px;
                }}
            """

            if normalize_digits(password) != normalize_digits(confirm_password):
                self.go_to_step(1)
                self.txt_password_confirm.setStyleSheet(err_qss)
                self.lbl_pass_confirm_error.setText("رمزهای عبور با یکدیگر مغایرت دارند.")
                self.lbl_pass_confirm_error.setVisible(True)
                self.txt_password_confirm.setFocus()
                return

            if normalize_digits(recovery_code) != normalize_digits(confirm_recovery):
                self.go_to_step(1)
                self.txt_recovery_confirm.setStyleSheet(err_qss)
                self.lbl_rec_confirm_error.setText("رمزهای ریکاوری با یکدیگر مغایرت دارند.")
                self.lbl_rec_confirm_error.setVisible(True)
                self.txt_recovery_confirm.setFocus()
                return

            email = self.txt_email.text().strip()
            user = register_trainer(
                first_name=first_name,
                last_name=last_name,
                phone=phone,
                birth_date_shamsi=birth_date,
                username=username,
                password=password,
                recovery_code=recovery_code,
                photo_path=self.selected_photo_path,
                email=email,
                gender=self._selected_gender,
            )
            CurrentUser.set(user)
            QMessageBox.information(
                self,
                "ثبت‌نام موفقیت‌آمیز",
                f"حساب کاربری مربی با موفقیت ایجاد شد! خوش آمدید {user.display_name}",
            )
            self.registration_success.emit()
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "خطا در ثبت‌نام", str(e))

    # =========================================================================
    # Theming (Bound Slot + RuntimeError Guard — CI safe)
    # =========================================================================

    def _on_theme_changed(self, _theme_key: str):
        try:
            self._apply_theme_styles()
            self._refresh_hero_header()
            self._refresh_stepper()
            self._update_password_strength()
        except RuntimeError:
            pass

    def _apply_gender_toggle_styles(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(pal.is_dark)
        m_accent = "#38BDF8" if is_dark else "#2563EB"
        f_accent = "#FB7185" if is_dark else "#E11D48"

        if self._selected_gender == "male":
            self.btn_gender_male.setIcon(_make_gender_icon("male", m_accent, 16))
            self.btn_gender_male.setStyleSheet(f"""
                QPushButton#regGenderMaleBtn {{
                    background-color: {_rgba(m_accent, 0.18 if is_dark else 0.11)};
                    color: {m_accent};
                    border: 1.5px solid {m_accent};
                    border-radius: 8px;
                    font-size: 13px;
                    font-weight: bold;
                }}
            """)
            self.btn_gender_female.setIcon(_make_gender_icon("female", pal.text_muted, 16))
            self.btn_gender_female.setStyleSheet(f"""
                QPushButton#regGenderFemaleBtn {{
                    background-color: {pal.btn_sec_bg};
                    color: {pal.text_secondary};
                    border: 1px solid {pal.btn_sec_border};
                    border-radius: 8px;
                    font-size: 13px;
                    font-weight: bold;
                }}
                QPushButton#regGenderFemaleBtn:hover {{
                    border-color: {f_accent};
                    color: {f_accent};
                }}
            """)
        else:
            self.btn_gender_female.setIcon(_make_gender_icon("female", f_accent, 16))
            self.btn_gender_female.setStyleSheet(f"""
                QPushButton#regGenderFemaleBtn {{
                    background-color: {_rgba(f_accent, 0.18 if is_dark else 0.11)};
                    color: {f_accent};
                    border: 1.5px solid {f_accent};
                    border-radius: 8px;
                    font-size: 13px;
                    font-weight: bold;
                }}
            """)
            self.btn_gender_male.setIcon(_make_gender_icon("male", pal.text_muted, 16))
            self.btn_gender_male.setStyleSheet(f"""
                QPushButton#regGenderMaleBtn {{
                    background-color: {pal.btn_sec_bg};
                    color: {pal.text_secondary};
                    border: 1px solid {pal.btn_sec_border};
                    border-radius: 8px;
                    font-size: 13px;
                    font-weight: bold;
                }}
                QPushButton#regGenderMaleBtn:hover {{
                    border-color: {m_accent};
                    color: {m_accent};
                }}
            """)

    def _apply_theme_styles(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(pal.is_dark)
        err_fg = "#F87171" if is_dark else "#DC2626"
        am_fg = "#FBBF24" if is_dark else "#B45309"
        am_bd = _rgba("#F59E0B", 0.50 if is_dark else 0.55)
        am_bg = _rgba("#F59E0B", 0.08 if is_dark else 0.07)
        bl_fg = "#38BDF8" if is_dark else "#2563EB"
        bl_bd = _rgba("#38BDF8" if is_dark else "#2563EB", 0.42)
        bl_bg = _rgba("#38BDF8" if is_dark else "#2563EB", 0.09)

        self.setStyleSheet(f"QDialog {{ background-color: {pal.bg_dialog}; color: {pal.text_primary}; }}")

        card_qss = f"""
            background-color: {pal.bg_card};
            border: 1px solid {pal.border};
            border-radius: 12px;
        """
        self.hero_card.setStyleSheet(f"QFrame#regHeroCard {{ {card_qss} }}")
        self.stepper_card.setStyleSheet(f"QFrame#regStepperCard {{ {card_qss} }}")
        self.step1_card.setStyleSheet(f"QFrame#regFormCard {{ {card_qss} }}")
        self.step2_card.setStyleSheet(f"QFrame#regFormCard {{ {card_qss} }}")

        self.btn_camera_badge.setIcon(_make_camera_icon("#FFFFFF", 13))
        self.btn_camera_badge.setStyleSheet(f"""
            QPushButton#regCameraBadge {{
                background-color: {pal.primary};
                border: 2px solid {pal.bg_card};
                border-radius: 13px;
                padding: 0px;
            }}
            QPushButton#regCameraBadge:hover {{
                background-color: {pal.primary_hover};
            }}
        """)

        self.lbl_hero_name.setStyleSheet(
            f"font-size: 16px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
        )
        self.lbl_hero_hint.setStyleSheet(
            f"font-size: 11px; color: {pal.text_muted}; background: transparent; border: none;"
        )
        self.lbl_hero_username.setStyleSheet(f"""
            QLabel {{
                background-color: {pal.bg_surface};
                color: {pal.text_secondary};
                border: 1px solid {pal.border_light};
                border-radius: 12px;
                padding: 0 10px;
                font-size: 11px;
                font-weight: bold;
            }}
        """)

        for lbl in (self.lbl_s1_heading, self.lbl_s2_heading):
            lbl.setStyleSheet(
                f"font-size: 13px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
            )
        for lbl in (
            self.lbl_fn, self.lbl_ln, self.lbl_gender_caption, self.lbl_phone,
            self.lbl_birth, self.lbl_email, self.lbl_username, self.lbl_pass1,
            self.lbl_pass2, self.lbl_rec1, self.lbl_rec2,
        ):
            lbl.setStyleSheet(
                f"font-size: 11.5px; font-weight: bold; color: {pal.text_secondary}; background: transparent; border: none;"
            )

        self.lbl_strength_caption.setStyleSheet(
            f"font-size: 11px; color: {pal.text_muted}; background: transparent; border: none;"
        )

        # Cloud Restore Banner
        self.cloud_banner.setStyleSheet(f"""
            QFrame#regCloudBanner {{
                background-color: {bl_bg};
                border: 1px solid {bl_bd};
                border-radius: 10px;
            }}
        """)
        self.lbl_cloud_icon.setPixmap(_make_cloud_icon(bl_fg, 16).pixmap(QSize(16, 16)))
        self.lbl_cloud_text.setStyleSheet(
            f"font-size: 11.5px; color: {pal.text_secondary}; background: transparent; border: none;"
        )
        self.btn_cloud_help.setStyleSheet(f"""
            QPushButton#regCloudRestoreBtn {{
                background: transparent;
                color: {bl_fg};
                border: none;
                font-size: 11.5px;
                font-weight: bold;
                padding: 2px 6px;
            }}
            QPushButton#regCloudRestoreBtn:hover {{
                text-decoration: underline;
            }}
        """)

        # Recovery Card
        self.recovery_card.setStyleSheet(f"""
            QFrame#regRecoveryCard {{
                background-color: {am_bg};
                border: 1px solid {am_bd};
                border-radius: 12px;
            }}
        """)
        self.lbl_shield_icon.setPixmap(_make_shield_icon(am_fg, 16).pixmap(QSize(16, 16)))
        self.lbl_rec_title.setStyleSheet(
            f"font-size: 12.5px; font-weight: bold; color: {am_fg}; background: transparent; border: none;"
        )
        self.lbl_rec_hint.setStyleSheet(
            f"font-size: 11px; color: {pal.text_secondary}; background: transparent; border: none;"
        )

        # Inline errors
        err_lbl_qss = f"color: {err_fg}; font-size: 11px; font-weight: bold; background: transparent; border: none;"
        self.lbl_pass_confirm_error.setStyleSheet(err_lbl_qss)
        self.lbl_rec_confirm_error.setStyleSheet(err_lbl_qss)

        # Eye buttons (crisp vector icon, themed cleanly)
        eye_icon_col = pal.text_primary if is_dark else pal.text_secondary
        eye_qss = f"""
            QPushButton#eye_button {{
                background-color: {pal.btn_sec_bg};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 7px;
                padding: 0px;
            }}
            QPushButton#eye_button:hover {{
                background-color: {pal.btn_sec_hover};
                border-color: {pal.primary};
            }}
        """
        for btn, field in self._eye_bindings:
            btn.setStyleSheet(eye_qss)
            is_open = field.echoMode() == QLineEdit.EchoMode.Normal
            btn.setIcon(_make_eye_icon(eye_icon_col, crossed=is_open, size=18))

        # Footer buttons
        sec_qss = f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 9px;
                font-size: 13px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
        """
        self.btn_cancel.setStyleSheet(sec_qss)
        self.btn_prev_step.setStyleSheet(sec_qss)
        self.btn_prev_step.setIcon(_make_arrow_icon("right", pal.btn_sec_text, 14))

        self.btn_next_step.setIcon(_make_arrow_icon("left", pal.primary_text, 14))
        self.btn_next_step.setStyleSheet(f"""
            QPushButton#regNextStepBtn {{
                background-color: {pal.primary};
                color: {pal.primary_text};
                border: none;
                border-radius: 9px;
                font-size: 13px;
                font-weight: bold;
            }}
            QPushButton#regNextStepBtn:hover {{
                background-color: {pal.primary_hover};
            }}
        """)

        self.btn_submit.setIcon(_make_check_icon("#FFFFFF", 14))
        self.btn_submit.setStyleSheet("""
            QPushButton#regSubmitBtn {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 9px;
                font-size: 13.5px;
                font-weight: bold;
            }
            QPushButton#regSubmitBtn:hover {
                background-color: #047857;
            }
        """)

        self._apply_gender_toggle_styles()

    # =========================================================================
    # Clean Signal Disconnection
    # =========================================================================

    def _disconnect_theme_signal(self):
        if getattr(self, "_theme_connected", False):
            try:
                ThemeManager.theme_changed.disconnect(self._on_theme_changed)
            except Exception:
                pass
            self._theme_connected = False

    def accept(self):
        self._disconnect_theme_signal()
        super().accept()

    def reject(self):
        self._disconnect_theme_signal()
        super().reject()

    def closeEvent(self, event):
        self._disconnect_theme_signal()
        super().closeEvent(event)
