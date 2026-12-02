"""Thread-safe, persistent local rate limiter for OTP cooldowns and login lockouts."""
import json
import threading
import time
from pathlib import Path
import config

_LOCK = threading.Lock()
_STATE_FILE: Path = config.DATA_DIR / "rate_limit_state.json"


def _load_state() -> dict:
    try:
        if _STATE_FILE.exists():
            data = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_state(state: dict) -> None:
    try:
        _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        now = time.time()
        cleaned = {}
        for k, v in state.items():
            if not isinstance(v, dict):
                continue
            blocked_until = float(v.get("blocked_until") or 0.0)
            window_start = float(v.get("window_start") or 0.0)
            if blocked_until > now or (now - window_start) < 86400:
                cleaned[k] = v
        _STATE_FILE.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_remaining_cooldown(key: str) -> int:
    """Returns remaining lockout/cooldown seconds for `key`, or 0 if allowed."""
    with _LOCK:
        state = _load_state()
        entry = state.get(key)
        if not isinstance(entry, dict):
            return 0
        now = time.time()
        blocked_until = float(entry.get("blocked_until") or 0.0)
        if blocked_until > now:
            return max(1, int(blocked_until - now + 0.999))
        return 0


def set_cooldown(key: str, seconds: int) -> None:
    """Sets an explicit cooldown duration in seconds for `key` persisted across restarts."""
    if seconds <= 0:
        reset_attempts(key)
        return
    with _LOCK:
        state = _load_state()
        now = time.time()
        entry = state.get(key) if isinstance(state.get(key), dict) else {}
        entry["blocked_until"] = now + float(seconds)
        entry.setdefault("window_start", now)
        state[key] = entry
        _save_state(state)


def record_failed_attempt(
    key: str,
    max_attempts: int = 5,
    window_seconds: int = 300,
    lockout_seconds: int = 30,
) -> tuple[bool, int]:
    """
    Records a failed attempt for `key`.
    Returns `(is_locked, remaining_seconds)`. Once `max_attempts` consecutive failures
    occur within `window_seconds`, locks `key` for `lockout_seconds`.
    """
    with _LOCK:
        state = _load_state()
        now = time.time()
        entry = state.get(key) if isinstance(state.get(key), dict) else None

        if entry:
            blocked_until = float(entry.get("blocked_until") or 0.0)
            if blocked_until > now:
                return True, max(1, int(blocked_until - now + 0.999))
            window_start = float(entry.get("window_start") or 0.0)
            prev_blocked = float(entry.get("blocked_until") or 0.0)
            # Reset count if window expired OR a previous lockout already elapsed
            if (now - window_start) >= window_seconds or (prev_blocked > 0 and prev_blocked <= now):
                count = 1
                window_start = now
            else:
                count = int(entry.get("count") or 0) + 1
        else:
            count = 1
            window_start = now

        if count >= max_attempts:
            blocked_until = now + float(lockout_seconds)
            state[key] = {"count": 0, "window_start": now, "blocked_until": blocked_until}
            _save_state(state)
            return True, max(1, int(lockout_seconds))

        state[key] = {"count": count, "window_start": window_start, "blocked_until": 0.0}
        _save_state(state)
        return False, 0


def reset_attempts(key: str) -> None:
    """Clears stored attempts and cooldown state for `key`."""
    with _LOCK:
        state = _load_state()
        if key in state:
            del state[key]
            _save_state(state)
