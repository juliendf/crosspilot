"""Engine and session factory for the SQLAlchemy storage layer.

The engine is built once from ``get_settings().database_url``:

* SQLite (default, self-hosted): the parent directory of a file-backed
  database is created automatically, ``check_same_thread=False`` allows the
  sync engine to be used from worker threads, ``StaticPool`` is used for
  ``:memory:`` databases so every session shares one connection, and a
  connect listener applies the WAL / foreign_keys / busy_timeout pragmas.
* PostgreSQL (optional): plain URL connection via psycopg 3.
"""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from config import get_settings

logger = logging.getLogger(__name__)


def _is_sqlite(url: str) -> bool:
    return url.strip().lower().startswith("sqlite")


def _is_memory_sqlite(url: str) -> bool:
    return url.strip() in ("sqlite://", "sqlite:///:memory:")


def _ensure_sqlite_parent_dir(url: str) -> None:
    """Create the parent directory of a file-backed SQLite database."""
    if _is_memory_sqlite(url):
        return
    # SQLAlchemy make_url resolves 3 slashes (sqlite:///data/x.db -> "data/x.db")
    # vs 4 slashes (sqlite:////data/x.db -> "/data/x.db") accurately.
    path = make_url(url).database
    if not path or path == ":memory:":
        return
    parent = os.path.dirname(path)
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError as exc:
            # The URL may target a container-only path (e.g. /data on the
            # host). Let the connect step surface the real failure instead
            # of aborting at import time.
            logger.warning(
                "Could not create parent directory %s for SQLite database: %s",
                parent,
                exc,
            )


def _create_engine_from_url(url: str) -> Engine:
    """Build the SQLAlchemy engine for ``url`` with SQLite pragmas attached."""
    connect_args: dict = {}
    engine_kwargs: dict = {}

    if _is_sqlite(url):
        _ensure_sqlite_parent_dir(url)
        connect_args["check_same_thread"] = False
        if _is_memory_sqlite(url):
            # A single shared in-memory connection so all sessions see the
            # same data (used by the test suite).
            engine_kwargs["poolclass"] = StaticPool
    else:
        engine_kwargs["pool_pre_ping"] = True

    engine = create_engine(
        url,
        connect_args=connect_args,
        future=True,
        **engine_kwargs,
    )

    if _is_sqlite(url):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            if not _is_memory_sqlite(url):
                # WAL is meaningless for :memory: databases.
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


def build_engine(database_url: str | None = None) -> Engine:
    """Build (and register) the process-wide engine.

    Args:
        database_url: Optional override; defaults to the configured setting.

    Returns:
        The SQLAlchemy Engine. Also stored in :data:`engine`.
    """
    url = database_url or get_settings().database_url
    new_engine = _create_engine_from_url(url)
    global engine
    engine = new_engine
    if "SessionLocal" in globals():
        SessionLocal.configure(bind=new_engine)
    return new_engine


engine: Engine = build_engine()

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    future=True,
)


@contextmanager
def get_db_session() -> Iterator[Session]:
    """Provide a transactional scope; commit on success, rollback on error."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_connection() -> None:
    """Raise if the database is unreachable (used by /readyz)."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
