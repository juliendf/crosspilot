"""Authentication dependency (Phase 2, local auth).

Replaces Firebase ID-token verification with local JWT access tokens.
In ``AUTH_MODE=none`` (single-user homelab), every request is authenticated
as the auto-provisioned ``local-user`` admin without any token.
"""

import asyncio
import logging
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from config import get_settings
from services import auth_service

logger = logging.getLogger(__name__)

security = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    """Build a 401 with the standard Bearer challenge header."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user_id(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> str:
    """Resolve the authenticated user ID from the request.

    In AUTH_MODE=local the JWT must (a) verify cryptographically and by
    expiry, (b) reference a ``users`` row that still exists, and (c) carry a
    ``tv`` claim matching the row's ``token_version``. Condition (b) prevents
    a deleted account from being resurrected by replaying an unexpired token;
    condition (c) lets password changes and admin resets revoke outstanding
    access tokens immediately.

    Returns:
        The user ID (JWT ``sub`` claim, or ``"local-user"`` in single-user
        mode).

    Raises:
        HTTPException: 403 when a bearer token is missing in AUTH_MODE=local
            (preserves the missing-header status code contract); 401 on an
            expired, invalid, revoked token or an unknown/deleted identity.
    """
    settings = get_settings()

    if settings.auth_mode == "none":
        # Single-user homelab mode: no tokens, one implicit admin user.
        await asyncio.to_thread(auth_service.ensure_local_single_user)
        return "local-user"

    if credentials is None:
        # Keep the existing missing-header contract (403) expected by API
        # clients and the test suite.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authenticated",
        )

    token = credentials.credentials
    try:
        payload = auth_service.decode_access_token(token)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Token expired")
    except jwt.InvalidTokenError:
        raise _unauthorized("Invalid token")
    except Exception:
        logger.exception("Unexpected error during token verification")
        raise _unauthorized("Authentication failed")

    user_id = payload.get("sub")
    if not user_id:
        raise _unauthorized("Invalid token")

    # Database-backed state check: kept off the event loop. A valid signature
    # is not enough — the identity must still exist and honour token_version.
    auth_state = await asyncio.to_thread(auth_service.get_user_auth_state, user_id)
    if auth_state is None:
        logger.warning("Rejected token for unknown/deleted user id %s", user_id)
        raise _unauthorized("User account no longer exists")

    token_version = payload.get("tv")
    if token_version is None or int(token_version) != auth_state["token_version"]:
        raise _unauthorized("Token revoked, please sign in again")

    return user_id
