import os
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nemov.utils.camera_backend import (
    CameraDevice,
    FfmpegDshowCapture,
    discover_cameras,
    open_camera_capture,
    parse_ffmpeg_dshow_video_devices,
)
from nemov.utils.theme_manager import ThemeManager

QA_OUT_DIR = Path(
    r"C:\Users\user\.gemini\antigravity\brain\4b6897a3-c508-4ec6-8c8a-20cd600f30a6\scratch\camera_qa"
)


class _DummyFrameCapture:
    def __init__(self, frame=None):
        self._opened = True
        self._frame = frame if frame is not None else np.full((120, 160, 3), 64, dtype=np.uint8)

    def isOpened(self):
        return self._opened

    def read(self):
        if not self._opened:
            return False, None
        return True, self._frame.copy()

    def set(self, _prop, _val):
        return True

    def release(self):
        self._opened = False


class TestCameraDetectionAndCapture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        for fp in (
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Regular.ttf",
            PROJECT_ROOT / "resources" / "fonts" / "Vazirmatn-Bold.ttf",
        ):
            if fp.exists():
                QFontDatabase.addApplicationFont(str(fp))

    def setUp(self):
        self._dialogs = []
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def tearDown(self):
        for dlg in reversed(self._dialogs):
            try:
                dlg.stop_camera()
                dlg.close()
                dlg.deleteLater()
            except Exception:
                pass
        self._dialogs = []
        self.app.processEvents()
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.app.processEvents()

    def test_01_parse_ffmpeg_dshow_video_devices_variants_and_edge_cases(self):
        sample = """
[dshow @ 000001f] "Integrated Camera" (video)
[dshow @ 000001f]   Alternative name "@device_pnp_\\\\?\\usb#cam1"
[dshow @ 000001f] "وبکم آزمایشی فارسی" (video)
[dshow @ 000001f]   Alternative name "@device_pnp_\\\\?\\usb#cam_fa"
[dshow @ 000001f] "USB Camera" (video)
[dshow @ 000001f]   Alternative name "@device_pnp_\\\\?\\usb#dup_a"
[dshow @ 000001f] "USB Camera" (video)
[dshow @ 000001f]   Alternative name "@device_pnp_\\\\?\\usb#dup_b"
[dshow @ 000001f] "OBS Virtual Camera" (none)
[dshow @ 000001f]   Alternative name "@device_sw_obs_none"
[dshow @ 000001f] "Microphone Array (Realtek(R) Audio)" (audio)
[dshow @ 000001f]   Alternative name "@device_cm_audio_only"
Error opening input file dummy.
"""
        devs = parse_ffmpeg_dshow_video_devices(sample)
        self.assertEqual(len(devs), 4)
        self.assertEqual(devs[0].label, "Integrated Camera")
        self.assertEqual(devs[0].dshow_alt_name, r"@device_pnp_\\?\usb#cam1")
        self.assertEqual(devs[1].label, "وبکم آزمایشی فارسی")
        self.assertEqual(devs[2].label, "USB Camera")
        self.assertEqual(devs[3].label, "USB Camera")
        self.assertNotEqual(devs[2].dshow_alt_name, devs[3].dshow_alt_name)
        self.assertEqual([d.index for d in devs], [0, 1, 2, 3])
        self.assertFalse(any("OBS" in d.label or "Microphone" in d.label for d in devs))

        # Audio alt name must not leak into an earlier video entry without alt name
        tricky = """
[dshow @ 01] "NoAlt Cam" (video)
[dshow @ 01] "Mic Only" (audio)
[dshow @ 01]   Alternative name "@device_audio"
"""
        devs_tricky = parse_ffmpeg_dshow_video_devices(tricky)
        self.assertEqual(len(devs_tricky), 1)
        self.assertIsNone(devs_tricky[0].dshow_alt_name)

        self.assertEqual(parse_ffmpeg_dshow_video_devices(""), [])
        self.assertEqual(parse_ffmpeg_dshow_video_devices("random log output\nfailed"), [])

    def test_02_fallback_discovery_open_capture_and_dialog_auto_switch(self):
        from nemov.views.camera_dialog import CameraCaptureDialog

        # A. OpenCV fails -> FfmpegDshowCapture fallback succeeds using alt_name first
        closed_cv = SimpleNamespace(isOpened=lambda: False, release=lambda: None)
        ff_dummy = _DummyFrameCapture()
        dev = CameraDevice(
            label="Test Cam",
            index=0,
            dshow_name="Test Cam",
            dshow_alt_name="@alt_cam_0",
        )
        with (
            patch("nemov.utils.camera_backend.cv2.VideoCapture", return_value=closed_cv),
            patch("nemov.utils.camera_backend.FfmpegDshowCapture", return_value=ff_dummy) as mock_ff,
        ):
            cap = open_camera_capture(dev)
            self.assertIs(cap, ff_dummy)
            if os.name == "nt":
                mock_ff.assert_called_once_with("@alt_cam_0")

        # B. Empty camera discovery renders empty-state UI without crashing
        with patch("nemov.views.camera_dialog.discover_cameras", return_value=[]):
            dlg_empty = CameraCaptureDialog()
            self._dialogs.append(dlg_empty)
            self.assertEqual(dlg_empty.combo_cam.currentText(), "هیچ دوربینی یافت نشد")
            self.assertFalse(dlg_empty.btn_capture.isEnabled())
            self.assertIn("هیچ دوربینی شناسایی نشد", dlg_empty.lbl_video.text())
            dlg_empty.close()

        # C. Auto-fallback from failing camera 0 to working camera 1
        busy_dev = CameraDevice(label="Busy Virtual Cam", index=0, dshow_name="Busy Virtual Cam")
        good_dev = CameraDevice(label="Working Real Cam", index=1, dshow_name="Working Real Cam")
        good_cap = _DummyFrameCapture()

        def _selective_open(d: CameraDevice):
            return good_cap if d.index == 1 else None

        with (
            patch("nemov.views.camera_dialog.discover_cameras", return_value=[busy_dev, good_dev]),
            patch("nemov.views.camera_dialog.open_camera_capture", side_effect=_selective_open),
        ):
            dlg = CameraCaptureDialog()
            self._dialogs.append(dlg)
            self.assertEqual(dlg.combo_cam.currentText(), "Working Real Cam")
            self.assertTrue(dlg.btn_capture.isEnabled())
            dlg.update_frame()
            self.assertIsNotNone(dlg.captured_bgr_frame)
            dlg.close()
            self.assertIsNone(dlg.cap)

    def test_03_real_hardware_live_stream_snapshot_and_process_cleanup(self):
        real_devs = discover_cameras()
        if not real_devs:
            self.skipTest("No physical or active virtual camera attached in this test environment.")

        from nemov.views.camera_dialog import CameraCaptureDialog

        self.assertTrue(
            any("Integrated Camera" in d.label for d in real_devs),
            f"Expected Integrated Camera in {real_devs}",
        )

        QA_OUT_DIR.mkdir(parents=True, exist_ok=True)
        saved_paths = []
        try:
            for theme_key, fname in (
                ("crimson_fury", "camera_dialog_live_dark.png"),
                ("olympic_white", "camera_dialog_live_light.png"),
            ):
                ThemeManager.apply_theme(theme_key, self.app, animate=False)
                self.app.processEvents()

                dlg = CameraCaptureDialog()
                self._dialogs.append(dlg)
                dlg.show()

                deadline = time.monotonic() + 6.0
                while time.monotonic() < deadline:
                    self.app.processEvents()
                    pm = dlg.lbl_video.pixmap()
                    if dlg.captured_bgr_frame is not None and pm is not None and not pm.isNull():
                        break
                    time.sleep(0.04)

                pm = dlg.lbl_video.pixmap()
                self.assertIsNotNone(dlg.captured_bgr_frame, f"No live frame received in {theme_key}")
                self.assertIsNotNone(pm)
                self.assertFalse(pm.isNull())
                self.assertTrue(dlg.btn_capture.isEnabled())
                self.assertNotIn("هیچ دوربینی", dlg.combo_cam.currentText())

                dlg.grab().save(str(QA_OUT_DIR / fname))

                if theme_key == "crimson_fury":
                    proc_ref = getattr(dlg.cap, "_proc", None) if isinstance(dlg.cap, FfmpegDshowCapture) else None
                    dlg.take_snapshot()
                    self.app.processEvents()
                    self.assertTrue(dlg.btn_confirm.isVisible())
                    dlg.confirm_snapshot()
                    self.app.processEvents()

                    self.assertTrue(dlg.captured_file_path and os.path.exists(dlg.captured_file_path))
                    saved_paths.append(dlg.captured_file_path)
                    self.assertGreater(os.path.getsize(dlg.captured_file_path), 1024)
                    self.assertIsNone(dlg.cap)
                    if proc_ref is not None:
                        self.assertIsNotNone(proc_ref.poll(), "ffmpeg process was not terminated after confirm_snapshot!")
                else:
                    proc_ref = getattr(dlg.cap, "_proc", None) if isinstance(dlg.cap, FfmpegDshowCapture) else None
                    dlg.close()
                    self.app.processEvents()
                    self.assertIsNone(dlg.cap)
                    if proc_ref is not None:
                        self.assertIsNotNone(proc_ref.poll(), "ffmpeg process was not terminated after close!")
        finally:
            for p in saved_paths:
                try:
                    os.remove(p)
                except Exception:
                    pass


if __name__ == "__main__":
    unittest.main()
