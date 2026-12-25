"""5-Layer QA suite for Item #3 (TrainerRegisterDialog Model 1 Redesign + User.gender):
1. Unit (normalize_gender_key, calculate_password_strength, Step 1 guards, Persian digits, eye toggles, CI safety static checks)
2. Integration (idempotent check_and_migrate_db adding users.gender, register_trainer/update_trainer_profile/get_all_trainers persistence)
3. Functional/Flow (PyQt6 headless Step 1->2, gender toggle + custom photo preservation, username pill/hint, mismatch inline errors, valid submit, Dark/Light theme switch + post-close teardown safety)
4. Regression (runs alongside tests/qa — exact GitHub Actions CI command)
5. Visual QA (renders 4 actual TrainerRegisterDialog PNGs with Vazirmatn fonts)
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QLineEdit, QMessageBox
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import scoped_session, sessionmaker

import config
from nemov.auth import authentication as auth_mod
import nemov.database.connection as db_conn
from nemov.models.database_models import Base, User
from nemov.utils.image_utils import normalize_gender_key
from nemov.utils.theme_manager import ThemeManager
from nemov.views.trainer_register_dialog import TrainerRegisterDialog


QA_DIR = "C:/Users/user/.gemini/antigravity/brain/38286b00-c4a5-4e2e-b521-f8e3e469d089"


class TrainerRegisterUnitAndStaticTest(unittest.TestCase):
    """Layer 1: Unit logic & GitHub CI / Qt6 safety checks."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_01_normalize_gender_key_integration(self):
        self.assertEqual(normalize_gender_key("male"), "male")
        self.assertEqual(normalize_gender_key("آقا"), "male")
        self.assertEqual(normalize_gender_key("m"), "male")
        self.assertEqual(normalize_gender_key("female"), "female")
        self.assertEqual(normalize_gender_key("خانم"), "female")
        self.assertEqual(normalize_gender_key("f"), "female")
        self.assertEqual(normalize_gender_key(""), "male")
        self.assertEqual(normalize_gender_key(None), "male")

    def test_02_password_strength_levels(self):
        s0, _, _ = TrainerRegisterDialog.calculate_password_strength("")
        s1, l1, _ = TrainerRegisterDialog.calculate_password_strength("1234")
        s2, l2, _ = TrainerRegisterDialog.calculate_password_strength("Abcdef")
        s3, l3, _ = TrainerRegisterDialog.calculate_password_strength("abc12345")
        s4, l4, _ = TrainerRegisterDialog.calculate_password_strength("Abcdef12!@#")

        self.assertEqual(s0, 0)
        self.assertEqual(s1, 1)
        self.assertIn("ضعیف", l1)
        self.assertEqual(s2, 2)
        self.assertIn("متوسط", l2)
        self.assertEqual(s3, 3)
        self.assertIn("خوب", l3)
        self.assertEqual(s4, 4)
        self.assertIn("قوی", l4)

    def test_03_ci_safety_no_lambda_theme_changed_and_no_8digit_hex(self):
        src = (config.BASE_DIR / "nemov" / "views" / "trainer_register_dialog.py").read_text(encoding="utf-8")
        # Must NOT connect lambda to ThemeManager.theme_changed
        self.assertIsNone(re.search(r"theme_changed\.connect\(\s*lambda", src))
        self.assertIn("theme_changed.connect(self._on_theme_changed)", src)
        # Must NOT use 8-digit hex #RRGGBBAA in QColor or QSS
        self.assertEqual(re.findall(r"#[0-9A-Fa-f]{8}\b", src), [])


class TrainerRegisterMigrationAndAuthIntegrationTest(unittest.TestCase):
    """Layer 2: Idempotent users.gender migration + register/update/list persistence."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_treg_db_"))
        self.db_path = self.tmp_dir / "test_reg.db"
        self.orig_engine = db_conn.engine
        self.orig_session = db_conn.SessionLocal
        self.orig_db_path = config.DB_PATH

        self.engine = create_engine(f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False})
        self.SessionLocal = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=self.engine, expire_on_commit=False))
        db_conn.engine = self.engine
        db_conn.SessionLocal = self.SessionLocal
        config.DB_PATH = self.db_path

    def tearDown(self):
        try:
            self.SessionLocal.remove()
            self.engine.dispose()
        except Exception:
            pass
        db_conn.engine = self.orig_engine
        db_conn.SessionLocal = self.orig_session
        config.DB_PATH = self.orig_db_path
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_idempotent_migration_adds_users_gender_column(self):
        # Create legacy users table WITHOUT gender column
        with self.engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username VARCHAR(50) UNIQUE NOT NULL,
                    password_hash VARCHAR(255) NOT NULL,
                    role VARCHAR(20) NOT NULL DEFAULT 'trainer',
                    full_name VARCHAR(100),
                    phone VARCHAR(20),
                    email VARCHAR(100),
                    birth_date_shamsi VARCHAR(20),
                    recovery_code_hash VARCHAR(255),
                    photo_path VARCHAR(255),
                    created_at DATETIME
                )
            """))

        # Run migration twice to confirm idempotency
        db_conn.check_and_migrate_db()
        db_conn.check_and_migrate_db()
        cols = {c["name"] for c in inspect(self.engine).get_columns("users")}
        self.assertIn("gender", cols)

    def test_02_register_update_and_list_trainers_persist_gender(self):
        Base.metadata.create_all(self.engine)
        u_f = auth_mod.register_trainer(
            first_name="سارا",
            last_name="رضایی",
            phone="09121112233",
            birth_date_shamsi="1372/05/10",
            username="coach_sara",
            password="StrongPass!1",
            recovery_code="REC-1234",
            gender="خانم",
        )
        self.assertEqual(u_f.gender, "female")

        u_m = auth_mod.register_trainer(
            first_name="علی",
            last_name="کریمی",
            phone="09123334455",
            birth_date_shamsi="1368/02/20",
            username="coach_ali",
            password="StrongPass!2",
            recovery_code="REC-5678",
            gender="male",
        )
        self.assertEqual(u_m.gender, "male")

        trainers = {t["username"]: t for t in auth_mod.get_all_trainers()}
        self.assertEqual(trainers["coach_sara"]["gender"], "female")
        self.assertEqual(trainers["coach_ali"]["gender"], "male")

        # Update trainer gender via update_trainer_profile
        sara_id = trainers["coach_sara"]["id"]
        ok_u = auth_mod.update_trainer_profile(
            user_id=sara_id,
            first_name="سارا",
            last_name="رضایی",
            phone="09121112233",
            birth_date_shamsi="1372/05/10",
            photo_path=None,
            username="coach_sara",
            gender="male",
        )
        self.assertTrue(ok_u)
        trainers_after = {t["username"]: t for t in auth_mod.get_all_trainers()}
        self.assertEqual(trainers_after["coach_sara"]["gender"], "male")


class TrainerRegisterDialogFlowAndVisualQATest(unittest.TestCase):
    """Layers 3 & 5: PyQt6 Step 1/2 flow, gender photo preservation, theme teardown & 4 PNG renders."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        fonts_dir = config.BASE_DIR / "resources" / "fonts"
        for font_name in ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf", "segoeui.ttf"):
            fp = fonts_dir / font_name
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 10))
        Path(QA_DIR).mkdir(parents=True, exist_ok=True)

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_treg_ui_"))
        self.db_path = self.tmp_dir / "ui_reg.db"
        self.orig_engine = db_conn.engine
        self.orig_session = db_conn.SessionLocal
        self.engine = create_engine(f"sqlite:///{self.db_path}", connect_args={"check_same_thread": False})
        self.SessionLocal = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=self.engine, expire_on_commit=False))
        Base.metadata.create_all(self.engine)
        db_conn.engine = self.engine
        db_conn.SessionLocal = self.SessionLocal

        self._svg_patch = patch.object(ThemeManager, "update_svg_arrows", return_value=None)
        self._svg_patch.start()
        ThemeManager.apply_theme("crimson_fury", self.app)

    def tearDown(self):
        self._svg_patch.stop()
        ThemeManager.apply_theme("crimson_fury", self.app)
        try:
            self.SessionLocal.remove()
            self.engine.dispose()
        except Exception:
            pass
        db_conn.engine = self.orig_engine
        db_conn.SessionLocal = self.orig_session
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_step_flow_gender_custom_photo_eye_toggles_submit_and_teardown(self):
        custom_img = self.tmp_dir / "custom_avatar.png"
        Image.new("RGB", (120, 120), color=(40, 120, 200)).save(custom_img)

        dlg = TrainerRegisterDialog()
        try:
            with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "critical", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok), \
                 patch.object(QMessageBox, "exec", return_value=0):
                # Initial state: Step 1, male
                self.assertEqual(dlg.stack.currentIndex(), 0)
                self.assertEqual(dlg.selected_gender, "male")
                self.assertEqual(dlg.lbl_gender_pill.text(), "مربی آقا")

                # Step 1 validation blocks advancing when empty
                dlg._on_next_step_clicked()
                self.assertEqual(dlg.stack.currentIndex(), 0)

                # Set custom photo and toggle gender -> custom photo MUST be preserved!
                dlg.selected_photo_path = str(custom_img)
                dlg.set_gender("female")
                self.assertEqual(dlg.selected_gender, "female")
                self.assertEqual(dlg.lbl_gender_pill.text(), "مربی خانم")
                self.assertEqual(dlg.selected_photo_path, str(custom_img))

                # Fill valid Step 1 (with Persian digits in phone) -> advances cleanly to Step 2
                dlg.txt_first_name.setText("مینا")
                dlg.txt_last_name.setText("کاظمی")
                dlg.txt_phone.setText("۰۹۱۲۳۴۵۶۷۸۹")
                dlg.picker_birth_date.set_date("1374/03/15")
                dlg._on_next_step_clicked()
                self.assertEqual(dlg.stack.currentIndex(), 1)

                # Live username pill & availability hint
                dlg.txt_username.setText("coach_mina")
                self.app.processEvents()
                self.assertFalse(dlg.lbl_hero_username.isHidden())
                self.assertIn("coach_mina", dlg.lbl_hero_username.text())
                self.assertFalse(dlg.lbl_username_hint.isHidden())

                # Eye toggles switch EchoMode cleanly
                for btn, field in (
                    (dlg.btn_eye1, dlg.txt_password),
                    (dlg.btn_eye2, dlg.txt_password_confirm),
                    (dlg.btn_eye3, dlg.txt_recovery_code),
                    (dlg.btn_eye4, dlg.txt_recovery_confirm),
                ):
                    self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Password)
                    btn.click()
                    self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Normal)
                    btn.click()
                    self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Password)

                # Step 1 calendar button uses crisp vector icon (no blank emoji box)
                self.assertEqual(dlg.picker_birth_date.btn_calendar.text(), "")
                self.assertFalse(dlg.picker_birth_date.btn_calendar.icon().isNull())

                # Password & recovery mismatch show inline error labels on submit
                # WITHOUT shifting recovery_card or step2_card vertically!
                self.app.processEvents()
                rec_y_before = dlg.recovery_card.y()
                dlg.txt_password.setText("StrongPass!1")
                dlg.txt_password_confirm.setText("WrongPass!1")
                dlg.txt_recovery_code.setText("REC-1111")
                dlg.txt_recovery_confirm.setText("REC-2222")
                dlg.do_register()
                self.app.processEvents()
                self.assertFalse(dlg.lbl_pass_confirm_error.isHidden())
                self.assertIn("مغایرت", dlg.lbl_pass_confirm_error.text())
                self.assertEqual(dlg.recovery_card.y(), rec_y_before)

                dlg.txt_password_confirm.setText("StrongPass!1")
                dlg.do_register()
                self.app.processEvents()
                self.assertFalse(dlg.lbl_rec_confirm_error.isHidden())
                self.assertIn("مغایرت", dlg.lbl_rec_confirm_error.text())

                # Fix mismatches and submit -> emits registration_success and persists female gender
                emitted = []
                dlg.registration_success.connect(lambda: emitted.append(True))
                dlg.txt_recovery_confirm.setText("REC-1111")
                dlg.do_register()

                self.assertEqual(emitted, [True])
                with self.SessionLocal() as sess:
                    u = sess.query(User).filter_by(username="coach_mina").one()
                    self.assertEqual(u.gender, "female")
                    self.assertEqual(u.phone, "09123456789")
        finally:
            dlg.close()

        # Theme switch AFTER dialog closed must NOT raise RuntimeError
        ThemeManager.apply_theme("olympic_white", self.app)
        ThemeManager.apply_theme("crimson_fury", self.app)

    def test_02_visual_qa_renders_model1_dark_and_light(self):
        # 1) Step 1 Male Dark
        ThemeManager.apply_theme("crimson_fury", self.app)
        dlg1 = TrainerRegisterDialog()
        try:
            dlg1.txt_first_name.setText("آرش")
            dlg1.txt_last_name.setText("کریمی")
            dlg1.txt_phone.setText("09123456789")
            dlg1.set_gender("male")
            dlg1.show()
            self.app.processEvents()
            dlg1.grab().save(f"{QA_DIR}/trainer_reg_qa_step1_male_dark.png")

            # 3) Step 2 Dark (clean valid strong password)
            dlg1.go_to_step(1)
            dlg1.txt_username.setText("arash_coach")
            dlg1.txt_password.setText("StrongPass!99")
            dlg1.txt_password_confirm.setText("StrongPass!99")
            dlg1.txt_recovery_code.setText("RECOVER-2026")
            dlg1.txt_recovery_confirm.setText("RECOVER-2026")
            self.app.processEvents()
            rec_card_y_clean = dlg1.recovery_card.y()
            dlg1.grab().save(f"{QA_DIR}/trainer_reg_qa_step2_dark.png")

            # 4) Step 2 Mismatch Error Dark (trigger validation so inline red error renders)
            dlg1.txt_password_confirm.setText("Mismatch!11")
            dlg1.txt_recovery_confirm.setText("WRONG-0000")
            with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Ok):
                dlg1.do_register()
            self.app.processEvents()
            self.assertEqual(dlg1.recovery_card.y(), rec_card_y_clean)
            dlg1.grab().save(f"{QA_DIR}/trainer_reg_qa_step2_mismatch_dark.png")
        finally:
            dlg1.close()

        # 2) Step 1 Female Light
        ThemeManager.apply_theme("olympic_white", self.app)
        dlg2 = TrainerRegisterDialog()
        try:
            dlg2.txt_first_name.setText("سارا")
            dlg2.txt_last_name.setText("رضایی")
            dlg2.txt_phone.setText("09129876543")
            dlg2.set_gender("female")
            dlg2.show()
            self.app.processEvents()
            dlg2.grab().save(f"{QA_DIR}/trainer_reg_qa_step1_female_light.png")
        finally:
            dlg2.close()


if __name__ == "__main__":
    unittest.main()
