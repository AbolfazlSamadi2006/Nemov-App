"""Unit and offscreen visual QA tests for ChangePhoneDialog and BackupView OTP integration."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.services.sms_service import SmsService
from nemov.utils.theme_manager import ThemeManager
from nemov.views.backup_view import BackupView
from nemov.views.components.change_phone_dialog import ChangePhoneDialog, _SendPhoneOtpWorker

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089\scratch\change_phone_qa"
)


class TestChangePhoneOtpDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 11))

    def setUp(self):
        self._svg_patch = patch.object(ThemeManager, "update_svg_arrows", return_value=None)
        self._svg_patch.start()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()
        self._svg_patch.stop()

    def test_01_validation_rejects_empty_invalid_and_same_phone_without_sending(self):
        dlg = ChangePhoneDialog(current_phone="09123456789", trainer_name="مربی تست")
        try:
            with (
                patch.object(_SendPhoneOtpWorker, "start") as mock_start,
                patch("nemov.views.components.change_phone_dialog.get_remaining_cooldown", return_value=0),
            ):
                for bad_val in ("", "   ", "12345", "02144556677", "09123456789", "۰۹۱۲۳۴۵۶۷۸۹"):
                    dlg.txt_new_phone.setText(bad_val)
                    dlg._on_send_otp_clicked()
                    self.assertFalse(dlg.lbl_status.isHidden())
                    self.assertFalse(dlg.txt_otp.isEnabled())
                mock_start.assert_not_called()
        finally:
            dlg.close()
            dlg.deleteLater()

    def test_02_send_otp_live_countdown_cooldown_and_verify_persian_digits(self):
        dlg = ChangePhoneDialog(current_phone="09123456789", trainer_name="مربی تست")
        try:
            with patch("nemov.views.components.change_phone_dialog.get_remaining_cooldown", return_value=0):
                # Enter new number using Persian digits
                dlg.txt_new_phone.setText("۰۹۱۲۹۸۷۶۵۴۳")

                def _sync_send(worker_self):
                    worker_self.finished_signal.emit(True, "کد ارسال شد", worker_self.phone)

                with patch.object(_SendPhoneOtpWorker, "start", _sync_send):
                    dlg._on_send_otp_clicked()

                self.assertTrue(dlg.txt_otp.isEnabled())
                self.assertFalse(dlg.btn_send_otp.isEnabled())
                self.assertIn("۶۰", dlg.btn_send_otp.text())
                self.assertTrue(dlg._countdown_timer.isActive())

                # Simulate 1-second tick -> ۵۹
                dlg._on_countdown_tick()
                self.assertIn("۵۹", dlg.btn_send_otp.text())

                # Switching phone unlocks send button & disables verify
                dlg.txt_new_phone.setText("09121112233")
                self.assertTrue(dlg.btn_send_otp.isEnabled())
                self.assertFalse(dlg.btn_verify.isEnabled())

                # Simulate cooldown rejection (429-like message)
                dlg._on_send_otp_finished(False, "لطفاً 42 ثانیه دیگر برای ارسال مجدد کد صبر کنید.", "09121112233")
                self.assertFalse(dlg.btn_send_otp.isEnabled())
                self.assertIn("۴۲", dlg.btn_send_otp.text())
                self.assertIn("۴۲", dlg.lbl_status.text())

                # Switch back to verified target & test OTP verify
                dlg._stop_countdown(reset_label=True)
                dlg.txt_new_phone.setText("09129876543")
                dlg._on_send_otp_finished(True, "ok", "09129876543")
                dlg.txt_otp.setText("۴۸۲۱۹")
                self.assertTrue(dlg.btn_verify.isEnabled())

                with patch.object(SmsService, "verify_otp", side_effect=[(False, "کد اشتباه است"), (True, "ok")]):
                    dlg._on_verify_clicked()
                    self.assertEqual(dlg.verified_phone, "")
                    self.assertIn("کد اشتباه است", dlg.lbl_status.text())

                    dlg._on_verify_clicked()
                    self.assertEqual(dlg.verified_phone, "09129876543")
                    self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
        finally:
            dlg.close()
            dlg.deleteLater()

    def test_03_backup_view_phone_readonly_verified_update_and_unverified_guard(self):
        fake_user = SimpleNamespace(
            id=7,
            username="coach7",
            first_name="علی",
            last_name="رضایی",
            full_name="علی رضایی",
            phone="09123456789",
            email="coach@example.com",
            birth_date_shamsi="1370/01/01",
            photo_path="",
            recovery_code="",
        )
        with (
            patch.object(BackupView, "load_all_data", return_value=None),
            patch.object(BackupView, "load_backups", return_value=None),
        ):
            bv = BackupView()
        try:
            self.assertTrue(bv.txt_phone.isReadOnly())
            self.assertTrue(hasattr(bv, "btn_change_phone"))
            self.assertEqual(bv.btn_change_phone.text(), "تغییر شماره")
            self.assertEqual(bv.btn_change_phone.height(), bv.txt_phone.height())

            # Unverified direct mutation blocked in save_trainer_profile
            bv.txt_username.setText("coach7")
            bv.txt_first_name.setText("علی")
            bv.txt_last_name.setText("رضایی")
            bv.txt_phone.setText("09120009999")
            with (
                patch("nemov.views.backup_view.CurrentUser.get", return_value=fake_user),
                patch("nemov.views.backup_view.update_trainer_profile") as mock_upd,
                patch.object(QMessageBox, "warning") as mock_warn,
            ):
                bv.save_trainer_profile()
                mock_upd.assert_not_called()
                mock_warn.assert_called_once()
                self.assertEqual(bv.txt_phone.text(), "09123456789")

            # Verified flow via ChangePhoneDialog updates DB cleanly
            class _AcceptedDlg:
                verified_phone = "09129876543"

                def __init__(self, **_kwargs):
                    pass

                def exec(self):
                    return QDialog.DialogCode.Accepted

            with (
                patch("nemov.views.backup_view.CurrentUser.get", return_value=fake_user),
                patch("nemov.views.components.change_phone_dialog.ChangePhoneDialog", _AcceptedDlg),
                patch("nemov.views.backup_view.update_trainer_profile") as mock_upd,
                patch.object(bv, "load_all_data") as mock_reload,
                patch.object(QMessageBox, "information") as mock_info,
            ):
                bv.open_change_phone_dialog()
                mock_upd.assert_called_once()
                self.assertEqual(mock_upd.call_args.kwargs["phone"], "09129876543")
                mock_reload.assert_called_once()
                mock_info.assert_called_once()
        finally:
            bv.close()
            bv.deleteLater()

    def test_04_visual_qa_screenshots_dark_and_light(self):
        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        for theme_key, fname in (
            ("crimson_fury", "change_phone_dialog_dark.png"),
            ("olympic_white", "change_phone_dialog_light.png"),
        ):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            dlg = ChangePhoneDialog(current_phone="09123456789", trainer_name="مربی تست")
            try:
                dlg.txt_new_phone.setText("09129876543")
                dlg._on_send_otp_finished(True, "ok", "09129876543")
                dlg.txt_otp.setText("48219")
                dlg.show()
                self.app.processEvents()
                out_path = QA_OUT_DIR / fname
                dlg.grab().save(str(out_path))
                self.assertTrue(out_path.exists() and out_path.stat().st_size > 5_000)
                self.assertTrue(dlg.rect().contains(dlg.btn_send_otp.geometry()))
                self.assertTrue(dlg.rect().contains(dlg.btn_verify.geometry()))
            finally:
                dlg.close()
                dlg.deleteLater()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
