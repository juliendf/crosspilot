"""
Tests for bounded API payloads (issue #21).

Covers four defences:

1. Write-schema bounds on POST /api/workouts/save and /api/workouts/share
   (max lengths, numeric ranges, ``extra="forbid"``) -> 422.
2. Bounded feedback metadata on POST /api/feedback/ -> 422.
3. Request-body size ceiling (413) on mutating routes, with normal requests
   and SSE streaming unaffected.
4. Per-user fixed-window rate limits on save / share / feedback -> 429.
"""

import json

import pytest
from unittest.mock import AsyncMock

from fastapi import status

from api.middleware.rate_limit import (
    RateLimitUnavailable,
    feedback_limiter,
    save_limiter,
    share_limiter,
)
from main import BodySizeLimitMiddleware, MAX_REQUEST_BODY_BYTES


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def workout_payload(**overrides) -> dict:
    """A valid, minimal save/share payload with optional field overrides."""
    payload = {
        "title": "Test AMRAP Workout",
        "markdownContent": "## Warm Up\n- 5 min row\n\n## Main\n- 10 burpees",
        "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
        "coachNotes": "Scale as needed.",
    }
    payload.update(overrides)
    return payload


def feedback_payload(**overrides) -> dict:
    """A valid feedback submission with optional field overrides."""
    payload = {
        "rating": 4,
        "category": "Bug Report",
        "message": "The timer freezes when switching from EMOM to Tabata.",
        "metadata": {
            "browser": "Chrome 120",
            "os": "macOS 14.2",
            "device_type": "desktop",
            "viewport": "1920x1080",
            "language": "en-US",
        },
    }
    payload.update(overrides)
    return payload


# ---------------------------------------------------------------------------
# 1. Workout write-schema bounds (422)
# ---------------------------------------------------------------------------

class TestWorkoutWriteBounds:
    """POST /api/workouts/save and /share reject unbounded payloads."""

    async def test_save_success_with_bounded_payload(self, client, mock_storage):
        """A payload inside every cap saves cleanly (200)."""
        mock_storage.save_workout.return_value = "workout-id-abc"
        resp = await client.post("/api/workouts/save", json=workout_payload())
        assert resp.status_code == 200
        assert resp.json()["status"] == "saved"

    async def test_share_success_with_bounded_payload(self, client, mock_storage):
        """A payload inside every cap shares cleanly (200)."""
        mock_storage.create_shared_workout.return_value = "share-id-abc"
        resp = await client.post(
            "/api/workouts/share", json=workout_payload(id="workout-id-abc")
        )
        assert resp.status_code == 200
        assert resp.json()["shareId"] == "share-id-abc"

    @pytest.mark.parametrize(
        "field,value",
        [
            ("title", "T" * 201),
            ("markdownContent", "M" * 50001),
            ("coachNotes", "N" * 4001),
            ("score", "S" * 201),
            ("completedAt", "C" * 65),
        ],
    )
    async def test_save_oversized_string_field_rejected(
        self, client, mock_storage, field, value
    ):
        """Every string field above its cap returns 422."""
        resp = await client.post(
            "/api/workouts/save", json=workout_payload(**{field: value})
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @pytest.mark.parametrize(
        "field,value",
        [
            ("title", "T" * 201),
            ("markdownContent", "M" * 50001),
            ("coachNotes", "N" * 4001),
            ("score", "S" * 201),
            ("completedAt", "C" * 65),
        ],
    )
    async def test_share_oversized_string_field_rejected(
        self, client, mock_storage, field, value
    ):
        """The share endpoint enforces the same string caps."""
        resp = await client.post(
            "/api/workouts/share", json=workout_payload(**{field: value})
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @pytest.mark.parametrize("rating", [0, 6, -1])
    async def test_save_rating_out_of_range_rejected(
        self, client, mock_storage, rating
    ):
        """rating must stay within 1..5."""
        resp = await client.post(
            "/api/workouts/save", json=workout_payload(rating=rating)
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    async def test_share_oversized_id_rejected(self, client, mock_storage):
        """A share id above 128 characters is rejected."""
        resp = await client.post(
            "/api/workouts/share", json=workout_payload(id="x" * 129)
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @pytest.mark.parametrize("field", ["title", "markdownContent"])
    async def test_save_missing_required_field_rejected(
        self, client, mock_storage, field
    ):
        """Removing a required field is a 422, not a silent empty write."""
        payload = workout_payload()
        del payload[field]
        resp = await client.post("/api/workouts/save", json=payload)
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    async def test_save_extra_unknown_field_rejected(self, client, mock_storage):
        """extra='forbid': unknown fields must not be silently accepted."""
        resp = await client.post(
            "/api/workouts/save",
            json=workout_payload(userId="attacker-controlled"),
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    async def test_share_extra_unknown_field_rejected(self, client, mock_storage):
        """The share endpoint also forbids unknown fields."""
        resp = await client.post(
            "/api/workouts/share",
            json=workout_payload(createdAt="2026-12-13T00:00:00Z"),
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @pytest.mark.parametrize(
        "timer",
        [
            {"type": "AMRAP", "durationMinutes": 601},
            {"type": "AMRAP", "durationMinutes": 0},
            {"type": "EMOM", "intervalSeconds": 3601},
            {"type": "TABATA", "intervalSeconds": 60, "restSeconds": 3601},
            {"type": "EMOM", "intervalSeconds": 60, "rounds": 201},
            {"type": "EMOM", "intervalSeconds": 60, "transitionSeconds": 3601},
        ],
    )
    async def test_save_timer_config_out_of_bounds_rejected(
        self, client, mock_storage, timer
    ):
        """TimerConfig numeric fields outside their range return 422."""
        resp = await client.post(
            "/api/workouts/save", json=workout_payload(timerConfig=timer)
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    async def test_normal_large_ai_workout_saves(self, client, mock_storage):
        """A large multi-section Hyrox markdown comfortably fits the caps."""
        mock_storage.save_workout.return_value = "workout-id-abc"
        sections = "\n\n".join(
            f"## Section {i}\n- 10 burpees\n- 15 wall balls\n- 500m ski erg\n"
            f"- 20 kb swings with detailed coaching notes for every single repetition\n"
            for i in range(300)
        )
        payload = workout_payload(markdownContent=sections)
        assert len(payload["markdownContent"]) > 30000
        resp = await client.post("/api/workouts/save", json=payload)
        assert resp.status_code == 200

    async def test_normal_large_ai_workout_shares(self, client, mock_storage):
        """The same large workout shares cleanly."""
        mock_storage.create_shared_workout.return_value = "share-id-abc"
        sections = "\n\n".join(
            f"## Section {i}\n- 10 burpees\n- 15 wall balls\n- 500m ski erg\n"
            f"- 20 kb swings with detailed coaching notes for every single repetition\n"
            for i in range(300)
        )
        resp = await client.post(
            "/api/workouts/share", json=workout_payload(markdownContent=sections)
        )
        assert resp.status_code == 200
        mock_storage.create_shared_workout.assert_called_once()


# ---------------------------------------------------------------------------
# 2. Feedback bounds (422)
# ---------------------------------------------------------------------------

class TestFeedbackBounds:
    """POST /api/feedback/ rejects unbounded or extra metadata fields."""

    async def test_feedback_success_with_bounded_payload(self, client, mock_storage):
        """A payload inside every cap is accepted (201)."""
        mock_storage.save_feedback.return_value = "fb-id"
        mock_storage.get_user_profile.return_value = {}
        resp = await client.post("/api/feedback/", json=feedback_payload())
        assert resp.status_code == 201

    @pytest.mark.parametrize(
        "field,value",
        [
            ("browser", "B" * 101),
            ("os", "O" * 101),
            ("device_type", "D" * 51),
            ("viewport", "V" * 51),
            ("language", "L" * 36),
        ],
    )
    async def test_feedback_oversized_metadata_rejected(
        self, client, mock_storage, field, value
    ):
        """Metadata string fields above their cap return 422."""
        payload = feedback_payload(metadata={**feedback_payload()["metadata"], field: value})
        resp = await client.post("/api/feedback/", json=payload)
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    async def test_feedback_extra_metadata_field_rejected(self, client, mock_storage):
        """extra='forbid' on FeedbackMetadata."""
        payload = feedback_payload(
            metadata={**feedback_payload()["metadata"], "userAgent": "x" * 500}
        )
        resp = await client.post("/api/feedback/", json=payload)
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    async def test_feedback_extra_top_level_field_rejected(self, client, mock_storage):
        """extra='forbid' on FeedbackSubmission."""
        payload = feedback_payload(injected="free-text")
        resp = await client.post("/api/feedback/", json=payload)
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# ---------------------------------------------------------------------------
# 3. Request-body size ceiling (413)
# ---------------------------------------------------------------------------

class TestRequestBodySizeLimit:
    """Mutating routes reject oversized bodies; SSE and normal bodies work."""

    async def test_oversized_body_on_save_returns_413(self, client, mock_storage):
        """A body above the ceiling is rejected before reaching the route."""
        oversized = {"title": "T" * (MAX_REQUEST_BODY_BYTES + 10)}
        resp = await client.post(
            "/api/workouts/save",
            json=oversized,
        )
        assert resp.status_code == 413
        assert resp.json()["detail"]["error_code"] == "payload_too_large"
        mock_storage.save_workout.assert_not_called()

    async def test_oversized_body_on_feedback_returns_413(self, client, mock_storage):
        """The ceiling applies to every mutating route."""
        oversized = feedback_payload(message="M" * (MAX_REQUEST_BODY_BYTES + 10))
        resp = await client.post("/api/feedback/", json=oversized)
        assert resp.status_code == 413
        mock_storage.save_feedback.assert_not_called()

    async def test_normal_body_still_accepted(self, client, mock_storage):
        """A normal-sized request passes the ceiling and reaches the route."""
        mock_storage.save_workout.return_value = "workout-id-abc"
        resp = await client.post("/api/workouts/save", json=workout_payload())
        assert resp.status_code == 200
        mock_storage.save_workout.assert_called_once()

    async def test_sse_streaming_unaffected(
        self, client, mock_storage, mock_chat_with_coach, mock_chat_rate_limiter
    ):
        """POST bodies under the ceiling still stream SSE responses."""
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

    async def test_streamed_body_without_content_length_is_capped(self):
        """A chunked request with no Content-Length still gets cut off."""
        max_bytes = 100
        received_chunks = []

        async def downstream_app(scope, receive, send):
            body = b""
            while True:
                message = await receive()
                if message["type"] == "http.request":
                    body += message.get("body", b"")
                    received_chunks.append(message.get("body", b""))
                    if not message.get("more_body"):
                        break
                else:
                    break
            await send({
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            })
            await send({"type": "http.response.body", "body": b"{}"})

        async def receive():
            # Two chunks, no Content-Length header anywhere in the scope.
            if not received_chunks:
                return {"type": "http.request", "body": b"x" * 80, "more_body": True}
            if len(received_chunks) == 1:
                return {"type": "http.request", "body": b"y" * 80, "more_body": False}
            return {"type": "http.disconnect"}

        sent = []

        async def send(message):
            sent.append(message)

        middleware = BodySizeLimitMiddleware(downstream_app, max_bytes=max_bytes)
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/workouts/save",
            "headers": [(b"content-type", b"application/json")],
        }
        await middleware(scope, receive, send)

        assert sent[0]["type"] == "http.response.start"
        assert sent[0]["status"] == 413
        # The downstream app must never have seen the full body.
        assert sum(len(c) for c in received_chunks) <= max_bytes + 80

    async def test_non_mutating_method_is_not_limited(self):
        """GET requests never hit the body ceiling, whatever their headers."""
        async def downstream_app(scope, receive, send):
            await send({
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            })
            await send({"type": "http.response.body", "body": b"{}"})

        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            return {"type": "http.request", "body": b"z" * 500, "more_body": False}

        middleware = BodySizeLimitMiddleware(downstream_app, max_bytes=100)
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/workouts/history",
            "headers": [(b"content-length", b"500")],
        }
        await middleware(scope, receive, send)
        assert sent[0]["status"] == 200


# ---------------------------------------------------------------------------
# 4. Per-user write rate limits (429)
# ---------------------------------------------------------------------------

class TestWriteRateLimits:
    """Repeated writes to save/share/feedback eventually hit 429."""

    async def test_repeated_saves_hit_429(self, client, mock_storage, monkeypatch):
        """The N+1th save within the window is rejected with 429."""
        monkeypatch.setattr(save_limiter, "max_requests", 2)
        mock_storage.save_workout.return_value = "workout-id-abc"

        assert (await client.post("/api/workouts/save", json=workout_payload())).status_code == 200
        assert (await client.post("/api/workouts/save", json=workout_payload())).status_code == 200
        resp = await client.post("/api/workouts/save", json=workout_payload())

        assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert resp.json()["detail"]["error_code"] == "rate_limit_exceeded"
        # Only the two allowed saves reached storage.
        assert mock_storage.save_workout.call_count == 2

    async def test_repeated_shares_hit_429(self, client, mock_storage, monkeypatch):
        """The N+1th share within the window is rejected with 429."""
        monkeypatch.setattr(share_limiter, "max_requests", 2)
        mock_storage.create_shared_workout.return_value = "share-id-abc"

        assert (await client.post("/api/workouts/share", json=workout_payload())).status_code == 200
        assert (await client.post("/api/workouts/share", json=workout_payload())).status_code == 200
        resp = await client.post("/api/workouts/share", json=workout_payload())

        assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert mock_storage.create_shared_workout.call_count == 2

    async def test_repeated_feedback_hits_429(self, client, mock_storage, monkeypatch):
        """The N+1th feedback submission within the window is rejected."""
        monkeypatch.setattr(feedback_limiter, "max_requests", 2)
        mock_storage.save_feedback.return_value = "fb-id"
        mock_storage.get_user_profile.return_value = {}

        for _ in range(2):
            resp = await client.post("/api/feedback/", json=feedback_payload())
            assert resp.status_code == 201
        resp = await client.post("/api/feedback/", json=feedback_payload())

        assert resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert mock_storage.save_feedback.call_count == 2

    async def test_save_503_when_limiter_unavailable(self, client, mock_storage, monkeypatch):
        """A rate-limiter outage fails closed with 503, not 429 or 500."""
        monkeypatch.setattr(
            save_limiter,
            "is_allowed",
            AsyncMock(side_effect=RateLimitUnavailable("db down")),
        )
        resp = await client.post("/api/workouts/save", json=workout_payload())
        assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        mock_storage.save_workout.assert_not_called()

    async def test_feedback_503_when_limiter_unavailable(self, client, mock_storage, monkeypatch):
        """Feedback also fails closed on a limiter outage."""
        monkeypatch.setattr(
            feedback_limiter,
            "is_allowed",
            AsyncMock(side_effect=RateLimitUnavailable("db down")),
        )
        resp = await client.post("/api/feedback/", json=feedback_payload())
        assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        mock_storage.save_feedback.assert_not_called()
