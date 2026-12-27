"""Unit & Visual QA tests for MemberDetailView avatar path resolution."""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

import config
from nemov.utils.image_utils import clear_circular_avatar_cache
from nemov.utils.theme_manager import ThemeManager
from nemov.views.member_detail_view import MemberDetailView

ARTIFACT_DIR = Path(r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089")


def _make_member(photo_path: str | None, gender: str = "male"):
    return SimpleNamespace(
        id=1,
        full_name="ابوالفضل صمدی",
        phone="09336427711",
        birth_date_shamsi="1380/01/01",
        gender=gender,
        height_cm=178.0,
        initial_weight_kg=75.0,
        activity_level="moderately_active",
        registration_date_shamsi="1405/05/01",
        insurance_date_shamsi="1405/05/01",
        membership_expire_shamsi="1405/08/01",
        tuition_fee=0,
        photo_path=photo_path,
    )


def _create_solid_photo(path: Path, color_hex: str = "#16A34A", size: int = 160) -> None:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(QColor(color_hex))
    assert img.save(str(path), "PNG")


class TestMemberDetailAvatarResolution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._orig_theme = ThemeManager.get_current_palette().key
        clear_circular_avatar_cache()

    def tearDown(self):
        ThemeManager.apply_theme(self._orig_theme, self.app)
        clear_circular_avatar_cache()

    def _open_view(self, member):
        with patch("nemov.views.member_detail_view.MemberService.get_member_by_id", return_value=member), \
             patch("nemov.views.member_detail_view.MemberService.get_health_record", return_value=None), \
             patch("nemov.views.assessment_view.AssessmentService.get_member_assessments", return_value=[]), \
             patch("nemov.views.member_detail_view.WorkoutService.get_member_assignments", return_value=[]), \
             patch("nemov.views.member_detail_view.NutritionService.get_member_assignments", return_value=[]):
            return MemberDetailView(member_id=member.id)

    def test_01_filename_only_photo_path_resolves_and_renders_visual_qa(self):
        with tempfile.TemporaryDirectory() as td:
            filename = "member_test_avatar_qa.png"
            full_path = Path(td) / filename
            _create_solid_photo(full_path, "#16A34A", 160)
            self.assertFalse(os.path.exists(filename))

            ThemeManager.apply_theme("crimson_fury", self.app)
            with patch.object(config, "PROFILE_PHOTOS_DIR", Path(td)):
                mdv = self._open_view(_make_member(filename))
                mdv.resize(980, 620)
                mdv.show()
                self.app.processEvents()

                self.assertTrue(mdv._has_avatar_photo)
                self.assertEqual(Path(mdv._avatar_photo_path).resolve(), full_path.resolve())
                pix = mdv.lbl_avatar.pixmap()
                self.assertIsNotNone(pix)
                self.assertFalse(pix.isNull())
                self.assertEqual(pix.width(), 100)
                self.assertEqual(pix.height(), 100)
                center = pix.toImage().pixelColor(50, 50)
                self.assertGreater(center.green(), center.red() + 60)
                self.assertGreater(center.green(), center.blue() + 60)

                ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
                mdv.grab().save(str(ARTIFACT_DIR / "member_detail_avatar_fix_qa.png"))
                mdv.close()

    def test_02_absolute_photo_path_loads_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            full_path = Path(td) / "abs_avatar.png"
            _create_solid_photo(full_path, "#2563EB", 140)
            mdv = self._open_view(_make_member(str(full_path)))
            self.assertTrue(mdv._has_avatar_photo)
            center = mdv.lbl_avatar.pixmap().toImage().pixelColor(50, 50)
            self.assertGreater(center.blue(), center.red() + 60)
            mdv.close()

    def test_03_empty_missing_and_corrupt_photo_paths_fallback_to_default(self):
        with tempfile.TemporaryDirectory() as td:
            corrupt = Path(td) / "corrupt.png"
            corrupt.write_bytes(b"not-a-valid-image")

            for bad_path in (None, "", "nonexistent_member_xyz.jpg", str(corrupt)):
                mdv = self._open_view(_make_member(bad_path))
                self.assertFalse(mdv._has_avatar_photo, f"Expected fallback for {bad_path!r}")
                self.assertIsNone(mdv._avatar_photo_path)
                pix = mdv.lbl_avatar.pixmap()
                self.assertIsNotNone(pix)
                self.assertFalse(pix.isNull())
                self.assertIn("background: transparent", mdv.lbl_avatar.styleSheet())
                mdv.close()

    def test_04_theme_switch_preserves_resolved_photo_and_updates_ring(self):
        with tempfile.TemporaryDirectory() as td:
            filename = "theme_switch_avatar.png"
            full_path = Path(td) / filename
            _create_solid_photo(full_path, "#9333EA", 160)

            ThemeManager.apply_theme("crimson_fury", self.app)
            with patch.object(config, "PROFILE_PHOTOS_DIR", Path(td)):
                mdv = self._open_view(_make_member(filename))
                self.assertTrue(mdv._has_avatar_photo)
                dark_ring = mdv.lbl_avatar.pixmap().toImage().pixelColor(50, 1)

                ThemeManager.apply_theme("olympic_white", self.app)
                self.app.processEvents()
                self.assertTrue(mdv._has_avatar_photo)
                self.assertIn("background: transparent", mdv.lbl_avatar.styleSheet())
                pix = mdv.lbl_avatar.pixmap()
                self.assertEqual(pix.width(), 100)
                self.assertEqual(pix.height(), 100)
                center = pix.toImage().pixelColor(50, 50)
                self.assertGreater(center.blue(), center.green() + 40)
                self.assertGreater(center.red(), center.green() + 40)
                light_ring = pix.toImage().pixelColor(50, 1)
                self.assertGreater(light_ring.alpha(), 0)
                self.assertGreater(dark_ring.alpha(), 0)
                mdv.close()

    def test_05_circular_image_preview_dialog_resolves_filename_only_path(self):
        from nemov.views.components.circular_image_preview_dialog import CircularImagePreviewDialog

        with tempfile.TemporaryDirectory() as td:
            filename = "preview_dialog_avatar_qa.png"
            full_path = Path(td) / filename
            _create_solid_photo(full_path, "#0EA5E9", 180)
            self.assertFalse(os.path.exists(filename))

            with patch.object(config, "PROFILE_PHOTOS_DIR", Path(td)):
                dlg = CircularImagePreviewDialog(filename, title="تست پیش‌نمایش")
                pix = dlg.lbl_image.pixmap()
                self.assertIsNotNone(pix)
                self.assertFalse(pix.isNull())
                self.assertEqual(pix.width(), 340)
                self.assertEqual(pix.height(), 340)
                center = pix.toImage().pixelColor(170, 170)
                self.assertGreater(center.blue(), center.red() + 60)
                dlg.close()

    def test_06_sidebar_dev_photo_resolves_filename_only_path(self):
        from PyQt6.QtWidgets import QLabel
        from nemov.views.components.sidebar import Sidebar

        with tempfile.TemporaryDirectory() as td:
            filename = "sidebar_dev_avatar_qa.png"
            full_path = Path(td) / filename
            _create_solid_photo(full_path, "#F97316", 120)
            self.assertFalse(os.path.exists(filename))

            with patch.object(config, "PROFILE_PHOTOS_DIR", Path(td)), \
                 patch("nemov.auth.authentication.get_developer_info", return_value={
                     "first_name": "مهندس",
                     "last_name": "تستی",
                     "phone": "09120000000",
                     "email": "test@nemovapp.ir",
                     "github": "github.com/test",
                     "photo_path": filename,
                 }):
                sb = Sidebar()
                for attr in ("lbl_dev_name", "lbl_dev_full", "lbl_dev_phone", "lbl_dev_email", "lbl_dev_github", "lbl_dev_photo"):
                    setattr(sb, attr, QLabel(sb))
                sb.refresh_developer_info()
                pix = sb.lbl_dev_photo.pixmap()
                self.assertIsNotNone(pix)
                self.assertFalse(pix.isNull())
                self.assertEqual(pix.width(), 42)
                self.assertEqual(pix.height(), 42)
                center = pix.toImage().pixelColor(21, 21)
                self.assertGreater(center.red(), center.blue() + 60)
                sb.close()


if __name__ == "__main__":
    unittest.main()
