"""Training plan (macrocycle) endpoints.

Routes:

* ``POST   /api/training-plan/generate``                    - build and store a plan skeleton.
* ``GET    /api/training-plan/list``                        - the caller's plan summaries.
* ``GET    /api/training-plan/{id}``                        - one full plan (owner only).
* ``DELETE /api/training-plan/{id}``                        - delete a plan and its sessions.
* ``POST   /api/training-plan/{id}/sessions/{sid}/generate`` - generate (or return cached) workout.
* ``PATCH  /api/training-plan/{id}/sessions/{sid}``         - completion status + perceived difficulty.

Product rules: generating a plan costs one weekly quota slot, exactly like a
single workout generation, and a free-tier athlete may hold at most one active
plan at a time. Premium and elite athletes have no active-plan cap. Generating
a session workout consumes the same weekly quota, but a session with a stored
workout is returned from cache for free unless ``forceRegenerate`` is set.
"""

from __future__ import annotations

import asyncio
import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status

from api.middleware.auth import get_current_user_id
from api.middleware.rate_limit import RateLimitUnavailable, check_rate_limit
from config import get_settings
from models.training_plan import (
    TrainingPlan,
    TrainingPlanGenerateRequest,
    TrainingPlanSummary,
)
from services import storage_service
from services.storage_training_plans import (
    FREE_TIER_ACTIVE_PLAN_LIMIT,
    UNLIMITED_PLAN_TIERS,
    ActivePlanLimitReached,
)
from services.training_plan_service import generate_training_plan_skeleton

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/training-plan", tags=["training-plan"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _user_tier(user_profile: dict) -> str:
    """Return the normalised subscription tier for a profile payload."""
    tier = (user_profile or {}).get("tier") or "free"
    if not isinstance(tier, str):
        return "free"
    return tier.lower()


async def _fetch_user_profile(user_id: str) -> dict:
    """Fetch (or auto-create) a user profile. Returns a dict; never raises."""
    try:
        user_profile = await asyncio.to_thread(storage_service.get_user_profile, user_id)
        if not user_profile:
            settings = get_settings()
            default_profile = {
                "name": "Athlete",
                "fitness_level": "Intermediate",
                "tier": settings.effective_default_tier,
                "beta_approved": not settings.require_invite_code,
            }
            await asyncio.to_thread(
                storage_service.update_user_profile, user_id, default_profile
            )
            return default_profile
        return user_profile
    except Exception:
        logger.exception("Error fetching/creating profile for user %s", user_id)
        return {}


async def _enforce_active_plan_limit(user_id: str, tier: str) -> None:
    """Reject the request when a free-tier athlete already has an active plan.

    Self-hosted mode (``ENABLE_RATE_LIMITS=false``) imposes no active-plan
    cap regardless of tier: the check is skipped entirely.

    Raises:
        HTTPException: 503 when the active-plan count cannot be read (fail
            closed, so the limit cannot be bypassed by a transient database
            outage), 409 when the limit is reached.
    """
    if not get_settings().enable_rate_limits:
        return

    if tier in UNLIMITED_PLAN_TIERS:
        return

    try:
        active_plans = await asyncio.to_thread(
            storage_service.count_active_training_plans, user_id
        )
    except Exception as exc:
        logger.exception("Could not count active training plans for user %s", user_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "service_unavailable",
                "message": "Could not verify your active plans. Please try again.",
            },
        ) from exc

    if int(active_plans or 0) >= FREE_TIER_ACTIVE_PLAN_LIMIT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error_code": "active_plan_limit_reached",
                "message": (
                    "Free tier allows one active training plan. "
                    "Complete or delete your current plan, or upgrade to build another."
                ),
            },
        )


async def _consume_quota(user_id: str, tier: str) -> None:
    """Consume one weekly generation slot.

    Raises:
        HTTPException: 503 when the limiter is unavailable, 429 when the
            weekly quota is exhausted.
    """
    try:
        allowed = await check_rate_limit(user_id, tier)
    except RateLimitUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "service_unavailable",
                "message": "Rate limiter temporarily unavailable. Please try again.",
            },
        ) from exc

    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "rate_limit_exceeded",
                "message": (
                    f"Weekly generation limit reached for {tier} tier "
                    "(plans and workouts share the same weekly quota). "
                    "Please upgrade or try again next week."
                ),
            },
        )


async def _load_owned_plan(plan_id: str, user_id: str) -> dict:
    """Load a plan and enforce ownership.

    Raises:
        HTTPException: 500 when the read fails, 404 when missing, 403 when the
            plan belongs to another account.
    """
    try:
        plan = await asyncio.to_thread(storage_service.get_training_plan, plan_id)
    except Exception as exc:
        logger.exception("Error fetching training plan %s", plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "internal_error",
                "message": "Could not load the training plan.",
            },
        ) from exc

    if not plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "plan_not_found", "message": "Training plan not found."},
        )
    if plan.get("userId") != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "forbidden",
                "message": "This training plan belongs to another account.",
            },
        )
    return plan


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/generate", response_model=TrainingPlan, status_code=status.HTTP_200_OK)
async def generate_training_plan(
    request: TrainingPlanGenerateRequest,
    user_id: str = Depends(get_current_user_id),
) -> TrainingPlan:
    """Generate and store a training plan skeleton.

    Args:
        request: Validated plan parameters (goal, horizon, weekly frequency).
        user_id: Authenticated local user id.

    Returns:
        The stored :class:`TrainingPlan` with its generated id and counts.

    The weekly quota slot is consumed before generation, matching
    ``POST /api/workouts/generate``: a successful call costs one slot, and a
    provider failure after the slot is taken still counts as a generation.

    Raises:
        HTTPException: 409 when a free-tier athlete holds an active plan, 429
            when the weekly quota is exhausted, 502/503/504 on AI failures.
    """
    user_profile = await _fetch_user_profile(user_id)
    tier = _user_tier(user_profile)

    await _enforce_active_plan_limit(user_id, tier)
    await _consume_quota(user_id, tier)

    weeks_total = request.resolved_weeks_total()
    weeks = await generate_training_plan_skeleton(
        goal=request.goal,
        weeks_total=weeks_total,
        training_days_per_week=request.trainingDaysPerWeek,
        target_date=request.targetDate,
        notes=request.notes,
        user_profile=user_profile,
    )

    draft = TrainingPlan(
        planId="",
        userId=user_id,
        goal=request.goal,
        targetDate=request.targetDate,
        weeksTotal=weeks_total,
        trainingDaysPerWeek=request.trainingDaysPerWeek,
        status="active",
        createdAt=None,
        completedSessionsCount=0,
        totalSessionsCount=sum(len(week.sessions) for week in weeks),
        weeks=weeks,
    )

    try:
        return await asyncio.to_thread(storage_service.save_training_plan, user_id, draft)
    except ActivePlanLimitReached as exc:
        # The atomic in-transaction re-check lost to a concurrent creation, or
        # saw a plan the pre-check missed (issue #25).
        logger.info("Active plan limit hit at insertion for user %s: %s", user_id, exc)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error_code": "active_plan_limit_reached",
                "message": (
                    "Free tier allows one active training plan. "
                    "Complete or delete your current plan, or upgrade to build another."
                ),
            },
        ) from exc
    except Exception as exc:
        logger.exception("Error saving training plan for user %s", user_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "internal_error",
                "message": "Could not save the training plan. Please report this.",
            },
        ) from exc


@router.get("/list", response_model=List[TrainingPlanSummary])
async def list_training_plans(
    user_id: str = Depends(get_current_user_id),
) -> List[TrainingPlanSummary]:
    """Return the caller's training plan summaries, newest first."""
    try:
        summaries = await asyncio.to_thread(
            storage_service.list_user_training_plans, user_id
        )
    except Exception as exc:
        logger.exception("Error listing training plans for user %s", user_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "internal_error",
                "message": "Could not load your training plans.",
            },
        ) from exc
    return [TrainingPlanSummary(**summary) for summary in summaries or []]


@router.get("/{plan_id}", response_model=TrainingPlan)
async def get_training_plan(
    plan_id: str,
    user_id: str = Depends(get_current_user_id),
) -> TrainingPlan:
    """Return one full training plan owned by the caller."""
    plan = await _load_owned_plan(plan_id, user_id)
    return TrainingPlan(**plan)


@router.delete("/{plan_id}")
async def delete_training_plan(
    plan_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict:
    """Delete a plan owned by the caller, including its sessions subcollection."""
    await _load_owned_plan(plan_id, user_id)

    try:
        await asyncio.to_thread(storage_service.delete_training_plan, plan_id)
    except Exception as exc:
        logger.exception("Error deleting training plan %s", plan_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error_code": "internal_error",
                "message": "Could not delete the training plan.",
            },
        ) from exc

    return {"status": "deleted", "planId": plan_id}
