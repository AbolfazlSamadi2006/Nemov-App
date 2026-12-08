"""
Windows-resilient camera discovery and live capture backend.

Supports:
1. OpenCV (DirectShow / Media Foundation / Default)
2. QtMultimedia device discovery
3. Bundled imageio-ffmpeg DirectShow enumeration & low-latency MJPEG pipe fallback
"""

from dataclasses import dataclass
import os
import re
import subprocess
import threading
import time
from typing import Optional

import cv2
import numpy as np


_DSHOW_DEV_RE = re.compile(r'\[dshow\s+@[^\]]+\]\s+"([^"]+)"\s+\((video|audio|none)\)', re.IGNORECASE)
_DSHOW_ALT_RE = re.compile(r'\[dshow\s+@[^\]]+\]\s+Alternative name\s+"([^"]+)"', re.IGNORECASE)


@dataclass(frozen=True)
class CameraDevice:
    """Represents a discovered video input device across OpenCV / Qt / ffmpeg backends."""

    label: str
    index: Optional[int] = None
    dshow_name: Optional[str] = None
    dshow_alt_name: Optional[str] = None


def _get_ffmpeg_exe() -> Optional[str]:
    """Safely returns bundled ffmpeg executable path if present."""
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return None


def _win_no_window_flag() -> int:
    """Prevents console windows flashing when invoking ffmpeg on Windows."""
    if os.name == "nt":
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    return 0


def parse_ffmpeg_dshow_video_devices(stderr_text: str) -> list[CameraDevice]:
    """
    Parses `ffmpeg -list_devices true -f dshow -i dummy` output into active CameraDevice entries.
    Skips audio endpoints and inactive `(none)` virtual cameras.
    """
    if not stderr_text:
        return []

    raw_entries: list[list[Optional[str]]] = []
    last_is_video = False

    for line in str(stderr_text).splitlines():
        dev_match = _DSHOW_DEV_RE.search(line)
        if dev_match:
            dev_name = dev_match.group(1).strip()
            dev_kind = dev_match.group(2).strip().lower()
            if dev_kind == "video" and dev_name:
                raw_entries.append([dev_name, None])
                last_is_video = True
            else:
                last_is_video = False
            continue

        alt_match = _DSHOW_ALT_RE.search(line)
        if alt_match and last_is_video and raw_entries:
            raw_entries[-1][1] = alt_match.group(1).strip() or None
            last_is_video = False
            continue

        if dev_match is None and alt_match is None:
            # Reset only on unrelated lines so trailing non-device lines cannot attach late alt names
            if line.strip():
                last_is_video = False

    devices: list[CameraDevice] = []
    for idx, (name, alt_name) in enumerate(raw_entries):
        devices.append(
            CameraDevice(
                label=name,
                index=idx,
                dshow_name=name,
                dshow_alt_name=alt_name,
            )
        )
    return devices


def discover_cameras(max_cv_probe: int = 4) -> list[CameraDevice]:
    """
    Discovers usable cameras using ffmpeg DirectShow (Windows), QtMultimedia,
    and OpenCV index probing fallback.
    """
    devices: list[CameraDevice] = []

    if os.name == "nt":
        ff_exe = _get_ffmpeg_exe()
        if ff_exe:
            try:
                proc = subprocess.run(
                    [ff_exe, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                    creationflags=_win_no_window_flag(),
                )
                devices.extend(parse_ffmpeg_dshow_video_devices(proc.stderr or ""))
            except Exception:
                pass

    seen_labels = {d.label.strip().lower() for d in devices if d.label}

    try:
        from PyQt6.QtMultimedia import QMediaDevices

        qt_devices = QMediaDevices.videoInputs()
        for idx, dev in enumerate(qt_devices):
            desc = (dev.description() or f"دوربین {idx + 1}").strip()
            if desc.lower() not in seen_labels:
                devices.append(
                    CameraDevice(
                        label=desc,
                        index=idx,
                        dshow_name=desc if os.name == "nt" else None,
                    )
                )
                seen_labels.add(desc.lower())
    except Exception:
        pass

    if not devices:
        backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF] if os.name == "nt" else [cv2.CAP_ANY]
        for idx in range(max(1, int(max_cv_probe))):
            for backend in backends:
                cap = None
                try:
                    cap = cv2.VideoCapture(idx, backend)
                    if cap and cap.isOpened():
                        devices.append(CameraDevice(label=f"دوربین {idx + 1}", index=idx))
                        break
                except Exception:
                    pass
                finally:
                    if cap is not None:
                        try:
                            cap.release()
                        except Exception:
                            pass

    return devices


class FfmpegDshowCapture:
    """
    OpenCV VideoCapture-compatible DirectShow reader backed by bundled ffmpeg MJPEG pipe.
    Keeps only the latest frame in memory and terminates cleanly on release().
    """

    def __init__(self, device_name: str, ffmpeg_exe: Optional[str] = None, startup_timeout: float = 3.5):
        self.device_name = str(device_name or "").strip()
        self.ffmpeg_exe = ffmpeg_exe or _get_ffmpeg_exe()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._first_frame_event = threading.Event()
        self._latest_jpg: Optional[bytes] = None
        self._cached_frame: Optional[np.ndarray] = None
        self._opened = False
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None

        if not self.device_name or not self.ffmpeg_exe or not os.path.exists(self.ffmpeg_exe):
            return

        cmd = [
            self.ffmpeg_exe,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "dshow",
            "-rtbufsize",
            "64M",
            "-i",
            f"video={self.device_name}",
            "-vf",
            "scale='min(1280,iw)':-2",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "-q:v",
            "4",
            "pipe:1",
        ]

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=_win_no_window_flag(),
            )
        except Exception:
            self._proc = None
            return

        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

        deadline = time.monotonic() + max(0.5, float(startup_timeout))
        while not self._first_frame_event.wait(timeout=0.05):
            if self._stop_event.is_set():
                break
            if self._proc is None or self._proc.poll() is not None:
                break
            if time.monotonic() >= deadline:
                break

        if self._first_frame_event.is_set() and not self._stop_event.is_set():
            self._opened = True
        else:
            self.release()

    def _reader_loop(self) -> None:
        buf = bytearray()
        proc = self._proc
        stdout = proc.stdout if proc is not None else None
        if stdout is None:
            return

        try:
            while not self._stop_event.is_set():
                chunk = stdout.read(16384)
                if not chunk:
                    break
                buf.extend(chunk)

                if len(buf) > 8 * 1024 * 1024:
                    last_soi = buf.rfind(b"\xff\xd8")
                    if last_soi > 0:
                        del buf[:last_soi]
                    else:
                        buf.clear()

                newest_jpg: Optional[bytes] = None
                while True:
                    soi = buf.find(b"\xff\xd8")
                    if soi == -1:
                        buf.clear()
                        break
                    if soi > 0:
                        del buf[:soi]
                    eoi = buf.find(b"\xff\xd9", 2)
                    if eoi == -1:
                        break
                    newest_jpg = bytes(buf[: eoi + 2])
                    del buf[: eoi + 2]

                if newest_jpg is not None:
                    if not self._first_frame_event.is_set():
                        arr = np.frombuffer(newest_jpg, dtype=np.uint8)
                        decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                        if decoded is not None and decoded.size > 0:
                            with self._lock:
                                self._latest_jpg = newest_jpg
                                self._cached_frame = decoded
                            self._first_frame_event.set()
                    else:
                        with self._lock:
                            self._latest_jpg = newest_jpg
                            self._cached_frame = None
        except Exception:
            pass

    def isOpened(self) -> bool:
        return bool(
            self._opened
            and not self._stop_event.is_set()
            and self._proc is not None
            and self._proc.poll() is None
        )

    def read(self) -> tuple[bool, Optional[np.ndarray]]:
        if not self._opened or self._stop_event.is_set():
            return False, None

        with self._lock:
            cached = self._cached_frame
            jpg = self._latest_jpg

        if cached is not None and cached.size > 0:
            return True, cached.copy()

        if jpg is not None:
            arr = np.frombuffer(jpg, dtype=np.uint8)
            decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            if decoded is not None and decoded.size > 0:
                with self._lock:
                    if self._latest_jpg is jpg:
                        self._cached_frame = decoded
                return True, decoded.copy()

        return False, None

    def set(self, _prop_id: int, _value: float) -> bool:
        return True

    def release(self) -> None:
        self._stop_event.set()
        self._opened = False

        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass
            try:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=0.5)
                except Exception:
                    pass

        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive() and threading.current_thread() is not thread:
            try:
                thread.join(timeout=1.0)
            except Exception:
                pass

        with self._lock:
            self._latest_jpg = None
            self._cached_frame = None


def open_camera_capture(device: CameraDevice):
    """
    Opens a live frame capture for `device`, trying OpenCV backends first
    and falling back to ffmpeg DirectShow on Windows.
    """
    if device is None:
        return None

    if device.index is not None:
        if os.name == "nt":
            if device.dshow_name or device.dshow_alt_name:
                backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF]
            else:
                backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY]
        else:
            backends = [cv2.CAP_ANY]

        for backend in backends:
            cap = None
            try:
                cap = cv2.VideoCapture(device.index, backend)
                if cap and cap.isOpened():
                    ret, test_frame = cap.read()
                    if ret and test_frame is not None and test_frame.size > 0:
                        return cap
                if cap is not None:
                    cap.release()
            except Exception:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass

    if os.name == "nt":
        candidates: list[str] = []
        for target in (device.dshow_alt_name, device.dshow_name):
            clean = (target or "").strip()
            if clean and clean not in candidates:
                candidates.append(clean)

        for target in candidates:
            ff_cap = FfmpegDshowCapture(target)
            if ff_cap.isOpened():
                return ff_cap
            ff_cap.release()

    return None
