"""WODs, shared workouts and feedback storage (part of storage_service).

Function names and return shapes match the pre-migration service exactly;
``services.storage_service`` re-exports them.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from typing import Optional

from fastapi import HTTPException

from db.models import Feedback, SharedWorkout, Wod
from db.session import get_db_session
from services.storage_helpers import (
    ensure_user_exists,
    iso_utc,
    utc_now,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Shared workouts (owner recorded internally, never exposed publicly)
# ---------------------------------------------------------------------------

def create_shared_workout(user_id: str, workout_data: dict) -> str:
    """Save a workout to the public shared_workouts table.

    The creator is recorded in the internal ``owner_id`` column so they can
    delete their share and account deletion can purge it; the identifier is
    never returned by the public read path (see :func:`get_shared_workout`).

    Args:
        user_id: Authenticated creator recorded as the share owner.
        workout_data: Sanitized workout payload.

    Returns:
        The unguessable share ID used in the share URL.
    """
    share_id = secrets.token_urlsafe(16)
    try:
        with get_db_session() as session:
            # The owner row must exist for the ON DELETE CASCADE foreign key;
            # auto-create it like workouts/plans do for first-write users.
            ensure_user_exists(session, user_id)
            session.add(
                SharedWorkout(
                    id=share_id,
                    owner_id=user_id,
                    workout_json=workout_data,
                    created_at=utc_now(),
                )
            )
        return share_id
    except Exception as exc:
        logger.exception("Error creating shared workout")
        raise exc


def get_shared_workout(share_id: str) -> Optional[dict]:
    """Fetch a shared workout by its share ID. No auth required."""
    try:
        with get_db_session() as session:
            row = session.get(SharedWorkout, share_id)
            if row is None:
                return None
            result: dict = {"workout": row.workout_json or {}}
            if row.created_at:
                result["createdAt"] = iso_utc(row.created_at)
            # Privacy invariant: the result must never carry the internal
            # owner identifier or any account metadata.
            return result
    except Exception as exc:
        logger.exception("Error getting shared workout %s", share_id)
        raise exc


def delete_shared_workout(share_id: str, user_id: str) -> None:
    """Delete a shared workout after verifying ownership.

    Args:
        share_id: The share ID from the share URL.
        user_id: Authenticated caller; must match the recorded owner.

    Raises:
        HTTPException: 404 when the share does not exist, 403 when the
            caller is not the owner (including legacy orphan rows whose
            ``owner_id`` is NULL — there is no way to prove ownership).
    """
    try:
        with get_db_session() as session:
            row = session.get(SharedWorkout, share_id)
            if row is None:
                raise HTTPException(
                    status_code=404, detail="Shared workout not found"
                )
            if row.owner_id != user_id:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: You do not own this shared workout.",
                )
            session.delete(row)
    except Exception as exc:
        if not isinstance(exc, HTTPException):
            logger.exception("Error deleting shared workout %s", share_id)
        raise exc


# ---------------------------------------------------------------------------
# WODs
# ---------------------------------------------------------------------------

def _wod_to_dict(wod: Wod) -> dict:
    return {
        "id": wod.id,
        "date": wod.date,
        "workout": wod.workout_json or {},
        "created_by": wod.created_by,
        "created_at": iso_utc(wod.created_at),
    }


def save_wod(wod_data: dict) -> str:
    """Save a daily WOD. Returns the WOD ID."""
    wod_id = str(uuid.uuid4())
    try:
        with get_db_session() as session:
            session.add(
                Wod(
                    id=wod_id,
                    date=str(wod_data.get("date", "")),
                    workout_json=wod_data.get("workout") or {},
                    created_by=str(wod_data.get("created_by", "")),
                    created_at=wod_data.get("created_at") or utc_now(),
                )
            )
        return wod_id
    except Exception as exc:
        logger.exception("Error saving WOD")
        raise exc


def get_wod_by_date(date: str) -> Optional[dict]:
    """Get the WOD for a specific date (global)."""
    try:
        with get_db_session() as session:
            row = (
                session.query(Wod)
                .filter(Wod.date == date)
                .order_by(Wod.created_at.desc())
                .first()
            )
            if row is None:
                return None
            return _wod_to_dict(row)
    except Exception as exc:
        logger.exception("Error getting WOD by date %s", date)
        raise exc


def get_recent_wods(limit: int = 30) -> list[dict]:
    """Get recent WODs, newest date first."""
    try:
        with get_db_session() as session:
            rows = (
                session.query(Wod)
                .order_by(Wod.date.desc())
                .limit(limit)
                .all()
            )
            return [_wod_to_dict(row) for row in rows]
    except Exception as exc:
        logger.exception("Error getting recent WODs")
        raise exc


def delete_wod_service(wod_id: str) -> bool:
    """Delete a WOD. Returns True on success."""
    try:
        with get_db_session() as session:
            session.query(Wod).filter(Wod.id == wod_id).delete(
                synchronize_session=False
            )
        return True
    except Exception as exc:
        logger.exception("Error deleting WOD %s", wod_id)
        raise exc


# ---------------------------------------------------------------------------
# Feedback
# ---------------------------------------------------------------------------

def _feedback_to_dict(feedback: Feedback) -> dict:
    return {
        "id": feedback.id,
        "userId": feedback.user_id,
        "rating": feedback.rating,
        "category": feedback.category,
        "message": feedback.message,
        "metadata": feedback.metadata_json or {},
        "user_context": feedback.user_context_json or {},
        "read": feedback.read,
        "created_at": iso_utc(feedback.created_at),
    }


def save_feedback(feedback_data: dict) -> str:
    """Save feedback. Returns the feedback ID."""
    feedback_id = str(uuid.uuid4())
    try:
        with get_db_session() as session:
            session.add(
                Feedback(
                    id=feedback_id,
                    user_id=str(feedback_data.get("userId", "")),
                    rating=int(feedback_data.get("rating", 0)),
                    category=str(feedback_data.get("category", "")),
                    message=str(feedback_data.get("message", "")),
                    metadata_json=feedback_data.get("metadata") or {},
                    user_context_json=feedback_data.get("user_context") or {},
                    read=bool(feedback_data.get("read", False)),
                    created_at=feedback_data.get("created_at") or utc_now(),
                )
            )
        return feedback_id
    except Exception as exc:
        logger.exception("Error saving feedback")
        raise exc


def get_all_feedback(limit: int = 100) -> list[dict]:
    """Get all feedback for admin, newest first."""
    try:
        with get_db_session() as session:
            rows = (
                session.query(Feedback)
                .order_by(Feedback.created_at.desc())
                .limit(limit)
                .all()
            )
            return [_feedback_to_dict(row) for row in rows]
    except Exception as exc:
        logger.exception("Error getting feedback")
        raise exc


def delete_feedback_service(feedback_id: str) -> bool:
    """Delete a feedback entry. Returns True on success."""
    try:
        with get_db_session() as session:
            session.query(Feedback).filter(Feedback.id == feedback_id).delete(
                synchronize_session=False
            )
        return True
    except Exception as exc:
        logger.exception("Error deleting feedback %s", feedback_id)
        raise exc


