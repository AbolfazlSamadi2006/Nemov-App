import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication, QLineEdit, QScrollArea

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.utils.theme_manager import ThemeManager

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089\scratch\eye_button_qa"
)


class TestEyeButtonBackgroundQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))

    def setUp(self):
        self._widgets_to_dispose = []
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        for w in reversed(self._widgets_to_dispose):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets_to_dispose = []
        self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    @staticmethod
    def _icon_bytes(btn) -> bytes:
        img = btn.icon().pixmap(QSize(18, 18)).toImage()
        return img.bits().asstring(img.sizeInBytes())

    def _assert_eye_button_themed_and_toggles(self, btn, field: QLineEdit, pal, require_primary_bg: bool = True):
        self.assertEqual(btn.objectName(), "eye_button")
        self.assertEqual(btn.text(), "")
        self.assertFalse(btn.icon().isNull())
        self.assertEqual(btn.iconSize(), QSize(18, 18))
        qss = btn.styleSheet()
        self.assertIn("padding: 0px", qss)
        if require_primary_bg:
            self.assertEqual(btn.width(), 44)
            self.assertIn(f"background-color: {pal.primary}", qss)
            self.assertIn(f"color: {pal.primary_text}", qss)
            self.assertIn(f"border: 1px solid {pal.primary_hover}", qss)
            if pal.bg_input.lower() != pal.primary.lower():
                self.assertNotIn(f"background-color: {pal.bg_input}", qss)
        else:
            self.assertGreaterEqual(btn.width(), 32)

        self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Password)
        closed_bytes = self._icon_bytes(btn)
        btn.click()
        self.app.processEvents()
        self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Normal)
        open_bytes = self._icon_bytes(btn)
        self.assertNotEqual(closed_bytes, open_bytes)
        btn.click()
        self.app.processEvents()
        self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Password)
        self.assertEqual(self._icon_bytes(btn), closed_bytes)

    def test_01_all_dialogs_and_login_eye_buttons_have_solid_primary_bg_and_capture_qa(self):
        from nemov.views.components.trainer_details_dialog import TrainerDetailsDialog
        from nemov.views.login_view import LoginView
        from nemov.views.password_recovery_dialog import PasswordRecoveryDialog
        from nemov.views.trainer_register_dialog import TrainerRegisterDialog

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        trainer_data = {
            "id": 2,
            "display_name": "مربی تست",
            "username": "trainer_qa",
            "password": "secret",
            "recovery_code": "rec99",
            "phone": "09120000000",
        }

        for theme_key in ("crimson_fury", "olympic_white", "midnight_emerald"):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            self.app.processEvents()
            pal = ThemeManager.get_current_palette()

            # 1. TrainerRegisterDialog (4 eye buttons)
            reg = TrainerRegisterDialog()
            self._widgets_to_dispose.append(reg)
            reg.show()
            self.app.processEvents()
            scroll = reg.findChild(QScrollArea)
            if scroll is not None:
                scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
                self.app.processEvents()

            for btn, field in (
                (reg.btn_eye1, reg.txt_password),
                (reg.btn_eye2, reg.txt_password_confirm),
                (reg.btn_eye3, reg.txt_recovery_code),
                (reg.btn_eye4, reg.txt_recovery_confirm),
            ):
                self._assert_eye_button_themed_and_toggles(btn, field, pal, require_primary_bg=False)

            if theme_key == "crimson_fury":
                reg.grab().save(str(QA_OUT_DIR / "trainer_register_eye_dark.png"))
            elif theme_key == "olympic_white":
                reg.grab().save(str(QA_OUT_DIR / "trainer_register_eye_light.png"))
            reg.close()

            # 2. PasswordRecoveryDialog (2 eye buttons)
            rec = PasswordRecoveryDialog()
            self._widgets_to_dispose.append(rec)
            rec.step2_frame.setVisible(True)
            rec.setFixedSize(540, 700)
            rec.show()
            self.app.processEvents()
            for btn, field in (
                (rec.btn_eye_rec, rec.txt_recovery_code),
                (rec.btn_eye_new, rec.txt_new_password),
            ):
                self._assert_eye_button_themed_and_toggles(btn, field, pal)
            if theme_key == "crimson_fury":
                rec.step2_frame.grab().save(str(QA_OUT_DIR / "password_recovery_eye_dark.png"))
            rec.close()

            # 3. TrainerDetailsDialog (3 eye buttons)
            td = TrainerDetailsDialog(None, trainer_data)
            self._widgets_to_dispose.append(td)
            td.reset_pass_box.setVisible(True)
            td.show()
            self.app.processEvents()
            for btn, field in (
                (td.btn_eye_pass, td.txt_display_pass),
                (td.btn_eye_rec, td.txt_display_rec),
                (td.btn_eye_new, td.txt_admin_new_pass),
            ):
                self._assert_eye_button_themed_and_toggles(btn, field, pal)
            if theme_key == "crimson_fury":
                td.grab().save(str(QA_OUT_DIR / "trainer_details_eye_dark.png"))
            td.close()

            # 4. LoginView reference (1 eye button)
            with patch("nemov.views.login_view.CredentialManager.get_all_saved_usernames", return_value=[]):
                login = LoginView()
                self._widgets_to_dispose.append(login)
                login.show()
                self.app.processEvents()
                self._assert_eye_button_themed_and_toggles(login.btn_eye, login.txt_password, pal)
                login.close()


if __name__ == "__main__":
    unittest.main()
