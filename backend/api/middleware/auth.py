"""Authentication dependency (Phase 2, local auth).

Replaces Firebase ID-token verification with local JWT access tokens.
In ``AUTH_MODE=none`` (single-user homelab), every request is authenticated
as the auto-provisioned ``local-user`` admin without any token.
"""

import logging
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from config import get_settings
from services import auth_service

logger = logging.getLogger(__name__)

security = HTTPBearer(auto_error=False)


async def get_current_user_id(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> str:
    """Resolve the authenticated user ID from the request.

    Returns:
        The user ID (JWT ``sub`` claim, or ``"local-user"`` in single-user
        mode).

    Raises:
        HTTPException: 403 when a bearer token is missing in AUTH_MODE=local
            (preserves the missing-header status code contract); 401 on an
            expired or invalid token.
    """
    settings = get_settings()

    if settings.auth_mode == "none":
        # Single-user homelab mode: no tokens, one implicit admin user.
        import asyncio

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
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception:
        logger.exception("Unexpected error during token verification")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload["sub"]
