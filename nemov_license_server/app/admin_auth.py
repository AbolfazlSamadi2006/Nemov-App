"""RFC 6238 TOTP and CSRF-protected signed session cookies for the hidden owner console."""

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from typing import Any, Optional
from urllib.parse import quote

from .config import Settings, normalize_digits, utc_now
from .crypto import _b64url_decode, _b64url_encode, verify_password

ADMIN_COOKIE_NAME = "nemov_owner_session"
ADMIN_TOKEN_PREFIX = "nemov_adm_v1"


def generate_totp_secret(num_bytes: int = 20) -> str:
    """Generates a random Base32 TOTP secret compatible with Google Authenticator."""
    return base64.b32encode(secrets.token_bytes(num_bytes)).decode("ascii").rstrip("=")


def _decode_base32_secret(secret_b32: str) -> bytes:
    cleaned = "".join((secret_b32 or "").strip().upper().split())
    if not cleaned:
        raise ValueError("کلید TOTP خالی است.")
    padding = "=" * (-len(cleaned) % 8)
    return base64.b32decode(cleaned + padding, casefold=True)


def compute_totp(
    secret_b32: str,
    for_time: Optional[int] = None,
    step_seconds: int = 30,
    digits: int = 6,
) -> str:
    """Computes an RFC 6238 HMAC-SHA1 TOTP code for the given Unix timestamp."""
    key = _decode_base32_secret(secret_b32)
    ts = int(for_time if for_time is not None else time.time())
    counter = ts // step_seconds
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = (
        ((digest[offset] & 0x7F) << 24)
        | ((digest[offset + 1] & 0xFF) << 16)
        | ((digest[offset + 2] & 0xFF) << 8)
        | (digest[offset + 3] & 0xFF)
    )
    otp_int = binary % (10**digits)
    return str(otp_int).zfill(digits)


def verify_totp(
    secret_b32: str,
    code_raw: str,
    window: int = 1,
    for_time: Optional[int] = None,
    step_seconds: int = 30,
) -> bool:
    """Verifies a 6-digit Google Authenticator code allowing small clock skew (+/- window)."""
    code = normalize_digits(code_raw).strip().replace(" ", "")
    if len(code) != 6 or not code.isdigit():
        return False
    base_ts = int(for_time if for_time is not None else time.time())
    matched = False
    for delta in range(-window, window + 1):
        expected = compute_totp(secret_b32, for_time=base_ts + delta * step_seconds, step_seconds=step_seconds)
        if hmac.compare_digest(code, expected):
            matched = True
    return matched


def build_otpauth_uri(secret_b32: str, account_name: str, issuer: str = "NemovLicenseAdmin") -> str:
    """Builds a standard otpauth:// URI for importing into Google Authenticator."""
    clean_secret = "".join((secret_b32 or "").strip().upper().split())
    label = quote(f"{issuer}:{account_name}")
    iss = quote(issuer)
    return f"otpauth://totp/{label}?secret={clean_secret}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


def verify_admin_credentials(
    username: str,
    password: str,
    totp_code: str,
    settings: Settings,
    for_time: Optional[int] = None,
) -> tuple[bool, str]:
    """Constant-time verification of owner username, password/hash, and optional mandatory TOTP."""
    user_ok = hmac.compare_digest((username or "").strip(), settings.admin_username)
    if settings.admin_password_hash:
        pass_ok = verify_password(password or "", settings.admin_password_hash)
    else:
        pass_ok = hmac.compare_digest(password or "", settings.admin_password)

    if not (user_ok and pass_ok):
        return False, "نام کاربری یا کلمه عبور ادمین اشتباه است."

    if settings.admin_totp_secret:
        if not verify_totp(settings.admin_totp_secret, totp_code, window=1, for_time=for_time):
            return False, "کد احراز هویت دومرحله‌ای (Google Authenticator) اشتباه یا منقضی است."

    return True, "ok"


def _admin_signing_key(secret_key: str) -> bytes:
    return hashlib.sha256(f"admin_session:{secret_key}".encode("utf-8")).digest()


def create_admin_session_token(
    username: str,
    secret_key: str,
    ttl_seconds: int,
    now_ts: Optional[int] = None,
) -> tuple[str, str]:
    """Creates an HMAC-SHA256 signed admin session token containing a random CSRF nonce."""
    issued = now_ts if now_ts is not None else int(utc_now().timestamp())
    csrf_token = secrets.token_urlsafe(24)
    payload = {
        "role": "owner_admin",
        "sub": username,
        "csrf": csrf_token,
        "iat": issued,
        "exp": issued + ttl_seconds,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(_admin_signing_key(secret_key), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{ADMIN_TOKEN_PREFIX}.{payload_b64}.{_b64url_encode(sig)}", csrf_token


def verify_admin_session_token(
    token: str,
    secret_key: str,
    now_ts: Optional[int] = None,
) -> dict[str, Any]:
    """Verifies signed admin session cookie and returns claims (including `csrf`)."""
    parts = (token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != ADMIN_TOKEN_PREFIX:
        raise ValueError("نشست مدیریت نامعتبر است.")

    expected_sig = hmac.new(
        _admin_signing_key(secret_key),
        parts[1].encode("ascii"),
        hashlib.sha256,
    ).digest()
    try:
        actual_sig = _b64url_decode(parts[2])
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise ValueError("امضای نشست مدیریت معتبر نیست.")
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:
        raise ValueError("نشست مدیریت معتبر نیست.") from exc

    if claims.get("role") != "owner_admin":
        raise ValueError("دسترسی مجاز نیست.")

    now_val = now_ts if now_ts is not None else int(utc_now().timestamp())
    if int(claims.get("exp", 0)) < now_val:
        raise ValueError("نشست مدیریت منقضی شده است.")
    return claims
