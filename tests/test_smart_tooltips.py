# -*- coding: utf-8 -*-
"""Isolated unit & visual QA tests for app-wide warm-group sliding tooltips."""
import os
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["NEMOV_TEST_ISOLATE_DRAFTS"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QPropertyAnimation, Qt
from PyQt6.QtGui import QFontDatabase, QHelpEvent, QMouseEvent, QWheelEvent
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QWidget

from nemov.utils.smart_tooltip import (
    COLD_DELAY_MS,
    GLIDE_DURATION_MS,
    LEAVE_GRACE_MS,
    WARM_WINDOW_MS,
    get_smart_tooltip_manager,
    install_app_smart_tooltips,
)
from nemov.utils.theme_manager import ThemeManager


class TestSmartTooltips(unittest.TestCase):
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
        ThemeManager.apply_theme("crimson_fury", self.app, animate=False)
        self.mgr = install_app_smart_tooltips(self.app)
        self.mgr._hide_now(record_warm=False)
        self.mgr._last_hide_ts = 0.0
        self._widgets = []

    def tearDown(self):
        if self.mgr is not None:
            self.mgr._hide_now(record_warm=False)
            self.mgr._last_hide_ts = 0.0
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        self._widgets.clear()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def _make_button_strip(self):
        host = QWidget()
        host.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        lay = QHBoxLayout(host)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(4)
        labels = [
            "یادداشت اختصاصی مربی",
            "جابه‌جایی به بالا",
            "جابه‌جایی به پایین",
            "حذف این حرکت",
        ]
        btns = []
        for tip in labels:
            b = QPushButton("", host)
            b.setFixedSize(28, 28)
            b.setToolTip(tip)
            lay.addWidget(b)
            btns.append(b)
        host.resize(220, 60)
        host.show()
        self.app.processEvents()
        self._widgets.append(host)
        return host, btns

    def test_01_cold_delay_350ms_then_instant_0ms_glide_across_adjacent_buttons(self):
        _host, btns = self._make_button_strip()

        # Enter button 0 in cold state -> delayed 350ms, NOT immediately visible
        self.mgr.eventFilter(btns[0], QEvent(QEvent.Type.Enter))
        self.assertFalse(self.mgr._is_bubble_visible())
        self.assertTrue(self.mgr._show_timer.isActive())
        self.assertEqual(self.mgr._show_timer.interval(), COLD_DELAY_MS)

        # Fire cold timeout -> bubble appears with button 0 tooltip
        self.mgr._on_show_timeout()
        self.app.processEvents()
        self.assertTrue(self.mgr._is_bubble_visible())
        self.assertEqual(self.mgr._bubble.current_text(), "یادداشت اختصاصی مربی")

        # Leave button 0 -> stays visible during 140ms grace window
        self.mgr.eventFilter(btns[0], QEvent(QEvent.Type.Leave))
        self.assertTrue(self.mgr._is_bubble_visible())
        self.assertTrue(self.mgr._hide_timer.isActive())
        self.assertEqual(self.mgr._hide_timer.interval(), LEAVE_GRACE_MS)

        # Enter adjacent button 1 -> 0ms instant text swap + smooth 120ms glide animation
        self.mgr.eventFilter(btns[1], QEvent(QEvent.Type.Enter))
        self.assertFalse(self.mgr._hide_timer.isActive())
        self.assertTrue(self.mgr._is_bubble_visible())
        self.assertEqual(self.mgr._bubble.current_text(), "جابه‌جایی به بالا")
        self.assertEqual(self.mgr._bubble._pos_anim.duration(), GLIDE_DURATION_MS)
        self.assertEqual(self.mgr._bubble._pos_anim.state(), QPropertyAnimation.State.Running)

        # Continue straight to button 3 -> instant swap again
        self.mgr.eventFilter(btns[1], QEvent(QEvent.Type.Leave))
        self.mgr.eventFilter(btns[3], QEvent(QEvent.Type.Enter))
        self.assertTrue(self.mgr._is_bubble_visible())
        self.assertEqual(self.mgr._bubble.current_text(), "حذف این حرکت")

    def test_02_warm_window_300ms_and_immediate_hide_on_click_wheel_hide(self):
        _host, btns = self._make_button_strip()

        # Open & hide gracefully -> warm window stays active for 300ms
        self.mgr._show_now(btns[0], glide=False)
        self.assertTrue(self.mgr._is_bubble_visible())
        self.mgr._on_hide_timeout()
        self.assertFalse(self.mgr._is_bubble_visible())

        # Re-enter another button immediately (well within 300ms) -> 0ms open
        self.mgr._last_hide_ts = time.monotonic() - (WARM_WINDOW_MS / 2000.0)
        self.mgr.eventFilter(btns[2], QEvent(QEvent.Type.Enter))
        self.assertTrue(self.mgr._is_bubble_visible())
        self.assertFalse(self.mgr._show_timer.isActive())
        self.assertEqual(self.mgr._bubble.current_text(), "جابه‌جایی به پایین")

        # Mouse click hides immediately
        press_ev = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(5, 5),
            QPointF(5, 5),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        self.mgr.eventFilter(btns[2], press_ev)
        self.assertFalse(self.mgr._is_bubble_visible())

        # Wheel scroll hides immediately
        self.mgr._show_now(btns[1], glide=False)
        self.assertTrue(self.mgr._is_bubble_visible())
        wheel_ev = QWheelEvent(
            QPointF(5, 5),
            QPointF(5, 5),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        self.mgr.eventFilter(btns[1], wheel_ev)
        self.assertFalse(self.mgr._is_bubble_visible())

    def test_03_native_qtooltip_suppressed_for_widget_tooltips_and_preserved_for_empty(self):
        host, btns = self._make_button_strip()
        empty_btn = QPushButton("", host)
        empty_btn.setToolTip("")
        empty_btn.show()
        self.app.processEvents()

        help_ev = QHelpEvent(QEvent.Type.ToolTip, QPoint(5, 5), QPoint(50, 50))
        self.assertTrue(self.mgr.eventFilter(btns[0], help_ev))
        self.assertTrue(self.mgr._is_bubble_visible())
        self.assertFalse(self.mgr.eventFilter(empty_btn, help_ev))

    def test_04_deleted_widget_safety_and_screen_clamping_dark_light(self):
        self.assertIs(get_smart_tooltip_manager(), self.mgr)

        # Delete a pending hovered widget before cold timer fires -> zero RuntimeError
        temp = QPushButton("temp")
        temp.setToolTip("حذف ایمن")
        temp.show()
        self.app.processEvents()
        self.mgr.eventFilter(temp, QEvent(QEvent.Type.Enter))
        self.assertTrue(self.mgr._show_timer.isActive())
        temp.close()
        temp.deleteLater()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.mgr._on_show_timeout()
        self.assertFalse(self.mgr._is_bubble_visible())

        # Render Dark & Light bubble with RTL layout & screen clamping
        _host, btns = self._make_button_strip()
        btns[0].setToolTip("این یک متن راهنمای طولانی فارسی است که باید به شکل کاملاً خوانا و راست‌چین شکسته شود")
        for theme_key in ("crimson_fury", "olympic_white"):
            ThemeManager.apply_theme(theme_key, self.app, animate=False)
            self.mgr._show_now(btns[0], glide=False)
            self.app.processEvents()
            bubble = self.mgr._bubble
            self.assertEqual(bubble.layoutDirection(), Qt.LayoutDirection.RightToLeft)
            pm = bubble.grab()
            self.assertFalse(pm.isNull())
            screen = btns[0].screen() or QApplication.primaryScreen()
            avail = screen.availableGeometry()
            # Body inside shadow_pad must stay clamped cleanly within screen horizontally
            self.assertGreaterEqual(bubble.x() + bubble._shadow_pad, avail.left())
            self.assertLessEqual(bubble.x() + bubble.width() - bubble._shadow_pad, avail.right() + 1)


if __name__ == "__main__":
    unittest.main()
