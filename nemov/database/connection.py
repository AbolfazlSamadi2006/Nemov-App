from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, scoped_session
import config
from nemov.models.database_models import Base

engine = create_engine(config.DATABASE_URI, echo=False, connect_args={"check_same_thread": False})
SessionLocal = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False))


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _connection_record):
    """Enables SQLite WAL mode for fast, concurrent, power-cut resilient writes."""
    try:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=5000;")
        cursor.close()
    except Exception:
        pass


def checkpoint_wal(mode: str = "PASSIVE") -> bool:
    """Flushes SQLite WAL frames cleanly back into the main database file."""
    allowed_modes = {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}
    safe_mode = mode.upper() if isinstance(mode, str) and mode.upper() in allowed_modes else "PASSIVE"
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql(f"PRAGMA wal_checkpoint({safe_mode});")
        return True
    except Exception:
        return False


_session_has_changes = False
_local_has_changes = False

def mark_data_changed():
    global _session_has_changes, _local_has_changes
    _session_has_changes = True
    _local_has_changes = True

def reset_data_changed():
    global _session_has_changes
    _session_has_changes = False

def has_data_changed() -> bool:
    return _session_has_changes

def reset_local_data_changed():
    global _local_has_changes
    _local_has_changes = False

def has_local_data_changed() -> bool:
    return _local_has_changes

def get_session():
    """Returns a new SQLAlchemy session."""
    return SessionLocal()

def check_and_migrate_db():
    """Checks and migrates new columns for existing SQLite database files."""
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    if "members" in inspector.get_table_names():
        columns = [c["name"] for c in inspector.get_columns("members")]
        with engine.connect() as conn:
            if "registration_date_shamsi" not in columns:
                conn.execute(text("ALTER TABLE members ADD COLUMN registration_date_shamsi VARCHAR(10);"))
            if "insurance_date_shamsi" not in columns:
                conn.execute(text("ALTER TABLE members ADD COLUMN insurance_date_shamsi VARCHAR(10);"))
            if "tuition_fee" not in columns:
                conn.execute(text("ALTER TABLE members ADD COLUMN tuition_fee FLOAT;"))
            if "job" not in columns:
                conn.execute(text("ALTER TABLE members ADD COLUMN job VARCHAR(100);"))
            if "activity_level" not in columns:
                conn.execute(text("ALTER TABLE members ADD COLUMN activity_level VARCHAR(30) DEFAULT 'moderately_active';"))
            conn.commit()

    if "physical_assessments" in inspector.get_table_names():
        pa_columns = [c["name"] for c in inspector.get_columns("physical_assessments")]
        with engine.connect() as conn:
            if "height_cm" not in pa_columns:
                conn.execute(text("ALTER TABLE physical_assessments ADD COLUMN height_cm FLOAT;"))
            if "neck_circ" not in pa_columns:
                conn.execute(text("ALTER TABLE physical_assessments ADD COLUMN neck_circ FLOAT;"))
            if "abdomen_circ" not in pa_columns:
                conn.execute(text("ALTER TABLE physical_assessments ADD COLUMN abdomen_circ FLOAT;"))
            if "hip_circ" not in pa_columns:
                conn.execute(text("ALTER TABLE physical_assessments ADD COLUMN hip_circ FLOAT;"))
            if "bmr" not in pa_columns:
                conn.execute(text("ALTER TABLE physical_assessments ADD COLUMN bmr FLOAT;"))
            if "tdee" not in pa_columns:
                conn.execute(text("ALTER TABLE physical_assessments ADD COLUMN tdee FLOAT;"))
            for _pa_col in (
                "right_shoulder_circ",
                "left_shoulder_circ",
                "right_arm_circ",
                "left_arm_circ",
                "right_forearm_circ",
                "left_forearm_circ",
                "right_thigh_circ",
                "left_thigh_circ",
                "right_calf_circ",
                "left_calf_circ",
            ):
                if _pa_col not in pa_columns:
                    conn.execute(text(f"ALTER TABLE physical_assessments ADD COLUMN {_pa_col} FLOAT;"))
            conn.commit()

    if "users" in inspector.get_table_names():
        u_columns = [c["name"] for c in inspector.get_columns("users")]
        with engine.connect() as conn:
            if "first_name" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN first_name VARCHAR(50);"))
            if "last_name" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN last_name VARCHAR(50);"))
            if "phone" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN phone VARCHAR(20);"))
            if "birth_date_shamsi" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN birth_date_shamsi VARCHAR(10);"))
            if "photo_path" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN photo_path VARCHAR(255);"))
            if "recovery_code" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN recovery_code VARCHAR(100);"))
            if "email" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN email VARCHAR(120);"))
            if "plain_password" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN plain_password VARCHAR(100);"))
            if "gender" not in u_columns:
                conn.execute(text("ALTER TABLE users ADD COLUMN gender VARCHAR(10) DEFAULT 'male';"))
            conn.commit()

    if "exercises" in inspector.get_table_names():
        ex_columns = [c["name"] for c in inspector.get_columns("exercises")]
        with engine.connect() as conn:
            if "video_url" not in ex_columns:
                conn.execute(text("ALTER TABLE exercises ADD COLUMN video_url VARCHAR(500);"))
            if "is_corrective" not in ex_columns:
                conn.execute(text("ALTER TABLE exercises ADD COLUMN is_corrective BOOLEAN DEFAULT 0;"))
            if "thumbnail_path" not in ex_columns:
                conn.execute(text("ALTER TABLE exercises ADD COLUMN thumbnail_path VARCHAR(500);"))
            if "video_cloud_url" not in ex_columns:
                conn.execute(text("ALTER TABLE exercises ADD COLUMN video_cloud_url VARCHAR(500);"))
            if "is_custom" not in ex_columns:
                conn.execute(text("ALTER TABLE exercises ADD COLUMN is_custom BOOLEAN DEFAULT 0;"))
            if "is_unlisted" not in ex_columns:
                conn.execute(text("ALTER TABLE exercises ADD COLUMN is_unlisted BOOLEAN DEFAULT 0;"))
            if "updated_at" not in ex_columns:
                conn.execute(text("ALTER TABLE exercises ADD COLUMN updated_at DATETIME;"))
            conn.commit()

    if "food_items" in inspector.get_table_names():
        fi_columns = [c["name"] for c in inspector.get_columns("food_items")]
        with engine.connect() as conn:
            if "is_unlisted" not in fi_columns:
                conn.execute(text("ALTER TABLE food_items ADD COLUMN is_unlisted BOOLEAN DEFAULT 0;"))
            conn.commit()

    if "workout_exercises" in inspector.get_table_names():
        we_columns = [c["name"] for c in inspector.get_columns("workout_exercises")]
        with engine.connect() as conn:
            if "custom_exercise_name" not in we_columns:
                conn.execute(text("ALTER TABLE workout_exercises ADD COLUMN custom_exercise_name VARCHAR(100);"))
            if "set_type" not in we_columns:
                conn.execute(text("ALTER TABLE workout_exercises ADD COLUMN set_type VARCHAR(30) DEFAULT 'single';"))
            conn.commit()

    if "meal_items" in inspector.get_table_names():
        mi_columns = [c["name"] for c in inspector.get_columns("meal_items")]
        with engine.connect() as conn:
            if "custom_food_name" not in mi_columns:
                conn.execute(text("ALTER TABLE meal_items ADD COLUMN custom_food_name VARCHAR(100);"))
            conn.commit()

    if "meal_plans" in inspector.get_table_names():
        mp_columns = [c["name"] for c in inspector.get_columns("meal_plans")]
        with engine.connect() as conn:
            if "notes" not in mp_columns:
                conn.execute(text("ALTER TABLE meal_plans ADD COLUMN notes TEXT;"))
            conn.commit()

    if "nutrition_plans" in inspector.get_table_names():
        np_columns = [c["name"] for c in inspector.get_columns("nutrition_plans")]
        with engine.connect() as conn:
            if "water_target_liters" not in np_columns:
                conn.execute(text("ALTER TABLE nutrition_plans ADD COLUMN water_target_liters FLOAT;"))
            conn.commit()

    if "members" in inspector.get_table_names():
        m_columns = [c["name"] for c in inspector.get_columns("members")]
        with engine.connect() as conn:
            if "export_folder_path" not in m_columns:
                conn.execute(text("ALTER TABLE members ADD COLUMN export_folder_path VARCHAR(500);"))
            if "sync_uid" not in m_columns:
                conn.execute(text("ALTER TABLE members ADD COLUMN sync_uid VARCHAR(64);"))
            if "updated_at" not in m_columns:
                conn.execute(text("ALTER TABLE members ADD COLUMN updated_at DATETIME;"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_members_sync_uid ON members (sync_uid);"))
            conn.commit()

    if "health_records" in inspector.get_table_names():
        hr_columns = [c["name"] for c in inspector.get_columns("health_records")]
        with engine.connect() as conn:
            if "has_allergy" not in hr_columns:
                conn.execute(text("ALTER TABLE health_records ADD COLUMN has_allergy BOOLEAN DEFAULT 0;"))
            if "has_medication_restriction" not in hr_columns:
                conn.execute(text("ALTER TABLE health_records ADD COLUMN has_medication_restriction BOOLEAN DEFAULT 0;"))
            if "allergy_details" not in hr_columns:
                conn.execute(text("ALTER TABLE health_records ADD COLUMN allergy_details TEXT;"))
            if "medication_restriction_details" not in hr_columns:
                conn.execute(text("ALTER TABLE health_records ADD COLUMN medication_restriction_details TEXT;"))
            if "medical_conditions_json" not in hr_columns:
                conn.execute(text("ALTER TABLE health_records ADD COLUMN medical_conditions_json TEXT;"))
            if "members" in inspector.get_table_names():
                conn.execute(text("DELETE FROM health_records WHERE member_id NOT IN (SELECT id FROM members);"))
            conn.commit()

    # Automatically seed initial tuition records from existing members if empty
    if "tuition_payments" in inspector.get_table_names():
        from nemov.models.database_models import TuitionPayment, Member
        session = SessionLocal()
        try:
            if session.query(TuitionPayment).count() == 0:
                members_with_fee = session.query(Member).filter(Member.tuition_fee > 0).all()
                for m in members_with_fee:
                    pay_date = m.membership_start_shamsi or m.registration_date_shamsi or "1405/01/01"
                    tp = TuitionPayment(
                        member_id=m.id,
                        user_id=m.user_id,
                        amount=float(m.tuition_fee),
                        payment_date_shamsi=pay_date,
                        payment_type="شهریه دوره ماهانه",
                        notes="ثبت خودکار از سوابق عضو"
                    )
                    session.add(tp)
                session.commit()
        except Exception:
            session.rollback()
        finally:
            session.close()

    # Automatically migrate legacy workers.dev URLs in exercises table to official storage domain
    if "exercises" in inspector.get_table_names():
        target_domain = config.DEFAULT_CLOUD_BACKUP_URL.replace("https://", "").replace("http://", "").rstrip("/")
        with engine.connect() as conn:
            conn.execute(text(
                f"UPDATE exercises SET video_url = REPLACE(video_url, 'gymassistantbackup.a-samadi2006.workers.dev', '{target_domain}') "
                "WHERE video_url LIKE '%workers.dev%';"
            ))
            conn.execute(text(
                f"UPDATE exercises SET video_cloud_url = REPLACE(video_cloud_url, 'gymassistantbackup.a-samadi2006.workers.dev', '{target_domain}') "
                "WHERE video_cloud_url LIKE '%workers.dev%';"
            ))
            conn.execute(text(
                f"UPDATE exercises SET video_url = REPLACE(video_url, 'storage.gymassistantapp.ir', '{target_domain}') "
                "WHERE video_url LIKE '%storage.gymassistantapp.ir%';"
            ))
            conn.execute(text(
                f"UPDATE exercises SET video_cloud_url = REPLACE(video_cloud_url, 'storage.gymassistantapp.ir', '{target_domain}') "
                "WHERE video_cloud_url LIKE '%storage.gymassistantapp.ir%';"
            ))
            conn.commit()

    # Sync curated Nemov v2 exercise catalog (idempotent via system_settings flag)
    try:
        from nemov.database.exercise_catalog_sync import sync_exercise_catalog_v2
        sync_exercise_catalog_v2(engine, SessionLocal)
    except Exception:
        pass

    # Idempotently create unified local SMS log table (used for history & duplicate detection)
    from nemov.models.database_models import SmsLog, DeletedMemberSync, Member
    SmsLog.__table__.create(bind=engine, checkfirst=True)
    DeletedMemberSync.__table__.create(bind=engine, checkfirst=True)

    # Backfill sync_uid and updated_at for existing members missing sync_uid
    if "members" in inspector.get_table_names():
        import uuid
        from datetime import datetime, timezone

        session = SessionLocal()
        try:
            empty_members = session.query(Member).filter(
                (Member.sync_uid.is_(None)) | (Member.sync_uid == "")
            ).all()
            if empty_members:
                now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
                for m in empty_members:
                    m.sync_uid = uuid.uuid4().hex
                    if m.updated_at is None:
                        m.updated_at = now_utc
                session.commit()
        except Exception:
            session.rollback()
        finally:
            session.close()




def init_db():
    """Creates database tables and seeds initial default data if needed."""
    Base.metadata.create_all(bind=engine)
    check_and_migrate_db()
    
    # Import and run seed data initialization
    from nemov.database.seed_data import seed_initial_data
    session = SessionLocal()
    try:
        seed_initial_data(session)
    finally:
        session.close()
