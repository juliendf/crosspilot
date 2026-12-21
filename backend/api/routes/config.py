"""
Public runtime configuration endpoint (Phase 0).

Exposes non-secret runtime flags to the frontend via `GET /api/config` so
runtime behavior is never baked into build-time `VITE_*` env vars. Secrets
(secret_key, gemini_api_key, database_url, invite_code, admin_email) must
never be included in the response.
"""

import asyncio
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from config import APP_VERSION, get_settings
from db.session import get_db_session
from services.ai_settings_service import get_effective_ai_config

router = APIRouter(tags=["config"])


class PublicConfigResponse(BaseModel):
    """Non-secret runtime configuration flags for the frontend.

    Field names use camelCase to match the project's JSON-facing style.
    """

    authMode: Literal["local", "none"]
    allowRegistration: bool
    insecureSingleUser: bool
    requireInviteCode: bool
    enableRateLimits: bool
    showLandingPage: bool
    allowUiAiConfig: bool
    needsSetup: bool
    aiProvider: str
    version: str


@router.get("/api/config", response_model=PublicConfigResponse)
async def get_public_config() -> PublicConfigResponse:
    """Return the public (non-secret) runtime configuration.

    Returns:
        PublicConfigResponse with flags read from the cached Settings.
    """
    settings = get_settings()

    # needsSetup: True only when email/password auth is on and no account
    # exists yet (drives the frontend's first-run admin signup screen).
    needs_setup = False
    if settings.auth_mode == "local":

        def _count_users() -> int | None:
            with get_db_session() as session:
                return session.execute(text("SELECT COUNT(*) FROM users")).scalar()

        try:
            # Blocking DB read stays off the event loop.
            count = await asyncio.to_thread(_count_users)
            needs_setup = (count or 0) == 0
        except Exception:
            # A missing/unreachable table must not 500 the public config
            # endpoint; the frontend falls back to a normal login screen.
            needs_setup = False

    return PublicConfigResponse(
        authMode=settings.auth_mode,
        allowRegistration=settings.allow_registration,
        # True whenever the deployment authenticates every request as the
        # single unauthenticated admin user (AUTH_MODE=none), whether the
        # operator set ALLOW_INSECURE_SINGLE_USER=true or runs in development.
        insecureSingleUser=settings.auth_mode == "none",
        requireInviteCode=settings.require_invite_code,
        enableRateLimits=settings.enable_rate_limits,
        showLandingPage=settings.show_landing_page,
        allowUiAiConfig=settings.allow_ui_ai_config,
        needsSetup=needs_setup,
        # Effective provider (env > stored admin row), not the raw env
        # default, so the frontend never disagrees with what the AI layer
        # actually uses.
        aiProvider=await asyncio.to_thread(
            lambda: get_effective_ai_config().provider
        ),
        version=APP_VERSION,
    )
