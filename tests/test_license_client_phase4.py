"""Phase 4 unit, E2E HTTP integration, Anti-Clock-Tamper & PyQt6 UI QA tests."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QMessageBox
import uvicorn

import config
from nemov.auth.authentication import CurrentUser
from nemov.models.database_models import User
from nemov.services.license_service import (
    LicenseService,
    get_machine_hwid_and_hash,
    verify_signed_license_token,
)
from nemov.views.components.connectivity_bar import ConnectivityBar
from nemov.views.components.device_manager_dialog import (
    DeviceManagerDialog,
    LicenseActivationDialog,
)
from nemov.views.components.subscription_header_bar import SubscriptionHeaderBar
from nemov.views.main_window import MainWindow
from nemov_license_server.app import admin_auth
from nemov_license_server.app.config import DEFAULT_PLAN_SEEDS, Settings
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.main import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _FakeSms:
    def __init__(self):
        self.sent = []

    def send_otp(self, phone: str, code: str):
        self.sent.append((phone, code))
        return True, "ok"


class LicenseClientPhase4Test(unittest.TestCase):
    """End-to-end Phase 4 verification across crypto, Anti-Clock-Tamper, HTTP server & PyQt6 UI."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        fonts_dir = config.BASE_DIR / "resources" / "fonts"
        for font_name in ["Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf", "segoeui.ttf"]:
            fp = fonts_dir / font_name
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 10))

    def setUp(self):
        LicenseService.reset_instance()
        CurrentUser.logout()
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_phase4_"))
        self.key_mgr = Ed25519KeyManager.generate()
        self.sms = _FakeSms()
        self.totp_secret = admin_auth.generate_totp_secret()
        self.admin_path = "/ops-test-phase4"
        self.srv_settings = Settings(
            database_url=f"sqlite:///{self.tmp_dir / 'srv.db'}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="phase4_test_session_secret",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            admin_secret_path=self.admin_path,
            admin_username="abolfazl",
            admin_password="Phase4OwnerPass!123",
            admin_totp_secret=self.totp_secret,
        )
        self.api_app = create_app(
            key_manager=self.key_mgr,
            sms_sender=self.sms,
            settings=self.srv_settings,
        )
        self.port = _find_free_port()
        self.server = uvicorn.Server(
            uvicorn.Config(self.api_app, host="127.0.0.1", port=self.port, log_level="error")
        )
        self.server_thread = threading.Thread(target=self.server.run, daemon=True)
        self.server_thread.start()
        for _ in range(40):
            if getattr(self.server, "started", False):
                break
            time.sleep(0.05)

        self.server_url = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        CurrentUser.logout()
        LicenseService.reset_instance()
        try:
            self.server.should_exit = True
            self.server_thread.join(timeout=3.0)
            self.api_app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _make_client_service(self, slot: str = "dev1", mode: str = "soft") -> LicenseService:
        return LicenseService(
            server_url=self.server_url,
            public_key_b64=self.key_mgr.public_key_b64,
            enforcement_mode=mode,
            state_paths=[self.tmp_dir / f"state_{slot}_a.json", self.tmp_dir / f"state_{slot}_b.json"],
            http_timeout=5.0,
        )

    def _grant_plan_via_server(self, phone: str, plan_code: str, days: int = 30):
        import requests
        code = admin_auth.compute_totp(self.totp_secret)
        s = requests.Session()
        r_log = s.post(
            f"{self.server_url}{self.admin_path}/login",
            json={"username": "abolfazl", "password": "Phase4OwnerPass!123", "totp_code": code},
            timeout=5,
        )
        self.assertEqual(r_log.status_code, 200)
        csrf = r_log.json()["csrf_token"]
        r_gr = s.post(
            f"{self.server_url}{self.admin_path}/api/subscriptions/grant",
            headers={"X-CSRF-Token": csrf},
            json={"phone": phone, "plan_code": plan_code, "duration_days": days, "mode": "replace"},
            timeout=5,
        )
        self.assertEqual(r_gr.status_code, 200)

    def _sign_synthetic_token(
        self,
        plan_code: str,
        expires_at: datetime,
        grace_until: datetime,
        status: str = "active",
        hwid_hash: str | None = None,
    ) -> str:
        _, local_hash = get_machine_hwid_and_hash()
        seed = next(p for p in DEFAULT_PLAN_SEEDS if p["code"] == plan_code)
        return self.key_mgr.sign_license_payload(
            {
                "v": 1,
                "account_id": 10,
                "phone": "09123456789",
                "full_name": "مربی تست",
                "device_id": 1,
                "hwid_hash": hwid_hash or local_hash,
                "device_name": "Laptop-1",
                "subscription_id": 55,
                "state": status,
                "plan_code": plan_code,
                "plan_title_fa": seed["title_fa"],
                "star_color": seed["star_color"],
                "period_code": "monthly",
                "max_devices": seed["max_devices"],
                "is_read_only": False,
                "starts_at": (expires_at - timedelta(days=30)).isoformat(),
                "expires_at": expires_at.isoformat(),
                "grace_until": grace_until.isoformat(),
                "server_time": datetime.now(timezone.utc).isoformat(),
                "features": seed["features"],
            }
        )

    def test_01_ed25519_offline_persistence_and_tamper_rejection(self):
        svc = self._make_client_service("t1")
        ok, _ = svc.request_otp("09121110001")
        self.assertTrue(ok)
        otp_code = self.sms.sent[-1][1]
        ok_v, _ = svc.verify_otp("09121110001", otp_code, full_name="تست کلاینت")
        self.assertTrue(ok_v)
        ok_act, act_data = svc.activate_current_device("MyGymLaptop")
        self.assertTrue(ok_act, act_data)

        # Reload offline from persisted state -> valid 5-day Gold Trial
        svc2 = self._make_client_service("t1")
        st = svc2.get_effective_state()
        self.assertEqual(st["state"], "trial")
        self.assertEqual(st["plan_code"], "gold")
        self.assertEqual(st["days_remaining"], 5)
        self.assertTrue(svc2.has_feature("sms_panel"))

        # Tampering local HMAC envelope invalidates state safely
        p_a = self.tmp_dir / "state_t1_a.json"
        p_b = self.tmp_dir / "state_t1_b.json"
        for p in (p_a, p_b):
            env = json.loads(p.read_text(encoding="utf-8"))
            env["data"]["last_seen_utc_ts"] = 100.0
            p.write_text(json.dumps(env), encoding="utf-8")

        svc_tampered = self._make_client_service("t1", mode="strict")
        st_tampered = svc_tampered.get_effective_state()
        self.assertEqual(st_tampered["state"], "unactivated_strict")
        self.assertTrue(st_tampered["is_read_only"])

        # Token issued for a DIFFERENT machine HWID fails verification
        other_tok = self._sign_synthetic_token(
            "gold",
            datetime.now(timezone.utc) + timedelta(days=10),
            datetime.now(timezone.utc) + timedelta(days=11),
            hwid_hash="F" * 64,
        )
        svc_other = self._make_client_service("other_pc", mode="strict")
        svc_other._state["license_token"] = other_tok
        self.assertEqual(svc_other.get_effective_state()["state"], "unactivated_strict")
        self.assertFalse(svc_other.can_write())

        # Direct verify_signed_license_token detects 1-char signature/payload tamper
        decoded = verify_signed_license_token(other_tok, self.key_mgr.public_key_b64)
        self.assertEqual(decoded["plan_code"], "gold")
        with self.assertRaises(ValueError):
            verify_signed_license_token(other_tok[:-1] + ("A" if other_tok[-1] != "A" else "B"), self.key_mgr.public_key_b64)

    def test_02_anti_clock_tamper_blocks_date_rollback(self):
        base = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        tok = self._sign_synthetic_token(
            "silver",
            expires_at=base + timedelta(days=10),
            grace_until=base + timedelta(days=11),
        )
        svc = self._make_client_service("clock", mode="strict")
        svc._state["license_token"] = tok
        # Anchor reached Day 12 (past Grace Day!)
        svc._state["last_seen_utc_ts"] = (base + timedelta(days=12)).timestamp()

        # Even if Windows clock is rolled back to Day 3, effective_now stays >= Day 12!
        st_rolled_back = svc.get_effective_state(now=base + timedelta(days=3))
        self.assertTrue(st_rolled_back["clock_tampered"])
        self.assertEqual(st_rolled_back["state"], "expired_readonly")
        self.assertTrue(st_rolled_back["is_read_only"])
        self.assertFalse(svc.can_write(now=base + timedelta(days=3)))

    def test_03_tier_feature_gating_grace_day_readonly_and_dev_bypass(self):
        now = datetime.now(timezone.utc)

        # Bronze: workout/nutrition + cloud_sync_latest + sms_panel ON, accounting OFF
        svc_b = self._make_client_service("bronze")
        svc_b._state["license_token"] = self._sign_synthetic_token(
            "bronze", now + timedelta(days=20), now + timedelta(days=21)
        )
        self.assertTrue(svc_b.has_feature("cloud_sync_latest"))
        self.assertFalse(svc_b.has_feature("accounting"))
        self.assertTrue(svc_b.has_feature("sms_panel"))
        self.assertTrue(svc_b.can_write())

        # Silver Grace Day (expires_at passed by 5h, still within 24h grace_until): Silver features remain intact!
        svc_s = self._make_client_service("silver_grace")
        svc_s._state["license_token"] = self._sign_synthetic_token(
            "silver", now - timedelta(hours=5), now + timedelta(hours=19)
        )
        st_g = svc_s.get_effective_state(now=now)
        self.assertEqual(st_g["state"], "grace_day")
        self.assertEqual(st_g["grace_hours_remaining"], 19)
        self.assertFalse(st_g["is_read_only"])
        self.assertTrue(svc_s.has_feature("accounting", now=now))
        self.assertTrue(svc_s.has_feature("custom_branding", now=now))
        self.assertTrue(svc_s.has_feature("sms_panel", now=now))

        # Expired beyond grace day -> Read-Only blocks writes & modules
        st_exp = svc_s.get_effective_state(now=now + timedelta(hours=20))
        self.assertEqual(st_exp["state"], "expired_readonly")
        self.assertTrue(st_exp["is_read_only"])
        self.assertFalse(svc_s.can_write(now=now + timedelta(hours=20)))

        # Developer bypass unlocks everything even if state is strict/expired
        CurrentUser.set(User(id=1, username="Abolfazl", role="admin", password_hash="x"))
        self.assertTrue(svc_s.get_effective_state(now=now + timedelta(hours=20))["is_developer_bypass"])
        self.assertTrue(svc_s.can_write(now=now + timedelta(hours=20)))
        self.assertTrue(svc_s.has_feature("sms_panel", now=now + timedelta(hours=20)))

    def test_04_e2e_device_cap_self_service_switch_and_remote_kick(self):
        phone = "09128880011"
        self._grant_plan_via_server(phone, "bronze", days=30)  # max_devices = 1

        # Device 1 logs in and activates
        svc1 = self._make_client_service("pc1")
        svc1._raw_hwid = "PHASE4-CLIENT-PC-001"
        svc1.request_otp(phone)
        svc1.verify_otp(phone, self.sms.sent[-1][1], include_hwid=False)
        ok1, _ = svc1.activate_current_device("Gym-PC")
        self.assertTrue(ok1)

        # Device 2 logs in -> 409 DEVICE_LIMIT_REACHED with Gym-PC in active_devices
        svc2 = self._make_client_service("pc2")
        svc2._raw_hwid = "PHASE4-CLIENT-PC-002"
        svc2.login_with_password if False else None
        # Request OTP after clearing/wait? Use a different client IP header or verify via existing API:
        # Call service directly on DB? Even simpler: grant a fresh session via server or use verify_otp after 2nd OTP with X-Forwarded-For or directly from svc2 sharing account:
        svc2._state["session_token"] = svc1._state["session_token"]
        ok2, res2 = svc2.activate_current_device("Home-Laptop")
        self.assertFalse(ok2)
        self.assertEqual(res2["code"], "DEVICE_LIMIT_REACHED")
        self.assertEqual(len(res2["active_devices"]), 1)

        # Self-service deactivate Gym-PC from Device 2, then activate Home-Laptop
        dev1_id = res2["active_devices"][0]["id"]
        ok_deact, _ = svc2.deactivate_device(dev1_id)
        self.assertTrue(ok_deact)
        ok2_after, _ = svc2.activate_current_device("Home-Laptop")
        self.assertTrue(ok2_after)

        # Device 1 sends heartbeat -> receives 403 DEVICE_DEACTIVATED and clears its local license_token
        ok_hb, hb_data = svc1.send_heartbeat()
        self.assertFalse(ok_hb)
        self.assertEqual(hb_data["code"], "DEVICE_DEACTIVATED")
        self.assertNotIn("license_token", svc1._state)

    def test_05_connectivity_bar_offline_and_auto_hide_3s(self):
        bar = ConnectivityBar(auto_hide_ms=80)
        self.assertFalse(bar.isVisible())
        self.assertEqual(bar.current_state, "hidden")

        # Initial online does not flash banner
        bar.set_online(True)
        self.assertFalse(bar.isVisible())

        # Offline -> stays visible persistently
        bar.set_online(False)
        self.assertTrue(bar.isVisible())
        self.assertEqual(bar.current_state, "offline")
        self.assertIn("اتصال اینترنت برقرار نیست", bar.lbl_status.text())

        # Back online -> turns green then auto-hides after timer
        bar.set_online(True)
        self.assertTrue(bar.isVisible())
        self.assertEqual(bar.current_state, "online")
        self.assertIn("اتصال اینترنت برقرار شد", bar.lbl_status.text())

        deadline = time.time() + 1.0
        while time.time() < deadline and bar.isVisible():
            self.app.processEvents()
            time.sleep(0.02)
        self.assertFalse(bar.isVisible())
        self.assertEqual(bar.current_state, "hidden")

    def test_06_subscription_header_bar_states_and_visual_qa_captures(self):
        qa_dir = Path(
            r"C:\Users\user\.gemini\antigravity\brain\4b6897a3-c508-4ec6-8c8a-20cd600f30a6\scratch\phase4_qa"
        )
        qa_dir.mkdir(parents=True, exist_ok=True)

        bar = SubscriptionHeaderBar()
        bar.resize(980, 32)

        # Capture & assert multiple states
        samples = [
            ("bar_trial.png", {"state": "trial", "plan_title_fa": "طلایی", "star_color": "gold", "days_remaining": 5, "warning_level": "none"}, "۵ روز مانده"),
            ("bar_bronze_3d.png", {"state": "active", "plan_title_fa": "برنزی", "star_color": "bronze", "days_remaining": 2, "warning_level": "3_days"}, "۲ روز تا پایان اشتراک"),
            ("bar_silver_grace.png", {"state": "grace_day", "plan_title_fa": "نقره‌ای", "star_color": "silver", "days_remaining": 0, "grace_hours_remaining": 18, "warning_level": "grace_day"}, "مهلت ارفاقی"),
            ("bar_readonly.png", {"state": "expired_readonly", "plan_title_fa": "نقره‌ای", "star_color": "none", "days_remaining": 0, "warning_level": "expired"}, "تمدید اشتراک"),
        ]
        for fname, state_dict, expected_substr in samples:
            bar.apply_state(state_dict)
            self.app.processEvents()
            combined = bar.lbl_status.text() + " " + bar.btn_action.text()
            self.assertIn(expected_substr, combined)
            bar.grab().save(str(qa_dir / fname))

        # Capture offline ConnectivityBar and LicenseActivationDialog visual renders
        cbar = ConnectivityBar()
        cbar.resize(980, 28)
        cbar.set_online(False)
        self.app.processEvents()
        cbar.grab().save(str(qa_dir / "connectivity_offline.png"))

        from nemov.utils.theme_manager import ThemeManager

        svc = self._make_client_service("dlg_qa")
        prev_user = CurrentUser.get()
        try:
            CurrentUser.set(User(id=9, username="mehrab", full_name="محراب حاجی‌پور", phone="۰۹۱۲۳۴۵۶۷۸۹", role="trainer"))
            ThemeManager.apply_theme("crimson_fury", self.app)
            dlg = LicenseActivationDialog(license_service=svc)
            self.assertFalse(hasattr(dlg, "btn_tab_pass"))
            self.assertFalse(hasattr(dlg, "txt_pass"))
            self.assertEqual(dlg.txt_phone.text(), "09123456789")
            self.assertEqual(dlg.txt_name.text(), "محراب حاجی‌پور")

            # Boundary checks: empty OTP / empty phone rejected gracefully
            dlg._do_submit()
            self.assertIn("کد تایید", dlg.lbl_msg.text())
            dlg.txt_phone.setText("")
            dlg._do_send_otp()
            self.assertIn("شماره موبایل", dlg.lbl_msg.text())
            dlg.txt_phone.setText("09123456789")
            dlg.lbl_msg.setText("")

            self.assertIn("#2563EB", dlg.btn_send_otp.styleSheet())
            dlg.show()
            self.app.processEvents()
            dlg.grab().save(str(qa_dir / "activation_dialog_dark.png"))
            dlg.close()

            ThemeManager.apply_theme("olympic_white", self.app)
            dlg_light = LicenseActivationDialog(license_service=svc)
            self.assertIn("#2563EB", dlg_light.btn_send_otp.styleSheet())
            dlg_light.show()
            self.app.processEvents()
            dlg_light.grab().save(str(qa_dir / "activation_dialog_light.png"))
            dlg_light.close()
        finally:
            ThemeManager.apply_theme("crimson_fury", self.app)
            CurrentUser._user = prev_user

        dm_dlg = DeviceManagerDialog(
            license_service=svc,
            devices_payload={
                "max_devices": 2,
                "switches_used_this_month": 1,
                "switches_limit_per_month": 5,
                "active_devices": [
                    {"id": 1, "device_name": "لپ‌تاپ باشگاه نِمو", "os_info": "Windows 11"},
                    {"id": 2, "device_name": "لپ‌تاپ منزل", "os_info": "Windows 10"},
                ],
            },
        )
        dm_dlg.show()
        self.app.processEvents()
        self.assertIn("۲ از ۲", dm_dlg.lbl_quota.text())
        dm_dlg.grab().save(str(qa_dir / "device_manager.png"))
        dm_dlg.close()

    def test_07_main_window_tier_gating_and_readonly_preserves_dashboard(self):
        now = datetime.now(timezone.utc)
        svc = self._make_client_service("mw", mode="strict")
        svc._state["license_token"] = self._sign_synthetic_token(
            "bronze", now + timedelta(days=20), now + timedelta(days=21)
        )
        LicenseService._instance = svc

        CurrentUser.set(User(id=2, username="coach_ali", role="trainer", password_hash="x"))
        with patch("nemov.services.backup_service.create_local_backup", return_value=None), \
             patch("nemov.services.autosave_service.AutoSaveManager.flush_local_sync", return_value=None):
            win = MainWindow()
            try:
                self.assertEqual(win.stack.currentIndex(), 0)
                self.assertTrue(hasattr(win, "connectivity_bar"))
                self.assertTrue(hasattr(win, "subscription_bar"))
                # Active with 20 days remaining keeps top bar hidden and displays status in Sidebar Pattern C chip
                self.assertTrue(win.subscription_bar.isHidden())
                self.assertIn("برنزی", win.sidebar.btn_sub_status.text())
                self.assertIn("برنزی", win.subscription_bar.lbl_status.text())

                # Bronze blocks accounting with upgrade message box, but allows sms panel
                with patch.object(QMessageBox, "exec", return_value=0) as mock_box:
                    win.switch_page("accounting")
                    self.assertEqual(mock_box.call_count, 1)
                    self.assertEqual(win.stack.currentIndex(), 0)

                    win.switch_page("sms")
                    self.assertEqual(mock_box.call_count, 1)

                # Expired Read-Only shows urgent top banner + updates Sidebar chip, blocks workout editor & add_member
                svc._state["license_token"] = self._sign_synthetic_token(
                    "silver", now - timedelta(days=3), now - timedelta(days=2)
                )
                win.refresh_license_status_ui()
                self.assertFalse(win.subscription_bar.isHidden())
                self.assertIn("منقضی شده", win.subscription_bar.lbl_status.text())
                self.assertIn("منقضی", win.sidebar.btn_sub_status.text())
                self.assertEqual(win.subscription_bar.btn_action.text(), "تمدید اشتراک")

                with patch.object(QMessageBox, "exec", return_value=0) as mock_ro:
                    win.handle_dashboard_navigation("add_member")
                    self.assertEqual(mock_ro.call_count, 1)
                    win.switch_page("workouts")
                    self.assertEqual(mock_ro.call_count, 2)
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
