"""
Tests for feedback endpoints.

Endpoints tested:
    POST   /api/feedback/          (submit feedback)
    GET    /api/feedback/admin     (admin: list all feedback)
    DELETE /api/feedback/{id}      (admin: delete feedback)
"""

import pytest


# ────────────────────────────────────────────────────
# POST /api/feedback/
# ────────────────────────────────────────────────────

VALID_FEEDBACK = {
    "rating": 4,
    "category": "Bug Report",
    "message": "The timer freezes when switching from EMOM to Tabata mid-workout.",
    "metadata": {
        "browser": "Chrome 120",
        "os": "macOS 14.2",
        "device_type": "desktop",
        "viewport": "1920x1080",
        "language": "en-US",
    },
}


class TestSubmitFeedback:
    """Tests for POST /api/feedback/."""

    async def test_submit_success(self, client, mock_storage):
        """Successfully submit feedback returns 201 and doc id."""
        mock_storage.save_feedback.return_value = "feedback-123"
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test Athlete",
            "age": 30,
            "gender": "Male",
            "fitness_level": "Intermediate",
        }

        resp = await client.post("/api/feedback/", json=VALID_FEEDBACK)

        assert resp.status_code == 201
        body = resp.json()
        assert body["id"] == "feedback-123"
        assert body["message"] == "Feedback submitted successfully"
        mock_storage.save_feedback.assert_called_once()

    async def test_submit_with_all_categories(self, client, mock_storage):
        """Each valid category is accepted."""
        categories = [
            "Bug Report",
            "New Feature Request",
            "Change Existing Feature",
            "Technical Limitation",
            "Other",
        ]
        mock_storage.save_feedback.return_value = "fb-id"
        for cat in categories:
            payload = {**VALID_FEEDBACK, "category": cat}
            resp = await client.post("/api/feedback/", json=payload)
            assert resp.status_code == 201, f"Category '{cat}' should be accepted"

    async def test_submit_invalid_rating_too_high(self, client, mock_storage):
        """Rating above 5 is rejected (422)."""
        payload = {**VALID_FEEDBACK, "rating": 6}
        resp = await client.post("/api/feedback/", json=payload)
        assert resp.status_code == 422

    async def test_submit_invalid_rating_too_low(self, client, mock_storage):
        """Rating below 1 is rejected (422)."""
        payload = {**VALID_FEEDBACK, "rating": 0}
        resp = await client.post("/api/feedback/", json=payload)
        assert resp.status_code == 422

    async def test_submit_message_too_short(self, client, mock_storage):
        """Message under 10 characters is rejected (422)."""
        payload = {**VALID_FEEDBACK, "message": "Short"}
        resp = await client.post("/api/feedback/", json=payload)
        assert resp.status_code == 422

    async def test_submit_invalid_category(self, client, mock_storage):
        """Unrecognised category is rejected (422)."""
        payload = {**VALID_FEEDBACK, "category": "Not A Category"}
        resp = await client.post("/api/feedback/", json=payload)
        assert resp.status_code == 422

    async def test_submit_missing_metadata(self, client, mock_storage):
        """Missing metadata object is rejected (422)."""
        payload = {
            "rating": 3,
            "category": "Bug Report",
            "message": "Some valid length message here",
        }
        resp = await client.post("/api/feedback/", json=payload)
        assert resp.status_code == 422

    async def test_submit_storage_failure(self, client, mock_storage):
        """Return 500 when Firestore save_feedback raises."""
        mock_storage.save_feedback.side_effect = Exception("DB write failed")
        resp = await client.post("/api/feedback/", json=VALID_FEEDBACK)
        assert resp.status_code == 500

    async def test_submit_captures_user_context(self, client, mock_storage):
        """Feedback record includes anonymised user context from profile."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test Athlete",
            "age": 28,
            "gender": "Female",
            "fitness_level": "Advanced",
            "primary_goal": "Race Prep",
            "hyrox_experience": "3-5 races",
        }
        mock_storage.save_feedback.return_value = "fb-ctx"

        resp = await client.post("/api/feedback/", json=VALID_FEEDBACK)
        assert resp.status_code == 201

        # Inspect the dict passed to save_feedback
        saved_data = mock_storage.save_feedback.call_args[0][0]
        ctx = saved_data.get("user_context", {})
        assert ctx["age"] == 28
        assert ctx["fitness_level"] == "Advanced"
        assert ctx["primary_goal"] == "Race Prep"


# ────────────────────────────────────────────────────
# GET /api/feedback/admin
# ────────────────────────────────────────────────────

class TestGetFeedbackAdmin:
    """Tests for GET /api/feedback/admin (admin-only)."""

    async def test_list_feedback_as_admin(self, admin_client, mock_storage):
        """Admin can retrieve all feedback."""
        mock_storage.get_all_feedback.return_value = [
            {"id": "f1", "rating": 5, "message": "Great app!"},
            {"id": "f2", "rating": 2, "message": "Timer is buggy"},
        ]
        resp = await admin_client.get("/api/feedback/admin")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2
        assert data[0]["id"] == "f1"

    async def test_list_feedback_empty(self, admin_client, mock_storage):
        """Returns empty list when no feedback exists."""
        mock_storage.get_all_feedback.return_value = []
        resp = await admin_client.get("/api/feedback/admin")
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_list_feedback_rejected_for_regular_user(self, client):
        """Regular (non-admin) user gets 403."""
        resp = await client.get("/api/feedback/admin")
        assert resp.status_code == 403


# ────────────────────────────────────────────────────
# DELETE /api/feedback/{feedback_id}
# ────────────────────────────────────────────────────

class TestDeleteFeedback:
    """Tests for DELETE /api/feedback/{feedback_id} (admin-only)."""

    async def test_delete_success(self, admin_client, mock_storage, mock_feedback_delete):
        """Admin can delete a feedback entry."""
        resp = await admin_client.delete("/api/feedback/fb-to-delete")
        assert resp.status_code == 200
        body = resp.json()
        assert body["message"] == "Feedback deleted successfully"
        mock_feedback_delete.assert_called_once_with("fb-to-delete")

    async def test_delete_rejected_for_regular_user(self, client):
        """Regular user gets 403 when attempting to delete feedback."""
        resp = await client.delete("/api/feedback/fb-to-delete")
        assert resp.status_code == 403

    async def test_delete_storage_failure(self, admin_client, mock_storage):
        """Return 500 when Firestore delete raises."""
        from unittest.mock import patch

        with patch(
            "services.storage_service.delete_feedback_service",
            side_effect=Exception("DB delete failed"),
        ):
            resp = await admin_client.delete("/api/feedback/fb-err")
            assert resp.status_code == 500
