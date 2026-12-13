"""
Tests for WOD (Workout of the Day) endpoints.

Endpoints tested:
    POST   /api/wods/          (admin: create WOD)
    GET    /api/wods/today     (authenticated: get today's WOD)
    DELETE /api/wods/{wod_id}  (admin: delete WOD)
    GET    /api/wods/history   (admin: list recent WODs)
"""

import pytest
from datetime import datetime


SAMPLE_WORKOUT = {
    "title": "Monday Grind",
    "markdownContent": "## Warm Up\n- 5 min row\n\n## Main\n- 10 burpees\n- 200m run",
    "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
    "coachNotes": "Keep a steady pace.",
}

VALID_WOD_REQUEST = {
    "date": "2026-02-14",
    "workout": SAMPLE_WORKOUT,
}


# ────────────────────────────────────────────────────
# POST /api/wods/
# ────────────────────────────────────────────────────

class TestCreateWOD:
    """Tests for POST /api/wods/ (admin-only)."""

    async def test_create_wod_success(self, admin_client, mock_storage):
        """Admin can create a WOD for a given date."""
        mock_storage.save_wod.return_value = "wod-new-123"

        resp = await admin_client.post("/api/wods/", json=VALID_WOD_REQUEST)

        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == "wod-new-123"
        assert body["message"] == "WOD created successfully"
        mock_storage.save_wod.assert_called_once()

        # Verify the saved data includes admin's user id as created_by
        saved = mock_storage.save_wod.call_args[0][0]
        assert saved["date"] == "2026-02-14"
        assert "created_by" in saved
        assert "workout" in saved

    async def test_create_wod_rejected_for_regular_user(self, client):
        """Regular user gets 403 when trying to create a WOD."""
        resp = await client.post("/api/wods/", json=VALID_WOD_REQUEST)
        assert resp.status_code == 403

    async def test_create_wod_missing_date(self, admin_client, mock_storage):
        """Missing date field returns 422."""
        payload = {"workout": SAMPLE_WORKOUT}
        resp = await admin_client.post("/api/wods/", json=payload)
        assert resp.status_code == 422

    async def test_create_wod_missing_workout(self, admin_client, mock_storage):
        """Missing workout field returns 422."""
        payload = {"date": "2026-02-14"}
        resp = await admin_client.post("/api/wods/", json=payload)
        assert resp.status_code == 422


# ────────────────────────────────────────────────────
# GET /api/wods/today
# ────────────────────────────────────────────────────

class TestGetTodayWOD:
    """Tests for GET /api/wods/today (authenticated)."""

    async def test_get_today_wod_exists(self, client, mock_storage):
        """Return today's WOD when one exists."""
        mock_storage.get_wod_by_date.return_value = {
            "id": "wod-today",
            "date": "2026-02-14",
            "workout": SAMPLE_WORKOUT,
        }

        resp = await client.get("/api/wods/today")

        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == "wod-today"
        mock_storage.get_wod_by_date.assert_called_once()

    async def test_get_today_wod_none(self, client, mock_storage):
        """Return null when no WOD exists for today."""
        mock_storage.get_wod_by_date.return_value = None

        resp = await client.get("/api/wods/today")

        assert resp.status_code == 200
        assert resp.json() is None

    async def test_get_today_wod_unauthenticated(self, unauthenticated_client):
        """Unauthenticated request is rejected."""
        resp = await unauthenticated_client.get("/api/wods/today")
        # Depending on auth middleware, could be 401 or 403
        assert resp.status_code in (401, 403)


# ────────────────────────────────────────────────────
# DELETE /api/wods/{wod_id}
# ────────────────────────────────────────────────────

class TestDeleteWOD:
    """Tests for DELETE /api/wods/{wod_id} (admin-only)."""

    async def test_delete_wod_success(self, admin_client, mock_storage):
        """Admin can delete a WOD."""
        resp = await admin_client.delete("/api/wods/wod-to-delete")
        assert resp.status_code == 204
        mock_storage.delete_wod_service.assert_called_once_with("wod-to-delete")

    async def test_delete_wod_rejected_for_regular_user(self, client):
        """Regular user gets 403."""
        resp = await client.delete("/api/wods/wod-to-delete")
        assert resp.status_code == 403


# ────────────────────────────────────────────────────
# GET /api/wods/history
# ────────────────────────────────────────────────────

class TestWODHistory:
    """Tests for GET /api/wods/history (admin-only)."""

    async def test_history_returns_list(self, admin_client, mock_storage):
        """Admin can retrieve WOD history."""
        mock_storage.get_recent_wods.return_value = [
            {"id": "w1", "date": "2026-02-14", "workout": SAMPLE_WORKOUT},
            {"id": "w2", "date": "2026-02-13", "workout": SAMPLE_WORKOUT},
        ]

        resp = await admin_client.get("/api/wods/history")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2
        assert data[0]["id"] == "w1"

    async def test_history_empty(self, admin_client, mock_storage):
        """Return empty list when no WODs exist."""
        mock_storage.get_recent_wods.return_value = []
        resp = await admin_client.get("/api/wods/history")
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_history_respects_limit(self, admin_client, mock_storage):
        """Custom limit parameter is forwarded."""
        mock_storage.get_recent_wods.return_value = []
        resp = await admin_client.get("/api/wods/history?limit=5")
        assert resp.status_code == 200
        mock_storage.get_recent_wods.assert_called_once_with(5)

    async def test_history_rejected_for_regular_user(self, client):
        """Regular user gets 403."""
        resp = await client.get("/api/wods/history")
        assert resp.status_code == 403
