"""Training plan session endpoints (adaptive generation + completion feedback).

Routes:

* ``POST  /api/training-plan/{plan_id}/sessions/{session_id}/generate``
  - generate the full workout for one session, or return the cached one.
* ``PATCH /api/training-plan/{plan_id}/sessions/{session_id}``
  - record status, perceived difficulty and notes.

Ownership, tier and weekly-quota handling are shared with the plan-level
endpoints, so they are imported from :mod:`api.routes.training_plans` to keep a
single implementation of each rule.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status

from api.middleware.auth import get_current_user_id
from api.routes.training_plans import (
    _consume_quota,
    _fetch_user_profile,
    _load_owned_plan,
    _user_tier,
)
from models.training_plan import (
    SessionGenerateRequest,
    SessionGenerateResponse,
    SessionUpdateRequest,
    SessionUpdateResponse,
)
from models.workout import GeneratedWorkout
from services import storage_service
from services.ai_client import (
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
)
from services.session_generation_service import (
    generate_session_workout,
    select_recent_feedback_sessions,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/training-plan", tags=["training-plan"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _session_response(
    plan_id: str,
    session_doc: dict,
    *,
    workout: Optional[GeneratedWorkout] = None,
    cached: bool = False,
) -> SessionGenerateResponse:
    """Build the session generate response from a stored session document."""
    return SessionGenerateResponse(
        sessionId=session_doc.get("sessionId", ""),
        planId=session_doc.get("planId", plan_id),
        week=session_doc.get("week", 1),
        day=session_doc.get("day", 1),
        sessionLabel=session_doc.get("sessionLabel", ""),
        focus=session_doc.get("focus", ""),
        targetDurationMinutes=session_doc.get("targetDurationMinutes", 60),
        intensity=session_doc.get("intensity", "Moderate"),
        briefDescription=session_doc.get("briefDescription", ""),
        status=session_doc.get("status", "pending"),
        perceivedDifficulty=session_doc.get("perceivedDifficulty"),
        notes=session_doc.get("notes"),
        completedAt=session_doc.get("completedAt"),
        hasWorkout=bool(session_doc.get("hasWorkout")),
        workout=workout,
        cached=cached,
    )


async def _load_session(plan_id: str, session_id: str) -> dict:
    """Load a session document, raising 404 when it does not exist.

    Raises:
        HTTPException: 500 when the read fails, 404 when missing.
    """
    try:
        session_doc = await asyncio.to_thread(
            storage_service.get_training_plan_session, plan_id, session_id
        )
    except Exception as exc:
        logger.exception("Error fetching session %s of plan %s", session_id, plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "internal_error",
                "message": "Could not load the training session.",
            },
        ) from exc
    if not session_doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "session_not_found",
                "message": "Training session not found in this plan.",
            },
        )
    return session_doc


async def _run_session_generation(
    *,
    plan: dict,
    session_doc: dict,
    user_profile: dict,
) -> GeneratedWorkout:
    """Generate a session workout and translate AI errors into HTTP errors."""
    try:
        recent = select_recent_feedback_sessions(
            await asyncio.to_thread(
                storage_service.list_training_plan_sessions,
                plan.get("planId") or "",
            )
        )
    except Exception:
        logger.exception(
            "Could not load adaptive feedback for plan %s", plan.get("planId")
        )
        recent = []
    try:
        return await generate_session_workout(
            plan=plan,
            session=session_doc,
            recent_sessions=recent,
            user_profile=user_profile,
        )
    except AITimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail={
                "error_code": "ai_timeout",
                "message": "AI took too long to build the session. Please try again.",
            },
        ) from exc
    except AITransientError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "ai_unavailable",
                "message": "AI is temporarily unavailable. Please try again in a moment.",
            },
        ) from exc
    except AIInvalidResponseError as exc:
        logger.warning("Session generation returned an unusable workout: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "error_code": "ai_invalid_response",
                "message": "AI returned an unusable session. Please try again.",
            },
        ) from exc
    except AINonTransientError as exc:
        # Never surface raw upstream SDK text to the client.
        logger.exception("Session generation hit a non-transient provider failure")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "error_code": "ai_error",
                "message": "AI provider error. Please try again.",
            },
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error in session generation")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "internal_error",
                "message": "Unexpected error. Please report this.",
            },
        ) from exc


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post(
    "/{plan_id}/sessions/{session_id}/generate",
    response_model=SessionGenerateResponse,
)
async def generate_plan_session_workout(
    plan_id: str,
    session_id: str,
    request: SessionGenerateRequest,
    user_id: str = Depends(get_current_user_id),
) -> SessionGenerateResponse:
    """Generate the full workout for one plan session, with caching.

    Args:
        plan_id: Plan document id.
        session_id: Session document id (e.g. ``w1_d2``).
        request: ``forceRegenerate`` bypasses the cached workout.
        user_id: Authenticated Firebase UID.

    Returns:
        The session with its workout; ``cached=True`` when returned from
        storage without a Gemini call or quota consumption.

    Raises:
        HTTPException: 404 on unknown plan/session, 403 on foreign plan, 429
            when the weekly quota is exhausted, 502/503/504 on AI failures.
    """
    plan = await _load_owned_plan(plan_id, user_id)
    user_profile = await _fetch_user_profile(user_id)
    session_doc = await _load_session(plan_id, session_id)

    # Cache hit: stored workout and no explicit regeneration request.
    stored_workout = session_doc.get("workout")
    if stored_workout and not request.forceRegenerate:
        try:
            workout = GeneratedWorkout(**stored_workout)
        except Exception:
            logger.warning(
                "Stored workout on session %s/%s is invalid; regenerating",
                plan_id,
                session_id,
            )
        else:
            return _session_response(plan_id, session_doc, workout=workout, cached=True)

    # Cache miss or forced regeneration: consume one weekly quota slot.
    await _consume_quota(user_id, _user_tier(user_profile))

    workout = await _run_session_generation(
        plan=plan,
        session_doc=session_doc,
        user_profile=user_profile,
    )

    updates: dict = {
        "workout": workout.model_dump(mode="json"),
        "hasWorkout": True,
    }
    if session_doc.get("status") == "pending":
        updates["status"] = "generated"

    try:
        merged = await asyncio.to_thread(
            storage_service.update_training_plan_session,
            plan_id,
            session_id,
            updates,
        )
    except Exception as exc:
        logger.exception("Error caching workout on session %s/%s", plan_id, session_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "internal_error",
                "message": "Could not store the generated session. Please report this.",
            },
        ) from exc

    session_doc = merged or {**session_doc, **updates}
    return _session_response(plan_id, session_doc, workout=workout, cached=False)


@router.patch(
    "/{plan_id}/sessions/{session_id}",
    response_model=SessionUpdateResponse,
)
async def update_plan_session(
    plan_id: str,
    session_id: str,
    request: SessionUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> SessionUpdateResponse:
    """Record completion status and perceived difficulty for one session.

    Args:
        plan_id: Plan document id.
        session_id: Session document id (e.g. ``w1_d2``).
        request: Status, perceived difficulty and/or notes (at least one).
        user_id: Authenticated Firebase UID.

    Returns:
        The updated session with the recomputed plan counters.

    Raises:
        HTTPException: 404 on unknown plan/session, 403 on foreign plan, 500
            when the update cannot be persisted.
    """
    await _load_owned_plan(plan_id, user_id)

    updates: dict = {}
    if request.status is not None:
        updates["status"] = request.status
        if request.status == "completed":
            updates["completedAt"] = datetime.now(timezone.utc).isoformat()
        else:
            # Moving back out of "completed" clears the timestamp.
            updates["completedAt"] = None
    if request.perceivedDifficulty is not None:
        updates["perceivedDifficulty"] = request.perceivedDifficulty
    if "notes" in request.model_fields_set:
        # Explicit notes, including a blank string, always wins: blank clears.
        updates["notes"] = request.notes

    try:
        merged = await asyncio.to_thread(
            storage_service.update_training_plan_session,
            plan_id,
            session_id,
            updates,
        )
    except Exception as exc:
        logger.exception("Error updating session %s of plan %s", session_id, plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "internal_error",
                "message": "Could not update the training session.",
            },
        ) from exc

    if not merged:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "session_not_found",
                "message": "Training session not found in this plan.",
            },
        )

    return SessionUpdateResponse(
        sessionId=merged.get("sessionId", session_id),
        planId=merged.get("planId", plan_id),
        status=merged.get("status", "pending"),
        perceivedDifficulty=merged.get("perceivedDifficulty"),
        notes=merged.get("notes"),
        completedAt=merged.get("completedAt"),
        completedSessionsCount=int(merged.get("completedSessionsCount") or 0),
        totalSessionsCount=int(merged.get("totalSessionsCount") or 0),
    )
