"""RTL Dialogs for Nemov Account Activation (5-day Gold Trial) and Self-Service Device Manager."""

import webbrowser
from typing import Any, Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nemov.services.license_service import LicenseService
from nemov.utils.security import normalize_digits
from nemov.utils.theme_manager import ThemeManager

_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _fa(val: Any) -> str:
    return str(val).translate(_PERSIAN_DIGITS)


class DeviceManagerDialog(QDialog):
    """Lists active devices on the coach's account and allows self-service deactivation."""

    device_deactivated = pyqtSignal()

    def __init__(
        self,
        license_service: LicenseService,
        devices_payload: Optional[dict[str, Any]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.svc = license_service
        self._payload = devices_payload or {}
        self.deactivated_any = False

        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setWindowTitle("مدیریت دستگاه‌های متصل حساب نِمو")
        self.resize(540, 420)
        self._init_ui()
        self._apply_theme()
        self.reload_devices(initial=self._payload if "active_devices" in self._payload or "devices" in self._payload else None)

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        self.lbl_title = QLabel("ظرفیت دستگاه‌های فعال اشتراک")
        self.lbl_title.setStyleSheet("font-size: 15px; font-weight: bold;")
        root.addWidget(self.lbl_title)

        self.lbl_quota = QLabel("")
        self.lbl_quota.setWordWrap(True)
        root.addWidget(self.lbl_quota)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("dev_scroll")
        self.scroll.setWidgetResizable(True)
        self.list_host = QWidget()
        self.list_host.setObjectName("dev_list_host")
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(6, 6, 6, 6)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch()
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)

        btn_row = QHBoxLayout()
        self.btn_close = QPushButton("بستن")
        self.btn_close.setFixedHeight(36)
        self.btn_close.clicked.connect(self.accept)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

    def _apply_theme(self):
        try:
            p = ThemeManager.get_current_palette()
            bg = getattr(p, "bg_dialog", "#12131A")
            fg = getattr(p, "text_primary", "#F8FAFC")
            card = getattr(p, "bg_card", "#1A1D28")
            border = getattr(p, "border", "#2D3344")
            sec_bg = getattr(p, "btn_sec_bg", "#232836")
            sec_fg = getattr(p, "btn_sec_text", "#F8FAFC")
        except Exception:
            bg, fg, card, border = "#12131A", "#F8FAFC", "#1A1D28", "#2D3344"
            sec_bg, sec_fg = "#232836", "#F8FAFC"

        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; color: {fg}; }}
            QLabel {{ color: {fg}; background: transparent; }}
            QScrollArea#dev_scroll {{ border: 1px solid {border}; border-radius: 10px; background-color: {card}; }}
            QWidget#dev_list_host {{ background-color: {card}; color: {fg}; }}
            QFrame {{ background-color: {bg}; }}
        """)
        self.btn_close.setStyleSheet(
            f"QPushButton {{ background-color: {sec_bg}; color: {sec_fg}; border: 1px solid {border}; border-radius: 6px; padding: 6px 16px; font-weight: bold; }}"
        )

    def reload_devices(self, initial: Optional[dict[str, Any]] = None) -> None:
        if initial is not None:
            data = initial
        else:
            ok, data = self.svc.list_devices()
            if not ok:
                self.lbl_quota.setText(data.get("detail", "خطا در دریافت لیست دستگاه‌ها"))
                return

        devs = data.get("active_devices") if "active_devices" in data else data.get("devices", [])
        max_dev = data.get("max_devices", len(devs))
        used = data.get("switches_used_this_month", 0)
        limit = data.get("switches_limit_per_month", 5)
        self.lbl_quota.setText(
            f"تعداد دستگاه‌های متصل: {_fa(len(devs))} از {_fa(max_dev)}  •  "
            f"جابه‌جایی استفاده‌شده این ماه: {_fa(used)} از {_fa(limit)} بار"
        )

        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        if not devs:
            empty = QLabel("هیچ دستگاه فعالی متصل نیست.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.list_layout.insertWidget(0, empty)
            return

        for idx, dev in enumerate(devs):
            row_frame = QFrame()
            row_frame.setStyleSheet(
                "QFrame { border: 1px solid rgba(148,163,184,0.25); border-radius: 8px; padding: 6px; }"
            )
            hl = QHBoxLayout(row_frame)
            hl.setContentsMargins(10, 6, 10, 6)

            info_col = QVBoxLayout()
            lbl_name = QLabel(str(dev.get("device_name") or "دستگاه دسکتاپ"))
            lbl_name.setStyleSheet("font-weight: bold; border: none;")
            lbl_sub = QLabel(str(dev.get("os_info") or "دسکتاپ"))
            lbl_sub.setStyleSheet("font-size: 11px; color: #94A3B8; border: none;")
            info_col.addWidget(lbl_name)
            info_col.addWidget(lbl_sub)
            hl.addLayout(info_col, 1)

            btn_deact = QPushButton("خروج و آزادسازی")
            btn_deact.setFixedHeight(30)
            btn_deact.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_deact.setStyleSheet(
                "QPushButton { background-color: #DC2626; color: #FFF; border-radius: 6px; padding: 4px 10px; font-weight: bold; }"
            )
            dev_id = int(dev["id"])
            btn_deact.clicked.connect(lambda _chk=False, did=dev_id: self._deactivate_one(did))
            hl.addWidget(btn_deact)

            self.list_layout.insertWidget(idx, row_frame)

    def _deactivate_one(self, device_id: int) -> None:
        ok, res = self.svc.deactivate_device(device_id)
        if not ok:
            QMessageBox.warning(self, "محدودیت یا خطا", res.get("detail", "آزادسازی دستگاه ناموفق بود."))
            return
        self.deactivated_any = True
        self.device_deactivated.emit()
        self.reload_devices()


class LicenseActivationDialog(QDialog):
    """Central Nemov Account login & automatic 5-day Gold Trial / Subscription activation dialog."""

    license_updated = pyqtSignal(dict)

    def __init__(self, license_service: Optional[LicenseService] = None, parent=None):
        super().__init__(parent)
        self.svc = license_service or LicenseService.get_instance()
        self._mode = "otp"
        self._cooldown = 0
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._on_tick)

        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.setWindowTitle("حساب اشتراک و فعال‌سازی نِمو")
        self.resize(500, 470)
        self._init_ui()
        self._apply_theme()
        self._refresh_view()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)

        hdr = QLabel("🏆 اتصال به حساب اشتراک مرکزی نِمو")
        hdr.setStyleSheet("font-size: 15px; font-weight: bold;")
        root.addWidget(hdr)

        sub = QLabel(
            "با ورود با شماره موبایل خود، اشتراک شما (یا ۵ روز تست رایگان سطح طلایی) "
            "به‌صورت خودکار روی این سیستم فعال می‌شود و نیازی به وارد کردن کد لایسنس نیست."
        )
        sub.setWordWrap(True)
        root.addWidget(sub)

        # Connected status panel
        self.connected_box = QFrame()
        c_lay = QVBoxLayout(self.connected_box)
        c_lay.setSpacing(8)
        self.lbl_connected_info = QLabel("")
        self.lbl_connected_info.setWordWrap(True)
        c_lay.addWidget(self.lbl_connected_info)

        c_btns = QHBoxLayout()
        self.btn_refresh_sub = QPushButton("↻ همگام‌سازی اشتراک")
        self.btn_refresh_sub.clicked.connect(self._do_heartbeat)
        self.btn_manage_devs = QPushButton("💻 مدیریت دستگاه‌ها")
        self.btn_manage_devs.clicked.connect(self._open_device_manager)
        self.btn_buy_site = QPushButton("🛒 خرید / تمدید در سایت")
        self.btn_buy_site.clicked.connect(self._open_checkout_url)
        self.btn_logout_acc = QPushButton("خروج از حساب اشتراک")
        self.btn_logout_acc.clicked.connect(self._do_logout)
        c_btns.addWidget(self.btn_refresh_sub)
        c_btns.addWidget(self.btn_manage_devs)
        c_btns.addWidget(self.btn_buy_site)
        c_btns.addWidget(self.btn_logout_acc)
        c_lay.addLayout(c_btns)
        root.addWidget(self.connected_box)

        # Auth form panel
        self.auth_box = QFrame()
        a_lay = QVBoxLayout(self.auth_box)
        a_lay.setSpacing(10)

        tab_row = QHBoxLayout()
        self.btn_tab_otp = QPushButton("ورود / ثبت‌نام با کد پیامکی")
        self.btn_tab_pass = QPushButton("ورود با رمز عبور")
        self.btn_tab_otp.clicked.connect(lambda: self._switch_mode("otp"))
        self.btn_tab_pass.clicked.connect(lambda: self._switch_mode("password"))
        tab_row.addWidget(self.btn_tab_otp)
        tab_row.addWidget(self.btn_tab_pass)
        a_lay.addLayout(tab_row)

        a_lay.addWidget(QLabel("شماره موبایل مربی:"))
        self.txt_phone = QLineEdit()
        self.txt_phone.setPlaceholderText("مثال: 09123456789")
        self.txt_phone.setFixedHeight(36)
        a_lay.addWidget(self.txt_phone)

        self.lbl_name = QLabel("نام و نام خانوادگی (اختیاری برای حساب جدید):")
        self.txt_name = QLineEdit()
        self.txt_name.setPlaceholderText("نام مربی یا باشگاه")
        self.txt_name.setFixedHeight(34)
        a_lay.addWidget(self.lbl_name)
        a_lay.addWidget(self.txt_name)

        self.otp_row = QFrame()
        o_lay = QHBoxLayout(self.otp_row)
        o_lay.setContentsMargins(0, 0, 0, 0)
        self.txt_otp = QLineEdit()
        self.txt_otp.setPlaceholderText("کد تایید ۵ رقمی")
        self.txt_otp.setMaxLength(6)
        self.txt_otp.setFixedHeight(36)
        self.btn_send_otp = QPushButton("ارسال کد تایید")
        self.btn_send_otp.setFixedHeight(36)
        self.btn_send_otp.clicked.connect(self._do_send_otp)
        o_lay.addWidget(self.txt_otp, 1)
        o_lay.addWidget(self.btn_send_otp)
        a_lay.addWidget(self.otp_row)

        self.lbl_pass = QLabel("کلمه عبور حساب نِمو:")
        self.txt_pass = QLineEdit()
        self.txt_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_pass.setFixedHeight(36)
        a_lay.addWidget(self.lbl_pass)
        a_lay.addWidget(self.txt_pass)

        self.btn_submit = QPushButton("تایید و فعال‌سازی روی این سیستم")
        self.btn_submit.setFixedHeight(40)
        self.btn_submit.clicked.connect(self._do_submit)
        a_lay.addWidget(self.btn_submit)
        root.addWidget(self.auth_box)

        self.lbl_msg = QLabel("")
        self.lbl_msg.setWordWrap(True)
        root.addWidget(self.lbl_msg)

        root.addStretch()

        bottom = QHBoxLayout()
        self.btn_close = QPushButton("بستن")
        self.btn_close.setFixedHeight(34)
        self.btn_close.clicked.connect(self.accept)
        bottom.addStretch()
        bottom.addWidget(self.btn_close)
        root.addLayout(bottom)

    def _apply_theme(self):
        try:
            p = ThemeManager.get_current_palette()
            bg = getattr(p, "bg_dialog", "#12131A")
            fg = getattr(p, "text_primary", "#F8FAFC")
            prim = getattr(p, "primary", "#DC2626")
            inp = getattr(p, "input_bg", "#1B1E2B")
            border = getattr(p, "input_border", "#334155")
        except Exception:
            bg, fg, prim, inp, border = "#12131A", "#F8FAFC", "#DC2626", "#1B1E2B", "#334155"

        self.setStyleSheet(f"""
            QDialog {{ background-color: {bg}; color: {fg}; }}
            QLabel {{ color: {fg}; }}
            QLineEdit {{
                background: {inp}; color: {fg}; border: 1px solid {border};
                border-radius: 6px; padding: 4px 10px;
            }}
            QPushButton {{
                background: #232836; color: {fg}; border: 1px solid {border};
                border-radius: 6px; padding: 6px 12px; font-weight: bold;
            }}
        """)
        self.btn_submit.setStyleSheet(
            f"QPushButton {{ background-color: {prim}; color: #FFFFFF; border: none; border-radius: 8px; font-weight: bold; }}"
        )

    def _switch_mode(self, mode: str) -> None:
        self._mode = mode
        is_otp = mode == "otp"
        self.otp_row.setVisible(is_otp)
        self.lbl_name.setVisible(is_otp)
        self.txt_name.setVisible(is_otp)
        self.lbl_pass.setVisible(not is_otp)
        self.txt_pass.setVisible(not is_otp)
        active_s = "QPushButton { background-color: #DC2626; color: #FFFFFF; border: none; border-radius: 6px; padding: 6px 12px; font-weight: bold; }"
        idle_s = "QPushButton { background-color: #232836; color: #CBD5E1; border: 1px solid #334155; border-radius: 6px; padding: 6px 12px; font-weight: bold; }"
        self.btn_tab_otp.setStyleSheet(active_s if is_otp else idle_s)
        self.btn_tab_pass.setStyleSheet(idle_s if is_otp else active_s)

    def _refresh_view(self) -> None:
        has_sess = self.svc.has_stored_session()
        self.connected_box.setVisible(has_sess)
        self.auth_box.setVisible(not has_sess)
        self._switch_mode(self._mode)

        if has_sess:
            st = self.svc.get_effective_state()
            acc = self.svc.get_account_summary()
            self.lbl_connected_info.setText(
                f"شماره حساب: {_fa(acc.get('phone') or st.get('phone'))}\n"
                f"سطح فعلی: {st.get('plan_title_fa')}  •  روزهای باقیمانده: {_fa(st.get('days_remaining'))} روز"
            )

    def _on_tick(self):
        self._cooldown = max(0, self._cooldown - 1)
        if self._cooldown <= 0:
            self._timer.stop()
            self.btn_send_otp.setEnabled(True)
            self.btn_send_otp.setText("ارسال کد تایید")
        else:
            self.btn_send_otp.setText(f"صبر ({_fa(self._cooldown)})")

    def _do_send_otp(self):
        phone = normalize_digits(self.txt_phone.text()).strip()
        ok, data = self.svc.request_otp(phone)
        if not ok:
            self.lbl_msg.setText(f"❌ {data.get('detail', 'خطا در ارسال کد تایید')}")
            return
        self._cooldown = int(data.get("cooldown_seconds") or 60)
        self.btn_send_otp.setEnabled(False)
        self._timer.start()
        dev_otp = data.get("dev_otp", "")
        suffix = f" (کد آزمایشی: {dev_otp})" if dev_otp else ""
        self.lbl_msg.setText(f"✓ {data.get('message', 'کد تایید ارسال شد')}{suffix}")

    def _do_submit(self):
        phone = normalize_digits(self.txt_phone.text()).strip()
        if self._mode == "otp":
            code = normalize_digits(self.txt_otp.text()).strip()
            ok, data = self.svc.verify_otp(phone, code, full_name=self.txt_name.text())
        else:
            ok, data = self.svc.login_with_password(phone, self.txt_pass.text())

        if not ok:
            self.lbl_msg.setText(f"❌ {data.get('detail', 'ورود ناموفق بود.')}")
            return

        self._activate_device_with_retry()

    def _activate_device_with_retry(self):
        ok, res = self.svc.activate_current_device()
        if ok:
            self._refresh_view()
            st = self.svc.get_effective_state()
            self.license_updated.emit(st)
            trial_note = " (دوره تست ۵ روزه طلایی فعال شد)" if res.get("trial_started") else ""
            self.lbl_msg.setText(f"✓ اشتراک با موفقیت روی این دستگاه فعال شد{trial_note}.")
            return

        if res.get("code") == "DEVICE_LIMIT_REACHED":
            dlg = DeviceManagerDialog(self.svc, devices_payload=res, parent=self)
            dlg.exec()
            if dlg.deactivated_any:
                ok2, res2 = self.svc.activate_current_device()
                if ok2:
                    self._refresh_view()
                    st = self.svc.get_effective_state()
                    self.license_updated.emit(st)
                    self.lbl_msg.setText("✓ دستگاه قبلی خارج شد و اشتراک روی این سیستم فعال گردید.")
                    return
                res = res2

        self._refresh_view()
        self.lbl_msg.setText(f"❌ {res.get('detail', 'فعالسازی دستگاه انجام نشد.')}")

    def _do_heartbeat(self):
        ok, res = self.svc.send_heartbeat()
        self._refresh_view()
        st = self.svc.get_effective_state()
        self.license_updated.emit(st)
        if ok:
            self.lbl_msg.setText("✓ وضعیت اشتراک از سرور به‌روزرسانی شد.")
        else:
            self.lbl_msg.setText(f"⚠️ {res.get('detail', 'خطا در ارتباط با سرور')}")

    def _open_device_manager(self):
        dlg = DeviceManagerDialog(self.svc, parent=self)
        dlg.exec()
        self._refresh_view()

    def _open_checkout_url(self):
        webbrowser.open(f"{self.svc.server_url}/checkout")

    def _do_logout(self):
        self.svc.logout_license_account()
        self._refresh_view()
        self.license_updated.emit(self.svc.get_effective_state())
        self.lbl_msg.setText("حساب اشتراک از این دستگاه خارج شد.")
