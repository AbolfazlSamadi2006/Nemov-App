"""Unit & integration tests for `nemov://` deep-link protocol, IPC bridge, and receipt pages."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time
import unittest
import uuid

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from nemov.utils.protocol_handler import (
    NemovSingleInstanceBridge,
    build_protocol_command,
    extract_deep_link_from_argv,
    parse_nemov_deep_link,
    try_forward_to_running_instance,
)
from nemov_license_server.app.config import Settings
from nemov_license_server.app.web_renderer import render_payment_result_page


class TestNemovDeepLinkProtocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_01_parse_nemov_deep_link_valid_and_invalid(self):
        p_sms = parse_nemov_deep_link("nemov://payment-return?type=sms&status=success&track_id=5000089512")
        self.assertIsNotNone(p_sms)
        self.assertEqual(p_sms["action"], "payment-return")
        self.assertEqual(p_sms["type"], "sms")
        self.assertEqual(p_sms["status"], "success")
        self.assertEqual(p_sms["track_id"], "5000089512")

        p_wallet = parse_nemov_deep_link("NEMOV://Payment-Return?type=WALLET&status=failed&track_id=9988")
        self.assertEqual(p_wallet["action"], "payment-return")
        self.assertEqual(p_wallet["type"], "wallet")
        self.assertEqual(p_wallet["status"], "failed")
        self.assertEqual(p_wallet["track_id"], "9988")

        p_lic = parse_nemov_deep_link("nemov://payment-return?type=license&status=success&invoice=INV-2026-10")
        self.assertEqual(p_lic["type"], "license")
        self.assertEqual(p_lic["invoice"], "INV-2026-10")

        p_min = parse_nemov_deep_link("nemov://payment-return")
        self.assertEqual(p_min["action"], "payment-return")
        self.assertEqual(p_min["type"], "")
        self.assertEqual(p_min["track_id"], "")

        for bad in ("", None, "https://nemovapp.ir", "http://localhost", "nemov://", "ftp://nemov", "random"):
            self.assertIsNone(parse_nemov_deep_link(bad), f"Expected None for {bad!r}")

    def test_02_extract_deep_link_from_argv(self):
        self.assertIsNone(extract_deep_link_from_argv(["main.py"]))
        self.assertIsNone(extract_deep_link_from_argv(["main.py", "--debug", "https://nemovapp.ir"]))
        found = extract_deep_link_from_argv(["Nemov.exe", "--flag", "nemov://payment-return?type=sms&track_id=42"])
        self.assertEqual(found, "nemov://payment-return?type=sms&track_id=42")

    def test_03_build_protocol_command_frozen_and_script(self):
        cmd_frozen = build_protocol_command(executable=r"C:\Nemov\Nemov.exe", frozen=True)
        self.assertEqual(cmd_frozen, r'"C:\Nemov\Nemov.exe" "%1"')

        cmd_script = build_protocol_command(
            executable=r"C:\Python\python.exe",
            script_path=r"C:\app\main.py",
            frozen=False,
        )
        self.assertEqual(cmd_script, r'"C:\Python\python.exe" "C:\app\main.py" "%1"')

    def test_04_single_instance_ipc_roundtrip(self):
        server_name = f"nemov_test_ipc_{uuid.uuid4().hex[:10]}"
        url = "nemov://payment-return?type=wallet&status=success&track_id=777123"

        # No listener yet -> returns False
        self.assertFalse(try_forward_to_running_instance(url, server_name=server_name, timeout_ms=120))

        bridge = NemovSingleInstanceBridge()
        received: list[dict] = []
        bridge.deep_link_received.connect(received.append)
        try:
            self.assertTrue(bridge.start_listening(server_name=server_name))
            self.assertTrue(try_forward_to_running_instance(url, server_name=server_name, timeout_ms=500))

            deadline = time.monotonic() + 1.5
            while not received and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)

            self.assertEqual(len(received), 1)
            self.assertEqual(received[0]["action"], "payment-return")
            self.assertEqual(received[0]["type"], "wallet")
            self.assertEqual(received[0]["status"], "success")
            self.assertEqual(received[0]["track_id"], "777123")
        finally:
            bridge.close()

    def test_05_all_three_receipt_pages_emit_smart_deeplink_and_mobile_fallback(self):
        srv_root = str(Path(__file__).resolve().parent.parent / "nemov_cloud_server" / "runflare_app")
        added = False
        if srv_root not in sys.path:
            sys.path.insert(0, srv_root)
            added = True
        try:
            import importlib
            rf_main = importlib.import_module("main")
            rf_tpl = importlib.import_module("templates_renderer")
            render_sms_payment_receipt = rf_tpl.render_sms_payment_receipt
            _render_wallet_receipt_html = rf_main._render_wallet_receipt_html

            # 1) SMS receipt (success -> auto-open; failed -> no auto-open)
            sms_ok = render_sms_payment_receipt(
                state="success",
                order={"track_id": "5000089512", "ref_id": "22548", "amount_toman": 15000, "sms_count": 50},
                new_balance=148,
            )
            self.assertIn("nemov://payment-return?type=sms&amp;status=success&amp;track_id=5000089512", sms_ok)
            self.assertIn('href="https://nemovapp.ir"', sms_ok)
            self.assertIn("بازگشت به نرم‌افزار نِمو", sms_ok)
            self.assertIn("بازگشت به وب‌سایت نِمو", sms_ok)
            self.assertIn("if (true)", sms_ok)
            self.assertIn("700", sms_ok)
            self.assertIn("/Windows/i.test(navigator.userAgent", sms_ok)

            sms_fail = render_sms_payment_receipt(state="failed", track_id="5000089513")
            self.assertIn("if (false)", sms_fail)
            self.assertIn("nemov://payment-return?type=sms&amp;status=failed&amp;track_id=5000089513", sms_fail)

            # 2) Wallet receipt (success -> auto-open; failed -> no auto-open)
            w_ok = _render_wallet_receipt_html(
                state="success",
                tx={"track_id": "600123", "ref_id": "999", "amount_toman": 100000},
                new_balance=250000,
            )
            self.assertIn("nemov://payment-return?type=wallet&amp;status=success&amp;track_id=600123", w_ok)
            self.assertIn("بازگشت به نرم‌افزار نِمو", w_ok)
            self.assertIn("بازگشت به وب‌سایت نِمو", w_ok)
            self.assertIn("if(true)", w_ok)
            self.assertIn("700", w_ok)

            w_fail = _render_wallet_receipt_html(state="failed", track_id="600124")
            self.assertIn("if(false)", w_fail)

            # 3) License storefront receipt (ok=True -> deep-link + auto-open; ok=False -> no deep-link)
            import tempfile
            settings = Settings(
                database_url="sqlite:///:memory:",
                ed25519_private_key_b64="",
                dev_key_path=Path(tempfile.gettempdir()) / ".nemov_test_dev_key",
                session_secret_key="test",
                sms_api_key="",
                sms_otp_template_id=585804,
                otp_dev_echo=True,
                zibal_sandbox=True,
            )
            lic_ok = render_payment_result_page(
                {
                    "ok": True,
                    "message": "تراکنش با موفقیت تایید شد.",
                    "expires_at_shamsi": "1406/10/04",
                    "payment": {
                        "invoice_no": "INV-9988",
                        "ref_id": "778899",
                        "plan_title_fa": "طلایی",
                        "period_title_fa": "سالانه",
                        "star_color": "gold",
                        "amount_toman": 15990000,
                    },
                },
                settings,
                base_path="/license",
            )
            self.assertIn("nemov://payment-return?type=license&amp;status=success&amp;invoice=INV-9988", lic_ok)
            self.assertIn("بازگشت به نرم‌افزار نِمو", lic_ok)
            self.assertIn("/Windows/i.test(navigator.userAgent", lic_ok)
            self.assertIn("700", lic_ok)

            lic_fail = render_payment_result_page({"ok": False, "message": "لغو شد"}, settings, base_path="/license")
            self.assertNotIn("nemov://payment-return", lic_fail)
        finally:
            if added and srv_root in sys.path:
                sys.path.remove(srv_root)


if __name__ == "__main__":
    unittest.main()
