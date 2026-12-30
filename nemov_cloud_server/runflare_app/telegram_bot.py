"""Dual-purpose Nemov Telegram bot: Coach panel & Admin panel."""

from __future__ import annotations

import asyncio
import csv
from datetime import datetime, timedelta, timezone
import html
import io
import logging
import os
from pathlib import Path
import re
import sys
from typing import Any, Callable, Optional
import uuid

from sqlalchemy import or_, select

try:
    from .auto_sms_scheduler import run_auto_sms_check_for_trainer
    from .db import to_shamsi
    from .jalali_helpers import (
        add_months_shamsi,
        days_until_expire,
        format_shamsi,
        get_today_shamsi,
        gregorian_to_shamsi,
        is_membership_active,
        is_valid_shamsi,
        shamsi_to_gregorian,
        tehran_now,
    )
    from .telegram_client import TelegramClient, inline_button, inline_keyboard
except ImportError:
    from auto_sms_scheduler import run_auto_sms_check_for_trainer
    from db import to_shamsi
    from jalali_helpers import (
        add_months_shamsi,
        days_until_expire,
        format_shamsi,
        get_today_shamsi,
        gregorian_to_shamsi,
        is_membership_active,
        is_valid_shamsi,
        shamsi_to_gregorian,
        tehran_now,
    )
    from telegram_client import TelegramClient, inline_button, inline_keyboard

logger = logging.getLogger("nemov.telegram_bot")

SMS_UNIT_PRICE_TOMAN = 300
SMS_MIN_COUNT = 50
SMS_MAX_COUNT = 1000
WALLET_MIN_TOPUP_TOMAN = 10_000
WALLET_MAX_TOPUP_TOMAN = 1_000_000
MAX_TELEGRAM_DOCUMENT_BYTES = 50 * 1024 * 1024
DESKTOP_LATEST_VERSION = "3.4.8"
BROADCAST_DELAY_SECONDS = 0.05
WELCOME_TEMPLATE_ID = 676700
HOLIDAY_TEMPLATE_ID = 146877
HOURS_TEMPLATE_ID = 385003

_MEMBERSHIP_TYPE_TITLES = {
    "8_sessions": "۸ جلسه در ماه",
    "12_sessions": "۱۲ جلسه در ماه",
    "16_sessions": "۱۶ جلسه در ماه",
    "20_sessions": "۲۰ جلسه در ماه",
    "daily_access": "همه‌روزه",
}
_GENDER_TITLES = {
    "male": "آقا",
    "female": "خانم",
}

_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_FA_DIGIT_TRANS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

_PLAN_TITLES = {
    "bronze": "برنزی",
    "silver": "نقره‌ای",
    "gold": "طلایی",
}
_PERIOD_TITLES = {
    "monthly": "ماهانه",
    "quarterly": "سه‌ماهه",
    "semiannual": "شش‌ماهه",
    "annual": "سالانه",
}


def normalize_digits(raw: Any) -> str:
    return str(raw if raw is not None else "").translate(_DIGIT_TRANS)


def to_fa_digits(raw: Any) -> str:
    return str(raw if raw is not None else "").translate(_FA_DIGIT_TRANS)


def fmt_toman(amount: int) -> str:
    return to_fa_digits(f"{int(amount or 0):,}")


def esc(raw: Any) -> str:
    return html.escape(str(raw if raw is not None else ""), quote=True)


def normalize_phone(raw: Any) -> str:
    digits = re.sub(r"\D", "", normalize_digits(raw))
    if digits.startswith("0098") and len(digits) == 14:
        digits = "0" + digits[4:]
    elif digits.startswith("98") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits
    if len(digits) == 11 and digits.startswith("09"):
        return digits
    return ""


def parse_strict_int(raw: Any) -> Optional[int]:
    if isinstance(raw, bool) or raw is None:
        return None
    s = normalize_digits(raw).strip().replace(",", "").replace("،", "")
    if not s or not re.fullmatch(r"[+-]?\d+", s):
        return None
    return int(s)


def parse_admin_ids(raw: Optional[str] = None) -> set[int]:
    text = raw if raw is not None else os.environ.get("ADMIN_TELEGRAM_IDS", "")
    ids: set[int] = set()
    for part in str(text or "").split(","):
        p = normalize_digits(part).strip()
        if p and re.fullmatch(r"-?\d+", p):
            ids.add(int(p))
    return ids


def is_admin_chat(chat_id: int) -> bool:
    return int(chat_id) in parse_admin_ids()


def make_progress_bar(days_remaining: int, total_days: int = 30, width: int = 8) -> str:
    total = max(1, int(total_days or 30))
    ratio = max(0.0, min(1.0, float(days_remaining or 0) / float(total)))
    filled = int(round(ratio * width))
    if days_remaining > 0 and filled == 0:
        filled = 1
    return "🟩" * filled + "⬜" * (width - filled)


def _ensure_license_package_on_path() -> None:
    here = Path(__file__).resolve().parent
    for cand in (here, here.parent.parent):
        if (cand / "nemov_license_server" / "app" / "service.py").exists():
            s = str(cand)
            if s not in sys.path:
                sys.path.insert(0, s)
            return


def _format_shamsi_from_iso(iso_val: Optional[str]) -> str:
    if not iso_val:
        return "-"
    try:
        dt = datetime.fromisoformat(str(iso_val).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return to_shamsi(dt)
    except Exception:
        return "-"


class TelegramBotService:
    """Handles Telegram webhook updates for both Coaches and Administrators."""

    def __init__(
        self,
        db: Any,
        s3: Any,
        client: Optional[TelegramClient] = None,
        license_context_provider: Optional[Callable[[], Any]] = None,
        zibal_client_factory: Optional[Callable[[], Any]] = None,
        main_site_url: Optional[str] = None,
    ) -> None:
        self.db = db
        self.s3 = s3
        self.client = client or TelegramClient()
        self._license_context_provider = license_context_provider
        self._zibal_client_factory = zibal_client_factory
        self._main_site_url = main_site_url
        self._cached_license_ctx: Any = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._sms_dispatcher: Optional[Callable[..., Any]] = None

    @property
    def main_site_url(self) -> str:
        raw = self._main_site_url or os.environ.get("MAIN_SITE_URL", "https://nemovapp.ir")
        return raw.strip().rstrip("/") or "https://nemovapp.ir"

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def set_sms_dispatcher(self, fn: Optional[Callable[..., Any]]) -> None:
        """Injects the async cloud SMS dispatcher (`dispatch_sms_core`)."""
        self._sms_dispatcher = fn

    def _get_zibal(self) -> Any:
        if self._zibal_client_factory is not None:
            return self._zibal_client_factory()
        _ensure_license_package_on_path()
        from nemov_license_server.app.zibal import ZibalClient

        merchant_id = os.environ.get("ZIBAL_MERCHANT_ID", "").strip() or "zibal"
        sandbox = os.environ.get("ZIBAL_SANDBOX", "true").strip().lower() in ("1", "true", "yes")
        return ZibalClient(merchant_id=merchant_id, sandbox=sandbox)

    def _get_license_ctx(self) -> dict[str, Any]:
        """Returns `{session_factory, settings, sms_sender, payment_gateway}` from license app or provider."""
        if self._license_context_provider is not None:
            ctx = self._license_context_provider()
            if isinstance(ctx, dict):
                return ctx
            st = getattr(ctx, "state", ctx)
            return {
                "session_factory": getattr(st, "session_factory", None),
                "settings": getattr(st, "settings", None),
                "sms_sender": getattr(st, "sms_sender", None),
                "payment_gateway": getattr(st, "payment_gateway", None),
            }
        if self._cached_license_ctx is None:
            _ensure_license_package_on_path()
            try:
                from .asgi_router import _build_default_license_app
            except ImportError:
                from asgi_router import _build_default_license_app
            lic_app = _build_default_license_app()
            self._cached_license_ctx = {
                "session_factory": lic_app.state.session_factory,
                "settings": lic_app.state.settings,
                "sms_sender": lic_app.state.sms_sender,
                "payment_gateway": lic_app.state.payment_gateway,
            }
        return self._cached_license_ctx

    def _get_link(self, chat_id: int) -> Optional[dict[str, Any]]:
        return self.db.get_telegram_link(int(chat_id))

    def _set_state(self, chat_id: int, state: dict[str, Any]) -> None:
        if not self._get_link(chat_id):
            self.db.upsert_telegram_link(chat_id=int(chat_id), phone="", role_mode="coach", state_dict=state)
        else:
            self.db.set_telegram_state(int(chat_id), state)

    def _clear_state(self, chat_id: int) -> None:
        self._set_state(chat_id, {})

    def _get_coach_subscription_info(self, phone: str) -> dict[str, Any]:
        info: dict[str, Any] = {
            "found": False,
            "account_id": None,
            "full_name": "مربی",
            "is_blocked": False,
            "plan_code": "none",
            "plan_title_fa": "بدون اشتراک",
            "period_code": "none",
            "days_remaining": 0,
            "state": "no_subscription",
            "is_read_only": True,
            "expires_at": None,
            "expires_at_shamsi": "-",
        }
        if not phone:
            return info
        try:
            _ensure_license_package_on_path()
            from nemov_license_server.app import service as lic_service
            from nemov_license_server.app.models import Account

            ctx = self._get_license_ctx()
            sf = ctx["session_factory"]
            settings = ctx["settings"]
            with sf() as sess:
                acc = sess.scalar(select(Account).where(Account.phone == phone))
                if acc is None:
                    return info
                sub = lic_service.compute_subscription_state(sess, acc, settings)
                info.update({
                    "found": True,
                    "account_id": acc.id,
                    "full_name": acc.full_name or "مربی",
                    "is_blocked": bool(acc.is_blocked),
                    "plan_code": sub.get("plan_code") or "none",
                    "plan_title_fa": sub.get("plan_title_fa") or "بدون اشتراک",
                    "period_code": sub.get("period_code") or "none",
                    "days_remaining": int(sub.get("days_remaining") or 0),
                    "state": sub.get("state") or "no_subscription",
                    "is_read_only": bool(sub.get("is_read_only")),
                    "expires_at": sub.get("expires_at"),
                    "expires_at_shamsi": _format_shamsi_from_iso(sub.get("expires_at")),
                })
        except Exception as exc:
            logger.warning("Failed to fetch subscription info for %s: %s", phone, exc)
        return info

    def _coach_menu_markup(self, chat_id: int) -> dict[str, Any]:
        rows = [
            [
                inline_button("📊 وضعیت اشتراک و پیامک", callback_data="c:status", style="primary"),
                inline_button("💎 خرید / تمدید لایسنس", callback_data="c:buy_lic", style="success"),
            ],
            [
                inline_button("👥 مدیریت شاگردان و پیامک خودکار", callback_data="c:club_hub", style="primary"),
            ],
            [
                inline_button("💬 شارژ بسته پیامکی", callback_data="c:sms_menu", style="success"),
                inline_button("💰 کیف پول من", callback_data="c:wallet", style="success"),
            ],
            [
                inline_button("🧾 تاریخچه خریدها", callback_data="c:history", style="primary"),
                inline_button("📥 دریافت آخرین بکاپ ابری", callback_data="c:backup"),
            ],
            [
                inline_button("⬇️ دانلود آخرین نسخه ویندوز", callback_data="c:download"),
                inline_button("🎧 پشتیبانی سریع", callback_data="c:support", style="primary"),
            ],
            [
                inline_button("🚪 خروج از حساب", callback_data="c:logout", style="danger"),
            ],
        ]
        if is_admin_chat(chat_id):
            rows.append([inline_button("🛡️ بازگشت به پنل مدیریت", callback_data="a:menu", style="primary")])
        return inline_keyboard(rows)

    def _admin_menu_markup(self) -> dict[str, Any]:
        return inline_keyboard([
            [
                inline_button("👥 لیست مربیان و اشتراک‌ها", callback_data="a:coaches", style="primary"),
                inline_button("💳 تراکنش‌های اخیر", callback_data="a:recent", style="primary"),
            ],
            [
                inline_button("📈 گزارش مالی و آماری", callback_data="a:stats", style="primary"),
                inline_button("🔎 جستجو و مدیریت مربی", callback_data="a:search", style="primary"),
            ],
            [
                inline_button("🏷️ مدیریت کدهای تخفیف", callback_data="a:disc", style="success"),
                inline_button("💰 تنظیم قیمت پلن‌ها", callback_data="a:prices", style="success"),
            ],
            [
                inline_button("📢 ارسال پیام همگانی", callback_data="a:bcast", style="primary"),
                inline_button("📤 خروجی اکسل / CSV", callback_data="a:export", style="success"),
            ],
            [
                inline_button("🧪 تست به‌عنوان مربی", callback_data="a:as_coach"),
            ],
        ])

    async def _send_coach_menu(self, chat_id: int, prefix: str = "") -> None:
        link = self._get_link(chat_id) or {}
        name = esc(link.get("full_name") or "مربی گرامی")
        phone = esc(link.get("phone") or "")
        text = (
            f"{prefix}"
            f"👋 سلام <b>{name}</b>!\n"
            f"حساب متصل: <code>{phone}</code>\n\n"
            "از منوی زیر گزینه مورد نظر را انتخاب کنید:"
        )
        await self.client.send_message(chat_id, text, reply_markup=self._coach_menu_markup(chat_id))

    async def _send_admin_menu(self, chat_id: int, prefix: str = "") -> None:
        text = (
            f"{prefix}"
            "🛡️ <b>پنل مدیریت نِمو</b>\n\n"
            "گزارش‌های لحظه‌ای، مدیریت مربیان، کدهای تخفیف و ارسال همگانی در دسترس است:"
        )
        await self.client.send_message(chat_id, text, reply_markup=self._admin_menu_markup())

    async def _prompt_otp_login(self, chat_id: int, prefix: str = "") -> None:
        self._set_state(chat_id, {"step": "await_phone"})
        rows = []
        if is_admin_chat(chat_id):
            rows.append([inline_button("🛡️ بازگشت به پنل مدیریت", callback_data="a:menu", style="primary")])
        markup = inline_keyboard(rows) if rows else None
        await self.client.send_message(
            chat_id,
            f"{prefix}"
            "🔐 <b>ورود به حساب مربیگری نِمو</b>\n\n"
            "لطفاً <b>شماره موبایل</b> ثبت‌شده در نِمو را ارسال کنید (مثال: <code>09123456789</code>):",
            reply_markup=markup,
        )

    async def handle_update(self, update: dict[str, Any]) -> dict[str, Any]:
        """Main webhook entrypoint handling Telegram `message` and `callback_query` updates."""
        if not isinstance(update, dict):
            return {"ok": True, "ignored": True}
        if "callback_query" in update:
            return await self._handle_callback(update["callback_query"])
        if "message" in update:
            return await self._handle_message(update["message"])
        return {"ok": True, "ignored": True}

    async def _handle_message(self, msg: dict[str, Any]) -> dict[str, Any]:
        chat = msg.get("chat") or {}
        chat_id = int(chat.get("id") or 0)
        if not chat_id:
            return {"ok": True, "ignored": True}

        from_user = msg.get("from") or {}
        username = str(from_user.get("username") or "")
        text = str(msg.get("text") or "").strip()
        caption = str(msg.get("caption") or "").strip()
        photos = msg.get("photo") or []
        photo_file_id = str(photos[-1]["file_id"]) if photos and isinstance(photos[-1], dict) else ""

        link = self._get_link(chat_id)
        if link is None:
            self.db.upsert_telegram_link(
                chat_id=chat_id,
                phone="",
                telegram_username=username,
                full_name=str(from_user.get("first_name") or ""),
                role_mode="admin" if is_admin_chat(chat_id) else "coach",
                state_dict={},
            )
            link = self._get_link(chat_id) or {}
        state = link.get("state") or {}

        # Admin 2-way ticket reply routing
        reply_to = msg.get("reply_to_message")
        if isinstance(reply_to, dict) and is_admin_chat(chat_id) and not text.startswith("/"):
            replied_msg_id = int(reply_to.get("message_id") or 0)
            if replied_msg_id:
                ticket = self.db.find_support_ticket_by_admin_msg(chat_id, replied_msg_id)
                if ticket:
                    coach_chat_id = int(ticket["coach_chat_id"])
                    if photo_file_id:
                        await self.client.send_photo(
                            coach_chat_id,
                            photo_file_id,
                            caption=f"📩 <b>پاسخ پشتیبانی نِمو:</b>\n{esc(caption)}",
                        )
                    else:
                        await self.client.send_message(
                            coach_chat_id,
                            f"📩 <b>پاسخ پشتیبانی نِمو:</b>\n{esc(text)}",
                        )
                    await self.client.send_message(chat_id, "✅ پاسخ شما برای مربی ارسال شد.")
                    return {"ok": True, "action": "ticket_reply_sent"}

        # Commands
        if text.startswith("/admin"):
            if not is_admin_chat(chat_id):
                await self.client.send_message(chat_id, "⛔ شما دسترسی به پنل مدیریت ندارید.")
                return {"ok": True, "denied": True}
            self.db.set_telegram_role_mode(chat_id, "admin")
            self._clear_state(chat_id)
            await self._send_admin_menu(chat_id)
            return {"ok": True, "action": "admin_menu"}

        if text.startswith("/logout"):
            self._clear_state(chat_id)
            self.db.upsert_telegram_link(
                chat_id=chat_id,
                phone="",
                telegram_username=username,
                full_name=link.get("full_name") or "",
                role_mode="admin" if is_admin_chat(chat_id) else "coach",
                state_dict={},
            )
            await self._prompt_otp_login(chat_id, prefix="🚪 از حساب کاربری خارج شدید.\n\n")
            return {"ok": True, "action": "logout"}

        if text.startswith("/start ") and text.split(" ", 1)[1].strip().startswith("link_"):
            payload = text.split(" ", 1)[1].strip()
            token = payload[len("link_"):].strip()
            rec = self.db.consume_telegram_link_token(token) if token else None
            if rec and rec.get("phone"):
                linked_phone = str(rec["phone"])
                coach_name = str(rec.get("trainer_name") or "").strip()
                if not coach_name:
                    sub_info = self._get_coach_subscription_info(linked_phone)
                    coach_name = str(sub_info.get("full_name") or "").strip()
                if not coach_name:
                    sms_acc = self.db.get_sms_account(linked_phone) or {}
                    coach_name = str(sms_acc.get("trainer_name") or "").strip()
                if not coach_name:
                    coach_name = str(from_user.get("first_name") or "مربی").strip() or "مربی"
                role_mode = "admin_as_coach" if is_admin_chat(chat_id) else "coach"
                self.db.upsert_telegram_link(
                    chat_id=chat_id,
                    phone=linked_phone,
                    telegram_username=username,
                    full_name=coach_name,
                    role_mode=role_mode,
                    state_dict={},
                    linked_at=datetime.now(timezone.utc).isoformat(),
                )
                await self._send_coach_menu(
                    chat_id,
                    prefix="✅ حساب مربی شما با موفقیت و بدون نیاز به کد تایید پیامکی متصل شد!\n\n",
                )
                return {"ok": True, "action": "deep_link_connected", "phone": linked_phone}
            await self._prompt_otp_login(
                chat_id,
                prefix="⚠️ لینک اتصال منقضی یا قبلاً استفاده شده است. می‌توانید کد QR جدید بگیرید یا شماره موبایل خود را ارسال کنید.\n\n",
            )
            return {"ok": True, "action": "deep_link_expired"}

        if text.startswith("/start") or text.startswith("/menu"):
            self._clear_state(chat_id)
            if is_admin_chat(chat_id) and link.get("role_mode") != "admin_as_coach":
                self.db.set_telegram_role_mode(chat_id, "admin")
                await self._send_admin_menu(chat_id)
                return {"ok": True, "action": "admin_menu"}
            if link.get("phone"):
                await self._send_coach_menu(chat_id)
                return {"ok": True, "action": "coach_menu"}
            await self._prompt_otp_login(chat_id)
            return {"ok": True, "action": "prompt_login"}

        # Stateful steps
        step = str(state.get("step") or "")
        if step == "await_phone":
            return await self._step_receive_phone(chat_id, text, username)
        if step == "await_otp":
            return await self._step_receive_otp(chat_id, text, state, username)
        if step == "coach_await_sms_count":
            return await self._step_coach_custom_sms(chat_id, text)
        if step == "coach_await_wallet_amount":
            return await self._step_coach_wallet_custom_amount(chat_id, link, text)
        if step == "coach_await_sms_disc":
            return await self._step_coach_sms_discount(chat_id, link, state, text)
        if step == "coach_await_lic_disc":
            return await self._step_coach_lic_discount(chat_id, link, state, text)
        if step == "coach_await_support":
            return await self._step_coach_support_msg(chat_id, link, text, caption, photo_file_id)
        if step in (
            "m_add_name",
            "m_add_phone",
            "m_add_start_custom",
            "m_add_exp_custom",
            "m_add_edit_start",
            "m_add_edit_exp",
            "m_add_fee",
            "m_add_bday",
        ):
            if not link.get("phone"):
                self._clear_state(chat_id)
                await self._prompt_otp_login(chat_id, prefix="ابتدا وارد حساب کاربری خود شوید:\n\n")
                return {"ok": True, "action": "require_login"}
            return await self._handle_member_add_text(chat_id, link, state, step, text)
        if step in (
            "m_search_q",
            "m_ren_amount",
            "m_edit_val",
            "bc_hol_date_custom",
            "bc_hol_reason",
            "bc_hrs_days",
            "bc_hrs_women",
            "bc_hrs_men",
            "bc_hrs_note",
        ):
            if not link.get("phone"):
                self._clear_state(chat_id)
                await self._prompt_otp_login(chat_id, prefix="ابتدا وارد حساب کاربری خود شوید:\n\n")
                return {"ok": True, "action": "require_login"}
            return await self._handle_phase2_club_text(chat_id, link, state, step, text)

        # Admin-only stateful steps
        if is_admin_chat(chat_id):
            if step == "admin_await_search":
                return await self._step_admin_search(chat_id, text)
            if step == "admin_await_sms_adj":
                return await self._step_admin_sms_adjust(chat_id, state, text)
            if step == "admin_await_wallet_adj":
                return await self._step_admin_wallet_adjust(chat_id, state, text)
            if step == "admin_await_dm":
                return await self._step_admin_send_dm(chat_id, state, text, caption, photo_file_id)
            if step == "disc_code":
                return await self._step_disc_code(chat_id, text)
            if step == "disc_percent":
                return await self._step_disc_percent(chat_id, state, text)
            if step == "disc_max_uses":
                return await self._step_disc_max_uses(chat_id, state, text)
            if step == "disc_expiry_days":
                return await self._step_disc_expiry_days(chat_id, state, text)
            if step == "bcast_message":
                return await self._step_bcast_preview(chat_id, state, text)
            if step == "a_price_amount":
                return await self._step_admin_price_amount(chat_id, state, text)

        # Default fallback
        if is_admin_chat(chat_id) and link.get("role_mode") != "admin_as_coach":
            await self._send_admin_menu(chat_id)
        elif link.get("phone"):
            await self._send_coach_menu(chat_id)
        else:
            await self._prompt_otp_login(chat_id)
        return {"ok": True, "action": "fallback_menu"}

    async def _step_receive_phone(self, chat_id: int, raw: str, username: str) -> dict[str, Any]:
        phone = normalize_phone(raw)
        if not phone:
            await self.client.send_message(
                chat_id,
                "❌ شماره موبایل معتبر نیست. لطفاً به‌صورت <code>09123456789</code> ارسال کنید:",
            )
            return {"ok": True, "action": "invalid_phone"}

        _ensure_license_package_on_path()
        from nemov_license_server.app import service as lic_service

        try:
            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                lic_service.request_otp(
                    sess,
                    phone_raw=phone,
                    purpose="login",
                    client_ip=f"tg:{chat_id}",
                    settings=ctx["settings"],
                    sms_sender=ctx.get("sms_sender"),
                )
        except lic_service.ServiceError as exc:
            await self.client.send_message(chat_id, f"❌ {esc(exc.detail)}")
            return {"ok": True, "action": "otp_error", "code": exc.code}
        except Exception as exc:
            logger.warning("OTP request error: %s", exc)
            await self.client.send_message(chat_id, "❌ ارسال کد تایید با خطا مواجه شد. لطفاً دوباره تلاش کنید.")
            return {"ok": True, "action": "otp_exception"}

        self._set_state(chat_id, {"step": "await_otp", "phone": phone})
        await self.client.send_message(
            chat_id,
            f"📩 کد تایید ۵ رقمی به شماره <code>{esc(phone)}</code> پیامک شد.\nلطفاً کد ۵ رقمی را وارد کنید:",
        )
        return {"ok": True, "action": "otp_sent", "phone": phone}

    async def _step_receive_otp(
        self, chat_id: int, raw: str, state: dict[str, Any], username: str
    ) -> dict[str, Any]:
        phone = str(state.get("phone") or "")
        code = normalize_digits(raw).strip()
        if not re.fullmatch(r"\d{5}", code):
            await self.client.send_message(chat_id, "❌ کد تایید باید دقیقاً ۵ رقم باشد:")
            return {"ok": True, "action": "invalid_otp_format"}

        _ensure_license_package_on_path()
        from nemov_license_server.app import service as lic_service

        try:
            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                res = lic_service.verify_otp_and_authenticate(
                    sess,
                    phone_raw=phone,
                    code_raw=code,
                    settings=ctx["settings"],
                )
        except lic_service.ServiceError as exc:
            await self.client.send_message(chat_id, f"❌ {esc(exc.detail)}")
            return {"ok": True, "action": "otp_verify_failed", "code": exc.code}

        account = res.get("account") or {}
        full_name = str(account.get("full_name") or "مربی").strip() or "مربی"
        link = self._get_link(chat_id) or {}
        role_mode = "admin_as_coach" if is_admin_chat(chat_id) and link.get("role_mode") == "admin_as_coach" else (
            "admin" if is_admin_chat(chat_id) else "coach"
        )
        self.db.upsert_telegram_link(
            chat_id=chat_id,
            phone=phone,
            telegram_username=username,
            full_name=full_name,
            role_mode=role_mode,
            state_dict={},
            linked_at=datetime.now(timezone.utc).isoformat(),
        )
        await self._send_coach_menu(chat_id, prefix="✅ <b>ورود با موفقیت انجام شد!</b>\n\n")
        return {"ok": True, "action": "linked", "phone": phone}

    async def _handle_callback(self, cb: dict[str, Any]) -> dict[str, Any]:
        cb_id = str(cb.get("id") or "")
        data = str(cb.get("data") or "")
        msg = cb.get("message") or {}
        chat = msg.get("chat") or {}
        chat_id = int(chat.get("id") or 0)
        if cb_id:
            await self.client.answer_callback_query(cb_id)
        if not chat_id:
            return {"ok": True, "ignored": True}

        link = self._get_link(chat_id) or {}

        # Admin callbacks strictly gated
        if data.startswith("a:"):
            if not is_admin_chat(chat_id):
                await self.client.send_message(chat_id, "⛔ دسترسی غیرمجاز! این بخش مخصوص مدیر سیستم است.")
                return {"ok": True, "denied": True}
            return await self._handle_admin_callback(chat_id, data, link)

        # Coach callbacks
        if data == "c:logout":
            self._clear_state(chat_id)
            self.db.upsert_telegram_link(
                chat_id=chat_id,
                phone="",
                telegram_username=link.get("telegram_username") or "",
                full_name=link.get("full_name") or "",
                role_mode="admin" if is_admin_chat(chat_id) else "coach",
                state_dict={},
            )
            await self._prompt_otp_login(chat_id, prefix="🚪 از حساب خارج شدید.\n\n")
            return {"ok": True, "action": "logout"}

        if data == "c:download":
            await self.client.send_message(
                chat_id,
                f"⬇️ <b>دانلود آخرین نسخه ویندوز نِمو</b>\n\n"
                f"نسخه فعلی: <b>{DESKTOP_LATEST_VERSION}</b>\n"
                "لینک دانلود مستقیم:",
                reply_markup=inline_keyboard([
                    [inline_button("📥 دانلود مستقیم نصاب ویندوز", url=f"{self.main_site_url}/download/latest", style="success")],
                    [inline_button("🔙 بازگشت به منو", callback_data="c:menu")],
                ]),
            )
            return {"ok": True, "action": "download"}

        if data == "c:menu":
            self._clear_state(chat_id)
            if link.get("phone"):
                await self._send_coach_menu(chat_id)
            else:
                await self._prompt_otp_login(chat_id)
            return {"ok": True, "action": "coach_menu"}

        # Remaining coach callbacks require linked phone
        phone = str(link.get("phone") or "")
        if not phone:
            await self._prompt_otp_login(chat_id, prefix="ابتدا وارد حساب کاربری خود شوید:\n\n")
            return {"ok": True, "action": "require_login"}

        if data == "c:status":
            return await self._coach_status(chat_id, phone)
        if data == "c:wallet":
            return await self._coach_wallet(chat_id, phone)
        if data == "c:wtopup":
            return await self._coach_wallet_topup_menu(chat_id)
        if data == "c:wtopup_custom":
            self._set_state(chat_id, {"step": "coach_await_wallet_amount"})
            await self.client.send_message(
                chat_id,
                "✏️ مبلغ شارژ کیف پول را بین <b>۱۰,۰۰۰</b> تا <b>۱,۰۰۰,۰۰۰</b> تومان وارد کنید:",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:wtopup")]]),
            )
            return {"ok": True, "action": "wallet_custom_prompt"}
        if data.startswith("c:wpay:"):
            amt = parse_strict_int(data.split(":", 2)[2])
            if amt and WALLET_MIN_TOPUP_TOMAN <= amt <= WALLET_MAX_TOPUP_TOMAN:
                return await self._coach_create_wallet_topup(chat_id, link, amt)
        if data == "c:whist":
            return await self._coach_wallet_history(chat_id, phone)
        if data == "c:buy_lic":
            return await self._coach_buy_license_menu(chat_id)
        if data.startswith("c:lp:"):
            plan_code = data.split(":", 2)[2]
            return await self._coach_license_period_menu(chat_id, plan_code)
        if data.startswith("c:ld:"):
            _, _, plan_code, period_code = data.split(":", 3)
            return await self._coach_license_discount_prompt(chat_id, plan_code, period_code)
        if data.startswith("c:ld_pay:"):
            _, _, plan_code, period_code = data.split(":", 3)
            return await self._coach_create_license_checkout(chat_id, phone, plan_code, period_code, discount_code="")
        if data == "c:sms_menu":
            return await self._coach_sms_menu(chat_id)
        if data == "c:sp_custom":
            self._set_state(chat_id, {"step": "coach_await_sms_count"})
            await self.client.send_message(
                chat_id,
                f"✏️ لطفاً تعداد پیامک دلخواه را بین <b>{to_fa_digits(SMS_MIN_COUNT)}</b> تا "
                f"<b>{to_fa_digits(SMS_MAX_COUNT)}</b> عدد وارد کنید (هر پیامک {fmt_toman(SMS_UNIT_PRICE_TOMAN)} تومان):",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:sms_menu")]]),
            )
            return {"ok": True, "action": "sms_custom_prompt"}
        if data.startswith("c:sp:"):
            count = parse_strict_int(data.split(":", 2)[2])
            if count and SMS_MIN_COUNT <= count <= SMS_MAX_COUNT:
                return await self._coach_sms_discount_prompt(chat_id, count)
        if data.startswith("c:sp_pay:"):
            parts = data.split(":", 3)
            count = parse_strict_int(parts[2]) if len(parts) > 2 else None
            disc = parts[3] if len(parts) > 3 else ""
            if count and SMS_MIN_COUNT <= count <= SMS_MAX_COUNT:
                return await self._coach_create_sms_payment(chat_id, link, count, discount_code=disc)
        if data.startswith("c:sp_wal:"):
            parts = data.split(":", 3)
            count = parse_strict_int(parts[2]) if len(parts) > 2 else None
            disc = parts[3] if len(parts) > 3 else ""
            if count and SMS_MIN_COUNT <= count <= SMS_MAX_COUNT:
                return await self._coach_pay_sms_from_wallet(chat_id, link, count, discount_code=disc)
        if data == "c:history":
            return await self._coach_history(chat_id, phone)
        if data == "c:backup":
            return await self._coach_backup(chat_id, phone)
        if data == "c:support":
            self._set_state(chat_id, {"step": "coach_await_support"})
            await self.client.send_message(
                chat_id,
                "🎧 <b>پشتیبانی سریع نِمو</b>\n\n"
                "پیام متنی یا تصویر خود را همین‌جا ارسال کنید؛ پاسخ کارشناس مستقیماً برایتان ارسال خواهد شد:",
                reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:menu")]]),
            )
            return {"ok": True, "action": "support_prompt"}
        if data == "c:club_hub":
            return await self._coach_club_hub(chat_id)
        state = link.get("state") or {}
        if data == "c:m_add":
            return await self._coach_m_add_start(chat_id)
        if data == "c:m_add_dup_ok":
            return await self._coach_m_add_dup_ok(chat_id, state)
        if data == "c:m_add_retry_phone":
            return await self._coach_m_add_retry_phone(chat_id, state)
        if data.startswith("c:m_add_g:"):
            return await self._coach_m_add_set_gender(chat_id, state, data.split(":", 2)[2])
        if data.startswith("c:m_add_mt:"):
            return await self._coach_m_add_set_membership_type(chat_id, state, data.split(":", 2)[2])
        if data == "c:m_add_start_today":
            return await self._coach_m_add_set_start_today(chat_id, state)
        if data == "c:m_add_start_custom":
            return await self._coach_m_add_prompt_start_custom(chat_id, state)
        if data.startswith("c:m_add_dur:"):
            months = parse_strict_int(data.split(":", 2)[2])
            if months in (1, 3, 6):
                return await self._coach_m_add_set_duration(chat_id, state, months)
        if data == "c:m_add_exp_custom":
            return await self._coach_m_add_prompt_exp_custom(chat_id, state)
        if data == "c:m_add_fee_skip":
            return await self._coach_m_add_skip_fee(chat_id, state)
        if data == "c:m_add_bday_skip":
            return await self._coach_m_add_skip_bday(chat_id, state)
        if data == "c:m_add_edit_start":
            return await self._coach_m_add_edit_date_prompt(chat_id, state, "start")
        if data == "c:m_add_edit_exp":
            return await self._coach_m_add_edit_date_prompt(chat_id, state, "exp")
        if data == "c:m_add_confirm":
            return await self._coach_m_add_confirm(chat_id, link, state)
        if data == "c:as_menu":
            return await self._coach_auto_sms_menu(chat_id, phone)
        if data.startswith("c:as_tog:"):
            return await self._coach_auto_sms_toggle(chat_id, phone, data.split(":", 2)[2])
        if data == "c:as_days_menu":
            return await self._coach_auto_sms_days_menu(chat_id, phone)
        if data.startswith("c:as_days:"):
            days = parse_strict_int(data.split(":", 2)[2])
            if days is not None and 0 <= days <= 3:
                return await self._coach_auto_sms_set_days(chat_id, phone, days)
        if data == "c:as_hour_menu":
            return await self._coach_auto_sms_hour_menu(chat_id, phone)
        if data.startswith("c:as_hour:"):
            hour = parse_strict_int(data.split(":", 2)[2])
            if hour is not None and 7 <= hour <= 21:
                return await self._coach_auto_sms_set_hour(chat_id, phone, hour)
        if data == "c:m_stats":
            return await self._coach_member_stats(chat_id, phone)
        if data.startswith("c:m_list:"):
            return await self._coach_member_list(chat_id, phone, data.split(":", 2)[2])
        if data == "c:sms_retry_today":
            return await self._coach_sms_retry_today(chat_id, phone)
        if data == "c:m_search":
            return await self._coach_m_search_prompt(chat_id)
        if data.startswith("c:m_card:"):
            return await self._coach_m_card(chat_id, phone, state, data.split(":", 2)[2])
        if data.startswith("c:m_ren:"):
            return await self._coach_m_renew_prompt(chat_id, phone, state, data.split(":", 2)[2])
        if data.startswith("c:m_ren_def:"):
            return await self._coach_m_renew_default(chat_id, phone, state, data.split(":", 2)[2])
        if data.startswith("c:m_ren_skip:"):
            return await self._coach_m_renew_skip(chat_id, phone, state, data.split(":", 2)[2])
        if data.startswith("c:m_arch:"):
            return await self._coach_m_toggle_archive(chat_id, phone, state, data.split(":", 2)[2])
        if data.startswith("c:m_edit:"):
            return await self._coach_m_edit_menu(chat_id, phone, state, data.split(":", 2)[2])
        if data.startswith("c:m_ef:"):
            parts = data.split(":", 3)
            if len(parts) == 4:
                return await self._coach_m_edit_field_prompt(chat_id, phone, state, parts[2], parts[3])
        if data == "c:bcast_menu":
            return await self._coach_bcast_menu(chat_id)
        if data == "c:bc_hol":
            return await self._coach_bc_holiday_start(chat_id)
        if data.startswith("c:bc_hd:"):
            return await self._coach_bc_holiday_date_choice(chat_id, data.split(":", 2)[2])
        if data == "c:bc_hrs":
            return await self._coach_bc_hours_start(chat_id)
        if data == "c:bc_hn_skip":
            return await self._coach_bc_hours_note_skip(chat_id, link, state)
        if data == "c:bc_send":
            return await self._coach_bc_send(chat_id, link, state)
        return {"ok": True, "ignored": True}

    async def _coach_status(self, chat_id: int, phone: str) -> dict[str, Any]:
        sub = self._get_coach_subscription_info(phone)
        sms_acc = self.db.get_sms_account(phone) or {}
        sms_rem = int(sms_acc.get("remaining") or 0)
        wallet_bal = int((self.db.get_wallet_balance(phone) or {}).get("balance_toman") or 0)
        bmeta = self.db.get_backup_meta(phone) or {}
        last_backup = bmeta.get("uploaded_at_shamsi") or bmeta.get("last_backup_shamsi") or "ثبت نشده"
        days = int(sub.get("days_remaining") or 0)
        bar = make_progress_bar(days, total_days=30, width=8)
        plan_title = esc(sub.get("plan_title_fa") or "بدون اشتراک")
        status_label = "فعال ✅" if not sub.get("is_read_only") else "منقضی / فقط‌خواندنی ⚠️"
        if sub.get("is_blocked"):
            status_label = "مسدود 🚫"

        text = (
            "📊 <b>وضعیت اشتراک و پیامک شما</b>\n\n"
            f"• <b>پلن فعلی:</b> {plan_title}\n"
            f"• <b>وضعیت:</b> {status_label}\n"
            f"• <b>روزهای باقی‌مانده:</b> {to_fa_digits(days)} روز\n"
            f"• <b>پیشرفت دوره:</b> {bar}\n"
            f"• <b>تاریخ انقضا:</b> {esc(sub.get('expires_at_shamsi') or '-')}\n"
            f"• <b>موجودی پیامک:</b> {fmt_toman(sms_rem)} عدد\n"
            f"• <b>موجودی کیف پول:</b> {fmt_toman(wallet_bal)} تومان\n"
            f"• <b>آخرین بکاپ ابری:</b> {esc(last_backup)}"
        )
        await self.client.send_message(chat_id, text, reply_markup=inline_keyboard([
            [
                inline_button("💎 تمدید / ارتقا", callback_data="c:buy_lic", style="success"),
                inline_button("💬 شارژ پیامک", callback_data="c:sms_menu", style="success"),
            ],
            [
                inline_button("💰 کیف پول من", callback_data="c:wallet", style="primary"),
                inline_button("🔙 بازگشت به منو", callback_data="c:menu"),
            ],
        ]))
        return {"ok": True, "action": "coach_status"}

    async def _coach_wallet(self, chat_id: int, phone: str) -> dict[str, Any]:
        w = self.db.get_wallet_balance(phone) or {}
        bal = int(w.get("balance_toman") or 0)
        text = (
            "💰 <b>کیف پول نِمو</b>\n\n"
            f"• <b>موجودی فعلی:</b> <b>{fmt_toman(bal)} تومان</b>\n\n"
            "از گزینه‌های زیر استفاده کنید:"
        )
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [
                    inline_button("➕ شارژ کیف پول", callback_data="c:wtopup", style="success"),
                    inline_button("📜 سوابق مالی کیف پول", callback_data="c:whist", style="primary"),
                ],
                [inline_button("🔙 بازگشت به منو", callback_data="c:menu")],
            ]),
        )
        return {"ok": True, "action": "coach_wallet", "balance_toman": bal}

    async def _coach_wallet_topup_menu(self, chat_id: int) -> dict[str, Any]:
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            "➕ <b>شارژ کیف پول نِمو</b>\n\n"
            "مبلغ مورد نظر را انتخاب کنید یا مبلغ دلخواه وارد نمایید:\n"
            "<i>حداقل ۱۰,۰۰۰ و حداکثر ۱,۰۰۰,۰۰۰ تومان</i>",
            reply_markup=inline_keyboard([
                [
                    inline_button("۵۰,۰۰۰ تومان", callback_data="c:wpay:50000", style="success"),
                    inline_button("۱۰۰,۰۰۰ تومان", callback_data="c:wpay:100000", style="primary"),
                ],
                [
                    inline_button("۲۵۰,۰۰۰ تومان", callback_data="c:wpay:250000", style="primary"),
                    inline_button("۵۰۰,۰۰۰ تومان", callback_data="c:wpay:500000", style="primary"),
                ],
                [
                    inline_button("۷۵۰,۰۰۰ تومان", callback_data="c:wpay:750000", style="success"),
                ],
                [
                    inline_button("✏️ مبلغ دلخواه (۱۰ هزار تا ۱ میلیون)", callback_data="c:wtopup_custom"),
                ],
                [inline_button("🔙 بازگشت به کیف پول", callback_data="c:wallet")],
            ]),
        )
        return {"ok": True, "action": "wallet_topup_menu"}

    async def _step_coach_wallet_custom_amount(
        self, chat_id: int, link: dict[str, Any], raw: str
    ) -> dict[str, Any]:
        amt = parse_strict_int(raw)
        if amt is None or amt < WALLET_MIN_TOPUP_TOMAN or amt > WALLET_MAX_TOPUP_TOMAN:
            await self.client.send_message(
                chat_id,
                "❌ لطفاً مبلغی بین <b>۱۰,۰۰۰</b> تا <b>۱,۰۰۰,۰۰۰</b> تومان وارد کنید:",
            )
            return {"ok": True, "action": "invalid_wallet_amount"}
        return await self._coach_create_wallet_topup(chat_id, link, amt)

    async def _coach_create_wallet_topup(
        self, chat_id: int, link: dict[str, Any], amount_toman: int
    ) -> dict[str, Any]:
        phone = str(link.get("phone") or "")
        tx_id = f"wtx_{uuid.uuid4().hex[:12]}"
        callback_url = f"{self.main_site_url}/wallet/payment/callback"
        zibal = self._get_zibal()
        ok, track_id, payment_url, err_msg = zibal.request_payment(
            amount_rial=int(amount_toman) * 10,
            callback_url=callback_url,
            description=f"شارژ کیف پول نِمو ({int(amount_toman):,} تومان)",
            mobile=phone,
        )
        if not ok or not track_id:
            await self.client.send_message(
                chat_id,
                f"❌ {esc(err_msg or 'امکان اتصال به درگاه پرداخت زیبال برقرار نشد.')}",
            )
            return {"ok": True, "action": "wallet_gateway_error"}

        self.db.create_wallet_topup_order({
            "tx_id": tx_id,
            "phone": phone,
            "trainer_name": str(link.get("full_name") or "مربی"),
            "amount_toman": int(amount_toman),
            "track_id": str(track_id),
            "status": "pending",
            "description": "در انتظار تایید درگاه بانکی",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "created_at_shamsi": to_shamsi(),
        })
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            "💳 <b>فاکتور شارژ کیف پول آماده پرداخت است</b>\n\n"
            f"• کد تراکنش: <code>{esc(tx_id)}</code>\n"
            f"• مبلغ: <b>{fmt_toman(amount_toman)} تومان</b>",
            reply_markup=inline_keyboard([
                [inline_button("🌐 پرداخت امن در درگاه زیبال", url=str(payment_url or ""), style="success")],
                [inline_button("🔙 بازگشت به کیف پول", callback_data="c:wallet")],
            ]),
        )
        return {"ok": True, "action": "wallet_topup_created", "tx_id": tx_id, "amount_toman": int(amount_toman)}

    async def _coach_wallet_history(self, chat_id: int, phone: str) -> dict[str, Any]:
        txs = self.db.list_wallet_transactions(phone, limit=15) or []
        if not txs:
            text = "📜 هنوز تراکنشی در کیف پول شما ثبت نشده است."
        else:
            lines = ["📜 <b>سوابق مالی کیف پول (۱۵ مورد اخیر)</b>\n"]
            for idx, t in enumerate(txs, start=1):
                tt = str(t.get("tx_type") or "")
                badge = "🟢 واریز" if tt == "deposit" else ("🔴 برداشت" if tt == "withdraw" else "🔵 تعدیل")
                dt_fa = t.get("paid_at_shamsi") if t.get("status") == "paid" else (t.get("created_at_shamsi") or "-")
                desc = str(t.get("description") or "-")
                st = "" if t.get("status") == "paid" else (" (ناموفق)" if t.get("status") == "failed" else " (در انتظار)")
                lines.append(
                    f"{to_fa_digits(idx)}. {badge} — <b>{fmt_toman(int(t.get('amount_toman') or 0))} ت</b>{st}\n"
                    f"   {esc(dt_fa)} | توضیحات: {esc(desc)}"
                )
            text = "\n".join(lines)
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [inline_button("➕ شارژ کیف پول", callback_data="c:wtopup", style="success")],
                [inline_button("🔙 بازگشت به کیف پول", callback_data="c:wallet")],
            ]),
        )
        return {"ok": True, "action": "coach_wallet_history", "count": len(txs)}

    async def _coach_buy_license_menu(self, chat_id: int) -> dict[str, Any]:
        await self.client.send_message(
            chat_id,
            "💎 <b>خرید یا تمدید اشتراک نِمو</b>\n\nلطفاً پلن مورد نظر را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [
                    inline_button("🥉 برنزی", callback_data="c:lp:bronze"),
                    inline_button("🥈 نقره‌ای", callback_data="c:lp:silver", style="primary"),
                    inline_button("🥇 طلایی", callback_data="c:lp:gold", style="success"),
                ],
                [inline_button("🔙 بازگشت به منو", callback_data="c:menu")],
            ]),
        )
        return {"ok": True, "action": "buy_lic_menu"}

    async def _coach_license_period_menu(self, chat_id: int, plan_code: str) -> dict[str, Any]:
        plan_title = _PLAN_TITLES.get(plan_code, plan_code)
        rows = [
            [
                inline_button("ماهانه", callback_data=f"c:ld:{plan_code}:monthly"),
                inline_button("سه‌ماهه", callback_data=f"c:ld:{plan_code}:quarterly", style="primary"),
            ],
            [
                inline_button("شش‌ماهه", callback_data=f"c:ld:{plan_code}:semiannual", style="primary"),
                inline_button("سالانه", callback_data=f"c:ld:{plan_code}:annual", style="success"),
            ],
            [inline_button("🔙 انتخاب پلن دیگر", callback_data="c:buy_lic")],
        ]
        try:
            _ensure_license_package_on_path()
            from nemov_license_server.app import service as lic_service

            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                plans = lic_service.get_plans_catalog(sess)
            target = next((p for p in plans if p.get("code") == plan_code), None)
            if target:
                price_btns = []
                for pr in target.get("prices", []):
                    pcode = pr["period_code"]
                    lbl = f"{pr['title_fa']} — {fmt_toman(pr['price_toman'])} ت"
                    price_btns.append(inline_button(lbl, callback_data=f"c:ld:{plan_code}:{pcode}", style="primary"))
                rows = [price_btns[i : i + 2] for i in range(0, len(price_btns), 2)]
                rows.append([inline_button("🔙 انتخاب پلن دیگر", callback_data="c:buy_lic")])
        except Exception as exc:
            logger.warning("Could not load catalog prices: %s", exc)

        await self.client.send_message(
            chat_id,
            f"📅 مدت اشتراک پلن <b>{esc(plan_title)}</b> را انتخاب کنید:",
            reply_markup=inline_keyboard(rows),
        )
        return {"ok": True, "action": "buy_lic_period", "plan_code": plan_code}

    async def _coach_license_discount_prompt(
        self, chat_id: int, plan_code: str, period_code: str
    ) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "coach_await_lic_disc", "plan_code": plan_code, "period_code": period_code})
        await self.client.send_message(
            chat_id,
            f"🏷️ اگر <b>کد تخفیف</b> دارید همین‌جا ارسال کنید، یا روی «ادامه بدون کد تخفیف» بزنید:\n"
            f"پلن: <b>{esc(_PLAN_TITLES.get(plan_code, plan_code))}</b> • "
            f"دوره: <b>{esc(_PERIOD_TITLES.get(period_code, period_code))}</b>",
            reply_markup=inline_keyboard([
                [inline_button("💳 ادامه بدون کد تخفیف", callback_data=f"c:ld_pay:{plan_code}:{period_code}", style="success")],
                [inline_button("🔙 بازگشت", callback_data=f"c:lp:{plan_code}")],
            ]),
        )
        return {"ok": True, "action": "lic_discount_prompt"}

    async def _step_coach_lic_discount(
        self, chat_id: int, link: dict[str, Any], state: dict[str, Any], text: str
    ) -> dict[str, Any]:
        phone = str(link.get("phone") or "")
        plan_code = str(state.get("plan_code") or "")
        period_code = str(state.get("period_code") or "")
        return await self._coach_create_license_checkout(chat_id, phone, plan_code, period_code, discount_code=text.strip())

    async def _coach_create_license_checkout(
        self, chat_id: int, phone: str, plan_code: str, period_code: str, discount_code: str = ""
    ) -> dict[str, Any]:
        _ensure_license_package_on_path()
        from nemov_license_server.app import service as lic_service
        from nemov_license_server.app.models import Account

        ctx = self._get_license_ctx()
        callback_url = f"{self.main_site_url}/license/payment/callback"
        try:
            with ctx["session_factory"]() as sess:
                acc = sess.scalar(select(Account).where(Account.phone == phone))
                if acc is None:
                    acc = Account(phone=phone, full_name="", trial_used=False)
                    sess.add(acc)
                    sess.flush()
                res = lic_service.create_checkout(
                    sess,
                    account=acc,
                    plan_code=plan_code,
                    period_code=period_code,
                    callback_url=callback_url,
                    settings=ctx["settings"],
                    gateway=ctx["payment_gateway"],
                    discount_code=discount_code or None,
                    discount_validator=self.db.validate_discount_code,
                )
        except lic_service.ServiceError as exc:
            await self.client.send_message(
                chat_id,
                f"❌ {esc(exc.detail)}",
                reply_markup=inline_keyboard([
                    [inline_button("💳 پرداخت بدون کد تخفیف", callback_data=f"c:ld_pay:{plan_code}:{period_code}", style="primary")],
                    [inline_button("🔙 بازگشت", callback_data="c:buy_lic")],
                ]),
            )
            return {"ok": True, "action": "lic_checkout_error", "code": exc.code}

        self._clear_state(chat_id)
        disc_line = ""
        if int(res.get("discount_amount_toman") or 0) > 0:
            disc_line = (
                f"• مبلغ اصلی: <s>{fmt_toman(res.get('original_amount_toman') or 0)} تومان</s>\n"
                f"• تخفیف (<code>{esc(res.get('discount_code'))}</code>): "
                f"{fmt_toman(res.get('discount_amount_toman') or 0)} تومان\n"
            )
        await self.client.send_message(
            chat_id,
            "💳 <b>فاکتور خرید اشتراک آماده پرداخت است</b>\n\n"
            f"• شماره فاکتور: <code>{esc(res.get('invoice_no'))}</code>\n"
            f"• پلن: <b>{esc(_PLAN_TITLES.get(plan_code, plan_code))} ({esc(_PERIOD_TITLES.get(period_code, period_code))})</b>\n"
            f"{disc_line}"
            f"• مبلغ قابل پرداخت: <b>{fmt_toman(res.get('amount_toman') or 0)} تومان</b>\n\n"
            "لینک پرداخت در مرورگر گوشی شما باز می‌شود:",
            reply_markup=inline_keyboard([
                [inline_button("🌐 پرداخت امن در درگاه زیبال", url=str(res.get("payment_url") or ""), style="success")],
                [inline_button("🔙 بازگشت به منو", callback_data="c:menu")],
            ]),
        )
        return {"ok": True, "action": "lic_checkout_created", "payment_url": res.get("payment_url")}

    async def _coach_sms_menu(self, chat_id: int) -> dict[str, Any]:
        await self.client.send_message(
            chat_id,
            "💬 <b>شارژ بسته پیامکی خدماتی</b>\n\n"
            f"تعرفه هر پیامک خدماتی: <b>{fmt_toman(SMS_UNIT_PRICE_TOMAN)} تومان</b>\n"
            "بسته مورد نظر را انتخاب کنید یا تعداد دلخواه وارد نمایید:",
            reply_markup=inline_keyboard([
                [
                    inline_button("🟢 ۵۰ پیامک — ۱۵,۰۰۰ ت", callback_data="c:sp:50", style="success"),
                    inline_button("🔵 ۱۰۰ پیامک — ۳۰,۰۰۰ ت", callback_data="c:sp:100", style="primary"),
                ],
                [
                    inline_button("🟣 ۲۵۰ پیامک — ۷۵,۰۰۰ ت", callback_data="c:sp:250", style="primary"),
                    inline_button("🟠 ۵۰۰ پیامک — ۱۵۰,۰۰۰ ت", callback_data="c:sp:500", style="primary"),
                ],
                [
                    inline_button("🟡 ۱,۰۰۰ پیامک — ۳۰۰,۰۰۰ ت", callback_data="c:sp:1000", style="success"),
                ],
                [
                    inline_button("✏️ وارد کردن تعداد دلخواه (۵۰ تا ۱۰۰۰)", callback_data="c:sp_custom"),
                ],
                [inline_button("🔙 بازگشت به منو", callback_data="c:menu")],
            ]),
        )
        return {"ok": True, "action": "sms_menu"}

    async def _step_coach_custom_sms(self, chat_id: int, raw: str) -> dict[str, Any]:
        count = parse_strict_int(raw)
        if count is None or count < SMS_MIN_COUNT or count > SMS_MAX_COUNT:
            await self.client.send_message(
                chat_id,
                f"❌ لطفاً یک عدد صحیح بین <b>{to_fa_digits(SMS_MIN_COUNT)}</b> تا "
                f"<b>{to_fa_digits(SMS_MAX_COUNT)}</b> وارد کنید:",
            )
            return {"ok": True, "action": "invalid_sms_count"}
        return await self._coach_sms_discount_prompt(chat_id, count)

    async def _coach_sms_discount_prompt(self, chat_id: int, sms_count: int) -> dict[str, Any]:
        orig = sms_count * SMS_UNIT_PRICE_TOMAN
        self._set_state(chat_id, {"step": "coach_await_sms_disc", "sms_count": sms_count})
        await self.client.send_message(
            chat_id,
            f"🏷️ بسته انتخابی: <b>{fmt_toman(sms_count)} پیامک</b> ({fmt_toman(orig)} تومان)\n\n"
            "اگر <b>کد تخفیف</b> دارید ارسال کنید، یا روش پرداخت را انتخاب نمایید:",
            reply_markup=inline_keyboard([
                [
                    inline_button("⚡ پرداخت آنی از کیف پول", callback_data=f"c:sp_wal:{sms_count}:", style="success"),
                    inline_button("💳 پرداخت از درگاه زیبال", callback_data=f"c:sp_pay:{sms_count}:", style="primary"),
                ],
                [inline_button("🔙 بازگشت", callback_data="c:sms_menu")],
            ]),
        )
        return {"ok": True, "action": "sms_discount_prompt", "sms_count": sms_count}

    async def _step_coach_sms_discount(
        self, chat_id: int, link: dict[str, Any], state: dict[str, Any], text: str
    ) -> dict[str, Any]:
        phone = str(link.get("phone") or "")
        sms_count = int(state.get("sms_count") or 0)
        orig_toman = sms_count * SMS_UNIT_PRICE_TOMAN
        dres = self.db.validate_discount_code(text.strip(), phone, "sms", orig_toman)
        if not dres.get("valid"):
            await self.client.send_message(
                chat_id,
                f"❌ {esc(dres.get('message') or 'کد تخفیف معتبر نیست.')}",
                reply_markup=inline_keyboard([
                    [
                        inline_button("⚡ پرداخت آنی از کیف پول", callback_data=f"c:sp_wal:{sms_count}:", style="success"),
                        inline_button("💳 پرداخت از درگاه زیبال", callback_data=f"c:sp_pay:{sms_count}:", style="primary"),
                    ],
                    [inline_button("🔙 بازگشت", callback_data="c:sms_menu")],
                ]),
            )
            return {"ok": True, "action": "sms_discount_invalid"}
        code = str(dres.get("code") or "")
        disc_toman = int(dres.get("discount_toman") or 0)
        final_toman = int(dres.get("final_toman") or orig_toman)
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            f"✅ کد تخفیف <code>{esc(code)}</code> اعمال شد!\n\n"
            f"• مبلغ اصلی: <s>{fmt_toman(orig_toman)} تومان</s>\n"
            f"• تخفیف: {fmt_toman(disc_toman)} تومان\n"
            f"• مبلغ قابل پرداخت: <b>{fmt_toman(final_toman)} تومان</b>\n\n"
            "روش پرداخت را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [
                    inline_button("⚡ پرداخت آنی از کیف پول", callback_data=f"c:sp_wal:{sms_count}:{code}", style="success"),
                    inline_button("💳 پرداخت از درگاه زیبال", callback_data=f"c:sp_pay:{sms_count}:{code}", style="primary"),
                ],
                [inline_button("🔙 بازگشت", callback_data="c:sms_menu")],
            ]),
        )
        return {"ok": True, "action": "sms_discount_applied", "code": code, "final_toman": final_toman}

    async def _coach_pay_sms_from_wallet(
        self, chat_id: int, link: dict[str, Any], sms_count: int, discount_code: str = ""
    ) -> dict[str, Any]:
        phone = str(link.get("phone") or "")
        orig_toman = sms_count * SMS_UNIT_PRICE_TOMAN
        applied_code = ""
        disc_toman = 0
        final_toman = orig_toman
        if discount_code:
            dres = self.db.validate_discount_code(discount_code, phone, "sms", orig_toman)
            if not dres.get("valid"):
                await self.client.send_message(
                    chat_id,
                    f"❌ {esc(dres.get('message') or 'کد تخفیف معتبر نیست.')}",
                    reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:sms_menu")]]),
                )
                return {"ok": True, "action": "sms_discount_invalid"}
            applied_code = str(dres.get("code") or "")
            disc_toman = int(dres.get("discount_toman") or 0)
            final_toman = int(dres.get("final_toman") or orig_toman)

        trainer_name = str(link.get("full_name") or "مربی")
        res = self.db.pay_sms_package_from_wallet_atomic(
            phone=phone,
            trainer_name=trainer_name,
            sms_count=sms_count,
            amount_toman=final_toman,
            discount_code=applied_code,
            original_amount_toman=orig_toman,
            discount_amount_toman=disc_toman,
        )
        if not res.get("ok"):
            deficit = int(res.get("deficit_toman") or 0)
            cur_w = int(res.get("wallet_balance_toman") or 0)
            await self.client.send_message(
                chat_id,
                "⚠️ <b>موجودی کیف پول کافی نیست</b>\n\n"
                f"• موجودی فعلی: <b>{fmt_toman(cur_w)} تومان</b>\n"
                f"• مبلغ سفارش: <b>{fmt_toman(final_toman)} تومان</b>\n"
                f"• کسری: <b>{fmt_toman(deficit)} تومان</b>",
                reply_markup=inline_keyboard([
                    [inline_button("➕ شارژ کیف پول", callback_data="c:wtopup", style="success")],
                    [inline_button("💳 پرداخت از درگاه زیبال", callback_data=f"c:sp_pay:{sms_count}:{applied_code}", style="primary")],
                    [inline_button("🔙 بازگشت", callback_data="c:sms_menu")],
                ]),
            )
            return {
                "ok": True,
                "action": "sms_wallet_insufficient",
                "deficit_toman": deficit,
                "wallet_balance_toman": cur_w,
            }

        self._clear_state(chat_id)
        if applied_code:
            self.db.redeem_discount_code_atomic(
                applied_code,
                phone,
                "sms",
                str(res.get("order_id") or res.get("tx_id") or ""),
                orig_toman,
                disc_toman,
                final_toman,
            )
        await self.notify_sale_event({
            "kind": "sms",
            "phone": phone,
            "trainer_name": trainer_name,
            "order_id": str(res.get("order_id") or ""),
            "track_id": str(res.get("tx_id") or ""),
            "ref_id": "WALLET",
            "sms_count": sms_count,
            "amount_toman": final_toman,
            "original_amount_toman": orig_toman,
            "discount_amount_toman": disc_toman,
            "discount_code": applied_code,
            "new_balance": int(res.get("new_sms_balance") or 0),
            "paid_at_shamsi": str(res.get("paid_at_shamsi") or to_shamsi()),
        })
        return {
            "ok": True,
            "action": "sms_paid_wallet",
            "new_sms_balance": int(res.get("new_sms_balance") or 0),
            "new_wallet_balance": int(res.get("wallet_balance_toman") or 0),
        }

    async def _coach_create_sms_payment(
        self, chat_id: int, link: dict[str, Any], sms_count: int, discount_code: str = ""
    ) -> dict[str, Any]:
        phone = str(link.get("phone") or "")
        orig_toman = sms_count * SMS_UNIT_PRICE_TOMAN
        applied_code = ""
        disc_toman = 0
        final_toman = orig_toman

        if discount_code:
            dres = self.db.validate_discount_code(discount_code, phone, "sms", orig_toman)
            if not dres.get("valid"):
                await self.client.send_message(
                    chat_id,
                    f"❌ {esc(dres.get('message') or 'کد تخفیف معتبر نیست.')}",
                    reply_markup=inline_keyboard([
                        [inline_button("💳 ادامه بدون کد تخفیف", callback_data=f"c:sp_pay:{sms_count}", style="primary")],
                        [inline_button("🔙 بازگشت", callback_data="c:sms_menu")],
                    ]),
                )
                return {"ok": True, "action": "sms_discount_invalid"}
            applied_code = str(dres.get("code") or "")
            disc_toman = int(dres.get("discount_toman") or 0)
            final_toman = int(dres.get("final_toman") or orig_toman)

        amount_rial = final_toman * 10
        order_id = f"sms_{uuid.uuid4().hex[:12]}"
        callback_url = f"{self.main_site_url}/sms/payment/callback"
        zibal = self._get_zibal()
        ok, track_id, payment_url, err_msg = zibal.request_payment(
            amount_rial=amount_rial,
            callback_url=callback_url,
            description=f"شارژ {sms_count} پیامک خدماتی نِمو",
            mobile=phone,
        )
        if not ok or not track_id:
            await self.client.send_message(
                chat_id,
                f"❌ {esc(err_msg or 'امکان اتصال به درگاه پرداخت زیبال برقرار نشد.')}",
            )
            return {"ok": True, "action": "sms_gateway_error"}

        now_iso = datetime.now(timezone.utc).isoformat()
        now_shamsi = to_shamsi()
        self.db.create_sms_recharge_order({
            "order_id": order_id,
            "phone": phone,
            "trainer_name": str(link.get("full_name") or "مربی"),
            "sms_count": sms_count,
            "unit_price_toman": SMS_UNIT_PRICE_TOMAN,
            "amount_toman": final_toman,
            "amount_rial": amount_rial,
            "track_id": str(track_id),
            "ref_id": "",
            "card_pan": "",
            "status": "pending",
            "credited": 0,
            "created_at": now_iso,
            "paid_at": "",
            "created_at_shamsi": now_shamsi,
            "paid_at_shamsi": "-",
            "discount_code": applied_code,
            "original_amount_toman": orig_toman,
            "discount_amount_toman": disc_toman,
        })
        self._clear_state(chat_id)
        disc_line = ""
        if disc_toman > 0:
            disc_line = (
                f"• مبلغ اصلی: <s>{fmt_toman(orig_toman)} تومان</s>\n"
                f"• تخفیف (<code>{esc(applied_code)}</code>): {fmt_toman(disc_toman)} تومان\n"
            )
        await self.client.send_message(
            chat_id,
            "💳 <b>فاکتور شارژ پیامک آماده پرداخت است</b>\n\n"
            f"• کد سفارش: <code>{esc(order_id)}</code>\n"
            f"• تعداد پیامک: <b>{fmt_toman(sms_count)} عدد</b>\n"
            f"{disc_line}"
            f"• مبلغ قابل پرداخت: <b>{fmt_toman(final_toman)} تومان</b>",
            reply_markup=inline_keyboard([
                [inline_button("🌐 پرداخت امن در درگاه زیبال", url=str(payment_url or ""), style="success")],
                [inline_button("🔙 بازگشت به منو", callback_data="c:menu")],
            ]),
        )
        return {"ok": True, "action": "sms_checkout_created", "order_id": order_id, "amount_toman": final_toman}

    async def _coach_history(self, chat_id: int, phone: str) -> dict[str, Any]:
        combined: list[dict[str, Any]] = []
        for s in self.db.list_sms_recharge_orders(limit=20, phone=phone):
            combined.append({
                "sort_key": str(s.get("paid_at") or s.get("created_at") or ""),
                "label": f"💬 شارژ {fmt_toman(s.get('sms_count') or 0)} پیامک",
                "amount": int(s.get("amount_toman") or 0),
                "date_fa": s.get("paid_at_shamsi") if s.get("status") == "paid" else (s.get("created_at_shamsi") or "-"),
                "ref_id": s.get("ref_id") or "-",
                "status": "موفق ✅" if s.get("status") == "paid" else ("ناموفق ❌" if s.get("status") == "failed" else "در انتظار ⏳"),
            })
        try:
            _ensure_license_package_on_path()
            from nemov_license_server.app import service as lic_service
            from nemov_license_server.app.models import Account

            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                acc = sess.scalar(select(Account).where(Account.phone == phone))
                if acc is not None:
                    for p in lic_service.list_account_payments(sess, acc):
                        combined.append({
                            "sort_key": str(p.get("verified_at") or p.get("created_at") or ""),
                            "label": f"💎 اشتراک {p.get('plan_title_fa') or p.get('plan_code')}",
                            "amount": int(p.get("amount_toman") or 0),
                            "date_fa": p.get("verified_at_shamsi") or _format_shamsi_from_iso(p.get("verified_at") or p.get("created_at")),
                            "ref_id": p.get("ref_id") or "-",
                            "status": "موفق ✅" if p.get("status") in ("verified", "paid") else ("ناموفق ❌" if p.get("status") == "failed" else "در انتظار ⏳"),
                        })
        except Exception as exc:
            logger.warning("License history fetch failed: %s", exc)

        combined.sort(key=lambda item: item["sort_key"], reverse=True)
        top10 = combined[:10]
        if not top10:
            text = "🧾 هنوز هیچ خریدی برای حساب شما ثبت نشده است."
        else:
            lines = ["🧾 <b>تاریخچه ۱۰ خرید اخیر شما</b>\n"]
            for idx, item in enumerate(top10, start=1):
                lines.append(
                    f"{to_fa_digits(idx)}. {esc(item['label'])} — <b>{fmt_toman(item['amount'])} ت</b>\n"
                    f"   {esc(item['status'])} | {esc(item['date_fa'])} | رسید: <code>{esc(item['ref_id'])}</code>"
                )
            text = "\n".join(lines)
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به منو", callback_data="c:menu")]]),
        )
        return {"ok": True, "action": "coach_history", "count": len(top10)}

    async def _coach_backup(self, chat_id: int, phone: str) -> dict[str, Any]:
        # Strictly scoped to the linked coach's own phone number.
        data = self.s3.download_backup(phone)
        if not data:
            await self.client.send_message(
                chat_id,
                "ℹ️ هنوز هیچ نسخه پشتیبان ابری برای حساب شما ذخیره نشده است.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به منو", callback_data="c:menu")]]),
            )
            return {"ok": True, "action": "backup_not_found"}

        bmeta = self.db.get_backup_meta(phone) or {}
        last_date = bmeta.get("uploaded_at_shamsi") or bmeta.get("last_backup_shamsi") or to_shamsi()
        if len(data) <= MAX_TELEGRAM_DOCUMENT_BYTES:
            await self.client.send_document(
                chat_id=chat_id,
                filename=f"nemov_backup_{phone}.db",
                file_bytes=data,
                caption=f"📥 <b>آخرین بکاپ ابری حساب شما</b>\nتاریخ: {esc(last_date)}",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به منو", callback_data="c:menu")]]),
            )
            return {"ok": True, "action": "backup_sent_document", "size": len(data)}

        presigned = self.s3.generate_presigned_download_url(phone, expires_in=900)
        if not presigned:
            await self.client.send_message(
                chat_id,
                "❌ حجم فایل بکاپ بالای ۵۰ مگابایت است و ایجاد لینک دانلود موقت با خطا مواجه شد.",
            )
            return {"ok": True, "action": "backup_presign_failed"}

        await self.client.send_message(
            chat_id,
            "📥 <b>لینک دانلود آخرین بکاپ ابری</b>\n\n"
            "به دلیل حجم بالای فایل (بیش از ۵۰ مگابایت)، لینک دانلود مستقیم و موقت (معتبر تا <b>۱۵ دقیقه</b>) ساخته شد:",
            reply_markup=inline_keyboard([
                [inline_button("⬇️ دانلود بکاپ (اعتبار ۱۵ دقیقه)", url=presigned, style="success")],
                [inline_button("🔙 بازگشت به منو", callback_data="c:menu")],
            ]),
        )
        return {"ok": True, "action": "backup_sent_presigned", "size": len(data)}

    async def _step_coach_support_msg(
        self,
        chat_id: int,
        link: dict[str, Any],
        text: str,
        caption: str,
        photo_file_id: str,
    ) -> dict[str, Any]:
        phone = str(link.get("phone") or "")
        sub = self._get_coach_subscription_info(phone)
        coach_name = link.get("full_name") or sub.get("full_name") or "مربی"
        plan_title = sub.get("plan_title_fa") or "بدون اشتراک"
        header = (
            f"🎧 <b>تیکت پشتیبانی جدید</b>\n"
            f"مربی: <b>{esc(coach_name)}</b>\n"
            f"شماره: <code>{esc(phone)}</code> | پلن: {esc(plan_title)}\n"
            "برای پاسخ، روی همین پیام Reply بزنید.\n\n"
        )
        admins = parse_admin_ids()
        for aid in admins:
            if photo_file_id:
                res = await self.client.send_photo(aid, photo_file_id, caption=header + esc(caption))
            else:
                res = await self.client.send_message(aid, header + esc(text))
            msg_id = int(((res.get("result") or {}).get("message_id")) or 0) if isinstance(res, dict) else 0
            if msg_id:
                self.db.create_support_ticket(
                    coach_chat_id=chat_id,
                    coach_phone=phone,
                    coach_name=coach_name,
                    admin_chat_id=aid,
                    admin_message_id=msg_id,
                    status="open",
                )
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            "✅ پیام شما برای تیم پشتیبانی ارسال شد. به‌زودی همین‌جا پاسخ دریافت می‌کنید.",
            reply_markup=self._coach_menu_markup(chat_id),
        )
        return {"ok": True, "action": "support_forwarded", "admins_notified": len(admins)}

    # ------------------- CLUB HUB, QUICK MEMBER ADD & AUTO-SMS -------------------

    @staticmethod
    def _member_display_name(member: dict[str, Any]) -> str:
        first = str(member.get("first_name") or "").strip()
        last = str(member.get("last_name") or "").strip()
        if last == "-":
            last = ""
        return f"{first} {last}".strip() or "ورزشکار"

    @staticmethod
    def _days_ahead_label(days: int) -> str:
        if days <= 0:
            return "روز انقضا"
        return f"{to_fa_digits(days)} روز قبل"

    @staticmethod
    def _hour_label(hour: int) -> str:
        safe_h = max(7, min(21, int(hour)))
        return f"{to_fa_digits(f'{safe_h:02d}')}:۰۰"

    @staticmethod
    def _days_until_birthday(birth_date_shamsi: str, today_g: Any, today_jy: int) -> Optional[int]:
        if not birth_date_shamsi or not is_valid_shamsi(birth_date_shamsi):
            return None
        parts = format_shamsi(birth_date_shamsi).split("/")
        bm, bd = int(parts[1]), int(parts[2])
        best: Optional[int] = None
        for jy in (today_jy, today_jy + 1):
            try:
                cand_g = shamsi_to_gregorian(f"{jy:04d}/{bm:02d}/{bd:02d}")
            except ValueError:
                continue
            delta = (cand_g - today_g).days
            if 0 <= delta <= 6 and (best is None or delta < best):
                best = delta
        return best

    def _classify_coach_members(self, members: list[dict[str, Any]]) -> dict[str, Any]:
        now_ir = tehran_now()
        today_g = now_ir.date()
        today_sh = get_today_shamsi()
        today_jy = int(today_sh.split("/")[0])

        active_count = 0
        archived_count = 0
        soon_items: list[tuple[int, dict[str, Any]]] = []
        expired_items: list[tuple[int, dict[str, Any]]] = []
        bday_items: list[tuple[int, dict[str, Any]]] = []

        for m in members:
            status_val = str(m.get("status") or "").strip().lower()
            exp_raw = str(m.get("membership_expire_shamsi") or "").strip()
            if status_val == "archived":
                archived_count += 1
                continue

            if exp_raw and is_valid_shamsi(exp_raw):
                d_left = days_until_expire(exp_raw, today_g)
                if d_left >= 0:
                    active_count += 1
                    if d_left <= 5:
                        soon_items.append((d_left, m))
                else:
                    expired_items.append((d_left, m))
            elif status_val == "active":
                active_count += 1
            else:
                expired_items.append((-999, m))

            bday_raw = str(m.get("birth_date_shamsi") or "").strip()
            b_delta = self._days_until_birthday(bday_raw, today_g, today_jy)
            if b_delta is not None:
                bday_items.append((b_delta, m))

        soon_items.sort(key=lambda pair: (pair[0], self._member_display_name(pair[1])))
        expired_items.sort(key=lambda pair: (pair[0] == -999, -pair[0], self._member_display_name(pair[1])))
        bday_items.sort(key=lambda pair: (pair[0], self._member_display_name(pair[1])))

        return {
            "total": len(members),
            "active": active_count,
            "soon": soon_items,
            "expired": expired_items,
            "archived": archived_count,
            "bday": bday_items,
            "today_shamsi": today_sh,
        }

    async def _coach_club_hub(self, chat_id: int) -> dict[str, Any]:
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            "👥 <b>مدیریت شاگردان و پیامک خودکار</b>\n\n"
            "از گزینه‌های زیر استفاده کنید:",
            reply_markup=inline_keyboard([
                [inline_button("➕ ثبت سریع شاگرد جدید", callback_data="c:m_add", style="success")],
                [inline_button("🔍 جستجو و مدیریت شاگرد", callback_data="c:m_search", style="primary")],
                [inline_button("📢 ارسال پیامک فوری باشگاه", callback_data="c:bcast_menu", style="primary")],
                [inline_button("⚙️ تنظیمات پیامک خودکار", callback_data="c:as_menu", style="primary")],
                [inline_button("📋 آمار و لیست‌های فوری باشگاه", callback_data="c:m_stats", style="primary")],
                [inline_button("🔙 بازگشت به منو", callback_data="c:menu")],
            ]),
        )
        return {"ok": True, "action": "club_hub"}

    def _get_wizard_draft(self, state: dict[str, Any]) -> Optional[dict[str, Any]]:
        draft = state.get("draft")
        return dict(draft) if isinstance(draft, dict) else None

    async def _send_wizard_expired(self, chat_id: int) -> dict[str, Any]:
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            "⚠️ اطلاعات ثبت‌نام در حال انجام یافت نشد. لطفاً دوباره شروع کنید:",
            reply_markup=inline_keyboard([
                [inline_button("➕ ثبت سریع شاگرد جدید", callback_data="c:m_add", style="success")],
                [inline_button("🔙 بازگشت", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "m_add_expired"}

    async def _coach_m_add_start(self, chat_id: int) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "m_add_name", "draft": {}})
        await self.client.send_message(
            chat_id,
            "➕ <b>ثبت سریع شاگرد جدید</b>\n\n"
            "مرحله ۱ از ۸: <b>نام و نام خانوادگی</b> شاگرد را ارسال کنید:",
            reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
        )
        return {"ok": True, "action": "m_add_start"}

    async def _prompt_m_add_gender(self, chat_id: int, draft: dict[str, Any]) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "m_add_gender", "draft": draft})
        await self.client.send_message(
            chat_id,
            "مرحله ۳ از ۸: <b>جنسیت</b> شاگرد را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [
                    inline_button("👨 آقا", callback_data="c:m_add_g:male", style="primary"),
                    inline_button("👩 خانم", callback_data="c:m_add_g:female", style="primary"),
                ],
                [inline_button("❌ انصراف", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "m_add_prompt_gender"}

    async def _prompt_m_add_membership_type(self, chat_id: int, draft: dict[str, Any]) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "m_add_mt", "draft": draft})
        await self.client.send_message(
            chat_id,
            "مرحله ۴ از ۸: <b>نوع عضویت</b> را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [
                    inline_button("۸ جلسه در ماه", callback_data="c:m_add_mt:8_sessions"),
                    inline_button("۱۲ جلسه در ماه", callback_data="c:m_add_mt:12_sessions", style="primary"),
                ],
                [
                    inline_button("۱۶ جلسه در ماه", callback_data="c:m_add_mt:16_sessions"),
                    inline_button("۲۰ جلسه در ماه", callback_data="c:m_add_mt:20_sessions"),
                ],
                [inline_button("همه‌روزه", callback_data="c:m_add_mt:daily_access", style="success")],
                [inline_button("❌ انصراف", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "m_add_prompt_mt"}

    async def _prompt_m_add_start_date(self, chat_id: int, draft: dict[str, Any]) -> dict[str, Any]:
        today_sh = get_today_shamsi()
        fa_today = to_fa_digits(today_sh)
        self._set_state(chat_id, {"step": "m_add_start", "draft": draft})
        await self.client.send_message(
            chat_id,
            "مرحله ۵ از ۸: <b>تاریخ شروع عضویت</b> را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [inline_button(f"📅 امروز ({fa_today})", callback_data="c:m_add_start_today", style="success")],
                [inline_button("✏️ تاریخ شروع دلخواه", callback_data="c:m_add_start_custom", style="primary")],
                [inline_button("❌ انصراف", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "m_add_prompt_start"}

    async def _prompt_m_add_duration(self, chat_id: int, draft: dict[str, Any]) -> dict[str, Any]:
        start_fa = to_fa_digits(draft.get("membership_start_shamsi") or get_today_shamsi())
        self._set_state(chat_id, {"step": "m_add_duration", "draft": draft})
        await self.client.send_message(
            chat_id,
            f"مرحله ۶ از ۸: <b>مدت اعتبار / تاریخ انقضا</b> را انتخاب کنید:\n"
            f"تاریخ شروع: <b>{esc(start_fa)}</b>",
            reply_markup=inline_keyboard([
                [
                    inline_button("۱ ماهه", callback_data="c:m_add_dur:1", style="success"),
                    inline_button("۳ ماهه", callback_data="c:m_add_dur:3", style="primary"),
                    inline_button("۶ ماهه", callback_data="c:m_add_dur:6", style="primary"),
                ],
                [inline_button("✏️ تاریخ انقضای دلخواه", callback_data="c:m_add_exp_custom")],
                [inline_button("❌ انصراف", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "m_add_prompt_duration"}

    async def _prompt_m_add_fee(self, chat_id: int, draft: dict[str, Any]) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "m_add_fee", "draft": draft})
        await self.client.send_message(
            chat_id,
            "مرحله ۷ از ۸: مبلغ <b>شهریه</b> را به تومان وارد کنید (مثال: <code>1500000</code>):",
            reply_markup=inline_keyboard([
                [inline_button("⏭️ رد کردن", callback_data="c:m_add_fee_skip", style="primary")],
                [inline_button("❌ انصراف", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "m_add_prompt_fee"}

    async def _prompt_m_add_bday(self, chat_id: int, draft: dict[str, Any]) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "m_add_bday", "draft": draft})
        await self.client.send_message(
            chat_id,
            "مرحله ۸ از ۸: <b>تاریخ تولد شمسی</b> شاگرد را وارد کنید (مثال: <code>1375/05/12</code>):",
            reply_markup=inline_keyboard([
                [inline_button("⏭️ رد کردن", callback_data="c:m_add_bday_skip", style="primary")],
                [inline_button("❌ انصراف", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "m_add_prompt_bday"}

    async def _send_m_add_preview(self, chat_id: int, draft: dict[str, Any], notice: str = "") -> dict[str, Any]:
        self._set_state(chat_id, {"step": "m_add_preview", "draft": draft})
        full_name = self._member_display_name(draft)
        m_phone = str(draft.get("phone") or "-")
        phone_fa = to_fa_digits(m_phone) if m_phone != "-" else "ثبت نشده"
        gender_fa = _GENDER_TITLES.get(str(draft.get("gender") or "male"), "آقا")
        mt_fa = _MEMBERSHIP_TYPE_TITLES.get(
            str(draft.get("membership_type") or "12_sessions"),
            str(draft.get("membership_type") or "۱۲ جلسه در ماه"),
        )
        start_fa = to_fa_digits(str(draft.get("membership_start_shamsi") or "-"))
        exp_fa = to_fa_digits(str(draft.get("membership_expire_shamsi") or "-"))
        dur_months = draft.get("duration_months")
        exp_suffix = f" ({to_fa_digits(dur_months)} ماهه)" if dur_months in (1, 3, 6) else ""
        fee_val = draft.get("tuition_fee")
        fee_fa = f"{fmt_toman(int(fee_val))} تومان" if fee_val is not None else "ثبت نشده"
        bday_raw = str(draft.get("birth_date_shamsi") or "").strip()
        bday_fa = to_fa_digits(bday_raw) if bday_raw else "ثبت نشده"

        prefix = f"{notice}\n\n" if notice else ""
        text = (
            f"{prefix}"
            "👁 <b>پیش‌نمایش ثبت شاگرد جدید</b>\n\n"
            f"• <b>نام و نام خانوادگی:</b> {esc(full_name)}\n"
            f"• <b>شماره موبایل:</b> <code>{esc(phone_fa)}</code>\n"
            f"• <b>جنسیت:</b> {esc(gender_fa)}\n"
            f"• <b>نوع عضویت:</b> {esc(mt_fa)}\n"
            f"• <b>تاریخ شروع:</b> {esc(start_fa)}\n"
            f"• <b>تاریخ انقضا:</b> {esc(exp_fa)}{esc(exp_suffix)}\n"
            f"• <b>شهریه:</b> {esc(fee_fa)}\n"
            f"• <b>تاریخ تولد:</b> {esc(bday_fa)}\n\n"
            "در صورت تایید، دکمه «ثبت نهایی» را بزنید:"
        )
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [inline_button("✅ ثبت نهایی", callback_data="c:m_add_confirm", style="success")],
                [
                    inline_button("✏️ ویرایش تاریخ شروع", callback_data="c:m_add_edit_start", style="primary"),
                    inline_button("✏️ ویرایش تاریخ انقضا", callback_data="c:m_add_edit_exp", style="primary"),
                ],
                [inline_button("❌ انصراف", callback_data="c:club_hub", style="danger")],
            ]),
        )
        return {"ok": True, "action": "m_add_preview", "draft": draft}

    async def _coach_m_add_dup_ok(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        return await self._prompt_m_add_gender(chat_id, draft)

    async def _coach_m_add_retry_phone(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        draft.pop("phone", None)
        self._set_state(chat_id, {"step": "m_add_phone", "draft": draft})
        await self.client.send_message(
            chat_id,
            "مرحله ۲ از ۸: لطفاً <b>شماره موبایل</b> صحیح را وارد کنید (مثال: <code>09123456789</code> یا <code>-</code>):",
            reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
        )
        return {"ok": True, "action": "m_add_retry_phone"}

    async def _coach_m_add_set_gender(self, chat_id: int, state: dict[str, Any], gender: str) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        if gender not in ("male", "female"):
            return {"ok": True, "ignored": True}
        draft["gender"] = gender
        return await self._prompt_m_add_membership_type(chat_id, draft)

    async def _coach_m_add_set_membership_type(self, chat_id: int, state: dict[str, Any], mt_code: str) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        if mt_code not in _MEMBERSHIP_TYPE_TITLES:
            return {"ok": True, "ignored": True}
        draft["membership_type"] = mt_code
        return await self._prompt_m_add_start_date(chat_id, draft)

    async def _coach_m_add_set_start_today(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        draft["membership_start_shamsi"] = get_today_shamsi()
        return await self._prompt_m_add_duration(chat_id, draft)

    async def _coach_m_add_prompt_start_custom(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        self._set_state(chat_id, {"step": "m_add_start_custom", "draft": draft})
        await self.client.send_message(
            chat_id,
            "✏️ <b>تاریخ شروع</b> را به صورت شمسی وارد کنید (مثال: <code>1405/01/15</code>):",
            reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
        )
        return {"ok": True, "action": "m_add_prompt_start_custom"}

    async def _coach_m_add_set_duration(self, chat_id: int, state: dict[str, Any], months: int) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        start_sh = str(draft.get("membership_start_shamsi") or get_today_shamsi())
        exp_sh = add_months_shamsi(start_sh, months)
        if not exp_sh:
            start_sh = get_today_shamsi()
            draft["membership_start_shamsi"] = start_sh
            exp_sh = add_months_shamsi(start_sh, months)
        draft["membership_expire_shamsi"] = exp_sh
        draft["duration_months"] = int(months)
        return await self._prompt_m_add_fee(chat_id, draft)

    async def _coach_m_add_prompt_exp_custom(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        self._set_state(chat_id, {"step": "m_add_exp_custom", "draft": draft})
        await self.client.send_message(
            chat_id,
            "✏️ <b>تاریخ انقضا</b> را به صورت شمسی وارد کنید (مثال: <code>1405/02/15</code>):",
            reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
        )
        return {"ok": True, "action": "m_add_prompt_exp_custom"}

    async def _coach_m_add_skip_fee(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        draft["tuition_fee"] = None
        return await self._prompt_m_add_bday(chat_id, draft)

    async def _coach_m_add_skip_bday(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        draft["birth_date_shamsi"] = ""
        return await self._send_m_add_preview(chat_id, draft)

    async def _coach_m_add_edit_date_prompt(self, chat_id: int, state: dict[str, Any], which: str) -> dict[str, Any]:
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)
        if which == "start":
            self._set_state(chat_id, {"step": "m_add_edit_start", "draft": draft})
            cur_fa = to_fa_digits(str(draft.get("membership_start_shamsi") or "-"))
            await self.client.send_message(
                chat_id,
                f"✏️ <b>تاریخ شروع جدید</b> را وارد کنید (فعلی: {esc(cur_fa)}، مثال: <code>1405/01/15</code>):",
                reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "m_add_edit_start_prompt"}
        self._set_state(chat_id, {"step": "m_add_edit_exp", "draft": draft})
        cur_fa = to_fa_digits(str(draft.get("membership_expire_shamsi") or "-"))
        await self.client.send_message(
            chat_id,
            f"✏️ <b>تاریخ انقضای جدید</b> را وارد کنید (فعلی: {esc(cur_fa)}، مثال: <code>1405/02/15</code>):",
            reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
        )
        return {"ok": True, "action": "m_add_edit_exp_prompt"}

    async def _handle_member_add_text(
        self,
        chat_id: int,
        link: dict[str, Any],
        state: dict[str, Any],
        step: str,
        raw_text: str,
    ) -> dict[str, Any]:
        trainer_phone = str(link.get("phone") or "")
        draft = self._get_wizard_draft(state)
        if draft is None:
            return await self._send_wizard_expired(chat_id)

        if step == "m_add_name":
            cleaned = " ".join(str(raw_text or "").split())
            if len(cleaned) < 2 or len(cleaned) > 200:
                await self.client.send_message(
                    chat_id,
                    "❌ لطفاً نام و نام خانوادگی معتبر وارد کنید:",
                    reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
                )
                return {"ok": True, "action": "m_add_invalid_name"}
            parts = cleaned.split(" ", 1)
            draft["first_name"] = parts[0][:120]
            draft["last_name"] = parts[1].strip()[:120] if len(parts) > 1 and parts[1].strip() else "-"
            self._set_state(chat_id, {"step": "m_add_phone", "draft": draft})
            await self.client.send_message(
                chat_id,
                "مرحله ۲ از ۸: <b>شماره موبایل</b> شاگرد را ارسال کنید (مثال: <code>09123456789</code> یا برای بدون شماره <code>-</code>):",
                reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "m_add_prompt_phone"}

        if step == "m_add_phone":
            norm_raw = normalize_digits(raw_text).strip()
            if norm_raw in ("-", "—", "–"):
                m_phone = "-"
            else:
                compact = re.sub(r"[\s\-\u200c()]+", "", norm_raw)
                m_phone = normalize_phone(compact)
                if not m_phone:
                    await self.client.send_message(
                        chat_id,
                        "❌ شماره موبایل معتبر نیست. لطفاً به‌صورت <code>09123456789</code> یا <code>-</code> وارد کنید:",
                        reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
                    )
                    return {"ok": True, "action": "m_add_invalid_phone"}
            draft["phone"] = m_phone
            if m_phone != "-":
                existing = self.db.find_coach_member_by_phone(trainer_phone, m_phone)
                if existing:
                    ex_name = esc(self._member_display_name(existing))
                    self._set_state(chat_id, {"step": "m_add_dup_confirm", "draft": draft})
                    await self.client.send_message(
                        chat_id,
                        f"⚠️ این شماره موبایل (<code>{esc(to_fa_digits(m_phone))}</code>) قبلاً برای "
                        f"<b>{ex_name}</b> ثبت شده است.\n\n"
                        "می‌خواهید با همین شماره ادامه دهید یا آن را اصلاح کنید؟",
                        reply_markup=inline_keyboard([
                            [inline_button("✅ ادامه با شماره تکراری", callback_data="c:m_add_dup_ok", style="success")],
                            [inline_button("✏️ اصلاح شماره", callback_data="c:m_add_retry_phone", style="primary")],
                            [inline_button("❌ انصراف", callback_data="c:club_hub")],
                        ]),
                    )
                    return {"ok": True, "action": "m_add_dup_warning", "phone": m_phone}
            return await self._prompt_m_add_gender(chat_id, draft)

        if step in ("m_add_start_custom", "m_add_edit_start"):
            if not is_valid_shamsi(raw_text):
                await self.client.send_message(
                    chat_id,
                    "❌ تاریخ شمسی معتبر نیست. لطفاً با قالب <code>1405/01/15</code> وارد کنید:",
                    reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
                )
                return {"ok": True, "action": "m_add_invalid_start"}
            norm_start = format_shamsi(raw_text)
            draft["membership_start_shamsi"] = norm_start
            if step == "m_add_start_custom":
                return await self._prompt_m_add_duration(chat_id, draft)
            dur_months = draft.get("duration_months")
            if dur_months in (1, 3, 6):
                new_exp = add_months_shamsi(norm_start, int(dur_months))
                if new_exp:
                    draft["membership_expire_shamsi"] = new_exp
                notice = (
                    f"✅ تاریخ شروع به <b>{to_fa_digits(norm_start)}</b> تغییر یافت و تاریخ انقضا بر اساس دوره "
                    f"<b>{to_fa_digits(dur_months)} ماهه</b> روی <b>{to_fa_digits(new_exp)}</b> به‌روزرسانی شد."
                )
            else:
                cur_exp = str(draft.get("membership_expire_shamsi") or "")
                extra_warn = ""
                if cur_exp and is_valid_shamsi(cur_exp):
                    if shamsi_to_gregorian(cur_exp) < shamsi_to_gregorian(norm_start):
                        extra_warn = " (توجه: تاریخ انقضای فعلی قبل از تاریخ شروع جدید است!)"
                notice = (
                    f"✅ تاریخ شروع به <b>{to_fa_digits(norm_start)}</b> تغییر یافت؛ "
                    f"تاریخ انقضای دلخواه بدون تغییر ماند.{extra_warn}"
                )
            return await self._send_m_add_preview(chat_id, draft, notice=notice)

        if step in ("m_add_exp_custom", "m_add_edit_exp"):
            if not is_valid_shamsi(raw_text):
                await self.client.send_message(
                    chat_id,
                    "❌ تاریخ شمسی معتبر نیست. لطفاً با قالب <code>1405/02/15</code> وارد کنید:",
                    reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
                )
                return {"ok": True, "action": "m_add_invalid_exp"}
            norm_exp = format_shamsi(raw_text)
            start_sh = str(draft.get("membership_start_shamsi") or "")
            if start_sh and is_valid_shamsi(start_sh):
                if shamsi_to_gregorian(norm_exp) < shamsi_to_gregorian(start_sh):
                    await self.client.send_message(
                        chat_id,
                        f"❌ تاریخ انقضا نمی‌تواند قبل از تاریخ شروع (<b>{to_fa_digits(start_sh)}</b>) باشد:",
                        reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data="c:club_hub")]]),
                    )
                    return {"ok": True, "action": "m_add_exp_before_start"}
            draft["membership_expire_shamsi"] = norm_exp
            draft["duration_months"] = None
            if step == "m_add_exp_custom":
                return await self._prompt_m_add_fee(chat_id, draft)
            return await self._send_m_add_preview(
                chat_id,
                draft,
                notice=f"✅ تاریخ انقضا به <b>{to_fa_digits(norm_exp)}</b> تغییر یافت.",
            )

        if step == "m_add_fee":
            cleaned = normalize_digits(raw_text)
            for tok in ("تومان", "تومن", "ریال", ",", "،", " ", "\u200c", "_"):
                cleaned = cleaned.replace(tok, "")
            if not cleaned.isdigit():
                await self.client.send_message(
                    chat_id,
                    "❌ مبلغ شهریه معتبر نیست. فقط عدد تومان را وارد کنید یا «رد کردن» را بزنید:",
                    reply_markup=inline_keyboard([
                        [inline_button("⏭️ رد کردن", callback_data="c:m_add_fee_skip", style="primary")],
                        [inline_button("❌ انصراف", callback_data="c:club_hub")],
                    ]),
                )
                return {"ok": True, "action": "m_add_invalid_fee"}
            fee_val = int(cleaned)
            if fee_val > 500_000_000:
                await self.client.send_message(
                    chat_id,
                    "❌ مبلغ شهریه بسیار بزرگ است. لطفاً عدد صحیح به تومان وارد کنید:",
                    reply_markup=inline_keyboard([
                        [inline_button("⏭️ رد کردن", callback_data="c:m_add_fee_skip", style="primary")],
                        [inline_button("❌ انصراف", callback_data="c:club_hub")],
                    ]),
                )
                return {"ok": True, "action": "m_add_invalid_fee"}
            draft["tuition_fee"] = fee_val
            return await self._prompt_m_add_bday(chat_id, draft)

        if step == "m_add_bday":
            if not is_valid_shamsi(raw_text):
                await self.client.send_message(
                    chat_id,
                    "❌ تاریخ تولد معتبر نیست. با قالب <code>1375/05/12</code> وارد کنید یا «رد کردن» را بزنید:",
                    reply_markup=inline_keyboard([
                        [inline_button("⏭️ رد کردن", callback_data="c:m_add_bday_skip", style="primary")],
                        [inline_button("❌ انصراف", callback_data="c:club_hub")],
                    ]),
                )
                return {"ok": True, "action": "m_add_invalid_bday"}
            draft["birth_date_shamsi"] = format_shamsi(raw_text)
            return await self._send_m_add_preview(chat_id, draft)

        return await self._send_wizard_expired(chat_id)

    async def _coach_m_add_confirm(self, chat_id: int, link: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
        if str(state.get("step") or "") != "m_add_preview":
            return await self._send_wizard_expired(chat_id)
        draft = self._get_wizard_draft(state)
        if not draft or not draft.get("first_name"):
            return await self._send_wizard_expired(chat_id)

        trainer_phone = str(link.get("phone") or "")
        self._clear_state(chat_id)

        payload = {
            "first_name": draft.get("first_name", ""),
            "last_name": draft.get("last_name", "-"),
            "phone": draft.get("phone", "-"),
            "gender": draft.get("gender", "male"),
            "membership_type": draft.get("membership_type", "12_sessions"),
            "membership_start_shamsi": draft.get("membership_start_shamsi") or get_today_shamsi(),
            "membership_expire_shamsi": draft.get("membership_expire_shamsi") or "",
            "tuition_fee": draft.get("tuition_fee"),
            "birth_date_shamsi": draft.get("birth_date_shamsi") or "",
        }
        try:
            created = self.db.create_coach_member_from_telegram(trainer_phone, payload)
        except Exception as exc:
            logger.warning("Failed creating member from telegram for %s: %s", trainer_phone, exc)
            await self.client.send_message(
                chat_id,
                "❌ ثبت شاگرد با خطا مواجه شد. لطفاً دوباره تلاش کنید.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "m_add_error"}

        full_name = self._member_display_name(created)
        member_phone = str(created.get("phone") or "-")
        settings = self.db.get_coach_auto_sms_settings(trainer_phone) or {}
        sms_acc = self.db.get_sms_account(trainer_phone) or {}
        gym_name = (
            str(settings.get("gym_name") or "").strip()
            or str(sms_acc.get("gym_name") or "").strip()
            or "باشگاه نِمو"
        )
        trainer_name = (
            str(settings.get("trainer_name") or "").strip()
            or str(link.get("full_name") or "").strip()
            or str(sms_acc.get("trainer_name") or "").strip()
            or "مربی"
        )

        welcome_line = ""
        welcome_sent = False
        welcome_low_credit = False
        clean_recipient = normalize_phone(member_phone) if member_phone != "-" else ""

        if settings.get("welcome_enabled") and clean_recipient and self._sms_dispatcher is not None:
            try:
                sms_res = await self._sms_dispatcher(
                    trainer_phone,
                    clean_recipient,
                    template_id=WELCOME_TEMPLATE_ID,
                    parameters=[
                        {"name": "NAME", "value": full_name},
                        {"name": "GYM", "value": gym_name},
                    ],
                    trainer_name=trainer_name,
                    member_name=full_name,
                    msg_type="welcome",
                )
            except Exception as exc:
                logger.warning("Welcome SMS error for %s -> %s: %s", trainer_phone, clean_recipient, exc)
                welcome_line = f"⚠️ ارسال پیامک خوش‌آمدگویی با خطا مواجه شد: {esc(str(exc))}"
            else:
                rem = int((sms_res or {}).get("remaining") or 0)
                if isinstance(sms_res, dict) and sms_res.get("success"):
                    welcome_sent = True
                    welcome_line = (
                        f"📩 پیامک خوش‌آمدگویی با موفقیت ارسال شد.\n"
                        f"• موجودی باقی‌مانده پیامک: <b>{fmt_toman(rem)} عدد</b>"
                    )
                elif isinstance(sms_res, dict) and sms_res.get("low_credit"):
                    welcome_low_credit = True
                    welcome_line = (
                        "⚠️ شاگرد ثبت شد، اما <b>پیامک خوش‌آمدگویی</b> به دلیل کمبود اعتبار ارسال نشد.\n"
                        f"• موجودی فعلی پیامک: <b>{fmt_toman(rem)} عدد</b>"
                    )
                else:
                    detail = str((sms_res or {}).get("detail") or "خطای نامشخص")
                    welcome_line = f"⚠️ پیامک خوش‌آمدگویی ارسال نشد: {esc(detail)}"
        elif settings.get("welcome_enabled") and not clean_recipient:
            welcome_line = "ℹ️ به دلیل ثبت نشدن شماره موبایل، پیامک خوش‌آمدگویی ارسال نشد."
        elif settings.get("welcome_enabled") and self._sms_dispatcher is None:
            welcome_line = "ℹ️ سرویس ارسال پیامک خوش‌آمدگویی در دسترس نیست."
        else:
            welcome_line = "ℹ️ پیامک خوش‌آمدگویی در تنظیمات غیرفعال است."

        rows: list[list[dict[str, Any]]] = []
        if welcome_low_credit:
            rows.append([inline_button("💬 شارژ سریع پیامک", callback_data="c:sms_menu", style="success")])
        rows.append([inline_button("➕ ثبت شاگرد جدید", callback_data="c:m_add", style="success")])
        rows.append([inline_button("🔙 بازگشت", callback_data="c:club_hub")])

        text = (
            "✅ <b>شاگرد جدید با موفقیت ثبت شد!</b>\n\n"
            f"• <b>نام:</b> {esc(full_name)}\n"
            f"• <b>شروع:</b> {to_fa_digits(str(created.get('membership_start_shamsi') or '-'))}\n"
            f"• <b>انقضا:</b> {to_fa_digits(str(created.get('membership_expire_shamsi') or '-'))}\n\n"
            f"{welcome_line}"
        )
        await self.client.send_message(chat_id, text, reply_markup=inline_keyboard(rows))
        return {
            "ok": True,
            "action": "m_add_confirmed",
            "sync_uid": created.get("sync_uid"),
            "welcome_sent": welcome_sent,
            "welcome_low_credit": welcome_low_credit,
        }

    async def _coach_auto_sms_menu(self, chat_id: int, phone: str) -> dict[str, Any]:
        settings = self.db.get_coach_auto_sms_settings(phone) or {}
        sms_acc = self.db.get_sms_account(phone) or {}
        w_on = bool(settings.get("welcome_enabled"))
        b_on = bool(settings.get("birthday_enabled"))
        t_on = bool(settings.get("tuition_enabled"))
        days_ahead = max(0, min(3, int(settings.get("tuition_days_ahead") if settings.get("tuition_days_ahead") is not None else 1)))
        send_hour = max(7, min(21, int(settings.get("send_hour_tehran") if settings.get("send_hour_tehran") is not None else 9)))
        gym_name = (
            str(settings.get("gym_name") or "").strip()
            or str(sms_acc.get("gym_name") or "").strip()
            or "ثبت نشده"
        )

        st_lbl = lambda flag: "✅ فعال" if flag else "⚪ غیرفعال"
        text = (
            "⚙️ <b>تنظیمات پیامک خودکار</b>\n\n"
            f"• <b>خوش‌آمدگویی ثبت‌نام:</b> {st_lbl(w_on)}\n"
            f"• <b>تبریک تولد:</b> {st_lbl(b_on)}\n"
            f"• <b>یادآوری تمدید شهریه:</b> {st_lbl(t_on)}\n"
            f"• <b>زمان یادآوری شهریه:</b> {self._days_ahead_label(days_ahead)}\n"
            f"• <b>ساعت ارسال روزانه (تهران):</b> {self._hour_label(send_hour)}\n"
            f"• <b>نام باشگاه:</b> {esc(gym_name)}\n\n"
            "برای تغییر فوری هر مورد، دکمه مربوطه را لمس کنید:"
        )
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [inline_button(f"خوش‌آمدگویی: {st_lbl(w_on)}", callback_data="c:as_tog:welcome", style="success" if w_on else None)],
                [inline_button(f"تبریک تولد: {st_lbl(b_on)}", callback_data="c:as_tog:birthday", style="success" if b_on else None)],
                [inline_button(f"یادآوری شهریه: {st_lbl(t_on)}", callback_data="c:as_tog:tuition", style="success" if t_on else None)],
                [
                    inline_button("📅 روز یادآوری شهریه", callback_data="c:as_days_menu", style="primary"),
                    inline_button("🕘 ساعت ارسال روزانه", callback_data="c:as_hour_menu", style="primary"),
                ],
                [inline_button("🔙 بازگشت", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "as_menu", "settings": settings}

    async def _coach_auto_sms_toggle(self, chat_id: int, phone: str, key: str) -> dict[str, Any]:
        field_map = {
            "welcome": "welcome_enabled",
            "birthday": "birthday_enabled",
            "tuition": "tuition_enabled",
        }
        field = field_map.get(key)
        if not field:
            return {"ok": True, "ignored": True}
        cur = self.db.get_coach_auto_sms_settings(phone) or {}
        new_val = not bool(cur.get(field))
        self.db.upsert_coach_auto_sms_settings(phone, {field: new_val}, force=True)
        return await self._coach_auto_sms_menu(chat_id, phone)

    async def _coach_auto_sms_days_menu(self, chat_id: int, phone: str) -> dict[str, Any]:
        settings = self.db.get_coach_auto_sms_settings(phone) or {}
        cur_days = max(0, min(3, int(settings.get("tuition_days_ahead") if settings.get("tuition_days_ahead") is not None else 1)))

        def _btn(d: int, lbl: str) -> dict[str, Any]:
            active = d == cur_days
            return inline_button(
                f"{'✅ ' if active else ''}{lbl}",
                callback_data=f"c:as_days:{d}",
                style="success" if active else None,
            )

        await self.client.send_message(
            chat_id,
            "📅 <b>زمان ارسال یادآوری شهریه</b>\n\n"
            f"تنظیم فعلی: <b>{self._days_ahead_label(cur_days)}</b>\n"
            "گزینه مورد نظر را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [_btn(0, "روز انقضا"), _btn(1, "۱ روز قبل")],
                [_btn(2, "۲ روز قبل"), _btn(3, "۳ روز قبل")],
                [inline_button("🔙 بازگشت", callback_data="c:as_menu")],
            ]),
        )
        return {"ok": True, "action": "as_days_menu", "current_days": cur_days}

    async def _coach_auto_sms_set_days(self, chat_id: int, phone: str, days: int) -> dict[str, Any]:
        self.db.upsert_coach_auto_sms_settings(phone, {"tuition_days_ahead": int(days)}, force=True)
        return await self._coach_auto_sms_menu(chat_id, phone)

    async def _coach_auto_sms_hour_menu(self, chat_id: int, phone: str) -> dict[str, Any]:
        settings = self.db.get_coach_auto_sms_settings(phone) or {}
        cur_hour = max(7, min(21, int(settings.get("send_hour_tehran") if settings.get("send_hour_tehran") is not None else 9)))
        rows: list[list[dict[str, Any]]] = []
        hours = list(range(7, 22))
        for i in range(0, len(hours), 5):
            row: list[dict[str, Any]] = []
            for h in hours[i : i + 5]:
                active = h == cur_hour
                row.append(
                    inline_button(
                        f"{'✅ ' if active else ''}{self._hour_label(h)}",
                        callback_data=f"c:as_hour:{h}",
                        style="success" if active else None,
                    )
                )
            rows.append(row)
        rows.append([inline_button("🔙 بازگشت", callback_data="c:as_menu")])
        await self.client.send_message(
            chat_id,
            "🕘 <b>ساعت ارسال روزانه پیامک‌های خودکار (به وقت تهران)</b>\n\n"
            f"ساعت فعلی: <b>{self._hour_label(cur_hour)}</b>\n"
            "ساعت دلخواه را انتخاب کنید:",
            reply_markup=inline_keyboard(rows),
        )
        return {"ok": True, "action": "as_hour_menu", "current_hour": cur_hour}

    async def _coach_auto_sms_set_hour(self, chat_id: int, phone: str, hour: int) -> dict[str, Any]:
        self.db.upsert_coach_auto_sms_settings(phone, {"send_hour_tehran": int(hour)}, force=True)
        return await self._coach_auto_sms_menu(chat_id, phone)

    async def _coach_member_stats(self, chat_id: int, phone: str) -> dict[str, Any]:
        members = self.db.list_coach_members(phone, include_deleted=False)
        stats = self._classify_coach_members(members)
        text = (
            f"📋 <b>آمار و لیست‌های فوری باشگاه</b> ({to_fa_digits(stats['today_shamsi'])})\n\n"
            f"• <b>کل شاگردان:</b> {to_fa_digits(stats['total'])} نفر\n"
            f"• <b>فعال:</b> {to_fa_digits(stats['active'])} نفر\n"
            f"• <b>در آستانه انقضا (تا ۵ روز):</b> {to_fa_digits(len(stats['soon']))} نفر\n"
            f"• <b>منقضی‌شده:</b> {to_fa_digits(len(stats['expired']))} نفر\n"
            f"• <b>بایگانی‌شده:</b> {to_fa_digits(stats['archived'])} نفر\n"
            f"• <b>تولدهای امروز و این هفته:</b> {to_fa_digits(len(stats['bday']))} نفر"
        )
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [inline_button("⏳ در آستانه انقضا", callback_data="c:m_list:soon", style="primary")],
                [inline_button("🔴 منقضی‌شده‌ها", callback_data="c:m_list:expired", style="danger")],
                [inline_button("🎂 تولدهای امروز و هفته", callback_data="c:m_list:bday", style="success")],
                [inline_button("🔙 بازگشت", callback_data="c:club_hub")],
            ]),
        )
        return {
            "ok": True,
            "action": "m_stats",
            "total": stats["total"],
            "active": stats["active"],
            "soon_count": len(stats["soon"]),
            "expired_count": len(stats["expired"]),
            "archived": stats["archived"],
            "bday_count": len(stats["bday"]),
        }

    async def _coach_member_list(self, chat_id: int, phone: str, kind: str) -> dict[str, Any]:
        if kind not in ("soon", "expired", "bday"):
            return {"ok": True, "ignored": True}
        members = self.db.list_coach_members(phone, include_deleted=False)
        stats = self._classify_coach_members(members)
        items: list[tuple[int, dict[str, Any]]] = stats[kind]

        titles = {
            "soon": "⏳ <b>شاگردان در آستانه انقضا (۰ تا ۵ روز)</b>",
            "expired": "🔴 <b>شاگردان منقضی‌شده</b>",
            "bday": "🎂 <b>تولدهای امروز و این هفته</b>",
        }
        empty_msgs = {
            "soon": "شاگردی در آستانه انقضا وجود ندارد ✅",
            "expired": "شاگرد منقضی‌شده‌ای وجود ندارد ✅",
            "bday": "تولدی در ۷ روز آینده ثبت نشده است.",
        }

        if not items:
            text = f"{titles[kind]}\n\n{empty_msgs[kind]}"
        else:
            lines = [f"{titles[kind]} ({to_fa_digits(len(items))} نفر)\n"]
            for idx, (delta, m) in enumerate(items[:20], start=1):
                name = esc(self._member_display_name(m))
                mp = str(m.get("phone") or "-")
                mp_fa = esc(to_fa_digits(mp)) if mp != "-" else "بدون شماره"
                if kind == "soon":
                    when = "امروز" if delta == 0 else f"{to_fa_digits(delta)} روز مانده"
                    exp_fa = to_fa_digits(str(m.get("membership_expire_shamsi") or "-"))
                    lines.append(f"{to_fa_digits(idx)}. <b>{name}</b> — {when} ({esc(exp_fa)}) | <code>{mp_fa}</code>")
                elif kind == "expired":
                    if delta == -999:
                        detail = "بدون تاریخ انقضا"
                    else:
                        detail = f"{to_fa_digits(abs(delta))} روز گذشته"
                    exp_fa = to_fa_digits(str(m.get("membership_expire_shamsi") or "-"))
                    lines.append(f"{to_fa_digits(idx)}. <b>{name}</b> — {detail} ({esc(exp_fa)}) | <code>{mp_fa}</code>")
                else:
                    when = "امروز 🎉" if delta == 0 else f"{to_fa_digits(delta)} روز دیگر"
                    bday_fa = to_fa_digits(str(m.get("birth_date_shamsi") or "-"))
                    lines.append(f"{to_fa_digits(idx)}. <b>{name}</b> — {when} ({esc(bday_fa)}) | <code>{mp_fa}</code>")
            if len(items) > 20:
                lines.append(f"\n… و {to_fa_digits(len(items) - 20)} نفر دیگر (مجموع: {to_fa_digits(len(items))} نفر)")
            text = "\n".join(lines)

        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [inline_button("📋 بازگشت به آمار باشگاه", callback_data="c:m_stats", style="primary")],
                [inline_button("🔙 بازگشت", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": f"m_list_{kind}", "count": len(items)}

    async def _coach_sms_retry_today(self, chat_id: int, phone: str) -> dict[str, Any]:
        if self._sms_dispatcher is None:
            await self.client.send_message(
                chat_id,
                "⚠️ سرویس ارسال پیامک در دسترس نیست. لطفاً کمی بعد دوباره تلاش کنید.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "sms_retry_today", "success": False, "detail": "missing_dispatcher"}
        try:
            res = await run_auto_sms_check_for_trainer(
                self.db,
                self._sms_dispatcher,
                phone,
                force_now=True,
                retry_failed=True,
                bot_service=self,
            )
        except Exception as exc:
            logger.warning("Retry failed auto-SMS error for %s: %s", phone, exc)
            await self.client.send_message(
                chat_id,
                f"❌ ارسال مجدد پیامک‌های امروز با خطا مواجه شد: {esc(str(exc))}",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "sms_retry_today", "success": False, "detail": str(exc)}

        bday_s = int(res.get("birthday_sent") or 0)
        tuition_s = int(res.get("tuition_sent") or 0)
        fail_low = int(res.get("failed_low_credit") or 0)
        fail_err = int(res.get("failed_error") or 0)
        rem = int(res.get("remaining") or 0)

        rows: list[list[dict[str, Any]]] = []
        if fail_low > 0:
            header = "⚠️ <b>هنوز برخی پیامک‌ها به دلیل کمبود اعتبار ارسال نشدند</b>"
            rows.append([inline_button("💬 شارژ سریع پیامک", callback_data="c:sms_menu", style="success")])
            rows.append([inline_button("🔄 تلاش مجدد", callback_data="c:sms_retry_today", style="primary")])
        elif bday_s + tuition_s > 0:
            header = "✅ <b>ارسال مجدد پیامک‌های جاافتاده امروز انجام شد</b>"
        elif res.get("reason") == "disabled":
            header = "ℹ️ پیامک‌های خودکار تولد و یادآوری شهریه غیرفعال هستند."
        else:
            header = "ℹ️ پیامک جاافتاده‌ای برای ارسال مجدد امروز وجود ندارد."
        rows.append([inline_button("🔙 بازگشت", callback_data="c:club_hub")])

        lines = [
            header,
            "",
            f"• تبریک تولد ارسال‌شده: <b>{to_fa_digits(bday_s)}</b>",
            f"• یادآوری شهریه ارسال‌شده: <b>{to_fa_digits(tuition_s)}</b>",
            f"• ناموفق به‌دلیل کمبود اعتبار: <b>{to_fa_digits(fail_low)}</b>",
        ]
        if fail_err > 0:
            lines.append(f"• خطای ارسال: <b>{to_fa_digits(fail_err)}</b>")
        lines.append(f"• موجودی فعلی پیامک: <b>{fmt_toman(rem)} عدد</b>")

        await self.client.send_message(chat_id, "\n".join(lines), reply_markup=inline_keyboard(rows))
        return {"ok": True, "action": "sms_retry_today", **res}

    # ------------- PHASE 2: SEARCH, MANAGEMENT & URGENT BROADCAST -------------

    @staticmethod
    def _sanitize_sms_param(raw: Any, fallback: str = "-", max_len: int = 120) -> str:
        text = " ".join(str(raw if raw is not None else "").split()).strip()
        if not text:
            return fallback
        return text[:max_len]

    @staticmethod
    def _render_holiday_sms_text(gym_name: str, date_shamsi: str, reason: str) -> str:
        return (
            f"ورزشکار محترم باشگاه {gym_name}، به اطلاع می‌رساند باشگاه در تاریخ "
            f"{date_shamsi} به علت {reason} تعطیل می‌باشد."
        )

    @staticmethod
    def _render_hours_sms_text(gym_name: str, days: str, women: str, men: str, note: str) -> str:
        return (
            f"ورزشکار محترم، زمان‌بندی جدید سانس‌های باشگاه ورزشی {gym_name}:\n"
            f"روزها: {days}\n"
            f"بانوان: {women}\n"
            f"آقایان: {men}\n"
            f"توضیحات: {note}"
        )

    @staticmethod
    def _make_member_cb_ref(sync_uid: str, uid_refs: dict[str, str]) -> str:
        uid = str(sync_uid or "").strip()
        if len(uid.encode("utf-8")) <= 48:
            return uid
        import hashlib

        short = "r_" + hashlib.sha256(uid.encode("utf-8")).hexdigest()[:12]
        uid_refs[short] = uid
        return short

    @staticmethod
    def _resolve_member_cb_ref(ref: str, state: dict[str, Any]) -> str:
        clean_ref = str(ref or "").strip()
        uid_refs = state.get("uid_refs") if isinstance(state, dict) else None
        if isinstance(uid_refs, dict) and clean_ref in uid_refs:
            return str(uid_refs[clean_ref])
        return clean_ref

    @staticmethod
    def _member_status_badge(member: dict[str, Any]) -> tuple[str, str, int]:
        st_raw = str(member.get("status") or "").strip().lower()
        if st_raw == "archived":
            return "archived", "آرشیو", -999
        exp_raw = str(member.get("membership_expire_shamsi") or "").strip()
        if exp_raw and is_valid_shamsi(exp_raw):
            d_left = days_until_expire(exp_raw, tehran_now().date())
            if d_left < 0:
                return "expired", "منقضی", d_left
            if d_left <= 5:
                return "soon", "در آستانه انقضا", d_left
            return "active", "فعال", d_left
        return "expired", "منقضی", -999

    def _get_club_gym_and_trainer(self, trainer_phone: str, link: dict[str, Any]) -> tuple[str, str]:
        settings = self.db.get_coach_auto_sms_settings(trainer_phone) or {}
        sms_acc = self.db.get_sms_account(trainer_phone) or {}
        gym_name = (
            str(settings.get("gym_name") or "").strip()
            or str(sms_acc.get("gym_name") or "").strip()
            or "باشگاه نِمو"
        )
        trainer_name = (
            str(settings.get("trainer_name") or "").strip()
            or str(link.get("full_name") or "").strip()
            or str(sms_acc.get("trainer_name") or "").strip()
            or "مربی"
        )
        return gym_name, trainer_name

    def _get_club_broadcast_recipients(self, trainer_phone: str) -> list[dict[str, str]]:
        today_g = tehran_now().date()
        members = self.db.list_coach_members(trainer_phone, include_deleted=False)
        recipients: list[dict[str, str]] = []
        seen_phones: set[str] = set()
        for m in members:
            if str(m.get("status") or "").strip().lower() == "archived":
                continue
            exp_raw = str(m.get("membership_expire_shamsi") or "").strip()
            if not exp_raw or not is_valid_shamsi(exp_raw) or not is_membership_active(exp_raw, today_g):
                continue
            raw_p = str(m.get("phone") or "").strip()
            if not raw_p or raw_p == "-":
                continue
            norm_p = normalize_phone(raw_p)
            if not norm_p or norm_p in seen_phones:
                continue
            seen_phones.add(norm_p)
            recipients.append({
                "phone": norm_p,
                "name": self._member_display_name(m),
                "sync_uid": str(m.get("sync_uid") or ""),
            })
        return recipients

    @staticmethod
    def _parse_tuition_amount(raw_text: str) -> Optional[int]:
        cleaned = normalize_digits(raw_text)
        for tok in ("تومان", "تومن", "ریال", ",", "،", " ", "\u200c", "_"):
            cleaned = cleaned.replace(tok, "")
        if not cleaned or not cleaned.isdigit():
            return None
        val = int(cleaned)
        if val < 0 or val > 500_000_000:
            return None
        return val

    async def _send_member_card(
        self,
        chat_id: int,
        trainer_phone: str,
        member: dict[str, Any],
        *,
        notice: str = "",
        uid_refs: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        refs = dict(uid_refs) if isinstance(uid_refs, dict) else {}
        uid = str(member.get("sync_uid") or "")
        ref = self._make_member_cb_ref(uid, refs)
        if refs:
            self._set_state(chat_id, {"uid_refs": refs})
        else:
            self._clear_state(chat_id)

        full_name = self._member_display_name(member)
        m_phone = str(member.get("phone") or "-").strip() or "-"
        phone_fa = to_fa_digits(m_phone) if m_phone != "-" else "ثبت نشده"
        gender_fa = _GENDER_TITLES.get(str(member.get("gender") or "male"), "آقا")
        mt_raw = str(member.get("membership_type") or "12_sessions")
        mt_fa = _MEMBERSHIP_TYPE_TITLES.get(mt_raw, mt_raw)
        start_raw = str(member.get("membership_start_shamsi") or "").strip()
        start_fa = to_fa_digits(start_raw) if start_raw else "ثبت نشده"
        exp_raw = str(member.get("membership_expire_shamsi") or "").strip()
        exp_fa = to_fa_digits(exp_raw) if exp_raw else "ثبت نشده"
        bday_raw = str(member.get("birth_date_shamsi") or "").strip()
        bday_fa = to_fa_digits(bday_raw) if bday_raw else "ثبت نشده"
        fee_raw = member.get("tuition_fee")
        fee_fa = (
            f"{fmt_toman(int(round(float(fee_raw))))} تومان"
            if fee_raw is not None and float(fee_raw) > 0
            else "ثبت نشده"
        )
        st_code, st_label, d_left = self._member_status_badge(member)
        st_emoji = {"active": "🟢", "soon": "🟡", "expired": "🔴", "archived": "📦"}.get(st_code, "⚪")
        days_note = ""
        if st_code in ("active", "soon") and d_left >= 0:
            days_note = " (امروز)" if d_left == 0 else f" ({to_fa_digits(d_left)} روز مانده)"
        elif st_code == "expired" and d_left != -999:
            days_note = f" ({to_fa_digits(abs(d_left))} روز گذشته)"

        is_archived = st_code == "archived"
        arch_label = "♻️ خروج از آرشیو" if is_archived else "📦 آرشیو"
        prefix = f"{notice}\n\n" if notice else ""
        text = (
            f"{prefix}"
            f"👤 <b>کارت شاگرد: {esc(full_name)}</b>\n\n"
            f"• <b>شماره موبایل:</b> <code>{esc(phone_fa)}</code>\n"
            f"• <b>جنسیت:</b> {esc(gender_fa)}\n"
            f"• <b>نوع عضویت:</b> {esc(mt_fa)}\n"
            f"• <b>تاریخ تولد:</b> {esc(bday_fa)}\n"
            f"• <b>تاریخ شروع:</b> {esc(start_fa)}\n"
            f"• <b>تاریخ انقضا:</b> {esc(exp_fa)}\n"
            f"• <b>شهریه:</b> {esc(fee_fa)}\n"
            f"• <b>وضعیت:</b> {st_emoji} <b>{esc(st_label)}</b>{esc(days_note)}"
        )
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [inline_button("💰 تمدید ۱ ماهه شهریه", callback_data=f"c:m_ren:{ref}", style="success")],
                [
                    inline_button(arch_label, callback_data=f"c:m_arch:{ref}"),
                    inline_button("✏️ ویرایش سریع", callback_data=f"c:m_edit:{ref}", style="primary"),
                ],
                [
                    inline_button("🔍 جستجوی جدید", callback_data="c:m_search"),
                    inline_button("🔙 بازگشت", callback_data="c:club_hub"),
                ],
            ]),
        )
        return {
            "ok": True,
            "action": "m_card",
            "sync_uid": uid,
            "status": st_code,
            "status_label": st_label,
        }

    async def _coach_m_search_prompt(self, chat_id: int) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "m_search_q"})
        await self.client.send_message(
            chat_id,
            "🔍 <b>جستجو و مدیریت شاگرد</b>\n\n"
            "نام، نام خانوادگی یا بخشی از شماره موبایل شاگرد را ارسال کنید:",
            reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
        )
        return {"ok": True, "action": "m_search_prompt"}

    async def _coach_m_card(
        self, chat_id: int, trainer_phone: str, state: dict[str, Any], ref: str
    ) -> dict[str, Any]:
        uid = self._resolve_member_cb_ref(ref, state)
        member = self.db.get_coach_member_by_uid(trainer_phone, uid)
        if not member:
            self._clear_state(chat_id)
            await self.client.send_message(
                chat_id,
                "⚠️ شاگرد مورد نظر یافت نشد یا حذف شده است.",
                reply_markup=inline_keyboard([
                    [inline_button("🔍 جستجوی جدید", callback_data="c:m_search", style="primary")],
                    [inline_button("🔙 بازگشت", callback_data="c:club_hub")],
                ]),
            )
            return {"ok": True, "action": "m_not_found"}
        refs = state.get("uid_refs") if isinstance(state.get("uid_refs"), dict) else {}
        return await self._send_member_card(chat_id, trainer_phone, member, uid_refs=refs)

    async def _coach_m_renew_prompt(
        self, chat_id: int, trainer_phone: str, state: dict[str, Any], ref: str
    ) -> dict[str, Any]:
        uid = self._resolve_member_cb_ref(ref, state)
        member = self.db.get_coach_member_by_uid(trainer_phone, uid)
        if not member:
            return await self._coach_m_card(chat_id, trainer_phone, state, ref)

        refs = dict(state.get("uid_refs")) if isinstance(state.get("uid_refs"), dict) else {}
        cb_ref = self._make_member_cb_ref(uid, refs)
        today_sh = get_today_shamsi()
        exp_raw = str(member.get("membership_expire_shamsi") or "").strip()
        d_left = days_until_expire(exp_raw, tehran_now().date()) if (exp_raw and is_valid_shamsi(exp_raw)) else -999
        base = format_shamsi(exp_raw) if d_left >= 0 else today_sh
        new_exp = add_months_shamsi(base, 1)
        cur_fee = int(round(float(member.get("tuition_fee") or 0)))

        new_state: dict[str, Any] = {"step": "m_ren_amount", "sync_uid": uid}
        if refs:
            new_state["uid_refs"] = refs
        self._set_state(chat_id, new_state)

        rows: list[list[dict[str, Any]]] = []
        if cur_fee > 0:
            rows.append([
                inline_button(
                    f"✅ تایید مبلغ فعلی ({fmt_toman(cur_fee)} تومان)",
                    callback_data=f"c:m_ren_def:{cb_ref}",
                    style="success",
                )
            ])
        rows.append([inline_button("⏭️ تمدید بدون ثبت مبلغ", callback_data=f"c:m_ren_skip:{cb_ref}")])
        rows.append([inline_button("🔙 انصراف", callback_data=f"c:m_card:{cb_ref}")])

        full_name = self._member_display_name(member)
        await self.client.send_message(
            chat_id,
            f"💰 <b>تمدید ۱ ماهه شهریه — {esc(full_name)}</b>\n\n"
            f"• تاریخ انقضای جدید: <b>{to_fa_digits(new_exp)}</b>\n\n"
            "مبلغ پرداختی را به تومان وارد کنید یا یکی از گزینه‌های زیر را انتخاب نمایید:",
            reply_markup=inline_keyboard(rows),
        )
        return {"ok": True, "action": "m_ren_prompt", "sync_uid": uid, "new_expire_shamsi": new_exp}

    async def _execute_member_renewal(
        self,
        chat_id: int,
        trainer_phone: str,
        sync_uid: str,
        amount: int,
        *,
        uid_refs: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        member = self.db.get_coach_member_by_uid(trainer_phone, sync_uid)
        if not member:
            await self.client.send_message(
                chat_id,
                "⚠️ شاگرد مورد نظر یافت نشد یا حذف شده است.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "m_not_found"}

        today_sh = get_today_shamsi()
        exp_raw = str(member.get("membership_expire_shamsi") or "").strip()
        d_left = days_until_expire(exp_raw, tehran_now().date()) if (exp_raw and is_valid_shamsi(exp_raw)) else -999
        base = format_shamsi(exp_raw) if d_left >= 0 else today_sh
        new_exp = add_months_shamsi(base, 1)

        updates: dict[str, Any] = {
            "membership_expire_shamsi": new_exp,
            "status": "active",
        }
        if not str(member.get("membership_start_shamsi") or "").strip():
            updates["membership_start_shamsi"] = today_sh
        if amount > 0:
            updates["tuition_fee"] = float(amount)

        updated = self.db.update_coach_member_from_telegram(trainer_phone, sync_uid, updates)
        if not updated:
            return {"ok": True, "action": "m_not_found"}

        event = None
        if amount > 0:
            event = self.db.create_pending_tuition_event(
                trainer_phone,
                sync_uid,
                member_name=self._member_display_name(updated),
                amount=float(amount),
                payment_date_shamsi=today_sh,
                new_expire_shamsi=new_exp,
                notes="تمدید ۱ ماهه شهریه از ربات تلگرام",
            )
            notice = (
                f"✅ عضویت تا تاریخ <b>{to_fa_digits(new_exp)}</b> تمدید شد و مبلغ "
                f"<b>{fmt_toman(amount)} تومان</b> برای ثبت در حسابداری دسکتاپ صف‌بندی گردید."
            )
        else:
            notice = (
                f"✅ عضویت تا تاریخ <b>{to_fa_digits(new_exp)}</b> بدون ثبت سند مالی تمدید شد."
            )

        res = await self._send_member_card(chat_id, trainer_phone, updated, notice=notice, uid_refs=uid_refs)
        res.update({
            "action": "m_renewed",
            "new_expire_shamsi": new_exp,
            "amount": int(amount),
            "event_id": event["event_id"] if event else "",
        })
        return res

    async def _coach_m_renew_default(
        self, chat_id: int, trainer_phone: str, state: dict[str, Any], ref: str
    ) -> dict[str, Any]:
        uid = self._resolve_member_cb_ref(ref, state)
        refs = dict(state.get("uid_refs")) if isinstance(state.get("uid_refs"), dict) else {}
        if str(state.get("step") or "") != "m_ren_amount" or str(state.get("sync_uid") or "") != uid:
            await self.client.send_message(
                chat_id,
                "⚠️ این درخواست تمدید قبلاً پردازش شده یا منقضی شده است.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "m_ren_stale"}
        self._clear_state(chat_id)
        member = self.db.get_coach_member_by_uid(trainer_phone, uid)
        if not member:
            return {"ok": True, "action": "m_not_found"}
        cur_fee = int(round(float(member.get("tuition_fee") or 0)))
        if cur_fee <= 0:
            await self.client.send_message(
                chat_id,
                "⚠️ مبلغ شهریه فعلی برای این شاگرد ثبت نشده است.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "m_ren_no_fee"}
        return await self._execute_member_renewal(chat_id, trainer_phone, uid, cur_fee, uid_refs=refs)

    async def _coach_m_renew_skip(
        self, chat_id: int, trainer_phone: str, state: dict[str, Any], ref: str
    ) -> dict[str, Any]:
        uid = self._resolve_member_cb_ref(ref, state)
        refs = dict(state.get("uid_refs")) if isinstance(state.get("uid_refs"), dict) else {}
        if str(state.get("step") or "") != "m_ren_amount" or str(state.get("sync_uid") or "") != uid:
            await self.client.send_message(
                chat_id,
                "⚠️ این درخواست تمدید قبلاً پردازش شده یا منقضی شده است.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "m_ren_stale"}
        self._clear_state(chat_id)
        return await self._execute_member_renewal(chat_id, trainer_phone, uid, 0, uid_refs=refs)

    async def _coach_m_toggle_archive(
        self, chat_id: int, trainer_phone: str, state: dict[str, Any], ref: str
    ) -> dict[str, Any]:
        uid = self._resolve_member_cb_ref(ref, state)
        refs = dict(state.get("uid_refs")) if isinstance(state.get("uid_refs"), dict) else {}
        member = self.db.get_coach_member_by_uid(trainer_phone, uid)
        if not member:
            return await self._coach_m_card(chat_id, trainer_phone, state, ref)
        is_archived = str(member.get("status") or "").strip().lower() == "archived"
        target_status = "active" if is_archived else "archived"
        updated = self.db.update_coach_member_from_telegram(trainer_phone, uid, {"status": target_status})
        if not updated:
            return {"ok": True, "action": "m_not_found"}
        notice = "♻️ شاگرد از آرشیو خارج شد." if is_archived else "📦 شاگرد به آرشیو منتقل شد."
        res = await self._send_member_card(chat_id, trainer_phone, updated, notice=notice, uid_refs=refs)
        res["action"] = "m_archive_toggled"
        return res

    async def _coach_m_edit_menu(
        self, chat_id: int, trainer_phone: str, state: dict[str, Any], ref: str
    ) -> dict[str, Any]:
        uid = self._resolve_member_cb_ref(ref, state)
        member = self.db.get_coach_member_by_uid(trainer_phone, uid)
        if not member:
            return await self._coach_m_card(chat_id, trainer_phone, state, ref)
        refs = dict(state.get("uid_refs")) if isinstance(state.get("uid_refs"), dict) else {}
        cb_ref = self._make_member_cb_ref(uid, refs)
        if refs:
            self._set_state(chat_id, {"uid_refs": refs})
        else:
            self._clear_state(chat_id)
        full_name = self._member_display_name(member)
        await self.client.send_message(
            chat_id,
            f"✏️ <b>ویرایش سریع — {esc(full_name)}</b>\n\n"
            "فیلد مورد نظر برای ویرایش را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [
                    inline_button("شماره موبایل", callback_data=f"c:m_ef:{cb_ref}:phone", style="primary"),
                    inline_button("تاریخ تولد", callback_data=f"c:m_ef:{cb_ref}:birth", style="primary"),
                ],
                [
                    inline_button("تاریخ شروع", callback_data=f"c:m_ef:{cb_ref}:start", style="primary"),
                    inline_button("تاریخ انقضا", callback_data=f"c:m_ef:{cb_ref}:expire", style="primary"),
                ],
                [inline_button("🔙 بازگشت به کارت شاگرد", callback_data=f"c:m_card:{cb_ref}")],
            ]),
        )
        return {"ok": True, "action": "m_edit_menu", "sync_uid": uid}

    async def _coach_m_edit_field_prompt(
        self, chat_id: int, trainer_phone: str, state: dict[str, Any], ref: str, field: str
    ) -> dict[str, Any]:
        field_meta = {
            "phone": ("شماره موبایل", "phone", "مثال: <code>09123456789</code> یا برای بدون شماره <code>-</code>"),
            "birth": ("تاریخ تولد", "birth_date_shamsi", "مثال: <code>1375/05/12</code>"),
            "start": ("تاریخ شروع", "membership_start_shamsi", "مثال: <code>1405/01/15</code>"),
            "expire": ("تاریخ انقضا", "membership_expire_shamsi", "مثال: <code>1405/02/15</code>"),
        }
        if field not in field_meta:
            return {"ok": True, "ignored": True}
        uid = self._resolve_member_cb_ref(ref, state)
        member = self.db.get_coach_member_by_uid(trainer_phone, uid)
        if not member:
            return await self._coach_m_card(chat_id, trainer_phone, state, ref)
        refs = dict(state.get("uid_refs")) if isinstance(state.get("uid_refs"), dict) else {}
        cb_ref = self._make_member_cb_ref(uid, refs)
        label, col, hint = field_meta[field]
        cur_raw = str(member.get(col) or "").strip()
        cur_fa = to_fa_digits(cur_raw) if (cur_raw and cur_raw != "-") else "ثبت نشده"
        new_state: dict[str, Any] = {"step": "m_edit_val", "sync_uid": uid, "field": field}
        if refs:
            new_state["uid_refs"] = refs
        self._set_state(chat_id, new_state)
        await self.client.send_message(
            chat_id,
            f"✏️ <b>ویرایش {label}</b>\n"
            f"مقدار فعلی: <b>{esc(cur_fa)}</b>\n\n"
            f"مقدار جدید را ارسال کنید ({hint}):",
            reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data=f"c:m_card:{cb_ref}")]]),
        )
        return {"ok": True, "action": "m_edit_field_prompt", "sync_uid": uid, "field": field}

    async def _coach_bcast_menu(self, chat_id: int) -> dict[str, Any]:
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            "📢 <b>ارسال پیامک فوری باشگاه</b>\n\n"
            "نوع اطلاع‌رسانی مورد نظر را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [inline_button("🏖️ اعلام تعطیلی باشگاه", callback_data="c:bc_hol", style="primary")],
                [inline_button("⏰ تغییر ساعت و سانس‌های باشگاه", callback_data="c:bc_hrs", style="primary")],
                [inline_button("🔙 بازگشت", callback_data="c:club_hub")],
            ]),
        )
        return {"ok": True, "action": "bcast_menu"}

    async def _coach_bc_holiday_start(self, chat_id: int) -> dict[str, Any]:
        today_g = tehran_now().date()
        today_sh = gregorian_to_shamsi(today_g)
        tmrw_sh = gregorian_to_shamsi(today_g + timedelta(days=1))
        self._set_state(chat_id, {"step": "bc_hol_date"})
        await self.client.send_message(
            chat_id,
            "🏖️ <b>اعلام تعطیلی باشگاه</b>\n\n"
            "مرحله ۱ از ۲: <b>تاریخ تعطیلی</b> را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [
                    inline_button(f"📅 امروز ({to_fa_digits(today_sh)})", callback_data="c:bc_hd:today", style="success"),
                    inline_button(f"📅 فردا ({to_fa_digits(tmrw_sh)})", callback_data="c:bc_hd:tmrw", style="primary"),
                ],
                [inline_button("✏️ تاریخ دلخواه", callback_data="c:bc_hd:custom")],
                [inline_button("🔙 انصراف", callback_data="c:bcast_menu")],
            ]),
        )
        return {"ok": True, "action": "bc_hol_start"}

    async def _prompt_bc_holiday_reason(self, chat_id: int, date_shamsi: str) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "bc_hol_reason", "date_shamsi": date_shamsi})
        await self.client.send_message(
            chat_id,
            f"📅 تاریخ تعطیلی: <b>{to_fa_digits(date_shamsi)}</b>\n\n"
            "مرحله ۲ از ۲: <b>علت تعطیلی</b> را ارسال کنید (مثال: تعمیرات و سرویس تجهیزات):",
            reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
        )
        return {"ok": True, "action": "bc_hol_prompt_reason", "date_shamsi": date_shamsi}

    async def _coach_bc_holiday_date_choice(self, chat_id: int, choice: str) -> dict[str, Any]:
        today_g = tehran_now().date()
        if choice == "today":
            return await self._prompt_bc_holiday_reason(chat_id, gregorian_to_shamsi(today_g))
        if choice == "tmrw":
            return await self._prompt_bc_holiday_reason(chat_id, gregorian_to_shamsi(today_g + timedelta(days=1)))
        if choice == "custom":
            self._set_state(chat_id, {"step": "bc_hol_date_custom"})
            await self.client.send_message(
                chat_id,
                "✏️ <b>تاریخ تعطیلی</b> را به صورت شمسی وارد کنید (مثال: <code>1405/10/15</code>):",
                reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
            )
            return {"ok": True, "action": "bc_hol_date_custom_prompt"}
        return {"ok": True, "ignored": True}

    async def _coach_bc_hours_start(self, chat_id: int) -> dict[str, Any]:
        self._set_state(chat_id, {"step": "bc_hrs_days"})
        await self.client.send_message(
            chat_id,
            "⏰ <b>تغییر ساعت و سانس‌های باشگاه</b>\n\n"
            "مرحله ۱ از ۴: <b>روزهای کاری</b> را وارد کنید (مثال: شنبه تا پنجشنبه):",
            reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
        )
        return {"ok": True, "action": "bc_hrs_start"}

    async def _coach_bc_hours_note_skip(
        self, chat_id: int, link: dict[str, Any], state: dict[str, Any]
    ) -> dict[str, Any]:
        if str(state.get("step") or "") != "bc_hrs_note":
            await self.client.send_message(
                chat_id,
                "⚠️ اطلاعات پیامک منقضی شده است. لطفاً دوباره شروع کنید.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:bcast_menu")]]),
            )
            return {"ok": True, "action": "bc_expired"}
        return await self._send_bcast_preview(
            chat_id,
            link,
            kind="hours",
            params={
                "days": str(state.get("days") or "-"),
                "women": str(state.get("women") or "-"),
                "men": str(state.get("men") or "-"),
                "note": "-",
            },
        )

    async def _send_bcast_preview(
        self,
        chat_id: int,
        link: dict[str, Any],
        *,
        kind: str,
        params: dict[str, str],
    ) -> dict[str, Any]:
        trainer_phone = str(link.get("phone") or "")
        gym_name, _ = self._get_club_gym_and_trainer(trainer_phone, link)
        gym_clean = self._sanitize_sms_param(gym_name, fallback="باشگاه نِمو", max_len=80)

        if kind == "holiday":
            template_id = HOLIDAY_TEMPLATE_ID
            d_val = self._sanitize_sms_param(params.get("date"), fallback=get_today_shamsi(), max_len=24)
            r_val = self._sanitize_sms_param(params.get("reason"), fallback="مناسبت رسمی", max_len=120)
            rendered = self._render_holiday_sms_text(gym_clean, d_val, r_val)
            clean_params = {"gym": gym_clean, "date": d_val, "reason": r_val}
        else:
            template_id = HOURS_TEMPLATE_ID
            days_v = self._sanitize_sms_param(params.get("days"), fallback="-", max_len=80)
            women_v = self._sanitize_sms_param(params.get("women"), fallback="-", max_len=80)
            men_v = self._sanitize_sms_param(params.get("men"), fallback="-", max_len=80)
            note_v = self._sanitize_sms_param(params.get("note"), fallback="-", max_len=120)
            rendered = self._render_hours_sms_text(gym_clean, days_v, women_v, men_v, note_v)
            clean_params = {"gym": gym_clean, "days": days_v, "women": women_v, "men": men_v, "note": note_v}

        recipients = self._get_club_broadcast_recipients(trainer_phone)
        need = len(recipients)
        sms_acc = self.db.get_sms_account(trainer_phone) or {}
        balance = max(0, int(sms_acc.get("remaining") or 0))
        shortage = max(0, need - balance)

        rows: list[list[dict[str, Any]]] = []
        if need == 0:
            self._clear_state(chat_id)
            status_line = "⚠️ هیچ شاگرد فعال با شماره موبایل معتبر برای ارسال یافت نشد."
        elif balance < need:
            self._clear_state(chat_id)
            status_line = (
                f"⚠️ <b>اعتبار پیامک کافی نیست!</b>\n"
                f"کسری اعتبار: <b>{fmt_toman(shortage)} پیامک</b> — لطفاً ابتدا شارژ کنید."
            )
            rows.append([inline_button("💬 شارژ سریع پیامک", callback_data="c:sms_menu", style="success")])
        else:
            self._set_state(
                chat_id,
                {
                    "step": "bc_confirm",
                    "kind": kind,
                    "template_id": template_id,
                    "params": clean_params,
                    "rendered_text": rendered,
                },
            )
            status_line = "برای ارسال فوری به تمام شاگردان فعال، دکمه تایید را بزنید:"
            rows.append([inline_button("✅ تایید و ارسال", callback_data="c:bc_send", style="success")])
        rows.append([inline_button("🔙 انصراف", callback_data="c:bcast_menu")])

        title = "🏖️ پیش‌نمایش پیامک اعلام تعطیلی" if kind == "holiday" else "⏰ پیش‌نمایش پیامک تغییر ساعت"
        text = (
            f"📢 <b>{title}</b>\n\n"
            f"<b>متن کامل پیامک:</b>\n"
            f"<blockquote>{esc(rendered)}</blockquote>\n\n"
            f"• <b>تعداد گیرندگان فعال:</b> {fmt_toman(need)} نفر\n"
            f"• <b>هزینه مورد نیاز:</b> {fmt_toman(need)} پیامک\n"
            f"• <b>موجودی فعلی پیامک:</b> {fmt_toman(balance)} پیامک\n\n"
            f"{status_line}"
        )
        await self.client.send_message(chat_id, text, reply_markup=inline_keyboard(rows))
        return {
            "ok": True,
            "action": "bc_preview",
            "kind": kind,
            "template_id": template_id,
            "recipient_count": need,
            "balance": balance,
            "sufficient_credit": balance >= need and need > 0,
            "rendered_text": rendered,
        }

    async def _coach_bc_send(
        self, chat_id: int, link: dict[str, Any], state: dict[str, Any]
    ) -> dict[str, Any]:
        if str(state.get("step") or "") != "bc_confirm":
            await self.client.send_message(
                chat_id,
                "⚠️ این ارسال قبلاً پردازش شده یا منقضی شده است.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:bcast_menu")]]),
            )
            return {"ok": True, "action": "bc_stale"}

        # Double-click guard: clear state BEFORE any await/dispatch!
        kind = str(state.get("kind") or "holiday")
        template_id = int(state.get("template_id") or (HOLIDAY_TEMPLATE_ID if kind == "holiday" else HOURS_TEMPLATE_ID))
        params = dict(state.get("params") or {})
        self._clear_state(chat_id)

        if self._sms_dispatcher is None:
            await self.client.send_message(
                chat_id,
                "⚠️ سرویس ارسال پیامک در دسترس نیست. لطفاً کمی بعد دوباره تلاش کنید.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
            )
            return {"ok": True, "action": "bc_send_error", "detail": "missing_dispatcher"}

        trainer_phone = str(link.get("phone") or "")
        gym_name, trainer_name = self._get_club_gym_and_trainer(trainer_phone, link)
        gym_val = self._sanitize_sms_param(params.get("gym") or gym_name, fallback="باشگاه نِمو", max_len=80)

        recipients = self._get_club_broadcast_recipients(trainer_phone)
        need = len(recipients)
        sms_acc = self.db.get_sms_account(trainer_phone) or {}
        balance = max(0, int(sms_acc.get("remaining") or 0))
        if need == 0:
            await self.client.send_message(
                chat_id,
                "⚠️ هیچ شاگرد فعال با شماره موبایل معتبر برای ارسال یافت نشد.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:bcast_menu")]]),
            )
            return {"ok": True, "action": "bc_no_recipients", "sent_count": 0, "failed_count": 0, "remaining": balance}

        if balance < need:
            shortage = need - balance
            await self.client.send_message(
                chat_id,
                "⚠️ <b>اعتبار پیامک کافی نیست و ارسالی انجام نشد</b>\n\n"
                f"• گیرندگان فعال: <b>{fmt_toman(need)} نفر</b>\n"
                f"• موجودی فعلی: <b>{fmt_toman(balance)} پیامک</b>\n"
                f"• کسری اعتبار: <b>{fmt_toman(shortage)} پیامک</b>",
                reply_markup=inline_keyboard([
                    [inline_button("💬 شارژ سریع پیامک", callback_data="c:sms_menu", style="success")],
                    [inline_button("🔙 بازگشت", callback_data="c:bcast_menu")],
                ]),
            )
            return {
                "ok": True,
                "action": "bc_low_credit",
                "sent_count": 0,
                "failed_count": 0,
                "remaining": balance,
                "required": need,
            }

        if kind == "holiday":
            sms_params = [
                {"name": "GYM", "value": gym_val},
                {"name": "DATE", "value": self._sanitize_sms_param(params.get("date"), fallback=get_today_shamsi(), max_len=24)},
                {"name": "REASON", "value": self._sanitize_sms_param(params.get("reason"), fallback="مناسبت رسمی", max_len=120)},
            ]
            msg_type = "holiday"
        else:
            sms_params = [
                {"name": "GYM", "value": gym_val},
                {"name": "DAYS", "value": self._sanitize_sms_param(params.get("days"), fallback="-", max_len=80)},
                {"name": "WOMEN", "value": self._sanitize_sms_param(params.get("women"), fallback="-", max_len=80)},
                {"name": "MEN", "value": self._sanitize_sms_param(params.get("men"), fallback="-", max_len=80)},
                {"name": "NOTE", "value": self._sanitize_sms_param(params.get("note"), fallback="-", max_len=120)},
            ]
            msg_type = "hours"

        sent_count = 0
        failed_count = 0
        low_credit_hit = False
        last_rem = balance
        for idx, rec in enumerate(recipients):
            if idx > 0 and BROADCAST_DELAY_SECONDS > 0:
                await asyncio.sleep(BROADCAST_DELAY_SECONDS)
            try:
                res = await self._sms_dispatcher(
                    trainer_phone,
                    rec["phone"],
                    template_id=template_id,
                    parameters=sms_params,
                    trainer_name=trainer_name,
                    member_name=rec["name"],
                    msg_type=msg_type,
                )
            except Exception as exc:
                logger.warning("Club broadcast SMS error %s -> %s: %s", trainer_phone, rec["phone"], exc)
                failed_count += 1
                continue
            if isinstance(res, dict):
                if res.get("remaining") is not None:
                    last_rem = int(res.get("remaining") or 0)
                if res.get("success"):
                    sent_count += 1
                else:
                    failed_count += 1
                    if res.get("low_credit"):
                        low_credit_hit = True
            else:
                failed_count += 1

        fresh_acc = self.db.get_sms_account(trainer_phone)
        final_rem = int(fresh_acc.get("remaining") or 0) if fresh_acc else last_rem
        rows: list[list[dict[str, Any]]] = []
        if low_credit_hit:
            rows.append([inline_button("💬 شارژ سریع پیامک", callback_data="c:sms_menu", style="success")])
        rows.append([inline_button("🔙 بازگشت", callback_data="c:club_hub")])

        header = (
            "✅ <b>ارسال پیامک فوری باشگاه انجام شد</b>"
            if failed_count == 0
            else "⚠️ <b>ارسال پیامک فوری باشگاه با خطای جزئی تکمیل شد</b>"
        )
        await self.client.send_message(
            chat_id,
            f"{header}\n\n"
            f"• ارسال موفق: <b>{fmt_toman(sent_count)}</b>\n"
            f"• ناموفق: <b>{fmt_toman(failed_count)}</b>\n"
            f"• موجودی باقی‌مانده پیامک: <b>{fmt_toman(final_rem)} عدد</b>",
            reply_markup=inline_keyboard(rows),
        )
        return {
            "ok": True,
            "action": "bc_sent",
            "kind": kind,
            "sent_count": sent_count,
            "failed_count": failed_count,
            "remaining": final_rem,
        }

    async def _handle_phase2_club_text(
        self,
        chat_id: int,
        link: dict[str, Any],
        state: dict[str, Any],
        step: str,
        raw_text: str,
    ) -> dict[str, Any]:
        trainer_phone = str(link.get("phone") or "")

        if step == "m_search_q":
            q = str(raw_text or "").strip()
            if not q:
                await self.client.send_message(
                    chat_id,
                    "❌ لطفاً نام یا بخشی از شماره موبایل شاگرد را وارد کنید:",
                    reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
                )
                return {"ok": True, "action": "m_search_empty"}
            matches = self.db.search_coach_members(trainer_phone, q, limit=15)
            if not matches:
                self._set_state(chat_id, {"step": "m_search_q"})
                await self.client.send_message(
                    chat_id,
                    f"ℹ️ هیچ شاگردی با عبارت «<b>{esc(q)}</b>» یافت نشد.\nعبارت دیگری را ارسال کنید:",
                    reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="c:club_hub")]]),
                )
                return {"ok": True, "action": "m_search_no_results", "count": 0}
            uid_refs: dict[str, str] = {}
            rows: list[list[dict[str, Any]]] = []
            for m in matches:
                ref = self._make_member_cb_ref(str(m.get("sync_uid") or ""), uid_refs)
                st_code, _, _ = self._member_status_badge(m)
                dot = {"active": "🟢", "soon": "🟡", "expired": "🔴", "archived": "📦"}.get(st_code, "⚪")
                mp = str(m.get("phone") or "-").strip()
                mp_lbl = to_fa_digits(mp) if mp and mp != "-" else "بدون شماره"
                label = f"{dot} {self._member_display_name(m)} | {mp_lbl}"
                rows.append([inline_button(label, callback_data=f"c:m_card:{ref}")])
            rows.append([inline_button("🔍 جستجوی جدید", callback_data="c:m_search", style="primary")])
            rows.append([inline_button("🔙 بازگشت", callback_data="c:club_hub")])
            if uid_refs:
                self._set_state(chat_id, {"uid_refs": uid_refs})
            else:
                self._clear_state(chat_id)
            await self.client.send_message(
                chat_id,
                f"🔍 <b>نتایج جستجو برای «{esc(q)}»</b> ({to_fa_digits(len(matches))} نفر)\n"
                "برای مشاهده کارت و مدیریت شاگرد، روی نام او بزنید:",
                reply_markup=inline_keyboard(rows),
            )
            return {"ok": True, "action": "m_search_results", "count": len(matches)}

        if step == "m_ren_amount":
            uid = str(state.get("sync_uid") or "")
            refs = dict(state.get("uid_refs")) if isinstance(state.get("uid_refs"), dict) else {}
            amount = self._parse_tuition_amount(raw_text)
            if amount is None:
                cb_ref = self._make_member_cb_ref(uid, refs)
                await self.client.send_message(
                    chat_id,
                    "❌ مبلغ واردشده معتبر نیست. فقط عدد تومان را وارد کنید یا «تمدید بدون ثبت مبلغ» را بزنید:",
                    reply_markup=inline_keyboard([
                        [inline_button("⏭️ تمدید بدون ثبت مبلغ", callback_data=f"c:m_ren_skip:{cb_ref}")],
                        [inline_button("🔙 انصراف", callback_data=f"c:m_card:{cb_ref}")],
                    ]),
                )
                return {"ok": True, "action": "m_ren_invalid_amount"}
            self._clear_state(chat_id)
            return await self._execute_member_renewal(chat_id, trainer_phone, uid, amount, uid_refs=refs)

        if step == "m_edit_val":
            uid = str(state.get("sync_uid") or "")
            field = str(state.get("field") or "")
            refs = dict(state.get("uid_refs")) if isinstance(state.get("uid_refs"), dict) else {}
            cb_ref = self._make_member_cb_ref(uid, refs)
            if field == "phone":
                norm_raw = normalize_digits(raw_text).strip()
                if norm_raw in ("-", "—", "–"):
                    val = "-"
                else:
                    compact = re.sub(r"[\s\-\u200c()]+", "", norm_raw)
                    val = normalize_phone(compact)
                    if not val:
                        await self.client.send_message(
                            chat_id,
                            "❌ شماره موبایل معتبر نیست. لطفاً به‌صورت <code>09123456789</code> یا <code>-</code> وارد کنید:",
                            reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data=f"c:m_card:{cb_ref}")]]),
                        )
                        return {"ok": True, "action": "m_edit_invalid"}
                col, label = "phone", "شماره موبایل"
            elif field in ("birth", "start", "expire"):
                if not is_valid_shamsi(raw_text):
                    await self.client.send_message(
                        chat_id,
                        "❌ تاریخ شمسی معتبر نیست. لطفاً با قالب <code>1405/01/15</code> وارد کنید:",
                        reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data=f"c:m_card:{cb_ref}")]]),
                    )
                    return {"ok": True, "action": "m_edit_invalid"}
                val = format_shamsi(raw_text)
                col_map = {
                    "birth": ("birth_date_shamsi", "تاریخ تولد"),
                    "start": ("membership_start_shamsi", "تاریخ شروع"),
                    "expire": ("membership_expire_shamsi", "تاریخ انقضا"),
                }
                col, label = col_map[field]
            else:
                self._clear_state(chat_id)
                return {"ok": True, "ignored": True}

            try:
                updated = self.db.update_coach_member_from_telegram(trainer_phone, uid, {col: val})
            except ValueError as exc:
                await self.client.send_message(
                    chat_id,
                    f"❌ {esc(str(exc))}",
                    reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data=f"c:m_card:{cb_ref}")]]),
                )
                return {"ok": True, "action": "m_edit_invalid"}
            if not updated:
                self._clear_state(chat_id)
                return {"ok": True, "action": "m_not_found"}
            res = await self._send_member_card(
                chat_id,
                trainer_phone,
                updated,
                notice=f"✅ {label} با موفقیت به‌روزرسانی شد.",
                uid_refs=refs,
            )
            res["action"] = "m_edit_saved"
            res["field"] = field
            return res

        if step == "bc_hol_date_custom":
            if not is_valid_shamsi(raw_text):
                await self.client.send_message(
                    chat_id,
                    "❌ تاریخ شمسی معتبر نیست. لطفاً با قالب <code>1405/10/15</code> وارد کنید:",
                    reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
                )
                return {"ok": True, "action": "bc_invalid_date"}
            return await self._prompt_bc_holiday_reason(chat_id, format_shamsi(raw_text))

        if step == "bc_hol_reason":
            reason = self._sanitize_sms_param(raw_text, fallback="", max_len=120)
            if not reason:
                await self.client.send_message(
                    chat_id,
                    "❌ علت تعطیلی نمی‌تواند خالی باشد. لطفاً وارد کنید:",
                    reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
                )
                return {"ok": True, "action": "bc_invalid_reason"}
            date_sh = str(state.get("date_shamsi") or get_today_shamsi())
            return await self._send_bcast_preview(chat_id, link, kind="holiday", params={"date": date_sh, "reason": reason})

        if step == "bc_hrs_days":
            days_v = self._sanitize_sms_param(raw_text, fallback="", max_len=80)
            if not days_v:
                await self.client.send_message(
                    chat_id,
                    "❌ روزهای کاری نمی‌تواند خالی باشد:",
                    reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
                )
                return {"ok": True, "action": "bc_invalid_days"}
            self._set_state(chat_id, {"step": "bc_hrs_women", "days": days_v})
            await self.client.send_message(
                chat_id,
                "مرحله ۲ از ۴: <b>ساعت سانس بانوان</b> را وارد کنید (مثال: ۰۸:۰۰ تا ۱۴:۰۰):",
                reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
            )
            return {"ok": True, "action": "bc_hrs_prompt_women"}

        if step == "bc_hrs_women":
            women_v = self._sanitize_sms_param(raw_text, fallback="", max_len=80)
            if not women_v:
                await self.client.send_message(
                    chat_id,
                    "❌ ساعت سانس بانوان نمی‌تواند خالی باشد:",
                    reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
                )
                return {"ok": True, "action": "bc_invalid_women"}
            self._set_state(
                chat_id,
                {"step": "bc_hrs_men", "days": str(state.get("days") or "-"), "women": women_v},
            )
            await self.client.send_message(
                chat_id,
                "مرحله ۳ از ۴: <b>ساعت سانس آقایان</b> را وارد کنید (مثال: ۱۴:۳۰ تا ۲۲:۳۰):",
                reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
            )
            return {"ok": True, "action": "bc_hrs_prompt_men"}

        if step == "bc_hrs_men":
            men_v = self._sanitize_sms_param(raw_text, fallback="", max_len=80)
            if not men_v:
                await self.client.send_message(
                    chat_id,
                    "❌ ساعت سانس آقایان نمی‌تواند خالی باشد:",
                    reply_markup=inline_keyboard([[inline_button("🔙 انصراف", callback_data="c:bcast_menu")]]),
                )
                return {"ok": True, "action": "bc_invalid_men"}
            self._set_state(
                chat_id,
                {
                    "step": "bc_hrs_note",
                    "days": str(state.get("days") or "-"),
                    "women": str(state.get("women") or "-"),
                    "men": men_v,
                },
            )
            await self.client.send_message(
                chat_id,
                "مرحله ۴ از ۴: <b>توضیحات تکمیلی</b> را وارد کنید یا «بدون توضیح» را بزنید:",
                reply_markup=inline_keyboard([
                    [inline_button("⏭️ بدون توضیح", callback_data="c:bc_hn_skip", style="primary")],
                    [inline_button("🔙 انصراف", callback_data="c:bcast_menu")],
                ]),
            )
            return {"ok": True, "action": "bc_hrs_prompt_note"}

        if step == "bc_hrs_note":
            note_v = self._sanitize_sms_param(raw_text, fallback="-", max_len=120)
            return await self._send_bcast_preview(
                chat_id,
                link,
                kind="hours",
                params={
                    "days": str(state.get("days") or "-"),
                    "women": str(state.get("women") or "-"),
                    "men": str(state.get("men") or "-"),
                    "note": note_v,
                },
            )

        self._clear_state(chat_id)
        return {"ok": True, "ignored": True}

    # ------------------------- ADMIN HANDLERS -------------------------

    async def _handle_admin_callback(
        self, chat_id: int, data: str, link: dict[str, Any]
    ) -> dict[str, Any]:
        if data == "a:menu":
            self.db.set_telegram_role_mode(chat_id, "admin")
            self._clear_state(chat_id)
            await self._send_admin_menu(chat_id)
            return {"ok": True, "action": "admin_menu"}

        if data == "a:as_coach":
            self.db.set_telegram_role_mode(chat_id, "admin_as_coach")
            self._clear_state(chat_id)
            if link.get("phone"):
                await self._send_coach_menu(chat_id, prefix="🧪 <i>حالت تست به‌عنوان مربی فعال شد.</i>\n\n")
            else:
                await self._prompt_otp_login(chat_id, prefix="🧪 <i>حالت تست به‌عنوان مربی فعال شد.</i>\n\n")
            return {"ok": True, "action": "admin_as_coach"}

        if data == "a:stats":
            return await self._admin_stats(chat_id)
        if data == "a:recent":
            return await self._admin_recent_transactions(chat_id, "all")
        if data.startswith("a:rtx:"):
            flt = data.split(":", 2)[2].strip().lower()
            return await self._admin_recent_transactions(chat_id, flt)
        if data == "a:export":
            return await self._admin_export_menu(chat_id)
        if data == "a:exp:coaches":
            return await self._admin_export_coaches_csv(chat_id)
        if data == "a:exp:sales":
            return await self._admin_export_sales_csv(chat_id)
        if data == "a:coaches":
            return await self._admin_coaches_filter_menu(chat_id)
        if data.startswith("a:clist:"):
            parts = data.split(":", 3)
            flt = parts[2] if len(parts) > 2 else "all"
            try:
                page = int(parts[3]) if len(parts) > 3 else 0
            except ValueError:
                page = 0
            return await self._admin_coaches_list(chat_id, flt, page)
        if data.startswith("a:card:"):
            phone = data.split(":", 2)[2]
            await self._send_admin_coach_card(chat_id, phone)
            return {"ok": True, "action": "admin_coach_card", "phone": phone}
        if data.startswith("a:tx:"):
            phone = data.split(":", 2)[2]
            return await self._admin_coach_transactions(chat_id, phone)
        if data.startswith("a:dm:"):
            phone = data.split(":", 2)[2]
            return await self._admin_prompt_dm(chat_id, phone)
        if data.startswith("a:abackup:"):
            phone = data.split(":", 2)[2]
            return await self._admin_coach_backup(chat_id, phone)
        if data.startswith("a:del:"):
            phone = data.split(":", 2)[2]
            return await self._admin_confirm_delete_coach(chat_id, phone)
        if data.startswith("a:delok:"):
            phone = data.split(":", 2)[2]
            return await self._admin_execute_delete_coach(chat_id, phone)
        if data == "a:search":
            self._set_state(chat_id, {"step": "admin_await_search"})
            await self.client.send_message(
                chat_id,
                "🔎 شماره موبایل یا بخشی از نام مربی را ارسال کنید:",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")]]),
            )
            return {"ok": True, "action": "admin_search_prompt"}

        if data.startswith("a:ext:"):
            _, _, phone, days_s = data.split(":", 3)
            return await self._admin_extend_coach(chat_id, phone, int(days_s))
        if data.startswith("a:planmenu:"):
            phone = data.split(":", 2)[2]
            await self.client.send_message(
                chat_id,
                f"🔄 انتخاب پلن جدید برای <code>{esc(phone)}</code>:",
                reply_markup=inline_keyboard([
                    [
                        inline_button("🥉 برنزی", callback_data=f"a:setplan:{phone}:bronze"),
                        inline_button("🥈 نقره‌ای", callback_data=f"a:setplan:{phone}:silver", style="primary"),
                        inline_button("🥇 طلایی", callback_data=f"a:setplan:{phone}:gold", style="success"),
                    ],
                    [inline_button("🔙 بازگشت", callback_data="a:menu")],
                ]),
            )
            return {"ok": True, "action": "admin_plan_menu"}
        if data.startswith("a:setplan:"):
            _, _, phone, plan_code = data.split(":", 3)
            return await self._admin_set_plan(chat_id, phone, plan_code)
        if data.startswith("a:smsadj:"):
            phone = data.split(":", 2)[2]
            self._set_state(chat_id, {"step": "admin_await_sms_adj", "target_phone": phone})
            await self.client.send_message(
                chat_id,
                f"💬 مقدار تغییر پیامک برای <code>{esc(phone)}</code> را ارسال کنید (مثلاً <code>+100</code> یا <code>-20</code>):",
            )
            return {"ok": True, "action": "admin_sms_adj_prompt"}
        if data.startswith("a:wadj:"):
            phone = data.split(":", 2)[2]
            self._set_state(chat_id, {"step": "admin_await_wallet_adj", "target_phone": phone})
            await self.client.send_message(
                chat_id,
                f"💰 مبلغ تغییر کیف پول برای <code>{esc(phone)}</code> را به تومان ارسال کنید (مثلاً <code>+50000</code> یا <code>-20000</code>):",
            )
            return {"ok": True, "action": "admin_wallet_adj_prompt"}
        if data.startswith("a:blk:"):
            _, _, phone, flag = data.split(":", 3)
            return await self._admin_toggle_block(chat_id, phone, blocked=(flag == "1"))

        if data == "a:prices":
            self._clear_state(chat_id)
            return await self._admin_show_prices_overview(chat_id)
        if data.startswith("a:price:p:"):
            plan_code = data.split(":", 3)[3].strip().lower()
            self._clear_state(chat_id)
            return await self._admin_show_plan_prices(chat_id, plan_code)
        if data.startswith("a:price:e:"):
            parts = data.split(":")
            if len(parts) >= 5:
                return await self._admin_prompt_plan_price(chat_id, parts[3].strip().lower(), parts[4].strip().lower())
            return {"ok": True, "ignored": True}
        if data == "a:price:save":
            return await self._admin_save_plan_price(chat_id, dict(link.get("state") or {}))

        if data == "a:disc":
            return await self._admin_discount_menu(chat_id)
        if data == "a:dnew":
            self._set_state(chat_id, {"step": "disc_code"})
            await self.client.send_message(
                chat_id,
                "🏷️ نام کد تخفیف جدید را به انگلیسی وارد کنید (مثال: <code>NOROOZ20</code>):",
            )
            return {"ok": True, "action": "disc_wizard_start"}
        if data.startswith("a:dtog:"):
            code = data.split(":", 2)[2]
            cur = self.db.get_discount_code(code)
            if cur:
                new_state = not bool(cur.get("is_active"))
                self.db.set_discount_code_active(code, new_state)
            return await self._admin_discount_menu(chat_id)
        if data.startswith("a:dscope:"):
            scope = data.split(":", 2)[2]
            st = dict(link.get("state") or {})
            st["scope"] = scope
            st["step"] = "disc_max_uses"
            self._set_state(chat_id, st)
            await self.client.send_message(
                chat_id,
                "🔢 حداکثر تعداد کل استفاده را وارد کنید (برای نامحدود عدد <code>0</code> بزنید):",
            )
            return {"ok": True, "action": "disc_scope_set"}
        if data.startswith("a:dbcast:"):
            code = data.split(":", 2)[2]
            return await self._admin_broadcast_discount_code(chat_id, code)

        if data == "a:bcast":
            await self.client.send_message(
                chat_id,
                "📢 <b>ارسال پیام همگانی</b>\n\nمخاطبان پیام را انتخاب کنید:",
                reply_markup=inline_keyboard([
                    [inline_button("👥 همه مربیان متصل", callback_data="a:btarget:all", style="primary")],
                    [
                        inline_button("🥉 برنزی", callback_data="a:btarget:bronze"),
                        inline_button("🥈 نقره‌ای", callback_data="a:btarget:silver"),
                        inline_button("🥇 طلایی", callback_data="a:btarget:gold"),
                    ],
                    [inline_button("⏳ منقضی‌شونده تا ۷ روز آینده", callback_data="a:btarget:expiring7", style="danger")],
                    [inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")],
                ]),
            )
            return {"ok": True, "action": "bcast_targets"}
        if data.startswith("a:btarget:"):
            target = data.split(":", 2)[2]
            self._set_state(chat_id, {"step": "bcast_message", "target": target})
            await self.client.send_message(chat_id, "✍️ متن پیام همگانی را ارسال کنید:")
            return {"ok": True, "action": "bcast_await_msg"}
        if data == "a:bconfirm":
            st = link.get("state") or {}
            return await self._admin_execute_broadcast(
                chat_id,
                target=str(st.get("target") or "all"),
                text=str(st.get("message") or ""),
            )
        return {"ok": True, "ignored": True}

    async def _admin_stats(self, chat_id: int) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        t1 = now - timedelta(days=1)
        t7 = now - timedelta(days=7)
        t30 = now - timedelta(days=30)

        sms_1 = sms_7 = sms_30 = 0
        for s in self.db.list_sms_recharge_orders(limit=500, status="paid"):
            raw_dt = s.get("paid_at") or s.get("created_at") or ""
            try:
                dt = datetime.fromisoformat(str(raw_dt).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
            except Exception:
                continue
            amt = int(s.get("amount_toman") or 0)
            if dt >= t1:
                sms_1 += amt
            if dt >= t7:
                sms_7 += amt
            if dt >= t30:
                sms_30 += amt

        lic_1 = lic_7 = lic_30 = 0
        active_coaches = 0
        expiring_7d: list[dict[str, Any]] = []
        try:
            _ensure_license_package_on_path()
            from nemov_license_server.app import service as lic_service
            from nemov_license_server.app.models import Account, Payment

            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                paid_rows = sess.scalars(select(Payment).where(Payment.status.in_(("verified", "paid")))).all()
                for p in paid_rows:
                    dt = p.verified_at or p.created_at
                    if dt is None:
                        continue
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    amt = int(p.amount_toman or 0)
                    if dt >= t1:
                        lic_1 += amt
                    if dt >= t7:
                        lic_7 += amt
                    if dt >= t30:
                        lic_30 += amt
                accounts = sess.scalars(select(Account)).all()
                for acc in accounts:
                    st = lic_service.compute_subscription_state(sess, acc, ctx["settings"], now=now)
                    if not st.get("is_read_only"):
                        active_coaches += 1
                        rem_days = int(st.get("days_remaining") or 0)
                        if rem_days <= 7:
                            expiring_7d.append({
                                "name": acc.full_name or "مربی",
                                "phone": acc.phone,
                                "plan": st.get("plan_title_fa") or st.get("plan_code"),
                                "days": rem_days,
                            })
        except Exception as exc:
            logger.warning("Admin stats license query failed: %s", exc)

        exp_lines = ""
        if expiring_7d:
            items = [
                f"• {esc(e['name'])} (<code>{esc(e['phone'])}</code>) — {esc(e['plan'])} — {to_fa_digits(e['days'])} روز"
                for e in expiring_7d[:15]
            ]
            exp_lines = "\n\n⏳ <b>اشتراک‌های منقضی‌شونده تا ۷ روز آینده (≤ ۷ روز):</b>\n" + "\n".join(items)
        else:
            exp_lines = "\n\n⏳ اشتراک منقضی‌شونده تا ۷ روز آینده: ندارد ✅"

        text = (
            "📈 <b>گزارش مالی و آماری نِمو</b>\n\n"
            f"• <b>امروز:</b> لایسنس {fmt_toman(lic_1)} ت | پیامک {fmt_toman(sms_1)} ت\n"
            f"• <b>۷ روز اخیر:</b> لایسنس {fmt_toman(lic_7)} ت | پیامک {fmt_toman(sms_7)} ت\n"
            f"• <b>۳۰ روز اخیر:</b> لایسنس {fmt_toman(lic_30)} ت | پیامک {fmt_toman(sms_30)} ت\n"
            f"• <b>تعداد مربیان دارای اشتراک فعال:</b> {to_fa_digits(active_coaches)} نفر"
            f"{exp_lines}"
        )
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")]]),
        )
        return {
            "ok": True,
            "action": "admin_stats",
            "active_coaches": active_coaches,
            "expiring_7d_count": len(expiring_7d),
            "sms_30": sms_30,
            "lic_30": lic_30,
        }

    def _collect_all_coaches_summary(self) -> list[dict[str, Any]]:
        """Collects normalized coach summaries merged from license DB and SMS accounts (no device/HWID count)."""
        by_phone: dict[str, dict[str, Any]] = {}
        try:
            _ensure_license_package_on_path()
            from nemov_license_server.app import service as lic_service
            from nemov_license_server.app.models import Account

            ctx = self._get_license_ctx()
            sf = ctx["session_factory"]
            settings = ctx["settings"]
            with sf() as sess:
                accounts = sess.scalars(select(Account)).all()
                for acc in accounts:
                    phone = normalize_phone(acc.phone) or str(acc.phone or "").strip()
                    if not phone:
                        continue
                    sub = lic_service.compute_subscription_state(sess, acc, settings)
                    is_blocked = bool(acc.is_blocked)
                    state = str(sub.get("state") or "no_subscription")
                    days_rem = int(sub.get("days_remaining") or 0)
                    plan_code = str(sub.get("plan_code") or "none")
                    if is_blocked or state in ("expired_readonly", "expired", "no_subscription", "none", "revoked", "suspended") or (days_rem <= 0 and state != "grace_day"):
                        bucket = "expired"
                    elif state == "trial":
                        bucket = "trial"
                    elif plan_code in ("gold", "silver", "bronze"):
                        bucket = plan_code
                    else:
                        bucket = "expired"
                    by_phone[phone] = {
                        "phone": phone,
                        "full_name": acc.full_name or "مربی",
                        "plan_code": plan_code,
                        "plan_title_fa": sub.get("plan_title_fa") or "بدون اشتراک",
                        "state": state,
                        "is_blocked": is_blocked,
                        "days_remaining": days_rem,
                        "sms_remaining": 0,
                        "bucket": bucket,
                    }
        except Exception as exc:
            logger.warning("Failed to collect license accounts for coach directory: %s", exc)

        try:
            for acc in self.db.get_all_sms_accounts() or []:
                phone = normalize_phone(acc.get("phone")) or str(acc.get("phone") or "").strip()
                if not phone:
                    continue
                rem = int(acc.get("remaining") or 0)
                if phone in by_phone:
                    by_phone[phone]["sms_remaining"] = rem
                    if by_phone[phone]["full_name"] == "مربی" and acc.get("trainer_name"):
                        by_phone[phone]["full_name"] = str(acc.get("trainer_name"))
                else:
                    by_phone[phone] = {
                        "phone": phone,
                        "full_name": str(acc.get("trainer_name") or "مربی"),
                        "plan_code": "none",
                        "plan_title_fa": "بدون اشتراک",
                        "state": "no_subscription",
                        "is_blocked": False,
                        "days_remaining": 0,
                        "sms_remaining": rem,
                        "bucket": "expired",
                    }
        except Exception as exc:
            logger.warning("Failed to merge SMS accounts for coach directory: %s", exc)

        items = list(by_phone.values())
        items.sort(key=lambda c: (1 if c["bucket"] == "expired" else 0, c["days_remaining"], c["full_name"]))
        return items

    async def _admin_coaches_filter_menu(self, chat_id: int) -> dict[str, Any]:
        coaches = self._collect_all_coaches_summary()
        counts = {"all": len(coaches), "gold": 0, "silver": 0, "bronze": 0, "trial": 0, "expired": 0}
        for c in coaches:
            b = c.get("bucket") or "expired"
            if b in counts:
                counts[b] += 1

        text = (
            "👥 <b>لیست مربیان و اشتراک‌ها</b>\n\n"
            f"• کل مربیان: <b>{to_fa_digits(counts['all'])}</b> نفر\n"
            f"• 🥇 طلایی: <b>{to_fa_digits(counts['gold'])}</b> نفر\n"
            f"• 🥈 نقره‌ای: <b>{to_fa_digits(counts['silver'])}</b> نفر\n"
            f"• 🥉 برنزی: <b>{to_fa_digits(counts['bronze'])}</b> نفر\n"
            f"• 🎁 تست رایگان: <b>{to_fa_digits(counts['trial'])}</b> نفر\n"
            f"• ⛔ منقضی / مسدود: <b>{to_fa_digits(counts['expired'])}</b> نفر\n\n"
            "برای مشاهده اسامی و مدیریت مستقیم هر مربی، دسته مورد نظر را انتخاب کنید:"
        )
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [inline_button(f"👥 همه مربیان ({to_fa_digits(counts['all'])})", callback_data="a:clist:all:0", style="primary")],
                [
                    inline_button(f"🥇 طلایی ({to_fa_digits(counts['gold'])})", callback_data="a:clist:gold:0", style="success"),
                    inline_button(f"🥈 نقره‌ای ({to_fa_digits(counts['silver'])})", callback_data="a:clist:silver:0", style="primary"),
                ],
                [
                    inline_button(f"🥉 برنزی ({to_fa_digits(counts['bronze'])})", callback_data="a:clist:bronze:0"),
                    inline_button(f"🎁 تست رایگان ({to_fa_digits(counts['trial'])})", callback_data="a:clist:trial:0"),
                ],
                [inline_button(f"⛔ منقضی / مسدود ({to_fa_digits(counts['expired'])})", callback_data="a:clist:expired:0", style="danger")],
                [inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")],
            ]),
        )
        return {"ok": True, "action": "admin_coaches_filter", "counts": counts}

    async def _admin_coaches_list(self, chat_id: int, flt: str = "all", page: int = 0) -> dict[str, Any]:
        filter_labels = {
            "all": "👥 همه مربیان",
            "gold": "🥇 اشتراک طلایی",
            "silver": "🥈 اشتراک نقره‌ای",
            "bronze": "🥉 اشتراک برنزی",
            "trial": "🎁 تست رایگان",
            "expired": "⛔ منقضی / مسدود",
        }
        if flt not in filter_labels:
            flt = "all"

        all_coaches = self._collect_all_coaches_summary()
        filtered = all_coaches if flt == "all" else [c for c in all_coaches if c.get("bucket") == flt]
        page_size = 8
        total = len(filtered)
        total_pages = max(1, (total + page_size - 1) // page_size)
        page = max(0, min(page, total_pages - 1))
        chunk = filtered[page * page_size : (page + 1) * page_size]

        bucket_badges = {
            "gold": "🥇 طلایی",
            "silver": "🥈 نقره‌ای",
            "bronze": "🥉 برنزی",
            "trial": "🎁 تست",
            "expired": "⛔ منقضی/مسدود",
        }

        if not chunk:
            text = f"{filter_labels[flt]}\n\nمربی‌ای در این دسته یافت نشد."
        else:
            lines = [
                f"<b>{filter_labels[flt]}</b> ({to_fa_digits(total)} نفر — صفحه {to_fa_digits(page + 1)}/{to_fa_digits(total_pages)})\n"
            ]
            for c in chunk:
                b_key = c.get("bucket") or "expired"
                badge = "🚫 مسدود" if c.get("is_blocked") else bucket_badges.get(b_key, c.get("plan_title_fa") or "-")
                lines.append(
                    f"• <b>{esc(c['full_name'])}</b> — <code>{esc(c['phone'])}</code>\n"
                    f"  {badge} | {to_fa_digits(c['days_remaining'])} روز | پیامک: {fmt_toman(c['sms_remaining'])}"
                )
            lines.append("\nبرای مدیریت مستقیم، روی نام مربی کلیک کنید:")
            text = "\n".join(lines)

        rows: list[list[dict[str, Any]]] = []
        for c in chunk:
            btn_name = (c["full_name"] or "مربی")[:18]
            rows.append([inline_button(f"👤 {btn_name} • {c['phone']}", callback_data=f"a:card:{c['phone']}")])

        if total > page_size:
            nav: list[dict[str, Any]] = []
            if page > 0:
                nav.append(inline_button("◀️ صفحه قبل", callback_data=f"a:clist:{flt}:{page - 1}"))
            if page + 1 < total_pages:
                nav.append(inline_button("صفحه بعد ▶️", callback_data=f"a:clist:{flt}:{page + 1}"))
            if nav:
                rows.append(nav)

        rows.append([
            inline_button("🎛️ تغییر فیلتر", callback_data="a:coaches", style="primary"),
            inline_button("🔙 پنل مدیریت", callback_data="a:menu"),
        ])
        await self.client.send_message(chat_id, text, reply_markup=inline_keyboard(rows))
        return {
            "ok": True,
            "action": "admin_coaches_list",
            "filter": flt,
            "page": page,
            "total": total,
            "phones": [c["phone"] for c in chunk],
        }

    async def _admin_coach_transactions(self, chat_id: int, phone: str) -> dict[str, Any]:
        norm_p = normalize_phone(phone) or str(phone or "").strip()
        source_labels = {
            "zibal": "درگاه زیبال (zibal)",
            "trial": "تست رایگان (trial)",
            "admin_grant": "اعطای دستی ادمین (admin_grant)",
            "admin": "ادمین (admin)",
            "telegram_admin": "تمدید از پنل ادمین تلگرام (telegram_admin)",
            "telegram": "ربات تلگرام (telegram)",
        }
        status_labels = {
            "verified": "موفق ✅",
            "paid": "موفق ✅",
            "pending": "در انتظار ⏳",
            "failed": "ناموفق ❌",
            "cancelled": "لغو شده 🚫",
        }
        plan_labels = {
            "bronze": "برنزی",
            "silver": "نقره‌ای",
            "gold": "طلایی",
        }
        period_labels = {
            "monthly": "ماهانه",
            "quarterly": "سه‌ماهه",
            "semiannual": "شش‌ماهه",
            "annual": "سالانه",
            "yearly": "سالانه",
            "trial": "تست",
        }

        subs_lines: list[str] = []
        pay_lines: list[str] = []
        sms_lines: list[str] = []
        full_name = "مربی"
        sub_count = 0
        pay_count = 0

        try:
            _ensure_license_package_on_path()
            from nemov_license_server.app.models import Account, Payment, Subscription

            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                acc = sess.scalar(select(Account).where(Account.phone == norm_p))
                if acc is not None:
                    full_name = acc.full_name or "مربی"
                    subs = sess.scalars(
                        select(Subscription)
                        .where(Subscription.account_id == acc.id)
                        .order_by(Subscription.created_at.desc(), Subscription.id.desc())
                    ).all()[:5]
                    sub_count = len(subs)
                    for s in subs:
                        p_fa = plan_labels.get(str(s.plan_code), str(s.plan_code))
                        per_fa = period_labels.get(str(s.period_code), str(s.period_code))
                        src_raw = str(s.source or "unknown")
                        src_fa = source_labels.get(src_raw, src_raw)
                        st_s = _format_shamsi_from_iso(s.starts_at.isoformat() if s.starts_at else None)
                        ex_s = _format_shamsi_from_iso(s.expires_at.isoformat() if s.expires_at else None)
                        note_line = f"\n  یادداشت: <i>{esc(s.note)}</i>" if (s.note or "").strip() else ""
                        subs_lines.append(
                            f"• <b>{esc(p_fa)} ({esc(per_fa)})</b> — وضعیت: <code>{esc(s.status)}</code>\n"
                            f"  منبع: {esc(src_fa)}\n"
                            f"  اعتبار: {esc(st_s)} تا {esc(ex_s)}{note_line}"
                        )

                    pays = sess.scalars(
                        select(Payment)
                        .where(Payment.account_id == acc.id)
                        .order_by(Payment.created_at.desc(), Payment.id.desc())
                    ).all()[:10]
                    pay_count = len(pays)
                    for p in pays:
                        st_fa = status_labels.get(str(p.status), str(p.status))
                        dt_iso = (p.verified_at or p.created_at).isoformat() if (p.verified_at or p.created_at) else None
                        dt_fa = _format_shamsi_from_iso(dt_iso)
                        disc_txt = f" | تخفیف: <code>{esc(p.discount_code)}</code>" if p.discount_code else ""
                        auth_txt = str(p.authority or "-")
                        ref_txt = str(p.ref_id or "-")
                        pay_lines.append(
                            f"• فاکتور <code>{esc(p.invoice_no)}</code> — <b>{fmt_toman(p.amount_toman or 0)} ت</b> ({st_fa}){disc_txt}\n"
                            f"  تاریخ: {esc(dt_fa)} | پیگیری: <code>{esc(auth_txt)}</code> | رسید: <code>{esc(ref_txt)}</code>"
                        )
        except Exception as exc:
            logger.warning("Failed to fetch admin coach license tx for %s: %s", norm_p, exc)

        sms_orders = self.db.list_sms_recharge_orders(limit=10, phone=norm_p) or []
        for o in sms_orders:
            st_fa = status_labels.get(str(o.get("status") or ""), str(o.get("status") or "-"))
            dt_fa = o.get("paid_at_shamsi") if o.get("status") == "paid" else (o.get("created_at_shamsi") or "-")
            disc_txt = f" | تخفیف: <code>{esc(o.get('discount_code'))}</code>" if o.get("discount_code") else ""
            sms_lines.append(
                f"• شارژ <b>{fmt_toman(o.get('sms_count') or 0)} پیامک</b> — <b>{fmt_toman(o.get('amount_toman') or 0)} ت</b> ({st_fa}){disc_txt}\n"
                f"  تاریخ: {esc(dt_fa)} | پیگیری: <code>{esc(o.get('track_id') or '-')}</code> | رسید: <code>{esc(o.get('ref_id') or '-')}</code>"
            )

        sections = [
            f"🧾 <b>تراکنش‌ها و جزئیات خرید مربی</b>\n👤 <b>{esc(full_name)}</b> — <code>{esc(norm_p)}</code>",
            "📌 <b>سوابق اشتراک (۵ مورد آخر):</b>\n" + ("\n".join(subs_lines) if subs_lines else "ثبت نشده"),
            "💎 <b>تراکنش‌های لایسنس (۱۰ مورد آخر):</b>\n" + ("\n".join(pay_lines) if pay_lines else "ثبت نشده"),
            "💬 <b>شارژ بسته پیامکی (۱۰ مورد آخر):</b>\n" + ("\n".join(sms_lines) if sms_lines else "ثبت نشده"),
        ]
        text = "\n\n".join(sections)
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [inline_button("👤 بازگشت به کارت مربی", callback_data=f"a:card:{norm_p}", style="primary")],
                [inline_button("🔙 پنل مدیریت", callback_data="a:menu")],
            ]),
        )
        return {
            "ok": True,
            "action": "admin_coach_transactions",
            "phone": norm_p,
            "subscription_count": sub_count,
            "payment_count": pay_count,
            "sms_order_count": len(sms_orders),
        }

    async def _send_admin_coach_card(self, chat_id: int, phone: str) -> None:
        sub = self._get_coach_subscription_info(phone)
        sms_acc = self.db.get_sms_account(phone) or {}
        sms_rem = int(sms_acc.get("remaining") or 0)
        wallet_bal = int((self.db.get_wallet_balance(phone) or {}).get("balance_toman") or 0)
        bmeta = self.db.get_backup_meta(phone) or {}
        last_backup = bmeta.get("uploaded_at_shamsi") or bmeta.get("last_backup_shamsi") or "ثبت نشده"
        blocked_txt = "مسدود 🚫" if sub.get("is_blocked") else "آزاد ✅"
        block_btn = (
            inline_button("✅ آزادسازی اشتراک", callback_data=f"a:blk:{phone}:0", style="success")
            if sub.get("is_blocked")
            else inline_button("🚫 مسدودسازی اشتراک", callback_data=f"a:blk:{phone}:1", style="danger")
        )
        text = (
            f"👤 <b>کارت مدیریت مربی</b>\n\n"
            f"• نام: <b>{esc(sub.get('full_name') or sms_acc.get('trainer_name') or 'مربی')}</b>\n"
            f"• شماره: <code>{esc(phone)}</code>\n"
            f"• پلن: <b>{esc(sub.get('plan_title_fa') or 'بدون اشتراک')}</b> ({blocked_txt})\n"
            f"• روزهای باقی‌مانده: {to_fa_digits(sub.get('days_remaining') or 0)} روز\n"
            f"• موجودی پیامک: {fmt_toman(sms_rem)} عدد\n"
            f"• موجودی کیف پول: {fmt_toman(wallet_bal)} تومان\n"
            f"• آخرین بکاپ ابری: {esc(last_backup)}"
        )
        await self.client.send_message(
            chat_id,
            text,
            reply_markup=inline_keyboard([
                [
                    inline_button("➕ افزودن ۷ روز هدیه", callback_data=f"a:ext:{phone}:7", style="success"),
                    inline_button("➕ تمدید ۳۰ روز", callback_data=f"a:ext:{phone}:30", style="success"),
                ],
                [
                    inline_button("🔄 تغییر پلن", callback_data=f"a:planmenu:{phone}", style="primary"),
                    inline_button("💬 شارژ/کسر پیامک", callback_data=f"a:smsadj:{phone}", style="primary"),
                ],
                [
                    inline_button("💰 شارژ/کسر کیف پول", callback_data=f"a:wadj:{phone}", style="success"),
                    inline_button("🧾 تراکنش‌ها و جزئیات خرید", callback_data=f"a:tx:{phone}", style="primary"),
                ],
                [
                    inline_button("✉️ ارسال پیام به مربی", callback_data=f"a:dm:{phone}", style="primary"),
                    inline_button("📥 بکاپ ابری این مربی", callback_data=f"a:abackup:{phone}", style="success"),
                ],
                [
                    block_btn,
                    inline_button("🗑️ حذف اکانت تستی", callback_data=f"a:del:{phone}", style="danger"),
                ],
                [inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")],
            ]),
        )

    def _collect_combined_transactions(self, days: Optional[int] = None) -> list[dict[str, Any]]:
        """Collects combined license Payments and cloud SMS recharge orders sorted newest first."""
        cutoff: Optional[datetime] = None
        if days is not None and days > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)

        combined: list[dict[str, Any]] = []
        try:
            _ensure_license_package_on_path()
            from nemov_license_server.app.models import Account, Payment

            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                rows = sess.execute(
                    select(Payment, Account.phone)
                    .join(Account, Account.id == Payment.account_id)
                    .order_by(Payment.created_at.desc(), Payment.id.desc())
                    .limit(500)
                ).all()
                for p, acc_phone in rows:
                    dt = p.verified_at or p.created_at
                    if dt is not None and dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if cutoff is not None and (dt is None or dt < cutoff):
                        continue
                    raw_status = str(p.status or "pending").lower()
                    norm_status = "paid" if raw_status in ("verified", "paid") else (
                        "failed" if raw_status == "failed" else "pending"
                    )
                    plan_fa = _PLAN_TITLES.get(str(p.plan_code), str(p.plan_code))
                    per_fa = _PERIOD_TITLES.get(str(p.period_code), str(p.period_code))
                    orig_amt = int(p.original_amount_toman if p.original_amount_toman is not None else (p.amount_toman or 0))
                    disc_amt = int(p.discount_amount_toman or 0)
                    final_amt = int(p.amount_toman or 0)
                    combined.append({
                        "kind": "license",
                        "kind_fa": "اشتراک",
                        "phone": str(acc_phone or ""),
                        "description": f"اشتراک {plan_fa} ({per_fa})",
                        "original_toman": orig_amt,
                        "discount_code": str(p.discount_code or ""),
                        "discount_toman": disc_amt,
                        "amount_toman": final_amt,
                        "status": norm_status,
                        "sort_key": dt.isoformat() if dt is not None else "",
                        "date_fa": _format_shamsi_from_iso(dt.isoformat() if dt is not None else None),
                        "track_id": str(p.authority or "-"),
                        "ref_id": str(p.ref_id or "-"),
                    })
        except Exception as exc:
            logger.warning("Failed to collect license transactions: %s", exc)

        for o in self.db.list_sms_recharge_orders(limit=500) or []:
            raw_dt = str(o.get("paid_at") or o.get("created_at") or "")
            dt_obj: Optional[datetime] = None
            if raw_dt:
                try:
                    dt_obj = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                    if dt_obj.tzinfo is None:
                        dt_obj = dt_obj.replace(tzinfo=timezone.utc)
                except Exception:
                    dt_obj = None
            if cutoff is not None and (dt_obj is None or dt_obj < cutoff):
                continue
            raw_status = str(o.get("status") or "pending").lower()
            norm_status = "paid" if raw_status == "paid" else (
                "failed" if raw_status == "failed" else "pending"
            )
            final_amt = int(o.get("amount_toman") or 0)
            orig_amt = int(o.get("original_amount_toman") or final_amt)
            disc_amt = int(o.get("discount_amount_toman") or 0)
            date_fa = (
                str(o.get("paid_at_shamsi") or "-")
                if norm_status == "paid"
                else str(o.get("created_at_shamsi") or "-")
            )
            combined.append({
                "kind": "sms",
                "kind_fa": "پیامک",
                "phone": str(o.get("phone") or ""),
                "description": f"شارژ {int(o.get('sms_count') or 0)} پیامک",
                "original_toman": orig_amt,
                "discount_code": str(o.get("discount_code") or ""),
                "discount_toman": disc_amt,
                "amount_toman": final_amt,
                "status": norm_status,
                "sort_key": dt_obj.isoformat() if dt_obj is not None else raw_dt,
                "date_fa": date_fa,
                "track_id": str(o.get("track_id") or "-"),
                "ref_id": str(o.get("ref_id") or "-"),
            })

        if hasattr(self.db, "list_recent_wallet_topups"):
            for w in self.db.list_recent_wallet_topups(limit=200) or []:
                raw_dt = str(w.get("paid_at") or w.get("created_at") or "")
                dt_obj = None
                if raw_dt:
                    try:
                        dt_obj = datetime.fromisoformat(raw_dt.replace("Z", "+00:00"))
                        if dt_obj.tzinfo is None:
                            dt_obj = dt_obj.replace(tzinfo=timezone.utc)
                    except Exception:
                        dt_obj = None
                if cutoff is not None and (dt_obj is None or dt_obj < cutoff):
                    continue
                raw_status = str(w.get("status") or "pending").lower()
                norm_status = "paid" if raw_status == "paid" else (
                    "failed" if raw_status == "failed" else "pending"
                )
                amt = int(w.get("amount_toman") or 0)
                date_fa = (
                    str(w.get("paid_at_shamsi") or "-")
                    if norm_status == "paid"
                    else str(w.get("created_at_shamsi") or "-")
                )
                combined.append({
                    "kind": "wallet_topup",
                    "kind_fa": "کیف پول",
                    "phone": str(w.get("phone") or ""),
                    "description": "شارژ کیف پول",
                    "original_toman": amt,
                    "discount_code": "",
                    "discount_toman": 0,
                    "amount_toman": amt,
                    "status": norm_status,
                    "sort_key": dt_obj.isoformat() if dt_obj is not None else raw_dt,
                    "date_fa": date_fa,
                    "track_id": str(w.get("track_id") or "-"),
                    "ref_id": str(w.get("ref_id") or "-"),
                })

        combined.sort(key=lambda item: item["sort_key"], reverse=True)
        return combined

    async def _admin_recent_transactions(self, chat_id: int, flt: str = "all") -> dict[str, Any]:
        valid_filters = {
            "all": "همه",
            "paid": "موفق ✅",
            "failed": "ناموفق ❌",
            "pending": "در انتظار ⏳",
        }
        if flt not in valid_filters:
            flt = "all"

        all_tx = self._collect_combined_transactions(days=None)
        filtered = all_tx if flt == "all" else [t for t in all_tx if t["status"] == flt]
        top15 = filtered[:15]
        status_badges = {
            "paid": "موفق ✅",
            "failed": "ناموفق ❌",
            "pending": "در انتظار ⏳",
        }

        if not top15:
            text = f"💳 <b>تراکنش‌های اخیر ({valid_filters[flt]})</b>\n\nهیچ تراکنشی در این فیلتر یافت نشد."
        else:
            lines = [f"💳 <b>تراکنش‌های اخیر — {valid_filters[flt]}</b> ({to_fa_digits(len(top15))} مورد)\n"]
            for idx, t in enumerate(top15, start=1):
                disc_txt = f" | تخفیف: <code>{esc(t['discount_code'])}</code>" if t.get("discount_code") else ""
                icon = "💎" if t["kind"] == "license" else ("💰" if t["kind"] == "wallet_topup" else "💬")
                lines.append(
                    f"{to_fa_digits(idx)}. {icon} <b>{esc(t['description'])}</b> — <code>{esc(t['phone'])}</code>\n"
                    f"   <b>{fmt_toman(t['amount_toman'])} ت</b> | {status_badges.get(t['status'], t['status'])}{disc_txt}\n"
                    f"   {esc(t['date_fa'])} | پیگیری: <code>{esc(t['track_id'])}</code> | رسید: <code>{esc(t['ref_id'])}</code>"
                )
            text = "\n".join(lines)

        markup = inline_keyboard([
            [
                inline_button("همه", callback_data="a:rtx:all", style="primary" if flt == "all" else None),
                inline_button("موفق ✅", callback_data="a:rtx:paid", style="success" if flt == "paid" else None),
                inline_button("ناموفق ❌", callback_data="a:rtx:failed", style="danger" if flt == "failed" else None),
                inline_button("در انتظار ⏳", callback_data="a:rtx:pending", style="primary" if flt == "pending" else None),
            ],
            [inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")],
        ])
        await self.client.send_message(chat_id, text, reply_markup=markup)
        return {
            "ok": True,
            "action": "admin_recent_transactions",
            "filter": flt,
            "count": len(top15),
            "items": top15,
        }

    async def _admin_export_menu(self, chat_id: int) -> dict[str, Any]:
        await self.client.send_message(
            chat_id,
            "📤 <b>خروجی اکسل / CSV</b>\n\n"
            "فایل‌ها با فرمت استاندارد <code>UTF-8 BOM</code> آماده باز شدن صحیح فارسی در Excel ارسال می‌شوند:",
            reply_markup=inline_keyboard([
                [inline_button("👥 خروجی لیست مربیان (CSV)", callback_data="a:exp:coaches", style="success")],
                [inline_button("💰 خروجی گزارش فروش ۳۰ روزه (CSV)", callback_data="a:exp:sales", style="primary")],
                [inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")],
            ]),
        )
        return {"ok": True, "action": "admin_export_menu"}

    async def _admin_export_coaches_csv(self, chat_id: int) -> dict[str, Any]:
        coaches = self._collect_all_coaches_summary()
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["نام", "موبایل", "پلن", "وضعیت", "روز باقی‌مانده", "موجودی پیامک", "آخرین بکاپ ابری"])
        for c in coaches:
            phone = str(c.get("phone") or "")
            bmeta = self.db.get_backup_meta(phone) or {}
            last_backup = bmeta.get("uploaded_at_shamsi") or bmeta.get("last_backup_shamsi") or "ثبت نشده"
            status_fa = "مسدود" if c.get("is_blocked") else (
                "فعال" if c.get("bucket") in ("gold", "silver", "bronze", "trial") else "منقضی"
            )
            writer.writerow([
                c.get("full_name") or "مربی",
                phone,
                c.get("plan_title_fa") or "بدون اشتراک",
                status_fa,
                int(c.get("days_remaining") or 0),
                int(c.get("sms_remaining") or 0),
                last_backup,
            ])
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        fname = f"nemov_coaches_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
        await self.client.send_document(
            chat_id=chat_id,
            filename=fname,
            file_bytes=csv_bytes,
            caption=f"👥 <b>خروجی لیست مربیان نِمو</b>\nتعداد ردیف‌ها: <b>{to_fa_digits(len(coaches))}</b>",
            reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")]]),
        )
        return {"ok": True, "action": "admin_export_coaches", "rows": len(coaches), "filename": fname}

    async def _admin_export_sales_csv(self, chat_id: int) -> dict[str, Any]:
        txs = self._collect_combined_transactions(days=30)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "نوع",
            "موبایل",
            "شرح",
            "مبلغ اصلی (تومان)",
            "کد تخفیف",
            "مبلغ تخفیف (تومان)",
            "مبلغ نهایی (تومان)",
            "وضعیت",
            "تاریخ شمسی",
            "کد پیگیری",
            "رسید بانکی",
        ])
        status_fa_map = {"paid": "موفق", "failed": "ناموفق", "pending": "در انتظار"}
        for t in txs:
            writer.writerow([
                t.get("kind_fa") or t.get("kind"),
                t.get("phone") or "",
                t.get("description") or "",
                int(t.get("original_toman") or 0),
                t.get("discount_code") or "",
                int(t.get("discount_toman") or 0),
                int(t.get("amount_toman") or 0),
                status_fa_map.get(str(t.get("status") or ""), str(t.get("status") or "")),
                t.get("date_fa") or "-",
                t.get("track_id") or "-",
                t.get("ref_id") or "-",
            ])
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        fname = f"nemov_sales_30d_{datetime.now(timezone.utc).strftime('%Y%m%d')}.csv"
        await self.client.send_document(
            chat_id=chat_id,
            filename=fname,
            file_bytes=csv_bytes,
            caption=f"💰 <b>خروجی گزارش فروش ۳۰ روزه نِمو</b>\nتعداد تراکنش‌ها: <b>{to_fa_digits(len(txs))}</b>",
            reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")]]),
        )
        return {"ok": True, "action": "admin_export_sales", "rows": len(txs), "filename": fname}

    async def _admin_prompt_dm(self, chat_id: int, phone: str) -> dict[str, Any]:
        norm_p = normalize_phone(phone) or phone
        links = self.db.get_telegram_links_by_phone(norm_p) or []
        if not links:
            await self.client.send_message(
                chat_id,
                f"ℹ️ مربی با شماره <code>{esc(norm_p)}</code> هنوز حساب تلگرام خود را به ربات متصل نکرده است.",
                reply_markup=inline_keyboard([
                    [inline_button("👤 بازگشت به کارت مربی", callback_data=f"a:card:{norm_p}", style="primary")],
                    [inline_button("🔙 پنل مدیریت", callback_data="a:menu")],
                ]),
            )
            return {"ok": True, "action": "admin_dm_not_linked", "phone": norm_p}

        self._set_state(chat_id, {"step": "admin_await_dm", "target_phone": norm_p})
        await self.client.send_message(
            chat_id,
            f"✉️ متن پیام (یا تصویر با کپشن) برای ارسال مستقیم به مربی <code>{esc(norm_p)}</code> را ارسال کنید:",
            reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data=f"a:card:{norm_p}", style="danger")]]),
        )
        return {"ok": True, "action": "admin_dm_prompt", "phone": norm_p}

    async def _step_admin_send_dm(
        self,
        chat_id: int,
        state: dict[str, Any],
        text: str,
        caption: str,
        photo_file_id: str,
    ) -> dict[str, Any]:
        phone = str(state.get("target_phone") or "")
        links = self.db.get_telegram_links_by_phone(phone) or []
        self._clear_state(chat_id)
        if not links:
            await self.client.send_message(
                chat_id,
                f"ℹ️ مربی <code>{esc(phone)}</code> دیگر به تلگرام متصل نیست.",
                reply_markup=inline_keyboard([[inline_button("🔙 پنل مدیریت", callback_data="a:menu")]]),
            )
            return {"ok": True, "action": "admin_dm_not_linked", "phone": phone}

        sent = 0
        for lk in links:
            target_cid = int(lk["chat_id"])
            if photo_file_id:
                res = await self.client.send_photo(
                    target_cid,
                    photo_file_id,
                    caption=f"📩 <b>پیام از مدیریت نِمو:</b>\n\n{esc(caption)}",
                )
            else:
                res = await self.client.send_message(
                    target_cid,
                    f"📩 <b>پیام از مدیریت نِمو:</b>\n\n{esc(text)}",
                )
            if isinstance(res, dict) and res.get("ok"):
                sent += 1

        await self.client.send_message(
            chat_id,
            f"✅ پیام به <b>{to_fa_digits(sent)}</b> از <b>{to_fa_digits(len(links))}</b> نشست تلگرام مربی <code>{esc(phone)}</code> ارسال شد.",
            reply_markup=inline_keyboard([
                [inline_button("👤 بازگشت به کارت مربی", callback_data=f"a:card:{phone}", style="primary")],
                [inline_button("🔙 پنل مدیریت", callback_data="a:menu")],
            ]),
        )
        return {"ok": True, "action": "admin_dm_sent", "phone": phone, "sent": sent, "total": len(links)}

    async def _admin_coach_backup(self, chat_id: int, phone: str) -> dict[str, Any]:
        norm_p = normalize_phone(phone) or phone
        data = self.s3.download_backup(norm_p)
        if not data:
            await self.client.send_message(
                chat_id,
                f"ℹ️ هیچ نسخه پشتیبان ابری برای مربی <code>{esc(norm_p)}</code> ذخیره نشده است.",
                reply_markup=inline_keyboard([
                    [inline_button("👤 بازگشت به کارت مربی", callback_data=f"a:card:{norm_p}", style="primary")],
                    [inline_button("🔙 پنل مدیریت", callback_data="a:menu")],
                ]),
            )
            return {"ok": True, "action": "admin_backup_not_found", "phone": norm_p}

        sub = self._get_coach_subscription_info(norm_p)
        sms_acc = self.db.get_sms_account(norm_p) or {}
        coach_name = sub.get("full_name") or sms_acc.get("trainer_name") or "مربی"
        bmeta = self.db.get_backup_meta(norm_p) or {}
        last_date = bmeta.get("uploaded_at_shamsi") or bmeta.get("last_backup_shamsi") or to_shamsi()
        caption = (
            f"📥 <b>بکاپ ابری مربی</b>\n"
            f"• نام: <b>{esc(coach_name)}</b>\n"
            f"• شماره: <code>{esc(norm_p)}</code>\n"
            f"• تاریخ بکاپ: {esc(last_date)}"
        )
        if len(data) <= MAX_TELEGRAM_DOCUMENT_BYTES:
            await self.client.send_document(
                chat_id=chat_id,
                filename=f"nemov_backup_{norm_p}.db",
                file_bytes=data,
                caption=caption,
                reply_markup=inline_keyboard([
                    [inline_button("👤 بازگشت به کارت مربی", callback_data=f"a:card:{norm_p}", style="primary")],
                ]),
            )
            return {"ok": True, "action": "admin_backup_sent_document", "phone": norm_p, "size": len(data)}

        presigned = self.s3.generate_presigned_download_url(norm_p, expires_in=900)
        if not presigned:
            await self.client.send_message(
                chat_id,
                "❌ حجم فایل بکاپ بالای ۵۰ مگابایت است و ایجاد لینک دانلود موقت ناموفق بود.",
            )
            return {"ok": True, "action": "admin_backup_presign_failed", "phone": norm_p}

        await self.client.send_message(
            chat_id,
            f"{caption}\n\n"
            "به دلیل حجم بالای فایل (بیش از ۵۰ مگابایت)، لینک دانلود موقت (معتبر تا <b>۱۵ دقیقه</b>) ایجاد شد:",
            reply_markup=inline_keyboard([
                [inline_button("⬇️ دانلود بکاپ (اعتبار ۱۵ دقیقه)", url=presigned, style="success")],
                [inline_button("👤 بازگشت به کارت مربی", callback_data=f"a:card:{norm_p}", style="primary")],
            ]),
        )
        return {"ok": True, "action": "admin_backup_sent_presigned", "phone": norm_p, "size": len(data)}

    async def _admin_confirm_delete_coach(self, chat_id: int, phone: str) -> dict[str, Any]:
        norm_p = normalize_phone(phone) or phone
        sub = self._get_coach_subscription_info(norm_p)
        sms_acc = self.db.get_sms_account(norm_p) or {}
        coach_name = sub.get("full_name") or sms_acc.get("trainer_name") or "مربی"
        await self.client.send_message(
            chat_id,
            "⚠️ <b>هشدار حذف قطعی اکانت</b>\n\n"
            f"آیا از حذف کامل حساب <b>{esc(coach_name)}</b> (<code>{esc(norm_p)}</code>) مطمئن هستید؟\n\n"
            "موارد زیر به‌صورت غیرقابل بازگشت حذف خواهند شد:\n"
            "• حساب کاربری، اشتراک‌ها و تراکنش‌های لایسنس\n"
            "• حساب پیامک، تاریخچه شارژ، اتصال تلگرام، یادآورها و سوابق تخفیف ابری",
            reply_markup=inline_keyboard([
                [inline_button("⚠️ بله، حذف قطعی شود", callback_data=f"a:delok:{norm_p}", style="danger")],
                [inline_button("❌ انصراف", callback_data=f"a:card:{norm_p}", style="primary")],
            ]),
        )
        return {"ok": True, "action": "admin_delete_confirm_prompt", "phone": norm_p}

    async def _admin_execute_delete_coach(self, chat_id: int, phone: str) -> dict[str, Any]:
        from sqlalchemy import delete as sa_delete

        norm_p = normalize_phone(phone) or phone
        lic_deleted = 0
        try:
            _ensure_license_package_on_path()
            from nemov_license_server.app.models import (
                Account,
                Device,
                DeviceSwitchLog,
                Payment,
                Subscription,
                TrialClaim,
            )

            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                acc = sess.scalar(select(Account).where(Account.phone == norm_p))
                if acc is not None:
                    acc_id = acc.id
                    sess.execute(sa_delete(DeviceSwitchLog).where(DeviceSwitchLog.account_id == acc_id))
                    sess.execute(sa_delete(Device).where(Device.account_id == acc_id))
                    sess.execute(sa_delete(Payment).where(Payment.account_id == acc_id))
                    sess.execute(sa_delete(Subscription).where(Subscription.account_id == acc_id))
                    sess.execute(sa_delete(TrialClaim).where(TrialClaim.account_id == acc_id))
                    sess.delete(acc)
                    sess.commit()
                    lic_deleted = 1
        except Exception as exc:
            logger.warning("Failed to delete license account for %s: %s", norm_p, exc)

        cloud_counts = self.db.purge_coach_cloud_records(norm_p)
        await self.client.send_message(
            chat_id,
            f"🗑️ <b>اکانت <code>{esc(norm_p)}</code> به‌طور کامل حذف شد.</b>\n\n"
            f"• حساب لایسنس حذف‌شده: {to_fa_digits(lic_deleted)}\n"
            f"• حساب پیامک: {to_fa_digits(cloud_counts.get('sms_accounts', 0))}\n"
            f"• سفارش‌های پیامک: {to_fa_digits(cloud_counts.get('sms_recharge_payments', 0))}\n"
            f"• اتصال‌های تلگرام: {to_fa_digits(cloud_counts.get('telegram_links', 0))}\n"
            f"• لاگ یادآورها: {to_fa_digits(cloud_counts.get('telegram_reminder_logs', 0))}\n"
            f"• سوابق مصرف تخفیف: {to_fa_digits(cloud_counts.get('discount_redemptions', 0))}",
            reply_markup=inline_keyboard([
                [inline_button("👥 بازگشت به لیست مربیان", callback_data="a:coaches", style="primary")],
                [inline_button("🔙 پنل مدیریت", callback_data="a:menu")],
            ]),
        )
        return {
            "ok": True,
            "action": "admin_coach_deleted",
            "phone": norm_p,
            "license_deleted": lic_deleted,
            "cloud_counts": cloud_counts,
        }

    async def _step_admin_search(self, chat_id: int, raw: str) -> dict[str, Any]:
        query = normalize_digits(raw).strip()
        if not query:
            await self.client.send_message(chat_id, "❌ عبارت جستجو خالی است.")
            return {"ok": True, "action": "empty_search"}

        matched_phones: list[str] = []
        norm_p = normalize_phone(query)
        if norm_p:
            matched_phones.append(norm_p)
        else:
            try:
                _ensure_license_package_on_path()
                from nemov_license_server.app.models import Account

                ctx = self._get_license_ctx()
                with ctx["session_factory"]() as sess:
                    like = f"%{query}%"
                    accs = sess.scalars(
                        select(Account).where(or_(Account.phone.ilike(like), Account.full_name.ilike(like)))
                    ).all()
                    for a in accs[:5]:
                        if a.phone not in matched_phones:
                            matched_phones.append(a.phone)
            except Exception as exc:
                logger.warning("Admin license search failed: %s", exc)
            for s in self.db.get_all_sms_accounts():
                if query.lower() in str(s.get("trainer_name") or "").lower() or query in str(s.get("phone") or ""):
                    if s["phone"] not in matched_phones:
                        matched_phones.append(s["phone"])

        self._clear_state(chat_id)
        if not matched_phones:
            await self.client.send_message(
                chat_id,
                "❌ مربی با این مشخصات یافت نشد.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data="a:menu")]]),
            )
            return {"ok": True, "action": "search_not_found"}

        for p in matched_phones[:3]:
            await self._send_admin_coach_card(chat_id, p)
        return {"ok": True, "action": "search_found", "phones": matched_phones[:3]}

    async def _admin_extend_coach(self, chat_id: int, phone: str, days: int) -> dict[str, Any]:
        _ensure_license_package_on_path()
        from nemov_license_server.app import admin_service

        sub = self._get_coach_subscription_info(phone)
        plan_code = sub.get("plan_code") if sub.get("plan_code") in _PLAN_TITLES else "bronze"
        ctx = self._get_license_ctx()
        with ctx["session_factory"]() as sess:
            admin_service.grant_manual_subscription(
                session=sess,
                phone_raw=phone,
                full_name=sub.get("full_name") or "",
                plan_code=plan_code,
                duration_days=days,
                mode="extend",
                note=f"افزودن {days} روز از ربات مدیریت تلگرام",
                amount_toman=0,
                settings=ctx["settings"],
                actor=f"tg_admin:{chat_id}",
                ip_address="telegram",
            )
        await self.client.send_message(chat_id, f"✅ {to_fa_digits(days)} روز به اشتراک <code>{esc(phone)}</code> اضافه شد.")
        await self._send_admin_coach_card(chat_id, phone)
        return {"ok": True, "action": "extended", "phone": phone, "days": days}

    async def _admin_set_plan(self, chat_id: int, phone: str, plan_code: str) -> dict[str, Any]:
        _ensure_license_package_on_path()
        from nemov_license_server.app import admin_service

        sub = self._get_coach_subscription_info(phone)
        days = max(30, int(sub.get("days_remaining") or 30))
        ctx = self._get_license_ctx()
        with ctx["session_factory"]() as sess:
            admin_service.grant_manual_subscription(
                session=sess,
                phone_raw=phone,
                full_name=sub.get("full_name") or "",
                plan_code=plan_code,
                duration_days=days,
                mode="replace",
                note=f"تغییر پلن به {plan_code} از ربات مدیریت تلگرام",
                amount_toman=0,
                settings=ctx["settings"],
                actor=f"tg_admin:{chat_id}",
                ip_address="telegram",
            )
        await self.client.send_message(chat_id, f"✅ پلن <code>{esc(phone)}</code> به <b>{esc(_PLAN_TITLES.get(plan_code, plan_code))}</b> تغییر یافت.")
        await self._send_admin_coach_card(chat_id, phone)
        return {"ok": True, "action": "plan_changed", "phone": phone, "plan_code": plan_code}

    # ------------------------------------------------------------------
    # Admin Plan Pricing Control (Live sync across Website, Store & Bot)
    # ------------------------------------------------------------------

    _PRICE_PLAN_EMOJIS = {
        "bronze": "🥉",
        "silver": "🥈",
        "gold": "🥇",
    }

    async def _admin_show_prices_overview(self, chat_id: int) -> dict[str, Any]:
        _ensure_license_package_on_path()
        from nemov_license_server.app import service as lic_service

        ctx = self._get_license_ctx()
        with ctx["session_factory"]() as sess:
            plans = lic_service.get_plans_catalog(sess)

        lines = [
            "💰 <b>تنظیم قیمت پلن‌های اشتراک نِمو</b>",
            "هر تغییری اینجا ذخیره شود، هم‌زمان در <b>سایت اصلی</b>، <b>فروشگاه</b>، <b>درگاه پرداخت</b> و <b>ربات</b> اعمال می‌شود.\n",
        ]
        plan_buttons = []
        for p in plans:
            code = str(p.get("code") or "").lower()
            emoji = self._PRICE_PLAN_EMOJIS.get(code, "📦")
            title = str(p.get("title_fa") or _PLAN_TITLES.get(code, code))
            max_dev = int(p.get("max_devices") or 1)
            lines.append(f"{emoji} <b>{esc(title)}</b> (حداکثر {to_fa_digits(max_dev)} دستگاه):")
            for pr in p.get("prices") or []:
                p_title = str(pr.get("title_fa") or pr.get("period_code") or "")
                p_val = int(pr.get("price_toman") or 0)
                lines.append(f"   • {esc(p_title)}: <b>{fmt_toman(p_val)} تومان</b>")
            lines.append("")
            if code:
                plan_buttons.append(
                    inline_button(f"{emoji} {title}", callback_data=f"a:price:p:{code}", style="primary")
                )

        rows = [plan_buttons] if plan_buttons else []
        rows.append([inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")])
        await self.client.send_message(chat_id, "\n".join(lines).strip(), reply_markup=inline_keyboard(rows))
        return {"ok": True, "action": "admin_prices_overview", "plan_count": len(plans)}

    async def _admin_show_plan_prices(self, chat_id: int, plan_code: str) -> dict[str, Any]:
        _ensure_license_package_on_path()
        from nemov_license_server.app import service as lic_service

        ctx = self._get_license_ctx()
        with ctx["session_factory"]() as sess:
            plans = lic_service.get_plans_catalog(sess)

        target = next((p for p in plans if str(p.get("code") or "").lower() == plan_code), None)
        if not target:
            await self.client.send_message(
                chat_id,
                "❌ پلن مورد نظر یافت نشد.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به لیست پلن‌ها", callback_data="a:prices")]]),
            )
            return {"ok": True, "action": "admin_plan_not_found"}

        emoji = self._PRICE_PLAN_EMOJIS.get(plan_code, "📦")
        title = str(target.get("title_fa") or _PLAN_TITLES.get(plan_code, plan_code))
        lines = [
            f"{emoji} <b>ویرایش تعرفه‌های {esc(title)}</b>",
            f"سقف دستگاه: <b>{to_fa_digits(int(target.get('max_devices') or 1))}</b>\n",
            "دوره‌ای که می‌خواهید قیمتش را تغییر دهید انتخاب کنید:",
        ]
        rows = []
        for pr in target.get("prices") or []:
            p_code = str(pr.get("period_code") or "").lower()
            p_title = str(pr.get("title_fa") or p_code)
            p_val = int(pr.get("price_toman") or 0)
            lines.append(f"• {esc(p_title)}: <b>{fmt_toman(p_val)} تومان</b>")
            rows.append([
                inline_button(
                    f"✏️ {p_title} ({fmt_toman(p_val)} ت)",
                    callback_data=f"a:price:e:{plan_code}:{p_code}",
                    style="primary",
                )
            ])
        rows.append([inline_button("🔙 بازگشت به لیست پلن‌ها", callback_data="a:prices")])
        rows.append([inline_button("🛡️ پنل مدیریت", callback_data="a:menu")])
        await self.client.send_message(chat_id, "\n".join(lines), reply_markup=inline_keyboard(rows))
        return {"ok": True, "action": "admin_plan_prices", "plan_code": plan_code}

    async def _admin_prompt_plan_price(self, chat_id: int, plan_code: str, period_code: str) -> dict[str, Any]:
        _ensure_license_package_on_path()
        from nemov_license_server.app import service as lic_service

        ctx = self._get_license_ctx()
        with ctx["session_factory"]() as sess:
            plans = lic_service.get_plans_catalog(sess)

        target = next((p for p in plans if str(p.get("code") or "").lower() == plan_code), None)
        period = None
        if target:
            period = next(
                (pr for pr in (target.get("prices") or []) if str(pr.get("period_code") or "").lower() == period_code),
                None,
            )
        if not target or not period:
            await self.client.send_message(
                chat_id,
                "❌ پلن یا دوره انتخاب‌شده یافت نشد.",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت به لیست پلن‌ها", callback_data="a:prices")]]),
            )
            return {"ok": True, "action": "admin_price_period_not_found"}

        plan_title = str(target.get("title_fa") or _PLAN_TITLES.get(plan_code, plan_code))
        period_title = str(period.get("title_fa") or period_code)
        old_price = int(period.get("price_toman") or 0)
        self._set_state(
            chat_id,
            {
                "step": "a_price_amount",
                "plan_code": plan_code,
                "period_code": period_code,
                "plan_title": plan_title,
                "period_title": period_title,
                "old_price": old_price,
            },
        )
        await self.client.send_message(
            chat_id,
            f"✏️ <b>تغییر قیمت {esc(plan_title)} — {esc(period_title)}</b>\n\n"
            f"قیمت فعلی: <b>{fmt_toman(old_price)} تومان</b>\n\n"
            "مبلغ جدید را به <b>تومان</b> ارسال کنید (ارقام فارسی یا انگلیسی و کاما مجاز است؛ مثال: <code>1150000</code> یا <code>۱,۱۵۰,۰۰۰</code>):",
            reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data=f"a:price:p:{plan_code}")]]),
        )
        return {"ok": True, "action": "admin_price_prompt", "plan_code": plan_code, "period_code": period_code}

    async def _step_admin_price_amount(self, chat_id: int, state: dict[str, Any], raw_text: str) -> dict[str, Any]:
        plan_code = str(state.get("plan_code") or "")
        period_code = str(state.get("period_code") or "")
        plan_title = str(state.get("plan_title") or _PLAN_TITLES.get(plan_code, plan_code))
        period_title = str(state.get("period_title") or period_code)
        old_price = int(state.get("old_price") or 0)

        cleaned = normalize_digits(raw_text or "")
        for tok in ("تومان", "تومن", "ریال", ",", "،", " ", "\u200c", "_"):
            cleaned = cleaned.replace(tok, "")

        if not cleaned.isdigit():
            await self.client.send_message(
                chat_id,
                "❌ مبلغ واردشده معتبر نیست. لطفاً فقط عدد مبلغ جدید را به تومان ارسال کنید (مثال: <code>1150000</code>):",
                reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data=f"a:price:p:{plan_code}")]]),
            )
            return {"ok": True, "action": "admin_price_invalid"}

        new_price = int(cleaned)
        if new_price < 1000 or new_price > 500_000_000:
            await self.client.send_message(
                chat_id,
                "❌ مبلغ باید بین <b>۱,۰۰۰</b> تا <b>۵۰۰,۰۰۰,۰۰۰ تومان</b> باشد. لطفاً دوباره ارسال کنید:",
                reply_markup=inline_keyboard([[inline_button("❌ انصراف", callback_data=f"a:price:p:{plan_code}")]]),
            )
            return {"ok": True, "action": "admin_price_out_of_range"}

        new_state = dict(state)
        new_state["step"] = "a_price_confirm"
        new_state["new_price"] = new_price
        self._set_state(chat_id, new_state)

        await self.client.send_message(
            chat_id,
            f"🔎 <b>تایید تغییر قیمت</b>\n\n"
            f"پلن: <b>{esc(plan_title)}</b>\n"
            f"دوره: <b>{esc(period_title)}</b>\n"
            f"قیمت قبلی: <s>{fmt_toman(old_price)} تومان</s>\n"
            f"قیمت جدید: <b>{fmt_toman(new_price)} تومان</b>\n\n"
            "آیا این تغییر ذخیره و بلافاصله روی سایت اصلی، فروشگاه و درگاه پرداخت اعمال شود؟",
            reply_markup=inline_keyboard([
                [inline_button("✅ تایید و ذخیره نهایی", callback_data="a:price:save", style="success")],
                [inline_button("❌ انصراف", callback_data=f"a:price:p:{plan_code}", style="danger")],
            ]),
        )
        return {"ok": True, "action": "admin_price_confirm_prompt", "new_price": new_price}

    async def _admin_save_plan_price(self, chat_id: int, state: dict[str, Any]) -> dict[str, Any]:
        if str(state.get("step") or "") != "a_price_confirm":
            await self.client.send_message(
                chat_id,
                "⚠️ هیچ تغییر قیمت در انتظار تاییدی وجود ندارد.",
                reply_markup=inline_keyboard([[inline_button("💰 لیست قیمت پلن‌ها", callback_data="a:prices")]]),
            )
            return {"ok": True, "action": "admin_price_no_pending"}

        plan_code = str(state.get("plan_code") or "")
        period_code = str(state.get("period_code") or "")
        plan_title = str(state.get("plan_title") or _PLAN_TITLES.get(plan_code, plan_code))
        period_title = str(state.get("period_title") or period_code)
        old_price = int(state.get("old_price") or 0)
        new_price = int(state.get("new_price") or 0)

        _ensure_license_package_on_path()
        from nemov_license_server.app import admin_service, service as lic_service

        try:
            ctx = self._get_license_ctx()
            with ctx["session_factory"]() as sess:
                admin_service.update_plan_price(
                    session=sess,
                    plan_code=plan_code,
                    period_code=period_code,
                    price_toman=new_price,
                    discount_percent=None,
                    badge_text=None,
                    max_devices=None,
                    actor=f"telegram_admin:{chat_id}",
                    ip_address="telegram",
                )
        except lic_service.ServiceError as exc:
            await self.client.send_message(
                chat_id,
                f"❌ خطا در ذخیره قیمت: {esc(exc.message)}",
                reply_markup=inline_keyboard([[inline_button("🔙 بازگشت", callback_data=f"a:price:p:{plan_code}")]]),
            )
            return {"ok": True, "action": "admin_price_save_error", "error": exc.code}

        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            f"✅ قیمت جدید با موفقیت ذخیره شد و هم‌زمان در <b>سایت اصلی</b>، <b>فروشگاه</b>، <b>درگاه پرداخت</b> و <b>ربات</b> اعمال گردید!\n\n"
            f"📦 {esc(plan_title)} — {esc(period_title)}\n"
            f"<s>{fmt_toman(old_price)} تومان</s> ← <b>{fmt_toman(new_price)} تومان</b>",
            reply_markup=inline_keyboard([
                [inline_button(f"🔙 تعرفه‌های {plan_title}", callback_data=f"a:price:p:{plan_code}", style="primary")],
                [inline_button("💰 لیست همه پلن‌ها", callback_data="a:prices")],
                [inline_button("🛡️ بازگشت به پنل مدیریت", callback_data="a:menu")],
            ]),
        )
        return {
            "ok": True,
            "action": "admin_price_saved",
            "plan_code": plan_code,
            "period_code": period_code,
            "old_price": old_price,
            "new_price": new_price,
        }

    async def _step_admin_sms_adjust(
        self, chat_id: int, state: dict[str, Any], raw: str
    ) -> dict[str, Any]:
        phone = str(state.get("target_phone") or "")
        delta = parse_strict_int(raw)
        if delta is None or delta == 0:
            await self.client.send_message(chat_id, "❌ مقدار نامعتبر است. عدد صحیح مثل <code>+100</code> یا <code>-20</code> ارسال کنید:")
            return {"ok": True, "action": "invalid_sms_delta"}

        acc = self.db.get_sms_account(phone) or {
            "phone": phone,
            "trainer_name": "مربی",
            "remaining": 0,
            "total_credited": 0,
            "total_used": 0,
            "status": "active",
            "last_recharge_shamsi": "-",
        }
        new_rem = max(0, int(acc.get("remaining") or 0) + delta)
        new_credited = int(acc.get("total_credited") or 0) + (delta if delta > 0 else 0)
        acc["remaining"] = new_rem
        acc["total_credited"] = new_credited
        if delta > 0:
            acc["last_recharge_shamsi"] = to_shamsi()
            acc["status"] = "active"
        self.db.upsert_sms_account(acc)
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            f"✅ موجودی پیامک <code>{esc(phone)}</code> به‌روزرسانی شد.\nموجودی جدید: <b>{fmt_toman(new_rem)} عدد</b>",
        )
        await self._send_admin_coach_card(chat_id, phone)
        return {"ok": True, "action": "sms_adjusted", "phone": phone, "new_remaining": new_rem}

    async def _step_admin_wallet_adjust(
        self, chat_id: int, state: dict[str, Any], raw: str
    ) -> dict[str, Any]:
        phone = str(state.get("target_phone") or "")
        delta = parse_strict_int(raw)
        if delta is None or delta == 0:
            await self.client.send_message(
                chat_id,
                "❌ مقدار نامعتبر است. عدد صحیح به تومان ارسال کنید (مثلاً <code>+50000</code> یا <code>-20000</code>):",
            )
            return {"ok": True, "action": "invalid_wallet_delta"}
        res = self.db.admin_adjust_wallet_atomic(phone, delta)
        new_bal = int(res.get("balance_toman") or 0)
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            f"✅ موجودی کیف پول <code>{esc(phone)}</code> به‌روزرسانی شد.\nموجودی جدید: <b>{fmt_toman(new_bal)} تومان</b>",
        )
        await self._send_admin_coach_card(chat_id, phone)
        return {"ok": True, "action": "wallet_adjusted", "phone": phone, "new_balance": new_bal}

    async def _admin_toggle_block(self, chat_id: int, phone: str, blocked: bool) -> dict[str, Any]:
        _ensure_license_package_on_path()
        from nemov_license_server.app import admin_service
        from nemov_license_server.app.models import Account

        ctx = self._get_license_ctx()
        with ctx["session_factory"]() as sess:
            acc = sess.scalar(select(Account).where(Account.phone == phone))
            if acc is None:
                await self.client.send_message(chat_id, "❌ حساب کاربری لایسنس برای این شماره یافت نشد.")
                return {"ok": True, "action": "account_not_found"}
            admin_service.set_account_blocked(
                session=sess,
                account_id=acc.id,
                blocked=blocked,
                settings=ctx["settings"],
                actor=f"tg_admin:{chat_id}",
                ip_address="telegram",
            )
        label = "مسدود" if blocked else "آزاد"
        await self.client.send_message(chat_id, f"✅ حساب <code>{esc(phone)}</code> {label} شد.")
        await self._send_admin_coach_card(chat_id, phone)
        return {"ok": True, "action": "block_toggled", "phone": phone, "blocked": blocked}

    # ------------------------- DISCOUNTS & BROADCAST -------------------------

    async def _admin_discount_menu(self, chat_id: int) -> dict[str, Any]:
        codes = self.db.list_discount_codes(active_only=False)
        rows = [[inline_button("➕ ساخت کد تخفیف جدید", callback_data="a:dnew", style="success")]]
        lines = ["🏷️ <b>مدیریت کدهای تخفیف</b>\n"]
        if not codes:
            lines.append("هنوز کد تخفیفی ثبت نشده است.")
        for c in codes[:15]:
            code = c["code"]
            active = bool(c.get("is_active"))
            st_lbl = "فعال ✅" if active else "غیرفعال ⛔"
            max_u = c.get("max_uses")
            uses_str = f"{to_fa_digits(c.get('used_count') or 0)}/{to_fa_digits(max_u) if max_u is not None else '∞'}"
            lines.append(
                f"• <code>{esc(code)}</code> — {to_fa_digits(c['percent'])}% | دامنه: {esc(c['scope'])} | مصرف: {uses_str} | {st_lbl}"
            )
            rows.append([
                inline_button(f"{'⛔ غیرفعال‌سازی' if active else '✅ فعال‌سازی'} {code}", callback_data=f"a:dtog:{code}"),
                inline_button(f"📢 ارسال {code}", callback_data=f"a:dbcast:{code}", style="primary"),
            ])
        rows.append([inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")])
        await self.client.send_message(chat_id, "\n".join(lines), reply_markup=inline_keyboard(rows))
        return {"ok": True, "action": "disc_menu", "count": len(codes)}

    async def _step_disc_code(self, chat_id: int, raw: str) -> dict[str, Any]:
        code = normalize_digits(raw).strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
            await self.client.send_message(chat_id, "❌ کد تخفیف باید ۳ تا ۳۲ کاراکتر انگلیسی/عدد باشد:")
            return {"ok": True, "action": "invalid_disc_code"}
        self._set_state(chat_id, {"step": "disc_percent", "code": code})
        await self.client.send_message(chat_id, f"درصد تخفیف برای <code>{esc(code)}</code> را وارد کنید (۱ تا ۹۰):")
        return {"ok": True, "action": "disc_code_ok"}

    async def _step_disc_percent(
        self, chat_id: int, state: dict[str, Any], raw: str
    ) -> dict[str, Any]:
        pct = parse_strict_int(raw)
        if pct is None or pct < 1 or pct > 90:
            await self.client.send_message(chat_id, "❌ درصد تخفیف باید عددی بین ۱ تا ۹۰ باشد:")
            return {"ok": True, "action": "invalid_disc_percent"}
        st = dict(state)
        st["percent"] = pct
        st["step"] = "disc_scope"
        self._set_state(chat_id, st)
        await self.client.send_message(
            chat_id,
            "دامنه کاربرد این کد تخفیف را انتخاب کنید:",
            reply_markup=inline_keyboard([
                [
                    inline_button("💎 فقط لایسنس", callback_data="a:dscope:license"),
                    inline_button("💬 فقط پیامک", callback_data="a:dscope:sms"),
                    inline_button("🌟 هر دو", callback_data="a:dscope:both", style="success"),
                ]
            ]),
        )
        return {"ok": True, "action": "disc_percent_ok"}

    async def _step_disc_max_uses(
        self, chat_id: int, state: dict[str, Any], raw: str
    ) -> dict[str, Any]:
        mu = parse_strict_int(raw)
        if mu is None or mu < 0:
            await self.client.send_message(chat_id, "❌ لطفاً عدد ۰ (نامحدود) یا یک عدد مثبت وارد کنید:")
            return {"ok": True, "action": "invalid_disc_max_uses"}
        st = dict(state)
        st["max_uses"] = None if mu == 0 else mu
        st["step"] = "disc_expiry_days"
        self._set_state(chat_id, st)
        await self.client.send_message(
            chat_id,
            "مدت اعتبار کد چند روز باشد؟ (برای بدون انقضا عدد <code>0</code> بزنید):",
        )
        return {"ok": True, "action": "disc_max_uses_ok"}

    async def _step_disc_expiry_days(
        self, chat_id: int, state: dict[str, Any], raw: str
    ) -> dict[str, Any]:
        days = parse_strict_int(raw)
        if days is None or days < 0:
            await self.client.send_message(chat_id, "❌ لطفاً عدد ۰ (بدون انقضا) یا تعداد روز مثبت وارد کنید:")
            return {"ok": True, "action": "invalid_disc_expiry"}
        code = str(state.get("code") or "")
        pct = int(state.get("percent") or 0)
        scope = str(state.get("scope") or "both")
        max_uses = state.get("max_uses")
        expires_at = (
            (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
            if days > 0
            else None
        )
        self.db.create_discount_code(
            code=code,
            percent=pct,
            scope=scope,
            max_uses=max_uses,
            per_user_limit=1,
            expires_at=expires_at,
            created_by=f"tg_admin:{chat_id}",
            is_active=True,
        )
        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            f"✅ <b>کد تخفیف با موفقیت ساخته شد!</b>\n\n"
            f"• کد: <code>{esc(code)}</code>\n"
            f"• تخفیف: {to_fa_digits(pct)}%\n"
            f"• دامنه: {esc(scope)}\n"
            f"• سقف استفاده کل: {to_fa_digits(max_uses) if max_uses is not None else 'نامحدود'}\n"
            f"• سهم هر کاربر: ۱ بار",
            reply_markup=inline_keyboard([
                [inline_button("📢 اطلاع‌رسانی این کد به همه مربیان (Broadcast)", callback_data=f"a:dbcast:{code}", style="success")],
                [inline_button("🏷️ مدیریت کدهای تخفیف", callback_data="a:disc")],
                [inline_button("🔙 بازگشت به پنل مدیریت", callback_data="a:menu")],
            ]),
        )
        return {"ok": True, "action": "disc_created", "code": code}

    async def _admin_broadcast_discount_code(self, chat_id: int, code: str) -> dict[str, Any]:
        disc = self.db.get_discount_code(code)
        if not disc:
            await self.client.send_message(chat_id, "❌ کد تخفیف یافت نشد.")
            return {"ok": True, "action": "disc_not_found"}
        scope_fa = {"license": "خرید و تمدید اشتراک", "sms": "شارژ بسته پیامکی", "both": "اشتراک و پیامک"}.get(
            disc["scope"], disc["scope"]
        )
        text = (
            f"🎁 <b>کد تخفیف ویژه نِمو!</b>\n\n"
            f"کد: <code>{esc(disc['code'])}</code>\n"
            f"میزان تخفیف: <b>{to_fa_digits(disc['percent'])}%</b>\n"
            f"قابل استفاده در: <b>{scope_fa}</b>\n\n"
            "همین حالا می‌توانید از داخل ربات یا وب‌سایت نِمو استفاده کنید!"
        )
        return await self._admin_execute_broadcast(chat_id, target="all", text=text)

    async def _step_bcast_preview(
        self, chat_id: int, state: dict[str, Any], raw: str
    ) -> dict[str, Any]:
        msg_text = raw.strip()
        if not msg_text:
            await self.client.send_message(chat_id, "❌ متن پیام نمی‌تواند خالی باشد:")
            return {"ok": True, "action": "empty_bcast"}
        st = dict(state)
        st["message"] = msg_text
        st["step"] = "bcast_confirm"
        self._set_state(chat_id, st)
        await self.client.send_message(
            chat_id,
            f"👁 <b>پیش‌نمایش پیام همگانی</b> (مخاطب: {esc(st.get('target') or 'all')}):\n\n"
            f"{esc(msg_text)}\n\n"
            "آیا ارسال به مربیان را تایید می‌کنید؟",
            reply_markup=inline_keyboard([
                [inline_button("✅ تایید و ارسال همگانی", callback_data="a:bconfirm", style="success")],
                [inline_button("🔙 انصراف", callback_data="a:menu", style="danger")],
            ]),
        )
        return {"ok": True, "action": "bcast_preview"}

    async def _admin_execute_broadcast(
        self, chat_id: int, target: str, text: str
    ) -> dict[str, Any]:
        links = self.db.list_telegram_links(linked_only=True)
        recipients: list[int] = []
        for lk in links:
            p = str(lk.get("phone") or "")
            if not p:
                continue
            cid = int(lk["chat_id"])
            if target == "all":
                recipients.append(cid)
            else:
                sub = self._get_coach_subscription_info(p)
                if target in ("bronze", "silver", "gold") and sub.get("plan_code") == target:
                    recipients.append(cid)
                elif target == "expiring7" and not sub.get("is_read_only") and int(sub.get("days_remaining") or 999) <= 7:
                    recipients.append(cid)

        sent = 0
        for idx, cid in enumerate(recipients):
            res = await self.client.send_message(cid, text)
            if isinstance(res, dict) and res.get("ok"):
                sent += 1
            if idx < len(recipients) - 1:
                await asyncio.sleep(BROADCAST_DELAY_SECONDS)

        self._clear_state(chat_id)
        await self.client.send_message(
            chat_id,
            f"✅ پیام همگانی ارسال شد: <b>{to_fa_digits(sent)}</b> از <b>{to_fa_digits(len(recipients))}</b> مربی.",
            reply_markup=self._admin_menu_markup(),
        )
        return {"ok": True, "action": "broadcast_sent", "sent": sent, "total": len(recipients)}

    # ------------------------- NOTIFICATIONS & STARTUP -------------------------

    async def notify_sale_event(self, event: dict[str, Any]) -> None:
        """Sends real-time receipt to linked coach and instant sale alert to admin(s)."""
        kind = str(event.get("kind") or "unknown")
        phone = str(event.get("phone") or "")
        trainer_name = str(event.get("trainer_name") or "مربی")
        amount = int(event.get("amount_toman") or 0)
        ref_id = str(event.get("ref_id") or "-")
        disc_code = str(event.get("discount_code") or "").strip()
        disc_amt = int(event.get("discount_amount_toman") or 0)
        paid_at = str(event.get("paid_at_shamsi") or to_shamsi())

        if kind == "wallet_topup":
            new_bal = int(event.get("new_balance") or 0)
            coach_text = (
                "✅ <b>رسید شارژ کیف پول نِمو</b>\n\n"
                f"• مبلغ واریزی: <b>{fmt_toman(amount)} تومان</b>\n"
                f"• موجودی جدید کیف پول: <b>{fmt_toman(new_bal)} تومان</b>\n"
                f"• شماره رسید بانک: <code>{esc(ref_id)}</code>\n"
                f"• تاریخ: {esc(paid_at)}"
            )
            admin_text = (
                "💰 <b>شارژ جدید کیف پول!</b>\n\n"
                f"• مربی: <b>{esc(trainer_name)}</b> (<code>{esc(phone)}</code>)\n"
                f"• مبلغ: <b>{fmt_toman(amount)} تومان</b>\n"
                f"• موجودی جدید: <b>{fmt_toman(new_bal)} تومان</b>\n"
                f"• رسید: <code>{esc(ref_id)}</code>"
            )
        elif kind == "sms":
            sms_count = int(event.get("sms_count") or 0)
            new_bal = int(event.get("new_balance") or 0)
            coach_text = (
                "✅ <b>رسید شارژ بسته پیامکی نِمو</b>\n\n"
                f"• تعداد پیامک افزوده‌شده: <b>{fmt_toman(sms_count)} عدد</b>\n"
                f"• موجودی جدید: <b>{fmt_toman(new_bal)} عدد</b>\n"
                f"• مبلغ پرداختی: <b>{fmt_toman(amount)} تومان</b>\n"
                f"• شماره رسید بانک: <code>{esc(ref_id)}</code>\n"
                f"• تاریخ: {esc(paid_at)}"
            )
            admin_text = (
                "💰 <b>فروش جدید بسته پیامکی!</b>\n\n"
                f"• مربی: <b>{esc(trainer_name)}</b> (<code>{esc(phone)}</code>)\n"
                f"• تعداد: <b>{fmt_toman(sms_count)} پیامک</b>\n"
                f"• مبلغ: <b>{fmt_toman(amount)} تومان</b>\n"
                + (f"• کد تخفیف: <code>{esc(disc_code)}</code> (-{fmt_toman(disc_amt)} ت)\n" if disc_code else "")
                + f"• رسید: <code>{esc(ref_id)}</code>"
            )
        else:
            plan_title = str(event.get("plan_title_fa") or event.get("plan_code") or "")
            period_title = str(event.get("period_title_fa") or event.get("period_code") or "")
            expires_fa = str(event.get("expires_at_shamsi") or "-")
            coach_text = (
                "✅ <b>رسید خرید / تمدید اشتراک نِمو</b>\n\n"
                f"• پلن: <b>{esc(plan_title)} ({esc(period_title)})</b>\n"
                f"• اعتبار تا: <b>{esc(expires_fa)}</b>\n"
                f"• مبلغ پرداختی: <b>{fmt_toman(amount)} تومان</b>\n"
                f"• شماره رسید بانک: <code>{esc(ref_id)}</code>\n"
                f"• تاریخ: {esc(paid_at)}"
            )
            admin_text = (
                "💎 <b>فروش جدید اشتراک نِمو!</b>\n\n"
                f"• مربی: <b>{esc(trainer_name)}</b> (<code>{esc(phone)}</code>)\n"
                f"• پلن: <b>{esc(plan_title)} ({esc(period_title)})</b>\n"
                f"• مبلغ: <b>{fmt_toman(amount)} تومان</b>\n"
                + (f"• کد تخفیف: <code>{esc(disc_code)}</code> (-{fmt_toman(disc_amt)} ت)\n" if disc_code else "")
                + f"• رسید: <code>{esc(ref_id)}</code>"
            )

        if phone:
            for lk in self.db.get_telegram_links_by_phone(phone):
                await self.client.send_message(int(lk["chat_id"]), coach_text)
        for aid in parse_admin_ids():
            await self.client.send_message(aid, admin_text)

    def notify_sale_event_sync_bridge(self, event: dict[str, Any]) -> None:
        """Thread-safe sync hook bridge called from `telegram_hooks.notify_sale_event_sync`."""
        coro = self.notify_sale_event(event)
        try:
            running = asyncio.get_running_loop()
            running.create_task(coro)
            return
        except RuntimeError:
            pass
        if self._loop is not None and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, self._loop)
            return
        asyncio.run(coro)

    async def configure_bot_on_startup(self) -> dict[str, Any]:
        """Registers webhook and scoped bot commands safely on startup."""
        if not self.client.is_configured():
            return {"configured": False, "reason": "missing_token"}

        webhook_url = (
            os.environ.get("TELEGRAM_WEBHOOK_URL", "").strip()
            or f"{self.main_site_url}/api/telegram/webhook"
        )
        secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "").strip()
        wh_res = await self.client.set_webhook(url=webhook_url, secret_token=secret)

        coach_cmds = [
            {"command": "start", "description": "شروع / نمایش منوی اصلی"},
            {"command": "menu", "description": "باز کردن منوی خدمات نِمو"},
            {"command": "logout", "description": "خروج از حساب کاربری"},
        ]
        admin_cmds = coach_cmds + [
            {"command": "admin", "description": "باز کردن پنل مدیریت نِمو"},
        ]
        await self.client.set_my_commands(coach_cmds)
        for aid in parse_admin_ids():
            await self.client.set_my_commands(
                admin_cmds,
                scope={"type": "chat", "chat_id": int(aid)},
            )
        return {"configured": True, "webhook_url": webhook_url, "webhook_ok": bool(wh_res.get("ok"))}
