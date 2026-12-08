import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QWidget, QLineEdit, QStyleOptionViewItem, QMessageBox
from PyQt6.QtGui import QPainter, QPixmap, QStandardItemModel, QStandardItem
from PyQt6.QtCore import Qt, QRect
import openpyxl
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config


class TestAuditPdfExcelAndViewsQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp_path = Path(cls.tmp_dir.name)
        cls.db_path = cls.tmp_path / "ui_audit.db"

        import nemov.database.connection as db_conn
        from nemov.models.database_models import Base, User, Member, Exercise, FoodItem
        from nemov.utils.security import hash_password
        from nemov.auth.authentication import CurrentUser
        from nemov.utils.jalali_date import get_today_shamsi, add_days_shamsi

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

        today = get_today_shamsi()
        s = db_conn.get_session()
        admin_user = User(
            username="qa_admin",
            password_hash=hash_password("QaPass123"),
            role="admin",
            first_name="مدیر",
            last_name="تست",
            full_name="مدیر تست",
            phone="09120000001",
        )
        s.add(admin_user)
        m = Member(
            first_name="کیوان",
            last_name="امیدی",
            phone="09121110000",
            gender="male",
            height_cm=178.0,
            initial_weight_kg=78.0,
            membership_start_shamsi=today,
            membership_expire_shamsi=add_days_shamsi(today, 30),
            status="active",
        )
        s.add(m)
        ex = Exercise(name_fa="پرس بالا سینه هالتر", primary_muscle="chest", equipment="هالتر")
        food = FoodItem(name_fa="تخم‌مرغ آبپز", category="protein", unit="عدد", calories=78, protein_g=6, carbs_g=0.6, fat_g=5.3)
        s.add_all([ex, food])
        s.commit()
        s.refresh(m)
        cls.member_id = m.id
        s.close()
        CurrentUser.set(admin_user)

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

    def _pump(self):
        self.app.processEvents()

    # ------------------------------------------------------------------
    # 1. PDF & Excel boundary / empty / emoji / Persian+English inputs
    # ------------------------------------------------------------------
    def test_01_pdf_and_excel_empty_and_multilingual_edge_cases(self):
        from nemov.pdf.pdf_generator import PDFGenerator, clean_for_pdf, reshape_text
        from nemov.utils.excel_generator import ExcelGenerator
        from nemov.services.member_service import MemberService
        from nemov.services.workout_service import WorkoutService
        from nemov.services.nutrition_service import NutritionService

        # Text cleaning strips emojis and converts digits
        cleaned = clean_for_pdf("سلام 🏋️🔥 123 تست")
        self.assertEqual(cleaned, "سلام ۱۲۳ تست")
        self.assertEqual(reshape_text(""), "")

        member = MemberService.get_member_by_id(self.member_id)
        ex = WorkoutService.get_all_exercises()[0]
        food = NutritionService.get_all_foods()[0]

        # Empty plan & huge mixed plan
        empty_wp = WorkoutService.create_workout_plan({"title": "برنامه خالی 💪"}, [])
        full_wp = WorkoutService.create_workout_plan(
            {"title": "Push/Pull 100% فارسی", "notes": "یادداشت مربی با ایموجی 🔥 و عدد 45"},
            [
                {
                    "day_number": d,
                    "day_title": f"روز {d} Upper/Lower",
                    "exercises": [{"exercise_id": ex.id, "sets": 4, "reps": "10-12", "weight_suggestion": "60kg", "rest_seconds": 90, "tempo": "2-0-2-0", "trainer_notes": "توضیحات تست"}],
                }
                for d in range(1, 5)
            ],
        )
        full_np = NutritionService.create_nutrition_plan(
            {"title": "رژیم Mixed Cut", "target_calories": 2100},
            [{"meal_name": "breakfast", "items": [{"food_id": food.id, "amount": 3, "unit": "عدد", "notes": "همراه دارچین"}]}],
        )

        p1 = self.tmp_path / "empty_w.pdf"
        p2 = self.tmp_path / "full_w.pdf"
        p3 = self.tmp_path / "full_n.pdf"
        p4 = self.tmp_path / "empty_fin.pdf"
        p5 = self.tmp_path / "empty_fin.xlsx"

        PDFGenerator.generate_workout_pdf(member, empty_wp, str(p1))
        PDFGenerator.generate_workout_pdf(member, full_wp, str(p2))
        PDFGenerator.generate_nutrition_pdf(member, full_np, str(p3))
        PDFGenerator.generate_financial_pdf(str(p4), summary={"total_income": 0, "total_expense": 0, "net_profit": 0, "income_count": 0, "expense_count": 0, "total_transactions": 0}, transactions=[])
        ExcelGenerator.generate_financial_excel(str(p5), summary={"total_income": 0, "total_expense": 0, "net_profit": 0, "total_transactions": 0}, transactions=[])

        for p in (p1, p2, p3, p4):
            self.assertTrue(p.exists() and p.stat().st_size > 1500)
            self.assertTrue(p.read_bytes().startswith(b"%PDF-"))

        wb = openpyxl.load_workbook(p5)
        ws = wb.active
        self.assertTrue(ws.sheet_view.rightToLeft)
        wb.close()

    # ------------------------------------------------------------------
    # 2. Regression Tests for the 5 Runtime Bugs Fixed in Step 1
    # ------------------------------------------------------------------
    def test_02_regressions_for_five_static_runtime_bugs(self):
        from nemov.views.member_detail_view import MemberDetailView
        from nemov.views.workout_library_view import TwoLineDescriptionDelegate, ExerciseFormDialog
        from nemov.views.accounting_view import AccountingView
        from nemov.services.workout_service import WorkoutService
        from nemov.services.nutrition_service import NutritionService
        from nemov.utils import export_utils

        # Bug 1 & 2: MemberDetailView.export_workout_pdf & export_nutrition_pdf fallback Member when get_member_by_id returns None
        mdv = MemberDetailView(self.member_id)
        wp = WorkoutService.get_all_plans()[0]
        np = NutritionService.get_all_plans()[0]
        w_out = str(self.tmp_path / "reg_w.pdf")
        n_out = str(self.tmp_path / "reg_n.pdf")
        with patch("nemov.services.member_service.MemberService.get_member_by_id", return_value=None), \
             patch.object(export_utils, "resolve_athlete_export_path", side_effect=[(w_out, "ورزشکار"), (n_out, "ورزشکار")]), \
             patch.object(QMessageBox, "information"):
            mdv.export_workout_pdf(wp)
            mdv.export_nutrition_pdf(np)
        self.assertTrue(Path(w_out).exists() and Path(w_out).read_bytes().startswith(b"%PDF-"))
        self.assertTrue(Path(n_out).exists() and Path(n_out).read_bytes().startswith(b"%PDF-"))
        mdv.deleteLater()

        # Bug 3: TwoLineDescriptionDelegate.paint with option.widget=None (must not raise NameError: QApplication)
        delegate = TwoLineDescriptionDelegate()
        model = QStandardItemModel(1, 1)
        model.setItem(0, 0, QStandardItem("خط اول | خط دوم"))
        pm = QPixmap(300, 50)
        painter = QPainter(pm)
        opt = QStyleOptionViewItem()
        opt.rect = QRect(0, 0, 300, 50)
        opt.widget = None
        delegate.paint(painter, opt, model.index(0, 0))
        painter.end()

        # Bug 4: ExerciseFormDialog with legacy workers.dev URL (must use config without NameError)
        dummy_ex = SimpleNamespace(
            id=1,
            name_fa="تست ویدیو",
            primary_muscle="chest",
            equipment="هالتر",
            contraindications="",
            video_url="https://old-bucket.workers.dev/videos/demo.mp4",
            description="تست",
            is_corrective=False,
            media_path=None,
            media_type="image",
            thumbnail_path=None,
            video_cloud_url="https://old-bucket.workers.dev/videos/demo.mp4",
        )
        dlg = ExerciseFormDialog(exercise_data=dummy_ex)
        self.assertIn(config.DEFAULT_CLOUD_BACKUP_URL.rstrip("/"), dlg.txt_video_url.text())
        self.assertNotIn("workers.dev", dlg.txt_video_url.text())
        dlg.deleteLater()

        # Bug 5: AccountingView._on_theme_changed works cleanly with or without theme_key
        av = AccountingView()
        av._on_theme_changed()
        av._on_theme_changed("crimson_light")
        av.deleteLater()

    # ------------------------------------------------------------------
    # 3. Standalone Views & Components Geometry / RTL / Teardown QA
    # ------------------------------------------------------------------
    def test_03_components_and_dialogs_qa(self):
        from nemov.views.components.field_validator import (
            FieldValidator, MicroWarningLabel, validate_weight, validate_height, validate_phone,
            validate_workout_sets, validate_food_macros, validate_tuition_amount, validate_blood_pressure,
        )
        from nemov.views.components.jalali_calendar_widget import JalaliDatePicker
        from nemov.views.components.searchable_combo_box import SearchableComboBox
        from nemov.views.components.muscle_selector_widget import MuscleSelectorWidget
        from nemov.views.components.stat_card import StatCard
        from nemov.views.components.animated_accordion import AnimatedAccordionCurtain
        from nemov.views.components.expense_form_dialog import ExpenseFormDialog
        from nemov.views.components.tuition_payment_dialog import TuitionPaymentDialog
        from nemov.views.trainer_register_dialog import TrainerRegisterDialog
        from nemov.views.password_recovery_dialog import PasswordRecoveryDialog
        from nemov.views.login_view import LoginView

        # FieldValidator
        host = QWidget()
        le = QLineEdit(host)
        lbl = MicroWarningLabel(host)
        fv_phone = FieldValidator(le, validate_phone, lbl)
        le.setText("12345")
        self.assertFalse(fv_phone.validate())
        self.assertIsNotNone(fv_phone.last_error)
        le.setText("۰۹۱۲۳۴۵۶۷۸۹")
        self.assertTrue(fv_phone.validate())
        self.assertIsNone(validate_weight(75))
        self.assertIsNotNone(validate_weight(5))
        self.assertIsNone(validate_height(175))
        self.assertIsNotNone(validate_height(40))
        self.assertIsNotNone(validate_workout_sets(0))
        self.assertIsNotNone(validate_food_macros(950, 10, 10, 10))
        self.assertIsNotNone(validate_tuition_amount("-500"))
        self.assertIsNotNone(validate_blood_pressure(190, 90))
        host.deleteLater()

        # SearchableComboBox Arabic/Persian Yeh-Kaf normalization
        scb = SearchableComboBox()
        scb.addItem("كيوان اميدي", 101)  # Arabic Yeh
        self.assertGreaterEqual(scb.find_normalized_index("کیوان امیدی"), 0)
        scb.deleteLater()

        # JalaliDatePicker, MuscleSelectorWidget, StatCard, AnimatedAccordionCurtain
        jdp = JalaliDatePicker()
        jdp.set_date("1405/01/15")
        self.assertEqual(jdp.get_date(), "1405/01/15")
        ms = MuscleSelectorWidget()
        ms.set_selected_muscle("chest")
        sc = StatCard("کل ورزشکاران", "۲۵", icon="🏋️")
        sc.set_value("۲۶")
        acc = AnimatedAccordionCurtain(QWidget())
        acc.set_anim_progress(0.5)
        for w in (jdp, ms, sc, acc):
            w.deleteLater()

        # Dialogs & LoginView RTL + clean instantiation
        with patch("nemov.views.sms_view.SmsBalanceThread.start"), \
             patch("nemov.views.sms_view.SmsHistoryThread.start"):
            dialogs = [
                ExpenseFormDialog(),
                TuitionPaymentDialog(),
                TrainerRegisterDialog(),
                PasswordRecoveryDialog(),
                LoginView(),
            ]
            for d in dialogs:
                self.assertEqual(d.layoutDirection(), Qt.LayoutDirection.RightToLeft)
                d.deleteLater()
        self._pump()


if __name__ == "__main__":
    unittest.main()
