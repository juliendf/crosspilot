"""Local auth routes (Phase 2): register, login, refresh, logout,
change-password, me.

Access tokens are short-lived JWTs returned in the JSON body. Refresh tokens
are opaque, stored hashed, and delivered exclusively via an HttpOnly cookie
scoped to ``Path=/api/auth``.
"""

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from api.middleware.auth import get_current_user_id
from api.middleware.rate_limit import DatabaseRateLimiter, RateLimitUnavailable
from config import get_settings
from models.auth import (
    AuthResponse,
    AuthUser,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    TokenRefreshResponse,
)
from services import auth_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

login_limiter = DatabaseRateLimiter("login", 10, 300)

# Registration abuse protection: 5 attempts per hour keyed independently by
# client IP (transport-level peer address) and normalized email, so flooding
# one address from many IPs (or one IP with many addresses) is capped.
REGISTER_MAX_REQUESTS = 5
REGISTER_WINDOW_SECONDS = 3600

register_limiter = DatabaseRateLimiter(
    "register", REGISTER_MAX_REQUESTS, REGISTER_WINDOW_SECONDS
)


def _set_refresh_cookie(response: Response, raw_token: str) -> None:
    """Attach the HttpOnly refresh cookie to the response."""
    settings = get_settings()
    response.set_cookie(
        key=auth_service.REFRESH_TOKEN_COOKIE,
        value=raw_token,
        httponly=True,
        samesite="lax",
        path="/api/auth",
        secure=settings.cookie_secure,
        max_age=settings.refresh_token_expire_days * 24 * 3600,
    )


def _delete_refresh_cookie(response: Response) -> None:
    """Remove the refresh cookie from the client.

    Attributes mirror the set path exactly (including ``Secure``) so HTTPS
    browsers reliably clear the cookie.
    """
    response.delete_cookie(
        key=auth_service.REFRESH_TOKEN_COOKIE,
        path="/api/auth",
        httponly=True,
        samesite="lax",
        secure=get_settings().cookie_secure,
    )


def _read_refresh_cookie(request: Request) -> str:
    """Extract the raw refresh token from cookies (401 when missing)."""
    raw = request.cookies.get(auth_service.REFRESH_TOKEN_COOKIE)
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token",
        )
    return raw


async def _consume_login_slot(key: str) -> None:
    """Consume one login-limiter slot for ``key``.

    Raises:
        HTTPException: 429 when the window is exhausted; 503 on limiter
            infrastructure failure (fail closed).
    """
    try:
        allowed = await login_limiter.is_allowed(key)
    except RateLimitUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service temporarily unavailable",
        )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Try again later.",
        )


async def _consume_register_slot(key: str) -> None:
    """Consume one registration-limiter slot for ``key``.

    Raises:
        HTTPException: 429 when the window is exhausted; 503 on limiter
            infrastructure failure (fail closed).
    """
    try:
        allowed = await register_limiter.is_allowed(key)
    except RateLimitUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service temporarily unavailable",
        )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts. Try again later.",
        )


def _client_ip(request: Request) -> str:
    """Return the transport-level client address for rate-limit keying.

    Only the ASGI ``request.client`` peer address is trusted: the
    ``X-Forwarded-For`` header is attacker-controlled unless a trusted
    reverse proxy normalizes it upstream, so it is never used here.
    Deployments behind a proxy should rely on real-IP middlewares that
    rewrite ``request.client`` from a trusted source.
    """
    return request.client.host if request.client else "unknown"


@router.post("/register", response_model=AuthResponse)
async def register(
    payload: RegisterRequest, request: Request, response: Response
) -> AuthResponse:
    """Create a new account and start an authenticated session.

    Rate-limited via ``DatabaseRateLimiter("register", 5, 3600)`` keyed both
    by the normalized email and by the client IP address.

    Returns:
        AuthResponse with the access token and public user fields.

    Raises:
        HTTPException: 403 registration locked / invalid invite code; 409
            duplicate email; 429 too many attempts; 503 limiter unavailable.
    """
    email = payload.email.strip().lower()
    await _consume_register_slot(f"register:ip:{_client_ip(request)}")
    await _consume_register_slot(f"register:email:{email}")
    user, refresh_token = await asyncio.to_thread(
        auth_service.register_user,
        payload.email,
        payload.password,
        payload.name,
        payload.inviteCode,
    )
    _set_refresh_cookie(response, refresh_token)
    return AuthResponse(
        accessToken=await asyncio.to_thread(
            auth_service.create_access_token, user.id, user.role.value
        ),
        user=user,
    )


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest, response: Response) -> AuthResponse:
    """Authenticate with email/password and start a session.

    Rate-limited via ``DatabaseRateLimiter("login", 10, 300)`` keyed by the
    normalized email address.

    Returns:
        AuthResponse with the access token and public user fields.

    Raises:
        HTTPException: 401 invalid credentials; 429 too many attempts; 503
            limiter unavailable.
    """
    await _consume_login_slot(f"login:{payload.email.strip().lower()}")
    user, refresh_token = await asyncio.to_thread(
        auth_service.authenticate_user, payload.email, payload.password
    )
    _set_refresh_cookie(response, refresh_token)
    return AuthResponse(
        accessToken=await asyncio.to_thread(
            auth_service.create_access_token, user.id, user.role.value
        ),
        user=user,
    )


@router.post("/refresh", response_model=TokenRefreshResponse)
async def refresh(request: Request, response: Response) -> TokenRefreshResponse:
    """Rotate the refresh token and mint a new access token.

    The new refresh token replaces the old one in the cookie (rotation);
    the old token is revoked server-side.

    Returns:
        TokenRefreshResponse with a fresh access token.

    Raises:
        HTTPException: 401 when the cookie is missing or the token is
            invalid, revoked or expired.
    """
    raw_token = _read_refresh_cookie(request)
    new_refresh, _user, access_token = await asyncio.to_thread(
        auth_service.rotate_refresh_token, raw_token
    )
    _set_refresh_cookie(response, new_refresh)
    return TokenRefreshResponse(accessToken=access_token)


@router.post("/logout")
async def logout(request: Request, response: Response) -> dict:
    """Revoke the refresh token in the cookie and clear the cookie.

    Returns:
        ``{"message": "Logged out"}``. Idempotent: succeeds even when no
        cookie is present.
    """
    raw = request.cookies.get(auth_service.REFRESH_TOKEN_COOKIE)
    if raw:
        await asyncio.to_thread(auth_service.revoke_refresh_token, raw)
    _delete_refresh_cookie(response)
    return {"message": "Logged out"}


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    user_id: str = Depends(get_current_user_id),
) -> dict:
    """Change the caller's password.

    Verifies ``currentPassword``, updates the password hash, revokes all
    existing refresh tokens (including the one in the cookie) and issues a
    fresh refresh cookie. The blocking password work runs off the event
    loop via ``asyncio.to_thread``.

    Returns:
        ``{"message": "Password updated"}``.

    Raises:
        HTTPException: 400 in AUTH_MODE=none or wrong current password; 404
            when the profile row is missing.
    """
    settings = get_settings()
    if settings.auth_mode == "none":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password changes are not available in single-user mode",
        )

    fresh = await asyncio.to_thread(
        auth_service.change_password,
        user_id,
        payload.currentPassword,
        payload.newPassword,
    )
    _set_refresh_cookie(response, fresh)
    return {"message": "Password updated"}


@router.get("/me", response_model=AuthUser)
async def me(user_id: str = Depends(get_current_user_id)) -> AuthUser:
    """Return the authenticated user's public profile.

    Raises:
        HTTPException: 404 when the profile row is missing.
    """
    profile = await asyncio.to_thread(auth_service.get_user_by_id, user_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    return profile
