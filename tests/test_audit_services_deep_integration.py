import os
import sys
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config


class _FakeHttpResp:
    def __init__(self, payload: dict, status: int = 200):
        self._data = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestAuditServicesDeepIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp_path = Path(cls.tmp_dir.name)
        cls.db_path = cls.tmp_path / "services_audit.db"

        import nemov.database.connection as db_conn
        from nemov.models.database_models import Base
        from nemov.auth.authentication import CurrentUser

        cls._orig_engine = db_conn.engine
        cls._orig_session_local = db_conn.SessionLocal
        cls._orig_db_path = config.DB_PATH
        cls._orig_data_dir = config.DATA_DIR
        cls._orig_appdata = config.APPDATA_DATA_DIR
        cls._orig_backups = config.BACKUPS_DIR
        cls._orig_branding = config.BRANDING_DIR
        cls._orig_user = getattr(CurrentUser, "_user", None)

        (cls.tmp_path / "backups").mkdir(parents=True, exist_ok=True)
        (cls.tmp_path / "branding").mkdir(parents=True, exist_ok=True)
        (cls.tmp_path / "appdata").mkdir(parents=True, exist_ok=True)

        config.DB_PATH = cls.db_path
        config.DATA_DIR = cls.tmp_path
        config.APPDATA_DATA_DIR = cls.tmp_path / "appdata"
        config.BACKUPS_DIR = cls.tmp_path / "backups"
        config.BRANDING_DIR = cls.tmp_path / "branding"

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
        config.BRANDING_DIR = cls._orig_branding
        CurrentUser._user = cls._orig_user
        cls.tmp_dir.cleanup()

    # ------------------------------------------------------------------
    # 1. Authentication lifecycle + trainer isolation + cascading delete
    # ------------------------------------------------------------------
    def test_01_authentication_register_login_recovery_update_delete(self):
        from nemov.auth import authentication as auth
        from nemov.utils.hardware_security import HardwareSecurity

        auth.CurrentUser.logout()
        self.assertIsNone(auth.CurrentUser.get())
        self.assertFalse(auth.CurrentUser.is_admin())

        # License check mocked safely to avoid mutating HKCU registry of developer PC
        with patch.object(HardwareSecurity, "save_machine_license_persistent"), \
             patch.object(HardwareSecurity, "clear_machine_license_persistent"), \
             patch.object(HardwareSecurity, "get_persistent_machine_signature", return_value=None):
            auth.set_app_license_active(True)
            self.assertTrue(auth.is_app_license_active())

        t1 = auth.register_trainer(
            first_name="مهدی",
            last_name="رضایی",
            phone="۰۹۱۲۱۲۳۴۵۶۷",
            birth_date_shamsi="1372/05/12",
            username="Mehdi۱۲",
            password="Secret۱۲۳",
            recovery_code="۹۸۷۶۵۴",
            email="  MEHDI@Example.COM ",
        )
        self.assertEqual(t1.username, "mehdi12")
        self.assertEqual(t1.phone, "09121234567")
        self.assertEqual(t1.email, "mehdi@example.com")
        self.assertTrue(auth.check_username_exists("MEHDI۱۲"))

        # Duplicate username must fail
        with self.assertRaises(ValueError):
            auth.register_trainer("علی", "تست", "09120001122", "1370/01/01", "mehdi12", "abc", "111")

        # Login with Persian/ASCII digit equivalence
        logged = auth.authenticate_user("MEHDI۱۲", "Secret123")
        self.assertIsNotNone(logged)
        self.assertEqual(auth.CurrentUser.get_id(), t1.id)
        self.assertTrue(auth.CurrentUser.is_trainer())
        self.assertFalse(auth.CurrentUser.is_admin())

        # Wrong password
        self.assertIsNone(auth.authenticate_user("mehdi12", "WrongPass"))

        # Recovery lookup by email, phone, and recovery code
        self.assertEqual(auth.find_user_by_email_or_phone("mehdi@example.com").id, t1.id)
        self.assertEqual(auth.find_user_by_email_or_phone("۰۹۱۲۱۲۳۴۵۶۷").id, t1.id)
        self.assertIsNone(auth.find_user_by_email_or_phone(""))
        self.assertIsNotNone(auth.verify_recovery_credentials("09121234567", "۹۸۷۶۵۴"))
        self.assertIsNone(auth.verify_recovery_credentials("09121234567", "000000"))

        # Update trainer profile
        self.assertTrue(auth.update_trainer_profile(t1.id, "مهدی جدید", "رضایی", "09129998877", "1372/05/12", "", "mehdi_new", new_password="NewPass456"))
        self.assertIsNotNone(auth.authenticate_user("mehdi_new", "NewPass456"))
        self.assertIn("mehdi_new", [x["username"] for x in auth.get_all_trainers()])

        # Delete trainer with mocked cloud delete
        with patch("urllib.request.urlopen", return_value=_FakeHttpResp({"success": True})):
            self.assertTrue(auth.delete_trainer_account(t1.id))
        self.assertFalse(auth.check_username_exists("mehdi_new"))

        # Dev info roundtrip
        dev = auth.get_developer_info()
        self.assertIn("phone", dev)

    # ------------------------------------------------------------------
    # 2. MemberService CRUD, search, scoping, health, docs, alerts
    # ------------------------------------------------------------------
    def test_02_member_service_crud_archive_scoping_and_docs(self):
        from nemov.auth import authentication as auth
        from nemov.services.member_service import MemberService
        from nemov.utils.jalali_date import get_today_shamsi, add_days_shamsi

        trainer = auth.register_trainer("آرش", "مربی", "09131112233", "1374/01/01", "arash_tr", "pass1", "12345")
        auth.CurrentUser.set(trainer)

        today = get_today_shamsi()
        future_2 = add_days_shamsi(today, 1)
        past_10 = add_days_shamsi(today, -10)
        bday_today = f"1375/{today[5:]}"

        m_active = MemberService.create_member({
            "first_name": "رضا",
            "last_name": "کریمی",
            "phone": "۰۹۱۱۱۱۱۲۲۳۳",
            "gender": "male",
            "birth_date_shamsi": bday_today,
            "height_cm": 180,
            "initial_weight_kg": 82,
            "membership_start_shamsi": today,
            "membership_expire_shamsi": future_2,
            "tuition_fee": 800000,
        })
        self.assertEqual(m_active.status, "active")
        self.assertEqual(m_active.phone, "09111112233")

        m_exp = MemberService.create_member({
            "first_name": "نرگس",
            "last_name": "احمدی",
            "phone": "09112223344",
            "gender": "female",
            "membership_start_shamsi": past_10,
            "membership_expire_shamsi": past_10,
        })
        self.assertEqual(m_exp.status, "expired")

        m_arch = MemberService.create_member({
            "first_name": "بیژن",
            "last_name": "بایگانی",
            "phone": "09113334455",
            "membership_start_shamsi": "",
            "status": "archived",
        })
        self.assertEqual(m_arch.status, "archived")

        # SQL-like special chars must not crash search
        res_special = MemberService.get_all_members(search_query="رضا%' OR 1=1--")
        self.assertEqual(res_special, [])

        self.assertEqual(len(MemberService.get_all_members(status_filter="expiring_soon")), 1)
        self.assertEqual(len(MemberService.get_all_members(status_filter="expired")), 1)
        self.assertEqual(len(MemberService.get_all_members(status_filter="archived")), 1)

        # Upcoming alerts
        bdays = MemberService.get_upcoming_birthday_members(days_ahead=1, include_today=True)
        self.assertTrue(any(m.id == m_active.id for m, _ in bdays))
        exps = MemberService.get_upcoming_expiration_members(days_ahead=1)
        self.assertTrue(any(m.id == m_active.id for m, _ in exps))

        # Health record & medical documents
        hr = MemberService.update_health_record(m_active.id, {"knee_injury": True, "has_allergy": True, "allergy_details": "پنی‌سیلین"})
        self.assertTrue(hr.knee_injury)
        self.assertTrue(hr.has_allergy)
        self.assertEqual(MemberService.get_health_record(m_active.id).allergy_details, "پنی‌سیلین")

        doc = MemberService.add_medical_document(m_active.id, "آزمایش خون", ["a.jpg", "b.jpg"], "یادداشت")
        self.assertEqual(len(MemberService.get_medical_documents(m_active.id)), 1)
        self.assertTrue(MemberService.delete_medical_document(doc.id))
        self.assertFalse(MemberService.delete_medical_document(999999))

        # Update & delete non-existent member check
        with self.assertRaises(ValueError):
            MemberService.update_member(999999, {"first_name": "X"})
        self.assertFalse(MemberService.delete_member(999999))

    # ------------------------------------------------------------------
    # 3. WorkoutService & AssessmentService & NotificationService
    # ------------------------------------------------------------------
    def test_03_workout_assessment_and_notification_services(self):
        from nemov.services.member_service import MemberService
        from nemov.services.workout_service import WorkoutService
        from nemov.services.assessment_service import AssessmentService
        from nemov.services.notification_service import NotificationService

        members = MemberService.get_all_members(status_filter="active")
        member = members[0]

        ex = WorkoutService.create_exercise({
            "name_fa": "اسکوات هالتر",
            "primary_muscle": "legs_front",
            "equipment": "هالتر",
            "contraindications": "knee_injury",
            "is_custom": True,
        })
        WorkoutService.update_exercise(ex.id, {"description": "فرم صحیح کمر صاف"})
        with self.assertRaises(ValueError):
            WorkoutService.update_exercise(999999, {"description": "nope"})

        # Plan with both linked exercise and custom unlisted exercise
        plan = WorkoutService.create_workout_plan(
            {"title": "حجمی آزمایشی", "goal": "hypertrophy", "days_per_week": 2},
            [
                {
                    "day_number": 1,
                    "day_title": "روز پا",
                    "exercises": [
                        {"exercise_id": ex.id, "sets": 4, "reps": "10", "rest_seconds": 90},
                        {"custom_exercise_name": "حرکت اختصاصی موقت", "sets": 3, "reps": "12"},
                    ],
                }
            ],
        )
        # Unlisted exercises excluded by default, included with include_unlisted=True
        listed_names = [e.name_fa for e in WorkoutService.get_all_exercises()]
        all_names = [e.name_fa for e in WorkoutService.get_all_exercises(include_unlisted=True)]
        self.assertIn("اسکوات هالتر", listed_names)
        self.assertNotIn("حرکت اختصاصی موقت", listed_names)
        self.assertIn("حرکت اختصاصی موقت", all_names)

        # Health contraindication warning should detect knee_injury
        scored = WorkoutService.get_relevant_plans_for_member(member.id)
        plan_entry = next(x for x in scored if x["plan"].id == plan.id)
        self.assertFalse(plan_entry["is_safe"])
        self.assertGreaterEqual(len(plan_entry["warnings"]), 1)

        # Assign & update & delete assignment
        asgn = WorkoutService.assign_plan_to_member(member.id, plan.id)
        self.assertEqual(WorkoutService.get_active_assignment(member.id).id, asgn.id)
        WorkoutService.update_workout_plan(plan.id, {"title": "حجمی آپدیت"}, [{"day_number": 1, "day_title": "پا جدید", "exercises": [{"exercise_id": ex.id, "sets": 3, "reps": "12"}]}])
        self.assertEqual(WorkoutService.get_plan_by_id(plan.id).title, "حجمی آپدیت")
        self.assertTrue(WorkoutService.delete_workout_assignment(asgn.id))
        self.assertTrue(WorkoutService.delete_exercise(ex.id))

        # Assessments compare + update + delete
        a1 = AssessmentService.add_assessment(member.id, {"height_cm": 180, "weight_kg": 85, "body_fat_percentage": 20.0})
        a2 = AssessmentService.add_assessment(member.id, {"height_cm": 180, "weight_kg": 82, "body_fat_percentage": 17.5})
        cmp_res = AssessmentService.compare_assessments(a1.id, a2.id)
        self.assertIsNotNone(cmp_res)
        self.assertEqual(cmp_res["diff"]["weight_diff"], -3.0)
        self.assertAlmostEqual(cmp_res["diff"]["fat_diff"], -2.5, places=1)
        self.assertIsNone(AssessmentService.compare_assessments(a1.id, 999999))
        self.assertTrue(AssessmentService.update_assessment(a2.id, {"weight_kg": 81.5}))
        self.assertFalse(AssessmentService.update_assessment(999999, {"weight_kg": 80}))
        self.assertTrue(AssessmentService.delete_assessment(a1.id))

        # Notifications sync -> mark read -> soft delete
        bdays_u, exps_u = NotificationService.sync_and_get_unread_sidebar_notifications()
        self.assertGreaterEqual(len(bdays_u) + len(exps_u), 1)
        hist = NotificationService.get_history()
        self.assertGreaterEqual(len(hist), 1)
        self.assertGreaterEqual(NotificationService.mark_all_as_read(), 1)
        self.assertEqual(NotificationService.delete_by_ids([]), 0)
        self.assertGreaterEqual(NotificationService.delete_all_history(), 1)

    # ------------------------------------------------------------------
    # 4. NutritionService & AccountingService edge cases
    # ------------------------------------------------------------------
    def test_04_nutrition_and_accounting_services(self):
        from nemov.services.member_service import MemberService
        from nemov.services.nutrition_service import NutritionService
        from nemov.services.accounting_service import AccountingService
        from nemov.utils.jalali_date import get_today_shamsi

        member = MemberService.get_all_members(status_filter="active")[0]
        today = get_today_shamsi()

        food = NutritionService.create_food({
            "name_fa": "سینه مرغ گریل",
            "category": "protein",
            "unit": "۱۰۰ گرم",
            "calories": 165,
            "protein_g": 31,
            "carbs_g": 0,
            "fat_g": 3.6,
        })
        NutritionService.update_food(food.id, {"calories": 170})
        with self.assertRaises(ValueError):
            NutritionService.update_food(999999, {"calories": 100})

        nplan = NutritionService.create_nutrition_plan(
            {"title": "رژیم کات", "target_calories": 2200},
            [{"meal_name": "lunch", "items": [{"food_id": food.id, "amount": 2.0, "unit": "۱۰۰ گرم"}, {"custom_food_name": "سبزیجات"}]}],
        )
        nasgn = NutritionService.assign_nutrition_plan(member.id, nplan.id)
        self.assertEqual(NutritionService.get_active_assignment(member.id).id, nasgn.id)
        NutritionService.update_nutrition_plan(nplan.id, {"title": "رژیم کات جدید"}, [{"meal_name": "dinner", "items": [{"food_id": food.id, "amount": 1.5}]}])
        self.assertEqual(NutritionService.get_plan_by_id(nplan.id).title, "رژیم کات جدید")
        self.assertTrue(NutritionService.delete_nutrition_assignment(nasgn.id))
        self.assertTrue(NutritionService.delete_food(food.id))

        # Accounting validation + profit calculations + date ranges
        for k in ("today", "this_week", "this_month", "this_year", "last_30_days", "all"):
            s, e = AccountingService.get_date_range_for_filter(k)
            if k == "all":
                self.assertIsNone(s)
            else:
                self.assertRegex(s, r"^\d{4}/\d{2}/\d{2}$")

        with self.assertRaises(ValueError):
            AccountingService.add_expense("", 1000, today)
        with self.assertRaises(ValueError):
            AccountingService.add_expense("کرایه", -500, today)
        with self.assertRaises(ValueError):
            AccountingService.add_expense("کرایه", 500, "1404/12/30")  # invalid non-leap date
        with self.assertRaises(ValueError):
            AccountingService.add_tuition_payment(999999, 500000, today)

        exp = AccountingService.add_expense("قبض برق", 250000, today, "قبوض (آب، برق، گاز)")
        tp = AccountingService.add_tuition_payment(member.id, 1200000, today, "شهریه دوره ماهانه")
        summary = AccountingService.get_financial_summary(start_date=today, end_date=today)
        self.assertGreaterEqual(summary["total_income"], 1200000.0)
        self.assertGreaterEqual(summary["total_expense"], 250000.0)
        self.assertAlmostEqual(summary["net_profit"], summary["total_income"] - summary["total_expense"])

        txs = AccountingService.get_transactions(start_date=today, end_date=today, search_query="برق")
        self.assertTrue(any(t["id"] == exp.id and t["type"] == "expense" for t in txs))
        self.assertTrue(AccountingService.update_expense(exp.id, "قبض برق آپدیت", 300000, today, "متفرقه"))
        self.assertTrue(AccountingService.update_tuition_payment(tp.id, 1300000, today))
        self.assertTrue(AccountingService.delete_expense(exp.id))
        self.assertTrue(AccountingService.delete_tuition_payment(tp.id))

    # ------------------------------------------------------------------
    # 5. Branding, Backup, Draft, AutoSave, Email, SMS, Update Services
    # ------------------------------------------------------------------
    def test_05_branding_backup_draft_email_sms_and_update_services(self):
        from nemov.services.branding_service import BrandingService
        from nemov.services import backup_service
        from nemov.services.draft_service import DraftService
        from nemov.services import autosave_service
        from nemov.services.email_service import EmailService
        from nemov.services.sms_service import SmsService
        from nemov.services.update_service import parse_version, format_bytes, UpdateCheckWorker

        # Branding save + custom logo + corrupt file rejection
        BrandingService.save_club_info(name="باشگاه تست نِمو", phone="09111111111", address="قائمشهر", app_theme="arctic_ocean")
        info = BrandingService.get_club_info()
        self.assertEqual(info["club_name"], "باشگاه تست نِمو")
        self.assertEqual(BrandingService.get_selected_theme_id(), "arctic_ocean")
        self.assertEqual(BrandingService.get_toggle_target_theme("crimson_fury"), "crimson_light")

        good_logo = self.tmp_path / "good_logo.png"
        Image.new("RGB", (32, 32), (10, 100, 200)).save(good_logo)
        stored_name = BrandingService.save_custom_logo(str(good_logo))
        self.assertTrue(stored_name.startswith("club_logo_"))
        self.assertTrue(os.path.exists(BrandingService.get_active_logo_path()))
        BrandingService.reset_to_default_logo()

        bad_logo = self.tmp_path / "bad_logo.png"
        bad_logo.write_bytes(b"corrupt image bytes")
        with self.assertRaises(ValueError):
            BrandingService.save_custom_logo(str(bad_logo))

        # Local atomic backup & integrity
        bkp = backup_service.create_local_backup()
        self.assertIsNotNone(bkp)
        self.assertTrue(bkp.exists())
        conn = sqlite3.connect(str(bkp))
        self.assertEqual(conn.execute("PRAGMA integrity_check;").fetchone()[0], "ok")
        conn.close()

        # Regression: sync_data_directories must purge stale -wal/-shm sidecars when overwriting DB
        sync_root = self.tmp_path / "sync_reg"
        d1 = sync_root / "data"
        d2 = sync_root / "appdata"
        (d1 / "backups").mkdir(parents=True, exist_ok=True)
        d2.mkdir(parents=True, exist_ok=True)
        older_db = d1 / "nemov.db"
        newer_bkp = d1 / "backups" / "latest_backup.db"
        c_old = sqlite3.connect(str(older_db))
        c_old.execute("CREATE TABLE t (id INTEGER PRIMARY KEY);")
        c_old.commit()
        c_old.close()
        Path(f"{older_db}-wal").write_bytes(b"CORRUPT_STALE_WAL_BYTES" * 100)
        Path(f"{older_db}-shm").write_bytes(b"CORRUPT_STALE_SHM_BYTES" * 100)
        c_new = sqlite3.connect(str(newer_bkp))
        c_new.execute("CREATE TABLE t (id INTEGER PRIMARY KEY);")
        c_new.commit()
        c_new.close()
        import time as _time
        future_ts = _time.time() + 120
        os.utime(newer_bkp, (future_ts, future_ts))
        with patch.object(config, "DATA_DIR", d1), patch.object(config, "APPDATA_DATA_DIR", d2):
            config.sync_data_directories()
        self.assertFalse(Path(f"{older_db}-wal").exists())
        c_chk = sqlite3.connect(str(older_db))
        self.assertEqual(c_chk.execute("PRAGMA integrity_check;").fetchone()[0], "ok")
        c_chk.close()

        # Draft save -> read -> list -> delete
        rec = DraftService.save_draft("audit_d1", "workout", "برنامه تمرینی", "پیش‌نویس تستی", "خلاصه", {"days": [1, 2]})
        self.assertIsNotNone(rec)
        loaded = DraftService.get_draft("audit_d1")
        self.assertEqual(loaded["payload"]["days"], [1, 2])
        self.assertTrue(DraftService.delete_draft("audit_d1"))
        self.assertIsNone(DraftService.get_draft("audit_d1"))

        # AutoSave settings toggle
        self.assertTrue(autosave_service.set_autosave_enabled(True))
        self.assertTrue(autosave_service.is_autosave_enabled())
        self.assertTrue(autosave_service.set_autosave_enabled(False))
        self.assertFalse(autosave_service.is_autosave_enabled())

        # Email OTP + mocked SMTP send
        EmailService._otp_cache.clear()
        otp = EmailService.generate_and_store_otp(" Coach@Test.com ")
        fa_otp = otp.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        ok, _ = EmailService.verify_otp("coach@test.com", fa_otp)
        self.assertTrue(ok)
        fake_smtp = MagicMock()
        with patch.object(EmailService, "_create_smtp_connection", return_value=fake_smtp):
            sent_ok, _ = EmailService.send_otp_email("coach@test.com", "مربی", "12345")
        self.assertTrue(sent_ok)
        fake_smtp.__enter__.return_value.sendmail.assert_called_once()

        # SMS normalization, template rendering, mocked balance
        self.assertEqual(SmsService.normalize_phone_number("+98 ۹۱۲ ۳۴۵ ۶۷۸۹"), "09123456789")
        rendered = SmsService.render_template("birthday", name="سهراب", gym="نمو")
        self.assertIn("سهراب", rendered)
        with patch("urllib.request.urlopen", return_value=_FakeHttpResp({"success": True, "remaining": 42})):
            bal = SmsService.get_balance("09123456789")
        self.assertEqual(bal["remaining"], 42)

        # UpdateService semver & mocked GitHub check
        self.assertLess(parse_version("v3.4.5"), parse_version("v3.4.10"))
        self.assertGreater(parse_version("v3.10.0"), parse_version("v3.4.99"))
        self.assertEqual(parse_version(""), (0,))
        self.assertEqual(format_bytes(0), "۰ مگابایت")
        worker = UpdateCheckWorker(current_version="v3.4.5")
        captured = []
        worker.finished_signal.connect(lambda has_upd, inf, err: captured.append((has_upd, inf, err)))
        gh_payload = {"tag_name": "v3.5.0", "name": "v3.5.0", "body": "New", "html_url": "https://example.com", "assets": [{"name": "Nemov_Setup_v3.5.0.exe", "browser_download_url": "https://example.com/setup.exe", "size": 1024}]}
        with patch("urllib.request.urlopen", return_value=_FakeHttpResp(gh_payload, status=200)):
            worker.run()
        self.assertEqual(len(captured), 1)
        self.assertTrue(captured[0][0])
        self.assertEqual(captured[0][1]["tag_name"], "v3.5.0")


if __name__ == "__main__":
    unittest.main()
