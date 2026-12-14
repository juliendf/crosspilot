"""SQLAlchemy 2.0 declarative models for the 10 Phase-1 tables.

Nested/polymorphic payloads (TimerConfig, TrainingPlan.weeks, feedback
metadata, engagement metrics) are stored in JSON columns so the schema stays
clean and works identically on SQLite and PostgreSQL.

Table map (replaces the Firestore collections of the same purpose):

==========================  =============================================
Table                       Firestore collection
==========================  =============================================
users                       users
workouts                    workouts
shared_workouts             shared_workouts
training_plans              training_plans
training_plan_sessions      training_plans/{id}/sessions
wods                        wods
feedback                    feedback
rate_limits                 rate_limits
rate_limit_windows          rate_limit_windows
regeneration_events         regeneration_events
app_settings                (operator settings: ai_config row)
==========================  =============================================
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    JSON,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    """Timezone-aware UTC timestamp used as column default."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all CrossPilot tables."""


class User(Base):
    """Athlete profile row (Firestore ``users`` document replacement)."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    email: Mapped[Optional[str]] = mapped_column(
        String(320), unique=True, nullable=True, index=True
    )
    # Populated in Phase 2 (local auth); nullable during the Firebase
    # transition so auto-upserted profile rows stay valid.
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    name: Mapped[str] = mapped_column(String(100), default="Athlete")
    fitness_level: Mapped[str] = mapped_column(String(32), default="Intermediate")
    tier: Mapped[str] = mapped_column(String(16), default="free")
    role: Mapped[str] = mapped_column(String(16), default="user")
    beta_approved: Mapped[bool] = mapped_column(Boolean, default=True)
    # Bumped on password change / admin reset so outstanding JWT access
    # tokens (which embed the value as the "tv" claim) stop verifying.
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # age, gender, additional_info, primary_goal, target_race_date,
    # training_days_per_week, preferred_session_duration, current_injuries,
    # movement_restrictions, medical_conditions, hyrox_experience,
    # running_background, strength_background, weakest_station,
    # strongest_station (+ misc client keys).
    profile_json: Mapped[dict] = mapped_column(JSON, default=dict)
    # totalWorkoutsGenerated, loginCount, lastLoginAt, activeDays.
    engagement_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Workout(Base):
    """Saved generated workout (Firestore ``workouts`` replacement)."""

    __tablename__ = "workouts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255))
    markdown_content: Mapped[str] = mapped_column(Text)
    timer_config_json: Mapped[dict] = mapped_column(JSON)
    coach_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    score: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    rating: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    __table_args__ = (
        Index("ix_workouts_user_created", "user_id", "created_at"),
    )


class SharedWorkout(Base):
    """Public share payload with an internal owner reference.

    ``owner_id`` records the creator so they can delete their share and so
    account deletion can purge owned shares; it is nullable because shares
    created before issue #27 have no owner. The identifier is deliberately
    never returned by the public read path — shares stay readable without
    authentication and must not expose account identifiers.
    """

    __tablename__ = "shared_workouts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[Optional[str]] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    workout_json: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )


class TrainingPlan(Base):
    """Training plan (macrocycle) metadata + skeleton."""

    __tablename__ = "training_plans"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    goal: Mapped[str] = mapped_column(String(200))
    target_date: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    weeks_total: Mapped[int] = mapped_column(Integer)
    training_days_per_week: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="active")
    completed_sessions_count: Mapped[int] = mapped_column(Integer, default=0)
    total_sessions_count: Mapped[int] = mapped_column(Integer, default=0)
    # Macrocycle week objects (incl. mirrored session briefs), updated with
    # flag_modified when a session brief changes.
    weeks_json: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )

    __table_args__ = (
        Index("ix_training_plans_user_created", "user_id", "created_at"),
        Index("ix_training_plans_user_status", "user_id", "status"),
    )


class TrainingPlanSession(Base):
    """One mirrored session brief (plan subcollection replacement)."""

    __tablename__ = "training_plan_sessions"

    plan_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("training_plans.id", ondelete="CASCADE"),
        primary_key=True,
    )
    session_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    week_number: Mapped[int] = mapped_column(Integer)
    day: Mapped[int] = mapped_column(Integer)
    phase: Mapped[str] = mapped_column(String(40))
    session_label: Mapped[str] = mapped_column(String(140))
    focus: Mapped[str] = mapped_column(String(80))
    target_duration_minutes: Mapped[int] = mapped_column(Integer)
    intensity: Mapped[str] = mapped_column(String(40))
    brief_description: Mapped[str] = mapped_column(String(220))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    perceived_difficulty: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    completed_at: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    has_workout: Mapped[bool] = mapped_column(Boolean, default=False)
    # Cached GeneratedWorkout dict (kept on the session only, never on the plan).
    workout_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)


class Wod(Base):
    """Daily workout of the day (Firestore ``wods`` replacement)."""

    __tablename__ = "wods"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    date: Mapped[str] = mapped_column(String(10), index=True)
    workout_json: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class Feedback(Base):
    """User feedback entry (Firestore ``feedback`` replacement)."""

    __tablename__ = "feedback"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # No FK: delete_user_data removes feedback rows explicitly, which keeps
    # anonymous feedback retention behaviour identical to Firestore.
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    rating: Mapped[int] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON)
    user_context_json: Mapped[dict] = mapped_column(JSON)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )


class RateLimit(Base):
    """Weekly generation counter keyed by (user, week start)."""

    __tablename__ = "rate_limits"

    user_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    week_start: Mapped[str] = mapped_column(String(10), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class RateLimitWindow(Base):
    """Fixed-window abuse counter keyed by (limiter, user, bucket)."""

    __tablename__ = "rate_limit_windows"

    limiter: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    window_bucket: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class RegenerationEvent(Base):
    """Raw generation/regeneration analytics event."""

    __tablename__ = "regeneration_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(128), index=True)
    user_id: Mapped[str] = mapped_column(String(128), index=True)
    is_regeneration: Mapped[bool] = mapped_column(Boolean)
    attempt_number: Mapped[int] = mapped_column(Integer)
    preset: Mapped[str] = mapped_column(String(100))
    intensity_band: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )

    __table_args__ = (
        Index("ix_regeneration_events_flag_created", "is_regeneration", "created_at"),
        # Business cap for regeneration: one row per (session, user, attempt).
        # Attempt numbers are allocated by insertion, so this partial unique
        # index is what makes the two-regeneration cap atomic under concurrency.
        # It is partial (regenerations only) because initial generations all
        # carry attempt_number 0 and may legitimately be logged more than once
        # for the same client session id.
        Index(
            "uq_regeneration_events_session_attempt",
            "session_id",
            "user_id",
            "attempt_number",
            unique=True,
            sqlite_where=text("is_regeneration"),
            postgresql_where=text("is_regeneration"),
        ),
    )


class RefreshToken(Base):
    """Opaque refresh token (Phase 2, local auth).

    Only the SHA-256 hex digest of the raw token is stored, so a database
    leak cannot be replayed. Rotation on ``/api/auth/refresh`` revokes the
    old row and issues a new one.
    """

    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class AppSetting(Base):
    """Operator-managed application setting (Phase 4).

    The ``ai_config`` row stores the admin AI-provider settings: provider,
    base URL, model, timeout, compatibility flags and the Fernet-encrypted
    API key inside ``value_json``. Plaintext keys are never stored or
    returned; see ``services.ai_settings_service``.
    """

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    updated_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
