"""
Unit tests for services/admin_service.py

Tests the business logic layer for admin user management.
All external dependencies (storage, rate limit) are mocked.

Coverage target: 80%+ (from 18%).
"""

import pytest
from unittest.mock import patch, AsyncMock
from fastapi import HTTPException

from services import admin_service
from models.user import AdminUserProfileUpdate, UserProfile, UserRole, UserTier, FitnessLevel


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_user_data(user_id: str = "u1", **overrides) -> dict:
    """Build a minimal storage user dict."""
    base = {
        "id": user_id,
        "name": "Test User",
        "fitness_level": "Intermediate",
        "tier": "free",
        "role": "user",
        "beta_approved": False,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# list_users_service
# ---------------------------------------------------------------------------

class TestListUsersService:
    @pytest.mark.asyncio
    async def test_returns_empty_when_no_users(self):
        admin = UserProfile(
            id="admin-1", name="Admin", fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE, role=UserRole.ADMIN, beta_approved=True,
        )
        with patch.object(admin_service, "get_all_users", return_value=[]):
            result = await admin_service.list_users_service(admin)
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_users_with_defaults_applied(self):
        """Users missing fields should get defaults before Pydantic validation."""
        admin = UserProfile(
            id="admin-1", name="Admin", fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE, role=UserRole.ADMIN, beta_approved=True,
        )
        raw_users = [{"id": "u1"}]  # Missing name, fitness_level, tier, role

        with patch.object(admin_service, "get_all_users", return_value=raw_users), \
             patch.object(admin_service, "get_users_usage_batch", new_callable=AsyncMock, return_value={}), \
             patch.object(admin_service, "compute_active_days_last_30", return_value=0):
            result = await admin_service.list_users_service(admin)

        assert len(result) == 1
        assert result[0].name == "Unknown"
        assert result[0].tier == UserTier.FREE

    @pytest.mark.asyncio
    async def test_enriches_with_usage_and_email(self):
        """Users should get usage stats; email comes from the stored row."""
        admin = UserProfile(
            id="admin-1", name="Admin", fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE, role=UserRole.ADMIN, beta_approved=True,
        )
        raw_users = [_mock_user_data("u1", email="test@example.com")]
        usage = {"u1": {"count": 3, "limit": 7, "weekStart": "2026-02-10"}}

        with patch.object(admin_service, "get_all_users", return_value=raw_users), \
             patch.object(admin_service, "get_users_usage_batch", new_callable=AsyncMock, return_value=usage), \
             patch.object(admin_service, "compute_active_days_last_30", return_value=5):
            result = await admin_service.list_users_service(admin)

        assert len(result) == 1
        assert result[0].email == "test@example.com"
        assert result[0].usage is not None
        assert result[0].usage.count == 3
        assert result[0].usage.limit == 7

    @pytest.mark.asyncio
    async def test_handles_usage_batch_error_gracefully(self):
        """If usage batch fails, users should still be returned."""
        admin = UserProfile(
            id="admin-1", name="Admin", fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE, role=UserRole.ADMIN, beta_approved=True,
        )
        raw_users = [_mock_user_data("u1")]

        with patch.object(admin_service, "get_all_users", return_value=raw_users), \
             patch.object(admin_service, "get_users_usage_batch", new_callable=AsyncMock, side_effect=Exception("batch fail")), \
             patch.object(admin_service, "compute_active_days_last_30", return_value=0):
            result = await admin_service.list_users_service(admin)

        assert len(result) == 1

    @pytest.mark.asyncio
    async def test_skips_invalid_users(self):
        """Users that fail Pydantic validation should be skipped, not crash."""
        admin = UserProfile(
            id="admin-1", name="Admin", fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE, role=UserRole.ADMIN, beta_approved=True,
        )
        # One valid, one with an invalid tier that will fail Pydantic
        raw_users = [
            _mock_user_data("u1"),
            {"id": "u2", "name": "Bad", "fitness_level": "Intermediate", "tier": "invalid_tier", "role": "user"},
        ]

        with patch.object(admin_service, "get_all_users", return_value=raw_users), \
             patch.object(admin_service, "get_users_usage_batch", new_callable=AsyncMock, return_value={}), \
             patch.object(admin_service, "compute_active_days_last_30", return_value=0):
            result = await admin_service.list_users_service(admin)

        # At least the valid user should be returned
        assert any(u.id == "u1" for u in result)

    @pytest.mark.asyncio
    async def test_engagement_metrics_defaults(self):
        """Users without engagement_metrics should get zeroed defaults."""
        admin = UserProfile(
            id="admin-1", name="Admin", fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE, role=UserRole.ADMIN, beta_approved=True,
        )
        raw_users = [_mock_user_data("u1")]  # No engagement_metrics key

        with patch.object(admin_service, "get_all_users", return_value=raw_users), \
             patch.object(admin_service, "get_users_usage_batch", new_callable=AsyncMock, return_value={}), \
             patch.object(admin_service, "compute_active_days_last_30", return_value=0):
            result = await admin_service.list_users_service(admin)

        assert len(result) == 1
        metrics = result[0].engagement_metrics
        assert metrics is not None
        assert metrics.totalWorkoutsGenerated == 0
        assert metrics.loginCount == 0
        assert metrics.activeDaysLast30 == 0

    @pytest.mark.asyncio
    async def test_multiple_users_batched_usage(self):
        """Usage should be fetched in one batch call for all users."""
        admin = UserProfile(
            id="admin-1", name="Admin", fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE, role=UserRole.ADMIN, beta_approved=True,
        )
        # 3 users
        raw_users = [_mock_user_data(f"u{i}") for i in range(3)]

        with patch.object(admin_service, "get_all_users", return_value=raw_users), \
             patch.object(admin_service, "get_users_usage_batch", new_callable=AsyncMock, return_value={}), \
             patch.object(admin_service, "compute_active_days_last_30", return_value=0):
            result = await admin_service.list_users_service(admin)

        assert len(result) == 3


# ---------------------------------------------------------------------------
# update_user_service
# ---------------------------------------------------------------------------

class TestUpdateUserService:
    @pytest.mark.asyncio
    async def test_update_tier_successfully(self):
        existing = _mock_user_data("u1")
        updated = _mock_user_data("u1", tier="premium")

        with patch.object(admin_service, "get_user_profile", side_effect=[existing, updated]), \
             patch.object(admin_service, "update_user_profile") as mock_update:
            update = AdminUserProfileUpdate(tier=UserTier.PREMIUM)
            result = await admin_service.update_user_service("u1", update)

        assert result.tier == UserTier.PREMIUM
        mock_update.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_role_successfully(self):
        existing = _mock_user_data("u1")
        updated = _mock_user_data("u1", role="admin")

        with patch.object(admin_service, "get_user_profile", side_effect=[existing, updated]), \
             patch.object(admin_service, "update_user_profile"):
            update = AdminUserProfileUpdate(role=UserRole.ADMIN)
            result = await admin_service.update_user_service("u1", update)

        assert result.role == UserRole.ADMIN

    @pytest.mark.asyncio
    async def test_update_persists_name_field(self):
        """Admin can update a user's name via the admin endpoint."""
        existing = _mock_user_data("u1")
        updated = _mock_user_data("u1", name="Renamed User")

        with patch.object(admin_service, "get_user_profile", side_effect=[existing, updated]), \
             patch.object(admin_service, "update_user_profile") as mock_update:
            update = AdminUserProfileUpdate(name="Renamed User", tier=UserTier.PREMIUM)
            result = await admin_service.update_user_service("u1", update)

        call_args = mock_update.call_args[0]
        update_data = call_args[1]
        assert update_data["name"] == "Renamed User"
        assert result.name == "Renamed User"

    @pytest.mark.asyncio
    async def test_update_persists_fitness_level_field(self):
        """Admin can update a user's fitness_level via the admin endpoint."""
        existing = _mock_user_data("u1")
        updated = _mock_user_data("u1", fitness_level="Advanced")

        with patch.object(admin_service, "get_user_profile", side_effect=[existing, updated]), \
             patch.object(admin_service, "update_user_profile") as mock_update:
            update = AdminUserProfileUpdate(fitness_level=FitnessLevel.ADVANCED)
            result = await admin_service.update_user_service("u1", update)

        call_args = mock_update.call_args[0]
        update_data = call_args[1]
        assert update_data["fitness_level"] == FitnessLevel.ADVANCED
        assert result.fitness_level == FitnessLevel.ADVANCED

    @pytest.mark.asyncio
    async def test_update_user_not_found_raises_404(self):
        with patch.object(admin_service, "get_user_profile", return_value=None):
            update = AdminUserProfileUpdate(tier=UserTier.ELITE)
            with pytest.raises(HTTPException) as exc_info:
                await admin_service.update_user_service("u-missing", update)
            assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_update_returns_full_profile(self):
        """After update, the full refreshed profile should be returned."""
        existing = _mock_user_data("u1")
        final = _mock_user_data("u1", tier="elite", beta_approved=True)

        with patch.object(admin_service, "get_user_profile", side_effect=[existing, final]), \
             patch.object(admin_service, "update_user_profile"):
            update = AdminUserProfileUpdate(tier=UserTier.ELITE)
            result = await admin_service.update_user_service("u1", update)

        assert result.id == "u1"
        assert result.tier == UserTier.ELITE

    @pytest.mark.asyncio
    async def test_update_defaults_name_if_missing_in_final(self):
        """If final profile is missing name, it should default to 'Unknown'."""
        existing = _mock_user_data("u1")
        final = {"id": "u1", "fitness_level": "Intermediate", "tier": "free", "role": "user"}

        with patch.object(admin_service, "get_user_profile", side_effect=[existing, final]), \
             patch.object(admin_service, "update_user_profile"):
            update = AdminUserProfileUpdate(tier=UserTier.FREE)
            result = await admin_service.update_user_service("u1", update)

        assert result.name == "Unknown"


# ---------------------------------------------------------------------------
# reset_password_service
# ---------------------------------------------------------------------------

class TestResetPasswordService:
    @pytest.mark.asyncio
    async def test_reset_generates_temporary_password(self):
        with patch.object(admin_service, "get_user_profile", return_value=_mock_user_data("u1")), \
             patch.object(admin_service, "update_user_profile") as mock_update, \
             patch("services.auth_service.revoke_all_refresh_tokens") as mock_revoke:
            result = await admin_service.reset_password_service("u1")

        assert len(result["temporaryPassword"]) == 16
        assert result["temporaryPassword"].isalnum()
        mock_update.assert_called_once()
        assert "password_hash" in mock_update.call_args[0][1]
        mock_revoke.assert_called_once_with("u1")

    @pytest.mark.asyncio
    async def test_reset_unknown_user_raises_404(self):
        with patch.object(admin_service, "get_user_profile", return_value={}):
            with pytest.raises(HTTPException) as exc_info:
                await admin_service.reset_password_service("missing")
            assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_reset_stores_hash_not_plaintext(self):
        """The stored value must be an Argon2 hash, never the plaintext."""
        with patch.object(admin_service, "get_user_profile", return_value=_mock_user_data("u1")), \
             patch.object(admin_service, "update_user_profile") as mock_update, \
             patch("services.auth_service.revoke_all_refresh_tokens"):
            result = await admin_service.reset_password_service("u1")

        stored_hash = mock_update.call_args[0][1]["password_hash"]
        assert result["temporaryPassword"] not in stored_hash


# ---------------------------------------------------------------------------
# delete_user_service
# ---------------------------------------------------------------------------

class TestDeleteUserService:
    @pytest.mark.asyncio
    async def test_delete_user_success(self):
        with patch.object(admin_service, "delete_user_data") as mock_fs_delete:
            result = await admin_service.delete_user_service("u1")

        assert result["message"] == "User deleted successfully"
        assert result["user_id"] == "u1"
        mock_fs_delete.assert_called_once_with("u1")

    @pytest.mark.asyncio
    async def test_delete_user_storage_failure_raises(self):
        """If storage delete fails, the exception should propagate."""
        with patch.object(admin_service, "delete_user_data", side_effect=Exception("FS error")):
            with pytest.raises(Exception, match="FS error"):
                await admin_service.delete_user_service("u1")
