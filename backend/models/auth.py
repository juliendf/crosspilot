"""Auth request/response models (Phase 2, local auth).

Field names use camelCase for JSON-facing payloads to match the project's
schema style.
"""

from typing import Optional

from pydantic import BaseModel, EmailStr, Field

from models.user import UserRole, UserTier


class RegisterRequest(BaseModel):
    """Payload for POST /api/auth/register."""

    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    name: str = Field(..., min_length=1, max_length=100)
    inviteCode: Optional[str] = None


class LoginRequest(BaseModel):
    """Payload for POST /api/auth/login."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class AuthUser(BaseModel):
    """Public representation of an authenticated user."""

    id: str
    email: Optional[str] = None
    name: str
    role: UserRole
    tier: UserTier
    beta_approved: bool


class AuthResponse(BaseModel):
    """Login/register response with an access token."""

    accessToken: str
    tokenType: str = "bearer"
    user: AuthUser


class TokenRefreshResponse(BaseModel):
    """Refresh response; the new refresh token travels in a cookie only."""

    accessToken: str
    tokenType: str = "bearer"


class ChangePasswordRequest(BaseModel):
    """Payload for POST /api/auth/change-password."""

    currentPassword: str = Field(..., min_length=1, max_length=128)
    newPassword: str = Field(..., min_length=8, max_length=128)
