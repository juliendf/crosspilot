"""Initial schema: the 10 Phase-1 tables.

Revision ID: 0001
Revises:
Create Date: 2026-01-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("fitness_level", sa.String(length=32), nullable=False),
        sa.Column("tier", sa.String(length=16), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("beta_approved", sa.Boolean(), nullable=False),
        sa.Column("profile_json", sa.JSON(), nullable=False),
        sa.Column("engagement_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "workouts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=128),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("markdown_content", sa.Text(), nullable=False),
        sa.Column("timer_config_json", sa.JSON(), nullable=False),
        sa.Column("coach_notes", sa.Text(), nullable=True),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("completed_at", sa.String(length=64), nullable=True),
        sa.Column("score", sa.String(length=255), nullable=True),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_workouts_user_id"), "workouts", ["user_id"], unique=False)
    op.create_index(
        "ix_workouts_user_created", "workouts", ["user_id", "created_at"], unique=False
    )

    op.create_table(
        "shared_workouts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("workout_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "training_plans",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=128),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("goal", sa.String(length=200), nullable=False),
        sa.Column("target_date", sa.String(length=64), nullable=True),
        sa.Column("weeks_total", sa.Integer(), nullable=False),
        sa.Column("training_days_per_week", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("completed_sessions_count", sa.Integer(), nullable=False),
        sa.Column("total_sessions_count", sa.Integer(), nullable=False),
        sa.Column("weeks_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_training_plans_user_id"), "training_plans", ["user_id"], unique=False
    )
    op.create_index(
        "ix_training_plans_user_created",
        "training_plans",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_training_plans_user_status",
        "training_plans",
        ["user_id", "status"],
        unique=False,
    )

    op.create_table(
        "training_plan_sessions",
        sa.Column(
            "plan_id",
            sa.String(length=64),
            sa.ForeignKey("training_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("session_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("week_number", sa.Integer(), nullable=False),
        sa.Column("day", sa.Integer(), nullable=False),
        sa.Column("phase", sa.String(length=40), nullable=False),
        sa.Column("session_label", sa.String(length=140), nullable=False),
        sa.Column("focus", sa.String(length=80), nullable=False),
        sa.Column("target_duration_minutes", sa.Integer(), nullable=False),
        sa.Column("intensity", sa.String(length=40), nullable=False),
        sa.Column("brief_description", sa.String(length=220), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("perceived_difficulty", sa.String(length=32), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.String(length=64), nullable=True),
        sa.Column("has_workout", sa.Boolean(), nullable=False),
        sa.Column("workout_json", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("plan_id", "session_id"),
    )
    op.create_index(
        op.f("ix_training_plan_sessions_user_id"),
        "training_plan_sessions",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "wods",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("date", sa.String(length=10), nullable=False),
        sa.Column("workout_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_wods_date"), "wods", ["date"], unique=False)

    op.create_table(
        "feedback",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("user_context_json", sa.JSON(), nullable=False),
        sa.Column("read", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_feedback_user_id"), "feedback", ["user_id"], unique=False)
    op.create_index(
        op.f("ix_feedback_created_at"), "feedback", ["created_at"], unique=False
    )

    op.create_table(
        "rate_limits",
        sa.Column("user_id", sa.String(length=256), nullable=False),
        sa.Column("week_start", sa.String(length=10), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "week_start"),
    )

    op.create_table(
        "rate_limit_windows",
        sa.Column("limiter", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=256), nullable=False),
        sa.Column("window_bucket", sa.BigInteger(), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("limiter", "user_id", "window_bucket"),
    )
    op.create_index(
        op.f("ix_rate_limit_windows_window_end"),
        "rate_limit_windows",
        ["window_end"],
        unique=False,
    )

    op.create_table(
        "regeneration_events",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("is_regeneration", sa.Boolean(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("preset", sa.String(length=100), nullable=False),
        sa.Column("intensity_band", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_regeneration_events_session_id"),
        "regeneration_events",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_regeneration_events_user_id"),
        "regeneration_events",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_regeneration_events_flag_created",
        "regeneration_events",
        ["is_regeneration", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("regeneration_events")
    op.drop_table("rate_limit_windows")
    op.drop_table("rate_limits")
    op.drop_table("feedback")
    op.drop_table("wods")
    op.drop_table("training_plan_sessions")
    op.drop_table("training_plans")
    op.drop_table("shared_workouts")
    op.drop_table("workouts")
    op.drop_table("users")
