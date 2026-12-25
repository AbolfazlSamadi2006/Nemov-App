import os
import shutil
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import config
from nemov.services.assessment_service import AssessmentService
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.body_anatomy_widget import BodyAnatomyWidget
from nemov.views.components.draft_banner import DraftBanner
from nemov.views.components.field_validator import (
    MicroWarningLabel,
    validate_body_fat,
    validate_height,
    validate_limb_circ,
    validate_weight,
)
from nemov.views.components.jalali_calendar_widget import JalaliDatePicker
from nemov.views.components.undo_delete_banner import UndoDeleteBanner


_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _to_fa(val: object) -> str:
    return str(val).translate(_PERSIAN_DIGITS)


def _rgba(hex_color: str, alpha: float) -> str:
    c = QColor(str(hex_color))
    if not c.isValid():
        c = QColor("#888888")
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha:.3f})"


# =============================================================================
# @2x DPR Vector Icons (QPainter — zero missing emoji boxes)
# =============================================================================

def _new_icon(size: int) -> Tuple[QPixmap, QPainter]:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    return pm, p


def _make_camera_icon(color_hex: str, size: int = 16) -> QIcon:
    pm, p = _new_icon(size)
    p.setPen(QPen(QColor(color_hex), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(1.6, 4.0, size - 3.2, size - 6.0), 2.2, 2.2)
    notch = QPainterPath()
    notch.moveTo(size * 0.34, 4.0)
    notch.lineTo(size * 0.42, 2.2)
    notch.lineTo(size * 0.58, 2.2)
    notch.lineTo(size * 0.66, 4.0)
    p.drawPath(notch)
    p.drawEllipse(QPointF(size / 2.0, size * 0.59), size * 0.17, size * 0.17)
    p.end()
    return QIcon(pm)


def _make_save_icon(color_hex: str, size: int = 15) -> QIcon:
    pm, p = _new_icon(size)
    p.setPen(QPen(QColor(color_hex), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(2.0, 2.0, size - 4.0, size - 4.0), 2.0, 2.0)
    p.drawRect(QRectF(size * 0.30, 2.0, size * 0.40, size * 0.25))
    p.drawRect(QRectF(size * 0.26, size * 0.56, size * 0.48, size * 0.30))
    p.end()
    return QIcon(pm)


def _make_refresh_icon(color_hex: str, size: int = 14) -> QIcon:
    pm, p = _new_icon(size)
    p.setPen(QPen(QColor(color_hex), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(2.0, 2.0, size - 4.0, size - 4.0), 40 * 16, 280 * 16)
    p.drawLine(QPointF(size * 0.72, size * 0.14), QPointF(size * 0.85, size * 0.33))
    p.drawLine(QPointF(size * 0.85, size * 0.33), QPointF(size * 0.62, size * 0.36))
    p.end()
    return QIcon(pm)


def _make_ruler_icon(color_hex: str, size: int = 16) -> QIcon:
    pm, p = _new_icon(size)
    p.setPen(QPen(QColor(color_hex), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawRoundedRect(QRectF(1.5, 4.5, size - 3.0, size - 9.0), 1.8, 1.8)
    for frac in (0.30, 0.50, 0.70):
        x = size * frac
        p.drawLine(QPointF(x, 4.5), QPointF(x, 7.8))
    p.end()
    return QIcon(pm)


def _make_edit_icon(color_hex: str, size: int = 13) -> QIcon:
    pm, p = _new_icon(size)
    p.setPen(QPen(QColor(color_hex), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(2.4, size - 2.4), QPointF(size - 3.0, 2.8))
    p.drawLine(QPointF(size - 5.2, 2.2), QPointF(size - 2.2, 5.2))
    p.end()
    return QIcon(pm)


def _make_trash_icon(color_hex: str, size: int = 13) -> QIcon:
    pm, p = _new_icon(size)
    p.setPen(QPen(QColor(color_hex), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(2.2, 3.6), QPointF(size - 2.2, 3.6))
    p.drawLine(QPointF(size * 0.36, 2.0), QPointF(size * 0.64, 2.0))
    p.drawRoundedRect(QRectF(3.2, 3.8, size - 6.4, size - 5.6), 1.4, 1.4)
    p.drawLine(QPointF(size * 0.42, 6.0), QPointF(size * 0.42, size - 3.8))
    p.drawLine(QPointF(size * 0.58, 6.0), QPointF(size * 0.58, size - 3.8))
    p.end()
    return QIcon(pm)


def _make_compare_icon(color_hex: str, size: int = 14) -> QIcon:
    pm, p = _new_icon(size)
    p.setPen(QPen(QColor(color_hex), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawLine(QPointF(2.0, 4.5), QPointF(size - 2.0, 4.5))
    p.drawLine(QPointF(size - 4.8, 2.2), QPointF(size - 2.0, 4.5))
    p.drawLine(QPointF(size - 4.8, 6.8), QPointF(size - 2.0, 4.5))
    p.drawLine(QPointF(2.0, size - 4.5), QPointF(size - 2.0, size - 4.5))
    p.drawLine(QPointF(4.8, size - 6.8), QPointF(2.0, size - 4.5))
    p.drawLine(QPointF(4.8, size - 2.2), QPointF(2.0, size - 4.5))
    p.end()
    return QIcon(pm)


def _compute_symmetry_status(right_val: float, left_val: float) -> Tuple[str, str]:
    """Returns (badge_text, tone: 'neutral'|'emerald'|'amber') for a bilateral L/R pair."""
    r = float(right_val or 0.0)
    l = float(left_val or 0.0)
    if r <= 0 or l <= 0:
        return "تکمیل نشده", "neutral"
    diff = abs(r - l)
    if diff <= 0.35:
        return "متقارن", "emerald"
    return f"اختلاف {_to_fa(f'{diff:.1f}')} سانت", "amber"


class _NoWheelDoubleSpinBox(QDoubleSpinBox):
    """QDoubleSpinBox that ignores mouse wheel events so parent scroll area scrolls safely."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):
        event.ignore()


class EditAssessmentDialog(QDialog):
    """Dialog for Editing an Existing Physical Assessment Record (with bilateral L/R fields)."""

    def __init__(self, assessment, parent=None):
        super().__init__(parent)
        self.assessment = assessment
        self.before_photo_path = assessment.before_photo_path
        self.after_photo_path = assessment.after_photo_path
        self.setWindowTitle(f"ویرایش ارزیابی فیزیکی ({assessment.assessment_date_shamsi})")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(620, 560)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        grid = QGridLayout()
        grid.setSpacing(10)

        grid.addWidget(QLabel("تاریخ ارزیابی:"), 0, 0)
        self.picker_date = JalaliDatePicker()
        if self.assessment.assessment_date_shamsi:
            self.picker_date.setText(self.assessment.assessment_date_shamsi)
        grid.addWidget(self.picker_date, 0, 1)

        from nemov.services.member_service import MemberService
        member = MemberService.get_member_by_id(self.assessment.member_id)
        default_h = (
            self.assessment.height_cm
            if (self.assessment.height_cm and self.assessment.height_cm > 0)
            else (member.height_cm if (member and member.height_cm) else 0.0)
        )
        default_w = (
            self.assessment.weight_kg
            if (self.assessment.weight_kg and self.assessment.weight_kg > 0)
            else (member.initial_weight_kg if (member and member.initial_weight_kg) else 0.0)
        )

        def _make_spin(val, max_v=250.0, decimals=1):
            sp = _NoWheelDoubleSpinBox()
            sp.setRange(0.0, max_v)
            sp.setDecimals(decimals)
            sp.setSpecialValueText("")
            sp.setValue(float(val or 0.0))
            sp.setFixedHeight(32)
            return sp

        grid.addWidget(QLabel("قد (cm):"), 0, 2)
        self.spin_height = _make_spin(default_h, 300.0, 0)
        grid.addWidget(self.spin_height, 0, 3)

        grid.addWidget(QLabel("وزن (kg):"), 1, 0)
        self.spin_weight = _make_spin(default_w, 300.0, 1)
        grid.addWidget(self.spin_weight, 1, 1)

        grid.addWidget(QLabel("درصد چربی (%):"), 1, 2)
        self.spin_fat = _make_spin(self.assessment.body_fat_percentage, 100.0, 1)
        grid.addWidget(self.spin_fat, 1, 3)

        grid.addWidget(QLabel("دور گردن:"), 2, 0)
        self.spin_neck = _make_spin(self.assessment.neck_circ, 150.0)
        grid.addWidget(self.spin_neck, 2, 1)

        grid.addWidget(QLabel("دور سینه:"), 2, 2)
        self.spin_chest = _make_spin(self.assessment.chest_circ, 250.0)
        grid.addWidget(self.spin_chest, 2, 3)

        grid.addWidget(QLabel("دور شکم:"), 3, 0)
        self.spin_abdomen = _make_spin(self.assessment.abdomen_circ, 250.0)
        grid.addWidget(self.spin_abdomen, 3, 1)

        grid.addWidget(QLabel("دور کمر:"), 3, 2)
        self.spin_waist = _make_spin(self.assessment.waist_circ, 250.0)
        grid.addWidget(self.spin_waist, 3, 3)

        grid.addWidget(QLabel("دور لگن:"), 4, 0)
        self.spin_hip = _make_spin(self.assessment.hip_circ, 250.0)
        grid.addWidget(self.spin_hip, 4, 1)

        # Bilateral limb pairs (fallback to legacy arm_circ / thigh_circ when side fields are empty)
        leg_arm = self.assessment.arm_circ or 0.0
        leg_thigh = self.assessment.thigh_circ or 0.0

        grid.addWidget(QLabel("سرشانه راست:"), 5, 0)
        self.spin_right_shoulder = _make_spin(getattr(self.assessment, "right_shoulder_circ", None), 200.0)
        grid.addWidget(self.spin_right_shoulder, 5, 1)
        grid.addWidget(QLabel("سرشانه چپ:"), 5, 2)
        self.spin_left_shoulder = _make_spin(getattr(self.assessment, "left_shoulder_circ", None), 200.0)
        grid.addWidget(self.spin_left_shoulder, 5, 3)

        grid.addWidget(QLabel("بازوی راست:"), 6, 0)
        self.spin_right_arm = _make_spin(getattr(self.assessment, "right_arm_circ", None) or leg_arm, 150.0)
        grid.addWidget(self.spin_right_arm, 6, 1)
        grid.addWidget(QLabel("بازوی چپ:"), 6, 2)
        self.spin_left_arm = _make_spin(getattr(self.assessment, "left_arm_circ", None) or leg_arm, 150.0)
        grid.addWidget(self.spin_left_arm, 6, 3)

        # Backward-compat alias attributes
        self.spin_arm = self.spin_right_arm

        grid.addWidget(QLabel("ساعد راست:"), 7, 0)
        self.spin_right_forearm = _make_spin(getattr(self.assessment, "right_forearm_circ", None), 150.0)
        grid.addWidget(self.spin_right_forearm, 7, 1)
        grid.addWidget(QLabel("ساعد چپ:"), 7, 2)
        self.spin_left_forearm = _make_spin(getattr(self.assessment, "left_forearm_circ", None), 150.0)
        grid.addWidget(self.spin_left_forearm, 7, 3)

        grid.addWidget(QLabel("ران راست:"), 8, 0)
        self.spin_right_thigh = _make_spin(getattr(self.assessment, "right_thigh_circ", None) or leg_thigh, 200.0)
        grid.addWidget(self.spin_right_thigh, 8, 1)
        grid.addWidget(QLabel("ران چپ:"), 8, 2)
        self.spin_left_thigh = _make_spin(getattr(self.assessment, "left_thigh_circ", None) or leg_thigh, 200.0)
        grid.addWidget(self.spin_left_thigh, 8, 3)

        self.spin_thigh = self.spin_right_thigh

        grid.addWidget(QLabel("ساق پای راست:"), 9, 0)
        self.spin_right_calf = _make_spin(getattr(self.assessment, "right_calf_circ", None), 150.0)
        grid.addWidget(self.spin_right_calf, 9, 1)
        grid.addWidget(QLabel("ساق پای چپ:"), 9, 2)
        self.spin_left_calf = _make_spin(getattr(self.assessment, "left_calf_circ", None), 150.0)
        grid.addWidget(self.spin_left_calf, 9, 3)

        layout.addLayout(grid)

        self.lbl_edit_warn = MicroWarningLabel()
        layout.addWidget(self.lbl_edit_warn)

        for sp in (
            self.spin_height, self.spin_weight, self.spin_fat, self.spin_neck,
            self.spin_chest, self.spin_right_arm, self.spin_left_arm,
            self.spin_abdomen, self.spin_waist, self.spin_hip,
            self.spin_right_thigh, self.spin_left_thigh,
        ):
            sp.editingFinished.connect(self._validate_edit_inputs)

        # Photos row
        row_p = QHBoxLayout()
        row_p.setSpacing(12)
        self.btn_before = QPushButton()
        self.btn_before.setObjectName("secondary_button")
        self.btn_before.setFixedHeight(36)
        self.btn_before.clicked.connect(self.select_before_photo)

        self.btn_after = QPushButton()
        self.btn_after.setObjectName("secondary_button")
        self.btn_after.setFixedHeight(36)
        self.btn_after.clicked.connect(self.select_after_photo)

        self._update_photo_buttons()
        row_p.addWidget(self.btn_before)
        row_p.addWidget(self.btn_after)
        layout.addLayout(row_p)

        layout.addStretch(1)

        btn_box = QHBoxLayout()
        btn_save = QPushButton(" ذخیره تغییرات")
        btn_save.setIcon(_make_save_icon("#FFFFFF", 14))
        btn_save.setFixedHeight(38)
        btn_save.clicked.connect(self.save_changes)
        btn_cancel = QPushButton("انصراف")
        btn_cancel.setObjectName("secondary_button")
        btn_cancel.setFixedHeight(38)
        btn_cancel.clicked.connect(self.reject)
        btn_box.addWidget(btn_save)
        btn_box.addWidget(btn_cancel)
        layout.addLayout(btn_box)

    def _update_photo_buttons(self):
        if self.before_photo_path and os.path.exists(self.before_photo_path):
            self.btn_before.setText(" مشاهده و ویرایش عکس قبل")
        else:
            self.btn_before.setText(" ثبت عکس قبل")
        if self.after_photo_path and os.path.exists(self.after_photo_path):
            self.btn_after.setText(" مشاهده و ویرایش عکس بعد")
        else:
            self.btn_after.setText(" ثبت عکس بعد")

    def _open_photo_picker(self, prefix: str, title: str, current_path: Optional[str]) -> Optional[str]:
        from nemov.utils.image_source_chooser import get_image_file_path
        from nemov.views.components.image_editor_dialog import ImageEditorDialog

        cur = current_path
        if cur and os.path.exists(cur):
            while True:
                dlg = ImageEditorDialog(self, image_path=cur, title=title, allow_retake=True, is_square_default=False)
                if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_image_path:
                    dest = config.PROGRESS_PHOTOS_DIR / f"{prefix}_{os.path.basename(dlg.result_image_path)}"
                    if os.path.abspath(dlg.result_image_path) != os.path.abspath(dest):
                        shutil.copy2(dlg.result_image_path, dest)
                    return str(dest)
                if dlg.retake_triggered:
                    new_fp = get_image_file_path(self, dialog_title=title, is_square_default=False, enable_editor=False)
                    if new_fp:
                        cur = new_fp
                    continue
                return current_path
        new_fp = get_image_file_path(self, dialog_title=title, is_square_default=False, enable_editor=True)
        if new_fp:
            dest = config.PROGRESS_PHOTOS_DIR / f"{prefix}_{os.path.basename(new_fp)}"
            if os.path.abspath(new_fp) != os.path.abspath(dest):
                shutil.copy2(new_fp, dest)
            return str(dest)
        return current_path

    def select_before_photo(self):
        self.before_photo_path = self._open_photo_picker("before", "مشاهده و ویرایش عکس قبل", self.before_photo_path)
        self._update_photo_buttons()

    def select_after_photo(self):
        self.after_photo_path = self._open_photo_picker("after", "مشاهده و ویرایش عکس بعد", self.after_photo_path)
        self._update_photo_buttons()

    def _validate_edit_inputs(self):
        err = None
        if self.spin_weight.value() > 0:
            err = validate_weight(self.spin_weight.value())
        if not err and self.spin_height.value() > 0:
            err = validate_height(self.spin_height.value())
        if not err and self.spin_fat.value() > 0:
            err = validate_body_fat(self.spin_fat.value())
        if not err and self.spin_right_thigh.value() > 0:
            err = validate_limb_circ(self.spin_right_thigh.value(), "thigh")
        if not err and self.spin_right_arm.value() > 0:
            err = validate_limb_circ(self.spin_right_arm.value(), "arm")
        if not err and self.spin_waist.value() > 0:
            err = validate_limb_circ(self.spin_waist.value(), "waist")
        if not err and self.spin_abdomen.value() > 0:
            err = validate_limb_circ(self.spin_abdomen.value(), "abdomen")
        if not err and self.spin_chest.value() > 0:
            err = validate_limb_circ(self.spin_chest.value(), "chest")
        if not err and self.spin_neck.value() > 0:
            err = validate_limb_circ(self.spin_neck.value(), "neck")
        self.lbl_edit_warn.show_warning(err)
        return err is None

    def save_changes(self):
        self._validate_edit_inputs()
        w = self.spin_weight.value()
        if w <= 0:
            QMessageBox.warning(self, "خطا", "لطفاً وزن را وارد کنید.")
            return

        def _val(sp):
            v = sp.value()
            return v if v > 0 else None

        arm_vals = [v for v in (_val(self.spin_right_arm), _val(self.spin_left_arm)) if v is not None]
        thigh_vals = [v for v in (_val(self.spin_right_thigh), _val(self.spin_left_thigh)) if v is not None]

        data = {
            "assessment_date_shamsi": self.picker_date.text(),
            "height_cm": _val(self.spin_height),
            "weight_kg": w,
            "body_fat_percentage": _val(self.spin_fat),
            "neck_circ": _val(self.spin_neck),
            "chest_circ": _val(self.spin_chest),
            "abdomen_circ": _val(self.spin_abdomen),
            "waist_circ": _val(self.spin_waist),
            "hip_circ": _val(self.spin_hip),
            "right_shoulder_circ": _val(self.spin_right_shoulder),
            "left_shoulder_circ": _val(self.spin_left_shoulder),
            "right_arm_circ": _val(self.spin_right_arm),
            "left_arm_circ": _val(self.spin_left_arm),
            "right_forearm_circ": _val(self.spin_right_forearm),
            "left_forearm_circ": _val(self.spin_left_forearm),
            "right_thigh_circ": _val(self.spin_right_thigh),
            "left_thigh_circ": _val(self.spin_left_thigh),
            "right_calf_circ": _val(self.spin_right_calf),
            "left_calf_circ": _val(self.spin_left_calf),
            "arm_circ": round(sum(arm_vals) / len(arm_vals), 1) if arm_vals else None,
            "thigh_circ": round(sum(thigh_vals) / len(thigh_vals), 1) if thigh_vals else None,
            "before_photo_path": self.before_photo_path,
            "after_photo_path": self.after_photo_path,
        }
        AssessmentService.update_assessment(self.assessment.id, data)
        self.accept()


class CompareDialog(QDialog):
    """Side-by-Side Comparison Dialog for 2 Assessment Dates."""

    def __init__(self, comparison_data, parent=None):
        super().__init__(parent)
        self.setWindowTitle("مقایسه پیشرفت بدنی ورزشکار")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.resize(720, 620)

        layout = QVBoxLayout(self)
        a1 = comparison_data["first"]
        a2 = comparison_data["second"]
        diff = comparison_data["diff"]

        title = QLabel(f"مقایسه ارزیابی {a1.assessment_date_shamsi} با {a2.assessment_date_shamsi}")
        title.setObjectName("h2")
        title.setStyleSheet("font-size: 16px; font-weight: bold;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        metrics = [
            ("قد (cm)", getattr(a1, "height_cm", None) or "-", getattr(a2, "height_cm", None) or "-", diff.get("height_diff", 0)),
            ("وزن (kg)", a1.weight_kg, a2.weight_kg, diff.get("weight_diff", 0)),
            ("درصد چربی (%)", a1.body_fat_percentage or "-", a2.body_fat_percentage or "-", diff.get("fat_diff", 0)),
            ("متابولیسم پایه - BMR (kcal)", diff.get("bmr1") or "-", diff.get("bmr2") or "-", diff.get("bmr_diff", 0)),
            ("کالری روزانه - TDEE (kcal)", diff.get("tdee1") or "-", diff.get("tdee2") or "-", diff.get("tdee_diff", 0)),
            ("دور گردن (cm)", getattr(a1, "neck_circ", None) or "-", getattr(a2, "neck_circ", None) or "-", diff.get("neck_diff", 0)),
            ("دور سینه (cm)", a1.chest_circ or "-", a2.chest_circ or "-", diff.get("chest_diff", 0)),
            ("دور شکم (cm)", getattr(a1, "abdomen_circ", None) or "-", getattr(a2, "abdomen_circ", None) or "-", diff.get("abdomen_diff", 0)),
            ("دور کمر (cm)", a1.waist_circ or "-", a2.waist_circ or "-", diff.get("waist_diff", 0)),
            ("دور لگن (cm)", getattr(a1, "hip_circ", None) or "-", getattr(a2, "hip_circ", None) or "-", diff.get("hip_diff", 0)),
            ("سرشانه راست / چپ", f"{getattr(a1, 'right_shoulder_circ', None) or '-'} / {getattr(a1, 'left_shoulder_circ', None) or '-'}",
             f"{getattr(a2, 'right_shoulder_circ', None) or '-'} / {getattr(a2, 'left_shoulder_circ', None) or '-'}",
             diff.get("right_shoulder_diff", 0)),
            ("بازوی راست / چپ", f"{getattr(a1, 'right_arm_circ', None) or a1.arm_circ or '-'} / {getattr(a1, 'left_arm_circ', None) or '-'}",
             f"{getattr(a2, 'right_arm_circ', None) or a2.arm_circ or '-'} / {getattr(a2, 'left_arm_circ', None) or '-'}",
             diff.get("arm_diff", 0)),
            ("ساعد راست / چپ", f"{getattr(a1, 'right_forearm_circ', None) or '-'} / {getattr(a1, 'left_forearm_circ', None) or '-'}",
             f"{getattr(a2, 'right_forearm_circ', None) or '-'} / {getattr(a2, 'left_forearm_circ', None) or '-'}",
             diff.get("right_forearm_diff", 0)),
            ("ران راست / چپ", f"{getattr(a1, 'right_thigh_circ', None) or a1.thigh_circ or '-'} / {getattr(a1, 'left_thigh_circ', None) or '-'}",
             f"{getattr(a2, 'right_thigh_circ', None) or a2.thigh_circ or '-'} / {getattr(a2, 'left_thigh_circ', None) or '-'}",
             diff.get("thigh_diff", 0)),
            ("ساق پای راست / چپ", f"{getattr(a1, 'right_calf_circ', None) or '-'} / {getattr(a1, 'left_calf_circ', None) or '-'}",
             f"{getattr(a2, 'right_calf_circ', None) or '-'} / {getattr(a2, 'left_calf_circ', None) or '-'}",
             diff.get("right_calf_diff", 0)),
        ]

        table = QTableWidget(len(metrics), 4)
        table.setHorizontalHeaderLabels(["شاخص", f"تاریخ {a1.assessment_date_shamsi}", f"تاریخ {a2.assessment_date_shamsi}", "تغییرات"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        for row, (name, v1, v2, d) in enumerate(metrics):
            table.setItem(row, 0, QTableWidgetItem(name))
            table.setItem(row, 1, QTableWidgetItem(str(v1)))
            table.setItem(row, 2, QTableWidgetItem(str(v2)))
            diff_item = QTableWidgetItem(f"{d:+}" if d else "0")
            diff_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(row, 3, diff_item)

        layout.addWidget(table)

        row_photos = QHBoxLayout()
        photos1 = [p for p in [a1.before_photo_path, a1.after_photo_path] if p and os.path.exists(p)]
        photos2 = [p for p in [a2.before_photo_path, a2.after_photo_path] if p and os.path.exists(p)]
        if photos1:
            btn1 = QPushButton(f" مشاهده عکس‌های {a1.assessment_date_shamsi}")
            btn1.setObjectName("secondary_button")
            btn1.clicked.connect(lambda _c=False: self.open_photos(a1.assessment_date_shamsi, photos1))
            row_photos.addWidget(btn1)
        if photos2:
            btn2 = QPushButton(f" مشاهده عکس‌های {a2.assessment_date_shamsi}")
            btn2.setObjectName("secondary_button")
            btn2.clicked.connect(lambda _c=False: self.open_photos(a2.assessment_date_shamsi, photos2))
            row_photos.addWidget(btn2)
        if photos1 or photos2:
            layout.addLayout(row_photos)

        btn_close = QPushButton("بستن")
        btn_close.clicked.connect(self.accept)
        layout.addWidget(btn_close)

    def open_photos(self, date_str, photos):
        from nemov.views.health_record_view import MedicalDocumentViewerDialog
        dlg = MedicalDocumentViewerDialog(f"عکس‌های پیشرفت بدنی ({date_str})", photos, parent=self)
        dlg.exec()


class AssessmentView(QWidget):
    """
    Redesigned physical assessment workspace:
      - Top 5 live KPI cards (Weight, BMI, Auto US Navy BF%, BMR/TDEE, WHR)
      - Right column: Basic Info, Central Torso (5), Bilateral Limbs (5 L/R symmetry rows)
      - Left column: Interactive BodyAnatomyWidget (180° flip) + Before/After Photo cards
      - Bottom: Anthropometric History table with legacy fallback + CompareDialog
    """

    def __init__(self, member_id: int, parent=None):
        super().__init__(parent)
        self.member_id = member_id
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        self.before_photo_path: Optional[str] = None
        self.after_photo_path: Optional[str] = None
        self._prefilled_height: float = 0.0
        self._prefilled_weight: float = 0.0
        self._fat_manual_override: bool = False
        self._setting_fat_programmatically: bool = False
        self._last_prev_weight: Optional[float] = None
        self._theme_connected: bool = False
        self._region_by_widget: Dict[QWidget, str] = {}
        self._sym_badges: Dict[str, QLabel] = {}
        self.records_list: List = []

        self.init_ui()
        self._apply_theme_styles()
        self.load_history()
        self._init_draft_persistence()

        try:
            ThemeManager.theme_changed.connect(self._on_theme_changed)
            self._theme_connected = True
        except Exception:
            self._theme_connected = False

    # =========================================================================
    # UI Construction
    # =========================================================================

    def init_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.main_scroll = QScrollArea()
        self.main_scroll.setObjectName("assessmentMainScroll")
        self.main_scroll.setWidgetResizable(True)
        self.main_scroll.setFrameShape(QFrame.Shape.NoFrame)

        host = QWidget()
        host.setObjectName("assessmentHost")
        layout = QVBoxLayout(host)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(9)

        self.draft_banner = DraftBanner(self)
        self.draft_banner.discard_clicked.connect(self._on_draft_discard)
        layout.addWidget(self.draft_banner)

        # Top Action Header Card
        self.header_card = QFrame()
        self.header_card.setObjectName("assessHeaderCard")
        hdr_lay = QHBoxLayout(self.header_card)
        hdr_lay.setContentsMargins(12, 7, 12, 7)
        hdr_lay.setSpacing(10)

        self.lbl_header_icon = QLabel()
        self.lbl_header_icon.setFixedSize(22, 22)
        self.lbl_header_title = QLabel("ارزیابی فیزیکی و سایز بدن")
        hdr_lay.addWidget(self.lbl_header_icon)
        hdr_lay.addWidget(self.lbl_header_title)
        hdr_lay.addStretch(1)

        self.btn_reset = QPushButton(" بازنشانی فرم")
        self.btn_reset.setObjectName("assessSecondaryBtn")
        self.btn_reset.setFixedHeight(36)
        self.btn_reset.setIconSize(QSize(14, 14))
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.clicked.connect(self.reset_form)

        self.btn_save = QPushButton(" ثبت ارزیابی جدید")
        self.btn_save.setObjectName("assessSaveBtn")
        self.btn_save.setFixedHeight(36)
        self.btn_save.setIconSize(QSize(14, 14))
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self.save_assessment)

        hdr_lay.addWidget(self.btn_reset)
        hdr_lay.addWidget(self.btn_save)
        layout.addWidget(self.header_card)

        # 5 Live KPI Cards Row
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self.kpi_weight_card, self.lbl_kpi_weight_val, self.lbl_kpi_weight_badge, self.lbl_kpi_weight_sub = self._build_kpi_card("وزن فعلی", "kpiBlue")
        self.kpi_bmi_card, self.lbl_kpi_bmi_val, self.lbl_kpi_bmi_badge, self.lbl_kpi_bmi_sub = self._build_kpi_card("شاخص BMI", "kpiEmerald")
        self.kpi_bf_card, self.lbl_kpi_bf_val, self.lbl_kpi_bf_badge, self.lbl_kpi_bf_sub = self._build_kpi_card("درصد چربی بدن", "kpiAmber")
        self.kpi_bmr_card, self.lbl_kpi_bmr_val, self.lbl_kpi_bmr_badge, self.lbl_kpi_bmr_sub = self._build_kpi_card("BMR / TDEE", "kpiPurple")
        self.kpi_whr_card, self.lbl_kpi_whr_val, self.lbl_kpi_whr_badge, self.lbl_kpi_whr_sub = self._build_kpi_card("نسبت کمر به لگن", "kpiTeal")

        # Keep lbl_live_bmr preserved as an alias / live label for backward compatibility
        self.lbl_live_bmr = self.lbl_kpi_bmr_val

        for card in (self.kpi_weight_card, self.kpi_bmi_card, self.kpi_bf_card, self.kpi_bmr_card, self.kpi_whr_card):
            kpi_row.addWidget(card, 1)
        layout.addLayout(kpi_row)

        # Two-column workspace (RTL: Right = 3 cards, Left = Anatomy + Photos)
        work_row = QHBoxLayout()
        work_row.setSpacing(10)

        # Right column: Form cards
        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        # Card 1: Basic Info
        self.card_basic = QFrame()
        self.card_basic.setObjectName("assessSectionCard")
        b_lay = QVBoxLayout(self.card_basic)
        b_lay.setContentsMargins(12, 8, 12, 10)
        b_lay.setSpacing(6)
        self.lbl_sec_basic = QLabel("۱. اطلاعات پایه ارزیابی")
        b_lay.addWidget(self.lbl_sec_basic)

        basic_grid = QHBoxLayout()
        basic_grid.setSpacing(8)

        v_dt = QVBoxLayout()
        v_dt.setSpacing(3)
        self.lbl_dt = QLabel("تاریخ ارزیابی (شمسی)")
        self.picker_date = JalaliDatePicker(default_today=True)
        self.picker_date.setFixedHeight(32)
        v_dt.addWidget(self.lbl_dt)
        v_dt.addWidget(self.picker_date)

        v_h = QVBoxLayout()
        v_h.setSpacing(3)
        self.lbl_h = QLabel("قد (cm)")
        self.spin_height = self._make_spin(0.0, 300.0, 0, " cm")
        self.spin_height.setFixedHeight(32)
        v_h.addWidget(self.lbl_h)
        v_h.addWidget(self.spin_height)

        v_w = QVBoxLayout()
        v_w.setSpacing(3)
        self.lbl_w = QLabel("وزن (kg)")
        self.spin_weight = self._make_spin(0.0, 300.0, 1, " kg")
        self.spin_weight.setFixedHeight(32)
        v_w.addWidget(self.lbl_w)
        v_w.addWidget(self.spin_weight)

        v_f = QVBoxLayout()
        v_f.setSpacing(3)
        fat_hdr = QHBoxLayout()
        fat_hdr.setSpacing(4)
        self.lbl_f = QLabel("درصد چربی (%)")
        self.lbl_fat_mode_badge = QLabel("خودکار")
        self.lbl_fat_mode_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_fat_mode_badge.setFixedHeight(17)
        self.btn_fat_auto_reset = QPushButton()
        self.btn_fat_auto_reset.setFixedSize(18, 17)
        self.btn_fat_auto_reset.setIconSize(QSize(11, 11))
        self.btn_fat_auto_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_fat_auto_reset.setToolTip("بازگشت به محاسبه خودکار")
        self.btn_fat_auto_reset.setVisible(False)
        self.btn_fat_auto_reset.clicked.connect(self._reset_fat_auto_mode)
        fat_hdr.addWidget(self.lbl_f)
        fat_hdr.addStretch(1)
        fat_hdr.addWidget(self.lbl_fat_mode_badge)
        fat_hdr.addWidget(self.btn_fat_auto_reset)

        self.spin_fat = self._make_spin(0.0, 100.0, 1, " %")
        self.spin_fat.setFixedHeight(32)
        self.spin_fat.valueChanged.connect(self._on_fat_value_changed)
        v_f.addLayout(fat_hdr)
        v_f.addWidget(self.spin_fat)

        basic_grid.addLayout(v_dt, 2)
        basic_grid.addLayout(v_h, 1)
        basic_grid.addLayout(v_w, 1)
        basic_grid.addLayout(v_f, 1)
        b_lay.addLayout(basic_grid)
        right_col.addWidget(self.card_basic)

        # Card 2: Central Torso — SINGLE 5-column horizontal row
        self.card_torso = QFrame()
        self.card_torso.setObjectName("assessSectionCard")
        t_lay = QVBoxLayout(self.card_torso)
        t_lay.setContentsMargins(12, 8, 12, 10)
        t_lay.setSpacing(6)
        self.lbl_sec_torso = QLabel("۲. اندازه‌های مرکزی بالاتنه و تنه")
        t_lay.addWidget(self.lbl_sec_torso)

        torso_row = QHBoxLayout()
        torso_row.setSpacing(8)

        self.spin_neck = self._make_spin(0.0, 150.0, 1, " cm")
        self.spin_chest = self._make_spin(0.0, 250.0, 1, " cm")
        self.spin_abdomen = self._make_spin(0.0, 250.0, 1, " cm")
        self.spin_waist = self._make_spin(0.0, 250.0, 1, " cm")
        self.spin_hip = self._make_spin(0.0, 250.0, 1, " cm")

        torso_items = [
            ("دور گردن", self.spin_neck, "neck"),
            ("دور سینه", self.spin_chest, "chest"),
            ("دور شکم", self.spin_abdomen, "abdomen"),
            ("دور کمر", self.spin_waist, "waist"),
            ("دور لگن", self.spin_hip, "hip"),
        ]
        self._torso_labels = []
        for label_txt, spin, region_key in torso_items:
            spin.setFixedHeight(32)
            cell = QVBoxLayout()
            cell.setSpacing(3)
            lbl = QLabel(label_txt)
            self._torso_labels.append(lbl)
            cell.addWidget(lbl)
            cell.addWidget(spin)
            torso_row.addLayout(cell, 1)
            self._bind_anatomy_focus(spin, region_key)
        t_lay.addLayout(torso_row)
        right_col.addWidget(self.card_torso)

        # Card 3: Bilateral Limbs (single unified column header + 5 compact rows)
        self.card_limbs = QFrame()
        self.card_limbs.setObjectName("assessSectionCard")
        l_lay = QVBoxLayout(self.card_limbs)
        l_lay.setContentsMargins(12, 8, 12, 10)
        l_lay.setSpacing(5)

        limbs_hdr = QHBoxLayout()
        self.lbl_sec_limbs = QLabel("۳. اندام‌های تفکیک‌شده راست و چپ (بررسی قرینگی)")
        self.lbl_limbs_hint = QLabel("با چرخ موس فقط صفحه اسکرول می‌شود")
        limbs_hdr.addWidget(self.lbl_sec_limbs)
        limbs_hdr.addStretch(1)
        limbs_hdr.addWidget(self.lbl_limbs_hint)
        l_lay.addLayout(limbs_hdr)

        # Unified column header row (replaces repeated سمت راست / سمت چپ labels)
        col_hdr = QHBoxLayout()
        col_hdr.setContentsMargins(10, 0, 10, 1)
        col_hdr.setSpacing(10)
        lbl_col_part = QLabel("اندام و وضعیت قرینگی")
        lbl_col_part.setFixedWidth(186)
        lbl_col_right = QLabel("سمت راست")
        lbl_col_right.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_col_left = QLabel("سمت چپ")
        lbl_col_left.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._limb_side_labels = [lbl_col_part, lbl_col_right, lbl_col_left]
        col_hdr.addWidget(lbl_col_part)
        col_hdr.addWidget(lbl_col_right, 1)
        col_hdr.addWidget(lbl_col_left, 1)
        l_lay.addLayout(col_hdr)

        self.spin_right_shoulder = self._make_spin(0.0, 200.0, 1, " cm")
        self.spin_left_shoulder = self._make_spin(0.0, 200.0, 1, " cm")
        self.spin_right_arm = self._make_spin(0.0, 150.0, 1, " cm")
        self.spin_left_arm = self._make_spin(0.0, 150.0, 1, " cm")
        self.spin_right_forearm = self._make_spin(0.0, 150.0, 1, " cm")
        self.spin_left_forearm = self._make_spin(0.0, 150.0, 1, " cm")
        self.spin_right_thigh = self._make_spin(0.0, 200.0, 1, " cm")
        self.spin_left_thigh = self._make_spin(0.0, 200.0, 1, " cm")
        self.spin_right_calf = self._make_spin(0.0, 150.0, 1, " cm")
        self.spin_left_calf = self._make_spin(0.0, 150.0, 1, " cm")

        # Backward-compat aliases synced directly with right side spinboxes
        self.spin_arm = self.spin_right_arm
        self.spin_thigh = self.spin_right_thigh

        self._limb_rows_meta = [
            ("shoulder", "دور سرشانه", self.spin_right_shoulder, self.spin_left_shoulder, "right_shoulder", "left_shoulder"),
            ("arm", "دور بازو", self.spin_right_arm, self.spin_left_arm, "right_arm", "left_arm"),
            ("forearm", "دور ساعد", self.spin_right_forearm, self.spin_left_forearm, "right_forearm", "left_forearm"),
            ("thigh", "دور ران", self.spin_right_thigh, self.spin_left_thigh, "right_thigh", "left_thigh"),
            ("calf", "دور ساق پا", self.spin_right_calf, self.spin_left_calf, "right_calf", "left_calf"),
        ]
        self._limb_row_frames = []
        self._limb_title_labels = []

        for key, title_txt, sp_r, sp_l, reg_r, reg_l in self._limb_rows_meta:
            sp_r.setFixedHeight(31)
            sp_l.setFixedHeight(31)
            row_card = QFrame()
            row_card.setObjectName("assessLimbRow")
            row_card.setFixedHeight(44)
            self._limb_row_frames.append(row_card)
            rc_lay = QHBoxLayout(row_card)
            rc_lay.setContentsMargins(10, 4, 10, 4)
            rc_lay.setSpacing(10)

            meta_row = QWidget()
            meta_row.setFixedWidth(186)
            meta_row.setStyleSheet("background: transparent;")
            mr_lay = QHBoxLayout(meta_row)
            mr_lay.setContentsMargins(0, 0, 0, 0)
            mr_lay.setSpacing(6)
            lbl_t = QLabel(title_txt)
            self._limb_title_labels.append(lbl_t)
            lbl_sym = QLabel("تکمیل نشده")
            lbl_sym.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_sym.setFixedHeight(20)
            lbl_sym.setMinimumWidth(86)
            self._sym_badges[key] = lbl_sym
            mr_lay.addWidget(lbl_t)
            mr_lay.addStretch(1)
            mr_lay.addWidget(lbl_sym)

            rc_lay.addWidget(meta_row)
            rc_lay.addWidget(sp_r, 1)
            rc_lay.addWidget(sp_l, 1)

            self._bind_anatomy_focus(sp_r, reg_r)
            self._bind_anatomy_focus(sp_l, reg_l)
            sp_r.valueChanged.connect(self._update_all_symmetry_badges)
            sp_l.valueChanged.connect(self._update_all_symmetry_badges)
            l_lay.addWidget(row_card)

        self.lbl_assessment_warn = MicroWarningLabel()
        l_lay.addWidget(self.lbl_assessment_warn)
        right_col.addWidget(self.card_limbs)

        work_row.addLayout(right_col, 1)

        # Left column: Anatomy Viewer + Front/Back Toggle + Solid Before/After Photos
        self.left_panel = QFrame()
        self.left_panel.setObjectName("assessAnatomyPanel")
        self.left_panel.setFixedWidth(264)
        lp_lay = QVBoxLayout(self.left_panel)
        lp_lay.setContentsMargins(10, 10, 10, 10)
        lp_lay.setSpacing(8)

        view_toggle = QHBoxLayout()
        view_toggle.setSpacing(6)
        self.btn_view_front = QPushButton("نمای جلو")
        self.btn_view_front.setObjectName("assessViewToggleBtn")
        self.btn_view_front.setFixedHeight(30)
        self.btn_view_front.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view_front.clicked.connect(lambda: self._on_view_toggle("front"))

        self.btn_view_back = QPushButton("نمای پشت")
        self.btn_view_back.setObjectName("assessViewToggleBtn")
        self.btn_view_back.setFixedHeight(30)
        self.btn_view_back.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view_back.clicked.connect(lambda: self._on_view_toggle("back"))

        view_toggle.addWidget(self.btn_view_front, 1)
        view_toggle.addWidget(self.btn_view_back, 1)
        lp_lay.addLayout(view_toggle)

        self.anatomy_widget = BodyAnatomyWidget(self.left_panel)
        self.anatomy_widget.setMinimumHeight(395)
        self.anatomy_widget.setMaximumHeight(415)
        lp_lay.addWidget(self.anatomy_widget, 1)

        # Compact Solid Before / After Photo Cards
        photos_row = QHBoxLayout()
        photos_row.setSpacing(8)
        self.btn_before = QPushButton(" عکس قبل")
        self.btn_before.setObjectName("assessPhotoBtn")
        self.btn_before.setProperty("hasPhoto", False)
        self.btn_before.setFixedHeight(40)
        self.btn_before.setIconSize(QSize(16, 16))
        self.btn_before.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_before.clicked.connect(self.select_before_photo)

        self.btn_after = QPushButton(" عکس بعد")
        self.btn_after.setObjectName("assessPhotoBtn")
        self.btn_after.setProperty("hasPhoto", False)
        self.btn_after.setFixedHeight(40)
        self.btn_after.setIconSize(QSize(16, 16))
        self.btn_after.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_after.clicked.connect(self.select_after_photo)

        photos_row.addWidget(self.btn_before, 1)
        photos_row.addWidget(self.btn_after, 1)
        lp_lay.addLayout(photos_row)

        work_row.addWidget(self.left_panel, 0)
        layout.addLayout(work_row)

        # Connect live KPI recalculation & validation
        for sp in (self.spin_height, self.spin_weight, self.spin_neck, self.spin_waist, self.spin_hip):
            sp.valueChanged.connect(self.update_live_bmr)
        # Keep initial render clean without jumping to 'back' during __init__ or bulk fills
        self._suppress_auto_anatomy = False
        for sp in self._all_measurement_spinboxes():
            sp.editingFinished.connect(self._validate_assessment_inputs)

        # History Section
        row_hist = QHBoxLayout()
        self.lbl_hist = QLabel("تاریخچه ارزیابی‌های آنتروپومتریک")
        self.lbl_hist.setObjectName("h2")
        self.btn_compare = QPushButton(" مقایسه دو تاریخ")
        self.btn_compare.setObjectName("assessSecondaryBtn")
        self.btn_compare.setFixedHeight(34)
        self.btn_compare.setIconSize(QSize(14, 14))
        self.btn_compare.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compare.clicked.connect(self.compare_selected)
        row_hist.addWidget(self.lbl_hist)
        row_hist.addStretch(1)
        row_hist.addWidget(self.btn_compare)
        layout.addLayout(row_hist)

        self.undo_banner = UndoDeleteBanner(self)
        layout.addWidget(self.undo_banner)

        self.table = QTableWidget()
        self.table.setColumnCount(14)
        self.table.setHorizontalHeaderLabels([
            "تاریخ (شمسی)", "قد (cm)", "وزن (kg)", "درصد چربی", "BMR / TDEE (kcal)",
            "گردن", "سرشانه (ر/چ)", "سینه", "بازو (ر/چ)", "ساعد (ر/چ)",
            "کمر / لگن", "ران / ساق", "تصاویر", "عملیات",
        ])
        self.table.setMinimumHeight(210)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(44)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 92)
        self.table.setColumnWidth(1, 56)
        self.table.setColumnWidth(2, 62)
        self.table.setColumnWidth(3, 68)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(5, 56)
        self.table.setColumnWidth(6, 86)
        self.table.setColumnWidth(7, 56)
        self.table.setColumnWidth(8, 86)
        self.table.setColumnWidth(9, 86)
        self.table.setColumnWidth(10, 82)
        self.table.setColumnWidth(11, 86)
        self.table.setColumnWidth(12, 76)
        header.setSectionResizeMode(13, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(13, 128)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)

        self.main_scroll.setWidget(host)
        outer.addWidget(self.main_scroll)

        self._prefill_member_height_weight()
        self._update_all_symmetry_badges()
        self._update_view_toggle_styles()
        self.anatomy_widget.set_active_region("right_arm", None, animate=False)
        self._update_view_toggle_styles()

    def _build_kpi_card(self, title: str, accent_name: str) -> Tuple[QFrame, QLabel, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName(f"assessKpi_{accent_name}")
        card.setMinimumHeight(78)
        card.setMaximumHeight(88)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(11, 8, 11, 8)
        lay.setSpacing(4)

        # Line 1: Title
        lbl_t = QLabel(title)
        lbl_t.setProperty("kpiTitle", True)
        lbl_t.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(lbl_t)

        # Line 2: Value + inline status badge on the SAME horizontal row
        val_row = QHBoxLayout()
        val_row.setContentsMargins(0, 1, 0, 1)
        val_row.setSpacing(6)
        lbl_val = QLabel("—")
        lbl_val.setProperty("kpiVal", True)
        lbl_val.setMinimumHeight(22)
        lbl_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        lbl_badge = QLabel("—")
        lbl_badge.setProperty("kpiBadge", True)
        lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_badge.setFixedHeight(20)
        val_row.addWidget(lbl_val)
        val_row.addWidget(lbl_badge)
        val_row.addStretch(1)
        lay.addLayout(val_row)

        # Line 3: Subtle caption
        lbl_sub = QLabel("")
        lbl_sub.setProperty("kpiSub", True)
        lbl_sub.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(lbl_sub)

        return card, lbl_val, lbl_badge, lbl_sub

    def _make_spin(self, val: float, max_v: float, decimals: int, suffix: str = "") -> QDoubleSpinBox:
        sp = _NoWheelDoubleSpinBox()
        sp.setRange(0.0, max_v)
        sp.setDecimals(decimals)
        sp.setSpecialValueText("")
        sp.setValue(float(val or 0.0))
        if suffix:
            sp.setSuffix(suffix)
        sp.setFixedHeight(32)
        sp.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return sp

    def _all_measurement_spinboxes(self) -> List[QDoubleSpinBox]:
        return [
            self.spin_height, self.spin_weight, self.spin_fat,
            self.spin_neck, self.spin_chest, self.spin_abdomen, self.spin_waist, self.spin_hip,
            self.spin_right_shoulder, self.spin_left_shoulder,
            self.spin_right_arm, self.spin_left_arm,
            self.spin_right_forearm, self.spin_left_forearm,
            self.spin_right_thigh, self.spin_left_thigh,
            self.spin_right_calf, self.spin_left_calf,
        ]

    # =========================================================================
    # Anatomy Binding & Event Filter
    # =========================================================================

    def _bind_anatomy_focus(self, spin: QDoubleSpinBox, region_key: str):
        self._region_by_widget[spin] = region_key
        spin.installEventFilter(self)
        le = spin.lineEdit()
        if le is not None:
            self._region_by_widget[le] = region_key
            le.installEventFilter(self)
        spin.valueChanged.connect(lambda v, rk=region_key: self._on_region_value_changed(rk, v))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.FocusIn and obj in self._region_by_widget:
            rk = self._region_by_widget[obj]
            sp = obj if isinstance(obj, QDoubleSpinBox) else obj.parentWidget()
            val = sp.value() if isinstance(sp, QDoubleSpinBox) and sp.value() > 0 else None
            try:
                self.anatomy_widget.set_active_region(rk, val, animate=True)
                self._update_view_toggle_styles()
            except RuntimeError:
                pass
        return super().eventFilter(obj, event)

    def _on_region_value_changed(self, region_key: str, value: float):
        if getattr(self, "_suppress_auto_anatomy", False):
            return
        try:
            self.anatomy_widget.set_active_region(region_key, value if value > 0 else None, animate=True)
            self._update_view_toggle_styles()
        except RuntimeError:
            pass

    def _on_view_toggle(self, view: str):
        self.anatomy_widget.set_view(view, animate=True)
        self._update_view_toggle_styles()

    # =========================================================================
    # Live KPI, US Navy Body Fat & Symmetry Logic
    # =========================================================================

    def _on_fat_value_changed(self, _value: float):
        if self._setting_fat_programmatically:
            return
        self._fat_manual_override = True
        self._update_fat_mode_badge()
        self.update_live_bmr()

    def _reset_fat_auto_mode(self):
        self._fat_manual_override = False
        self.update_live_bmr()

    def _update_fat_mode_badge(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(pal.is_dark)
        if self._fat_manual_override:
            bg, fg, bd = _rgba("#3B82F6", 0.16), ("#93C5FD" if is_dark else "#1D4ED8"), "#3B82F6"
            self.lbl_fat_mode_badge.setText("دستی")
            self.btn_fat_auto_reset.setVisible(True)
        else:
            bg, fg, bd = _rgba("#10B981", 0.16), ("#34D399" if is_dark else "#059669"), "#10B981"
            self.lbl_fat_mode_badge.setText("خودکار")
            self.btn_fat_auto_reset.setVisible(False)
        self.lbl_fat_mode_badge.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
            f"border-radius: 8px; padding: 0 7px; font-size: 9.5px; font-weight: bold;"
        )

    def _update_all_symmetry_badges(self):
        try:
            pal = ThemeManager.get_current_palette()
            is_dark = bool(pal.is_dark)
            for key, _t, sp_r, sp_l, _rr, _rl in self._limb_rows_meta:
                badge = self._sym_badges.get(key)
                if badge is None:
                    continue
                txt, tone = _compute_symmetry_status(sp_r.value(), sp_l.value())
                badge.setText(txt)
                if tone == "emerald":
                    bg, fg, bd = _rgba("#10B981", 0.16), ("#34D399" if is_dark else "#059669"), "#10B981"
                elif tone == "amber":
                    bg, fg, bd = _rgba("#F59E0B", 0.16), ("#FBBF24" if is_dark else "#B45309"), "#F59E0B"
                else:
                    bg, fg, bd = pal.bg_surface, pal.text_muted, pal.border_light
                badge.setStyleSheet(
                    f"background-color: {bg}; color: {fg}; border: 1px solid {bd}; "
                    f"border-radius: 8px; padding: 0 8px; font-size: 10px; font-weight: bold;"
                )
        except RuntimeError:
            pass

    def update_live_bmr(self):
        try:
            from nemov.services.member_service import MemberService
            from nemov.utils.bmr_calculator import (
                calculate_age_from_shamsi,
                calculate_bmr_tdee,
                calculate_us_navy_body_fat,
            )

            member = MemberService.get_member_by_id(self.member_id)
            input_h = self.spin_height.value()
            height_cm = input_h if input_h > 0 else (member.height_cm if member and member.height_cm else 0.0)
            weight_kg = self.spin_weight.value()
            gender = member.gender if member else "male"
            age = calculate_age_from_shamsi(member.birth_date_shamsi if member else None)
            act_level = getattr(member, "activity_level", None) or "moderately_active"

            # KPI 1: Weight + delta
            if weight_kg > 0:
                self.lbl_kpi_weight_val.setText(f"{_to_fa(f'{weight_kg:.1f}')} kg")
                if self._last_prev_weight and self._last_prev_weight > 0:
                    delta = weight_kg - self._last_prev_weight
                    if abs(delta) < 0.05:
                        self.lbl_kpi_weight_badge.setText("ثابت")
                        self.lbl_kpi_weight_sub.setText("بدون تغییر نسبت به قبل")
                    elif delta < 0:
                        self.lbl_kpi_weight_badge.setText("کاهش وزن")
                        self.lbl_kpi_weight_sub.setText(f"{_to_fa(f'{abs(delta):.1f}')} کیلوگرم کمتر از قبل")
                    else:
                        self.lbl_kpi_weight_badge.setText("افزایش وزن")
                        self.lbl_kpi_weight_sub.setText(f"{_to_fa(f'{delta:.1f}')} کیلوگرم بیشتر از قبل")
                else:
                    self.lbl_kpi_weight_badge.setText("ثبت فعلی")
                    self.lbl_kpi_weight_sub.setText("اولین ارزیابی ثبت‌شده")
            else:
                self.lbl_kpi_weight_val.setText("—")
                self.lbl_kpi_weight_badge.setText("نامشخص")
                self.lbl_kpi_weight_sub.setText("وزن را وارد کنید")

            # KPI 2: BMI
            if height_cm > 0 and weight_kg > 0:
                bmi = weight_kg / ((height_cm / 100.0) ** 2)
                self.lbl_kpi_bmi_val.setText(_to_fa(f"{bmi:.1f}"))
                self.lbl_kpi_bmi_sub.setText(f"قد {_to_fa(int(round(height_cm)))} سانتی‌متر")
                if bmi < 18.5:
                    self.lbl_kpi_bmi_badge.setText("کم‌وزن")
                elif bmi < 25:
                    self.lbl_kpi_bmi_badge.setText("نرمال")
                elif bmi < 30:
                    self.lbl_kpi_bmi_badge.setText("اضافه‌وزن")
                else:
                    self.lbl_kpi_bmi_badge.setText("چاقی")
            else:
                self.lbl_kpi_bmi_val.setText("—")
                self.lbl_kpi_bmi_badge.setText("نامشخص")
                self.lbl_kpi_bmi_sub.setText("قد و وزن را وارد کنید")

            # KPI 3: US Navy Body Fat %
            bf_calc, bf_cat = calculate_us_navy_body_fat(
                height_cm=height_cm,
                neck_cm=self.spin_neck.value(),
                waist_cm=self.spin_waist.value(),
                gender=gender,
                hip_cm=self.spin_hip.value() if self.spin_hip.value() > 0 else None,
            )
            if not self._fat_manual_override and bf_calc is not None:
                self._setting_fat_programmatically = True
                self.spin_fat.setValue(bf_calc)
                self._setting_fat_programmatically = False
            shown_bf = self.spin_fat.value() if self.spin_fat.value() > 0 else bf_calc
            if shown_bf and shown_bf > 0:
                self.lbl_kpi_bf_val.setText(f"{_to_fa(f'{shown_bf:.1f}')}%")
                self.lbl_kpi_bf_badge.setText(bf_cat if (not self._fat_manual_override and bf_cat) else ("دستی" if self._fat_manual_override else "محاسبه‌شده"))
                self.lbl_kpi_bf_sub.setText("محاسبه خودکار (US Navy)" if not self._fat_manual_override else "مقدار دستی مربی")
            else:
                self.lbl_kpi_bf_val.setText("—")
                self.lbl_kpi_bf_badge.setText("US Navy")
                self.lbl_kpi_bf_sub.setText("گردن و کمر را وارد کنید")
            self._update_fat_mode_badge()

            # KPI 4: BMR / TDEE
            if height_cm > 0 and weight_kg > 0:
                bmr, tdee, _pal, _act_title, _color = calculate_bmr_tdee(height_cm, weight_kg, age, gender, act_level)
                if bmr > 0:
                    self.lbl_kpi_bmr_val.setText(f"{_to_fa(f'{bmr:,}')} / {_to_fa(f'{tdee:,}')}")
                    self.lbl_kpi_bmr_badge.setText("تخمین دقیق")
                    self.lbl_kpi_bmr_sub.setText("کیلوکالری روزانه")
                else:
                    self.lbl_kpi_bmr_val.setText("BMR: - | TDEE: -")
                    self.lbl_kpi_bmr_badge.setText("نامشخص")
                    self.lbl_kpi_bmr_sub.setText("")
            else:
                self.lbl_kpi_bmr_val.setText("BMR: - | TDEE: -")
                self.lbl_kpi_bmr_badge.setText("نامشخص")
                self.lbl_kpi_bmr_sub.setText("قد و وزن را وارد کنید")

            # KPI 5: WHR
            waist_v = self.spin_waist.value()
            hip_v = self.spin_hip.value()
            if waist_v > 0 and hip_v > 0:
                whr = waist_v / hip_v
                self.lbl_kpi_whr_val.setText(_to_fa(f"{whr:.2f}"))
                self.lbl_kpi_whr_sub.setText(f"کمر {_to_fa(f'{waist_v:.0f}')} / لگن {_to_fa(f'{hip_v:.0f}')} cm")
                ideal_limit = 0.85 if str(gender or "").lower() in ("female", "زن", "خانم", "f") else 0.90
                self.lbl_kpi_whr_badge.setText("ایده‌آل" if whr <= ideal_limit else "نیاز به کنترل")
            else:
                self.lbl_kpi_whr_val.setText("—")
                self.lbl_kpi_whr_badge.setText("نامشخص")
                self.lbl_kpi_whr_sub.setText("کمر و لگن را وارد کنید")
        except RuntimeError:
            pass
        except Exception:
            pass

    # =========================================================================
    # Photo Selection & Form Actions
    # =========================================================================

    @staticmethod
    def _set_photo_btn_state(btn: QPushButton, has_photo: bool):
        btn.setProperty("hasPhoto", bool(has_photo))
        style = btn.style()
        if style is not None:
            style.unpolish(btn)
            style.polish(btn)
        btn.update()

    def select_before_photo(self):
        from nemov.utils.image_source_chooser import get_image_file_path
        fp = get_image_file_path(self, dialog_title="انتخاب یا ثبت عکس قبل (Before)")
        if fp:
            dest = config.PROGRESS_PHOTOS_DIR / f"before_{os.path.basename(fp)}"
            shutil.copy2(fp, dest)
            self.before_photo_path = str(dest)
            self.btn_before.setText(f" عکس قبل ({os.path.basename(fp)[:10]})")
            self.btn_before.setToolTip(f"عکس قبل: {os.path.basename(fp)}")
            self._set_photo_btn_state(self.btn_before, True)
            if hasattr(self, "_draft_binder"):
                self._draft_binder.schedule()

    def select_after_photo(self):
        from nemov.utils.image_source_chooser import get_image_file_path
        fp = get_image_file_path(self, dialog_title="انتخاب یا ثبت عکس بعد (After)")
        if fp:
            dest = config.PROGRESS_PHOTOS_DIR / f"after_{os.path.basename(fp)}"
            shutil.copy2(fp, dest)
            self.after_photo_path = str(dest)
            self.btn_after.setText(f" عکس بعد ({os.path.basename(fp)[:10]})")
            self.btn_after.setToolTip(f"عکس بعد: {os.path.basename(fp)}")
            self._set_photo_btn_state(self.btn_after, True)
            if hasattr(self, "_draft_binder"):
                self._draft_binder.schedule()

    def _validate_assessment_inputs(self):
        err = None
        if self.spin_weight.value() > 0:
            err = validate_weight(self.spin_weight.value())
        if not err and self.spin_height.value() > 0:
            err = validate_height(self.spin_height.value())
        if not err and self.spin_fat.value() > 0:
            err = validate_body_fat(self.spin_fat.value())
        if not err and self.spin_right_thigh.value() > 0:
            err = validate_limb_circ(self.spin_right_thigh.value(), "thigh")
        if not err and self.spin_right_arm.value() > 0:
            err = validate_limb_circ(self.spin_right_arm.value(), "arm")
        if not err and self.spin_waist.value() > 0:
            err = validate_limb_circ(self.spin_waist.value(), "waist")
        if not err and self.spin_abdomen.value() > 0:
            err = validate_limb_circ(self.spin_abdomen.value(), "abdomen")
        if not err and self.spin_chest.value() > 0:
            err = validate_limb_circ(self.spin_chest.value(), "chest")
        if not err and self.spin_neck.value() > 0:
            err = validate_limb_circ(self.spin_neck.value(), "neck")
        self.lbl_assessment_warn.show_warning(err)
        return err is None

    def save_assessment(self):
        self._validate_assessment_inputs()
        date_str = self.picker_date.text()
        if not date_str:
            QMessageBox.warning(self, "خطا", "لطفاً تاریخ ارزیابی را وارد کنید.")
            return
        weight = self.spin_weight.value()
        height = self.spin_height.value()
        if weight <= 0:
            QMessageBox.warning(self, "خطا", "لطفاً وزن را به درستی وارد کنید.")
            return

        def _val(sp):
            v = sp.value()
            return v if v > 0 else None

        arm_vals = [v for v in (_val(self.spin_right_arm), _val(self.spin_left_arm)) if v is not None]
        thigh_vals = [v for v in (_val(self.spin_right_thigh), _val(self.spin_left_thigh)) if v is not None]

        data = {
            "assessment_date_shamsi": date_str,
            "weight_kg": weight,
            "body_fat_percentage": _val(self.spin_fat),
            "height_cm": height if height > 0 else None,
            "neck_circ": _val(self.spin_neck),
            "chest_circ": _val(self.spin_chest),
            "waist_circ": _val(self.spin_waist),
            "abdomen_circ": _val(self.spin_abdomen),
            "hip_circ": _val(self.spin_hip),
            "right_shoulder_circ": _val(self.spin_right_shoulder),
            "left_shoulder_circ": _val(self.spin_left_shoulder),
            "right_arm_circ": _val(self.spin_right_arm),
            "left_arm_circ": _val(self.spin_left_arm),
            "right_forearm_circ": _val(self.spin_right_forearm),
            "left_forearm_circ": _val(self.spin_left_forearm),
            "right_thigh_circ": _val(self.spin_right_thigh),
            "left_thigh_circ": _val(self.spin_left_thigh),
            "right_calf_circ": _val(self.spin_right_calf),
            "left_calf_circ": _val(self.spin_left_calf),
            "arm_circ": round(sum(arm_vals) / len(arm_vals), 1) if arm_vals else None,
            "thigh_circ": round(sum(thigh_vals) / len(thigh_vals), 1) if thigh_vals else None,
            "before_photo_path": self.before_photo_path,
            "after_photo_path": self.after_photo_path,
        }

        try:
            AssessmentService.add_assessment(self.member_id, data)
            QMessageBox.information(self, "موفقیت", "ارزیابی با موفقیت ذخیره شد.")
            self.reset_form()
            self.load_history()
            if hasattr(self.parent(), "load_member_info"):
                self.parent().load_member_info()
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطا در ذخیره ارزیابی: {str(e)}")

    def _get_member_registered_hw(self):
        from nemov.services.member_service import MemberService
        member = MemberService.get_member_by_id(self.member_id)
        h = float(member.height_cm) if (member and member.height_cm and member.height_cm > 0) else 0.0
        w = float(member.initial_weight_kg) if (member and member.initial_weight_kg and member.initial_weight_kg > 0) else 0.0
        return h, w

    def _prefill_member_height_weight(self):
        h, w = self._get_member_registered_hw()
        self._prefilled_height = h
        self._prefilled_weight = w
        self.spin_height.blockSignals(True)
        self.spin_weight.blockSignals(True)
        self.spin_height.setValue(h)
        self.spin_weight.setValue(w)
        self.spin_height.blockSignals(False)
        self.spin_weight.blockSignals(False)
        self.update_live_bmr()

    def refresh_member_defaults(self):
        h, w = self._get_member_registered_hw()
        self.spin_height.blockSignals(True)
        self.spin_weight.blockSignals(True)
        if self.spin_height.value() in (0.0, self._prefilled_height):
            self.spin_height.setValue(h)
            self._prefilled_height = h
        if self.spin_weight.value() in (0.0, self._prefilled_weight):
            self.spin_weight.setValue(w)
            self._prefilled_weight = w
        self.spin_height.blockSignals(False)
        self.spin_weight.blockSignals(False)
        self.update_live_bmr()
        self.load_history()

    def _on_draft_discard(self):
        self.reset_form(clear_draft=True)

    def reset_form(self, clear_draft: bool = True):
        binder = getattr(self, "_draft_binder", None)
        ctx = binder.suspended() if binder else None
        if ctx:
            ctx.__enter__()
        try:
            self._fat_manual_override = False
            self._setting_fat_programmatically = True
            self._prefill_member_height_weight()
            for sp in self._all_measurement_spinboxes():
                if sp not in (self.spin_height, self.spin_weight):
                    sp.setValue(0.0)
            self._setting_fat_programmatically = False
            self.before_photo_path = None
            self.after_photo_path = None
            self.btn_before.setText(" عکس قبل")
            self.btn_before.setToolTip("")
            self._set_photo_btn_state(self.btn_before, False)
            self.btn_after.setText(" عکس بعد")
            self.btn_after.setToolTip("")
            self._set_photo_btn_state(self.btn_after, False)
            self._update_all_symmetry_badges()
            self.update_live_bmr()
            self._baseline_state = self._capture_draft_state()
        finally:
            self._setting_fat_programmatically = False
            if ctx:
                ctx.__exit__(None, None, None)
        if clear_draft and binder:
            binder.clear_draft(rotate_id=False)
        if clear_draft:
            self._sync_draft_banner(False)

    # =========================================================================
    # Draft Persistence
    # =========================================================================

    def _capture_draft_state(self) -> dict:
        return {
            "assessment_date_shamsi": self.picker_date.text(),
            "height_cm": self.spin_height.value(),
            "weight_kg": self.spin_weight.value(),
            "body_fat_percentage": self.spin_fat.value(),
            "neck_circ": self.spin_neck.value(),
            "chest_circ": self.spin_chest.value(),
            "abdomen_circ": self.spin_abdomen.value(),
            "waist_circ": self.spin_waist.value(),
            "hip_circ": self.spin_hip.value(),
            "right_shoulder_circ": self.spin_right_shoulder.value(),
            "left_shoulder_circ": self.spin_left_shoulder.value(),
            "right_arm_circ": self.spin_right_arm.value(),
            "left_arm_circ": self.spin_left_arm.value(),
            "right_forearm_circ": self.spin_right_forearm.value(),
            "left_forearm_circ": self.spin_left_forearm.value(),
            "right_thigh_circ": self.spin_right_thigh.value(),
            "left_thigh_circ": self.spin_left_thigh.value(),
            "right_calf_circ": self.spin_right_calf.value(),
            "left_calf_circ": self.spin_left_calf.value(),
            "arm_circ": self.spin_arm.value(),
            "thigh_circ": self.spin_thigh.value(),
            "before_photo_path": self.before_photo_path,
            "after_photo_path": self.after_photo_path,
        }

    def has_unfinished_work(self) -> bool:
        if not hasattr(self, "_baseline_state"):
            return False
        return self._capture_draft_state() != self._baseline_state

    def get_active_draft_id(self) -> str:
        return self._draft_binder.draft_id if hasattr(self, "_draft_binder") else f"assessment_m{self.member_id}"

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
                summary=meta.get("summary", ""),
                time_label=time_label,
            )
        else:
            self.draft_banner.hide_banner()

    def _init_draft_persistence(self):
        from nemov.services.draft_service import DebouncedDraftBinder
        self._baseline_state = self._capture_draft_state()
        self._draft_binder = DebouncedDraftBinder(
            parent=self,
            section="assessment",
            section_title="ارزیابی فیزیکی و سایز",
            get_payload_fn=self._capture_draft_state,
            is_dirty_fn=self.has_unfinished_work,
            get_meta_fn=self._get_draft_meta,
            draft_id=f"assessment_m{self.member_id}",
            debounce_ms=3000,
        )
        self._draft_binder.banner_state_changed.connect(self._sync_draft_banner)
        if hasattr(self, "draft_banner"):
            self.draft_banner.dismiss_clicked.connect(self._draft_binder.dismiss_banner)
        for sp in self._all_measurement_spinboxes():
            sp.valueChanged.connect(self._draft_binder.schedule)
        self.picker_date.date_changed.connect(self._draft_binder.schedule)

    def _get_draft_meta(self) -> dict:
        m_name = ""
        try:
            from nemov.services.member_service import MemberService
            m = MemberService.get_member_by_id(self.member_id)
            if m and getattr(m, "full_name", None):
                m_name = m.full_name
        except Exception:
            pass
        title = f"ارزیابی فیزیکی ({m_name})" if m_name else "ارزیابی فیزیکی و سایز"
        return {
            "title": title,
            "summary": f"تاریخ: {self.picker_date.text()} • وزن: {self.spin_weight.value():.1f}kg",
            "member_id": self.member_id,
            "member_name": m_name,
            "entity_id": self.member_id,
        }

    def restore_draft(self, draft: dict):
        if not isinstance(draft, dict):
            return
        payload = draft.get("payload") or {}
        binder = getattr(self, "_draft_binder", None)
        ctx = binder.suspended() if binder else None
        if ctx:
            ctx.__enter__()
        try:
            if payload.get("assessment_date_shamsi"):
                self.picker_date.setText(payload["assessment_date_shamsi"])
            self.spin_height.setValue(float(payload.get("height_cm") or 0.0))
            self.spin_weight.setValue(float(payload.get("weight_kg") or 0.0))
            self._setting_fat_programmatically = True
            self.spin_fat.setValue(float(payload.get("body_fat_percentage") or 0.0))
            self._setting_fat_programmatically = False
            self.spin_neck.setValue(float(payload.get("neck_circ") or 0.0))
            self.spin_chest.setValue(float(payload.get("chest_circ") or 0.0))
            self.spin_abdomen.setValue(float(payload.get("abdomen_circ") or 0.0))
            self.spin_waist.setValue(float(payload.get("waist_circ") or 0.0))
            self.spin_hip.setValue(float(payload.get("hip_circ") or 0.0))
            self.spin_right_shoulder.setValue(float(payload.get("right_shoulder_circ") or 0.0))
            self.spin_left_shoulder.setValue(float(payload.get("left_shoulder_circ") or 0.0))
            leg_arm = float(payload.get("arm_circ") or 0.0)
            self.spin_right_arm.setValue(float(payload.get("right_arm_circ") or leg_arm))
            self.spin_left_arm.setValue(float(payload.get("left_arm_circ") or leg_arm))
            self.spin_right_forearm.setValue(float(payload.get("right_forearm_circ") or 0.0))
            self.spin_left_forearm.setValue(float(payload.get("left_forearm_circ") or 0.0))
            leg_thigh = float(payload.get("thigh_circ") or 0.0)
            self.spin_right_thigh.setValue(float(payload.get("right_thigh_circ") or leg_thigh))
            self.spin_left_thigh.setValue(float(payload.get("left_thigh_circ") or leg_thigh))
            self.spin_right_calf.setValue(float(payload.get("right_calf_circ") or 0.0))
            self.spin_left_calf.setValue(float(payload.get("left_calf_circ") or 0.0))
            self.before_photo_path = payload.get("before_photo_path")
            self.after_photo_path = payload.get("after_photo_path")
            self._update_all_symmetry_badges()
            self.update_live_bmr()
        finally:
            self._setting_fat_programmatically = False
            if ctx:
                ctx.__exit__(None, None, None)
        if binder:
            binder.set_draft_id(draft.get("draft_id") or binder.draft_id)
            binder.mark_restored(draft.get("updated_at"))
        else:
            self._sync_draft_banner(True)

    # =========================================================================
    # History Table & Actions
    # =========================================================================

    @staticmethod
    def _fmt_pair(right_v, left_v, legacy_v=None) -> str:
        r = right_v if right_v else None
        l = left_v if left_v else None
        if r is not None or l is not None:
            return f"{r or '-'} / {l or '-'}"
        if legacy_v:
            return str(legacy_v)
        return "-"

    def load_history(self):
        from nemov.services.member_service import MemberService
        from nemov.utils.bmr_calculator import calculate_age_from_shamsi, calculate_bmr_tdee

        member = MemberService.get_member_by_id(self.member_id)
        fallback_height = member.height_cm if member else 175.0
        age = calculate_age_from_shamsi(member.birth_date_shamsi if member else None)
        gender = member.gender if member else "male"
        act_level = getattr(member, "activity_level", None) or "moderately_active"

        records = AssessmentService.get_member_assessments(self.member_id)
        self.records_list = records
        self._last_prev_weight = float(records[0].weight_kg) if (records and records[0].weight_kg) else None
        self.update_live_bmr()

        self.table.setRowCount(0)
        self.table.setRowCount(len(records))
        for row, rec in enumerate(records):
            self.table.setRowHidden(row, False)
            rec_height = getattr(rec, "height_cm", None) or fallback_height
            bmr_calc, tdee_calc, _, _, _ = calculate_bmr_tdee(rec_height or 175.0, rec.weight_kg, age, gender, act_level)
            rec_bmr = int(round(getattr(rec, "bmr", None) or bmr_calc))
            rec_tdee = int(round(getattr(rec, "tdee", None) or tdee_calc))
            bmr_tdee_text = f"{rec_bmr:,} / {rec_tdee:,}" if rec_bmr > 0 else "-"

            shoulder_txt = self._fmt_pair(getattr(rec, "right_shoulder_circ", None), getattr(rec, "left_shoulder_circ", None))
            arm_txt = self._fmt_pair(getattr(rec, "right_arm_circ", None), getattr(rec, "left_arm_circ", None), rec.arm_circ)
            forearm_txt = self._fmt_pair(getattr(rec, "right_forearm_circ", None), getattr(rec, "left_forearm_circ", None))
            wh_txt = self._fmt_pair(rec.waist_circ, rec.hip_circ)
            thigh_calf_txt = (
                f"{self._fmt_pair(getattr(rec, 'right_thigh_circ', None), getattr(rec, 'left_thigh_circ', None), rec.thigh_circ)}"
            )

            items = [
                QTableWidgetItem(rec.assessment_date_shamsi),
                QTableWidgetItem(str(rec.height_cm) if getattr(rec, "height_cm", None) else "-"),
                QTableWidgetItem(str(rec.weight_kg)),
                QTableWidgetItem(str(rec.body_fat_percentage or "-")),
                QTableWidgetItem(bmr_tdee_text),
                QTableWidgetItem(str(getattr(rec, "neck_circ", None) or "-")),
                QTableWidgetItem(shoulder_txt),
                QTableWidgetItem(str(rec.chest_circ or "-")),
                QTableWidgetItem(arm_txt),
                QTableWidgetItem(forearm_txt),
                QTableWidgetItem(wh_txt),
                QTableWidgetItem(thigh_calf_txt),
            ]
            for c_idx, itm in enumerate(items):
                itm.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, c_idx, itm)

            photos = [p for p in [rec.before_photo_path, rec.after_photo_path] if p and os.path.exists(p)]
            if photos:
                btn_photos = QPushButton(f" {len(photos)} عکس")
                btn_photos.setObjectName("secondary_button")
                btn_photos.setFixedHeight(28)
                btn_photos.setIcon(_make_camera_icon("#E2E8F0", 12))
                btn_photos.clicked.connect(lambda _c=False, d=rec.assessment_date_shamsi, p=photos: self.view_progress_photos(d, p))
                self.table.setCellWidget(row, 12, btn_photos)
            else:
                it_no = QTableWidgetItem("-")
                it_no.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, 12, it_no)

            act_w = QWidget()
            act_w.setStyleSheet("background: transparent;")
            act_l = QHBoxLayout(act_w)
            act_l.setContentsMargins(4, 2, 4, 2)
            act_l.setAlignment(Qt.AlignmentFlag.AlignCenter)
            act_l.setSpacing(5)

            btn_edit = QPushButton(" ویرایش")
            btn_edit.setFixedSize(74, 28)
            btn_edit.setIcon(_make_edit_icon("#FFFFFF", 12))
            btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_edit.setStyleSheet("""
                QPushButton {
                    background-color: #D97706;
                    color: #FFFFFF;
                    font-weight: bold;
                    border: none;
                    border-radius: 6px;
                    font-size: 11px;
                }
                QPushButton:hover { background-color: #B45309; }
            """)
            btn_edit.clicked.connect(lambda _c=False, r=rec: self.edit_assessment(r))

            btn_del = QPushButton()
            btn_del.setToolTip("حذف ارزیابی")
            btn_del.setFixedSize(30, 28)
            btn_del.setIcon(_make_trash_icon("#FFFFFF", 13))
            btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_del.setStyleSheet("""
                QPushButton {
                    background-color: #DC2626;
                    border: none;
                    border-radius: 6px;
                }
                QPushButton:hover { background-color: #B91C1C; }
            """)
            btn_del.clicked.connect(lambda _c=False, r=rec: self.delete_assessment_confirm(r))

            act_l.addWidget(btn_edit)
            act_l.addWidget(btn_del)
            self.table.setCellWidget(row, 13, act_w)

    def edit_assessment(self, assessment):
        dlg = EditAssessmentDialog(assessment, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.load_history()
            if hasattr(self.parent(), "load_member_info"):
                self.parent().load_member_info()
            QMessageBox.information(self, "موفقیت", "تغییرات ارزیابی با موفقیت ذخیره شد.")

    def delete_assessment_confirm(self, assessment):
        reply = QMessageBox.question(
            self,
            "تایید حذف",
            f"آیا از حذف ارزیابی مورخ {assessment.assessment_date_shamsi} اطمینان دارید؟\n\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        for r, rec in enumerate(getattr(self, "records_list", [])):
            if rec.id == assessment.id and r < self.table.rowCount():
                self.table.hideRow(r)

        def commit_delete(ids):
            for aid in ids:
                try:
                    AssessmentService.delete_assessment(aid)
                except Exception as e:
                    QMessageBox.critical(self, "خطا", f"خطا در حذف ارزیابی: {str(e)}")
            self.load_history()
            if hasattr(self.parent(), "load_member_info"):
                self.parent().load_member_info()

        def undo_delete(_ids):
            self.load_history()

        self.undo_banner.start_countdown(
            item_count=1,
            pending_items=[assessment.id],
            on_commit=commit_delete,
            on_undo=undo_delete,
            item_label=f"ارزیابی مورخ {assessment.assessment_date_shamsi}",
            duration_seconds=5,
        )

    def view_progress_photos(self, date_str: str, photos_list: list):
        from nemov.views.health_record_view import MedicalDocumentViewerDialog
        dlg = MedicalDocumentViewerDialog(f"عکس‌های پیشرفت بدنی ({date_str})", photos_list, parent=self)
        dlg.exec()

    def compare_selected(self):
        selected_rows = self.table.selectionModel().selectedRows()
        if len(selected_rows) != 2:
            QMessageBox.warning(self, "راهنما", "لطفاً دقیقاً دو سطر از جدول تاریخچه را جهت مقایسه انتخاب کنید (با کلید Ctrl).")
            return
        idx1 = selected_rows[0].row()
        idx2 = selected_rows[1].row()
        comp_data = AssessmentService.compare_assessments(self.records_list[idx1].id, self.records_list[idx2].id)
        if comp_data:
            CompareDialog(comp_data, self).exec()

    # =========================================================================
    # Theming (Bound Slot + RuntimeError Guard — zero #RRGGBBAA)
    # =========================================================================

    def _on_theme_changed(self, _theme_key: str):
        try:
            self._apply_theme_styles()
            self._update_all_symmetry_badges()
            self._update_fat_mode_badge()
            self._update_view_toggle_styles()
            if hasattr(self, "anatomy_widget"):
                self.anatomy_widget.apply_theme()
        except RuntimeError:
            pass

    def _update_view_toggle_styles(self):
        try:
            pal = ThemeManager.get_current_palette()
            cur = self.anatomy_widget.current_view if hasattr(self, "anatomy_widget") else "front"
            active_qss = f"""
                QPushButton#assessViewToggleBtn {{
                    background-color: {pal.primary};
                    color: {pal.primary_text};
                    border: none;
                    border-radius: 8px;
                    font-size: 12px;
                    font-weight: bold;
                }}
            """
            idle_qss = f"""
                QPushButton#assessViewToggleBtn {{
                    background-color: {pal.btn_sec_bg};
                    color: {pal.btn_sec_text};
                    border: 1px solid {pal.btn_sec_border};
                    border-radius: 8px;
                    font-size: 12px;
                    font-weight: bold;
                }}
                QPushButton#assessViewToggleBtn:hover {{
                    border-color: {pal.primary};
                    color: {pal.text_primary};
                }}
            """
            self.btn_view_front.setStyleSheet(active_qss if cur == "front" else idle_qss)
            self.btn_view_back.setStyleSheet(active_qss if cur == "back" else idle_qss)
        except RuntimeError:
            pass

    def _apply_theme_styles(self):
        pal = ThemeManager.get_current_palette()
        is_dark = bool(pal.is_dark)

        self.main_scroll.setStyleSheet("QScrollArea#assessmentMainScroll { background: transparent; border: none; }")
        card_qss = f"background-color: {pal.bg_card}; border: 1px solid {pal.border}; border-radius: 12px;"
        self.header_card.setStyleSheet(f"QFrame#assessHeaderCard {{ {card_qss} }}")
        self.card_basic.setStyleSheet(f"QFrame#assessSectionCard {{ {card_qss} }}")
        self.card_torso.setStyleSheet(f"QFrame#assessSectionCard {{ {card_qss} }}")
        self.card_limbs.setStyleSheet(f"QFrame#assessSectionCard {{ {card_qss} }}")
        self.left_panel.setStyleSheet(f"QFrame#assessAnatomyPanel {{ {card_qss} }}")

        self.lbl_header_icon.setPixmap(_make_ruler_icon(pal.primary_hover if is_dark else pal.primary, 20).pixmap(QSize(20, 20)))
        self.lbl_header_title.setStyleSheet(
            f"font-size: 15px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
        )
        for lbl in (self.lbl_sec_basic, self.lbl_sec_torso, self.lbl_sec_limbs):
            lbl.setStyleSheet(
                f"font-size: 13px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
            )
        self.lbl_limbs_hint.setStyleSheet(
            f"font-size: 10.5px; color: {pal.text_muted}; background: transparent; border: none;"
        )
        for lbl in [self.lbl_dt, self.lbl_h, self.lbl_w, self.lbl_f, *self._torso_labels, *self._limb_side_labels]:
            lbl.setStyleSheet(
                f"font-size: 11px; color: {pal.text_secondary}; background: transparent; border: none;"
            )
        for lbl in self._limb_title_labels:
            lbl.setStyleSheet(
                f"font-size: 12px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;"
            )

        for rf in self._limb_row_frames:
            rf.setStyleSheet(f"""
                QFrame#assessLimbRow {{
                    background-color: {pal.bg_surface};
                    border: 1px solid {pal.border_light};
                    border-radius: 9px;
                }}
            """)

        # 5 KPI top accent colors
        kpi_specs = [
            (self.kpi_weight_card, "kpiBlue", "#38BDF8" if is_dark else "#2563EB"),
            (self.kpi_bmi_card, "kpiEmerald", "#34D399" if is_dark else "#059669"),
            (self.kpi_bf_card, "kpiAmber", "#FBBF24" if is_dark else "#D97706"),
            (self.kpi_bmr_card, "kpiPurple", "#A78BFA" if is_dark else "#7C3AED"),
            (self.kpi_whr_card, "kpiTeal", "#2DD4BF" if is_dark else "#0D9488"),
        ]
        for card, name, accent in kpi_specs:
            card.setStyleSheet(f"""
                QFrame#assessKpi_{name} {{
                    background-color: {pal.bg_card};
                    border: 1px solid {pal.border};
                    border-top: 3px solid {accent};
                    border-radius: 10px;
                }}
            """)
            for lbl in card.findChildren(QLabel):
                if lbl.property("kpiTitle"):
                    lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_secondary}; background: transparent; border: none;")
                elif lbl.property("kpiVal"):
                    lbl.setStyleSheet(f"font-size: 15px; font-weight: bold; color: {pal.text_primary}; background: transparent; border: none;")
                elif lbl.property("kpiSub"):
                    lbl.setStyleSheet(f"font-size: 10px; color: {pal.text_muted}; background: transparent; border: none;")
                elif lbl.property("kpiBadge"):
                    lbl.setStyleSheet(
                        f"background-color: {_rgba(accent, 0.16)}; color: {accent}; border: 1px solid {_rgba(accent, 0.45)}; "
                        f"border-radius: 9px; padding: 0 8px; font-size: 10px; font-weight: bold;"
                    )

        # Action buttons
        self.btn_save.setIcon(_make_save_icon("#FFFFFF", 14))
        self.btn_save.setStyleSheet("""
            QPushButton#assessSaveBtn {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
                padding: 0 14px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton#assessSaveBtn:hover { background-color: #047857; }
        """)
        sec_qss = f"""
            QPushButton#assessSecondaryBtn {{
                background-color: {pal.btn_sec_bg};
                color: {pal.btn_sec_text};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 8px;
                padding: 0 12px;
                font-size: 12px;
                font-weight: bold;
            }}
            QPushButton#assessSecondaryBtn:hover {{
                background-color: {pal.btn_sec_hover};
                color: {pal.text_primary};
            }}
        """
        self.btn_reset.setStyleSheet(sec_qss)
        self.btn_reset.setIcon(_make_refresh_icon(pal.btn_sec_text, 13))
        self.btn_compare.setStyleSheet(sec_qss)
        self.btn_compare.setIcon(_make_compare_icon(pal.btn_sec_text, 13))
        self.btn_fat_auto_reset.setIcon(_make_refresh_icon(pal.text_secondary, 11))
        self.btn_fat_auto_reset.setStyleSheet(f"""
            QPushButton {{
                background-color: {pal.btn_sec_bg};
                border: 1px solid {pal.btn_sec_border};
                border-radius: 5px;
                padding: 0px;
            }}
            QPushButton:hover {{ border-color: #10B981; }}
        """)

        hover_bg = _rgba(pal.primary, 0.14)
        pressed_bg = _rgba(pal.primary, 0.22)
        ok_bg = "rgba(16, 185, 129, 0.14)" if pal.is_dark else "rgba(5, 150, 105, 0.12)"
        ok_bd = "#10B981" if pal.is_dark else "#059669"
        photo_qss = f"""
            QPushButton#assessPhotoBtn {{
                background-color: {pal.btn_sec_bg};
                color: {pal.text_primary};
                border: 1px solid {pal.border_light};
                border-radius: 10px;
                font-size: 11px;
                font-weight: 700;
                padding: 6px 10px;
            }}
            QPushButton#assessPhotoBtn:hover {{
                background-color: {hover_bg};
                border: 1px solid {pal.primary};
                color: {pal.text_primary};
            }}
            QPushButton#assessPhotoBtn:pressed {{
                background-color: {pressed_bg};
                border: 1px solid {pal.primary};
            }}
            QPushButton#assessPhotoBtn[hasPhoto="true"] {{
                background-color: {ok_bg};
                border: 1px solid {ok_bd};
                color: {ok_bd};
            }}
        """
        cam_col = pal.text_primary
        self.btn_before.setStyleSheet(photo_qss)
        self.btn_before.setIcon(_make_camera_icon(cam_col, 16))
        self.btn_after.setStyleSheet(photo_qss)
        self.btn_after.setIcon(_make_camera_icon(cam_col, 16))

    def _disconnect_theme_signal(self):
        if getattr(self, "_theme_connected", False):
            try:
                ThemeManager.theme_changed.disconnect(self._on_theme_changed)
            except Exception:
                pass
            self._theme_connected = False

    def closeEvent(self, event):
        self._disconnect_theme_signal()
        super().closeEvent(event)
