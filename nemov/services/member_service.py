import uuid
from datetime import datetime, timezone
from nemov.database.connection import get_session, mark_data_changed
from nemov.models.database_models import Member, HealthRecord, MedicalDocument, DeletedMemberSync
from nemov.utils.jalali_date import (
    format_shamsi,
    get_today_shamsi,
    is_membership_active,
    is_valid_shamsi,
    normalize_digits,
)
from nemov.utils.persian_input import parse_persian_float, persian_search_variants
from sqlalchemy import or_
from sqlalchemy.orm import joinedload

_MEMBER_DATE_FIELDS = (
    "birth_date_shamsi",
    "registration_date_shamsi",
    "insurance_date_shamsi",
    "membership_start_shamsi",
    "membership_expire_shamsi",
)


def _clean_member_phone(raw_phone) -> str:
    if raw_phone is None:
        return ""
    s = normalize_digits(str(raw_phone)).strip()
    if s == "-":
        return "-"
    return s.replace(" ", "").replace("-", "").replace("–", "").replace("—", "")


def _norm_shamsi_opt(raw):
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return s
    return format_shamsi(s) if is_valid_shamsi(s) else normalize_digits(s)

class MemberService:
    @staticmethod
    def get_all_members(search_query: str = None, status_filter: str = "all", user_id: int = None):

        session = get_session()
        try:
            from nemov.auth.authentication import CurrentUser
            query = session.query(Member).options(joinedload(Member.trainer))

            # Scoping: If user is admin, show ALL members. Otherwise scope to trainer.
            if not CurrentUser.is_admin():
                curr_user_id = user_id or CurrentUser.get_id()
                if curr_user_id:
                    query = query.filter(or_(Member.user_id == curr_user_id, Member.user_id == None))


            if search_query:
                variants = persian_search_variants(search_query)
                if variants:
                    conds = []
                    for v in variants:
                        pattern = f"%{v}%"
                        conds.extend([
                            Member.first_name.like(pattern),
                            Member.last_name.like(pattern),
                            (Member.first_name + " " + Member.last_name).like(pattern),
                            Member.phone.like(pattern),
                        ])
                    query = query.filter(or_(*conds))

            members = query.order_by(Member.id.desc()).all()
            
            # Check for active vs expired vs archived memberships dynamically
            from nemov.utils.jalali_date import days_until_expire
            db_dirty = False
            for m in members:
                old_status = m.status
                if m.status == "archived" or not (m.membership_start_shamsi or "").strip():
                    m.status = "archived"
                elif (m.membership_expire_shamsi or "").strip() and is_membership_active(m.membership_expire_shamsi):
                    m.status = "active"
                else:
                    m.status = "expired"
                if m.status != old_status:
                    db_dirty = True

            if db_dirty:
                session.commit()

            if status_filter and status_filter != "all":
                if status_filter == "expiring_soon":
                    members = [
                        m for m in members
                        if m.status == "active" and 0 <= days_until_expire(m.membership_expire_shamsi) <= 5
                    ]
                else:
                    members = [m for m in members if m.status == status_filter]

            return members
        finally:
            session.close()

    @staticmethod
    def get_member_by_id(member_id: int):
        session = get_session()
        try:
            member = session.query(Member).filter(Member.id == member_id).first()
            if member:
                if member.status == "archived" or not (member.membership_start_shamsi or "").strip():
                    member.status = "archived"
                elif (member.membership_expire_shamsi or "").strip() and is_membership_active(member.membership_expire_shamsi):
                    member.status = "active"
                else:
                    member.status = "expired"
            return member
        finally:
            session.close()

    @staticmethod
    def create_member(data: dict) -> Member:
        session = get_session()
        try:
            raw_h = data.get("height_cm")
            h_parsed = parse_persian_float(raw_h, 0.0) if raw_h is not None else 0.0
            h_val = h_parsed if h_parsed > 0 else None
            raw_w = data.get("initial_weight_kg")
            w_parsed = parse_persian_float(raw_w, 0.0) if raw_w is not None else 0.0
            w_val = w_parsed if w_parsed > 0 else None
            raw_fee = data.get("tuition_fee")
            fee_val = parse_persian_float(raw_fee, 0.0) if raw_fee is not None else None

            reg_date = _norm_shamsi_opt(data.get("registration_date_shamsi")) or get_today_shamsi()
            raw_exp = _norm_shamsi_opt(data.get("membership_expire_shamsi")) or ""
            raw_start = _norm_shamsi_opt(data.get("membership_start_shamsi")) or ""
            birth_date = _norm_shamsi_opt(data.get("birth_date_shamsi"))
            ins_date = _norm_shamsi_opt(data.get("insurance_date_shamsi"))
            requested_status = data.get("status", "active")

            # Satisfy NOT NULL constraints in DB even when creating an archived member without dates
            start_date = raw_start or reg_date
            exp_date = raw_exp or start_date

            if requested_status == "archived" or not raw_start:
                status_val = "archived"
            elif exp_date and is_membership_active(exp_date):
                status_val = "active"
            else:
                status_val = "expired"
            phone_val = _clean_member_phone(data.get("phone"))

            from nemov.auth.authentication import CurrentUser
            curr_user_id = data.get("user_id") or CurrentUser.get_id()

            member = Member(
                user_id=curr_user_id,
                first_name=data.get("first_name"),
                last_name=data.get("last_name"),
                phone=phone_val,
                gender=data.get("gender", "male"),
                job=data.get("job"),
                birth_date_shamsi=birth_date,
                height_cm=h_val,
                initial_weight_kg=w_val,
                activity_level=data.get("activity_level", "moderately_active"),
                registration_date_shamsi=reg_date,
                insurance_date_shamsi=ins_date,
                tuition_fee=fee_val,
                membership_type=data.get("membership_type", "12_sessions"),
                membership_start_shamsi=start_date,
                membership_expire_shamsi=exp_date,
                photo_path=data.get("photo_path"),
                notes=data.get("notes"),
                status=status_val,
                sync_uid=data.get("sync_uid") or uuid.uuid4().hex,
                updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )

            session.add(member)
            session.flush()

            # Create default empty health record if not already present
            existing_hr = session.query(HealthRecord).filter(HealthRecord.member_id == member.id).first()
            if not existing_hr:
                health_rec = HealthRecord(member_id=member.id)
                session.add(health_rec)

            session.commit()
            mark_data_changed()
            try:
                from nemov.services.member_cloud_sync_service import schedule_debounced_sync
                schedule_debounced_sync()
            except Exception:
                pass
            return member
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def update_member(member_id: int, data: dict):
        session = get_session()
        try:
            member = session.query(Member).filter(Member.id == member_id).first()
            if not member:
                raise ValueError("ورزشکار یافت نشد.")
            
            raw_explicit_status = data.get("status")
            explicit_status = (
                raw_explicit_status.strip().lower()
                if isinstance(raw_explicit_status, str) and raw_explicit_status.strip()
                else None
            )
            for key, val in data.items():
                if hasattr(member, key):
                    if key == "phone" and val is not None:
                        val = _clean_member_phone(val)
                    elif key in _MEMBER_DATE_FIELDS and val is not None:
                        val = _norm_shamsi_opt(val)
                    elif key in ("height_cm", "initial_weight_kg") and val is not None:
                        parsed_num = parse_persian_float(val, 0.0)
                        val = parsed_num if parsed_num > 0 else None
                    elif key == "tuition_fee" and val is not None:
                        val = parse_persian_float(val, 0.0)
                    elif key == "status" and isinstance(val, str):
                        val = val.strip().lower()
                    setattr(member, key, val)

            if explicit_status is not None and explicit_status != "archived" and not (member.membership_start_shamsi or "").strip():
                member.membership_start_shamsi = (member.registration_date_shamsi or "").strip() or get_today_shamsi()
                if not (member.membership_expire_shamsi or "").strip():
                    member.membership_expire_shamsi = member.membership_start_shamsi

            if member.status == "archived" or not (member.membership_start_shamsi or "").strip():
                member.status = "archived"
            elif (member.membership_expire_shamsi or "").strip() and is_membership_active(member.membership_expire_shamsi):
                member.status = "active"
            else:
                member.status = "expired"

            if not member.sync_uid:
                member.sync_uid = uuid.uuid4().hex
            member.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

            session.commit()
            mark_data_changed()
            try:
                from nemov.services.member_cloud_sync_service import schedule_debounced_sync
                schedule_debounced_sync()
            except Exception:
                pass
            return member
        finally:
            session.close()

    @staticmethod
    def archive_member(member_id: int):
        return MemberService.update_member(member_id, {"status": "archived"})

    @staticmethod
    def unarchive_member(member_id: int):
        return MemberService.update_member(member_id, {"status": "active"})


    @staticmethod
    def delete_member(member_id: int):
        session = get_session()
        try:
            from nemov.models.database_models import WorkoutAssignment, NutritionAssignment, WorkoutPlan, NutritionPlan
            member = session.query(Member).filter(Member.id == member_id).first()
            if member:
                # Find plan IDs associated with member's assignments before deletion
                w_plan_ids = [a.plan_id for a in member.workout_assignments]
                n_plan_ids = [a.plan_id for a in member.nutrition_assignments]

                if member.sync_uid:
                    t_phone = ""
                    try:
                        if member.trainer and getattr(member.trainer, "phone", None):
                            t_phone = str(member.trainer.phone).strip()
                    except Exception:
                        t_phone = ""
                    if not t_phone:
                        try:
                            from nemov.services.sms_service import SmsService
                            t_phone = SmsService.get_trainer_phone() or ""
                        except Exception:
                            t_phone = ""
                    if t_phone and t_phone != "-":
                        try:
                            from nemov.services.sms_service import SmsService
                            t_phone = SmsService.normalize_phone_number(t_phone)
                        except Exception:
                            pass
                    session.add(DeletedMemberSync(
                        sync_uid=member.sync_uid,
                        trainer_phone=t_phone or None,
                        deleted_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        synced=False,
                    ))

                session.query(HealthRecord).filter(HealthRecord.member_id == member.id).delete(synchronize_session=False)
                session.delete(member)
                session.flush()

                # Clean up orphan workout plans
                for pid in w_plan_ids:
                    if session.query(WorkoutAssignment).filter(WorkoutAssignment.plan_id == pid).count() == 0:
                        orphan_w = session.query(WorkoutPlan).filter(WorkoutPlan.id == pid).first()
                        if orphan_w:
                            session.delete(orphan_w)

                # Clean up orphan nutrition plans
                for pid in n_plan_ids:
                    if session.query(NutritionAssignment).filter(NutritionAssignment.plan_id == pid).count() == 0:
                        orphan_n = session.query(NutritionPlan).filter(NutritionPlan.id == pid).first()
                        if orphan_n:
                            session.delete(orphan_n)

                session.commit()
                mark_data_changed()
                try:
                    from nemov.services.member_cloud_sync_service import schedule_debounced_sync
                    schedule_debounced_sync()
                except Exception:
                    pass
                return True
            return False
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def get_health_record(member_id: int) -> HealthRecord | None:
        session = get_session()
        try:
            member_exists = session.query(Member.id).filter(Member.id == member_id).first()
            if not member_exists:
                return None
            rec = session.query(HealthRecord).filter(HealthRecord.member_id == member_id).first()
            if not rec:
                rec = HealthRecord(member_id=member_id)
                session.add(rec)
                session.commit()
            return rec
        finally:
            session.close()

    @staticmethod
    def update_health_record(member_id: int, data: dict):
        session = get_session()
        try:
            member_exists = session.query(Member.id).filter(Member.id == member_id).first()
            if not member_exists:
                raise ValueError(f"عضو با شناسه {member_id} یافت نشد.")
            rec = session.query(HealthRecord).filter(HealthRecord.member_id == member_id).first()
            if not rec:
                rec = HealthRecord(member_id=member_id)
                session.add(rec)
            
            for key, val in data.items():
                if hasattr(rec, key):
                    setattr(rec, key, val)
            
            session.commit()
            mark_data_changed()
            return rec
        finally:
            session.close()

    @staticmethod
    def get_medical_documents(member_id: int):
        session = get_session()
        try:
            return session.query(MedicalDocument).filter(MedicalDocument.member_id == member_id).order_by(MedicalDocument.id.desc()).all()
        finally:
            session.close()

    @staticmethod
    def add_medical_document(member_id: int, title: str, file_path, notes: str = None) -> MedicalDocument:
        session = get_session()
        try:
            if isinstance(file_path, (list, tuple)):
                path_str = "||".join([str(p).strip() for p in file_path if p])
            else:
                path_str = str(file_path or "").strip()

            doc = MedicalDocument(
                member_id=member_id,
                title=title,
                file_path=path_str,
                created_at_shamsi=get_today_shamsi(),
                notes=notes
            )
            session.add(doc)
            session.commit()
            mark_data_changed()
            return doc
        finally:
            session.close()

    @staticmethod
    def delete_medical_document(doc_id: int) -> bool:
        session = get_session()
        try:
            doc = session.query(MedicalDocument).filter(MedicalDocument.id == doc_id).first()
            if doc:
                session.delete(doc)
                session.commit()
                mark_data_changed()
                return True
            return False
        finally:
            session.close()

    @staticmethod
    def get_upcoming_birthday_members(days_ahead: int = 1, include_today: bool = True):
        """Returns active members whose birthday is today (delta=0) or in `days_ahead` days (delta=1).
        Returns a list of tuples: [(member, delta), ...]
        """
        import jdatetime
        from nemov.utils.jalali_date import parse_shamsi

        session = get_session()
        try:
            from nemov.auth.authentication import CurrentUser

            query = session.query(Member).filter(Member.status == "active")
            if not CurrentUser.is_admin():
                curr_user_id = CurrentUser.get_id()
                if curr_user_id:
                    query = query.filter(or_(Member.user_id == curr_user_id, Member.user_id == None))
            members = query.all()

            today = jdatetime.date.today()
            target_date = today + jdatetime.timedelta(days=days_ahead)

            upcoming = []
            for m in members:
                if not m.birth_date_shamsi:
                    continue
                if not (m.membership_expire_shamsi or "").strip() or not is_membership_active(m.membership_expire_shamsi):
                    continue
                try:
                    b_date = parse_shamsi(m.birth_date_shamsi)
                    if include_today and b_date.month == today.month and b_date.day == today.day:
                        upcoming.append((m, 0))
                    elif b_date.month == target_date.month and b_date.day == target_date.day:
                        upcoming.append((m, days_ahead))
                except Exception:
                    continue
            return upcoming
        finally:
            session.close()

    @staticmethod
    def get_upcoming_expiration_members(days_ahead: int = 1):
        """Returns members whose membership expires in `days_ahead` days (or today if 0 days left)."""
        from nemov.utils.jalali_date import days_until_expire

        session = get_session()
        try:
            from nemov.auth.authentication import CurrentUser

            query = session.query(Member).filter(Member.status.in_(["active", "expired"]))
            if not CurrentUser.is_admin():
                curr_user_id = CurrentUser.get_id()
                if curr_user_id:
                    query = query.filter(or_(Member.user_id == curr_user_id, Member.user_id == None))
            members = query.all()

            upcoming = []
            for m in members:
                if not m.membership_expire_shamsi:
                    continue
                try:
                    delta = days_until_expire(m.membership_expire_shamsi)
                    # Check for 1 day left or today
                    if delta == days_ahead or (days_ahead == 1 and delta == 0):
                        upcoming.append((m, delta))
                except Exception:
                    continue
            return upcoming
        finally:
            session.close()

