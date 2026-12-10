"""Unit & regression tests for table centering and smooth FAQ animations on license.nemovapp.ir and nemovapp.ir."""

import importlib
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest

from fastapi.testclient import TestClient

from nemov_license_server.app.config import Settings
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.main import create_app


ROOT_DIR = Path(__file__).resolve().parent.parent
STORE_CSS_PATH = ROOT_DIR / "nemov_license_server" / "app" / "static" / "store.css"
LANDING_HTML_PATH = ROOT_DIR / "nemov_cloud_server" / "runflare_app" / "templates" / "landing.html"
RUNFLARE_DIR = str(ROOT_DIR / "nemov_cloud_server" / "runflare_app")


class _DummySms:
    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        return True, "ok"


class _DummyZarinpal:
    def request_payment(self, *args, **kwargs):
        return True, "AUTH", "https://sandbox.zarinpal.com/pg/StartPay/AUTH", ""

    def verify_payment(self, *args, **kwargs):
        return {"ok": True, "code": 100, "ref_id": "123456", "message": "ok"}


class WebFaqAnimationAndTableCenterTest(unittest.TestCase):
    """Verifies CSS, HTML, JS, and SSR routes for table centering and smooth FAQ accordions."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_web_ui_"))
        self.db_path = self.tmp_dir / "lic.db"
        self.key_mgr = Ed25519KeyManager.generate()
        self.settings = Settings(
            database_url=f"sqlite:///{self.db_path}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="test_secret_web_ui",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            zarinpal_sandbox=True,
        )
        self.lic_app = create_app(
            key_manager=self.key_mgr,
            sms_sender=_DummySms(),
            zarinpal_gateway=_DummyZarinpal(),
            settings=self.settings,
        )
        self.lic_client = TestClient(self.lic_app)

    def tearDown(self):
        try:
            self.lic_app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_store_css_fixes_section_block_margin_and_centers_table_wrap(self):
        css = STORE_CSS_PATH.read_text(encoding="utf-8")
        # Ensure shorthand `margin: 42px 0;` is NOT wiping `.container { margin: 0 auto; }`
        section_match = re.search(r"\.section-block\s*\{([^}]*)\}", css, re.DOTALL)
        self.assertIsNotNone(section_match)
        block_body = section_match.group(1)
        self.assertNotRegex(block_body, r"\bmargin\s*:\s*42px\s+0\s*;")
        self.assertIn("margin: 42px auto;", block_body)

        table_wrap_match = re.search(r"\.table-wrap\s*\{([^}]*)\}", css, re.DOTALL)
        self.assertIsNotNone(table_wrap_match)
        self.assertIn("margin: 0 auto;", table_wrap_match.group(1))

    def test_02_store_css_uses_smooth_grid_faq_animation_not_abrupt_display_toggle(self):
        css = STORE_CSS_PATH.read_text(encoding="utf-8")
        self.assertIn("grid-template-rows: 0fr;", css)
        self.assertIn("grid-template-rows: 1fr;", css)
        self.assertIn(".faq-plus", css)
        self.assertIn("transform: rotate(45deg);", css)
        self.assertIn(".faq-a-inner", css)
        self.assertIn(".faq-a-content", css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        # Ensure legacy abrupt `.faq-item.open .faq-a { display: block; }` is gone
        open_faq_match = re.search(r"\.faq-item\.open\s+\.faq-a\s*\{([^}]*)\}", css, re.DOTALL)
        self.assertIsNotNone(open_faq_match)
        self.assertNotIn("display: block", open_faq_match.group(1))

    def test_03_license_storefront_and_faq_routes_render_accessible_animated_faq_and_table(self):
        for route in ("/", "/faq"):
            res = self.lic_client.get(route)
            self.assertEqual(res.status_code, 200)
            body = res.text
            self.assertEqual(body.count('class="faq-item"'), 6)
            self.assertEqual(body.count('aria-expanded="false"'), 6)
            self.assertEqual(body.count('class="faq-plus"'), 6)
            self.assertEqual(body.count('class="faq-a-inner"'), 6)
            self.assertEqual(body.count('class="faq-a-content"'), 6)
            self.assertIn("aria-expanded", body)
            self.assertNotIn("/admin", body)

        home = self.lic_client.get("/").text
        self.assertIn('<section class="container section-block">', home)
        self.assertIn('<div class="table-wrap">', home)
        self.assertIn('<table class="compare-table">', home)

    def test_04_landing_page_has_smooth_faq_animator_centered_svg_chevron_and_reduced_motion(self):
        added = False
        if RUNFLARE_DIR not in sys.path:
            sys.path.insert(0, RUNFLARE_DIR)
            added = True
        os.environ["NEMOV_LOCAL_SQLITE"] = str(self.tmp_dir / "cloud_faq.db")
        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)
        try:
            rf_main = importlib.import_module("main")
            rf_main.db.safe_init_and_seed()
            client = TestClient(rf_main.app, follow_redirects=False)
            res = client.get("/", headers={"host": "nemovapp.ir"})
            self.assertEqual(res.status_code, 200)
            html_body = res.text

            self.assertEqual(html_body.count('class="faq-item"'), 6)
            self.assertEqual(html_body.count('class="faq-answer-wrap"'), 6)
            self.assertEqual(html_body.count('class="faq-chevron"'), 6)
            self.assertIn('<polyline points="6 9 12 15 18 9">', html_body)
            self.assertIn("wrap.animate(", html_body)
            self.assertIn("cubic-bezier(0.22, 1, 0.36, 1)", html_body)
            self.assertIn("prefers-reduced-motion: reduce", html_body)
            self.assertNotIn("/admin", html_body)
            self.assertNotIn("/login", html_body)
            self.assertNotIn("حضور و غیاب", html_body)
        finally:
            os.environ.pop("NEMOV_LOCAL_SQLITE", None)
            for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
                sys.modules.pop(mod_name, None)
            if added and RUNFLARE_DIR in sys.path:
                sys.path.remove(RUNFLARE_DIR)

    def test_05_dead_gmail_credentials_completely_removed_and_smtp_disabled_by_default(self):
        import config
        from nemov.services.email_service import EmailService

        self.assertEqual(config.SUPPORT_EMAIL_ADDRESS, "")
        self.assertEqual(config.SUPPORT_EMAIL_DISPLAY_ADDRESS, "")
        self.assertEqual(config.SUPPORT_EMAIL_APP_PASSWORD, "")
        self.assertEqual(config.SMTP_SERVER, "")

        with self.assertRaises(RuntimeError):
            EmailService._create_smtp_connection()

        for rel_path in (
            "config.py",
            "nemov/services/email_service.py",
            "nemov/views/backup_view.py",
            "nemov/views/components/email_spam_guide_dialog.py",
            "nemov_license_server/app/config.py",
            "nemov_cloud_server/runflare_app/templates_renderer.py",
            "nemov_cloud_server/runflare_app/templates/landing.html",
        ):
            content = (ROOT_DIR / rel_path).read_text(encoding="utf-8")
            self.assertNotIn("gymassistantapp.support@gmail.com", content, f"Dead Gmail found in {rel_path}")
            self.assertNotIn("bfiwutjzroelfpow", content, f"Dead App Password found in {rel_path}")
            self.assertNotIn("support@nemovapp.ir", content, f"Old support@nemovapp.ir found in {rel_path}")

    def test_06_license_site_uses_direct_email_copy_phone_and_clean_option_b_footer(self):
        home_html = self.lic_client.get("/").text
        contact_html = self.lic_client.get("/contact").text

        self.assertNotIn("support@nemovapp.ir", home_html)
        self.assertNotIn("support@nemovapp.ir", contact_html)
        self.assertNotIn("محل فعالیت", contact_html)
        self.assertNotIn("نشانی دفتر و باشگاه مرجع", contact_html)
        self.assertNotIn("خیابان کوچکسرا", contact_html)
        self.assertNotIn("شقایق ۳", contact_html)
        self.assertIn("مهندس ابوالفضل صمدی کوچکسرائی", contact_html)
        self.assertIn("a.samadi2006@gmail.com", contact_html)
        self.assertIn('data-copy-phone="+989336427711"', contact_html)
        self.assertIn("<span>+98</span><span>933</span><span>642</span><span>7711</span>", contact_html)
        self.assertIn("✓ کپی شد!", contact_html)
        self.assertIn("t.me/AqaSamadi", contact_html)
        self.assertIn("۹ تا ۲۱", contact_html)

        footer_match = re.search(r'<footer class="site-footer">(.*?)</footer>', home_html, re.DOTALL)
        self.assertIsNotNone(footer_match)
        footer_html = footer_match.group(1)
        self.assertIn("footer-pre-cta", footer_html)
        self.assertIn("footer-trust-card", footer_html)
        self.assertNotIn("09336427711", footer_html)
        self.assertNotIn("۰۹۳۳۶۴۲۷۷۱۱", footer_html)
        self.assertNotIn("a.samadi2006@gmail.com", footer_html)
        self.assertNotIn("@AqaSamadi", footer_html)

    def test_07_landing_site_uses_direct_email_copy_phone_on_dev_card_and_clean_option_b_footer(self):
        added = False
        if RUNFLARE_DIR not in sys.path:
            sys.path.insert(0, RUNFLARE_DIR)
            added = True
        os.environ["NEMOV_LOCAL_SQLITE"] = str(self.tmp_dir / "cloud_footer_b.db")
        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)
        try:
            rf_main = importlib.import_module("main")
            rf_main.db.safe_init_and_seed()
            client = TestClient(rf_main.app, follow_redirects=False)

            landing_html = client.get("/", headers={"host": "nemovapp.ir"}).text
            contact_html = client.get("/contact", headers={"host": "nemovapp.ir"}).text

            self.assertNotIn("support@nemovapp.ir", landing_html)
            self.assertNotIn("support@nemovapp.ir", contact_html)
            self.assertNotIn("محل فعالیت", contact_html)
            self.assertNotIn("نشانی دفتر و باشگاه مرجع", contact_html)
            self.assertNotIn("خیابان کوچکسرا", contact_html)
            self.assertNotIn("شقایق ۳", contact_html)
            self.assertIn("مهندس ابوالفضل صمدی کوچکسرائی", contact_html)
            self.assertIn("a.samadi2006@gmail.com", landing_html)
            self.assertIn("a.samadi2006@gmail.com", contact_html)
            self.assertIn('data-copy-phone="+989336427711"', landing_html)
            self.assertIn("<span>+98</span><span>933</span><span>642</span><span>7711</span>", landing_html)
            self.assertIn('data-copy-phone="+989336427711"', contact_html)
            self.assertIn("<span>+98</span><span>933</span><span>642</span><span>7711</span>", contact_html)
            self.assertIn("setSelectionRange", landing_html)
            self.assertIn("setSelectionRange", contact_html)
            self.assertIn("@AqaSamadi", contact_html)
            self.assertIn("۹ الی ۲۱", contact_html)

            # Verify phone normalization helper across Persian/Arabic digits and prefixes
            tr_mod = sys.modules["templates_renderer"]
            self.assertEqual(tr_mod.format_support_phone_intl("09336427711"), (("+98", "933", "642", "7711"), "+989336427711"))
            self.assertEqual(tr_mod.format_support_phone_intl("۰۹۳۳۶۴۲۷۷۱۱"), (("+98", "933", "642", "7711"), "+989336427711"))
            self.assertEqual(tr_mod.format_support_phone_intl("00989336427711"), (("+98", "933", "642", "7711"), "+989336427711"))
            self.assertEqual(tr_mod.format_support_phone_intl("+98 933 642 7711"), (("+98", "933", "642", "7711"), "+989336427711"))

            footer_match = re.search(r'<footer class="footer"[^>]*>(.*?)</footer>', landing_html, re.DOTALL)
            self.assertIsNotNone(footer_match)
            footer_html = footer_match.group(1)
            self.assertIn("footer-pre-cta", footer_html)
            self.assertIn("footer-trust-card", footer_html)
            self.assertIn("enamad-seal-placeholder", footer_html)
            self.assertNotIn("09336427711", footer_html)
            self.assertNotIn("۰۹۳۳۶۴۲۷۷۱۱", footer_html)
            self.assertNotIn("a.samadi2006@gmail.com", footer_html)
            self.assertNotIn("@AqaSamadi", footer_html)
        finally:
            os.environ.pop("NEMOV_LOCAL_SQLITE", None)
            for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
                sys.modules.pop(mod_name, None)
            if added and RUNFLARE_DIR in sys.path:
                sys.path.remove(RUNFLARE_DIR)


if __name__ == "__main__":
    unittest.main()
