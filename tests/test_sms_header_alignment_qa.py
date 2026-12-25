import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QHBoxLayout

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\38286b00-c4a5-4e2e-b521-f8e3e469d089\scratch\sms_header_qa"
)


class TestSmsHeaderAlignmentQA(unittest.TestCase):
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

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        from nemov.utils.theme_manager import ThemeManager

        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def _create_sms_view(self):
        from nemov.views.sms_view import SmsBalanceThread, SmsView

        with (
            patch("nemov.views.sms_view.MemberService.get_all_members", return_value=[]),
            patch.object(SmsBalanceThread, "start", return_value=None),
        ):
            sv = SmsView()
        sv.resize(1180, 680)
        sv.show()
        self.app.processEvents()
        return sv

    def test_01_sms_header_model1_option_a_unified_capsule(self):
        from nemov.views.components.telegram_assistant_dialog import TelegramIconButton

        sv = self._create_sms_view()
        try:
            # Unified emerald capsule card_balance containing caption + val + "+ شارژ"
            self.assertIsInstance(sv.card_balance.layout(), QHBoxLayout)
            self.assertEqual(sv.lbl_b_caption.text(), "پیامک:")
            self.assertEqual(sv.btn_buy_pkg.text(), "+ شارژ")
            self.assertIs(sv.btn_buy_pkg.parentWidget(), sv.card_balance)

            sv.on_balance_received({"success": True, "remaining": 92, "total_credited": 100})
            sv.on_wallet_balance_received({"success": True, "balance_toman": 50000})
            self.app.processEvents()
            self.assertEqual(sv.lbl_balance_val.text(), "92 عدد")
            self.assertEqual(sv._balance_state, "positive")
            self.assertIn("کیف پول:", sv.btn_wallet.text())

            # Uniform 38px outer height across card_balance, btn_wallet, btn_refresh_bal, btn_telegram_bot
            self.assertEqual(sv.card_balance.height(), 38)
            self.assertEqual(sv.btn_buy_pkg.height(), 28)
            self.assertEqual(sv.btn_wallet.height(), 38)
            self.assertEqual(sv.btn_refresh_bal.height(), 38)
            self.assertEqual(sv.btn_refresh_bal.width(), 38)
            self.assertEqual(sv.btn_refresh_bal.text(), "")
            self.assertIsInstance(sv.btn_telegram_bot, TelegramIconButton)
            self.assertEqual(sv.btn_telegram_bot.height(), 38)
            self.assertEqual(sv.btn_telegram_bot.width(), 38)

            # Vertical alignment inside header bar
            g_card = sv.card_balance.geometry()
            g_wal = sv.btn_wallet.geometry()
            g_ref = sv.btn_refresh_bal.geometry()
            g_tg = sv.btn_telegram_bot.geometry()
            self.assertLessEqual(abs(g_card.y() - g_wal.y()), 1)
            self.assertLessEqual(abs(g_wal.y() - g_ref.y()), 1)
            self.assertLessEqual(abs(g_ref.y() - g_tg.y()), 1)

            # Inside card_balance: caption, value, and "+ شارژ" fit with zero clipping
            for child in (sv.lbl_b_caption, sv.lbl_balance_val, sv.btn_buy_pkg):
                self.assertTrue(
                    sv.card_balance.rect().contains(child.geometry()),
                    f"Clipped child {child.objectName() or child.text()}: {child.geometry()} vs {sv.card_balance.rect()}",
                )

            # Boundary states: zero_wait, zero_expired, offline
            for payload, expected_state in (
                ({"success": True, "remaining": 0, "total_credited": 0}, "zero_wait"),
                ({"success": True, "remaining": 0, "total_credited": 50}, "zero_expired"),
                ({"success": False}, "offline"),
            ):
                sv.on_balance_received(payload)
                self.app.processEvents()
                self.assertEqual(sv._balance_state, expected_state)
                self.assertEqual(sv.card_balance.height(), 38)
                self.assertTrue(sv.card_balance.rect().contains(sv.lbl_balance_val.geometry()))
        finally:
            sv.close()
            sv.deleteLater()
            self.app.processEvents()

    def test_02_visual_qa_dark_and_light_themes(self):
        from nemov.utils.theme_manager import ThemeManager

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        sv = self._create_sms_view()
        try:
            sv.on_balance_received({"success": True, "remaining": 92, "total_credited": 100})
            sv.on_wallet_balance_received({"success": True, "balance_toman": 50000})
            self.app.processEvents()

            ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
            self.app.processEvents()
            header_rect = sv.card_balance.parentWidget().geometry()
            sv.grab(header_rect).save(str(QA_OUT_DIR / "sms_header_dark.png"))

            ThemeManager.apply_theme("olympic_white", self.app, animate=False)
            self.app.processEvents()
            sv.grab(header_rect).save(str(QA_OUT_DIR / "sms_header_light.png"))
        finally:
            sv.close()
            sv.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
