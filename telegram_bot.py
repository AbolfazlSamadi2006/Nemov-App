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
    from .db import to_shamsi
    from .telegram_client import TelegramClient, inline_button, inline_keyboard
except ImportError:
    from db import to_shamsi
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

    @property
    def main_site_url(self) -> str:
        raw = self._main_site_url or os.environ.get("MAIN_SITE_URL", "https://nemovapp.ir")
        return raw.strip().rstrip("/") or "https://nemovapp.ir"

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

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
