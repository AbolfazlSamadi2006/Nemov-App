"""Unit and visual QA tests for dynamic SMS club branding and manual auto-send templates."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QCheckBox, QMessageBox

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import config
from nemov.services.branding_service import DEFAULT_CLUB_NAME
from nemov.services.sms_service import DEFAULT_SMS_TEMPLATES, SmsService
from nemov.utils.theme_manager import ThemeManager
from nemov.views.sms_view import SmsBalanceThread, SmsSendBatchThread, SmsView

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089\scratch\sms_branding_qa"
)


class _FakeSetting:
    def __init__(self, key: str, value: str):
        self.key = key
        self.value = value


class _FakeQuery:
    def __init__(self, items):
        self._items = items

    def filter_by(self, **kwargs):
        matched = [
            it
            for it in self._items
            if all(getattr(it, k, None) == v for k, v in kwargs.items())
        ]
        return _FakeQuery(matched)

    def first(self):
        return self._items[0] if self._items else None


class _FakeSession:
    def __init__(self, settings):
        self._settings = settings

    def query(self, _model):
        return _FakeQuery(self._settings)

    def add(self, obj):
        self._settings.append(obj)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class TestSmsBrandingAndManualTemplates(unittest.TestCase):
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
        self._svg_patch = patch.object(ThemeManager, "update_svg_arrows", return_value=None)
        self._svg_patch.start()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()
        self._svg_patch.stop()

    def test_01_get_gym_name_normalization_and_fallbacks(self):
        cases = [
            ("", config.APP_NAME),
            ("   ", config.APP_NAME),
            (DEFAULT_CLUB_NAME, config.APP_NAME),
            ("باشگاه", config.APP_NAME),
            ("  باشگاه   ", config.APP_NAME),
            ("باشگاه ورزشی ", config.APP_NAME),
            ("آفتاب", "آفتاب"),
            ("باشگاه آفتاب", "آفتاب"),
            ("باشگاه ورزشی آفتاب", "آفتاب"),
            ("باشگاه   ورزشی   آفتاب", "آفتاب"),
            ("باشگاه بدنسازی آفتاب", "بدنسازی آفتاب"),
            ("Iron Gym", "Iron Gym"),
        ]
        for raw, expected in cases:
            with patch(
                "nemov.services.branding_service.BrandingService.get_club_info",
                return_value={"club_name": raw},
            ):
                self.assertEqual(
                    SmsService.get_gym_name(),
                    expected,
                    f"Failed for raw club_name={raw!r}",
                )

    def test_02_automated_sms_senders_and_render_template_use_branding_name(self):
        custom_club = "باشگاه ورزشی آفتاب"
        expected_gym = "آفتاب"
        member = SimpleNamespace(
            id=11,
            full_name="علی رضایی",
            phone="09120001122",
            membership_expire_shamsi="1405/11/15",
        )

        with patch(
            "nemov.services.branding_service.BrandingService.get_club_info",
            return_value={"club_name": custom_club},
        ):
            rendered = SmsService.render_template("welcome", name="علی رضایی")
            self.assertIn("در باشگاه آفتاب", rendered)
            self.assertNotIn("باشگاه باشگاه", rendered)
            self.assertNotIn(config.APP_NAME, rendered)

            # Welcome auto SMS
            sent_calls = []

            def fake_send(**kwargs):
                sent_calls.append(kwargs)
                return True, "ok", 99

            with (
                patch(
                    "nemov.database.connection.SessionLocal",
                    return_value=_FakeSession([_FakeSetting("sms_auto_welcome_enabled", "1")]),
                ),
                patch.object(SmsService, "get_trainer_phone", return_value="09336427711"),
                patch.object(SmsService, "get_trainer_name", return_value="مربی تست"),
                patch.object(SmsService, "send_single_sms", side_effect=fake_send),
            ):
                ok, _ = SmsService.send_welcome_sms_if_enabled("علی رضایی", "09120001122")
                self.assertTrue(ok)
                self.assertEqual(sent_calls[-1]["template_id"], DEFAULT_SMS_TEMPLATES["welcome"]["template_id"])
                params_map = {p["name"]: p["value"] for p in sent_calls[-1]["parameters"]}
                self.assertEqual(params_map["GYM"], expected_gym)
                self.assertIn(expected_gym, sent_calls[-1]["message_text"])
                self.assertNotIn(config.APP_NAME, sent_calls[-1]["message_text"])

            # Birthday auto SMS
            with (
                patch(
                    "nemov.database.connection.SessionLocal",
                    return_value=_FakeSession([_FakeSetting("sms_auto_birthday_enabled", "1")]),
                ),
                patch(
                    "nemov.services.member_service.MemberService.get_upcoming_birthday_members",
                    return_value=[member],
                ),
                patch.object(SmsService, "get_trainer_phone", return_value="09336427711"),
                patch.object(SmsService, "get_trainer_name", return_value="مربی تست"),
                patch.object(SmsService, "send_single_sms", side_effect=fake_send),
            ):
                res_b = SmsService.check_and_send_automated_birthdays()
                self.assertEqual(res_b["sent_count"], 1)
                self.assertEqual(sent_calls[-1]["template_id"], DEFAULT_SMS_TEMPLATES["birthday"]["template_id"])
                params_map = {p["name"]: p["value"] for p in sent_calls[-1]["parameters"]}
                self.assertEqual(params_map["GYM"], expected_gym)
                self.assertIn(expected_gym, sent_calls[-1]["message_text"])

            # Tuition auto SMS
            with (
                patch(
                    "nemov.database.connection.SessionLocal",
                    return_value=_FakeSession([
                        _FakeSetting("sms_auto_tuition_enabled", "1"),
                        _FakeSetting("sms_auto_tuition_days", "1"),
                    ]),
                ),
                patch(
                    "nemov.services.member_service.MemberService.get_upcoming_expiration_members",
                    return_value=[member],
                ),
                patch.object(SmsService, "get_trainer_phone", return_value="09336427711"),
                patch.object(SmsService, "get_trainer_name", return_value="مربی تست"),
                patch.object(SmsService, "send_single_sms", side_effect=fake_send),
            ):
                res_t = SmsService.check_and_send_automated_tuitions()
                self.assertEqual(res_t["sent_count"], 1)
                self.assertEqual(sent_calls[-1]["template_id"], DEFAULT_SMS_TEMPLATES["tuition"]["template_id"])
                params_map = {p["name"]: p["value"] for p in sent_calls[-1]["parameters"]}
                self.assertEqual(params_map["GYM"], expected_gym)
                self.assertEqual(params_map["DATE"], "1405/11/15")
                self.assertIn(expected_gym, sent_calls[-1]["message_text"])

    def _create_sms_view_with_members(self, members, club_name: str):
        with (
            patch(
                "nemov.services.branding_service.BrandingService.get_club_info",
                return_value={"club_name": club_name},
            ),
            patch("nemov.views.sms_view.MemberService.get_all_members", return_value=members),
            patch.object(SmsBalanceThread, "start", return_value=None),
        ):
            sv = SmsView()
        sv.resize(1240, 720)
        sv.show()
        self.app.processEvents()
        return sv

    def test_03_manual_sms_tab_includes_all_5_templates_preview_and_payload(self):
        members = [
            SimpleNamespace(
                id=1,
                full_name="رضا محمدی",
                phone="09121112233",
                membership_expire_shamsi="1405/12/20",
            ),
            SimpleNamespace(
                id=2,
                full_name="سارا کریمی",
                phone="09124445566",
                membership_expire_shamsi="1405/10/05",
            ),
        ]
        with patch(
            "nemov.services.branding_service.BrandingService.get_club_info",
            return_value={"club_name": "باشگاه المپیک"},
        ):
            sv = self._create_sms_view_with_members(members, "باشگاه المپیک")
            try:
                sv.on_balance_received({"success": True, "remaining": 50, "total_credited": 100})
                keys = [sv.combo_templates.itemData(i) for i in range(sv.combo_templates.count())]
                self.assertEqual(keys, ["holiday", "hours", "tuition", "welcome", "birthday"])
                labels = [sv.combo_templates.itemText(i) for i in range(sv.combo_templates.count())]
                self.assertTrue(any("اعلام تعطیلی باشگاه" in t for t in labels))
                for lbl_txt in labels:
                    self.assertNotIn("الگوی تاییدشده", lbl_txt)
                    for tid in ("146877", "385003", "183344", "676700", "875172", "۱۴۶۸۷۷", "۳۸۵۰۰۳", "۱۸۳۳۴۴", "۶۷۶۷۰۰", "۸۷۵۱۷۲"):
                        self.assertNotIn(tid, lbl_txt)

                # Switch to tuition: auto-deselects bulk selection so coach picks explicitly
                idx_tui = sv.combo_templates.findData("tuition")
                sv.combo_templates.setCurrentIndex(idx_tui)
                self.app.processEvents()
                self.assertTrue(sv.panel_tuition.isVisible())
                self.assertFalse(sv.panel_holiday.isVisible())
                self.assertFalse(sv.panel_personal_info.isVisible())
                self.assertTrue(sv.rb_custom.isChecked())
                self.assertEqual(len(sv.get_selected_recipients()), 0)
                self.assertFalse(sv.btn_send_broadcast.isEnabled())

                # Pick 1st athlete (رضا محمدی)
                chk0 = sv.table_members.cellWidget(0, 0).findChild(QCheckBox)
                chk0.setChecked(True)
                self.app.processEvents()
                self.assertEqual(sv.btn_send_broadcast.text(), "🚀  ارسال پیامک به ۱ ورزشکار")
                self.assertIn("رضا محمدی", sv.lbl_preview_msg.text())
                self.assertIn("1405/12/20", sv.lbl_preview_msg.text())
                self.assertIn("باشگاه المپیک", sv.lbl_preview_msg.text())
                self.assertNotIn("باشگاه باشگاه", sv.lbl_preview_msg.text())
                self.assertEqual(sv.phone_hdr.text(), "پیامک از: المپیک")

                # Custom tuition date overrides member expiry in preview
                sv.input_tuition_date.setText("۱۴۰۵/۱۰/۳۰")
                self.app.processEvents()
                self.assertIn("۱۴۰۵/۱۰/۳۰", sv.lbl_preview_msg.text())
                sv.input_tuition_date.clear()
                self.app.processEvents()
                self.assertIn("1405/12/20", sv.lbl_preview_msg.text())

                # Verify exact payload passed to SmsSendBatchThread for tuition, welcome & birthday
                for tpl_key, expected_tid, must_contain in (
                    ("tuition", 183344, "1405/12/20"),
                    ("welcome", 676700, "ثبت‌نام شما در باشگاه المپیک"),
                    ("birthday", 875172, "باشگاه ورزشی المپیک"),
                ):
                    sv.combo_templates.setCurrentIndex(sv.combo_templates.findData(tpl_key))
                    self.app.processEvents()
                    captured = {}

                    def _capture_start(thread_self):
                        rec = thread_self.recipients[0]
                        captured["template_id"] = thread_self.template_id
                        captured["params"] = {p["name"]: p["value"] for p in thread_self.parameters_builder(rec)}
                        captured["message"] = thread_self.message_builder(rec)
                        captured["type"] = thread_self.message_type

                    with (
                        patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
                        patch.object(SmsSendBatchThread, "start", _capture_start),
                    ):
                        sv.execute_broadcast_send()

                    self.assertEqual(captured["template_id"], expected_tid)
                    self.assertEqual(captured["type"], tpl_key)
                    self.assertEqual(captured["params"]["NAME"], "رضا محمدی")
                    self.assertEqual(captured["params"]["GYM"], "المپیک")
                    self.assertIn(must_contain, captured["message"])
                    self.assertNotIn(config.APP_NAME, captured["message"])

                # Live branding refresh updates both tabs & phone header immediately
                with patch(
                    "nemov.services.branding_service.BrandingService.get_club_info",
                    return_value={"club_name": "باشگاه قهرمانان"},
                ):
                    sv.refresh_branding()
                    self.app.processEvents()
                    self.assertEqual(sv.phone_hdr.text(), "پیامک از: قهرمانان")
                    self.assertIn("در باشگاه قهرمانان", sv.lbl_wel_tpl.text())
                    self.assertIn("باشگاه ورزشی قهرمانان", sv.lbl_bday_tpl.text())
                    self.assertIn("باشگاه قهرمانان", sv.lbl_tui_tpl.text())
                    self.assertIn("قهرمانان", sv.lbl_preview_msg.text())
                    self.assertIn("قهرمانان", sv.lbl_personal_info.text())
            finally:
                sv.close()
                sv.deleteLater()
                self.app.processEvents()

    def test_04_visual_qa_dark_and_light_tuition_and_welcome(self):
        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        members = [
            SimpleNamespace(
                id=1,
                full_name="رضا محمدی",
                phone="09121112233",
                membership_expire_shamsi="1405/12/20",
            ),
            SimpleNamespace(
                id=2,
                full_name="سارا کریمی",
                phone="09124445566",
                membership_expire_shamsi="1405/10/05",
            ),
        ]
        with patch(
            "nemov.services.branding_service.BrandingService.get_club_info",
            return_value={"club_name": "باشگاه ورزشی آفتاب"},
        ):
            sv = self._create_sms_view_with_members(members, "باشگاه ورزشی آفتاب")
            try:
                sv.on_balance_received({"success": True, "remaining": 84, "total_credited": 100})
                for theme_key, tpl_key, fname in (
                    ("crimson_fury", "tuition", "sms_tuition_dark.png"),
                    ("olympic_white", "tuition", "sms_tuition_light.png"),
                    ("crimson_fury", "welcome", "sms_welcome_dark.png"),
                ):
                    ThemeManager.apply_theme(theme_key, self.app, animate=False)
                    sv.combo_templates.setCurrentIndex(sv.combo_templates.findData(tpl_key))
                    chk0 = sv.table_members.cellWidget(0, 0).findChild(QCheckBox)
                    chk0.setChecked(True)
                    sv.dynamic_frame.layout().activate()
                    sv.layout().activate()
                    self.app.processEvents()
                    self.app.processEvents()

                    out_path = QA_OUT_DIR / fname
                    sv.grab().save(str(out_path))
                    self.assertTrue(out_path.exists() and out_path.stat().st_size > 10_000)
                    print(f"[QA] {fname}: dynamic_frame={sv.dynamic_frame.size().width()}x{sv.dynamic_frame.size().height()}, phone={sv.phone_mockup.size().width()}x{sv.phone_mockup.size().height()}")
                    min_h = 36 if tpl_key in ("welcome", "birthday") else 48
                    self.assertGreaterEqual(sv.dynamic_frame.height(), min_h, f"{fname} dynamic_frame height too small")
                    self.assertGreater(sv.phone_mockup.height(), 260)
            finally:
                sv.close()
                sv.deleteLater()
                self.app.processEvents()

    def test_05_backup_address_placeholder_and_sms_preview_padding_visual_qa(self):
        from PyQt6.QtGui import QColor, QPainter, QPixmap
        from nemov.views.backup_view import BackupView

        qa_root = Path(r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089")
        qa_root.mkdir(parents=True, exist_ok=True)
        expected_placeholder = "مثال: تهران، خیابان ولیعصر، پلاک ۱۲۳"
        sample_sms = (
            "ورزشکار گرامی هانیه صمدی، اعتبار دوره عضویت شما در تاریخ 1405/06/27 به پایان می‌رسد. "
            "جهت تمدید دوره، به مدیریت باشگاه مراجعه فرمایید. باشگاه صمدی"
        )
        members = [
            SimpleNamespace(
                id=1,
                full_name="هانیه صمدی",
                phone="09121112233",
                membership_expire_shamsi="1405/06/27",
                status="active",
            ),
        ]

        bv = BackupView()
        sv = self._create_sms_view_with_members(members, "باشگاه صمدی")
        try:
            ph = bv.txt_club_address.placeholderText()
            self.assertEqual(ph, expected_placeholder)
            for forbidden in ("کوچکسرا", "شقایق", "قائمشهر", "..."):
                self.assertNotIn(forbidden, ph)

            sv.on_balance_received({"success": True, "remaining": 84, "total_credited": 100})
            sv.combo_templates.setCurrentIndex(sv.combo_templates.findData("tuition"))
            chk0 = sv.table_members.cellWidget(0, 0).findChild(QCheckBox)
            chk0.setChecked(True)
            sv.lbl_preview_msg.setText(sample_sms)

            for theme_key, fname in (
                ("crimson_fury", "sms_preview_padding_qa_dark.png"),
                ("olympic_white", "sms_preview_padding_qa_light.png"),
            ):
                ThemeManager.apply_theme(theme_key, self.app, animate=False)
                sv.lbl_preview_msg.setText(sample_sms)
                sv.show()
                bv.show()
                bv.txt_club_address.clear()
                for _ in range(4):
                    self.app.processEvents()

                msg_w = sv.lbl_preview_msg.width()
                bubble_h = sv.chat_bubble.height()
                phone_h = sv.phone_mockup.height()
                self.assertGreaterEqual(msg_w, 210, f"{fname}: lbl_preview_msg.width={msg_w} < 210")
                self.assertLessEqual(
                    bubble_h,
                    phone_h - 50,
                    f"{fname}: chat_bubble.height={bubble_h} > phone_mockup.height-50 ({phone_h - 50})",
                )

                # Composite phone_mockup + txt_club_address placeholder side-by-side
                pal = ThemeManager.get_current_palette()
                phone_pm = sv.phone_mockup.grab()
                addr_pm = bv.txt_club_address.grab()
                canvas_w = max(phone_pm.width() + 32, addr_pm.width() + 32, 520)
                canvas_h = phone_pm.height() + addr_pm.height() + 56
                canvas = QPixmap(canvas_w, canvas_h)
                canvas.fill(QColor(pal.bg_base))
                p = QPainter(canvas)
                p.drawPixmap((canvas_w - phone_pm.width()) // 2, 16, phone_pm)
                p.drawPixmap((canvas_w - addr_pm.width()) // 2, phone_pm.height() + 34, addr_pm)
                p.end()
                out_path = qa_root / fname
                canvas.save(str(out_path))
                self.assertTrue(out_path.exists() and out_path.stat().st_size > 2_000)
                print(f"[QA] {fname}: lbl_preview_msg.width={msg_w}, chat_bubble.height={bubble_h}, phone_mockup.height={phone_h}")
        finally:
            bv.close()
            bv.deleteLater()
            sv.close()
            sv.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
