"""Windows custom URL protocol (`nemov://`) registration & Single-Instance IPC handoff."""

from __future__ import annotations

import getpass
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlsplit

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

PROTOCOL_SCHEME = "nemov"
_PROTOCOL_PREFIX = f"{PROTOCOL_SCHEME}://"


def _sanitize_token(raw: str) -> str:
    clean = re.sub(r"[^0-9A-Za-z_\-]", "_", str(raw or "").strip())
    return clean or "user"


def get_ipc_server_name() -> str:
    """Returns a deterministic per-user QLocalServer name for single-instance handoff."""
    try:
        user = getpass.getuser()
    except Exception:
        user = os.environ.get("USERNAME") or os.environ.get("USER") or "user"
    return f"nemov_desktop_ipc_v1_{_sanitize_token(user)}"


def build_protocol_command(
    executable: Optional[str] = None,
    script_path: Optional[str] = None,
    frozen: Optional[bool] = None,
) -> str:
    """Builds the Windows shell open command line for `nemov://` URLs."""
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    exe = str(executable or sys.executable)
    if is_frozen:
        return f'"{exe}" "%1"'
    if script_path is None:
        script_path = str(Path(__file__).resolve().parents[2] / "main.py")
    return f'"{exe}" "{script_path}" "%1"'


def register_nemov_url_protocol(
    executable: Optional[str] = None,
    script_path: Optional[str] = None,
    icon_path: Optional[str] = None,
) -> bool:
    """Registers `nemov://` under HKCU\\Software\\Classes\\nemov (no admin/UAC required)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        base_key_path = rf"Software\Classes\{PROTOCOL_SCHEME}"
        cmd = build_protocol_command(executable=executable, script_path=script_path)
        if icon_path is None:
            candidate = Path(__file__).resolve().parents[2] / "resources" / "images" / "app_icon.ico"
            if candidate.exists():
                icon_path = str(candidate)
            else:
                icon_path = str(executable or sys.executable)

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:Nemov Desktop Protocol")
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base_key_path}\DefaultIcon") as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, f'"{icon_path}",0')

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{base_key_path}\shell\open\command") as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, cmd)

        return True
    except Exception:
        return False


def parse_nemov_deep_link(raw_url: str) -> Optional[dict]:
    """Parses a `nemov://` URL into a normalized payload dict, or None if invalid."""
    if not isinstance(raw_url, str):
        return None
    text = raw_url.strip()
    if not text or not text.lower().startswith(_PROTOCOL_PREFIX):
        return None
    try:
        parsed = urlsplit(text)
    except Exception:
        return None
    if parsed.scheme.lower() != PROTOCOL_SCHEME:
        return None

    action = (parsed.netloc or parsed.path.lstrip("/")).strip("/").lower()
    if not action:
        return None

    qs = parse_qs(parsed.query, keep_blank_values=False)

    def _first(name: str) -> str:
        vals = qs.get(name) or []
        return str(vals[0]).strip() if vals else ""

    return {
        "action": action,
        "type": _first("type").lower(),
        "status": _first("status").lower(),
        "track_id": _first("track_id"),
        "invoice": _first("invoice"),
        "url": text,
    }


def extract_deep_link_from_argv(argv: list[str]) -> Optional[str]:
    """Returns the first valid `nemov://` CLI argument from argv[1:], or None."""
    for arg in (argv or [])[1:]:
        if isinstance(arg, str) and arg.strip().lower().startswith(_PROTOCOL_PREFIX):
            return arg.strip()
    return None


def try_forward_to_running_instance(
    url: str,
    server_name: Optional[str] = None,
    timeout_ms: int = 350,
) -> bool:
    """Forwards a deep-link URL to an already-running Nemov desktop instance via QLocalSocket."""
    if not parse_nemov_deep_link(url):
        return False
    target_name = server_name or get_ipc_server_name()
    sock = QLocalSocket()
    try:
        sock.connectToServer(target_name)
        if not sock.waitForConnected(timeout_ms):
            return False
        data = (json.dumps({"url": url}, ensure_ascii=False) + "\n").encode("utf-8")
        written = sock.write(data)
        if written <= 0:
            sock.abort()
            return False
        sock.flush()
        sock.waitForBytesWritten(timeout_ms)
        sock.disconnectFromServer()
        return True
    except Exception:
        return False
    finally:
        sock.deleteLater()


def bring_window_to_front(window) -> None:
    """Restores a minimized window and raises/activates it safely on Windows."""
    if window is None:
        return
    try:
        if window.isMinimized():
            window.showNormal()
        if not window.isVisible():
            window.show()
        window.raise_()
        window.activateWindow()
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.user32.SetForegroundWindow(int(window.winId()))
            except Exception:
                pass
    except Exception:
        pass


class NemovSingleInstanceBridge(QObject):
    """Listens on a per-user QLocalServer for forwarded `nemov://` deep-link URLs."""

    deep_link_received = pyqtSignal(dict)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._server: Optional[QLocalServer] = None
        self._server_name: str = ""

    @property
    def server_name(self) -> str:
        return self._server_name

    def start_listening(self, server_name: Optional[str] = None) -> bool:
        target_name = server_name or get_ipc_server_name()
        self.close()

        # Check whether another live instance already owns this socket
        probe = QLocalSocket()
        probe.connectToServer(target_name)
        if probe.waitForConnected(100):
            probe.disconnectFromServer()
            probe.deleteLater()
            return False
        probe.deleteLater()

        QLocalServer.removeServer(target_name)
        server = QLocalServer(self)
        if not server.listen(target_name):
            server.deleteLater()
            return False
        server.newConnection.connect(self._on_new_connection)
        self._server = server
        self._server_name = target_name
        return True

    def _on_new_connection(self):
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is None:
                continue
            client.readyRead.connect(lambda c=client: self._read_client(c))
            client.disconnected.connect(client.deleteLater)
            if client.bytesAvailable() > 0:
                self._read_client(client)

    def _read_client(self, client: QLocalSocket):
        try:
            raw = bytes(client.readAll()).decode("utf-8", errors="ignore")
        except Exception:
            return
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            url = line
            if line.startswith("{"):
                try:
                    obj = json.loads(line)
                    url = str(obj.get("url") or "")
                except Exception:
                    continue
            parsed = parse_nemov_deep_link(url)
            if parsed is not None:
                self.deep_link_received.emit(parsed)

    def close(self):
        if self._server is not None:
            try:
                self._server.close()
            except Exception:
                pass
            if self._server_name:
                try:
                    QLocalServer.removeServer(self._server_name)
                except Exception:
                    pass
            self._server.deleteLater()
            self._server = None
            self._server_name = ""
