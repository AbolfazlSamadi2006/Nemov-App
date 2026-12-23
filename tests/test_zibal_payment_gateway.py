"""Unit tests for Zibal REST API v1 payment gateway, callback handling, and inquiry recovery."""

from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from nemov_license_server.app.config import Settings
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.main import create_app
from nemov_license_server.app.models import Payment
from nemov_license_server.app.zibal import ZibalClient


class _FakeSms:
    def __init__(self):
        self.sent = []

    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        self.sent.append((phone, code))
        return True, ""


class _FakeHttpxResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.content = b"{}"

    def json(self):
        return self._payload


class _FakeHttpxClient:
    def __init__(self, handler, *args, **kwargs):
        self._handler = handler

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, headers=None, json=None):
        return self._handler(url, headers=headers, json=json)


class _FakeZibalGateway:
    gateway_name = "zibal"
    sandbox = True

    def __init__(self):
        self.requests = []
        self.verifies = []
        self.inquiries = []
        self.inquiry_map: dict[str, dict] = {}
        self.next_verify_ok = True
        self._seq = 100000

    def request_payment(self, amount_rial, callback_url, description, mobile="", email=""):
        self._seq += 1
        tid = str(self._seq)
        self.requests.append(
            {
                "track_id": tid,
                "amount_rial": amount_rial,
                "callback_url": callback_url,
                "mobile": mobile,
            }
        )
        return True, tid, f"https://gateway.zibal.ir/start/{tid}", ""

    def verify_payment(self, authority: str, amount_rial: int):
        self.verifies.append({"authority": authority, "amount_rial": amount_rial})
        if not self.next_verify_ok:
            return {"ok": False, "code": 202, "ref_id": "", "message": "سفارش پرداخت نشده یا ناموفق بوده است."}
        return {
            "ok": True,
            "code": 100,
            "ref_id": f"ZBL-{authority}",
            "card_pan": "603799******1234",
            "message": "تراکنش با موفقیت تایید شد.",
        }

    def inquiry_payment(self, authority: str):
        self.inquiries.append(authority)
        return self.inquiry_map.get(authority, {"ok": True, "result": 100, "status": -1, "paid": False, "verified": False})


class ZibalPaymentGatewayTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_zibal_test_"))
        self.db_path = self.tmp_dir / "zibal.db"
        self.key_mgr = Ed25519KeyManager.generate()
        self.sms = _FakeSms()
        self.gw = _FakeZibalGateway()
        self.settings = Settings(
            database_url=f"sqlite:///{self.db_path}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="zibal_test_secret_key",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            payment_gateway="zibal",
            zibal_merchant_id="zibal",
            zibal_sandbox=True,
            public_base_url="https://nemovapp.ir/license",
            main_site_url="https://nemovapp.ir",
        )
        self.app = create_app(
            key_manager=self.key_mgr,
            sms_sender=self.sms,
            payment_gateway=self.gw,
            settings=self.settings,
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        try:
            self.app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _login(self, phone: str) -> dict[str, str]:
        r1 = self.client.post("/api/v1/auth/request-otp", json={"phone": phone})
        self.assertEqual(r1.status_code, 200, r1.text)
        code = r1.json()["dev_otp"]
        r2 = self.client.post("/api/v1/auth/verify-otp", json={"phone": phone, "code": code})
        self.assertEqual(r2.status_code, 200, r2.text)
        return {"Authorization": f"Bearer {r2.json()['session_token']}"}

    def test_01_zibal_client_request_verify_amount_check_and_inquiry(self):
        def handler(url, headers=None, json=None):
            if url.endswith("/v1/request"):
                self.assertEqual(json["merchant"], "zibal")
                return _FakeHttpxResponse(200, {"result": 100, "trackId": 123456789})
            if url.endswith("/v1/verify"):
                if json["trackId"] == 123456789:
                    return _FakeHttpxResponse(
                        200,
                        {"result": 100, "amount": 500000, "refNumber": 99887766, "cardNumber": "603799******0001"},
                    )
                if json["trackId"] == 201:
                    return _FakeHttpxResponse(200, {"result": 201, "amount": 500000, "refNumber": 112233})
                return _FakeHttpxResponse(200, {"result": 202, "message": "unpaid"})
            if url.endswith("/v1/inquiry"):
                return _FakeHttpxResponse(
                    200,
                    {"result": 100, "status": 2, "amount": 500000, "refNumber": 445566, "cardNumber": "603799******0001"},
                )
            raise AssertionError(f"Unexpected URL: {url}")

        client = ZibalClient(merchant_id="real_merchant", sandbox=True)
        self.assertEqual(client.merchant_id, "zibal")

        with patch("nemov_license_server.app.zibal.httpx.Client", lambda **kw: _FakeHttpxClient(handler, **kw)):
            ok, tid, pay_url, err = client.request_payment(500000, "https://nemovapp.ir/license/payment/callback", "تست", "09120000001")
            self.assertTrue(ok)
            self.assertEqual(tid, "123456789")
            self.assertEqual(pay_url, "https://gateway.zibal.ir/start/123456789")
            self.assertEqual(err, "")

            v_ok = client.verify_payment("123456789", 500000)
            self.assertTrue(v_ok["ok"])
            self.assertEqual(v_ok["ref_id"], "99887766")

            v_dup = client.verify_payment("201", 500000)
            self.assertTrue(v_dup["ok"])

            v_tamper = client.verify_payment("123456789", 999999)
            self.assertFalse(v_tamper["ok"])
            self.assertIn("تطابق", v_tamper["message"])

            v_fail = client.verify_payment("999", 500000)
            self.assertFalse(v_fail["ok"])

            inq = client.inquiry_payment("123456789")
            self.assertTrue(inq["ok"])
            self.assertEqual(inq["status"], 2)
            self.assertTrue(inq["paid"])
            self.assertFalse(inq["verified"])

    def test_02_checkout_zibal_callback_idempotency_and_cancel(self):
        headers = self._login("09123003001")
        co = self.client.post("/api/v1/payments/checkout", headers=headers, json={"plan_code": "silver", "period_code": "monthly"})
        self.assertEqual(co.status_code, 200, co.text)
        data = co.json()
        self.assertEqual(data["gateway"], "zibal")
        self.assertTrue(data["payment_url"].startswith("https://gateway.zibal.ir/start/"))
        tid = data["authority"]

        # Success callback
        cb1 = self.client.get(f"/payment/callback?trackId={tid}&success=1&status=2")
        self.assertEqual(cb1.status_code, 200)
        self.assertIn(f"ZBL-{tid}", cb1.text)
        self.assertIn("زیبال", cb1.text)
        self.assertEqual(len(self.gw.verifies), 1)

        # Idempotent repeat callback must not re-verify
        cb2 = self.client.get(f"/payment/callback?trackId={tid}&success=1&status=2")
        self.assertEqual(cb2.status_code, 200)
        self.assertEqual(len(self.gw.verifies), 1)

        # Cancelled payment grants no new sub
        co_cancel = self.client.post("/api/v1/payments/checkout", headers=headers, json={"plan_code": "gold", "period_code": "annual"})
        tid2 = co_cancel.json()["authority"]
        cb_cancel = self.client.get(f"/payment/callback?trackId={tid2}&success=0&status=3")
        self.assertEqual(cb_cancel.status_code, 200)
        with self.app.state.session_factory() as sess:
            p2 = sess.query(Payment).filter(Payment.authority == tid2).one()
            self.assertEqual(p2.status, "cancelled")

    def test_03_interrupted_payment_auto_recovered_via_inquiry(self):
        headers = self._login("09123003002")
        co = self.client.post("/api/v1/payments/checkout", headers=headers, json={"plan_code": "gold", "period_code": "monthly"})
        self.assertEqual(co.status_code, 200, co.text)
        tid = co.json()["authority"]
        amount_rial = co.json()["amount_rial"]

        # User's internet dropped before hitting /payment/callback, but Zibal reports status=2 (paid unverified)
        self.gw.inquiry_map[tid] = {
            "ok": True,
            "result": 100,
            "status": 2,
            "paid": True,
            "verified": False,
            "amount": amount_rial,
            "ref_id": "",
        }

        me = self.client.get("/api/v1/account/me", headers=headers)
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()["subscription"]["plan_code"], "gold")
        self.assertEqual(me.json()["subscription"]["state"], "active")
        self.assertIn(tid, self.gw.inquiries)
        self.assertEqual(len(self.gw.verifies), 1)

        # Also verify desktop /activate and /heartbeat auto-recover interrupted payments
        headers_dt = self._login("09123003003")
        co_dt = self.client.post("/api/v1/payments/checkout", headers=headers_dt, json={"plan_code": "silver", "period_code": "monthly"})
        tid_dt = co_dt.json()["authority"]
        amt_dt = co_dt.json()["amount_rial"]
        self.gw.inquiry_map[tid_dt] = {
            "ok": True,
            "result": 100,
            "status": 2,
            "paid": True,
            "verified": False,
            "amount": amt_dt,
            "ref_id": "",
        }
        act = self.client.post(
            "/api/v1/license/activate",
            headers=headers_dt,
            json={"hwid": "HWID-ZIBAL-AUTO-RECOVER-01", "device_name": "PC", "os_info": "Win11", "app_version": "3.4.8"},
        )
        self.assertEqual(act.status_code, 200, act.text)
        self.assertEqual(act.json()["subscription"]["plan_code"], "silver")
        self.assertEqual(act.json()["subscription"]["state"], "active")
        self.assertTrue(act.json()["license_token"].startswith("v1."))

        # Now upgrade via interrupted checkout and recover directly through /heartbeat
        co_hb = self.client.post("/api/v1/payments/checkout", headers=headers_dt, json={"plan_code": "gold", "period_code": "monthly"})
        tid_hb = co_hb.json()["authority"]
        amt_hb = co_hb.json()["amount_rial"]
        self.gw.inquiry_map[tid_hb] = {
            "ok": True,
            "result": 100,
            "status": 2,
            "paid": True,
            "verified": False,
            "amount": amt_hb,
            "ref_id": "",
        }
        hb = self.client.post(
            "/api/v1/license/heartbeat",
            headers=headers_dt,
            json={"hwid": "HWID-ZIBAL-AUTO-RECOVER-01", "app_version": "3.4.8"},
        )
        self.assertEqual(hb.status_code, 200, hb.text)
        self.assertEqual(hb.json()["subscription"]["plan_code"], "gold")
        self.assertEqual(hb.json()["subscription"]["state"], "active")
        self.assertTrue(hb.json()["license_token"].startswith("v1."))

    def test_04_zibal_is_sole_gateway_without_zarinpal(self):
        from pathlib import Path

        app_default = create_app(
            key_manager=self.key_mgr,
            sms_sender=self.sms,
            settings=Settings(
                database_url=f"sqlite:///{self.tmp_dir / 'zb_default.db'}",
                ed25519_private_key_b64="",
                dev_key_path=self.tmp_dir / ".dev_key",
                session_secret_key="zb_test_secret",
                sms_api_key="",
                sms_otp_template_id=585804,
                otp_dev_echo=True,
                payment_gateway="zibal",
                zibal_sandbox=True,
            ),
        )
        try:
            self.assertEqual(app_default.state.payment_gateway.__class__.__name__, "ZibalClient")
            self.assertFalse(
                (Path(__file__).resolve().parent.parent / "nemov_license_server" / "app" / "zarinpal.py").exists()
            )
            c = TestClient(app_default)
            for route in ("/", "/checkout", "/dashboard", "/faq", "/terms", "/refund"):
                body = c.get(route).text
                self.assertNotIn("زرین‌پال", body, f"Found leftover Zarinpal text on {route}")
            self.assertIn("زیبال", c.get("/checkout").text)
            # Legacy Authority query param is ignored (Zibal trackId required)
            cb_legacy = c.get("/payment/callback?Authority=A000123&Status=OK")
            self.assertEqual(cb_legacy.status_code, 200)
            self.assertIn("trackId", cb_legacy.text)
        finally:
            app_default.state.engine.dispose()


if __name__ == "__main__":
    unittest.main()
