"""Cloud background scheduler for automated Birthday & Tuition Reminder SMS."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
import re
from typing import Any, Awaitable, Callable, Optional

try:
    from .jalali_helpers import (
        days_until_expire,
        format_shamsi,
        gregorian_to_shamsi,
        is_membership_active,
        is_valid_shamsi,
        normalize_digits,
        tehran_now,
        to_persian_digits,
    )
    from .telegram_client import inline_button, inline_keyboard
except ImportError:
    from jalali_helpers import (
        days_until_expire,
        format_shamsi,
        gregorian_to_shamsi,
        is_membership_active,
        is_valid_shamsi,
        normalize_digits,
        tehran_now,
        to_persian_digits,
    )
    from telegram_client import inline_button, inline_keyboard

logger = logging.getLogger("nemov.auto_sms_scheduler")

DEFAULT_AUTO_SMS_INTERVAL_SECONDS = 900  # 15 minutes
BIRTHDAY_TEMPLATE_ID = 875172
TUITION_TEMPLATE_ID = 183344

DispatchSmsFn = Callable[..., Awaitable[dict[str, Any]]]


def _normalize_recipient_mobile(raw: Any) -> str:
    text = normalize_digits(raw or "")
    if not text or text == "-":
        return ""
    digits = re.sub(r"\D", "", text)
    if digits.startswith("0098") and len(digits) == 14:
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    if len(digits) == 11 and digits.startswith("09"):
        return digits
    return ""


def _current_remaining(db: Any, trainer_phone: str) -> int:
    try:
        acc = db.get_sms_account(trainer_phone) or {}
        return max(0, int(acc.get("remaining") or 0))
    except Exception:
        return 0


def _member_full_name(member: dict[str, Any]) -> str:
    first = str(member.get("first_name") or "").strip()
    last = str(member.get("last_name") or "").strip()
    if last == "-":
        last = ""
    full = f"{first} {last}".strip()
    return full or "ورزشکار"


def _can_send_telegram(bot_service: Any) -> bool:
    if bot_service is None:
        return False
    client = getattr(bot_service, "client", None)
    if client is None:
        return False
    is_cfg = getattr(client, "is_configured", None)
    if callable(is_cfg):
        return bool(is_cfg())
    return True


async def _send_daily_summary_telegram(
    db: Any,
    bot_service: Any,
    trainer_phone: str,
    today_shamsi: str,
    *,
    birthday_sent: int,
    tuition_sent: int,
    failed_low_credit: int,
    remaining: int,
    force_now: bool,
    retry_failed: bool,
) -> None:
    sent_total = birthday_sent + tuition_sent
    if not _can_send_telegram(bot_service) or (sent_total <= 0 and failed_low_credit <= 0):
        return

    rep_kind = "fail" if failed_low_credit > 0 else "ok"
    report_key = f"rep:{trainer_phone}:{today_shamsi}:{rep_kind}"
    if not force_now and not retry_failed and db.has_daily_report_sent(report_key):
        return

    links = db.get_telegram_links_by_phone(trainer_phone)
    if not links:
        return

    fa_bday = to_persian_digits(birthday_sent)
    fa_tuition = to_persian_digits(tuition_sent)
    fa_failed = to_persian_digits(failed_low_credit)
    fa_rem = to_persian_digits(remaining)
    fa_today = to_persian_digits(today_shamsi)

    markup = None
    if failed_low_credit > 0:
        lines = [
            f"⚠️ <b>گزارش پیامک خودکار ({fa_today})</b>",
            "",
            f"تعداد <b>{fa_failed}</b> پیامک خودکار به دلیل کمبود اعتبار ارسال نشد.",
        ]
        if sent_total > 0:
            lines.append(f"• ارسال موفق: تولد {fa_bday} | یادآوری شهریه {fa_tuition}")
        lines.append(f"• موجودی فعلی پیامک: <b>{fa_rem}</b> عدد")
        lines.append("")
        lines.append("پس از شارژ حساب، می‌توانید موارد جاافتاده امروز را دوباره ارسال کنید:")
        markup = inline_keyboard([
            [inline_button("💬 شارژ سریع پیامک", callback_data="c:sms_menu", style="success")],
            [inline_button("🔄 ارسال مجدد موارد جاافتاده امروز", callback_data="c:sms_retry_today", style="primary")],
        ])
    else:
        lines = [
            f"✅ <b>گزارش ارسال پیامک خودکار ({fa_today})</b>",
            "",
            f"• تبریک تولد: <b>{fa_bday}</b> پیامک",
            f"• یادآوری شهریه: <b>{fa_tuition}</b> پیامک",
            f"• موجودی باقی‌مانده: <b>{fa_rem}</b> پیامک",
        ]

    text = "\n".join(lines)
    any_ok = False
    for lk in links:
        chat_id = lk.get("chat_id")
        if chat_id is None:
            continue
        try:
            res = await bot_service.client.send_message(int(chat_id), text, reply_markup=markup)
            if isinstance(res, dict) and res.get("ok"):
                any_ok = True
        except Exception as exc:
            logger.warning("Failed sending auto-SMS Telegram summary to %s: %s", chat_id, exc)

    if any_ok and not force_now and not retry_failed:
        db.mark_daily_report_sent(report_key)


async def run_auto_sms_check_for_trainer(
    db: Any,
    dispatch_sms_fn: DispatchSmsFn,
    trainer_phone: str,
    *,
    now_utc: Optional[datetime] = None,
    force_now: bool = False,
    retry_failed: bool = False,
    bot_service: Any = None,
) -> dict[str, Any]:
    """Evaluates and dispatches deduplicated birthday/tuition auto-SMS for a single coach."""
    clean_tp = db._normalize_phone_db(trainer_phone) if hasattr(db, "_normalize_phone_db") else normalize_digits(trainer_phone)
    if not clean_tp:
        return {
            "success": False,
            "birthday_sent": 0,
            "tuition_sent": 0,
            "failed_low_credit": 0,
            "failed_error": 0,
            "remaining": 0,
            "detail": "شماره موبایل مربی نامعتبر است.",
        }

    now_ir = tehran_now(now_utc)
    today_g = now_ir.date()
    today_shamsi = gregorian_to_shamsi(today_g)
    today_parts = today_shamsi.split("/")
    today_jy, today_jm, today_jd = int(today_parts[0]), int(today_parts[1]), int(today_parts[2])

    settings = db.get_coach_auto_sms_settings(clean_tp)
    birthday_enabled = bool(settings.get("birthday_enabled"))
    tuition_enabled = bool(settings.get("tuition_enabled"))
    last_remaining = _current_remaining(db, clean_tp)

    if not birthday_enabled and not tuition_enabled:
        return {
            "success": True,
            "skipped": True,
            "reason": "disabled",
            "birthday_sent": 0,
            "tuition_sent": 0,
            "failed_low_credit": 0,
            "failed_error": 0,
            "remaining": last_remaining,
        }

    send_hour = max(7, min(21, int(settings.get("send_hour_tehran") if settings.get("send_hour_tehran") is not None else 9)))
    if not force_now and not (send_hour <= now_ir.hour <= 21):
        return {
            "success": True,
            "skipped": True,
            "reason": "outside_window",
            "birthday_sent": 0,
            "tuition_sent": 0,
            "failed_low_credit": 0,
            "failed_error": 0,
            "remaining": last_remaining,
        }

    raw_days = settings.get("tuition_days_ahead")
    tuition_days_ahead = max(0, min(3, int(raw_days if raw_days is not None else 1)))

    sms_acc = db.get_sms_account(clean_tp) or {}
    trainer_name = (str(settings.get("trainer_name") or "").strip() or str(sms_acc.get("trainer_name") or "").strip() or "مربی")
    gym_name = (str(settings.get("gym_name") or "").strip() or str(sms_acc.get("gym_name") or "").strip() or "باشگاه نِمو")

    members = db.list_coach_members(clean_tp, include_deleted=False)
    birthday_sent = 0
    tuition_sent = 0
    failed_low_credit = 0
    failed_error = 0

    for member in members:
        status_val = str(member.get("status") or "").strip().lower()
        if status_val == "archived":
            continue

        recipient = _normalize_recipient_mobile(member.get("phone"))
        if not recipient:
            continue

        sync_uid = str(member.get("sync_uid") or "").strip()
        if not sync_uid:
            continue

        full_name = _member_full_name(member)
        exp_raw = str(member.get("membership_expire_shamsi") or "").strip()
        norm_exp = format_shamsi(exp_raw) if is_valid_shamsi(exp_raw) else ""

        # 1) Birthday SMS (only active non-archived members)
        if birthday_enabled and norm_exp and is_membership_active(norm_exp, today_g):
            bday_raw = str(member.get("birth_date_shamsi") or "").strip()
            if is_valid_shamsi(bday_raw):
                b_parts = format_shamsi(bday_raw).split("/")
                bm, bd = int(b_parts[1]), int(b_parts[2])
                if (bm, bd) == (today_jm, today_jd):
                    dedup_key = f"bday:{clean_tp}:{sync_uid}:{today_jy:04d}"
                    meta = {
                        "trainer_phone": clean_tp,
                        "sync_uid": sync_uid,
                        "member_name": full_name,
                        "recipient_phone": recipient,
                        "msg_type": "birthday",
                        "target_date_shamsi": today_shamsi,
                    }
                    if db.try_claim_auto_sms_dispatch(dedup_key, meta, retry_failed=retry_failed):
                        try:
                            res = await dispatch_sms_fn(
                                clean_tp,
                                recipient,
                                template_id=BIRTHDAY_TEMPLATE_ID,
                                parameters=[
                                    {"name": "NAME", "value": full_name},
                                    {"name": "GYM", "value": gym_name},
                                ],
                                trainer_name=trainer_name,
                                member_name=full_name,
                                msg_type="birthday",
                            )
                        except Exception as exc:
                            logger.warning("Birthday auto-SMS dispatch error (%s): %s", dedup_key, exc)
                            db.update_auto_sms_dispatch_status(dedup_key, "failed_error", str(exc))
                            failed_error += 1
                        else:
                            if isinstance(res, dict) and res.get("remaining") is not None:
                                last_remaining = int(res.get("remaining") or 0)
                            detail = str((res or {}).get("detail") or "")
                            if isinstance(res, dict) and res.get("success"):
                                db.update_auto_sms_dispatch_status(dedup_key, "sent", detail)
                                birthday_sent += 1
                            elif isinstance(res, dict) and res.get("low_credit"):
                                db.update_auto_sms_dispatch_status(dedup_key, "failed_low_credit", detail)
                                failed_low_credit += 1
                            else:
                                db.update_auto_sms_dispatch_status(dedup_key, "failed_error", detail)
                                failed_error += 1

        # 2) Tuition reminder SMS (strictly on configured N days ahead OR on expiry day)
        if tuition_enabled and norm_exp:
            days_left = days_until_expire(norm_exp, today_g)
            if 0 <= days_left <= tuition_days_ahead and (days_left == tuition_days_ahead or days_left == 0):
                dedup_key = f"tuition:{clean_tp}:{sync_uid}:{norm_exp}"
                meta = {
                    "trainer_phone": clean_tp,
                    "sync_uid": sync_uid,
                    "member_name": full_name,
                    "recipient_phone": recipient,
                    "msg_type": "tuition",
                    "target_date_shamsi": today_shamsi,
                }
                if db.try_claim_auto_sms_dispatch(dedup_key, meta, retry_failed=retry_failed):
                    try:
                        res = await dispatch_sms_fn(
                            clean_tp,
                            recipient,
                            template_id=TUITION_TEMPLATE_ID,
                            parameters=[
                                {"name": "NAME", "value": full_name},
                                {"name": "DATE", "value": norm_exp},
                                {"name": "GYM", "value": gym_name},
                            ],
                            trainer_name=trainer_name,
                            member_name=full_name,
                            msg_type="tuition",
                        )
                    except Exception as exc:
                        logger.warning("Tuition auto-SMS dispatch error (%s): %s", dedup_key, exc)
                        db.update_auto_sms_dispatch_status(dedup_key, "failed_error", str(exc))
                        failed_error += 1
                    else:
                        if isinstance(res, dict) and res.get("remaining") is not None:
                            last_remaining = int(res.get("remaining") or 0)
                        detail = str((res or {}).get("detail") or "")
                        if isinstance(res, dict) and res.get("success"):
                            db.update_auto_sms_dispatch_status(dedup_key, "sent", detail)
                            tuition_sent += 1
                        elif isinstance(res, dict) and res.get("low_credit"):
                            db.update_auto_sms_dispatch_status(dedup_key, "failed_low_credit", detail)
                            failed_low_credit += 1
                        else:
                            db.update_auto_sms_dispatch_status(dedup_key, "failed_error", detail)
                            failed_error += 1

    await _send_daily_summary_telegram(
        db,
        bot_service,
        clean_tp,
        today_shamsi,
        birthday_sent=birthday_sent,
        tuition_sent=tuition_sent,
        failed_low_credit=failed_low_credit,
        remaining=last_remaining,
        force_now=force_now,
        retry_failed=retry_failed,
    )

    return {
        "success": True,
        "birthday_sent": birthday_sent,
        "tuition_sent": tuition_sent,
        "failed_low_credit": failed_low_credit,
        "failed_error": failed_error,
        "remaining": last_remaining,
    }


async def run_auto_sms_check_once(
    db: Any,
    dispatch_sms_fn: DispatchSmsFn,
    bot_service: Any = None,
    now_utc: Optional[datetime] = None,
) -> dict[str, Any]:
    """Runs one automated SMS pass across all coaches with birthday or tuition enabled."""
    coaches = db.list_coaches_with_auto_sms_enabled()
    totals = {
        "checked_coaches": len(coaches),
        "birthday_sent": 0,
        "tuition_sent": 0,
        "failed_low_credit": 0,
        "failed_error": 0,
        "results": [],
    }
    for coach in coaches:
        phone = str(coach.get("trainer_phone") or "").strip()
        if not phone:
            continue
        try:
            res = await run_auto_sms_check_for_trainer(
                db,
                dispatch_sms_fn,
                phone,
                now_utc=now_utc,
                force_now=False,
                retry_failed=False,
                bot_service=bot_service,
            )
            totals["birthday_sent"] += int(res.get("birthday_sent") or 0)
            totals["tuition_sent"] += int(res.get("tuition_sent") or 0)
            totals["failed_low_credit"] += int(res.get("failed_low_credit") or 0)
            totals["failed_error"] += int(res.get("failed_error") or 0)
            totals["results"].append({"trainer_phone": phone, **res})
        except Exception as exc:
            logger.warning("Auto-SMS check failed for %s: %s", phone, exc)
            totals["failed_error"] += 1
            totals["results"].append({"trainer_phone": phone, "success": False, "detail": str(exc)})
    return totals


async def auto_sms_loop(
    db: Any,
    dispatch_sms_fn: DispatchSmsFn,
    bot_service: Any = None,
    interval_seconds: int = DEFAULT_AUTO_SMS_INTERVAL_SECONDS,
) -> None:
    """Periodic background loop checking auto-SMS schedules every `interval_seconds`."""
    safe_interval = max(60, int(interval_seconds or DEFAULT_AUTO_SMS_INTERVAL_SECONDS))
    while True:
        try:
            await asyncio.sleep(safe_interval)
            await run_auto_sms_check_once(db, dispatch_sms_fn, bot_service=bot_service)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Cloud auto-SMS loop error: %s", exc)
