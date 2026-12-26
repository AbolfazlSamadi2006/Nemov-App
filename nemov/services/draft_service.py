"""
nemov/services/draft_service.py
Universal, silent local draft persistence with 3-second debounce for unfinished forms.
Supports multi-instance drafts, atomic disk writes with AppData mirroring,
and live Sidebar Notification Bar synchronization.
"""
import json
import os
import re
import sys
import tempfile
import time
import uuid
import weakref
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QEvent, QObject, QTimer, pyqtSignal

import config
from nemov.auth.authentication import CurrentUser
from nemov.utils.jalali_date import gregorian_to_shamsi

DEFAULT_DRAFT_DEBOUNCE_MS = 3000  # 3 seconds after typing stops
APP_SESSION_STARTED_AT = time.time()


def format_draft_time_label(
    updated_at: Optional[float],
    session_started_at: Optional[float] = None,
) -> str:
    """Formats relative draft timestamp or marks drafts saved in a previous app session."""
    if updated_at is None:
        return ""
    try:
        ts = float(updated_at)
    except (TypeError, ValueError):
        return ""
    sess_start = APP_SESSION_STARTED_AT if session_started_at is None else float(session_started_at)
    if ts < sess_start:
        return "از نشست قبلی"
    delta = max(0, int(time.time() - ts))
    if delta < 60:
        return "لحظاتی پیش"
    if delta < 3600:
        return f"{delta // 60} دقیقه پیش"
    if delta < 86400:
        return f"{delta // 3600} ساعت پیش"
    return f"{delta // 86400} روز پیش"


class _DraftNotifier(QObject):
    drafts_changed = pyqtSignal()


_NOTIFIER_INSTANCE: Optional[_DraftNotifier] = None
_ACTIVE_BINDERS: "weakref.WeakSet[DebouncedDraftBinder]" = weakref.WeakSet()


def get_draft_notifier() -> _DraftNotifier:
    global _NOTIFIER_INSTANCE
    if _NOTIFIER_INSTANCE is None:
        _NOTIFIER_INSTANCE = _DraftNotifier()
    return _NOTIFIER_INSTANCE


def _get_trainer_scope(trainer_scope: Optional[str] = None) -> str:
    if trainer_scope:
        clean = re.sub(r"[^0-9A-Za-z_\-]", "", str(trainer_scope))
        if clean:
            return clean
    u = CurrentUser.get()
    if u:
        phone = getattr(u, "phone", None)
        if phone:
            digits = re.sub(r"[^0-9A-Za-z_\-]", "", str(phone).replace(" ", ""))
            if digits:
                return digits
        uid = getattr(u, "id", None)
        if uid is not None:
            return f"uid_{uid}"
    return "default"


def _sanitize_draft_id(draft_id: str) -> str:
    clean = re.sub(r"[^0-9A-Za-z_\-.]", "_", str(draft_id or "").strip())
    return clean or f"draft_{uuid.uuid4().hex[:10]}"


def _is_inside_temp_dir(path: Path) -> bool:
    """Returns True when `path` resides inside the OS temporary directory."""
    try:
        return Path(path).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    except Exception:
        return False


def _is_test_runtime() -> bool:
    """Detects pytest / automated test execution so drafts never leak to real user folders."""
    return bool(
        os.environ.get("PYTEST_CURRENT_TEST")
        or os.environ.get("NEMOV_TEST_ISOLATE_DRAFTS") == "1"
        or "pytest" in sys.modules
    )


def _get_drafts_dirs() -> list[Path]:
    primary = Path(config.DATA_DIR) / "drafts"
    appdata = Path(config.APPDATA_DATA_DIR) / "drafts"
    if _is_test_runtime() and not _is_inside_temp_dir(primary):
        iso_dir = Path(tempfile.gettempdir()) / "nemov_test_drafts" / f"pid_{os.getpid()}"
        iso_dir.mkdir(parents=True, exist_ok=True)
        return [iso_dir]
    primary.mkdir(parents=True, exist_ok=True)
    if appdata != primary and (not _is_inside_temp_dir(primary) or _is_inside_temp_dir(appdata)):
        appdata.mkdir(parents=True, exist_ok=True)
        return [primary, appdata]
    return [primary]


def _atomic_write_json(path: Path, data: dict) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".json.tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
        return True
    except Exception:
        return False


def _now_shamsi_hm() -> str:
    from datetime import datetime
    now = datetime.now()
    return f"{gregorian_to_shamsi(now.date())} {now.strftime('%H:%M')}"


class DraftService:
    """Manages local JSON drafts across all editable sections of Nemov."""

    @staticmethod
    def notify_changed():
        try:
            get_draft_notifier().drafts_changed.emit()
        except Exception:
            pass

    @staticmethod
    def save_draft(
        draft_id: str,
        section: str,
        section_title: str,
        title: str,
        summary: str,
        payload: dict,
        member_id: Optional[int] = None,
        member_name: str = "",
        entity_id: Optional[int] = None,
        trainer_scope: Optional[str] = None,
        emit_signal: bool = True,
    ) -> Optional[dict]:
        safe_id = _sanitize_draft_id(draft_id)
        scope = _get_trainer_scope(trainer_scope)
        record = {
            "draft_id": safe_id,
            "trainer_scope": scope,
            "section": section,
            "section_title": section_title,
            "title": (title or section_title).strip(),
            "summary": (summary or "").strip(),
            "member_id": member_id,
            "member_name": (member_name or "").strip(),
            "entity_id": entity_id,
            "updated_at": time.time(),
            "updated_shamsi": _now_shamsi_hm(),
            "notification_read": False,
            "payload": payload if isinstance(payload, dict) else {},
        }
        wrote_any = False
        for d_dir in _get_drafts_dirs():
            if _atomic_write_json(d_dir / f"{safe_id}.json", record):
                wrote_any = True
        if wrote_any and emit_signal:
            DraftService.notify_changed()
        return record if wrote_any else None

    @staticmethod
    def get_draft(draft_id: str) -> Optional[dict]:
        safe_id = _sanitize_draft_id(draft_id)
        for d_dir in _get_drafts_dirs():
            p = d_dir / f"{safe_id}.json"
            if p.exists():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and data.get("draft_id") == safe_id:
                        return data
                except Exception:
                    continue
        return None

    @staticmethod
    def delete_draft(draft_id: str, emit_signal: bool = True) -> bool:
        if not draft_id:
            return False
        safe_id = _sanitize_draft_id(draft_id)
        removed = False
        for d_dir in _get_drafts_dirs():
            for p in (d_dir / f"{safe_id}.json", d_dir / f"{safe_id}.json.tmp"):
                if p.exists():
                    try:
                        p.unlink()
                        removed = True
                    except Exception:
                        pass
        if removed and emit_signal:
            DraftService.notify_changed()
        for binder in list(_ACTIVE_BINDERS):
            try:
                if binder.draft_id == safe_id:
                    binder._has_saved_file = False
                    binder.last_saved_at = None
                    binder._banner_pending = False
                    binder._banner_visible_requested = False
                    binder._emit_draft_state(False)
                    binder._emit_banner_state(False)
            except RuntimeError:
                continue
            except Exception:
                continue
        return removed

    @staticmethod
    def list_drafts(
        trainer_scope: Optional[str] = None,
        section: Optional[str] = None,
        exclude_draft_ids: Optional[set] = None,
        include_read: bool = True,
    ) -> list[dict]:
        scope = _get_trainer_scope(trainer_scope)
        excluded = set(exclude_draft_ids or ())
        by_id: dict[str, dict] = {}
        for d_dir in _get_drafts_dirs():
            if not d_dir.exists():
                continue
            for p in d_dir.glob("*.json"):
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                did = data.get("draft_id")
                if not did or did in excluded:
                    continue
                d_scope = data.get("trainer_scope", "default")
                if d_scope != scope and not (scope == "default" and len(_get_drafts_dirs()) > 0):
                    if d_scope != "default":
                        continue
                if section and data.get("section") != section:
                    continue
                existing = by_id.get(did)
                if existing is None or float(data.get("updated_at", 0)) > float(existing.get("updated_at", 0)):
                    by_id[did] = data

        items = list(by_id.values())
        if not include_read:
            items = [it for it in items if not bool(it.get("notification_read", False))]
        items.sort(key=lambda x: float(x.get("updated_at", 0)), reverse=True)
        return items

    @staticmethod
    def mark_all_notifications_read(
        trainer_scope: Optional[str] = None,
        emit_signal: bool = False,
    ) -> int:
        """Marks all currently unread drafts as notification-read without deleting them."""
        unread = DraftService.list_drafts(trainer_scope=trainer_scope, include_read=False)
        marked = 0
        for draft in unread:
            did = draft.get("draft_id")
            if not did:
                continue
            safe_id = _sanitize_draft_id(did)
            updated = dict(draft)
            updated["notification_read"] = True
            wrote_any = False
            for d_dir in _get_drafts_dirs():
                if _atomic_write_json(d_dir / f"{safe_id}.json", updated):
                    wrote_any = True
            if wrote_any:
                marked += 1
        if marked > 0 and emit_signal:
            DraftService.notify_changed()
        return marked

    @staticmethod
    def clear_all_for_trainer(trainer_scope: Optional[str] = None):
        for item in DraftService.list_drafts(trainer_scope=trainer_scope):
            DraftService.delete_draft(item["draft_id"], emit_signal=False)
        DraftService.notify_changed()

    @staticmethod
    def flush_all_binders() -> int:
        count = 0
        for binder in list(_ACTIVE_BINDERS):
            try:
                if binder.flush_now(emit_signal=False):
                    count += 1
            except RuntimeError:
                # Underlying Qt C++ object was already deleted
                continue
            except Exception:
                continue
        if count > 0:
            DraftService.notify_changed()
        return count

    @staticmethod
    def get_open_dialog_draft_ids() -> set[str]:
        """Returns draft IDs belonging to currently open/visible QDialog editors."""
        try:
            from PyQt6.QtWidgets import QDialog
        except Exception:
            return set()
        ids: set[str] = set()
        for binder in list(_ACTIVE_BINDERS):
            try:
                parent = binder.parent()
                if isinstance(parent, QDialog) and parent.isVisible() and binder.draft_id:
                    ids.add(binder.draft_id)
            except RuntimeError:
                continue
            except Exception:
                continue
        return ids


class DebouncedDraftBinder(QObject):
    """
    Reusable 3-second debounced draft controller attached to any editable view/dialog.
    Saves unfinished edits silently without UI interruption or toast spam.
    """

    draft_state_changed = pyqtSignal(bool)
    banner_state_changed = pyqtSignal(bool)

    def __init__(
        self,
        parent: QObject,
        section: str,
        section_title: str,
        get_payload_fn: Callable[[], dict],
        is_dirty_fn: Callable[[], bool],
        get_meta_fn: Callable[[], dict],
        draft_id: Optional[str] = None,
        debounce_ms: int = DEFAULT_DRAFT_DEBOUNCE_MS,
    ):
        super().__init__(parent)
        self.section = section
        self.section_title = section_title
        self._get_payload = get_payload_fn
        self._is_dirty = is_dirty_fn
        self._get_meta = get_meta_fn
        self.draft_id = _sanitize_draft_id(draft_id or f"{section}_{uuid.uuid4().hex[:10]}")
        self._suppress_depth = 0
        self._banner_pending = False
        self._banner_visible_requested = False
        existing = DraftService.get_draft(self.draft_id)
        self._has_saved_file = existing is not None
        self.last_saved_at: Optional[float] = (
            existing.get("updated_at") if isinstance(existing, dict) else None
        )

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(max(100, int(debounce_ms)))
        self.timer.timeout.connect(self.flush_now)

        _ACTIVE_BINDERS.add(self)
        self._watching_dialog = False
        self._watching_widget = False
        try:
            from PyQt6.QtWidgets import QDialog, QWidget
            if isinstance(parent, QWidget):
                parent.installEventFilter(self)
                self._watching_widget = True
                if isinstance(parent, QDialog):
                    self._watching_dialog = True
        except Exception:
            pass

    def eventFilter(self, obj, event):
        try:
            if (
                self._watching_dialog
                and obj is self.parent()
                and event.type() in (QEvent.Type.Show, QEvent.Type.Hide)
            ):
                if self._has_saved_file or (
                    event.type() == QEvent.Type.Hide and DraftService.get_draft(self.draft_id) is not None
                ):
                    QTimer.singleShot(0, DraftService.notify_changed)
            elif (
                self._watching_widget
                and not self._watching_dialog
                and obj is self.parent()
            ):
                etype = event.type()
                if etype == QEvent.Type.Hide and self._suppress_depth == 0:
                    try:
                        dirty = bool(self._is_dirty())
                    except Exception:
                        dirty = False
                    if dirty or self._has_saved_file:
                        if self.timer.isActive() or (dirty and not self._has_saved_file):
                            self.flush_now()
                        self._banner_pending = True
                elif etype == QEvent.Type.Show:
                    try:
                        dirty = bool(self._is_dirty())
                    except Exception:
                        dirty = False
                    if self._banner_pending and (self._has_saved_file or dirty):
                        self._banner_visible_requested = True
                        self._emit_banner_state(True)
                    else:
                        self._banner_visible_requested = False
                        self._emit_banner_state(False)
        except RuntimeError:
            pass
        return super().eventFilter(obj, event)

    def has_active_draft(self) -> bool:
        return bool(self._has_saved_file)

    def should_show_banner(self) -> bool:
        return bool(self._banner_visible_requested)

    def _emit_draft_state(self, active: bool) -> None:
        try:
            self.draft_state_changed.emit(bool(active))
        except RuntimeError:
            pass

    def _emit_banner_state(self, visible: bool) -> None:
        try:
            self.banner_state_changed.emit(bool(visible))
        except RuntimeError:
            pass

    def mark_restored(self, updated_at: Optional[float] = None) -> None:
        if updated_at is not None:
            self.last_saved_at = updated_at
        else:
            existing = DraftService.get_draft(self.draft_id)
            if isinstance(existing, dict):
                self.last_saved_at = existing.get("updated_at")
        self._banner_pending = True
        self._banner_visible_requested = True
        self._emit_banner_state(True)

    def dismiss_banner(self) -> None:
        self._banner_pending = False
        self._banner_visible_requested = False
        self._emit_banner_state(False)

    def get_time_label(self) -> str:
        return format_draft_time_label(self.last_saved_at)

    def new_draft_id(self) -> str:
        self.draft_id = _sanitize_draft_id(f"{self.section}_{uuid.uuid4().hex[:10]}")
        self._has_saved_file = False
        self.last_saved_at = None
        self._banner_pending = False
        self._banner_visible_requested = False
        self._emit_draft_state(False)
        self._emit_banner_state(False)
        return self.draft_id

    def set_draft_id(self, draft_id: str):
        self.draft_id = _sanitize_draft_id(draft_id)
        existing = DraftService.get_draft(self.draft_id)
        self._has_saved_file = existing is not None
        self.last_saved_at = existing.get("updated_at") if isinstance(existing, dict) else None
        self._emit_draft_state(self._has_saved_file)

    @contextmanager
    def suspended(self):
        self._suppress_depth += 1
        try:
            yield
        finally:
            self._suppress_depth = max(0, self._suppress_depth - 1)

    def schedule(self):
        if self._suppress_depth > 0:
            return
        self.timer.start()
        if self._banner_visible_requested:
            self._banner_visible_requested = False
            self._banner_pending = False
            self._emit_banner_state(False)

    def flush_now(self, emit_signal: bool = True) -> bool:
        if self.timer.isActive():
            self.timer.stop()
        if self._suppress_depth > 0:
            return False
        try:
            dirty = bool(self._is_dirty())
        except Exception:
            dirty = False

        if not dirty:
            if self._has_saved_file and not self._banner_visible_requested:
                self._has_saved_file = False
                self.last_saved_at = None
                DraftService.delete_draft(self.draft_id, emit_signal=emit_signal)
                self._emit_draft_state(False)
            return False

        try:
            payload = self._get_payload() or {}
            meta = self._get_meta() or {}
        except Exception:
            return False

        res = DraftService.save_draft(
            draft_id=self.draft_id,
            section=self.section,
            section_title=self.section_title,
            title=meta.get("title", self.section_title),
            summary=meta.get("summary", ""),
            payload=payload,
            member_id=meta.get("member_id"),
            member_name=meta.get("member_name", ""),
            entity_id=meta.get("entity_id"),
            emit_signal=emit_signal,
        )
        self._has_saved_file = res is not None
        if isinstance(res, dict):
            self.last_saved_at = res.get("updated_at")
        self._emit_draft_state(self._has_saved_file)
        return self._has_saved_file

    def clear_draft(self, rotate_id: bool = True, emit_signal: bool = True):
        if self.timer.isActive():
            self.timer.stop()
        self._banner_pending = False
        self._banner_visible_requested = False
        DraftService.delete_draft(self.draft_id, emit_signal=emit_signal)
        self._has_saved_file = False
        self.last_saved_at = None
        if rotate_id:
            self.new_draft_id()
        else:
            self._emit_draft_state(False)
            self._emit_banner_state(False)
