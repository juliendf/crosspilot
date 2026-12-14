"""SQLAlchemy-backed storage service (replaces the former Firestore service).

Public function names, parameter lists and return shapes match the
pre-migration service exactly so route contracts are unchanged.
Training-plan functions live in :mod:`services.storage_training_plans` and
are re-exported here so callers can use ``services.storage_service.*`` only.

Conventions preserved from the Firestore implementation:

* User profile dicts are flat: core columns plus every ``profile_json`` key
  plus ``engagement_metrics`` (the ``engagement_json`` payload) plus ``id``.
* Workout dicts use the camelCase API keys (``markdownContent``,
  ``timerConfig``, ``coachNotes``...) with ``createdAt`` as an ISO string.
* ``shared_workouts`` rows record an internal ``owner_id`` for ownership
  checks and account-deletion purge; it is never returned by the public
  read path.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm.attributes import flag_modified

from db.models import (
    Feedback,
    RateLimit,
    RateLimitWindow,
    RegenerationEvent,
    SharedWorkout,
    User,
    Workout,
)
from db.session import get_db_session
from services.storage_helpers import (
    ensure_user_exists,
    iso_to_local_date,
    iso_utc,
    local_now,
    local_today,
    utc_now,
)
from models.workout import GeneratedWorkout
from services.storage_content import (  # noqa: F401  (re-exported)
    create_shared_workout,
    delete_feedback_service,
    delete_shared_workout,
    delete_wod_service,
    get_all_feedback,
    get_recent_wods,
    get_shared_workout,
    get_wod_by_date,
    save_feedback,
    save_wod,
)
from services.storage_training_plans import (  # noqa: F401  (re-exported)
    DEFAULT_TRAINING_PLANS_LIST_LIMIT,
    MAX_TRAINING_PLANS_LIST_LIMIT,
    TRAINING_PLAN_STATUS_ACTIVE,
    ActivePlanLimitReached,
    count_active_training_plans,
    delete_training_plan,
    get_training_plan,
    get_training_plan_session,
    list_regeneration_events_by_session,
    list_training_plan_sessions,
    list_user_training_plans,
    release_regeneration_attempt,
    reserve_regeneration_attempt,
    save_training_plan,
    update_training_plan_session,
)

logger = logging.getLogger(__name__)

# User-profile keys stored in dedicated columns. Everything else written
# through update_user_profile lands in profile_json and is flattened back
# out by the read helpers.
_PROFILE_COLUMN_KEYS = frozenset({
    "name",
    "fitness_level",
    "tier",
    "role",
    "beta_approved",
    "email",
    "password_hash",
})
_IGNORED_PROFILE_KEYS = frozenset({"id", "engagement_metrics"})


def is_safe_document_id(value: object) -> bool:
    """Return True when the value can be used as a storage identifier.

    Keeps the original validation (no path separator, bounded length) that
    guards against unexpected characters in client-supplied IDs.
    """
    return bool(value) and isinstance(value, str) and "/" not in value and len(value) <= 1500


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

_ensure_user_exists = ensure_user_exists


def _user_to_dict(user: User) -> dict:
    """Serialize a user row into the flat Firestore-era profile shape."""
    # Start from profile_json so dedicated SQL columns always take precedence.
    data: dict = dict(user.profile_json or {})
    data.update({
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "fitness_level": user.fitness_level,
        "tier": user.tier,
        "role": user.role,
        "beta_approved": user.beta_approved,
        "engagement_metrics": dict(user.engagement_json or {}),
    })
    return data


def get_user_profile(user_id: str) -> dict:
    """Retrieve the user's profile; ``{}`` when the user does not exist."""
    try:
        with get_db_session() as session:
            user = session.get(User, user_id)
            if user is None:
                return {}
            return _user_to_dict(user)
    except Exception as exc:
        logger.exception("Error getting user profile for %s", user_id)
        raise exc


def update_user_profile(user_id: str, profile_data: dict) -> dict:
    """Upsert the user's profile, splitting known columns from profile JSON.

    Returns the passed ``profile_data`` dict, matching the previous contract.
    """
    try:
        with get_db_session() as session:
            user = session.get(User, user_id)
            if user is None:
                user = User(id=user_id)
                session.add(user)

            profile_json = dict(user.profile_json or {})
            for key, value in profile_data.items():
                if key in _IGNORED_PROFILE_KEYS:
                    continue
                if key in _PROFILE_COLUMN_KEYS:
                    setattr(user, key, value)
                else:
                    profile_json[key] = value
            user.profile_json = profile_json
            flag_modified(user, "profile_json")

        return profile_data
    except Exception as exc:
        logger.exception("Error updating user profile for %s", user_id)
        raise exc


def get_all_users() -> list[dict]:
    """Retrieve all users (flat profile dicts with ``id``)."""
    try:
        with get_db_session() as session:
            users = session.query(User).all()
            return [_user_to_dict(user) for user in users]
    except Exception as exc:
        logger.exception("Error getting all users")
        raise exc


def delete_user_data(user_id: str) -> None:
    """Delete a user and all associated data.

    The user row deletion cascades to workouts and training plans (and their
    sessions) through the database foreign keys; rate-limit counters,
    feedback, regeneration events and owned shared workouts are removed
    explicitly. Shared workouts are deleted explicitly (in addition to the
    ``ON DELETE CASCADE`` foreign key) so account deletion purges owned
    shares even on SQLite when foreign-key pragmas are off.
    """
    try:
        with get_db_session() as session:
            session.query(Feedback).filter(Feedback.user_id == user_id).delete(
                synchronize_session=False
            )
            session.query(SharedWorkout).filter(
                SharedWorkout.owner_id == user_id
            ).delete(synchronize_session=False)
            session.query(RateLimit).filter(RateLimit.user_id == user_id).delete(
                synchronize_session=False
            )
            session.query(RateLimitWindow).filter(
                RateLimitWindow.user_id == user_id
            ).delete(synchronize_session=False)
            session.query(RegenerationEvent).filter(
                RegenerationEvent.user_id == user_id
            ).delete(synchronize_session=False)

            user = session.get(User, user_id)
            if user is not None:
                session.delete(user)
    except Exception as exc:
        logger.exception("Error deleting user data for %s", user_id)
        raise exc


def increment_user_workout_count(user_id: str) -> None:
    """Increment the workout generation counter for a user."""
    try:
        with get_db_session() as session:
            user = _ensure_user_exists(session, user_id)
            metrics = dict(user.engagement_json or {})
            metrics["totalWorkoutsGenerated"] = (
                int(metrics.get("totalWorkoutsGenerated", 0)) + 1
            )
            user.engagement_json = metrics
            flag_modified(user, "engagement_json")
    except Exception as exc:
        logger.exception("Error incrementing workout count for %s", user_id)
        raise exc


def record_user_login(user_id: str) -> None:
    """Record a login event and maintain the rolling ``activeDays`` map."""
    try:
        with get_db_session() as session:
            user = _ensure_user_exists(session, user_id)
            metrics = dict(user.engagement_json or {})
            active_days = dict(metrics.get("activeDays", {}) or {})

            today = local_today()
            today_str = today.isoformat()
            # Timestamp in settings.tz so the ISO date prefix of lastLoginAt
            # matches the activeDays keys and local_today() comparisons
            # (a UTC-based timestamp would carry the next day's date for
            # timezones ahead of UTC).
            now_iso = local_now().isoformat()
            cutoff_date = today - timedelta(days=29)

            pruned_days: dict[str, str] = {}
            for day_key, timestamp in active_days.items():
                try:
                    parsed_day = date.fromisoformat(day_key)
                except ValueError:
                    continue
                if parsed_day >= cutoff_date:
                    pruned_days[day_key] = timestamp

            pruned_days[today_str] = now_iso
            metrics["activeDays"] = pruned_days

            should_increment = True
            last_login_iso = metrics.get("lastLoginAt")
            if last_login_iso:
                last_login_date = iso_to_local_date(str(last_login_iso))
                # Unparseable timestamps are treated as a first login.
                should_increment = last_login_date != today

            if should_increment:
                metrics["loginCount"] = int(metrics.get("loginCount", 0)) + 1
            metrics["lastLoginAt"] = now_iso

            user.engagement_json = metrics
            flag_modified(user, "engagement_json")
    except Exception as exc:
        logger.exception("Error recording login for user %s", user_id)
        raise exc


def compute_active_days_last_30(active_days: dict | None) -> int:
    """Return how many unique days within the last 30-day window have activity."""
    if not active_days:
        return 0
    today = local_today()
    cutoff_date = today - timedelta(days=29)
    active_count = 0
    for day_key in active_days.keys():
        try:
            parsed_day = date.fromisoformat(day_key)
        except ValueError:
            continue
        if cutoff_date <= parsed_day <= today:
            active_count += 1
    return active_count


# ---------------------------------------------------------------------------
# Workouts
# ---------------------------------------------------------------------------

def _workout_to_dict(workout: Workout) -> dict:
    return {
        "id": workout.id,
        "userId": workout.user_id,
        "createdAt": iso_utc(workout.created_at),
        "title": workout.title,
        "markdownContent": workout.markdown_content,
        "timerConfig": workout.timer_config_json or {},
        "coachNotes": workout.coach_notes,
        "completed": workout.completed,
        "completedAt": workout.completed_at,
        "score": workout.score,
        "rating": workout.rating,
    }


def save_workout(user_id: str, workout_data: GeneratedWorkout) -> str:
    """Save a generated workout. Returns the workout ID."""
    workout_dict = workout_data.model_dump(mode="json")
    workout_id = str(uuid.uuid4())
    try:
        with get_db_session() as session:
            _ensure_user_exists(session, user_id)
            session.add(
                Workout(
                    id=workout_id,
                    user_id=user_id,
                    title=workout_dict.get("title", ""),
                    markdown_content=workout_dict.get("markdownContent", ""),
                    timer_config_json=workout_dict.get("timerConfig") or {},
                    coach_notes=workout_dict.get("coachNotes"),
                    completed=bool(workout_dict.get("completed", False)),
                    completed_at=workout_dict.get("completedAt"),
                    score=workout_dict.get("score"),
                    rating=workout_dict.get("rating"),
                    created_at=utc_now(),
                )
            )
        return workout_id
    except Exception as exc:
        logger.exception("Error saving workout for user %s", user_id)
        raise exc


def get_user_workouts(user_id: str, limit: int = 20) -> list[dict]:
    """Get a list of workouts for a user, newest first."""
    try:
        with get_db_session() as session:
            rows = (
                session.query(Workout)
                .filter(Workout.user_id == user_id)
                .order_by(Workout.created_at.desc())
                .limit(limit)
                .all()
            )
            return [_workout_to_dict(row) for row in rows]
    except Exception as exc:
        logger.exception("Error getting workouts for user %s", user_id)
        raise exc


def get_workout(workout_id: str) -> Optional[dict]:
    """Get a specific workout by ID, or None when it does not exist."""
    try:
        with get_db_session() as session:
            row = session.get(Workout, workout_id)
            if row is None:
                return None
            return _workout_to_dict(row)
    except Exception as exc:
        logger.exception("Error getting workout %s", workout_id)
        raise exc


def delete_workout(workout_id: str, user_id: str) -> bool:
    """Delete a workout after verifying ownership.

    Raises:
        Exception: "Workout not found" when the ID is unknown.
        HTTPException: 403 when the workout belongs to another user.
    """
    try:
        with get_db_session() as session:
            row = session.get(Workout, workout_id)
            if row is None:
                raise Exception("Workout not found")
            if row.user_id != user_id:
                raise HTTPException(
                    status_code=403,
                    detail="Unauthorized: You do not own this workout.",
                )
            session.delete(row)
        return True
    except Exception as exc:
        logger.exception("Error deleting workout")
        raise exc


__all__ = [
    "is_safe_document_id",
    "get_user_profile",
    "update_user_profile",
    "get_all_users",
    "delete_user_data",
    "increment_user_workout_count",
    "record_user_login",
    "compute_active_days_last_30",
    "save_workout",
    "get_user_workouts",
    "get_workout",
    "delete_workout",
    "create_shared_workout",
    "get_shared_workout",
    "delete_shared_workout",
    "save_wod",
    "get_wod_by_date",
    "get_recent_wods",
    "delete_wod_service",
    "save_feedback",
    "get_all_feedback",
    "delete_feedback_service",
    "save_training_plan",
    "get_training_plan",
    "list_user_training_plans",
    "list_training_plan_sessions",
    "get_training_plan_session",
    "update_training_plan_session",
    "count_active_training_plans",
    "delete_training_plan",
    "list_regeneration_events_by_session",
    "reserve_regeneration_attempt",
    "release_regeneration_attempt",
    "ActivePlanLimitReached",
]
