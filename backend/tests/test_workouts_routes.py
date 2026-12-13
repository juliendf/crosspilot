"""
Additional tests for api/routes/workouts.py to cover the remaining gaps.

Focuses on:
- Auto-create profile when missing (lines 27-37)
- Profile fetch error handling (lines 35-37)
- Engagement increment failure (lines 70-71)
- Save workout with tenant (line 90)
- Generation failure (line 78)

These complement the existing test_workouts.py tests.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


# ---------------------------------------------------------------------------
# generate_workout edge cases
# ---------------------------------------------------------------------------

class TestGenerateWorkoutEdgeCases:
    """Test uncovered branches in POST /api/workouts/generate."""

    async def test_generate_auto_creates_profile_when_missing(
        self, client, mock_storage, mock_gemini, mock_rate_limit_allowed
    ):
        """When user has no profile, a default should be created."""
        # First call: empty (no profile), triggers auto-create
        mock_storage.get_user_profile.side_effect = [
            {},  # empty = no profile
        ]

        resp = await client.post("/api/workouts/generate", json={
            "customInstructions": "Give me a workout",
            "intensity": 5,
            "duration": 60,
        })

        assert resp.status_code == 200
        # update_user_profile should have been called to create default
        mock_storage.update_user_profile.assert_called()

    async def test_generate_profile_fetch_error_continues(
        self, client, mock_storage, mock_gemini, mock_rate_limit_allowed
    ):
        """If profile fetch fails, generation should continue with None profile."""
        mock_storage.get_user_profile.side_effect = Exception("DB error")

        resp = await client.post("/api/workouts/generate", json={
            "customInstructions": "Workout please",
            "intensity": 5,
            "duration": 60,
        })

        # Should still succeed because the error is caught
        assert resp.status_code == 200

    async def test_generate_engagement_increment_failure_still_returns(
        self, client, mock_storage, mock_gemini, mock_rate_limit_allowed
    ):
        """If engagement counter fails, the workout should still be returned."""
        mock_storage.increment_user_workout_count.side_effect = Exception("Counter failed")

        resp = await client.post("/api/workouts/generate", json={
            "customInstructions": "Hard session",
            "intensity": 8,
            "duration": 45,
        })

        assert resp.status_code == 200
        data = resp.json()
        assert "title" in data

    async def test_generate_gemini_failure_returns_500(
        self, client, mock_storage, mock_rate_limit_allowed
    ):
        """When Gemini generation fails, should return 500."""
        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=Exception("Gemini API error"),
        ):
            resp = await client.post("/api/workouts/generate", json={
                "customInstructions": "Test",
                "intensity": 5,
                "duration": 60,
            })

        assert resp.status_code == 500
        detail = resp.json()["detail"]
        assert detail["error_code"] == "internal_error"
        assert "report" in detail["message"].lower()


# ---------------------------------------------------------------------------
# save_workout edge cases
# ---------------------------------------------------------------------------

class TestSaveWorkoutEdgeCases:
    """Test uncovered branches in POST /api/workouts/save."""

    async def test_save_workout_ignores_tenant(self, client, mock_storage):
        """Tenant support is deferred - save should succeed regardless of tenant_id."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
            "current_tenant_id": "tenant-abc",  # Should be ignored
        }

        resp = await client.post("/api/workouts/save", json={
            "title": "My Workout",
            "markdownContent": "## Workout\n- 10 burpees",
            "timerConfig": {"type": "FOR_TIME"},
            "coachNotes": "Go hard",
        })

        # Tenant logic removed - save should succeed
        assert resp.status_code == 200
        assert resp.json()["status"] == "saved"

    async def test_save_workout_without_tenant(self, client, mock_storage):
        """When user has no current_tenant_id, save should still work."""
        mock_storage.get_user_profile.return_value = {
            "id": "test-user-123",
            "name": "Test",
        }

        resp = await client.post("/api/workouts/save", json={
            "title": "My Workout",
            "markdownContent": "## Workout",
            "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
            "coachNotes": "Scale as needed",
        })

        assert resp.status_code == 200

    async def test_save_workout_storage_error_returns_500(self, client, mock_storage):
        """Firestore save error should return 500."""
        mock_storage.save_workout.side_effect = Exception("Write failed")

        resp = await client.post("/api/workouts/save", json={
            "title": "My Workout",
            "markdownContent": "## Workout",
            "timerConfig": {"type": "FOR_TIME"},
            "coachNotes": "Notes",
        })

        assert resp.status_code == 500


# ---------------------------------------------------------------------------
# get_workout_by_id — ownership checks
# ---------------------------------------------------------------------------

class TestGetWorkoutById:
    """Test GET /api/workouts/{workout_id} ownership enforcement."""

    async def test_get_workout_returns_own_workout(self, client, mock_storage):
        """Owner can retrieve their own workout."""
        mock_storage.get_workout.return_value = {
            "id": "workout-abc",
            "userId": "test-user-123",  # matches the default test user
            "title": "My Workout",
            "markdownContent": "## Workout",
        }

        resp = await client.get("/api/workouts/workout-abc")

        assert resp.status_code == 200
        assert resp.json()["title"] == "My Workout"

    async def test_get_workout_forbidden_for_other_user(self, client, mock_storage):
        """Non-owner gets 403, not the workout data."""
        mock_storage.get_workout.return_value = {
            "id": "workout-abc",
            "userId": "different-user-999",  # different from the default test user
            "title": "Someone Else's Workout",
            "markdownContent": "## Workout",
        }

        resp = await client.get("/api/workouts/workout-abc")

        assert resp.status_code == 403

    async def test_get_workout_not_found_returns_404(self, client, mock_storage):
        """Missing workout returns 404."""
        mock_storage.get_workout.return_value = None

        resp = await client.get("/api/workouts/nonexistent-id")

        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# generate_workout_stream — SSE streaming + partial JSON extraction
# ---------------------------------------------------------------------------

class TestStreamedWorkoutGeneration:
    """Tests for /api/workouts/generate/stream and streaming helpers."""

    def test_extract_partial_json_string(self):
        from services.gemini_service import _extract_partial_json_string

        buf = '{"title": "Hybrid \\"Engine\\"\\nPrep", "markdownContent": "## Warm-up\\n- Run'
        assert _extract_partial_json_string(buf, "title") == 'Hybrid "Engine"\nPrep'
        assert _extract_partial_json_string(buf, "markdownContent") == "## Warm-up\n- Run"
        assert _extract_partial_json_string(buf, "missing") is None

    async def test_stream_route_success(self, client, sample_workout):
        async def _fake_stream(*args, **kwargs):
            yield {"type": "partial", "title": "Test", "markdownContent": "## Warm"}
            yield {"type": "workout", "data": sample_workout.model_dump()}

        with patch("api.routes.workouts.generate_custom_workout_stream", side_effect=_fake_stream):
            resp = await client.post("/api/workouts/generate/stream", json={"intensity": 6, "duration": 45})

        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        body = resp.text
        assert '"type": "partial"' in body
        assert '"type": "workout"' in body
        assert "data: [DONE]" in body

    async def test_stream_route_rate_limited(self, override_auth, mock_storage, mock_rate_limit_exceeded):
        from httpx import AsyncClient, ASGITransport
        from main import app

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.post("/api/workouts/generate/stream", json={"intensity": 6, "duration": 45})

        assert resp.status_code == 429

    async def test_stream_route_timeout_in_stream_body(self, client):
        from services.ai_client import AITimeoutError

        async def _timeout_stream(*args, **kwargs):
            raise AITimeoutError("timed out")
            yield  # pragma: no cover

        with patch("api.routes.workouts.generate_custom_workout_stream", side_effect=_timeout_stream):
            resp = await client.post("/api/workouts/generate/stream", json={"intensity": 6, "duration": 45})

        assert resp.status_code == 200
        assert '"error_code": "ai_timeout"' in resp.text

    @pytest.mark.asyncio
    async def test_generate_custom_workout_stream_emits_partials_and_workout(self):
        from services import gemini_service

        payload = (
            '{"title": "Stream Session", '
            '"markdownContent": "## Warm-up\\n- 5 min row\\n\\n## Main Workout\\n- 10 burpees\\n- 15 wall balls\\n- 20 air squats\\n\\n## Cool-down\\n- Stretch", '
            '"timerConfig": {"type": "AMRAP", "durationMinutes": 20}, '
            '"coachNotes": "Stay steady."}'
        )
        mid = len(payload) // 2
        chunk1 = MagicMock(text=payload[:mid])
        chunk2 = MagicMock(text=payload[mid:])

        mock_client = MagicMock()
        mock_client.models.generate_content_stream.return_value = [chunk1, chunk2]

        events = []
        with patch.object(gemini_service, "genai_client", mock_client):
            async for event in gemini_service.generate_custom_workout_stream(
                user_input="",
                intensity=5,
                duration=20,
            ):
                events.append(event)

        assert any(e["type"] == "partial" for e in events)
        assert events[-1]["type"] == "workout"
        assert events[-1]["data"]["title"] == "Stream Session"

    @pytest.mark.asyncio
    async def test_generate_custom_workout_stream_empty_raises_invalid(self):
        from services import gemini_service
        from services.ai_client import AIInvalidResponseError

        mock_client = MagicMock()
        mock_client.models.generate_content_stream.return_value = [MagicMock(text="   ")]

        with patch.object(gemini_service, "genai_client", mock_client):
            with pytest.raises(AIInvalidResponseError):
                async for _ in gemini_service.generate_custom_workout_stream(
                    user_input="", intensity=5, duration=20
                ):
                    pass

    @pytest.mark.asyncio
    async def test_generate_custom_workout_stream_invalid_json_raises(self):
        from services import gemini_service
        from services.ai_client import AIInvalidResponseError

        mock_client = MagicMock()
        mock_client.models.generate_content_stream.return_value = [MagicMock(text="{not-json")]

        with patch.object(gemini_service, "genai_client", mock_client):
            with pytest.raises(AIInvalidResponseError):
                async for _ in gemini_service.generate_custom_workout_stream(
                    user_input="", intensity=5, duration=20
                ):
                    pass

    @pytest.mark.asyncio
    async def test_generate_custom_workout_stream_retries_transient_error(self):
        from services import gemini_service

        payload = (
            '{"title": "Recovered Stream", '
            '"markdownContent": "## Warm-up\\n- 5 min row\\n\\n## Main Workout\\n- 10 burpees\\n- 15 wall balls\\n- 20 air squats\\n\\n## Cool-down\\n- Stretch", '
            '"timerConfig": {"type": "AMRAP", "durationMinutes": 20}, '
            '"coachNotes": "Recovered cleanly."}'
        )
        mock_client = MagicMock()
        mock_client.models.generate_content_stream.side_effect = [
            Exception("503 service unavailable"),
            [MagicMock(text=payload)],
        ]

        events = []
        with patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service.gemini_client, "retry_backoff_seconds", 0):
            async for event in gemini_service.generate_custom_workout_stream(
                user_input="", intensity=5, duration=20
            ):
                events.append(event)

        assert mock_client.models.generate_content_stream.call_count == 2
        assert events[-1]["type"] == "workout"
        assert events[-1]["data"]["title"] == "Recovered Stream"

    @pytest.mark.asyncio
    async def test_generate_custom_workout_stream_retries_equipment_mismatch(self):
        from services import gemini_service

        bad_payload = (
            '{"title": "Bad Equipment", '
            '"markdownContent": "## Warm-up\\n- Stretch\\n\\n## Main Workout\\n- 10 barbell thruster\\n- 15 pull-ups\\n- 20 air squats\\n\\n## Cool-down\\n- Stretch", '
            '"timerConfig": {"type": "AMRAP", "durationMinutes": 20}, '
            '"coachNotes": "Oops."}'
        )
        good_payload = (
            '{"title": "Bodyweight Fixed", '
            '"markdownContent": "## Warm-up\\n- Jumping jacks\\n\\n## Main Workout\\n- 10 burpees\\n- 15 push-ups\\n- 20 air squats\\n\\n## Cool-down\\n- Stretch", '
            '"timerConfig": {"type": "AMRAP", "durationMinutes": 20}, '
            '"coachNotes": "Fixed."}'
        )
        mock_client = MagicMock()
        mock_client.models.generate_content_stream.return_value = [MagicMock(text=bad_payload)]

        events = []
        with patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(
                 gemini_service.gemini_client,
                 "generate_content",
                 new_callable=AsyncMock,
                 return_value=good_payload,
             ) as mock_retry:
            async for event in gemini_service.generate_custom_workout_stream(
                user_input="", intensity=5, duration=20, equipment=["Bodyweight"]
            ):
                events.append(event)

        mock_retry.assert_called_once()
        assert events[-1]["type"] == "workout"
        assert events[-1]["data"]["title"] == "Bodyweight Fixed"
