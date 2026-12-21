"""Zibal REST API v1 payment gateway client (supports Sandbox, Production & Inquiry)."""

import logging
from typing import Any, Protocol

import httpx

logger = logging.getLogger("nemov_license_server.zibal")

_ZIBAL_RESULT_MESSAGES: dict[int, str] = {
    102: "کد پذیرنده (merchant) یافت نشد.",
    103: "کد پذیرنده غیرفعال است.",
    104: "کد پذیرنده نامعتبر است.",
    105: "مبلغ باید بزرگ‌تر از ۱,۰۰۰ ریال باشد.",
    106: "آدرس بازگشت (callbackUrl) نامعتبر است.",
    113: "مبلغ تراکنش از سقف مجاز بیشتر است.",
    201: "این تراکنش قبلاً تایید شده است.",
    202: "سفارش پرداخت نشده یا ناموفق بوده است.",
    203: "شناسه پیگیری (trackId) نامعتبر است.",
}


def _parse_track_id(authority: str) -> Any:
    raw = str(authority or "").strip()
    return int(raw) if raw.isdigit() else raw


def _extract_zibal_error(payload: Any, fallback: str) -> str:
    if not isinstance(payload, dict):
        return fallback
    code = payload.get("result")
    if isinstance(code, int) and code in _ZIBAL_RESULT_MESSAGES:
        return _ZIBAL_RESULT_MESSAGES[code]
    msg = payload.get("message")
    if msg:
        return str(msg)
    return fallback


class PaymentGateway(Protocol):
    """Protocol for payment gateway request & verification operations."""

    def request_payment(
        self,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str = "",
        email: str = "",
    ) -> tuple[bool, str, str, str]:
        """Initiates payment and returns `(ok, track_id, payment_url, error_message)`."""

    def verify_payment(
        self,
        authority: str,
        amount_rial: int,
    ) -> dict[str, Any]:
        """Verifies a completed transaction and returns `{ok, ref_id, code, message}`."""


class ZibalClient:
    """Official Zibal REST API v1 client with sandbox mode and transaction inquiry."""

    gateway_name = "zibal"
    BASE_URL = "https://gateway.zibal.ir"

    def __init__(
        self,
        merchant_id: str = "zibal",
        sandbox: bool = True,
        timeout: float = 15.0,
    ):
        cleaned = (merchant_id or "").strip()
        self.sandbox = bool(sandbox)
        self.merchant_id = "zibal" if (self.sandbox or not cleaned) else cleaned
        self.timeout = timeout

    def build_payment_url(self, track_id: str) -> str:
        """Returns the Zibal gateway start redirect URL for a granted trackId."""
        return f"{self.BASE_URL}/start/{track_id}"

    def request_payment(
        self,
        amount_rial: int,
        callback_url: str,
        description: str,
        mobile: str = "",
        email: str = "",
    ) -> tuple[bool, str, str, str]:
        """Creates a Zibal trackId (`amount_rial` strictly in Rials)."""
        body: dict[str, Any] = {
            "merchant": self.merchant_id,
            "amount": int(amount_rial),
            "callbackUrl": callback_url,
            "description": description,
        }
        if mobile:
            body["mobile"] = mobile

        url = f"{self.BASE_URL}/v1/request"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                res = client.post(
                    url,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    json=body,
                )
            payload = res.json() if res.content else {}
            if res.status_code == 200 and payload.get("result") == 100 and payload.get("trackId"):
                track_id = str(payload["trackId"])
                return True, track_id, self.build_payment_url(track_id), ""
            err_msg = _extract_zibal_error(payload, f"خطای درگاه زیبال (HTTP {res.status_code})")
            return False, "", "", err_msg
        except Exception as exc:
            logger.warning("Zibal request_payment error: %s", exc)
            return False, "", "", f"خطا در اتصال به درگاه زیبال: {exc}"

    def verify_payment(self, authority: str, amount_rial: int) -> dict[str, Any]:
        """Verifies a Zibal trackId (`result` 100 or 201 indicates verified)."""
        url = f"{self.BASE_URL}/v1/verify"
        body = {
            "merchant": self.merchant_id,
            "trackId": _parse_track_id(authority),
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                res = client.post(
                    url,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    json=body,
                )
            payload = res.json() if res.content else {}
            result = payload.get("result")
            if res.status_code == 200 and result in (100, 201):
                paid_amount = payload.get("amount")
                if paid_amount is not None and int(paid_amount) != int(amount_rial):
                    return {
                        "ok": False,
                        "code": result,
                        "ref_id": "",
                        "message": "مبلغ تاییدشده درگاه با مبلغ فاکتور تطابق ندارد.",
                    }
                return {
                    "ok": True,
                    "code": result,
                    "ref_id": str(payload.get("refNumber") or ""),
                    "card_pan": str(payload.get("cardNumber") or ""),
                    "message": "تراکنش با موفقیت تایید شد.",
                }
            return {
                "ok": False,
                "code": result,
                "ref_id": "",
                "message": _extract_zibal_error(payload, "تراکنش نزد زیبال تایید نشد."),
            }
        except Exception as exc:
            logger.warning("Zibal verify_payment error: %s", exc)
            return {
                "ok": False,
                "code": None,
                "ref_id": "",
                "message": f"خطا در تایید تراکنش نزد زیبال: {exc}",
            }

    def inquiry_payment(self, authority: str) -> dict[str, Any]:
        """Queries live transaction status at Zibal (`status`: 1=verified, 2=paid unverified)."""
        url = f"{self.BASE_URL}/v1/inquiry"
        body = {
            "merchant": self.merchant_id,
            "trackId": _parse_track_id(authority),
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                res = client.post(
                    url,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    json=body,
                )
            payload = res.json() if res.content else {}
            result = payload.get("result")
            tx_status = payload.get("status")
            ok = res.status_code == 200 and result == 100
            return {
                "ok": ok,
                "result": result,
                "status": tx_status,
                "paid": tx_status in (1, 2),
                "verified": tx_status == 1,
                "ref_id": str(payload.get("refNumber") or ""),
                "amount": payload.get("amount"),
                "card_pan": str(payload.get("cardNumber") or ""),
                "message": "استعلام موفق" if ok else _extract_zibal_error(payload, "خطا در استعلام وضعیت تراکنش."),
            }
        except Exception as exc:
            logger.warning("Zibal inquiry_payment error: %s", exc)
            return {
                "ok": False,
                "result": None,
                "status": None,
                "paid": False,
                "verified": False,
                "ref_id": "",
                "amount": None,
                "card_pan": "",
                "message": f"خطا در استعلام تراکنش نزد زیبال: {exc}",
            }
