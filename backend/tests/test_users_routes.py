"""
Additional tests for api/routes/users.py to cover the remaining gaps.

Focuses on:
- Login recording path (lines 38-39)
- Default name/fitness_level filling (lines 43, 45)
- Tier normalization / validation (lines 52-54)
- Profile update with missing fields (lines 80, 90, 92, 98-100)
- Beta code edge cases (lines 107-111, 137-139)

These complement the existing test_rate_limit.py tests.
"""

import pytest
import os
from unittest.mock import MagicMock, AsyncMock, patch


# ---------------------------------------------------------------------------
# get_profile edge cases
# ---------------------------------------------------------------------------

class TestGetProfileEdgeCases:
    """Test uncovered branches in GET /api/users/profile."""

    async def test_profile_missing_creates_default(self, client, mock_storage, mock_rate_limit_usage):
        """When user has no profile, a default is created and returned."""
        # First call returns empty (no profile), second returns the created default
        mock_storage.get_user_profile.side_effect = [
            {},  # Profile not found (empty dict is falsy for `not profile_data`)
            {"id": "test-user-123", "name": "Athlete", "fitness_level": "Intermediate", "tier": "free", "role": "user", "beta_approved": False},
        ]

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200
        # update_user_profile should have been called to create default
        mock_storage.update_user_profile.assert_called()

    async def test_profile_record_login_failure_still_returns(self, client, mock_storage, mock_rate_limit_usage):
        """Login recording failure should not prevent profile return."""
        mock_storage.record_user_login.side_effect = Exception("Login record failed")

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200

    async def test_profile_missing_name_gets_default(self, client, mock_storage, mock_rate_limit_usage):
        """Profile data missing 'name' key should get 'Athlete' default."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "fitness_level": "Intermediate",
            "tier": "free",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Athlete"

    async def test_profile_missing_fitness_level_gets_default(self, client, mock_storage, mock_rate_limit_usage):
        """Profile data missing 'fitness_level' should get 'Intermediate' default."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
            "tier": "free",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200
        data = resp.json()
        assert data["fitness_level"] == "Intermediate"

    async def test_profile_invalid_tier_normalized_to_free(self, client, mock_storage, mock_rate_limit_usage):
        """Invalid tier value should be normalized to 'free'."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
            "fitness_level": "Intermediate",
            "tier": "INVALID_TIER",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200
        data = resp.json()
        assert data["tier"] == "free"

    async def test_profile_uppercase_tier_normalized(self, client, mock_storage, mock_rate_limit_usage):
        """Uppercase tier like 'PREMIUM' should be lowered to 'premium'."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
            "fitness_level": "Intermediate",
            "tier": "PREMIUM",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200
        data = resp.json()
        assert data["tier"] == "premium"

    async def test_profile_missing_tier_defaults_to_free(self, client, mock_storage, mock_rate_limit_usage):
        """Profile with no tier key should default to 'free'."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
            "fitness_level": "Intermediate",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200
        data = resp.json()
        assert data["tier"] == "free"

    async def test_profile_null_tier_defaults_to_free(self, client, mock_storage, mock_rate_limit_usage):
        """Profile with tier=None should default to 'free'."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
            "fitness_level": "Intermediate",
            "tier": None,
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200
        data = resp.json()
        assert data["tier"] == "free"

    async def test_profile_storage_error_returns_500(self, client, mock_storage, mock_rate_limit_usage):
        """Firestore exception should return 500."""
        mock_storage.get_user_profile.side_effect = Exception("DB down")

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 500


# ---------------------------------------------------------------------------
# update_profile edge cases
# ---------------------------------------------------------------------------

class TestUpdateProfileEdgeCases:
    """Test uncovered branches in PUT /api/users/profile."""

    async def test_update_profile_new_user_no_name(self, client, mock_storage, mock_rate_limit_usage):
        """When current_profile is empty and no name in update, default name is used."""
        mock_storage.get_user_profile.return_value = {}

        resp = await client.put("/api/users/profile", json={"fitness_level": "Advanced"})
        assert resp.status_code == 200
        assert resp.json()["name"] == "Athlete"

    async def test_update_profile_missing_name_defaults(self, client, mock_storage, mock_rate_limit_usage):
        """If stored profile lacks name, default 'Athlete' is used."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "tier": "free",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.put("/api/users/profile", json={"fitness_level": "Advanced"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Athlete"

    async def test_update_profile_missing_fitness_level_defaults(self, client, mock_storage, mock_rate_limit_usage):
        """If stored profile lacks fitness_level, default is used."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
            "tier": "free",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.put("/api/users/profile", json={"name": "NewName"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["fitness_level"] == "Intermediate"

    async def test_update_profile_invalid_tier_normalized(self, client, mock_storage, mock_rate_limit_usage):
        """Profile with invalid tier should normalize to 'free'."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
            "fitness_level": "Intermediate",
            "tier": "BOGUS",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.put("/api/users/profile", json={"name": "Test"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["tier"] == "free"

    async def test_update_profile_missing_tier_defaults(self, client, mock_storage, mock_rate_limit_usage):
        """Updated profile missing tier should default to 'free'."""
        mock_storage.get_user_profile.side_effect = [
            {"id": "test-user-123", "name": "Test", "tier": "free", "role": "user"},
            {"id": "test-user-123", "name": "Test", "fitness_level": "Intermediate", "role": "user", "beta_approved": True},
        ]

        resp = await client.put("/api/users/profile", json={"name": "Test"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["tier"] == "free"

    async def test_update_profile_error_returns_500(self, client, mock_storage, mock_rate_limit_usage):
        """Firestore error during update should return 500."""
        mock_storage.get_user_profile.side_effect = Exception("DB down")

        resp = await client.put("/api/users/profile", json={"name": "Test"})
        assert resp.status_code == 500

    async def test_update_profile_rejects_role_field(self, client, mock_storage, mock_rate_limit_usage):
        """Privileged role field should be rejected at validation level."""
        resp = await client.put("/api/users/profile", json={"role": "admin"})
        assert resp.status_code == 422
        mock_storage.update_user_profile.assert_not_called()

    async def test_update_profile_rejects_tier_field(self, client, mock_storage, mock_rate_limit_usage):
        """Privileged tier field should be rejected at validation level."""
        resp = await client.put("/api/users/profile", json={"tier": "elite"})
        assert resp.status_code == 422
        mock_storage.update_user_profile.assert_not_called()

    async def test_update_profile_rejects_beta_approved_field(self, client, mock_storage, mock_rate_limit_usage):
        """Privileged beta_approved field should be rejected at validation level."""
        resp = await client.put("/api/users/profile", json={"beta_approved": True})
        assert resp.status_code == 422
        mock_storage.update_user_profile.assert_not_called()


# ---------------------------------------------------------------------------
# validate-beta-code edge cases
# ---------------------------------------------------------------------------

class TestValidateBetaCodeEdgeCases:
    """Test uncovered branches in POST /api/users/validate-beta-code."""

    async def test_beta_code_not_configured(self, client, mock_storage, mock_beta_code_limiter):
        """When no invite/beta code is configured, should return 500."""
        from config import reset_settings_cache

        env_backup = os.environ.pop("BETA_CODE", None)
        os.environ.pop("INVITE_CODE", None)
        try:
            reset_settings_cache()
            resp = await client.post("/api/users/validate-beta-code", json={"code": "anything"})
            assert resp.status_code == 500
            assert "not configured" in resp.json()["detail"]
        finally:
            if env_backup is not None:
                os.environ["BETA_CODE"] = env_backup
            reset_settings_cache()

    async def test_beta_code_already_approved(self, client, mock_storage, mock_beta_code_limiter):
        """If user is already beta_approved, return early message."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "beta_approved": True,
        }

        resp = await client.post("/api/users/validate-beta-code", json={"code": "TESTBETA"})
        assert resp.status_code == 200
        assert resp.json()["message"] == "Already approved"

    async def test_beta_code_storage_error_returns_500(self, client, mock_storage, mock_beta_code_limiter):
        """Firestore error during beta validation should return 500."""
        mock_storage.get_user_profile.side_effect = Exception("DB error")

        resp = await client.post("/api/users/validate-beta-code", json={"code": "TESTBETA"})
        assert resp.status_code == 500
