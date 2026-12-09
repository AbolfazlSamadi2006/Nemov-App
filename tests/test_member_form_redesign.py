import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QImage
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089\scratch\member_form_qa"
)


class TestMemberFormRedesign(unittest.TestCase):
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
        from nemov.utils.theme_manager import ThemeManager

        self._tmp_dir = tempfile.TemporaryDirectory()
        self.avatar_path = str(Path(self._tmp_dir.name) / "athlete.png")
        img = QImage(160, 160, QImage.Format.Format_RGB32)
        img.fill(QColor("#2563EB"))
        self.assertTrue(img.save(self.avatar_path, "PNG"))

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()
        self._tmp_dir.cleanup()

    def _new_dialog(self, member_data=None, draft_data=None):
        from nemov.views.member_form_dialog import MemberFormDialog

        with patch.object(MemberFormDialog, "_init_draft_persistence", return_value=None):
            dlg = MemberFormDialog(member_data=member_data, draft_data=draft_data)
        return dlg

    # ------------------------------------------------------------------
    # 1. Bi-directional Duration Pills & Manual Expiry Date Sync
    # ------------------------------------------------------------------
    def test_01_duration_pills_and_manual_expiry_bidirectional_sync(self):
        from nemov.utils.jalali_date import add_days_shamsi, add_months_shamsi

        dlg = self._new_dialog()
        try:
            start_1 = "1405/09/18"
            dlg.picker_start.setText(start_1)
            self.app.processEvents()

            # Default state: 1-month selected
            self.assertEqual(dlg._selected_duration_months, 1)
            self.assertTrue(dlg.btn_dur_1m.property("selected_duration"))
            self.assertFalse(dlg.btn_dur_3m.property("selected_duration"))
            self.assertFalse(dlg.btn_dur_6m.property("selected_duration"))
            self.assertEqual(dlg.picker_expire.text(), add_months_shamsi(start_1, 1))

            # Click 3-month pill -> expiry updates to +3 months & only 3m selected
            dlg.btn_dur_3m.click()
            self.app.processEvents()
            self.assertEqual(dlg._selected_duration_months, 3)
            self.assertEqual(dlg.picker_expire.text(), add_months_shamsi(start_1, 3))
            self.assertFalse(dlg.btn_dur_1m.property("selected_duration"))
            self.assertTrue(dlg.btn_dur_3m.property("selected_duration"))
            self.assertFalse(dlg.btn_dur_6m.property("selected_duration"))

            # Change start date while 3-month is active -> auto-calculates +3 months from new start
            start_2 = "1405/10/05"
            dlg.picker_start.setText(start_2)
            self.app.processEvents()
            self.assertEqual(dlg._selected_duration_months, 3)
            self.assertEqual(dlg.picker_expire.text(), add_months_shamsi(start_2, 3))

            # Click 6-month pill -> expiry updates to +6 months
            dlg.btn_dur_6m.click()
            self.app.processEvents()
            self.assertEqual(dlg._selected_duration_months, 6)
            self.assertEqual(dlg.picker_expire.text(), add_months_shamsi(start_2, 6))
            self.assertTrue(dlg.btn_dur_6m.property("selected_duration"))

            # Manually pick 3-month date -> 3-month pill activates automatically
            dlg.picker_expire.setText(add_months_shamsi(start_2, 3))
            self.app.processEvents()
            self.assertEqual(dlg._selected_duration_months, 3)
            self.assertTrue(dlg.btn_dur_3m.property("selected_duration"))
            self.assertFalse(dlg.btn_dur_6m.property("selected_duration"))

            # Manually pick 1-month date -> 1-month pill activates automatically
            dlg.picker_expire.setText(add_months_shamsi(start_2, 1))
            self.app.processEvents()
            self.assertEqual(dlg._selected_duration_months, 1)
            self.assertTrue(dlg.btn_dur_1m.property("selected_duration"))

            # Manually pick custom date (not 1/3/6 months) -> ALL pills deselected
            custom_exp = add_days_shamsi(start_2, 45)
            dlg.picker_expire.setText(custom_exp)
            self.app.processEvents()
            self.assertIsNone(dlg._selected_duration_months)
            self.assertFalse(dlg.btn_dur_1m.property("selected_duration"))
            self.assertFalse(dlg.btn_dur_3m.property("selected_duration"))
            self.assertFalse(dlg.btn_dur_6m.property("selected_duration"))

            # Changing membership type while manual custom date is set preserves custom expiry
            dlg.combo_membership.setCurrentIndex(2)
            self.app.processEvents()
            self.assertEqual(dlg.picker_expire.text(), custom_exp)
        finally:
            dlg.close()
            dlg.deleteLater()

        # Existing member with 3-month duration loads with 3-month pill selected
        m_3m = SimpleNamespace(
            id=10,
            first_name="آرش",
            last_name="کاظمی",
            phone="09123456789",
            job="",
            height_cm=178.0,
            initial_weight_kg=76.5,
            photo_path="",
            gender="male",
            activity_level="moderately_active",
            membership_type="12_sessions",
            status="active",
            registration_date_shamsi="1405/09/01",
            insurance_date_shamsi="",
            tuition_fee=1800000,
            birth_date_shamsi="1376/04/12",
            membership_start_shamsi="1405/09/01",
            membership_expire_shamsi=add_months_shamsi("1405/09/01", 3),
            notes="",
        )
        dlg_edit = self._new_dialog(member_data=m_3m)
        try:
            self.assertEqual(dlg_edit._selected_duration_months, 3)
            self.assertTrue(dlg_edit.btn_dur_3m.property("selected_duration"))
        finally:
            dlg_edit.close()
            dlg_edit.deleteLater()

        # Existing member with custom 45-day span loads with NO pill selected
        m_custom = SimpleNamespace(**{**vars(m_3m), "membership_expire_shamsi": add_days_shamsi("1405/09/01", 45)})
        dlg_custom = self._new_dialog(member_data=m_custom)
        try:
            self.assertIsNone(dlg_custom._selected_duration_months)
            self.assertFalse(dlg_custom.btn_dur_1m.property("selected_duration"))
            self.assertFalse(dlg_custom.btn_dur_3m.property("selected_duration"))
            self.assertFalse(dlg_custom.btn_dur_6m.property("selected_duration"))
        finally:
            dlg_custom.close()
            dlg_custom.deleteLater()

    # ------------------------------------------------------------------
    # 2. RTL ComboBoxes, Gender Segmented Toggle, Labels & Live KPI Sidebar
    # ------------------------------------------------------------------
    def test_02_rtl_comboboxes_gender_segmented_and_live_sidebar_kpis(self):
        from nemov.views.member_form_dialog import _RTLComboBox

        dlg = self._new_dialog()
        try:
            # Verify true RTL comboboxes
            expected_align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter
            for cmb in (dlg.combo_activity, dlg.combo_membership, dlg.combo_status):
                self.assertIsInstance(cmb, _RTLComboBox)
                self.assertEqual(cmb.layoutDirection(), Qt.LayoutDirection.RightToLeft)
                self.assertIsNotNone(cmb.lineEdit())
                self.assertTrue(cmb.lineEdit().isReadOnly())
                self.assertEqual(cmb.lineEdit().alignment(), expected_align)

            # Verify updated physical field labels
            label_texts = [lbl.text() for lbl in dlg.findChildren(QLabel)]
            self.assertIn("قد ورزشکار (cm):", label_texts)
            self.assertIn("وزن ورزشکار (kg):", label_texts)

            # Segmented gender two-way sync
            dlg.btn_gender_female.click()
            self.assertEqual(dlg.combo_gender.currentData(), "female")
            self.assertEqual(dlg.get_data()["gender"], "female")

            dlg.btn_gender_male.click()
            self.assertEqual(dlg.combo_gender.currentData(), "male")
            self.assertEqual(dlg.get_data()["gender"], "male")

            # Live sidebar name & phone updates (Persian + English + empty)
            dlg.txt_first_name.setText("آرش")
            dlg.txt_last_name.setText("کاظمی")
            dlg.txt_phone.setText("09123456789")
            self.assertEqual(dlg.lbl_sidebar_name.text(), "آرش کاظمی")
            self.assertEqual(dlg.lbl_sidebar_phone.text(), "09123456789")

            dlg.txt_first_name.setText("John")
            dlg.txt_last_name.setText("Doe")
            self.assertEqual(dlg.lbl_sidebar_name.text(), "John Doe")

            dlg.txt_first_name.setText("")
            dlg.txt_last_name.setText("")
            dlg.txt_phone.setText("")
            self.assertEqual(dlg.lbl_sidebar_name.text(), "ورزشکار جدید")
            self.assertEqual(dlg.lbl_sidebar_phone.text(), "شماره تماس ثبت نشده")

            # Live KPI BMI/BMR/TDEE updates + boundary reset
            dlg.spin_height.setValue(178.0)
            dlg.spin_weight.setValue(76.5)
            self.assertEqual(dlg.lbl_bmi_value.text(), "24.1")
            self.assertEqual(dlg.lbl_bmi_sub.text(), "وزن نرمال")
            self.assertIn("kcal", dlg.lbl_bmr_value.text())
            self.assertIn("kcal", dlg.lbl_tdee_value.text())

            dlg.spin_height.setValue(0.0)
            self.assertEqual(dlg.lbl_bmi_value.text(), "-")
            self.assertEqual(dlg.lbl_bmr_value.text(), "-")
            self.assertEqual(dlg.lbl_tdee_value.text(), "-")

            # Corrupt/missing photo path never crashes avatar refresh
            dlg.photo_path = "nonexistent_photo_xyz.png"
            dlg._refresh_avatar_preview()
            self.assertFalse(dlg.lbl_avatar.pixmap().isNull())
        finally:
            dlg.close()
            dlg.deleteLater()

    # ------------------------------------------------------------------
    # 3. Tab Switching, Validation Auto-Switch & Draft Restore
    # ------------------------------------------------------------------
    def test_03_tabs_validation_switch_and_draft_restore(self):
        from nemov.views.member_form_dialog import MemberFormDialog

        dlg = self._new_dialog()
        try:
            self.assertEqual(dlg.tab_stack.currentIndex(), 0)
            dlg.btn_tab_details.click()
            self.assertEqual(dlg.tab_stack.currentIndex(), 1)

            # Saving from Tab 1 with missing required fields auto-switches back to Tab 0
            dlg.txt_first_name.setText("")
            dlg.txt_last_name.setText("")
            dlg.txt_phone.setText("")
            with patch("nemov.views.member_form_dialog.QMessageBox.warning") as m_warn:
                dlg.save()
                m_warn.assert_called_once()
            self.assertEqual(dlg.tab_stack.currentIndex(), 0)

            # Draft restore populates both tabs, gender toggle, duration pill, photo, and KPIs
            with patch("nemov.services.draft_service.DebouncedDraftBinder") as m_binder_cls:
                m_binder_cls.return_value.suspended.return_value.__enter__ = lambda _s: None
                m_binder_cls.return_value.suspended.return_value.__exit__ = lambda *_a: None
                draft = {
                    "draft_id": "member_form_test_1",
                    "payload": {
                        "first_name": "سارا",
                        "last_name": "محمدی",
                        "phone": "09351112233",
                        "job": "طراح",
                        "gender": "female",
                        "birth_date_shamsi": "1378/02/15",
                        "height_cm": 168.0,
                        "initial_weight_kg": 60.0,
                        "activity_level": "lightly_active",
                        "registration_date_shamsi": "1405/09/10",
                        "insurance_date_shamsi": "1405/05/01",
                        "tuition_fee": 2000000,
                        "membership_type": "16_sessions",
                        "membership_start_shamsi": "1405/09/10",
                        "membership_expire_shamsi": "1405/12/10",
                        "photo_path": self.avatar_path,
                        "notes": "برنامه فیتنس",
                        "status": "active",
                    },
                }
                dlg_draft = MemberFormDialog(draft_data=draft)
                try:
                    self.assertEqual(dlg_draft.lbl_sidebar_name.text(), "سارا محمدی")
                    self.assertEqual(dlg_draft.combo_gender.currentData(), "female")
                    self.assertEqual(dlg_draft._selected_duration_months, 3)
                    self.assertTrue(dlg_draft.btn_dur_3m.property("selected_duration"))
                    self.assertEqual(dlg_draft.lbl_bmi_sub.text(), "وزن نرمال")
                finally:
                    dlg_draft.close()
                    dlg_draft.deleteLater()
        finally:
            dlg.close()
            dlg.deleteLater()

    # ------------------------------------------------------------------
    # 4. Visual, Geometry & Multi-Theme QA (Dark & Light, Tab 1 & Tab 2)
    # ------------------------------------------------------------------
    def test_04_visual_geometry_and_multi_theme_qa_screenshots(self):
        from nemov.utils.theme_manager import ThemeManager
        from nemov.utils.jalali_date import add_months_shamsi

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)

        with patch("PyQt6.QtGui.QScreen.availableGeometry", return_value=QRect(0, 0, 1280, 680)):
            dlg = self._new_dialog()
            try:
                dlg.txt_first_name.setText("آرش")
                dlg.txt_last_name.setText("کاظمی")
                dlg.txt_phone.setText("09123456789")
                dlg.txt_job.setText("مهندس نرم‌افزار")
                dlg.txt_tuition_fee.setText("1800000")
                dlg.spin_height.setValue(178.0)
                dlg.spin_weight.setValue(76.5)
                dlg.picker_birth.setText("1376/04/12")
                dlg.picker_insurance.setText("1405/06/01")
                dlg.picker_start.setText("1405/09/18")
                dlg.picker_expire.setText(add_months_shamsi("1405/09/18", 1))
                dlg.txt_notes.setText("هدف: افزایش حجم عضلانی و بهبود استقامت")
                dlg.photo_path = self.avatar_path
                dlg._refresh_avatar_preview()

                dlg.show()
                self.app.processEvents()

                sa = dlg.findChild(QScrollArea, "member_form_scroll")
                self.assertIsNotNone(sa)
                self.assertEqual(dlg.layoutDirection(), Qt.LayoutDirection.RightToLeft)
                self.assertFalse(sa.horizontalScrollBar().isVisible(), "Unexpected horizontal scrollbar at 1280x680")
                self.assertFalse(sa.verticalScrollBar().isVisible(), "Unexpected vertical scrollbar at 1280x680")
                self.assertTrue(dlg.rect().contains(dlg.btn_save.geometry()))
                self.assertTrue(dlg.rect().contains(dlg.btn_cancel.geometry()))

                # Dark Theme - Tab 1 & Tab 2
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                dlg._switch_tab(0)
                self.app.processEvents()
                dlg.grab().save(str(QA_OUT_DIR / "dark_tab1.png"))

                dlg._switch_tab(1)
                self.app.processEvents()
                dlg.grab().save(str(QA_OUT_DIR / "dark_tab2.png"))

                # Light Theme - Tab 1 & Tab 2
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                dlg._switch_tab(0)
                self.app.processEvents()
                dlg.grab().save(str(QA_OUT_DIR / "light_tab1.png"))

                dlg._switch_tab(1)
                self.app.processEvents()
                dlg.grab().save(str(QA_OUT_DIR / "light_tab2.png"))
            finally:
                dlg.close()
                dlg.deleteLater()

        # Deleting dialog must not crash subsequent theme switches
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
