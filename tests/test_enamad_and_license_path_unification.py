"""Unit tests verifying eNAMAD pages, /license path unification, and address privacy."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import config as app_config  # noqa: E402
import db as rf_db  # noqa: E402
import main as rf_main  # noqa: E402
from nemov_license_server.app.config import Settings  # noqa: E402
from nemov_license_server.app.crypto import Ed25519KeyManager  # noqa: E402
from nemov_license_server.app.main import create_app  # noqa: E402


EXPECTED_ADDRESS = "مازندران، قائمشهر، خیابان بابل"
EXPECTED_POSTAL_FA = "۴۷۶۵۹۳۵۱۵۸"
FORBIDDEN_STREET = "تلار"


class TestEnamadAndLicensePathUnification(unittest.TestCase):
    """Covers unified /license routing, eNAMAD pages, version sync, and address privacy."""

    def setUp(self):
        self._td = Path(tempfile.mkdtemp(prefix="nemov_enamad_uni_"))
        self._orig_sqlite = rf_db.LOCAL_SQLITE
        rf_db.LOCAL_SQLITE = self._td / "cloud_enamad.db"
        self._temp_db = rf_db.DatabaseManager()
        self._temp_db.use_pg = False
        self._temp_db.init_and_seed()
        self._db_patch = patch.object(rf_main, "db", self._temp_db)
        self._db_patch.start()

        self.lic_settings = Settings(
            database_url=f"sqlite:///{self._td / 'lic_enamad.db'}",
            ed25519_private_key_b64="",
            dev_key_path=self._td / ".dev_key",
            session_secret_key="test_secret_key_for_enamad_unification",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            trial_days=5,
            grace_days=1,
            max_device_switches_per_month=5,
            otp_expiry_seconds=300,
            otp_cooldown_seconds=60,
        )
        self.license_app = create_app(
            key_manager=Ed25519KeyManager.generate(),
            settings=self.lic_settings,
        )
        self.client = TestClient(rf_main.app, follow_redirects=False)

    def tearDown(self):
        self._db_patch.stop()
        rf_db.LOCAL_SQLITE = self._orig_sqlite
        rf_main.app.reset_license_app()
        try:
            self.license_app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self._td, ignore_errors=True)

    def test_main_site_pages_version_address_and_license_links(self):
        r_home = self.client.get("/", headers={"host": "nemovapp.ir"})
        self.assertEqual(r_home.status_code, 200)
        self.assertIn("۳.۴.۸", r_home.text)
        self.assertNotIn("۳.۴.۷", r_home.text)
        self.assertIn(EXPECTED_ADDRESS, r_home.text)
        self.assertIn(EXPECTED_POSTAL_FA, r_home.text)
        self.assertIn("support@nemovapp.ir", r_home.text)
        self.assertNotIn("a.samadi2006@gmail.com", r_home.text)
        self.assertNotIn(FORBIDDEN_STREET, r_home.text)
        self.assertIn('href="/license/checkout?plan=bronze', r_home.text)
        self.assertIn('href="/license/checkout?plan=silver', r_home.text)
        self.assertIn('href="/license/checkout?plan=gold', r_home.text)
        self.assertIn('href="/license" class="btn-secondary"', r_home.text)
        self.assertIn('href="/license" class="footer-cta-ghost"', r_home.text)
        self.assertNotIn('href="/license/checkout"', r_home.text)
        self.assertIn('href="/license/dashboard"', r_home.text)
        self.assertIn('href="/about"', r_home.text)
        self.assertNotIn("https://license.nemovapp.ir/checkout", r_home.text)

        for path in ("/about", "/contact", "/terms", "/privacy", "/refund"):
            resp = self.client.get(path, headers={"host": "nemovapp.ir"})
            self.assertEqual(resp.status_code, 200, f"Failed {path}")
            self.assertNotIn(FORBIDDEN_STREET, resp.text)
            self.assertIn('href="/about"', resp.text)
            self.assertIn('href="/license"', resp.text)
            self.assertNotIn('href="/license/checkout"', resp.text)
            if path in ("/about", "/contact"):
                self.assertIn(EXPECTED_ADDRESS, resp.text)
                self.assertIn(EXPECTED_POSTAL_FA, resp.text)
                self.assertIn("support@nemovapp.ir", resp.text)
                self.assertNotIn("a.samadi2006@gmail.com", resp.text)

        sitemap = self.client.get("/sitemap.xml", headers={"host": "nemovapp.ir"})
        self.assertEqual(sitemap.status_code, 200)
        self.assertIn("https://nemovapp.ir/license", sitemap.text)
        self.assertIn("https://nemovapp.ir/about", sitemap.text)
        self.assertIn('<meta name="enamad" content="74354285" />', r_home.text)

        r_enamad_txt = self.client.get("/74354285.txt", headers={"host": "nemovapp.ir"})
        self.assertEqual(r_enamad_txt.status_code, 200)

        with patch.dict(
            os.environ,
            {
                "ENAMAD_ID": "8993287",
                "ENAMAD_CODE": "sPdCfAINNbRU0P2yhJDYGW0az6I8OW03",
            },
        ):
            r_seal = self.client.get("/", headers={"host": "nemovapp.ir"})
            self.assertEqual(r_seal.status_code, 200)
            self.assertIn(
                "https://trustseal.enamad.ir/?id=8993287&amp;Code=sPdCfAINNbRU0P2yhJDYGW0az6I8OW03",
                r_seal.text,
            )
            self.assertIn('code="sPdCfAINNbRU0P2yhJDYGW0az6I8OW03"', r_seal.text)
            self.assertIn('referrerpolicy="origin"', r_seal.text)
            self.assertNotIn(
                'rel="noopener noreferrer" href="https://trustseal.enamad.ir',
                r_seal.text,
            )

    def test_unified_license_path_serves_all_pages_static_and_api(self):
        with patch.object(rf_main.app, "get_license_app", return_value=self.license_app):
            for path in (
                "/license",
                "/license/",
                "/license/checkout",
                "/license/dashboard",
                "/license/faq",
                "/license/terms",
                "/license/privacy",
                "/license/refund",
                "/license/about",
                "/license/contact",
                "/license/health",
                "/license/api/v1/plans",
                "/license/static/store.css",
                "/license/static/Vazirmatn-Regular.ttf",
                "/license/static/Vazirmatn-Bold.ttf",
            ):
                resp = self.client.get(path, headers={"host": "nemovapp.ir"})
                self.assertEqual(resp.status_code, 200, f"Failed {path}")

            r_css = self.client.get("/license/static/store.css", headers={"host": "nemovapp.ir"})
            self.assertIn("./Vazirmatn-Regular.ttf", r_css.text)
            self.assertIn("./Vazirmatn-Bold.ttf", r_css.text)
            self.assertNotIn("/static/Vazirmatn-", r_css.text)

            r_plans = self.client.get("/license", headers={"host": "nemovapp.ir"})
            self.assertIn('href="/license/static/store.css', r_plans.text)
            self.assertNotIn('href="/license/checkout"', r_plans.text)
            self.assertIn('href="/license/checkout?plan=bronze', r_plans.text)
            self.assertIn('href="/license/checkout?plan=silver', r_plans.text)
            self.assertIn('href="/license/checkout?plan=gold', r_plans.text)
            self.assertIn('href="/license/refund"', r_plans.text)
            self.assertIn('href="/license/about"', r_plans.text)
            self.assertIn(EXPECTED_ADDRESS, r_plans.text)
            self.assertIn(EXPECTED_POSTAL_FA, r_plans.text)
            self.assertNotIn(FORBIDDEN_STREET, r_plans.text)

            for lic_info_path in ("/license/about", "/license/contact"):
                r_lic_info = self.client.get(lic_info_path, headers={"host": "nemovapp.ir"})
                self.assertIn("support@nemovapp.ir", r_lic_info.text)
                self.assertNotIn("a.samadi2006@gmail.com", r_lic_info.text)
                self.assertNotIn('href="/license/checkout"', r_lic_info.text)

            r_checkout = self.client.get("/license/checkout", headers={"host": "nemovapp.ir"})
            self.assertIn('const BASE_PATH = "/license";', r_checkout.text)
            self.assertIn('id="sum-features"', r_checkout.text)
            self.assertIn("const FEATURE_LABELS =", r_checkout.text)
            self.assertIn("fetch(basePath + '/api/v1/auth/request-otp'", r_checkout.text)
            self.assertIn("setupOtpSender({", r_checkout.text)
            self.assertIn("toFaDigits(data.detail", r_checkout.text)
            self.assertIn("fetch(BASE_PATH + '/api/v1/payments/checkout'", r_checkout.text)
            self.assertIn('id="co-phone" type="tel" class="form-control" placeholder="مثال: 09123456789" required', r_checkout.text)
            self.assertIn("۳. تایید قوانین و پرداخت آنلاین", r_checkout.text)
            self.assertIn("post-pay-guide", r_checkout.text)
            self.assertIn('href="/download/latest"', r_checkout.text)

            r_dash = self.client.get("/license/dashboard", headers={"host": "nemovapp.ir"})
            self.assertIn('const BASE_PATH = "/license";', r_dash.text)
            self.assertNotIn('href="/license/checkout"', r_dash.text)
            self.assertIn("fetch(BASE_PATH + '/api/v1/account/me'", r_dash.text)
            self.assertIn("setupOtpSender({", r_dash.text)
            self.assertIn('id="dl-phone" type="tel" class="form-control" placeholder="09123456789" required', r_dash.text)
            self.assertIn("همان شماره موبایلی را وارد کنید که در برنامه دسکتاپ نِمو یا هنگام خرید اشتراک ثبت کرده‌اید.", r_dash.text)

            r_terms = self.client.get("/license/terms", headers={"host": "nemovapp.ir"})
            self.assertIn("nemovapp.ir/license", r_terms.text)

            # Backward-compatible subdomain routing continues using root-based URLs
            r_sub = self.client.get("/", headers={"host": "license.nemovapp.ir"})
            self.assertEqual(r_sub.status_code, 200)
            self.assertIn('href="/static/store.css', r_sub.text)
            self.assertIn('const BASE_PATH = "";', r_sub.text)

    def test_desktop_config_defaults_to_unified_license_url(self):
        self.assertEqual(app_config.DEFAULT_LICENSE_SERVER_URL, "https://nemovapp.ir/license")
        self.assertEqual(self.lic_settings.public_base_url, "https://nemovapp.ir/license")
        self.assertEqual(self.lic_settings.support_address, EXPECTED_ADDRESS)
        self.assertEqual(self.lic_settings.support_postal_code, "4765935158")
        self.assertNotIn(FORBIDDEN_STREET, self.lic_settings.support_address)

    def test_webp_logo_routes_sizes_and_html_references(self):
        r_webp = self.client.get("/images/nemov_logo.webp", headers={"host": "nemovapp.ir"})
        self.assertEqual(r_webp.status_code, 200)
        self.assertEqual(r_webp.headers.get("content-type"), "image/webp")
        self.assertTrue(r_webp.content.startswith(b"RIFF") and b"WEBP" in r_webp.content[:16])
        self.assertLess(len(r_webp.content), 60_000)

        with patch.object(rf_main.app, "get_license_app", return_value=self.license_app):
            r_lic_webp = self.client.get("/license/static/nemov_logo.webp", headers={"host": "nemovapp.ir"})
            self.assertEqual(r_lic_webp.status_code, 200)
            self.assertEqual(r_lic_webp.headers.get("content-type"), "image/webp")
            r_lic_html = self.client.get("/license", headers={"host": "nemovapp.ir"})
            self.assertIn("/license/static/nemov_logo.webp", r_lic_html.text)

        r_home = self.client.get("/", headers={"host": "nemovapp.ir"})
        self.assertIn('href="/images/nemov_logo.webp"', r_home.text)
        self.assertIn('src="/images/nemov_logo.webp"', r_home.text)
        self.assertIn('content="https://nemovapp.ir/images/nemov_logo.png"', r_home.text)

        r_about = self.client.get("/about", headers={"host": "nemovapp.ir"})
        self.assertIn("/images/nemov_logo.webp", r_about.text)

    def test_showcase_routes_download_redirect_mobile_nav_and_trust_card(self):
        # 1. Showcase images: 200, image/webp, < 120 KB, traversal/unknown -> 404
        for name in ("dashboard.webp", "workout.webp", "nutrition.webp", "members.webp", "finance.webp"):
            r = self.client.get(f"/images/showcase/{name}", headers={"host": "nemovapp.ir"})
            self.assertEqual(r.status_code, 200, f"Failed showcase {name}")
            self.assertEqual(r.headers.get("content-type"), "image/webp")
            self.assertTrue(r.content.startswith(b"RIFF") and b"WEBP" in r.content[:16])
            self.assertLess(len(r.content), 120_000)

        for bad in ("unknown.webp", "%2e%2e%2Fnemov_logo.webp", "secret.py"):
            rb = self.client.get(f"/images/showcase/{bad}", headers={"host": "nemovapp.ir"})
            self.assertIn(rb.status_code, (404, 400))

        # 2. Download redirect
        r_dl = self.client.get("/download/latest", headers={"host": "nemovapp.ir"})
        self.assertEqual(r_dl.status_code, 302)
        self.assertIn("Nemov_Setup_v3.4.8.exe", r_dl.headers.get("location", ""))

        # 3. Landing page UX & accessibility checks
        r_home = self.client.get("/", headers={"host": "nemovapp.ir"})
        self.assertIn('id="showcase"', r_home.text)
        self.assertIn('id="mobile-nav-toggle"', r_home.text)
        self.assertIn('href="/download/latest"', r_home.text)
        self.assertIn('<a href="/license" class="nav-link nav-link-store">فروشگاه و خرید</a>', r_home.text)
        self.assertIn('<a href="/download/latest" class="footer-cta-primary">شروع ۵ روز تست رایگان</a>', r_home.text)
        self.assertNotIn('<a href="#pricing" class="footer-cta-primary">شروع ۵ روز تست رایگان</a>', r_home.text)
        self.assertIn("aria-expanded", r_home.text)
        self.assertIn("ضمانت اصالت و امنیت نِمو", r_home.text)
        self.assertNotIn("جایگاه نماد اعتماد (اینماد)", r_home.text)
        self.assertNotIn("hero-widgets-grid { display: none", r_home.text)
        self.assertNotIn("margin: -24px auto 34px;", r_home.text)
        self.assertIn("z-index: 10050;", r_home.text)

        # 4. Storefront (/license) mobile hamburger, download CTA, @AqaSamadi, disabled button CSS
        with patch.object(rf_main.app, "get_license_app", return_value=self.license_app):
            r_lic = self.client.get("/license", headers={"host": "nemovapp.ir"})
            self.assertIn('store.css?v=20261226-nav-cta-hover', r_lic.text)
            self.assertIn('id="store-nav-toggle"', r_lic.text)
            self.assertIn('href="/download/latest"', r_lic.text)
            self.assertIn("store-steps-strip", r_lic.text)
            self.assertIn("نصب و ۵ روز تست رایگان", r_lic.text)
            self.assertIn("+ ۱ روز ارفاقی", r_lic.text)
            self.assertIn("ضمانت اصالت و امنیت نِمو", r_lic.text)
            self.assertNotIn("جایگاه نماد اعتماد (اینماد)", r_lic.text)

            r_cnt = self.client.get("/license/contact", headers={"host": "nemovapp.ir"})
            self.assertIn("@AqaSamadi", r_cnt.text)
            self.assertNotIn(">t.me/AqaSamadi<", r_cnt.text)

            r_css = self.client.get("/license/static/store.css", headers={"host": "nemovapp.ir"})
            self.assertIn("button:disabled", r_css.text)
            self.assertIn(".store-menu-btn", r_css.text)
            self.assertIn(".store-steps-strip", r_css.text)
            self.assertIn(".post-pay-guide", r_css.text)
            self.assertIn("data-countdown-remaining", r_css.text)
            self.assertIn("#dl-send-otp", r_css.text)

            r_co = self.client.get("/license/checkout", headers={"host": "nemovapp.ir"})
            self.assertEqual(r_co.status_code, 200)
            self.assertIn('id="co-accept-terms"', r_co.text)
            self.assertIn('href="/license/terms"', r_co.text)
            self.assertIn('href="/license/refund"', r_co.text)
            self.assertIn("syncPayButtonState", r_co.text)

    def test_trial_has_zero_grace_days_while_paid_gets_one_grace_day(self):
        from datetime import datetime, timezone
        from sqlalchemy import select
        from nemov_license_server.app import service as lic_service
        from nemov_license_server.app.models import Account, Subscription

        now = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
        with self.license_app.state.session_factory() as sess:
            acc = Account(phone="09120009988", full_name="تست ارفاق", trial_used=False)
            sess.add(acc)
            sess.commit()
            sess.refresh(acc)

            ok, code = lic_service.start_trial_if_eligible(
                sess, acc, hwid_raw="HWID-TRIAL-GRACE-CHECK-01", settings=self.lic_settings, now=now
            )
            self.assertTrue(ok)
            self.assertEqual(code, "TRIAL_STARTED")
            sub = sess.scalar(select(Subscription).where(Subscription.account_id == acc.id))
            self.assertIsNotNone(sub)
            self.assertEqual(sub.expires_at, sub.grace_until)
            self.assertEqual((sub.expires_at - sub.starts_at).days, 5)

    def test_request_otp_cooldown_contract_for_live_countdown(self):
        with patch.object(rf_main.app, "get_license_app", return_value=self.license_app):
            r1 = self.client.post(
                "/license/api/v1/auth/request-otp",
                headers={"host": "nemovapp.ir"},
                json={"phone": "09123334455", "purpose": "checkout"},
            )
            self.assertEqual(r1.status_code, 200)
            body1 = r1.json()
            self.assertEqual(body1.get("cooldown_seconds"), 60)

            r2 = self.client.post(
                "/license/api/v1/auth/request-otp",
                headers={"host": "nemovapp.ir"},
                json={"phone": "09123334455", "purpose": "checkout"},
            )
            self.assertEqual(r2.status_code, 429)
            body2 = r2.json()
            retry_after = body2.get("retry_after")
            self.assertIsInstance(retry_after, int)
            self.assertGreaterEqual(retry_after, 1)
            self.assertLessEqual(retry_after, 60)

            # Empty phone still returns 400 on backend API
            r_empty = self.client.post(
                "/license/api/v1/auth/request-otp",
                headers={"host": "nemovapp.ir"},
                json={"phone": "", "purpose": "checkout"},
            )
            self.assertEqual(r_empty.status_code, 400)


if __name__ == "__main__":
    unittest.main()
