"""Phase 2 tests for Zarinpal sandbox/live checkout, callback idempotency, storefront & eNAMAD pages."""

from pathlib import Path
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from nemov_license_server.app.config import Settings
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.main import create_app
from nemov_license_server.app.models import Payment, Plan, PlanPrice


class FakeSmsSender:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        self.sent.append((phone, code))
        return True, "mock_sent"


class FakeZarinpalGateway:
    """Deterministic Zarinpal gateway double tracking request/verify calls."""

    def __init__(self, verify_ok: bool = True, ref_id: str = "987654321"):
        self.verify_ok = verify_ok
        self.ref_id = ref_id
        self.requests: list[dict] = []
        self.verifies: list[dict] = []
        self._seq = 0

    def request_payment(
        self,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str = "",
        email: str = "",
    ) -> tuple[bool, str, str, str]:
        self._seq += 1
        auth = f"A000000000000000000000000000TEST{self._seq:04d}"
        self.requests.append(
            {
                "amount_rial": amount_rial,
                "callback_url": callback_url,
                "description": description,
                "mobile": mobile,
                "authority": auth,
            }
        )
        return True, auth, f"https://sandbox.zarinpal.com/pg/StartPay/{auth}", ""

    def verify_payment(self, authority: str, amount_rial: int) -> dict:
        self.verifies.append({"authority": authority, "amount_rial": amount_rial})
        if self.verify_ok:
            return {"ok": True, "code": 100, "ref_id": self.ref_id, "message": "Verified"}
        return {"ok": False, "code": -51, "ref_id": "", "message": "پرداخت ناموفق بود."}


class LicenseServerPhase2Test(unittest.TestCase):
    """Comprehensive tests for Phase 2 Storefront & Zarinpal Payment Gateway."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_lic_p2_"))
        self.db_path = self.tmp_dir / "test_license_p2.db"
        self.key_mgr = Ed25519KeyManager.generate()
        self.sms = FakeSmsSender()
        self.zp = FakeZarinpalGateway()
        self.settings = self._build_settings()
        self.app = create_app(
            key_manager=self.key_mgr,
            sms_sender=self.sms,
            zarinpal_gateway=self.zp,
            settings=self.settings,
        )
        self.client = TestClient(self.app)

    def _build_settings(self, enamad_id: str = "", enamad_code: str = "") -> Settings:
        return Settings(
            database_url=f"sqlite:///{self.db_path}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="test_secret_key_for_phase2",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            zarinpal_merchant_id="00000000-0000-0000-0000-000000000000",
            zarinpal_sandbox=True,
            public_base_url="https://license.nemovapp.ir",
            main_site_url="https://nemovapp.ir",
            enamad_id=enamad_id,
            enamad_code=enamad_code,
        )

    def tearDown(self):
        try:
            self.app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _login(self, phone: str, hwid: str | None = None) -> tuple[dict, dict]:
        r1 = self.client.post("/api/v1/auth/request-otp", json={"phone": phone})
        self.assertEqual(r1.status_code, 200, r1.text)
        code = self.sms.sent[-1][1]
        body = {"phone": phone, "code": code, "full_name": "مربی تست"}
        if hwid:
            body["hwid"] = hwid
        r2 = self.client.post("/api/v1/auth/verify-otp", json=body)
        self.assertEqual(r2.status_code, 200, r2.text)
        data = r2.json()
        return data, {"Authorization": f"Bearer {data['session_token']}"}

    def test_01_all_public_html_routes_and_assets_render_cleanly(self):
        for route in ["/", "/checkout", "/dashboard", "/faq", "/terms", "/privacy", "/contact"]:
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, f"Route failed: {route}")
            html_body = res.text
            self.assertIn('dir="rtl"', html_body)
            self.assertIn("/terms", html_body)
            self.assertIn("/privacy", html_body)
            self.assertIn("/contact", html_body)
            self.assertNotIn("/admin", html_body)
            self.assertNotIn("حضور و غیاب", html_body)

        home_html = self.client.get("/").text
        # SVG stars for all 3 tiers (#CD7F32 bronze, #CBD5E1 silver, #FACC15 gold)
        self.assertIn("#CD7F32", home_html)
        self.assertIn("#CBD5E1", home_html)
        self.assertIn("#FACC15", home_html)
        # Approved monthly prices formatted in Persian numerals
        self.assertIn("۹۹۹,۰۰۰", home_html)
        self.assertIn("۱,۲۹۹,۰۰۰", home_html)
        self.assertIn("۱,۵۹۹,۰۰۰", home_html)

        checkout_html = self.client.get("/checkout?plan=silver&period=annual").text
        self.assertIn("ارسال کد تایید ۵ رقمی", checkout_html)
        self.assertNotIn("tab-pass-btn", checkout_html)
        self.assertNotIn("pass-login-btn", checkout_html)

        self.assertEqual(self.client.get("/static/store.css").status_code, 200)
        self.assertEqual(self.client.get("/static/nemov_logo.png").status_code, 200)

    def test_02_enamad_seal_renders_lazy_origin_tag_when_configured(self):
        app2 = create_app(
            key_manager=self.key_mgr,
            sms_sender=self.sms,
            zarinpal_gateway=self.zp,
            settings=self._build_settings(enamad_id="654321", enamad_code="NEMOVSEAL"),
        )
        try:
            c2 = TestClient(app2)
            html_body = c2.get("/").text
            self.assertIn("https://trustseal.enamad.ir/?id=654321&amp;Code=NEMOVSEAL", html_body)
            self.assertIn('referrerpolicy="origin"', html_body)
            self.assertIn('loading="lazy" decoding="async"', html_body)
            self.assertIn('code="NEMOVSEAL"', html_body)
            self.assertNotIn('rel="noopener noreferrer" href="https://trustseal.enamad.ir', html_body)
        finally:
            app2.state.engine.dispose()

    def test_03_zarinpal_checkout_callback_verify_and_idempotency(self):
        _auth, headers = self._login("09121001001")

        # Silver Annual -> 12,990,000 Toman = 129,900,000 Rials
        co = self.client.post(
            "/api/v1/payments/checkout",
            headers=headers,
            json={"plan_code": "silver", "period_code": "annual"},
        )
        self.assertEqual(co.status_code, 200, co.text)
        co_data = co.json()
        self.assertEqual(co_data["amount_toman"], 12_990_000)
        self.assertEqual(co_data["amount_rial"], 129_900_000)
        self.assertEqual(len(self.zp.requests), 1)
        self.assertEqual(self.zp.requests[0]["amount_rial"], 129_900_000)
        auth_token = co_data["authority"]

        # Return callback with Status=OK -> verified and Silver Annual active
        cb1 = self.client.get(f"/payment/callback?Authority={auth_token}&Status=OK")
        self.assertEqual(cb1.status_code, 200)
        self.assertIn("987654321", cb1.text)
        self.assertIn(co_data["invoice_no"], cb1.text)
        self.assertEqual(len(self.zp.verifies), 1)

        me = self.client.get("/api/v1/account/me", headers=headers).json()
        self.assertEqual(me["subscription"]["plan_code"], "silver")
        self.assertEqual(me["subscription"]["state"], "active")
        self.assertEqual(me["subscription"]["days_remaining"], 365)
        first_expires = me["subscription"]["expires_at"]

        # Second callback with same Authority MUST be idempotent (no duplicate verify/extension)
        cb2 = self.client.get(f"/payment/callback?Authority={auth_token}&Status=OK")
        self.assertEqual(cb2.status_code, 200)
        self.assertEqual(len(self.zp.verifies), 1)
        me_after = self.client.get("/api/v1/account/me", headers=headers).json()
        self.assertEqual(me_after["subscription"]["expires_at"], first_expires)

        # Payment history lists the verified invoice
        hist = self.client.get("/api/v1/payments/history", headers=headers)
        self.assertEqual(hist.status_code, 200)
        self.assertEqual(len(hist.json()["payments"]), 1)
        self.assertEqual(hist.json()["payments"][0]["status"], "verified")

    def test_04_same_plan_renewal_stacks_remaining_days(self):
        _auth, headers = self._login("09121002002")

        c1 = self.client.post(
            "/api/v1/payments/checkout",
            headers=headers,
            json={"plan_code": "bronze", "period_code": "monthly"},
        ).json()
        self.client.get(f"/payment/callback?Authority={c1['authority']}&Status=OK")

        # Renew same plan (bronze monthly) while 30 days remain -> stacks to 60 days
        c2 = self.client.post(
            "/api/v1/payments/checkout",
            headers=headers,
            json={"plan_code": "bronze", "period_code": "monthly"},
        ).json()
        self.client.get(f"/payment/callback?Authority={c2['authority']}&Status=OK")

        me = self.client.get("/api/v1/account/me", headers=headers).json()
        self.assertEqual(me["subscription"]["plan_code"], "bronze")
        self.assertGreaterEqual(me["subscription"]["days_remaining"], 59)
        self.assertLessEqual(me["subscription"]["days_remaining"], 60)

    def test_05_upgrade_bronze_to_gold_updates_heartbeat_immediately(self):
        _auth, headers = self._login("09121003003")

        c1 = self.client.post(
            "/api/v1/payments/checkout",
            headers=headers,
            json={"plan_code": "bronze", "period_code": "monthly"},
        ).json()
        self.client.get(f"/payment/callback?Authority={c1['authority']}&Status=OK")

        act = self.client.post(
            "/api/v1/license/activate",
            headers=headers,
            json={"hwid": "P2-UPGRADE-PC1", "device_name": "PC 1"},
        )
        self.assertEqual(act.status_code, 200)
        self.assertEqual(act.json()["license"]["max_devices"], 1)

        # Upgrade to Gold Quarterly (90d, max_devices=3)
        c2 = self.client.post(
            "/api/v1/payments/checkout",
            headers=headers,
            json={"plan_code": "gold", "period_code": "quarterly"},
        ).json()
        self.client.get(f"/payment/callback?Authority={c2['authority']}&Status=OK")

        hb = self.client.post(
            "/api/v1/license/heartbeat",
            headers=headers,
            json={"hwid": "P2-UPGRADE-PC1", "app_version": "v3.4.6"},
        )
        self.assertEqual(hb.status_code, 200)
        decoded = Ed25519KeyManager.verify_license_token(hb.json()["license_token"], self.key_mgr.public_key_b64)
        self.assertEqual(decoded["plan_code"], "gold")
        self.assertEqual(decoded["max_devices"], 3)
        self.assertTrue(decoded["features"]["sms_panel"])
        self.assertEqual(hb.json()["subscription"]["days_remaining"], 90)

    def test_06_cancelled_and_failed_payments_grant_zero_subscription(self):
        _auth, headers = self._login("09121004004")

        # User cancels at gateway (Status=NOK)
        c1 = self.client.post(
            "/api/v1/payments/checkout",
            headers=headers,
            json={"plan_code": "gold", "period_code": "monthly"},
        ).json()
        cb_nok = self.client.get(f"/payment/callback?Authority={c1['authority']}&Status=NOK")
        self.assertEqual(cb_nok.status_code, 200)
        self.assertIn("تراکنش تکمیل نشد", cb_nok.text)
        self.assertEqual(len(self.zp.verifies), 0)

        # Gateway verification returns failure
        self.zp.verify_ok = False
        c2 = self.client.post(
            "/api/v1/payments/checkout",
            headers=headers,
            json={"plan_code": "gold", "period_code": "monthly"},
        ).json()
        cb_fail = self.client.get(f"/payment/callback?Authority={c2['authority']}&Status=OK")
        self.assertEqual(cb_fail.status_code, 200)
        self.assertIn("تراکنش تکمیل نشد", cb_fail.text)

        me = self.client.get("/api/v1/account/me", headers=headers).json()
        self.assertEqual(me["subscription"]["state"], "no_subscription")
        self.assertTrue(me["subscription"]["is_read_only"])

        with self.app.state.session_factory() as sess:
            statuses = [p.status for p in sess.query(Payment).order_by(Payment.id.asc()).all()]
            self.assertEqual(statuses, ["cancelled", "failed"])

    def test_07_live_db_price_edit_updates_html_and_checkout_rial(self):
        with self.app.state.session_factory() as sess:
            silver = sess.query(Plan).filter(Plan.code == "silver").one()
            price = (
                sess.query(PlanPrice)
                .filter(PlanPrice.plan_id == silver.id, PlanPrice.period_code == "monthly")
                .one()
            )
            price.price_toman = 1_450_000
            sess.commit()

        html_body = self.client.get("/").text
        self.assertIn("۱,۴۵۰,۰۰۰", html_body)

        _auth, headers = self._login("09121005005")
        co = self.client.post(
            "/api/v1/payments/checkout",
            headers=headers,
            json={"plan_code": "silver", "period_code": "monthly"},
        ).json()
        self.assertEqual(co["amount_toman"], 1_450_000)
        self.assertEqual(co["amount_rial"], 14_500_000)

    def test_08_xss_and_invalid_query_params_escaped_in_html(self):
        r1 = self.client.get("/checkout?plan=<script>alert(1)</script>&period=<img/onerror=1>")
        self.assertEqual(r1.status_code, 200)
        self.assertNotIn("<script>alert(1)</script>", r1.text)
        self.assertNotIn("<img/onerror=1>", r1.text)

        r2 = self.client.get("/payment/callback?Authority=<svg/onload=alert(1)>&Status=NOK")
        self.assertEqual(r2.status_code, 200)
        self.assertNotIn("<svg/onload=alert(1)>", r2.text)


if __name__ == "__main__":
    unittest.main()
