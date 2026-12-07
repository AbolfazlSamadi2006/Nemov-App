"""Phase 3 tests for the completely hidden Owner Admin Console, TOTP, CSRF, and live operations."""

from pathlib import Path
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from nemov_license_server.app import admin_auth
from nemov_license_server.app.config import DEFAULT_ADMIN_SECRET_PATH, Settings, normalize_admin_path
from nemov_license_server.app.crypto import Ed25519KeyManager, hash_password
from nemov_license_server.app.main import create_app


class FakeSmsSender:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        self.sent.append((phone, code))
        return True, "mock_sent"


class FakeZarinpalGateway:
    def request_payment(self, amount_rial, callback_url, description, mobile="", email=""):
        return True, f"AUTH-{amount_rial}", "https://sandbox.zarinpal.com/pg/StartPay/TEST", ""

    def verify_payment(self, authority, amount_rial):
        return {"ok": True, "code": 100, "ref_id": "555555", "message": "ok"}


class LicenseServerPhase3Test(unittest.TestCase):
    """Comprehensive tests for Phase 3 hidden admin console & security controls."""

    SECRET_PATH = "/vault-nemov-8842-panel"

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_lic_p3_"))
        self.db_path = self.tmp_dir / "test_license_p3.db"
        self.key_mgr = Ed25519KeyManager.generate()
        self.sms = FakeSmsSender()
        self.totp_secret = admin_auth.generate_totp_secret()
        self.admin_password = "OwnerStrong!Pass#2026"
        self.settings = Settings(
            database_url=f"sqlite:///{self.db_path}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="test_secret_key_for_phase3",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            zarinpal_sandbox=True,
            admin_secret_path=self.SECRET_PATH,
            admin_username="abolfazl",
            admin_password="",
            admin_password_hash=hash_password(self.admin_password),
            admin_totp_secret=self.totp_secret,
        )
        self.app = create_app(
            key_manager=self.key_mgr,
            sms_sender=self.sms,
            zarinpal_gateway=FakeZarinpalGateway(),
            settings=self.settings,
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        try:
            self.app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _admin_login(self, use_persian_totp: bool = False) -> str:
        code = admin_auth.compute_totp(self.totp_secret)
        if use_persian_totp:
            code = code.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        res = self.client.post(
            f"{self.SECRET_PATH}/login",
            json={
                "username": "abolfazl",
                "password": self.admin_password,
                "totp_code": code,
            },
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIn("noindex", res.headers.get("X-Robots-Tag", ""))
        self.assertIn("no-store", res.headers.get("Cache-Control", ""))
        return res.json()["csrf_token"]

    def _coach_otp_login(self, phone: str, hwid: str | None = None) -> tuple[dict, dict]:
        r1 = self.client.post("/api/v1/auth/request-otp", json={"phone": phone})
        self.assertEqual(r1.status_code, 200, r1.text)
        code = self.sms.sent[-1][1]
        body = {"phone": phone, "code": code, "full_name": "مربی آزمایشی"}
        if hwid:
            body["hwid"] = hwid
        r2 = self.client.post("/api/v1/auth/verify-otp", json=body)
        self.assertEqual(r2.status_code, 200, r2.text)
        data = r2.json()
        return data, {"Authorization": f"Bearer {data['session_token']}"}

    def test_01_admin_path_is_hidden_and_default_routes_404(self):
        self.assertEqual(normalize_admin_path(""), DEFAULT_ADMIN_SECRET_PATH)
        self.assertEqual(normalize_admin_path("/admin"), DEFAULT_ADMIN_SECRET_PATH)
        self.assertEqual(normalize_admin_path("/api/secret"), DEFAULT_ADMIN_SECRET_PATH)
        self.assertEqual(normalize_admin_path("my-hidden-path/"), "/my-hidden-path")

        for probe in ["/admin", "/admin/login", "/wp-admin", "/wp-admin/install.php"]:
            self.assertEqual(self.client.get(probe).status_code, 404)

        for pub_route in ["/", "/faq", "/terms", "/privacy", "/contact", "/robots.txt"]:
            txt = self.client.get(pub_route).text
            self.assertNotIn(self.SECRET_PATH.strip("/"), txt)
            self.assertNotIn("/admin", txt)

        # Unauthenticated visit to hidden console redirects cleanly to login
        r_redir = self.client.get(self.SECRET_PATH, follow_redirects=False)
        self.assertEqual(r_redir.status_code, 302)
        self.assertIn(f"{self.SECRET_PATH}/login", r_redir.headers["location"])

    def test_02_totp_rfc6238_and_persian_digits(self):
        fixed_ts = 1765000000
        code = admin_auth.compute_totp(self.totp_secret, for_time=fixed_ts)
        self.assertEqual(len(code), 6)
        self.assertTrue(admin_auth.verify_totp(self.totp_secret, code, for_time=fixed_ts))

        persian = code.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        self.assertTrue(admin_auth.verify_totp(self.totp_secret, persian, for_time=fixed_ts))
        self.assertFalse(admin_auth.verify_totp(self.totp_secret, "000000", for_time=fixed_ts))

        uri = admin_auth.build_otpauth_uri(self.totp_secret, "abolfazl")
        self.assertIn("otpauth://totp/NemovLicenseAdmin%3Aabolfazl", uri)
        self.assertIn(self.totp_secret, uri)

    def test_03_admin_login_totp_csrf_and_bruteforce_lockout(self):
        # Wrong TOTP rejected
        bad_totp = self.client.post(
            f"{self.SECRET_PATH}/login",
            json={"username": "abolfazl", "password": self.admin_password, "totp_code": "000000"},
        )
        self.assertEqual(bad_totp.status_code, 401)

        # Remaining 4 failed attempts trigger 429 on 6th attempt
        for _ in range(4):
            res = self.client.post(
                f"{self.SECRET_PATH}/login",
                json={"username": "abolfazl", "password": "wrong", "totp_code": "000000"},
            )
            self.assertEqual(res.status_code, 401)

        locked = self.client.post(
            f"{self.SECRET_PATH}/login",
            json={
                "username": "abolfazl",
                "password": self.admin_password,
                "totp_code": admin_auth.compute_totp(self.totp_secret),
            },
        )
        self.assertEqual(locked.status_code, 429)

        # From a different forwarded IP, login with Persian TOTP works and CSRF protects POST mutations
        res_ok = self.client.post(
            f"{self.SECRET_PATH}/login",
            headers={"X-Forwarded-For": "10.10.10.2"},
            json={
                "username": "abolfazl",
                "password": self.admin_password,
                "totp_code": admin_auth.compute_totp(self.totp_secret).translate(
                    str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
                ),
            },
        )
        self.assertEqual(res_ok.status_code, 200)
        csrf = res_ok.json()["csrf_token"]

        # POST without CSRF token fails 403
        no_csrf = self.client.post(
            f"{self.SECRET_PATH}/api/plans/price",
            json={"plan_code": "gold", "period_code": "monthly", "price_toman": 1_750_000},
        )
        self.assertEqual(no_csrf.status_code, 403)
        self.assertEqual(no_csrf.json()["code"], "INVALID_CSRF")

        # POST with valid CSRF succeeds
        with_csrf = self.client.post(
            f"{self.SECRET_PATH}/api/plans/price",
            headers={"X-CSRF-Token": csrf},
            json={"plan_code": "gold", "period_code": "monthly", "price_toman": 1_750_000},
        )
        self.assertEqual(with_csrf.status_code, 200)

    def test_04_live_price_update_reflects_on_storefront_and_checkout(self):
        csrf = self._admin_login()
        upd = self.client.post(
            f"{self.SECRET_PATH}/api/plans/price",
            headers={"X-CSRF-Token": csrf},
            json={
                "plan_code": "gold",
                "period_code": "monthly",
                "price_toman": 1_850_000,
                "max_devices": 4,
            },
        )
        self.assertEqual(upd.status_code, 200, upd.text)

        # Storefront HTML and /api/v1/plans show updated price & max_devices immediately
        home_html = self.client.get("/").text
        self.assertIn("۱,۸۵۰,۰۰۰", home_html)
        self.assertIn("۴ دستگاه", home_html)

        _auth, coach_headers = self._coach_otp_login("09123003001")
        co = self.client.post(
            "/api/v1/payments/checkout",
            headers=coach_headers,
            json={"plan_code": "gold", "period_code": "monthly"},
        ).json()
        self.assertEqual(co["amount_toman"], 1_850_000)
        self.assertEqual(co["amount_rial"], 18_500_000)

        summary = self.client.get(f"{self.SECRET_PATH}/api/summary").json()
        self.assertTrue(any(a["action"] == "update_plan_price" for a in summary["recent_audits"]))

    def test_05_manual_grant_revoke_and_block_reflect_in_heartbeat(self):
        csrf = self._admin_login()

        # Grant Gold 30-day manual card-to-card subscription BEFORE coach even logs in
        grant = self.client.post(
            f"{self.SECRET_PATH}/api/subscriptions/grant",
            headers={"X-CSRF-Token": csrf},
            json={
                "phone": "۰۹۱۲۵۵۵۰۰۱۱",
                "full_name": "سهراب مربی",
                "plan_code": "gold",
                "duration_days": 30,
                "mode": "replace",
                "amount_toman": 1_599_000,
                "note": "فیش کارت به کارت ملت",
            },
        )
        self.assertEqual(grant.status_code, 200, grant.text)
        acc_id = grant.json()["account"]["id"]
        self.assertTrue(grant.json()["invoice_no"].startswith("NMV-ADM-"))

        _auth, coach_headers = self._coach_otp_login("09125550011")
        act = self.client.post(
            "/api/v1/license/activate",
            headers=coach_headers,
            json={"hwid": "ADMIN-GRANT-PC1", "device_name": "Gym PC"},
        )
        self.assertEqual(act.status_code, 200)
        self.assertEqual(act.json()["license"]["plan_code"], "gold")
        self.assertTrue(act.json()["license"]["features"]["sms_panel"])

        # KPI revenue includes manual verified payment
        summary = self.client.get(f"{self.SECRET_PATH}/api/summary").json()
        self.assertEqual(summary["kpis"]["total_revenue_toman"], 1_599_000)
        self.assertEqual(summary["kpis"]["active_paid"], 1)

        # Revoke subscription -> heartbeat drops coach immediately to expired_readonly
        rev = self.client.post(
            f"{self.SECRET_PATH}/api/subscriptions/revoke",
            headers={"X-CSRF-Token": csrf},
            json={"account_id": acc_id, "reason": "تست لغو"},
        )
        self.assertEqual(rev.status_code, 200)
        hb_after_rev = self.client.post(
            "/api/v1/license/heartbeat",
            headers=coach_headers,
            json={"hwid": "ADMIN-GRANT-PC1", "app_version": "v3.4.6"},
        )
        self.assertEqual(hb_after_rev.status_code, 200)
        self.assertTrue(hb_after_rev.json()["license"]["is_read_only"])

        # Block account -> heartbeat returns 403 ACCOUNT_BLOCKED
        blk = self.client.post(
            f"{self.SECRET_PATH}/api/accounts/{acc_id}/block",
            headers={"X-CSRF-Token": csrf},
            json={"blocked": True},
        )
        self.assertEqual(blk.status_code, 200)
        hb_blocked = self.client.post(
            "/api/v1/license/heartbeat",
            headers=coach_headers,
            json={"hwid": "ADMIN-GRANT-PC1", "app_version": "v3.4.6"},
        )
        self.assertEqual(hb_blocked.status_code, 403)
        self.assertEqual(hb_blocked.json()["code"], "ACCOUNT_BLOCKED")

    def test_06_admin_device_reset_preserves_quota_and_resets_429_limit(self):
        csrf = self._admin_login()
        grant = self.client.post(
            f"{self.SECRET_PATH}/api/subscriptions/grant",
            headers={"X-CSRF-Token": csrf},
            json={"phone": "09126660022", "plan_code": "bronze", "duration_days": 30},
        ).json()
        acc_id = grant["account"]["id"]
        _auth, headers = self._coach_otp_login("09126660022")

        # Activate Device 0, then admin force-resets it WITHOUT consuming coach quota
        self.client.post("/api/v1/license/activate", headers=headers, json={"hwid": "QUOTA-DEV-0", "device_name": "D0"})
        adm_rst = self.client.post(
            f"{self.SECRET_PATH}/api/accounts/{acc_id}/devices/reset",
            headers={"X-CSRF-Token": csrf},
            json={"deactivate_all": True, "reset_switch_quota": False},
        )
        self.assertEqual(adm_rst.status_code, 200)
        devs_info = self.client.get("/api/v1/devices", headers=headers).json()
        self.assertEqual(devs_info["switches_used_this_month"], 0)
        self.assertEqual(devs_info["active_count"], 0)

        # Now coach exhausts all 5 self-service switches
        for i in range(1, 6):
            self.client.post("/api/v1/license/activate", headers=headers, json={"hwid": f"QUOTA-DEV-{i}", "device_name": f"D{i}"})
            did = self.client.get("/api/v1/devices", headers=headers).json()["devices"][0]["id"]
            self.assertEqual(self.client.post(f"/api/v1/devices/{did}/deactivate", headers=headers).status_code, 200)

        self.client.post("/api/v1/license/activate", headers=headers, json={"hwid": "QUOTA-DEV-6", "device_name": "D6"})
        did6 = self.client.get("/api/v1/devices", headers=headers).json()["devices"][0]["id"]
        self.assertEqual(self.client.post(f"/api/v1/devices/{did6}/deactivate", headers=headers).status_code, 429)

        # Admin resets switch quota -> coach can self-service switch again cleanly
        adm_quota = self.client.post(
            f"{self.SECRET_PATH}/api/accounts/{acc_id}/devices/reset",
            headers={"X-CSRF-Token": csrf},
            json={"deactivate_all": False, "reset_switch_quota": True},
        )
        self.assertEqual(adm_quota.status_code, 200)
        self.assertEqual(self.client.post(f"/api/v1/devices/{did6}/deactivate", headers=headers).status_code, 200)

    def test_07_admin_html_dashboard_search_and_logout(self):
        csrf = self._admin_login()
        self._coach_otp_login("09127770033")

        dash = self.client.get(self.SECRET_PATH)
        self.assertEqual(dash.status_code, 200)
        self.assertIn('content="noindex, nofollow"', dash.text)
        self.assertIn("کنسول مخفی مدیریت لایسنس نِمو", dash.text)
        self.assertIn(csrf, dash.text)

        # Search by Persian digits
        srch = self.client.get(f"{self.SECRET_PATH}/api/accounts?q=۰۹۱۲۷۷۷").json()
        self.assertEqual(len(srch["accounts"]), 1)
        self.assertEqual(srch["accounts"][0]["phone"], "09127770033")

        # Logout with CSRF clears cookie and subsequent GET redirects to login
        out = self.client.post(
            f"{self.SECRET_PATH}/logout",
            headers={"X-CSRF-Token": csrf},
            follow_redirects=False,
        )
        self.assertEqual(out.status_code, 302)
        after = self.client.get(self.SECRET_PATH, follow_redirects=False)
        self.assertEqual(after.status_code, 302)


if __name__ == "__main__":
    unittest.main()
