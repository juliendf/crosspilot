"""Alembic migration runner.

``run_migrations()`` applies pending Alembic migrations at application start
(called from the FastAPI lifespan). Controlled via ``AUTO_MIGRATE`` (default
true). Skipped for in-memory SQLite, whose schema is created by the test
fixtures instead.
"""

from __future__ import annotations

import logging
import os

from alembic import command
from alembic.config import Config

from db.session import engine

logger = logging.getLogger(__name__)

BACKEND_DIR = os.path.dirname(os.path.dirname(__file__))
ALEMBIC_DIR = os.path.join(BACKEND_DIR, "alembic")
ALEMBIC_INI = os.path.join(BACKEND_DIR, "alembic.ini")


def run_migrations() -> None:
    """Apply all pending Alembic migrations to the configured database.

    Respects the ``AUTO_MIGRATE`` env var (default true). No-op for in-memory
    SQLite databases.
    """
    raw = os.getenv("AUTO_MIGRATE", "true").strip().lower()
    if raw in ("0", "false", "no", "off"):
        logger.info("AUTO_MIGRATE disabled; skipping database migrations")
        return

    url = str(engine.url)
    if url.startswith("sqlite") and (
        url in ("sqlite://", "sqlite:///:memory:") or url == "sqlite://"
    ):
        logger.info("In-memory database detected; skipping Alembic migrations")
        return

    alembic_cfg = Config(ALEMBIC_INI)
    alembic_cfg.set_main_option("script_location", ALEMBIC_DIR)
    logger.info("Running Alembic migrations against %s", engine.url.render_as_string(hide_password=True))
    command.upgrade(alembic_cfg, "head")
