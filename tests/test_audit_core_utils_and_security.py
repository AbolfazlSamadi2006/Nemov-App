import os
import sys
import json
import time
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QWidget, QScrollArea
from PyQt6.QtGui import QPixmap, QColor, QImage
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config


class TestAuditCoreUtilsAndSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tmp_path = Path(cls.tmp_dir.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp_dir.cleanup()

    # ------------------------------------------------------------------
    # 1. bmr_calculator
    # ------------------------------------------------------------------
    def test_bmr_calculator_all_pal_levels_and_boundaries(self):
        from nemov.utils.bmr_calculator import PAL_LEVELS, calculate_age_from_shamsi, calculate_bmr_tdee

        self.assertGreaterEqual(len(PAL_LEVELS), 6)
        # Valid male calculation
        bmr_m, tdee_m, pal, title, color = calculate_bmr_tdee(180, 80, 30, "male", "moderately_active")
        # 10*80 + 6.25*180 - 5*30 + 5 = 800 + 1125 - 150 + 5 = 1780
        self.assertEqual(bmr_m, 1780)
        self.assertEqual(tdee_m, round(1780 * 1.55))
        self.assertEqual(pal, 1.55)
        self.assertTrue(color.startswith("#"))
        self.assertTrue(len(title) > 0)

        # Female + Persian gender labels
        for g in ("female", "زن", "خانم"):
            bmr_f, tdee_f, _, _, _ = calculate_bmr_tdee(165, 60, 28, g, "lightly_active")
            expected = round((10 * 60) + (6.25 * 165) - (5 * 28) - 161)
            self.assertEqual(bmr_f, expected)
            self.assertEqual(tdee_f, round(expected * 1.375))

        # Unknown PAL falls back to moderately_active
        _, tdee_unk, pal_unk, _, _ = calculate_bmr_tdee(175, 70, 25, "male", "nonexistent_pal")
        self.assertEqual(pal_unk, 1.55)
        self.assertGreater(tdee_unk, 0)

        # Invalid/zero/negative inputs
        for bad_h, bad_w in [(0, 70), (170, 0), (-10, 70), (None, 70), ("abc", "xyz")]:
            bmr, tdee, _, lbl, _ = calculate_bmr_tdee(bad_h, bad_w, 25)
            self.assertEqual((bmr, tdee, lbl), (0, 0, "نامشخص"))

        # Age clamping / out-of-range fallback to 25
        bmr_neg_age, *_ = calculate_bmr_tdee(180, 80, -5, "male", "sedentary")
        bmr_25, *_ = calculate_bmr_tdee(180, 80, 25, "male", "sedentary")
        self.assertEqual(bmr_neg_age, bmr_25)

        # Shamsi age calculation
        import jdatetime
        today = jdatetime.date.today()
        birth_20_ago = f"{today.year - 20}/01/01"
        persian_birth = birth_20_ago.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")).replace("/", "-")
        age = calculate_age_from_shamsi(persian_birth)
        self.assertIn(age, (19, 20))
        self.assertEqual(calculate_age_from_shamsi("", default_age=33), 33)
        self.assertEqual(calculate_age_from_shamsi("9999/99/99", default_age=27), 27)
        self.assertEqual(calculate_age_from_shamsi("invalid-date", default_age=29), 29)

    # ------------------------------------------------------------------
    # 2. jalali_date
    # ------------------------------------------------------------------
    def test_jalali_date_leap_years_formatting_and_math(self):
        from nemov.utils.jalali_date import (
            normalize_digits,
            get_today_shamsi,
            get_now_shamsi_for_filename,
            format_shamsi,
            parse_shamsi,
            is_valid_shamsi,
            shamsi_to_gregorian,
            gregorian_to_shamsi,
            add_days_shamsi,
            add_months_shamsi,
            calculate_age_from_shamsi,
            days_until_expire,
            is_membership_active,
        )

        self.assertEqual(normalize_digits(" ۱۴۰۴/۱۲/۰۵ ٠١ "), "1404/12/05 01")
        self.assertEqual(normalize_digits(""), "")
        self.assertRegex(get_today_shamsi(), r"^\d{4}/\d{2}/\d{2}$")
        self.assertRegex(get_now_shamsi_for_filename(), r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}$")

        self.assertEqual(format_shamsi("۱۴۰۳-۷-۵"), "1403/07/05")
        self.assertEqual(format_shamsi(""), "")

        # Leap year 1403 has Esfand 30; non-leap 1404 does NOT
        self.assertTrue(is_valid_shamsi("1403/12/30"))
        self.assertFalse(is_valid_shamsi("1404/12/30"))
        self.assertFalse(is_valid_shamsi("1403/13/01"))
        self.assertFalse(is_valid_shamsi("1403/07/31"))
        self.assertFalse(is_valid_shamsi(""))
        self.assertFalse(is_valid_shamsi(None))
        with self.assertRaises(ValueError):
            parse_shamsi("1403-bad")

        # Roundtrip conversion
        g_dt = shamsi_to_gregorian("1403/01/01")
        self.assertIsNotNone(g_dt)
        self.assertEqual(gregorian_to_shamsi(g_dt), "1403/01/01")
        self.assertIsNone(shamsi_to_gregorian("1404/12/30"))
        self.assertEqual(gregorian_to_shamsi(None), "")

        # Day & Month arithmetic
        self.assertEqual(add_days_shamsi("1403/12/29", 2), "1404/01/01")
        self.assertEqual(add_days_shamsi("bad", 5), "")
        self.assertEqual(add_months_shamsi("1403/06/31", 1), "1403/07/30")
        self.assertEqual(add_months_shamsi("1403/11/30", 1), "1403/12/30")
        self.assertEqual(add_months_shamsi("1404/11/30", 1), "1404/12/29")
        self.assertEqual(add_months_shamsi("1403/12/30", 12), "1404/12/29")
        self.assertEqual(add_months_shamsi("", 3), "")

        today = get_today_shamsi()
        future = add_days_shamsi(today, 10)
        past = add_days_shamsi(today, -1)
        self.assertEqual(days_until_expire(today), 0)
        self.assertEqual(days_until_expire(future), 10)
        self.assertEqual(days_until_expire(past), -1)
        self.assertEqual(days_until_expire("invalid"), -999)
        self.assertTrue(is_membership_active(today))
        self.assertTrue(is_membership_active(future))
        self.assertFalse(is_membership_active(past))
        self.assertFalse(is_membership_active(""))
        self.assertGreaterEqual(calculate_age_from_shamsi("1375/01/01"), 25)
        self.assertEqual(calculate_age_from_shamsi("bad"), 0)

    # ------------------------------------------------------------------
    # 3. security
    # ------------------------------------------------------------------
    def test_password_hashing_and_verification_edge_cases(self):
        from nemov.utils.security import hash_password, verify_password, normalize_digits

        self.assertEqual(normalize_digits("۱۲۳٤٥6"), "123456")
        self.assertEqual(normalize_digits(""), "")

        h1 = hash_password("Pass۱۲۳!@#🔑")
        h2 = hash_password("Pass۱۲۳!@#🔑")
        self.assertNotEqual(h1, h2)  # random salt per call
        self.assertTrue(verify_password("Pass123!@#🔑", h1))
        self.assertTrue(verify_password("Pass۱۲۳!@#🔑", h1))
        self.assertTrue(verify_password("Pass١٢٣!@#🔑", h1))
        self.assertFalse(verify_password("wrong", h1))
        self.assertFalse(verify_password(None, h1))
        self.assertFalse(verify_password("abc", ""))
        self.assertFalse(verify_password("abc", "malformed_no_colon"))

        # Empty password hash check
        h_empty = hash_password("")
        self.assertTrue(verify_password("", h_empty))
        self.assertFalse(verify_password("a", h_empty))

    # ------------------------------------------------------------------
    # 4. rate_limiter
    # ------------------------------------------------------------------
    def test_rate_limiter_lockout_persistence_concurrency_and_corrupt_file(self):
        from nemov.utils import rate_limiter

        state_file = self.tmp_path / "rl_state.json"
        with patch.object(rate_limiter, "_STATE_FILE", state_file):
            # Corrupt state file tolerance
            state_file.write_text("{broken json!!!", encoding="utf-8")
            self.assertEqual(rate_limiter.get_remaining_cooldown("user1"), 0)

            for _ in range(4):
                locked, rem = rate_limiter.record_failed_attempt("user1", max_attempts=5, window_seconds=60, lockout_seconds=10)
                self.assertFalse(locked)
                self.assertEqual(rem, 0)

            locked, rem = rate_limiter.record_failed_attempt("user1", max_attempts=5, window_seconds=60, lockout_seconds=10)
            self.assertTrue(locked)
            self.assertGreaterEqual(rem, 1)
            self.assertGreaterEqual(rate_limiter.get_remaining_cooldown("user1"), 1)

            # Set explicit cooldown & reset
            rate_limiter.set_cooldown("otp_key", 15)
            self.assertGreater(rate_limiter.get_remaining_cooldown("otp_key"), 0)
            rate_limiter.set_cooldown("otp_key", 0)
            self.assertEqual(rate_limiter.get_remaining_cooldown("otp_key"), 0)
            rate_limiter.reset_attempts("user1")
            self.assertEqual(rate_limiter.get_remaining_cooldown("user1"), 0)

            # Concurrent thread safety
            errors = []
            def worker(idx):
                try:
                    rate_limiter.record_failed_attempt(f"t_{idx % 3}", max_attempts=100, window_seconds=60, lockout_seconds=5)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(24)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])

    # ------------------------------------------------------------------
    # 5. credential_manager
    # ------------------------------------------------------------------
    def test_credential_manager_dpapi_xor_and_corrupt_storage(self):
        from nemov.utils.credential_manager import CredentialManager

        d_dir = self.tmp_path / "cred_data"
        a_dir = self.tmp_path / "cred_appdata"
        d_dir.mkdir(parents=True, exist_ok=True)
        a_dir.mkdir(parents=True, exist_ok=True)

        with patch.object(config, "DATA_DIR", d_dir), patch.object(config, "APPDATA_DATA_DIR", a_dir):
            CredentialManager.clear_all()
            self.assertEqual(CredentialManager.get_all_saved_usernames(), [])
            self.assertEqual(CredentialManager.get_last_user(), (None, None))

            # XOR fallback cipher roundtrip
            raw_b = "رمز_محرمانه_123".encode("utf-8")
            self.assertEqual(CredentialManager._xor_fallback_cipher(CredentialManager._xor_fallback_cipher(raw_b)), raw_b)

            CredentialManager.save_credential("  Ali۱۲۳  ", "Pass#Persian")
            CredentialManager.save_credential("Reza", "Secret2")

            self.assertTrue(CredentialManager.has_credential("Ali123"))
            self.assertTrue(CredentialManager.has_credential("Ali۱۲۳"))
            self.assertEqual(CredentialManager.get_password("Ali123"), "Pass#Persian")
            self.assertEqual(CredentialManager.get_last_user(), ("Reza", "Secret2"))
            self.assertEqual(set(CredentialManager.get_all_saved_usernames()), {"Ali123", "Reza"})

            # Verify stored file is NOT plaintext JSON
            raw_disk = (d_dir / CredentialManager.FILE_NAME).read_text(encoding="utf-8")
            self.assertNotIn("Pass#Persian", raw_disk)

            CredentialManager.remove_credential("Reza")
            self.assertFalse(CredentialManager.has_credential("Reza"))
            self.assertEqual(CredentialManager.get_last_user(), ("Ali123", "Pass#Persian"))

            # Corrupt storage resilience
            (d_dir / CredentialManager.FILE_NAME).write_text("CORRUPT_PAYLOAD", encoding="utf-8")
            (a_dir / CredentialManager.FILE_NAME).write_text("CORRUPT_PAYLOAD", encoding="utf-8")
            self.assertEqual(CredentialManager.get_last_user(), (None, None))

    # ------------------------------------------------------------------
    # 6. hardware_security
    # ------------------------------------------------------------------
    def test_hardware_security_hwid_signatures_and_tamper_detection(self):
        from nemov.utils.hardware_security import HardwareSecurity

        hwid = HardwareSecurity.get_machine_hwid()
        self.assertRegex(hwid, r"^NEMOV-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}$")
        sig = HardwareSecurity.generate_activation_signature(hwid)
        self.assertEqual(len(sig), 64)
        self.assertTrue(HardwareSecurity.verify_machine_license(sig, hwid))
        self.assertTrue(HardwareSecurity.verify_machine_license(sig.lower(), hwid))
        self.assertFalse(HardwareSecurity.verify_machine_license("", hwid))
        self.assertFalse(HardwareSecurity.verify_machine_license(None, hwid))
        self.assertFalse(HardwareSecurity.verify_machine_license("A" * 64, hwid))
        foreign_sig = HardwareSecurity.generate_activation_signature("NEMOV-0000-0000-0000-0000")
        self.assertFalse(HardwareSecurity.verify_machine_license(foreign_sig, hwid))
        with patch.object(HardwareSecurity, "get_persistent_machine_hwid", return_value=None):
            self.assertFalse(HardwareSecurity.verify_machine_license(sig, "NEMOV-0000-0000-0000-0000"))

        summary = HardwareSecurity.get_hardware_summary()
        self.assertIn("motherboard_serial", summary)
        self.assertIn("cpu_id", summary)
        self.assertEqual(summary["hwid"], hwid)

    # ------------------------------------------------------------------
    # 7. color_utils
    # ------------------------------------------------------------------
    def test_color_utils_contrast_and_brand_extraction(self):
        from nemov.utils.color_utils import (
            hex_to_rgb,
            relative_luminance,
            contrast_ratio,
            extract_dominant_brand_color,
            find_closest_theme_for_color,
        )

        self.assertEqual(hex_to_rgb("#fff"), (255, 255, 255))
        self.assertEqual(hex_to_rgb("8B0000"), (139, 0, 0))
        with self.assertRaises(ValueError):
            hex_to_rgb("#zzzzzz")
        with self.assertRaises(ValueError):
            hex_to_rgb("")

        self.assertAlmostEqual(relative_luminance("#000000"), 0.0, places=4)
        self.assertAlmostEqual(relative_luminance("#FFFFFF"), 1.0, places=4)
        self.assertAlmostEqual(contrast_ratio("#000000", "#FFFFFF"), 21.0, places=2)

        # Synthetic crimson logo PNG + empty/missing edge cases
        logo_p = self.tmp_path / "red_logo.png"
        Image.new("RGBA", (32, 32), (180, 20, 30, 255)).save(logo_p)
        dom = extract_dominant_brand_color(str(logo_p))
        self.assertIsNotNone(dom)
        self.assertTrue(dom.startswith("#"))

        empty_p = self.tmp_path / "empty.png"
        empty_p.write_bytes(b"")
        self.assertIsNone(extract_dominant_brand_color(str(empty_p)))
        self.assertIsNone(extract_dominant_brand_color(str(self.tmp_path / "missing.png")))
        self.assertIsNone(extract_dominant_brand_color(""))

        dark_theme = find_closest_theme_for_color("#DC2626", is_dark=True)
        light_theme = find_closest_theme_for_color("#0284C7", is_dark=False)
        neutral_theme = find_closest_theme_for_color("#808080", is_dark=False)
        self.assertIsNotNone(dark_theme)
        self.assertIsNotNone(light_theme)
        self.assertEqual(neutral_theme, "slate_light")
        self.assertIsNone(find_closest_theme_for_color("bad-hex"))

    # ------------------------------------------------------------------
    # 8. duplicate_helper
    # ------------------------------------------------------------------
    def test_duplicate_helper_persian_english_digits_and_resequence(self):
        from nemov.utils.duplicate_helper import (
            extract_root_and_number,
            get_next_numbered_name,
            get_resequenced_names,
        )

        self.assertEqual(extract_root_and_number(""), ("", 1))
        self.assertEqual(extract_root_and_number("پرس سینه"), ("پرس سینه", 1))
        self.assertEqual(extract_root_and_number("پرس سینه (۳)"), ("پرس سینه", 3))

        next_n = get_next_numbered_name("اسکوات", ["اسکوات", "اسکوات (۲)", "اسکوات (3)"])
        self.assertEqual(next_n, "اسکوات (4)")
        self.assertEqual(get_next_numbered_name("", ["a"]), "")

        class Obj:
            def __init__(self, n):
                self.n = n

        o1, o2, o3 = Obj("پرس (2)"), Obj("پرس (4)"), Obj("غیرمرتبط")
        updates = get_resequenced_names("پرس", [(o1, o1.n), (o2, o2.n), (o3, o3.n)])
        self.assertEqual(updates, [(o1, "پرس"), (o2, "پرس (2)")])
        self.assertEqual(get_resequenced_names("", [(o1, "a")]), [])

    # ------------------------------------------------------------------
    # 9. export_utils
    # ------------------------------------------------------------------
    def test_export_utils_path_resolution_and_cancel(self):
        from nemov.utils import export_utils

        settings_f = self.tmp_path / "export_settings.json"
        export_root = self.tmp_path / "exports_root"
        export_root.mkdir(parents=True, exist_ok=True)

        class DummyMember:
            id = None
            first_name = "سهراب"
            last_name = "سپهری/تست*"
            full_name = None
            export_folder_path = None

        with patch.object(export_utils, "SETTINGS_FILE", settings_f):
            # Cancellation returns (None, None)
            with patch.object(export_utils.QFileDialog, "getSaveFileName", return_value=("", "")):
                self.assertEqual(export_utils.resolve_athlete_export_path(DummyMember(), "plan.pdf", None, "Title"), (None, None))
                self.assertEqual(export_utils.resolve_gym_export_path("fin.xlsx", None, "Title"), (None, None))

            # Successful selection creates sanitized dedicated subfolder
            chosen_athlete = str(export_root / "plan.pdf")
            with patch.object(export_utils.QFileDialog, "getSaveFileName", return_value=(chosen_athlete, "PDF (*.pdf)")):
                final_p, clean_name = export_utils.resolve_athlete_export_path(DummyMember(), "plan.pdf", None, "Title")
            self.assertEqual(clean_name, "سهراب سپهریتست")
            self.assertTrue(Path(final_p).parent.exists())

            chosen_gym = str(export_root / "fin.xlsx")
            with patch.object(export_utils.QFileDialog, "getSaveFileName", return_value=(chosen_gym, "Excel (*.xlsx)")):
                gym_p, gym_folder = export_utils.resolve_gym_export_path("fin.xlsx", None, "Title")
            self.assertEqual(gym_folder, export_utils.GYM_FOLDER_NAME)
            self.assertEqual(export_utils.get_saved_gym_export_folder(), str(Path(gym_p).parent))

    # ------------------------------------------------------------------
    # 10. image_utils, ui_scaling, logger
    # ------------------------------------------------------------------
    def test_image_utils_ui_scaling_and_logger(self):
        from nemov.utils.image_utils import (
            get_circular_pixmap,
            resolve_image_path,
            extract_video_thumbnail,
            get_app_icon_path,
            get_app_icon,
        )
        from nemov.utils.ui_scaling import (
            HorizontalWheelNormalizer,
            get_available_screen_size,
            compute_responsive_size,
            clamp_minimum_size,
            create_transparent_scroll_area,
        )
        from nemov.utils import logger as app_logger

        # Null & valid pixmap
        self.assertTrue(get_circular_pixmap(QPixmap(), 64).isNull())
        src_img = QImage(40, 20, QImage.Format.Format_ARGB32)
        src_img.fill(QColor("#8B0000"))
        circ = get_circular_pixmap(QPixmap.fromImage(src_img), 64, "#FFFFFF", 2)
        self.assertEqual((circ.width(), circ.height()), (64, 64))

        # resolve_image_path
        img_file = self.tmp_path / "sample.png"
        Image.new("RGB", (8, 8), (10, 20, 30)).save(img_file)
        self.assertEqual(resolve_image_path(str(img_file)), str(img_file.resolve()))
        self.assertIsNone(resolve_image_path(None))
        self.assertIsNone(resolve_image_path(""))
        self.assertIsNone(resolve_image_path("definitely_nonexistent_xyz.png"))

        # extract_video_thumbnail on missing & corrupt file
        bad_vid = self.tmp_path / "corrupt.mp4"
        bad_vid.write_bytes(b"not a real mp4")
        self.assertIsNone(extract_video_thumbnail(str(bad_vid)))
        self.assertIsNone(extract_video_thumbnail(str(self.tmp_path / "no.mp4")))

        icon_path = get_app_icon_path()
        self.assertIsNotNone(icon_path)
        self.assertFalse(get_app_icon().isNull())

        # ui_scaling
        aw, ah = get_available_screen_size()
        self.assertGreater(aw, 0)
        self.assertGreater(ah, 0)
        rw, rh = compute_responsive_size(9000, 9000)
        self.assertLessEqual(rw, aw)
        self.assertLessEqual(rh, ah)
        cw, ch = clamp_minimum_size(5000, 5000)
        self.assertLessEqual(cw, aw)
        self.assertLessEqual(ch, ah)

        content = QWidget()
        scroll = create_transparent_scroll_area(content, "audit_test")
        self.assertIsInstance(scroll, QScrollArea)
        norm = HorizontalWheelNormalizer()
        self.assertIsNotNone(norm)
        scroll.deleteLater()

        self.assertEqual(app_logger.get_logger().name, "nemov")
        logger_src = Path(app_logger.__file__).read_text(encoding="utf-8")
        self.assertNotIn("Yalda Gym Application Started", logger_src)
        main_src = (PROJECT_ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("Starting Nemov Application", main_src)
        self.assertNotIn("YaldaApplication", main_src)

        # logger isolated parsing
        log_dir = self.tmp_path / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        app_log = log_dir / "app.log"
        err_log = log_dir / "error.log"
        app_log.write_text("[2026-12-06 09:00:00] [INFO] Line one\ncontinuation\n[2026-12-06 09:01:00] [ERROR] Boom\n", encoding="utf-8")
        err_log.write_text("[2026-12-06 09:01:00] [ERROR] Boom\n", encoding="utf-8")
        with patch.object(app_logger, "LOGS_DIR", log_dir), \
             patch.object(app_logger, "APP_LOG_FILE", app_log), \
             patch.object(app_logger, "ERROR_LOG_FILE", err_log):
            entries = app_logger.get_parsed_log_entries()
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["body"], ["continuation"])
            self.assertIn("Boom", app_logger.get_log_content("error"))
            self.assertIn("Boom", app_logger.get_last_error_snippet())


if __name__ == "__main__":
    unittest.main()
