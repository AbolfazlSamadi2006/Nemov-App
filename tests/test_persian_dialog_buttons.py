"""Unit, integration, and Visual QA tests for the global Persian dialog button localizer."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox

from nemov.utils.persian_dialogs import (
    PersianDialogLocalizer,
    install_persian_dialog_localizer,
    resolve_yes_no_labels,
)
from nemov.utils.theme_manager import ThemeManager

QA_DIR = Path(r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089")


class TestPersianDialogButtons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        fonts_dir = Path("resources") / "fonts"
        for fn in ("Vazirmatn-Regular.ttf", "Vazirmatn-Bold.ttf"):
            fp = fonts_dir / fn
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))
        cls.app.setFont(QFont("Vazirmatn", 11))
        cls.localizer = install_persian_dialog_localizer(cls.app)

    def test_01_install_is_idempotent(self):
        again = install_persian_dialog_localizer(self.app)
        self.assertIs(again, self.localizer)
        self.assertIsInstance(again, PersianDialogLocalizer)

    def test_02_resolve_yes_no_labels_all_11_branches(self):
        # 1. Final delete
        self.assertEqual(
            resolve_yes_no_labels("تأیید نهایی حذف", "آیا از حذف قطعی مطمئن هستید؟"),
            ("بله، حذف نهایی", "انصراف"),
        )
        self.assertEqual(
            resolve_yes_no_labels("تایید نهایی حذف حساب", "همه سوابق پاک خواهد شد."),
            ("بله، حذف نهایی", "انصراف"),
        )
        # 2. Reset in title
        self.assertEqual(
            resolve_yes_no_labels("بازنشانی فرم", "مقادیر بازنشانی می‌شوند."),
            ("بله، بازنشانی شود", "انصراف"),
        )
        # 3. Restore in title
        self.assertEqual(
            resolve_yes_no_labels("بازگردانی نسخه پشتیبان", "دیتابیس فعلی جایگزین می‌شود."),
            ("بله، بازگردانی شود", "انصراف"),
        )
        # 4. SMS send
        self.assertEqual(
            resolve_yes_no_labels("تایید نهایی ارسال پیامک", "آیا از ارسال پیامک به ۵ نفر اطمینان دارید؟"),
            ("بله، ارسال شود", "انصراف"),
        )
        # 5. Update
        self.assertEqual(
            resolve_yes_no_labels("تأیید", "آیا مایل به به‌روزرسانی نرم‌افزار هستید؟"),
            ("بله، به‌روزرسانی شود", "انصراف"),
        )
        # 6. Retake photo
        self.assertEqual(
            resolve_yes_no_labels("تأیید", "آیا مایل به ثبت مجدد عکس هستید؟"),
            ("بله، ثبت مجدد", "خیر"),
        )
        # 7. Re-record
        self.assertEqual(
            resolve_yes_no_labels("تأیید", "آیا ضبط مجدد انجام شود؟"),
            ("بله، ضبط مجدد", "خیر"),
        )
        # 8. Medical warning
        self.assertEqual(
            resolve_yes_no_labels("هشدار پزشکی", "این حرکت برای زانو محدودیت دارد."),
            ("بله، ادامه می‌دهم", "انصراف"),
        )
        # 9. Duplicate
        self.assertEqual(
            resolve_yes_no_labels("رکورد تکراری", "ورزشکار با این شماره قبلاً ثبت شده است."),
            ("بله، ثبت شود", "انصراف"),
        )
        # 10. Delete (CRITICAL: Undo footnote containing 'بازگردانی' must NOT override delete!)
        self.assertEqual(
            resolve_yes_no_labels(
                "حذف ارزیابی",
                "آیا از حذف این ارزیابی اطمینان دارید؟\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            ),
            ("بله، حذف شود", "انصراف"),
        )
        self.assertEqual(
            resolve_yes_no_labels("پاک کردن", "تمام داده‌های انتخابی پاک خواهد شد."),
            ("بله، حذف شود", "انصراف"),
        )
        # Arabic Yeh/Kaf normalization check
        self.assertEqual(
            resolve_yes_no_labels("تأیید", "آيا ارسال پيامك انجام شود؟"),
            ("بله، ارسال شود", "انصراف"),
        )
        # 11. Default fallback
        self.assertEqual(
            resolve_yes_no_labels("سؤال", "آیا ادامه می‌دهید؟"),
            ("بله", "خیر"),
        )

    def test_03_live_message_box_localization_and_return_codes(self):
        # Delete Yes/No dialog preserves StandardButton.Yes / No return codes
        box_del = QMessageBox(
            QMessageBox.Icon.Question,
            "حذف ارزیابی",
            "آیا از حذف این ارزیابی اطمینان دارید؟\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        box_del.show()
        self.app.processEvents()
        btn_yes = box_del.button(QMessageBox.StandardButton.Yes)
        btn_no = box_del.button(QMessageBox.StandardButton.No)
        self.assertEqual(btn_yes.text(), "بله، حذف شود")
        self.assertEqual(btn_no.text(), "انصراف")
        self.assertEqual(box_del.layoutDirection(), Qt.LayoutDirection.RightToLeft)
        btn_yes.click()
        self.assertEqual(box_del.result(), int(QMessageBox.StandardButton.Yes))
        box_del.close()

        # No button returns StandardButton.No
        box_no = QMessageBox(
            QMessageBox.Icon.Question,
            "حذف عضو",
            "آیا از حذف این عضو اطمینان دارید؟",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        box_no.show()
        self.app.processEvents()
        box_no.button(QMessageBox.StandardButton.No).click()
        self.assertEqual(box_no.result(), int(QMessageBox.StandardButton.No))
        box_no.close()

        # Ok dialog localizes to تأیید and returns StandardButton.Ok
        box_ok = QMessageBox(
            QMessageBox.Icon.Information,
            "موفقیت",
            "اطلاعات با موفقیت ذخیره شد.",
            QMessageBox.StandardButton.Ok,
        )
        box_ok.show()
        self.app.processEvents()
        btn_ok = box_ok.button(QMessageBox.StandardButton.Ok)
        self.assertEqual(btn_ok.text(), "تأیید")
        btn_ok.click()
        self.assertEqual(box_ok.result(), int(QMessageBox.StandardButton.Ok))
        box_ok.close()

        # Custom pre-localized Persian button must NOT be overwritten
        box_custom = QMessageBox(
            QMessageBox.Icon.Question,
            "حذف فایل",
            "آیا مطمئن هستید؟",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        box_custom.button(QMessageBox.StandardButton.Yes).setText("تأیید سفارشی")
        box_custom.button(QMessageBox.StandardButton.No).setText("نگه‌داشتن")
        box_custom.show()
        self.app.processEvents()
        self.assertEqual(box_custom.button(QMessageBox.StandardButton.Yes).text(), "تأیید سفارشی")
        self.assertEqual(box_custom.button(QMessageBox.StandardButton.No).text(), "نگه‌داشتن")
        box_custom.close()

    def test_04_dialog_button_box_localization(self):
        bbox = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        bbox.show()
        self.app.processEvents()
        self.assertEqual(bbox.button(QDialogButtonBox.StandardButton.Ok).text(), "تأیید")
        self.assertEqual(bbox.button(QDialogButtonBox.StandardButton.Cancel).text(), "انصراف")
        bbox.close()

    def test_05_visual_qa_dark_and_light_composites(self):
        QA_DIR.mkdir(parents=True, exist_ok=True)
        for theme_key, fname in (
            ("crimson_fury", "persian_dialogs_qa_dark.png"),
            ("olympic_white", "persian_dialogs_qa_light.png"),
        ):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            boxes = [
                QMessageBox(
                    QMessageBox.Icon.Question,
                    "حذف ارزیابی",
                    "آیا از حذف این ارزیابی اطمینان دارید؟\nنکته: پس از تایید، ۵ ثانیه فرصت بازگردانی (Undo) خواهید داشت.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                ),
                QMessageBox(
                    QMessageBox.Icon.Question,
                    "تایید نهایی ارسال پیامک",
                    "آیا از ارسال پیامک به ۵ نفر از ورزشکاران اطمینان دارید؟",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                ),
                QMessageBox(
                    QMessageBox.Icon.Information,
                    "موفقیت",
                    "اطلاعات ارزیابی با موفقیت ذخیره شد.",
                    QMessageBox.StandardButton.Ok,
                ),
            ]
            try:
                pms = []
                for b in boxes:
                    b.show()
                    self.app.processEvents()
                    self.app.processEvents()
                    pms.append(b.grab())
                pal = ThemeManager.get_current_palette()
                gap = 18
                canvas_w = max(pm.width() for pm in pms) + 36
                canvas_h = sum(pm.height() for pm in pms) + gap * (len(pms) + 1)
                canvas = QPixmap(canvas_w, canvas_h)
                canvas.fill(QColor(pal.bg_base))
                p = QPainter(canvas)
                y = gap
                for pm in pms:
                    p.drawPixmap((canvas_w - pm.width()) // 2, y, pm)
                    y += pm.height() + gap
                p.end()
                out_path = QA_DIR / fname
                canvas.save(str(out_path))
                self.assertTrue(out_path.exists() and out_path.stat().st_size > 4_000)
            finally:
                for b in boxes:
                    b.close()
                    b.deleteLater()
                self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)


if __name__ == "__main__":
    unittest.main()
