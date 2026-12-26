"""Unit & regression tests for Nemov logo-aligned website theme and scroll-linked ambient gradient."""

from pathlib import Path
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from nemov_license_server.app.config import Settings
from nemov_license_server.app.crypto import Ed25519KeyManager
from nemov_license_server.app.main import create_app

ROOT_DIR = Path(__file__).resolve().parent.parent
LANDING_HTML = ROOT_DIR / "nemov_cloud_server" / "runflare_app" / "templates" / "landing.html"
STORE_CSS = ROOT_DIR / "nemov_license_server" / "app" / "static" / "store.css"
WEB_RENDERER = ROOT_DIR / "nemov_license_server" / "app" / "web_renderer.py"


class _DummySms:
    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        return True, "ok"


class _DummyZibal:
    def request_payment(self, *args, **kwargs):
        return True, "ZBL-1", "https://gateway.zibal.ir/start/ZBL-1", ""

    def verify_payment(self, *args, **kwargs):
        return {"ok": True, "code": 100, "ref_id": "123", "message": "ok"}


class TestWebsiteLogoThemeAndScrollGradient(unittest.TestCase):
    """Validates logo-aligned colors, scroll-linked dual-orb gradient, mobile rules, and SSR routes."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_logo_theme_"))
        self.settings = Settings(
            database_url=f"sqlite:///{self.tmp_dir / 'lic.db'}",
            ed25519_private_key_b64="",
            dev_key_path=self.tmp_dir / ".dev_key",
            session_secret_key="test_secret_logo_theme",
            sms_api_key="",
            sms_otp_template_id=585804,
            otp_dev_echo=True,
            zibal_sandbox=True,
        )
        self.app = create_app(
            key_manager=Ed25519KeyManager.generate(),
            sms_sender=_DummySms(),
            payment_gateway=_DummyZibal(),
            settings=self.settings,
        )
        self.client = TestClient(self.app)

    def tearDown(self):
        try:
            self.app.state.engine.dispose()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_landing_html_has_logo_palette_hybrid_styles_and_scroll_orbs(self):
        html = LANDING_HTML.read_text(encoding="utf-8")
        # Meta colors aligned with logo
        self.assertIn('<meta name="theme-color" content="#040A10">', html)
        self.assertIn('<meta name="msapplication-TileColor" content="#10B981">', html)
        # Dual-orb DOM + GPU scroll-linked CSS
        self.assertIn('class="nemov-ambient-bg"', html)
        self.assertIn('class="nemov-ambient-orb orb-emerald"', html)
        self.assertIn('class="nemov-ambient-orb orb-ruby"', html)
        self.assertIn("--scroll-p", html)
        self.assertIn("translate3d(", html)
        self.assertIn("height: 100lvh;", html)
        self.assertIn("@media (max-width: 768px)", html)
        self.assertIn("prefers-reduced-motion: reduce", html)
        self.assertIn("{ passive: true }", html)
        self.assertIn("requestAnimationFrame(updateAmbientScroll)", html)
        # Hybrid rules: Ruby download buttons + Style 2 pricing/contact/footer
        self.assertIn('a[href="/download/latest"].btn-primary', html)
        self.assertIn("a.footer-cta-primary", html)
        self.assertIn("#E4333C", html)
        self.assertIn("#19E99C", html)
        self.assertIn(".billing-btn.active", html)
        self.assertIn(".plan-ribbon.ribbon-silver", html)
        self.assertIn(".developer-avatar-box", html)
        self.assertNotIn("#19E99C, #B91C1C", html)
        self.assertIn("border-color: #E4333C;", html)
        self.assertIn(".cta-silver {\n            background: linear-gradient(135deg, #E4333C 0%, #C81E27 55%, #882129 100%);", html)
        self.assertIn("padding-bottom: 0.22em;", html)
        self.assertIn("background-clip: text;", html)
        self.assertIn("void wrap.offsetHeight;", html)  # FAQ animation preserved

    def test_02_store_css_matches_landing_pricing_and_scroll_orbs(self):
        css = STORE_CSS.read_text(encoding="utf-8")
        for token in (
            "--bg: #040a10;",
            "--crimson: #10b981;",
            "--ruby: #e4333c;",
            "--emerald-glow: #19e99c;",
            "--scroll-p: 0;",
            ".nemov-ambient-bg",
            ".nemov-ambient-orb.orb-emerald",
            ".nemov-ambient-orb.orb-ruby",
            "height: 100lvh;",
            "translate3d(",
            "a[href=\"/download/latest\"].btn-secondary",
            "background: linear-gradient(135deg, var(--ruby) 0%, var(--ruby-dark) 100%);",
            "background: linear-gradient(135deg, var(--ruby), var(--ruby-dark));",
            "border-color: rgba(228, 51, 60, 0.58);",
            ".plan-card.plan-silver:hover",
            "border-color: #e4333c;",
            ".plan-card.plan-silver .btn-primary",
            "@media (max-width: 768px)",
            "@media (prefers-reduced-motion: reduce)",
        ):
            self.assertIn(token, css, f"Missing expected CSS token: {token}")
        # Preserve existing table centering & FAQ grid transition contracts
        self.assertIn(".section-block {\n  margin: 42px auto;\n}", css)
        self.assertIn("grid-template-rows: 0fr;", css)
        self.assertIn("grid-template-rows: 1fr;", css)

    def test_03_all_license_store_routes_render_ambient_orbs_and_emerald_links(self):
        routes = ["/", "/checkout?plan=silver&period=annual", "/dashboard", "/faq", "/terms", "/about", "/contact"]
        for route in routes:
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, f"Route failed: {route}")
            body = res.text
            self.assertIn("store.css?v=20261226-nav-cta-hover", body)
            self.assertIn('class="nemov-ambient-bg"', body)
            self.assertIn('class="nemov-ambient-orb orb-emerald"', body)
            self.assertIn('class="nemov-ambient-orb orb-ruby"', body)
            self.assertIn("window.addEventListener('scroll', onScroll, { passive: true });", body)
            self.assertIn("prefers-reduced-motion: reduce", body)

        # Verify readable emerald legal/contact links (no soft-pink #fca5a5 on normal links)
        checkout_html = self.client.get("/checkout?plan=silver&period=annual").text
        self.assertIn("accent-color:#10B981;", checkout_html)
        self.assertIn('style="color:#6EE7B7;text-decoration:underline;">قوانین و مقررات استفاده', checkout_html)
        self.assertIn('style="color:#6EE7B7;text-decoration:underline;">سیاست بازگشت وجه', checkout_html)

        about_html = self.client.get("/about").text
        contact_html = self.client.get("/contact").text
        self.assertIn('style="color:#6EE7B7;" dir="ltr">support@nemovapp.ir', about_html)
        self.assertIn('style="color:#6EE7B7;" dir="ltr">@AqaSamadi', contact_html)

        # Verify failed payment result still uses error red (#fca5a5)
        wr_src = WEB_RENDERER.read_text(encoding="utf-8")
        self.assertIn('<h1 style="font-size:1.45rem;color:#fca5a5;margin-bottom:10px;">تراکنش تکمیل نشد</h1>', wr_src)

    def test_04_nav_cta_hover_and_mobile_preserve_emerald_gradient(self):
        css = STORE_CSS.read_text(encoding="utf-8")
        # Desktop hover specificity must beat .nav-link:hover so button never turns dark/black
        self.assertIn(".nav-link.nav-cta:hover", css)
        self.assertIn(
            "background: linear-gradient(135deg, #34f5ad 0%, #10b981 55%, #059669 100%);",
            css,
        )
        # Mobile specificity must beat .nav-links .nav-link
        self.assertIn(".nav-links .nav-link.nav-cta", css)
        self.assertIn(".nav-links .nav-link.nav-cta:hover", css)
        self.assertIn("store.css?v=20261226-nav-cta-hover", WEB_RENDERER.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
