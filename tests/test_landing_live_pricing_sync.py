"""Unit & integration tests for live license pricing sync on nemovapp.ir landing page."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNFLARE_DIR = ROOT_DIR / "nemov_cloud_server" / "runflare_app"
if str(RUNFLARE_DIR) not in sys.path:
    sys.path.insert(0, str(RUNFLARE_DIR))

import main as rf_main  # noqa: E402
from templates_renderer import render_landing_page  # noqa: E402


def _check_all_inline_scripts(html_text: str) -> None:
    if not shutil.which("node"):
        return
    scripts = re.findall(r"<script(?![^>]*type=['\"]application/ld\+json['\"])[^>]*>(.*?)</script>", html_text, re.DOTALL | re.I)
    for js in scripts:
        if not js.strip():
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(js)
            tp = Path(tf.name)
        try:
            proc = subprocess.run(["node", "--check", str(tp)], capture_output=True, text=True)
            if proc.returncode != 0:
                raise AssertionError(f"node --check failed:\n{proc.stderr}")
        finally:
            tp.unlink(missing_ok=True)


def _sample_live_plans() -> list[dict]:
    return [
        {
            "code": "bronze",
            "max_devices": 1,
            "prices": [
                {"period_code": "monthly", "duration_days": 30, "price_toman": 1250000, "discount_percent": 0, "badge_text": ""},
                {"period_code": "annual", "duration_days": 365, "price_toman": 12500000, "discount_percent": 17, "badge_text": "۲ ماه رایگان"},
            ],
        },
        {
            "code": "silver",
            "max_devices": 2,
            "prices": [
                {"period_code": "monthly", "duration_days": 30, "price_toman": 1750000, "discount_percent": 0, "badge_text": "</script><script>alert(1)</script>"},
                {"period_code": "annual", "duration_days": 365, "price_toman": 17500000, "discount_percent": 17, "badge_text": "پیشنهاد ویژه"},
            ],
        },
        {
            "code": "gold",
            "max_devices": 3,
            "prices": [
                {"period_code": "monthly", "duration_days": 30, "price_toman": 2200000, "discount_percent": 0, "badge_text": ""},
                {"period_code": "annual", "duration_days": 365, "price_toman": 22000000, "discount_percent": 17, "badge_text": "بهترین ارزش"},
            ],
        },
    ]


class TestLandingLivePricingSync(unittest.TestCase):
    """Covers SSR pricing sync, JSON-LD Rial prices, XSS-safe hydration, and fallback resilience."""

    def test_render_landing_page_fallback_when_live_plans_none(self):
        html_out = render_landing_page(live_plans=None)
        self.assertNotIn("/* LIVE_PLAN_DATA_SLOT */", html_out)
        self.assertNotIn("window.__NEMOV_LIVE_PLANS__ =", html_out)
        self.assertIn('id="lp-price-bronze">۹۹۹,۰۰۰</span>', html_out)
        self.assertIn('id="lp-price-silver">۱,۲۹۹,۰۰۰</span>', html_out)
        self.assertIn('id="lp-price-gold">۱,۵۹۹,۰۰۰</span>', html_out)
        self.assertIn("fetch('/license/api/v1/plans'", html_out)
        self.assertIn("function mergeLivePlans(", html_out)
        _check_all_inline_scripts(html_out)

    def test_render_landing_page_live_prices_json_ld_and_xss_safety(self):
        plans = _sample_live_plans()
        html_out = render_landing_page(live_plans=plans)

        self.assertNotIn("/* LIVE_PLAN_DATA_SLOT */", html_out)
        self.assertIn('id="lp-price-bronze">۱,۲۵۰,۰۰۰</span>', html_out)
        self.assertIn('id="lp-price-silver">۱,۷۵۰,۰۰۰</span>', html_out)
        self.assertIn('id="lp-price-gold">۲,۲۰۰,۰۰۰</span>', html_out)

        # JSON-LD updated in Rials (1,250,000 * 10 = 12500000; 22,000,000 * 10 = 220000000)
        self.assertIn('"lowPrice": "12500000"', html_out)
        self.assertIn('"highPrice": "220000000"', html_out)

        # XSS escaping inside inline script JSON
        self.assertIn("window.__NEMOV_LIVE_PLANS__ =", html_out)
        self.assertNotIn("</script><script>alert(1)</script>", html_out)
        self.assertIn(r"<\/script><script>alert(1)<\/script>", html_out)

        m = re.search(r"window\.__NEMOV_LIVE_PLANS__\s*=\s*(\{.*?\});", html_out)
        self.assertIsNotNone(m)
        hydrated = json.loads(m.group(1))
        self.assertEqual(hydrated["bronze"]["monthly"]["price"], 1250000)
        self.assertEqual(hydrated["silver"]["monthly"]["price"], 1750000)
        self.assertEqual(hydrated["gold"]["annual"]["price"], 22000000)

        # Nudge guards present (hide when diff <= 0)
        self.assertIn("if (sDiff > 0)", html_out)
        self.assertIn("if (gDiff > 0)", html_out)
        _check_all_inline_scripts(html_out)

    def test_landing_and_root_routes_with_live_plans_and_db_failure_fallback(self):
        client = TestClient(rf_main.app)
        plans = _sample_live_plans()

        with patch.object(rf_main, "_get_live_license_plans", return_value=plans):
            for path in ("/", "/landing"):
                resp = client.get(path, headers={"host": "nemovapp.ir"})
                self.assertEqual(resp.status_code, 200)
                self.assertIn('id="lp-price-bronze">۱,۲۵۰,۰۰۰</span>', resp.text)
                self.assertIn('id="lp-price-silver">۱,۷۵۰,۰۰۰</span>', resp.text)
                self.assertIn('id="lp-price-gold">۲,۲۰۰,۰۰۰</span>', resp.text)
                self.assertIn('"lowPrice": "12500000"', resp.text)
                self.assertIn('"highPrice": "220000000"', resp.text)

        # Graceful fallback if license DB unavailable (returns None)
        with patch.object(rf_main, "_get_live_license_plans", return_value=None):
            for path in ("/", "/landing"):
                resp = client.get(path, headers={"host": "nemovapp.ir"})
                self.assertEqual(resp.status_code, 200)
                self.assertIn('id="lp-price-bronze">۹۹۹,۰۰۰</span>', resp.text)


if __name__ == "__main__":
    unittest.main()
