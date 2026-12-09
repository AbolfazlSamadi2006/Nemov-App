"""Unit & Visual QA tests for Sidebar Pattern C subscription chip, urgent-only top banner,
human-friendly connectivity/expiry copy, and responsive scroll-free SmsView & main view margins."""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication

import config
from nemov.auth.authentication import CurrentUser
from nemov.models.database_models import User
from nemov.services.license_service import LicenseService
from nemov.utils.theme_manager import ThemeManager
from nemov.views.components.connectivity_bar import ConnectivityBar
from nemov.views.components.sidebar import Sidebar
from nemov.views.components.subscription_header_bar import SubscriptionHeaderBar
from nemov.views.main_window import MainWindow


class TestSidebarSubChipAndResponsiveLayoutQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(sys.argv)
        fonts_dir = config.BASE_DIR / "resources" / "fonts"
        if fonts_dir.exists():
            for fn in ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf"):
                fp = fonts_dir / fn
                if fp.exists():
                    QFontDatabase.addApplicationFont(str(fp))
            cls.app.setFont(QFont("Vazirmatn", 11))
        cls.qa_dir = Path(
            r"C:\Users\user\.gemini\antigravity\brain\4b6897a3-c508-4ec6-8c8a-20cd600f30a6\scratch\layout_sub_qa"
        )
        cls.qa_dir.mkdir(parents=True, exist_ok=True)
        cls._prev_user = CurrentUser.get()
        cls._prev_license = LicenseService._instance

    @classmethod
    def tearDownClass(cls):
        ThemeManager.apply_theme("crimson_fury", cls.app)
        CurrentUser._user = cls._prev_user
        LicenseService._instance = cls._prev_license

    def _pump(self):
        for _ in range(3):
            self.app.processEvents()

    def test_01_urgent_state_gating_all_variants(self):
        # Non-urgent states keep the top banner hidden
        non_urgent_cases = [
            None,
            {},
            {"state": "developer"},
            {"state": "unactivated_soft"},
            {"state": "trial", "days_remaining": 5, "warning_level": "none"},
            {"state": "trial", "days_remaining": 3, "warning_level": "none"},
            {"state": "active", "days_remaining": 20, "warning_level": "none"},
            {"state": "active", "days_remaining": 7, "warning_level": "7_days"},
        ]
        for st in non_urgent_cases:
            self.assertFalse(SubscriptionHeaderBar.is_urgent_state(st), msg=f"Expected non-urgent: {st}")

        # Urgent states show the slimmer 32px warning banner
        urgent_cases = [
            {"state": "trial", "days_remaining": 2, "warning_level": "none"},
            {"state": "trial", "days_remaining": 0, "warning_level": "none"},
            {"state": "active", "days_remaining": 3, "warning_level": "3_days"},
            {"state": "active", "days_remaining": 1, "warning_level": "none"},
            {"state": "grace_day", "grace_hours_remaining": 12},
            {"state": "expired_readonly"},
            {"state": "no_subscription"},
            {"state": "unactivated_strict"},
            {"state": "active", "days_remaining": 25, "clock_tampered": True},
        ]
        for st in urgent_cases:
            self.assertTrue(SubscriptionHeaderBar.is_urgent_state(st), msg=f"Expected urgent: {st}")

    def test_02_sidebar_chip_states_signals_and_collapsed_star(self):
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        sb = Sidebar()
        sb.resize(230, 760)
        sb.show()
        self._pump()

        manage_hits = []
        renew_hits = []
        refresh_hits = []
        sb.subscription_manage_requested.connect(lambda: manage_hits.append(1))
        sb.subscription_renew_requested.connect(lambda: renew_hits.append(1))
        sb.subscription_refresh_requested.connect(lambda: refresh_hits.append(1))

        sb.apply_subscription_state({"state": "unactivated_soft"})
        self.assertIn("فعال‌سازی", sb.btn_sub_status.text())
        self.assertFalse(sb.sub_star_widget.isVisible())
        sb.btn_sub_status.click()
        sb.btn_sub_refresh.click()
        self.assertEqual(len(manage_hits), 1)
        self.assertEqual(len(refresh_hits), 1)

        sb.apply_subscription_state({
            "state": "active",
            "plan_title_fa": "طلایی",
            "star_color": "gold",
            "days_remaining": 28,
            "warning_level": "none",
            "phone": "09120001122",
        })
        self.assertIn("طلایی", sb.btn_sub_status.text())
        self.assertIn("۲۸", sb.btn_sub_status.text())
        self.assertTrue(sb.sub_star_widget.isVisible())
        self.assertIn("۰۹۱۲۰۰۰۱۱۲۲", sb.btn_sub_status.toolTip())

        sb.apply_subscription_state({
            "state": "expired_readonly",
            "plan_title_fa": "نقره‌ای",
            "star_color": "none",
        })
        self.assertIn("منقضی", sb.btn_sub_status.text())
        sb.btn_sub_status.click()
        self.assertEqual(len(renew_hits), 1)

        sb.apply_subscription_state({"state": "active", "plan_title_fa": "طلایی", "star_color": "gold", "clock_tampered": True})
        self.assertIn("ساعت", sb.btn_sub_status.text())

        # Collapsed mode shows star button with non-null icon & full tooltip across themes
        sb.set_collapsed(True, animate=False)
        self._pump()
        self.assertTrue(sb.btn_collapsed_sub.isVisible())
        self.assertFalse(sb.btn_collapsed_sub.icon().isNull())
        self.assertTrue(bool(sb.btn_collapsed_sub.toolTip()))

        sb.apply_subscription_state({"state": "active", "plan_title_fa": "طلایی", "star_color": "gold", "days_remaining": 28})
        sb.grab().save(str(self.qa_dir / "sidebar_collapsed_dark.png"))
        ThemeManager.apply_theme("olympic_white", self.app, animate=False)
        self._pump()
        sb.grab().save(str(self.qa_dir / "sidebar_collapsed_light.png"))
        sb.close()

    def test_03_connectivity_and_subscription_bar_copy_and_height(self):
        cbar = ConnectivityBar()
        self.assertEqual(cbar.height(), 28)
        cbar.set_online(False)
        self.assertIn("اتصال اینترنت برقرار نیست!", cbar.lbl_status.text())
        cbar.set_online(True)
        self.assertIn("اتصال اینترنت برقرار شد", cbar.lbl_status.text())

        sbar = SubscriptionHeaderBar()
        self.assertEqual(sbar.height(), 32)
        sbar.apply_state({"state": "active", "plan_title_fa": "طلایی", "star_color": "gold", "days_remaining": 3, "warning_level": "3_days"})
        self.assertIn("تنها ۳ روز تا پایان اشتراک", sbar.lbl_status.text())
        sbar.apply_state({"state": "active", "plan_title_fa": "نقره‌ای", "days_remaining": 20, "clock_tampered": True})
        self.assertIn("تاریخ و ساعت سیستم", sbar.lbl_status.text())

    def test_04_mainwindow_views_margins_and_zero_scroll_sms_qa(self):
        CurrentUser.set(User(id=1, username="admin", full_name="مدیر تست", role="admin", password_hash="x"))
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

        fake_svc = type("FakeLic", (), {
            "get_effective_state": lambda _self: {
                "state": "active",
                "plan_title_fa": "طلایی",
                "star_color": "gold",
                "days_remaining": 28,
                "warning_level": "none",
                "is_developer_bypass": False,
                "is_enforced": True,
                "is_read_only": False,
                "features": {"accounting": True, "sms_panel": True},
            },
            "has_stored_session": lambda _self: False,
        })()

        with patch.object(LicenseService, "get_instance", return_value=fake_svc), \
             patch.object(MainWindow, "_start_background_update_check", lambda _s: None), \
             patch.object(MainWindow, "_trigger_license_heartbeat", lambda _s: None), \
             patch("nemov.services.autosave_service.AutoSaveManager.start", lambda _s: None), \
             patch("nemov.services.backup_service.create_local_backup", return_value=None):
            win = MainWindow()
            try:
                win.resize(1536, 784)
                win.show()
                self._pump()

                # 1) Normal active state: top banner MUST be hidden, sidebar Pattern C chip shows Gold 28 days
                self.assertFalse(win.subscription_bar.isVisible())
                self.assertIn("طلایی", win.sidebar.btn_sub_status.text())
                win.grab().save(str(self.qa_dir / "main_normal_dark.png"))

                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self._pump()
                win.grab().save(str(self.qa_dir / "main_normal_light.png"))
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                self._pump()

                # 2) Verify compact uniform top/bottom margins (<= 12px) across all main views
                view_getters = [
                    ("dashboard", lambda: win.view_dashboard),
                    ("members", lambda: win.view_members),
                    ("workouts", lambda: win.view_workouts),
                    ("nutrition", lambda: win.view_nutrition),
                    ("templates", lambda: win.view_templates),
                    ("exercises", lambda: win.view_exercises),
                    ("foods", lambda: win.view_foods),
                    ("accounting", lambda: win.view_accounting),
                    ("sms", lambda: win.view_sms),
                    ("backup", lambda: win.view_backup),
                ]
                for vname, getter in view_getters:
                    vw = getter()
                    mg = vw.layout().contentsMargins()
                    self.assertLessEqual(mg.top(), 12, msg=f"{vname} top margin too large: {mg.top()}")
                    self.assertLessEqual(mg.bottom(), 12, msg=f"{vname} bottom margin too large: {mg.bottom()}")

                # 3) SmsView must stay 100% scroll-free (sb.maximum() == 0) in BOTH templates across:
                #    1536x784 & 1366x690 AND normal / urgent 32px / urgent+offline 60px top bars
                sms = win.view_sms
                win.stack.setCurrentWidget(sms)
                for w, h in [(1536, 784), (1366, 690)]:
                    win.resize(w, h)
                    for tpl_idx in (0, 1):
                        sms.combo_templates.setCurrentIndex(tpl_idx)
                        for sub_vis, conn_vis in [(False, False), (True, False), (True, True)]:
                            if sub_vis:
                                win.subscription_bar.apply_state({
                                    "state": "active",
                                    "plan_title_fa": "طلایی",
                                    "star_color": "gold",
                                    "days_remaining": 2,
                                    "warning_level": "3_days",
                                })
                                win.sidebar.apply_subscription_state({
                                    "state": "active",
                                    "plan_title_fa": "طلایی",
                                    "star_color": "gold",
                                    "days_remaining": 2,
                                    "warning_level": "3_days",
                                })
                            win.subscription_bar.setVisible(sub_vis)
                            win.connectivity_bar.set_online(not conn_vis)
                            if not conn_vis:
                                win.connectivity_bar.setVisible(False)
                            self._pump()
                            sms._adjust_responsive_phone_size()
                            self._pump()
                            self.assertEqual(
                                sms.tab_broadcast.verticalScrollBar().maximum(),
                                0,
                                msg=f"Unexpected scroll on SmsView {w}x{h} tpl={tpl_idx} sub={sub_vis} conn={conn_vis}",
                            )
                            # Send button must sit fully inside viewport with zero bottom clipping
                            btn_bottom = sms.btn_send_broadcast.mapTo(
                                sms.tab_broadcast.viewport(), sms.btn_send_broadcast.rect().bottomLeft()
                            ).y()
                            self.assertLessEqual(
                                btn_bottom,
                                sms.tab_broadcast.viewport().height(),
                                msg=f"Send button clipped on {w}x{h} tpl={tpl_idx} sub={sub_vis} conn={conn_vis}",
                            )

                # Capture visual QA screenshots of SmsView with urgent banner (Dark & Light) and 1366 both bars
                win.resize(1536, 784)
                sms.combo_templates.setCurrentIndex(0)
                win.connectivity_bar.setVisible(False)
                win.subscription_bar.setVisible(True)
                self._pump()
                sms._adjust_responsive_phone_size()
                self._pump()
                win.grab().save(str(self.qa_dir / "main_sms_urgent_dark.png"))

                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                self._pump()
                win.grab().save(str(self.qa_dir / "main_sms_urgent_light.png"))

                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                win.resize(1366, 690)
                sms.combo_templates.setCurrentIndex(1)
                win.connectivity_bar.set_online(False)
                self._pump()
                sms._adjust_responsive_phone_size()
                self._pump()
                win.grab().save(str(self.qa_dir / "main_sms_hours_1366_both_bars_dark.png"))
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
