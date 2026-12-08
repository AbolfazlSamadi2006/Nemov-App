import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from PIL import Image
import openpyxl
import pypdfium2 as pdfium
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config


class TestAuditE2EBrandingAndPdfExcel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp_path = Path(cls.tmp_dir.name)
        cls.db_path = cls.tmp_path / "branding_e2e.db"

        import nemov.database.connection as db_conn
        from nemov.models.database_models import Base, User, Member, Exercise, FoodItem
        from nemov.utils.security import hash_password
        from nemov.auth.authentication import CurrentUser
        from nemov.utils.jalali_date import get_today_shamsi, add_days_shamsi
        from nemov.services.workout_service import WorkoutService
        from nemov.services.nutrition_service import NutritionService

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
        u = User(
            username="branding_coach",
            password_hash=hash_password("Pass123"),
            role="trainer",
            first_name="مربی",
            last_name="برندینگ",
            full_name="مربی برندینگ",
            phone="09121112233",
        )
        m = Member(
            first_name="آرش",
            last_name="تست‌برند",
            phone="09124445566",
            gender="male",
            height_cm=180.0,
            initial_weight_kg=80.0,
            membership_start_shamsi=today,
            membership_expire_shamsi=add_days_shamsi(today, 30),
            status="active",
        )
        ex = Exercise(name_fa="پرس سینه دمبل", primary_muscle="chest", equipment="دمبل")
        food = FoodItem(name_fa="برنج قهوه‌ای", category="carbs", unit="۱۰۰ گرم", calories=112, protein_g=2.6, carbs_g=23.5, fat_g=0.9)
        s.add_all([u, m, ex, food])
        s.commit()
        s.refresh(m)
        s.refresh(ex)
        s.refresh(food)
        cls.member = m
        s.close()
        CurrentUser.set(u)

        cls.wplan = WorkoutService.create_workout_plan(
            {"title": "برنامه قدرتی برند", "goal": "strength", "days_per_week": 2},
            [{"day_number": 1, "day_title": "سینه و بازو", "exercises": [{"exercise_id": ex.id, "sets": 4, "reps": "10", "rest_seconds": 60}]}],
        )
        cls.nplan = NutritionService.create_nutrition_plan(
            {"title": "برنامه غذایی برند", "goal": "muscle_gain", "target_calories": 2500},
            [{"meal_name": "lunch", "items": [{"food_id": food.id, "amount": 2.0, "unit": "۱۰۰ گرم", "notes": "پس از تمرین"}]}],
        )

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

    def _assert_pdf_renders_cleanly(self, pdf_path: Path):
        self.assertTrue(pdf_path.exists() and pdf_path.stat().st_size > 2000)
        self.assertTrue(pdf_path.read_bytes().startswith(b"%PDF-"))
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            self.assertGreaterEqual(len(doc), 1)
            page = doc[0]
            bmp = page.render(scale=1.5)
            pil_img = bmp.to_pil()
            self.assertGreater(pil_img.width, 400)
            self.assertGreater(pil_img.height, 400)
            # Verify page is NOT all-white blank
            extrema = pil_img.convert("L").getextrema()
            self.assertLess(extrema[0], 250)
        finally:
            doc.close()

    def _generate_all_four(self, tag: str):
        from nemov.pdf.pdf_generator import PDFGenerator
        from nemov.utils.excel_generator import ExcelGenerator

        summary = {"total_income": 2000000, "total_expense": 500000, "net_profit": 1500000, "income_count": 1, "expense_count": 1, "total_transactions": 2}
        txs = [
            {"id": 1, "type": "income", "title": "شهریه آرش", "party": "آرش", "category": "شهریه دوره ماهانه", "amount": 2000000.0, "date_shamsi": "1405/01/01", "user_id": 1, "trainer_name": "مربی", "description": "-", "member_id": self.member.id},
            {"id": 2, "type": "expense", "title": "خرید وزنه", "party": "خرید وزنه", "category": "تجهیزات", "amount": 500000.0, "date_shamsi": "1405/01/01", "user_id": 1, "trainer_name": "مربی", "description": "-", "member_id": None},
        ]
        wp_p = self.tmp_path / f"{tag}_workout.pdf"
        np_p = self.tmp_path / f"{tag}_nutrition.pdf"
        fp_p = self.tmp_path / f"{tag}_finance.pdf"
        ex_p = self.tmp_path / f"{tag}_finance.xlsx"

        PDFGenerator.generate_workout_pdf(self.member, self.wplan, str(wp_p))
        PDFGenerator.generate_nutrition_pdf(self.member, self.nplan, str(np_p))
        PDFGenerator.generate_financial_pdf(str(fp_p), summary=summary, transactions=txs)
        ExcelGenerator.generate_financial_excel(str(ex_p), summary=summary, transactions=txs)

        for p in (wp_p, np_p, fp_p):
            self._assert_pdf_renders_cleanly(p)

        return wp_p, np_p, fp_p, ex_p

    def test_01_all_branding_states_in_workout_nutrition_financial_pdf_and_excel(self):
        from nemov.services.branding_service import BrandingService, DEFAULT_CLUB_NAME

        # State 1: Default branding (empty club name + default Nemov logo)
        BrandingService.save_club_info(name="", phone="09120000000", address="آدرس تست")
        BrandingService.reset_to_default_logo()
        self.assertEqual(BrandingService.get_active_club_name(), DEFAULT_CLUB_NAME)
        _, _, _, ex_def = self._generate_all_four("s1_default")
        wb = openpyxl.load_workbook(ex_def)
        self.assertIn(DEFAULT_CLUB_NAME, wb.active["A2"].value)
        wb.close()

        # State 2: Custom Persian club name + custom square 256x256 PNG logo
        sq_logo = self.tmp_path / "custom_sq.png"
        Image.new("RGBA", (256, 256), (185, 28, 28, 255)).save(sq_logo)
        BrandingService.save_club_info(name="باشگاه تخصصی آرتمیس پلاس")
        stored_sq = BrandingService.save_custom_logo(str(sq_logo))
        self.assertIn(stored_sq, BrandingService.get_pdf_logo_path())
        _, _, _, ex_cust = self._generate_all_four("s2_custom")
        wb = openpyxl.load_workbook(ex_cust)
        self.assertIn("باشگاه تخصصی آرتمیس پلاس", wb.active["A2"].value)
        wb.close()

        # State 3: Wide horizontal transparent logo (600x80) + long bilingual club name with XML chars '< & >' & emoji
        wide_logo = self.tmp_path / "custom_wide.png"
        img_w = Image.new("RGBA", (600, 80), (0, 0, 0, 0))
        img_w.paste((15, 118, 110, 255), (20, 10, 580, 70))
        img_w.save(wide_logo)
        BrandingService.save_club_info(name="باشگاه قهرمانان <Iron & Pro> 2026 🏋️‍♂️🔥")
        BrandingService.save_custom_logo(str(wide_logo))
        wp_wide, np_wide, fp_wide, ex_wide = self._generate_all_four("s3_wide_xml")
        wb = openpyxl.load_workbook(ex_wide)
        self.assertIn("<Iron & Pro>", wb.active["A2"].value)
        wb.close()

        # Verify ReportLab image proportions helper doesn't stretch wide logos into 48x48 squares
        from reportlab.platypus import Image as RLImage
        rl_wide = RLImage(BrandingService.get_pdf_logo_path(), width=48, height=48, kind="proportional")
        self.assertGreater(rl_wide.drawWidth, rl_wide.drawHeight * 2)

        # State 4: Tiny 16x16 & tall 80x600 logos
        for tag, size in (("tiny", (16, 16)), ("tall", (80, 600))):
            p_logo = self.tmp_path / f"{tag}.jpg"
            Image.new("RGB", size, (30, 64, 175)).save(p_logo)
            BrandingService.save_custom_logo(str(p_logo))
            self._generate_all_four(f"s4_{tag}")

        # State 5: Corrupted / missing logo on disk must silently fall back to official Nemov logo
        cur_logo = Path(BrandingService.get_pdf_logo_path())
        cur_logo.write_bytes(b"NOT_AN_IMAGE_CORRUPT")
        for candidate_app in (config.APPDATA_DATA_DIR / "branding").glob("*"):
            candidate_app.write_bytes(b"NOT_AN_IMAGE_CORRUPT")
        fallback_path = BrandingService.get_pdf_logo_path()
        self.assertTrue(os.path.exists(fallback_path))
        self.assertNotIn("corrupt", fallback_path.lower())
        self._generate_all_four("s5_corrupt_fallback")

        # State 6: Explicit reset returns default logo and still works if club_name cleared
        BrandingService.reset_to_default_logo()
        BrandingService.save_club_info(name="")
        _, _, _, ex_rst = self._generate_all_four("s6_reset")
        wb = openpyxl.load_workbook(ex_rst)
        self.assertIn(DEFAULT_CLUB_NAME, wb.active["A2"].value)
        wb.close()


if __name__ == "__main__":
    unittest.main()
