"""Add retention-cleanup indexes (issue #29).

Batched retention deletes filter on the column each rule prunes by, so the
following single-column indexes keep the batched ``SELECT ... LIMIT`` cheap as
the tables grow:

- refresh_tokens.expires_at (expired token pruning)
- refresh_tokens.revoked_at (revoked token pruning — an OR of the two
  predicates cannot use both indexes, so each pass gets its own)
- regeneration_events.created_at (90-day analytics pruning)
- shared_workouts.created_at (legacy orphan share pruning)
- rate_limit_windows.window_end is already indexed (ix_rate_limit_windows_window_end)

Creation and removal are guarded with an inspector check so the migration is
idempotent: databases whose schema was bootstrapped by
``Base.metadata.create_all`` (with the new model indexes) instead of Alembic
skip the already-existing indexes instead of failing.

Revision ID: 0007
Revises: 0006
Create Date: 2026-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, index name, indexed column) triples added by this migration.
_INDEXES: tuple[tuple[str, str, str], ...] = (
    ("refresh_tokens", "ix_refresh_tokens_expires_at", "expires_at"),
    ("refresh_tokens", "ix_refresh_tokens_revoked_at", "revoked_at"),
    ("regeneration_events", "ix_regeneration_events_created_at", "created_at"),
    ("shared_workouts", "ix_shared_workouts_created_at", "created_at"),
)


def _existing_index_names(table: str) -> set[str]:
    """Return the index names present on ``table``.

    The check makes the migration safe to re-run against a database where an
    operator already applied the same index manually (or bootstrapped the
    schema from ``Base.metadata.create_all``): the index is skipped instead of
    aborting the upgrade. Note there is a small read-then-create race if two
    migrations run at the same instant; do not run Alembic concurrently.
    """
    inspector = sa.inspect(op.get_bind())
    return {ix["name"] for ix in inspector.get_indexes(table)}


def upgrade() -> None:
    for table, index_name, column in _INDEXES:
        if index_name not in _existing_index_names(table):
            op.create_index(index_name, table, [column])


def downgrade() -> None:
    for table, index_name, _column in _INDEXES:
        if index_name in _existing_index_names(table):
            op.drop_index(index_name, table_name=table)
