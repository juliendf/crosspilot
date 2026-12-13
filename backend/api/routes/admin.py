import asyncio
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, status

from models.user import AdminUserProfileUpdate, UserProfile
from models.ai_settings import (
    AiModelsListResponse,
    AiSettingsResponse,
    AiSettingsTestRequest,
    AiSettingsTestResult,
    AiSettingsUpdate,
)
from models.analytics import RegenerationAnalytics
from api.deps import get_current_admin
from config import get_settings
from services.admin_service import (
    list_users_service,
    update_user_service,
    delete_user_service,
    reset_password_service,
)
from services.analytics_service import get_regeneration_analytics
from services import ai_settings_service

router = APIRouter(prefix="/api/admin", tags=["admin"])

@router.get("/users", response_model=List[UserProfile])
async def list_users(
    admin_profile: UserProfile = Depends(get_current_admin)
):
    """
    List all users. Requires Admin role.
    """
    return await list_users_service(admin_profile)

@router.put("/users/{user_id}", response_model=UserProfile)
async def update_user(
    user_id: str, 
    profile_update: AdminUserProfileUpdate, 
    admin_profile: UserProfile = Depends(get_current_admin)
):
    """
    Update a user's profile. Requires Admin role.
    """
    return await update_user_service(user_id, profile_update)

@router.delete("/users/{user_id}")
async def delete_user(
    user_id: str, 
    admin_profile: UserProfile = Depends(get_current_admin)
):
    """
    Delete a user. Requires Admin role.
    """
    return await delete_user_service(user_id)


@router.post("/users/{user_id}/reset-password")
async def reset_user_password(
    user_id: str,
    admin_profile: UserProfile = Depends(get_current_admin)
):
    """
    Reset a user's password to a random temporary value.

    The temporary password is returned once in the response for out-of-band
    sharing (no SMTP involved); all of the user's refresh tokens are revoked.
    Requires Admin role.
    """
    return await reset_password_service(user_id)


@router.get("/analytics/regeneration", response_model=RegenerationAnalytics)
async def get_regeneration_analytics_endpoint(
    admin_profile: UserProfile = Depends(get_current_admin),
):
    """
    Return regeneration KPI dashboard data.

    Combines all-time aggregate totals (O(1) read) with a 30-day window
    query on raw regeneration events. Requires Admin role.
    """
    return await asyncio.to_thread(get_regeneration_analytics)


# ---------------------------------------------------------------------------
# AI provider settings (Phase 4)
# ---------------------------------------------------------------------------

@router.get("/ai-settings", response_model=AiSettingsResponse)
async def get_ai_settings(
    admin_profile: UserProfile = Depends(get_current_admin),
):
    """
    Return the effective AI provider settings.

    Reads the DB-backed settings (when present and ALLOW_UI_AI_CONFIG is on),
    falling back to env defaults. The API key is never returned in plaintext:
    only ``hasApiKey`` and a masked ``apiKeyPreview``. Requires Admin role.
    """
    return await asyncio.to_thread(ai_settings_service.get_ai_settings_view)


@router.put("/ai-settings", response_model=AiSettingsResponse)
async def update_ai_settings(
    payload: AiSettingsUpdate,
    admin_profile: UserProfile = Depends(get_current_admin),
):
    """
    Persist AI provider settings (encrypted API key) and refresh the active
    provider. Omitting ``apiKey`` keeps the stored key; ``clearApiKey`` removes
    it. Returns 403 when ALLOW_UI_AI_CONFIG is disabled (SaaS mode).
    Requires Admin role.
    """
    settings = get_settings()
    if not settings.allow_ui_ai_config:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "ai_settings_locked", "message": "AI settings are managed by environment variables."},
        )
    try:
        return await asyncio.to_thread(
            ai_settings_service.save_ai_settings,
            payload.model_dump(),
            admin_profile.id,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": "invalid_ai_settings", "message": str(error)},
        ) from error


@router.post("/ai-settings/test", response_model=AiSettingsTestResult)
async def test_ai_settings(
    payload: AiSettingsTestRequest,
    admin_profile: UserProfile = Depends(get_current_admin),
):
    """
    Test connectivity against the given AI provider configuration without
    persisting anything. Returns 403 when ALLOW_UI_AI_CONFIG is disabled.
    Requires Admin role.
    """
    settings = get_settings()
    if not settings.allow_ui_ai_config:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "ai_settings_locked", "message": "AI settings are managed by environment variables."},
        )
    result = await ai_settings_service.test_ai_connection(payload.model_dump())
    return result


@router.post("/ai-settings/models", response_model=AiModelsListResponse)
async def list_ai_models_endpoint(
    payload: AiSettingsTestRequest,
    admin_profile: UserProfile = Depends(get_current_admin),
):
    """
    Query the given AI provider for available model identifiers without
    persisting anything. Returns 403 when ALLOW_UI_AI_CONFIG is disabled.
    Requires Admin role.
    """
    settings = get_settings()
    if not settings.allow_ui_ai_config:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error_code": "ai_settings_locked", "message": "AI settings are managed by environment variables."},
        )
    return await ai_settings_service.list_ai_models(payload.model_dump())
