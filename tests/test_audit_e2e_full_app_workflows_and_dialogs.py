import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config


class TestAuditE2EFullAppWorkflowsAndDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp_path = Path(cls.tmp_dir.name)
        cls.db_path = cls.tmp_path / "full_app_e2e.db"

        import nemov.database.connection as db_conn
        from nemov.models.database_models import Base, User, Member, Exercise, FoodItem, SystemSetting
        from nemov.utils.security import hash_password
        from nemov.auth.authentication import CurrentUser
        from nemov.utils.jalali_date import get_today_shamsi, add_days_shamsi

        cls._orig_engine = db_conn.engine
        cls._orig_session_local = db_conn.SessionLocal
        cls._orig_db_path = config.DB_PATH
        cls._orig_data_dir = config.DATA_DIR
        cls._orig_appdata = config.APPDATA_DATA_DIR
        cls._orig_branding = config.BRANDING_DIR
        cls._orig_backups = config.BACKUPS_DIR
        cls._orig_user = getattr(CurrentUser, "_user", None)

        (cls.tmp_path / "appdata" / "branding").mkdir(parents=True, exist_ok=True)
        (cls.tmp_path / "branding").mkdir(parents=True, exist_ok=True)
        (cls.tmp_path / "backups").mkdir(parents=True, exist_ok=True)
        config.DB_PATH = cls.db_path
        config.DATA_DIR = cls.tmp_path
        config.APPDATA_DATA_DIR = cls.tmp_path / "appdata"
        config.BRANDING_DIR = cls.tmp_path / "branding"
        config.BACKUPS_DIR = cls.tmp_path / "backups"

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
        s.add(SystemSetting(key="app_license_active", value="true"))
        u = User(
            username="admin_e2e",
            password_hash=hash_password("Pass123"),
            role="admin",
            first_name="ادمین",
            last_name="کل",
            full_name="ادمین کل",
            phone="09120001111",
        )
        m = Member(
            first_name="مرتضی",
            last_name="پوریا",
            phone="09125556677",
            gender="male",
            height_cm=182.0,
            initial_weight_kg=84.0,
            membership_start_shamsi=today,
            membership_expire_shamsi=add_days_shamsi(today, 25),
            status="active",
        )
        ex = Exercise(name_fa="اسکوات اسمیت", primary_muscle="legs_front", equipment="دستگاه")
        food = FoodItem(name_fa="ماست یونانی", category="protein", unit="۱۰۰ گرم", calories=59, protein_g=10, carbs_g=3.6, fat_g=0.4)
        s.add_all([u, m, ex, food])
        s.commit()
        s.refresh(m)
        cls.member_id = m.id
        cls.admin_user = u
        s.close()
        CurrentUser.set(u)

        cls.sample_png = cls.tmp_path / "ui_sample.png"
        Image.new("RGBA", (128, 128), (180, 30, 30, 255)).save(cls.sample_png)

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
        config.BRANDING_DIR = cls._orig_branding
        config.BACKUPS_DIR = cls._orig_backups
        CurrentUser._user = cls._orig_user
        cls.tmp_dir.cleanup()

    def _pump(self):
        self.app.processEvents()

    def _flush_deleted(self):
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    # ------------------------------------------------------------------
    # 1. WorkoutEditorView & NutritionEditorView boundary + save flow
    # ------------------------------------------------------------------
    def test_01_workout_and_nutrition_editors_boundary_and_save_flows(self):
        from nemov.views.workout_editor_view import WorkoutEditorView, ExerciseNotesDialog, IncompletePlanWarningDialog
        from nemov.views.nutrition_editor_view import NutritionEditorView
        from nemov.services.workout_service import WorkoutService
        from nemov.services.nutrition_service import NutritionService

        with patch.object(QMessageBox, "warning"), \
             patch.object(QMessageBox, "information"), \
             patch.object(QMessageBox, "critical"):

            # WorkoutEditorView empty title save must NOT crash or persist empty plan
            we = WorkoutEditorView()
            we.txt_title.setText("   ")
            we.save_plan()
            self.assertEqual(len(WorkoutService.get_all_plans()), 0)

            # Populate valid plan & assign to member
            we.txt_title.setText("برنامه فول‌بادی تست E2E")
            if we.day_tables:
                _, first_tbl = we.day_tables[0]
                if first_tbl.rowCount() == 0:
                    we.add_exercise_row(first_tbl)
            we.save_plan()
            we.deleteLater()

            # NutritionEditorView empty title guard + valid plan flow
            ne = NutritionEditorView()
            ne.txt_title.setText("   ")
            ne.save_plan()
            self.assertEqual(len(NutritionService.get_all_plans()), 0)
            ne.deleteLater()

            # Sub-dialogs
            d1 = ExerciseNotesDialog("اسکوات", "یادداشت فعلی", "یادداشت پیش‌فرض")
            d2 = IncompletePlanWarningDialog([(1, "روز ۱"), (2, "روز ۲")])
            for d in (d1, d2):
                self.assertEqual(d.layoutDirection(), Qt.LayoutDirection.RightToLeft)
                d.deleteLater()
        self._flush_deleted()

    # ------------------------------------------------------------------
    # 2. BackupView Club Branding UI -> Persistence Verification
    # ------------------------------------------------------------------
    def test_02_backup_view_club_branding_ui_persistence(self):
        from nemov.views.backup_view import BackupView
        from nemov.services.branding_service import BrandingService

        with patch.object(QMessageBox, "warning"), \
             patch.object(QMessageBox, "information"), \
             patch.object(QMessageBox, "critical"):
            bv = BackupView()
            bv.txt_club_name.setText("باشگاه الماس نِمو")
            bv.txt_club_phone.setText("09123334455")
            bv.txt_club_address.setText("تهران، خیابان ولیعصر")
            bv.save_club_info_action()

            info = BrandingService.get_club_info()
            self.assertEqual(info["club_name"], "باشگاه الماس نِمو")
            self.assertEqual(info["club_phone"], "09123334455")
            self.assertEqual(info["club_address"], "تهران، خیابان ولیعصر")

            # Logo upload through BackupView action (mocking image chooser)
            with patch("nemov.utils.image_source_chooser.get_image_file_path", return_value=str(self.sample_png)):
                bv.upload_custom_logo_action()
            self.assertIn("club_logo_", BrandingService.get_pdf_logo_path())
            bv.close()
            bv.deleteLater()
        self._flush_deleted()

    # ------------------------------------------------------------------
    # 3. Templates, FoodLibrary, Assessment, HealthRecord & Aux Dialogs
    # ------------------------------------------------------------------
    def test_03_all_views_and_auxiliary_dialogs_instantiation_qa(self):
        from nemov.services.assessment_service import AssessmentService
        from nemov.services.member_service import MemberService
        from nemov.views.templates_manager_view import TemplatesManagerView, AssignTemplateDialog
        from nemov.views.food_library_view import FoodLibraryView
        from nemov.views.food_library_dialog import FoodFormDialog, FoodLibraryDialog
        from nemov.views.assessment_view import AssessmentView, EditAssessmentDialog, CompareDialog
        from nemov.views.health_record_view import HealthRecordView, AddMedicalDocumentDialog, MedicalDocumentViewerDialog
        from nemov.views.sms_view import RechargeInfoDialog
        from nemov.views.components.backup_destination_dialog import BackupDestinationDialog
        from nemov.views.components.cloud_backup_choice_dialog import CloudBackupChoiceDialog
        from nemov.views.components.exit_backup_dialog import ExitBackupDialog
        from nemov.views.components.email_spam_guide_dialog import EmailSpamGuideDialog
        from nemov.views.components.error_dialog import ErrorDialog, LogViewerDialog
        from nemov.views.components.circular_image_preview_dialog import CircularImagePreviewDialog
        from nemov.views.components.media_viewer_dialog import MediaViewerDialog
        from nemov.views.components.image_editor_dialog import ImageEditorDialog
        from nemov.views.components.video_editor_dialog import VideoRecorderAndEditorDialog
        from nemov.views.components.trainer_details_dialog import TrainerDetailsDialog
        from nemov.views.components.unregistered_items_dialog import UnregisteredItemsDialog
        from nemov.views.data_migration_dialog import DataMigrationDialog
        from nemov.views.cloud_restore_dialog import CloudRestoreDialog

        a1 = AssessmentService.add_assessment(self.member_id, {"height_cm": 182, "weight_kg": 86, "body_fat_percentage": 19})
        a2 = AssessmentService.add_assessment(self.member_id, {"height_cm": 182, "weight_kg": 83, "body_fat_percentage": 16.5})
        cmp_data = AssessmentService.compare_assessments(a1.id, a2.id)

        MemberService.add_medical_document(self.member_id, "تست تصویر", [str(self.sample_png), "missing_nonexistent.png"])

        with patch("nemov.utils.theme_manager.ThemeManager.apply_theme"):
            widgets = [
                TemplatesManagerView(),
                AssignTemplateDialog("workout", 1, "الگوی تست"),
                FoodLibraryView(),
                FoodFormDialog(),
                FoodLibraryDialog(),
                AssessmentView(self.member_id),
                EditAssessmentDialog(a2),
                CompareDialog(cmp_data),
                HealthRecordView(self.member_id),
                AddMedicalDocumentDialog(self.member_id),
                MedicalDocumentViewerDialog("مدرک تست", [str(self.sample_png), "missing.png"], "توضیح"),
                RechargeInfoDialog(),
                BackupDestinationDialog(),
                CloudBackupChoiceDialog(2),
                ExitBackupDialog(),
                EmailSpamGuideDialog(),
                ErrorDialog(message="خطای تستی", technical_details="Traceback..."),
                LogViewerDialog(),
                CircularImagePreviewDialog(str(self.sample_png), "مربی"),
                MediaViewerDialog("تصویر تست", media_path=str(self.sample_png), media_type="image"),
                ImageEditorDialog(image_path=str(self.sample_png)),
                VideoRecorderAndEditorDialog(image_path=str(self.sample_png), mode="preview", exercise_title="تست"),
                TrainerDetailsDialog(trainer_data={"full_name": "مربی", "username": "u", "phone": "09121112233", "member_count": 3}),
                UnregisteredItemsDialog("exercise", ["حرکت جدید"]),
                DataMigrationDialog(),
                CloudRestoreDialog(initial_phone="09121112233"),
            ]
            for w in widgets:
                if not isinstance(w, VideoRecorderAndEditorDialog):
                    self.assertEqual(w.layoutDirection(), Qt.LayoutDirection.RightToLeft, msg=f"{type(w).__name__} must be RTL")
                w.deleteLater()
        self._flush_deleted()

    # ------------------------------------------------------------------
    # 4. MainWindow Full Navigation + Theme Pair Toggle + MemberDetail
    # ------------------------------------------------------------------
    def test_04_main_window_full_e2e_navigation_and_member_detail(self):
        from nemov.views.main_window import MainWindow
        from nemov.utils.theme_manager import ThemeManager

        with patch("nemov.views.main_window.MainWindow._start_background_update_check"), \
             patch("nemov.views.sms_view.SmsBalanceThread.start"), \
             patch("nemov.views.sms_view.SmsHistoryThread.start"), \
             patch("nemov.views.sms_view.WalletBalanceThread.start"), \
             patch("nemov.views.sms_view._TelegramStatusThread.start"), \
             patch("nemov.services.sms_service.SmsService.check_and_send_automated_birthdays", return_value={"executed": False, "sent_count": 0}), \
             patch("nemov.services.sms_service.SmsService.check_and_send_automated_tuitions", return_value={"executed": False, "sent_count": 0}):
            win = MainWindow()
            try:
                win.resize(1366, 768)
                win.show()
                self._pump()

                for page_id in (
                    "dashboard", "members", "workouts", "nutrition",
                    "templates", "exercises", "foods", "accounting",
                    "sms", "backup", "developer",
                ):
                    win.sidebar.navigate(page_id)
                    self._pump()

                # Open MemberDetailView for seeded athlete
                win.open_member_detail(self.member_id)
                self._pump()

                # Switch Dark -> Light -> Dark theme cleanly
                ThemeManager.apply_theme("crimson_light", self.app)
                self._pump()
                ThemeManager.apply_theme("crimson_fury", self.app)
                self._pump()
            finally:
                overlay = getattr(win, "_theme_fade_overlay", None)
                if overlay is not None:
                    overlay.stop_and_cleanup()
                win.close()
                win.deleteLater()
                self._flush_deleted()


if __name__ == "__main__":
    unittest.main()
