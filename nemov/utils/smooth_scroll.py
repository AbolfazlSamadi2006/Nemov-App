# -*- coding: utf-8 -*-
"""App-wide smooth mouse-wheel scrolling and 1:1 precision touchpad handler for Nemov.

Installs a single lightweight QApplication event filter that:
1. Upgrades QAbstractItemView subclasses to ScrollPerPixel on Polish/Show.
2. Animates mouse-wheel detents smoothly via QVariantAnimation (OutCubic, 150ms),
   accumulating target offsets across rapid wheel ticks.
3. Applies precision touchpad pixelDelta events directly (1:1 clamped tracking)
   with zero lag and cancels any running wheel animation.
4. Bubbles wheel events naturally at nested scroll-area boundaries and skips
   controls that own their own wheel handling (QComboBox, QAbstractSpinBox,
   QSlider, QDial, QGraphicsView, _SmoothScrollTableWidget, Ctrl+Wheel zoom,
   and widgets with property("nemov_no_smooth_scroll") set truthy).
"""

from __future__ import annotations

import weakref
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QEasingCurve, QEvent, QObject, Qt, QVariantAnimation
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QGraphicsView,
    QScrollBar,
    QWidget,
)

_OPT_OUT_PROP = "nemov_no_smooth_scroll"
_APP_ATTR = "_nemov_smooth_scroll_manager"


@dataclass
class _ScrollEntry:
    sb_ref: weakref.ReferenceType
    anim: QVariantAnimation
    target: int
    value_slot: object
    stop_slot: object
    cleanup_slot: object


def _resolve_scroll_area(watched: object) -> Optional[QAbstractScrollArea]:
    """Returns the owning QAbstractScrollArea if watched is the area or its viewport."""
    if isinstance(watched, QAbstractScrollArea):
        return watched
    if isinstance(watched, QWidget):
        try:
            parent = watched.parentWidget()
            if isinstance(parent, QAbstractScrollArea) and parent.viewport() is watched:
                return parent
        except RuntimeError:
            return None
    return None


def _is_opted_out(widget: QWidget) -> bool:
    """Returns True when a scroll area/view should manage its own wheel/scroll mode."""
    try:
        if bool(widget.property(_OPT_OUT_PROP)):
            return True
        if hasattr(widget, "stop_smooth_scroll"):
            return True
    except RuntimeError:
        return True
    return False


class SmoothScrollManager(QObject):
    """Application-level event filter enabling smooth wheel scrolling across Qt widgets."""

    SCROLL_ANIM_MS = 150
    WHEEL_STEP_PX = 72

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._entries: dict[int, _ScrollEntry] = {}

    def eventFilter(self, watched: object, event: QEvent) -> bool:
        etype = event.type()
        if etype == QEvent.Type.Wheel:
            return self._handle_wheel(watched, event)
        if etype == QEvent.Type.Polish or etype == QEvent.Type.Show:
            if isinstance(watched, QAbstractItemView):
                self._upgrade_item_view_scroll_mode(watched)
        return False

    def _upgrade_item_view_scroll_mode(self, view: QAbstractItemView) -> None:
        if _is_opted_out(view):
            return
        try:
            mode = QAbstractItemView.ScrollMode.ScrollPerPixel
            if view.verticalScrollMode() != mode:
                view.setVerticalScrollMode(mode)
            if view.horizontalScrollMode() != mode:
                view.setHorizontalScrollMode(mode)
        except RuntimeError:
            pass

    def _handle_wheel(self, watched: object, event) -> bool:
        area = _resolve_scroll_area(watched)
        if area is None:
            return False

        # Preserve native image/canvas zoom on QGraphicsView (e.g. ZoomableGraphicsView).
        if isinstance(area, QGraphicsView):
            return False

        if _is_opted_out(area):
            return False

        try:
            mods = event.modifiers()
            if mods & Qt.KeyboardModifier.ControlModifier:
                return False

            angle = event.angleDelta()
            pixel = event.pixelDelta()
        except RuntimeError:
            return False

        ax, ay = angle.x(), angle.y()
        px, py = pixel.x(), pixel.y()
        shift_held = bool(mods & Qt.KeyboardModifier.ShiftModifier)

        if shift_held and (abs(ay) >= abs(ax) or abs(py) >= abs(px)) and (ay != 0 or py != 0):
            is_horizontal = True
            axis_angle = ay
            axis_pixel = py
        elif abs(px) > abs(py) or (px == 0 and py == 0 and abs(ax) > abs(ay)):
            is_horizontal = True
            axis_angle = ax
            axis_pixel = px
        else:
            is_horizontal = False
            axis_angle = ay
            axis_pixel = py

        if axis_angle == 0 and axis_pixel == 0:
            return False

        try:
            sb = area.horizontalScrollBar() if is_horizontal else area.verticalScrollBar()
            if sb is None:
                event.ignore()
                return False
            sb_min = sb.minimum()
            sb_max = sb.maximum()
            if sb_max <= sb_min:
                event.ignore()
                return False
            current = sb.value()
        except RuntimeError:
            return False

        if axis_pixel != 0:
            delta_px = -axis_pixel
            is_touchpad = True
        else:
            delta_px = int(round((-axis_angle / 120.0) * self.WHEEL_STEP_PX))
            if delta_px == 0:
                delta_px = -1 if axis_angle > 0 else 1
            is_touchpad = False

        key = id(sb)
        existing = self._entries.get(key)
        if existing is not None and existing.sb_ref() is not sb:
            self._cleanup_key(key)
            existing = None

        is_running = False
        anim_target = current
        if existing is not None:
            try:
                is_running = existing.anim.state() == QVariantAnimation.State.Running
                if is_running:
                    anim_target = existing.target
            except RuntimeError:
                self._cleanup_key(key)
                existing = None

        # Nested scroll-area boundary bubbling: ignore and pass event up when already
        # at an edge and not actively animating away from that edge.
        if delta_px < 0 and current <= sb_min and not (is_running and anim_target > sb_min):
            event.ignore()
            return False
        if delta_px > 0 and current >= sb_max and not (is_running and anim_target < sb_max):
            event.ignore()
            return False

        if is_touchpad:
            if existing is not None:
                self._stop_entry(existing)
            new_val = max(sb_min, min(sb_max, current + delta_px))
            try:
                sb.setValue(new_val)
            except RuntimeError:
                self._cleanup_key(key)
                return False
            if existing is not None:
                existing.target = new_val
            event.accept()
            return True

        entry = existing if existing is not None else self._create_entry(sb, key, current)
        base = anim_target if is_running else current
        target = max(sb_min, min(sb_max, base + delta_px))
        entry.target = target

        try:
            if entry.anim.state() == QVariantAnimation.State.Running:
                entry.anim.stop()
            entry.anim.setStartValue(float(current))
            entry.anim.setEndValue(float(target))
            entry.anim.start()
        except RuntimeError:
            self._cleanup_key(key)
            return False

        event.accept()
        return True

    def _create_entry(self, sb: QScrollBar, key: int, initial_target: int) -> _ScrollEntry:
        anim = QVariantAnimation(self)
        anim.setDuration(self.SCROLL_ANIM_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _on_value(value, _key: int = key) -> None:
            self._on_anim_value(_key, value)

        def _on_slider_pressed(_key: int = key) -> None:
            self._stop_by_key(_key)

        def _on_destroyed(_obj=None, _key: int = key) -> None:
            self._cleanup_key(_key)

        anim.valueChanged.connect(_on_value)

        entry = _ScrollEntry(
            sb_ref=weakref.ref(sb),
            anim=anim,
            target=initial_target,
            value_slot=_on_value,
            stop_slot=_on_slider_pressed,
            cleanup_slot=_on_destroyed,
        )
        self._entries[key] = entry

        try:
            sb.sliderPressed.connect(_on_slider_pressed)
            sb.destroyed.connect(_on_destroyed)
        except RuntimeError:
            self._cleanup_key(key)
        return entry

    def _on_anim_value(self, key: int, value: object) -> None:
        entry = self._entries.get(key)
        if entry is None:
            return
        sb = entry.sb_ref()
        if sb is None:
            self._cleanup_key(key)
            return
        try:
            sb_min = sb.minimum()
            sb_max = sb.maximum()
            clamped = max(sb_min, min(sb_max, int(round(float(value)))))
            if sb.value() != clamped:
                sb.setValue(clamped)
        except RuntimeError:
            self._cleanup_key(key)

    def _stop_entry(self, entry: _ScrollEntry) -> None:
        try:
            if entry.anim.state() == QVariantAnimation.State.Running:
                entry.anim.stop()
        except RuntimeError:
            pass

    def _stop_by_key(self, key: int) -> None:
        entry = self._entries.get(key)
        if entry is not None:
            self._stop_entry(entry)

    def _cleanup_key(self, key: int) -> None:
        entry = self._entries.pop(key, None)
        if entry is None:
            return
        self._stop_entry(entry)
        sb = entry.sb_ref()
        if sb is not None:
            try:
                sb.sliderPressed.disconnect(entry.stop_slot)
            except (RuntimeError, TypeError):
                pass
            try:
                sb.destroyed.disconnect(entry.cleanup_slot)
            except (RuntimeError, TypeError):
                pass
        try:
            entry.anim.valueChanged.disconnect(entry.value_slot)
        except (RuntimeError, TypeError):
            pass
        try:
            entry.anim.deleteLater()
        except RuntimeError:
            pass

    def stop_all(self) -> None:
        """Immediately stops all active smooth-scroll animations."""
        for key in list(self._entries.keys()):
            self._stop_by_key(key)

    def cleanup(self) -> None:
        """Stops all animations, disconnects scrollbar signals, and frees resources."""
        for key in list(self._entries.keys()):
            self._cleanup_key(key)


def install_smooth_scroll(app: QApplication) -> Optional[SmoothScrollManager]:
    """Installs SmoothScrollManager on QApplication idempotently."""
    if app is None:
        return None
    existing = getattr(app, _APP_ATTR, None)
    if isinstance(existing, SmoothScrollManager):
        return existing

    manager = SmoothScrollManager(app)
    setattr(app, _APP_ATTR, manager)
    app.installEventFilter(manager)
    return manager


def uninstall_smooth_scroll(app: QApplication) -> None:
    """Removes SmoothScrollManager from QApplication and cleans up active animations."""
    if app is None:
        return
    manager = getattr(app, _APP_ATTR, None)
    if manager is not None:
        try:
            app.removeEventFilter(manager)
        except Exception:
            pass
        try:
            manager.stop_all()
        except Exception:
            pass
        try:
            manager.cleanup()
        except Exception:
            pass
        try:
            delattr(app, _APP_ATTR)
        except Exception:
            setattr(app, _APP_ATTR, None)
