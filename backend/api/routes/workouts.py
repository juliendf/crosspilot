from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Optional, List

from fastapi import APIRouter, BackgroundTasks, HTTPException, Depends, Query, status
from fastapi.responses import StreamingResponse

from api.middleware.auth import get_current_user_id
from config import get_settings
from services.gemini_service import generate_custom_workout, generate_custom_workout_stream
from models.workout import (
    WorkoutRequest,
    GeneratedWorkout,
    RegenerateRequest,
    SaveWorkoutRequest,
    ShareWorkoutRequest,
)
from services.ai_client import (
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
)
from services import storage_service
from services import analytics_service

from api.middleware.rate_limit import (
    RateLimitUnavailable,
    check_rate_limit,
    regen_free_limiter,
    save_limiter,
    share_limiter,
    enforce_window_limit,
)


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/workouts", tags=["workouts"])

# Only these fields may appear in a public share payload. Never expose the
# creator UID or any other account metadata through the unauthenticated route.
PUBLIC_SHARE_FIELDS = frozenset(GeneratedWorkout.model_fields)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _session_owners(events: list[dict]) -> set[str]:
    """Return user IDs that own events in a regeneration session."""
    owners: set[str] = set()
    for event in events:
        if isinstance(event, dict) and isinstance(event.get("userId"), str):
            owners.add(event["userId"])
    return owners


def _count_regens(events: list[dict], user_id: str) -> int:
    """Count regeneration events owned by the caller.

    Counting only the caller's events keeps a mixed-ownership session from
    being poisoned by events attributed to another user.
    """
    count = 0
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("userId") != user_id or event.get("isRegeneration") is not True:
            continue
        count += 1
    return count


def _public_share(data: dict) -> dict:
    """Strip account metadata from a shared workout before public return."""
    raw_workout = data.get("workout")
    if not isinstance(raw_workout, dict):
        raw_workout = {}
    public = {
        key: value for key, value in raw_workout.items()
        if key in PUBLIC_SHARE_FIELDS
    }
    result: dict = {"workout": public}
    if data.get("createdAt"):
        result["createdAt"] = data["createdAt"]
    return result


async def _fetch_user_profile(user_id: str) -> dict:
    """Fetch (or auto-create) a user profile. Returns a dict; never raises."""
    try:
        user_profile = await asyncio.to_thread(storage_service.get_user_profile, user_id)
        if not user_profile:
            default_profile = {
                "name": "Athlete",
                "fitness_level": "Intermediate",
                "tier": "free",
            }
            await asyncio.to_thread(storage_service.update_user_profile, user_id, default_profile)
            return default_profile
        return user_profile
    except Exception:
        logger.exception("Error fetching/creating profile for user %s", user_id)
        return {}


def _log_generation_event_safe(
    *,
    session_id: str,
    user_id: str,
    is_regeneration: bool,
    attempt_number: int,
    preset: Optional[str],
    intensity: int,
) -> None:
    """Run analytics logging in a background task without surfacing errors."""
    try:
        analytics_service.log_generation_event(
            session_id=session_id,
            user_id=user_id,
            is_regeneration=is_regeneration,
            attempt_number=attempt_number,
            preset=preset,
            intensity=intensity,
        )
    except Exception:
        logger.warning(
            "Analytics log_generation_event failed for user %s",
            user_id,
        )


def _increment_workout_count_safe(user_id: str) -> None:
    """Increment the user's generation counter in a background task."""
    try:
        storage_service.increment_user_workout_count(user_id)
    except Exception:
        logger.warning("Failed to increment workout count for %s", user_id)


def _user_tier(user_profile: dict) -> str:
    return user_profile.get("tier", "free") if user_profile else "free"


async def _run_generation(
    *,
    preset: Optional[str],
    structure: Optional[str],
    intensity: int,
    custom_instructions: Optional[str],
    equipment: Optional[list],
    duration: int,
    base_workout: Optional[str],
    number_of_athletes: Optional[int],
    user_profile: dict,
    previous_workouts: Optional[List[str]] = None,
) -> GeneratedWorkout:
    """Call Gemini and translate AI errors into HTTP exceptions."""
    try:
        logger.info("Starting workout generation")
        workout = await generate_custom_workout(
            user_input=custom_instructions,
            preset_id=preset,
            workout_type=structure,
            intensity=intensity,
            user_profile=user_profile,
            equipment=equipment,
            duration=duration,
            base_workout=base_workout,
            number_of_athletes=number_of_athletes,
            previous_workouts=previous_workouts,
        )
        logger.info("Workout generated successfully")
        return workout
    except AITimeoutError as e:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail={"error_code": "ai_timeout", "message": "AI took too long to respond. Please try again."},
        ) from e
    except AITransientError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": "ai_unavailable", "message": "AI is temporarily unavailable. Please try again in a moment."},
        ) from e
    except AIInvalidResponseError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error_code": "ai_invalid_response", "message": str(e)},
        ) from e
    except AINonTransientError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error_code": "ai_error", "message": str(e)},
        ) from e
    except Exception as e:
        logger.exception("Unexpected error in workout generation")
        raise HTTPException(
            status_code=500,
            detail={"error_code": "internal_error", "message": "Unexpected error. Please report this."},
        ) from e


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/generate", response_model=GeneratedWorkout)
async def generate_workout(
    request: WorkoutRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user_id),
):
    """Generate a new Hyrox workout (initial generation — costs 1 weekly quota slot)."""
    user_profile = await _fetch_user_profile(user_id)
    user_tier = _user_tier(user_profile)

    # Check and consume a quota slot
    try:
        is_allowed = await check_rate_limit(user_id, user_tier)
    except RateLimitUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": "service_unavailable", "message": "Rate limiter temporarily unavailable. Please try again."}
        )
    if not is_allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "rate_limit_exceeded",
                "message": f"Weekly workout generation limit reached for {user_tier} tier. Please upgrade or try again next week.",
            },
        )

    workout = await _run_generation(
        preset=request.preset,
        structure=request.structure,
        intensity=request.intensity,
        custom_instructions=request.customInstructions,
        equipment=request.equipment,
        duration=request.duration,
        base_workout=request.baseWorkout,
        number_of_athletes=request.numberOfAthletes,
        user_profile=user_profile,
    )

    # Defer non-critical post-response writes so the workout returns immediately.
    session_id = str(uuid.uuid4())
    background_tasks.add_task(
        _log_generation_event_safe,
        session_id=session_id,
        user_id=user_id,
        is_regeneration=False,
        attempt_number=0,
        preset=request.preset,
        intensity=request.intensity,
    )
    background_tasks.add_task(_increment_workout_count_safe, user_id)

    return workout


@router.post("/generate/stream")
async def generate_workout_stream(
    request: WorkoutRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    """Stream workout generation progress as Server-Sent Events.

    Args:
        request: Workout generation parameters.
        background_tasks: FastAPI background task queue for post-generation writes.
        user_id: Authenticated Firebase UID.

    Returns:
        StreamingResponse emitting ``partial``, ``workout``, and ``error`` SSE events.

    Raises:
        HTTPException: On rate-limit exhaustion (429) or rate-limiter outage (503).
    """
    user_profile = await _fetch_user_profile(user_id)
    user_tier = _user_tier(user_profile)

    try:
        is_allowed = await check_rate_limit(user_id, user_tier)
    except RateLimitUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": "service_unavailable", "message": "Rate limiter temporarily unavailable. Please try again."},
        )
    if not is_allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "rate_limit_exceeded",
                "message": f"Weekly workout generation limit reached for {user_tier} tier. Please upgrade or try again next week.",
            },
        )

    session_id = str(uuid.uuid4())

    async def event_stream():
        try:
            async for event in generate_custom_workout_stream(
                user_input=request.customInstructions,
                preset_id=request.preset,
                workout_type=request.structure,
                intensity=request.intensity,
                user_profile=user_profile,
                equipment=request.equipment,
                duration=request.duration,
                base_workout=request.baseWorkout,
                number_of_athletes=request.numberOfAthletes,
            ):
                if event.get("type") == "workout":
                    background_tasks.add_task(
                        _log_generation_event_safe,
                        session_id=session_id,
                        user_id=user_id,
                        is_regeneration=False,
                        attempt_number=0,
                        preset=request.preset,
                        intensity=request.intensity,
                    )
                    background_tasks.add_task(_increment_workout_count_safe, user_id)
                yield f"data: {json.dumps(event)}\n\n"
        except AITimeoutError:
            yield f"data: {json.dumps({'type': 'error', 'error_code': 'ai_timeout', 'message': 'AI took too long to respond. Please try again.'})}\n\n"
        except AITransientError:
            yield f"data: {json.dumps({'type': 'error', 'error_code': 'ai_unavailable', 'message': 'AI is temporarily unavailable. Please try again in a moment.'})}\n\n"
        except AIInvalidResponseError as e:
            yield f"data: {json.dumps({'type': 'error', 'error_code': 'ai_invalid_response', 'message': str(e)})}\n\n"
        except AINonTransientError as e:
            yield f"data: {json.dumps({'type': 'error', 'error_code': 'ai_error', 'message': str(e)})}\n\n"
        except Exception:
            logger.exception("Unexpected error in streamed workout generation")
            yield f"data: {json.dumps({'type': 'error', 'error_code': 'internal_error', 'message': 'Unexpected error. Please report this.'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        background=background_tasks,
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@router.post("/regenerate", response_model=GeneratedWorkout)
async def regenerate_workout(
    request: RegenerateRequest,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user_id),
):
    """Re-roll the last workout using the same parameters.

    Quota rules:
    - 1st regeneration (attempt_number == 1): free once per week per user;
      further first re-rolls consume a weekly slot (sessionId is client-generated).
    - 2nd regeneration (attempt_number == 2): costs 1 weekly slot (frontend has
      already shown a confirmation dialog).
    - Any further attempt should not reach the backend (frontend hides the button),
      but we guard against it server-side by checking the existing event count.

    The attempt number is derived server-side by counting existing regeneration
    events for the sessionId, so we never trust the client's claim.
    """
    def _query_session_events() -> list[dict]:
        return storage_service.list_regeneration_events_by_session(request.sessionId)

    # Fetch profile and session events concurrently; session ownership errors
    # still surface as 503 if the database query fails.
    user_profile, events_result = await asyncio.gather(
        _fetch_user_profile(user_id),
        asyncio.to_thread(_query_session_events),
        return_exceptions=True,
    )
    if isinstance(user_profile, BaseException):
        user_profile = {}
    user_tier = _user_tier(user_profile)

    if isinstance(events_result, BaseException):
        logger.warning("Could not verify regeneration session ownership for session %s", request.sessionId)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "service_unavailable",
                "message": "Could not verify workout session ownership. Please try again.",
            },
        )
    session_events = events_result

    owners = _session_owners(session_events)
    if owners and user_id not in owners:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workout session does not belong to the caller",
        )

    try:
        attempt_number = _count_regens(session_events, user_id) + 1
    except Exception:
        logger.warning("Could not count existing regens for session %s; defaulting to 1", request.sessionId)
        attempt_number = 1

    # Hard cap: max 2 regenerations per session
    if attempt_number > 2:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "regeneration_limit_exceeded",
                "message": "Maximum regenerations reached for this session.",
            },
        )

    # Quota enforcement only applies in SaaS mode. Self-hosted mode
    # (ENABLE_RATE_LIMITS=false) skips the free-re-roll limiter entirely and
    # can never hit weekly quota exhaustion on any generation path
    # (/generate and /generate/stream rely on check_rate_limit's dual-mode,
    # which always allows and only records usage).
    if get_settings().enable_rate_limits:
        # 2nd regeneration costs a quota slot. The 1st is free only once per
        # week: sessionId is client-generated, so an unlimited free re-roll
        # would otherwise bypass the weekly quota entirely.
        if attempt_number == 1:
            try:
                free_regen_allowed = await regen_free_limiter.is_allowed(user_id)
            except RateLimitUnavailable:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={"error_code": "service_unavailable", "message": "Rate limiter temporarily unavailable. Please try again."}
                )
        if attempt_number == 1 and free_regen_allowed:
            is_allowed = True
        else:
            try:
                is_allowed = await check_rate_limit(user_id, user_tier)
            except RateLimitUnavailable:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={"error_code": "service_unavailable", "message": "Rate limiter temporarily unavailable. Please try again."}
                )
        if not is_allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error_code": "rate_limit_exceeded",
                    "message": f"Weekly workout generation limit reached for {user_tier} tier. Please upgrade or try again next week.",
                },
            )
    else:
        is_allowed = True

    workout = await _run_generation(
        preset=request.preset,
        structure=request.structure,
        intensity=request.intensity,
        custom_instructions=request.customInstructions,
        equipment=request.equipment,
        duration=request.duration,
        base_workout=request.baseWorkout,
        number_of_athletes=request.numberOfAthletes,
        user_profile=user_profile,
        previous_workouts=request.previousWorkouts,
    )

    # Defer non-critical post-response writes so the workout returns immediately.
    background_tasks.add_task(
        _log_generation_event_safe,
        session_id=request.sessionId,
        user_id=user_id,
        is_regeneration=True,
        attempt_number=attempt_number,
        preset=request.preset,
        intensity=request.intensity,
    )

    # Only increment engagement counter on quota-costing regenerations
    if attempt_number == 2:
        background_tasks.add_task(_increment_workout_count_safe, user_id)

    return workout


@router.post("/save", response_model=dict)
async def save_workout(
    workout: SaveWorkoutRequest,
    user_id: str = Depends(get_current_user_id),
):
    """Save a workout manually.

    Raises:
        HTTPException: 429 when the caller exceeds the hourly save window,
            503 when the rate limit backend is unavailable.
    """
    await enforce_window_limit(save_limiter, user_id, "workout save")
    try:
        doc_id = await asyncio.to_thread(storage_service.save_workout, user_id, workout)
        return {"id": doc_id, "status": "saved"}
    except Exception as e:
        logger.exception("Error saving workout for user %s", user_id)
        raise HTTPException(status_code=500, detail="Failed to save workout")


@router.delete("/{workout_id}")
async def delete_workout(
    workout_id: str,
    user_id: str = Depends(get_current_user_id),
):
    """Delete a workout."""
    try:
        await asyncio.to_thread(storage_service.delete_workout, workout_id, user_id)
        return {"status": "deleted"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error deleting workout %s for user %s", workout_id, user_id)
        raise HTTPException(status_code=500, detail="Failed to delete workout")


@router.post("/share", response_model=dict)
async def share_workout(
    workout: ShareWorkoutRequest,
    user_id: str = Depends(get_current_user_id),
):
    """Create a shareable link for a workout owned by the caller.

    The returned ``shareUrl`` is absolute when ``PUBLIC_BASE_URL`` is
    configured, otherwise relative (``/shared/{share_id}``) so the frontend
    can resolve it against ``window.location.origin``.

    Raises:
        HTTPException: 429 when the caller exceeds the hourly share window,
            503 when the rate limit backend is unavailable.
    """
    await enforce_window_limit(share_limiter, user_id, "workout share")
    try:
        if workout.id and workout.id != "current":
            if not storage_service.is_safe_document_id(workout.id):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Workout ID contains unsupported characters",
                )
            stored = await asyncio.to_thread(storage_service.get_workout, workout.id)
            if stored and stored.get("userId") != user_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Forbidden",
                )
        share_id = await asyncio.to_thread(
            storage_service.create_shared_workout,
            user_id,
            workout.model_dump(exclude={"id"}),
        )
        share_url = f"/shared/{share_id}"
        base_url = get_settings().public_base_url
        if base_url:
            share_url = f"{base_url}/shared/{share_id}"
        return {"shareId": share_id, "shareUrl": share_url}
    except HTTPException:
        raise
    except Exception:
        logger.exception("Error sharing workout for user %s", user_id)
        raise HTTPException(status_code=500, detail="Failed to share workout")


@router.delete("/share/{share_id}")
async def delete_shared_workout(
    share_id: str,
    user_id: str = Depends(get_current_user_id),
):
    """Delete a shared workout owned by the caller.

    Legacy shares created before ownership was recorded (``owner_id IS
    NULL``) cannot be claimed or deleted by anyone; they expire through the
    documented retention policy.

    Raises:
        HTTPException: 400 on unsafe IDs, 403 unauthenticated, when the
            caller does not own the share, or for legacy orphan shares,
            404 when the share does not exist.
    """
    if not storage_service.is_safe_document_id(share_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Share ID contains unsupported characters",
        )
    try:
        await asyncio.to_thread(
            storage_service.delete_shared_workout, share_id, user_id
        )
        return {"status": "deleted"}
    except HTTPException:
        raise
    except Exception:
        logger.exception("Error deleting shared workout %s", share_id)
        raise HTTPException(status_code=500, detail="Failed to delete shared workout")


@router.get("/shared/{share_id}")
async def get_shared_workout(share_id: str):
    """Fetch a shared workout by ID. No authentication required."""
    try:
        data = await asyncio.to_thread(storage_service.get_shared_workout, share_id)
        if not data:
            raise HTTPException(status_code=404, detail="Shared workout not found")
        return _public_share(data)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error fetching shared workout %s", share_id)
        raise HTTPException(status_code=500, detail="Failed to fetch shared workout")


@router.get("/history")
async def get_history(
    limit: int = Query(20, ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
):
    """Get user's workout history."""
    try:
        workouts = await asyncio.to_thread(storage_service.get_user_workouts, user_id, limit)
        return workouts
    except Exception as e:
        logger.exception("Error fetching history for user %s", user_id)
        raise HTTPException(status_code=500, detail="Failed to fetch workout history")


@router.get("/{workout_id}")
async def get_workout_by_id(
    workout_id: str,
    user_id: str = Depends(get_current_user_id),
):
    """Get a specific workout."""
    try:
        workout = await asyncio.to_thread(storage_service.get_workout, workout_id)
        if not workout:
            raise HTTPException(status_code=404, detail="Workout not found")
        if workout.get("userId") != user_id:
            raise HTTPException(status_code=403, detail="Forbidden")
        return workout
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error fetching workout %s", workout_id)
        raise HTTPException(status_code=500, detail="Failed to fetch workout")
