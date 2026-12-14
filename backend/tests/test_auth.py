"""
Tests for authentication and authorization middleware.

Tests that:
    - Unauthenticated requests are rejected
    - Invalid/expired tokens return 401
    - Protected endpoints enforce authentication
    - Admin endpoints enforce admin role
"""

from unittest.mock import patch, AsyncMock
from httpx import AsyncClient, ASGITransport

import jwt

from main import app
from api.deps import get_current_admin
from config import get_settings
from services import auth_service


class TestAuthenticationRequired:
    """Verify that endpoints reject unauthenticated requests."""

    async def test_workouts_generate_requires_auth(self, unauthenticated_client):
        """POST /api/workouts/generate requires authentication."""
        response = await unauthenticated_client.post(
            "/api/workouts/generate",
            json={"duration": 30},
        )
        assert response.status_code == 403

    async def test_workouts_history_requires_auth(self, unauthenticated_client):
        """GET /api/workouts/history requires authentication."""
        response = await unauthenticated_client.get("/api/workouts/history")
        assert response.status_code == 403

    async def test_chat_requires_auth(self, unauthenticated_client):
        """POST /api/chat/message requires authentication."""
        response = await unauthenticated_client.post(
            "/api/chat/message",
            json={"workoutId": "w1", "message": "test", "context": {}, "history": []},
        )
        assert response.status_code == 403

    async def test_profile_requires_auth(self, unauthenticated_client):
        """GET /api/users/profile requires authentication."""
        response = await unauthenticated_client.get("/api/users/profile")
        assert response.status_code == 403

    async def test_feedback_requires_auth(self, unauthenticated_client):
        """POST /api/feedback/ requires authentication."""
        response = await unauthenticated_client.post(
            "/api/feedback/",
            json={
                "rating": 5,
                "category": "Bug Report",
                "message": "This is a test feedback message",
                "metadata": {
                    "browser": "Chrome",
                    "os": "macOS",
                    "device_type": "desktop",
                    "viewport": "1920x1080",
                    "language": "en",
                },
            },
        )
        assert response.status_code == 403


class TestTokenValidation:
    """Test JWT access token verification edge cases."""

    async def test_invalid_token_returns_401(self):
        """Invalid JWT should return 401."""
        # Clear overrides so the real get_current_user_id runs
        app.dependency_overrides.clear()

        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer bad-token"},
        ) as ac:
            response = await ac.get("/api/workouts/history")

        assert response.status_code == 401
        assert "invalid" in response.json()["detail"].lower()

        app.dependency_overrides.clear()

    async def test_expired_token_returns_401(self):
        """Expired JWT should return 401."""
        app.dependency_overrides.clear()

        settings = get_settings()
        expired = jwt.encode(
            {"sub": "user-1", "type": "access", "role": "user",
             "iat": 0, "exp": 0},
            settings.secret_key,
            algorithm="HS256",
        )

        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": f"Bearer {expired}"},
        ) as ac:
            response = await ac.get("/api/workouts/history")

        assert response.status_code == 401
        assert "expired" in response.json()["detail"].lower()

        app.dependency_overrides.clear()

    async def test_wrong_token_type_returns_401(self):
        """A token with type != "access" must be rejected."""
        app.dependency_overrides.clear()

        settings = get_settings()
        refresh_token = jwt.encode(
            {"sub": "user-1", "type": "refresh", "role": "user",
             "iat": 0, "exp": 9999999999},
            settings.secret_key,
            algorithm="HS256",
        )

        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": f"Bearer {refresh_token}"},
        ) as ac:
            response = await ac.get("/api/workouts/history")

        assert response.status_code == 401

        app.dependency_overrides.clear()

    async def test_valid_token_allows_access(self):
        """Valid JWT should allow access."""
        app.dependency_overrides.clear()

        # Seed the users row: the middleware verifies that the JWT sub still
        # exists and that the "tv" claim matches token_version.
        from db.models import User
        from db.session import get_db_session

        with get_db_session() as session:
            session.add(User(id="real-user-id", email="real@example.com"))

        token = auth_service.create_access_token("real-user-id", "user")

        with patch("services.storage_service.get_user_workouts", return_value=[]):
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                headers={"Authorization": f"Bearer {token}"},
            ) as ac:
                response = await ac.get("/api/workouts/history")

            assert response.status_code == 200

        app.dependency_overrides.clear()


class TestAdminAuthorization:
    """Test admin-only endpoint access control."""

    async def test_admin_endpoint_rejects_regular_user(self, client, mock_storage):
        """Regular users cannot access admin endpoints."""
        # The client fixture overrides get_current_user_id but NOT get_current_admin.
        # We need to clear the admin override and let the real dependency run.
        app.dependency_overrides.pop(get_current_admin, None)

        # get_current_admin calls get_user_profile which returns a non-admin user
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Regular User",
            "fitness_level": "Intermediate",
            "tier": "free",
            "role": "user",
            "beta_approved": True,
        }

        response = await client.get("/api/admin/users")
        assert response.status_code == 403

    async def test_admin_endpoint_allows_admin(self, admin_client, mock_storage):
        """Admin users can access admin endpoints."""
        mock_storage.get_all_users.return_value = []

        with patch(
            "services.admin_service.list_users_service",
            new_callable=AsyncMock,
            return_value=[],
        ):
            response = await admin_client.get("/api/admin/users")

        assert response.status_code == 200


class TestPublicEndpoints:
    """Test that public endpoints work without auth."""

    async def test_root_endpoint(self, unauthenticated_client):
        """GET / is public."""
        response = await unauthenticated_client.get("/")
        assert response.status_code == 200
        assert "running" in response.json()["message"].lower()

    async def test_health_endpoint(self, unauthenticated_client):
        """GET /health is public."""
        response = await unauthenticated_client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"

    async def test_healthz_endpoint(self, unauthenticated_client):
        """GET /healthz is public."""
        response = await unauthenticated_client.get("/healthz")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"

    async def test_health_payload_exposes_commit_sha(self, unauthenticated_client):
        """GET /health reports the deployed commit SHA from COMMIT_SHA."""
        with patch.dict("os.environ", {"COMMIT_SHA": "abc1234"}):
            response = await unauthenticated_client.get("/health")
        assert response.status_code == 200
        assert response.json()["commit_sha"] == "abc1234"

    async def test_readyz_endpoint(self, unauthenticated_client):
        """GET /readyz is public and checks dependencies."""
        response = await unauthenticated_client.get("/readyz")
        assert response.status_code == 200
        assert response.json()["status"] == "ready"

    async def test_readyz_endpoint_returns_503_when_database_unhealthy(self, unauthenticated_client):
        """GET /readyz returns 503 when the database is unhealthy."""
        with patch("db.session.check_database_connection", side_effect=Exception("database unavailable")):
            response = await unauthenticated_client.get("/readyz")

        assert response.status_code == 503
        payload = response.json()
        assert payload["status"] == "not_ready"
        assert payload["checks"]["database"] == "unhealthy"
        assert "database unavailable" not in str(payload)
