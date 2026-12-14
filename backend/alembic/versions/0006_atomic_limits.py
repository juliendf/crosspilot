"""Make the regeneration cap atomic (issue #25).

Adds a partial unique index on ``regeneration_events(session_id, user_id,
attempt_number)`` restricted to regeneration rows (``is_regeneration`` true).
Attempt numbers are now allocated by inserting the event before the AI call,
so the index is the enforcement point: a concurrent request that loses the
insert race observes an ``IntegrityError`` and is rejected with 429 instead
of exceeding the two-regeneration cap.

Initial generations are excluded from the index: every one of them carries
``attempt_number = 0`` and the same client ``session_id`` may legitimately be
logged more than once, so only regenerations must be unique.

Existing databases may already contain duplicate regeneration rows produced
by the pre-fix race. They are deduplicated (lowest ``id`` per
``session_id, user_id, attempt_number`` is kept) before the index is created.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-14
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEX_NAME = "uq_regeneration_events_session_attempt"


def upgrade() -> None:
    # Keep one row per (session_id, user_id, attempt_number) among regenerations
    # before the unique index is created. Portable SQLite/PostgreSQL SQL.
    op.execute(
        sa.text(
            "DELETE FROM regeneration_events "
            "WHERE is_regeneration "
            "AND id NOT IN ("
            "    SELECT MIN(id) FROM regeneration_events "
            "    WHERE is_regeneration "
            "    GROUP BY session_id, user_id, attempt_number"
            ")"
        )
    )
    op.create_index(
        _INDEX_NAME,
        "regeneration_events",
        ["session_id", "user_id", "attempt_number"],
        unique=True,
        sqlite_where=sa.text("is_regeneration"),
        postgresql_where=sa.text("is_regeneration"),
    )


def downgrade() -> None:
    op.drop_index(_INDEX_NAME, table_name="regeneration_events")
