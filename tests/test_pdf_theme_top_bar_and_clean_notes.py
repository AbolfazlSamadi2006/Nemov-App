import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pypdfium2 as pdfium
from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.auth.authentication import CurrentUser
from nemov.pdf.pdf_generator import PDFGenerator
from nemov.utils.theme_manager import ThemeManager

QA_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089"
)


def _rel_lum(hex_c: str) -> float:
    c = QColor(hex_c)

    def _lin(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(c.redF()) + 0.7152 * _lin(c.greenF()) + 0.0722 * _lin(c.blueF())


def _cr(c1: str, c2: str) -> float:
    l1, l2 = _rel_lum(c1), _rel_lum(c2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


class TestPdfThemeTopBarAndCleanNotes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_pdf_qa_"))
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def tearDown(self):
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_all_22_themes_pdf_colors_contrast_and_hue_sync(self):
        self.assertEqual(len(ThemeManager.PALETTES), 22)
        for key, pal in ThemeManager.PALETTES.items():
            ThemeManager.apply_theme(key, self.app, animate=False)
            accent_hex, header_fg_hex, title_hex = PDFGenerator._get_pdf_theme_colors()
            self.assertEqual(accent_hex.lower(), pal.primary.lower())
            self.assertGreaterEqual(_cr(accent_hex, header_fg_hex), 4.0, f"Header contrast low in {key}")
            self.assertGreaterEqual(_cr(title_hex, "#FFFFFF"), 4.49, f"Title vs white contrast low in {key}")

    def test_02_flush_top_bar_themed_pdfs_clean_notes_and_video_link_preserved(self):
        QA_DIR.mkdir(parents=True, exist_ok=True)
        member = SimpleNamespace(
            id=1,
            full_name="ابوالفضل صمدی",
            trainer_name="مربی تست",
            membership_expire_shamsi="1405/12/01",
            user_id=1,
        )
        bank_desc = "توضیحات بسیار طولانی بانک حرکات که نباید خودکار چاپ شود"
        manual_note = "مکث ۲ ثانیه‌ای در پایین حرکت"

        ex1 = SimpleNamespace(
            id=1,
            name_fa="جلوبازو کراس تک",
            primary_muscle="جلو بازو",
            description=bank_desc,
            video_cloud_url="https://storage.nemovapp.ir/video/exercise_fitamin_0001.mp4",
            video_url="",
        )
        ex2 = SimpleNamespace(
            id=2,
            name_fa="پرس سینه هالتر",
            primary_muscle="سینه",
            description=bank_desc,
            video_cloud_url="https://storage.nemovapp.ir/video/exercise_fitamin_0002.mp4",
            video_url="",
        )
        workout_plan = SimpleNamespace(
            id=None,
            title="حجم تست",
            goal="hypertrophy",
            days_per_week=1,
            days=[
                SimpleNamespace(
                    day_number=1,
                    day_title="روز ۱: بالاتنه",
                    workout_exercises=[
                        SimpleNamespace(
                            exercise=ex1,
                            sets=3,
                            reps="10-12",
                            weight_suggestion="-",
                            rest_seconds=60,
                            tempo="2-0-2-0",
                            trainer_notes="",
                        ),
                        SimpleNamespace(
                            exercise=ex2,
                            sets=4,
                            reps="8-10",
                            weight_suggestion="60",
                            rest_seconds=90,
                            tempo="2-1-2-0",
                            trainer_notes=manual_note,
                        ),
                    ],
                )
            ],
        )

        coach = SimpleNamespace(id=1, full_name="مربی تست", phone="09120001122")
        with (
            patch.object(CurrentUser, "get", return_value=coach),
            patch("nemov.services.branding_service.BrandingService.get_active_club_name", return_value="باشگاه نمو"),
            patch("nemov.services.branding_service.BrandingService.get_pdf_logo_path", return_value=""),
        ):
            for theme_key, qa_name in [
                ("crimson_fury", "qa_pdf_workout_crimson.png"),
                ("royal_gold", "qa_pdf_workout_gold.png"),
                ("olympic_white", "qa_pdf_workout_olympic.png"),
            ]:
                ThemeManager.apply_theme(theme_key, self.app, animate=False)
                out_pdf = self.tmp_dir / f"workout_{theme_key}.pdf"
                PDFGenerator.generate_workout_pdf(member, workout_plan, str(out_pdf))
                self.assertTrue(out_pdf.exists())

                # Video link stays untouched on exercise MP4
                raw_bytes = out_pdf.read_bytes()
                self.assertIn(b"https://storage.nemovapp.ir/video/exercise_fitamin_0001.mp4", raw_bytes)

                # Rasterize page 1 and verify top edge pixel matches theme primary (no white strip above!)
                doc = pdfium.PdfDocument(str(out_pdf))
                page = doc[0]
                text = page.get_textpage().get_text_range()
                self.assertNotIn("بسیار طولانی بانک", text)

                pil_img = page.render(scale=2.0).to_pil()
                pil_img.save(str(QA_DIR / qa_name))
                top_mid_rgb = pil_img.getpixel((pil_img.width // 2, 2))
                exp = QColor(ThemeManager.PALETTES[theme_key].primary)
                self.assertLess(abs(top_mid_rgb[0] - exp.red()), 6)
                self.assertLess(abs(top_mid_rgb[1] - exp.green()), 6)
                self.assertLess(abs(top_mid_rgb[2] - exp.blue()), 6)
                doc.close()

    def test_03_workout_editor_never_autofills_bank_description(self):
        from nemov.views.workout_editor_view import WorkoutEditorView

        ex = SimpleNamespace(
            id=1,
            name_fa="اسکات هالتر",
            primary_muscle="پا",
            description="توضیحات پیش‌فرض بانک حرکات",
            notes="",
            default_bank_notes="",
        )
        coach = SimpleNamespace(id=1, username="c1", full_name="مربی", display_name="مربی", phone="09120001122", role="admin", is_admin=True)
        with (
            patch.object(CurrentUser, "get", return_value=coach),
            patch("nemov.services.member_service.MemberService.get_all_members", return_value=[]),
            patch("nemov.services.workout_service.WorkoutService.get_all_exercises", return_value=[ex]),
            patch("nemov.services.workout_service.WorkoutService.get_all_plans", return_value=[]),
        ):
            we = WorkoutEditorView()
            try:
                we.show()
                self.app.processEvents()

                tbl = we.day_tables[0][1]
                we.add_exercise_row(tbl)
                cmb = tbl.cellWidget(0, 0)
                btn_notes = tbl.cellWidget(0, 6)
                cmb.setCurrentIndex(0)
                self.app.processEvents()

                # Selecting exercise from bank keeps trainer_notes EMPTY
                self.assertEqual(btn_notes.property("trainer_notes"), "")
                self.assertFalse(bool(btn_notes.property("is_custom")))

                # Loading a row with explicit manual trainer_notes preserves it
                r2 = tbl.rowCount()
                we.add_exercise_row(
                    tbl, [ex], ex_data={"exercise_id": 1, "trainer_notes": "نکته اختصاصی مربی"}
                )
                btn2 = tbl.cellWidget(r2, 6)
                self.assertEqual(btn2.property("trainer_notes"), "نکته اختصاصی مربی")
                self.assertTrue(bool(btn2.property("is_custom")))
            finally:
                we.close()
                we.deleteLater()
                self.app.processEvents()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
