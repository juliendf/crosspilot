"""Alembic environment for CrossPilot.

The database URL always comes from the centralized settings
(``DATABASE_URL`` env var via ``config.get_settings()``), never from
alembic.ini. Target metadata is imported from :mod:`db.models`.
"""

from __future__ import annotations

import os
import sys

from alembic import context
from sqlalchemy import pool

# Make the backend package importable regardless of the caller's cwd.
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from config import get_settings  # noqa: E402
from db.models import Base  # noqa: E402

config = context.config

# Interpret the config file for Python logging when invoked via the CLI.
if config.config_file_name is not None:
    from logging.config import fileConfig

    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url() -> str:
    """Resolve the database URL from centralized settings."""
    override = os.getenv("DATABASE_URL", "").strip()
    return override or get_settings().database_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (emit SQL to stdout)."""
    url = _database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode (direct DB connection)."""
    from sqlalchemy import engine_from_config

    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _database_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # Batch mode so SQLite can ALTER existing tables in later phases.
            render_as_batch=connection.dialect.name == "sqlite",
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
