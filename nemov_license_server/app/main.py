"""FastAPI application factory and Phase 1 client licensing API endpoints."""

import hmac
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import admin_auth, admin_renderer, admin_service, service, web_renderer
from .config import Settings, load_settings, normalize_admin_path
from .crypto import Ed25519KeyManager, verify_session_token
from .database import build_engine, create_session_factory, init_db, seed_default_plans, startup_lock
from .models import Account
from .sms_client import SmsIrClient, SmsSender
from .zarinpal import ZarinpalClient, ZarinpalGateway
from .zibal import ZibalClient


class RequestOtpBody(BaseModel):
    phone: str = Field(..., max_length=32)
    purpose: str = Field(default="login", max_length=32)


class VerifyOtpBody(BaseModel):
    phone: str = Field(..., max_length=32)
    code: str = Field(..., max_length=12)
    full_name: Optional[str] = Field(default=None, max_length=120)
    email: Optional[str] = Field(default=None, max_length=160)
    password: Optional[str] = Field(default=None, max_length=128)
    hwid: Optional[str] = Field(default=None, max_length=256)


class PasswordLoginBody(BaseModel):
    phone: str = Field(..., max_length=32)
    password: str = Field(..., max_length=128)
    hwid: Optional[str] = Field(default=None, max_length=256)


class ActivateDeviceBody(BaseModel):
    hwid: str = Field(..., max_length=256)
    device_name: str = Field(default="دستگاه دسکتاپ", max_length=120)
    os_info: str = Field(default="", max_length=120)
    app_version: str = Field(default="", max_length=32)


class HeartbeatBody(BaseModel):
    hwid: str = Field(..., max_length=256)
    app_version: str = Field(default="", max_length=32)


class CheckoutBody(BaseModel):
    plan_code: str = Field(..., max_length=32)
    period_code: str = Field(..., max_length=32)


class UpdatePlanPriceBody(BaseModel):
    plan_code: str = Field(..., max_length=32)
    period_code: str = Field(..., max_length=32)
    price_toman: int
    discount_percent: Optional[int] = None
    badge_text: Optional[str] = None
    max_devices: Optional[int] = None


class GrantSubscriptionBody(BaseModel):
    phone: str = Field(..., max_length=32)
    full_name: str = Field(default="", max_length=120)
    plan_code: str = Field(..., max_length=32)
    duration_days: int = 30
    mode: str = Field(default="replace", max_length=16)
    amount_toman: int = 0
    note: str = Field(default="", max_length=256)


class RevokeSubscriptionBody(BaseModel):
    account_id: int
    reason: str = Field(default="", max_length=256)


class BlockAccountBody(BaseModel):
    blocked: bool = True


class ResetDevicesBody(BaseModel):
    device_id: Optional[int] = None
    deactivate_all: bool = False
    reset_switch_quota: bool = False


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "").strip()
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
)


class _SecurityHeadersMiddleware:
    """ASGI middleware injecting baseline HTTP security headers onto all HTTP responses."""

    def __init__(self, app_asgi):
        self.app = app_asgi

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def _send_with_security_headers(message):
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                existing_keys = {k.lower() for k, _ in headers}
                for h_key, h_val in _SECURITY_HEADERS:
                    if h_key not in existing_keys:
                        headers.append((h_key, h_val))
                        existing_keys.add(h_key)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, _send_with_security_headers)


def create_app(
    database_url: Optional[str] = None,
    key_manager: Optional[Ed25519KeyManager] = None,
    sms_sender: Optional[SmsSender] = None,
    zarinpal_gateway: Optional[ZarinpalGateway] = None,
    settings: Optional[Settings] = None,
) -> FastAPI:
    """Creates an isolated, testable FastAPI application for Nemov licensing."""
    cfg = settings or load_settings(database_url=database_url)
    engine = build_engine(cfg.database_url)
    session_factory = create_session_factory(engine)

    with startup_lock(engine):
        init_db(engine)
        with session_factory() as seed_sess:
            seed_default_plans(seed_sess)

    keys = key_manager or Ed25519KeyManager.from_env_or_file(
        cfg.ed25519_private_key_b64,
        dev_key_path=cfg.dev_key_path,
    )
    sms = sms_sender or SmsIrClient(api_key=cfg.sms_api_key, template_id=cfg.sms_otp_template_id)
    if zarinpal_gateway is not None:
        gateway = zarinpal_gateway
    elif cfg.payment_gateway == "zarinpal":
        gateway = ZarinpalClient(
            merchant_id=cfg.zarinpal_merchant_id,
            sandbox=cfg.zarinpal_sandbox,
        )
    else:
        gateway = ZibalClient(
            merchant_id=cfg.zibal_merchant_id,
            sandbox=cfg.zibal_sandbox,
        )

    app = FastAPI(
        title="Nemov License Server",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(_SecurityHeadersMiddleware)
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.key_manager = keys
    app.state.sms_sender = sms
    app.state.zarinpal_gateway = gateway

    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    def get_db():
        db_sess = session_factory()
        try:
            yield db_sess
        finally:
            db_sess.close()

    def get_current_account(
        authorization: Optional[str] = Header(default=None),
        db: Session = Depends(get_db),
    ) -> Account:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise service.ServiceError(401, "UNAUTHORIZED", "لطفاً ابتدا وارد حساب کاربری خود شوید.")
        token = authorization[7:].strip()
        try:
            claims = verify_session_token(token, cfg.session_secret_key)
        except ValueError as exc:
            raise service.ServiceError(401, "INVALID_SESSION", str(exc)) from exc

        account = db.get(Account, int(claims.get("sub", 0)))
        if account is None:
            raise service.ServiceError(401, "ACCOUNT_NOT_FOUND", "حساب کاربری یافت نشد.")
        if account.is_blocked:
            raise service.ServiceError(403, "ACCOUNT_BLOCKED", "حساب کاربری شما مسدود شده است.")
        return account

    @app.exception_handler(service.ServiceError)
    async def _service_error_handler(_request: Request, exc: service.ServiceError):
        body = {"success": False, "code": exc.code, "detail": exc.detail, **exc.extra}
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "nemov_license_server"}

    @app.get("/api/v1/public-key")
    def get_public_key():
        return {"algorithm": "Ed25519", "public_key_b64": keys.public_key_b64}

    @app.get("/api/v1/plans")
    def get_plans(db: Session = Depends(get_db)):
        return {"plans": service.get_plans_catalog(db)}

    @app.post("/api/v1/auth/request-otp")
    def api_request_otp(body: RequestOtpBody, request: Request, db: Session = Depends(get_db)):
        return service.request_otp(
            session=db,
            phone_raw=body.phone,
            purpose=body.purpose,
            client_ip=_client_ip(request),
            settings=cfg,
            sms_sender=sms,
        )

    @app.post("/api/v1/auth/verify-otp")
    def api_verify_otp(body: VerifyOtpBody, db: Session = Depends(get_db)):
        return service.verify_otp_and_authenticate(
            session=db,
            phone_raw=body.phone,
            code_raw=body.code,
            settings=cfg,
            full_name=body.full_name,
            email=body.email,
            password=body.password,
            hwid_raw=body.hwid,
        )

    @app.post("/api/v1/auth/login")
    def api_password_login(body: PasswordLoginBody, request: Request, db: Session = Depends(get_db)):
        return service.login_with_password(
            session=db,
            phone_raw=body.phone,
            password=body.password,
            client_ip=_client_ip(request),
            settings=cfg,
            hwid_raw=body.hwid,
        )

    @app.get("/api/v1/account/me")
    def api_account_me(account: Account = Depends(get_current_account), db: Session = Depends(get_db)):
        service.reconcile_pending_payments(db, account, cfg, gateway)
        sub_state = service.compute_subscription_state(db, account, cfg)
        dev_info = service.list_account_devices(db, account, cfg)
        return {
            "account": {
                "id": account.id,
                "phone": account.phone,
                "email": account.email,
                "full_name": account.full_name,
                "trial_used": bool(account.trial_used),
            },
            "subscription": sub_state,
            "devices": dev_info,
        }

    @app.get("/api/v1/devices")
    def api_list_devices(account: Account = Depends(get_current_account), db: Session = Depends(get_db)):
        return service.list_account_devices(db, account, cfg)

    @app.post("/api/v1/devices/{device_id}/deactivate")
    def api_deactivate_device(
        device_id: int,
        account: Account = Depends(get_current_account),
        db: Session = Depends(get_db),
    ):
        return service.deactivate_device(db, account, device_id, cfg, actor="self")

    @app.post("/api/v1/license/activate")
    def api_activate_device(
        body: ActivateDeviceBody,
        account: Account = Depends(get_current_account),
        db: Session = Depends(get_db),
    ):
        service.reconcile_pending_payments(db, account, cfg, gateway)
        return service.activate_device(
            session=db,
            account=account,
            hwid_raw=body.hwid,
            device_name=body.device_name,
            os_info=body.os_info,
            app_version=body.app_version,
            key_manager=keys,
            settings=cfg,
        )

    @app.post("/api/v1/license/heartbeat")
    def api_heartbeat(
        body: HeartbeatBody,
        account: Account = Depends(get_current_account),
        db: Session = Depends(get_db),
    ):
        service.reconcile_pending_payments(db, account, cfg, gateway)
        return service.license_heartbeat(
            session=db,
            account=account,
            hwid_raw=body.hwid,
            app_version=body.app_version,
            key_manager=keys,
            settings=cfg,
        )

    @app.post("/api/v1/payments/checkout")
    def api_checkout(
        body: CheckoutBody,
        request: Request,
        account: Account = Depends(get_current_account),
        db: Session = Depends(get_db),
    ):
        base = cfg.public_base_url or str(request.base_url).rstrip("/")
        callback_url = f"{base}/payment/callback"
        return service.create_checkout(
            session=db,
            account=account,
            plan_code=body.plan_code,
            period_code=body.period_code,
            callback_url=callback_url,
            settings=cfg,
            gateway=gateway,
        )

    @app.get("/api/v1/payments/history")
    def api_payments_history(
        account: Account = Depends(get_current_account),
        db: Session = Depends(get_db),
    ):
        service.reconcile_pending_payments(db, account, cfg, gateway)
        return {"payments": service.list_account_payments(db, account)}

    @app.get("/api/v1/payments/invoice/{invoice_no}")
    def api_payment_invoice(
        invoice_no: str,
        account: Account = Depends(get_current_account),
        db: Session = Depends(get_db),
    ):
        return {"payment": service.get_payment_by_invoice(db, account, invoice_no)}

    def _bp(request: Request) -> str:
        return (request.scope.get("root_path") or "").rstrip("/")

    @app.get("/", response_class=HTMLResponse)
    def page_home(request: Request, db: Session = Depends(get_db)):
        plans = service.get_plans_catalog(db)
        return HTMLResponse(web_renderer.render_plans_page(plans, cfg, base_path=_bp(request)))

    @app.get("/checkout", response_class=HTMLResponse)
    def page_checkout(request: Request, plan: str = "silver", period: str = "monthly", db: Session = Depends(get_db)):
        plans = service.get_plans_catalog(db)
        return HTMLResponse(web_renderer.render_checkout_page(plans, plan, period, cfg, base_path=_bp(request)))

    @app.get("/dashboard", response_class=HTMLResponse)
    def page_dashboard(request: Request):
        return HTMLResponse(web_renderer.render_dashboard_page(cfg, base_path=_bp(request)))

    @app.get("/payment/callback", response_class=HTMLResponse)
    def page_payment_callback(
        request: Request,
        Authority: str = "",
        Status: str = "",
        trackId: str = "",
        success: str = "",
        status: str = "",
        db: Session = Depends(get_db),
    ):
        if trackId.strip():
            resolved_auth = trackId.strip()
            resolved_status = "OK" if str(success).strip() == "1" else "NOK"
        else:
            resolved_auth = Authority
            resolved_status = Status
        result = service.complete_zarinpal_callback(
            session=db,
            authority=resolved_auth,
            status_param=resolved_status,
            settings=cfg,
            gateway=gateway,
        )
        return HTMLResponse(web_renderer.render_payment_result_page(result, cfg, base_path=_bp(request)))

    @app.get("/faq", response_class=HTMLResponse)
    def page_faq(request: Request):
        return HTMLResponse(web_renderer.render_faq_page(cfg, base_path=_bp(request)))

    @app.get("/terms", response_class=HTMLResponse)
    def page_terms(request: Request):
        return HTMLResponse(web_renderer.render_terms_page(cfg, base_path=_bp(request)))

    @app.get("/privacy", response_class=HTMLResponse)
    def page_privacy(request: Request):
        return HTMLResponse(web_renderer.render_privacy_page(cfg, base_path=_bp(request)))

    @app.get("/refund", response_class=HTMLResponse)
    def page_refund(request: Request):
        return HTMLResponse(web_renderer.render_refund_page(cfg, base_path=_bp(request)))

    @app.get("/about", response_class=HTMLResponse)
    def page_about(request: Request):
        return HTMLResponse(web_renderer.render_about_page(cfg, base_path=_bp(request)))

    @app.get("/contact", response_class=HTMLResponse)
    def page_contact(request: Request):
        return HTMLResponse(web_renderer.render_contact_page(cfg, base_path=_bp(request)))

    @app.get("/robots.txt", response_class=PlainTextResponse)
    def robots_txt():
        return PlainTextResponse(
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /checkout\n"
            "Disallow: /dashboard\n"
            "Disallow: /payment/\n"
            "Disallow: /api/\n"
        )

    admin_prefix = normalize_admin_path(cfg.admin_secret_path)

    def _no_cache(resp):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp

    def _get_admin_claims(request: Request) -> Optional[dict]:
        tok = request.cookies.get(admin_auth.ADMIN_COOKIE_NAME, "")
        if not tok:
            return None
        try:
            return admin_auth.verify_admin_session_token(tok, cfg.session_secret_key)
        except ValueError:
            return None

    def _require_admin(request: Request, verify_csrf: bool = True) -> dict:
        claims = _get_admin_claims(request)
        if claims is None:
            raise service.ServiceError(401, "ADMIN_UNAUTHORIZED", "احراز هویت مدیریت انجام نشده است.")
        if verify_csrf:
            sent_csrf = (request.headers.get("X-CSRF-Token") or "").strip()
            expected_csrf = str(claims.get("csrf") or "")
            if not sent_csrf or not expected_csrf or not hmac.compare_digest(sent_csrf, expected_csrf):
                raise service.ServiceError(403, "INVALID_CSRF", "توکن امنیتی CSRF نامعتبر است.")
        return claims

    @app.get(admin_prefix, response_class=HTMLResponse)
    def admin_root(request: Request, db: Session = Depends(get_db)):
        bp = _bp(request)
        claims = _get_admin_claims(request)
        if claims is None:
            return _no_cache(RedirectResponse(url=f"{bp}{admin_prefix}/login", status_code=302))
        summary = admin_service.get_admin_dashboard_summary(db, cfg)
        html_doc = admin_renderer.render_admin_dashboard_page(
            admin_prefix=admin_prefix,
            csrf_token=str(claims.get("csrf") or ""),
            summary=summary,
            base_path=bp,
        )
        return _no_cache(HTMLResponse(html_doc))

    @app.get(f"{admin_prefix}/login", response_class=HTMLResponse)
    def admin_login_get(request: Request):
        bp = _bp(request)
        if _get_admin_claims(request) is not None:
            return _no_cache(RedirectResponse(url=f"{bp}{admin_prefix}", status_code=302))
        return _no_cache(HTMLResponse(admin_renderer.render_admin_login_page(admin_prefix, cfg, base_path=bp)))

    @app.post(f"{admin_prefix}/login")
    async def admin_login_post(request: Request, db: Session = Depends(get_db)):
        bp = _bp(request)
        ip = _client_ip(request)
        ok_rl, retry = service.check_rate_limit(db, f"rl:admin_login:{ip}", limit=5, window_seconds=900)
        if not ok_rl:
            err_msg = f"تعداد تلاش‌های ناموفق زیاد بود. لطفاً {retry} ثانیه دیگر تلاش کنید."
            accept = request.headers.get("accept", "")
            if "application/json" in request.headers.get("content-type", "") or "application/json" in accept:
                return _no_cache(JSONResponse(status_code=429, content={"success": False, "code": "ADMIN_RATE_LIMITED", "detail": err_msg}))
            return _no_cache(HTMLResponse(admin_renderer.render_admin_login_page(admin_prefix, cfg, err_msg, base_path=bp), status_code=429))

        ctype = request.headers.get("content-type", "").lower()
        is_json = "application/json" in ctype
        if is_json:
            payload = await request.json()
            username = str(payload.get("username") or "")
            password = str(payload.get("password") or "")
            totp_code = str(payload.get("totp_code") or "")
        else:
            raw_body = (await request.body()).decode("utf-8", errors="ignore")
            parsed = parse_qs(raw_body, keep_blank_values=True)
            username = (parsed.get("username") or [""])[0]
            password = (parsed.get("password") or [""])[0]
            totp_code = (parsed.get("totp_code") or [""])[0]

        ok_cred, msg_cred = admin_auth.verify_admin_credentials(username, password, totp_code, cfg)
        if not ok_cred:
            admin_service.record_admin_audit(
                db, actor=username or "unknown", action="admin_login_failed",
                target_type="admin", target_id=ip, details={"reason": msg_cred}, ip_address=ip,
            )
            db.commit()
            if is_json:
                return _no_cache(JSONResponse(status_code=401, content={"success": False, "code": "INVALID_ADMIN_CREDENTIALS", "detail": msg_cred}))
            return _no_cache(HTMLResponse(admin_renderer.render_admin_login_page(admin_prefix, cfg, msg_cred, base_path=bp), status_code=401))

        sess_tok, csrf_tok = admin_auth.create_admin_session_token(
            username=cfg.admin_username,
            secret_key=cfg.session_secret_key,
            ttl_seconds=cfg.admin_session_ttl_seconds,
        )
        admin_service.record_admin_audit(
            db, actor=cfg.admin_username, action="admin_login_success",
            target_type="admin", target_id=ip, details={}, ip_address=ip,
        )
        db.commit()

        resp = (
            JSONResponse({"success": True, "csrf_token": csrf_tok})
            if is_json
            else RedirectResponse(url=f"{bp}{admin_prefix}", status_code=302)
        )
        is_https = cfg.public_base_url.startswith("https://") and request.url.scheme == "https"
        resp.set_cookie(
            key=admin_auth.ADMIN_COOKIE_NAME,
            value=sess_tok,
            max_age=cfg.admin_session_ttl_seconds,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        return _no_cache(resp)

    @app.post(f"{admin_prefix}/logout")
    async def admin_logout(request: Request):
        bp = _bp(request)
        claims = _get_admin_claims(request)
        if claims is not None:
            raw_body = (await request.body()).decode("utf-8", errors="ignore")
            parsed = parse_qs(raw_body, keep_blank_values=True)
            sent_csrf = (request.headers.get("X-CSRF-Token") or (parsed.get("csrf_token") or [""])[0]).strip()
            expected_csrf = str(claims.get("csrf") or "")
            if not sent_csrf or not hmac.compare_digest(sent_csrf, expected_csrf):
                raise service.ServiceError(403, "INVALID_CSRF", "توکن امنیتی CSRF نامعتبر است.")
        resp = RedirectResponse(url=f"{bp}{admin_prefix}/login", status_code=302)
        resp.delete_cookie(admin_auth.ADMIN_COOKIE_NAME, path="/")
        return _no_cache(resp)

    @app.get(f"{admin_prefix}/api/summary")
    def admin_api_summary(request: Request, db: Session = Depends(get_db)):
        _require_admin(request, verify_csrf=False)
        return _no_cache(JSONResponse(admin_service.get_admin_dashboard_summary(db, cfg)))

    @app.get(f"{admin_prefix}/api/accounts")
    def admin_api_accounts(request: Request, q: str = "", db: Session = Depends(get_db)):
        _require_admin(request, verify_csrf=False)
        return _no_cache(JSONResponse({"accounts": admin_service.search_accounts(db, q, cfg)}))

    @app.post(f"{admin_prefix}/api/plans/price")
    def admin_api_update_price(
        body: UpdatePlanPriceBody,
        request: Request,
        db: Session = Depends(get_db),
    ):
        claims = _require_admin(request, verify_csrf=True)
        res = admin_service.update_plan_price(
            session=db,
            plan_code=body.plan_code,
            period_code=body.period_code,
            price_toman=body.price_toman,
            discount_percent=body.discount_percent,
            badge_text=body.badge_text,
            max_devices=body.max_devices,
            actor=str(claims.get("sub") or "owner"),
            ip_address=_client_ip(request),
        )
        return _no_cache(JSONResponse(res))

    @app.post(f"{admin_prefix}/api/subscriptions/grant")
    def admin_api_grant_sub(
        body: GrantSubscriptionBody,
        request: Request,
        db: Session = Depends(get_db),
    ):
        claims = _require_admin(request, verify_csrf=True)
        res = admin_service.grant_manual_subscription(
            session=db,
            phone_raw=body.phone,
            full_name=body.full_name,
            plan_code=body.plan_code,
            duration_days=body.duration_days,
            mode=body.mode,
            note=body.note,
            amount_toman=body.amount_toman,
            settings=cfg,
            actor=str(claims.get("sub") or "owner"),
            ip_address=_client_ip(request),
        )
        return _no_cache(JSONResponse(res))

    @app.post(f"{admin_prefix}/api/subscriptions/revoke")
    def admin_api_revoke_sub(
        body: RevokeSubscriptionBody,
        request: Request,
        db: Session = Depends(get_db),
    ):
        claims = _require_admin(request, verify_csrf=True)
        res = admin_service.revoke_account_subscriptions(
            session=db,
            account_id=body.account_id,
            reason=body.reason,
            settings=cfg,
            actor=str(claims.get("sub") or "owner"),
            ip_address=_client_ip(request),
        )
        return _no_cache(JSONResponse(res))

    @app.post(f"{admin_prefix}/api/accounts/{{account_id}}/block")
    def admin_api_block_account(
        account_id: int,
        body: BlockAccountBody,
        request: Request,
        db: Session = Depends(get_db),
    ):
        claims = _require_admin(request, verify_csrf=True)
        res = admin_service.set_account_blocked(
            session=db,
            account_id=account_id,
            blocked=body.blocked,
            settings=cfg,
            actor=str(claims.get("sub") or "owner"),
            ip_address=_client_ip(request),
        )
        return _no_cache(JSONResponse(res))

    @app.post(f"{admin_prefix}/api/accounts/{{account_id}}/devices/reset")
    def admin_api_reset_devices(
        account_id: int,
        body: ResetDevicesBody,
        request: Request,
        db: Session = Depends(get_db),
    ):
        claims = _require_admin(request, verify_csrf=True)
        res = admin_service.admin_reset_devices(
            session=db,
            account_id=account_id,
            device_id=body.device_id,
            deactivate_all=body.deactivate_all,
            reset_switch_quota=body.reset_switch_quota,
            settings=cfg,
            actor=str(claims.get("sub") or "owner"),
            ip_address=_client_ip(request),
        )
        return _no_cache(JSONResponse(res))

    @app.api_route("/admin", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    @app.api_route("/admin/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    @app.api_route("/wp-admin", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    @app.api_route("/wp-admin/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    def hide_default_admin_route(rest: str = ""):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})

    return app
