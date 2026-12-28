"""SQLAlchemy 2.0 database engine and session management.

Defaults to SQLite (WAL mode) for single-node simplicity while staying portable to PostgreSQL.
"""

from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""


def create_db_engine(database_url: str) -> Engine:
    kwargs: dict[str, Any] = {"future": True}
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in database_url:
            kwargs["poolclass"] = StaticPool

    engine = create_engine(database_url, **kwargs)

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            if ":memory:" not in database_url:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _ensure_sqlite_columns(engine: Engine) -> None:
    """Safely add newly introduced nullable columns on existing SQLite databases."""
    if not str(engine.url).startswith("sqlite"):
        return

    additions: dict[str, list[tuple[str, str]]] = {
        "tasks": [
            ("order_index", "FLOAT"),
        ],
        "projects": [
            ("workspace_id", "VARCHAR(128)"),
            ("space_id", "VARCHAR(128)"),
            ("folder_id", "VARCHAR(128)"),
        ],
        "ai_recommendations": [
            ("section", "VARCHAR(24) NOT NULL DEFAULT 'tasks'"),
            ("associated_habit_id", "VARCHAR(36)"),
            ("associated_learning_topic_id", "VARCHAR(36)"),
        ],
    }

    with engine.begin() as conn:
        for table_name, cols in additions.items():
            rows = conn.exec_driver_sql(f"PRAGMA table_info({table_name})").fetchall()
            if not rows:
                continue
            existing = {str(r[1]) for r in rows}
            for col_name, col_type in cols:
                if col_name not in existing:
                    conn.exec_driver_sql(
                        f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"
                    )


def init_db(engine: Engine) -> None:
    # Ensure models are imported before metadata creation.
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns(engine)


def yield_session(factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    session = factory()
    try:
        yield session
    finally:
        session.close()
