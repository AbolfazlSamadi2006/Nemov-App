"""Core licensing business logic: auth, 5-day Gold trial, Ed25519 tokens, devices, and expiry states."""

from datetime import datetime, timedelta
import json
import math
import secrets
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .config import (
    Settings,
    as_utc,
    normalize_digits,
    normalize_phone,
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
    Plan,
    RateLimitEntry,
    Subscription,
    TrialClaim,
)
from .sms_client import SmsSender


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
        effective_features = {**_READONLY_FEATURES, **plan_features}
    elif ts_now < grace_until:
        state = "grace_day"
        days_rem = 0
        grace_hours = max(1, math.ceil((grace_until - ts_now).total_seconds() / 3600.0))
        warning = "grace_day"
        is_read_only = False
        effective_features = {**_READONLY_FEATURES, **plan_features}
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
