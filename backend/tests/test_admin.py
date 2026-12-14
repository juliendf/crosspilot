"""
Tests for admin user management endpoints.

Endpoints tested:
    GET    /api/admin/users              (admin: list all users)
    PUT    /api/admin/users/{user_id}    (admin: update a user)
    DELETE /api/admin/users/{user_id}    (admin: delete a user)
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from models.user import UserProfile, UserTier, UserRole, FitnessLevel


SAMPLE_USER = UserProfile(
    id="user-1",
    name="Jane Athlete",
    email="jane@example.com",
    fitness_level=FitnessLevel.ADVANCED,
    tier=UserTier.PREMIUM,
    role=UserRole.USER,
    beta_approved=True,
)

SAMPLE_USER_2 = UserProfile(
    id="user-2",
    name="Bob Lifter",
    fitness_level=FitnessLevel.INTERMEDIATE,
    tier=UserTier.FREE,
    role=UserRole.USER,
    beta_approved=False,
)


# ────────────────────────────────────────────────────
# GET /api/admin/users
# ────────────────────────────────────────────────────

class TestListUsers:
    """Tests for GET /api/admin/users (admin-only)."""

    async def test_list_users_success(self, admin_client, mock_admin_service):
        """Admin retrieves list of users."""
        mock_admin_service.list_users.return_value = [SAMPLE_USER, SAMPLE_USER_2]

        resp = await admin_client.get("/api/admin/users")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2
        assert data[0]["id"] == "user-1"
        assert data[0]["name"] == "Jane Athlete"
        assert data[1]["id"] == "user-2"

    async def test_list_users_empty(self, admin_client, mock_admin_service):
        """Returns empty list when no users exist."""
        mock_admin_service.list_users.return_value = []

        resp = await admin_client.get("/api/admin/users")

        assert resp.status_code == 200
        assert resp.json() == []

    async def test_list_users_rejected_for_regular_user(self, client):
        """Regular user gets 403."""
        resp = await client.get("/api/admin/users")
        assert resp.status_code == 403


# ────────────────────────────────────────────────────
# PUT /api/admin/users/{user_id}
# ────────────────────────────────────────────────────

class TestUpdateUser:
    """Tests for PUT /api/admin/users/{user_id} (admin-only)."""

    async def test_update_user_tier(self, admin_client, mock_admin_service):
        """Admin can update a user's tier."""
        updated = UserProfile(
            id="user-1",
            name="Jane Athlete",
            fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE,
            role=UserRole.USER,
            beta_approved=True,
        )
        mock_admin_service.update_user.return_value = updated

        resp = await admin_client.put(
            "/api/admin/users/user-1",
            json={"tier": "elite"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["tier"] == "elite"
        mock_admin_service.update_user.assert_called_once()

    async def test_update_user_role(self, admin_client, mock_admin_service):
        """Admin can promote a user to admin."""
        promoted = UserProfile(
            id="user-2",
            name="Bob Lifter",
            fitness_level=FitnessLevel.INTERMEDIATE,
            tier=UserTier.FREE,
            role=UserRole.ADMIN,
            beta_approved=False,
        )
        mock_admin_service.update_user.return_value = promoted

        resp = await admin_client.put(
            "/api/admin/users/user-2",
            json={"role": "admin"},
        )

        assert resp.status_code == 200
        assert resp.json()["role"] == "admin"

    async def test_update_user_name_and_fitness_level_persisted(self, admin_client, mock_admin_service):
        """Admin update of name and fitness_level is forwarded to the service
        and the returned profile reflects the persisted values."""
        updated = UserProfile(
            id="user-1",
            name="Renamed Athlete",
            email="jane@example.com",
            fitness_level=FitnessLevel.PRO,
            tier=UserTier.PREMIUM,
            role=UserRole.USER,
            beta_approved=True,
        )
        mock_admin_service.update_user.return_value = updated

        resp = await admin_client.put(
            "/api/admin/users/user-1",
            json={"name": "Renamed Athlete", "fitness_level": "Pro"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["name"] == "Renamed Athlete"
        assert body["fitness_level"] == "Pro"

        # The update payload must not be silently stripped.
        assert mock_admin_service.update_user.call_count == 1
        forwarded = mock_admin_service.update_user.call_args[0][1]
        assert forwarded.name == "Renamed Athlete"
        assert forwarded.fitness_level == FitnessLevel.PRO

    async def test_update_user_rejected_for_regular_user(self, client):
        """Regular user gets 403."""
        resp = await client.put(
            "/api/admin/users/user-1",
            json={"tier": "elite"},
        )
        assert resp.status_code == 403

    async def test_update_user_empty_body(self, admin_client, mock_admin_service):
        """Empty update body is accepted (no-op)."""
        mock_admin_service.update_user.return_value = SAMPLE_USER

        resp = await admin_client.put(
            "/api/admin/users/user-1",
            json={},
        )

        assert resp.status_code == 200

    async def test_update_user_service_not_found(self, admin_client, mock_admin_service):
        """Return 404 when target user does not exist."""
        from fastapi import HTTPException

        mock_admin_service.update_user.side_effect = HTTPException(
            status_code=404, detail="User not found"
        )

        resp = await admin_client.put(
            "/api/admin/users/nonexistent",
            json={"tier": "premium"},
        )

        assert resp.status_code == 404


# ────────────────────────────────────────────────────
# DELETE /api/admin/users/{user_id}
# ────────────────────────────────────────────────────

class TestDeleteUser:
    """Tests for DELETE /api/admin/users/{user_id} (admin-only)."""

    async def test_delete_user_success(self, admin_client, mock_admin_service):
        """Admin can delete a user."""
        mock_admin_service.delete_user.return_value = {
            "message": "User deleted successfully",
            "user_id": "user-to-delete",
        }

        resp = await admin_client.delete("/api/admin/users/user-to-delete")

        assert resp.status_code == 200
        body = resp.json()
        assert body["message"] == "User deleted successfully"
        mock_admin_service.delete_user.assert_called_once()

    async def test_delete_user_rejected_for_regular_user(self, client):
        """Regular user gets 403."""
        resp = await client.delete("/api/admin/users/user-1")
        assert resp.status_code == 403

    async def test_delete_user_service_failure(self, admin_client, mock_admin_service):
        """Unhandled exception in delete propagates (admin route has no try/except)."""
        mock_admin_service.delete_user.side_effect = Exception("Firestore error")

        with pytest.raises(Exception, match="Firestore error"):
            await admin_client.delete("/api/admin/users/user-err")
