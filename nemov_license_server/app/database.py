"""Database engine setup, schema initialization, and idempotent plan seeding."""

from contextlib import contextmanager
import json
import threading
from typing import Generator

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import DEFAULT_PLAN_SEEDS, PERIOD_CATALOG
from .models import Base, Plan, PlanPrice

_PG_STARTUP_LOCK_ID = 8842101
_STARTUP_LOCK_TLS = threading.local()
_LOCAL_STARTUP_LOCK = threading.RLock()


def normalize_database_url(raw_url: str) -> str:
    """Normalizes PostgreSQL connection strings for SQLAlchemy + psycopg3."""
    url = (raw_url or "").strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def build_engine(database_url: str) -> Engine:
    """Creates a SQLAlchemy Engine tuned for either PostgreSQL or local SQLite."""
    url = normalize_database_url(database_url)
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False, "timeout": 15.0}}
        if url.endswith(":memory:") or ":///:memory:" in url:
            kwargs["poolclass"] = StaticPool
        engine = create_engine(url, **kwargs)

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn, _connection_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            if not url.endswith(":memory:"):
                cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

        return engine

    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=10)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Returns a configured SQLAlchemy sessionmaker."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@contextmanager
def startup_lock(engine: Engine) -> Generator[None, None, None]:
    """Serializes multi-worker schema creation and plan seeding on PostgreSQL (re-entrant per thread)."""
    if engine.dialect.name == "postgresql":
        depth = getattr(_STARTUP_LOCK_TLS, "pg_lock_depth", 0)
        if depth > 0:
            _STARTUP_LOCK_TLS.pg_lock_depth = depth + 1
            try:
                yield
            finally:
                _STARTUP_LOCK_TLS.pg_lock_depth = depth
            return

        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("SELECT pg_advisory_lock(:lock_id)"), {"lock_id": _PG_STARTUP_LOCK_ID})
            _STARTUP_LOCK_TLS.pg_lock_depth = 1
            try:
                yield
            finally:
                _STARTUP_LOCK_TLS.pg_lock_depth = 0
                try:
                    conn.execute(text("SELECT pg_advisory_unlock(:lock_id)"), {"lock_id": _PG_STARTUP_LOCK_ID})
                except Exception:
                    pass
        return
    with _LOCAL_STARTUP_LOCK:
        yield


def _ensure_payment_discount_columns(engine: Engine) -> None:
    """Idempotently adds optional discount metadata columns to existing `payments` tables."""
    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("ALTER TABLE payments ADD COLUMN IF NOT EXISTS discount_code VARCHAR(64)"))
            conn.execute(text("ALTER TABLE payments ADD COLUMN IF NOT EXISTS original_amount_toman INTEGER"))
            conn.execute(text("ALTER TABLE payments ADD COLUMN IF NOT EXISTS discount_amount_toman INTEGER NOT NULL DEFAULT 0"))
        elif engine.dialect.name == "sqlite":
            rows = conn.execute(text("PRAGMA table_info(payments)")).fetchall()
            cols = {r[1] for r in rows}
            if "discount_code" not in cols:
                conn.execute(text("ALTER TABLE payments ADD COLUMN discount_code VARCHAR(64)"))
            if "original_amount_toman" not in cols:
                conn.execute(text("ALTER TABLE payments ADD COLUMN original_amount_toman INTEGER"))
            if "discount_amount_toman" not in cols:
                conn.execute(text("ALTER TABLE payments ADD COLUMN discount_amount_toman INTEGER NOT NULL DEFAULT 0"))


def init_db(engine: Engine) -> None:
    """Creates missing tables cleanly on startup without multi-worker race failures."""
    with startup_lock(engine):
        try:
            Base.metadata.create_all(bind=engine, checkfirst=True)
        except IntegrityError:
            pass
        try:
            _ensure_payment_discount_columns(engine)
        except Exception:
            pass


def seed_default_plans(session: Session) -> None:
    """Seeds default bronze/silver/gold plans and prices idempotently without overwriting admin edits."""
    for seed in DEFAULT_PLAN_SEEDS:
        plan = session.scalar(select(Plan).where(Plan.code == seed["code"]))
        if plan is None:
            try:
                with session.begin_nested():
                    plan = Plan(
                        code=seed["code"],
                        title_fa=seed["title_fa"],
                        description_fa=seed["description_fa"],
                        star_color=seed["star_color"],
                        max_devices=seed["max_devices"],
                        features_json=json.dumps(seed["features"], ensure_ascii=False, sort_keys=True),
                        sort_order=seed["sort_order"],
                        is_active=True,
                    )
                    session.add(plan)
                    session.flush()
            except IntegrityError:
                plan = session.scalar(select(Plan).where(Plan.code == seed["code"]))
                if plan is None:
                    raise

        # Idempotently enable sms_panel on all existing plans without overwriting admin edits.
        if plan.features_json:
            try:
                existing_features = json.loads(plan.features_json)
            except (TypeError, json.JSONDecodeError):
                existing_features = None
            if isinstance(existing_features, dict) and existing_features.get("sms_panel") is not True:
                existing_features["sms_panel"] = True
                plan.features_json = json.dumps(existing_features, ensure_ascii=False, sort_keys=True)
                session.flush()

        for period_code, p_data in seed["prices"].items():
            existing_price = session.scalar(
                select(PlanPrice).where(
                    PlanPrice.plan_id == plan.id,
                    PlanPrice.period_code == period_code,
                )
            )
            if existing_price is None:
                p_meta = PERIOD_CATALOG[period_code]
                try:
                    with session.begin_nested():
                        session.add(
                            PlanPrice(
                                plan_id=plan.id,
                                period_code=period_code,
                                title_fa=p_meta["title_fa"],
                                duration_days=p_meta["duration_days"],
                                price_toman=p_data["price_toman"],
                                discount_percent=p_data["discount_percent"],
                                badge_text=p_data["badge_text"],
                                is_active=True,
                            )
                        )
                        session.flush()
                except IntegrityError:
                    pass
    session.commit()


def iter_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yields a SQLAlchemy session and closes it safely afterward."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
