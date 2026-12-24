"""Thread-safe hook registry decoupling payments from Telegram bot and discount DB."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional

logger = logging.getLogger("nemov.telegram_hooks")

_lock = threading.RLock()
_notifier_fn: Optional[Callable[[dict[str, Any]], Any]] = None
_discount_validator_fn: Optional[Callable[[str, str, str, int], dict[str, Any]]] = None
_discount_redeemer_fn: Optional[Callable[[str, str, str, str, int, int, int], bool]] = None


def register_telegram_notifier(fn: Optional[Callable[[dict[str, Any]], Any]]) -> None:
    """Registers a callable receiving a sale/registration event dict."""
    global _notifier_fn
    with _lock:
        _notifier_fn = fn


def notify_sale_event_sync(kind: str, **payload: Any) -> bool:
    """Dispatches a payment/sale event to the registered Telegram notifier without ever raising."""
    with _lock:
        fn = _notifier_fn
    if fn is None:
        return False
    event: dict[str, Any] = {"kind": str(kind or "unknown"), **payload}
    try:
        fn(event)
        return True
    except Exception as exc:
        logger.warning("Telegram notifier hook failed for kind=%s: %s", kind, exc)
        return False


def register_discount_validator(
    fn: Optional[Callable[[str, str, str, int], dict[str, Any]]],
) -> None:
    """Registers `fn(code, phone, order_type, original_toman) -> dict`."""
    global _discount_validator_fn
    with _lock:
        _discount_validator_fn = fn


def validate_discount_sync(
    code: str,
    phone: str,
    order_type: str,
    original_toman: int,
) -> Optional[dict[str, Any]]:
    """Calls registered discount validator, returning `None` when no validator is registered."""
    with _lock:
        fn = _discount_validator_fn
    if fn is None:
        return None
    return fn(code, phone, order_type, int(original_toman))


def register_discount_redeemer(
    fn: Optional[Callable[[str, str, str, str, int, int, int], bool]],
) -> None:
    """Registers `fn(code, phone, order_type, order_id, original_toman, discount_toman, final_toman) -> bool`."""
    global _discount_redeemer_fn
    with _lock:
        _discount_redeemer_fn = fn


def redeem_discount_sync(
    code: str,
    phone: str,
    order_type: str,
    order_id: str,
    original_toman: int,
    discount_toman: int,
    final_toman: int,
) -> bool:
    """Atomically redeems a discount code via registered hook without ever raising on payment flow."""
    with _lock:
        fn = _discount_redeemer_fn
    if fn is None:
        return False
    try:
        return bool(
            fn(
                code,
                phone,
                order_type,
                order_id,
                int(original_toman),
                int(discount_toman),
                int(final_toman),
            )
        )
    except Exception as exc:
        logger.warning("Discount redeemer hook failed for order=%s code=%s: %s", order_id, code, exc)
        return False


def clear_hooks() -> None:
    """Clears all registered hooks (intended for isolated unit tests)."""
    global _notifier_fn, _discount_validator_fn, _discount_redeemer_fn
    with _lock:
        _notifier_fn = None
        _discount_validator_fn = None
        _discount_redeemer_fn = None
