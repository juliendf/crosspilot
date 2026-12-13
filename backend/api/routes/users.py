import asyncio
import hmac
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from api.middleware.auth import get_current_user_id
from api.middleware.rate_limit import LIMITS, RateLimitUnavailable, get_user_usage, beta_code_limiter
from config import get_settings
from models.user import UserProfile, UserProfileUpdate, UserRole, UserTier
from services.storage_helpers import iso_to_local_date, local_today
from services.storage_service import get_user_profile, update_user_profile, record_user_login

logger = logging.getLogger(__name__)

class ValidateBetaCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str

router = APIRouter(prefix="/api/users", tags=["users"])

# Fields owned by the server/admin. They must never be writable through the
# self-service profile endpoint, even if a future model change adds them to
# UserProfileUpdate.
SERVER_OWNED_PROFILE_FIELDS = frozenset({
    "id",
    "email",
    "role",
    "tier",
    "beta_approved",
    "usage",
    "engagement_metrics",
})


def _normalize_tier(value) -> str:
    if not value:
        return UserTier.FREE.value
    normalized = value.lower()
    if normalized not in {t.value for t in UserTier}:
        return UserTier.FREE.value
    return normalized

def _record_login_safe(user_id: str) -> None:
    """Record login metrics in a background task without failing the request."""
    try:
        record_user_login(user_id)
    except Exception as log_exc:
        logger.warning("Failed to record login for %s: %s", user_id, log_exc)


def _already_logged_in_today(profile_data: dict) -> bool:
    metrics = profile_data.get("engagement_metrics")
    if not isinstance(metrics, dict):
        return False
    last_login = metrics.get("lastLoginAt")
    if not isinstance(last_login, str):
        return False
    # Convert to the local timezone before taking the date: a timestamp
    # written in UTC can carry the next/previous calendar day for non-UTC
    # deployments even though it is the same instant.
    last_login_date = iso_to_local_date(last_login)
    if last_login_date is None:
        return False
    return last_login_date == local_today()


@router.get("/profile", response_model=UserProfile)
async def get_profile(
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user_id),
):
    """
    Get the current user's profile. Creates a default profile if none exists.
    """
    try:
        # Fetch profile document and weekly usage counter concurrently.
        profile_data, usage_stats = await asyncio.gather(
            asyncio.to_thread(get_user_profile, user_id),
            get_user_usage(user_id),
        )

        if not profile_data:
            # Create default profile if not found. Defaults are dual-mode
            # aware: self-hosted deployments open access (no invite gate,
            # configurable default tier) while the SaaS profile keeps the
            # free/beta-locked behaviour via env vars.
            settings = get_settings()
            default_profile = {
                "name": "Athlete",
                "fitness_level": "Intermediate",
                "tier": settings.effective_default_tier,
                "role": UserRole.USER.value,
                "beta_approved": not settings.require_invite_code,
            }
            await asyncio.to_thread(update_user_profile, user_id, default_profile)
            profile_data = default_profile

        # Defer login metrics to a background task, and skip if already recorded today.
        if not _already_logged_in_today(profile_data):
            background_tasks.add_task(_record_login_safe, user_id)

        # Ensure required fields have defaults (for legacy data)
        if 'name' not in profile_data:
            profile_data['name'] = "Athlete"
        if 'fitness_level' not in profile_data:
            profile_data['fitness_level'] = "Intermediate"

        # Ensure tier has a default if missing and normalize it
        tier = _normalize_tier(profile_data.get('tier'))
        profile_data['tier'] = tier

        # Resolve tier-specific weekly limit in memory on top of the parallel
        # usage read. Self-hosted mode (rate limits off) reports -1 (unlimited)
        # instead of silently overwriting the reported quota with the free cap.
        settings = get_settings()
        profile_data['usage'] = {
            **usage_stats,
            "limit": -1 if not settings.enable_rate_limits else LIMITS.get(tier, LIMITS["free"]),
        }

        return UserProfile(**profile_data)
    except Exception as e:
        logger.exception("Error in get_profile for user %s", user_id)
        raise HTTPException(status_code=500, detail="Internal server error")

@router.put("/profile", response_model=UserProfile)
async def update_profile(profile_update: UserProfileUpdate, user_id: str = Depends(get_current_user_id)):
    """
    Update the current user's profile.
    """
    try:
        # Allow-list: only explicitly user-editable fields are written. The
        # payload model also forbids extra fields, so this is defense in depth
        # against a future model change reintroducing a privileged field.
        allowed_fields = set(UserProfileUpdate.model_fields) - SERVER_OWNED_PROFILE_FIELDS
        update_data = {k: v for k, v in profile_update.model_dump().items()
                        if v is not None and k in allowed_fields}

        # Fetch current profile once; merge update_data in memory instead of
        # re-reading the same document right after writing.
        current_profile = await asyncio.to_thread(get_user_profile, user_id)
        if not current_profile and 'name' not in update_data:
             update_data['name'] = update_data.get('name', 'Athlete')

        complete_profile_data = {**(current_profile or {}), **update_data}
        complete_profile_data['tier'] = _normalize_tier(complete_profile_data.get('tier'))

        # Ensure required fields have defaults
        if 'name' not in complete_profile_data:
            complete_profile_data['name'] = "Athlete"
        if 'fitness_level' not in complete_profile_data:
            complete_profile_data['fitness_level'] = "Intermediate"

        # Perform write and usage lookup concurrently
        _, usage_stats = await asyncio.gather(
            asyncio.to_thread(update_user_profile, user_id, update_data),
            get_user_usage(user_id, complete_profile_data['tier']),
        )
        complete_profile_data['usage'] = usage_stats

        return UserProfile(**complete_profile_data)
    except HTTPException as he:
        raise he
    except Exception as e:
        logger.exception("Error in update_profile for user %s", user_id)
        raise HTTPException(status_code=500, detail="Internal server error")

@router.post("/validate-beta-code")
async def validate_beta_code(request: ValidateBetaCodeRequest, user_id: str = Depends(get_current_user_id)):
    """
    Validate the beta access code and approve the user if correct.
    """
    try:
        allowed = await beta_code_limiter.is_allowed(user_id)
    except RateLimitUnavailable:
        raise HTTPException(status_code=503, detail={"error_code": "service_unavailable", "message": "Rate limiter temporarily unavailable. Please try again."})
    if not allowed:
        raise HTTPException(status_code=429, detail="Too many attempts. Try again later.")

    try:
        settings = get_settings()
        beta_code = settings.effective_invite_code
        if not beta_code:
            raise HTTPException(status_code=500, detail="Beta code not configured")

        if not hmac.compare_digest(
            str(request.code).encode("utf-8"), str(beta_code).encode("utf-8")
        ):
            raise HTTPException(status_code=403, detail="Invalid beta code")

        # Check if already approved
        profile = await asyncio.to_thread(get_user_profile, user_id)
        if profile.get("beta_approved"):
            return {"message": "Already approved"}

        # Approve user
        await asyncio.to_thread(update_user_profile, user_id, {"beta_approved": True})

        return {"message": "Beta access approved"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error validating beta code for user %s", user_id)
        raise HTTPException(status_code=500, detail="Internal server error")
