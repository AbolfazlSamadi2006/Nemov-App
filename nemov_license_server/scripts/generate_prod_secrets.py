"""Generates fresh, zero-hardcoded-secret production credentials for nemov_license_server."""

import argparse
from pathlib import Path
import secrets
import sys
from typing import Optional

try:
    from ..app.admin_auth import build_otpauth_uri, generate_totp_secret
    from ..app.config import normalize_admin_path
    from ..app.crypto import Ed25519KeyManager, _b64url_encode, hash_password
except ImportError:
    _SERVER_DIR = Path(__file__).resolve().parent.parent
    if str(_SERVER_DIR) not in sys.path:
        sys.path.insert(0, str(_SERVER_DIR))
    from app.admin_auth import build_otpauth_uri, generate_totp_secret
    from app.config import normalize_admin_path
    from app.crypto import Ed25519KeyManager, _b64url_encode, hash_password


def generate_production_bundle(
    admin_username: str = "abolfazl",
    admin_password: Optional[str] = None,
) -> dict[str, str]:
    """Builds a fresh set of Runflare env vars, Ed25519 keys, PBKDF2 admin hash, and TOTP URI."""
    clean_username = (admin_username or "abolfazl").strip() or "abolfazl"
    resolved_password = (admin_password or "").strip() or secrets.token_urlsafe(18)
    if len(resolved_password) < 6:
        raise ValueError("رمز عبور ادمین باید حداقل ۶ کاراکتر باشد.")

    key_mgr = Ed25519KeyManager.generate()
    private_seed_b64 = _b64url_encode(key_mgr._private_key.private_bytes_raw())
    totp_secret = generate_totp_secret()
    secret_path = normalize_admin_path(f"/nemov-ops-{secrets.token_hex(8)}")

    return {
        "LICENSE_ED25519_PRIVATE_KEY_B64": private_seed_b64,
        "NEMOV_LICENSE_PUBLIC_KEY_B64": key_mgr.public_key_b64,
        "SESSION_SECRET_KEY": secrets.token_hex(32),
        "ADMIN_SECRET_PATH": secret_path,
        "ADMIN_USERNAME": clean_username,
        "ADMIN_PASSWORD_PLAINTEXT": resolved_password,
        "ADMIN_PASSWORD_HASH": hash_password(resolved_password),
        "ADMIN_TOTP_SECRET": totp_secret,
        "ADMIN_TOTP_OTPAUTH_URI": build_otpauth_uri(totp_secret, clean_username),
    }


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate production secrets and Ed25519 keys for nemov_license_server."
    )
    parser.add_argument("--admin-username", default="abolfazl", help="Owner username for hidden admin console")
    parser.add_argument(
        "--admin-password",
        default="",
        help="Optional owner password (minimum 6 chars). Auto-generated if omitted.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entry point printing Runflare environment variables and desktop public key."""
    args = _parse_args(argv)
    bundle = generate_production_bundle(
        admin_username=args.admin_username,
        admin_password=args.admin_password or None,
    )

    print("=== [1] Runflare Server Env Vars (nemov_license_server ONLY - NEVER COMMIT) ===")
    server_keys = (
        "LICENSE_ED25519_PRIVATE_KEY_B64",
        "SESSION_SECRET_KEY",
        "ADMIN_SECRET_PATH",
        "ADMIN_USERNAME",
        "ADMIN_PASSWORD_HASH",
        "ADMIN_TOTP_SECRET",
    )
    for k in server_keys:
        print(f"{k}={bundle[k]}")

    print("\n=== [2] Desktop Client Config (Public Key ONLY - safe to pin in config.py) ===")
    print(f"NEMOV_LICENSE_PUBLIC_KEY_B64={bundle['NEMOV_LICENSE_PUBLIC_KEY_B64']}")

    print("\n=== [3] Save Privately in Password Manager / Google Authenticator ===")
    print(f"ADMIN_PASSWORD (plaintext, do NOT put in Runflare env)={bundle['ADMIN_PASSWORD_PLAINTEXT']}")
    print(f"GOOGLE_AUTHENTICATOR_URI={bundle['ADMIN_TOTP_OTPAUTH_URI']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
