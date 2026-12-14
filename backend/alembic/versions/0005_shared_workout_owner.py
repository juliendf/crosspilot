"""Add shared_workouts.owner_id for share ownership (issue #27).

Stores the creator of each public share so they can delete it and so
account deletion purges owned shares. Nullable: shares created before this
migration have no owner (legacy orphan rows, see the 90-day retention note
in the self-hosting documentation). The column is never returned by the
public read path.

Revision ID: 0005
Revises: 0004
Create Date: 2026-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("shared_workouts") as batch_op:
        batch_op.add_column(
            sa.Column("owner_id", sa.String(length=128), nullable=True)
        )
        batch_op.create_index(
            "ix_shared_workouts_owner_id", ["owner_id"], unique=False
        )
        batch_op.create_foreign_key(
            "fk_shared_workouts_owner_id_users",
            "users",
            ["owner_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    # Dropping the column also removes the dependent foreign key on both
    # SQLite (table recreation) and PostgreSQL (DROP COLUMN cascades its
    # constraints), which avoids name-based FK drops that SQLite reflection
    # cannot resolve.
    with op.batch_alter_table("shared_workouts") as batch_op:
        batch_op.drop_index("ix_shared_workouts_owner_id")
        batch_op.drop_column("owner_id")
