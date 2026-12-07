"""Zarinpal v4 payment gateway client (supports both Sandbox and Production)."""

import logging
from typing import Any, Protocol

import httpx

logger = logging.getLogger("nemov_license_server.zarinpal")


class ZarinpalGateway(Protocol):
    """Protocol for Zarinpal payment request & verification operations."""

    def request_payment(
        self,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str = "",
        email: str = "",
    ) -> tuple[bool, str, str, str]:
        """Initiates payment and returns `(ok, authority, payment_url, error_message)`."""

    def verify_payment(
        self,
        authority: str,
        amount_rial: int,
    ) -> dict[str, Any]:
        """Verifies a completed transaction and returns `{ok, ref_id, code, message}`."""


class ZarinpalClient:
    """Official Zarinpal REST API v4 client with seamless sandbox/production switching."""

    SANDBOX_BASE = "https://sandbox.zarinpal.com/pg"
    LIVE_BASE = "https://payment.zarinpal.com/pg"

    def __init__(
        self,
        merchant_id: str,
        sandbox: bool = True,
        timeout: float = 15.0,
    ):
        self.merchant_id = (merchant_id or "").strip() or "00000000-0000-0000-0000-000000000000"
        self.sandbox = bool(sandbox)
        self.timeout = timeout
        self.base_url = self.SANDBOX_BASE if self.sandbox else self.LIVE_BASE

    def build_payment_url(self, authority: str) -> str:
        """Returns the gateway StartPay redirect URL for a granted authority."""
        return f"{self.base_url}/StartPay/{authority}"

    def request_payment(
        self,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str = "",
        email: str = "",
    ) -> tuple[bool, str, str, str]:
        """Creates a Zarinpal payment authority (`amount_rial` strictly in Rials)."""
        metadata: dict[str, str] = {}
        if mobile:
            metadata["mobile"] = mobile
        if email:
            metadata["email"] = email

        body: dict[str, Any] = {
            "merchant_id": self.merchant_id,
            "amount": int(amount_rial),
            "callback_url": callback_url,
            "description": description,
        }
        if metadata:
            body["metadata"] = metadata

        url = f"{self.base_url}/v4/payment/request.json"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                res = client.post(
                    url,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    json=body,
                )
            payload = res.json() if res.content else {}
            data = payload.get("data") or {}
            if res.status_code == 200 and data.get("code") == 100 and data.get("authority"):
                authority = str(data["authority"])
                return True, authority, self.build_payment_url(authority), ""
            err_msg = _extract_zarinpal_error(payload, f"خطای درگاه زرین‌پال (HTTP {res.status_code})")
            return False, "", "", err_msg
        except Exception as exc:
            logger.warning("Zarinpal request_payment error: %s", exc)
            return False, "", "", f"خطا در اتصال به درگاه زرین‌پال: {exc}"

    def verify_payment(self, authority: str, amount_rial: int) -> dict[str, Any]:
        """Verifies a Zarinpal payment authority (`code` 100 or 101 indicates verified)."""
        url = f"{self.base_url}/v4/payment/verify.json"
        body = {
            "merchant_id": self.merchant_id,
            "amount": int(amount_rial),
            "authority": authority,
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                res = client.post(
                    url,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    json=body,
                )
            payload = res.json() if res.content else {}
            data = payload.get("data") or {}
            code = data.get("code")
            if res.status_code == 200 and code in (100, 101):
                return {
                    "ok": True,
                    "code": code,
                    "ref_id": str(data.get("ref_id") or ""),
                    "card_pan": str(data.get("card_pan") or ""),
                    "message": "تراکنش با موفقیت تایید شد.",
                }
            return {
                "ok": False,
                "code": code,
                "ref_id": "",
                "message": _extract_zarinpal_error(payload, "تراکنش تایید نشد."),
            }
        except Exception as exc:
            logger.warning("Zarinpal verify_payment error: %s", exc)
            return {
                "ok": False,
                "code": None,
                "ref_id": "",
                "message": f"خطا در تایید تراکنش نزد زرین‌پال: {exc}",
            }


def _extract_zarinpal_error(payload: Any, fallback: str) -> str:
    if not isinstance(payload, dict):
        return fallback
    errors = payload.get("errors")
    if isinstance(errors, dict) and errors.get("message"):
        return str(errors["message"])
    if isinstance(errors, list) and errors:
        first = errors[0]
        if isinstance(first, dict) and first.get("message"):
            return str(first["message"])
    data = payload.get("data")
    if isinstance(data, dict) and data.get("message"):
        return str(data["message"])
    return fallback
