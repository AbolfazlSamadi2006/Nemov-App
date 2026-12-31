import json
import logging
import os
import sys
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import QThread, pyqtSignal

import config
from nemov.auth.authentication import CurrentUser
from nemov.database.connection import SessionLocal, mark_data_changed
from nemov.models.database_models import (
    DeletedMemberSync,
    HealthRecord,
    Member,
    SystemSetting,
    TuitionPayment,
    User,
)
from nemov.services.accounting_service import AccountingService
from nemov.services.sms_service import SmsService
from nemov.utils.jalali_date import (
    format_shamsi,
    get_today_shamsi,
    is_membership_active,
    is_valid_shamsi,
    normalize_digits,
)

logger = logging.getLogger(__name__)

# SystemSetting keys shared between desktop SMS view and cloud auto-SMS sync
KEY_WELCOME_ENABLED = "sms_auto_welcome_enabled"
KEY_BIRTHDAY_ENABLED = "sms_auto_birthday_enabled"
KEY_TUITION_ENABLED = "sms_auto_tuition_enabled"
KEY_TUITION_DAYS = "sms_auto_tuition_days"
KEY_SEND_HOUR = "sms_auto_send_hour"
KEY_UPDATED_AT_UTC = "sms_auto_settings_updated_at_utc"
KEY_LAST_OK_UTC = "sms_cloud_sync_last_ok_utc"
KEY_SYNCED_TUITION_EVENT_IDS = "synced_tuition_event_ids_json"
KEY_PENDING_TUITION_ACK_IDS = "pending_tuition_ack_ids_json"
MAX_SYNCED_TUITION_EVENT_IDS = 500

_debounce_lock = threading.Lock()
_debounce_timer: Optional[threading.Timer] = None


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_iso_utc(dt: Optional[datetime] = None) -> str:
    """Formats a datetime as UTC ISO-8601 string `YYYY-MM-DDTHH:MM:SSZ`."""
    if dt is None:
        target = datetime.now(timezone.utc)
    elif dt.tzinfo is not None:
        target = dt.astimezone(timezone.utc)
    else:
        target = dt.replace(tzinfo=timezone.utc)
    return target.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_utc(s: Optional[str]) -> Optional[datetime]:
    """Parses an ISO-8601 UTC timestamp string into a naive UTC datetime."""
    raw = str(s or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except Exception:
        return None


def _is_cloud_sync_disabled_in_tests() -> bool:
    return (
        bool(os.environ.get("NEMOV_TEST_DB_PATH", "").strip())
        and os.environ.get("NEMOV_ENABLE_CLOUD_SYNC_IN_TESTS", "").strip() != "1"
    )


def is_dev_source_cloud_sync_blocked() -> bool:
    """Blocks automatic background cloud sync when running from source (`not sys.frozen`).

    Prevents developer/test local databases from pushing synthetic members into real
    coach cloud accounts unless `NEMOV_ENABLE_DEV_CLOUD_SYNC=1` is explicitly set.
    """
    if getattr(sys, "frozen", False):
        return False
    return os.environ.get("NEMOV_ENABLE_DEV_CLOUD_SYNC", "").strip() != "1"


def _clamp_int(raw: Any, min_val: int, max_val: int, default: int) -> int:
    try:
        s = normalize_digits(str(raw)).strip()
        if not s:
            return default
        val = int(float(s))
        return max(min_val, min(max_val, val))
    except Exception:
        return default


def _to_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw != 0
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _normalize_phone(raw: Any) -> str:
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    if s == "-":
        return "-"
    return SmsService.normalize_phone_number(s)


def _normalize_shamsi_ascii(raw: Any) -> str:
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    if is_valid_shamsi(s):
        return format_shamsi(s)
    return normalize_digits(s).replace("-", "/")


def _get_setting_val(session, key: str, default: str = "") -> str:
    row = session.query(SystemSetting).filter_by(key=key).first()
    if row is None or row.value is None:
        return default
    return str(row.value)


def _set_setting_val(session, key: str, value: str) -> None:
    row = session.query(SystemSetting).filter_by(key=key).first()
    if row is None:
        session.add(SystemSetting(key=key, value=str(value)))
    else:
        row.value = str(value)


def _dedup_id_list(raw_ids: Any, cap: Optional[int] = None) -> List[str]:
    result: List[str] = []
    seen = set()
    if not isinstance(raw_ids, list):
        return result
    for item in raw_ids:
        val = str(item or "").strip()
        if not val or val in seen:
            continue
        seen.add(val)
        result.append(val)
    if cap is not None and cap > 0 and len(result) > cap:
        result = result[-cap:]
    return result


def _load_id_list_setting(session, key: str, cap: Optional[int] = None) -> List[str]:
    raw = _get_setting_val(session, key, "[]").strip()
    if not raw:
        return []
    try:
        return _dedup_id_list(json.loads(raw), cap=cap)
    except Exception as exc:
        logger.warning(f"Failed to parse {key}: {exc}")
        return []


def _save_id_list_setting(session, key: str, ids: List[str], cap: Optional[int] = None) -> None:
    _set_setting_val(session, key, json.dumps(_dedup_id_list(ids, cap=cap), ensure_ascii=False))


def _persist_tuition_sync_state(
    synced_ids: Optional[List[str]] = None,
    pending_ack_ids: Optional[List[str]] = None,
) -> None:
    try:
        with SessionLocal() as session:
            if synced_ids is not None:
                _save_id_list_setting(
                    session,
                    KEY_SYNCED_TUITION_EVENT_IDS,
                    synced_ids,
                    cap=MAX_SYNCED_TUITION_EVENT_IDS,
                )
            if pending_ack_ids is not None:
                _save_id_list_setting(
                    session,
                    KEY_PENDING_TUITION_ACK_IDS,
                    pending_ack_ids,
                )
            session.commit()
    except Exception as exc:
        logger.warning(f"Failed to persist tuition sync state: {exc}")


def _has_tuition_payment_for_tg_event(session, event_id: str) -> bool:
    tag = f"[TG:{event_id}]"
    rows = (
        session.query(TuitionPayment.notes)
        .filter(TuitionPayment.notes.isnot(None))
        .filter(TuitionPayment.notes.contains(tag, autoescape=True))
        .all()
    )
    return any(tag in str(row[0] or "") for row in rows)


def _process_pending_tuition_events(
    pending_events: List[Dict[str, Any]],
    uid_remaps: Dict[str, Any],
    synced_ids: List[str],
    synced_set: set,
) -> Tuple[List[str], int, bool, bool]:
    """Applies unapplied Telegram tuition events to local accounting without duplicating."""
    remap_lookup: Dict[str, str] = {}
    for old_uid, new_uid in uid_remaps.items():
        old_s = str(old_uid or "").strip()
        new_s = str(new_uid or "").strip()
        if old_s and new_s:
            remap_lookup[old_s] = new_s

    to_ack: List[str] = []
    to_ack_set = set()
    synced_count = 0
    local_changed = False
    state_dirty = False

    for ev in pending_events:
        try:
            if not isinstance(ev, dict):
                continue
            event_id = str(ev.get("event_id") or "").strip()
            if not event_id:
                continue

            tg_tag = f"[TG:{event_id}]"
            if event_id in synced_set:
                if event_id not in to_ack_set:
                    to_ack.append(event_id)
                    to_ack_set.add(event_id)
                continue

            local_member_id: Optional[int] = None
            local_member_user_id: Optional[int] = None
            already_in_db = False

            with SessionLocal() as session:
                if _has_tuition_payment_for_tg_event(session, event_id):
                    already_in_db = True
                else:
                    raw_uid = str(ev.get("sync_uid") or "").strip()
                    if not raw_uid:
                        continue
                    mapped_uid = remap_lookup.get(raw_uid, raw_uid)
                    local_m = session.query(Member).filter(Member.sync_uid == mapped_uid).first()
                    if local_m is None and mapped_uid != raw_uid:
                        local_m = session.query(Member).filter(Member.sync_uid == raw_uid).first()
                    if local_m is None:
                        continue
                    local_member_id = int(local_m.id)
                    local_member_user_id = int(local_m.user_id) if local_m.user_id is not None else None

            if already_in_db:
                synced_ids.append(event_id)
                synced_set.add(event_id)
                state_dirty = True
                if event_id not in to_ack_set:
                    to_ack.append(event_id)
                    to_ack_set.add(event_id)
                continue

            amount = _safe_float_or_none(ev.get("amount")) or 0.0
            if 0.0 < amount < float("inf"):
                raw_pay_date = _normalize_shamsi_ascii(ev.get("payment_date_shamsi"))
                pay_date = raw_pay_date if (raw_pay_date and is_valid_shamsi(raw_pay_date)) else get_today_shamsi()
                raw_notes = str(ev.get("notes") or "").strip()
                full_notes = f"{raw_notes} {tg_tag}".strip()
                AccountingService.add_tuition_payment(
                    member_id=local_member_id,
                    amount=float(amount),
                    payment_date_shamsi=pay_date,
                    user_id=local_member_user_id,
                    payment_type="شهریه دوره ماهانه",
                    notes=full_notes,
                    auto_extend=False,
                )
                local_changed = True

            synced_ids.append(event_id)
            synced_set.add(event_id)
            state_dirty = True
            if event_id not in to_ack_set:
                to_ack.append(event_id)
                to_ack_set.add(event_id)
            synced_count += 1
        except Exception as exc:
            logger.warning(f"Failed to process pending tuition event {ev}: {exc}")
            continue

    return to_ack, synced_count, local_changed, state_dirty


def _http_post_json(path: str, payload: Dict[str, Any], timeout: float = 15.0) -> Dict[str, Any]:
    """Posts JSON payload to the cloud server without ever raising."""
    base_url = (getattr(config, "DEFAULT_CLOUD_BACKUP_URL", "") or "").rstrip("/")
    if not base_url:
        return {
            "success": False,
            "offline": True,
            "detail": "آدرس سرور همگام‌سازی تنظیم نشده است.",
        }
    url = f"{base_url}{path}"
    api_key = getattr(config, "CLOUD_BACKUP_SECRET_KEY", "") or ""
    app_ver = getattr(config, "APP_VERSION", "v3.4")
    try:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json; charset=utf-8")
        req.add_header("X-API-Key", api_key)
        req.add_header("User-Agent", f"NemovApp-Client/{app_ver}")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict):
                data.setdefault("success", True)
                data.setdefault("offline", False)
                return data
            return {
                "success": False,
                "offline": False,
                "detail": "پاسخ نامعتبر از سرور دریافت شد.",
            }
    except urllib.error.HTTPError as exc:
        try:
            err_data = json.loads(exc.read().decode("utf-8"))
            detail = err_data.get("detail") if isinstance(err_data, dict) else None
        except Exception:
            detail = None
        return {
            "success": False,
            "offline": False,
            "status_code": exc.code,
            "detail": str(detail or f"خطای سرور: {exc.code}"),
        }
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning(f"Cloud sync offline/network error on {path}: {exc}")
        return {
            "success": False,
            "offline": True,
            "detail": "اتصال به سرور برقرار نشد. لطفاً اینترنت خود را بررسی کنید.",
        }
    except Exception as exc:
        logger.warning(f"Cloud sync unexpected error on {path}: {exc}")
        return {
            "success": False,
            "offline": False,
            "detail": f"خطا در همگام‌سازی: {str(exc)}",
        }


def get_local_auto_sms_settings() -> Dict[str, Any]:
    """Reads auto-SMS cloud sync settings from local SQLite SystemSetting table."""
    with SessionLocal() as session:
        return {
            "welcome_enabled": _get_setting_val(session, KEY_WELCOME_ENABLED, "0") == "1",
            "birthday_enabled": _get_setting_val(session, KEY_BIRTHDAY_ENABLED, "0") == "1",
            "tuition_enabled": _get_setting_val(session, KEY_TUITION_ENABLED, "0") == "1",
            "tuition_days_ahead": _clamp_int(_get_setting_val(session, KEY_TUITION_DAYS, "1"), 0, 3, 1),
            "send_hour_tehran": _clamp_int(_get_setting_val(session, KEY_SEND_HOUR, "9"), 7, 21, 9),
            "updated_at_utc": _get_setting_val(session, KEY_UPDATED_AT_UTC, "").strip(),
            "cloud_sync_last_ok_utc": _get_setting_val(session, KEY_LAST_OK_UTC, "").strip(),
        }


def save_local_auto_sms_settings(data: Dict[str, Any], updated_at_utc: str = "") -> None:
    """Writes auto-SMS settings into local SQLite SystemSetting table."""
    if not isinstance(data, dict):
        return
    with SessionLocal() as session:
        try:
            if "welcome_enabled" in data or KEY_WELCOME_ENABLED in data:
                val = data.get("welcome_enabled") if "welcome_enabled" in data else data.get(KEY_WELCOME_ENABLED)
                _set_setting_val(session, KEY_WELCOME_ENABLED, "1" if _to_bool(val) else "0")
            if "birthday_enabled" in data or KEY_BIRTHDAY_ENABLED in data:
                val = data.get("birthday_enabled") if "birthday_enabled" in data else data.get(KEY_BIRTHDAY_ENABLED)
                _set_setting_val(session, KEY_BIRTHDAY_ENABLED, "1" if _to_bool(val) else "0")
            if "tuition_enabled" in data or KEY_TUITION_ENABLED in data:
                val = data.get("tuition_enabled") if "tuition_enabled" in data else data.get(KEY_TUITION_ENABLED)
                _set_setting_val(session, KEY_TUITION_ENABLED, "1" if _to_bool(val) else "0")
            if "tuition_days_ahead" in data or KEY_TUITION_DAYS in data:
                val = data.get("tuition_days_ahead") if "tuition_days_ahead" in data else data.get(KEY_TUITION_DAYS)
                _set_setting_val(session, KEY_TUITION_DAYS, str(_clamp_int(val, 0, 3, 1)))
            if "send_hour_tehran" in data or KEY_SEND_HOUR in data:
                val = data.get("send_hour_tehran") if "send_hour_tehran" in data else data.get(KEY_SEND_HOUR)
                _set_setting_val(session, KEY_SEND_HOUR, str(_clamp_int(val, 7, 21, 9)))

            ts = str(
                updated_at_utc
                or data.get("updated_at_utc")
                or data.get(KEY_UPDATED_AT_UTC)
                or ""
            ).strip()
            if ts:
                _set_setting_val(session, KEY_UPDATED_AT_UTC, ts)

            last_ok = str(
                data.get("cloud_sync_last_ok_utc") or data.get(KEY_LAST_OK_UTC) or ""
            ).strip()
            if last_ok:
                _set_setting_val(session, KEY_LAST_OK_UTC, last_ok)

            session.commit()
        except Exception:
            session.rollback()
            raise


def _record_last_ok_utc(ts: Optional[str] = None) -> None:
    stamp = ts or get_iso_utc()
    try:
        with SessionLocal() as session:
            _set_setting_val(session, KEY_LAST_OK_UTC, stamp)
            session.commit()
    except Exception as exc:
        logger.warning(f"Failed to persist {KEY_LAST_OK_UTC}: {exc}")


def _resolve_trainer_context(trainer_phone: Optional[str] = None) -> Tuple[str, str, str]:
    info_phone, info_name = SmsService.get_trainer_info()
    norm_info_phone = _normalize_phone(info_phone)
    phone = _normalize_phone(trainer_phone) if trainer_phone is not None else norm_info_phone
    trainer_name = info_name or "مربی"
    if phone and phone != norm_info_phone:
        try:
            with SessionLocal() as session:
                users = session.query(User).filter(User.phone.isnot(None), User.phone != "").all()
                for u in users:
                    if _normalize_phone(u.phone) == phone:
                        trainer_name = str(u.display_name or u.full_name or trainer_name)
                        break
        except Exception:
            pass
    gym_name = SmsService.get_gym_name()
    return phone, trainer_name, gym_name


def sync_auto_sms_settings(
    trainer_phone: Optional[str] = None,
    push_local: bool = True,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    """Synchronizes auto-SMS settings with the cloud server using Last-Write-Wins."""
    try:
        phone, trainer_name, gym_name = _resolve_trainer_context(trainer_phone)
        if not phone or phone == "-":
            return {
                "success": False,
                "offline": False,
                "detail": "شماره موبایل مربی تنظیم نشده است.",
            }

        local = get_local_auto_sms_settings()
        local_ts = local.get("updated_at_utc", "")
        local_dt = parse_iso_utc(local_ts)

        effective_push = bool(push_local)
        payload: Dict[str, Any] = {
            "trainer_phone": phone,
            "trainer_name": trainer_name,
            "gym_name": gym_name,
            "push_local": effective_push,
        }
        if effective_push:
            payload.update({
                "welcome_enabled": local["welcome_enabled"],
                "birthday_enabled": local["birthday_enabled"],
                "tuition_enabled": local["tuition_enabled"],
                "tuition_days_ahead": local["tuition_days_ahead"],
                "send_hour_tehran": local["send_hour_tehran"],
                "updated_at_utc": local_ts,
            })

        resp = _http_post_json("/api/sync/auto-sms-settings", payload, timeout=timeout)
        if not resp.get("success"):
            return resp

        server_settings = resp.get("settings") if isinstance(resp.get("settings"), dict) else {}
        server_ts = str(server_settings.get("updated_at_utc") or "").strip()
        server_dt = parse_iso_utc(server_ts)

        updated_local = False
        if server_settings:
            should_update_local = False
            if server_dt is not None and (local_dt is None or server_dt > local_dt):
                should_update_local = True
            elif not effective_push and server_dt is not None:
                should_update_local = True
            if should_update_local:
                save_local_auto_sms_settings(server_settings, updated_at_utc=server_ts)
                updated_local = True

        _record_last_ok_utc()
        return {
            "success": True,
            "offline": False,
            "settings": server_settings,
            "updated_local": updated_local,
        }
    except Exception as exc:
        logger.warning(f"sync_auto_sms_settings failed: {exc}")
        return {"success": False, "offline": False, "detail": str(exc)}


def _compute_member_status(raw_status: str, start_shamsi: str, expire_shamsi: str) -> str:
    st = str(raw_status or "").strip().lower()
    if st == "archived" or not (start_shamsi or "").strip():
        return "archived"
    if (expire_shamsi or "").strip() and is_membership_active(expire_shamsi):
        return "active"
    return "expired"


def _member_to_sync_payload(m: Member) -> Dict[str, Any]:
    raw_phone = str(m.phone or "").strip()
    if raw_phone == "-":
        phone_out = "-"
    else:
        phone_out = _normalize_phone(raw_phone)
    return {
        "sync_uid": str(m.sync_uid),
        "first_name": str(m.first_name or "").strip(),
        "last_name": str(m.last_name or "").strip(),
        "phone": phone_out,
        "gender": str(m.gender or "male").strip() or "male",
        "birth_date_shamsi": _normalize_shamsi_ascii(m.birth_date_shamsi),
        "membership_type": str(m.membership_type or "12_sessions").strip() or "12_sessions",
        "membership_start_shamsi": _normalize_shamsi_ascii(m.membership_start_shamsi),
        "membership_expire_shamsi": _normalize_shamsi_ascii(m.membership_expire_shamsi),
        "tuition_fee": float(m.tuition_fee) if m.tuition_fee is not None else None,
        "status": str(m.status or "active").strip().lower() or "active",
        "notes": str(m.notes or ""),
        "updated_at_utc": get_iso_utc(m.updated_at or m.created_at),
        "deleted_at_utc": "",
    }


def _safe_float_or_none(raw: Any) -> Optional[float]:
    if raw in (None, ""):
        return None
    try:
        return float(raw)
    except Exception:
        return None


def _phone_name_key(phone: str, first_name: str, last_name: str) -> Optional[Tuple[str, str, str]]:
    norm_p = _normalize_phone(phone)
    if not norm_p or norm_p == "-":
        return None
    fn = str(first_name or "").strip().lower()
    ln = str(last_name or "").strip().lower()
    if not fn and not ln:
        return None
    return (norm_p, fn, ln)


def sync_members(trainer_phone: Optional[str] = None, timeout: float = 15.0) -> Dict[str, Any]:
    """Synchronizes local members and soft-delete tombstones with the cloud server (Pull-Before-Push)."""
    try:
        active_phone = _normalize_phone(trainer_phone if trainer_phone is not None else SmsService.get_trainer_phone())
        if not active_phone or active_phone == "-":
            return {
                "success": False,
                "offline": False,
                "detail": "شماره موبایل مربی تنظیم نشده است.",
            }

        is_admin = False
        current_user_id: Optional[int] = None
        try:
            is_admin = bool(CurrentUser.is_admin())
            current_user_id = CurrentUser.get_id()
        except Exception:
            pass

        # Phase 1: Backfill missing sync_uid locally & collect trainer groupings
        user_phone_by_id: Dict[int, str] = {}
        user_id_by_phone: Dict[str, int] = {}
        grouped_members: Dict[str, List[Dict[str, Any]]] = {}
        grouped_deletes: Dict[str, List[Dict[str, Any]]] = {}
        delete_ids_by_phone: Dict[str, List[int]] = {}

        with SessionLocal() as session:
            users = session.query(User).all()
            # Sort non-admin trainers after admins so dict prefers trainer role when phones collide
            for u in sorted(users, key=lambda x: 0 if (x.role or "") == "admin" else 1):
                up = _normalize_phone(u.phone)
                if up and up != "-":
                    user_phone_by_id[int(u.id)] = up
                    user_id_by_phone[up] = int(u.id)

            all_members = session.query(Member).all()
            backfill_dirty = False
            now_utc = _utc_now_naive()
            for m in all_members:
                if not (m.sync_uid or "").strip():
                    m.sync_uid = uuid.uuid4().hex
                    if m.updated_at is None:
                        m.updated_at = now_utc
                    backfill_dirty = True
            if backfill_dirty:
                session.commit()

            for m in all_members:
                owner_phone = user_phone_by_id.get(int(m.user_id)) if m.user_id is not None else ""
                if not owner_phone or owner_phone == "-":
                    owner_phone = active_phone
                grouped_members.setdefault(owner_phone, []).append(_member_to_sync_payload(m))

            pending_deletes = session.query(DeletedMemberSync).filter(
                (DeletedMemberSync.synced == False) | (DeletedMemberSync.synced.is_(None))
            ).all()
            for d in pending_deletes:
                uid = str(d.sync_uid or "").strip()
                if not uid:
                    continue
                d_phone = _normalize_phone(d.trainer_phone) or active_phone
                if d_phone == "-":
                    d_phone = active_phone
                del_ts = str(d.deleted_at_utc or "").strip() or get_iso_utc()
                grouped_deletes.setdefault(d_phone, []).append({
                    "sync_uid": uid,
                    "updated_at_utc": del_ts,
                    "deleted_at_utc": del_ts,
                })
                delete_ids_by_phone.setdefault(d_phone, []).append(int(d.id))

            synced_tuition_ids = _load_id_list_setting(
                session,
                KEY_SYNCED_TUITION_EVENT_IDS,
                cap=MAX_SYNCED_TUITION_EVENT_IDS,
            )
            initial_pending_acks = _load_id_list_setting(
                session,
                KEY_PENDING_TUITION_ACK_IDS,
            )

        synced_tuition_set = set(synced_tuition_ids)
        failed_follow_up_acks: List[str] = []
        tuition_events_synced = 0
        tuition_state_dirty = False

        if is_admin and trainer_phone is None:
            phone_set = {active_phone}
            phone_set.update(p for p in grouped_members.keys() if p and p != "-")
            phone_set.update(p for p in grouped_deletes.keys() if p and p != "-")
            target_phones = sorted(phone_set)
        else:
            target_phones = [active_phone]

        pulled_new = 0
        pulled_updated = 0
        pulled_deleted = 0
        pushed_total = 0
        pulled_names: List[str] = []
        any_local_change = False

        for t_phone in target_phones:
            outgoing = list(grouped_members.get(t_phone, [])) + list(grouped_deletes.get(t_phone, []))
            resp = _http_post_json(
                "/api/sync/members",
                {
                    "trainer_phone": t_phone,
                    "members": outgoing,
                    "since_utc": "",
                    "acked_tuition_event_ids": list(initial_pending_acks),
                },
                timeout=timeout,
            )
            if not resp.get("success"):
                return resp

            pushed_total += len(outgoing)
            uid_remaps = resp.get("uid_remaps") if isinstance(resp.get("uid_remaps"), dict) else {}
            server_members = resp.get("members") if isinstance(resp.get("members"), list) else []
            t_local_change = False

            with SessionLocal() as session:
                try:
                    # 1. Apply UID remaps first so subsequent reconciliation matches existing rows cleanly
                    for old_uid, new_uid in uid_remaps.items():
                        old_s = str(old_uid or "").strip()
                        new_s = str(new_uid or "").strip()
                        if not old_s or not new_s or old_s == new_s:
                            continue
                        existing_new = session.query(Member).filter(Member.sync_uid == new_s).first()
                        local_old = session.query(Member).filter(Member.sync_uid == old_s).first()
                        if local_old is not None and existing_new is None:
                            local_old.sync_uid = new_s
                            t_local_change = True

                    session.flush()

                    # Build fast lookup maps for reconciliation
                    current_members = session.query(Member).all()
                    by_uid: Dict[str, Member] = {}
                    by_phone_name: Dict[Tuple[str, str, str], Member] = {}
                    for m in current_members:
                        uid_val = str(m.sync_uid or "").strip()
                        if uid_val:
                            by_uid[uid_val] = m
                        m_owner = user_phone_by_id.get(int(m.user_id)) if m.user_id is not None else ""
                        if not m_owner or m_owner == "-":
                            m_owner = active_phone
                        if m_owner == t_phone:
                            pk = _phone_name_key(m.phone, m.first_name, m.last_name)
                            if pk is not None and pk not in by_phone_name:
                                by_phone_name[pk] = m

                    owner_user_id = user_id_by_phone.get(t_phone, current_user_id)
                    today_shamsi = get_today_shamsi()

                    # 2. Reconcile server members (Pull-Before-Push)
                    for s_row in server_members:
                        if not isinstance(s_row, dict):
                            continue
                        s_uid = str(s_row.get("sync_uid") or "").strip()
                        if not s_uid:
                            continue
                        s_deleted = str(s_row.get("deleted_at_utc") or "").strip()
                        s_updated_str = str(s_row.get("updated_at_utc") or "").strip()
                        s_updated_dt = parse_iso_utc(s_updated_str) or parse_iso_utc(s_deleted)
                        s_first = str(s_row.get("first_name") or "").strip()
                        s_last = str(s_row.get("last_name") or "").strip()
                        s_phone = _normalize_phone(s_row.get("phone") or "")
                        s_pk = _phone_name_key(s_phone, s_first, s_last)

                        local_m = by_uid.get(s_uid)
                        if local_m is None and s_pk is not None:
                            local_m = by_phone_name.get(s_pk)

                        if s_deleted:
                            if local_m is not None:
                                s_del_dt = parse_iso_utc(s_deleted) or s_updated_dt
                                local_dt = local_m.updated_at or local_m.created_at
                                local_cmp = local_dt.replace(microsecond=0) if local_dt is not None else None
                                if s_del_dt is None or local_cmp is None or s_del_dt >= local_cmp:
                                    old_uid_val = str(local_m.sync_uid or "").strip()
                                    old_pk = _phone_name_key(local_m.phone, local_m.first_name, local_m.last_name)
                                    session.delete(local_m)
                                    if old_uid_val and by_uid.get(old_uid_val) is local_m:
                                        by_uid.pop(old_uid_val, None)
                                    if old_pk and by_phone_name.get(old_pk) is local_m:
                                        by_phone_name.pop(old_pk, None)
                                    pulled_deleted += 1
                                    t_local_change = True
                            continue

                        if local_m is not None:
                            had_no_uid = not str(local_m.sync_uid or "").strip()
                            local_dt = local_m.updated_at
                            local_cmp = local_dt.replace(microsecond=0) if local_dt is not None else None
                            is_server_newer = (
                                s_updated_dt is not None
                                and (local_cmp is None or s_updated_dt > local_cmp)
                            )
                            if is_server_newer or had_no_uid:
                                old_uid_val = str(local_m.sync_uid or "").strip()
                                old_pk = _phone_name_key(local_m.phone, local_m.first_name, local_m.last_name)

                                local_m.first_name = s_first or local_m.first_name or ""
                                local_m.last_name = s_last
                                local_m.phone = s_phone or local_m.phone or "-"
                                local_m.gender = str(s_row.get("gender") or local_m.gender or "male").strip() or "male"
                                local_m.birth_date_shamsi = _normalize_shamsi_ascii(s_row.get("birth_date_shamsi")) or None
                                local_m.membership_type = (
                                    str(s_row.get("membership_type") or local_m.membership_type or "12_sessions").strip()
                                    or "12_sessions"
                                )
                                raw_start = _normalize_shamsi_ascii(s_row.get("membership_start_shamsi"))
                                raw_exp = _normalize_shamsi_ascii(s_row.get("membership_expire_shamsi"))
                                raw_status = str(s_row.get("status") or local_m.status or "active").strip().lower()
                                local_m.membership_start_shamsi = raw_start or local_m.membership_start_shamsi or today_shamsi
                                local_m.membership_expire_shamsi = raw_exp or local_m.membership_expire_shamsi or local_m.membership_start_shamsi
                                local_m.tuition_fee = _safe_float_or_none(s_row.get("tuition_fee"))
                                local_m.status = _compute_member_status(
                                    raw_status,
                                    raw_start if raw_status == "archived" else local_m.membership_start_shamsi,
                                    local_m.membership_expire_shamsi,
                                )
                                local_m.notes = str(s_row.get("notes") or "") if s_row.get("notes") is not None else local_m.notes
                                local_m.sync_uid = s_uid
                                local_m.updated_at = s_updated_dt or _utc_now_naive()

                                if old_uid_val and old_uid_val != s_uid and by_uid.get(old_uid_val) is local_m:
                                    by_uid.pop(old_uid_val, None)
                                by_uid[s_uid] = local_m
                                new_pk = _phone_name_key(local_m.phone, local_m.first_name, local_m.last_name)
                                if old_pk and old_pk != new_pk and by_phone_name.get(old_pk) is local_m:
                                    by_phone_name.pop(old_pk, None)
                                if new_pk:
                                    by_phone_name[new_pk] = local_m

                                pulled_updated += 1
                                t_local_change = True
                            continue

                        # 3. Insert new member pulled from Telegram (never send welcome SMS!)
                        raw_start = _normalize_shamsi_ascii(s_row.get("membership_start_shamsi"))
                        raw_exp = _normalize_shamsi_ascii(s_row.get("membership_expire_shamsi"))
                        raw_status = str(s_row.get("status") or "active").strip().lower()
                        start_val = raw_start or today_shamsi
                        exp_val = raw_exp or start_val
                        status_val = _compute_member_status(raw_status, raw_start, exp_val)

                        new_member = Member(
                            user_id=owner_user_id,
                            first_name=s_first or "ورزشکار",
                            last_name=s_last,
                            phone=s_phone or "-",
                            gender=str(s_row.get("gender") or "male").strip() or "male",
                            birth_date_shamsi=_normalize_shamsi_ascii(s_row.get("birth_date_shamsi")) or None,
                            registration_date_shamsi=start_val,
                            tuition_fee=_safe_float_or_none(s_row.get("tuition_fee")),
                            membership_type=str(s_row.get("membership_type") or "12_sessions").strip() or "12_sessions",
                            membership_start_shamsi=start_val,
                            membership_expire_shamsi=exp_val,
                            status=status_val,
                            notes=str(s_row.get("notes") or "") or None,
                            sync_uid=s_uid,
                            updated_at=s_updated_dt or _utc_now_naive(),
                        )
                        session.add(new_member)
                        session.flush()
                        session.add(HealthRecord(member_id=new_member.id))

                        by_uid[s_uid] = new_member
                        new_pk = _phone_name_key(new_member.phone, new_member.first_name, new_member.last_name)
                        if new_pk:
                            by_phone_name[new_pk] = new_member

                        pulled_new += 1
                        pulled_names.append(new_member.full_name)
                        t_local_change = True

                    # 4. Mark synced delete tombstones for this trainer
                    sent_del_ids = delete_ids_by_phone.get(t_phone, [])
                    if sent_del_ids:
                        session.query(DeletedMemberSync).filter(
                            DeletedMemberSync.id.in_(sent_del_ids)
                        ).update({"synced": True}, synchronize_session=False)

                    session.commit()
                    if t_local_change:
                        any_local_change = True
                except Exception:
                    session.rollback()
                    raise

            # 5. Process pending Telegram tuition renewal events after members are committed
            pending_tuition_events = (
                resp.get("pending_tuition_events")
                if isinstance(resp.get("pending_tuition_events"), list)
                else []
            )
            if pending_tuition_events:
                to_ack, ev_count, ev_local_change, ev_state_dirty = _process_pending_tuition_events(
                    pending_tuition_events,
                    uid_remaps,
                    synced_tuition_ids,
                    synced_tuition_set,
                )
                tuition_events_synced += ev_count
                if ev_local_change:
                    any_local_change = True
                if ev_state_dirty:
                    tuition_state_dirty = True

                ack_failed_ids: List[str] = []
                if to_ack:
                    try:
                        ack_resp = _http_post_json(
                            "/api/sync/members",
                            {
                                "trainer_phone": t_phone,
                                "members": [],
                                "acked_tuition_event_ids": list(to_ack),
                            },
                            timeout=timeout,
                        )
                        if not ack_resp.get("success"):
                            ack_failed_ids = list(to_ack)
                    except Exception as exc:
                        logger.warning(f"Follow-up tuition event ack failed for {t_phone}: {exc}")
                        ack_failed_ids = list(to_ack)

                if ack_failed_ids:
                    for eid in ack_failed_ids:
                        if eid not in failed_follow_up_acks:
                            failed_follow_up_acks.append(eid)

                if ev_state_dirty or ack_failed_ids:
                    _persist_tuition_sync_state(
                        synced_ids=synced_tuition_ids if ev_state_dirty else None,
                        pending_ack_ids=(
                            _dedup_id_list(initial_pending_acks + failed_follow_up_acks)
                            if ack_failed_ids
                            else None
                        ),
                    )

        final_pending_acks = _dedup_id_list(failed_follow_up_acks)
        if tuition_state_dirty or final_pending_acks != initial_pending_acks:
            _persist_tuition_sync_state(
                synced_ids=synced_tuition_ids if tuition_state_dirty else None,
                pending_ack_ids=final_pending_acks,
            )

        if any_local_change:
            mark_data_changed()

        _record_last_ok_utc()
        return {
            "success": True,
            "offline": False,
            "pulled_new": pulled_new,
            "pulled_updated": pulled_updated,
            "pulled_deleted": pulled_deleted,
            "pushed": pushed_total,
            "pulled_names": pulled_names,
            "tuition_events_synced": tuition_events_synced,
        }
    except Exception as exc:
        logger.warning(f"sync_members failed: {exc}")
        return {"success": False, "offline": False, "detail": str(exc)}


def sync_all(trainer_phone: Optional[str] = None, timeout: float = 15.0) -> Dict[str, Any]:
    """Runs both auto-SMS settings sync and member sync."""
    settings_res = sync_auto_sms_settings(
        trainer_phone=trainer_phone,
        push_local=True,
        timeout=min(float(timeout), 10.0),
    )
    members_res = sync_members(
        trainer_phone=trainer_phone,
        timeout=float(timeout),
    )
    ok_settings = bool(settings_res.get("success"))
    ok_members = bool(members_res.get("success"))
    if ok_settings or ok_members:
        _record_last_ok_utc()
    detail = ""
    if not ok_members:
        detail = str(members_res.get("detail") or "")
    elif not ok_settings:
        detail = str(settings_res.get("detail") or "")
    return {
        "success": ok_settings and ok_members,
        "offline": bool(settings_res.get("offline")) or bool(members_res.get("offline")),
        "detail": detail,
        "settings": settings_res.get("settings", {}),
        "settings_updated_local": bool(settings_res.get("updated_local", False)),
        "pulled_new": int(members_res.get("pulled_new", 0)),
        "pulled_updated": int(members_res.get("pulled_updated", 0)),
        "pulled_deleted": int(members_res.get("pulled_deleted", 0)),
        "pushed": int(members_res.get("pushed", 0)),
        "pulled_names": list(members_res.get("pulled_names", [])),
        "tuition_events_synced": int(members_res.get("tuition_events_synced", 0)),
        "settings_result": settings_res,
        "members_result": members_res,
    }


def _run_debounced_sync_safe() -> None:
    try:
        if _is_cloud_sync_disabled_in_tests() or is_dev_source_cloud_sync_blocked():
            return
        sync_all()
    except Exception as exc:
        logger.warning(f"Background debounced sync skipped: {exc}")


def schedule_debounced_sync(delay_ms: int = 2500) -> None:
    """Schedules a debounced background sync_all() call. Strictly NO-OP during tests and dev source runs."""
    if _is_cloud_sync_disabled_in_tests() or is_dev_source_cloud_sync_blocked():
        return
    global _debounce_timer
    delay_sec = max(0.05, float(delay_ms) / 1000.0)
    with _debounce_lock:
        if _debounce_timer is not None:
            try:
                _debounce_timer.cancel()
            except Exception:
                pass
        timer = threading.Timer(delay_sec, _run_debounced_sync_safe)
        timer.daemon = True
        _debounce_timer = timer
        timer.start()


class MemberCloudSyncWorker(QThread):
    """Non-blocking Qt worker for syncing auto-SMS settings and/or members with the cloud."""

    finished_signal = pyqtSignal(dict)

    def __init__(
        self,
        mode: str = "all",
        trainer_phone: Optional[str] = None,
        push_local: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.mode = str(mode or "all").strip().lower()
        self.trainer_phone = trainer_phone
        self.push_local = bool(push_local)

    def run(self) -> None:
        if _is_cloud_sync_disabled_in_tests() or is_dev_source_cloud_sync_blocked():
            self.finished_signal.emit({
                "success": False,
                "offline": False,
                "skipped_dev_mode": True,
                "detail": "همگام‌سازی ابری در حالت توسعه (سورس) برای جلوگیری از تداخل داده غیرفعال است.",
            })
            return
        try:
            if self.mode == "members":
                res = sync_members(trainer_phone=self.trainer_phone)
            elif self.mode == "settings":
                res = sync_auto_sms_settings(
                    trainer_phone=self.trainer_phone,
                    push_local=self.push_local,
                )
            else:
                res = sync_all(trainer_phone=self.trainer_phone)
        except Exception as exc:
            logger.warning(f"MemberCloudSyncWorker error: {exc}")
            res = {"success": False, "offline": False, "detail": str(exc)}
        self.finished_signal.emit(res if isinstance(res, dict) else {"success": False, "offline": False})
