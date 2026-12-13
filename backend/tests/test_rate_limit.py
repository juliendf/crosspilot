"""
Tests for rate limiting logic and the user profile / beta code endpoints.

Covers:
    - Rate limit configuration constants
    - Rate limit enforcement via workout generation endpoint
    - GET  /api/users/profile
    - PUT  /api/users/profile
    - POST /api/users/validate-beta-code
"""

import os
import pytest
from unittest.mock import patch, MagicMock, AsyncMock

from api.middleware.rate_limit import LIMITS


class TestRateLimitConfig:
    """Verify rate limit tier configuration."""

    def test_free_tier_limit(self):
        """Free tier has a weekly limit of 7 workouts."""
        assert LIMITS["free"] == 7

    def test_premium_tier_limit(self):
        """Premium tier has a weekly limit of 30 workouts."""
        assert LIMITS["premium"] == 30

    def test_elite_tier_unlimited(self):
        """Elite tier is unlimited (represented as -1)."""
        assert LIMITS["elite"] == -1

    def test_unknown_tier_defaults_to_free(self):
        """Unknown tiers should fall back to the free limit."""
        assert LIMITS.get("unknown_tier", LIMITS["free"]) == 7


class TestRateLimitEnforcement:
    """Test rate limiting via the workout generation endpoint."""

    async def test_allowed_when_under_limit(self, client, mock_gemini):
        """Requests under the limit should succeed."""
        # mock_rate_limit_allowed is already injected via the client fixture
        response = await client.post("/api/workouts/generate", json={
            "duration": 30,
        })
        assert response.status_code == 200

    async def test_blocked_when_over_limit(self, client, mock_gemini, mock_rate_limit_exceeded):
        """Requests over the limit should return 429."""
        response = await client.post("/api/workouts/generate", json={
            "duration": 30,
        })
        assert response.status_code == 429


class TestUserProfile:
    """Tests for GET/PUT /api/users/profile."""

    async def test_get_profile_success(self, client, mock_storage, mock_rate_limit_usage):
        """Return user profile with usage stats."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test Athlete",
            "fitness_level": "Intermediate",
            "tier": "free",
            "role": "user",
            "beta_approved": True,
        }

        response = await client.get("/api/users/profile")

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Test Athlete"
        assert data["tier"] == "free"
        assert "usage" in data

    async def test_get_profile_creates_default(self, client, mock_storage, mock_rate_limit_usage):
        """Auto-create a default profile for new users."""
        # First call returns empty (no profile), second returns the new default
        mock_storage.get_user_profile.side_effect = [
            {},  # Empty dict means no profile - triggers the "not profile_data" check
            {
                "id": "test-user-123",
                "name": "Athlete",
                "fitness_level": "Intermediate",
                "tier": "free",
                "role": "user",
                "beta_approved": False,
            },
        ]

        response = await client.get("/api/users/profile")

        # get_user_profile returns {} which is falsy, so it creates defaults
        # But then the code continues with that empty dict + defaults added
        assert response.status_code == 200

    async def test_update_profile(self, client, mock_storage, mock_rate_limit_usage):
        """Successfully update profile fields."""
        updated_profile = {
            "id": "test-user-123",
            "name": "Updated Name",
            "fitness_level": "Advanced",
            "tier": "free",
            "role": "user",
            "beta_approved": True,
        }
        mock_storage.get_user_profile.return_value = updated_profile

        response = await client.put("/api/users/profile", json={
            "name": "Updated Name",
            "fitness_level": "Advanced",
        })

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Updated Name"


class TestBetaCodeValidation:
    """Tests for POST /api/users/validate-beta-code."""

    async def test_valid_beta_code(self, client, mock_storage, mock_beta_code_limiter):
        """Correct beta code should approve the user."""
        mock_storage.get_user_profile.return_value = {
            "beta_approved": False,
            "name": "Test",
            "tier": "free",
        }

        response = await client.post("/api/users/validate-beta-code", json={
            "code": "TESTBETA",
        })

        assert response.status_code == 200
        assert "approved" in response.json()["message"].lower()

    async def test_invalid_beta_code(self, client, mock_storage, mock_beta_code_limiter):
        """Wrong beta code should return 403."""
        response = await client.post("/api/users/validate-beta-code", json={
            "code": "WRONGCODE",
        })

        assert response.status_code == 403

    async def test_already_approved(self, client, mock_storage, mock_beta_code_limiter):
        """Already-approved users should get a success message."""
        mock_storage.get_user_profile.return_value = {
            "beta_approved": True,
            "name": "Test",
            "tier": "free",
        }

        response = await client.post("/api/users/validate-beta-code", json={
            "code": "TESTBETA",
        })

        assert response.status_code == 200
        assert "already" in response.json()["message"].lower()

    async def test_rate_limit_exceeded_returns_429(self, client, mock_storage):
        """Return 429 when beta code attempts are exhausted."""
        from unittest.mock import AsyncMock
        from unittest.mock import patch
        with patch(
            "api.routes.users.beta_code_limiter.is_allowed",
            new_callable=AsyncMock,
            return_value=False,
        ):
            response = await client.post("/api/users/validate-beta-code", json={
                "code": "TESTBETA",
            })
        assert response.status_code == 429

    async def test_missing_beta_code_config(self, client, mock_storage, mock_beta_code_limiter):
        """Return 500 when BETA_CODE env var is not set."""
        from config import reset_settings_cache

        saved = os.environ.pop("BETA_CODE", None)
        os.environ.pop("INVITE_CODE", None)
        try:
            reset_settings_cache()
            response = await client.post("/api/users/validate-beta-code", json={
                "code": "anything",
            })
            assert response.status_code == 500
        finally:
            if saved:
                os.environ["BETA_CODE"] = saved
            reset_settings_cache()
