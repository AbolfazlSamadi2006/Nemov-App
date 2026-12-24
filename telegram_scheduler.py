"""Background auto-reminder scheduler for Nemov Telegram bot."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Optional

try:
    from .telegram_client import inline_button, inline_keyboard
except ImportError:
    from telegram_client import inline_button, inline_keyboard

logger = logging.getLogger("nemov.telegram_scheduler")

DEFAULT_INTERVAL_SECONDS = 6 * 3600
EXPIRY_ALERT_DAYS = (3, 1)
LOW_SMS_THRESHOLD = 10


async def run_reminder_check_once(
    bot_service: Any,
    now: Optional[datetime] = None,
) -> dict[str, int]:
    """Runs one deduplicated pass checking expiring subscriptions (3d/1d) and low SMS (<10)."""
    ts_now = now or datetime.now(timezone.utc)
    if ts_now.tzinfo is None:
        ts_now = ts_now.replace(tzinfo=timezone.utc)
    today_key = ts_now.strftime("%Y-%m-%d")

    links = bot_service.db.list_telegram_links(linked_only=True)
    by_phone: dict[str, list[int]] = {}
    for lk in links:
        phone = str(lk.get("phone") or "").strip()
        if not phone:
            continue
        by_phone.setdefault(phone, []).append(int(lk["chat_id"]))

    expiry_sent = 0
    low_sms_sent = 0

    for phone, chat_ids in by_phone.items():
        # 1) Subscription expiry reminders (3 days or 1 day left)
        sub = bot_service._get_coach_subscription_info(phone)
        if not sub.get("is_read_only") and not sub.get("is_blocked"):
            days_rem = int(sub.get("days_remaining") or 0)
            if days_rem in EXPIRY_ALERT_DAYS:
                exp_date = str(sub.get("expires_at") or today_key)[:10]
                rkey = f"exp:{phone}:{exp_date}:{days_rem}"
                if not bot_service.db.has_reminder_been_sent(rkey):
                    day_txt = "۱ روز" if days_rem == 1 else "۳ روز"
                    plan_fa = sub.get("plan_title_fa") or "نِمو"
                    msg = (
                        f"⏳ <b>یادآوری تمدید اشتراک نِمو</b>\n\n"
                        f"تنها <b>{day_txt}</b> تا پایان اشتراک <b>{plan_fa}</b> شما باقی مانده است.\n"
                        "برای جلوگیری از قفل شدن امکانات، همین حالا تمدید کنید:"
                    )
                    markup = inline_keyboard([
                        [inline_button("💎 تمدید سریع", callback_data="c:buy_lic", style="success")]
                    ])
                    any_ok = False
                    for cid in chat_ids:
                        res = await bot_service.client.send_message(cid, msg, reply_markup=markup)
                        if isinstance(res, dict) and res.get("ok"):
                            any_ok = True
                    if any_ok:
                        bot_service.db.mark_reminder_sent(rkey, phone, f"expiry_{days_rem}d")
                        expiry_sent += 1

        # 2) Low SMS balance alert (< 10)
        sms_acc = bot_service.db.get_sms_account(phone)
        if sms_acc is not None:
            rem = int(sms_acc.get("remaining") or 0)
            if rem < LOW_SMS_THRESHOLD:
                rkey = f"sms_low:{phone}:{today_key}"
                if not bot_service.db.has_reminder_been_sent(rkey):
                    msg = (
                        f"⚠️ <b>هشدار کاهش موجودی پیامک</b>\n\n"
                        f"موجودی پنل پیامک شما به <b>{rem} پیامک</b> رسیده است.\n"
                        "برای تداوم ارسال پیامک‌های یادآوری و تولد، بسته پیامکی جدید تهیه کنید:"
                    )
                    markup = inline_keyboard([
                        [inline_button("💬 شارژ فوری پیامک", callback_data="c:sms_menu", style="success")]
                    ])
                    any_ok = False
                    for cid in chat_ids:
                        res = await bot_service.client.send_message(cid, msg, reply_markup=markup)
                        if isinstance(res, dict) and res.get("ok"):
                            any_ok = True
                    if any_ok:
                        bot_service.db.mark_reminder_sent(rkey, phone, "sms_low")
                        low_sms_sent += 1

    return {
        "checked_phones": len(by_phone),
        "expiry_sent": expiry_sent,
        "low_sms_sent": low_sms_sent,
    }


async def reminder_loop(
    bot_service: Any,
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
) -> None:
    """Periodic background loop running `run_reminder_check_once` every `interval_seconds`."""
    while True:
        try:
            await asyncio.sleep(max(60, int(interval_seconds)))
            if bot_service.client.is_configured():
                await run_reminder_check_once(bot_service)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Telegram reminder loop error: %s", exc)
