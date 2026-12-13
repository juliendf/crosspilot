import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse

from api.middleware.auth import get_current_user_id
from api.middleware.rate_limit import RateLimitUnavailable, chat_limiter
from services.gemini_service import chat_with_coach
from services import storage_service
from models.chat import ChatRequest

router = APIRouter(prefix="/api/chat", tags=["chat"])

# "current" is the frontend placeholder for an unsaved workout.
_UNSAVED_WORKOUT_IDS = frozenset({None, "", "current"})


async def _verify_workout_context_owner(user_id: str, workout_id: str, context: dict) -> None:
    """Reject chat requests that reference another user's workout or context.

    A client can put arbitrary values in the request body, so the server must
    not let a caller reuse a workout ID or context belonging to someone else.
    Unsaved workouts ("current" or an unknown ID) keep working as before.
    """
    context_user = context.get("userId")
    if isinstance(context_user, str) and context_user != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workout context does not belong to the caller",
        )

    candidate_ids: list[str] = []
    for candidate_id in (workout_id, context.get("id")):
        if not isinstance(candidate_id, str) or candidate_id in _UNSAVED_WORKOUT_IDS:
            continue
        if not storage_service.is_safe_document_id(candidate_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Workout ID contains unsupported characters",
            )
        if candidate_id not in candidate_ids:
            candidate_ids.append(candidate_id)

    if not candidate_ids:
        return

    stored_workouts = await asyncio.gather(
        *(asyncio.to_thread(storage_service.get_workout, cid) for cid in candidate_ids)
    )
    for stored in stored_workouts:
        if stored and stored.get("userId") != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Workout does not belong to the caller",
            )


async def _fetch_user_profile_safe(user_id: str):
    try:
        return await asyncio.to_thread(storage_service.get_user_profile, user_id)
    except Exception:
        return None


@router.post("/message")
async def chat_message(
    request: ChatRequest,
    user_id: str = Depends(get_current_user_id)
):
    """
    Stream a chat response from Coach H.
    """
    # Validate context
    if not request.context:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workout context is required"
        )

    # Check per-minute rate limit before any Firestore ownership lookup so an
    # over-limit caller cannot keep triggering database reads.
    try:
        allowed = await chat_limiter.is_allowed(user_id)
    except RateLimitUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": "service_unavailable", "message": "Rate limiter temporarily unavailable. Please try again."}
        )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please slow down."
        )

    # Run ownership verification and user profile fetch concurrently
    _, user_profile = await asyncio.gather(
        _verify_workout_context_owner(user_id, request.workoutId, request.context),
        _fetch_user_profile_safe(user_id),
    )

    async def generate():
        async for event in chat_with_coach(
            message=request.message,
            history=request.history,
            context=request.context,
            user_profile=user_profile,
            user_id=user_id,
            user_tier=user_profile.get("tier") if isinstance(user_profile, dict) else None,
        ):
            # Yield chunks as SSE data
            # Format: data: <json_content>\n\n
            yield f"data: {json.dumps(event)}\n\n"
            
        # Signal end of stream
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )
