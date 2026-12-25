import json
import logging
import time
import secrets
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any

import config
from nemov.auth.authentication import CurrentUser
from nemov.utils.jalali_date import get_today_shamsi

logger = logging.getLogger(__name__)

# Standard Default SMS Templates aligned with approved SMS.ir templates
DEFAULT_SMS_TEMPLATES = {
    "birthday": {
        "id": "birthday",
        "title": "🎂 تبریک تولد ورزشکار",
        "template_id": 875172,
        "pattern": "ورزشکار گرامی #NAME#، زادروزتان خجسته باد! با آرزوی تندرستی، باشگاه ورزشی #GYM#",
        "variables": ["NAME", "GYM"],
        "description": "ارسال خودکار در روز تولد ورزشکار جهت ارتقای وفاداری و انگیزه"
    },
    "tuition": {
        "id": "tuition",
        "title": "🚨 یادآوری سررسید دوره عضویت",
        "template_id": 183344,
        "pattern": "ورزشکار گرامی #NAME#، اعتبار دوره عضویت شما در تاریخ #DATE# به پایان می‌رسد. جهت تمدید دوره، به مدیریت باشگاه مراجعه فرمایید. باشگاه #GYM#",
        "variables": ["NAME", "DATE", "GYM"],
        "description": "یادآوری خودکار چند روز قبل یا در روز سررسید شهریه"
    },
    "welcome": {
        "id": "welcome",
        "title": "🤝 خوش‌آمدگویی و تایید ثبت‌نام",
        "template_id": 676700,
        "pattern": "ورزشکار گرامی #NAME#، ثبت‌نام شما در باشگاه #GYM# با موفقیت انجام شد. از همراهی شما سپاسگزاریم",
        "variables": ["NAME", "GYM"],
        "description": "ارسال خودکار بلافاصله پس از ثبت عضویت جدید در باشگاه"
    },
    "holiday": {
        "id": "holiday",
        "title": "🏖️ اعلام تعطیلی باشگاه",
        "template_id": 146877,
        "pattern": "ورزشکار محترم باشگاه #GYM#، به اطلاع می‌رساند باشگاه در تاریخ #DATE# به علت #REASON# تعطیل می‌باشد.",
        "variables": ["GYM", "DATE", "REASON"],
        "description": "اطلاع‌رسانی فوری تعطیلی باشگاه در مناسبت‌های خاص یا شرایط اضطراری"
    },
    "hours": {
        "id": "hours",
        "title": "⏰ تغییر ساعت و سانس‌های باشگاه",
        "template_id": 385003,
        "pattern": "ورزشکار محترم، زمان‌بندی جدید سانس‌های باشگاه ورزشی #GYM#:\nروزها: #DAYS#\nبانوان: #WOMEN#\nآقایان: #MEN#\nتوضیحات: #NOTE#",
        "variables": ["GYM", "DAYS", "WOMEN", "MEN", "NOTE"],
        "description": "اطلاع‌رسانی تغییر زمان‌بندی سانس‌های ورزشی بانوان و آقایان"
    },
    "otp": {
        "id": "otp",
        "title": "🔐 رمز یکبار مصرف",
        "template_id": 585804,
        "pattern": "کد یکبار مصرف: #CODE#",
        "variables": ["OTP", "CODE"],
        "description": "ارسال کد امنیتی یک‌بارمصرف جهت احراز هویت و ورود توسعه‌دهنده و مدیریت"
    }
}


class SmsService:
    """
    Client-side service communicating with Runflare SMS API Gateway.
    Zero SMS.ir API key is stored locally; all credit verification and delivery
    is proxied and centrally deducted via the Runflare cloud server.
    """

    # In-memory OTP cache for SMS: {phone: {"code": "12345", "expires_at": timestamp, "attempts": 0}}
    _otp_cache: Dict[str, Dict[str, Any]] = {}

    SMS_MIN_RECHARGE_COUNT = 50
    SMS_MAX_RECHARGE_COUNT = 1000
    SMS_UNIT_PRICE_TOMAN = 300
    WALLET_MIN_TOPUP_TOMAN = 10_000
    WALLET_MAX_TOPUP_TOMAN = 1_000_000

    @classmethod
    def _get_base_url(cls) -> str:
        return config.DEFAULT_CLOUD_BACKUP_URL.rstrip("/")

    @classmethod
    def _get_api_key(cls) -> str:
        return config.CLOUD_BACKUP_SECRET_KEY

    @classmethod
    def get_trainer_info(cls) -> Tuple[str, str]:
        """
        Returns (phone, full_name) guaranteed to belong to the exact same user.
        If current user has a phone, uses current user.
        Otherwise falls back to the active trainer in the database.
        """
        trainer = CurrentUser.get()
        if trainer and getattr(trainer, "phone", None):
            return str(trainer.phone).replace(" ", ""), str(trainer.full_name or "مربی")

        try:
            from nemov.database.connection import SessionLocal
            from nemov.models.database_models import User
            with SessionLocal() as session:
                # Prefer trainer role over admin when admin has no phone
                u = session.query(User).filter(User.phone.isnot(None), User.phone != "", User.role != "admin").first()
                if not u:
                    u = session.query(User).filter(User.phone.isnot(None), User.phone != "").first()
                if u:
                    return str(u.phone).replace(" ", ""), str(u.full_name or "مربی")
        except Exception:
            pass
        return "", (str(trainer.full_name) if trainer and getattr(trainer, "full_name", None) else "مربی")

    @classmethod
    def get_trainer_phone(cls) -> str:
        phone, _ = cls.get_trainer_info()
        return phone

    @classmethod
    def get_trainer_name(cls) -> str:
        _, name = cls.get_trainer_info()
        return name

    @classmethod
    def get_gym_name(cls) -> str:
        """
        Returns the coach's configured club name from BrandingService for SMS templates,
        stripping a redundant leading 'باشگاه ورزشی ' or 'باشگاه ' prefix when non-empty
        text remains so templates like 'باشگاه #GYM#' never duplicate 'باشگاه باشگاه'.
        Falls back to config.APP_NAME when unset or equal to the default app branding name.
        """
        import re

        try:
            from nemov.services.branding_service import BrandingService, DEFAULT_CLUB_NAME

            info = BrandingService.get_club_info() or {}
            raw = re.sub(r"\s+", " ", str(info.get("club_name") or "")).strip()
            if not raw or raw in (DEFAULT_CLUB_NAME, "باشگاه", "باشگاه ورزشی"):
                return config.APP_NAME

            for prefix in ("باشگاه ورزشی ", "باشگاه "):
                if raw.startswith(prefix):
                    stripped = raw[len(prefix):].strip()
                    if stripped:
                        return stripped
                    return config.APP_NAME
            return raw
        except Exception:
            return config.APP_NAME

    @classmethod
    def get_balance(cls, trainer_phone: str = None) -> Dict[str, Any]:
        """
        Fetches the current SMS balance and wallet status for the trainer.
        Returns: { success, phone, trainer_name, remaining, total_credited, total_used, status, last_recharge_shamsi }
        """
        phone = (trainer_phone or cls.get_trainer_phone()).replace(" ", "")
        if not phone:
            return {"success": False, "remaining": 0, "detail": "شماره موبایل مربی یافت نشد."}

        trainer_name = cls.get_trainer_name()
        gym_name = cls.get_gym_name()
        query = urllib.parse.urlencode({
            "phone": phone,
            "trainer_name": trainer_name,
            "gym_name": gym_name
        })
        url = f"{cls._get_base_url()}/api/sms/balance?{query}"
        try:
            req = urllib.request.Request(url, method="GET")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")

            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                return {"success": False, "remaining": 0, "detail": err_data.get("detail", str(e))}
            except Exception:
                return {"success": False, "remaining": 0, "detail": f"خطای سرور: {e.code}"}
        except Exception as e:
            logger.warning(f"Error fetching SMS balance: {e}")
            return {"success": False, "remaining": 0, "detail": f"خطا در اتصال به سرور: {str(e)}"}

    @classmethod
    def create_recharge_order(cls, sms_count: int, trainer_phone: str = None) -> Dict[str, Any]:
        """
        Creates a Zibal-backed SMS package recharge order on the Runflare cloud server.
        Returns: { success, order_id, track_id, payment_url, sms_count, unit_price_toman, amount_toman, amount_rial }
        or { success: False, detail: ... }
        """
        if isinstance(sms_count, bool) or not isinstance(sms_count, int):
            return {"success": False, "detail": "تعداد پیامک باید یک عدد صحیح باشد."}
        if sms_count < cls.SMS_MIN_RECHARGE_COUNT or sms_count > cls.SMS_MAX_RECHARGE_COUNT:
            return {
                "success": False,
                "detail": f"تعداد پیامک باید بین {cls.SMS_MIN_RECHARGE_COUNT} تا {cls.SMS_MAX_RECHARGE_COUNT} عدد باشد.",
            }

        phone = cls.normalize_phone_number(trainer_phone or cls.get_trainer_phone())
        if not phone:
            return {"success": False, "detail": "شماره موبایل مربی یافت نشد."}

        payload = {
            "phone": phone,
            "sms_count": sms_count,
            "trainer_name": cls.get_trainer_name(),
            "gym_name": cls.get_gym_name(),
        }
        url = f"{cls._get_base_url()}/api/sms/recharge/create"
        try:
            req_data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(url, data=req_data, method="POST")
            req.add_header("Content-Type", "application/json; charset=utf-8")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")

            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                return {"success": False, "detail": err_data.get("detail", str(e))}
            except Exception:
                return {"success": False, "detail": f"خطای سرور: {e.code}"}
        except Exception as e:
            logger.warning(f"Error creating SMS recharge order: {e}")
            return {"success": False, "detail": f"خطا در اتصال به سرور: {str(e)}"}

    @classmethod
    def check_recharge_status(cls, order_id: str) -> Dict[str, Any]:
        """
        Checks payment & crediting status for an SMS recharge order on the Runflare cloud server.
        Returns: { success, order_id, track_id, status, credited, sms_count, amount_toman, ref_id, new_balance, paid_at_shamsi }
        or { success: False, detail: ... }
        """
        clean_id = str(order_id or "").strip()
        if not clean_id:
            return {"success": False, "detail": "شناسه سفارش نامعتبر است."}

        query = urllib.parse.urlencode({"order_id": clean_id})
        url = f"{cls._get_base_url()}/api/sms/recharge/status?{query}"
        try:
            req = urllib.request.Request(url, method="GET")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")

            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                return {"success": False, "detail": err_data.get("detail", str(e))}
            except Exception:
                return {"success": False, "detail": f"خطای سرور: {e.code}"}
        except Exception as e:
            logger.warning(f"Error checking SMS recharge status: {e}")
            return {"success": False, "detail": f"خطا در اتصال به سرور: {str(e)}"}

    # =========================================================================
    # Coach Wallet APIs
    # =========================================================================

    @classmethod
    def get_wallet_balance(cls, trainer_phone: str = None) -> Dict[str, Any]:
        """
        Fetches the coach's wallet balance from the Runflare cloud server.
        Returns: { success, phone, balance_toman, total_deposited_toman, total_spent_toman }
        """
        phone = cls.normalize_phone_number(trainer_phone or cls.get_trainer_phone())
        if not phone:
            return {"success": False, "balance_toman": 0, "detail": "شماره موبایل مربی یافت نشد."}

        url = f"{cls._get_base_url()}/api/wallet/balance/{urllib.parse.quote(phone)}"
        try:
            req = urllib.request.Request(url, method="GET")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")

            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                return {"success": False, "balance_toman": 0, "detail": err_data.get("detail", str(e))}
            except Exception:
                return {"success": False, "balance_toman": 0, "detail": f"خطای سرور: {e.code}"}
        except Exception as e:
            logger.warning(f"Error fetching wallet balance: {e}")
            return {"success": False, "balance_toman": 0, "detail": f"خطا در اتصال به سرور: {str(e)}"}

    @classmethod
    def get_wallet_transactions(cls, trainer_phone: str = None, limit: int = 50) -> Dict[str, Any]:
        """
        Fetches wallet financial history for the coach from the Runflare cloud server.
        Returns: { success, phone, balance_toman, items }
        """
        phone = cls.normalize_phone_number(trainer_phone or cls.get_trainer_phone())
        if not phone:
            return {"success": False, "balance_toman": 0, "items": [], "detail": "شماره موبایل مربی یافت نشد."}

        safe_limit = max(1, min(200, int(limit or 50)))
        query = urllib.parse.urlencode({"limit": safe_limit})
        url = f"{cls._get_base_url()}/api/wallet/transactions/{urllib.parse.quote(phone)}?{query}"
        try:
            req = urllib.request.Request(url, method="GET")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")

            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                return {"success": False, "balance_toman": 0, "items": [], "detail": err_data.get("detail", str(e))}
            except Exception:
                return {"success": False, "balance_toman": 0, "items": [], "detail": f"خطای سرور: {e.code}"}
        except Exception as e:
            logger.warning(f"Error fetching wallet transactions: {e}")
            return {"success": False, "balance_toman": 0, "items": [], "detail": f"خطا در اتصال به سرور: {str(e)}"}

    @classmethod
    def create_wallet_topup_order(cls, amount_toman: int, trainer_phone: str = None) -> Dict[str, Any]:
        """
        Creates a Zibal-backed wallet top-up order (10,000..1,000,000 Toman, no discount).
        Returns: { success, tx_id, track_id, payment_url, amount_toman }
        """
        if isinstance(amount_toman, bool) or not isinstance(amount_toman, int):
            return {"success": False, "detail": "مبلغ شارژ باید یک عدد صحیح به تومان باشد."}
        if amount_toman < cls.WALLET_MIN_TOPUP_TOMAN or amount_toman > cls.WALLET_MAX_TOPUP_TOMAN:
            return {
                "success": False,
                "detail": "مبلغ شارژ کیف پول باید بین ۱۰,۰۰۰ تا ۱,۰۰۰,۰۰۰ تومان باشد.",
            }

        phone = cls.normalize_phone_number(trainer_phone or cls.get_trainer_phone())
        if not phone:
            return {"success": False, "detail": "شماره موبایل مربی یافت نشد."}

        payload = {
            "phone": phone,
            "trainer_name": cls.get_trainer_name(),
            "amount_toman": amount_toman,
        }
        url = f"{cls._get_base_url()}/api/wallet/topup/create"
        try:
            req_data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(url, data=req_data, method="POST")
            req.add_header("Content-Type", "application/json; charset=utf-8")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")

            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                return {"success": False, "detail": err_data.get("detail") or err_data.get("message") or str(e)}
            except Exception:
                return {"success": False, "detail": f"خطای سرور: {e.code}"}
        except Exception as e:
            logger.warning(f"Error creating wallet topup order: {e}")
            return {"success": False, "detail": f"خطا در اتصال به سرور: {str(e)}"}

    @classmethod
    def check_wallet_topup_status(cls, tx_id: str) -> Dict[str, Any]:
        """
        Checks payment & crediting status for a wallet top-up transaction.
        Returns: { success, tx_id, status, amount_toman, balance_toman, ref_id }
        """
        clean_id = str(tx_id or "").strip()
        if not clean_id:
            return {"success": False, "detail": "شناسه تراکنش نامعتبر است."}

        query = urllib.parse.urlencode({"tx_id": clean_id})
        url = f"{cls._get_base_url()}/api/wallet/topup/status?{query}"
        try:
            req = urllib.request.Request(url, method="GET")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")

            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                return {"success": False, "detail": err_data.get("detail", str(e))}
            except Exception:
                return {"success": False, "detail": f"خطای سرور: {e.code}"}
        except Exception as e:
            logger.warning(f"Error checking wallet topup status: {e}")
            return {"success": False, "detail": f"خطا در اتصال به سرور: {str(e)}"}

    @classmethod
    def pay_sms_recharge_with_wallet(
        cls,
        sms_count: int,
        trainer_phone: str = None,
        discount_code: str = "",
    ) -> Dict[str, Any]:
        """
        Pays for an SMS package instantly using the coach's wallet balance.
        Returns: { success, sms_count, amount_toman, new_sms_balance, new_wallet_balance, tx_id }
        or error dict preserving INSUFFICIENT_WALLET_BALANCE / deficit_toman fields.
        """
        if isinstance(sms_count, bool) or not isinstance(sms_count, int):
            return {"success": False, "detail": "تعداد پیامک باید یک عدد صحیح باشد."}
        if sms_count < cls.SMS_MIN_RECHARGE_COUNT or sms_count > cls.SMS_MAX_RECHARGE_COUNT:
            return {
                "success": False,
                "detail": f"تعداد پیامک باید بین {cls.SMS_MIN_RECHARGE_COUNT} تا {cls.SMS_MAX_RECHARGE_COUNT} عدد باشد.",
            }

        phone = cls.normalize_phone_number(trainer_phone or cls.get_trainer_phone())
        if not phone:
            return {"success": False, "detail": "شماره موبایل مربی یافت نشد."}

        payload = {
            "phone": phone,
            "trainer_name": cls.get_trainer_name(),
            "sms_count": sms_count,
            "discount_code": str(discount_code or "").strip(),
        }
        url = f"{cls._get_base_url()}/api/sms/recharge/pay-wallet"
        try:
            req_data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(url, data=req_data, method="POST")
            req.add_header("Content-Type", "application/json; charset=utf-8")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")

            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                if isinstance(err_data, dict):
                    err_data.setdefault("success", False)
                    if "detail" not in err_data and "message" in err_data:
                        err_data["detail"] = err_data["message"]
                    return err_data
                return {"success": False, "detail": str(e)}
            except Exception:
                return {"success": False, "detail": f"خطای سرور: {e.code}"}
        except Exception as e:
            logger.warning(f"Error paying SMS recharge with wallet: {e}")
            return {"success": False, "detail": f"خطا در اتصال به سرور: {str(e)}"}

    @staticmethod
    def normalize_phone_number(raw_phone: str) -> str:
        """
        Normalizes Iranian mobile numbers to standard 11-digit ASCII format '09XXXXXXXXX'.
        Converts Persian and Arabic digits, strips spaces/dashes/delimiters,
        and standardizes +98 or 0098 prefixes.
        """
        if not raw_phone:
            return ""
        persian_arabic_digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
        clean = str(raw_phone).translate(persian_arabic_digits)
        clean = "".join(ch for ch in clean if ch.isdigit() or ch == "+")
        if clean.startswith("+98"):
            clean = "0" + clean[3:]
        elif clean.startswith("0098"):
            clean = "0" + clean[4:]
        elif clean.startswith("98") and len(clean) == 12:
            clean = "0" + clean[2:]
        elif clean.startswith("9") and len(clean) == 10:
            clean = "0" + clean
        return clean

    @classmethod
    def send_single_sms(
        cls,
        recipient_phone: str,
        template_id: Optional[int] = None,
        parameters: Optional[List[Dict[str, str]]] = None,
        message_text: str = "",
        member_name: str = "",
        message_type: str = "custom",
        trainer_phone: str = None,
        trainer_name: str = None
    ) -> Tuple[bool, str, int]:
        """
        Sends an SMS through the Runflare Cloud API Gateway.
        Returns (success: bool, detail_message: str, remaining_balance: int).
        """
        phone = cls.normalize_phone_number(trainer_phone or cls.get_trainer_phone())
        t_name = trainer_name or cls.get_trainer_name()
        clean_recipient = cls.normalize_phone_number(recipient_phone)

        if not phone:
            return False, "شماره تماس مربی برای احراز هویت ثبت نشده است.", 0
        if not clean_recipient:
            return False, "شماره همراه گیرنده خالی است.", 0

        url = f"{cls._get_base_url()}/api/sms/send"
        payload = {
            "phone": phone,
            "trainer_name": t_name,
            "recipient": clean_recipient,
            "member_name": member_name,
            "type": message_type,
            "template_id": template_id,
            "parameters": parameters or [],
            "message_text": message_text
        }

        try:
            req_data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(url, data=req_data, method="POST")
            req.add_header("Content-Type", "application/json; charset=utf-8")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.1")

            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                rem = data.get("remaining", 0)
                return True, data.get("message", "پیامک با موفقیت ارسال شد."), rem
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                rem = err_data.get("remaining", 0)
                detail = err_data.get("detail", f"خطای سرور: {e.code}")
                return False, detail, rem
            except Exception:
                return False, f"خطای سرور ({e.code})", 0
        except Exception as e:
            logger.error(f"Error sending SMS via gateway: {e}")
            return False, f"خطای ارتباط با سرور ابری: {str(e)}", 0

    @classmethod
    def get_history(cls, trainer_phone: str = None) -> List[Dict[str, Any]]:
        """
        Retrieves the recent SMS delivery history for this trainer from the Runflare cloud server.
        """
        phone = (trainer_phone or cls.get_trainer_phone()).replace(" ", "")
        user = CurrentUser.get()
        is_admin = bool(user and getattr(user, "role", "") == "admin")

        if is_admin and not trainer_phone:
            url = f"{cls._get_base_url()}/api/sms/history"
        elif phone:
            url = f"{cls._get_base_url()}/api/sms/history?phone={urllib.parse.quote(phone)}"
        else:
            return []

        try:
            req = urllib.request.Request(url, method="GET")
            req.add_header("X-API-Key", cls._get_api_key())
            req.add_header("User-Agent", "NemovApp-Client/3.2")
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("logs", [])
        except Exception as e:
            logger.warning(f"Error fetching SMS history: {e}")
            return []

    @classmethod
    def get_templates(cls):
        """Returns the dictionary of default SMS templates."""
        return DEFAULT_SMS_TEMPLATES

    @classmethod
    def render_template(cls, template_key_or_pattern: str, **kwargs) -> str:
        """
        Renders an SMS template or custom string by replacing placeholder tags
        such as #NAME#, #GYM#, #DATE#, #EXPIRY#, #REASON#, #DAYS#, #WOMEN#, #MEN#, #NOTE#.
        """
        if template_key_or_pattern in DEFAULT_SMS_TEMPLATES:
            text = DEFAULT_SMS_TEMPLATES[template_key_or_pattern].get("pattern", "")
        else:
            text = str(template_key_or_pattern)

        gym_val = kwargs.get("gym") or kwargs.get("GYM")
        if not gym_val:
            gym_val = cls.get_gym_name()
        kwargs["gym"] = gym_val

        for k, v in kwargs.items():
            pattern_tag = f"#{k.upper()}#"
            text = text.replace(pattern_tag, str(v))
            if k.lower() == "expiry":
                text = text.replace("#DATE#", str(v))
        return text

    # =========================================================================
    # Auto-Trigger Helpers (Birthday & Tuition Expiry)
    # =========================================================================

    @classmethod
    def check_and_send_automated_birthdays(cls) -> Dict[str, Any]:
        """
        Checks if auto birthday SMS is enabled. If enabled, sends birthday greetings
        for members whose birthday is today and records the send to avoid duplicates.
        """
        from nemov.database.connection import SessionLocal
        from nemov.models.database_models import SystemSetting
        from nemov.services.member_service import MemberService

        session = SessionLocal()
        try:
            flag = session.query(SystemSetting).filter_by(key="sms_auto_birthday_enabled").first()
            if not flag or flag.value != "1":
                return {"executed": False, "sent_count": 0, "reason": "غیرفعال توسط مربی"}

            today_shamsi = get_today_shamsi()
            upcoming = MemberService.get_upcoming_birthday_members(days_ahead=0, include_today=True) or []
            if not upcoming:
                return {"executed": True, "sent_count": 0, "detail": "امروز تولدی وجود ندارد."}

            trainer_phone = cls.get_trainer_phone()
            trainer_name = cls.get_trainer_name()
            gym_name = cls.get_gym_name()

            sent_count = 0
            for item in upcoming:
                member = item[0] if isinstance(item, tuple) else item
                if not member or not member.phone:
                    continue

                check_key = f"sms_sent_bday_{member.id}_{today_shamsi}"
                already_sent = session.query(SystemSetting).filter_by(key=check_key).first()
                if already_sent:
                    continue

                # Prepare parameters for SMS.ir template
                params = [
                    {"name": "NAME", "value": member.full_name},
                    {"name": "GYM", "value": gym_name}
                ]
                ok, msg, rem = cls.send_single_sms(
                    recipient_phone=member.phone,
                    template_id=DEFAULT_SMS_TEMPLATES["birthday"]["template_id"],
                    parameters=params,
                    message_text=f"ورزشکار گرامی {member.full_name}، زادروزتان خجسته باد! با آرزوی تندرستی، باشگاه ورزشی {gym_name}",
                    member_name=member.full_name,
                    message_type="birthday",
                    trainer_phone=trainer_phone,
                    trainer_name=trainer_name
                )
                if ok:
                    sent_count += 1
                    session.add(SystemSetting(key=check_key, value="1"))
                    session.commit()
                else:
                    logger.warning(f"Failed to send birthday SMS to {member.full_name}: {msg}")
                    if rem <= 0:
                        break # Out of balance

            return {"executed": True, "sent_count": sent_count}
        except Exception as e:
            session.rollback()
            return {"executed": False, "error": str(e)}
        finally:
            session.close()

    @classmethod
    def check_and_send_automated_tuitions(cls) -> Dict[str, Any]:
        """
        Checks if auto tuition reminder SMS is enabled. If enabled, sends reminders
        for members whose membership expires today/tomorrow and records the send.
        """
        from nemov.database.connection import SessionLocal
        from nemov.models.database_models import SystemSetting
        from nemov.services.member_service import MemberService

        session = SessionLocal()
        try:
            flag = session.query(SystemSetting).filter_by(key="sms_auto_tuition_enabled").first()
            if not flag or flag.value != "1":
                return {"executed": False, "sent_count": 0, "reason": "غیرفعال توسط مربی"}

            days_ahead_setting = session.query(SystemSetting).filter_by(key="sms_auto_tuition_days").first()
            days_ahead = int(days_ahead_setting.value) if days_ahead_setting and days_ahead_setting.value.isdigit() else 1

            today_shamsi = get_today_shamsi()
            upcoming = MemberService.get_upcoming_expiration_members(days_ahead=days_ahead) or []
            if not upcoming:
                return {"executed": True, "sent_count": 0, "detail": "موردی برای سررسید شهریه نیست."}

            trainer_phone = cls.get_trainer_phone()
            trainer_name = cls.get_trainer_name()
            gym_name = cls.get_gym_name()

            sent_count = 0
            for item in upcoming:
                member = item[0] if isinstance(item, tuple) else item
                if not member or not member.phone:
                    continue

                check_key = f"sms_sent_exp_{member.id}_{member.membership_expire_shamsi}"
                already_sent = session.query(SystemSetting).filter_by(key=check_key).first()
                if already_sent:
                    continue

                params = [
                    {"name": "NAME", "value": member.full_name},
                    {"name": "DATE", "value": member.membership_expire_shamsi or today_shamsi},
                    {"name": "GYM", "value": gym_name}
                ]
                ok, msg, rem = cls.send_single_sms(
                    recipient_phone=member.phone,
                    template_id=DEFAULT_SMS_TEMPLATES["tuition"]["template_id"],
                    parameters=params,
                    message_text=f"ورزشکار گرامی {member.full_name}، اعتبار دوره عضویت شما در تاریخ {member.membership_expire_shamsi} به پایان می‌رسد. جهت تمدید دوره، به مدیریت باشگاه مراجعه فرمایید. باشگاه {gym_name}",
                    member_name=member.full_name,
                    message_type="tuition",
                    trainer_phone=trainer_phone,
                    trainer_name=trainer_name
                )
                if ok:
                    sent_count += 1
                    session.add(SystemSetting(key=check_key, value="1"))
                    session.commit()
                else:
                    logger.warning(f"Failed to send tuition SMS to {member.full_name}: {msg}")
                    if rem <= 0:
                        break # Out of balance

            return {"executed": True, "sent_count": sent_count}
        except Exception as e:
            session.rollback()
            return {"executed": False, "error": str(e)}
        finally:
            session.close()

    @classmethod
    def send_welcome_sms_if_enabled(cls, member_name: str, member_phone: str) -> Tuple[bool, str]:
        """
        Sends an automated welcome SMS to a newly registered member if enabled in settings.
        """
        from nemov.database.connection import SessionLocal
        from nemov.models.database_models import SystemSetting

        clean_phone = (member_phone or "").replace(" ", "").replace("-", "")
        if not clean_phone or clean_phone == "-":
            return False, "شماره موبایل ثبت نشده است."

        session = SessionLocal()
        try:
            flag = session.query(SystemSetting).filter_by(key="sms_auto_welcome_enabled").first()
            if not flag or flag.value != "1":
                return False, "ارسال خودکار خوش‌آمدگویی غیرفعال است."

            trainer_phone = cls.get_trainer_phone()
            trainer_name = cls.get_trainer_name()
            gym_name = cls.get_gym_name()

            params = [
                {"name": "NAME", "value": member_name},
                {"name": "GYM", "value": gym_name}
            ]
            ok, msg, rem = cls.send_single_sms(
                recipient_phone=clean_phone,
                template_id=DEFAULT_SMS_TEMPLATES["welcome"]["template_id"],
                parameters=params,
                message_text=f"ورزشکار گرامی {member_name}، ثبت‌نام شما در باشگاه {gym_name} با موفقیت انجام شد. از همراهی شما سپاسگزاریم",
                member_name=member_name,
                message_type="welcome",
                trainer_phone=trainer_phone,
                trainer_name=trainer_name
            )
            return ok, msg
        except Exception as e:
            logger.warning(f"Error sending auto welcome SMS to {member_name}: {e}")
            return False, str(e)
        finally:
            session.close()

    # =========================================================================
    # Developer & Master OTP Service (SMS.ir Template 585804)
    # =========================================================================

    @classmethod
    def generate_and_store_otp(cls, phone: str, expiry_minutes: int = 5) -> str:
        """
        Generates a cryptographically secure 5-digit OTP code and stores it with an expiry timestamp.
        """
        clean_phone = cls.normalize_phone_number(phone)
        otp = str(secrets.randbelow(90000) + 10000)
        cls._otp_cache[clean_phone] = {
            "code": otp,
            "expires_at": time.time() + (expiry_minutes * 60),
            "attempts": 0
        }
        return otp

    @classmethod
    def verify_otp(cls, phone: str, entered_code: str) -> Tuple[bool, str]:
        """
        Verifies the entered OTP code against the cached SMS OTP record.
        """
        clean_phone = cls.normalize_phone_number(phone)
        record = cls._otp_cache.get(clean_phone)

        if not record:
            return False, "هیچ کد تاییدی برای این شماره تماس صادر نشده است یا منقضی گردیده است."

        # Check expiry
        if time.time() > record["expires_at"]:
            del cls._otp_cache[clean_phone]
            return False, "کد تایید منقضی شده است. لطفاً مجدداً درخواست ارسال کد پیامکی دهید."

        # Check max attempts (rate limiting against brute force)
        record["attempts"] += 1
        if record["attempts"] > 5:
            del cls._otp_cache[clean_phone]
            return False, "تعداد تلاش‌های ناموفق بیش از حد مجاز بود. لطفاً کد جدیدی دریافت کنید."

        # Normalize digits for Persian/Arabic input
        norm_entered = "".join(
            str("۰۱۲۳۴۵۶۷۸۹".index(ch)) if ch in "۰۱۲۳۴۵۶۷۸۹"
            else str("٠١٢٣٤٥٦٧٨٩".index(ch)) if ch in "٠١٢٣٤٥٦٧٨٩"
            else ch for ch in str(entered_code).strip()
        )

        if norm_entered == record["code"]:
            del cls._otp_cache[clean_phone]
            return True, "کد تایید پیامکی با موفقیت تایید شد."

        remaining = 5 - record["attempts"]
        return False, f"کد وارد شده صحیح نمی‌باشد. (تعداد شانس باقی‌مانده: {remaining})"

    @classmethod
    def send_otp_sms(
        cls,
        recipient_phone: str,
        recipient_name: str = "مربی",
        otp_code: Optional[str] = None,
        billing_phone: Optional[str] = None,
        billing_name: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """
        Sends a 5-digit verification OTP code via SMS.ir Fast-Send (template 585804)
        to the target mobile number, reusing the exact login OTP template and parameters.
        """
        clean_recipient = cls.normalize_phone_number(recipient_phone)
        if not clean_recipient or not clean_recipient.startswith("09") or len(clean_recipient) != 11:
            return False, "شماره موبایل مربی معتبر نیست."

        from nemov.utils.rate_limiter import get_remaining_cooldown, set_cooldown
        rem_cooldown = get_remaining_cooldown(f"otp:{clean_recipient}")
        if rem_cooldown > 0:
            return False, f"لطفاً {rem_cooldown} ثانیه دیگر برای ارسال مجدد کد صبر کنید."

        if not otp_code:
            otp_code = cls.generate_and_store_otp(clean_recipient, expiry_minutes=5)

        try:
            from nemov.utils.logger import log_info
            log_info(f"SMS OTP generated for {clean_recipient}: {otp_code}")
        except Exception:
            pass

        # Send OTP, CODE, Code, and Otp parameters to guarantee template parameter matching in SMS.ir
        parameters = [
            {"name": "OTP", "value": otp_code},
            {"name": "CODE", "value": otp_code},
            {"name": "Code", "value": otp_code},
            {"name": "Otp", "value": otp_code},
        ]

        master_phone = "09336427711"
        try:
            from nemov.auth.authentication import get_developer_info
            dev_phone = cls.normalize_phone_number(get_developer_info().get("phone", ""))
            if dev_phone:
                master_phone = dev_phone
        except Exception:
            pass

        primary_billing = cls.normalize_phone_number(billing_phone) if billing_phone else master_phone
        if not primary_billing:
            primary_billing = clean_recipient

        primary_name = billing_name or ("ابوالفضل صمدی" if primary_billing == master_phone else (recipient_name or "مربی"))
        target_name = recipient_name or "مربی"

        ok, msg, _ = cls.send_single_sms(
            recipient_phone=clean_recipient,
            template_id=DEFAULT_SMS_TEMPLATES["otp"]["template_id"],
            parameters=parameters,
            message_text=f"کد یکبار مصرف: {otp_code}",
            member_name=target_name,
            message_type="otp",
            trainer_phone=primary_billing,
            trainer_name=primary_name,
        )

        # If default master account lacks balance and caller did not pin billing_phone, try trainer's own SMS account
        if (
            not ok
            and not billing_phone
            and primary_billing != clean_recipient
            and any(kw in str(msg) for kw in ("پایان رسیده", "اعتبار", "شارژ"))
        ):
            ok, msg, _ = cls.send_single_sms(
                recipient_phone=clean_recipient,
                template_id=DEFAULT_SMS_TEMPLATES["otp"]["template_id"],
                parameters=parameters,
                message_text=f"کد یکبار مصرف: {otp_code}",
                member_name=target_name,
                message_type="otp",
                trainer_phone=clean_recipient,
                trainer_name=target_name,
            )

        if ok:
            set_cooldown(f"otp:{clean_recipient}", 60)
            return True, f"کد ۵ رقمی امنیتی با موفقیت به شماره {clean_recipient} پیامک شد."
        return False, msg

    @classmethod
    def send_developer_activation_otp_sms(
        cls,
        to_phone: str = "09336427711",
        otp_code: str = None
    ) -> Tuple[bool, str]:
        """
        Sends an ultra-fast verification OTP code via SMS.ir Fast-Send (template 585804)
        specifically for developer/admin activation and login authentication.
        """
        clean_phone = cls.normalize_phone_number(to_phone)
        if not clean_phone:
            return False, "شماره تماس مربی/توسعه‌دهنده نامعتبر است."

        return cls.send_otp_sms(
            recipient_phone=clean_phone,
            recipient_name="ابوالفضل صمدی",
            otp_code=otp_code,
            billing_phone=clean_phone,
            billing_name="ابوالفضل صمدی",
        )
