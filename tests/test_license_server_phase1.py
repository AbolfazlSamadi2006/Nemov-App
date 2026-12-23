"""Phase 1 unit, security, and integration tests for nemov_license_server."""

from datetime import timedelta
from pathlib import Path
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from nemov_license_server.app import service
from nemov_license_server.app.config import Settings, normalize_phone, utc_now
from nemov_license_server.app.crypto import (
    Ed25519KeyManager,
    hash_password,
    verify_password,
)
from nemov_license_server.app.main import create_app
from nemov_license_server.app.models import Account, Subscription


class FakeSmsSender:
    """In-memory test double capturing dispatched OTP SMS messages."""

    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        self.sent.append((phone, code))
        return True, "mock_sent"


class LicenseServerPhase1Test(unittest.TestCase):
    """Comprehensive verification for Phase 1 licensing core."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_lic_p1_"))
        self.db_path = self.tmp_dir / "test_license.db"
        self.key_mgr = Ed25519KeyManager.generate()
        self.sms = FakeSmsSender()
        self.settings = Settings(
            database_url=f"sqlite:///{self.db_path}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="test_secret_key_for_phase1_only",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            trial_days=5,
            grace_days=1,
            max_device_switches_per_month=5,
            otp_expiry_seconds=300,
            otp_cooldown_seconds=60,
        )
        self.app = create_app(
            key_manager=self.key_mgr,
            sms_sender=self.sms,
            settings=self.settings,
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        try:
            self.app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _auth_via_otp(
        self,
        phone: str,
        hwid: str | None = None,
        password: str | None = None,
        full_name: str = "مربی تست",
    ) -> dict:
        r_req = self.client.post("/api/v1/auth/request-otp", json={"phone": phone})
        self.assertEqual(r_req.status_code, 200, r_req.text)
        code = self.sms.sent[-1][1]
        payload = {"phone": phone, "code": code, "full_name": full_name}
        if hwid:
            payload["hwid"] = hwid
        if password:
            payload["password"] = password
        r_ver = self.client.post("/api/v1/auth/verify-otp", json=payload)
        self.assertEqual(r_ver.status_code, 200, r_ver.text)
        return r_ver.json()

    def _give_paid_subscription(self, account_id: int, plan_code: str, period_code: str, days: int):
        now = utc_now()
        with self.app.state.session_factory() as sess:
            for existing in sess.query(Subscription).filter(Subscription.account_id == account_id).all():
                existing.status = "superseded"
            sess.add(
                Subscription(
                    account_id=account_id,
                    plan_code=plan_code,
                    period_code=period_code,
                    status="active",
                    starts_at=now,
                    expires_at=now + timedelta(days=days),
                    grace_until=now + timedelta(days=days + 1),
                    source="zibal",
                )
            )
            sess.commit()

    def test_01_phone_normalization_and_crypto(self):
        self.assertEqual(normalize_phone("۰۹۱۲۳۴۵۶۷۸۹"), "09123456789")
        self.assertEqual(normalize_phone("+989123456789"), "09123456789")
        self.assertEqual(normalize_phone("00989336427711"), "09336427711")
        self.assertEqual(normalize_phone("9121112233"), "09121112233")
        self.assertEqual(normalize_phone("12345"), "")
        self.assertEqual(normalize_phone("02144556677"), "")

        pw_hash = hash_password("StrongPass123!")
        self.assertTrue(verify_password("StrongPass123!", pw_hash))
        self.assertFalse(verify_password("WrongPass", pw_hash))

        token = self.key_mgr.sign_license_payload({"plan_code": "gold", "account_id": 7})
        decoded = Ed25519KeyManager.verify_license_token(token, self.key_mgr.public_key_b64)
        self.assertEqual(decoded["plan_code"], "gold")

        # Tampering even 1 byte inside payload must fail verification
        parts = token.split(".")
        tampered_char = "A" if parts[1][0] != "A" else "B"
        tampered = f"{parts[0]}.{tampered_char}{parts[1][1:]}.{parts[2]}"
        with self.assertRaises(ValueError):
            Ed25519KeyManager.verify_license_token(tampered, self.key_mgr.public_key_b64)

        wrong_pub = Ed25519KeyManager.generate().public_key_b64
        with self.assertRaises(ValueError):
            Ed25519KeyManager.verify_license_token(token, wrong_pub)

    def test_02_seeded_plans_prices_stars_and_features(self):
        r = self.client.get("/api/v1/plans")
        self.assertEqual(r.status_code, 200)
        plans = {p["code"]: p for p in r.json()["plans"]}
        self.assertEqual(set(plans.keys()), {"bronze", "silver", "gold"})

        # Verify stars, device caps, and approved pricing table
        self.assertEqual(plans["bronze"]["star_color"], "bronze")
        self.assertEqual(plans["bronze"]["max_devices"], 1)
        self.assertEqual(
            {pr["period_code"]: pr["price_toman"] for pr in plans["bronze"]["prices"]},
            {"monthly": 999_000, "quarterly": 2_850_000, "semiannual": 5_390_000, "annual": 9_990_000},
        )
        # Bronze MUST include cloud_sync_latest=True so single-device users can move data on logout/login
        self.assertTrue(plans["bronze"]["features"]["cloud_sync_latest"])
        self.assertTrue(plans["bronze"]["features"]["sms_panel"])
        self.assertFalse(plans["bronze"]["features"]["accounting"])

        self.assertEqual(plans["silver"]["star_color"], "silver")
        self.assertEqual(plans["silver"]["max_devices"], 2)
        self.assertEqual(
            {pr["period_code"]: pr["price_toman"] for pr in plans["silver"]["prices"]},
            {"monthly": 1_299_000, "quarterly": 3_650_000, "semiannual": 6_890_000, "annual": 12_990_000},
        )
        self.assertTrue(plans["silver"]["features"]["accounting"])
        self.assertTrue(plans["silver"]["features"]["custom_branding"])
        self.assertTrue(plans["silver"]["features"]["sms_panel"])

        self.assertEqual(plans["gold"]["star_color"], "gold")
        self.assertEqual(plans["gold"]["max_devices"], 3)
        self.assertEqual(
            {pr["period_code"]: pr["price_toman"] for pr in plans["gold"]["prices"]},
            {"monthly": 1_599_000, "quarterly": 4_450_000, "semiannual": 8_390_000, "annual": 15_990_000},
        )
        self.assertTrue(plans["gold"]["features"]["sms_panel"])
        self.assertTrue(plans["gold"]["features"]["cloud_backup_history"])

    def test_03_hidden_admin_404_and_health(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/admin").status_code, 404)
        self.assertEqual(self.client.get("/admin/login").status_code, 404)
        self.assertEqual(self.client.get("/docs").status_code, 404)

    def test_04_otp_cooldown_lockout_and_password_login(self):
        # Cooldown blocks immediate second OTP request
        r1 = self.client.post("/api/v1/auth/request-otp", json={"phone": "۰۹۱۲۱۱۱۲۲۳۳"})
        self.assertEqual(r1.status_code, 200)
        r2 = self.client.post("/api/v1/auth/request-otp", json={"phone": "09121112233"})
        self.assertEqual(r2.status_code, 429)

        # 5 wrong OTP guesses lock and consume the active OTP
        for _ in range(4):
            bad = self.client.post("/api/v1/auth/verify-otp", json={"phone": "09121112233", "code": "00000"})
            self.assertEqual(bad.status_code, 400)
        locked = self.client.post("/api/v1/auth/verify-otp", json={"phone": "09121112233", "code": "00000"})
        self.assertEqual(locked.status_code, 429)

        # Even the previously valid OTP cannot be used once invalidated
        real_code = self.sms.sent[-1][1]
        after_lock = self.client.post("/api/v1/auth/verify-otp", json={"phone": "09121112233", "code": real_code})
        self.assertEqual(after_lock.status_code, 400)

        # New phone sets password via OTP and logs in with Persian digits normalized phone
        auth_data = self._auth_via_otp("09129998877", password="MyCoachPass!99", hwid="HWID-PASS-001")
        self.assertTrue(auth_data["trial_started"])

        r_login = self.client.post(
            "/api/v1/auth/login",
            json={"phone": "۰۹۱۲۹۹۹۸۸۷۷", "password": "MyCoachPass!99"},
        )
        self.assertEqual(r_login.status_code, 200)
        self.assertIn("session_token", r_login.json())

        bad_login = self.client.post(
            "/api/v1/auth/login",
            json={"phone": "09129998877", "password": "WrongPassword"},
        )
        self.assertEqual(bad_login.status_code, 401)

    def test_05_five_day_gold_trial_and_hwid_anti_abuse(self):
        auth1 = self._auth_via_otp("09120001111", hwid="MACHINE-LAPTOP-A")
        self.assertTrue(auth1["trial_started"])
        sub1 = auth1["subscription"]
        self.assertEqual(sub1["state"], "trial")
        self.assertEqual(sub1["plan_code"], "gold")
        self.assertEqual(sub1["days_remaining"], 5)
        self.assertFalse(sub1["is_read_only"])
        self.assertTrue(sub1["features"]["sms_panel"])

        # A second account using the exact same hardware ID MUST NOT receive another free trial
        auth2 = self._auth_via_otp("09120002222", hwid="machine-laptop-a")
        self.assertFalse(auth2["trial_started"])
        self.assertEqual(auth2["trial_reason"], "HWID_ALREADY_USED")
        self.assertEqual(auth2["subscription"]["state"], "no_subscription")
        self.assertTrue(auth2["subscription"]["is_read_only"])

    def test_06_device_caps_self_service_switch_and_monthly_limit(self):
        # Account with Silver (max 2 devices)
        auth = self._auth_via_otp("09123334455", hwid="SILVER-DEV-1")
        acc_id = auth["account"]["id"]
        headers = {"Authorization": f"Bearer {auth['session_token']}"}
        self._give_paid_subscription(acc_id, "silver", "monthly", 30)

        # Device 1 activates -> 1 remaining slot
        a1 = self.client.post(
            "/api/v1/license/activate",
            headers=headers,
            json={"hwid": "SILVER-DEV-1", "device_name": "لپ‌تاپ باشگاه"},
        )
        self.assertEqual(a1.status_code, 200, a1.text)
        self.assertEqual(a1.json()["remaining_slots"], 1)
        verified_payload = Ed25519KeyManager.verify_license_token(
            a1.json()["license_token"], self.key_mgr.public_key_b64
        )
        self.assertEqual(verified_payload["plan_code"], "silver")

        # Device 2 activates -> 0 remaining slots
        a2 = self.client.post(
            "/api/v1/license/activate",
            headers=headers,
            json={"hwid": "SILVER-DEV-2", "device_name": "لپ‌تاپ خانه"},
        )
        self.assertEqual(a2.status_code, 200, a2.text)
        self.assertEqual(a2.json()["remaining_slots"], 0)

        # Device 3 hits 409 DEVICE_LIMIT_REACHED and returns the 2 active devices for self-service logout
        a3 = self.client.post(
            "/api/v1/license/activate",
            headers=headers,
            json={"hwid": "SILVER-DEV-3", "device_name": "لپ‌تاپ سوم"},
        )
        self.assertEqual(a3.status_code, 409)
        body3 = a3.json()
        self.assertEqual(body3["code"], "DEVICE_LIMIT_REACHED")
        self.assertEqual(len(body3["active_devices"]), 2)
        dev1_id = body3["active_devices"][0]["id"]

        # Self-service deactivate Device 1 -> Device 3 can now activate, and Device 1 heartbeat fails with 403
        d1 = self.client.post(f"/api/v1/devices/{dev1_id}/deactivate", headers=headers)
        self.assertEqual(d1.status_code, 200)
        self.assertEqual(d1.json()["switches_used_this_month"], 1)

        hb1 = self.client.post(
            "/api/v1/license/heartbeat",
            headers=headers,
            json={"hwid": "SILVER-DEV-1", "app_version": "v3.4.6"},
        )
        self.assertEqual(hb1.status_code, 403)
        self.assertEqual(hb1.json()["code"], "DEVICE_DEACTIVATED")

        a3_ok = self.client.post(
            "/api/v1/license/activate",
            headers=headers,
            json={"hwid": "SILVER-DEV-3", "device_name": "لپ‌تاپ سوم"},
        )
        self.assertEqual(a3_ok.status_code, 200)

        # Perform 4 more self-service switches (total 5/month), then verify 6th is rejected with 429
        for idx in range(4, 8):
            devs = self.client.get("/api/v1/devices", headers=headers).json()["devices"]
            deact = self.client.post(f"/api/v1/devices/{devs[0]['id']}/deactivate", headers=headers)
            self.assertEqual(deact.status_code, 200)
            act = self.client.post(
                "/api/v1/license/activate",
                headers=headers,
                json={"hwid": f"SILVER-DEV-{idx}", "device_name": f"Dev {idx}"},
            )
            self.assertEqual(act.status_code, 200)

        devs_final = self.client.get("/api/v1/devices", headers=headers).json()["devices"]
        sixth_switch = self.client.post(
            f"/api/v1/devices/{devs_final[0]['id']}/deactivate", headers=headers
        )
        self.assertEqual(sixth_switch.status_code, 429)
        self.assertEqual(sixth_switch.json()["code"], "DEVICE_SWITCH_LIMIT_REACHED")

    def test_07_expiry_warnings_grace_day_and_readonly_lifecycle(self):
        auth = self._auth_via_otp("09127776655", hwid="LIFE-HWID-1")
        acc_id = auth["account"]["id"]
        self._give_paid_subscription(acc_id, "silver", "monthly", 30)

        with self.app.state.session_factory() as sess:
            acc = sess.get(Account, acc_id)
            sub = (
                sess.query(Subscription)
                .filter(Subscription.account_id == acc_id, Subscription.status == "active")
                .one()
            )
            t0 = sub.starts_at

            # Day 10 -> 20 days left, no warning
            s_day10 = service.compute_subscription_state(sess, acc, self.settings, now=t0 + timedelta(days=10))
            self.assertEqual(s_day10["state"], "active")
            self.assertEqual(s_day10["days_remaining"], 20)
            self.assertEqual(s_day10["warning_level"], "none")
            self.assertFalse(s_day10["is_read_only"])

            # Day 24 -> 6 days left -> 7_days warning
            s_day24 = service.compute_subscription_state(sess, acc, self.settings, now=t0 + timedelta(days=24))
            self.assertEqual(s_day24["days_remaining"], 6)
            self.assertEqual(s_day24["warning_level"], "7_days")

            # Day 28 -> 2 days left -> 3_days warning
            s_day28 = service.compute_subscription_state(sess, acc, self.settings, now=t0 + timedelta(days=28))
            self.assertEqual(s_day28["days_remaining"], 2)
            self.assertEqual(s_day28["warning_level"], "3_days")

            # Day 30 + 6h -> Grace Day (same Silver features remain unlocked for 24h)
            s_grace = service.compute_subscription_state(
                sess, acc, self.settings, now=t0 + timedelta(days=30, hours=6)
            )
            self.assertEqual(s_grace["state"], "grace_day")
            self.assertEqual(s_grace["warning_level"], "grace_day")
            self.assertGreaterEqual(s_grace["grace_hours_remaining"], 17)
            self.assertFalse(s_grace["is_read_only"])
            self.assertTrue(s_grace["features"]["accounting"])
            self.assertTrue(s_grace["features"]["custom_branding"])

            # Day 31 + 1m -> Grace day ended -> Read-Only mode
            s_exp = service.compute_subscription_state(
                sess, acc, self.settings, now=t0 + timedelta(days=31, minutes=1)
            )
            self.assertEqual(s_exp["state"], "expired_readonly")
            self.assertEqual(s_exp["warning_level"], "expired")
            self.assertTrue(s_exp["is_read_only"])
            self.assertFalse(s_exp["features"]["athletes_management"])
            self.assertFalse(s_exp["features"]["accounting"])

    def test_08_heartbeat_reflects_live_upgrade(self):
        auth = self._auth_via_otp("09128889900", hwid="UPGRADE-DEV-1")
        acc_id = auth["account"]["id"]
        headers = {"Authorization": f"Bearer {auth['session_token']}"}
        self._give_paid_subscription(acc_id, "bronze", "monthly", 30)

        act = self.client.post(
            "/api/v1/license/activate",
            headers=headers,
            json={"hwid": "UPGRADE-DEV-1", "device_name": "PC 1"},
        )
        self.assertEqual(act.status_code, 200)
        self.assertEqual(act.json()["license"]["plan_code"], "bronze")

        # Upgrade server-side to Gold without re-login
        self._give_paid_subscription(acc_id, "gold", "annual", 365)
        hb = self.client.post(
            "/api/v1/license/heartbeat",
            headers=headers,
            json={"hwid": "UPGRADE-DEV-1", "app_version": "v3.4.6"},
        )
        self.assertEqual(hb.status_code, 200)
        decoded = Ed25519KeyManager.verify_license_token(hb.json()["license_token"], self.key_mgr.public_key_b64)
        self.assertEqual(decoded["plan_code"], "gold")
        self.assertTrue(decoded["features"]["sms_panel"])
        self.assertEqual(hb.json()["remaining_slots"], 2)

    def test_09_persian_otp_digits_and_boundary_inputs(self):
        self.client.post("/api/v1/auth/request-otp", json={"phone": "09124445566"})
        ascii_code = self.sms.sent[-1][1]
        persian_code = ascii_code.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))

        r_ok = self.client.post(
            "/api/v1/auth/verify-otp",
            json={"phone": "۰۹۱۲۴۴۴۵۵۶۶", "code": persian_code, "hwid": "PER-OTP-HWID-1"},
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        headers = {"Authorization": f"Bearer {r_ok.json()['session_token']}"}

        # Short/invalid HWID must return 400 INVALID_HWID
        r_bad_hw = self.client.post(
            "/api/v1/license/activate",
            headers=headers,
            json={"hwid": "123", "device_name": "Invalid"},
        )
        self.assertEqual(r_bad_hw.status_code, 400)
        self.assertEqual(r_bad_hw.json()["code"], "INVALID_HWID")

        # Unauthorized call without Bearer token returns 401
        r_unauth = self.client.get("/api/v1/account/me")
        self.assertEqual(r_unauth.status_code, 401)


if __name__ == "__main__":
    unittest.main()
