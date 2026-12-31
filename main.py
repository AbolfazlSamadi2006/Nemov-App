import asyncio
import hashlib
import os
import re
import sys
import threading
import time
import hmac
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import unquote

import httpx
from fastapi import FastAPI, Request, UploadFile, File, Form, Header, HTTPException
from fastapi.responses import HTMLResponse, Response, RedirectResponse, JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from db import DatabaseManager, to_shamsi
from s3_storage import ArvanS3Storage
import telegram_hooks
from telegram_bot import TelegramBotService
from telegram_scheduler import reminder_loop
try:
    from .auto_sms_scheduler import auto_sms_loop, run_auto_sms_check_for_trainer
    from .jalali_helpers import utc_now_iso
except ImportError:
    from auto_sms_scheduler import auto_sms_loop, run_auto_sms_check_for_trainer
    from jalali_helpers import utc_now_iso
from templates_renderer import (
    render_landing_page,
    render_legal_page,
    render_login_page,
    render_dashboard_page,
    render_video_player,
    render_image_viewer,
    render_not_found_page,
    render_sms_payment_receipt,
    resolve_exercise_title,
)

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"

PRIMARY_SECRET_API_KEY = os.environ.get("NEMOV_API_KEY", "nemov_cloud_security")
VALID_API_KEYS = {PRIMARY_SECRET_API_KEY, "nemov_cloud_security"}

ADMIN_USER = os.environ.get("ADMIN_USER", "Abolfazl")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "Abolfazl2006")
AUTH_COOKIE_NAME = "nemov_admin_session"
AUTH_SECRET_TOKEN = os.environ.get("SESSION_SECRET", "nemov_auth_token_secret_2006_gym")

SMS_API_KEY = os.environ.get("SMS_API_KEY", "").strip()
SMS_LINE_NUMBER = os.environ.get("SMS_LINE_NUMBER", "").strip()

SMS_UNIT_PRICE_TOMAN = 300
SMS_MIN_COUNT = 50
SMS_MAX_COUNT = 1000
WALLET_MIN_TOPUP_TOMAN = 10_000
WALLET_MAX_TOPUP_TOMAN = 1_000_000


def _ensure_license_package_on_path() -> None:
    """Adds either unpacked Runflare root or repository root to sys.path so `nemov_license_server` imports cleanly."""
    here = Path(__file__).resolve().parent
    candidates = [here, here.parent.parent]
    for candidate in candidates:
        if (candidate / "nemov_license_server" / "app" / "zibal.py").exists():
            cand_str = str(candidate)
            if cand_str not in sys.path:
                sys.path.insert(0, cand_str)
            return


def _get_zibal_client():
    """Creates a ZibalClient configured from environment variables (easy to monkeypatch in unit tests)."""
    _ensure_license_package_on_path()
    from nemov_license_server.app.zibal import ZibalClient

    merchant_id = os.environ.get("ZIBAL_MERCHANT_ID", "").strip() or "zibal"
    sandbox = os.environ.get("ZIBAL_SANDBOX", "true").strip().lower() in ("1", "true", "yes")
    return ZibalClient(merchant_id=merchant_id, sandbox=sandbox)

db = DatabaseManager()
s3 = ArvanS3Storage()

telegram_hooks.register_discount_validator(db.validate_discount_code)
telegram_hooks.register_discount_redeemer(db.redeem_discount_code_atomic)

telegram_bot = TelegramBotService(
    db=db,
    s3=s3,
    zibal_client_factory=_get_zibal_client,
)
telegram_hooks.register_telegram_notifier(telegram_bot.notify_sale_event_sync_bridge)


def _sync_media_index_from_s3(origin_url: str = "", force_refresh: bool = True) -> int:
    """Syncs lightweight ArvanCloud S3 object metadata (no binaries) into PostgreSQL/SQLite media_index."""
    media_list, _ = s3.list_media(origin_url=origin_url, force_refresh=force_refresh)
    enriched = []
    for item in media_list:
        fn = str(item.get("filename") or "").strip()
        if not fn:
            continue
        enriched.append(
            {
                "filename": fn,
                "type": item.get("type", "video"),
                "title_fa": resolve_exercise_title(fn),
                "file_size_mb": float(item.get("file_size_mb") or 0.0),
                "upload_date": item.get("upload_date") or "",
                "upload_shamsi": item.get("upload_shamsi") or "-",
            }
        )
    return db.replace_media_index(enriched)


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    print(f"[STARTUP] Initializing Nemov Cloud Server (PG={db.use_pg}, S3={s3.is_configured()})", flush=True)
    db.safe_init_and_seed()
    telegram_bot.set_event_loop(asyncio.get_running_loop())
    telegram_hooks.register_discount_validator(db.validate_discount_code)
    telegram_hooks.register_discount_redeemer(db.redeem_discount_code_atomic)
    telegram_hooks.register_telegram_notifier(telegram_bot.notify_sale_event_sync_bridge)
    try:
        await telegram_bot.configure_bot_on_startup()
    except Exception as exc:
        print(f"[STARTUP] Telegram bot configure skipped: {exc}", flush=True)
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        def _bg_warmup_media_index():
            try:
                if s3.is_configured() and db.get_media_index_stats()["total_count"] == 0:
                    cnt = _sync_media_index_from_s3(force_refresh=False)
                    print(f"[STARTUP] media_index warmed up with {cnt} items.", flush=True)
            except Exception as exc:
                print(f"[STARTUP] media_index warmup skipped: {exc}", flush=True)
        threading.Thread(target=_bg_warmup_media_index, name="media-index-warmup", daemon=True).start()
    reminder_task = asyncio.create_task(reminder_loop(telegram_bot))
    auto_sms_task = asyncio.create_task(auto_sms_loop(db, dispatch_sms_core, telegram_bot))
    try:
        yield
    finally:
        reminder_task.cancel()
        auto_sms_task.cancel()
        for _task in (reminder_task, auto_sms_task):
            try:
                await _task
            except (asyncio.CancelledError, Exception):
                pass


_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
)


class SecurityHeadersMiddleware:
    """ASGI middleware injecting baseline HTTP security headers onto all HTTP responses."""

    def __init__(self, app_asgi):
        self.app = app_asgi

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def _send_with_security_headers(message):
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                existing_keys = {k.lower() for k, _ in headers}
                for h_key, h_val in _SECURITY_HEADERS:
                    if h_key not in existing_keys:
                        headers.append((h_key, h_val))
                        existing_keys.add(h_key)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, _send_with_security_headers)


app = FastAPI(title="Nemov Cloud Server", version="3.4.4", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(SecurityHeadersMiddleware)


def normalize_persian_digits(val) -> str:
    if val is None:
        return ""
    s = str(val)
    return s.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))


def clean_phone(val) -> str:
    return re.sub(r"\D", "", normalize_persian_digits(val))


def normalize_iran_mobile(val) -> str:
    """Normalizes Iranian mobile number to `09XXXXXXXXX`, or returns empty string."""
    digits = clean_phone(val)
    if digits.startswith("0098") and len(digits) == 14:
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    if len(digits) == 11 and digits.startswith("09"):
        return digits
    return ""


def _parse_strict_sms_count(raw) -> int | None:
    """Parses strict integer SMS count in [SMS_MIN_COUNT, SMS_MAX_COUNT]; rejects bool, float, invalid strings."""
    if isinstance(raw, bool) or isinstance(raw, float) or raw is None:
        return None
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str):
        norm = normalize_persian_digits(raw).strip()
        if not norm.isdigit():
            return None
        val = int(norm)
    else:
        return None
    if SMS_MIN_COUNT <= val <= SMS_MAX_COUNT:
        return val
    return None


def _parse_strict_wallet_amount(raw) -> int | None:
    """Parses strict integer wallet topup amount in [10_000, 1_000_000] Toman."""
    if isinstance(raw, bool) or isinstance(raw, float) or raw is None:
        return None
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str):
        norm = normalize_persian_digits(raw).strip().replace(",", "").replace("،", "")
        if not norm.isdigit():
            return None
        val = int(norm)
    else:
        return None
    if WALLET_MIN_TOPUP_TOMAN <= val <= WALLET_MAX_TOPUP_TOMAN:
        return val
    return None


def _render_wallet_receipt_html(
    state: str,
    tx: dict | None = None,
    new_balance: int | None = None,
    already_credited: bool = False,
    title: str = "",
    message: str = "",
    track_id: str = "",
) -> str:
    """Renders mobile-responsive RTL receipt for Zibal wallet topup callback (no disclaimer clutter)."""
    import html as _html

    def _e(v) -> str:
        return _html.escape(str(v if v is not None else ""), quote=True)

    def _fa_num(n: int) -> str:
        return f"{int(n):,}".translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))

    tx_data = tx or {}
    t_name = _e(tx_data.get("trainer_name") or "مربی")
    t_phone = _e(tx_data.get("phone") or "-")
    amount_num = int(tx_data.get("amount_toman") or 0)
    track_val = _e(tx_data.get("track_id") or track_id or "-")
    ref_val = _e(tx_data.get("ref_id") or "-")
    paid_shamsi = _e(
        tx_data.get("paid_at_shamsi")
        if tx_data.get("paid_at_shamsi") not in (None, "", "-")
        else (tx_data.get("created_at_shamsi") or "-")
    )
    from urllib.parse import quote as _url_quote
    raw_track = str(tx_data.get("track_id") or track_id or "")
    wallet_deep_link = f"nemov://payment-return?type=wallet&status={_url_quote(str(state or ''))}&track_id={_url_quote(raw_track)}"
    wallet_deep_link_attr = _e(wallet_deep_link)
    auto_open_js = "true" if state == "success" else "false"

    if state == "success":
        badge_cls = "ok"
        icon = "✓"
        heading = _e(title or "شارژ کیف پول با موفقیت انجام شد")
        subtitle = _e(
            message
            or (
                "این تراکنش قبلاً تایید و به موجودی کیف پول شما افزوده شده است."
                if already_credited
                else "مبلغ پرداختی به‌صورت آنی به اعتبار کیف پول نِمو افزوده گردید."
            )
        )
        accent = "rgba(25, 233, 156, 0.45)"
        bal_row = (
            f'<div class="row bal"><span>موجودی جدید کیف پول</span><strong>{_fa_num(int(new_balance))} تومان</strong></div>'
            if new_balance is not None
            else ""
        )
        rows = f"""
            <div class="row hl"><span>شماره رسید بانک (Ref ID)</span><strong class="ltr mono ref">{ref_val}</strong></div>
            <div class="row"><span>شماره پیگیری زیبال (trackId)</span><strong class="ltr mono">{track_val}</strong></div>
            <div class="row"><span>نام مربی</span><strong>{t_name}</strong></div>
            <div class="row"><span>شماره موبایل</span><strong class="ltr mono">{t_phone}</strong></div>
            <div class="row"><span>مبلغ واریزی</span><strong>{_fa_num(amount_num)} تومان</strong></div>
            {bal_row}
            <div class="row"><span>تاریخ و ساعت</span><strong class="ltr">{paid_shamsi}</strong></div>
        """
    elif state == "failed":
        badge_cls = "fail"
        icon = "✕"
        heading = _e(title or "شارژ کیف پول ناموفق بود")
        subtitle = _e(message or "تراکنش در درگاه بانکی تایید نشد یا لغو گردید.")
        accent = "rgba(228, 51, 60, 0.48)"
        rows = f"""
            <div class="row"><span>شماره پیگیری زیبال (trackId)</span><strong class="ltr mono">{track_val}</strong></div>
            <div class="row"><span>مبلغ</span><strong>{_fa_num(amount_num)} تومان</strong></div>
            <div class="row"><span>تاریخ و ساعت</span><strong class="ltr">{paid_shamsi}</strong></div>
        """
    else:
        badge_cls = "fail"
        icon = "!"
        heading = _e(title or "تراکنش یافت نشد")
        subtitle = _e(message or "تراکنش با این شناسه پیگیری در سامانه یافت نشد.")
        accent = "rgba(228, 51, 60, 0.45)"
        rows = f'<div class="row"><span>شناسه پیگیری</span><strong class="ltr mono">{track_val}</strong></div>' if track_val != "-" else ""

    return f"""<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{heading} | کیف پول نِمُو</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:radial-gradient(circle at top,rgba(16,185,129,.16),transparent 48%),#040A10;color:#E2E8F0;font-family:Tahoma,'Vazirmatn',sans-serif;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px 14px;line-height:1.7}}
.card{{width:100%;max-width:500px;background:linear-gradient(165deg,rgba(10,22,32,.96),rgba(4,10,16,.99));border:1px solid {accent};border-radius:20px;padding:26px 20px;box-shadow:0 24px 60px rgba(0,0,0,.65)}}
.head{{text-align:center;margin-bottom:18px}}
.badge{{width:62px;height:62px;border-radius:50%;margin:0 auto 12px;display:flex;align-items:center;justify-content:center;font-size:28px;font-weight:900}}
.ok{{background:rgba(16,185,129,.16);color:#19E99C;border:2px solid #19E99C}}
.fail{{background:rgba(228,51,60,.16);color:#F87171;border:2px solid #E4333C}}
h1{{font-size:19px;color:#FFF;margin-bottom:6px}}.sub{{font-size:13px;color:#94A3B8}}
.details{{background:rgba(4,10,16,.72);border:1px solid rgba(255,255,255,.08);border-radius:14px;padding:8px 14px;margin-bottom:16px}}
.row{{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:9px 4px;border-bottom:1px dashed rgba(148,163,184,.18);font-size:13px}}
.row:last-child{{border-bottom:none}}.row span{{color:#94A3B8}}.row strong{{color:#F1F5F9;text-align:left}}
.hl strong.ref{{color:#19E99C;font-size:15px}}.bal strong{{color:#10B981;font-size:14.5px}}
.ltr{{direction:ltr;unicode-bidi:isolate;display:inline-block}}.mono{{font-family:monospace}}
.btn{{display:flex;align-items:center;justify-content:center;min-height:44px;border-radius:11px;background:linear-gradient(135deg,#10B981,#059669);color:#04120C;font-weight:800;text-decoration:none;font-size:13.5px}}
</style></head><body><main class="card"><div class="head"><div class="badge {badge_cls}">{icon}</div><h1>{heading}</h1><p class="sub">{subtitle}</p></div>
{f'<section class="details">{rows}</section>' if rows else ''}
<a id="nemov-return-btn" href="https://nemovapp.ir" data-deep-link="{wallet_deep_link_attr}" class="btn">بازگشت به وب‌سایت نِمو</a>
<div id="nemov-site-fallback" style="display:none;text-align:center;margin-top:12px;font-size:12px;"><a href="https://nemovapp.ir" style="color:#6EE7B7;text-decoration:none;">وب‌سایت اصلی نِمو</a></div>
</main>
<script>
(function(){{
  var isWinDesktop=/Windows/i.test(navigator.userAgent||"")&&!/Phone|Mobile|Android/i.test(navigator.userAgent||"");
  if(!isWinDesktop)return;
  var btn=document.getElementById("nemov-return-btn");
  if(!btn)return;
  var dl=btn.getAttribute("data-deep-link")||"";
  if(!dl||dl.indexOf("nemov://")!==0)return;
  btn.setAttribute("href",dl);
  btn.textContent="بازگشت به نرم‌افزار نِمو";
  var fb=document.getElementById("nemov-site-fallback");
  if(fb)fb.style.display="block";
  if({auto_open_js}){{setTimeout(function(){{window.location.href=dl;}},700);}}
}})();
</script>
</body></html>"""


def timing_safe_equal(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def check_api_key(api_key: str | None) -> bool:
    if not api_key:
        return False
    return any(timing_safe_equal(api_key, k) for k in VALID_API_KEYS)


def is_authenticated(request: Request) -> bool:
    token = request.cookies.get(AUTH_COOKIE_NAME)
    return timing_safe_equal(token, AUTH_SECRET_TOKEN)


def is_admin_subdomain(hostname: str) -> bool:
    h = (hostname or "").lower()
    prefixes = ("admin.", "panel.", "dashboard.", "cloud.", "backup.", "backups.", "storage.", "messages.", "sms.", "gym.")
    return any(h.startswith(p) for p in prefixes)


def get_origin(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto", request.url.scheme or "https")
    host = request.headers.get("x-forwarded-host", request.headers.get("host", "nemovapp.ir"))
    return f"{proto}://{host}"


def get_client_ip(request: Request) -> str:
    for hdr in ("ar-real-ip", "x-real-ip", "x-forwarded-for"):
        val = (request.headers.get(hdr) or "").strip()
        if val:
            return val.split(",")[0].strip()
    return (request.client.host if request.client and request.client.host else "unknown").strip()


def _rate_limit_json(retry_after: int, detail: str) -> JSONResponse:
    return JSONResponse(
        {"success": False, "detail": detail, "retry_after": int(retry_after)},
        status_code=429,
        headers={"Retry-After": str(int(retry_after))},
    )


def _enforce_rate_limits(checks: list[tuple[str, int, int]]) -> tuple[bool, int]:
    """Checks all (key, limit, window) tuples before incrementing so blocked requests never burn other quotas."""
    for rl_key, limit, window_sec in checks:
        allowed, retry_after = db.check_rate_limit_status(rl_key, limit, window_sec)
        if not allowed:
            return False, retry_after
    for rl_key, limit, window_sec in checks:
        db.record_rate_limit_hit(rl_key, limit, window_sec)
    return True, 0


# ------------------------------------------------------------------
# Health & Static Assets
# ------------------------------------------------------------------
@app.get("/health")
def health():
    return {
        "status": "ok",
        "db_mode": "postgresql" if db.use_pg else "sqlite_fallback",
        "db_error": db.last_error or None,
        "s3_configured": s3.is_configured(),
        "s3_bucket": s3.bucket,
        "s3_backup_bucket_separated": s3.is_backup_bucket_separated(),
    }


@app.get("/fonts/bkoodak.woff2")
@app.get("/fonts/BKoodak.woff2")
def serve_font():
    return FileResponse(
        ASSETS_DIR / "bkoodak.woff2",
        media_type="font/woff2",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/images/nemov_logo.png")
@app.get("/nemov_logo.png")
@app.get("/images/logo.png")
@app.get("/favicon.ico")
def serve_nemov_logo():
    return FileResponse(
        ASSETS_DIR / "nemov_logo.png",
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/images/nemov_logo.webp")
@app.get("/nemov_logo.webp")
def serve_nemov_logo_webp():
    return FileResponse(
        ASSETS_DIR / "nemov_logo.webp",
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


_SHOWCASE_ALLOWLIST = frozenset({
    "dashboard.webp",
    "workout.webp",
    "nutrition.webp",
    "members.webp",
    "finance.webp",
})
DEFAULT_INSTALLER_DOWNLOAD_URL = (
    "https://github.com/AbolfazlSamadi2006/Nemov-App/releases/download/v3.4.9/Nemov_Setup_v3.4.9.exe"
)


@app.get("/images/showcase/{filename}")
def serve_showcase_image(filename: str):
    if filename not in _SHOWCASE_ALLOWLIST:
        return HTMLResponse(content=render_not_found_page(), status_code=404)
    target = ASSETS_DIR / "showcase" / filename
    if not target.is_file():
        return HTMLResponse(content=render_not_found_page(), status_code=404)
    return FileResponse(
        target,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/download/latest")
def download_latest_installer():
    target_url = (
        os.environ.get("DOWNLOAD_INSTALLER_URL", "").strip()
        or DEFAULT_INSTALLER_DOWNLOAD_URL
    )
    return RedirectResponse(url=target_url, status_code=302)


@app.get("/images/yalda_logo.jpg")
@app.get("/yalda_logo.jpg")
@app.get("/logo.jpg")
def serve_yalda_logo():
    return FileResponse(
        ASSETS_DIR / "yalda_logo.jpg",
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/images/developer_photo.jpg")
@app.get("/developer_photo.jpg")
@app.get("/images/developer.jpg")
@app.get("/developer.jpg")
def serve_dev_photo():
    return FileResponse(
        ASSETS_DIR / "developer_photo.jpg",
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.get("/robots.txt")
def robots():
    body = "User-agent: *\nAllow: /\nDisallow: /dashboard\nDisallow: /login\nDisallow: /api/\n\nSitemap: https://nemovapp.ir/sitemap.xml\n"
    return Response(content=body, media_type="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    body = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://nemovapp.ir/</loc>
    <lastmod>2026-12-07</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
  <url>
    <loc>https://nemovapp.ir/license</loc>
    <lastmod>2026-12-19</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.9</priority>
  </url>
  <url>
    <loc>https://nemovapp.ir/about</loc>
    <lastmod>2026-12-19</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.6</priority>
  </url>
  <url>
    <loc>https://nemovapp.ir/terms</loc>
    <lastmod>2026-12-07</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.5</priority>
  </url>
  <url>
    <loc>https://nemovapp.ir/privacy</loc>
    <lastmod>2026-12-07</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.5</priority>
  </url>
  <url>
    <loc>https://nemovapp.ir/refund</loc>
    <lastmod>2026-12-07</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.5</priority>
  </url>
  <url>
    <loc>https://nemovapp.ir/contact</loc>
    <lastmod>2026-12-07</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.6</priority>
  </url>
</urlset>"""
    return Response(content=body, media_type="application/xml")


@app.get("/74354285.txt")
def enamad_verification_file():
    return Response(content="", media_type="text/plain", status_code=200)


# ------------------------------------------------------------------
# Authentication & Landing / Dashboard Pages
# ------------------------------------------------------------------
_cached_license_session_factory = None


def _get_live_license_plans() -> list[dict] | None:
    """Fetches active subscription plans from nemov_license_server DB using a cached sessionmaker."""
    global _cached_license_session_factory
    try:
        _ensure_license_package_on_path()
        from nemov_license_server.app import service as lic_service

        if _cached_license_session_factory is None:
            try:
                ctx = telegram_bot._get_license_ctx()
                _cached_license_session_factory = ctx.get("session_factory") if isinstance(ctx, dict) else None
            except Exception:
                _cached_license_session_factory = None
        if _cached_license_session_factory is None:
            from nemov_license_server.app.config import load_settings
            from nemov_license_server.app.database import build_engine, create_session_factory, init_db

            settings = load_settings()
            engine = build_engine(settings.database_url)
            init_db(engine)
            _cached_license_session_factory = create_session_factory(engine)

        with _cached_license_session_factory() as sess:
            return lic_service.get_plans_catalog(sess)
    except Exception:
        return None


@app.get("/landing", response_class=HTMLResponse)
def landing_page():
    return HTMLResponse(content=render_landing_page(live_plans=_get_live_license_plans()))


@app.get("/about", response_class=HTMLResponse)
def legal_about_page():
    return HTMLResponse(content=render_legal_page("about"))


@app.get("/terms", response_class=HTMLResponse)
def legal_terms_page():
    return HTMLResponse(content=render_legal_page("terms"))


@app.get("/privacy", response_class=HTMLResponse)
def legal_privacy_page():
    return HTMLResponse(content=render_legal_page("privacy"))


@app.get("/refund", response_class=HTMLResponse)
def legal_refund_page():
    return HTMLResponse(content=render_legal_page("refund"))


@app.get("/contact", response_class=HTMLResponse)
def legal_contact_page():
    return HTMLResponse(content=render_legal_page("contact"))


@app.get("/login", response_class=HTMLResponse)
def login_get(request: Request):
    if is_authenticated(request):
        dest = "/" if is_admin_subdomain(request.url.hostname) else "/dashboard"
        return RedirectResponse(url=dest, status_code=302)
    return HTMLResponse(content=render_login_page())


@app.post("/login")
async def login_post(request: Request, username: str = Form(""), password: str = Form("")):
    ip = get_client_ip(request)
    rl_key = f"rl:login:{ip}"
    allowed, retry = db.check_rate_limit_status(rl_key, limit=5, window_seconds=300)
    if not allowed:
        mins = max(1, (retry + 59) // 60)
        return HTMLResponse(
            content=render_login_page(f"تعداد تلاش‌های ناموفق بیش از حد مجاز است. لطفاً {mins} دقیقه دیگر تلاش کنید."),
            status_code=429,
            headers={"Retry-After": str(retry)},
        )

    if timing_safe_equal(username, ADMIN_USER) and timing_safe_equal(password, ADMIN_PASS):
        db.reset_rate_limit(rl_key)
        dest = "/" if is_admin_subdomain(request.url.hostname) else "/dashboard"
        resp = RedirectResponse(url=dest, status_code=303)
        resp.set_cookie(AUTH_COOKIE_NAME, AUTH_SECRET_TOKEN, httponly=True, max_age=86400 * 7, path="/", samesite="lax")
        return resp

    db.record_rate_limit_hit(rl_key, limit=5, window_seconds=300, block_seconds=900)
    return HTMLResponse(content=render_login_page("نام کاربری یا رمز عبور اشتباه است."), status_code=401)


@app.get("/logout")
def logout(request: Request):
    dest = "/" if is_admin_subdomain(request.url.hostname) else "/login"
    resp = RedirectResponse(url=dest, status_code=302)
    resp.delete_cookie(AUTH_COOKIE_NAME, path="/")
    return resp


def _render_dashboard_response(request: Request) -> HTMLResponse:
    host = (request.url.hostname or "").lower()
    tab_param = request.query_params.get("tab", "")
    default_tab = "backups"
    if host.startswith(("messages.", "sms.")) or tab_param == "messages":
        default_tab = "messages"
    elif host.startswith("storage.") or tab_param == "media":
        default_tab = "media"
    sub_param = request.query_params.get("sub", "").strip().lower()
    default_sms_sub = sub_param if sub_param in ("accounts", "purchases", "logs") else "accounts"

    trainers = db.get_all_backups()
    total_size = sum(float(t.get("file_size_mb", 0) or 0) for t in trainers)
    last_activity = trainers[0].get("last_backup_shamsi", "-") if trainers else "هنوز ثبتی انجام نشده"

    origin_url = get_origin(request)
    media_stats = db.get_media_index_stats()
    if media_stats["total_count"] > 0:
        cached_count = media_stats["total_count"]
    else:
        media_cache = getattr(s3, "_media_cache", None)
        cached_count = len(media_cache[0]) if media_cache is not None else None

    sms_list = db.get_all_sms_accounts()
    total_sms_rem = sum(int(s.get("remaining", 0) or 0) for s in sms_list)
    total_sms_sent = sum(int(s.get("total_used", 0) or 0) for s in sms_list)
    sms_logs = db.get_sms_logs(limit=50)
    sms_log_trainers = db.get_sms_log_trainers()
    sms_recharges = db.list_sms_recharge_orders(limit=100)

    html_content = render_dashboard_page(
        trainers=trainers,
        total_size_mb=f"{total_size:.2f}",
        last_activity=last_activity,
        media_list=[],
        total_media_size_mb="0.00",
        default_tab=default_tab,
        origin_url=origin_url,
        sms_list=sms_list,
        total_sms_remaining=total_sms_rem,
        total_sms_sent=total_sms_sent,
        sms_logs=sms_logs,
        sms_recharges=sms_recharges,
        media_lazy=True,
        media_cached_count=cached_count,
        sms_log_trainers=sms_log_trainers,
        default_sms_sub=default_sms_sub,
    )
    return HTMLResponse(content=html_content)


@app.get("/")
def root(request: Request):
    host = (request.url.hostname or "").lower()
    if not is_admin_subdomain(host) and not request.query_params.get("tab"):
        return HTMLResponse(content=render_landing_page(live_plans=_get_live_license_plans()))
    if not is_authenticated(request):
        return HTMLResponse(content=render_login_page())
    return _render_dashboard_response(request)


@app.get("/dashboard")
@app.get("/dashboard/")
def dashboard(request: Request):
    if not is_authenticated(request):
        return RedirectResponse(url="/login", status_code=302)
    return _render_dashboard_response(request)


# ------------------------------------------------------------------
# Backup API Endpoints
# ------------------------------------------------------------------
@app.get("/api/backup/meta/{phone_raw}")
def api_backup_meta(phone_raw: str, request: Request, x_api_key: str | None = Header(default=None)):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)
    p = clean_phone(phone_raw)
    if not p:
        return JSONResponse({"success": False, "detail": "شماره مربی نامعتبر است."}, status_code=400)

    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:bkp_meta:{p}:{ip}", limit=60, window_seconds=600)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد استعلام‌های همگام‌سازی بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")

    meta = db.get_backup_meta(p)
    if not meta:
        return JSONResponse({
            "success": True,
            "exists": False,
            "phone": p,
            "db_revision": 0,
            "sha256": "",
            "file_size_mb": 0.0,
            "last_backup_iso": "",
            "last_backup_shamsi": "-",
            "updated_by_device": "",
        })

    rev = int(meta.get("db_revision") or 0)
    exists = bool(rev > 0 or s3.backup_exists(p))
    return JSONResponse({
        "success": True,
        "exists": exists,
        "phone": p,
        "db_revision": rev,
        "sha256": meta.get("sha256") or "",
        "file_size_mb": float(meta.get("file_size_mb") or 0.0),
        "last_backup_iso": meta.get("last_backup_iso") or "",
        "last_backup_shamsi": meta.get("last_backup_shamsi") or "-",
        "updated_by_device": meta.get("updated_by_device") or "",
    })


@app.post("/api/backup/upload")
async def api_backup_upload(
    request: Request,
    phone: str = Form(""),
    trainer_name: str = Form("مربی"),
    base_revision: int = Form(-1),
    device_name: str = Form(""),
    save_history: str = Form("0"),
    file: UploadFile = File(...),
    x_api_key: str | None = Header(default=None),
):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    p = clean_phone(phone)
    if not p:
        return JSONResponse({"success": False, "detail": "شماره مربی نامعتبر است."}, status_code=400)

    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:bkp:{p}:{ip}", limit=25, window_seconds=600)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد درخواست‌های پشتیبان‌گیری بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")

    existing = db.get_backup_meta(p)
    current_rev = int(existing.get("db_revision") or 0) if existing else 0
    if int(base_revision) >= 0 and current_rev > int(base_revision):
        return JSONResponse(
            {
                "success": False,
                "code": "SYNC_CONFLICT",
                "detail": "نسخه جدیدتری روی سرور ثبت شده است. همگام‌سازی و ادغام هوشمند انجام می‌شود.",
                "server_revision": current_rev,
                "client_base_revision": int(base_revision),
                "server_sha256": (existing or {}).get("sha256", ""),
                "server_updated_shamsi": (existing or {}).get("last_backup_shamsi", "-"),
                "server_updated_by_device": (existing or {}).get("updated_by_device", ""),
            },
            status_code=409,
        )

    data = await file.read()
    size_mb = round(len(data) / (1024 * 1024), 2)
    sha256_hex = hashlib.sha256(data).hexdigest()
    now_iso = datetime.now(timezone.utc).isoformat()
    shamsi_dt = to_shamsi()
    clean_device = (device_name or "").strip()[:120]
    new_rev = current_rev + 1
    want_history = str(save_history).strip().lower() in ("1", "true", "yes")

    try:
        s3.upload_backup(p, data)
        stored_rev = db.upsert_backup(
            p,
            trainer_name or "مربی",
            now_iso,
            shamsi_dt,
            size_mb,
            db_revision=new_rev,
            sha256=sha256_hex,
            device_name=clean_device,
        )
        history_saved = False
        if want_history:
            snap_key = s3.upload_backup_snapshot(p, stored_rev, data)
            pruned_keys = db.add_backup_history(
                phone=p,
                revision=stored_rev,
                sha256=sha256_hex,
                size_mb=size_mb,
                device_name=clean_device,
                iso_dt=now_iso,
                shamsi_dt=shamsi_dt,
                s3_key=snap_key,
                max_keep=10,
            )
            for stale_key in pruned_keys:
                s3.delete_object_key(stale_key)
            history_saved = True

        return JSONResponse({
            "success": True,
            "db_revision": stored_rev,
            "sha256": sha256_hex,
            "history_saved": history_saved,
            "message": f"نسخه پشتیبان با موفقیت در سرور ابری ذخیره شد (حجم: {size_mb:.2f} MB • نسخه {stored_rev})",
            "timestamp": shamsi_dt,
        })
    except Exception as e:
        return JSONResponse({"success": False, "detail": f"خطا در ذخیره فایل: {e}"}, status_code=500)


@app.get("/api/backup/download/{phone_raw}")
def api_backup_download(phone_raw: str, request: Request, x_api_key: str | None = Header(default=None)):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return Response("دسترسی غیرمجاز", status_code=401)
    p = clean_phone(phone_raw)
    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:bkp:{p}:{ip}", limit=25, window_seconds=600)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد دانلود پشتیبان بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")
    data = s3.download_backup(p)
    if data is None:
        return Response("فایل پشتیبان برای این مربی در مخزن ابری یافت نشد.", status_code=404)
    meta = db.get_backup_meta(p) or {}
    rev = int(meta.get("db_revision") or 0)
    sha256_hex = (meta.get("sha256") or "") or hashlib.sha256(data).hexdigest()
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="nemov_{p}.db"',
            "X-Nemov-Db-Revision": str(rev),
            "X-Nemov-Db-Sha256": sha256_hex,
        },
    )


@app.get("/api/backup/history/{phone_raw}")
def api_backup_history_list(phone_raw: str, request: Request, x_api_key: str | None = Header(default=None)):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)
    p = clean_phone(phone_raw)
    if not p:
        return JSONResponse({"success": False, "detail": "شماره مربی نامعتبر است."}, status_code=400)
    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:bkp_hist:{p}:{ip}", limit=30, window_seconds=600)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد درخواست‌های تاریخچه بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")
    items = db.list_backup_history(p, limit=10)
    return JSONResponse({"success": True, "phone": p, "items": items})


@app.get("/api/backup/history/{phone_raw}/{revision}")
def api_backup_history_download(
    phone_raw: str,
    revision: int,
    request: Request,
    x_api_key: str | None = Header(default=None),
):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return Response("دسترسی غیرمجاز", status_code=401)
    p = clean_phone(phone_raw)
    if not p:
        return JSONResponse({"success": False, "detail": "شماره مربی نامعتبر است."}, status_code=400)
    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:bkp_hist:{p}:{ip}", limit=30, window_seconds=600)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد درخواست‌های تاریخچه بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")
    entry = db.get_backup_history_entry(p, int(revision))
    if not entry or not entry.get("s3_key"):
        return JSONResponse({"success": False, "detail": "نسخه تاریخچه موردنظر یافت نشد."}, status_code=404)
    data = s3.download_backup_snapshot(entry["s3_key"])
    if data is None:
        return JSONResponse({"success": False, "detail": "فایل نسخه تاریخچه در مخزن ابری یافت نشد."}, status_code=404)
    sha256_hex = (entry.get("sha256") or "") or hashlib.sha256(data).hexdigest()
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="nemov_{p}_rev{int(revision)}.db"',
            "X-Nemov-Db-Revision": str(int(revision)),
            "X-Nemov-Db-Sha256": sha256_hex,
        },
    )


@app.post("/api/backup/delete/{phone_raw}")
@app.delete("/api/backup/delete/{phone_raw}")
def api_backup_delete(phone_raw: str, request: Request, x_api_key: str | None = Header(default=None)):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)
    p = clean_phone(phone_raw)
    for hist in db.list_backup_history(p, limit=100):
        if hist.get("s3_key"):
            s3.delete_object_key(hist["s3_key"])
    s3.delete_backup(p)
    db.delete_backup(p)
    if request.method == "DELETE" or x_api_key or "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"success": True, "message": "حساب پشتیبان با موفقیت حذف شد."})
    return RedirectResponse(url="/dashboard?tab=backups", status_code=303)


# ------------------------------------------------------------------
# Media Endpoints (ArvanCloud Object Storage)
# ------------------------------------------------------------------
MEDIA_IMAGE_EXTS = ("jpg", "jpeg", "png", "webp", "bmp", "gif")
MEDIA_MIME_MAP = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "webp": "image/webp", "bmp": "image/bmp", "gif": "image/gif",
    "mp4": "video/mp4", "webm": "video/webm", "ogg": "video/ogg", "mov": "video/quicktime", "m4v": "video/mp4",
}


def _resolve_media_type_and_mime(filename: str, is_image_hint: bool | None = None, content_type_hint: str = "") -> tuple[bool, str]:
    ext = filename.split(".")[-1].lower() if "." in filename else "mp4"
    is_image = bool(is_image_hint) if is_image_hint is not None else (ext in MEDIA_IMAGE_EXTS)
    ctype = (content_type_hint or "").strip() or MEDIA_MIME_MAP.get(ext, "image/jpeg" if is_image else "video/mp4")
    return is_image, ctype


@app.post("/api/media/presign")
async def api_media_presign(
    request: Request,
    x_api_key: str | None = Header(default=None),
):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)

    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:media:{ip}", limit=180, window_seconds=60)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد درخواست‌های رسانه بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")

    ctype_req = request.headers.get("content-type", "")
    if "application/json" in ctype_req:
        try:
            payload = await request.json()
        except Exception:
            payload = {}
    else:
        form = await request.form()
        payload = dict(form)

    fn = str(payload.get("filename") or "").strip()
    if not fn or ".." in fn or "/" in fn or "\\" in fn:
        return JSONResponse({"success": False, "detail": "نام فایل نامعتبر است."}, status_code=400)

    raw_is_img = payload.get("is_image")
    is_img_hint = None
    if isinstance(raw_is_img, bool):
        is_img_hint = raw_is_img
    elif raw_is_img is not None and str(raw_is_img).strip() != "":
        is_img_hint = str(raw_is_img).strip().lower() in ("1", "true", "yes")

    is_image, ctype = _resolve_media_type_and_mime(
        fn,
        is_image_hint=is_img_hint,
        content_type_hint=str(payload.get("content_type") or ""),
    )

    try:
        presigned = s3.generate_presigned_upload_url(fn, ctype, is_image=is_image)
    except RuntimeError as exc:
        return JSONResponse({"success": False, "detail": str(exc)}, status_code=503)

    db.upsert_media_index_item(
        filename=fn,
        media_type="image" if is_image else "video",
        title_fa=resolve_exercise_title(fn),
        file_size_mb=0.0,
        upload_date=datetime.now(timezone.utc).isoformat(),
        upload_shamsi=to_shamsi(),
    )

    origin = get_origin(request)
    media_url = f"{origin}/{'image' if is_image else 'video'}/{fn}"
    return JSONResponse({
        "success": True,
        "upload_url": presigned["upload_url"],
        "headers": presigned["headers"],
        "key": presigned["key"],
        "expires_in": presigned["expires_in"],
        "url": media_url,
        "filename": fn,
    })


@app.post("/api/video/upload")
@app.post("/api/image/upload")
@app.post("/api/media/upload")
async def api_media_upload(
    request: Request,
    file: UploadFile = File(...),
    filename: str = Form(""),
    x_api_key: str | None = Header(default=None),
):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)

    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:media:{ip}", limit=180, window_seconds=60)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد درخواست‌های آپلود رسانه بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")

    fn = (filename or file.filename or "media.mp4").strip()
    if not fn or ".." in fn or "/" in fn or "\\" in fn:
        return JSONResponse({"success": False, "detail": "نام فایل نامعتبر است."}, status_code=400)
    is_image, ctype = _resolve_media_type_and_mime(
        fn,
        is_image_hint=True if "/image/" in str(request.url.path) else None,
    )

    data = await file.read()
    size_mb = round(len(data) / (1024 * 1024), 2)
    s3.upload_media(fn, data, ctype, is_image=is_image)
    db.upsert_media_index_item(
        filename=fn,
        media_type="image" if is_image else "video",
        title_fa=resolve_exercise_title(fn),
        file_size_mb=size_mb,
        upload_date=datetime.now(timezone.utc).isoformat(),
        upload_shamsi=to_shamsi(),
    )

    origin = get_origin(request)
    media_url = f"{origin}/{'image' if is_image else 'video'}/{fn}"
    return JSONResponse({
        "success": True,
        "message": "فایل با موفقیت در ابر آروان ذخیره شد.",
        "url": media_url,
        "filename": fn,
        "size_mb": size_mb,
    })


@app.get("/api/admin/media")
def api_admin_media(
    request: Request,
    page: int = 1,
    per_page: int = 50,
    q: str = "",
    refresh: int = 0,
):
    if not is_authenticated(request):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)

    origin_url = get_origin(request)
    if refresh == 1 or db.get_media_index_stats()["total_count"] == 0:
        _sync_media_index_from_s3(origin_url=origin_url, force_refresh=(refresh == 1))

    return JSONResponse(
        db.query_media_index(page=page, per_page=per_page, q=q, origin_url=origin_url)
    )


@app.post("/api/media/delete")
async def api_media_delete_form(
    request: Request,
    filename: str = Form(""),
    type: str = Form(""),
    x_api_key: str | None = Header(default=None),
):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return Response("دسترسی غیرمجاز", status_code=401)
    is_img = True if type == "image" else (False if type == "video" else None)
    if filename:
        s3.delete_media(filename, is_image=is_img)
        db.delete_media_index_item(
            filename,
            media_type=("image" if is_img is True else ("video" if is_img is False else None)),
        )
    return RedirectResponse(url="/dashboard?tab=media", status_code=303)


@app.post("/api/media/delete/{filename_raw:path}")
@app.delete("/api/media/delete/{filename_raw:path}")
def api_media_delete_path(filename_raw: str, request: Request, x_api_key: str | None = Header(default=None)):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)
    fn = unquote(filename_raw)
    s3.delete_media(fn, is_image=None)
    db.delete_media_index_item(fn, media_type=None)
    return JSONResponse({"success": True, "message": "رسانه حذف شد."})


@app.post("/api/media/copy")
async def api_media_copy(
    request: Request,
    x_api_key: str | None = Header(default=None),
):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)

    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:media:{ip}", limit=180, window_seconds=60)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد درخواست‌های رسانه بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")

    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    src_fn = str(payload.get("src_filename") or "").strip()
    dst_fn = str(payload.get("dst_filename") or "").strip()
    for fn_val in (src_fn, dst_fn):
        if not fn_val or ".." in fn_val or "/" in fn_val or "\\" in fn_val:
            return JSONResponse({"success": False, "detail": "نام فایل نامعتبر است."}, status_code=400)

    raw_is_img = payload.get("is_image")
    is_img_hint = None
    if isinstance(raw_is_img, bool):
        is_img_hint = raw_is_img
    elif raw_is_img is not None and str(raw_is_img).strip() != "":
        is_img_hint = str(raw_is_img).strip().lower() in ("1", "true", "yes")

    raw_del = payload.get("delete_source", False)
    if isinstance(raw_del, bool):
        delete_source = raw_del
    elif raw_del is None:
        delete_source = False
    else:
        delete_source = str(raw_del).strip().lower() in ("1", "true", "yes")

    is_image, ctype = _resolve_media_type_and_mime(
        dst_fn,
        is_image_hint=is_img_hint,
        content_type_hint=str(payload.get("content_type") or ""),
    )

    try:
        res = s3.copy_media(
            src_fn,
            dst_fn,
            is_image=is_image,
            content_type=ctype,
            delete_source=delete_source,
        )
    except RuntimeError as exc:
        return JSONResponse({"success": False, "detail": str(exc)}, status_code=503)
    except FileNotFoundError:
        return JSONResponse({"success": False, "detail": "فایل مبدا یافت نشد."}, status_code=404)

    media_type = "image" if is_image else "video"
    size_mb = round(res["size"] / (1024 * 1024), 2)
    db.upsert_media_index_item(
        filename=dst_fn,
        media_type=media_type,
        title_fa=resolve_exercise_title(dst_fn),
        file_size_mb=size_mb,
        upload_date=datetime.now(timezone.utc).isoformat(),
        upload_shamsi=to_shamsi(),
    )
    if res["deleted_source"]:
        db.delete_media_index_item(src_fn, media_type=media_type)

    origin = get_origin(request)
    return JSONResponse({
        "success": True,
        "src_filename": src_fn,
        "dst_filename": dst_fn,
        "url": f"{origin}/{media_type}/{dst_fn}",
        "deleted_source": res["deleted_source"],
        "size_mb": size_mb,
    })


MEDIA_CACHE_HEADERS = {"Cache-Control": "public, max-age=86400, stale-while-revalidate=604800"}


@app.api_route("/video/{filename_raw:path}", methods=["GET", "HEAD"])
def serve_video(filename_raw: str, request: Request):
    fn = unquote(filename_raw)
    ext = fn.split(".")[-1].lower() if "." in fn else ""
    if ext in ("jpg", "jpeg", "png", "webp", "bmp", "gif"):
        return RedirectResponse(url=f"/image/{fn}", status_code=302, headers=MEDIA_CACHE_HEADERS)

    accept = request.headers.get("accept", "")
    is_raw = (
        request.query_params.get("raw") == "1"
        or request.query_params.get("download") == "1"
        or request.method == "HEAD"
        or ("text/html" not in accept and len(accept) > 0 and "play" not in request.query_params)
    )
    arvan_url = s3.get_public_media_url(fn, is_image=False)
    if is_raw:
        return RedirectResponse(url=arvan_url, status_code=302, headers=MEDIA_CACHE_HEADERS)

    title = resolve_exercise_title(fn, request.query_params.get("title"))
    return HTMLResponse(
        content=render_video_player(title=title, stream_url=arvan_url, filename=fn),
        headers=MEDIA_CACHE_HEADERS,
    )


@app.api_route("/image/{filename_raw:path}", methods=["GET", "HEAD"])
def serve_image(filename_raw: str, request: Request):
    fn = unquote(filename_raw)
    accept = request.headers.get("accept", "")
    is_raw = (
        request.query_params.get("raw") == "1"
        or request.query_params.get("download") == "1"
        or request.method == "HEAD"
        or ("text/html" not in accept and len(accept) > 0 and "play" not in request.query_params)
    )
    arvan_url = s3.get_public_media_url(fn, is_image=True)
    if is_raw:
        return RedirectResponse(url=arvan_url, status_code=302, headers=MEDIA_CACHE_HEADERS)

    title = resolve_exercise_title(fn, request.query_params.get("title"))
    return HTMLResponse(
        content=render_image_viewer(title=title, image_url=arvan_url),
        headers=MEDIA_CACHE_HEADERS,
    )


# ------------------------------------------------------------------
# SMS Management Endpoints (PostgreSQL + SMS.ir)
# ------------------------------------------------------------------
@app.post("/api/admin/sms/recharge")
async def api_admin_sms_recharge(request: Request, x_api_key: str | None = Header(default=None)):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)

    ctype = request.headers.get("content-type", "")
    if "application/json" in ctype:
        body = await request.json()
        phone_raw = body.get("phone", "")
        trainer_name = body.get("trainer_name", "مربی")
        amount_raw = body.get("amount", 0)
    else:
        form = await request.form()
        phone_raw = form.get("phone", "")
        trainer_name = form.get("trainer_name", "مربی")
        amount_raw = form.get("amount", 0)

    p = clean_phone(phone_raw)
    try:
        amount = int(normalize_persian_digits(amount_raw or "0"))
    except ValueError:
        amount = 0

    if not p or amount <= 0 or amount > 1000000:
        return JSONResponse({"success": False, "detail": "اطلاعات مربی یا تعداد پیامک نامعتبر است."}, status_code=400)

    acc = db.get_sms_account(p) or {
        "phone": p,
        "trainer_name": trainer_name or "مربی",
        "remaining": 0,
        "total_credited": 0,
        "total_used": 0,
        "status": "active",
        "registered_at_shamsi": to_shamsi(),
    }
    if trainer_name and trainer_name != "مربی":
        acc["trainer_name"] = trainer_name
    acc["remaining"] = int(acc.get("remaining", 0)) + amount
    acc["total_credited"] = int(acc.get("total_credited", 0)) + amount
    acc["last_recharge_shamsi"] = to_shamsi()
    acc["status"] = "active"
    db.upsert_sms_account(acc)

    if x_api_key or "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"success": True, "message": "شارژ پیامک با موفقیت انجام شد.", "remaining": acc["remaining"]})
    return RedirectResponse(url="/dashboard?tab=messages&recharged=1", status_code=303)


@app.get("/api/admin/sms-logs")
def api_admin_sms_logs(
    request: Request,
    trainer_phone: str = "",
    q: str = "",
    page: int = 1,
    per_page: int = 50,
):
    if not is_authenticated(request):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)
    raw_tp = (trainer_phone or "").strip()
    tp = (clean_phone(raw_tp) or raw_tp) if raw_tp else ""
    return JSONResponse(
        db.query_sms_logs(trainer_phone=tp, q=q, page=page, per_page=per_page)
    )


@app.post("/api/admin/sms/delete/{phone_raw}")
def api_admin_sms_delete(phone_raw: str, request: Request, x_api_key: str | None = Header(default=None)):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)
    p = clean_phone(phone_raw)
    if p:
        db.delete_sms_account(p)
    if x_api_key or "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"success": True, "message": "حساب پیامکی مربی با موفقیت حذف شد."})
    return RedirectResponse(url="/dashboard?tab=messages", status_code=303)


@app.get("/api/sms/balance")
def api_sms_balance(request: Request, phone: str = "", trainer_name: str = "", gym_name: str = ""):
    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:sms:pub:{ip}", limit=20, window_seconds=60)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد استعلام‌های پیامک بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")

    p = clean_phone(phone)
    if not p:
        return JSONResponse({"success": False, "detail": "شماره موبایل مربی ارسال نشده است."}, status_code=400)

    acc = db.get_sms_account(p)
    if not acc:
        ok_acc, retry_acc = db.check_and_hit_rate_limit(f"rl:sms:newacc:{ip}", limit=10, window_seconds=3600)
        if not ok_acc:
            return _rate_limit_json(retry_acc, f"سقف ساخت حساب جدید از این آی‌پی پر شده است. لطفاً {retry_acc} ثانیه دیگر تلاش کنید.")
        acc = {
            "phone": p,
            "trainer_name": trainer_name or "مربی باشگاه",
            "gym_name": gym_name or "نرم‌افزار مدیریت ورزشی نِمُو",
            "remaining": 0,
            "total_credited": 0,
            "total_used": 0,
            "status": "pending",
            "registered_at_shamsi": to_shamsi(),
            "last_recharge_shamsi": "-",
        }
        db.upsert_sms_account(acc)
    elif trainer_name and trainer_name not in ("مربی", "مدیر سیستم") and acc.get("trainer_name") != trainer_name:
        acc["trainer_name"] = trainer_name
        db.upsert_sms_account(acc)

    rem = int(acc.get("remaining", 0) or 0)
    tot = int(acc.get("total_credited", 0) or 0)
    status = "active" if rem > 0 else ("pending" if tot == 0 else "depleted")
    return JSONResponse({
        "success": True,
        "phone": acc["phone"],
        "trainer_name": acc.get("trainer_name", ""),
        "remaining": rem,
        "total_credited": tot,
        "total_used": int(acc.get("total_used", 0) or 0),
        "status": status,
        "last_recharge_shamsi": acc.get("last_recharge_shamsi", "-"),
    })


@app.post("/api/sms/register")
async def api_sms_register(request: Request):
    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:sms:pub:{ip}", limit=20, window_seconds=60)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد درخواست‌های ثبت‌نام پیامک بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")

    body = await request.json()
    p = clean_phone(body.get("phone", ""))
    if not p:
        return JSONResponse({"success": False, "detail": "شماره موبایل نامعتبر است."}, status_code=400)
    tname = body.get("trainer_name") or "مربی باشگاه"
    gname = body.get("gym_name") or "نرم‌افزار مدیریت ورزشی نِمُو"
    acc = db.get_sms_account(p)
    if not acc:
        ok_acc, retry_acc = db.check_and_hit_rate_limit(f"rl:sms:newacc:{ip}", limit=10, window_seconds=3600)
        if not ok_acc:
            return _rate_limit_json(retry_acc, f"سقف ساخت حساب جدید از این آی‌پی پر شده است. لطفاً {retry_acc} ثانیه دیگر تلاش کنید.")
        acc = {
            "phone": p, "trainer_name": tname, "gym_name": gname,
            "remaining": 0, "total_credited": 0, "total_used": 0,
            "status": "pending", "registered_at_shamsi": to_shamsi(), "last_recharge_shamsi": "-",
        }
        db.upsert_sms_account(acc)
    elif tname and acc.get("trainer_name") != tname:
        acc["trainer_name"] = tname
        db.upsert_sms_account(acc)

    return JSONResponse({
        "success": True,
        "phone": p,
        "trainer_name": acc.get("trainer_name", tname),
        "remaining": acc.get("remaining", 0),
        "status": "active" if (acc.get("remaining", 0) or 0) > 0 else "pending",
        "message": "مشخصات شما با موفقیت در سامانه پیامکی ثبت شد.",
    })


async def dispatch_sms_core(
    trainer_phone: str,
    recipient: str,
    *,
    template_id=None,
    parameters=None,
    message_text: str = "",
    trainer_name: str = "مربی",
    member_name: str = "ورزشکار",
    msg_type: str = "custom",
) -> dict:
    """Reusable SMS dispatch with atomic credit reservation, refund on failure, and logging."""
    p = clean_phone(trainer_phone)
    rec = normalize_iran_mobile(recipient) or clean_phone(recipient)
    if not p or not rec:
        return {
            "success": False,
            "remaining": 0,
            "detail": "شماره فرستنده یا گیرنده نامعتبر است.",
            "low_credit": False,
        }

    ok_deduct, rem_after = db.deduct_sms_credit_atomic(p)
    if not ok_deduct:
        return {
            "success": False,
            "remaining": 0,
            "detail": "اعتبار بسته پیامک شما به پایان رسیده است. جهت خرید یا شارژ مجدد با مدیریت تماس بگیرید.",
            "low_credit": True,
        }

    sms_success = False
    sms_detail = ""
    params_list = parameters or []

    if SMS_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if template_id:
                    sanitized_params = [
                        {
                            "name": str(param.get("name", "")).strip(),
                            "value": str(param.get("value") if param.get("value") not in (None, "") else "-").strip(),
                        }
                        for param in params_list
                        if isinstance(param, dict)
                    ]
                    res = await client.post(
                        "https://api.sms.ir/v1/send/verify",
                        headers={"Content-Type": "application/json", "Accept": "application/json", "X-API-KEY": SMS_API_KEY},
                        json={"mobile": rec, "templateId": int(template_id), "parameters": sanitized_params},
                    )
                    rj = res.json()
                    if res.status_code == 200 and rj.get("status") in (1, 200):
                        sms_success = True
                        sms_detail = "ارسال موفق از طریق الگوی خدماتی SMS.ir"
                    else:
                        sms_detail = rj.get("message") or f"خطای درگاه پیامک: {res.status_code}"
                else:
                    res = await client.post(
                        "https://api.sms.ir/v1/send/bulk",
                        headers={"Content-Type": "application/json", "Accept": "application/json", "X-API-KEY": SMS_API_KEY},
                        json={"lineNumber": SMS_LINE_NUMBER, "messageText": message_text, "mobiles": [rec]},
                    )
                    rj = res.json()
                    if res.status_code == 200 and rj.get("status") in (1, 200):
                        sms_success = True
                        sms_detail = "ارسال موفق پیامک متنی"
                    else:
                        sms_detail = rj.get("message") or f"خطای خط پیامک: {res.status_code}"
        except Exception as exc:
            sms_detail = f"خطا در اتصال به درگاه پیامک: {exc}"
    else:
        sms_success = True
        sms_detail = "ارسال آزمایشی موفق (شبیه‌ساز پیامک فعال است - SMS_API_KEY تنظیم نشده)"

    if sms_success:
        db.add_sms_log({
            "id": f"sms_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}",
            "date_shamsi": to_shamsi(),
            "trainer_name": trainer_name or "مربی",
            "trainer_phone": p,
            "recipient": rec,
            "member_name": member_name or "ورزشکار",
            "type": msg_type or "custom",
            "detail": sms_detail,
        })
        return {
            "success": True,
            "remaining": rem_after,
            "detail": sms_detail,
            "low_credit": False,
        }

    refunded_rem = db.refund_sms_credit_atomic(p)
    return {
        "success": False,
        "remaining": refunded_rem,
        "detail": sms_detail or "ارسال پیامک با خطا مواجه شد.",
        "low_credit": False,
    }


telegram_bot.set_sms_dispatcher(dispatch_sms_core)


@app.post("/api/sms/send")
async def api_sms_send(request: Request, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)

    body = await request.json()
    p = clean_phone(body.get("phone", ""))
    recipient = clean_phone(body.get("recipient", ""))
    if recipient.startswith("0098"):
        recipient = "0" + recipient[4:]
    elif recipient.startswith("98") and len(recipient) == 12:
        recipient = "0" + recipient[2:]
    elif recipient.startswith("9") and len(recipient) == 10:
        recipient = "0" + recipient

    if not p or not recipient:
        return JSONResponse({"success": False, "detail": "شماره فرستنده یا گیرنده نامعتبر است."}, status_code=400)

    template_id = body.get("template_id")
    parameters = body.get("parameters") or []
    message_text = body.get("message_text") or ""
    trainer_name = body.get("trainer_name") or "مربی"
    member_name = body.get("member_name") or "ورزشکار"
    msg_type = body.get("type") or "custom"

    ip = get_client_ip(request)
    is_otp = (str(msg_type).strip().lower() == "otp") or (str(template_id or "").strip() == "585804")
    if is_otp:
        ok_rl, retry = _enforce_rate_limits([
            (f"rl:otp:rec:60s:{recipient}", 1, 60),
            (f"rl:otp:rec:1h:{recipient}", 10, 3600),
            (f"rl:otp:ip:1h:{ip}", 15, 3600),
        ])
        if not ok_rl:
            return _rate_limit_json(retry, f"درخواست کد تایید بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")
    else:
        ok_rl, retry = _enforce_rate_limits([
            (f"rl:sms:dup:{recipient}:{msg_type}", 1, 60),
            (f"rl:sms:tr:{p}", 30, 60),
        ])
        if not ok_rl:
            return _rate_limit_json(retry, f"محدودیت ارسال پیامک فعال است. لطفاً {retry} ثانیه دیگر مجدداً تلاش کنید.")

    res = await dispatch_sms_core(
        p,
        recipient,
        template_id=template_id,
        parameters=parameters,
        message_text=message_text,
        trainer_name=trainer_name,
        member_name=member_name,
        msg_type=msg_type,
    )
    if res["low_credit"]:
        return JSONResponse({
            "success": False,
            "remaining": 0,
            "detail": res["detail"],
        }, status_code=402)
    if res["success"]:
        return JSONResponse({
            "success": True,
            "remaining": res["remaining"],
            "message": "پیامک با موفقیت ارسال شد.",
            "detail": res["detail"],
        })
    return JSONResponse({
        "success": False,
        "remaining": res["remaining"],
        "detail": res["detail"],
    }, status_code=502)


@app.get("/api/sms/history")
def api_sms_history(request: Request, phone: str = "", x_api_key: str | None = Header(default=None)):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)
    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:sms:hist:{ip}", limit=20, window_seconds=60)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد درخواست‌های تاریخچه پیامک بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")
    p = clean_phone(phone)
    logs = db.get_sms_logs(phone=p if p else None, limit=100)
    return JSONResponse({"success": True, "logs": logs})


# ------------------------------------------------------------------
# Zibal Online SMS Package Recharge Endpoints
# ------------------------------------------------------------------
@app.post("/api/discount/preview")
async def api_discount_preview(request: Request):
    ip = get_client_ip(request)
    ok_rl, retry = db.check_and_hit_rate_limit(f"rl:disc_prev:{ip}", limit=60, window_seconds=60)
    if not ok_rl:
        return _rate_limit_json(retry, f"تعداد بررسی‌های کد تخفیف بیش از حد مجاز است. لطفاً {retry} ثانیه دیگر تلاش کنید.")
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "valid": False, "message": "بدنه درخواست نامعتبر است."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"success": False, "valid": False, "message": "بدنه درخواست باید شیء JSON باشد."}, status_code=400)

    raw_code = str(body.get("code") or "")
    phone = normalize_iran_mobile(body.get("phone", ""))
    order_type = str(body.get("order_type") or "").strip().lower()
    try:
        orig_raw = normalize_persian_digits(body.get("original_toman") or 0)
        original_toman = int(float(orig_raw))
    except (ValueError, TypeError):
        original_toman = 0

    res = db.validate_discount_code(raw_code, phone, order_type, original_toman)
    return JSONResponse({"success": bool(res.get("valid")), **res})


@app.post("/api/sms/recharge/create")
async def api_sms_recharge_create(request: Request, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "detail": "بدنه درخواست نامعتبر است."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"success": False, "detail": "بدنه درخواست باید یک شیء JSON باشد."}, status_code=400)

    phone = normalize_iran_mobile(body.get("phone", ""))
    if not phone:
        return JSONResponse(
            {"success": False, "detail": "شماره موبایل واردشده معتبر نیست. (مثال: 09123456789)"},
            status_code=400,
        )

    sms_count = _parse_strict_sms_count(body.get("sms_count"))
    if sms_count is None:
        return JSONResponse(
            {
                "success": False,
                "detail": f"تعداد پیامک باید عدد صحیح بین {SMS_MIN_COUNT} تا {SMS_MAX_COUNT} باشد.",
            },
            status_code=400,
        )

    # Strictly compute pricing server-side; ignore any client-supplied amount/price fields.
    original_amount_toman = sms_count * SMS_UNIT_PRICE_TOMAN
    discount_code_raw = str(body.get("discount_code") or "").strip()
    applied_discount_code = ""
    discount_amount_toman = 0
    amount_toman = original_amount_toman

    if discount_code_raw:
        dres = db.validate_discount_code(discount_code_raw, phone, "sms", original_amount_toman)
        if not dres.get("valid"):
            return JSONResponse(
                {"success": False, "detail": dres.get("message") or "کد تخفیف معتبر نیست."},
                status_code=400,
            )
        applied_discount_code = str(dres.get("code") or "")
        discount_amount_toman = int(dres.get("discount_toman") or 0)
        amount_toman = int(dres.get("final_toman") or original_amount_toman)

    amount_rial = amount_toman * 10
    trainer_name = str(body.get("trainer_name") or "مربی").strip()[:120] or "مربی"
    order_id = f"sms_{uuid.uuid4().hex[:12]}"
    main_site_url = os.environ.get("MAIN_SITE_URL", "https://nemovapp.ir").strip().rstrip("/") or "https://nemovapp.ir"
    callback_url = f"{main_site_url}/sms/payment/callback"

    zibal = _get_zibal_client()
    ok, track_id, payment_url, err_msg = zibal.request_payment(
        amount_rial=amount_rial,
        callback_url=callback_url,
        description=f"شارژ {sms_count} پیامک خدماتی نِمو",
        mobile=phone,
    )
    if not ok or not track_id:
        return JSONResponse(
            {"success": False, "detail": err_msg or "امکان اتصال به درگاه پرداخت زیبال برقرار نشد."},
            status_code=502,
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    now_shamsi = to_shamsi()
    db.create_sms_recharge_order({
        "order_id": order_id,
        "phone": phone,
        "trainer_name": trainer_name,
        "sms_count": sms_count,
        "unit_price_toman": SMS_UNIT_PRICE_TOMAN,
        "amount_toman": amount_toman,
        "amount_rial": amount_rial,
        "track_id": str(track_id),
        "ref_id": "",
        "card_pan": "",
        "status": "pending",
        "credited": 0,
        "created_at": now_iso,
        "paid_at": "",
        "created_at_shamsi": now_shamsi,
        "paid_at_shamsi": "-",
        "discount_code": applied_discount_code,
        "original_amount_toman": original_amount_toman,
        "discount_amount_toman": discount_amount_toman,
    })

    return JSONResponse({
        "success": True,
        "order_id": order_id,
        "track_id": str(track_id),
        "payment_url": payment_url,
        "sms_count": sms_count,
        "unit_price_toman": SMS_UNIT_PRICE_TOMAN,
        "amount_toman": amount_toman,
        "amount_rial": amount_rial,
        "discount_code": applied_discount_code,
        "original_amount_toman": original_amount_toman,
        "discount_amount_toman": discount_amount_toman,
    })


@app.get("/sms/payment/callback", response_class=HTMLResponse)
def sms_payment_callback(
    request: Request,
    trackId: str = "",
    success: str = "",
    status: str = "",
):
    clean_track_id = (trackId or request.query_params.get("track_id", "")).strip()
    order = db.get_sms_recharge_order(track_id=clean_track_id) if clean_track_id else None
    if not order:
        return HTMLResponse(
            content=render_sms_payment_receipt(
                state="error",
                title="سفارش یافت نشد",
                message="تراکنش با این شناسه پیگیری در سامانه یافت نشد.",
                track_id=clean_track_id,
            ),
            status_code=404,
        )

    if int(order.get("credited") or 0) == 1:
        acc = db.get_sms_account(order["phone"])
        current_balance = int((acc or {}).get("remaining") or 0)
        return HTMLResponse(
            content=render_sms_payment_receipt(
                state="success",
                order=order,
                new_balance=current_balance,
                already_credited=True,
            ),
            status_code=200,
        )

    zibal = _get_zibal_client()
    expected_rial = int(order["amount_rial"])
    vres = zibal.verify_payment(clean_track_id, expected_rial)
    verified_ok = bool(isinstance(vres, dict) and vres.get("ok"))
    ref_id = str(vres.get("ref_id") or "") if isinstance(vres, dict) else ""
    card_pan = str(vres.get("card_pan") or "") if isinstance(vres, dict) else ""
    err_msg = str(vres.get("message") or "") if isinstance(vres, dict) else ""

    if not verified_ok and hasattr(zibal, "inquiry_payment"):
        try:
            inq = zibal.inquiry_payment(clean_track_id)
        except Exception:
            inq = None
        if isinstance(inq, dict) and inq.get("ok") and inq.get("paid"):
            inq_amount = inq.get("amount")
            if inq_amount is None or int(inq_amount) == expected_rial:
                verified_ok = True
                ref_id = ref_id or str(inq.get("ref_id") or "")
                card_pan = card_pan or str(inq.get("card_pan") or "")

    if verified_ok:
        paid_at_iso = datetime.now(timezone.utc).isoformat()
        paid_at_shamsi = to_shamsi()
        credited_now, new_balance, updated_order = db.mark_sms_recharge_paid_atomic(
            order_id=order["order_id"],
            ref_id=ref_id,
            card_pan=card_pan,
            paid_at=paid_at_iso,
            paid_at_shamsi=paid_at_shamsi,
        )
        final_order = updated_order or order
        if credited_now:
            disc_code = str(final_order.get("discount_code") or "").strip()
            if disc_code:
                telegram_hooks.redeem_discount_sync(
                    disc_code,
                    final_order["phone"],
                    "sms",
                    final_order["order_id"],
                    int(final_order.get("original_amount_toman") or final_order.get("amount_toman") or 0),
                    int(final_order.get("discount_amount_toman") or 0),
                    int(final_order.get("amount_toman") or 0),
                )
            telegram_hooks.notify_sale_event_sync(
                kind="sms",
                phone=final_order["phone"],
                trainer_name=final_order.get("trainer_name") or "مربی",
                order_id=final_order["order_id"],
                track_id=final_order.get("track_id") or "",
                ref_id=final_order.get("ref_id") or ref_id,
                sms_count=int(final_order.get("sms_count") or 0),
                amount_toman=int(final_order.get("amount_toman") or 0),
                original_amount_toman=int(final_order.get("original_amount_toman") or final_order.get("amount_toman") or 0),
                discount_amount_toman=int(final_order.get("discount_amount_toman") or 0),
                discount_code=disc_code,
                new_balance=new_balance,
                paid_at_shamsi=paid_at_shamsi,
            )
        return HTMLResponse(
            content=render_sms_payment_receipt(
                state="success",
                order=final_order,
                new_balance=new_balance,
                already_credited=(not credited_now),
            ),
            status_code=200,
        )

    db.mark_sms_recharge_failed(order["order_id"], status="failed")
    return HTMLResponse(
        content=render_sms_payment_receipt(
            state="failed",
            order=order,
            message=err_msg or "تراکنش در درگاه بانکی تایید نشد یا توسط کاربر لغو گردید.",
        ),
        status_code=200,
    )


@app.get("/api/sms/recharge/status")
def api_sms_recharge_status(
    order_id: str = "",
    track_id: str = "",
    x_api_key: str | None = Header(default=None),
):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)

    order = db.get_sms_recharge_order(order_id=order_id.strip(), track_id=track_id.strip())
    if not order:
        return JSONResponse({"success": False, "detail": "سفارش شارژ پیامک یافت نشد."}, status_code=404)

    if (
        str(order.get("status") or "") == "pending"
        and int(order.get("credited") or 0) == 0
        and order.get("track_id")
    ):
        zibal = _get_zibal_client()
        expected_rial = int(order["amount_rial"])
        inq = None
        if hasattr(zibal, "inquiry_payment"):
            try:
                inq = zibal.inquiry_payment(str(order["track_id"]))
            except Exception:
                inq = None
        if isinstance(inq, dict) and inq.get("ok") and inq.get("paid"):
            inq_amount = inq.get("amount")
            if inq_amount is None or int(inq_amount) == expected_rial:
                ref_id = str(inq.get("ref_id") or "")
                card_pan = str(inq.get("card_pan") or "")
                can_credit = bool(inq.get("verified"))
                if not can_credit and hasattr(zibal, "verify_payment"):
                    try:
                        vres = zibal.verify_payment(str(order["track_id"]), expected_rial)
                    except Exception:
                        vres = None
                    if isinstance(vres, dict) and vres.get("ok"):
                        can_credit = True
                        ref_id = str(vres.get("ref_id") or ref_id)
                        card_pan = str(vres.get("card_pan") or card_pan)
                if can_credit:
                    paid_at_iso = datetime.now(timezone.utc).isoformat()
                    paid_at_shamsi = to_shamsi()
                    credited_now, credited_bal, updated = db.mark_sms_recharge_paid_atomic(
                        order_id=order["order_id"],
                        ref_id=ref_id,
                        card_pan=card_pan,
                        paid_at=paid_at_iso,
                        paid_at_shamsi=paid_at_shamsi,
                    )
                    if updated:
                        order = updated
                    if credited_now:
                        disc_code = str(order.get("discount_code") or "").strip()
                        if disc_code:
                            telegram_hooks.redeem_discount_sync(
                                disc_code,
                                order["phone"],
                                "sms",
                                order["order_id"],
                                int(order.get("original_amount_toman") or order.get("amount_toman") or 0),
                                int(order.get("discount_amount_toman") or 0),
                                int(order.get("amount_toman") or 0),
                            )
                        telegram_hooks.notify_sale_event_sync(
                            kind="sms",
                            phone=order["phone"],
                            trainer_name=order.get("trainer_name") or "مربی",
                            order_id=order["order_id"],
                            track_id=order.get("track_id") or "",
                            ref_id=order.get("ref_id") or ref_id,
                            sms_count=int(order.get("sms_count") or 0),
                            amount_toman=int(order.get("amount_toman") or 0),
                            original_amount_toman=int(order.get("original_amount_toman") or order.get("amount_toman") or 0),
                            discount_amount_toman=int(order.get("discount_amount_toman") or 0),
                            discount_code=disc_code,
                            new_balance=credited_bal,
                            paid_at_shamsi=paid_at_shamsi,
                        )

    acc = db.get_sms_account(order["phone"])
    new_balance = int((acc or {}).get("remaining") or 0)
    return JSONResponse({
        "success": True,
        "order_id": order["order_id"],
        "track_id": order.get("track_id") or "",
        "status": order.get("status") or "pending",
        "credited": int(order.get("credited") or 0),
        "sms_count": int(order.get("sms_count") or 0),
        "amount_toman": int(order.get("amount_toman") or 0),
        "ref_id": order.get("ref_id") or "",
        "new_balance": new_balance,
        "paid_at_shamsi": order.get("paid_at_shamsi") or "-",
    })


@app.get("/api/admin/sms/recharges")
def api_admin_sms_recharges(
    request: Request,
    limit: int = 100,
    phone: str = "",
    status: str = "",
    x_api_key: str | None = Header(default=None),
):
    if not (is_authenticated(request) or check_api_key(x_api_key)):
        return JSONResponse({"success": False, "detail": "دسترسی غیرمجاز"}, status_code=401)

    safe_limit = max(1, min(int(limit), 500))
    clean_p = (normalize_iran_mobile(phone) or clean_phone(phone)) if phone else ""
    clean_status = status.strip().lower() if status else ""
    items = db.list_sms_recharge_orders(limit=safe_limit, phone=clean_p, status=clean_status)
    paid_items = [it for it in items if str(it.get("status") or "").lower() == "paid"]
    summary = {
        "paid_count": len(paid_items),
        "total_sms_sold": sum(int(it.get("sms_count") or 0) for it in paid_items),
        "total_revenue_toman": sum(int(it.get("amount_toman") or 0) for it in paid_items),
    }
    return JSONResponse({
        "success": True,
        "items": items,
        "summary": summary,
    })


# ------------------------------------------------------------------
# Coach Wallet API Endpoints (Zibal Topup & Atomic SMS Purchase)
# ------------------------------------------------------------------
@app.get("/api/wallet/balance/{phone_raw}")
def api_wallet_balance(phone_raw: str, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    phone = normalize_iran_mobile(phone_raw)
    if not phone:
        return JSONResponse({"success": False, "detail": "شماره موبایل معتبر نیست."}, status_code=400)
    w = db.get_wallet_balance(phone)
    return JSONResponse({
        "success": True,
        "phone": phone,
        "balance_toman": int(w.get("balance_toman") or 0),
        "total_deposited_toman": int(w.get("total_deposited_toman") or 0),
        "total_spent_toman": int(w.get("total_spent_toman") or 0),
    })


@app.get("/api/wallet/transactions/{phone_raw}")
def api_wallet_transactions(
    phone_raw: str,
    limit: int = 50,
    x_api_key: str | None = Header(default=None),
):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    phone = normalize_iran_mobile(phone_raw)
    if not phone:
        return JSONResponse({"success": False, "detail": "شماره موبایل معتبر نیست."}, status_code=400)
    safe_limit = max(1, min(int(limit or 50), 200))
    w = db.get_wallet_balance(phone)
    items = db.list_wallet_transactions(phone, limit=safe_limit)
    return JSONResponse({
        "success": True,
        "phone": phone,
        "balance_toman": int(w.get("balance_toman") or 0),
        "items": items,
    })


@app.post("/api/wallet/topup/create")
async def api_wallet_topup_create(request: Request, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "detail": "بدنه درخواست نامعتبر است."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"success": False, "detail": "بدنه درخواست باید یک شیء JSON باشد."}, status_code=400)

    if str(body.get("discount_code") or "").strip():
        return JSONResponse(
            {"success": False, "detail": "کد تخفیف روی شارژ کیف پول قابل اعمال نیست."},
            status_code=400,
        )

    phone = normalize_iran_mobile(body.get("phone", ""))
    if not phone:
        return JSONResponse(
            {"success": False, "detail": "شماره موبایل واردشده معتبر نیست. (مثال: 09123456789)"},
            status_code=400,
        )

    amount_toman = _parse_strict_wallet_amount(body.get("amount_toman"))
    if amount_toman is None:
        return JSONResponse(
            {"success": False, "detail": "مبلغ شارژ کیف پول باید عدد صحیح بین ۱۰,۰۰۰ تا ۱,۰۰۰,۰۰۰ تومان باشد."},
            status_code=400,
        )

    trainer_name = str(body.get("trainer_name") or "مربی").strip()[:120] or "مربی"
    tx_id = f"wtx_{uuid.uuid4().hex[:12]}"
    main_site_url = os.environ.get("MAIN_SITE_URL", "https://nemovapp.ir").strip().rstrip("/") or "https://nemovapp.ir"
    callback_url = f"{main_site_url}/wallet/payment/callback"

    zibal = _get_zibal_client()
    ok, track_id, payment_url, err_msg = zibal.request_payment(
        amount_rial=amount_toman * 10,
        callback_url=callback_url,
        description=f"شارژ کیف پول نِمو ({amount_toman:,} تومان)",
        mobile=phone,
    )
    if not ok or not track_id:
        return JSONResponse(
            {"success": False, "detail": err_msg or "امکان اتصال به درگاه پرداخت زیبال برقرار نشد."},
            status_code=502,
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    now_shamsi = to_shamsi()
    db.create_wallet_topup_order({
        "tx_id": tx_id,
        "phone": phone,
        "trainer_name": trainer_name,
        "amount_toman": amount_toman,
        "track_id": str(track_id),
        "status": "pending",
        "description": "در انتظار تایید درگاه بانکی",
        "created_at": now_iso,
        "created_at_shamsi": now_shamsi,
    })
    return JSONResponse({
        "success": True,
        "tx_id": tx_id,
        "track_id": str(track_id),
        "payment_url": payment_url,
        "amount_toman": amount_toman,
    })


@app.get("/wallet/payment/callback", response_class=HTMLResponse)
def wallet_payment_callback(
    request: Request,
    trackId: str = "",
    success: str = "",
    status: str = "",
):
    clean_track_id = (trackId or request.query_params.get("track_id", "")).strip()
    tx = db.get_wallet_transaction(track_id=clean_track_id) if clean_track_id else None
    if not tx:
        return HTMLResponse(
            content=_render_wallet_receipt_html(state="error", track_id=clean_track_id),
            status_code=404,
        )

    if str(tx.get("status") or "") == "paid":
        w = db.get_wallet_balance(tx["phone"])
        return HTMLResponse(
            content=_render_wallet_receipt_html(
                state="success",
                tx=tx,
                new_balance=int(w.get("balance_toman") or 0),
                already_credited=True,
            ),
            status_code=200,
        )

    zibal = _get_zibal_client()
    expected_rial = int(tx["amount_toman"]) * 10
    vres = zibal.verify_payment(clean_track_id, expected_rial)
    verified_ok = bool(isinstance(vres, dict) and vres.get("ok"))
    ref_id = str(vres.get("ref_id") or "") if isinstance(vres, dict) else ""
    card_pan = str(vres.get("card_pan") or "") if isinstance(vres, dict) else ""
    err_msg = str(vres.get("message") or "") if isinstance(vres, dict) else ""

    if not verified_ok and hasattr(zibal, "inquiry_payment"):
        try:
            inq = zibal.inquiry_payment(clean_track_id)
        except Exception:
            inq = None
        if isinstance(inq, dict) and inq.get("ok") and inq.get("paid"):
            inq_amount = inq.get("amount")
            if inq_amount is None or int(inq_amount) == expected_rial:
                verified_ok = True
                ref_id = ref_id or str(inq.get("ref_id") or "")
                card_pan = card_pan or str(inq.get("card_pan") or "")

    if verified_ok:
        paid_at_iso = datetime.now(timezone.utc).isoformat()
        paid_at_shamsi = to_shamsi()
        credited_now, new_bal, updated_tx = db.mark_wallet_topup_paid_atomic(
            tx_id=tx["tx_id"],
            ref_id=ref_id,
            card_pan=card_pan,
            paid_at=paid_at_iso,
            paid_at_shamsi=paid_at_shamsi,
        )
        final_tx = updated_tx or tx
        if credited_now:
            telegram_hooks.notify_sale_event_sync(
                kind="wallet_topup",
                phone=final_tx["phone"],
                trainer_name=final_tx.get("trainer_name") or "مربی",
                tx_id=final_tx["tx_id"],
                order_id=final_tx["tx_id"],
                track_id=final_tx.get("track_id") or "",
                ref_id=final_tx.get("ref_id") or ref_id,
                amount_toman=int(final_tx.get("amount_toman") or 0),
                new_balance=new_bal,
                paid_at_shamsi=paid_at_shamsi,
            )
        return HTMLResponse(
            content=_render_wallet_receipt_html(
                state="success",
                tx=final_tx,
                new_balance=new_bal,
                already_credited=(not credited_now),
            ),
            status_code=200,
        )

    db.mark_wallet_topup_failed(tx["tx_id"], status="failed")
    return HTMLResponse(
        content=_render_wallet_receipt_html(
            state="failed",
            tx=tx,
            message=err_msg or "تراکنش در درگاه بانکی تایید نشد یا لغو گردید.",
        ),
        status_code=200,
    )


@app.get("/api/wallet/topup/status")
def api_wallet_topup_status(
    tx_id: str = "",
    track_id: str = "",
    x_api_key: str | None = Header(default=None),
):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    tx = db.get_wallet_transaction(tx_id=tx_id.strip(), track_id=track_id.strip())
    if not tx:
        return JSONResponse({"success": False, "detail": "تراکنش شارژ کیف پول یافت نشد."}, status_code=404)

    if str(tx.get("status") or "") == "pending" and tx.get("track_id"):
        zibal = _get_zibal_client()
        expected_rial = int(tx["amount_toman"]) * 10
        inq = None
        if hasattr(zibal, "inquiry_payment"):
            try:
                inq = zibal.inquiry_payment(str(tx["track_id"]))
            except Exception:
                inq = None
        if isinstance(inq, dict) and inq.get("ok") and inq.get("paid"):
            inq_amount = inq.get("amount")
            if inq_amount is None or int(inq_amount) == expected_rial:
                ref_id = str(inq.get("ref_id") or "")
                card_pan = str(inq.get("card_pan") or "")
                can_credit = bool(inq.get("verified"))
                if not can_credit and hasattr(zibal, "verify_payment"):
                    try:
                        vres = zibal.verify_payment(str(tx["track_id"]), expected_rial)
                    except Exception:
                        vres = None
                    if isinstance(vres, dict) and vres.get("ok"):
                        can_credit = True
                        ref_id = str(vres.get("ref_id") or ref_id)
                        card_pan = str(vres.get("card_pan") or card_pan)
                if can_credit:
                    paid_at_iso = datetime.now(timezone.utc).isoformat()
                    paid_at_shamsi = to_shamsi()
                    credited_now, new_bal, updated = db.mark_wallet_topup_paid_atomic(
                        tx_id=tx["tx_id"],
                        ref_id=ref_id,
                        card_pan=card_pan,
                        paid_at=paid_at_iso,
                        paid_at_shamsi=paid_at_shamsi,
                    )
                    if updated:
                        tx = updated
                    if credited_now:
                        telegram_hooks.notify_sale_event_sync(
                            kind="wallet_topup",
                            phone=tx["phone"],
                            trainer_name=tx.get("trainer_name") or "مربی",
                            tx_id=tx["tx_id"],
                            order_id=tx["tx_id"],
                            track_id=tx.get("track_id") or "",
                            ref_id=tx.get("ref_id") or ref_id,
                            amount_toman=int(tx.get("amount_toman") or 0),
                            new_balance=new_bal,
                            paid_at_shamsi=paid_at_shamsi,
                        )

    w = db.get_wallet_balance(tx["phone"])
    return JSONResponse({
        "success": True,
        "tx_id": tx["tx_id"],
        "track_id": tx.get("track_id") or "",
        "status": tx.get("status") or "pending",
        "amount_toman": int(tx.get("amount_toman") or 0),
        "balance_toman": int(w.get("balance_toman") or 0),
        "ref_id": tx.get("ref_id") or "",
    })


@app.post("/api/sms/recharge/pay-wallet")
async def api_sms_recharge_pay_wallet(request: Request, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "detail": "بدنه درخواست نامعتبر است."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"success": False, "detail": "بدنه درخواست باید یک شیء JSON باشد."}, status_code=400)

    phone = normalize_iran_mobile(body.get("phone", ""))
    if not phone:
        return JSONResponse({"success": False, "detail": "شماره موبایل واردشده معتبر نیست."}, status_code=400)

    sms_count = _parse_strict_sms_count(body.get("sms_count"))
    if sms_count is None:
        return JSONResponse(
            {"success": False, "detail": f"تعداد پیامک باید عدد صحیح بین {SMS_MIN_COUNT} تا {SMS_MAX_COUNT} باشد."},
            status_code=400,
        )

    original_amount_toman = sms_count * SMS_UNIT_PRICE_TOMAN
    discount_code_raw = str(body.get("discount_code") or "").strip()
    applied_discount_code = ""
    discount_amount_toman = 0
    amount_toman = original_amount_toman

    if discount_code_raw:
        dres = db.validate_discount_code(discount_code_raw, phone, "sms", original_amount_toman)
        if not dres.get("valid"):
            return JSONResponse(
                {"success": False, "detail": dres.get("message") or "کد تخفیف معتبر نیست."},
                status_code=400,
            )
        applied_discount_code = str(dres.get("code") or "")
        discount_amount_toman = int(dres.get("discount_toman") or 0)
        amount_toman = int(dres.get("final_toman") or original_amount_toman)

    trainer_name = str(body.get("trainer_name") or "مربی").strip()[:120] or "مربی"
    res = db.pay_sms_package_from_wallet_atomic(
        phone=phone,
        trainer_name=trainer_name,
        sms_count=sms_count,
        amount_toman=amount_toman,
        discount_code=applied_discount_code,
        original_amount_toman=original_amount_toman,
        discount_amount_toman=discount_amount_toman,
    )
    if not res.get("ok"):
        deficit = int(res.get("deficit_toman") or 0)
        return JSONResponse(
            {
                "success": False,
                "error_code": res.get("error_code") or "INSUFFICIENT_WALLET_BALANCE",
                "wallet_balance_toman": int(res.get("wallet_balance_toman") or 0),
                "required_toman": int(res.get("required_toman") or amount_toman),
                "deficit_toman": deficit,
                "message": f"موجودی کیف پول کافی نیست. کسری: {deficit:,} تومان",
            },
            status_code=400,
        )

    if applied_discount_code:
        telegram_hooks.redeem_discount_sync(
            applied_discount_code,
            phone,
            "sms",
            str(res.get("order_id") or res.get("tx_id") or ""),
            original_amount_toman,
            discount_amount_toman,
            amount_toman,
        )

    telegram_hooks.notify_sale_event_sync(
        kind="sms",
        phone=phone,
        trainer_name=trainer_name,
        order_id=str(res.get("order_id") or ""),
        track_id=str(res.get("tx_id") or ""),
        ref_id="WALLET",
        sms_count=sms_count,
        amount_toman=amount_toman,
        original_amount_toman=original_amount_toman,
        discount_amount_toman=discount_amount_toman,
        discount_code=applied_discount_code,
        new_balance=int(res.get("new_sms_balance") or 0),
        paid_at_shamsi=str(res.get("paid_at_shamsi") or to_shamsi()),
    )

    return JSONResponse({
        "success": True,
        "sms_count": sms_count,
        "amount_toman": amount_toman,
        "new_sms_balance": int(res.get("new_sms_balance") or 0),
        "new_wallet_balance": int(res.get("wallet_balance_toman") or 0),
        "tx_id": str(res.get("tx_id") or ""),
        "discount_code": applied_discount_code,
        "original_amount_toman": original_amount_toman,
        "discount_amount_toman": discount_amount_toman,
    })


@app.post("/api/telegram/webhook")
async def api_telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    expected_secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
    provided_secret = (x_telegram_bot_api_secret_token or "").strip()
    if not expected_secret or not provided_secret or not hmac.compare_digest(provided_secret, expected_secret):
        return JSONResponse({"ok": False, "detail": "forbidden"}, status_code=403)
    try:
        update = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "detail": "invalid json"}, status_code=400)
    try:
        result = await telegram_bot.handle_update(update)
    except Exception as exc:
        print(f"[TELEGRAM] webhook handler error: {exc}", flush=True)
        return JSONResponse({"ok": True, "handled": False})
    return JSONResponse(result if isinstance(result, dict) else {"ok": True})


@app.post("/api/telegram/link-token")
async def api_telegram_link_token(request: Request, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "detail": "بدنه درخواست نامعتبر است."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"success": False, "detail": "بدنه درخواست باید یک شیء JSON باشد."}, status_code=400)

    phone = normalize_iran_mobile(body.get("phone", ""))
    if not phone:
        return JSONResponse(
            {"success": False, "detail": "شماره موبایل واردشده معتبر نیست."},
            status_code=400,
        )

    trainer_name = str(body.get("trainer_name") or "").strip()[:120]
    bot_username = os.environ.get("TELEGRAM_BOT_USERNAME", "nemovapp_bot").strip().lstrip("@") or "nemovapp_bot"
    tok_info = db.create_telegram_link_token(phone=phone, trainer_name=trainer_name, ttl_seconds=600)
    token = tok_info["token"]
    start_param = f"link_{token}"
    links = db.get_telegram_links_by_phone(phone)
    primary = links[0] if links else None
    return JSONResponse({
        "success": True,
        "token": token,
        "bot_username": bot_username,
        "deep_link": f"https://t.me/{bot_username}?start={start_param}",
        "start_param": start_param,
        "expires_in": int(tok_info.get("expires_in") or 600),
        "connected": bool(primary),
        "telegram_username": str(primary.get("telegram_username") or "") if primary else "",
        "full_name": str(primary.get("full_name") or "") if primary else "",
        "linked_at": str(primary.get("linked_at") or "") if primary else "",
    })


@app.get("/api/telegram/status")
def api_telegram_status(phone: str = "", x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    norm_phone = normalize_iran_mobile(phone)
    if not norm_phone:
        return JSONResponse(
            {"success": False, "detail": "شماره موبایل واردشده معتبر نیست."},
            status_code=400,
        )
    bot_username = os.environ.get("TELEGRAM_BOT_USERNAME", "nemovapp_bot").strip().lstrip("@") or "nemovapp_bot"
    links = db.get_telegram_links_by_phone(norm_phone)
    primary = links[0] if links else None
    return JSONResponse({
        "success": True,
        "phone": norm_phone,
        "connected": bool(primary),
        "telegram_username": str(primary.get("telegram_username") or "") if primary else "",
        "full_name": str(primary.get("full_name") or "") if primary else "",
        "linked_at": str(primary.get("linked_at") or "") if primary else "",
        "bot_username": bot_username,
    })


# ------------------------------------------------------------------
# Cloud Auto-SMS & Two-Way Member Sync Endpoints
# ------------------------------------------------------------------
@app.post("/api/sync/auto-sms-settings")
async def api_sync_auto_sms_settings(request: Request, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "detail": "بدنه درخواست نامعتبر است."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"success": False, "detail": "بدنه درخواست باید یک شیء JSON باشد."}, status_code=400)

    phone = normalize_iran_mobile(body.get("trainer_phone") or body.get("phone") or "")
    if not phone:
        return JSONResponse({"success": False, "detail": "شماره موبایل مربی نامعتبر است."}, status_code=400)

    push_local = bool(body.get("push_local", True))
    force = bool(body.get("force", False))
    settings_payload = body.get("settings") if isinstance(body.get("settings"), dict) else body
    setting_keys = (
        "trainer_name",
        "gym_name",
        "welcome_enabled",
        "birthday_enabled",
        "tuition_enabled",
        "tuition_days_ahead",
        "send_hour_tehran",
        "updated_at_utc",
    )
    filtered = {k: settings_payload[k] for k in setting_keys if k in settings_payload}
    # Allow top-level trainer_name/gym_name fallback when nested `settings` dict is passed.
    for meta_key in ("trainer_name", "gym_name"):
        if meta_key not in filtered and body.get(meta_key):
            filtered[meta_key] = body[meta_key]

    if push_local and filtered:
        settings = db.upsert_coach_auto_sms_settings(phone, filtered, force=force)
    else:
        settings = db.get_coach_auto_sms_settings(phone)

    return JSONResponse({
        "success": True,
        "trainer_phone": phone,
        "settings": settings,
    })


@app.post("/api/sync/members")
async def api_sync_members(request: Request, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "detail": "بدنه درخواست نامعتبر است."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"success": False, "detail": "بدنه درخواست باید یک شیء JSON باشد."}, status_code=400)

    phone = normalize_iran_mobile(body.get("trainer_phone") or body.get("phone") or "")
    if not phone:
        return JSONResponse({"success": False, "detail": "شماره موبایل مربی نامعتبر است."}, status_code=400)

    incoming = body.get("members")
    if incoming is None:
        incoming = []
    if not isinstance(incoming, list):
        return JSONResponse({"success": False, "detail": "فیلد members باید یک آرایه باشد."}, status_code=400)

    acked_raw = body.get("acked_tuition_event_ids")
    if acked_raw is not None:
        if not isinstance(acked_raw, list):
            return JSONResponse({"success": False, "detail": "فیلد acked_tuition_event_ids باید یک آرایه باشد."}, status_code=400)
        acked_ids = [str(item).strip() for item in acked_raw if item is not None and str(item).strip()]
        if acked_ids:
            db.ack_tuition_events(phone, acked_ids)

    since_utc = str(body.get("since_utc") or "").strip()
    result = db.sync_coach_members(phone, incoming, since_utc=since_utc)
    pending_events = db.list_pending_tuition_events(phone)
    return JSONResponse({
        "success": True,
        "trainer_phone": phone,
        **result,
        "pending_tuition_events": pending_events,
        "server_time_utc": utc_now_iso(),
    })


@app.post("/api/sms/auto/trigger")
async def api_sms_auto_trigger(request: Request, x_api_key: str | None = Header(default=None)):
    if not check_api_key(x_api_key):
        return JSONResponse({"success": False, "detail": "کلید امنیتی سرور نامعتبر است."}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"success": False, "detail": "بدنه درخواست نامعتبر است."}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"success": False, "detail": "بدنه درخواست باید یک شیء JSON باشد."}, status_code=400)

    phone = normalize_iran_mobile(body.get("trainer_phone") or body.get("phone") or "")
    if not phone:
        return JSONResponse({"success": False, "detail": "شماره موبایل مربی نامعتبر است."}, status_code=400)

    force_now = bool(body.get("force_now", True))
    retry_failed = bool(body.get("retry_failed", False))
    result = await run_auto_sms_check_for_trainer(
        db,
        dispatch_sms_core,
        phone,
        force_now=force_now,
        retry_failed=retry_failed,
        bot_service=telegram_bot,
    )
    return JSONResponse(result)


cloud_app = app
try:
    from .asgi_router import HostDispatchASGI
except ImportError:
    from asgi_router import HostDispatchASGI

app = HostDispatchASGI(cloud_app)
telegram_bot._license_context_provider = lambda: app.get_license_app()


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8000"))
    workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
    uvicorn.run("main:app", host="0.0.0.0", port=port, workers=workers)
