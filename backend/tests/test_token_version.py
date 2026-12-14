"""Regression tests for issue #20: deleted users must not be able to
recreate their account by replaying an unexpired access token.

Covers:
    - JWT ``sub`` without a matching users row -> 401 on every protected
      route, and the row is never auto-created.
    - ``tv`` (token_version) claim verification against the users row.
    - token_version bumps on password change and admin password reset
      invalidate outstanding access tokens.
    - AUTH_MODE=none keeps working (no tokens, implicit admin).
"""

import jwt as pyjwt
import pytest
from httpx import AsyncClient, ASGITransport
from unittest.mock import patch

from config import get_settings, reset_settings_cache
from db.models import User
from db.session import get_db_session
from main import app
from services import auth_service
from services.storage_service import delete_user_data

pytestmark = pytest.mark.usefixtures("test_database")

REGISTER_BODY = {
    "email": "athlete@example.com",
    "password": "sup3r-secret-pass",
    "name": "Athlete One",
}


@pytest.fixture
def auth_env():
    """Run the test with fresh, deterministic local-auth settings."""
    previous = dict(get_settings().model_dump())
    settings = get_settings()
    settings.environment = "development"
    settings.auth_mode = "local"
    if not settings.secret_key or len(settings.secret_key) < 32:
        settings.secret_key = "test-secret-key-0123456789-abcdefghij"
    settings.allow_registration = True
    settings.require_invite_code = False
    settings.cookie_secure = False
    yield settings
    for key, value in previous.items():
        setattr(settings, key, value)
    reset_settings_cache()


async def _client() -> AsyncClient:
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


def _user_count() -> int:
    with get_db_session() as session:
        return session.query(User).count()


def _get_user(user_id: str) -> User | None:
    with get_db_session() as session:
        return session.get(User, user_id)


class TestDeletedUserTokenRejected:
    async def test_deleted_user_token_rejected_and_row_not_recreated(
        self, auth_env
    ):
        """Replaying an unexpired token after account deletion -> 401 everywhere."""
        async with await _client() as ac:
            register = await ac.post("/api/auth/register", json=REGISTER_BODY)
            assert register.status_code == 200
            stale_token = register.json()["accessToken"]
            stale_headers = {"Authorization": f"Bearer {stale_token}"}

            # Sanity check before deletion.
            me = await ac.get("/api/auth/me", headers=stale_headers)
            assert me.status_code == 200

            user_id = register.json()["user"]["id"]
            delete_user_data(user_id)
            assert _user_count() == 0

            # Protected routes must reject the stale token...
            profile = await ac.get("/api/users/profile", headers=stale_headers)
            assert profile.status_code == 401
            history = await ac.get("/api/workouts/history", headers=stale_headers)
            assert history.status_code == 401
            me = await ac.get("/api/auth/me", headers=stale_headers)
            assert me.status_code == 401

            # ...and no users row may be resurrected.
            assert _user_count() == 0

    async def test_missing_sub_claim_rejected(self, auth_env):
        """A token without a usable sub claim -> 401, no DB resurrection."""
        settings = get_settings()
        no_sub = pyjwt.encode(
            {"type": "access", "role": "user", "tv": 0,
             "iat": 0, "exp": 9999999999},
            settings.secret_key,
            algorithm="HS256",
        )
        async with await _client() as ac:
            response = await ac.get(
                "/api/users/profile",
                headers={"Authorization": f"Bearer {no_sub}"},
            )
        assert response.status_code == 401
        assert _user_count() == 0

    async def test_unexpected_decode_error_returns_401(self, auth_env):
        """An unexpected error during verification maps to 401, not 500."""
        settings = get_settings()
        token = pyjwt.encode(
            {"sub": "someone", "type": "access", "role": "user", "tv": 0,
             "iat": 0, "exp": 9999999999},
            settings.secret_key,
            algorithm="HS256",
        )
        with patch(
            "api.middleware.auth.auth_service.decode_access_token",
            side_effect=RuntimeError("boom"),
        ):
            async with await _client() as ac:
                response = await ac.get(
                    "/api/users/profile",
                    headers={"Authorization": f"Bearer {token}"},
                )
        assert response.status_code == 401

    async def test_unknown_signed_identity_rejected(self, auth_env):
        """A token signed with the server key but for a non-existent sub -> 401."""
        settings = get_settings()
        ghost = pyjwt.encode(
            {"sub": "ghost-user", "type": "access", "role": "user", "tv": 0,
             "iat": 0, "exp": 9999999999},
            settings.secret_key,
            algorithm="HS256",
        )
        async with await _client() as ac:
            response = await ac.get(
                "/api/users/profile",
                headers={"Authorization": f"Bearer {ghost}"},
            )
        assert response.status_code == 401
        assert _user_count() == 0


class TestTokenVersionVerification:
    async def test_mismatched_tv_claim_rejected(self, auth_env):
        """A token whose tv does not match the row's token_version -> 401."""
        settings = get_settings()
        with get_db_session() as session:
            session.add(User(id="victim", email="victim@example.com", token_version=1))

        stale = pyjwt.encode(
            {"sub": "victim", "type": "access", "role": "user", "tv": 0,
             "iat": 0, "exp": 9999999999},
            settings.secret_key,
            algorithm="HS256",
        )
        fresh = auth_service.create_access_token("victim", "user")

        async with await _client() as ac:
            rejected = await ac.get(
                "/api/auth/me", headers={"Authorization": f"Bearer {stale}"}
            )
            accepted = await ac.get(
                "/api/auth/me", headers={"Authorization": f"Bearer {fresh}"}
            )
        assert rejected.status_code == 401
        assert accepted.status_code == 200

    async def test_missing_tv_claim_rejected(self, auth_env):
        """Pre-migration tokens without a tv claim must not pass silently."""
        settings = get_settings()
        with get_db_session() as session:
            session.add(User(id="legacy", email="legacy@example.com"))

        legacy = pyjwt.encode(
            {"sub": "legacy", "type": "access", "role": "user",
             "iat": 0, "exp": 9999999999},
            settings.secret_key,
            algorithm="HS256",
        )
        async with await _client() as ac:
            response = await ac.get(
                "/api/auth/me", headers={"Authorization": f"Bearer {legacy}"}
            )
        assert response.status_code == 401

    async def test_change_password_invalidates_old_access_token(self, auth_env):
        """Password change bumps token_version: old access 401, new one 200."""
        async with await _client() as ac:
            register = await ac.post("/api/auth/register", json=REGISTER_BODY)
            old_access = register.json()["accessToken"]
            headers = {"Authorization": f"Bearer {old_access}"}

            change = await ac.post(
                "/api/auth/change-password",
                json={
                    "currentPassword": "sup3r-secret-pass",
                    "newPassword": "brand-new-password-1",
                },
                headers=headers,
            )
            assert change.status_code == 200

            # The old access token is revoked even though it is not expired.
            me_old = await ac.get("/api/auth/me", headers=headers)
            assert me_old.status_code == 401

            # Logging in with the new password yields a working token.
            login = await ac.post(
                "/api/auth/login",
                json={
                    "email": "athlete@example.com",
                    "password": "brand-new-password-1",
                },
            )
            assert login.status_code == 200
            me_new = await ac.get(
                "/api/auth/me",
                headers={
                    "Authorization": f"Bearer {login.json()['accessToken']}"
                },
            )
            assert me_new.status_code == 200

    async def test_admin_reset_invalidates_old_access_token(self, auth_env):
        """Admin password reset bumps token_version for the target user."""
        async with await _client() as ac:
            admin = await ac.post("/api/auth/register", json=REGISTER_BODY)
            admin_headers = {
                "Authorization": f"Bearer {admin.json()['accessToken']}"
            }

            target_register = await ac.post("/api/auth/register", json={
                "email": "target@example.com",
                "password": "target-password-1",
                "name": "Target",
            })
            target_id = target_register.json()["user"]["id"]
            target_old_access = target_register.json()["accessToken"]

            reset = await ac.post(
                f"/api/admin/users/{target_id}/reset-password",
                headers=admin_headers,
            )
            assert reset.status_code == 200
            temporary_password = reset.json()["temporaryPassword"]

            # Target's old access token is dead.
            me_old = await ac.get(
                "/api/auth/me",
                headers={"Authorization": f"Bearer {target_old_access}"},
            )
            assert me_old.status_code == 401

            # The admin can log the target in with the temporary password.
            login = await ac.post("/api/auth/login", json={
                "email": "target@example.com",
                "password": temporary_password,
            })
            assert login.status_code == 200
            me_new = await ac.get(
                "/api/auth/me",
                headers={
                    "Authorization": f"Bearer {login.json()['accessToken']}"
                },
            )
            assert me_new.status_code == 200


class TestAuthModeNoneStillWorks:
    async def test_protected_route_without_token_resolves_local_user(
        self, auth_env
    ):
        """AUTH_MODE=none: no bearer token, implicit admin, profile works."""
        auth_env.auth_mode = "none"

        async with await _client() as ac:
            profile = await ac.get("/api/users/profile")
            me = await ac.get("/api/auth/me")

        assert profile.status_code == 200
        assert profile.json()["id"] == "local-user"
        assert me.status_code == 200
        assert me.json()["id"] == "local-user"
        # The single user exists and was not duplicated.
        assert _user_count() == 1
        assert _get_user("local-user") is not None
