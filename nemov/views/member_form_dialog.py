import os
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QLineEdit, QComboBox, QPushButton, QTextEdit, QMessageBox, QDoubleSpinBox,
    QFrame, QStackedWidget, QSizePolicy
)
from PyQt6.QtCore import Qt, QEvent, QRectF, QSize
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
import config
from nemov.views.components.jalali_calendar_widget import JalaliDatePicker
from nemov.views.components.field_validator import (
    MicroWarningLabel, validate_weight, validate_height, validate_phone,
    validate_birthdate_age, validate_tuition_amount
)
from nemov.utils.jalali_date import add_months_shamsi, days_until_expire, format_shamsi, normalize_digits
from nemov.utils.image_utils import (
    get_cached_circular_avatar,
    get_circular_pixmap,
    get_gender_default_avatar,
    normalize_gender_key,
)

_FA_DIGITS_TRANS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
_ENG_DIGITS_TRANS = str.maketrans('۰۱۲۳۴۵۶۷۸۹', '0123456789')


def _make_camera_icon(size: int = 14, color: str = "#FFFFFF") -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(color), 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(1.8, 4.0, size - 3.6, size - 6.8), 2.0, 2.0)
    p.drawRoundedRect(QRectF(size * 0.34, 2.2, size * 0.32, 2.0), 0.9, 0.9)
    p.drawEllipse(QRectF(size * 0.33, size * 0.42, size * 0.34, size * 0.34))
    p.end()
    return QIcon(pm)


def _make_default_avatar_pixmap(
    size: int,
    border_color: str = "#8B0000",
    bg_color: str = "#1E1E1E",
    fg_color: str = "#A1A1AA",
    gender: str = "male",
    is_dark: bool = True,
) -> QPixmap:
    return get_gender_default_avatar(gender=gender, size=size, is_dark=is_dark)


class _RTLComboBox(QComboBox):
    """QComboBox with true RTL right-aligned text and left-aligned dropdown arrow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        le = self.lineEdit()
        if le is not None:
            le.setReadOnly(True)
            le.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            le.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
            le.setCursor(Qt.CursorShape.PointingHandCursor)
            le.installEventFilter(self)
        if self.view() is not None:
            self.view().setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    def addItem(self, text: str, userData=None):
        super().addItem(text, userData)
        idx = self.count() - 1
        if idx >= 0:
            self.setItemData(
                idx,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter,
                Qt.ItemDataRole.TextAlignmentRole,
            )

    def eventFilter(self, watched, event):
        if watched is self.lineEdit() and event.type() == QEvent.Type.MouseButtonRelease:
            if hasattr(event, "button") and event.button() == Qt.MouseButton.LeftButton:
                self.showPopup()
                return True
        return super().eventFilter(watched, event)

    def apply_rtl_theme(self, palette) -> None:
        arrow_path = (config.BASE_DIR / "resources" / "images" / "arrow_down.svg").as_posix()
        input_bg = palette.input_bg if palette else "#1E1E1E"
        input_border = palette.input_border if palette else "#333333"
        focus_border = palette.input_focus_border if palette else "#8B0000"
        text_primary = palette.text_primary if palette else "#FFFFFF"
        btn_sec_bg = palette.btn_sec_bg if palette else "#252525"
        card_bg = palette.bg_card if palette else "#1E1E1E"
        primary = palette.primary if palette else "#8B0000"
        border = palette.border if palette else "#282828"

        self.setStyleSheet(f"""
            QComboBox {{
                background-color: {input_bg};
                color: {text_primary};
                border: 1px solid {input_border};
                border-radius: 6px;
                padding: 4px 10px 4px 28px;
            }}
            QComboBox:focus {{
                border: 1px solid {focus_border};
            }}
            QComboBox QLineEdit {{
                background: transparent;
                color: {text_primary};
                border: none;
                padding: 0px 2px;
                selection-background-color: {primary};
                selection-color: #FFFFFF;
            }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 24px;
                border: none;
                border-right: 1px solid {input_border};
                background-color: {btn_sec_bg};
                border-top-left-radius: 5px;
                border-bottom-left-radius: 5px;
            }}
            QComboBox::down-arrow {{
                image: url({arrow_path});
                width: 12px;
                height: 12px;
            }}
            QComboBox QAbstractItemView {{
                background-color: {card_bg};
                color: {text_primary};
                selection-background-color: {primary};
                selection-color: #FFFFFF;
                padding: 4px;
                border: 1px solid {border};
            }}
        """)


class MemberFormDialog(QDialog):
    def __init__(self, parent=None, member_data=None, draft_data=None):
        super().__init__(parent)
        self.member_data = member_data
        self._draft_data = draft_data
        self.photo_path = None
        self._was_saved = False
        self._explicit_cancel = False
        self._selected_duration_months = 1
        self._syncing_dates = False
        self._active_tab_index = 0

        self.setWindowTitle("ثبت / ویرایش ورزشکار جدید")
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

        from nemov.utils.ui_scaling import compute_responsive_size, get_available_screen_size
        _, avail_h = get_available_screen_size(self)
        self._compact_mode = avail_h < 650
        dlg_w, dlg_h = compute_responsive_size(880, 600, widget=self, min_w=360, min_h=340)
        self.setFixedSize(dlg_w, dlg_h)

        self.init_ui()
        try:
            from nemov.utils.theme_manager import ThemeManager
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    def init_ui(self):
        from nemov.utils.ui_scaling import create_transparent_scroll_area

        outer_layout = QVBoxLayout(self)
        outer_layout.setSpacing(10)
        outer_layout.setContentsMargins(14, 12, 14, 12)

        form_body = QWidget()
        form_body.setObjectName("member_form_body")
        split = QHBoxLayout(form_body)
        split.setContentsMargins(0, 0, 0, 0)
        split.setSpacing(14)

        # =====================================================================
        # Right Fixed Live Profile & KPI Sidebar
        # =====================================================================
        self.sidebar_frame = QFrame()
        self.sidebar_frame.setObjectName("member_form_sidebar")
        self.sidebar_frame.setFixedWidth(250)
        sb_lay = QVBoxLayout(self.sidebar_frame)
        sb_lay.setContentsMargins(14, 14, 14, 14)
        sb_lay.setSpacing(8)

        avatar_wrap = QWidget()
        avatar_wrap.setFixedSize(88, 88)
        avatar_wrap.setStyleSheet("background: transparent;")

        self.lbl_avatar = QLabel(avatar_wrap)
        self.lbl_avatar.setGeometry(3, 0, 82, 82)
        self.lbl_avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_avatar.setStyleSheet("background: transparent; border: none;")
        self.lbl_avatar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lbl_avatar.setToolTip("برای انتخاب یا تغییر تصویر پروفایل کلیک کنید")
        self.lbl_avatar.mousePressEvent = lambda _e: self.choose_photo()

        self.btn_photo = QPushButton(avatar_wrap)
        self.btn_photo.setObjectName("member_form_photo_btn")
        self.btn_photo.setIcon(_make_camera_icon(14))
        self.btn_photo.setIconSize(QSize(14, 14))
        self.btn_photo.setFixedSize(26, 26)
        self.btn_photo.move(3, 58)
        self.btn_photo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_photo.setToolTip("انتخاب یا ثبت تصویر پروفایل ورزشکار")
        self.btn_photo.clicked.connect(self.choose_photo)

        sb_lay.addWidget(avatar_wrap, alignment=Qt.AlignmentFlag.AlignCenter)

        self.lbl_sidebar_name = QLabel("ورزشکار جدید")
        self.lbl_sidebar_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sidebar_name.setWordWrap(True)

        self.lbl_sidebar_phone = QLabel("شماره تماس ثبت نشده")
        self.lbl_sidebar_phone.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.status_pill_frame = QFrame()
        self.status_pill_frame.setFixedHeight(28)
        pill_lay = QHBoxLayout(self.status_pill_frame)
        pill_lay.setContentsMargins(10, 0, 10, 0)
        pill_lay.setSpacing(6)
        self.lbl_status_dot = QLabel()
        self.lbl_status_dot.setFixedSize(8, 8)
        self.lbl_sidebar_status = QLabel("فعال")
        pill_lay.addWidget(self.lbl_status_dot)
        pill_lay.addWidget(self.lbl_sidebar_status)

        sb_lay.addWidget(self.lbl_sidebar_name)
        sb_lay.addWidget(self.lbl_sidebar_phone)
        sb_lay.addWidget(self.status_pill_frame, alignment=Qt.AlignmentFlag.AlignCenter)

        self._sidebar_divider = QFrame()
        self._sidebar_divider.setFixedHeight(1)
        sb_lay.addWidget(self._sidebar_divider)

        self.lbl_kpi_hdr = QLabel("شاخص‌های زنده بدنی")
        self.lbl_kpi_hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sb_lay.addWidget(self.lbl_kpi_hdr)

        self.card_bmi, self.lbl_bmi_title, self.lbl_bmi_value, self.lbl_bmi_sub = self._create_kpi_card(
            "شاخص توده بدنی (BMI)", "-", "قد و وزن را وارد کنید", "#10B981"
        )
        self.card_bmr, self.lbl_bmr_title, self.lbl_bmr_value, self.lbl_bmr_sub = self._create_kpi_card(
            "متابولیسم پایه (BMR)", "-", "کالری در استراحت", "#3B82F6"
        )
        self.card_tdee, self.lbl_tdee_title, self.lbl_tdee_value, self.lbl_tdee_sub = self._create_kpi_card(
            "کالری روزانه (TDEE)", "-", "فعالیت متوسط", "#F59E0B"
        )
        # Backwards-compatible reference for callers checking lbl_bmr_badge
        self.lbl_bmr_badge = self.lbl_bmr_value

        sb_lay.addWidget(self.card_bmi)
        sb_lay.addWidget(self.card_bmr)
        sb_lay.addWidget(self.card_tdee)
        sb_lay.addStretch()

        # =====================================================================
        # Left Main Content Area (2 Segmented Tabs)
        # =====================================================================
        main_col = QVBoxLayout()
        main_col.setContentsMargins(0, 0, 0, 0)
        main_col.setSpacing(10)

        self.tab_bar_frame = QFrame()
        self.tab_bar_frame.setObjectName("member_form_tab_bar")
        tab_lay = QHBoxLayout(self.tab_bar_frame)
        tab_lay.setContentsMargins(4, 4, 4, 4)
        tab_lay.setSpacing(4)

        self.btn_tab_quick = QPushButton("ثبت سریع و عضویت")
        self.btn_tab_quick.setFixedHeight(34)
        self.btn_tab_quick.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_quick.clicked.connect(lambda: self._switch_tab(0))

        self.btn_tab_details = QPushButton("مشخصات بدنی، بیمه و یادداشت")
        self.btn_tab_details.setFixedHeight(34)
        self.btn_tab_details.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tab_details.clicked.connect(lambda: self._switch_tab(1))

        tab_lay.addWidget(self.btn_tab_quick, 1)
        tab_lay.addWidget(self.btn_tab_details, 1)
        main_col.addWidget(self.tab_bar_frame)

        self.tab_stack = QStackedWidget()

        # ---------------------------------------------------------------------
        # Tab 0: Quick Registration & Membership
        # ---------------------------------------------------------------------
        self.page_quick = QWidget()
        q_page_lay = QVBoxLayout(self.page_quick)
        q_page_lay.setContentsMargins(0, 0, 0, 0)
        q_page_lay.setSpacing(10)

        self.card_quick = QFrame()
        self.card_quick.setObjectName("member_form_card_quick")
        q_grid = QGridLayout(self.card_quick)
        q_grid.setContentsMargins(16, 14, 16, 14)
        q_grid.setHorizontalSpacing(12)
        q_grid.setVerticalSpacing(10)
        q_grid.setColumnStretch(1, 1)
        q_grid.setColumnStretch(3, 1)

        self.txt_first_name = QLineEdit()
        self.txt_first_name.setPlaceholderText("نام")
        self.txt_first_name.setFixedHeight(34)
        self.txt_first_name.textChanged.connect(self._update_sidebar_live_info)

        self.txt_last_name = QLineEdit()
        self.txt_last_name.setPlaceholderText("نام خانوادگی")
        self.txt_last_name.setFixedHeight(34)
        self.txt_last_name.textChanged.connect(self._update_sidebar_live_info)

        q_grid.addWidget(self._make_field_label("نام:", required=True), 0, 0)
        q_grid.addWidget(self.txt_first_name, 0, 1)
        q_grid.addWidget(self._make_field_label("نام خانوادگی:", required=True), 0, 2)
        q_grid.addWidget(self.txt_last_name, 0, 3)

        self.txt_phone = QLineEdit()
        self.txt_phone.setPlaceholderText("09123456789")
        self.txt_phone.setMaxLength(11)
        self.txt_phone.setFixedHeight(34)
        self.txt_phone.editingFinished.connect(self._validate_phone_field)
        self.txt_phone.textChanged.connect(self._update_sidebar_live_info)

        v_phone = QVBoxLayout()
        v_phone.setContentsMargins(0, 0, 0, 0)
        v_phone.setSpacing(2)
        v_phone.addWidget(self.txt_phone)
        self.lbl_phone_warn = MicroWarningLabel()
        self.lbl_phone_warn.setVisible(False)
        v_phone.addWidget(self.lbl_phone_warn)

        # Hidden combo_gender kept synchronized for backwards-compatibility
        self.combo_gender = QComboBox()
        self.combo_gender.addItem("آقا", "male")
        self.combo_gender.addItem("خانم", "female")
        self.combo_gender.setVisible(False)
        self.combo_gender.currentIndexChanged.connect(self._on_gender_combo_changed)

        gender_row = QHBoxLayout()
        gender_row.setContentsMargins(0, 0, 0, 0)
        gender_row.setSpacing(6)
        self.btn_gender_male = QPushButton("آقا")
        self.btn_gender_male.setFixedHeight(34)
        self.btn_gender_male.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_gender_male.clicked.connect(lambda: self._set_gender("male"))

        self.btn_gender_female = QPushButton("خانم")
        self.btn_gender_female.setFixedHeight(34)
        self.btn_gender_female.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_gender_female.clicked.connect(lambda: self._set_gender("female"))

        gender_row.addWidget(self.btn_gender_male, 1)
        gender_row.addWidget(self.btn_gender_female, 1)

        q_grid.addWidget(self._make_field_label("تلفن همراه:", required=True), 1, 0, Qt.AlignmentFlag.AlignTop)
        q_grid.addLayout(v_phone, 1, 1)
        q_grid.addWidget(self._make_field_label("جنسیت:"), 1, 2)
        q_grid.addLayout(gender_row, 1, 3)

        self._quick_divider = QFrame()
        self._quick_divider.setFixedHeight(1)
        q_grid.addWidget(self._quick_divider, 2, 0, 1, 4)

        self.combo_membership = _RTLComboBox()
        self.combo_membership.addItem("\u200f۸ جلسه در ماه", "8_sessions")
        self.combo_membership.addItem("\u200f۱۲ جلسه در ماه", "12_sessions")
        self.combo_membership.addItem("\u200f۱۶ جلسه در ماه", "16_sessions")
        self.combo_membership.addItem("\u200f۲۰ جلسه در ماه", "20_sessions")
        self.combo_membership.addItem("همه روزه", "daily_access")
        self.combo_membership.setFixedHeight(34)
        self.combo_membership.currentIndexChanged.connect(self.on_membership_type_changed)

        dur_row = QHBoxLayout()
        dur_row.setContentsMargins(0, 0, 0, 0)
        dur_row.setSpacing(6)
        self.btn_dur_1m = QPushButton("\u200f۱ ماهه")
        self.btn_dur_3m = QPushButton("\u200f۳ ماهه")
        self.btn_dur_6m = QPushButton("\u200f۶ ماهه")
        self._duration_buttons = {1: self.btn_dur_1m, 3: self.btn_dur_3m, 6: self.btn_dur_6m}
        for months, btn in self._duration_buttons.items():
            btn.setFixedHeight(30)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, m_val=months: self._select_duration_months(m_val))
            dur_row.addWidget(btn, 1)

        q_grid.addWidget(self._make_field_label("نوع عضویت:"), 3, 0)
        q_grid.addWidget(self.combo_membership, 3, 1)
        q_grid.addWidget(self._make_field_label("مدت سریع:"), 3, 2)
        q_grid.addLayout(dur_row, 3, 3)

        self.picker_start = JalaliDatePicker(default_today=True)
        self.picker_start.setFixedHeight(36)
        self.picker_start.line_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picker_start.date_changed.connect(self.recalculate_expiry)

        self.picker_expire = JalaliDatePicker(default_today=False)
        self.picker_expire.setFixedHeight(36)
        self.picker_expire.line_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picker_expire.date_changed.connect(self._on_expire_date_changed)

        q_grid.addWidget(self._make_field_label("تاریخ شروع:"), 4, 0)
        q_grid.addWidget(self.picker_start, 4, 1)
        q_grid.addWidget(self._make_field_label("تاریخ انقضا:"), 4, 2)
        q_grid.addWidget(self.picker_expire, 4, 3)

        self.txt_tuition_fee = QLineEdit()
        self.txt_tuition_fee.setPlaceholderText("مثلاً 1,500,000")
        self.txt_tuition_fee.setFixedHeight(34)
        self.txt_tuition_fee.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.txt_tuition_fee.textChanged.connect(self.format_tuition_input)
        self.txt_tuition_fee.editingFinished.connect(self._validate_tuition_field)

        self.lbl_tuition_unit = QLabel("تومان")
        self.lbl_tuition_unit.setFixedHeight(34)
        self.lbl_tuition_unit.setAlignment(Qt.AlignmentFlag.AlignCenter)

        fee_row = QHBoxLayout()
        fee_row.setContentsMargins(0, 0, 0, 0)
        fee_row.setSpacing(6)
        fee_row.addWidget(self.txt_tuition_fee, 1)
        fee_row.addWidget(self.lbl_tuition_unit)

        v_fee = QVBoxLayout()
        v_fee.setContentsMargins(0, 0, 0, 0)
        v_fee.setSpacing(2)
        v_fee.addLayout(fee_row)
        self.lbl_tuition_warn = MicroWarningLabel()
        self.lbl_tuition_warn.setVisible(False)
        v_fee.addWidget(self.lbl_tuition_warn)

        self.combo_status = _RTLComboBox()
        self.combo_status.addItem("🟢 فعال", "active")
        self.combo_status.addItem("🔴 منقضی", "expired")
        self.combo_status.addItem("⚪ آرشیو شده", "archived")
        self.combo_status.setFixedHeight(34)
        self.combo_status.currentIndexChanged.connect(self._update_sidebar_live_info)

        q_grid.addWidget(self._make_field_label("مبلغ شهریه:"), 5, 0, Qt.AlignmentFlag.AlignTop)
        q_grid.addLayout(v_fee, 5, 1)
        q_grid.addWidget(self._make_field_label("وضعیت پرونده:"), 5, 2)
        q_grid.addWidget(self.combo_status, 5, 3)

        q_page_lay.addWidget(self.card_quick)

        self.lbl_tab_hint = QLabel(
            "نکته: قد ورزشکار، وزن ورزشکار، تاریخ تولد، بیمه ورزشی و یادداشت مربی در تب دوم قابل تکمیل هستند (اختیاری)."
        )
        self.lbl_tab_hint.setWordWrap(True)
        q_page_lay.addWidget(self.lbl_tab_hint)
        q_page_lay.addStretch()

        # ---------------------------------------------------------------------
        # Tab 1: Physical Stats, Insurance & Notes
        # ---------------------------------------------------------------------
        self.page_details = QWidget()
        d_page_lay = QVBoxLayout(self.page_details)
        d_page_lay.setContentsMargins(0, 0, 0, 0)
        d_page_lay.setSpacing(10)

        self.card_physical = QFrame()
        self.card_physical.setObjectName("member_form_card_physical")
        p_lay = QVBoxLayout(self.card_physical)
        p_lay.setContentsMargins(16, 12, 16, 12)
        p_lay.setSpacing(8)

        self.lbl_phys_header = QLabel("مشخصات بدنی و سطح فعالیت")
        p_lay.addWidget(self.lbl_phys_header)

        hw_grid = QGridLayout()
        hw_grid.setHorizontalSpacing(10)
        hw_grid.setVerticalSpacing(8)
        hw_grid.setColumnStretch(1, 1)
        hw_grid.setColumnStretch(3, 1)

        self.spin_height = QDoubleSpinBox()
        self.spin_height.setRange(0.0, 300.0)
        self.spin_height.setSpecialValueText("")
        self.spin_height.setValue(0.0)
        self.spin_height.setDecimals(0)
        self.spin_height.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin_height.setFixedHeight(34)
        self.spin_height.editingFinished.connect(self._validate_hw_fields)
        self.spin_height.valueChanged.connect(self.update_bmr_display)

        self.spin_weight = QDoubleSpinBox()
        self.spin_weight.setRange(0.0, 300.0)
        self.spin_weight.setSpecialValueText("")
        self.spin_weight.setValue(0.0)
        self.spin_weight.setDecimals(1)
        self.spin_weight.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin_weight.setFixedHeight(34)
        self.spin_weight.editingFinished.connect(self._validate_hw_fields)
        self.spin_weight.valueChanged.connect(self.update_bmr_display)

        self.lbl_hw_warn = MicroWarningLabel()
        self.lbl_hw_warn.setVisible(False)

        from nemov.utils.bmr_calculator import PAL_LEVELS
        self.combo_activity = _RTLComboBox()
        for idx_i, (act_key, act_info) in enumerate(PAL_LEVELS.items()):
            self.combo_activity.addItem(act_info["combo_text"], act_key)
            self.combo_activity.setItemData(
                idx_i,
                f"{act_info['title']} — {act_info['desc']}",
                Qt.ItemDataRole.ToolTipRole,
            )
        idx_default_act = self.combo_activity.findData("moderately_active")
        if idx_default_act >= 0:
            self.combo_activity.setCurrentIndex(idx_default_act)
        self.combo_activity.setFixedHeight(34)
        self.combo_activity.currentIndexChanged.connect(self.update_bmr_display)

        hw_grid.addWidget(self._make_field_label("قد ورزشکار (cm):"), 0, 0)
        hw_grid.addWidget(self.spin_height, 0, 1)
        hw_grid.addWidget(self._make_field_label("وزن ورزشکار (kg):"), 0, 2)
        hw_grid.addWidget(self.spin_weight, 0, 3)
        hw_grid.addWidget(self.lbl_hw_warn, 1, 0, 1, 4)
        hw_grid.addWidget(self._make_field_label("سطح فعالیت:"), 2, 0)
        hw_grid.addWidget(self.combo_activity, 2, 1, 1, 3)
        p_lay.addLayout(hw_grid)
        d_page_lay.addWidget(self.card_physical)

        self.card_supplemental = QFrame()
        self.card_supplemental.setObjectName("member_form_card_supplemental")
        s_lay = QVBoxLayout(self.card_supplemental)
        s_lay.setContentsMargins(16, 12, 16, 12)
        s_lay.setSpacing(8)

        self.lbl_sup_header = QLabel("اطلاعات تکمیلی و یادداشت‌های مربی")
        s_lay.addWidget(self.lbl_sup_header)

        sup_grid = QGridLayout()
        sup_grid.setHorizontalSpacing(10)
        sup_grid.setVerticalSpacing(8)
        sup_grid.setColumnStretch(1, 1)
        sup_grid.setColumnStretch(3, 1)

        self.picker_birth = JalaliDatePicker(default_today=False)
        self.picker_birth.setFixedHeight(36)
        self.picker_birth.line_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picker_birth.date_changed.connect(self._validate_birth_field)
        self.picker_birth.date_changed.connect(self.update_bmr_display)

        v_birth = QVBoxLayout()
        v_birth.setContentsMargins(0, 0, 0, 0)
        v_birth.setSpacing(2)
        v_birth.addWidget(self.picker_birth)
        self.lbl_birth_warn = MicroWarningLabel()
        self.lbl_birth_warn.setVisible(False)
        v_birth.addWidget(self.lbl_birth_warn)

        self.picker_insurance = JalaliDatePicker(default_today=False)
        self.picker_insurance.setFixedHeight(36)
        self.picker_insurance.line_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.picker_reg = JalaliDatePicker(default_today=True)
        self.picker_reg.setFixedHeight(36)
        self.picker_reg.line_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.txt_job = QLineEdit()
        self.txt_job.setPlaceholderText("شغل / حرفه")
        self.txt_job.setFixedHeight(34)

        sup_grid.addWidget(self._make_field_label("تاریخ تولد:"), 0, 0, Qt.AlignmentFlag.AlignTop)
        sup_grid.addLayout(v_birth, 0, 1)
        sup_grid.addWidget(self._make_field_label("بیمه ورزشی:"), 0, 2)
        sup_grid.addWidget(self.picker_insurance, 0, 3)

        sup_grid.addWidget(self._make_field_label("تاریخ ثبت‌نام:"), 1, 0)
        sup_grid.addWidget(self.picker_reg, 1, 1)
        sup_grid.addWidget(self._make_field_label("شغل / حرفه:"), 1, 2)
        sup_grid.addWidget(self.txt_job, 1, 3)
        s_lay.addLayout(sup_grid)

        s_lay.addWidget(self._make_field_label("یادداشت‌های مربی:"))
        self.txt_notes = QTextEdit()
        self.txt_notes.setAcceptRichText(False)
        self.txt_notes.setPlaceholderText("توضیحات، هدف تمرینی یا نکات پزشکی")
        self.txt_notes.setFixedHeight(72)
        s_lay.addWidget(self.txt_notes)

        d_page_lay.addWidget(self.card_supplemental)
        d_page_lay.addStretch()

        self.tab_stack.addWidget(self.page_quick)
        self.tab_stack.addWidget(self.page_details)
        main_col.addWidget(self.tab_stack, 1)

        split.addWidget(self.sidebar_frame)
        split.addLayout(main_col, 1)

        scroll_area = create_transparent_scroll_area(form_body, "member_form")
        outer_layout.addWidget(scroll_area, 1)

        # Sticky Footer Action Buttons
        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        self.btn_save = QPushButton("ذخیره اطلاعات ورزشکار")
        self.btn_save.setFixedHeight(40)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.clicked.connect(self.save)

        self.btn_cancel = QPushButton("انصراف")
        self.btn_cancel.setObjectName("secondary_button")
        self.btn_cancel.setFixedHeight(40)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self._on_explicit_cancel)

        btn_box.addWidget(self.btn_save, 2)
        btn_box.addWidget(self.btn_cancel, 1)
        outer_layout.addLayout(btn_box)

        if self.member_data:
            self.load_member_data()
        else:
            self.recalculate_expiry()

        self._apply_theme_style()
        self._refresh_avatar_preview()
        self.update_bmr_display()
        self._update_sidebar_live_info()
        self._init_draft_persistence()

    def _make_field_label(self, text: str, required: bool = False) -> QLabel:
        lbl = QLabel()
        lbl.setProperty("field_label", True)
        if required:
            lbl.setText(f"{text} <span style='color:#EF4444;'>*</span>")
        else:
            lbl.setText(text)
        return lbl

    def _create_kpi_card(self, title: str, value: str, sub: str, accent: str):
        card = QFrame()
        card.setProperty("kpi_accent", accent)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(8, 7, 8, 7)
        lay.setSpacing(2)

        lbl_title = QLabel(title)
        lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_val = QLabel(value)
        lbl_val.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_sub = QLabel(sub)
        lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_sub.setWordWrap(True)

        lay.addWidget(lbl_title)
        lay.addWidget(lbl_val)
        lay.addWidget(lbl_sub)
        return card, lbl_title, lbl_val, lbl_sub

    def _get_palette(self):
        try:
            from nemov.utils.theme_manager import ThemeManager
            return ThemeManager.get_current_palette()
        except Exception:
            return None

    def _switch_tab(self, index: int) -> None:
        self._active_tab_index = 1 if index == 1 else 0
        self.tab_stack.setCurrentIndex(self._active_tab_index)
        self._update_tab_buttons_style()

    def _set_gender(self, gender_key: str) -> None:
        idx = self.combo_gender.findData(gender_key)
        if idx >= 0 and self.combo_gender.currentIndex() != idx:
            self.combo_gender.setCurrentIndex(idx)
        self._sync_gender_buttons_from_combo()

    def _on_gender_combo_changed(self) -> None:
        self._sync_gender_buttons_from_combo()
        self._refresh_avatar_preview()
        self.update_bmr_display()

    def _sync_gender_buttons_from_combo(self) -> None:
        palette = self._get_palette()
        primary = palette.primary if palette else "#8B0000"
        primary_hover = palette.primary_hover if palette else "#A91D22"
        primary_text = palette.primary_text if palette else "#FFFFFF"
        sec_bg = palette.btn_sec_bg if palette else "#252525"
        sec_text = palette.btn_sec_text if palette else "#CCCCCC"
        sec_border = palette.btn_sec_border if palette else "#333333"
        sec_hover = palette.btn_sec_hover if palette else "#303030"

        curr_gender = self.combo_gender.currentData() or "male"
        active_css = f"""
            QPushButton {{
                background-color: {primary};
                color: {primary_text};
                border: 1px solid {primary_hover};
                border-radius: 7px;
                font-weight: bold;
                font-size: 12px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{ background-color: {primary_hover}; }}
        """
        inactive_css = f"""
            QPushButton {{
                background-color: {sec_bg};
                color: {sec_text};
                border: 1px solid {sec_border};
                border-radius: 7px;
                font-size: 12px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{ background-color: {sec_hover}; }}
        """
        self.btn_gender_male.setStyleSheet(active_css if curr_gender == "male" else inactive_css)
        self.btn_gender_female.setStyleSheet(active_css if curr_gender == "female" else inactive_css)

    def _select_duration_months(self, months: int) -> None:
        self._selected_duration_months = months
        self._update_duration_pills_style()
        start_date = self.picker_start.text().strip()
        if start_date:
            expire_date = add_months_shamsi(start_date, months)
            if expire_date:
                self._syncing_dates = True
                try:
                    self.picker_expire.setText(expire_date)
                finally:
                    self._syncing_dates = False
        self.auto_update_status()
        self._update_sidebar_live_info()
        if hasattr(self, "_draft_binder"):
            self._draft_binder.schedule()

    def _sync_duration_pills_from_dates(self) -> None:
        start_date = format_shamsi(self.picker_start.text().strip())
        exp_date = format_shamsi(self.picker_expire.text().strip())
        matched = None
        if start_date and exp_date:
            for months in (1, 3, 6):
                candidate = format_shamsi(add_months_shamsi(start_date, months))
                if candidate and candidate == exp_date:
                    matched = months
                    break
        self._selected_duration_months = matched
        self._update_duration_pills_style()

    def _update_duration_pills_style(self) -> None:
        palette = self._get_palette()
        primary = palette.primary if palette else "#8B0000"
        primary_hover = palette.primary_hover if palette else "#A91D22"
        primary_text = palette.primary_text if palette else "#FFFFFF"
        sec_bg = palette.btn_sec_bg if palette else "#252525"
        sec_text = palette.btn_sec_text if palette else "#CCCCCC"
        sec_border = palette.btn_sec_border if palette else "#333333"
        from nemov.utils.theme_manager import ThemeManager
        b_bg, b_fg, b_bd, _b_hv = ThemeManager.get_tone_colors("blue", palette)

        # Harmonize primary contrast if palette primary is bright (e.g. magenta_force / bronze_titan)
        from PyQt6.QtGui import QColor as _QColor
        _c_pri = _QColor(primary)
        def _lum(c):
            return 0.2126 * (c.redF() / 12.92 if c.redF() <= 0.03928 else ((c.redF() + 0.055) / 1.055) ** 2.4) + \
                   0.7152 * (c.greenF() / 12.92 if c.greenF() <= 0.03928 else ((c.greenF() + 0.055) / 1.055) ** 2.4) + \
                   0.0722 * (c.blueF() / 12.92 if c.blueF() <= 0.03928 else ((c.blueF() + 0.055) / 1.055) ** 2.4)
        _bg_l = _lum(_c_pri)
        _dark_l = _lum(_QColor("#0F172A"))
        if ((max(_bg_l, _dark_l) + 0.05) / (min(_bg_l, _dark_l) + 0.05)) >= (1.05 / (_bg_l + 0.05)):
            primary_text = "#0F172A"
            p_hov = _c_pri.lighter(108).name()
        else:
            primary_text = "#FFFFFF"
            p_hov = _c_pri.lighter(106).name()
        p_bot = _c_pri.darker(114).name()

        active_css = f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {primary}, stop:1 {p_bot});
                color: {primary_text};
                border: 1px solid {primary_hover};
                border-radius: 14px;
                font-size: 11px;
                font-weight: bold;
                padding: 2px 8px;
            }}
            QPushButton:hover {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {p_hov}, stop:1 {primary});
            }}
        """
        inactive_css = f"""
            QPushButton {{
                background-color: {sec_bg};
                color: {sec_text};
                border: 1px solid {sec_border};
                border-radius: 14px;
                font-size: 11px;
                padding: 2px 8px;
            }}
            QPushButton:hover {{
                background-color: {b_bg};
                color: {b_fg};
                border-color: {b_bd};
            }}
        """
        for months, btn in self._duration_buttons.items():
            is_sel = (self._selected_duration_months == months)
            btn.setProperty("selected_duration", is_sel)
            btn.setStyleSheet(active_css if is_sel else inactive_css)

    def _update_tab_buttons_style(self) -> None:
        palette = self._get_palette()
        primary = palette.primary if palette else "#8B0000"
        primary_hover = palette.primary_hover if palette else "#A91D22"
        primary_text = palette.primary_text if palette else "#FFFFFF"
        muted_text = palette.text_secondary if palette else "#A1A1AA"
        hover_bg = palette.btn_sec_hover if palette else "#27272A"

        active_css = f"""
            QPushButton {{
                background-color: {primary};
                color: {primary_text};
                border: none;
                border-radius: 7px;
                font-weight: bold;
                font-size: 12px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{ background-color: {primary_hover}; }}
        """
        inactive_css = f"""
            QPushButton {{
                background-color: transparent;
                color: {muted_text};
                border: none;
                border-radius: 7px;
                font-size: 12px;
                padding: 4px 10px;
            }}
            QPushButton:hover {{ background-color: {hover_bg}; }}
        """
        self.btn_tab_quick.setStyleSheet(active_css if self._active_tab_index == 0 else inactive_css)
        self.btn_tab_details.setStyleSheet(active_css if self._active_tab_index == 1 else inactive_css)

    def _refresh_avatar_preview(self) -> None:
        palette = self._get_palette()
        primary = palette.primary if palette else "#8B0000"
        is_dark = bool(getattr(palette, "is_dark", True)) if palette else True
        curr_gender = normalize_gender_key(self.combo_gender.currentData() or "male")

        circ_pix = None
        if self.photo_path:
            _, circ_pix = get_cached_circular_avatar(
                self.photo_path, size=82, border_color=primary, border_width=3
            )
        if circ_pix is not None and not circ_pix.isNull():
            self.lbl_avatar.setPixmap(circ_pix)
            self.lbl_avatar.setProperty("default_avatar_gender", "")
        else:
            self.lbl_avatar.setPixmap(get_gender_default_avatar(gender=curr_gender, size=82, is_dark=is_dark))
            self.lbl_avatar.setProperty("default_avatar_gender", curr_gender)

    def _update_sidebar_live_info(self) -> None:
        first_n = self.txt_first_name.text().strip()
        last_n = self.txt_last_name.text().strip()
        full_n = f"{first_n} {last_n}".strip()
        self.lbl_sidebar_name.setText(full_n if full_n else "ورزشکار جدید")

        phone_val = self.txt_phone.text().strip()
        self.lbl_sidebar_phone.setText(phone_val if phone_val else "شماره تماس ثبت نشده")

        status_val = self.combo_status.currentData() or "active"
        exp_str = self.picker_expire.text().strip()
        days_left = days_until_expire(exp_str) if exp_str else -999

        if status_val == "archived":
            dot_col, text_col, bg_rgba, border_rgba = "#9CA3AF", "#9CA3AF", "rgba(156,163,175,0.14)", "rgba(156,163,175,0.35)"
            pill_txt = "آرشیو شده"
        elif status_val == "expired" or not exp_str or days_left < 0:
            dot_col, text_col, bg_rgba, border_rgba = "#EF4444", "#F87171", "rgba(239,68,68,0.14)", "rgba(239,68,68,0.40)"
            pill_txt = "منقضی شده"
        elif exp_str and 0 <= days_left <= 5:
            fa_days = str(days_left).translate(_FA_DIGITS_TRANS)
            dot_col, text_col, bg_rgba, border_rgba = "#F59E0B", "#FBBF24", "rgba(245,158,11,0.14)", "rgba(245,158,11,0.40)"
            pill_txt = f"در آستانه انقضا ({fa_days} روز)"
        elif exp_str and days_left > 5:
            fa_days = str(days_left).translate(_FA_DIGITS_TRANS)
            dot_col, text_col, bg_rgba, border_rgba = "#10B981", "#34D399", "rgba(16,185,129,0.14)", "rgba(16,185,129,0.40)"
            pill_txt = f"فعال ({fa_days} روز باقی‌مانده)"
        else:
            dot_col, text_col, bg_rgba, border_rgba = "#10B981", "#34D399", "rgba(16,185,129,0.14)", "rgba(16,185,129,0.40)"
            pill_txt = "فعال"

        palette = self._get_palette()
        if palette and not palette.is_dark:
            if status_val == "archived":
                text_col = "#475569"
            elif status_val == "expired" or not exp_str or days_left < 0:
                text_col = "#DC2626"
            elif exp_str and 0 <= days_left <= 5:
                text_col = "#B45309"
            else:
                text_col = "#047857"

        self.lbl_sidebar_status.setText(pill_txt)
        self.lbl_status_dot.setStyleSheet(f"background-color: {dot_col}; border-radius: 4px; border: none;")
        self.lbl_sidebar_status.setStyleSheet(
            f"color: {text_col}; font-size: 11px; font-weight: bold; background: transparent; border: none;"
        )
        self.status_pill_frame.setStyleSheet(f"""
            QFrame {{
                background-color: {bg_rgba};
                border: 1px solid {border_rgba};
                border-radius: 14px;
            }}
        """)

    def _apply_theme_style(self) -> None:
        palette = self._get_palette()
        bg_surface = palette.bg_surface if palette else "#18181B"
        bg_card = palette.bg_card if palette else "#1E1E1E"
        border = palette.border if palette else "#2E2E34"
        border_light = palette.border_light if palette else "#3D3D42"
        text_primary = palette.text_primary if palette else "#FFFFFF"
        text_secondary = palette.text_secondary if palette else "#D4D4D8"
        text_muted = palette.text_muted if palette else "#9CA3AF"
        primary = palette.primary if palette else "#8B0000"
        primary_hover = palette.primary_hover if palette else "#A91D22"
        primary_text = palette.primary_text if palette else "#FFFFFF"
        btn_sec_bg = palette.btn_sec_bg if palette else "#252525"
        btn_sec_text = palette.btn_sec_text if palette else "#E0E0E0"
        btn_sec_border = palette.btn_sec_border if palette else "#3D3D42"
        is_dark = palette.is_dark if palette else True

        def _card_css(obj_name: str) -> str:
            return f"""
                QFrame#{obj_name} {{
                    background-color: {bg_surface};
                    border: 1px solid {border};
                    border-radius: 10px;
                }}
            """
        self.sidebar_frame.setStyleSheet(_card_css("member_form_sidebar"))
        self.tab_bar_frame.setStyleSheet(_card_css("member_form_tab_bar"))
        self.card_quick.setStyleSheet(_card_css("member_form_card_quick"))
        self.card_physical.setStyleSheet(_card_css("member_form_card_physical"))
        self.card_supplemental.setStyleSheet(_card_css("member_form_card_supplemental"))
        self.lbl_avatar.setStyleSheet("background: transparent; border: none;")

        self._sidebar_divider.setStyleSheet(f"background-color: {border}; border: none;")
        self._quick_divider.setStyleSheet(f"background-color: {border}; border: none;")

        self.lbl_sidebar_name.setStyleSheet(
            f"color: {text_primary}; font-size: 15px; font-weight: bold; background: transparent; border: none;"
        )
        self.lbl_sidebar_phone.setStyleSheet(
            f"color: {text_muted}; font-size: 12px; background: transparent; border: none;"
        )
        self.lbl_kpi_hdr.setStyleSheet(
            f"color: {text_secondary}; font-size: 11px; font-weight: bold; background: transparent; border: none;"
        )

        self.btn_photo.setStyleSheet(f"""
            QPushButton {{
                background-color: {primary};
                border: 2px solid {bg_surface};
                border-radius: 13px;
                padding: 0px;
            }}
            QPushButton:hover {{ background-color: {primary_hover}; }}
        """)

        phys_hdr_col = "#93C5FD" if is_dark else "#1D4ED8"
        self.lbl_phys_header.setStyleSheet(
            f"color: {phys_hdr_col}; font-size: 12px; font-weight: bold; background: transparent; border: none;"
        )
        self.lbl_sup_header.setStyleSheet(
            f"color: {text_secondary}; font-size: 12px; font-weight: bold; background: transparent; border: none;"
        )

        for lbl in self.findChildren(QLabel):
            if lbl.property("field_label"):
                lbl.setStyleSheet(
                    f"color: {text_secondary}; font-size: 12px; font-weight: bold; background: transparent; border: none;"
                )

        self.lbl_tuition_unit.setStyleSheet(f"""
            background-color: {btn_sec_bg};
            color: {btn_sec_text};
            border: 1px solid {btn_sec_border};
            border-radius: 6px;
            padding: 4px 10px;
            font-size: 11px;
            font-weight: bold;
        """)

        hint_bg = "rgba(59, 130, 246, 0.12)" if is_dark else "rgba(37, 99, 235, 0.08)"
        hint_fg = "#93C5FD" if is_dark else "#1E40AF"
        hint_bd = "rgba(59, 130, 246, 0.30)" if is_dark else "rgba(37, 99, 235, 0.25)"
        self.lbl_tab_hint.setStyleSheet(f"""
            background-color: {hint_bg};
            color: {hint_fg};
            border: 1px solid {hint_bd};
            border-radius: 8px;
            padding: 8px 12px;
            font-size: 11px;
        """)

        for card, l_title, l_val, l_sub in (
            (self.card_bmi, self.lbl_bmi_title, self.lbl_bmi_value, self.lbl_bmi_sub),
            (self.card_bmr, self.lbl_bmr_title, self.lbl_bmr_value, self.lbl_bmr_sub),
            (self.card_tdee, self.lbl_tdee_title, self.lbl_tdee_value, self.lbl_tdee_sub),
        ):
            accent = card.property("kpi_accent") or primary
            card.setStyleSheet(f"""
                QFrame {{
                    background-color: {bg_card};
                    border: 1px solid {border_light};
                    border-top: 3px solid {accent};
                    border-radius: 8px;
                }}
            """)
            l_title.setStyleSheet(
                f"color: {text_muted}; font-size: 10px; font-weight: bold; border: none; background: transparent;"
            )
            l_val.setStyleSheet(
                f"color: {text_primary}; font-size: 14px; font-weight: bold; border: none; background: transparent;"
            )
            l_sub.setStyleSheet(
                f"color: {accent}; font-size: 10px; font-weight: bold; border: none; background: transparent;"
            )

        self.btn_save.setStyleSheet(f"""
            QPushButton {{
                background-color: {primary};
                color: {primary_text};
                border: 1px solid {primary_hover};
                border-radius: 8px;
                font-size: 13px;
                font-weight: bold;
                padding: 6px 18px;
            }}
            QPushButton:hover {{ background-color: {primary_hover}; }}
        """)

        for cmb in (self.combo_membership, self.combo_status, self.combo_activity):
            cmb.apply_rtl_theme(palette)

        self._update_tab_buttons_style()
        self._sync_gender_buttons_from_combo()
        self._update_duration_pills_style()
        self._refresh_avatar_preview()
        self._update_sidebar_live_info()

    def _on_theme_changed(self, _theme_key: str) -> None:
        try:
            self._apply_theme_style()
            self.update_bmr_display()
        except RuntimeError:
            pass

    def _validate_phone_field(self):
        err = validate_phone(self.txt_phone.text())
        self.lbl_phone_warn.show_warning(err)
        return err is None

    def _validate_birth_field(self):
        err = validate_birthdate_age(self.picker_birth.text())
        self.lbl_birth_warn.show_warning(err)
        return err is None

    def _validate_hw_fields(self):
        err_w = validate_weight(self.spin_weight.value())
        err_h = validate_height(self.spin_height.value())
        err = err_w or err_h
        self.lbl_hw_warn.show_warning(err)
        return err is None

    def _validate_tuition_field(self):
        err = validate_tuition_amount(self.txt_tuition_fee.text())
        self.lbl_tuition_warn.show_warning(err)
        return err is None

    def choose_photo(self):
        from nemov.utils.image_source_chooser import get_image_file_path
        filepath = get_image_file_path(
            self,
            dialog_title="انتخاب یا ثبت تصویر پروفایل ورزشکار",
            file_filter="فایل‌های تصویری (*.png *.jpg *.jpeg *.bmp *.webp)",
            is_square_default=True
        )
        if filepath:
            self.photo_path = filepath
            self.btn_photo.setToolTip(f"تصویر انتخاب‌شده: {os.path.basename(filepath)}")
            self._refresh_avatar_preview()
            if hasattr(self, "_draft_binder"):
                self._draft_binder.schedule()

    def update_bmr_display(self):
        from nemov.utils.bmr_calculator import calculate_bmr_tdee, calculate_age_from_shamsi, PAL_LEVELS

        h = self.spin_height.value()
        w = self.spin_weight.value()
        act_level = self.combo_activity.currentData() or "moderately_active"
        if act_level in PAL_LEVELS:
            p_info = PAL_LEVELS[act_level]
            self.combo_activity.setToolTip(f"{p_info['title']} — {p_info['desc']}")

        palette = self._get_palette()
        text_muted = palette.text_muted if palette else "#9CA3AF"
        is_dark = palette.is_dark if palette else True

        if h > 0 and w > 0:
            bmi = w / ((h / 100.0) ** 2)
            if bmi < 18.5:
                bmi_cat, bmi_col = "کمبود وزن", "#38BDF8" if is_dark else "#0284C7"
            elif bmi < 25.0:
                bmi_cat, bmi_col = "وزن نرمال", "#10B981" if is_dark else "#047857"
            elif bmi < 30.0:
                bmi_cat, bmi_col = "اضافه وزن", "#F59E0B" if is_dark else "#B45309"
            else:
                bmi_cat, bmi_col = "چاقی", "#EF4444" if is_dark else "#DC2626"

            self.lbl_bmi_value.setText(f"{bmi:.1f}")
            self.lbl_bmi_sub.setText(bmi_cat)
            self.card_bmi.setProperty("kpi_accent", bmi_col)

            age = calculate_age_from_shamsi(self.picker_birth.text().strip())
            gender = self.combo_gender.currentData() or "male"
            bmr, tdee, _pal, act_title, color = calculate_bmr_tdee(h, w, age, gender, act_level)
            if bmr > 0:
                self.lbl_bmr_value.setText(f"{bmr:,} kcal")
                self.lbl_bmr_sub.setText("کالری در استراحت")
                self.lbl_tdee_value.setText(f"{tdee:,} kcal")
                self.lbl_tdee_sub.setText(act_title)
                self.card_tdee.setProperty("kpi_accent", color)
            else:
                self.lbl_bmr_value.setText("-")
                self.lbl_bmr_sub.setText("کالری در استراحت")
                self.lbl_tdee_value.setText("-")
                self.lbl_tdee_sub.setText("فعالیت متوسط")
        else:
            self.lbl_bmi_value.setText("-")
            self.lbl_bmi_sub.setText("قد و وزن را وارد کنید")
            self.card_bmi.setProperty("kpi_accent", text_muted)
            self.lbl_bmr_value.setText("-")
            self.lbl_bmr_sub.setText("کالری در استراحت")
            self.lbl_tdee_value.setText("-")
            self.lbl_tdee_sub.setText("قد و وزن را وارد کنید")

        self._restyle_kpi_cards()

    def _restyle_kpi_cards(self) -> None:
        palette = self._get_palette()
        bg_card = palette.bg_card if palette else "#1E1E1E"
        border_light = palette.border_light if palette else "#3D3D42"
        text_primary = palette.text_primary if palette else "#FFFFFF"
        text_muted = palette.text_muted if palette else "#9CA3AF"
        primary = palette.primary if palette else "#8B0000"

        for card, l_title, l_val, l_sub in (
            (self.card_bmi, self.lbl_bmi_title, self.lbl_bmi_value, self.lbl_bmi_sub),
            (self.card_bmr, self.lbl_bmr_title, self.lbl_bmr_value, self.lbl_bmr_sub),
            (self.card_tdee, self.lbl_tdee_title, self.lbl_tdee_value, self.lbl_tdee_sub),
        ):
            accent = card.property("kpi_accent") or primary
            card.setStyleSheet(f"""
                QFrame {{
                    background-color: {bg_card};
                    border: 1px solid {border_light};
                    border-top: 3px solid {accent};
                    border-radius: 8px;
                }}
            """)
            l_title.setStyleSheet(
                f"color: {text_muted}; font-size: 10px; font-weight: bold; border: none; background: transparent;"
            )
            l_val.setStyleSheet(
                f"color: {text_primary}; font-size: 14px; font-weight: bold; border: none; background: transparent;"
            )
            l_sub.setStyleSheet(
                f"color: {accent}; font-size: 10px; font-weight: bold; border: none; background: transparent;"
            )

    def format_tuition_input(self, text: str):
        raw = text.translate(_ENG_DIGITS_TRANS).replace(',', '').replace(' ', '').strip()
        if raw.isdigit():
            val = int(raw)
            formatted = f"{val:,}"
            if text != formatted:
                self.txt_tuition_fee.blockSignals(True)
                self.txt_tuition_fee.setText(formatted)
                self.txt_tuition_fee.blockSignals(False)
        elif not raw:
            if text != "":
                self.txt_tuition_fee.blockSignals(True)
                self.txt_tuition_fee.setText("")
                self.txt_tuition_fee.blockSignals(False)

    def recalculate_expiry(self):
        if self._syncing_dates:
            return
        try:
            start_date = self.picker_start.text().strip()
            if not start_date:
                self._syncing_dates = True
                try:
                    self.picker_expire.setText("")
                finally:
                    self._syncing_dates = False
                self._selected_duration_months = None
                self._update_duration_pills_style()
            elif self._selected_duration_months in (1, 3, 6):
                expire_date = add_months_shamsi(start_date, self._selected_duration_months)
                if expire_date:
                    self._syncing_dates = True
                    try:
                        self.picker_expire.setText(expire_date)
                    finally:
                        self._syncing_dates = False
            else:
                self._sync_duration_pills_from_dates()
        except Exception:
            pass
        self.auto_update_status()
        self._update_sidebar_live_info()

    def _on_expire_date_changed(self):
        if not self._syncing_dates:
            self._sync_duration_pills_from_dates()
        self.auto_update_status()
        self._update_sidebar_live_info()

    def auto_update_status(self):
        try:
            from nemov.utils.jalali_date import is_membership_active
            start_date = self.picker_start.text().strip()
            expire_date = self.picker_expire.text().strip()

            if not start_date:
                idx = self.combo_status.findData("archived")
                if idx >= 0:
                    self.combo_status.setCurrentIndex(idx)
            elif self.combo_status.currentData() == "archived":
                pass
            elif expire_date and is_membership_active(expire_date):
                idx = self.combo_status.findData("active")
                if idx >= 0:
                    self.combo_status.setCurrentIndex(idx)
            else:
                idx = self.combo_status.findData("expired")
                if idx >= 0:
                    self.combo_status.setCurrentIndex(idx)
        except Exception:
            pass
        self._update_sidebar_live_info()

    def on_membership_type_changed(self):
        if self._selected_duration_months in (1, 3, 6):
            self.recalculate_expiry()
        else:
            self._update_sidebar_live_info()

    def save(self):
        first_name = self.txt_first_name.text().strip()
        last_name = self.txt_last_name.text().strip()
        phone = self.txt_phone.text().strip()

        missing_fields = []
        if not first_name:
            missing_fields.append("نام")
        if not last_name:
            missing_fields.append("نام خانوادگی")
        if not phone:
            missing_fields.append("شماره تلفن (یا علامت -)")

        if missing_fields:
            self._switch_tab(0)
            if len(missing_fields) == 1:
                msg = f"لطفاً {missing_fields[0]} را وارد کنید."
            elif len(missing_fields) == 2:
                msg = f"لطفاً {missing_fields[0]} و {missing_fields[1]} را وارد کنید."
            else:
                msg = f"لطفاً {', '.join(missing_fields[:-1])} و {missing_fields[-1]} را وارد کنید."
            QMessageBox.warning(self, "خطا", msg)
            return

        # Validate fields and display micro-warnings
        self._validate_hw_fields()
        self._validate_birth_field()
        self._validate_tuition_field()

        # Phone format check
        if phone != "-":
            err_phone = validate_phone(phone)
            if err_phone:
                self._switch_tab(0)
                self.lbl_phone_warn.show_warning(err_phone)
                QMessageBox.warning(
                    self,
                    "خطا در شماره تلفن",
                    err_phone.replace("⚠️ ", "") + "\nدر صورت عدم وجود تلفن، علامت - را قرار دهید."
                )
                self.txt_phone.setFocus()
                return

        # Duplicate checks for member
        from nemov.services.member_service import MemberService
        all_members = MemberService.get_all_members()
        curr_id = self.member_data.id if self.member_data else None

        # 1. Check duplicate phone (if not "-")
        if phone != "-":
            phone_eng = phone.translate(_ENG_DIGITS_TRANS)
            for m in all_members:
                if curr_id and m.id == curr_id:
                    continue
                m_phone = (m.phone or "").translate(_ENG_DIGITS_TRANS)
                if m_phone and m_phone != "-" and m_phone == phone_eng:
                    reply = QMessageBox.question(
                        self,
                        "هشدار شماره تماس تکراری",
                        f"ورزشکاری با شماره تماس «{phone}» از قبل در سیستم ثبت شده است ({m.full_name}).\n\nآیا با وجود تکراری بودن شماره، مایل به ذخیره هستید؟",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No
                    )
                    if reply != QMessageBox.StandardButton.Yes:
                        self._switch_tab(0)
                        self.txt_phone.setFocus()
                        return
                    break

        # 2. Check duplicate full name (first_name + last_name)
        full_name_candidate = f"{first_name} {last_name}".strip().lower()
        same_name_members = [
            m for m in all_members
            if not (curr_id and m.id == curr_id) and m.full_name and m.full_name.strip().lower() == full_name_candidate
        ]
        if same_name_members:
            from nemov.utils.duplicate_helper import get_next_numbered_name
            other_lasts = [
                m.last_name for m in all_members
                if not (curr_id and m.id == curr_id) and m.first_name and m.first_name.strip().lower() == first_name.lower() and m.last_name
            ]
            suggested_last = get_next_numbered_name(last_name, other_lasts)
            reply = QMessageBox.question(
                self,
                "هشدار نام تکراری",
                f"ورزشکار دیگری با نام و نام خانوادگی «{first_name} {last_name}» از قبل در سیستم ثبت شده است.\n\nدر صورت تایید، این ورزشکار با مشخصات «{first_name} {suggested_last}» ذخیره خواهد شد.\nآیا مطمئن هستید؟",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                self._switch_tab(0)
                self.txt_last_name.setFocus()
                return
            self.txt_last_name.setText(suggested_last)

        try:
            data = self.get_data()
            if self.member_data:
                MemberService.update_member(self.member_data.id, data)
                QMessageBox.information(self, "موفقیت", "اطلاعات ورزشکار با موفقیت ویرایش شد.")
            else:
                MemberService.create_member(data)
                # Automatically trigger welcome SMS if enabled by coach
                try:
                    import threading
                    from nemov.services.sms_service import SmsService
                    full_n = f"{data.get('first_name', '')} {data.get('last_name', '')}".strip()
                    phone_n = data.get('phone', '')
                    if phone_n and phone_n != "-":
                        threading.Thread(
                            target=SmsService.send_welcome_sms_if_enabled,
                            args=(full_n, phone_n),
                            daemon=True
                        ).start()
                except Exception:
                    pass
                QMessageBox.information(self, "موفقیت", "ورزشکار جدید با موفقیت ثبت شد.")
            self._was_saved = True
            if hasattr(self, "_draft_binder"):
                self._draft_binder.clear_draft(rotate_id=False)
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "خطا", f"خطا در ثبت اطلاعات: {str(e)}")

    def get_data(self) -> dict:
        phone_val = self.txt_phone.text().strip()
        if phone_val != "-":
            phone_val = normalize_digits(phone_val).replace(" ", "").replace("-", "")

        raw_fee = self.txt_tuition_fee.text().strip()
        raw_fee_clean = (
            normalize_digits(raw_fee)
            .replace(",", "")
            .replace("٬", "")
            .replace("،", "")
            .replace(" ", "")
        )
        tuition_val = float(raw_fee_clean) if raw_fee_clean.isdigit() else None

        return {
            "first_name": self.txt_first_name.text().strip(),
            "last_name": self.txt_last_name.text().strip(),
            "phone": phone_val,
            "job": self.txt_job.text().strip(),
            "gender": self.combo_gender.currentData(),
            "birth_date_shamsi": self.picker_birth.text(),
            "height_cm": self.spin_height.value() if self.spin_height.value() > 0 else None,
            "initial_weight_kg": self.spin_weight.value() if self.spin_weight.value() > 0 else None,
            "activity_level": self.combo_activity.currentData() or "moderately_active",
            "registration_date_shamsi": self.picker_reg.text(),
            "insurance_date_shamsi": self.picker_insurance.text(),
            "tuition_fee": tuition_val,
            "membership_type": self.combo_membership.currentData(),
            "membership_start_shamsi": self.picker_start.text(),
            "membership_expire_shamsi": self.picker_expire.text(),
            "photo_path": self.photo_path,
            "notes": self.txt_notes.toPlainText().strip(),
            "status": self.combo_status.currentData()
        }

    def load_member_data(self):
        m = self.member_data
        self.txt_first_name.setText(m.first_name)
        self.txt_last_name.setText(m.last_name)
        self.txt_phone.setText(m.phone)
        if hasattr(m, 'job') and m.job:
            self.txt_job.setText(m.job)
        self.spin_height.setValue(m.height_cm or 0.0)
        self.spin_weight.setValue(m.initial_weight_kg or 0.0)

        self.photo_path = m.photo_path
        if self.photo_path:
            self.btn_photo.setToolTip(f"تصویر فعلی: {os.path.basename(self.photo_path)}")

        idx_g = self.combo_gender.findData(normalize_gender_key(m.gender))
        if idx_g >= 0:
            self.combo_gender.setCurrentIndex(idx_g)
        self._sync_gender_buttons_from_combo()
        self._refresh_avatar_preview()

        act_val = getattr(m, "activity_level", None) or "moderately_active"
        idx_act = self.combo_activity.findData(act_val)
        if idx_act >= 0:
            self.combo_activity.setCurrentIndex(idx_act)

        idx_m = self.combo_membership.findData(m.membership_type)
        if idx_m >= 0:
            self.combo_membership.setCurrentIndex(idx_m)

        idx_s = self.combo_status.findData(m.status)
        if idx_s >= 0:
            self.combo_status.setCurrentIndex(idx_s)

        self._syncing_dates = True
        try:
            if hasattr(m, 'registration_date_shamsi') and m.registration_date_shamsi:
                self.picker_reg.setText(m.registration_date_shamsi)
            if hasattr(m, 'insurance_date_shamsi') and m.insurance_date_shamsi:
                self.picker_insurance.setText(m.insurance_date_shamsi)
            if hasattr(m, 'tuition_fee') and m.tuition_fee is not None:
                val = int(m.tuition_fee)
                self.txt_tuition_fee.setText(f"{val:,}")
            if m.birth_date_shamsi:
                self.picker_birth.setText(m.birth_date_shamsi)
            if m.membership_start_shamsi:
                self.picker_start.setText(m.membership_start_shamsi)
            if m.membership_expire_shamsi:
                self.picker_expire.setText(m.membership_expire_shamsi)
        finally:
            self._syncing_dates = False

        if m.notes:
            self.txt_notes.setText(m.notes)
        self._sync_duration_pills_from_dates()
        self.update_bmr_display()
        self._update_sidebar_live_info()

    def _init_draft_persistence(self):
        import uuid
        from nemov.services.draft_service import DebouncedDraftBinder
        self._baseline_state = self.get_data()
        draft_id = (
            self._draft_data["draft_id"]
            if self._draft_data
            else (f"member_form_m{self.member_data.id}" if self.member_data else f"member_form_new_{uuid.uuid4().hex[:8]}")
        )
        self._draft_binder = DebouncedDraftBinder(
            parent=self,
            section="member_form",
            section_title="ثبت / ویرایش ورزشکار",
            get_payload_fn=self.get_data,
            is_dirty_fn=lambda: (not self._was_saved) and (self.get_data() != self._baseline_state),
            get_meta_fn=self._get_draft_meta,
            draft_id=draft_id,
            debounce_ms=3000,
        )
        if self._draft_data:
            self._restore_draft(self._draft_data)

        for le in (self.txt_first_name, self.txt_last_name, self.txt_phone, self.txt_job, self.txt_tuition_fee):
            le.textChanged.connect(self._draft_binder.schedule)
        self.txt_notes.textChanged.connect(self._draft_binder.schedule)
        for cmb in (self.combo_gender, self.combo_activity, self.combo_membership, self.combo_status):
            cmb.currentIndexChanged.connect(self._draft_binder.schedule)
        for sp in (self.spin_height, self.spin_weight):
            sp.valueChanged.connect(self._draft_binder.schedule)
        for pk in (self.picker_birth, self.picker_reg, self.picker_insurance, self.picker_start, self.picker_expire):
            pk.date_changed.connect(self._draft_binder.schedule)

    def _get_draft_meta(self) -> dict:
        d = self.get_data()
        full_n = f"{d.get('first_name', '')} {d.get('last_name', '')}".strip()
        action_lbl = "ویرایش ورزشکار" if self.member_data else "ثبت ورزشکار"
        title = f"{action_lbl}: {full_n}" if full_n else action_lbl
        phone = d.get("phone", "")
        return {
            "title": title,
            "summary": f"موبایل: {phone}" if phone else "فرم مشخصات ورزشکار",
            "member_id": self.member_data.id if self.member_data else None,
            "member_name": full_n,
            "entity_id": self.member_data.id if self.member_data else None,
        }

    def _restore_draft(self, draft: dict):
        payload = draft.get("payload") or {}
        with self._draft_binder.suspended():
            self.txt_first_name.setText(payload.get("first_name", "") or "")
            self.txt_last_name.setText(payload.get("last_name", "") or "")
            self.txt_phone.setText(payload.get("phone", "") or "")
            self.txt_job.setText(payload.get("job", "") or "")
            idx_g = self.combo_gender.findData(normalize_gender_key(payload.get("gender")))
            if idx_g >= 0:
                self.combo_gender.setCurrentIndex(idx_g)
            self._sync_gender_buttons_from_combo()

            self._syncing_dates = True
            try:
                if payload.get("birth_date_shamsi"):
                    self.picker_birth.setText(payload["birth_date_shamsi"])
                self.spin_height.setValue(float(payload.get("height_cm") or 0.0))
                self.spin_weight.setValue(float(payload.get("initial_weight_kg") or 0.0))
                idx_a = self.combo_activity.findData(payload.get("activity_level"))
                if idx_a >= 0:
                    self.combo_activity.setCurrentIndex(idx_a)
                if payload.get("registration_date_shamsi"):
                    self.picker_reg.setText(payload["registration_date_shamsi"])
                if payload.get("insurance_date_shamsi"):
                    self.picker_insurance.setText(payload["insurance_date_shamsi"])
                if payload.get("tuition_fee") is not None:
                    self.txt_tuition_fee.setText(f"{int(payload['tuition_fee']):,}")
                else:
                    self.txt_tuition_fee.clear()
                idx_m = self.combo_membership.findData(payload.get("membership_type"))
                if idx_m >= 0:
                    self.combo_membership.setCurrentIndex(idx_m)
                if payload.get("membership_start_shamsi"):
                    self.picker_start.setText(payload["membership_start_shamsi"])
                if payload.get("membership_expire_shamsi"):
                    self.picker_expire.setText(payload["membership_expire_shamsi"])
            finally:
                self._syncing_dates = False

            self.photo_path = payload.get("photo_path")
            if self.photo_path:
                self.btn_photo.setToolTip(f"تصویر فعلی: {os.path.basename(self.photo_path)}")
            self._refresh_avatar_preview()

            self.txt_notes.setText(payload.get("notes", "") or "")
            idx_s = self.combo_status.findData(payload.get("status"))
            if idx_s >= 0:
                self.combo_status.setCurrentIndex(idx_s)

            self._sync_duration_pills_from_dates()
            self.update_bmr_display()
            self._update_sidebar_live_info()

    def _on_explicit_cancel(self):
        self._explicit_cancel = True
        if hasattr(self, "_draft_binder"):
            self._draft_binder.clear_draft(rotate_id=False)
        self.reject()

    def closeEvent(self, event):
        if hasattr(self, "_draft_binder") and not self._was_saved and not self._explicit_cancel:
            self._draft_binder.flush_now()
        super().closeEvent(event)
