"""Cryptographic primitives: Ed25519 offline license tokens, passwords, OTP & session tokens."""

import base64
import hashlib
import hmac
import json
from pathlib import Path
import secrets
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .config import utc_now

LICENSE_TOKEN_PREFIX = "v1"
SESSION_TOKEN_PREFIX = "nemov_sess_v1"
PBKDF2_ITERATIONS = 310_000


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


class Ed25519KeyManager:
    """Loads/generates an Ed25519 keypair and signs/verifies compact offline license tokens."""

    def __init__(self, seed_bytes: bytes):
        if len(seed_bytes) != 32:
            raise ValueError("Ed25519 private seed must be exactly 32 bytes.")
        self._private_key = Ed25519PrivateKey.from_private_bytes(seed_bytes)
        self._public_key = self._private_key.public_key()
        raw_pub = self._public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.public_key_b64 = _b64url_encode(raw_pub)

    @classmethod
    def generate(cls) -> "Ed25519KeyManager":
        """Creates a fresh random Ed25519 keypair (primarily for dev/tests)."""
        return cls(secrets.token_bytes(32))

    @classmethod
    def from_env_or_file(cls, env_b64: str, dev_key_path: Optional[Path] = None) -> "Ed25519KeyManager":
        """Loads 32-byte seed from env base64, or reads/creates a persistent local dev key file."""
        if env_b64:
            raw = _b64url_decode(env_b64.strip())
            if len(raw) == 32:
                return cls(raw)
            if len(raw) == 64:
                return cls(raw[:32])
            raise ValueError("LICENSE_ED25519_PRIVATE_KEY_B64 must decode to 32-byte seed.")

        if dev_key_path is not None:
            dev_key_path.parent.mkdir(parents=True, exist_ok=True)
            if dev_key_path.exists():
                stored = dev_key_path.read_text(encoding="utf-8").strip()
                if stored:
                    return cls(_b64url_decode(stored))
            mgr = cls.generate()
            seed_raw = mgr._private_key.private_bytes_raw()
            dev_key_path.write_text(_b64url_encode(seed_raw), encoding="utf-8")
            return mgr

        return cls.generate()

    def sign_license_payload(self, payload: dict[str, Any]) -> str:
        """Signs canonical JSON payload into a portable `v1.<payload>.<sig>` token."""
        canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
        payload_b64 = _b64url_encode(canonical)
        sig_bytes = self._private_key.sign(canonical)
        sig_b64 = _b64url_encode(sig_bytes)
        return f"{LICENSE_TOKEN_PREFIX}.{payload_b64}.{sig_b64}"

    @staticmethod
    def verify_license_token(token: str, public_key_b64: str) -> dict[str, Any]:
        """Verifies Ed25519 token signature and returns decoded payload dict, raising ValueError on tamper."""
        parts = (token or "").strip().split(".")
        if len(parts) != 3 or parts[0] != LICENSE_TOKEN_PREFIX:
            raise ValueError("فرمت توکن لایسنس نامعتبر است.")

        try:
            payload_bytes = _b64url_decode(parts[1])
            sig_bytes = _b64url_decode(parts[2])
            if _b64url_encode(payload_bytes) != parts[1] or _b64url_encode(sig_bytes) != parts[2]:
                raise ValueError("غیرمتعارف بودن کدگذاری توکن لایسنس")
            pub_bytes = _b64url_decode(public_key_b64)
            pub_key = Ed25519PublicKey.from_public_bytes(pub_bytes)
            pub_key.verify(sig_bytes, payload_bytes)
            decoded = json.loads(payload_bytes.decode("utf-8"))
        except (InvalidSignature, ValueError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("امضای دیجیتال توکن لایسنس نامعتبر یا دستکاری‌شده است.") from exc

        if not isinstance(decoded, dict):
            raise ValueError("ساختار توکن لایسنس نامعتبر است.")
        return decoded


def hash_hwid(raw_hwid: str) -> str:
    """Computes normalized SHA-256 hex digest of a machine hardware ID."""
    cleaned = (raw_hwid or "").strip().upper()
    if len(cleaned) < 6:
        raise ValueError("شناسه سخت‌افزاری دستگاه نامعتبر است.")
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    """Hashes a user password with PBKDF2-HMAC-SHA256 and a random 16-byte salt."""
    if not password or len(password) < 6:
        raise ValueError("کلمه عبور باید حداقل ۶ کاراکتر باشد.")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${_b64url_encode(salt)}${_b64url_encode(dk)}"


def verify_password(password: str, stored_hash: Optional[str]) -> bool:
    """Verifies a plaintext password against a stored PBKDF2-SHA256 hash."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        iters = int(parts[1])
        salt = _b64url_decode(parts[2])
        expected = _b64url_decode(parts[3])
    except Exception:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
    return hmac.compare_digest(candidate, expected)


def hash_otp(phone: str, code: str, secret_key: str) -> str:
    """Computes keyed HMAC-SHA256 digest of a phone+OTP pair."""
    msg = f"{phone}:{code.strip()}".encode("utf-8")
    return hmac.new(secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def create_session_token(
    account_id: int,
    phone: str,
    secret_key: str,
    ttl_seconds: int,
    now_ts: Optional[int] = None,
) -> str:
    """Creates an HMAC-SHA256 signed stateless bearer session token."""
    issued = now_ts if now_ts is not None else int(utc_now().timestamp())
    payload = {"sub": account_id, "phone": phone, "iat": issued, "exp": issued + ttl_seconds}
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(secret_key.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{SESSION_TOKEN_PREFIX}.{payload_b64}.{_b64url_encode(sig)}"


def verify_session_token(
    token: str,
    secret_key: str,
    now_ts: Optional[int] = None,
) -> dict[str, Any]:
    """Validates bearer session signature and expiry, returning decoded claims."""
    parts = (token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != SESSION_TOKEN_PREFIX:
        raise ValueError("توکن نشست کاربری نامعتبر است.")

    expected_sig = hmac.new(
        secret_key.encode("utf-8"),
        parts[1].encode("ascii"),
        hashlib.sha256,
    ).digest()
    try:
        actual_sig = _b64url_decode(parts[2])
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise ValueError("امضای توکن نامعتبر است.")
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:
        raise ValueError("نشست کاربری معتبر نیست.") from exc

    now_val = now_ts if now_ts is not None else int(utc_now().timestamp())
    if int(claims.get("exp", 0)) < now_val:
        raise ValueError("نشست کاربری منقضی شده است.")
    return claims
