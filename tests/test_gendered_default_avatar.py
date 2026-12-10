"""Unit & PyQt6 visual QA tests for Hybrid C+B gendered default avatars."""

import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QBuffer, QIODevice, Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QApplication, QLabel

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from nemov.utils.image_utils import (
    clear_circular_avatar_cache,
    get_gender_default_avatar,
    get_gender_default_avatar_svg,
    normalize_gender_key,
)
from nemov.utils.theme_manager import ThemeManager
from nemov.views.dashboard_view import DashboardView
from nemov.views.member_form_dialog import MemberFormDialog
from nemov.views.member_list_view import MemberListView


ARTIFACT_DIR = Path(r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089")


def _pixmap_bytes(pm: QPixmap) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(buf.data())


class GenderedDefaultAvatarTest(unittest.TestCase):
    """Covers normalize_gender_key, SVG/QPixmap caching, live form switching, tables, and visual QA."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        clear_circular_avatar_cache()
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_avatar_qa_"))

    def tearDown(self):
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_normalize_gender_key_handles_persian_english_empty_and_invalid(self):
        for val in ("female", "FEMALE", "خانم", "  خانم  ", "زن", "f", "woman"):
            self.assertEqual(normalize_gender_key(val), "female", f"Expected female for {val!r}")
        for val in ("male", "آقا", "مرد", "", None, "other", "123"):
            self.assertEqual(normalize_gender_key(val), "male", f"Expected male for {val!r}")

    def test_02_hybrid_cb_pixmaps_are_distinct_across_gender_theme_and_sizes(self):
        male_svg = get_gender_default_avatar_svg("male", is_dark=True)
        female_svg = get_gender_default_avatar_svg("female", is_dark=True)
        self.assertIn("#38BDF8", male_svg)
        self.assertIn("#FB7185", female_svg)

        m_dark = get_gender_default_avatar("آقا", size=82, is_dark=True)
        f_dark = get_gender_default_avatar("خانم", size=82, is_dark=True)
        m_light = get_gender_default_avatar("male", size=82, is_dark=False)
        f_light = get_gender_default_avatar("female", size=82, is_dark=False)
        m_small = get_gender_default_avatar("male", size=34, is_dark=True)

        for pm, exp_sz in ((m_dark, 82), (f_dark, 82), (m_light, 82), (f_light, 82), (m_small, 34)):
            self.assertFalse(pm.isNull())
            self.assertEqual((pm.width(), pm.height()), (exp_sz, exp_sz))

        self.assertNotEqual(_pixmap_bytes(m_dark), _pixmap_bytes(f_dark))
        self.assertNotEqual(_pixmap_bytes(m_dark), _pixmap_bytes(m_light))
        self.assertNotEqual(_pixmap_bytes(f_dark), _pixmap_bytes(f_light))
        # Cache consistency
        self.assertIs(get_gender_default_avatar("male", size=82, is_dark=True), m_dark)

    def test_03_member_form_switches_avatar_live_and_preserves_custom_photo(self):
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        with (
            patch("nemov.services.draft_service.DraftService.list_drafts", return_value=[]),
            patch("nemov.services.draft_service.DraftService.save_draft"),
            patch("nemov.services.draft_service.DraftService.delete_draft"),
        ):
            dlg = MemberFormDialog()
            try:
                dlg.resize(900, 620)
                dlg.show()
                self.app.processEvents()

                # Starts as Male (آقا)
                self.assertEqual(dlg.combo_gender.currentData(), "male")
                self.assertEqual(dlg.lbl_avatar.property("default_avatar_gender"), "male")
                male_bytes = _pixmap_bytes(dlg.lbl_avatar.pixmap())

                # Render dark male QA screenshot of the profile card
                if ARTIFACT_DIR.exists():
                    dlg.lbl_avatar.parentWidget().grab().save(
                        str(ARTIFACT_DIR / "qa_avatar_form_male_dark.png")
                    )

                # Switch to Female (خانم) -> avatar immediately updates!
                dlg.btn_gender_female.click()
                self.app.processEvents()
                self.assertEqual(dlg.combo_gender.currentData(), "female")
                self.assertEqual(dlg.lbl_avatar.property("default_avatar_gender"), "female")
                female_bytes = _pixmap_bytes(dlg.lbl_avatar.pixmap())
                self.assertNotEqual(male_bytes, female_bytes)

                if ARTIFACT_DIR.exists():
                    dlg.lbl_avatar.parentWidget().grab().save(
                        str(ARTIFACT_DIR / "qa_avatar_form_female_dark.png")
                    )

                # Light theme render QA check
                ThemeManager.apply_theme("olympic_white", self.app, animate=False)
                dlg._refresh_avatar_preview()
                self.app.processEvents()
                if ARTIFACT_DIR.exists():
                    dlg.lbl_avatar.parentWidget().grab().save(
                        str(ARTIFACT_DIR / "qa_avatar_form_female_light.png")
                    )

                # Switch back to Male (آقا)
                ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
                dlg.btn_gender_male.click()
                self.app.processEvents()
                self.assertEqual(_pixmap_bytes(dlg.lbl_avatar.pixmap()), male_bytes)

                # Custom user photo must NOT be overwritten when toggling gender
                custom_img_path = self.tmp_dir / "custom_athlete.png"
                img = QImage(120, 120, QImage.Format.Format_ARGB32)
                img.fill(Qt.GlobalColor.green)
                self.assertTrue(img.save(str(custom_img_path)))

                dlg.photo_path = str(custom_img_path)
                dlg._refresh_avatar_preview()
                self.app.processEvents()
                custom_bytes = _pixmap_bytes(dlg.lbl_avatar.pixmap())
                self.assertEqual(dlg.lbl_avatar.property("default_avatar_gender"), "")

                dlg.btn_gender_female.click()
                self.app.processEvents()
                self.assertEqual(_pixmap_bytes(dlg.lbl_avatar.pixmap()), custom_bytes)
            finally:
                dlg.close()
                dlg.deleteLater()

    def test_04_loading_existing_female_member_without_photo_renders_female_avatar(self):
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        female_member = SimpleNamespace(
            id=77,
            first_name="سارا",
            last_name="احمدی",
            phone="09120001122",
            job="",
            gender="خانم",
            birth_date_shamsi="1378/04/12",
            height_cm=166.0,
            initial_weight_kg=58.0,
            activity_level="moderately_active",
            membership_type="12 جلسه در ماه",
            status="active",
            registration_date_shamsi="1405/09/01",
            insurance_date_shamsi="",
            tuition_fee=1200000,
            membership_start_shamsi="1405/09/01",
            membership_expire_shamsi="1405/10/01",
            notes="",
            photo_path=None,
        )
        with (
            patch("nemov.services.draft_service.DraftService.list_drafts", return_value=[]),
            patch("nemov.services.draft_service.DraftService.save_draft"),
            patch("nemov.services.draft_service.DraftService.delete_draft"),
        ):
            dlg = MemberFormDialog(member_data=female_member)
            try:
                self.assertEqual(dlg.combo_gender.currentData(), "female")
                self.assertEqual(dlg.lbl_avatar.property("default_avatar_gender"), "female")
                expected_female = get_gender_default_avatar("female", size=82, is_dark=True)
                self.assertEqual(_pixmap_bytes(dlg.lbl_avatar.pixmap()), _pixmap_bytes(expected_female))
            finally:
                dlg.close()
                dlg.deleteLater()

    def test_05_member_list_and_dashboard_render_gendered_placeholders(self):
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        mock_members = [
            SimpleNamespace(
                id=1,
                full_name="رضا محمدی",
                first_name="رضا",
                last_name="محمدی",
                gender="male",
                phone="09111111111",
                membership_type="۸ جلسه در ماه",
                membership_expire_shamsi="1406/01/01",
                status="active",
                photo_path=None,
                trainer=None,
                trainer_name="مربی تست",
            ),
            SimpleNamespace(
                id=2,
                full_name="مریم کریمی",
                first_name="مریم",
                last_name="کریمی",
                gender="خانم",
                phone="09222222222",
                membership_type="۱۲ جلسه در ماه",
                membership_expire_shamsi="1406/01/01",
                status="active",
                photo_path=None,
                trainer=None,
                trainer_name="مربی تست",
            ),
        ]

        with patch("nemov.views.member_list_view.MemberService.get_all_members", return_value=mock_members):
            mlv = MemberListView()
            try:
                mlv.load_members(refresh_total=True)
                self.assertEqual(mlv.table.rowCount(), 2)
                m_lbl = mlv.table.cellWidget(0, 1).findChild(QLabel, "member_avatar_placeholder")
                f_lbl = mlv.table.cellWidget(1, 1).findChild(QLabel, "member_avatar_placeholder")
                self.assertEqual(m_lbl.property("avatar_gender"), "male")
                self.assertEqual(f_lbl.property("avatar_gender"), "female")
                self.assertEqual(m_lbl.text(), "")
                self.assertEqual(f_lbl.text(), "")
                self.assertNotEqual(_pixmap_bytes(m_lbl.pixmap()), _pixmap_bytes(f_lbl.pixmap()))
            finally:
                mlv.close()
                mlv.deleteLater()

        with patch("nemov.views.dashboard_view.MemberService.get_all_members", return_value=mock_members):
            dv = DashboardView()
            try:
                dv.refresh_dashboard()
                self.assertEqual(dv.table.rowCount(), 2)
                m_lbl = dv.table.cellWidget(0, 0).findChild(QLabel, "member_avatar_placeholder")
                f_lbl = dv.table.cellWidget(1, 0).findChild(QLabel, "member_avatar_placeholder")
                self.assertEqual(m_lbl.property("avatar_gender"), "male")
                self.assertEqual(f_lbl.property("avatar_gender"), "female")
                self.assertNotEqual(_pixmap_bytes(m_lbl.pixmap()), _pixmap_bytes(f_lbl.pixmap()))
            finally:
                dv.close()
                dv.deleteLater()


if __name__ == "__main__":
    unittest.main()
