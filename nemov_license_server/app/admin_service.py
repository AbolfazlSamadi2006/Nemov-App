"""Owner Admin Console business operations: pricing edits, manual grants, device resets, KPIs & audit."""

from datetime import datetime, timedelta
import json
import secrets
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import service
from .config import PERIOD_CATALOG, Settings, as_utc, normalize_digits, normalize_phone, to_shamsi, utc_now
from .models import (
    Account,
    AdminAuditLog,
    Device,
    DeviceSwitchLog,
    Payment,
    Plan,
    PlanPrice,
    Subscription,
)


def record_admin_audit(
    session: Session,
    actor: str,
    action: str,
    target_type: str,
    target_id: Any,
    details: dict[str, Any],
    ip_address: str,
    now: Optional[datetime] = None,
) -> AdminAuditLog:
    """Persists an immutable audit trail entry for every administrative mutation."""
    entry = AdminAuditLog(
        admin_actor=(actor or "owner")[:64],
        action=(action or "unknown")[:64],
        target_type=(target_type or "system")[:32],
        target_id=str(target_id)[:64],
        details_json=json.dumps(details or {}, ensure_ascii=False, sort_keys=True),
        ip_address=(ip_address or "")[:64],
        created_at=as_utc(now) or utc_now(),
    )
    session.add(entry)
    session.flush()
    return entry


def serialize_audit_log(entry: AdminAuditLog) -> dict[str, Any]:
    """Serializes an AdminAuditLog row cleanly for console display and APIs."""
    try:
        details = json.loads(entry.details_json or "{}")
    except json.JSONDecodeError:
        details = {}
    return {
        "id": entry.id,
        "admin_actor": entry.admin_actor,
        "action": entry.action,
        "target_type": entry.target_type,
        "target_id": entry.target_id,
        "details": details,
        "ip_address": entry.ip_address,
        "created_at": as_utc(entry.created_at).isoformat() if entry.created_at else None,
        "created_at_shamsi": to_shamsi(entry.created_at) if entry.created_at else "",
    }


def _serialize_account_row(
    session: Session,
    acc: Account,
    settings: Settings,
    now: datetime,
) -> dict[str, Any]:
    sub_state = service.compute_subscription_state(session, acc, settings, now=now)
    devs = service.list_account_devices(session, acc, settings, now=now)
    return {
        "id": acc.id,
        "phone": acc.phone,
        "full_name": acc.full_name,
        "email": acc.email or "",
        "trial_used": bool(acc.trial_used),
        "is_blocked": bool(acc.is_blocked),
        "created_at": as_utc(acc.created_at).isoformat() if acc.created_at else None,
        "created_at_shamsi": to_shamsi(acc.created_at) if acc.created_at else "",
        "subscription": sub_state,
        "devices": devs,
    }


def search_accounts(
    session: Session,
    query: str,
    settings: Settings,
    limit: int = 100,
    now: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    """Searches coach accounts by normalized phone digits or full name."""
    ts_now = as_utc(now) or utc_now()
    clean_q = (query or "").strip()
    stmt = select(Account).order_by(Account.id.desc())
    if clean_q:
        norm_digits = normalize_digits(clean_q)
        norm_phone = normalize_phone(clean_q)
        like_raw = f"%{clean_q}%"
        like_dig = f"%{norm_digits}%" if norm_digits else like_raw
        if norm_phone:
            stmt = stmt.where(
                (Account.phone == norm_phone)
                | Account.phone.ilike(like_dig)
                | Account.full_name.ilike(like_raw)
            )
        else:
            stmt = stmt.where(
                Account.phone.ilike(like_dig)
                | Account.full_name.ilike(like_raw)
                | Account.email.ilike(like_raw)
            )

    rows = session.scalars(stmt.limit(max(1, min(limit, 500)))).all()
    return [_serialize_account_row(session, acc, settings, ts_now) for acc in rows]


def get_admin_dashboard_summary(
    session: Session,
    settings: Settings,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Aggregates KPI metrics, live plans, recent payments, and recent admin audit logs."""
    ts_now = as_utc(now) or utc_now()
    accounts = session.scalars(select(Account).order_by(Account.id.desc())).all()

    counts = {
        "total_accounts": len(accounts),
        "active_paid": 0,
        "active_trial": 0,
        "grace_day": 0,
        "expired_readonly": 0,
        "no_subscription": 0,
    }
    account_rows: list[dict[str, Any]] = []
    for idx, acc in enumerate(accounts):
        sub_state = service.compute_subscription_state(session, acc, settings, now=ts_now)
        st = sub_state["state"]
        if st == "active":
            counts["active_paid"] += 1
        elif st == "trial":
            counts["active_trial"] += 1
        elif st == "grace_day":
            counts["grace_day"] += 1
        elif st == "expired_readonly":
            counts["expired_readonly"] += 1
        else:
            counts["no_subscription"] += 1

        if idx < 100:
            account_rows.append(
                {
                    "id": acc.id,
                    "phone": acc.phone,
                    "full_name": acc.full_name,
                    "email": acc.email or "",
                    "trial_used": bool(acc.trial_used),
                    "is_blocked": bool(acc.is_blocked),
                    "created_at_shamsi": to_shamsi(acc.created_at) if acc.created_at else "",
                    "subscription": sub_state,
                    "devices": service.list_account_devices(session, acc, settings, now=ts_now),
                }
            )

    active_devices = int(
        session.scalar(select(func.count(Device.id)).where(Device.is_active.is_(True))) or 0
    )
    total_rev = int(
        session.scalar(
            select(func.coalesce(func.sum(Payment.amount_toman), 0)).where(Payment.status == "verified")
        )
        or 0
    )
    cutoff_30d = ts_now - timedelta(days=30)
    rev_30d = int(
        session.scalar(
            select(func.coalesce(func.sum(Payment.amount_toman), 0)).where(
                Payment.status == "verified",
                Payment.verified_at >= cutoff_30d,
            )
        )
        or 0
    )

    plans_by_code = {p.code: p for p in session.scalars(select(Plan)).all()}
    acc_map = {a.id: a for a in accounts}
    recent_pay_rows = session.scalars(select(Payment).order_by(Payment.id.desc()).limit(50)).all()
    recent_payments = []
    for p in recent_pay_rows:
        sp = service.serialize_payment(p, plans_by_code)
        owner = acc_map.get(p.account_id)
        sp["phone"] = owner.phone if owner else ""
        sp["full_name"] = owner.full_name if owner else ""
        recent_payments.append(sp)

    audit_rows = session.scalars(select(AdminAuditLog).order_by(AdminAuditLog.id.desc()).limit(50)).all()
    recent_audits = [serialize_audit_log(r) for r in audit_rows]

    return {
        "kpis": {
            **counts,
            "active_devices": active_devices,
            "total_revenue_toman": total_rev,
            "revenue_30d_toman": rev_30d,
        },
        "plans": service.get_plans_catalog(session),
        "accounts": account_rows,
        "recent_payments": recent_payments,
        "recent_audits": recent_audits,
    }


def update_plan_price(
    session: Session,
    plan_code: str,
    period_code: str,
    price_toman: int,
    discount_percent: Optional[int],
    badge_text: Optional[str],
    max_devices: Optional[int],
    actor: str,
    ip_address: str,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Updates plan period pricing (and optional max_devices/badge) live in DB with audit log."""
    clean_plan = (plan_code or "").strip().lower()
    clean_period = (period_code or "").strip().lower()
    if clean_period not in PERIOD_CATALOG:
        raise service.ServiceError(400, "INVALID_PERIOD", "کد دوره زمانی معتبر نیست.")

    plan = session.scalar(select(Plan).where(Plan.code == clean_plan))
    if plan is None:
        raise service.ServiceError(404, "PLAN_NOT_FOUND", "پلن مورد نظر یافت نشد.")

    price_row = session.scalar(
        select(PlanPrice).where(PlanPrice.plan_id == plan.id, PlanPrice.period_code == clean_period)
    )
    if price_row is None:
        raise service.ServiceError(404, "PERIOD_NOT_FOUND", "تعرفه دوره مورد نظر یافت نشد.")

    if int(price_toman) < 1000:
        raise service.ServiceError(400, "INVALID_PRICE", "مبلغ باید حداقل ۱,۰۰۰ تومان باشد.")

    old_price = int(price_row.price_toman)
    old_max_devices = int(plan.max_devices)
    price_row.price_toman = int(price_toman)

    if discount_percent is not None:
        disc = int(discount_percent)
        if disc < 0 or disc > 95:
            raise service.ServiceError(400, "INVALID_DISCOUNT", "درصد تخفیف باید بین ۰ تا ۹۵ باشد.")
        price_row.discount_percent = disc

    if badge_text is not None:
        price_row.badge_text = badge_text.strip()[:64]

    if max_devices is not None:
        md = int(max_devices)
        if md < 1 or md > 50:
            raise service.ServiceError(400, "INVALID_MAX_DEVICES", "تعداد دستگاه مجاز باید بین ۱ تا ۵۰ باشد.")
        plan.max_devices = md

    record_admin_audit(
        session=session,
        actor=actor,
        action="update_plan_price",
        target_type="plan_price",
        target_id=f"{clean_plan}:{clean_period}",
        details={
            "plan_code": clean_plan,
            "period_code": clean_period,
            "old_price_toman": old_price,
            "new_price_toman": price_row.price_toman,
            "old_max_devices": old_max_devices,
            "new_max_devices": plan.max_devices,
        },
        ip_address=ip_address,
        now=now,
    )
    session.commit()
    return {"success": True, "plans": service.get_plans_catalog(session)}


def grant_manual_subscription(
    session: Session,
    phone_raw: str,
    full_name: str,
    plan_code: str,
    duration_days: int,
    mode: str,
    note: str,
    amount_toman: int,
    settings: Settings,
    actor: str,
    ip_address: str,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Manually issues, extends, or upgrades a coach subscription (e.g., card-to-card payment)."""
    ts_now = as_utc(now) or utc_now()
    phone = normalize_phone(phone_raw)
    if not phone:
        raise service.ServiceError(400, "INVALID_PHONE", "شماره موبایل معتبر نیست.")

    clean_plan = (plan_code or "").strip().lower()
    plan = session.scalar(select(Plan).where(Plan.code == clean_plan, Plan.is_active.is_(True)))
    if plan is None:
        raise service.ServiceError(404, "PLAN_NOT_FOUND", "پلن انتخاب‌شده یافت نشد.")

    days_int = int(duration_days)
    if days_int < 1 or days_int > 3650:
        raise service.ServiceError(400, "INVALID_DURATION", "مدت اشتراک باید بین ۱ تا ۳۶۵۰ روز باشد.")

    account = session.scalar(select(Account).where(Account.phone == phone))
    if account is None:
        account = Account(phone=phone, full_name=(full_name or "").strip(), trial_used=False)
        session.add(account)
        session.flush()
    elif full_name and full_name.strip():
        account.full_name = full_name.strip()

    existing_subs = session.scalars(
        select(Subscription)
        .where(
            Subscription.account_id == account.id,
            Subscription.status.notin_(("revoked", "superseded")),
        )
        .order_by(Subscription.id.desc())
    ).all()

    primary_existing = service._select_primary_subscription(existing_subs, ts_now)
    clean_mode = (mode or "replace").strip().lower()
    if (
        clean_mode == "extend"
        and primary_existing is not None
        and primary_existing.status == "active"
        and primary_existing.plan_code == plan.code
        and as_utc(primary_existing.expires_at) is not None
        and as_utc(primary_existing.expires_at) > ts_now
    ):
        starts_at = as_utc(primary_existing.starts_at) or ts_now
        expires_at = as_utc(primary_existing.expires_at) + timedelta(days=days_int)
    else:
        starts_at = ts_now
        expires_at = ts_now + timedelta(days=days_int)

    grace_until = expires_at + timedelta(days=settings.grace_days)

    for prev in existing_subs:
        prev.status = "superseded"

    period_label = "custom"
    for p_code, p_meta in PERIOD_CATALOG.items():
        if p_meta["duration_days"] == days_int:
            period_label = p_code
            break

    sub = Subscription(
        account_id=account.id,
        plan_code=plan.code,
        period_code=period_label,
        status="active",
        starts_at=starts_at,
        expires_at=expires_at,
        grace_until=grace_until,
        source="admin",
        note=(note or "تمدید دستی توسط مدیریت").strip(),
    )
    session.add(sub)
    session.flush()

    amt = max(0, int(amount_toman or 0))
    invoice_no = ""
    if amt > 0:
        invoice_no = f"NMV-ADM-{ts_now.strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
        session.add(
            Payment(
                account_id=account.id,
                plan_code=plan.code,
                period_code=period_label,
                amount_toman=amt,
                amount_rial=amt * 10,
                authority=f"ADMIN-{secrets.token_hex(8).upper()}",
                ref_id="MANUAL",
                status="verified",
                invoice_no=invoice_no,
                created_at=ts_now,
                verified_at=ts_now,
            )
        )

    record_admin_audit(
        session=session,
        actor=actor,
        action="grant_subscription",
        target_type="account",
        target_id=account.id,
        details={
            "phone": phone,
            "plan_code": plan.code,
            "duration_days": days_int,
            "mode": clean_mode,
            "amount_toman": amt,
            "invoice_no": invoice_no,
            "note": sub.note,
        },
        ip_address=ip_address,
        now=ts_now,
    )
    session.commit()

    return {
        "success": True,
        "account": _serialize_account_row(session, account, settings, ts_now),
        "invoice_no": invoice_no,
    }


def revoke_account_subscriptions(
    session: Session,
    account_id: int,
    reason: str,
    settings: Settings,
    actor: str,
    ip_address: str,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Revokes all active/trial subscriptions for an account, putting it in read-only mode."""
    ts_now = as_utc(now) or utc_now()
    account = session.get(Account, account_id)
    if account is None:
        raise service.ServiceError(404, "ACCOUNT_NOT_FOUND", "حساب کاربری یافت نشد.")

    subs = session.scalars(
        select(Subscription).where(
            Subscription.account_id == account.id,
            Subscription.status.in_(("active", "trial")),
        )
    ).all()
    for sub in subs:
        sub.status = "revoked"
        if reason:
            sub.note = f"{sub.note} | لغو توسط مدیر: {reason}".strip(" |")

    record_admin_audit(
        session=session,
        actor=actor,
        action="revoke_subscription",
        target_type="account",
        target_id=account.id,
        details={"phone": account.phone, "revoked_count": len(subs), "reason": reason},
        ip_address=ip_address,
        now=ts_now,
    )
    session.commit()
    return {"success": True, "account": _serialize_account_row(session, account, settings, ts_now)}


def set_account_blocked(
    session: Session,
    account_id: int,
    blocked: bool,
    settings: Settings,
    actor: str,
    ip_address: str,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Blocks or unblocks a coach account."""
    ts_now = as_utc(now) or utc_now()
    account = session.get(Account, account_id)
    if account is None:
        raise service.ServiceError(404, "ACCOUNT_NOT_FOUND", "حساب کاربری یافت نشد.")

    account.is_blocked = bool(blocked)
    record_admin_audit(
        session=session,
        actor=actor,
        action="block_account" if blocked else "unblock_account",
        target_type="account",
        target_id=account.id,
        details={"phone": account.phone, "is_blocked": account.is_blocked},
        ip_address=ip_address,
        now=ts_now,
    )
    session.commit()
    return {"success": True, "account": _serialize_account_row(session, account, settings, ts_now)}


def admin_reset_devices(
    session: Session,
    account_id: int,
    device_id: Optional[int],
    deactivate_all: bool,
    reset_switch_quota: bool,
    settings: Settings,
    actor: str,
    ip_address: str,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Emergency device reset & monthly self-service switch quota reset without touching user switch quota."""
    ts_now = as_utc(now) or utc_now()
    account = session.get(Account, account_id)
    if account is None:
        raise service.ServiceError(404, "ACCOUNT_NOT_FOUND", "حساب کاربری یافت نشد.")

    deactivated_ids: list[int] = []
    if device_id is not None:
        service.deactivate_device(
            session=session,
            account=account,
            device_id=int(device_id),
            settings=settings,
            actor="admin",
            now=ts_now,
        )
        deactivated_ids.append(int(device_id))
    elif deactivate_all:
        active_devs = session.scalars(
            select(Device).where(Device.account_id == account.id, Device.is_active.is_(True))
        ).all()
        for dev in active_devs:
            dev.is_active = False
            dev.deactivated_at = ts_now
            session.add(
                DeviceSwitchLog(
                    account_id=account.id,
                    device_id=dev.id,
                    hwid_hash=dev.hwid_hash,
                    action="deactivate_admin",
                    created_at=ts_now,
                )
            )
            deactivated_ids.append(dev.id)

    reset_count = 0
    if reset_switch_quota:
        logs = session.scalars(
            select(DeviceSwitchLog).where(
                DeviceSwitchLog.account_id == account.id,
                DeviceSwitchLog.action == "deactivate_self",
            )
        ).all()
        for row in logs:
            row.action = "reset_by_admin"
            reset_count += 1

    record_admin_audit(
        session=session,
        actor=actor,
        action="reset_devices",
        target_type="account",
        target_id=account.id,
        details={
            "phone": account.phone,
            "deactivated_ids": deactivated_ids,
            "reset_switch_quota": bool(reset_switch_quota),
            "reset_logs_count": reset_count,
        },
        ip_address=ip_address,
        now=ts_now,
    )
    session.commit()
    return {
        "success": True,
        "deactivated_ids": deactivated_ids,
        "reset_logs_count": reset_count,
        "account": _serialize_account_row(session, account, settings, ts_now),
    }
