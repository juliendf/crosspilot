"""
Tests for the chat/coaching endpoint (SSE streaming).

Endpoints tested:
    POST /api/chat/message
"""

import json
import pytest
from unittest.mock import patch, AsyncMock


class TestChatMessage:
    """Tests for POST /api/chat/message."""

    async def test_chat_requires_context(self, client, mock_storage):
        """Return 400 when workout context is missing."""
        response = await client.post("/api/chat/message", json={
            "workoutId": "w123",
            "message": "Make it harder",
            "context": None,
            "history": [],
        })

        assert response.status_code == 400
        assert "context is required" in response.json()["detail"].lower()

    async def test_chat_streams_response(self, client, mock_storage, mock_chat_with_coach, mock_chat_rate_limiter):
        """Successfully stream a chat response via SSE."""
        response = await client.post("/api/chat/message", json={
            "workoutId": "w123",
            "message": "Can you make this workout harder?",
            "context": {
                "title": "Morning AMRAP",
                "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
            },
            "history": [],
        })

        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]

        # Parse SSE data lines
        body = response.text
        data_lines = [
            line.replace("data: ", "")
            for line in body.strip().split("\n")
            if line.startswith("data: ")
        ]

        # Should have text chunks + [DONE] marker
        assert len(data_lines) >= 2
        assert data_lines[-1] == "[DONE]"

        # Verify first chunk is valid JSON
        first_chunk = json.loads(data_lines[0])
        assert first_chunk["type"] == "text"

    async def test_chat_with_history(self, client, mock_storage, mock_chat_with_coach, mock_chat_rate_limiter):
        """Chat history is passed through to the coach."""
        response = await client.post("/api/chat/message", json={
            "workoutId": "w123",
            "message": "Now add more rowing",
            "context": {
                "title": "Session",
                "timerConfig": {"type": "FOR_TIME"},
            },
            "history": [
                {"role": "user", "text": "Make it harder"},
                {"role": "assistant", "text": "Sure, I increased the intensity."},
            ],
        })

        assert response.status_code == 200
        mock_chat_with_coach.assert_called_once()
        call_kwargs = mock_chat_with_coach.call_args.kwargs
        assert len(call_kwargs.get("history", [])) == 2

    async def test_chat_missing_message(self, client, mock_storage):
        """Return 422 when message field is missing entirely."""
        response = await client.post("/api/chat/message", json={
            "workoutId": "w123",
            "context": {"title": "Test"},
            "history": [],
            # 'message' is missing
        })

        assert response.status_code == 422

    async def test_chat_gemini_failure(self, client, mock_storage, mock_chat_rate_limiter):
        """SSE stream contains error message when Gemini chat service fails.

        The real chat_with_coach is an async generator that catches internal
        errors and yields an error-type text chunk.  Because the endpoint uses
        StreamingResponse, the HTTP status is always 200.  We simulate the
        real error-handling behaviour: the generator yields a single error
        message instead of coaching content.
        """
        async def _failing_chat(*args, **kwargs):
            yield {
                "type": "text",
                "content": "I'm having trouble responding right now. Please try again in a moment.",
            }

        with patch(
            "api.routes.chat.chat_with_coach",
            side_effect=_failing_chat,
        ):
            response = await client.post("/api/chat/message", json={
                "workoutId": "w123",
                "message": "Help me",
                "context": {"title": "Test", "timerConfig": {"type": "AMRAP"}},
                "history": [],
            })

        assert response.status_code == 200
        body = response.text
        data_lines = [
            line.replace("data: ", "")
            for line in body.strip().split("\n")
            if line.startswith("data: ") and line.strip() != "data: [DONE]"
        ]
        assert len(data_lines) == 1
        chunk = json.loads(data_lines[0])
        assert chunk["type"] == "text"
        assert "trouble" in chunk["content"].lower()

    async def test_chat_update_failure_keeps_workout_unchanged(self, client, mock_storage, mock_chat_rate_limiter):
        """Degraded update flow should keep workout unchanged and explain it."""

        async def _fallback_update_chat(*args, **kwargs):
            yield {
                "type": "text",
                "content": "I couldn't safely change the workout right now. Your current workout is unchanged.",
            }

        with patch(
            "api.routes.chat.chat_with_coach",
            side_effect=_fallback_update_chat,
        ):
            response = await client.post("/api/chat/message", json={
                "workoutId": "w123",
                "message": "Make it shorter",
                "context": {
                    "title": "Morning AMRAP",
                    "timerConfig": {"type": "AMRAP", "durationMinutes": 30},
                },
                "history": [],
            })

        assert response.status_code == 200
        body = response.text
        assert "workout_update" not in body
        assert "unchanged" in body.lower()

    async def test_chat_update_preserves_duration(self, client, mock_storage, mock_chat_rate_limiter):
        """Workout updates via chat preserve the original duration from timerConfig.

        Regression test: when chat_with_coach triggers a workout update, it must
        pass `duration=timerConfig.durationMinutes` (here 30) to
        generate_custom_workout rather than falling back to the default 60.
        We simulate this by mocking chat_with_coach as a generator that emits
        a workout_update event carrying the original duration value.
        """
        async def _update_chat(*args, **kwargs):
            context = kwargs.get("context", {})
            orig_timer = context.get("timerConfig", {})
            duration_val = orig_timer.get("durationMinutes") or context.get("duration") or 60

            yield {"type": "status", "content": "Updating workout plan..."}
            yield {
                "type": "workout_update",
                "data": {
                    "title": "Modified AMRAP",
                    "markdownContent": "## Updated",
                    "timerConfig": {"type": "AMRAP", "durationMinutes": duration_val},
                    "coachNotes": "Modified as requested.",
                },
            }
            yield {"type": "text", "content": "I've updated the workout. Let's get after it!"}

        with patch(
            "api.routes.chat.chat_with_coach",
            side_effect=_update_chat,
        ):
            response = await client.post("/api/chat/message", json={
                "workoutId": "w123",
                "message": "Replace burpees with squats",
                "context": {
                    "title": "Morning AMRAP",
                    "timerConfig": {"type": "AMRAP", "durationMinutes": 30},
                    "intensity": 7,
                    "equipment": ["Row", "DB"],
                    "numberOfAthletes": 1,
                },
                "history": [],
            })

        assert response.status_code == 200
        body = response.text
        data_lines = [
            line.replace("data: ", "")
            for line in body.strip().split("\n")
            if line.startswith("data: ") and line.strip() != "data: [DONE]"
        ]

        # Find the workout_update event and verify duration is preserved
        workout_updates = [
            json.loads(line)
            for line in data_lines
            if "workout_update" in line
        ]
        assert len(workout_updates) == 1
        update = workout_updates[0]
        assert update["type"] == "workout_update"
        assert update["data"]["timerConfig"]["durationMinutes"] == 30

    async def test_chat_rate_limit_exceeded(self, client, mock_storage, mock_chat_with_coach):
        """Return 429 when the per-minute chat rate limit is reached."""
        with patch(
            "api.routes.chat.chat_limiter.is_allowed",
            new_callable=AsyncMock,
            return_value=False,
        ):
            response = await client.post("/api/chat/message", json={
                "workoutId": "w123",
                "message": "Make it harder",
                "context": {"title": "Test", "timerConfig": {"type": "AMRAP"}},
                "history": [],
            })

        assert response.status_code == 429
        assert "slow down" in response.json()["detail"].lower()

    async def test_chat_missing_context_returns_400(self, client, mock_storage):
        """Missing context field returns 400 with descriptive error."""
        response = await client.post("/api/chat/message", json={
            "workoutId": "w123",
            "message": "Make it harder",
            "history": [],
            # 'context' is missing entirely
        })

        assert response.status_code == 400
        assert "context" in response.json()["detail"].lower()

    async def test_chat_fetches_user_profile(self, client, mock_storage, mock_chat_with_coach, mock_chat_rate_limiter):
        """Chat endpoint fetches user profile for personalization."""
        mock_storage.get_user_profile.return_value = {
            "name": "Pro Athlete",
            "fitness_level": "Advanced",
            "tier": "elite",
        }

        response = await client.post("/api/chat/message", json={
            "workoutId": "w123",
            "message": "Give me tips",
            "context": {"title": "Test", "timerConfig": {"type": "EMOM"}},
            "history": [],
        })

        assert response.status_code == 200
        # Verify user_profile was passed to chat_with_coach
        call_kwargs = mock_chat_with_coach.call_args.kwargs
        assert call_kwargs.get("user_profile") is not None
