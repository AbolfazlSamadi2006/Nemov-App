"""Async Telegram Bot API client with Cloudflare Relay and button-style fallback support."""

from __future__ import annotations

import copy
import logging
import os
from typing import Any, Optional

import httpx

logger = logging.getLogger("nemov.telegram_client")

DEFAULT_TELEGRAM_API_BASE = "https://api.telegram.org"
VALID_BUTTON_STYLES = ("success", "primary", "danger")


def inline_button(
    text: str,
    callback_data: Optional[str] = None,
    url: Optional[str] = None,
    style: Optional[str] = None,
) -> dict[str, Any]:
    """Builds a Telegram inline keyboard button, optionally including Telegram button `style`."""
    btn: dict[str, Any] = {"text": str(text)}
    if callback_data is not None:
        btn["callback_data"] = str(callback_data)
    if url is not None:
        btn["url"] = str(url)
    if style and style in VALID_BUTTON_STYLES:
        btn["style"] = style
    return btn


def inline_keyboard(rows: list[list[dict[str, Any]]]) -> dict[str, Any]:
    """Wraps rows of inline buttons into a Telegram `reply_markup` dict."""
    return {"inline_keyboard": rows}


def _has_button_styles(reply_markup: Any) -> bool:
    if not isinstance(reply_markup, dict):
        return False
    rows = reply_markup.get("inline_keyboard")
    if not isinstance(rows, list):
        return False
    for row in rows:
        if not isinstance(row, list):
            continue
        for btn in row:
            if isinstance(btn, dict) and "style" in btn:
                return True
    return False


def strip_button_styles(reply_markup: Any) -> Any:
    """Returns a deep copy of `reply_markup` without any `style` keys for API fallback."""
    if not isinstance(reply_markup, dict):
        return reply_markup
    copied = copy.deepcopy(reply_markup)
    rows = copied.get("inline_keyboard")
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, list):
                continue
            for btn in row:
                if isinstance(btn, dict):
                    btn.pop("style", None)
    return copied


class TelegramClient:
    """Async httpx client for Telegram Bot API (optionally routed through a Cloudflare Worker relay)."""

    def __init__(
        self,
        token: Optional[str] = None,
        api_base_url: Optional[str] = None,
        relay_secret: Optional[str] = None,
        timeout: float = 20.0,
    ) -> None:
        self.token = (token if token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
        raw_base = (
            api_base_url
            if api_base_url is not None
            else os.environ.get("TELEGRAM_API_BASE_URL", DEFAULT_TELEGRAM_API_BASE)
        ).strip()
        self.api_base_url = (raw_base or DEFAULT_TELEGRAM_API_BASE).rstrip("/")
        self.relay_secret = (
            relay_secret if relay_secret is not None else os.environ.get("TELEGRAM_RELAY_SECRET", "")
        ).strip()
        self.timeout = float(timeout)

    def is_configured(self) -> bool:
        return bool(self.token)

    def _build_url(self, method: str) -> str:
        return f"{self.api_base_url}/bot{self.token}/{method}"

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.relay_secret:
            headers["X-Relay-Secret"] = self.relay_secret
        return headers

    async def _post_json(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.is_configured():
            return {"ok": False, "description": "TELEGRAM_BOT_TOKEN is not configured"}
        url = self._build_url(method)
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, json=payload, headers=self._headers())
                data = resp.json() if resp.content else {"ok": resp.is_success}
                if (
                    isinstance(data, dict)
                    and not data.get("ok")
                    and _has_button_styles(payload.get("reply_markup"))
                ):
                    retry_payload = dict(payload)
                    retry_payload["reply_markup"] = strip_button_styles(payload["reply_markup"])
                    resp2 = await client.post(url, json=retry_payload, headers=self._headers())
                    data = resp2.json() if resp2.content else {"ok": resp2.is_success}
                return data if isinstance(data, dict) else {"ok": False, "description": "invalid response"}
        except Exception as exc:
            logger.warning("Telegram API %s failed: %s", method, exc)
            return {"ok": False, "description": str(exc)}

    async def send_message(
        self,
        chat_id: int,
        text: str,
        reply_markup: Optional[dict[str, Any]] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
        reply_to_message_id: Optional[int] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": int(chat_id),
            "text": str(text),
            "parse_mode": parse_mode,
            "disable_web_page_preview": bool(disable_web_page_preview),
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if reply_to_message_id is not None:
            payload["reply_to_message_id"] = int(reply_to_message_id)
        return await self._post_json("sendMessage", payload)

    async def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: Optional[dict[str, Any]] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": int(chat_id),
            "message_id": int(message_id),
            "text": str(text),
            "parse_mode": parse_mode,
            "disable_web_page_preview": bool(disable_web_page_preview),
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return await self._post_json("editMessageText", payload)

    async def answer_callback_query(
        self,
        callback_query_id: str,
        text: str = "",
        show_alert: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "callback_query_id": str(callback_query_id),
            "show_alert": bool(show_alert),
        }
        if text:
            payload["text"] = str(text)[:200]
        return await self._post_json("answerCallbackQuery", payload)

    async def send_document(
        self,
        chat_id: int,
        filename: str,
        file_bytes: bytes,
        caption: str = "",
        reply_markup: Optional[dict[str, Any]] = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        if not self.is_configured():
            return {"ok": False, "description": "TELEGRAM_BOT_TOKEN is not configured"}
        import json

        url = self._build_url("sendDocument")
        data: dict[str, str] = {"chat_id": str(int(chat_id))}
        if caption:
            data["caption"] = str(caption)
            data["parse_mode"] = parse_mode
        if reply_markup is not None:
            data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        files = {"document": (filename, file_bytes, "application/octet-stream")}
        try:
            async with httpx.AsyncClient(timeout=max(self.timeout, 60.0)) as client:
                resp = await client.post(url, data=data, files=files, headers=self._headers())
                res = resp.json() if resp.content else {"ok": resp.is_success}
                if (
                    isinstance(res, dict)
                    and not res.get("ok")
                    and _has_button_styles(reply_markup)
                ):
                    data["reply_markup"] = json.dumps(strip_button_styles(reply_markup), ensure_ascii=False)
                    files2 = {"document": (filename, file_bytes, "application/octet-stream")}
                    resp2 = await client.post(url, data=data, files=files2, headers=self._headers())
                    res = resp2.json() if resp2.content else {"ok": resp2.is_success}
                return res if isinstance(res, dict) else {"ok": False, "description": "invalid response"}
        except Exception as exc:
            logger.warning("Telegram sendDocument failed: %s", exc)
            return {"ok": False, "description": str(exc)}

    async def send_photo(
        self,
        chat_id: int,
        photo: str | bytes,
        caption: str = "",
        reply_markup: Optional[dict[str, Any]] = None,
        parse_mode: str = "HTML",
        filename: str = "photo.jpg",
    ) -> dict[str, Any]:
        if isinstance(photo, str):
            payload: dict[str, Any] = {
                "chat_id": int(chat_id),
                "photo": photo,
                "parse_mode": parse_mode,
            }
            if caption:
                payload["caption"] = str(caption)
            if reply_markup is not None:
                payload["reply_markup"] = reply_markup
            return await self._post_json("sendPhoto", payload)

        if not self.is_configured():
            return {"ok": False, "description": "TELEGRAM_BOT_TOKEN is not configured"}
        import json

        url = self._build_url("sendPhoto")
        data: dict[str, str] = {"chat_id": str(int(chat_id))}
        if caption:
            data["caption"] = str(caption)
            data["parse_mode"] = parse_mode
        if reply_markup is not None:
            data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                files = {"photo": (filename, photo, "image/jpeg")}
                resp = await client.post(url, data=data, files=files, headers=self._headers())
                res = resp.json() if resp.content else {"ok": resp.is_success}
                return res if isinstance(res, dict) else {"ok": False, "description": "invalid response"}
        except Exception as exc:
            logger.warning("Telegram sendPhoto failed: %s", exc)
            return {"ok": False, "description": str(exc)}

    async def copy_message(
        self,
        chat_id: int,
        from_chat_id: int,
        message_id: int,
        caption: Optional[str] = None,
        reply_markup: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": int(chat_id),
            "from_chat_id": int(from_chat_id),
            "message_id": int(message_id),
        }
        if caption is not None:
            payload["caption"] = str(caption)
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return await self._post_json("copyMessage", payload)

    async def set_webhook(
        self,
        url: str,
        secret_token: str = "",
        allowed_updates: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "url": str(url),
            "allowed_updates": allowed_updates or ["message", "callback_query"],
        }
        if secret_token:
            payload["secret_token"] = str(secret_token)
        return await self._post_json("setWebhook", payload)

    async def set_my_commands(
        self,
        commands: list[dict[str, str]],
        scope: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"commands": commands}
        if scope is not None:
            payload["scope"] = scope
        return await self._post_json("setMyCommands", payload)
