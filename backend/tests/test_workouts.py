"""
Tests for workout generation, saving, history, deletion, and sharing endpoints.

Endpoints tested:
    POST   /api/workouts/generate
    POST   /api/workouts/save
    GET    /api/workouts/history
    GET    /api/workouts/{workout_id}
    DELETE /api/workouts/{workout_id}
    POST   /api/workouts/share
    GET    /api/workouts/shared/{share_id}
"""

import pytest
from fastapi import HTTPException
from unittest.mock import AsyncMock, patch

from services.ai_client import (
    AIInvalidResponseError,
    AITimeoutError,
    AITransientError,
)


class TestGenerateWorkout:
    """Tests for POST /api/workouts/generate."""

    async def test_generate_success(self, client, mock_gemini, sample_workout):
        """Successfully generate a workout with valid parameters."""
        response = await client.post("/api/workouts/generate", json={
            "preset": "hyrox_simulation",
            "structure": "AMRAP",
            "intensity": 7,
            "duration": 30,
            "equipment": ["Row", "SkiErg"],
            "numberOfAthletes": 1,
        })

        assert response.status_code == 200
        data = response.json()
        assert data["title"] == "Test AMRAP Workout"
        assert data["timerConfig"]["type"] == "AMRAP"
        assert data["timerConfig"]["durationMinutes"] == 20
        assert "markdownContent" in data
        mock_gemini.assert_called_once()

    async def test_generate_minimal_request(self, client, mock_gemini):
        """Generate with only required defaults (all fields are optional except intensity/duration defaults)."""
        response = await client.post("/api/workouts/generate", json={})

        assert response.status_code == 200
        mock_gemini.assert_called_once()

    async def test_generate_with_custom_instructions(self, client, mock_gemini):
        """Custom instructions are passed through to Gemini."""
        response = await client.post("/api/workouts/generate", json={
            "customInstructions": "Focus on upper body, no running",
            "intensity": 5,
            "duration": 45,
        })

        assert response.status_code == 200
        call_kwargs = mock_gemini.call_args
        assert "upper body" in call_kwargs.kwargs.get("user_input", "")

    async def test_generate_intensity_too_high(self, client):
        """Reject intensity values above 10."""
        response = await client.post("/api/workouts/generate", json={
            "intensity": 15,
            "duration": 30,
        })

        assert response.status_code == 422  # Pydantic validation error

    async def test_generate_intensity_too_low(self, client):
        """Reject negative intensity values."""
        response = await client.post("/api/workouts/generate", json={
            "intensity": -1,
            "duration": 30,
        })

        assert response.status_code == 422

    async def test_generate_duration_too_short(self, client):
        """Reject duration below 15 minutes."""
        response = await client.post("/api/workouts/generate", json={
            "duration": 5,
        })

        assert response.status_code == 422

    async def test_generate_duration_too_long(self, client):
        """Reject duration above 120 minutes."""
        response = await client.post("/api/workouts/generate", json={
            "duration": 180,
        })

        assert response.status_code == 422

    async def test_generate_custom_instructions_too_long(self, client):
        """Reject custom instructions exceeding 1000 characters."""
        response = await client.post("/api/workouts/generate", json={
            "customInstructions": "x" * 1001,
        })

        assert response.status_code == 422

    async def test_generate_rate_limited(self, override_auth, mock_storage, mock_rate_limit_usage):
        """Return 429 when the user's weekly limit is exceeded."""
        from httpx import AsyncClient, ASGITransport
        from unittest.mock import AsyncMock, patch as _patch
        from main import app

        with _patch(
            "api.routes.workouts.check_rate_limit",
            new_callable=AsyncMock,
            return_value=False,
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                response = await ac.post("/api/workouts/generate", json={
                    "duration": 30,
                })

        assert response.status_code == 429
        detail = response.json()["detail"]
        assert detail["error_code"] == "rate_limit_exceeded"
        assert "limit reached" in detail["message"].lower()

    async def test_generate_increments_engagement(self, client, mock_gemini, mock_storage):
        """Workout generation increments the user's workout count."""
        response = await client.post("/api/workouts/generate", json={
            "duration": 30,
        })

        assert response.status_code == 200
        mock_storage.increment_user_workout_count.assert_called_once()

    async def test_generate_gemini_failure(self, client, mock_storage):
        """Return 500 when Gemini service fails."""
        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=Exception("Gemini API timeout"),
        ):
            response = await client.post("/api/workouts/generate", json={
                "duration": 30,
            })

        assert response.status_code == 500
        detail = response.json()["detail"]
        assert detail["error_code"] == "internal_error"

    async def test_generate_timeout_returns_504(self, client, mock_storage):
        """Return 504 when AI generation times out."""
        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=AITimeoutError("timed out"),
        ):
            response = await client.post("/api/workouts/generate", json={
                "duration": 30,
            })

        assert response.status_code == 504
        detail = response.json()["detail"]
        assert detail["error_code"] == "ai_timeout"
        assert "try again" in detail["message"].lower()

    async def test_generate_transient_ai_failure_returns_503(self, client, mock_storage):
        """Return 503 when AI provider is temporarily unavailable."""
        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=AITransientError("temporary failure"),
        ):
            response = await client.post("/api/workouts/generate", json={
                "duration": 30,
            })

        assert response.status_code == 503
        detail = response.json()["detail"]
        assert detail["error_code"] == "ai_unavailable"
        assert "temporarily unavailable" in detail["message"].lower()

    async def test_generate_invalid_ai_output_returns_502(self, client, mock_storage):
        """Return 502 when AI output is invalid."""
        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=AIInvalidResponseError("invalid output"),
        ):
            response = await client.post("/api/workouts/generate", json={
                "duration": 30,
            })

        assert response.status_code == 502
        detail = response.json()["detail"]
        assert detail["error_code"] == "ai_invalid_response"
        # Raw provider text must never be echoed back to the client.
        assert "invalid output" not in detail["message"]
        assert detail["message"] == "AI returned an unusable response. Please try again."
        assert detail["reference"]


class TestSaveWorkout:
    """Tests for POST /api/workouts/save."""

    async def test_save_success(self, client, mock_storage, sample_workout):
        """Successfully save a workout."""
        response = await client.post(
            "/api/workouts/save",
            json=sample_workout.model_dump(),
        )

        assert response.status_code == 200
        data = response.json()
        assert data["id"] == "workout-id-abc"
        assert data["status"] == "saved"

    async def test_save_storage_failure(self, client, mock_storage, sample_workout):
        """Return 500 when Firestore save fails."""
        mock_storage.save_workout.side_effect = Exception("Firestore write failed")

        response = await client.post(
            "/api/workouts/save",
            json=sample_workout.model_dump(),
        )

        assert response.status_code == 500


class TestWorkoutHistory:
    """Tests for GET /api/workouts/history."""

    async def test_history_empty(self, client, mock_storage):
        """Return empty list when user has no workouts."""
        mock_storage.get_user_workouts.return_value = []

        response = await client.get("/api/workouts/history")

        assert response.status_code == 200
        assert response.json() == []

    async def test_history_with_workouts(self, client, mock_storage):
        """Return workout list ordered by creation date."""
        mock_storage.get_user_workouts.return_value = [
            {"id": "w1", "title": "Morning AMRAP", "createdAt": "2026-01-15T08:00:00"},
            {"id": "w2", "title": "Evening EMOM", "createdAt": "2026-01-14T18:00:00"},
        ]

        response = await client.get("/api/workouts/history")

        assert response.status_code == 200
        data = response.json()
        assert len(data) == 2
        assert data[0]["title"] == "Morning AMRAP"

    async def test_history_custom_limit(self, client, mock_storage):
        """Respect the limit query parameter."""
        response = await client.get("/api/workouts/history?limit=5")

        assert response.status_code == 200
        mock_storage.get_user_workouts.assert_called_once()
        # Verify the limit was passed through
        call_args = mock_storage.get_user_workouts.call_args
        assert call_args[0][1] == 5  # second positional arg is limit


class TestGetWorkout:
    """Tests for GET /api/workouts/{workout_id}."""

    async def test_get_existing_workout(self, client, mock_storage):
        """Return a workout when it exists."""
        mock_storage.get_workout.return_value = {
            "id": "w1",
            "userId": "test-user-123",
            "title": "Found Workout",
            "markdownContent": "## Test",
            "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
        }

        response = await client.get("/api/workouts/w1")

        assert response.status_code == 200
        assert response.json()["title"] == "Found Workout"

    async def test_get_nonexistent_workout(self, client, mock_storage):
        """Return 404 when workout does not exist."""
        mock_storage.get_workout.return_value = None

        response = await client.get("/api/workouts/nonexistent-id")

        assert response.status_code == 404


class TestShareWorkout:
    """Tests for POST /api/workouts/share and GET /api/workouts/shared/{share_id}."""

    async def test_share_workout_success(self, client, mock_storage, sample_workout):
        """Successfully create a share link for a workout."""
        mock_storage.create_shared_workout.return_value = "share-id-abc"

        response = await client.post(
            "/api/workouts/share",
            json=sample_workout.model_dump(),
        )

        assert response.status_code == 200
        data = response.json()
        assert data["shareId"] == "share-id-abc"
        assert "share-id-abc" in data["shareUrl"]
        mock_storage.create_shared_workout.assert_called_once()

    async def test_share_workout_relative_url_without_public_base_url(
        self, client, mock_storage, sample_workout, monkeypatch
    ):
        """Without PUBLIC_BASE_URL the share URL is relative to the origin."""
        monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
        mock_storage.create_shared_workout.return_value = "share-id-abc"

        response = await client.post(
            "/api/workouts/share",
            json=sample_workout.model_dump(),
        )

        assert response.status_code == 200
        assert response.json()["shareUrl"] == "/shared/share-id-abc"
        assert "crosspilot.app" not in response.text

    async def test_share_workout_absolute_url_with_public_base_url(
        self, client, mock_storage, sample_workout, monkeypatch
    ):
        """PUBLIC_BASE_URL makes the share URL absolute (trailing '/' stripped)."""
        from config import reset_settings_cache

        mock_storage.create_shared_workout.return_value = "share-id-abc"
        monkeypatch.setenv("PUBLIC_BASE_URL", "https://gym.example.com/")
        reset_settings_cache()
        try:
            response = await client.post(
                "/api/workouts/share",
                json=sample_workout.model_dump(),
            )
        finally:
            monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
            reset_settings_cache()

        assert response.status_code == 200
        assert response.json()["shareUrl"] == "https://gym.example.com/shared/share-id-abc"

    async def test_share_workout_unauthenticated(self, unauthenticated_client, sample_workout):
        """Return 401/403 when no auth token is provided."""
        response = await unauthenticated_client.post(
            "/api/workouts/share",
            json=sample_workout.model_dump(),
        )

        assert response.status_code in (401, 403)

    async def test_share_workout_storage_failure(self, client, mock_storage, sample_workout):
        """Return 500 when Firestore write fails."""
        mock_storage.create_shared_workout.side_effect = Exception("Firestore error")

        response = await client.post(
            "/api/workouts/share",
            json=sample_workout.model_dump(),
        )

        assert response.status_code == 500

    async def test_get_shared_workout_success(self, client, mock_storage, sample_workout):
        """Return shared workout data without authentication."""
        shared_data = {
            "workout": sample_workout.model_dump(),
            "createdBy": "some-user",
            "createdAt": "2026-01-01T00:00:00",
        }
        mock_storage.get_shared_workout.return_value = shared_data

        response = await client.get("/api/workouts/shared/share-id-abc")

        assert response.status_code == 200
        data = response.json()
        assert data["workout"]["title"] == "Test AMRAP Workout"

    async def test_get_shared_workout_not_found(self, client, mock_storage):
        """Return 404 when shared workout does not exist."""
        mock_storage.get_shared_workout.return_value = None

        response = await client.get("/api/workouts/shared/nonexistent-id")

        assert response.status_code == 404


class TestDeleteWorkout:
    """Tests for DELETE /api/workouts/{workout_id}."""

    async def test_delete_success(self, client, mock_storage):
        """Successfully delete a workout."""
        response = await client.delete("/api/workouts/w1")

        assert response.status_code == 200
        assert response.json()["status"] == "deleted"

    async def test_delete_storage_failure(self, client, mock_storage):
        """Return 500 when Firestore delete fails."""
        mock_storage.delete_workout.side_effect = Exception("Not found")

        response = await client.delete("/api/workouts/w1")

        assert response.status_code == 500

    async def test_delete_unauthorized(self, client, mock_storage):
        """Return 403 when user does not own workout."""
        mock_storage.delete_workout.side_effect = HTTPException(
            status_code=403,
            detail="Unauthorized: You do not own this workout."
        )

        response = await client.delete("/api/workouts/w1")

        assert response.status_code == 403
