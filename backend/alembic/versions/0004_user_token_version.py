"""Add users.token_version for access-token invalidation (issue #20).

Embeds an integer "tv" claim in JWT access tokens; the value is stored per
user and bumped on password change / admin reset, so outstanding access
tokens stop verifying immediately. Combined with the user-existence check in
the auth middleware, deleted users can no longer replay an unexpired token.

Revision ID: 0004
Revises: 0003
Create Date: 2026-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "token_version",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "token_version")
