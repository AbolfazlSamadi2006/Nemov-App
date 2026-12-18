"""Zero-cost ASGI host dispatcher routing `license.*` traffic to nemov_license_server."""

import asyncio
import os
from pathlib import Path
import sys
import threading
from typing import Any, Callable, Optional


def _ensure_license_package_on_path() -> None:
    """Adds either unpacked ZIP root or repository root to sys.path so `nemov_license_server` imports cleanly."""
    here = Path(__file__).resolve().parent
    candidates = [here, here.parent.parent]
    for candidate in candidates:
        if (candidate / "nemov_license_server" / "app" / "main.py").exists():
            cand_str = str(candidate)
            if cand_str not in sys.path:
                sys.path.insert(0, cand_str)
            return


def _build_default_license_app() -> Any:
    """Imports and initializes the modular nemov_license_server FastAPI app."""
    _ensure_license_package_on_path()
    from nemov_license_server.app.main import create_app

    return create_app()


def _parse_license_hosts() -> set[str]:
    """Parses comma-separated license hostnames from environment."""
    raw = os.environ.get("LICENSE_HOSTNAMES", "license.nemovapp.ir")
    hosts = {part.strip().lower().split(":")[0] for part in raw.split(",") if part.strip()}
    return hosts or {"license.nemovapp.ir"}


def _extract_request_host(scope: dict[str, Any]) -> str:
    """Extracts lowercased hostname without port from ASGI `host` (preferred) or `x-forwarded-host`."""
    headers = scope.get("headers") or ()
    host_val = ""
    fwd_host = ""
    for k_bytes, v_bytes in headers:
        k = k_bytes.decode("latin-1").lower()
        if k == "host" and not host_val:
            host_val = v_bytes.decode("latin-1")
        elif k == "x-forwarded-host" and not fwd_host:
            fwd_host = v_bytes.decode("latin-1").split(",")[0]
    raw = (host_val or fwd_host).strip().lower()
    if raw.startswith("["):
        end_idx = raw.find("]")
        return raw[: end_idx + 1] if end_idx != -1 else raw
    return raw.split(":")[0]


class HostDispatchASGI:
    """ASGI wrapper dispatching `license.*` hosts to nemov_license_server and all other hosts to cloud_app."""

    def __init__(self, cloud_app: Any, license_app_factory: Optional[Callable[[], Any]] = None) -> None:
        self.cloud_app = cloud_app
        self._license_app_factory = license_app_factory or _build_default_license_app
        self._license_app: Any = None
        self._lock = threading.Lock()

    def get_license_app(self) -> Any:
        """Lazily instantiates and caches the license ASGI app in a thread-safe manner."""
        if self._license_app is None:
            with self._lock:
                if self._license_app is None:
                    self._license_app = self._license_app_factory()
        return self._license_app

    def reset_license_app(self) -> None:
        """Clears cached license ASGI app (used in isolated unit tests)."""
        with self._lock:
            app_obj = self._license_app
            self._license_app = None
        if app_obj is not None:
            engine = getattr(getattr(app_obj, "state", None), "engine", None)
            if engine is not None:
                try:
                    engine.dispose()
                except Exception:
                    pass

    def _is_license_host(self, hostname: str) -> bool:
        if not hostname:
            return False
        if hostname in _parse_license_hosts():
            return True
        return hostname.startswith("license.")

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        scope_type = scope.get("type")
        if scope_type == "lifespan":
            async def _wrapped_send(message: dict[str, Any]) -> None:
                if message.get("type") == "lifespan.startup.complete":
                    if os.environ.get("LICENSE_ED25519_PRIVATE_KEY_B64", "").strip():
                        await asyncio.to_thread(self.get_license_app)
                await send(message)

            await self.cloud_app(scope, receive, _wrapped_send)
            return

        if scope_type in ("http", "websocket"):
            path = scope.get("path") or ""
            if path == "/license" or path.startswith("/license/"):
                base_root = (scope.get("root_path") or "").rstrip("/")
                sub_scope = {
                    **scope,
                    "path": "/license/" if path == "/license" else path,
                    "root_path": f"{base_root}/license",
                }
                if "raw_path" in sub_scope and isinstance(sub_scope["raw_path"], (bytes, bytearray)):
                    raw_p = bytes(sub_scope["raw_path"])
                    if raw_p == b"/license":
                        sub_scope["raw_path"] = b"/license/"
                target = self.get_license_app()
                await target(sub_scope, receive, send)
                return

            hostname = _extract_request_host(scope)
            if self._is_license_host(hostname):
                target = self.get_license_app()
                await target(scope, receive, send)
                return

        await self.cloud_app(scope, receive, send)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.cloud_app, name)
