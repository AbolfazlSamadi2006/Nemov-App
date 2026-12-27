"""Regression tests for license admin accounts table row alignment and markup."""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from nemov_license_server.app.admin_renderer import render_admin_dashboard_page


def _sample_summary() -> dict:
    return {
        "kpis": {
            "total_accounts": 3,
            "active_paid": 1,
            "active_trial": 0,
            "active_devices": 0,
            "grace_day": 0,
            "expired_readonly": 2,
            "revenue_30d_toman": 1299000,
            "total_revenue_toman": 1299000,
        },
        "accounts": [
            {
                "id": 3,
                "phone": "09336427711",
                "full_name": "",
                "is_blocked": False,
                "subscription": {
                    "plan_title_fa": "بدون اشتراک",
                    "state": "no_subscription",
                    "days_remaining": 0,
                },
                "devices": {
                    "active_count": 0,
                    "max_devices": 1,
                    "switches_used_this_month": 0,
                    "switches_limit_per_month": 5,
                },
            },
            {
                "id": 2,
                "phone": "09036610574",
                "full_name": "مربی تست",
                "is_blocked": True,
                "subscription": {
                    "plan_title_fa": "نقره‌ای",
                    "state": "active",
                    "days_remaining": 22,
                },
                "devices": {
                    "active_count": 0,
                    "max_devices": 2,
                    "switches_used_this_month": 0,
                    "switches_limit_per_month": 5,
                },
            },
        ],
        "plans": [],
        "recent_payments": [],
        "recent_audits": [],
    }


def _render() -> str:
    return render_admin_dashboard_page(
        admin_prefix="/nemov-ops-test",
        csrf_token="csrf-test-token",
        summary=_sample_summary(),
        base_path="",
    )


def test_admin_table_uses_inner_actions_wrapper_not_flex_td():
    html_out = _render()

    assert '<td><div class="adm-actions">' in html_out
    assert "</div></td>" in html_out
    assert not re.search(r"<td[^>]*display\s*:\s*flex", html_out, flags=re.IGNORECASE)

    # All four action buttons stay inside the wrapper with expected classes and labels.
    assert "adm-fill-btn" in html_out
    assert "adm-reset-btn" in html_out
    assert "adm-revoke-btn" in html_out
    assert "adm-block-btn" in html_out
    assert "رفع مسدودی" in html_out
    assert "مسدود" in html_out


def test_admin_table_css_rules_and_no_leaked_fstring_braces():
    html_out = _render()

    assert ".compare-table td { vertical-align: middle; }" in html_out
    assert ".adm-actions {" in html_out
    assert "display: inline-flex;" in html_out
    assert "flex-wrap: nowrap;" in html_out
    assert ".adm-block-btn { min-width: 84px; }" in html_out

    style_match = re.search(r"<style>(.*?)</style>", html_out, flags=re.DOTALL)
    assert style_match is not None
    style_css = style_match.group(1)
    assert "{{" not in style_css
    assert "}}" not in style_css


def test_admin_dashboard_inline_script_syntax_is_valid():
    html_out = _render()
    script_match = re.search(r"<script>(.*?)</script>", html_out, flags=re.DOTALL)
    assert script_match is not None
    script_js = script_match.group(1)

    # Only check JS template code (nested JSON objects inside `let STATE = ...;` legitimately end with `}}`).
    js_body = script_js.split("function toFaDigits", 1)[1]
    assert "{{" not in js_body
    assert "}}" not in js_body
    assert js_body.count("document.addEventListener('click'") == 1
    refresh_match = re.search(r"async function refreshSummary\(\)\s*\{(.*?)\n    \}", script_js, flags=re.DOTALL)
    assert refresh_match is not None
    assert "document.addEventListener('click'" not in refresh_match.group(1)

    node_bin = shutil.which("node")
    if node_bin:
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
            tmp.write(script_js)
            tmp_path = Path(tmp.name)
        try:
            proc = subprocess.run(
                [node_bin, "--check", str(tmp_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"JS syntax error: {proc.stderr}"
        finally:
            tmp_path.unlink(missing_ok=True)


def test_admin_table_handles_empty_and_escaped_inputs():
    summary = _sample_summary()
    summary["accounts"] = [
        {
            "id": 99,
            "phone": "09120000000",
            "full_name": '<script>"x"</script>',
            "is_blocked": False,
            "subscription": {
                "plan_title_fa": "برنزی",
                "state": "active",
                "days_remaining": 10,
            },
            "devices": {
                "active_count": 1,
                "max_devices": 1,
                "switches_used_this_month": 0,
                "switches_limit_per_month": 5,
            },
        }
    ]
    html_out = render_admin_dashboard_page("/adm", "tok", summary, base_path="/license")
    assert "/license/static/store.css" in html_out
    assert "<td><div class=\"adm-actions\">" in html_out
    assert "<script>\"x\"</script>" not in html_out

    empty_summary = _sample_summary()
    empty_summary["accounts"] = []
    empty_html = render_admin_dashboard_page("/adm", "tok", empty_summary)
    assert "مربی یافت نشد." in empty_html
