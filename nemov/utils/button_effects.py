"""
nemov/utils/button_effects.py
Lightweight application-wide event filter adding subtle, theme-matched hover glow
to standalone action buttons while keeping table scrolling at full speed.
"""
from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QAbstractItemView, QApplication, QGraphicsDropShadowEffect, QPushButton, QWidget


_GLOW_PROP = "_nemov_btn_glow"
_TARGET_OBJECT_NAMES = {"", "primary_button", "themed_add_button", "danger_button"}


def _is_inside_item_view(widget: QWidget) -> bool:
    parent = widget.parentWidget()
    depth = 0
    while parent is not None and depth < 6:
        if isinstance(parent, QAbstractItemView):
            return True
        parent = parent.parentWidget()
        depth += 1
    return False


def _has_ancestor_graphics_effect(widget: QWidget) -> bool:
    """Returns True if any ancestor has a QGraphicsEffect (nested effects vanish in Qt6)."""
    parent = widget.parentWidget()
    depth = 0
    while parent is not None and depth < 12:
        if parent.graphicsEffect() is not None:
            return True
        parent = parent.parentWidget()
        depth += 1
    return False


class AppButtonEffectsFilter(QObject):
    """Applies a subtle theme-colored halo on hover for key QPushButton actions."""

    def _resolve_glow_color(self, btn: QPushButton) -> QColor:
        if btn.objectName() == "danger_button":
            col = QColor("#EF4444")
            col.setAlpha(120)
            return col
        try:
            from nemov.utils.theme_manager import ThemeManager
            pal = ThemeManager.get_current_palette()
            col = QColor(pal.primary_hover or pal.primary)
            col.setAlpha(115 if getattr(pal, "is_dark", True) else 95)
            return col
        except Exception:
            col = QColor("#2563EB")
            col.setAlpha(105)
            return col

    def _is_eligible(self, btn: QPushButton) -> bool:
        if btn.objectName() not in _TARGET_OBJECT_NAMES:
            return False
        if btn.width() < 28 or btn.height() < 24:
            return False
        if _is_inside_item_view(btn):
            return False
        if _has_ancestor_graphics_effect(btn):
            return False
        app = QApplication.instance()
        if app is not None and btn.layoutDirection() != app.layoutDirection():
            return False
        existing = btn.graphicsEffect()
        if existing is not None and not existing.property(_GLOW_PROP):
            return False
        return True

    def _set_hover_glow(self, btn: QPushButton, active: bool) -> None:
        eff = btn.graphicsEffect()
        if not active:
            if eff is not None and eff.property(_GLOW_PROP):
                eff.setEnabled(False)
            return

        if not btn.isEnabled() or not self._is_eligible(btn):
            if eff is not None and eff.property(_GLOW_PROP):
                eff.setEnabled(False)
            return

        if eff is None:
            eff = QGraphicsDropShadowEffect(btn)
            eff.setProperty(_GLOW_PROP, True)
            eff.setBlurRadius(14.0)
            eff.setOffset(0.0, 2.0)
            btn.setGraphicsEffect(eff)
        eff.setColor(self._resolve_glow_color(btn))
        eff.setEnabled(True)

    def eventFilter(self, obj, event):
        if isinstance(obj, QPushButton):
            etype = event.type()
            if etype == QEvent.Type.Enter:
                self._set_hover_glow(obj, True)
            elif etype in (QEvent.Type.Leave, QEvent.Type.Hide):
                self._set_hover_glow(obj, False)
            elif etype == QEvent.Type.EnabledChange and not obj.isEnabled():
                self._set_hover_glow(obj, False)
        return super().eventFilter(obj, event)


_FILTER_INSTANCE: Optional[AppButtonEffectsFilter] = None


def install_app_button_effects(app: Optional[QApplication]) -> Optional[AppButtonEffectsFilter]:
    """Idempotently installs the global button hover glow filter on QApplication."""
    global _FILTER_INSTANCE
    if app is None:
        return None
    if _FILTER_INSTANCE is None:
        _FILTER_INSTANCE = AppButtonEffectsFilter(app)
        app.installEventFilter(_FILTER_INSTANCE)
        app.setProperty("_nemov_btn_effects_installed", True)
    elif not app.property("_nemov_btn_effects_installed"):
        app.installEventFilter(_FILTER_INSTANCE)
        app.setProperty("_nemov_btn_effects_installed", True)
    return _FILTER_INSTANCE
