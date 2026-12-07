"""FastAPI application factory and Phase 1 client licensing API endpoints."""

from typing import Optional

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import service
from .config import Settings, load_settings
from .crypto import Ed25519KeyManager, verify_session_token
from .database import build_engine, create_session_factory, init_db, seed_default_plans
from .models import Account
from .sms_client import SmsIrClient, SmsSender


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


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "").strip()
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def create_app(
    database_url: Optional[str] = None,
    key_manager: Optional[Ed25519KeyManager] = None,
    sms_sender: Optional[SmsSender] = None,
    settings: Optional[Settings] = None,
) -> FastAPI:
    """Creates an isolated, testable FastAPI application for Nemov licensing."""
    cfg = settings or load_settings(database_url=database_url)
    engine = build_engine(cfg.database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as seed_sess:
        seed_default_plans(seed_sess)

    keys = key_manager or Ed25519KeyManager.from_env_or_file(
        cfg.ed25519_private_key_b64,
        dev_key_path=cfg.dev_key_path,
    )
    sms = sms_sender or SmsIrClient(api_key=cfg.sms_api_key, template_id=cfg.sms_otp_template_id)

    app = FastAPI(
        title="Nemov License Server",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.key_manager = keys
    app.state.sms_sender = sms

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
        return service.license_heartbeat(
            session=db,
            account=account,
            hwid_raw=body.hwid,
            app_version=body.app_version,
            key_manager=keys,
            settings=cfg,
        )

    @app.api_route("/admin", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    @app.api_route("/admin/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    def hide_default_admin_route(rest: str = ""):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})

    return app
