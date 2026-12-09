from typing import Optional
import weakref

from PyQt6.QtCore import (
    QEvent, QObject, QPropertyAnimation, QEasingCurve, Qt, pyqtProperty
)
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMainWindow, QWidget


_SKIP_WINDOW_TYPES = {
    Qt.WindowType.Popup,
    Qt.WindowType.ToolTip,
    Qt.WindowType.SplashScreen,
}


class _BackdropDimOverlay(QWidget):
    """Translucent backdrop dim layer painted directly over a host window behind modal dialogs."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self._host_ref = weakref.ref(host)
        self._opacity: float = 0.0
        self._hiding_on_finish: bool = False

        self.setObjectName("_dialogBackdropDimOverlay")
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setStyleSheet("background: transparent; border: none;")
        self.hide()

        self._anim = QPropertyAnimation(self, b"opacity", self)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._on_anim_finished)

        host.installEventFilter(self)

        try:
            from nemov.utils.theme_manager import ThemeManager
            ThemeManager.theme_changed.connect(self._on_theme_changed)
        except Exception:
            pass

    @pyqtProperty(float)
    def opacity(self) -> float:
        return self._opacity

    @opacity.setter
    def opacity(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        if clamped != self._opacity:
            self._opacity = clamped
            self.update()

    def _sync_geometry(self) -> None:
        host = self._host_ref()
        if host is not None:
            try:
                self.setGeometry(host.rect())
                self.raise_()
            except RuntimeError:
                pass

    def fade_in(self, animate: bool = True) -> None:
        self._hiding_on_finish = False
        if self._anim.state() == QPropertyAnimation.State.Running:
            self._anim.stop()

        self._sync_geometry()
        self.show()
        self.raise_()

        if animate and self._opacity < 0.999:
            self._anim.setDuration(140)
            self._anim.setStartValue(self._opacity)
            self._anim.setEndValue(1.0)
            self._anim.start()
        else:
            self._opacity = 1.0
            self.update()

    def fade_out(self, animate: bool = True) -> None:
        if self._anim.state() == QPropertyAnimation.State.Running:
            self._anim.stop()

        if animate and self.isVisible() and self._opacity > 0.01:
            self._hiding_on_finish = True
            self._anim.setDuration(110)
            self._anim.setStartValue(self._opacity)
            self._anim.setEndValue(0.0)
            self._anim.start()
        else:
            self._hiding_on_finish = False
            self._opacity = 0.0
            self.hide()

    def _on_anim_finished(self) -> None:
        if self._hiding_on_finish and self._opacity <= 0.01:
            self._hiding_on_finish = False
            self.hide()

    def _on_theme_changed(self, _theme_key: str) -> None:
        try:
            if self.isVisible():
                self.update()
        except RuntimeError:
            pass

    def eventFilter(self, watched, event) -> bool:
        try:
            if watched is self._host_ref() and event.type() == QEvent.Type.Resize:
                if self.isVisible():
                    self._sync_geometry()
        except RuntimeError:
            pass
        return False

    def paintEvent(self, event) -> None:
        if self._opacity <= 0.001:
            return

        is_dark = True
        try:
            from nemov.utils.theme_manager import ThemeManager
            is_dark = bool(ThemeManager.get_current_palette().is_dark)
        except Exception:
            pass

        if is_dark:
            alpha = int(round(148 * self._opacity))
            color = QColor(0, 0, 0, alpha)
        else:
            alpha = int(round(115 * self._opacity))
            color = QColor(15, 23, 42, alpha)

        painter = QPainter(self)
        painter.fillRect(self.rect(), color)
        painter.end()

    def stop_and_cleanup(self) -> None:
        self._hiding_on_finish = False
        try:
            if self._anim.state() == QPropertyAnimation.State.Running:
                self._anim.stop()
        except RuntimeError:
            pass
        try:
            from nemov.utils.theme_manager import ThemeManager
            ThemeManager.theme_changed.disconnect(self._on_theme_changed)
        except Exception:
            pass
        try:
            host = self._host_ref()
            if host is not None:
                host.removeEventFilter(self)
        except RuntimeError:
            pass
        try:
            self.hide()
            self.deleteLater()
        except RuntimeError:
            pass


class DialogBackdropManager(QObject):
    """
    Application-wide QObject event filter that automatically dims the host window
    whenever an eligible modal/popup QDialog is displayed, with safe refcounting
    for nested dialogs and automatic cleanup on close/hide/destroy.
    """

    def __init__(self, app: QApplication, animate: bool = True):
        super().__init__(app)
        self._app = app
        self._animate = bool(animate)

        self._dialog_to_host: dict[int, int] = {}
        self._host_refs: dict[int, weakref.ref] = {}
        self._dialog_refs: dict[int, weakref.ref] = {}
        self._host_dialogs: dict[int, set[int]] = {}
        self._host_overlays: dict[int, _BackdropDimOverlay] = {}
        self._connected_dialogs: set[int] = set()
        self._connected_hosts: set[int] = set()

    def _is_eligible_dialog(self, obj) -> bool:
        if not isinstance(obj, QDialog):
            return False
        if isinstance(obj, QFileDialog):
            return False
        try:
            if not obj.isWindow():
                return False
            if bool(obj.property("_no_backdrop_dim")):
                return False
            if obj.windowType() in _SKIP_WINDOW_TYPES:
                return False
        except RuntimeError:
            return False
        return True

    @staticmethod
    def _is_valid_host(w, dialog: QDialog) -> bool:
        if w is None or w is dialog or not isinstance(w, QWidget):
            return False
        try:
            if not w.isWindow() or not w.isVisible() or w.isMinimized():
                return False
            if w.width() < 120 or w.height() < 120:
                return False
            if w.windowType() in _SKIP_WINDOW_TYPES:
                return False
        except RuntimeError:
            return False
        return True

    def _resolve_host_window(self, dialog: QDialog) -> Optional[QWidget]:
        try:
            parent_w = dialog.parentWidget()
            if parent_w is not None:
                cand = parent_w.window()
                if self._is_valid_host(cand, dialog):
                    return cand
        except RuntimeError:
            pass

        try:
            active_w = self._app.activeWindow()
            if self._is_valid_host(active_w, dialog):
                return active_w
        except RuntimeError:
            pass

        fallback_host = None
        try:
            for w in self._app.topLevelWidgets():
                if not self._is_valid_host(w, dialog):
                    continue
                if isinstance(w, QMainWindow):
                    return w
                if fallback_host is None:
                    fallback_host = w
        except RuntimeError:
            pass

        return fallback_host

    def eventFilter(self, watched, event) -> bool:
        etype = event.type()
        if etype == QEvent.Type.Show and self._is_eligible_dialog(watched):
            self._attach_dialog(watched)
        elif etype in (QEvent.Type.Hide, QEvent.Type.Close, QEvent.Type.DeferredDelete):
            wid = id(watched)
            if wid in self._dialog_to_host:
                self._detach_dialog_id(wid)
        elif etype == QEvent.Type.WindowActivate:
            wid = id(watched)
            if wid in self._host_dialogs:
                self._prune_host(wid)
        return False

    def _attach_dialog(self, dialog: QDialog) -> None:
        host = self._resolve_host_window(dialog)
        if host is None:
            return

        did = id(dialog)
        hid = id(host)

        prev_hid = self._dialog_to_host.get(did)
        if prev_hid is not None and prev_hid != hid:
            self._detach_dialog_id(did)

        self._dialog_to_host[did] = hid
        self._dialog_refs[did] = weakref.ref(dialog)
        self._host_refs[hid] = weakref.ref(host)
        self._host_dialogs.setdefault(hid, set()).add(did)

        if did not in self._connected_dialogs:
            self._connected_dialogs.add(did)
            dialog.finished.connect(lambda _res=0, _did=did: self._detach_dialog_id(_did))
            dialog.destroyed.connect(lambda _obj=None, _did=did: self._on_dialog_destroyed(_did))

        if hid not in self._connected_hosts:
            self._connected_hosts.add(hid)
            host.destroyed.connect(lambda _obj=None, _hid=hid: self._cleanup_host(_hid))

        overlay = self._host_overlays.get(hid)
        overlay_alive = False
        if overlay is not None:
            try:
                _ = overlay.isVisible()
                overlay_alive = True
            except RuntimeError:
                overlay_alive = False

        if not overlay_alive:
            overlay = _BackdropDimOverlay(host)
            self._host_overlays[hid] = overlay

        overlay.fade_in(animate=self._animate)

    def _on_dialog_destroyed(self, did: int) -> None:
        self._connected_dialogs.discard(did)
        self._detach_dialog_id(did)

    def _detach_dialog_id(self, did: int) -> None:
        hid = self._dialog_to_host.pop(did, None)
        self._dialog_refs.pop(did, None)
        if hid is None:
            return

        active_set = self._host_dialogs.get(hid)
        if active_set is not None:
            active_set.discard(did)
        self._prune_host(hid)

    def _prune_host(self, hid: int) -> None:
        active_set = self._host_dialogs.get(hid)
        if active_set is not None:
            stale_ids = []
            for did in active_set:
                ref = self._dialog_refs.get(did)
                dlg = ref() if ref is not None else None
                if dlg is None:
                    stale_ids.append(did)
                    continue
                try:
                    if not dlg.isVisible():
                        stale_ids.append(did)
                except RuntimeError:
                    stale_ids.append(did)

            for did in stale_ids:
                active_set.discard(did)
                self._dialog_to_host.pop(did, None)
                self._dialog_refs.pop(did, None)
                self._connected_dialogs.discard(did)

        if not active_set:
            overlay = self._host_overlays.get(hid)
            if overlay is not None:
                try:
                    overlay.fade_out(animate=self._animate)
                except RuntimeError:
                    self._host_overlays.pop(hid, None)

    def _cleanup_host(self, hid: int) -> None:
        active_set = self._host_dialogs.pop(hid, set())
        for did in active_set:
            self._dialog_to_host.pop(did, None)
            self._dialog_refs.pop(did, None)
            self._connected_dialogs.discard(did)

        self._host_refs.pop(hid, None)
        self._connected_hosts.discard(hid)
        overlay = self._host_overlays.pop(hid, None)
        if overlay is not None:
            try:
                overlay.stop_and_cleanup()
            except RuntimeError:
                pass

    def get_overlay(self, host: QWidget) -> Optional[_BackdropDimOverlay]:
        overlay = self._host_overlays.get(id(host))
        if overlay is None:
            return None
        try:
            _ = overlay.isVisible()
            return overlay
        except RuntimeError:
            self._host_overlays.pop(id(host), None)
            return None

    def cleanup(self) -> None:
        for overlay in list(self._host_overlays.values()):
            try:
                overlay.stop_and_cleanup()
            except RuntimeError:
                pass
        self._host_overlays.clear()
        self._host_dialogs.clear()
        self._dialog_to_host.clear()
        self._host_refs.clear()
        self._dialog_refs.clear()
        self._connected_dialogs.clear()
        self._connected_hosts.clear()


def install_dialog_backdrop(app: QApplication, animate: bool = True) -> Optional[DialogBackdropManager]:
    """Installs the global DialogBackdropManager on QApplication idempotently."""
    if app is None:
        return None
    existing = getattr(app, "_dialog_backdrop_manager", None)
    if isinstance(existing, DialogBackdropManager):
        existing._animate = bool(animate)
        return existing

    manager = DialogBackdropManager(app, animate=animate)
    app._dialog_backdrop_manager = manager
    app.installEventFilter(manager)
    return manager


def uninstall_dialog_backdrop(app: QApplication) -> None:
    """Removes and cleans up the global DialogBackdropManager from QApplication."""
    if app is None:
        return
    manager = getattr(app, "_dialog_backdrop_manager", None)
    if manager is not None:
        try:
            app.removeEventFilter(manager)
        except Exception:
            pass
        try:
            manager.cleanup()
        except Exception:
            pass
        try:
            delattr(app, "_dialog_backdrop_manager")
        except Exception:
            app._dialog_backdrop_manager = None
