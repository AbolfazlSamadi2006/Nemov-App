import asyncio
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
CLOUD_DIR = PROJECT_ROOT / "nemov_cloud_server"
RUNFLARE_DIR = CLOUD_DIR / "runflare_app"
for _p in (str(CLOUD_DIR), str(RUNFLARE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PyQt6.QtGui import QFont, QFontDatabase, QImage
from PyQt6.QtWidgets import QApplication

from nemov.services.sms_service import SmsService
from nemov.utils.qr_generator import encode_qr_matrix, render_qr_pixmap
from nemov.utils.theme_manager import ThemeManager
from nemov.views.backup_view import BackupView
from nemov.views.components.telegram_assistant_dialog import (
    TelegramAssistantDialog,
    TelegramIconButton,
    build_telegram_open_url,
    open_telegram_smart,
)
from nemov.views.developer_view import DeveloperView
from nemov.views.sms_view import SmsBalanceThread, SmsView

ARTIFACT_DIR = Path(
    "C:/Users/user/.gemini/antigravity/brain/38286b00-c4a5-4e2e-b521-f8e3e469d089"
)


def _get_qapp() -> QApplication:
    app = QApplication.instance() or QApplication([])
    fonts_dir = PROJECT_ROOT / "resources" / "fonts"
    if fonts_dir.exists():
        for fp in sorted(fonts_dir.glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(fp))
    if "Vazirmatn" in QFontDatabase.families():
        app.setFont(QFont("Vazirmatn", 10))
    return app


def _qpixmap_to_bgr(pixmap) -> np.ndarray:
    img = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    ptr = img.bits()
    ptr.setsize(img.sizeInBytes())
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, w, 4))
    return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)


class TestQrSmartLauncherAndRule10(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _get_qapp()

    def test_01_qr_generator_decodes_exact_url_raw_and_badged(self):
        test_urls = (
            "https://t.me/nemovapp_bot?start=link_AbCdEfGh12345678901234",
            "https://t.me/nemovapp_bot",
        )
        detector = cv2.QRCodeDetector()
        for url in test_urls:
            mat = encode_qr_matrix(url)
            self.assertGreaterEqual(len(mat), 21)
            for with_badge in (False, True):
                pm = render_qr_pixmap(url, size=148, with_telegram_badge=with_badge)
                self.assertFalse(pm.isNull())
                bgr = _qpixmap_to_bgr(pm)
                decoded, _, _ = detector.detectAndDecode(bgr)
                self.assertEqual(
                    decoded,
                    url,
                    f"QR decode failed for url={url!r}, badge={with_badge}, got={decoded!r}",
                )

    def test_02_smart_launcher_urls(self):
        url_desk, used_desk = build_telegram_open_url(
            "nemovapp_bot", "link_xyz", desktop_installed=True
        )
        self.assertTrue(used_desk)
        self.assertEqual(url_desk, "tg://resolve?domain=nemovapp_bot&start=link_xyz")

        url_web, used_web = build_telegram_open_url(
            "nemovapp_bot", "link_xyz", desktop_installed=False
        )
        self.assertFalse(used_web)
        self.assertEqual(url_web, "https://t.me/nemovapp_bot?start=link_xyz")

        with patch(
            "nemov.views.components.telegram_assistant_dialog.is_telegram_desktop_installed",
            return_value=True,
        ), patch(
            "nemov.views.components.telegram_assistant_dialog.QDesktopServices.openUrl",
            return_value=True,
        ) as mock_open:
            opened, opened_url, used = open_telegram_smart("nemovapp_bot", "link_abc")
            self.assertTrue(opened)
            self.assertTrue(used)
            self.assertEqual(opened_url, "tg://resolve?domain=nemovapp_bot&start=link_abc")
            mock_open.assert_called_once()

    def test_03_rule10_static_gate_item7_files(self):
        hex8_re = re.compile(r"#[0-9A-Fa-f]{8}\b")
        lambda_theme_re = re.compile(r"theme_changed\.connect\(\s*lambda\b")
        dashed_re = re.compile(r"border(?:-[a-z]+)?\s*:\s*[^;\n]*\bdashed\b", re.IGNORECASE)
        ph_re = re.compile(r"setPlaceholderText\(\s*(['\"])(.*?)\1", re.DOTALL)

        for rel in (
            "nemov/utils/qr_generator.py",
            "nemov/views/components/telegram_assistant_dialog.py",
            "nemov/views/sms_view.py",
            "nemov/views/backup_view.py",
            "nemov/views/developer_view.py",
        ):
            src = (PROJECT_ROOT / rel).read_text(encoding="utf-8")
            self.assertEqual(hex8_re.findall(src), [], f"8-digit hex in {rel}")
            self.assertIsNone(lambda_theme_re.search(src), f"lambda theme_changed in {rel}")
            self.assertEqual(dashed_re.findall(src), [], f"dashed border in {rel}")
            for m in ph_re.finditer(src):
                self.assertNotIn("...", m.group(2), f"ellipsis in placeholder {rel}: {m.group(2)!r}")


class TestCloudDeepLinkTokensAndBot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        import runflare_app.db as cloud_db
        import runflare_app.main as cloud_main

        self.cloud_db_mod = cloud_db
        self.cloud_main = cloud_main
        self.orig_db = cloud_main.db
        self.orig_keys = cloud_main.VALID_API_KEYS

        self.test_db = cloud_db.DatabaseManager()
        self.test_db.use_pg = False
        self.test_db.sqlite_path = Path(self.tmp.name)
        self.test_db.init_and_seed()
        cloud_main.db = self.test_db
        cloud_main.VALID_API_KEYS = {"test-api-key"}
        self.client = TestClient(cloud_main.app)

    def tearDown(self):
        self.cloud_main.db = self.orig_db
        self.cloud_main.VALID_API_KEYS = self.orig_keys
        if os.path.exists(self.tmp.name):
            try:
                os.unlink(self.tmp.name)
            except OSError:
                pass

    def test_01_token_single_use_replay_and_expiry(self):
        tok = self.test_db.create_telegram_link_token("09123456789", "مربی آرش", ttl_seconds=600)
        self.assertEqual(len(tok["token"]), 24)
        self.assertEqual(tok["phone"], "09123456789")

        # Valid first consumption
        consumed = self.test_db.consume_telegram_link_token(tok["token"])
        self.assertIsNotNone(consumed)
        self.assertEqual(consumed["phone"], "09123456789")

        # Replay rejected
        self.assertIsNone(self.test_db.consume_telegram_link_token(tok["token"]))

        # Expired rejected (backdate expires_at in SQLite since create_telegram_link_token clamps TTL >= 30s)
        exp_tok = self.test_db.create_telegram_link_token("09123456789", "مربی آرش", ttl_seconds=60)
        import sqlite3
        from datetime import datetime, timedelta, timezone
        past_iso = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
        with sqlite3.connect(self.tmp.name) as con:
            con.execute(
                "UPDATE telegram_link_tokens SET expires_at = ? WHERE token = ?",
                (past_iso, exp_tok["token"]),
            )
            con.commit()
        self.assertIsNone(self.test_db.consume_telegram_link_token(exp_tok["token"]))

    def test_02_api_routes_and_bot_deep_link_flow(self):
        headers = {"X-API-Key": "test-api-key"}

        # Invalid phone -> 400
        r_bad = self.client.post("/api/telegram/link-token", json={"phone": "123"}, headers=headers)
        self.assertEqual(r_bad.status_code, 400)

        # Valid create
        r_ok = self.client.post(
            "/api/telegram/link-token",
            json={"phone": "09123456789", "trainer_name": "مربی آرش"},
            headers=headers,
        )
        self.assertEqual(r_ok.status_code, 200)
        body = r_ok.json()
        self.assertTrue(body["success"])
        self.assertFalse(body["connected"])
        self.assertTrue(body["deep_link"].startswith("https://t.me/nemovapp_bot?start=link_"))
        token = body["token"]

        # Status before connect
        r_st1 = self.client.get("/api/telegram/status?phone=09123456789", headers=headers)
        self.assertEqual(r_st1.status_code, 200)
        self.assertFalse(r_st1.json()["connected"])

        # Bot /start link_<token> connects chat_id WITHOUT OTP
        from runflare_app.telegram_bot import TelegramBotService

        sent_messages = []

        class _FakeClient:
            async def send_message(self, chat_id, text, reply_markup=None, **kwargs):
                sent_messages.append((chat_id, text))
                return {"ok": True}

        bot = TelegramBotService(db=self.test_db, s3=None, client=_FakeClient())

        res_ok = asyncio.run(
            bot.handle_update(
                {
                    "message": {
                        "chat": {"id": 555001},
                        "from": {"id": 555001, "username": "coach_ali", "first_name": "علی"},
                        "text": f"/start link_{token}",
                    }
                }
            )
        )
        self.assertTrue(res_ok.get("ok"))
        self.assertEqual(res_ok.get("action"), "deep_link_connected")

        # Status after connect -> connected + @username
        r_st2 = self.client.get("/api/telegram/status?phone=09123456789", headers=headers)
        self.assertEqual(r_st2.status_code, 200)
        st2 = r_st2.json()
        self.assertTrue(st2["connected"])
        self.assertEqual(st2["telegram_username"], "coach_ali")

        # Replay token via bot -> expired/invalid falls back to OTP prompt
        res_rep = asyncio.run(
            bot.handle_update(
                {
                    "message": {
                        "chat": {"id": 555002},
                        "from": {"id": 555002, "username": "other", "first_name": "سایر"},
                        "text": f"/start link_{token}",
                    }
                }
            )
        )
        self.assertTrue(res_rep.get("ok"))
        self.assertEqual(res_rep.get("action"), "deep_link_expired")


class TestDesktopTelegramDialogEntriesAndVisualQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _get_qapp()
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

    def test_01_telegram_dialog_real_phone_missing_phone_connected_copy_offline_and_renders(self):
        # 1) Unconnected with REAL phone -> Dark PNG
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        info_unconn = {
            "success": True,
            "phone": "09123456789",
            "bot_username": "nemovapp_bot",
            "deep_link": "https://t.me/nemovapp_bot?start=link_AbCdEfGh12345678901234",
            "start_param": "link_AbCdEfGh12345678901234",
            "connected": False,
            "telegram_username": "",
        }
        with patch.object(SmsService, "get_trainer_phone", return_value="09123456789"):
            dlg = TelegramAssistantDialog(auto_fetch=False, initial_info=info_unconn)
            dlg.show()
            self.app.processEvents()
            self.assertIn("۰۹۱۲۳۴۵۶۷۸۹", dlg.lbl_status_text.text())
            # Copy bot handle button
            dlg._copy_bot_handle()
            self.assertEqual(QApplication.clipboard().text(), "@nemovapp_bot")

            p_dark = ARTIFACT_DIR / "qa_item7_telegram_dialog_dark.png"
            img_dark = dlg.grab().toImage()
            img_dark.save(str(p_dark))
            self.assertTrue(p_dark.exists() and p_dark.stat().st_size > 10000)
            dlg.close()
            dlg.deleteLater()
            self.app.processEvents()

        # 2) Connected -> Light PNG + signal emission + unflipped @coach_ali
        ThemeManager.apply_theme("olympic_white", self.app, animate=False)
        emitted = []
        info_conn = {
            "success": True,
            "phone": "09123456789",
            "bot_username": "nemovapp_bot",
            "deep_link": "https://t.me/nemovapp_bot?start=link_AbCdEfGh12345678901234",
            "start_param": "link_AbCdEfGh12345678901234",
            "connected": True,
            "telegram_username": "coach_ali",
        }
        with patch.object(SmsService, "get_trainer_phone", return_value="09123456789"):
            dlg_c = TelegramAssistantDialog(auto_fetch=False, initial_info=info_unconn)
            dlg_c.connection_status_changed.connect(emitted.append)
            dlg_c._apply_link_info(info_conn)
            dlg_c.show()
            self.app.processEvents()
            self.assertEqual(emitted, [True])
            self.assertIn("@coach_ali", dlg_c.lbl_connected_username.text())

            p_light = ARTIFACT_DIR / "qa_item7_telegram_dialog_light.png"
            img_light = dlg_c.grab().toImage()
            img_light.save(str(p_light))
            self.assertTrue(p_light.exists() and p_light.stat().st_size > 10000)
            self.assertNotEqual(
                img_dark.bits().asstring(img_dark.sizeInBytes()),
                img_light.bits().asstring(img_light.sizeInBytes()),
            )
            dlg_c.close()
            dlg_c.deleteLater()
            self.app.processEvents()

        # 3) Missing phone -> shows exact notice
        with patch.object(SmsService, "get_trainer_phone", return_value=""):
            dlg_empty = TelegramAssistantDialog(auto_fetch=False)
            dlg_empty.show()
            self.app.processEvents()
            self.assertIn("شماره موبایل ثبت نشده", dlg_empty.lbl_status_text.text())
            dlg_empty.close()
            dlg_empty.deleteLater()
            self.app.processEvents()

        # 4) Offline fallback safe & theme switch post-close safe
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        ThemeManager.apply_theme("olympic_white", self.app, animate=False)
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)

    def test_02_sms_header_backup_and_developer_entries_and_renders(self):
        # SmsView header Dark & Light
        with (
            patch("nemov.views.sms_view.MemberService.get_all_members", return_value=[]),
            patch.object(SmsBalanceThread, "start", return_value=None),
        ):
            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            sv = SmsView()
            sv.resize(1240, 720)
            sv.on_balance_received({"success": True, "remaining": 200, "total_credited": 250})
            sv.on_wallet_balance_received({"success": True, "balance_toman": 85000})
            sv.btn_telegram_bot.set_connected(True)
            sv.show()
            self.app.processEvents()
            self.assertIsInstance(sv.btn_telegram_bot, TelegramIconButton)
            self.assertTrue(sv.btn_telegram_bot.is_connected())

            p_sms_d = ARTIFACT_DIR / "qa_item7_sms_header_dark.png"
            img_d = sv.grab().toImage()
            img_d.save(str(p_sms_d))
            self.assertTrue(p_sms_d.exists() and p_sms_d.stat().st_size > 10000)

            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()
            p_sms_l = ARTIFACT_DIR / "qa_item7_sms_header_light.png"
            img_l = sv.grab().toImage()
            img_l.save(str(p_sms_l))
            self.assertTrue(p_sms_l.exists() and p_sms_l.stat().st_size > 10000)
            self.assertNotEqual(
                img_d.bits().asstring(img_d.sizeInBytes()),
                img_l.bits().asstring(img_l.sizeInBytes()),
            )
            sv.close()
            sv.deleteLater()
            self.app.processEvents()

        # BackupView Tab 1 Telegram card
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        bv = BackupView()
        bv.resize(1200, 780)
        bv.show()
        self.app.processEvents()
        self.assertTrue(hasattr(bv, "telegram_assistant_card"))
        self.assertTrue(hasattr(bv, "lbl_tg_status"))
        self.assertTrue(hasattr(bv, "btn_telegram_assistant"))
        p_bkp = ARTIFACT_DIR / "qa_item7_backup_tg_dark.png"
        bv.grab().save(str(p_bkp))
        self.assertTrue(p_bkp.exists() and p_bkp.stat().st_size > 10000)
        bv.close()
        bv.deleteLater()
        self.app.processEvents()

        # DeveloperView Tab 1 Telegram button
        dv = DeveloperView()
        dv.resize(1100, 760)
        dv.show()
        self.app.processEvents()
        self.assertTrue(hasattr(dv, "btn_telegram_assistant"))
        p_dev = ARTIFACT_DIR / "qa_item7_dev_tg_dark.png"
        dv.grab().save(str(p_dev))
        self.assertTrue(p_dev.exists() and p_dev.stat().st_size > 10000)
        dv.close()
        dv.deleteLater()
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
