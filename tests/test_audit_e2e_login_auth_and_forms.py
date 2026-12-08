import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config


class TestAuditE2ELoginAuthAndForms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp_path = Path(cls.tmp_dir.name)
        cls.db_path = cls.tmp_path / "e2e_auth_forms.db"

        import nemov.database.connection as db_conn
        from nemov.models.database_models import Base, SystemSetting
        from nemov.auth.authentication import CurrentUser

        cls._orig_engine = db_conn.engine
        cls._orig_session_local = db_conn.SessionLocal
        cls._orig_db_path = config.DB_PATH
        cls._orig_data_dir = config.DATA_DIR
        cls._orig_appdata = config.APPDATA_DATA_DIR
        cls._orig_backups = config.BACKUPS_DIR
        cls._orig_user = getattr(CurrentUser, "_user", None)

        config.DB_PATH = cls.db_path
        config.DATA_DIR = cls.tmp_path
        config.APPDATA_DATA_DIR = cls.tmp_path / "appdata"
        config.BACKUPS_DIR = cls.tmp_path / "backups"
        config.APPDATA_DATA_DIR.mkdir(parents=True, exist_ok=True)
        config.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)

        cls.test_engine = create_engine(
            f"sqlite:///{cls.db_path}",
            echo=False,
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(cls.test_engine)
        db_conn.engine = cls.test_engine
        db_conn.SessionLocal = scoped_session(
            sessionmaker(autocommit=False, autoflush=False, bind=cls.test_engine, expire_on_commit=False)
        )
        db_conn.check_and_migrate_db()

        # Activate app license row safely inside test DB
        s = db_conn.get_session()
        s.add(SystemSetting(key="app_license_active", value="true"))
        s.commit()
        s.close()

    @classmethod
    def tearDownClass(cls):
        import nemov.database.connection as db_conn
        from nemov.auth.authentication import CurrentUser

        try:
            db_conn.SessionLocal.remove()
            cls.test_engine.dispose()
        except Exception:
            pass
        db_conn.engine = cls._orig_engine
        db_conn.SessionLocal = cls._orig_session_local
        config.DB_PATH = cls._orig_db_path
        config.DATA_DIR = cls._orig_data_dir
        config.APPDATA_DATA_DIR = cls._orig_appdata
        config.BACKUPS_DIR = cls._orig_backups
        CurrentUser._user = cls._orig_user
        cls.tmp_dir.cleanup()

    def _patch_env(self):
        from nemov.utils import rate_limiter
        from nemov.utils.hardware_security import HardwareSecurity
        return (
            patch.object(rate_limiter, "_STATE_FILE", self.tmp_path / "e2e_rl.json"),
            patch.object(HardwareSecurity, "save_machine_license_persistent"),
            patch.object(HardwareSecurity, "clear_machine_license_persistent"),
            patch("nemov.auth.authentication.is_app_license_active", return_value=True),
            patch("nemov.views.login_view.is_app_license_active", return_value=True),
        )

    # ------------------------------------------------------------------
    # 1. LoginView -> TrainerRegisterDialog -> PasswordRecoveryDialog -> Login E2E
    # ------------------------------------------------------------------
    def test_01_login_register_recovery_impossible_and_valid_ui_flow(self):
        from nemov.views.login_view import LoginView
        from nemov.views.trainer_register_dialog import TrainerRegisterDialog
        from nemov.views.password_recovery_dialog import PasswordRecoveryDialog
        from nemov.auth.authentication import CurrentUser, authenticate_user
        from nemov.services.sms_service import SmsService
        from nemov.utils import rate_limiter

        CurrentUser.logout()
        rl_file = self.tmp_path / "e2e_rl.json"
        if rl_file.exists():
            rl_file.unlink()

        p_rl, p_hs1, p_hs2, p_lic1, p_lic2 = self._patch_env()
        with p_rl, p_hs1, p_hs2, p_lic1, p_lic2, \
             patch.object(QMessageBox, "warning"), \
             patch.object(QMessageBox, "information"), \
             patch.object(QMessageBox, "critical"):
            rate_limiter.reset_attempts("login:desktop")

            # --- A. TrainerRegisterDialog impossible inputs -> valid creation ---
            reg = TrainerRegisterDialog()
            reg_emitted = []
            reg.registration_success.connect(lambda: reg_emitted.append(True))

            # Empty submission must not accept or register
            reg.do_register()
            self.assertEqual(reg_emitted, [])

            # Invalid phone & impossible Shamsi leap date (1404/12/30)
            reg.txt_first_name.setText("   ")
            reg.txt_last_name.setText("آزمون")
            reg.txt_phone.setText("12345")
            reg.picker_birth_date.set_date("1404/12/30")
            reg._validate_phone()
            reg._validate_birth()
            reg.txt_username.setText("coach_ui_1")
            reg.txt_password.setText("Pass123")
            reg.txt_password_confirm.setText("Mismatch!")
            reg.txt_recovery_code.setText("5566")
            reg.txt_recovery_confirm.setText("5566")
            reg.do_register()
            self.assertEqual(reg_emitted, [])

            # Fix fields with Persian digits & valid Shamsi leap date 1403/12/30 -> must succeed
            reg.txt_first_name.setText("سهراب")
            reg.txt_phone.setText("۰۹۱۲۳۴۵۶۷۸۹")
            reg.picker_birth_date.set_date("1403/12/30")
            reg.txt_email.setText("sohrab@nemov.ir")
            reg.txt_username.setText("CoachUI۱۲")
            reg.txt_password.setText("Pass۱۲۳")
            reg.txt_password_confirm.setText("Pass123")
            reg.txt_recovery_code.setText("۷۷۸۸۹۹")
            reg.txt_recovery_confirm.setText("778899")
            reg.do_register()
            self.assertEqual(reg_emitted, [True])
            self.assertEqual(CurrentUser.get().username, "coachui12")
            reg.deleteLater()

            # Duplicate username blocked cleanly
            reg_dup = TrainerRegisterDialog()
            dup_emitted = []
            reg_dup.registration_success.connect(lambda: dup_emitted.append(True))
            reg_dup.txt_first_name.setText("تکراری")
            reg_dup.txt_last_name.setText("کاربر")
            reg_dup.txt_phone.setText("09129990000")
            reg_dup.txt_username.setText("coachui12")
            reg_dup.txt_password.setText("Abc123")
            reg_dup.txt_password_confirm.setText("Abc123")
            reg_dup.txt_recovery_code.setText("1122")
            reg_dup.txt_recovery_confirm.setText("1122")
            reg_dup.do_register()
            self.assertEqual(dup_emitted, [])
            reg_dup.deleteLater()

            # --- B. LoginView impossible inputs, SQLi, 5000-char, lockout & real login ---
            CurrentUser.logout()
            lv = LoginView()
            lv.show()
            login_ok = []
            lv.login_success.connect(lambda: login_ok.append(True))

            # 1) Empty username
            lv.txt_username.setText("   ")
            lv.txt_password.setText("")
            lv.do_login()
            self.assertEqual(login_ok, [])
            self.assertTrue(lv.lbl_user_error.isVisible())

            # 2) SQLi / XSS / Emoji / 3000-char usernames
            for bad_u in ("' OR 1=1 --", "<script>alert(1)</script>", "🏋️‍♂️🔥", "x" * 3000):
                lv.txt_username.setText(bad_u)
                lv.txt_password.setText("anypass")
                lv.do_login()
                self.assertEqual(login_ok, [])

            # 3) Missing password on real user
            lv.txt_username.setText("CoachUI۱۲")
            lv.txt_password.setText("   ")
            lv.do_login()
            self.assertTrue(lv.lbl_pass_error.isVisible())

            # 4) 5 wrong passwords lock out login:desktop
            for _ in range(5):
                lv.txt_username.setText("coachui12")
                lv.txt_password.setText("WrongPassword!")
                lv.do_login()
            self.assertGreater(rate_limiter.get_remaining_cooldown("login:desktop"), 0)

            # Even valid password must be blocked while locked out
            lv.txt_password.setText("Pass123")
            lv.do_login()
            self.assertEqual(login_ok, [])

            # 5) Reset cooldown -> login succeeds via UI with Persian digits
            rate_limiter.reset_attempts("login:desktop")
            lv.login_lock_countdown = 0
            if lv.login_lock_timer.isActive():
                lv.login_lock_timer.stop()
            lv.txt_username.setText("CoachUI۱۲")
            lv.txt_password.setText("Pass۱۲۳")
            lv.do_login()
            self.assertEqual(login_ok, [True])
            self.assertEqual(CurrentUser.get().username, "coachui12")
            lv.deleteLater()

            # --- C. PasswordRecoveryDialog (offline secret + mocked SMS OTP) ---
            CurrentUser.logout()
            prd = PasswordRecoveryDialog()
            rec_ok = []
            prd.recovery_success.connect(lambda: rec_ok.append(True))

            # Wrong secret fails cleanly
            prd.switch_mode(1)
            prd.txt_phone.setText("09123456789")
            prd.txt_recovery_code.setText("000000")
            prd.do_verify_secret()
            self.assertTrue(prd.txt_recovery_code.isEnabled())

            # Valid phone + Persian-digit recovery code advances to Step 2 and resets password
            prd.txt_recovery_code.setText("۷۷۸۸۹۹")
            prd.do_verify_secret()
            self.assertFalse(prd.txt_recovery_code.isEnabled())
            prd.txt_new_password.setText("ResetPass۹۹")
            prd.do_reset_and_login()
            self.assertEqual(rec_ok, [True])
            self.assertIsNotNone(authenticate_user("coachui12", "ResetPass99"))
            prd.deleteLater()

            # SMS OTP full UI send -> wrong OTP -> valid Persian OTP flow
            SmsService._otp_cache.clear()
            prd2 = PasswordRecoveryDialog()
            prd2.switch_mode(0)
            prd2.txt_sms_identity.setText("coachui12")
            with patch.object(SmsService, "send_otp_sms", return_value=(True, "ok", 50)):
                prd2.do_send_sms_otp()
                if getattr(prd2, "otp_thread", None):
                    prd2.otp_thread.wait(3000)
                self.app.processEvents()
            otp = SmsService._otp_cache["09123456789"]["code"]
            prd2.txt_entered_otp.setText("00000")
            prd2.do_verify_sms_otp()
            self.assertTrue(prd2.txt_entered_otp.isEnabled())
            prd2.txt_entered_otp.setText(otp.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")))
            prd2.do_verify_sms_otp()
            self.assertFalse(prd2.txt_entered_otp.isEnabled())
            prd2.deleteLater()

    # ------------------------------------------------------------------
    # 2. MemberFormDialog, ExpenseFormDialog, TuitionPaymentDialog Edge Cases
    # ------------------------------------------------------------------
    def test_02_member_expense_and_tuition_dialogs_boundary_inputs(self):
        from nemov.views.member_form_dialog import MemberFormDialog
        from nemov.views.components.expense_form_dialog import ExpenseFormDialog
        from nemov.views.components.tuition_payment_dialog import TuitionPaymentDialog
        from nemov.services.member_service import MemberService
        from nemov.services.accounting_service import AccountingService
        from nemov.utils.jalali_date import get_today_shamsi, add_days_shamsi

        today = get_today_shamsi()
        p_rl, p_hs1, p_hs2, p_lic1, p_lic2 = self._patch_env()
        with p_rl, p_hs1, p_hs2, p_lic1, p_lic2, \
             patch.object(QMessageBox, "warning"), \
             patch.object(QMessageBox, "information"), \
             patch.object(QMessageBox, "critical"), \
             patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):

            # --- MemberFormDialog ---
            mfd = MemberFormDialog()
            # Empty required fields -> rejected
            mfd.txt_first_name.setText("")
            mfd.txt_last_name.setText("")
            mfd.txt_phone.setText("")
            mfd.save()
            self.assertEqual(len(MemberService.get_all_members()), 0)

            # Invalid height/weight edge values (300 max clamp, 0->None) & valid Persian phone + dates
            mfd.txt_first_name.setText("کیوان")
            mfd.txt_last_name.setText("قهرمان 🔥")
            mfd.txt_phone.setText("۰۹۱۳۱۱۱۲۲۳۳")
            mfd.spin_height.setValue(0.0)
            mfd.spin_weight.setValue(78.5)
            mfd.picker_start.set_date(today)
            mfd.picker_expire.set_date(add_days_shamsi(today, 30))
            mfd.txt_tuition_fee.setText("۱,۵۰۰,۰۰۰")
            mfd.txt_notes.setText("'; DROP TABLE members; -- یادداشت")
            mfd.save()

            members = MemberService.get_all_members()
            self.assertEqual(len(members), 1)
            self.assertEqual(members[0].phone, "09131112233")
            self.assertIsNone(members[0].height_cm)
            self.assertAlmostEqual(members[0].tuition_fee, 1500000.0)
            mfd.deleteLater()

            # --- ExpenseFormDialog impossible inputs -> valid ---
            efd = ExpenseFormDialog()
            efd.txt_title.setText("   ")
            efd.txt_amount.setText("0")
            efd.save_expense()
            self.assertEqual(len(AccountingService.get_transactions(transaction_type="expense")), 0)

            efd.txt_title.setText("خرید تردمیل جدید")
            efd.txt_amount.setText("-5000")
            efd.save_expense()
            self.assertEqual(len(AccountingService.get_transactions(transaction_type="expense")), 0)

            efd.txt_amount.setText("۲,۵۰۰,۰۰۰")
            efd.date_picker.set_date("1404/12/30")  # Impossible non-leap date
            efd.save_expense()
            self.assertEqual(len(AccountingService.get_transactions(transaction_type="expense")), 0)

            efd.date_picker.set_date(today)
            efd.save_expense()
            exps = AccountingService.get_transactions(transaction_type="expense")
            self.assertEqual(len(exps), 1)
            self.assertAlmostEqual(exps[0]["amount"], 2500000.0)
            efd.deleteLater()

            # --- TuitionPaymentDialog impossible inputs -> valid ---
            tpd = TuitionPaymentDialog(member_id=members[0].id)
            tpd.txt_amount.setText("abc")
            tpd.save_payment()
            self.assertEqual(len(AccountingService.get_transactions(transaction_type="income")), 0)

            tpd.txt_amount.setText("۱,۸۰۰,۰۰۰")
            tpd.date_picker.set_date(today)
            tpd.save_payment()
            incomes = AccountingService.get_transactions(transaction_type="income")
            self.assertEqual(len(incomes), 1)
            self.assertAlmostEqual(incomes[0]["amount"], 1800000.0)
            tpd.deleteLater()


if __name__ == "__main__":
    unittest.main()
