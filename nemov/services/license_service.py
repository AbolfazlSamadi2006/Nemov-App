"""Desktop License & Subscription Engine: Ed25519 verification, HWID binding, Anti-Clock-Tamper & HTTP client."""

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
from pathlib import Path
import platform
import socket
import time
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PyQt6.QtCore import QThread, pyqtSignal
import requests

import config
from nemov.auth.authentication import CurrentUser
from nemov.utils.hardware_security import HardwareSecurity
from nemov.utils.logger import log_info, log_warning

LICENSE_TOKEN_PREFIX = "v1"

_ALL_FEATURES_TRUE: dict[str, bool] = {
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
}

_ALL_FEATURES_FALSE: dict[str, bool] = {k: False for k in _ALL_FEATURES_TRUE}


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def verify_signed_license_token(token: str, public_key_b64: str) -> dict[str, Any]:
    """Verifies an Ed25519 `v1.<payload>.<sig>` license token offline without contacting the server."""
    parts = (token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != LICENSE_TOKEN_PREFIX:
        raise ValueError("فرمت گواهی لایسنس نامعتبر است.")
    if not public_key_b64:
        raise ValueError("کلید عمومی اعتبارسنجی لایسنس موجود نیست.")

    try:
        payload_bytes = _b64url_decode(parts[1])
        sig_bytes = _b64url_decode(parts[2])
        if _b64url_encode(payload_bytes) != parts[1] or _b64url_encode(sig_bytes) != parts[2]:
            raise ValueError("غیرمتعارف بودن کدگذاری گواهی لایسنس")
        pub_bytes = _b64url_decode(public_key_b64.strip())
        pub_key = Ed25519PublicKey.from_public_bytes(pub_bytes)
        pub_key.verify(sig_bytes, payload_bytes)
        decoded = json.loads(payload_bytes.decode("utf-8"))
    except (InvalidSignature, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("امضای دیجیتال گواهی لایسنس نامعتبر یا دستکاری‌شده است.") from exc

    if not isinstance(decoded, dict):
        raise ValueError("ساختار گواهی لایسنس نامعتبر است.")
    return decoded


def get_machine_hwid_and_hash() -> tuple[str, str]:
    """Returns `(raw_hwid, sha256_hex)` bound cleanly to the current physical machine."""
    raw = ""
    try:
        raw = (HardwareSecurity.get_machine_hwid() or "").strip()
    except Exception:
        raw = ""
    if len(raw) < 6:
        raw = f"NEMOV-{socket.gethostname()}-{platform.node()}".strip()
    cleaned = raw.strip().upper()
    digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    return cleaned, digest


def _parse_iso_ts(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


class LicenseService:
    """Manages local signed license state, Anti-Clock-Tamper anchor, and API calls to license.nemovapp.ir."""

    _instance: Optional["LicenseService"] = None
    STATE_FILENAME = "license_state.json"

    def __init__(
        self,
        server_url: Optional[str] = None,
        public_key_b64: Optional[str] = None,
        enforcement_mode: Optional[str] = None,
        state_paths: Optional[list[Path]] = None,
        http_timeout: float = 10.0,
    ):
        self.server_url = (
            server_url
            if server_url is not None
            else getattr(config, "DEFAULT_LICENSE_SERVER_URL", "https://license.nemovapp.ir")
        ).strip().rstrip("/")
        self.default_public_key_b64 = (
            public_key_b64
            if public_key_b64 is not None
            else getattr(config, "LICENSE_PUBLIC_KEY_B64", "")
        ).strip()
        self.enforcement_mode = (
            enforcement_mode
            if enforcement_mode is not None
            else getattr(config, "LICENSE_ENFORCEMENT_MODE", "soft")
        ).strip().lower()
        self.http_timeout = float(http_timeout)

        if state_paths is not None:
            self._state_paths = [Path(p) for p in state_paths]
        else:
            self._state_paths = [
                config.DATA_DIR / self.STATE_FILENAME,
                config.APPDATA_DATA_DIR / self.STATE_FILENAME,
            ]

        self._raw_hwid, self._hwid_hash = get_machine_hwid_and_hash()
        self._state: dict[str, Any] = self._load_state()
        self._session = requests.Session()

    @classmethod
    def get_instance(cls) -> "LicenseService":
        """Returns the process-wide LicenseService singleton."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Resets cached singleton (primarily for isolated tests)."""
        cls._instance = None

    def _state_hmac_key(self) -> bytes:
        return hashlib.sha256(f"{self._hwid_hash}:nemov_local_state_v1".encode("utf-8")).digest()

    def _sign_state_envelope(self, data: dict[str, Any]) -> str:
        payload_bytes = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
        sig = hmac.new(self._state_hmac_key(), payload_bytes, hashlib.sha256).hexdigest()
        return json.dumps({"data": data, "hmac": sig}, ensure_ascii=False, indent=2)

    def _load_state(self) -> dict[str, Any]:
        best_data: dict[str, Any] = {}
        best_ts = 0.0
        for p in self._state_paths:
            if not p.exists():
                continue
            try:
                envelope = json.loads(p.read_text(encoding="utf-8"))
                data = envelope.get("data")
                sig = str(envelope.get("hmac") or "")
                if not isinstance(data, dict) or not sig:
                    continue
                canonical = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
                expected = hmac.new(self._state_hmac_key(), canonical, hashlib.sha256).hexdigest()
                if not hmac.compare_digest(sig, expected):
                    log_warning(f"Integrity check failed for license state at {p}; ignoring tampered copy.")
                    continue
                ts = float(data.get("last_seen_utc_ts") or 0.0)
                if ts >= best_ts or not best_data:
                    best_ts = ts
                    best_data = data
            except Exception:
                continue
        return best_data

    def _save_state(self) -> None:
        local_now = time.time()
        prev_ts = float(self._state.get("last_seen_utc_ts") or 0.0)
        self._state["last_seen_utc_ts"] = max(prev_ts, local_now)
        raw = self._sign_state_envelope(self._state)
        for p in self._state_paths:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(raw, encoding="utf-8")
            except Exception:
                pass

    def has_stored_session(self) -> bool:
        """Returns True if a Nemov account bearer token is saved locally."""
        return bool(self._state.get("session_token"))

    def get_account_summary(self) -> dict[str, Any]:
        """Returns saved account metadata (`phone`, `full_name`, `device_id`)."""
        return {
            "phone": self._state.get("phone", ""),
            "full_name": self._state.get("full_name", ""),
            "active_devices_count": int(self._state.get("active_devices_count") or 0),
        }

    def _headers(self) -> dict[str, str]:
        tok = self._state.get("session_token", "")
        hdrs = {"Accept": "application/json"}
        if tok:
            hdrs["Authorization"] = f"Bearer {tok}"
        return hdrs

    def _ensure_public_key(self) -> str:
        pub = (self._state.get("public_key_b64") or self.default_public_key_b64 or "").strip()
        if pub:
            return pub
        try:
            r = self._session.get(f"{self.server_url}/api/v1/public-key", timeout=self.http_timeout)
            if r.status_code == 200:
                pub = (r.json().get("public_key_b64") or "").strip()
                if pub:
                    self._state["public_key_b64"] = pub
                    self._save_state()
                    return pub
        except Exception:
            pass
        return ""

    def _api_post(self, path: str, body: dict[str, Any], with_auth: bool = False) -> tuple[int, dict[str, Any]]:
        url = f"{self.server_url}{path}"
        headers = self._headers() if with_auth else {"Accept": "application/json"}
        try:
            resp = self._session.post(url, json=body, headers=headers, timeout=self.http_timeout)
            try:
                data = resp.json()
            except Exception:
                data = {"detail": f"پاسخ نامعتبر از سرور ({resp.status_code})"}
            return resp.status_code, data
        except requests.RequestException as exc:
            return 0, {"code": "OFFLINE", "online": False, "detail": f"عدم دسترسی به اینترنت یا سرور لایسنس: {exc}"}

    def _api_get(self, path: str, with_auth: bool = True) -> tuple[int, dict[str, Any]]:
        url = f"{self.server_url}{path}"
        headers = self._headers() if with_auth else {"Accept": "application/json"}
        try:
            resp = self._session.get(url, headers=headers, timeout=self.http_timeout)
            try:
                data = resp.json()
            except Exception:
                data = {"detail": f"پاسخ نامعتبر از سرور ({resp.status_code})"}
            return resp.status_code, data
        except requests.RequestException as exc:
            return 0, {"code": "OFFLINE", "online": False, "detail": f"عدم دسترسی به اینترنت یا سرور لایسنس: {exc}"}

    def request_otp(self, phone: str, purpose: str = "login") -> tuple[bool, dict[str, Any]]:
        """Requests a 5-digit SMS OTP code for central Nemov account login/signup."""
        code_http, data = self._api_post("/api/v1/auth/request-otp", {"phone": phone, "purpose": purpose})
        return (code_http == 200), data

    def verify_otp(
        self,
        phone: str,
        code: str,
        full_name: str = "",
        password: str = "",
        include_hwid: bool = True,
    ) -> tuple[bool, dict[str, Any]]:
        """Verifies OTP, stores session token cleanly, and fetches server public key."""
        payload: dict[str, Any] = {"phone": phone, "code": code}
        if full_name.strip():
            payload["full_name"] = full_name.strip()
        if password:
            payload["password"] = password
        if include_hwid:
            payload["hwid"] = self._raw_hwid

        code_http, data = self._api_post("/api/v1/auth/verify-otp", payload)
        if code_http == 200 and data.get("session_token"):
            self._store_auth_session(data)
            return True, data
        return False, data

    def login_with_password(
        self,
        phone: str,
        password: str,
        include_hwid: bool = True,
    ) -> tuple[bool, dict[str, Any]]:
        """Authenticates coach via phone + password and persists session."""
        payload: dict[str, Any] = {"phone": phone, "password": password}
        if include_hwid:
            payload["hwid"] = self._raw_hwid
        code_http, data = self._api_post("/api/v1/auth/login", payload)
        if code_http == 200 and data.get("session_token"):
            self._store_auth_session(data)
            return True, data
        return False, data

    def _store_auth_session(self, auth_data: dict[str, Any]) -> None:
        acc = auth_data.get("account") or {}
        self._state["session_token"] = auth_data["session_token"]
        self._state["phone"] = acc.get("phone", "")
        self._state["full_name"] = acc.get("full_name", "")
        self._ensure_public_key()
        self._save_state()

    def activate_current_device(
        self,
        device_name: str = "",
        app_version: str = "",
    ) -> tuple[bool, dict[str, Any]]:
        """Registers current PC HWID with the server and caches the signed Ed25519 token."""
        dname = (device_name or socket.gethostname() or "کامپیوتر دسکتاپ").strip()
        os_info = f"{platform.system()} {platform.release()}".strip()
        ver = app_version or getattr(config, "APP_VERSION", "")
        self._ensure_public_key()

        code_http, data = self._api_post(
            "/api/v1/license/activate",
            {
                "hwid": self._raw_hwid,
                "device_name": dname,
                "os_info": os_info,
                "app_version": ver,
            },
            with_auth=True,
        )
        if code_http == 200 and data.get("license_token"):
            self._record_server_license(data)
            log_info(f"Nemov license activated on device '{dname}': {data.get('license', {}).get('plan_code')}")
            return True, data
        return False, data

    def list_devices(self) -> tuple[bool, dict[str, Any]]:
        """Fetches active devices and monthly self-service switch usage."""
        code_http, data = self._api_get("/api/v1/devices", with_auth=True)
        return (code_http == 200), data

    def deactivate_device(self, device_id: int) -> tuple[bool, dict[str, Any]]:
        """Deactivates a previous device slot via self-service."""
        code_http, data = self._api_post(f"/api/v1/devices/{int(device_id)}/deactivate", {}, with_auth=True)
        return (code_http == 200), data

    def send_heartbeat(self) -> tuple[bool, dict[str, Any]]:
        """Contacts server to refresh signed Ed25519 token and detect remote upgrades/deactivations."""
        if not self.has_stored_session():
            return False, {"code": "NO_SESSION", "online": False, "detail": "حساب کاربری نِمو متصل نشده است."}

        self._ensure_public_key()
        code_http, data = self._api_post(
            "/api/v1/license/heartbeat",
            {"hwid": self._raw_hwid, "app_version": getattr(config, "APP_VERSION", "")},
            with_auth=True,
        )
        if code_http == 200 and data.get("license_token"):
            self._record_server_license(data)
            data["online"] = True
            return True, data

        if code_http == 0:
            return False, {"code": "OFFLINE", "online": False, "detail": data.get("detail", "")}

        err_code = data.get("code", "")
        if code_http in (401, 403) and err_code in ("DEVICE_DEACTIVATED", "ACCOUNT_BLOCKED", "INVALID_SESSION"):
            self._state.pop("license_token", None)
            if err_code in ("ACCOUNT_BLOCKED", "INVALID_SESSION"):
                self._state.pop("session_token", None)
            self._save_state()
        data["online"] = True
        return False, data

    def _record_server_license(self, resp_data: dict[str, Any]) -> None:
        self._state["license_token"] = resp_data["license_token"]
        if "active_devices" in resp_data:
            self._state["active_devices_count"] = len(resp_data["active_devices"])
        elif "active_devices_count" in resp_data:
            self._state["active_devices_count"] = int(resp_data["active_devices_count"])

        lic = resp_data.get("license") or {}
        srv_ts = _parse_iso_ts(lic.get("server_time")) or time.time()
        local_ts = time.time()
        prev_ts = float(self._state.get("last_seen_utc_ts") or 0.0)
        self._state["last_seen_utc_ts"] = max(prev_ts, srv_ts, local_ts)
        self._save_state()

    def logout_license_account(self) -> None:
        """Clears cached session & license token locally (preserving monotonic clock anchor)."""
        prev_ts = float(self._state.get("last_seen_utc_ts") or time.time())
        pub = self._state.get("public_key_b64", "")
        self._state = {"last_seen_utc_ts": prev_ts}
        if pub:
            self._state["public_key_b64"] = pub
        self._save_state()

    def record_monotonic_tick(self, now: Optional[datetime] = None) -> None:
        """Advances monotonic clock anchor if system clock moved forward."""
        now_ts = (now.astimezone(timezone.utc).timestamp() if now else time.time())
        prev = float(self._state.get("last_seen_utc_ts") or 0.0)
        if now_ts > prev + 60:
            self._state["last_seen_utc_ts"] = now_ts
            self._save_state()

    @staticmethod
    def is_developer_session() -> bool:
        """Returns True only when the developer/owner desktop admin account is logged in."""
        try:
            user = CurrentUser.get()
            if not user:
                return False
            return bool(CurrentUser.is_admin() and (user.username or "").strip().lower() in ("abolfazl", "admin"))
        except Exception:
            return False

    def get_effective_state(self, now: Optional[datetime] = None) -> dict[str, Any]:
        """Computes offline-verifiable subscription state, days remaining, Anti-Clock-Tamper & features."""
        local_ts = (
            (now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)).timestamp()
            if now is not None
            else time.time()
        )
        stored_anchor = float(self._state.get("last_seen_utc_ts") or 0.0)
        clock_tampered = bool(stored_anchor > 0 and local_ts < (stored_anchor - 600))
        effective_ts = max(local_ts, stored_anchor)

        if self.is_developer_session():
            return {
                "state": "developer",
                "plan_code": "gold",
                "plan_title_fa": "حساب توسعه‌دهنده",
                "star_color": "gold",
                "days_remaining": 999,
                "grace_hours_remaining": 0,
                "warning_level": "none",
                "is_read_only": False,
                "clock_tampered": False,
                "features": dict(_ALL_FEATURES_TRUE),
                "max_devices": 99,
                "active_devices_count": 1,
                "is_developer_bypass": True,
                "is_enforced": False,
                "phone": self._state.get("phone", ""),
            }

        token = self._state.get("license_token", "")
        pub_key = (self._state.get("public_key_b64") or self.default_public_key_b64 or "").strip()

        if token and pub_key:
            try:
                payload = verify_signed_license_token(token, pub_key)
                if payload.get("hwid_hash") != self._hwid_hash:
                    raise ValueError("گواهی لایسنس متعلق به دستگاه دیگری است.")
                return self._evaluate_signed_payload(payload, effective_ts, clock_tampered)
            except Exception as exc:
                log_warning(f"Offline license token rejected: {exc}")

        if self.enforcement_mode == "strict":
            return {
                "state": "unactivated_strict",
                "plan_code": "none",
                "plan_title_fa": "بدون اشتراک فعال",
                "star_color": "none",
                "days_remaining": 0,
                "grace_hours_remaining": 0,
                "warning_level": "expired",
                "is_read_only": True,
                "clock_tampered": clock_tampered,
                "features": dict(_ALL_FEATURES_FALSE),
                "max_devices": 1,
                "active_devices_count": 0,
                "is_developer_bypass": False,
                "is_enforced": True,
                "phone": self._state.get("phone", ""),
            }

        return {
            "state": "unactivated_soft",
            "plan_code": "trial_available",
            "plan_title_fa": "آماده فعال‌سازی (۵ روز رایگان)",
            "star_color": "none",
            "days_remaining": 0,
            "grace_hours_remaining": 0,
            "warning_level": "none",
            "is_read_only": False,
            "clock_tampered": clock_tampered,
            "features": dict(_ALL_FEATURES_TRUE),
            "max_devices": 1,
            "active_devices_count": 0,
            "is_developer_bypass": False,
            "is_enforced": False,
            "phone": self._state.get("phone", ""),
        }

    def _evaluate_signed_payload(
        self,
        payload: dict[str, Any],
        effective_ts: float,
        clock_tampered: bool,
    ) -> dict[str, Any]:
        plan_code = str(payload.get("plan_code") or "bronze")
        plan_title = str(payload.get("plan_title_fa") or plan_code)
        star_color = str(payload.get("star_color") or "bronze")
        max_devices = int(payload.get("max_devices") or 1)
        raw_features = payload.get("features") or {}
        features = {**_ALL_FEATURES_FALSE, **raw_features}

        server_state = str(payload.get("state") or "no_subscription")
        exp_ts = _parse_iso_ts(payload.get("expires_at"))
        grace_ts = _parse_iso_ts(payload.get("grace_until")) or exp_ts

        if server_state == "no_subscription" or exp_ts is None:
            return {
                "state": "no_subscription",
                "plan_code": "none",
                "plan_title_fa": "بدون اشتراک",
                "star_color": "none",
                "days_remaining": 0,
                "grace_hours_remaining": 0,
                "warning_level": "expired",
                "is_read_only": True,
                "clock_tampered": clock_tampered,
                "features": dict(_ALL_FEATURES_FALSE),
                "max_devices": max_devices,
                "active_devices_count": int(self._state.get("active_devices_count") or 1),
                "is_developer_bypass": False,
                "is_enforced": True,
                "phone": str(payload.get("phone") or ""),
            }

        if effective_ts < exp_ts:
            state = "trial" if server_state == "trial" else "active"
            rem_sec = max(0.0, exp_ts - effective_ts)
            days_rem = max(1, math.ceil(rem_sec / 86400.0))
            if days_rem <= 3:
                warning = "3_days"
            elif days_rem <= 7:
                warning = "7_days"
            else:
                warning = "none"
            grace_hours = 0
            is_read_only = False
            eff_features = features
        elif grace_ts and effective_ts < grace_ts:
            state = "grace_day"
            days_rem = 0
            grace_hours = max(1, math.ceil((grace_ts - effective_ts) / 3600.0))
            warning = "grace_day"
            is_read_only = False
            eff_features = features
        else:
            state = "expired_readonly"
            days_rem = 0
            grace_hours = 0
            warning = "expired"
            is_read_only = True
            eff_features = dict(_ALL_FEATURES_FALSE)

        return {
            "state": state,
            "plan_code": plan_code,
            "plan_title_fa": plan_title,
            "star_color": star_color,
            "days_remaining": days_rem,
            "grace_hours_remaining": grace_hours,
            "warning_level": warning,
            "is_read_only": is_read_only,
            "clock_tampered": clock_tampered,
            "features": eff_features,
            "max_devices": max_devices,
            "active_devices_count": int(self._state.get("active_devices_count") or 1),
            "is_developer_bypass": False,
            "is_enforced": True,
            "phone": str(payload.get("phone") or ""),
        }

    def has_feature(self, feature_key: str, now: Optional[datetime] = None) -> bool:
        """Returns True if the given feature key is permitted under the active subscription."""
        st = self.get_effective_state(now=now)
        if st["is_read_only"]:
            return False
        return bool(st["features"].get(feature_key, False))

    def can_write(self, now: Optional[datetime] = None) -> bool:
        """Returns True unless the app is in Read-Only expired or clock-tampered lockdown."""
        st = self.get_effective_state(now=now)
        return not bool(st["is_read_only"])


class LicenseHeartbeatWorker(QThread):
    """Non-blocking background worker refreshing signed Ed25519 license state and online status."""

    finished_signal = pyqtSignal(bool, dict)

    def __init__(self, license_service: Optional[LicenseService] = None, parent=None):
        super().__init__(parent)
        self._svc = license_service or LicenseService.get_instance()

    def run(self):
        try:
            ok, data = self._svc.send_heartbeat()
            self.finished_signal.emit(ok, data)
        except Exception as exc:
            self.finished_signal.emit(False, {"code": "OFFLINE", "online": False, "detail": str(exc)})
