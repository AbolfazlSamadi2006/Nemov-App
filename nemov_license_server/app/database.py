"""Database engine setup, schema initialization, and idempotent plan seeding."""

import json
from typing import Generator

from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import DEFAULT_PLAN_SEEDS, PERIOD_CATALOG
from .models import Base, Plan, PlanPrice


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
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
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


def init_db(engine: Engine) -> None:
    """Creates missing tables cleanly on startup."""
    Base.metadata.create_all(bind=engine)


def seed_default_plans(session: Session) -> None:
    """Seeds default bronze/silver/gold plans and prices without overwriting admin edits."""
    for seed in DEFAULT_PLAN_SEEDS:
        plan = session.scalar(select(Plan).where(Plan.code == seed["code"]))
        if plan is None:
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

        for period_code, p_data in seed["prices"].items():
            existing_price = session.scalar(
                select(PlanPrice).where(
                    PlanPrice.plan_id == plan.id,
                    PlanPrice.period_code == period_code,
                )
            )
            if existing_price is None:
                p_meta = PERIOD_CATALOG[period_code]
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
    session.commit()


def iter_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yields a SQLAlchemy session and closes it safely afterward."""
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
