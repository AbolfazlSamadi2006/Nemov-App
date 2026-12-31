# -*- coding: utf-8 -*-
"""Isolated unit tests for app-wide smooth scrolling (nemov.utils.smooth_scroll)."""

import gc
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["NEMOV_TEST_ISOLATE_DRAFTS"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtCore import QEvent, QPoint, QPointF, QStringListModel, QVariantAnimation, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QGraphicsScene,
    QGraphicsView,
    QListView,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nemov.utils.smooth_scroll import (
    SmoothScrollManager,
    install_smooth_scroll,
    uninstall_smooth_scroll,
)

_APP_REF = None


def _get_app() -> QApplication:
    global _APP_REF
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _APP_REF = app
    return app


def _make_wheel_event(
    pos: QPointF = QPointF(10.0, 10.0),
    pixel_delta: QPoint = QPoint(0, 0),
    angle_delta: QPoint = QPoint(0, -120),
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> QWheelEvent:
    return QWheelEvent(
        pos,
        pos,
        pixel_delta,
        angle_delta,
        Qt.MouseButton.NoButton,
        modifiers,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def _dispatch_wheel(
    start_widget: QWidget,
    pixel_delta: QPoint = QPoint(0, 0),
    angle_delta: QPoint = QPoint(0, -120),
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> tuple[QWheelEvent, QWidget | None]:
    """Mirrors QWidgetWindow wheel dispatch, bubbling ignored events up parentWidget()."""
    target = start_widget
    last_ev = _make_wheel_event(pixel_delta=pixel_delta, angle_delta=angle_delta, modifiers=modifiers)
    while target is not None:
        ev = _make_wheel_event(pixel_delta=pixel_delta, angle_delta=angle_delta, modifiers=modifiers)
        ev.setAccepted(True)
        QApplication.sendEvent(target, ev)
        last_ev = ev
        if ev.isAccepted():
            return ev, target
        if target.isWindow():
            break
        target = target.parentWidget()
    return last_ev, None


def _make_scroll_area(
    content_w: int = 200,
    content_h: int = 1200,
    view_w: int = 240,
    view_h: int = 240,
    parent: QWidget | None = None,
) -> QScrollArea:
    area = QScrollArea(parent)
    area.setWidgetResizable(False)
    area.resize(view_w, view_h)
    content = QWidget()
    content.setFixedSize(content_w, content_h)
    area.setWidget(content)
    area.show()
    QApplication.processEvents()
    return area


class TestAppWideSmoothScroll(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _get_app()

    def setUp(self):
        uninstall_smooth_scroll(self.app)
        self.manager = install_smooth_scroll(self.app)
        self._widgets: list[QWidget] = []

    def tearDown(self):
        if self.manager is not None:
            self.manager.stop_all()
        uninstall_smooth_scroll(self.app)
        for w in reversed(self._widgets):
            try:
                w.close()
                w.deleteLater()
            except RuntimeError:
                pass
        self._widgets.clear()
        QApplication.processEvents()

    def _track(self, w: QWidget) -> QWidget:
        self._widgets.append(w)
        return w

    def test_qscrollarea_smooth_animation_and_accumulation(self):
        area = self._track(_make_scroll_area())
        sb = area.verticalScrollBar()
        self.assertGreater(sb.maximum(), 200)
        self.assertEqual(sb.value(), 0)

        ev1 = _make_wheel_event(angle_delta=QPoint(0, -120))
        QApplication.sendEvent(area.viewport(), ev1)
        self.assertTrue(ev1.isAccepted())

        entry = self.manager._entries.get(id(sb))
        self.assertIsNotNone(entry)
        self.assertEqual(entry.target, SmoothScrollManager.WHEEL_STEP_PX)
        self.assertEqual(entry.anim.state(), QVariantAnimation.State.Running)

        # Rapid second tick accumulates onto target before first animation finishes.
        QTest.qWait(35)
        mid_val = sb.value()
        self.assertGreaterEqual(mid_val, 0)
        self.assertLess(mid_val, SmoothScrollManager.WHEEL_STEP_PX * 2)

        ev2 = _make_wheel_event(angle_delta=QPoint(0, -120))
        QApplication.sendEvent(area.viewport(), ev2)
        self.assertTrue(ev2.isAccepted())
        self.assertEqual(entry.target, SmoothScrollManager.WHEEL_STEP_PX * 2)

        # Let animation finish completely.
        QTest.qWait(260)
        self.assertEqual(sb.value(), SmoothScrollManager.WHEEL_STEP_PX * 2)
        self.assertNotEqual(entry.anim.state(), QVariantAnimation.State.Running)

    def test_listview_and_tablewidget_upgraded_to_scroll_per_pixel(self):
        lv = self._track(QListView())
        lv.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        lv.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        lv.setModel(QStringListModel([f"آیتم {i}" for i in range(40)]))
        lv.show()

        tw = self._track(QTableWidget(30, 6))
        tw.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        tw.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        for r in range(30):
            tw.setItem(r, 0, QTableWidgetItem(f"ردیف {r}"))
        tw.show()
        QApplication.processEvents()

        self.assertEqual(lv.verticalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.assertEqual(lv.horizontalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.assertEqual(tw.verticalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.assertEqual(tw.horizontalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)

    def test_qtextedit_smooth_scroll(self):
        edit = self._track(QTextEdit())
        edit.resize(260, 140)
        edit.setPlainText("\n".join(f"خط آزمایشی شماره {i} - Sample Line {i}" for i in range(80)))
        edit.show()
        QApplication.processEvents()

        sb = edit.verticalScrollBar()
        self.assertGreater(sb.maximum(), 100)
        self.assertEqual(sb.value(), 0)

        ev = _make_wheel_event(angle_delta=QPoint(0, -120))
        QApplication.sendEvent(edit.viewport(), ev)
        self.assertTrue(ev.isAccepted())

        QTest.qWait(260)
        self.assertEqual(sb.value(), SmoothScrollManager.WHEEL_STEP_PX)

    def test_nested_scrollarea_boundary_bubbling(self):
        outer = self._track(QScrollArea())
        outer.setWidgetResizable(False)
        outer.resize(300, 260)

        outer_content = QWidget()
        outer_content.setFixedSize(280, 1400)
        layout = QVBoxLayout(outer_content)
        layout.setContentsMargins(10, 10, 10, 10)
        inner = _make_scroll_area(content_w=200, content_h=800, view_w=240, view_h=180, parent=outer_content)
        inner.setFixedSize(240, 180)
        layout.addWidget(inner)
        layout.addStretch(1)
        outer.setWidget(outer_content)
        outer.show()
        QApplication.processEvents()

        outer_sb = outer.verticalScrollBar()
        inner_sb = inner.verticalScrollBar()
        self.assertGreater(outer_sb.maximum(), 200)
        self.assertGreater(inner_sb.maximum(), 200)

        # 1) Scrolling down inside inner at mid-range moves inner, NOT outer.
        inner_sb.setValue(0)
        outer_sb.setValue(0)
        ev_inner, accepted_by = _dispatch_wheel(inner.viewport(), angle_delta=QPoint(0, -120))
        self.assertTrue(ev_inner.isAccepted())
        self.assertIs(accepted_by, inner.viewport())
        QTest.qWait(260)
        self.assertEqual(inner_sb.value(), SmoothScrollManager.WHEEL_STEP_PX)
        self.assertEqual(outer_sb.value(), 0)

        # 2) Once inner is at bottom (maximum), scrolling down bubbles to outer.
        inner_sb.setValue(inner_sb.maximum())
        outer_sb.setValue(0)
        ev_check_bottom = _make_wheel_event(angle_delta=QPoint(0, -120))
        # Direct eventFilter check confirms SmoothScrollManager declines at boundary.
        self.assertFalse(self.manager.eventFilter(inner.viewport(), ev_check_bottom))
        ev_bottom, accepted_by = _dispatch_wheel(inner.viewport(), angle_delta=QPoint(0, -120))
        self.assertTrue(ev_bottom.isAccepted())
        self.assertIs(accepted_by, outer.viewport())
        QTest.qWait(260)
        self.assertEqual(inner_sb.value(), inner_sb.maximum())
        self.assertEqual(outer_sb.value(), SmoothScrollManager.WHEEL_STEP_PX)

        # 3) Once inner is at top (minimum), scrolling up bubbles to outer.
        inner_sb.setValue(inner_sb.minimum())
        outer_sb.setValue(200)
        ev_check_top = _make_wheel_event(angle_delta=QPoint(0, 120))
        self.assertFalse(self.manager.eventFilter(inner.viewport(), ev_check_top))
        ev_top, accepted_by = _dispatch_wheel(inner.viewport(), angle_delta=QPoint(0, 120))
        self.assertTrue(ev_top.isAccepted())
        self.assertIs(accepted_by, outer.viewport())
        QTest.qWait(260)
        self.assertEqual(inner_sb.value(), inner_sb.minimum())
        self.assertEqual(outer_sb.value(), 200 - SmoothScrollManager.WHEEL_STEP_PX)

    def test_combobox_and_spinbox_not_intercepted(self):
        combo = self._track(QComboBox())
        combo.addItems(["گزینه ۱", "گزینه ۲", "گزینه ۳"])
        combo.setCurrentIndex(0)
        combo.show()

        spin = self._track(QSpinBox())
        spin.setRange(0, 100)
        spin.setValue(10)
        spin.show()
        QApplication.processEvents()

        ev_combo = _make_wheel_event(angle_delta=QPoint(0, -120))
        self.assertFalse(self.manager.eventFilter(combo, ev_combo))
        QApplication.sendEvent(combo, ev_combo)
        self.assertEqual(combo.currentIndex(), 1)

        ev_spin = _make_wheel_event(angle_delta=QPoint(0, 120))
        self.assertFalse(self.manager.eventFilter(spin, ev_spin))
        QApplication.sendEvent(spin, ev_spin)
        self.assertEqual(spin.value(), 11)

        self.assertEqual(len(self.manager._entries), 0)

    def test_ctrl_wheel_zoom_passes_through(self):
        area = self._track(_make_scroll_area())
        sb = area.verticalScrollBar()
        sb.setValue(50)

        ev = _make_wheel_event(
            angle_delta=QPoint(0, -120),
            modifiers=Qt.KeyboardModifier.ControlModifier,
        )
        self.assertFalse(self.manager.eventFilter(area.viewport(), ev))
        self.assertEqual(len(self.manager._entries), 0)

    def test_graphics_view_not_intercepted(self):
        scene = QGraphicsScene()
        scene.setSceneRect(0, 0, 1000, 1000)
        gv = self._track(QGraphicsView(scene))
        gv.resize(200, 200)
        gv.show()
        QApplication.processEvents()

        ev = _make_wheel_event(angle_delta=QPoint(0, -120))
        self.assertFalse(self.manager.eventFilter(gv.viewport(), ev))
        self.assertEqual(len(self.manager._entries), 0)

    def test_shift_wheel_scrolls_horizontally(self):
        area = self._track(_make_scroll_area(content_w=1200, content_h=1200, view_w=240, view_h=240))
        hsb = area.horizontalScrollBar()
        vsb = area.verticalScrollBar()
        hsb.setValue(0)
        vsb.setValue(0)
        self.assertGreater(hsb.maximum(), 200)

        ev = _make_wheel_event(
            angle_delta=QPoint(0, -120),
            modifiers=Qt.KeyboardModifier.ShiftModifier,
        )
        QApplication.sendEvent(area.viewport(), ev)
        self.assertTrue(ev.isAccepted())

        QTest.qWait(260)
        self.assertEqual(hsb.value(), SmoothScrollManager.WHEEL_STEP_PX)
        self.assertEqual(vsb.value(), 0)

    def test_touchpad_pixel_delta_is_direct_and_cancels_animation(self):
        area = self._track(_make_scroll_area())
        sb = area.verticalScrollBar()
        sb.setValue(0)

        # Start mouse wheel animation first.
        ev_mouse = _make_wheel_event(angle_delta=QPoint(0, -240))
        QApplication.sendEvent(area.viewport(), ev_mouse)
        entry = self.manager._entries.get(id(sb))
        self.assertIsNotNone(entry)
        self.assertEqual(entry.anim.state(), QVariantAnimation.State.Running)

        # Touchpad delta arrives immediately -> cancels anim and applies 1:1 clamped delta.
        before = sb.value()
        ev_pad = _make_wheel_event(pixel_delta=QPoint(0, -35), angle_delta=QPoint(0, -35))
        QApplication.sendEvent(area.viewport(), ev_pad)
        self.assertTrue(ev_pad.isAccepted())
        self.assertNotEqual(entry.anim.state(), QVariantAnimation.State.Running)
        self.assertEqual(sb.value(), before + 35)

        # Large delta clamps strictly to maximum.
        ev_clamp = _make_wheel_event(pixel_delta=QPoint(0, -99999), angle_delta=QPoint(0, 0))
        QApplication.sendEvent(area.viewport(), ev_clamp)
        self.assertEqual(sb.value(), sb.maximum())

    def test_slider_pressed_cancels_running_animation(self):
        area = self._track(_make_scroll_area())
        sb = area.verticalScrollBar()
        ev = _make_wheel_event(angle_delta=QPoint(0, -360))
        QApplication.sendEvent(area.viewport(), ev)
        entry = self.manager._entries.get(id(sb))
        self.assertIsNotNone(entry)
        self.assertEqual(entry.anim.state(), QVariantAnimation.State.Running)

        sb.sliderPressed.emit()
        self.assertNotEqual(entry.anim.state(), QVariantAnimation.State.Running)
        stopped_val = sb.value()
        QTest.qWait(200)
        self.assertEqual(sb.value(), stopped_val)

    def test_widget_with_stop_smooth_scroll_is_skipped(self):
        class _CustomSmoothTable(QTableWidget):
            def __init__(self):
                super().__init__(30, 3)
                self.stop_called = 0

            def stop_smooth_scroll(self):
                self.stop_called += 1

        tbl = self._track(_CustomSmoothTable())
        tbl.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        tbl.show()
        QApplication.processEvents()

        # Both ScrollPerPixel upgrade and wheel filter must skip this widget.
        self.assertEqual(tbl.verticalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerItem)
        ev = _make_wheel_event(angle_delta=QPoint(0, -120))
        self.assertFalse(self.manager.eventFilter(tbl.viewport(), ev))
        self.assertEqual(len(self.manager._entries), 0)

    def test_property_opt_out_respected(self):
        area = self._track(_make_scroll_area())
        area.setProperty("nemov_no_smooth_scroll", True)
        ev = _make_wheel_event(angle_delta=QPoint(0, -120))
        self.assertFalse(self.manager.eventFilter(area.viewport(), ev))
        self.assertEqual(len(self.manager._entries), 0)

        lv = self._track(QListView())
        lv.setProperty("nemov_no_smooth_scroll", True)
        lv.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        lv.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        lv.setModel(QStringListModel([f"item {i}" for i in range(25)]))
        lv.show()
        QApplication.processEvents()
        self.assertEqual(lv.verticalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerItem)
        self.assertEqual(lv.horizontalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerItem)

    def test_install_idempotent_and_uninstall_clean(self):
        m1 = install_smooth_scroll(self.app)
        m2 = install_smooth_scroll(self.app)
        self.assertIs(m1, self.manager)
        self.assertIs(m1, m2)

        area = self._track(_make_scroll_area())
        sb = area.verticalScrollBar()
        ev = _make_wheel_event(angle_delta=QPoint(0, -240))
        QApplication.sendEvent(area.viewport(), ev)
        self.assertEqual(len(m1._entries), 1)

        uninstall_smooth_scroll(self.app)
        self.assertIsNone(getattr(self.app, "_nemov_smooth_scroll_manager", None))
        self.assertEqual(len(m1._entries), 0)

        val_after = sb.value()
        QTest.qWait(200)
        self.assertEqual(sb.value(), val_after)

        # Re-installing after uninstall returns a fresh working manager.
        m3 = install_smooth_scroll(self.app)
        self.assertIsNotNone(m3)
        self.assertIsNot(m3, m1)
        self.manager = m3

    def test_destroyed_widget_lifecycle_safety(self):
        area = _make_scroll_area()
        sb = area.verticalScrollBar()
        sb_key = id(sb)
        ev = _make_wheel_event(angle_delta=QPoint(0, -360))
        QApplication.sendEvent(area.viewport(), ev)
        self.assertIn(sb_key, self.manager._entries)

        # Destroy the scroll area mid-animation; no exception should be raised.
        area.close()
        area.deleteLater()
        del area, sb
        QApplication.processEvents()
        gc.collect()
        QTest.qWait(200)
        QApplication.processEvents()
        self.assertNotIn(sb_key, self.manager._entries)


if __name__ == "__main__":
    unittest.main()
