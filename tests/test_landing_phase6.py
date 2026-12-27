"""Phase 6 unit & integration tests for conversion-focused nemovapp.ir landing page, legal routes & eNAMAD."""

import importlib
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = str(ROOT_DIR / "nemov_cloud_server" / "runflare_app")


class LandingPhase6Test(unittest.TestCase):
    """Verifies main site landing conversion design, 12 prices, FAQ, legal pages, eNAMAD & confidentiality."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="nemov_landing_p6_"))
        self._added_path = False
        if RUNFLARE_DIR not in sys.path:
            sys.path.insert(0, RUNFLARE_DIR)
            self._added_path = True

        self._orig_enamad_id = os.environ.pop("ENAMAD_ID", None)
        self._orig_enamad_code = os.environ.pop("ENAMAD_CODE", None)
        os.environ["NEMOV_LOCAL_SQLITE"] = str(self.tmp_dir / "cloud_p6.db")
        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)

        self.rf_main = importlib.import_module("main")
        self.rf_main.db.safe_init_and_seed()
        self.client = TestClient(self.rf_main.app, follow_redirects=False)

    def tearDown(self):
        os.environ.pop("ENAMAD_ID", None)
        os.environ.pop("ENAMAD_CODE", None)
        if self._orig_enamad_id is not None:
            os.environ["ENAMAD_ID"] = self._orig_enamad_id
        if self._orig_enamad_code is not None:
            os.environ["ENAMAD_CODE"] = self._orig_enamad_code
        os.environ.pop("NEMOV_LOCAL_SQLITE", None)
        for mod_name in ("main", "db", "s3_storage", "templates_renderer"):
            sys.modules.pop(mod_name, None)
        if self._added_path and RUNFLARE_DIR in sys.path:
            sys.path.remove(RUNFLARE_DIR)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_root_and_landing_contain_pricing_stars_faq_and_no_admin_links(self):
        r_root = self.client.get("/", headers={"host": "nemovapp.ir"})
        r_land = self.client.get("/landing")
        self.assertEqual(r_root.status_code, 200)
        self.assertEqual(r_land.status_code, 200)

        for body in (r_root.text, r_land.text):
            self.assertIn('dir="rtl"', body)
            self.assertIn("۳.۴.۸", body)
            self.assertIsNone(re.search(r'<img[^>]*\bsrc\s*=\s*["\']\s*["\']', body, re.IGNORECASE))
            # Three tier stars
            self.assertIn("#CD7F32", body)
            self.assertIn("#CBD5E1", body)
            self.assertIn("#FACC15", body)
            # Initial monthly formatted values + all 12 pricing constants
            for tok in (
                "۹۹۹,۰۰۰", "۱,۲۹۹,۰۰۰", "۱,۵۹۹,۰۰۰",
                "999000", "2850000", "5390000", "9990000",
                "1299000", "3650000", "6890000", "12990000",
                "1599000", "4450000", "8390000", "15990000",
            ):
                self.assertIn(tok, body)
            # Checkout deep links + period switchers
            self.assertIn("/license/checkout?plan=bronze&amp;period=monthly", body)
            self.assertIn("/license/checkout?plan=silver&amp;period=monthly", body)
            self.assertIn("/license/checkout?plan=gold&amp;period=monthly", body)
            self.assertIn('data-period="annual"', body)
            self.assertIn("۲ ماه رایگان", body)
            # 6 FAQ items
            self.assertEqual(body.count('class="faq-item"'), 6)
            # Legal links present
            for legal in ("/terms", "/privacy", "/refund", "/contact"):
                self.assertIn(legal, body)
            # Strictly no admin/login disclosure and no unwanted phrase
            self.assertNotIn("/admin", body)
            self.assertNotIn("/login", body)
            self.assertNotIn("حضور و غیاب", body)

    def test_02_legal_pages_and_sitemap_render_cleanly(self):
        expected = {
            "/terms": "قوانین و شرایط استفاده",
            "/privacy": "سیاست حفظ حریم خصوصی",
            "/refund": "سیاست بازگشت وجه",
            "/contact": "تماس با تیم پشتیبانی",
        }
        for route, heading in expected.items():
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, f"Route {route} failed")
            html_body = res.text
            self.assertIn('dir="rtl"', html_body)
            self.assertIn(heading, html_body)
            self.assertIn('href="/license"', html_body)
            self.assertNotIn("/admin", html_body)
            self.assertNotIn("/login", html_body)
            self.assertNotIn("حضور و غیاب", html_body)

        sm = self.client.get("/sitemap.xml")
        self.assertEqual(sm.status_code, 200)
        for route in expected:
            self.assertIn(f"https://nemovapp.ir{route}", sm.text)

    def test_03_enamad_slot_lazy_when_set_and_placeholder_when_unset(self):
        html_default = self.client.get("/", headers={"host": "nemovapp.ir"}).text
        self.assertIn("enamad-seal-placeholder", html_default)
        self.assertNotIn("trustseal.enamad.ir", html_default)

        os.environ["ENAMAD_ID"] = "778899"
        os.environ["ENAMAD_CODE"] = "NEMOVLANDING"
        html_live = self.client.get("/", headers={"host": "nemovapp.ir"}).text
        self.assertIn("https://trustseal.enamad.ir/?id=778899&amp;Code=NEMOVLANDING", html_live)
        self.assertIn('referrerpolicy="origin"', html_live)
        self.assertIn('loading="lazy" decoding="async"', html_live)

        legal_live = self.client.get("/terms").text
        self.assertIn("https://trustseal.enamad.ir/?id=778899&amp;Code=NEMOVLANDING", legal_live)

    def test_04_admin_subdomain_still_renders_cloud_login(self):
        r_panel = self.client.get("/", headers={"host": "panel.nemovapp.ir"})
        self.assertEqual(r_panel.status_code, 200)
        self.assertIn("login", r_panel.text.lower())


if __name__ == "__main__":
    unittest.main()
