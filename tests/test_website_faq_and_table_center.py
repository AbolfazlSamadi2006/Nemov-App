import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestWebsiteFaqAndTableCenter(unittest.TestCase):
    def test_01_store_css_table_centered_and_faq_grid_smooth_transition(self):
        css_path = PROJECT_ROOT / "nemov_license_server" / "app" / "static" / "store.css"
        css = css_path.read_text(encoding="utf-8")

        self.assertIn(".section-block {\n  margin: 42px auto;\n}", css)
        self.assertIn("grid-template-rows: 0fr;", css)
        self.assertIn("grid-template-rows: 1fr;", css)
        self.assertIn("transition: grid-template-rows 0.42s cubic-bezier(0.4, 0, 0.2, 1), opacity 0.34s ease;", css)
        self.assertIn("transition: transform 0.42s cubic-bezier(0.4, 0, 0.2, 1);", css)

    def test_02_web_renderer_links_cache_busted_store_css(self):
        renderer_path = PROJECT_ROOT / "nemov_license_server" / "app" / "web_renderer.py"
        src = renderer_path.read_text(encoding="utf-8")
        self.assertIn('/static/store.css?v=20261226-nav-cta-hover', src)

    def test_03_landing_html_faq_open_starts_from_zero_with_forced_reflow(self):
        landing_path = PROJECT_ROOT / "nemov_cloud_server" / "runflare_app" / "templates" / "landing.html"
        html_src = landing_path.read_text(encoding="utf-8")

        self.assertIn("var startOpacity = isClosing ? currentOpacity : 0;", html_src)
        self.assertIn("wrap.style.height = startH + 'px';", html_src)
        self.assertIn("void wrap.offsetHeight;", html_src)
        self.assertIn("duration: 400, easing: 'cubic-bezier(0.4, 0, 0.2, 1)'", html_src)


if __name__ == "__main__":
    unittest.main()
