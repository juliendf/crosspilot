"""Local authentication service (Phase 2 of the self-hosting migration).

Replaces Firebase Auth with self-contained email/password auth:

* Argon2id password hashing via ``pwdlib.PasswordHash.recommended()``.
* HS256 JWT access tokens (claims: ``sub``, ``role``, ``type``, ``tv``,
  ``iat``, ``exp``) signed with ``SECRET_KEY``. The ``tv`` claim carries the
  user's ``token_version``; it is verified against the database on every
  authenticated request so password changes and admin resets revoke
  outstanding access tokens immediately.
* Opaque refresh tokens (``secrets.token_urlsafe(48)``) stored as SHA-256
  hex digests in the ``refresh_tokens`` table, with rotation + revocation.

All database work is synchronous and short-lived; route handlers run these
helpers via ``asyncio.to_thread``.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import HTTPException, status
from pwdlib import PasswordHash
from sqlalchemy.exc import IntegrityError

from config import get_settings
from db.models import AppSetting, RefreshToken, User, utc_now
from db.session import get_db_session
from models.auth import AuthUser
from models.user import UserRole, UserTier

logger = logging.getLogger(__name__)

_password_hasher = PasswordHash.recommended()

REFRESH_TOKEN_COOKIE = "cp_refresh_token"

# Single-row marker in ``app_settings`` recording that the bootstrap-admin
# slot (first registrant when ADMIN_EMAIL is not configured) has been used.
BOOTSTRAP_ADMIN_SETTING_KEY = "bootstrap_admin_claimed"

# Precomputed hash for the constant-time login path: when the account does
# not exist, an equivalent Argon2id verification still runs so response
# timing cannot be used to enumerate registered emails.
_DUMMY_PASSWORD_HASH = _password_hasher.hash("crosspilot-timing-dummy")


def hash_password(password: str) -> str:
    """Hash a plaintext password with Argon2id.

    Args:
        password: Plaintext password.

    Returns:
        Argon2id hash string (includes salt and parameters).
    """
    return _password_hasher.hash(password)


def verify_password(plain: str, hashed: Optional[str]) -> bool:
    """Verify a plaintext password against a stored hash.

    Args:
        plain: Plaintext password attempt.
        hashed: Stored hash (or None when the row predates local auth).

    Returns:
        True when the password matches; False for invalid or missing hashes.
    """
    if not hashed or not plain:
        return False
    try:
        return _password_hasher.verify(plain, hashed)
    except Exception:
        # Any hash-format/verification error is an authentication failure,
        # never a server error.
        return False


def create_access_token(
    user_id: str,
    role: str,
    token_version: Optional[int] = None,
) -> str:
    """Sign an HS256 JWT access token.

    Args:
        user_id: Authenticated user identifier (JWT ``sub`` claim).
        role: User role string ("user" or "admin").
        token_version: Value embedded as the ``tv`` claim. When omitted the
            current value is read from the users row (0 when it is missing).

    Returns:
        Encoded JWT string.
    """
    settings = get_settings()
    if token_version is None:
        token_version = get_user_token_version(user_id)
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "role": role,
        "type": "access",
        "tv": int(token_version or 0),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    """Decode and validate an access token.

    Args:
        token: Encoded JWT string.

    Returns:
        The decoded claims dict.

    Raises:
        jwt.ExpiredSignatureError: The token is past its ``exp`` claim.
        jwt.InvalidTokenError: Bad signature, malformed token, or a token
            whose ``type`` claim is not ``"access"``.
    """
    settings = get_settings()
    payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("Wrong token type")
    return payload


def _hash_refresh_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of a raw refresh token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _auth_user_from_row(user: User) -> AuthUser:
    """Build an AuthUser model from a User ORM row."""
    return AuthUser(
        id=user.id,
        email=user.email,
        name=user.name,
        role=UserRole(user.role or "user"),
        tier=UserTier(user.tier or "free"),
        beta_approved=bool(user.beta_approved),
    )


def get_user_by_id(user_id: str) -> Optional[AuthUser]:
    """Look up a user row by ID (used by /api/auth/me)."""
    with get_db_session() as session:
        user = session.get(User, user_id)
        return _auth_user_from_row(user) if user else None


def get_user_token_version(user_id: str) -> int:
    """Return the user's ``token_version`` (0 for unknown/missing rows)."""
    with get_db_session() as session:
        user = session.get(User, user_id)
        return (user.token_version or 0) if user else 0


def get_user_auth_state(user_id: str) -> Optional[dict]:
    """Return the auth-relevant state of a user row.

    Args:
        user_id: Candidate user identifier (JWT ``sub`` claim).

    Returns:
        ``{"token_version": int}`` when the row exists, ``None`` otherwise.
        The auth middleware treats ``None`` as "unknown identity" and rejects
        the request, so a deleted account cannot be resurrected by replaying
        an unexpired access token.
    """
    with get_db_session() as session:
        user = session.get(User, user_id)
        if user is None:
            return None
        return {"token_version": user.token_version or 0}


def increment_token_version(user_id: str) -> int:
    """Bump ``token_version`` so outstanding access tokens stop verifying.

    Called on password change / admin password reset. Account deletion does
    not need it: the middleware rejects tokens whose ``sub`` has no row.

    Args:
        user_id: Owner of the tokens to invalidate.

    Returns:
        The new ``token_version`` (0 when the row does not exist).
    """
    with get_db_session() as session:
        user = session.get(User, user_id)
        if user is None:
            return 0
        user.token_version = (user.token_version or 0) + 1
        return user.token_version


def _claim_bootstrap_admin(session) -> bool:
    """Atomically claim the one-time bootstrap-admin slot.

    Inserts a dedicated single-row marker in ``app_settings`` inside the
    caller's transaction. The primary-key uniqueness makes the claim atomic
    on both SQLite and PostgreSQL: concurrent registrations serialize on
    the row insert and exactly one committed transaction wins, so parallel
    signups (e.g. under ``asyncio.gather()``) can never produce more than
    one bootstrap admin. The marker commits together with the user row, so
    a rolled-back registration never burns the slot. The claim is refused
    outright when the ``users`` table is already populated, so instances
    upgraded from a version without the marker are never re-bootstrapped.

    Args:
        session: Active SQLAlchemy session sharing the registration
            transaction.

    Returns:
        True when the caller won the claim, False when the database
        already contained users (upgraded instance, no retroactive
        promotion) or a concurrent registration claimed the slot first.
    """
    # Upgraded instances: a pre-existing user table means the bootstrap
    # slot was already consumed in spirit, even though the marker row was
    # only introduced by this version. Never promote a later registrant.
    if session.query(User.id).first() is not None:
        return False
    try:
        with session.begin_nested():
            session.add(
                AppSetting(
                    key=BOOTSTRAP_ADMIN_SETTING_KEY,
                    value_json={"claimedAt": utc_now().isoformat()},
                )
            )
            session.flush()
    except IntegrityError:
        # Another concurrent registration claimed the slot first; the
        # savepoint rollback keeps the outer transaction usable.
        return False
    return True


def register_user(
    email: str,
    password: str,
    name: str,
    invite_code: Optional[str] = None,
) -> tuple[AuthUser, str]:
    """Register a new user account.

    The duplicate-email check runs BEFORE the expensive Argon2id hash so
    repeated registrations of an already-registered address cannot burn
    CPU (DoS guard); the IntegrityError fallback still covers concurrent
    duplicate-email races that pass the pre-check.

    Args:
        email: Email address (expected normalized/lowercase by the caller).
        password: Plaintext password (validated by the request model).
        name: Display name.
        invite_code: Optional invite code when REQUIRE_INVITE_CODE=true.

    Returns:
        Tuple of (AuthUser, refresh_token). The refresh token is returned
        raw once and never stored in plaintext.

    Raises:
        HTTPException: 403 when registration is locked or the invite code is
            invalid; 409 when the email already exists.
    """
    settings = get_settings()
    email = email.strip().lower()

    if not settings.allow_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is disabled by the administrator",
        )

    if settings.require_invite_code:
        expected = settings.effective_invite_code
        supplied = invite_code or ""
        if not expected or not hmac.compare_digest(supplied, expected):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid invite code",
            )

    with get_db_session() as session:
        # CPU-expensive hashing must never run for an already-registered
        # email: check for duplicates first, inside the same transaction.
        existing = (
            session.query(User).filter(User.email == email).one_or_none()
        )
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists",
            )

        admin_email = settings.admin_email.strip().lower()
        if admin_email:
            # Explicit ADMIN_EMAIL: only that address is ever promoted; the
            # first registrant stays a regular user.
            is_admin = email == admin_email
        else:
            # Self-hosted Setup Wizard bootstrap: the first registrant
            # becomes admin, guarded by the transactional marker claim so
            # concurrent registrations yield at most one admin.
            is_admin = _claim_bootstrap_admin(session)
        role = (UserRole.ADMIN if is_admin else UserRole.USER).value

        hashed = hash_password(password)

        user = User(
            id=uuid.uuid4().hex[:32],
            email=email,
            password_hash=hashed,
            name=name.strip() or "Athlete",
            tier=settings.effective_default_tier,
            role=role,
            beta_approved=True,
        )
        session.add(user)
        try:
            session.flush()
        except IntegrityError:
            # Concurrent duplicate signup hit the unique email index.
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists",
            )
        auth_user = _auth_user_from_row(user)

    refresh_token = issue_refresh_token(auth_user.id)
    return auth_user, refresh_token


def authenticate_user(email: str, password: str) -> tuple[AuthUser, str]:
    """Authenticate an email/password pair.

    A constant-time guard runs a dummy Argon2id verification when the
    account does not exist, so response timing cannot be used to enumerate
    registered email addresses.

    Args:
        email: Email address (expected normalized/lowercase by the caller).
        password: Plaintext password.

    Returns:
        Tuple of (AuthUser, refresh_token).

    Raises:
        HTTPException: 401 on unknown email or wrong password (identical
            response either way).
    """
    email = email.strip().lower()
    with get_db_session() as session:
        user = session.query(User).filter(User.email == email).one_or_none()

    if user is None or not user.password_hash:
        # Enumerate-resistant: burn the same Argon2id work as a real check.
        verify_password(password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    auth_user = _auth_user_from_row(user)
    refresh_token = issue_refresh_token(user.id)
    return auth_user, refresh_token


def issue_refresh_token(user_id: str) -> str:
    """Create and store a new opaque refresh token for a user.

    Args:
        user_id: Owner of the token.

    Returns:
        The raw token (only its SHA-256 digest is persisted).
    """
    raw_token = secrets.token_urlsafe(48)
    settings = get_settings()
    with get_db_session() as session:
        session.add(
            RefreshToken(
                id=uuid.uuid4().hex[:32],
                user_id=user_id,
                token_hash=_hash_refresh_token(raw_token),
                expires_at=utc_now()
                + timedelta(days=settings.refresh_token_expire_days),
            )
        )
    return raw_token


def rotate_refresh_token(raw_token: str) -> tuple[str, AuthUser, str]:
    """Rotate a refresh token: revoke the old one, issue a fresh pair.

    Args:
        raw_token: Raw refresh token from the request cookie.

    Returns:
        Tuple of (new_refresh_token, AuthUser, access_token).

    Raises:
        HTTPException: 401 when the token is missing, unknown, revoked or
            expired.
    """
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token",
        )

    token_hash = _hash_refresh_token(raw_token)
    settings = get_settings()
    with get_db_session() as session:
        row = (
            session.query(RefreshToken)
            .filter(RefreshToken.token_hash == token_hash)
            .one_or_none()
        )
        if row is None or row.revoked_at is not None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid refresh token",
            )
        expires_at = row.expires_at
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at is not None and expires_at <= utc_now():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token expired",
            )

        user = session.get(User, row.user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid refresh token",
            )

        auth_user = _auth_user_from_row(user)
        token_version = user.token_version or 0

        # Atomically revoke the presented token: only one concurrent request
        # can win the conditional UPDATE, so a single refresh token cannot
        # be replayed in parallel.
        updated = (
            session.query(RefreshToken)
            .filter(RefreshToken.id == row.id, RefreshToken.revoked_at.is_(None))
            .update({"revoked_at": utc_now()}, synchronize_session=False)
        )
        if updated != 1:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid refresh token",
            )

        new_raw = secrets.token_urlsafe(48)
        session.add(
            RefreshToken(
                id=uuid.uuid4().hex[:32],
                user_id=user.id,
                token_hash=_hash_refresh_token(new_raw),
                expires_at=utc_now()
                + timedelta(days=settings.refresh_token_expire_days),
            )
        )

    access_token = create_access_token(
        auth_user.id, auth_user.role.value, token_version
    )
    return new_raw, auth_user, access_token


def revoke_refresh_token(raw_token: str) -> None:
    """Revoke a refresh token (idempotent; unknown tokens are ignored)."""
    if not raw_token:
        return
    with get_db_session() as session:
        row = (
            session.query(RefreshToken)
            .filter(RefreshToken.token_hash == _hash_refresh_token(raw_token))
            .one_or_none()
        )
        if row is not None and row.revoked_at is None:
            row.revoked_at = utc_now()


def revoke_all_refresh_tokens(user_id: str) -> None:
    """Revoke every active refresh token owned by a user."""
    now = utc_now()
    with get_db_session() as session:
        rows = (
            session.query(RefreshToken)
            .filter(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .all()
        )
        for row in rows:
            row.revoked_at = now


def update_password(user_id: str, new_password: str) -> None:
    """Update a user's password hash and bump ``token_version``.

    Bumping ``token_version`` invalidates every outstanding JWT access token
    for the account (they embed the previous value as the ``tv`` claim).
    Used by auth endpoints (change password) and the CLI.
    """
    hashed = hash_password(new_password)
    with get_db_session() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )
        user.password_hash = hashed
        user.token_version = (user.token_version or 0) + 1


def change_password(user_id: str, current_password: str, new_password: str) -> str:
    """Change a user's password (blocking; run via asyncio.to_thread).

    Verifies the current password, updates the hash, revokes every active
    refresh token for the user and issues a fresh one.

    Args:
        user_id: Authenticated user identifier.
        current_password: Plaintext password currently on the account.
        new_password: Replacement plaintext password (validated upstream).

    Returns:
        The raw new refresh token.

    Raises:
        HTTPException: 400 when the current password is wrong; 404 when the
            user row is missing.
    """
    with get_db_session() as session:
        row = session.get(User, user_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )
        stored_hash = row.password_hash

    if not verify_password(current_password, stored_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    update_password(user_id, new_password)
    revoke_all_refresh_tokens(user_id)
    return issue_refresh_token(user_id)


def ensure_local_single_user() -> AuthUser:
    """Get-or-create the single local user for AUTH_MODE=none.

    Returns:
        The AuthUser for ``id="local-user"`` (role=admin, tier=elite).

    Concurrent boot requests race on the insert; the SAVEPOINT + re-read
    turns a lost race into a plain read instead of a 500.
    """
    with get_db_session() as session:
        user = session.get(User, "local-user")
        if user is None:
            try:
                with session.begin_nested():
                    session.add(
                        User(
                            id="local-user",
                            name="Athlete",
                            role=UserRole.ADMIN.value,
                            tier=UserTier.ELITE.value,
                            beta_approved=True,
                        )
                    )
                    session.flush()
            except IntegrityError:
                # Another worker created it first; re-read instead of failing.
                user = session.get(User, "local-user")
                if user is None:
                    raise
            else:
                user = session.get(User, "local-user")
        return _auth_user_from_row(user)
