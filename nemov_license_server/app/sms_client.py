"""SMS.ir Fast-Send OTP gateway client with automatic dev/test mock fallback."""

import logging
from typing import Protocol

import httpx

logger = logging.getLogger("nemov_license_server.sms")


class SmsSender(Protocol):
    """Protocol implemented by OTP SMS providers or test doubles."""

    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        """Delivers a verification code to `phone` and returns `(success, detail)`."""


class SmsIrClient:
    """Sends 5-digit OTP codes using SMS.ir Fast-Send template API (falls back cleanly if unconfigured)."""

    VERIFY_URL = "https://api.sms.ir/v1/send/verify"

    def __init__(self, api_key: str, template_id: int = 585804):
        self.api_key = (api_key or "").strip()
        self.template_id = int(template_id)

    def send_otp(self, phone: str, code: str) -> tuple[bool, str]:
        """Dispatches OTP via SMS.ir template `585804` or returns mock success in local dev."""
        if not self.api_key:
            logger.info("SMS_API_KEY unset; mock-sending OTP to %s", phone)
            return True, "mock_sent"

        payload = {
            "mobile": phone,
            "templateId": self.template_id,
            "parameters": [
                {"name": "OTP", "value": code},
                {"name": "CODE", "value": code},
                {"name": "Code", "value": code},
                {"name": "Otp", "value": code},
            ],
        }
        try:
            with httpx.Client(timeout=12.0) as client:
                res = client.post(
                    self.VERIFY_URL,
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                        "X-API-KEY": self.api_key,
                    },
                    json=payload,
                )
            data = res.json() if res.content else {}
            if res.status_code == 200 and data.get("status") in (1, 200):
                return True, "sent"
            return False, str(data.get("message") or f"SMS HTTP {res.status_code}")
        except Exception as exc:
            logger.warning("Failed sending OTP SMS to %s: %s", phone, exc)
            return False, f"خطا در ارتباط با سرویس پیامک: {exc}"
