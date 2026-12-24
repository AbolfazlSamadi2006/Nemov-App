"""Core licensing business logic: auth, 5-day Gold trial, Ed25519 tokens, devices, and expiry states."""

from datetime import datetime, timedelta
import json
import math
import secrets
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .config import (
    PERIOD_CATALOG,
    Settings,
    as_utc,
    normalize_digits,
    normalize_phone,
    to_shamsi,
    utc_now,
)
from .crypto import (
    Ed25519KeyManager,
    create_session_token,
    hash_hwid,
    hash_otp,
    hash_password,
    verify_password,
)
from .models import (
    Account,
    Device,
    DeviceSwitchLog,
    OtpCode,
    Payment,
    Plan,
    PlanPrice,
    RateLimitEntry,
    Subscription,
    TrialClaim,
)
from .sms_client import SmsSender
from .zibal import PaymentGateway


class ServiceError(Exception):
    """Structured domain exception mapped to consistent JSON HTTP error responses."""

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        extra: Optional[dict[str, Any]] = None,
    ):
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.extra = extra or {}


_READONLY_FEATURES: dict[str, bool] = {
    "athletes_management": False,
    "workout_planner": False,
    "nutrition_planner": False,
    "templates_library": False,
    "pdf_standard": False,
    "local_backup": False,
    "cloud_sync_latest": False,
    "accounting": False,
    "excel_export": False,
    "health_record": False,
    "custom_branding": False,
    "cloud_backup_history": False,
    "cloud_media": False,
    "sms_panel": False,
}


def check_rate_limit(
    session: Session,
    rl_key: str,
    limit: int,
    window_seconds: int,
    now: Optional[datetime] = None,
) -> tuple[bool, int]:
    """Increments DB-backed rate limit bucket and returns `(allowed, retry_after_seconds)`."""
    ts_now = as_utc(now) or utc_now()
    entry = session.get(RateLimitEntry, rl_key)
    if entry is None:
        session.add(
            RateLimitEntry(
                rl_key=rl_key,
                hits=1,
                window_reset_at=ts_now + timedelta(seconds=window_seconds),
            )
        )
        session.commit()
        return True, 0

    reset_at = as_utc(entry.window_reset_at)
    if reset_at is None or ts_now >= reset_at:
        entry.hits = 1
        entry.window_reset_at = ts_now + timedelta(seconds=window_seconds)
        session.commit()
        return True, 0

    if entry.hits >= limit:
        retry = max(1, math.ceil((reset_at - ts_now).total_seconds()))
        return False, retry

    entry.hits += 1
    session.commit()
    return True, 0


def enforce_rate_limits(
    session: Session,
    checks: list[tuple[str, int, int]],
    now: Optional[datetime] = None,
) -> tuple[bool, int]:
    """Evaluates multiple `(key, limit, window_seconds)` buckets; fails fast if any exceeded."""
    for key, limit, win in checks:
        allowed, retry = check_rate_limit(session, key, limit, win, now=now)
        if not allowed:
            return False, retry
    return True, 0


def get_plans_catalog(session: Session) -> list[dict[str, Any]]:
    """Returns active subscription plans and period pricing sorted cleanly."""
    plans = session.scalars(
        select(Plan)
        .options(selectinload(Plan.prices))
        .where(Plan.is_active.is_(True))
        .order_by(Plan.sort_order.asc(), Plan.id.asc())
    ).all()

    result: list[dict[str, Any]] = []
    for p in plans:
        try:
            features = json.loads(p.features_json or "{}")
        except json.JSONDecodeError:
            features = {}

        prices_list = [
            {
                "period_code": pr.period_code,
                "title_fa": pr.title_fa,
                "duration_days": pr.duration_days,
                "price_toman": pr.price_toman,
                "discount_percent": pr.discount_percent,
                "badge_text": pr.badge_text,
            }
            for pr in sorted(p.prices, key=lambda item: item.duration_days)
            if pr.is_active
        ]
        result.append(
            {
                "code": p.code,
                "title_fa": p.title_fa,
                "description_fa": p.description_fa,
                "star_color": p.star_color,
                "max_devices": p.max_devices,
                "features": features,
                "prices": prices_list,
            }
        )
    return result


def serialize_device(dev: Device) -> dict[str, Any]:
    """Serializes a Device ORM row for safe API output (excluding raw HWID)."""
    return {
        "id": dev.id,
        "device_name": dev.device_name,
        "os_info": dev.os_info,
        "app_version": dev.app_version,
        "is_active": bool(dev.is_active),
        "activated_at": as_utc(dev.activated_at).isoformat() if dev.activated_at else None,
        "last_seen_at": as_utc(dev.last_seen_at).isoformat() if dev.last_seen_at else None,
    }


def _select_primary_subscription(subscriptions: list[Subscription], now: datetime) -> Optional[Subscription]:
    """Selects the most relevant active/trial/grace subscription, or latest expired one."""
    candidates = [s for s in subscriptions if s.status not in ("revoked", "superseded")]
    if not candidates:
        return None

    in_window = [s for s in candidates if as_utc(s.grace_until) and now < as_utc(s.grace_until)]
    if in_window:
        return max(in_window, key=lambda s: (0 if s.status == "trial" else 1, as_utc(s.grace_until), s.id))
    return max(candidates, key=lambda s: (as_utc(s.expires_at), s.id))


def compute_subscription_state(
    session: Session,
    account: Account,
    settings: Settings,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Computes effective subscription tier, remaining days, grace day, warnings, and feature flags."""
    ts_now = as_utc(now) or utc_now()
    subs = session.scalars(
        select(Subscription)
        .where(Subscription.account_id == account.id)
        .order_by(Subscription.id.desc())
    ).all()

    primary = _select_primary_subscription(subs, ts_now)
    if primary is None:
        return {
            "has_subscription": False,
            "state": "no_subscription",
            "plan_code": "none",
            "plan_title_fa": "بدون اشتراک",
            "star_color": "none",
            "period_code": "none",
            "max_devices": 1,
            "is_read_only": True,
            "days_remaining": 0,
            "grace_hours_remaining": 0,
            "warning_level": "expired",
            "starts_at": None,
            "expires_at": None,
            "grace_until": None,
            "features": dict(_READONLY_FEATURES),
        }

    plan = session.scalar(select(Plan).where(Plan.code == primary.plan_code))
    try:
        plan_features = json.loads(plan.features_json) if plan else {}
    except json.JSONDecodeError:
        plan_features = {}

    plan_title = plan.title_fa if plan else primary.plan_code
    star_color = plan.star_color if plan else "bronze"
    max_devices = plan.max_devices if plan else 1

    starts_at = as_utc(primary.starts_at)
    expires_at = as_utc(primary.expires_at)
    grace_until = as_utc(primary.grace_until) or expires_at

    if ts_now < expires_at:
        state = "trial" if primary.status == "trial" else "active"
        rem_seconds = max(0.0, (expires_at - ts_now).total_seconds())
        days_rem = max(1, math.ceil(rem_seconds / 86400.0))
        if days_rem <= 3:
            warning = "3_days"
        elif days_rem <= 7:
            warning = "7_days"
        else:
            warning = "none"
        grace_hours = 0
        is_read_only = False
        effective_features = {**_READONLY_FEATURES, "sms_panel": True, **plan_features}
    elif ts_now < grace_until:
        state = "grace_day"
        days_rem = 0
        grace_hours = max(1, math.ceil((grace_until - ts_now).total_seconds() / 3600.0))
        warning = "grace_day"
        is_read_only = False
        effective_features = {**_READONLY_FEATURES, "sms_panel": True, **plan_features}
    else:
        state = "expired_readonly"
        days_rem = 0
        grace_hours = 0
        warning = "expired"
        is_read_only = True
        effective_features = dict(_READONLY_FEATURES)

    return {
        "has_subscription": True,
        "subscription_id": primary.id,
        "state": state,
        "plan_code": primary.plan_code,
        "plan_title_fa": plan_title,
        "star_color": star_color,
        "period_code": primary.period_code,
        "max_devices": max_devices,
        "is_read_only": is_read_only,
        "days_remaining": days_rem,
        "grace_hours_remaining": grace_hours,
        "warning_level": warning,
        "starts_at": starts_at.isoformat() if starts_at else None,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "grace_until": grace_until.isoformat() if grace_until else None,
        "features": effective_features,
    }


def start_trial_if_eligible(
    session: Session,
    account: Account,
    hwid_raw: Optional[str],
    settings: Settings,
    now: Optional[datetime] = None,
) -> tuple[bool, str]:
    """Starts the one-time 5-day Gold trial if neither account nor HWID has claimed one yet."""
    ts_now = as_utc(now) or utc_now()
    if account.trial_used:
        return False, "ACCOUNT_TRIAL_USED"

    existing_sub = session.scalar(select(Subscription.id).where(Subscription.account_id == account.id))
    if existing_sub is not None:
        return False, "ACCOUNT_HAS_SUBSCRIPTION"

    if not hwid_raw or len(hwid_raw.strip()) < 6:
        return False, "HWID_REQUIRED_FOR_TRIAL"

    hwid_digest = hash_hwid(hwid_raw)
    existing_claim = session.scalar(select(TrialClaim).where(TrialClaim.hwid_hash == hwid_digest))
    if existing_claim is not None:
        return False, "HWID_ALREADY_USED"

    expires_at = ts_now + timedelta(days=settings.trial_days)
    session.add(
        Subscription(
            account_id=account.id,
            plan_code="gold",
            period_code="trial",
            status="trial",
            starts_at=ts_now,
            expires_at=expires_at,
            grace_until=expires_at,
            source="trial",
            note=f"دوره تست {settings.trial_days} روزه سطح طلایی",
        )
    )
    session.add(
        TrialClaim(
            hwid_hash=hwid_digest,
            phone=account.phone,
            account_id=account.id,
            claimed_at=ts_now,
        )
    )
    account.trial_used = True
    session.commit()
    return True, "TRIAL_STARTED"


def request_otp(
    session: Session,
    phone_raw: str,
    purpose: str,
    client_ip: str,
    settings: Settings,
    sms_sender: Optional[SmsSender] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Generates, stores, and dispatches a 5-digit SMS OTP code with strict rate limits."""
    ts_now = as_utc(now) or utc_now()
    phone = normalize_phone(phone_raw)
    if not phone:
        raise ServiceError(400, "INVALID_PHONE", "شماره موبایل واردشده معتبر نیست. (مثال: 09123456789)")

    clean_purpose = (purpose or "login").strip().lower()
    if clean_purpose not in ("login", "register", "reset_password", "checkout"):
        clean_purpose = "login"

    ok, retry = enforce_rate_limits(
        session,
        [
            (f"rl:otp:cd:{phone}", 1, settings.otp_cooldown_seconds),
            (f"rl:otp:hr:{phone}", 10, 3600),
            (f"rl:otp:ip:{client_ip or 'unknown'}", 20, 3600),
        ],
        now=ts_now,
    )
    if not ok:
        raise ServiceError(
            429,
            "OTP_RATE_LIMITED",
            f"لطفاً {retry} ثانیه دیگر برای ارسال مجدد کد تایید صبر کنید.",
            {"retry_after": retry},
        )

    code = f"{10000 + secrets.randbelow(90000)}"
    digest = hash_otp(phone, code, settings.session_secret_key)

    session.add(
        OtpCode(
            phone=phone,
            code_hash=digest,
            purpose=clean_purpose,
            attempts=0,
            expires_at=ts_now + timedelta(seconds=settings.otp_expiry_seconds),
            created_at=ts_now,
        )
    )
    session.commit()

    if sms_sender is not None:
        sent_ok, sent_msg = sms_sender.send_otp(phone, code)
        if not sent_ok:
            raise ServiceError(502, "SMS_GATEWAY_ERROR", sent_msg)

    resp: dict[str, Any] = {
        "success": True,
        "phone": phone,
        "expires_in": settings.otp_expiry_seconds,
        "cooldown_seconds": settings.otp_cooldown_seconds,
        "message": "کد تایید ۵ رقمی به شماره موبایل شما ارسال شد.",
    }
    if settings.otp_dev_echo:
        resp["dev_otp"] = code
    return resp


def _build_session_response(
    session: Session,
    account: Account,
    settings: Settings,
    trial_started: bool = False,
    trial_reason: str = "",
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    ts_now = as_utc(now) or utc_now()
    token = create_session_token(
        account_id=account.id,
        phone=account.phone,
        secret_key=settings.session_secret_key,
        ttl_seconds=settings.session_ttl_seconds,
        now_ts=int(ts_now.timestamp()),
    )
    sub_state = compute_subscription_state(session, account, settings, now=ts_now)
    return {
        "success": True,
        "session_token": token,
        "account": {
            "id": account.id,
            "phone": account.phone,
            "email": account.email,
            "full_name": account.full_name,
            "trial_used": bool(account.trial_used),
        },
        "subscription": sub_state,
        "trial_started": trial_started,
        "trial_reason": trial_reason,
    }


def verify_otp_and_authenticate(
    session: Session,
    phone_raw: str,
    code_raw: str,
    settings: Settings,
    full_name: Optional[str] = None,
    email: Optional[str] = None,
    password: Optional[str] = None,
    hwid_raw: Optional[str] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Verifies SMS OTP, registers/updates the coach account, claims trial if eligible, returns session."""
    ts_now = as_utc(now) or utc_now()
    phone = normalize_phone(phone_raw)
    if not phone:
        raise ServiceError(400, "INVALID_PHONE", "شماره موبایل واردشده معتبر نیست.")

    code = normalize_digits(code_raw).strip()
    if len(code) != 5 or not code.isdigit():
        raise ServiceError(400, "INVALID_OTP_FORMAT", "کد تایید باید ۵ رقم باشد.")

    otp = session.scalar(
        select(OtpCode)
        .where(OtpCode.phone == phone, OtpCode.consumed_at.is_(None))
        .order_by(OtpCode.id.desc())
    )
    if otp is None:
        raise ServiceError(400, "OTP_NOT_FOUND", "کد تایید معتبری یافت نشد. لطفاً مجدداً درخواست کد بدهید.")

    if ts_now > as_utc(otp.expires_at):
        otp.consumed_at = ts_now
        session.commit()
        raise ServiceError(400, "OTP_EXPIRED", "کد تایید منقضی شده است. لطفاً کد جدید دریافت کنید.")

    expected_hash = hash_otp(phone, code, settings.session_secret_key)
    if not secrets.compare_digest(otp.code_hash, expected_hash):
        otp.attempts += 1
        if otp.attempts >= settings.otp_max_attempts:
            otp.consumed_at = ts_now
            session.commit()
            raise ServiceError(429, "OTP_TOO_MANY_ATTEMPTS", "تعداد تلاش‌های اشتباه بیش از حد مجاز است. کد جدید دریافت کنید.")
        session.commit()
        raise ServiceError(400, "INVALID_OTP", "کد تایید واردشده اشتباه است.")

    otp.consumed_at = ts_now

    account = session.scalar(select(Account).where(Account.phone == phone))
    if account is None:
        pwd_hash = None
        if password:
            try:
                pwd_hash = hash_password(password)
            except ValueError as exc:
                raise ServiceError(400, "WEAK_PASSWORD", str(exc)) from exc
        account = Account(
            phone=phone,
            full_name=(full_name or "").strip(),
            email=(email or "").strip() or None,
            password_hash=pwd_hash,
            trial_used=False,
        )
        session.add(account)
        session.flush()
    else:
        if account.is_blocked:
            session.commit()
            raise ServiceError(403, "ACCOUNT_BLOCKED", "حساب کاربری شما مسدود شده است. با پشتیبانی تماس بگیرید.")
        if full_name and full_name.strip():
            account.full_name = full_name.strip()
        if email and email.strip():
            account.email = email.strip()
        if password:
            try:
                account.password_hash = hash_password(password)
            except ValueError as exc:
                raise ServiceError(400, "WEAK_PASSWORD", str(exc)) from exc

    session.commit()

    trial_started, trial_reason = (False, "NO_HWID")
    if hwid_raw:
        try:
            trial_started, trial_reason = start_trial_if_eligible(session, account, hwid_raw, settings, now=ts_now)
        except ValueError:
            trial_started, trial_reason = False, "INVALID_HWID"

    return _build_session_response(
        session,
        account,
        settings,
        trial_started=trial_started,
        trial_reason=trial_reason,
        now=ts_now,
    )


def login_with_password(
    session: Session,
    phone_raw: str,
    password: str,
    client_ip: str,
    settings: Settings,
    hwid_raw: Optional[str] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Authenticates an existing coach account using phone + password with brute-force protection."""
    ts_now = as_utc(now) or utc_now()
    phone = normalize_phone(phone_raw)
    if not phone:
        raise ServiceError(400, "INVALID_PHONE", "شماره موبایل واردشده معتبر نیست.")

    ok, retry = enforce_rate_limits(
        session,
        [
            (f"rl:login:ph:{phone}", 8, 900),
            (f"rl:login:ip:{client_ip or 'unknown'}", 25, 900),
        ],
        now=ts_now,
    )
    if not ok:
        raise ServiceError(
            429,
            "LOGIN_RATE_LIMITED",
            f"تلاش‌های ناموفق زیاد بود. لطفاً {retry} ثانیه دیگر تلاش کنید.",
            {"retry_after": retry},
        )

    account = session.scalar(select(Account).where(Account.phone == phone))
    if account is None or not verify_password(password, account.password_hash):
        raise ServiceError(401, "INVALID_CREDENTIALS", "شماره موبایل یا کلمه عبور اشتباه است.")

    if account.is_blocked:
        raise ServiceError(403, "ACCOUNT_BLOCKED", "حساب کاربری شما مسدود شده است. با پشتیبانی تماس بگیرید.")

    trial_started, trial_reason = (False, "NO_HWID")
    if hwid_raw:
        try:
            trial_started, trial_reason = start_trial_if_eligible(session, account, hwid_raw, settings, now=ts_now)
        except ValueError:
            trial_started, trial_reason = False, "INVALID_HWID"

    return _build_session_response(
        session,
        account,
        settings,
        trial_started=trial_started,
        trial_reason=trial_reason,
        now=ts_now,
    )


def _sign_license_for_device(
    account: Account,
    device: Device,
    sub_state: dict[str, Any],
    key_manager: Ed25519KeyManager,
    now: datetime,
) -> tuple[str, dict[str, Any]]:
    payload = {
        "v": 1,
        "account_id": account.id,
        "phone": account.phone,
        "full_name": account.full_name,
        "device_id": device.id,
        "hwid_hash": device.hwid_hash,
        "device_name": device.device_name,
        "subscription_id": sub_state.get("subscription_id"),
        "state": sub_state["state"],
        "plan_code": sub_state["plan_code"],
        "plan_title_fa": sub_state["plan_title_fa"],
        "star_color": sub_state["star_color"],
        "period_code": sub_state["period_code"],
        "max_devices": sub_state["max_devices"],
        "is_read_only": sub_state["is_read_only"],
        "starts_at": sub_state["starts_at"],
        "expires_at": sub_state["expires_at"],
        "grace_until": sub_state["grace_until"],
        "server_time": now.isoformat(),
        "features": sub_state["features"],
    }
    token = key_manager.sign_license_payload(payload)
    return token, payload


def activate_device(
    session: Session,
    account: Account,
    hwid_raw: str,
    device_name: str,
    os_info: str,
    app_version: str,
    key_manager: Ed25519KeyManager,
    settings: Settings,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Binds a machine HWID up to plan `max_devices` (starting trial if eligible) and signs Ed25519 token."""
    ts_now = as_utc(now) or utc_now()
    if account.is_blocked:
        raise ServiceError(403, "ACCOUNT_BLOCKED", "حساب کاربری شما مسدود شده است.")

    try:
        hwid_digest = hash_hwid(hwid_raw)
    except ValueError as exc:
        raise ServiceError(400, "INVALID_HWID", str(exc)) from exc

    trial_started, trial_reason = start_trial_if_eligible(session, account, hwid_raw, settings, now=ts_now)
    sub_state = compute_subscription_state(session, account, settings, now=ts_now)

    active_devices = session.scalars(
        select(Device)
        .where(Device.account_id == account.id, Device.is_active.is_(True))
        .order_by(Device.activated_at.asc(), Device.id.asc())
    ).all()

    device = next((d for d in active_devices if d.hwid_hash == hwid_digest), None)
    max_allowed = max(1, int(sub_state["max_devices"]))

    if device is None:
        if len(active_devices) >= max_allowed:
            raise ServiceError(
                409,
                "DEVICE_LIMIT_REACHED",
                f"ظرفیت دستگاه‌های فعال اشتراک {sub_state['plan_title_fa']} ({max_allowed} دستگاه) تکمیل است. یکی از دستگاه‌های قبلی را خارج کنید.",
                {
                    "max_devices": max_allowed,
                    "active_devices": [serialize_device(d) for d in active_devices],
                },
            )
        device = Device(
            account_id=account.id,
            hwid_hash=hwid_digest,
            device_name=(device_name or "دستگاه دسکتاپ").strip()[:120],
            os_info=(os_info or "").strip()[:120],
            app_version=(app_version or "").strip()[:32],
            is_active=True,
            activated_at=ts_now,
            last_seen_at=ts_now,
        )
        session.add(device)
        session.commit()
        session.refresh(device)
        active_devices.append(device)
    else:
        if device_name and device_name.strip():
            device.device_name = device_name.strip()[:120]
        if os_info and os_info.strip():
            device.os_info = os_info.strip()[:120]
        if app_version and app_version.strip():
            device.app_version = app_version.strip()[:32]
        device.last_seen_at = ts_now
        session.commit()

    license_token, license_payload = _sign_license_for_device(account, device, sub_state, key_manager, ts_now)
    remaining_slots = max(0, max_allowed - len(active_devices))
    return {
        "success": True,
        "trial_started": trial_started,
        "trial_reason": trial_reason,
        "license_token": license_token,
        "license": license_payload,
        "subscription": sub_state,
        "device": serialize_device(device),
        "active_devices": [serialize_device(d) for d in active_devices],
        "remaining_slots": remaining_slots,
    }


def list_account_devices(
    session: Session,
    account: Account,
    settings: Settings,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Lists active devices and remaining monthly self-service switches for an account."""
    ts_now = as_utc(now) or utc_now()
    sub_state = compute_subscription_state(session, account, settings, now=ts_now)
    active_devices = session.scalars(
        select(Device)
        .where(Device.account_id == account.id, Device.is_active.is_(True))
        .order_by(Device.activated_at.asc(), Device.id.asc())
    ).all()

    cutoff = ts_now - timedelta(days=30)
    switches_used = session.scalar(
        select(func.count(DeviceSwitchLog.id)).where(
            DeviceSwitchLog.account_id == account.id,
            DeviceSwitchLog.action == "deactivate_self",
            DeviceSwitchLog.created_at >= cutoff,
        )
    ) or 0

    return {
        "max_devices": sub_state["max_devices"],
        "active_count": len(active_devices),
        "remaining_slots": max(0, max(1, int(sub_state["max_devices"])) - len(active_devices)),
        "devices": [serialize_device(d) for d in active_devices],
        "switches_used_this_month": int(switches_used),
        "switches_limit_per_month": settings.max_device_switches_per_month,
    }


def deactivate_device(
    session: Session,
    account: Account,
    device_id: int,
    settings: Settings,
    actor: str = "self",
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Deactivates an active device slot, enforcing the monthly self-service switch limit."""
    ts_now = as_utc(now) or utc_now()
    device = session.scalar(
        select(Device).where(Device.id == device_id, Device.account_id == account.id)
    )
    if device is None:
        raise ServiceError(404, "DEVICE_NOT_FOUND", "دستگاه مورد نظر یافت نشد.")
    if not device.is_active:
        raise ServiceError(400, "DEVICE_ALREADY_INACTIVE", "این دستگاه قبلاً غیرفعال شده است.")

    switches_used = 0
    if actor == "self":
        cutoff = ts_now - timedelta(days=30)
        switches_used = int(
            session.scalar(
                select(func.count(DeviceSwitchLog.id)).where(
                    DeviceSwitchLog.account_id == account.id,
                    DeviceSwitchLog.action == "deactivate_self",
                    DeviceSwitchLog.created_at >= cutoff,
                )
            )
            or 0
        )
        if switches_used >= settings.max_device_switches_per_month:
            raise ServiceError(
                429,
                "DEVICE_SWITCH_LIMIT_REACHED",
                f"سقف مجاز جابه‌جایی دستگاه ({settings.max_device_switches_per_month} بار در ماه) پر شده است. برای ریست اضطراری با پشتیبانی تماس بگیرید.",
                {
                    "switches_used_this_month": switches_used,
                    "switches_limit_per_month": settings.max_device_switches_per_month,
                },
            )

    device.is_active = False
    device.deactivated_at = ts_now
    action_name = "deactivate_self" if actor == "self" else "deactivate_admin"
    session.add(
        DeviceSwitchLog(
            account_id=account.id,
            device_id=device.id,
            hwid_hash=device.hwid_hash,
            action=action_name,
            created_at=ts_now,
        )
    )
    session.commit()

    new_used = switches_used + (1 if actor == "self" else 0)
    return {
        "success": True,
        "deactivated_device_id": device.id,
        "switches_used_this_month": new_used,
        "switches_remaining_this_month": max(0, settings.max_device_switches_per_month - new_used),
    }


def license_heartbeat(
    session: Session,
    account: Account,
    hwid_raw: str,
    app_version: str,
    key_manager: Ed25519KeyManager,
    settings: Settings,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Refreshes an active device's Ed25519 token and detects remote deactivation or plan updates."""
    ts_now = as_utc(now) or utc_now()
    if account.is_blocked:
        raise ServiceError(403, "ACCOUNT_BLOCKED", "حساب کاربری شما مسدود شده است.")

    try:
        hwid_digest = hash_hwid(hwid_raw)
    except ValueError as exc:
        raise ServiceError(400, "INVALID_HWID", str(exc)) from exc

    device = session.scalar(
        select(Device)
        .where(Device.account_id == account.id, Device.hwid_hash == hwid_digest)
        .order_by(Device.id.desc())
    )
    if device is None or not device.is_active:
        raise ServiceError(
            403,
            "DEVICE_DEACTIVATED",
            "این دستگاه از حساب کاربری خارج شده است. لطفاً مجدداً وارد شوید.",
        )

    device.last_seen_at = ts_now
    if app_version and app_version.strip():
        device.app_version = app_version.strip()[:32]
    session.commit()

    sub_state = compute_subscription_state(session, account, settings, now=ts_now)
    active_count = int(
        session.scalar(
            select(func.count(Device.id)).where(
                Device.account_id == account.id,
                Device.is_active.is_(True),
            )
        )
        or 0
    )
    license_token, license_payload = _sign_license_for_device(account, device, sub_state, key_manager, ts_now)
    return {
        "success": True,
        "license_token": license_token,
        "license": license_payload,
        "subscription": sub_state,
        "active_devices_count": active_count,
        "remaining_slots": max(0, max(1, int(sub_state["max_devices"])) - active_count),
    }


def _plan_and_period_metadata(session: Session) -> dict[str, Plan]:
    plans = session.scalars(select(Plan)).all()
    return {p.code: p for p in plans}


def _get_telegram_hooks() -> Any:
    """Loads shared telegram_hooks module without circular imports (works standalone or under Runflare)."""
    import sys

    for mod_name in ("telegram_hooks", "nemov_cloud_server.runflare_app.telegram_hooks"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            return mod
    for mod_name in ("telegram_hooks", "nemov_cloud_server.runflare_app.telegram_hooks"):
        try:
            return __import__(mod_name, fromlist=["*"])
        except Exception:
            continue
    return None


def serialize_payment(pay: Payment, plans_by_code: Optional[dict[str, Plan]] = None) -> dict[str, Any]:
    """Serializes a Payment transaction row for receipts and account history."""
    plan = (plans_by_code or {}).get(pay.plan_code)
    period_meta = PERIOD_CATALOG.get(pay.period_code, {})
    return {
        "id": pay.id,
        "invoice_no": pay.invoice_no,
        "plan_code": pay.plan_code,
        "plan_title_fa": plan.title_fa if plan else pay.plan_code,
        "star_color": plan.star_color if plan else "bronze",
        "period_code": pay.period_code,
        "period_title_fa": period_meta.get("title_fa", pay.period_code),
        "amount_toman": pay.amount_toman,
        "amount_rial": pay.amount_rial,
        "discount_code": pay.discount_code or "",
        "original_amount_toman": int(pay.original_amount_toman if pay.original_amount_toman is not None else pay.amount_toman),
        "discount_amount_toman": int(pay.discount_amount_toman or 0),
        "authority": pay.authority or "",
        "ref_id": pay.ref_id or "",
        "status": pay.status,
        "created_at": as_utc(pay.created_at).isoformat() if pay.created_at else None,
        "created_at_shamsi": to_shamsi(pay.created_at) if pay.created_at else "",
        "verified_at": as_utc(pay.verified_at).isoformat() if pay.verified_at else None,
        "verified_at_shamsi": to_shamsi(pay.verified_at) if pay.verified_at else "",
    }


def create_checkout(
    session: Session,
    account: Account,
    plan_code: str,
    period_code: str,
    callback_url: str,
    settings: Settings,
    gateway: PaymentGateway,
    now: Optional[datetime] = None,
    discount_code: Optional[str] = None,
    discount_validator: Optional[Any] = None,
) -> dict[str, Any]:
    """Validates plan/period pricing from DB, requests Zibal trackId, and records pending Payment."""
    ts_now = as_utc(now) or utc_now()
    if account.is_blocked:
        raise ServiceError(403, "ACCOUNT_BLOCKED", "حساب کاربری شما مسدود شده است.")

    clean_plan = (plan_code or "").strip().lower()
    clean_period = (period_code or "").strip().lower()
    plan = session.scalar(select(Plan).where(Plan.code == clean_plan, Plan.is_active.is_(True)))
    if plan is None:
        raise ServiceError(404, "PLAN_NOT_FOUND", "پلن اشتراک انتخاب‌شده یافت نشد.")

    price_row = session.scalar(
        select(PlanPrice).where(
            PlanPrice.plan_id == plan.id,
            PlanPrice.period_code == clean_period,
            PlanPrice.is_active.is_(True),
        )
    )
    if price_row is None:
        raise ServiceError(404, "PERIOD_NOT_FOUND", "دوره زمانی انتخاب‌شده برای این پلن فعال نیست.")

    original_amount_toman = int(price_row.price_toman)
    amount_toman = original_amount_toman
    applied_discount_code = ""
    discount_amount_toman = 0

    clean_disc = (discount_code or "").strip()
    if clean_disc:
        if discount_validator is not None:
            dres = discount_validator(clean_disc, account.phone, "license", original_amount_toman)
        else:
            hooks = _get_telegram_hooks()
            dres = (
                hooks.validate_discount_sync(clean_disc, account.phone, "license", original_amount_toman)
                if hooks is not None
                else None
            )
        if dres is None:
            raise ServiceError(400, "DISCOUNT_UNAVAILABLE", "سرویس بررسی کد تخفیف در دسترس نیست.")
        if not dres.get("valid"):
            raise ServiceError(400, "INVALID_DISCOUNT", str(dres.get("message") or "کد تخفیف معتبر نیست."))
        applied_discount_code = str(dres.get("code") or "").strip().upper()
        discount_amount_toman = int(dres.get("discount_toman") or 0)
        amount_toman = int(dres.get("final_toman") or original_amount_toman)

    amount_rial = amount_toman * 10
    invoice_no = f"NMV-{ts_now.strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    description = f"خرید اشتراک {plan.title_fa} ({price_row.title_fa}) نرم‌افزار نِمو - فاکتور {invoice_no}"

    ok, authority, payment_url, err_msg = gateway.request_payment(
        amount_rial=amount_rial,
        callback_url=callback_url,
        description=description,
        mobile=account.phone,
        email=account.email or "",
    )
    if not ok or not authority:
        raise ServiceError(502, "PAYMENT_GATEWAY_ERROR", err_msg or "امکان اتصال به درگاه پرداخت برقرار نشد.")

    pay = Payment(
        account_id=account.id,
        plan_code=plan.code,
        period_code=price_row.period_code,
        amount_toman=amount_toman,
        amount_rial=amount_rial,
        authority=authority,
        status="pending",
        invoice_no=invoice_no,
        discount_code=applied_discount_code or None,
        original_amount_toman=original_amount_toman,
        discount_amount_toman=discount_amount_toman,
        created_at=ts_now,
    )
    session.add(pay)
    session.commit()
    session.refresh(pay)

    return {
        "success": True,
        "invoice_no": pay.invoice_no,
        "authority": authority,
        "payment_url": payment_url,
        "amount_toman": amount_toman,
        "amount_rial": amount_rial,
        "discount_code": applied_discount_code,
        "original_amount_toman": original_amount_toman,
        "discount_amount_toman": discount_amount_toman,
        "plan_code": plan.code,
        "plan_title_fa": plan.title_fa,
        "period_code": price_row.period_code,
        "period_title_fa": price_row.title_fa,
        "gateway": getattr(gateway, "gateway_name", settings.payment_gateway),
        "sandbox": bool(getattr(gateway, "sandbox", settings.zibal_sandbox)),
    }


def _activate_subscription_after_payment(
    session: Session,
    account: Account,
    plan: Plan,
    price_row: Optional[PlanPrice],
    payment: Payment,
    settings: Settings,
    now: datetime,
    source: str = "zibal",
) -> Subscription:
    """Applies renewal stacking for same active plan, or activates upgrade/new subscription."""
    duration_days = (
        int(price_row.duration_days)
        if price_row is not None
        else int(PERIOD_CATALOG.get(payment.period_code, {}).get("duration_days", 30))
    )

    existing_subs = session.scalars(
        select(Subscription)
        .where(
            Subscription.account_id == account.id,
            Subscription.status.notin_(("revoked", "superseded")),
        )
        .order_by(Subscription.id.desc())
    ).all()

    primary_existing = _select_primary_subscription(existing_subs, now)
    can_stack_same_plan = (
        primary_existing is not None
        and primary_existing.status == "active"
        and primary_existing.plan_code == plan.code
        and as_utc(primary_existing.expires_at) is not None
        and as_utc(primary_existing.expires_at) > now
    )

    if can_stack_same_plan:
        new_starts_at = as_utc(primary_existing.starts_at) or now
        new_expires_at = as_utc(primary_existing.expires_at) + timedelta(days=duration_days)
    else:
        new_starts_at = now
        new_expires_at = now + timedelta(days=duration_days)

    new_grace_until = new_expires_at + timedelta(days=settings.grace_days)

    for prev in existing_subs:
        prev.status = "superseded"

    new_sub = Subscription(
        account_id=account.id,
        plan_code=plan.code,
        period_code=payment.period_code,
        status="active",
        starts_at=new_starts_at,
        expires_at=new_expires_at,
        grace_until=new_grace_until,
        source=source,
        note=f"پرداخت موفق فاکتور {payment.invoice_no} (کد رهگیری: {payment.ref_id or '-'})",
    )
    session.add(new_sub)
    session.flush()
    return new_sub


def _finalize_paid_license_hooks(
    pay: Payment,
    account: Optional[Account],
    plan: Optional[Plan],
    exp_shamsi: str,
    discount_redeemer: Optional[Any] = None,
    notifier: Optional[Any] = None,
) -> None:
    """Redeem discount atomically & notify Telegram after commit (never breaks payment flow)."""
    hooks = _get_telegram_hooks()
    phone = account.phone if account else ""
    trainer_name = (account.full_name if account else "") or "مربی"
    period_meta = PERIOD_CATALOG.get(pay.period_code, {})
    disc_code = (pay.discount_code or "").strip()
    orig_toman = int(pay.original_amount_toman if pay.original_amount_toman is not None else pay.amount_toman)
    disc_toman = int(pay.discount_amount_toman or 0)
    final_toman = int(pay.amount_toman)

    if disc_code:
        try:
            if discount_redeemer is not None:
                discount_redeemer(disc_code, phone, "license", pay.invoice_no, orig_toman, disc_toman, final_toman)
            elif hooks is not None:
                hooks.redeem_discount_sync(disc_code, phone, "license", pay.invoice_no, orig_toman, disc_toman, final_toman)
        except Exception:
            pass

    event = {
        "kind": "license",
        "phone": phone,
        "trainer_name": trainer_name,
        "invoice_no": pay.invoice_no,
        "order_id": pay.invoice_no,
        "track_id": pay.authority or "",
        "ref_id": pay.ref_id or "",
        "plan_code": pay.plan_code,
        "plan_title_fa": plan.title_fa if plan else pay.plan_code,
        "period_code": pay.period_code,
        "period_title_fa": period_meta.get("title_fa", pay.period_code),
        "amount_toman": final_toman,
        "original_amount_toman": orig_toman,
        "discount_amount_toman": disc_toman,
        "discount_code": disc_code,
        "expires_at_shamsi": exp_shamsi,
        "paid_at_shamsi": to_shamsi(pay.verified_at) if pay.verified_at else "",
    }
    try:
        if notifier is not None:
            notifier(event)
        elif hooks is not None:
            hooks.notify_sale_event_sync(**event)
    except Exception:
        pass


def complete_payment_callback(
    session: Session,
    authority: str,
    status_param: str,
    settings: Settings,
    gateway: PaymentGateway,
    now: Optional[datetime] = None,
    discount_redeemer: Optional[Any] = None,
    notifier: Optional[Any] = None,
) -> dict[str, Any]:
    """Idempotently handles Zibal return callback, verifies payment, and activates subscription."""
    ts_now = as_utc(now) or utc_now()
    clean_auth = (authority or "").strip()
    if not clean_auth:
        return {
            "ok": False,
            "status": "invalid",
            "message": "شناسه تراکنش (trackId) در بازگشت از درگاه زیبال یافت نشد.",
            "payment": None,
            "subscription": None,
        }

    pay = session.scalar(select(Payment).where(Payment.authority == clean_auth))
    if pay is None:
        return {
            "ok": False,
            "status": "not_found",
            "message": "تراکنش با این شناسه در سیستم ثبت نشده است.",
            "payment": None,
            "subscription": None,
        }

    account = session.get(Account, pay.account_id)
    plans_by_code = _plan_and_period_metadata(session)
    plan = plans_by_code.get(pay.plan_code)

    if pay.status == "verified":
        sub_state = compute_subscription_state(session, account, settings, now=ts_now) if account else None
        exp_iso = sub_state.get("expires_at") if sub_state else None
        exp_shamsi = to_shamsi(datetime.fromisoformat(exp_iso), include_time=False) if exp_iso else ""
        return {
            "ok": True,
            "already_verified": True,
            "status": "verified",
            "message": "این پرداخت قبلاً تایید شده و اشتراک شما فعال است.",
            "payment": serialize_payment(pay, plans_by_code),
            "subscription": sub_state,
            "expires_at_shamsi": exp_shamsi,
        }

    if (status_param or "").strip().upper() != "OK":
        if pay.status == "pending":
            pay.status = "cancelled"
            session.commit()
        return {
            "ok": False,
            "already_verified": False,
            "status": "cancelled",
            "message": "پرداخت توسط کاربر لغو شد یا در درگاه تکمیل نگردید.",
            "payment": serialize_payment(pay, plans_by_code),
            "subscription": None,
        }

    vres = gateway.verify_payment(authority=clean_auth, amount_rial=pay.amount_rial)
    if not vres.get("ok"):
        pay.status = "failed"
        session.commit()
        return {
            "ok": False,
            "already_verified": False,
            "status": "failed",
            "message": vres.get("message") or "تایید پرداخت نزد درگاه بانکی ناموفق بود.",
            "payment": serialize_payment(pay, plans_by_code),
            "subscription": None,
        }

    pay.status = "verified"
    pay.ref_id = str(vres.get("ref_id") or "")
    pay.verified_at = ts_now

    if account and plan:
        price_row = session.scalar(
            select(PlanPrice).where(
                PlanPrice.plan_id == plan.id,
                PlanPrice.period_code == pay.period_code,
            )
        )
        new_sub = _activate_subscription_after_payment(
            session=session,
            account=account,
            plan=plan,
            price_row=price_row,
            payment=pay,
            settings=settings,
            now=ts_now,
            source=getattr(gateway, "gateway_name", settings.payment_gateway),
        )
        exp_shamsi = to_shamsi(new_sub.expires_at, include_time=False)
    else:
        exp_shamsi = ""

    session.commit()
    _finalize_paid_license_hooks(
        pay=pay,
        account=account,
        plan=plan,
        exp_shamsi=exp_shamsi,
        discount_redeemer=discount_redeemer,
        notifier=notifier,
    )
    sub_state = compute_subscription_state(session, account, settings, now=ts_now) if account else None
    return {
        "ok": True,
        "already_verified": False,
        "status": "verified",
        "message": "پرداخت با موفقیت انجام شد و اشتراک شما به صورت خودکار فعال گردید.",
        "payment": serialize_payment(pay, plans_by_code),
        "subscription": sub_state,
        "expires_at_shamsi": exp_shamsi,
    }


def reconcile_pending_payments(
    session: Session,
    account: Account,
    settings: Settings,
    gateway: Any,
    now: Optional[datetime] = None,
) -> int:
    """Auto-recovers interrupted payments using gateway inquiry when supported (e.g. Zibal)."""
    if not hasattr(gateway, "inquiry_payment"):
        return 0
    ts_now = as_utc(now) or utc_now()
    cutoff = ts_now - timedelta(hours=48)
    pending_rows = session.scalars(
        select(Payment)
        .where(
            Payment.account_id == account.id,
            Payment.status == "pending",
            Payment.created_at >= cutoff,
        )
        .order_by(Payment.id.desc())
        .limit(5)
    ).all()
    if not pending_rows:
        return 0

    reconciled = 0
    plans_by_code = _plan_and_period_metadata(session)
    gw_source = getattr(gateway, "gateway_name", settings.payment_gateway)
    for pay in pending_rows:
        if not pay.authority:
            continue
        try:
            inq = gateway.inquiry_payment(pay.authority)
        except Exception:
            continue
        if not isinstance(inq, dict) or not inq.get("ok"):
            continue
        tx_status = inq.get("status")
        if tx_status == 2:
            res = complete_payment_callback(
                session=session,
                authority=pay.authority,
                status_param="OK",
                settings=settings,
                gateway=gateway,
                now=ts_now,
            )
            if res.get("ok"):
                reconciled += 1
        elif tx_status == 1:
            inq_amount = inq.get("amount")
            if inq_amount is not None and int(inq_amount) != int(pay.amount_rial):
                continue
            pay.status = "verified"
            pay.ref_id = str(inq.get("ref_id") or "")
            pay.verified_at = ts_now
            plan = plans_by_code.get(pay.plan_code)
            exp_shamsi = ""
            if plan:
                price_row = session.scalar(
                    select(PlanPrice).where(
                        PlanPrice.plan_id == plan.id,
                        PlanPrice.period_code == pay.period_code,
                    )
                )
                new_sub = _activate_subscription_after_payment(
                    session=session,
                    account=account,
                    plan=plan,
                    price_row=price_row,
                    payment=pay,
                    settings=settings,
                    now=ts_now,
                    source=gw_source,
                )
                exp_shamsi = to_shamsi(new_sub.expires_at, include_time=False)
            session.commit()
            _finalize_paid_license_hooks(pay=pay, account=account, plan=plan, exp_shamsi=exp_shamsi)
            reconciled += 1
    return reconciled


def list_account_payments(session: Session, account: Account) -> list[dict[str, Any]]:
    """Lists payment invoices for an account sorted newest first."""
    plans_by_code = _plan_and_period_metadata(session)
    rows = session.scalars(
        select(Payment)
        .where(Payment.account_id == account.id)
        .order_by(Payment.id.desc())
    ).all()
    return [serialize_payment(r, plans_by_code) for r in rows]


def get_payment_by_invoice(session: Session, account: Account, invoice_no: str) -> dict[str, Any]:
    """Fetches a single invoice owned by the authenticated account."""
    pay = session.scalar(
        select(Payment).where(
            Payment.account_id == account.id,
            Payment.invoice_no == (invoice_no or "").strip(),
        )
    )
    if pay is None:
        raise ServiceError(404, "INVOICE_NOT_FOUND", "فاکتور مورد نظر یافت نشد.")
    plans_by_code = _plan_and_period_metadata(session)
    return serialize_payment(pay, plans_by_code)
