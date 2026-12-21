"""Configuration, constants, and normalization helpers for nemov_license_server."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from typing import Any, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE_PATH = BASE_DIR / "license_local.db"
DEFAULT_DEV_KEY_PATH = BASE_DIR / ".dev_ed25519.key"

_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_PERSIAN_DIGIT_TRANS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def normalize_digits(text: str) -> str:
    """Converts Persian and Arabic-Indic numerals in text to ASCII digits."""
    return str(text or "").translate(_DIGIT_TRANS)


def to_persian_digits(text: Any) -> str:
    """Converts ASCII numerals to Persian digits for storefront display."""
    return str(text if text is not None else "").translate(_PERSIAN_DIGIT_TRANS)


def format_toman(amount: int) -> str:
    """Formats an integer Toman amount with Persian numerals and thousand separators."""
    return to_persian_digits(f"{int(amount):,}")


def to_shamsi(dt: Optional[datetime] = None, include_time: bool = True) -> str:
    """Converts a UTC/naive datetime to Iran Shamsi calendar string (UTC+3:30)."""
    base = as_utc(dt) if dt is not None else utc_now()
    iran_dt = base + timedelta(hours=3, minutes=30)
    g_y, g_m, g_d = iran_dt.year, iran_dt.month, iran_dt.day
    g_days_in_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    if (g_y % 4 == 0 and g_y % 100 != 0) or (g_y % 400 == 0):
        g_days_in_month[1] = 29
    gy = g_y - 1600
    gm = g_m - 1
    gd = g_d - 1
    g_day_no = 365 * gy + (gy + 3) // 4 - (gy + 99) // 100 + (gy + 399) // 400
    for i in range(gm):
        g_day_no += g_days_in_month[i]
    g_day_no += gd
    j_day_no = g_day_no - 79
    j_np = j_day_no // 12053
    j_day_no %= 12053
    jy = 979 + 33 * j_np + 4 * (j_day_no // 1461)
    j_day_no %= 1461
    if j_day_no >= 366:
        jy += (j_day_no - 1) // 365
        j_day_no = (j_day_no - 1) % 365
    jm, jd = 0, 0
    for i in range(11):
        days = 31 if i < 6 else 30
        if j_day_no < days:
            jm = i + 1
            jd = j_day_no + 1
            break
        j_day_no -= days
    if jm == 0:
        jm = 12
        jd = j_day_no + 1
    if include_time:
        return to_persian_digits(f"{jy}/{jm:02d}/{jd:02d} {iran_dt.hour:02d}:{iran_dt.minute:02d}")
    return to_persian_digits(f"{jy}/{jm:02d}/{jd:02d}")


def normalize_phone(raw: str) -> str:
    """Normalizes Iranian mobile numbers to `09XXXXXXXXX`, or returns empty string."""
    cleaned = normalize_digits(raw).strip()
    digits = "".join(ch for ch in cleaned if ch.isdigit())
    if digits.startswith("0098") and len(digits) == 14:
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    if len(digits) == 11 and digits.startswith("09"):
        return digits
    return ""


DEFAULT_ADMIN_SECRET_PATH = "/nemov-ops-console-private"
_RESERVED_PUBLIC_PREFIXES = (
    "/admin",
    "/api",
    "/static",
    "/checkout",
    "/dashboard",
    "/payment",
    "/faq",
    "/terms",
    "/privacy",
    "/contact",
    "/health",
    "/robots.txt",
)


def normalize_admin_path(raw: str) -> str:
    """Normalizes hidden admin URL prefix and prevents accidental exposure on `/admin` or public paths."""
    cleaned = "/" + (raw or "").strip().strip("/")
    lowered = cleaned.lower()
    if cleaned == "/" or any(
        lowered == prefix or lowered.startswith(prefix + "/")
        for prefix in _RESERVED_PUBLIC_PREFIXES
    ):
        return DEFAULT_ADMIN_SECRET_PATH
    return cleaned


def utc_now() -> datetime:
    """Returns timezone-aware current UTC datetime."""
    return datetime.now(timezone.utc)


def as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalizes naive (SQLite) or aware datetimes into timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


PERIOD_CATALOG: dict[str, dict[str, Any]] = {
    "monthly": {"title_fa": "ماهانه", "duration_days": 30},
    "quarterly": {"title_fa": "سه‌ماهه", "duration_days": 90},
    "semiannual": {"title_fa": "شش‌ماهه", "duration_days": 180},
    "annual": {"title_fa": "سالانه", "duration_days": 365},
}

DEFAULT_PLAN_SEEDS: list[dict[str, Any]] = [
    {
        "code": "bronze",
        "title_fa": "برنزی",
        "description_fa": "مناسب مربیان با ۱ دستگاه — مدیریت کامل ورزشکاران، برنامه تمرینی و غذایی و سینک آخرین وضعیت در سرور",
        "star_color": "bronze",
        "max_devices": 1,
        "sort_order": 1,
        "features": {
            "athletes_management": True,
            "workout_planner": True,
            "nutrition_planner": True,
            "templates_library": True,
            "pdf_standard": True,
            "local_backup": True,
            "cloud_sync_latest": True,
            "accounting": False,
            "excel_export": False,
            "health_record": False,
            "custom_branding": False,
            "cloud_backup_history": False,
            "cloud_media": False,
            "sms_panel": False,
        },
        "prices": {
            "monthly": {"price_toman": 999_000, "discount_percent": 0, "badge_text": ""},
            "quarterly": {"price_toman": 2_850_000, "discount_percent": 5, "badge_text": ""},
            "semiannual": {"price_toman": 5_390_000, "discount_percent": 10, "badge_text": ""},
            "annual": {"price_toman": 9_990_000, "discount_percent": 17, "badge_text": "۲ ماه رایگان"},
        },
    },
    {
        "code": "silver",
        "title_fa": "نقره‌ای",
        "description_fa": "انتخاب محبوب مربیان حرفه‌ای — تا ۲ دستگاه هم‌زمان + حسابداری، اکسل، پرونده سلامت و برندینگ اختصاصی باشگاه",
        "star_color": "silver",
        "max_devices": 2,
        "sort_order": 2,
        "features": {
            "athletes_management": True,
            "workout_planner": True,
            "nutrition_planner": True,
            "templates_library": True,
            "pdf_standard": True,
            "local_backup": True,
            "cloud_sync_latest": True,
            "accounting": True,
            "excel_export": True,
            "health_record": True,
            "custom_branding": True,
            "cloud_backup_history": False,
            "cloud_media": False,
            "sms_panel": False,
        },
        "prices": {
            "monthly": {"price_toman": 1_299_000, "discount_percent": 0, "badge_text": ""},
            "quarterly": {"price_toman": 3_650_000, "discount_percent": 6, "badge_text": ""},
            "semiannual": {"price_toman": 6_890_000, "discount_percent": 11, "badge_text": ""},
            "annual": {"price_toman": 12_990_000, "discount_percent": 17, "badge_text": "۲ ماه رایگان"},
        },
    },
    {
        "code": "gold",
        "title_fa": "طلایی",
        "description_fa": "کامل‌ترین نسخه نِمو — تا ۳ دستگاه هم‌زمان + بکاپ تاریخچه‌ای ابری، فضای مدیای ابری و پنل پیامک",
        "star_color": "gold",
        "max_devices": 3,
        "sort_order": 3,
        "features": {
            "athletes_management": True,
            "workout_planner": True,
            "nutrition_planner": True,
            "templates_library": True,
            "pdf_standard": True,
            "local_backup": True,
            "cloud_sync_latest": True,
            "accounting": True,
            "excel_export": True,
            "health_record": True,
            "custom_branding": True,
            "cloud_backup_history": True,
            "cloud_media": True,
            "sms_panel": True,
        },
        "prices": {
            "monthly": {"price_toman": 1_599_000, "discount_percent": 0, "badge_text": ""},
            "quarterly": {"price_toman": 4_450_000, "discount_percent": 7, "badge_text": ""},
            "semiannual": {"price_toman": 8_390_000, "discount_percent": 12, "badge_text": ""},
            "annual": {"price_toman": 15_990_000, "discount_percent": 17, "badge_text": "۲ ماه رایگان"},
        },
    },
]


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for the licensing server."""

    database_url: str
    ed25519_private_key_b64: str
    dev_key_path: Path
    session_secret_key: str
    sms_api_key: str
    sms_otp_template_id: int
    otp_dev_echo: bool
    trial_days: int = 5
    grace_days: int = 1
    max_device_switches_per_month: int = 5
    otp_expiry_seconds: int = 300
    otp_cooldown_seconds: int = 60
    otp_max_attempts: int = 5
    session_ttl_seconds: int = 30 * 86400
    offline_token_ttl_days: int = 366
    public_base_url: str = "https://nemovapp.ir/license"
    main_site_url: str = "https://nemovapp.ir"
    payment_gateway: str = "zibal"
    zibal_merchant_id: str = "zibal"
    zibal_sandbox: bool = True
    zarinpal_merchant_id: str = "00000000-0000-0000-0000-000000000000"
    zarinpal_sandbox: bool = True
    enamad_id: str = ""
    enamad_code: str = ""
    support_phone: str = "09336427711"
    support_email: str = "support@nemovapp.ir"
    support_telegram: str = "https://t.me/AqaSamadi"
    support_address: str = "مازندران، قائمشهر، خیابان بابل"
    support_postal_code: str = "4765935158"
    admin_secret_path: str = DEFAULT_ADMIN_SECRET_PATH
    admin_username: str = "abolfazl"
    admin_password: str = "NemovOwnerDev!2026"
    admin_password_hash: str = ""
    admin_totp_secret: str = ""
    admin_session_ttl_seconds: int = 8 * 3600


def load_settings(database_url: Optional[str] = None) -> Settings:
    """Builds runtime Settings from environment variables with safe defaults."""
    resolved_db = (database_url or os.environ.get("DATABASE_URL", "")).strip()
    if not resolved_db:
        resolved_db = f"sqlite:///{DEFAULT_SQLITE_PATH}"

    return Settings(
        database_url=resolved_db,
        ed25519_private_key_b64=os.environ.get("LICENSE_ED25519_PRIVATE_KEY_B64", "").strip(),
        dev_key_path=Path(os.environ.get("LICENSE_DEV_KEY_PATH", str(DEFAULT_DEV_KEY_PATH))),
        session_secret_key=(
            os.environ.get("SESSION_SECRET_KEY", "").strip()
            or "nemov_dev_session_secret_change_in_production"
        ),
        sms_api_key=os.environ.get("SMS_API_KEY", "").strip(),
        sms_otp_template_id=int(os.environ.get("SMS_OTP_TEMPLATE_ID", "585804")),
        otp_dev_echo=os.environ.get("OTP_DEV_ECHO", "").strip().lower() in ("1", "true", "yes"),
        trial_days=int(os.environ.get("TRIAL_DAYS", "5")),
        grace_days=int(os.environ.get("GRACE_DAYS", "1")),
        max_device_switches_per_month=int(os.environ.get("MAX_DEVICE_SWITCHES_PER_MONTH", "5")),
        otp_expiry_seconds=int(os.environ.get("OTP_EXPIRY_SECONDS", "300")),
        otp_cooldown_seconds=int(os.environ.get("OTP_COOLDOWN_SECONDS", "60")),
        public_base_url=(os.environ.get("PUBLIC_BASE_URL", "https://nemovapp.ir/license").strip().rstrip("/")),
        main_site_url=(os.environ.get("MAIN_SITE_URL", "https://nemovapp.ir").strip().rstrip("/")),
        payment_gateway=(
            "zarinpal"
            if os.environ.get("PAYMENT_GATEWAY", "zibal").strip().lower() == "zarinpal"
            else "zibal"
        ),
        zibal_merchant_id=(os.environ.get("ZIBAL_MERCHANT_ID", "").strip() or "zibal"),
        zibal_sandbox=os.environ.get("ZIBAL_SANDBOX", "true").strip().lower() in ("1", "true", "yes"),
        zarinpal_merchant_id=(
            os.environ.get("ZARINPAL_MERCHANT_ID", "").strip()
            or "00000000-0000-0000-0000-000000000000"
        ),
        zarinpal_sandbox=os.environ.get("ZARINPAL_SANDBOX", "true").strip().lower() in ("1", "true", "yes"),
        enamad_id=os.environ.get("ENAMAD_ID", "").strip(),
        enamad_code=os.environ.get("ENAMAD_CODE", "").strip(),
        support_phone=os.environ.get("SUPPORT_PHONE", "09336427711").strip(),
        support_email=os.environ.get("SUPPORT_EMAIL", "support@nemovapp.ir").strip(),
        support_telegram=os.environ.get("SUPPORT_TELEGRAM", "https://t.me/AqaSamadi").strip(),
        support_address=(
            os.environ.get("SUPPORT_ADDRESS", "مازندران، قائمشهر، خیابان بابل").strip()
            or "مازندران، قائمشهر، خیابان بابل"
        ),
        support_postal_code=(
            os.environ.get("SUPPORT_POSTAL_CODE", "4765935158").strip()
            or "4765935158"
        ),
        admin_secret_path=normalize_admin_path(os.environ.get("ADMIN_SECRET_PATH", "")),
        admin_username=(os.environ.get("ADMIN_USERNAME", "abolfazl").strip() or "abolfazl"),
        admin_password=os.environ.get("ADMIN_PASSWORD", "NemovOwnerDev!2026"),
        admin_password_hash=os.environ.get("ADMIN_PASSWORD_HASH", "").strip(),
        admin_totp_secret=os.environ.get("ADMIN_TOTP_SECRET", "").strip(),
        admin_session_ttl_seconds=int(os.environ.get("ADMIN_SESSION_TTL_SECONDS", str(8 * 3600))),
    )
