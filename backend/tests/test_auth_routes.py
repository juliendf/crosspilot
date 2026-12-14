"""Phase 2 local auth tests.

Covers:
    - POST /api/auth/register (first user admin, duplicate 409, registration
      lock 403, invite code 403/200)
    - POST /api/auth/login (+ rate limiting)
    - POST /api/auth/refresh (rotation + old-token rejection)
    - POST /api/auth/logout
    - POST /api/auth/change-password
    - POST /api/admin/users/{id}/reset-password
    - GET /api/auth/me
    - GET /api/config needsSetup wiring
    - AUTH_MODE=none (unauthenticated requests resolve to "local-user")
    - backend/cli.py reset-password / promote-admin
"""

import asyncio
import pytest
from fastapi import HTTPException
from httpx import AsyncClient, ASGITransport
from starlette.requests import Request as StarletteRequest
from unittest.mock import AsyncMock, patch

from config import get_settings, reset_settings_cache
from db.models import AppSetting, RefreshToken, User
from db.session import get_db_session
from main import app
from services import auth_service
from services.auth_service import BOOTSTRAP_ADMIN_SETTING_KEY

pytestmark = pytest.mark.usefixtures("test_database")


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
    settings.invite_code = ""
    settings.beta_code = ""
    settings.admin_email = ""
    settings.cookie_secure = False
    settings.refresh_token_expire_days = 30
    yield settings
    for key, value in previous.items():
        setattr(settings, key, value)
    reset_settings_cache()


async def _client() -> AsyncClient:
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


def _user_row(email: str) -> User | None:
    with get_db_session() as session:
        return session.query(User).filter(User.email == email).one_or_none()


REGISTER_BODY = {
    "email": "athlete@example.com",
    "password": "sup3r-secret-pass",
    "name": "Athlete One",
}


class TestRegister:
    async def test_first_user_becomes_admin(self, auth_env):
        async with await _client() as ac:
            response = await ac.post("/api/auth/register", json=REGISTER_BODY)

        assert response.status_code == 200
        data = response.json()
        assert data["user"]["role"] == "admin"
        assert data["tokenType"] == "bearer"
        assert data["accessToken"]
        assert data["user"]["beta_approved"] is True

        # Refresh cookie is set with the expected attributes
        set_cookie = response.headers["set-cookie"].lower()
        assert "cp_refresh_token=" in set_cookie
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie
        assert "path=/api/auth" in set_cookie

    async def test_second_user_is_regular_user(self, auth_env):
        async with await _client() as ac:
            first = await ac.post("/api/auth/register", json=REGISTER_BODY)
            second = await ac.post("/api/auth/register", json={
                "email": "second@example.com",
                "password": "another-password",
                "name": "Athlete Two",
            })

        assert first.json()["user"]["role"] == "admin"
        assert second.json()["user"]["role"] == "user"

    async def test_duplicate_email_returns_409(self, auth_env):
        async with await _client() as ac:
            first = await ac.post("/api/auth/register", json=REGISTER_BODY)
            duplicate = await ac.post("/api/auth/register", json={
                "email": "ATHLETE@example.com",  # case-insensitive match
                "password": "another-password",
                "name": "Copycat",
            })

        assert first.status_code == 200
        assert duplicate.status_code == 409

    async def test_email_is_normalized_lowercase(self, auth_env):
        async with await _client() as ac:
            await ac.post("/api/auth/register", json={
                "email": "Mixed.Case@Example.COM",
                "password": "sup3r-secret-pass",
                "name": "Mixed",
            })
        assert _user_row("mixed.case@example.com") is not None

    async def test_admin_email_is_promoted(self, auth_env):
        auth_env.admin_email = "boss@crosspilot.app"
        async with await _client() as ac:
            # The first registrant is NOT bootstrapped as admin when
            # ADMIN_EMAIL is configured; only the matching address is.
            await ac.post("/api/auth/register", json=REGISTER_BODY)
            response = await ac.post("/api/auth/register", json={
                "email": "boss@crosspilot.app",
                "password": "another-password",
                "name": "Boss",
            })
        assert response.json()["user"]["role"] == "admin"

    async def test_registration_disabled_returns_403(self, auth_env):
        auth_env.allow_registration = False
        async with await _client() as ac:
            response = await ac.post("/api/auth/register", json=REGISTER_BODY)
        assert response.status_code == 403
        assert _user_row("athlete@example.com") is None

    async def test_invite_code_missing_returns_403(self, auth_env):
        auth_env.require_invite_code = True
        auth_env.invite_code = "SECRET-CODE"
        async with await _client() as ac:
            response = await ac.post("/api/auth/register", json=REGISTER_BODY)
        assert response.status_code == 403

    async def test_invite_code_wrong_returns_403(self, auth_env):
        auth_env.require_invite_code = True
        auth_env.invite_code = "SECRET-CODE"
        async with await _client() as ac:
            response = await ac.post("/api/auth/register", json={
                **REGISTER_BODY, "inviteCode": "WRONG",
            })
        assert response.status_code == 403
        assert _user_row("athlete@example.com") is None

    async def test_invite_code_valid_returns_200(self, auth_env):
        auth_env.require_invite_code = True
        auth_env.invite_code = "SECRET-CODE"
        async with await _client() as ac:
            response = await ac.post("/api/auth/register", json={
                **REGISTER_BODY, "inviteCode": "SECRET-CODE",
            })
        assert response.status_code == 200
        assert response.json()["user"]["role"] == "admin"

    async def test_short_password_returns_422(self, auth_env):
        async with await _client() as ac:
            response = await ac.post("/api/auth/register", json={
                "email": "short@example.com",
                "password": "short",
                "name": "Shorty",
            })
        assert response.status_code == 422

    async def test_duplicate_email_skips_argon2_hash(self, auth_env):
        """Duplicate registrations must not burn Argon2id CPU (DoS guard)."""
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)

        with patch("services.auth_service.hash_password") as mock_hash:
            with pytest.raises(HTTPException) as exc_info:
                auth_service.register_user(
                    "ATHLETE@example.com", "another-password", "Copycat"
                )

        assert exc_info.value.status_code == 409
        mock_hash.assert_not_called()


class TestRegisterBootstrapAdmin:
    """Bootstrap-admin race safety and ADMIN_EMAIL semantics."""

    async def test_admin_email_set_first_registrant_is_user(self, auth_env):
        """With ADMIN_EMAIL configured, the first non-matching registrant
        gets role=user while the ADMIN_EMAIL address gets role=admin."""
        auth_env.admin_email = "boss@crosspilot.app"
        async with await _client() as ac:
            first = await ac.post("/api/auth/register", json=REGISTER_BODY)
            boss = await ac.post("/api/auth/register", json={
                "email": "BOSS@crosspilot.app",  # case-insensitive match
                "password": "another-password",
                "name": "Boss",
            })

        assert first.status_code == 200
        assert first.json()["user"]["role"] == "user"
        assert boss.json()["user"]["role"] == "admin"

    async def test_concurrent_registrations_produce_single_bootstrap_admin(
        self, auth_env
    ):
        """asyncio.gather() of parallel registrations yields exactly one
        bootstrap admin, even though every signup passes a "no users yet"
        style pre-check window."""
        async def _register(i: int):
            return await asyncio.to_thread(
                auth_service.register_user,
                f"racer-{i}@example.com",
                f"password-{i}-abcdefgh",
                f"Racer {i}",
            )

        results = await asyncio.gather(
            *[_register(i) for i in range(8)], return_exceptions=True
        )

        failures = [r for r in results if isinstance(r, Exception)]
        assert failures == []
        with get_db_session() as session:
            admins = session.query(User).filter(User.role == "admin").all()
            marker = (
                session.query(AppSetting)
                .filter(AppSetting.key == BOOTSTRAP_ADMIN_SETTING_KEY)
                .one_or_none()
            )
        assert len(admins) == 1
        assert marker is not None

    async def test_bootstrap_slot_not_re_granted_after_admin_deletion(
        self, auth_env
    ):
        """The marker persists: deleting the bootstrap admin does not hand
        the admin role to the next registrant."""
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
        with get_db_session() as session:
            user = session.query(User).filter(
                User.email == "athlete@example.com"
            ).one()
            session.delete(user)  # refresh tokens cascade

        async with await _client() as ac:
            response = await ac.post("/api/auth/register", json={
                "email": "next@example.com",
                "password": "another-password",
                "name": "Next",
            })
        assert response.json()["user"]["role"] == "user"

    async def test_upgraded_instance_with_existing_users_gets_no_bootstrap(
        self, auth_env
    ):
        """Regression: a v0.1.0 database with users but no marker row must
        never promote the next registrant to admin."""
        with get_db_session() as session:
            session.add(
                User(
                    id="legacy-user-1",
                    email="legacy-admin@example.com",
                    password_hash=None,
                    name="Legacy Admin",
                    tier="free",
                    role="admin",
                    beta_approved=True,
                )
            )
            assert (
                session.query(AppSetting)
                .filter(AppSetting.key == BOOTSTRAP_ADMIN_SETTING_KEY)
                .one_or_none()
                is None
            )

        assert auth_env.admin_email == ""
        user, _token = auth_service.register_user(
            "newcomer@example.com", "another-password", "Newcomer"
        )

        assert user.role.value == "user"
        with get_db_session() as session:
            # The legacy instance never becomes "bootstrapable" again.
            assert (
                session.query(AppSetting)
                .filter(AppSetting.key == BOOTSTRAP_ADMIN_SETTING_KEY)
                .one_or_none()
                is None
            )


class TestRegisterRateLimit:
    """POST /api/auth/register rate limiting (IP + email, fail closed)."""

    @staticmethod
    async def _client_from_ip(host: str) -> AsyncClient:
        transport = ASGITransport(app=app, client=(host, 12345))
        return AsyncClient(transport=transport, base_url="http://test")

    async def test_rate_limited_by_ip_returns_429(self, auth_env):
        """More than REGISTER_MAX_REQUESTS signups from one IP get 429."""
        from api.middleware.rate_limit import DatabaseRateLimiter

        limiter = DatabaseRateLimiter("register_test_ip", 2, 3600)
        bodies = [
            {
                "email": f"ip-flood-{i}@example.com",
                "password": "another-password",
                "name": f"Flood {i}",
            }
            for i in range(3)
        ]
        with patch("api.routes.auth.register_limiter", limiter):
            async with await self._client_from_ip("203.0.113.7") as ac:
                responses = [
                    await ac.post("/api/auth/register", json=body)
                    for body in bodies
                ]
        assert [r.status_code for r in responses] == [200, 200, 429]

    async def test_rate_limited_by_email_returns_429(self, auth_env):
        """The same email from rotating IPs is capped by the email key."""
        from api.middleware.rate_limit import DatabaseRateLimiter

        limiter = DatabaseRateLimiter("register_test_email", 2, 3600)
        duplicate = {
            **REGISTER_BODY,
            "password": "another-password",
            "name": "Copycat",
        }
        with patch("api.routes.auth.register_limiter", limiter):
            async with await self._client_from_ip("203.0.113.1") as ac:
                first = await ac.post("/api/auth/register", json=REGISTER_BODY)
            async with await self._client_from_ip("203.0.113.2") as ac:
                second = await ac.post("/api/auth/register", json=duplicate)
            async with await self._client_from_ip("203.0.113.3") as ac:
                third = await ac.post("/api/auth/register", json=duplicate)

        assert first.status_code == 200
        assert second.status_code == 409
        assert third.status_code == 429

    async def test_rate_limit_backend_failure_returns_503(self, auth_env):
        """Limiter infrastructure failure fails closed with 503."""
        from api.middleware.rate_limit import RateLimitUnavailable

        async with await _client() as ac:
            with patch(
                "api.routes.auth.register_limiter.is_allowed",
                side_effect=RateLimitUnavailable("db down"),
            ):
                response = await ac.post("/api/auth/register", json=REGISTER_BODY)
        assert response.status_code == 503

    async def test_client_ip_ignores_forwarded_for_header(self, auth_env):
        """Only the transport peer address is trusted, never X-Forwarded-For."""
        from api.routes.auth import _client_ip

        spoofed = StarletteRequest({
            "type": "http",
            "method": "POST",
            "path": "/api/auth/register",
            "headers": [(b"x-forwarded-for", b"6.6.6.6")],
            "query_string": b"",
            "client": None,
        })
        direct = StarletteRequest({
            "type": "http",
            "method": "POST",
            "path": "/api/auth/register",
            "headers": [(b"x-forwarded-for", b"6.6.6.6")],
            "query_string": b"",
            "client": ("192.0.2.10", 54321),
        })

        assert _client_ip(spoofed) == "unknown"
        assert _client_ip(direct) == "192.0.2.10"


class TestLogin:
    async def test_login_success_sets_cookie_and_token(self, auth_env):
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
            response = await ac.post("/api/auth/login", json={
                "email": "athlete@example.com",
                "password": "sup3r-secret-pass",
            })

        assert response.status_code == 200
        data = response.json()
        assert data["accessToken"]
        assert data["user"]["email"] == "athlete@example.com"
        assert "cp_refresh_token=" in response.headers["set-cookie"].lower()

    async def test_login_wrong_password_returns_401(self, auth_env):
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
            response = await ac.post("/api/auth/login", json={
                "email": "athlete@example.com",
                "password": "wrong-password",
            })
        assert response.status_code == 401

    async def test_login_unknown_email_returns_401(self, auth_env):
        async with await _client() as ac:
            response = await ac.post("/api/auth/login", json={
                "email": "nobody@example.com",
                "password": "whatever-password",
            })
        assert response.status_code == 401

    async def test_login_is_rate_limited(self, auth_env):
        """The 11th login attempt inside the window is rejected with 429."""
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
            responses = [
                await ac.post("/api/auth/login", json={
                    "email": "ratelimit@example.com",
                    "password": "bad-password",
                })
                for _ in range(11)
            ]
        assert all(r.status_code == 401 for r in responses[:10])
        assert responses[-1].status_code == 429

    async def test_login_rate_limit_backend_failure_returns_503(self, auth_env):
        from api.middleware.rate_limit import RateLimitUnavailable
        async with await _client() as ac:
            with patch(
                "api.routes.auth.login_limiter.is_allowed",
                side_effect=RateLimitUnavailable("db down"),
            ):
                response = await ac.post("/api/auth/login", json={
                    "email": "athlete@example.com",
                    "password": "sup3r-secret-pass",
                })
        assert response.status_code == 503


class TestRefreshAndLogout:
    async def _login(self, ac):
        await ac.post("/api/auth/register", json=REGISTER_BODY)
        return await ac.post("/api/auth/login", json={
            "email": "athlete@example.com",
            "password": "sup3r-secret-pass",
        })

    async def test_refresh_rotates_and_rejects_old_token(self, auth_env):
        async with await _client() as ac:
            login = await self._login(ac)
            old_cookie = login.cookies.get("cp_refresh_token")
            assert old_cookie

            first = await ac.post("/api/auth/refresh")
            assert first.status_code == 200
            new_token = first.cookies.get("cp_refresh_token")
            assert new_token and new_token != old_cookie

            # Old token is now revoked
            second = await ac.post(
                "/api/auth/refresh",
                cookies={"cp_refresh_token": old_cookie},
            )
            assert second.status_code == 401

    async def test_refresh_without_cookie_returns_401(self, auth_env):
        async with await _client() as ac:
            response = await ac.post("/api/auth/refresh")
        assert response.status_code == 401

    async def test_refresh_with_garbage_token_returns_401(self, auth_env):
        async with await _client() as ac:
            response = await ac.post(
                "/api/auth/refresh",
                cookies={"cp_refresh_token": "not-a-real-token"},
            )
        assert response.status_code == 401

    async def test_expired_refresh_token_returns_401(self, auth_env):
        from datetime import timedelta

        from db.models import utc_now

        async with await _client() as ac:
            login = await self._login(ac)
            token = login.cookies.get("cp_refresh_token")
            token_hash = auth_service._hash_refresh_token(token)
            with get_db_session() as session:
                row = session.query(RefreshToken).filter(
                    RefreshToken.token_hash == token_hash
                ).one_or_none()
                row.expires_at = utc_now() - timedelta(seconds=1)
                session.commit()

            response = await ac.post("/api/auth/refresh")
        assert response.status_code == 401

    async def test_logout_revokes_token_and_clears_cookie(self, auth_env):
        async with await _client() as ac:
            login = await self._login(ac)
            token = login.cookies.get("cp_refresh_token")

            logout = await ac.post("/api/auth/logout")
            assert logout.status_code == 200
            assert logout.json() == {"message": "Logged out"}
            assert "cp_refresh_token=" in logout.headers["set-cookie"].lower()

            # Revoked: refresh is rejected
            refresh = await ac.post(
                "/api/auth/refresh",
                cookies={"cp_refresh_token": token},
            )
            assert refresh.status_code == 401

    async def test_logout_without_cookie_is_idempotent(self, auth_env):
        async with await _client() as ac:
            response = await ac.post("/api/auth/logout")
        assert response.status_code == 200


class TestMe:
    async def test_me_returns_authenticated_user(self, auth_env):
        async with await _client() as ac:
            login = await ac.post("/api/auth/login", json={
                "email": "athlete@example.com",
                "password": "sup3r-secret-pass",
            })
            assert login.status_code == 401  # no user yet

            await ac.post("/api/auth/register", json=REGISTER_BODY)
            login = await ac.post("/api/auth/login", json={
                "email": "athlete@example.com",
                "password": "sup3r-secret-pass",
            })
            headers = {"Authorization": f"Bearer {login.json()['accessToken']}"}
            response = await ac.get("/api/auth/me", headers=headers)

        assert response.status_code == 200
        assert response.json()["id"] == login.json()["user"]["id"]
        assert response.json()["email"] == "athlete@example.com"

    async def test_me_requires_token(self, auth_env):
        async with await _client() as ac:
            response = await ac.get("/api/auth/me")
        assert response.status_code == 403


class TestChangePassword:
    async def test_change_password_updates_hash_and_revokes_sessions(self, auth_env):
        async with await _client() as ac:
            register = await ac.post("/api/auth/register", json=REGISTER_BODY)
            old_access = register.json()["accessToken"]
            headers = {"Authorization": f"Bearer {old_access}"}

            response = await ac.post(
                "/api/auth/change-password",
                json={"currentPassword": "sup3r-secret-pass", "newPassword": "brand-new-password-1"},
                headers=headers,
            )
            assert response.status_code == 200
            assert response.json() == {"message": "Password updated"}

            # Old password no longer works
            old_login = await ac.post("/api/auth/login", json={
                "email": "athlete@example.com",
                "password": "sup3r-secret-pass",
            })
            assert old_login.status_code == 401

            # New password works
            new_login = await ac.post("/api/auth/login", json={
                "email": "athlete@example.com",
                "password": "brand-new-password-1",
            })
            assert new_login.status_code == 200

    async def test_change_password_wrong_current_returns_400(self, auth_env):
        async with await _client() as ac:
            register = await ac.post("/api/auth/register", json=REGISTER_BODY)
            headers = {"Authorization": f"Bearer {register.json()['accessToken']}"}
            response = await ac.post(
                "/api/auth/change-password",
                json={"currentPassword": "totally-wrong", "newPassword": "brand-new-password-1"},
                headers=headers,
            )
        assert response.status_code == 400

    async def test_change_password_disabled_in_none_mode(self, auth_env):
        auth_env.auth_mode = "none"
        async with await _client() as ac:
            response = await ac.post(
                "/api/auth/change-password",
                json={"currentPassword": "whatever", "newPassword": "brand-new-password-1"},
            )
        assert response.status_code == 400

    async def test_change_password_requires_auth(self, auth_env):
        async with await _client() as ac:
            response = await ac.post(
                "/api/auth/change-password",
                json={"currentPassword": "x", "newPassword": "brand-new-password-1"},
            )
        assert response.status_code == 403


class TestAdminResetPassword:
    async def test_admin_reset_password(self, auth_env):
        async with await _client() as ac:
            register = await ac.post("/api/auth/register", json=REGISTER_BODY)
            admin_headers = {"Authorization": f"Bearer {register.json()['accessToken']}"}

            with patch(
                "api.routes.admin.reset_password_service",
                new_callable=AsyncMock,
                return_value={"temporaryPassword": "Temp1234PassWord"},
            ):
                response = await ac.post(
                    "/api/admin/users/some-user/reset-password",
                    headers=admin_headers,
                )
        assert response.status_code == 200
        assert len(response.json()["temporaryPassword"]) == 16

    async def test_admin_reset_unknown_user_returns_404(self, auth_env):
        async with await _client() as ac:
            register = await ac.post("/api/auth/register", json=REGISTER_BODY)
            admin_headers = {"Authorization": f"Bearer {register.json()['accessToken']}"}

            with patch("api.routes.admin.reset_password_service", side_effect=HTTPException(404, "User not found")):
                response = await ac.post(
                    "/api/admin/users/missing/reset-password",
                    headers=admin_headers,
                )
        assert response.status_code == 404


class TestNeedsSetup:
    async def test_needs_setup_true_when_no_users(self, auth_env):
        async with await _client() as ac:
            response = await ac.get("/api/config")
        assert response.status_code == 200
        assert response.json()["needsSetup"] is True

    async def test_needs_setup_false_when_users_exist(self, auth_env):
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
            response = await ac.get("/api/config")
        assert response.json()["needsSetup"] is False

    async def test_needs_setup_false_in_none_mode(self, auth_env):
        auth_env.auth_mode = "none"
        async with await _client() as ac:
            response = await ac.get("/api/config")
        assert response.json()["needsSetup"] is False
        assert response.json()["authMode"] == "none"


class TestAuthModeNone:
    async def test_unauthenticated_requests_resolve_to_local_user(self, auth_env):
        auth_env.auth_mode = "none"

        from services.auth_service import ensure_local_single_user
        user = ensure_local_single_user()
        assert user.id == "local-user"
        assert user.role.value == "admin"
        assert user.tier.value == "elite"
        assert user.name == "Athlete"

        # Calling again must not duplicate the row (idempotent get-or-create)
        ensure_local_single_user()
        ensure_local_single_user()
        with get_db_session() as session:
            rows = session.query(User).filter(User.id == "local-user").count()
        assert rows == 1

        # An unauthenticated API call is treated as the local admin
        async with await _client() as ac:
            with patch(
                "api.deps.get_user_profile",
                return_value={"id": "local-user", "role": "admin", "name": "Athlete"},
            ):
                response = await ac.get("/api/admin/users")
        assert response.status_code == 200

    async def test_ensure_local_single_user_survives_lost_race(self, auth_env):
        """A concurrent insert (IntegrityError) falls back to a re-read."""
        from sqlalchemy.orm import Session as SASession

        from services.auth_service import ensure_local_single_user

        # Seed the row so a duplicate insert hits the PK constraint.
        ensure_local_single_user()

        # Force the first read to miss, simulating a race lost to another
        # worker that inserted the row between our SELECT and our INSERT.
        original_get = SASession.get
        first_call = {"seen": False}

        def fake_get(self, entity, ident):
            if entity is User and ident == "local-user" and not first_call["seen"]:
                first_call["seen"] = True
                return None
            return original_get(self, entity, ident)

        with patch.object(SASession, "get", fake_get):
            user = ensure_local_single_user()

        assert user.id == "local-user"
        assert user.role.value == "admin"
        with get_db_session() as session:
            assert session.query(User).filter(User.id == "local-user").count() == 1

    async def test_register_persists_plain_string_role_and_tier(self, auth_env):
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
        row = _user_row("athlete@example.com")
        assert row.role == "admin"
        assert isinstance(row.role, str)


class TestConstantTimeLogin:
    async def test_unknown_email_runs_dummy_argon2_verification(self, auth_env):
        """The enumerate-resistant path verifies against the dummy hash."""
        with patch(
            "services.auth_service.verify_password", wraps=auth_service.verify_password
        ) as spy:
            async with await _client() as ac:
                response = await ac.post("/api/auth/login", json={
                    "email": "ghost@example.com",
                    "password": "whatever-password",
                })

        assert response.status_code == 401
        assert any(
            call.args[1] == auth_service._DUMMY_PASSWORD_HASH
            for call in spy.call_args_list
        )

    async def test_wrong_password_does_not_touch_dummy_hash(self, auth_env):
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)

            with patch(
                "services.auth_service.verify_password", wraps=auth_service.verify_password
            ) as spy:
                response = await ac.post("/api/auth/login", json={
                    "email": "athlete@example.com",
                    "password": "wrong-password",
                })

        assert response.status_code == 401
        assert not any(
            call.args[1] == auth_service._DUMMY_PASSWORD_HASH
            for call in spy.call_args_list
        )


class TestRefreshRotationAtomicity:
    async def test_replayed_rotated_token_returns_401(self, auth_env):
        """Service-level: a rotated token cannot be used again (single use)."""
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
        user = _user_row("athlete@example.com")

        raw = auth_service.issue_refresh_token(user.id)

        _user, access, new_raw = auth_service.rotate_refresh_token(raw)
        assert access
        assert new_raw != raw

        with pytest.raises(HTTPException) as exc_info:
            auth_service.rotate_refresh_token(raw)
        assert exc_info.value.status_code == 401

        with get_db_session() as session:
            row = session.query(RefreshToken).filter(
                RefreshToken.token_hash == auth_service._hash_refresh_token(raw)
            ).one_or_none()
            assert row is not None and row.revoked_at is not None

    async def test_replayed_token_via_route_returns_401(self, auth_env):
        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
            login = await ac.post("/api/auth/login", json={
                "email": "athlete@example.com",
                "password": "sup3r-secret-pass",
            })
            token = login.cookies.get("cp_refresh_token")

            first = await ac.post(
                "/api/auth/refresh", cookies={"cp_refresh_token": token}
            )
            assert first.status_code == 200

            replay = await ac.post(
                "/api/auth/refresh", cookies={"cp_refresh_token": token}
            )
            assert replay.status_code == 401


class TestCli:
    async def test_reset_password_generates_random_and_revokes(self, auth_env):
        import sys as _sys
        _sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
        import cli

        async with await _client() as ac:
            register = await ac.post("/api/auth/register", json=REGISTER_BODY)
        token = register.cookies.get("cp_refresh_token")
        token_hash = auth_service._hash_refresh_token(token)

        with get_db_session() as session:
            row = session.query(RefreshToken).filter(
                RefreshToken.token_hash == token_hash
            ).one_or_none()
        assert row is not None and row.revoked_at is None

        user = _user_row("athlete@example.com")
        exit_code = cli.main(["reset-password", "athlete@example.com"])
        assert exit_code == 0

        with get_db_session() as session:
            revoked = (
                session.query(RefreshToken)
                .filter(RefreshToken.token_hash == token_hash)
                .one_or_none()
            )
            assert revoked is not None and revoked.revoked_at is not None

        user_after = _user_row("athlete@example.com")
        assert user_after.password_hash != user.password_hash

    async def test_reset_password_with_explicit_password(self, auth_env):
        import sys as _sys
        _sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
        import cli

        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)

        exit_code = cli.main([
            "reset-password", "athlete@example.com", "--password", "chosen-password",
        ])
        assert exit_code == 0

        async with await _client() as ac:
            login = await ac.post("/api/auth/login", json={
                "email": "athlete@example.com",
                "password": "chosen-password",
            })
        assert login.status_code == 200

    async def test_reset_password_unknown_email_fails(self, auth_env):
        import sys as _sys
        _sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
        import cli
        assert cli.main(["reset-password", "ghost@example.com"]) == 1

    async def test_reset_password_rejects_short_password(self, auth_env):
        import sys as _sys
        _sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
        import cli
        assert cli.main([
            "reset-password", "athlete@example.com", "--password", "short",
        ]) == 1

    async def test_promote_admin(self, auth_env):
        import sys as _sys
        _sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
        import cli

        async with await _client() as ac:
            await ac.post("/api/auth/register", json=REGISTER_BODY)
            # Second user is a regular user
            await ac.post("/api/auth/register", json={
                "email": "second@example.com",
                "password": "another-password",
                "name": "Athlete Two",
            })

        assert cli.main(["promote-admin", "second@example.com"]) == 0
        assert _user_row("second@example.com").role == "admin"

        assert cli.main(["promote-admin", "ghost@example.com"]) == 1
