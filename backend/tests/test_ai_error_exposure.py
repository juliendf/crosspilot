"""Regression tests: raw provider error text never reaches API or SSE clients.

Every AI generation/chat path must answer with a fixed generic message plus a
stable ``error_code``, while the raw upstream detail and a correlation id are
logged server-side. These tests inject upstream failures whose message
contains :data:`SENTINEL` (a stand-in for a leaked 401 body) and assert the
sentinel appears in the server logs but never in the response body.
"""

from __future__ import annotations

import logging
import re
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.ai_client import (
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
)

SENTINEL = "secret-upstream-401-body"
CORRELATION_ID_RE = re.compile(r"^[0-9a-f]{12}$")

TEST_USER_ID = "test-user-123"
PLAN_ID = "plan-abc"
SESSION_ID = "w1_d2"

PROFILE = {
    "id": TEST_USER_ID,
    "name": "Test Athlete",
    "fitness_level": "Intermediate",
    "tier": "free",
    "role": "user",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _plan_dict() -> dict:
    return {
        "planId": PLAN_ID,
        "userId": TEST_USER_ID,
        "goal": "Sub-90 Hyrox",
        "targetDate": None,
        "weeksTotal": 1,
        "trainingDaysPerWeek": 1,
        "status": "active",
        "createdAt": "2026-01-01T00:00:00+00:00",
        "completedSessionsCount": 0,
        "totalSessionsCount": 1,
        "weeks": [],
    }


def _session_doc() -> dict:
    return {
        "sessionId": SESSION_ID,
        "planId": PLAN_ID,
        "userId": TEST_USER_ID,
        "week": 1,
        "day": 2,
        "sessionLabel": "Week 1 - Day 2: Threshold Run",
        "focus": "Threshold Run",
        "targetDurationMinutes": 45,
        "intensity": "Hard",
        "briefDescription": "3x8min at threshold.",
        "status": "pending",
        "perceivedDifficulty": None,
        "notes": None,
        "completedAt": None,
        "hasWorkout": False,
    }


def _assert_safe_payload(payload: dict, error_code: str) -> None:
    """Assert the payload is generic, references a correlation id, and leaks nothing."""
    from services.ai_errors import GENERIC_MESSAGES

    assert payload["error_code"] == error_code
    # The message must be exactly the fixed sentence for that code, so any
    # drift towards raw provider text fails the test.
    assert payload["message"] == GENERIC_MESSAGES[error_code]
    assert SENTINEL not in payload["message"]
    assert "Unauthorized" not in payload["message"]
    assert CORRELATION_ID_RE.match(payload["reference"]), payload["reference"]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_plan_storage() -> MagicMock:
    """Storage mock for the plan-generation route (profile, quota, save)."""
    fake_storage = MagicMock(name="fake_plan_storage")
    fake_storage.get_user_profile = MagicMock(return_value=dict(PROFILE))
    fake_storage.update_user_profile = MagicMock(return_value=dict(PROFILE))
    fake_storage.count_active_training_plans = MagicMock(return_value=0)
    fake_storage.save_training_plan = MagicMock(return_value=_plan_dict())
    return fake_storage


def _plan_client_patches(plan_client, fake_storage):
    """Patch sites for plan-generation route tests around a provider client."""
    from services import training_plan_service

    return [
        patch("api.routes.training_plans.storage_service", fake_storage),
        patch(
            "api.routes.training_plans.check_rate_limit",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch.object(training_plan_service, "training_plan_client", plan_client),
    ]


@pytest.fixture
async def plan_generation_client(override_auth):
    """Authenticated client whose plan-generation AI call fails with the sentinel."""
    from httpx import ASGITransport, AsyncClient

    from main import app

    # Fail at the provider client so the service layer's own error mapping
    # (not a mocked-out service call) is exercised end to end.
    failing_plan_client = MagicMock(name="failing_plan_client")
    failing_plan_client.generate_content = AsyncMock(
        side_effect=AINonTransientError(f"401 Unauthorized: {SENTINEL}")
    )
    patches = _plan_client_patches(failing_plan_client, _make_plan_storage())

    from contextlib import ExitStack

    with ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client


@pytest.fixture
async def plan_malformed_client(override_auth):
    """Authenticated client whose plan generation returns an unparseable payload."""
    from httpx import ASGITransport, AsyncClient

    from contextlib import ExitStack

    from main import app

    malformed_plan_client = MagicMock(name="malformed_plan_client")
    malformed_plan_client.generate_content = AsyncMock(return_value="not json")
    patches = _plan_client_patches(malformed_plan_client, _make_plan_storage())

    with ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client


@pytest.fixture
async def session_generation_client(override_auth):
    """Authenticated client whose session-generation AI call fails with the sentinel."""
    from httpx import ASGITransport, AsyncClient

    from main import app

    fake_storage = MagicMock(name="fake_session_storage")
    fake_storage.get_user_profile = MagicMock(return_value=dict(PROFILE))
    fake_storage.update_user_profile = MagicMock(return_value=dict(PROFILE))
    fake_storage.get_training_plan = MagicMock(return_value=_plan_dict())
    fake_storage.get_training_plan_session = MagicMock(return_value=_session_doc())
    fake_storage.list_training_plan_sessions = MagicMock(return_value=[])
    fake_storage.update_training_plan_session = MagicMock(
        return_value=_session_doc()
    )

    with patch("api.routes.training_plans.storage_service", fake_storage), patch(
        "api.routes.training_plan_sessions.storage_service", fake_storage
    ), patch(
        "api.routes.training_plans.check_rate_limit",
        new_callable=AsyncMock,
        return_value=True,
    ), patch(
        "api.routes.training_plan_sessions.generate_session_workout",
        new_callable=AsyncMock,
        side_effect=AINonTransientError(f"401 Unauthorized: {SENTINEL}"),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client


# ---------------------------------------------------------------------------
# HTTP paths
# ---------------------------------------------------------------------------

class TestWorkoutGenerationErrorExposure:
    """POST /api/workouts/generate and /regenerate never echo upstream text."""

    async def test_generate_non_transient_failure_is_generic(
        self, client, caplog
    ):
        with caplog.at_level(logging.ERROR), patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=AINonTransientError(f"401 Unauthorized: {SENTINEL}"),
        ):
            response = await client.post(
                "/api/workouts/generate", json={"duration": 30}
            )

        assert response.status_code == 502
        assert SENTINEL not in response.text
        _assert_safe_payload(response.json()["detail"], "ai_error")

        # Operators can still trace the incident from the logs.
        assert SENTINEL in caplog.text
        assert response.json()["detail"]["reference"] in caplog.text

    async def test_generate_invalid_response_is_generic(self, client):
        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=AIInvalidResponseError(f"bad payload: {SENTINEL}"),
        ):
            response = await client.post(
                "/api/workouts/generate", json={"duration": 30}
            )

        assert response.status_code == 502
        assert SENTINEL not in response.text
        _assert_safe_payload(response.json()["detail"], "ai_invalid_response")

    async def test_generate_timeout_and_transient_stay_stable(self, client):
        for error, status_code, error_code in (
            (AITimeoutError(f"deadline exceeded: {SENTINEL}"), 504, "ai_timeout"),
            (AITransientError(f"503 from upstream: {SENTINEL}"), 503, "ai_unavailable"),
        ):
            with patch(
                "api.routes.workouts.generate_custom_workout",
                new_callable=AsyncMock,
                side_effect=error,
            ):
                response = await client.post(
                    "/api/workouts/generate", json={"duration": 30}
                )

            assert response.status_code == status_code
            assert SENTINEL not in response.text
            _assert_safe_payload(response.json()["detail"], error_code)

    async def test_generate_unexpected_failure_is_generic(self, client, caplog):
        with caplog.at_level(logging.ERROR), patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=RuntimeError(f"boom {SENTINEL}"),
        ):
            response = await client.post(
                "/api/workouts/generate", json={"duration": 30}
            )

        assert response.status_code == 500
        assert SENTINEL not in response.text
        _assert_safe_payload(response.json()["detail"], "internal_error")
        assert SENTINEL in caplog.text

    async def test_regenerate_non_transient_failure_is_generic(
        self, regen_client, mock_analytics_service, caplog
    ):
        with caplog.at_level(logging.ERROR), patch(
            "api.routes.workouts.generate_custom_workout",
            side_effect=AINonTransientError(f"401 Unauthorized: {SENTINEL}"),
        ):
            response = await regen_client.post(
                "/api/workouts/regenerate",
                json={
                    "sessionId": "session-1",
                    "preset": "hyrox",
                    "structure": "FOR_TIME",
                    "intensity": 6,
                    "duration": 45,
                },
            )

        assert response.status_code == 502
        assert SENTINEL not in response.text
        _assert_safe_payload(response.json()["detail"], "ai_error")
        assert SENTINEL in caplog.text


class TestStreamedGenerationErrorExposure:
    """POST /api/workouts/generate/stream never echoes upstream text."""

    async def test_stream_non_transient_failure_is_generic(self, client, caplog):
        async def _failing_stream(*args, **kwargs):
            raise AINonTransientError(f"401 Unauthorized: {SENTINEL}")
            yield  # pragma: no cover

        with caplog.at_level(logging.ERROR), patch(
            "api.routes.workouts.generate_custom_workout_stream",
            side_effect=_failing_stream,
        ):
            response = await client.post(
                "/api/workouts/generate/stream", json={"intensity": 6, "duration": 45}
            )

        assert response.status_code == 200
        assert SENTINEL not in response.text
        assert '"error_code": "ai_error"' in response.text
        reference = re.search(r'"reference": "([0-9a-f]{12})"', response.text)
        assert reference is not None
        assert SENTINEL in caplog.text
        assert reference.group(1) in caplog.text

    async def test_stream_invalid_response_is_generic(self, client):
        async def _failing_stream(*args, **kwargs):
            raise AIInvalidResponseError(f"bad payload: {SENTINEL}")
            yield  # pragma: no cover

        with patch(
            "api.routes.workouts.generate_custom_workout_stream",
            side_effect=_failing_stream,
        ):
            response = await client.post(
                "/api/workouts/generate/stream", json={"intensity": 6, "duration": 45}
            )

        assert SENTINEL not in response.text
        assert '"error_code": "ai_invalid_response"' in response.text
        assert '"type": "error"' in response.text

    async def test_stream_unexpected_failure_is_generic(self, client, caplog):
        async def _failing_stream(*args, **kwargs):
            raise RuntimeError(f"boom {SENTINEL}")
            yield  # pragma: no cover

        with caplog.at_level(logging.ERROR), patch(
            "api.routes.workouts.generate_custom_workout_stream",
            side_effect=_failing_stream,
        ):
            response = await client.post(
                "/api/workouts/generate/stream", json={"intensity": 6, "duration": 45}
            )

        assert SENTINEL not in response.text
        assert '"error_code": "internal_error"' in response.text
        assert SENTINEL in caplog.text


# ---------------------------------------------------------------------------
# Training plan paths
# ---------------------------------------------------------------------------

class TestTrainingPlanErrorExposure:
    """Plan skeleton and plan-session generation never echo upstream text."""

    async def test_plan_generation_is_generic(self, plan_generation_client, caplog):
        with caplog.at_level(logging.ERROR):
            response = await plan_generation_client.post(
                "/api/training-plan/generate",
                json={
                    "goal": "Sub-90 Hyrox",
                    "weeksTotal": 4,
                    "trainingDaysPerWeek": 3,
                },
            )

        assert response.status_code == 502
        assert SENTINEL not in response.text
        _assert_safe_payload(response.json()["detail"], "ai_error")
        assert SENTINEL in caplog.text

    async def test_plan_malformed_payload_is_generic(
        self, plan_malformed_client, caplog
    ):
        with caplog.at_level(logging.ERROR):
            response = await plan_malformed_client.post(
                "/api/training-plan/generate",
                json={
                    "goal": "Sub-90 Hyrox",
                    "weeksTotal": 4,
                    "trainingDaysPerWeek": 3,
                },
            )

        assert response.status_code == 502
        _assert_safe_payload(response.json()["detail"], "ai_invalid_response")
        assert SENTINEL not in response.text
        assert response.json()["detail"]["reference"] in caplog.text

    async def test_session_generation_is_generic(
        self, session_generation_client, caplog
    ):
        with caplog.at_level(logging.ERROR):
            response = await session_generation_client.post(
                f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
                json={},
            )

        assert response.status_code == 502
        assert SENTINEL not in response.text
        _assert_safe_payload(response.json()["detail"], "ai_error")
        assert SENTINEL in caplog.text


# ---------------------------------------------------------------------------
# Helper module contract
# ---------------------------------------------------------------------------

class TestAiErrorHelpers:
    """Unit-level contract for :mod:`services.ai_errors`."""

    def test_correlation_ids_are_short_unique_hex(self):
        from services.ai_errors import new_correlation_id

        first = new_correlation_id()
        second = new_correlation_id()

        assert CORRELATION_ID_RE.match(first)
        assert CORRELATION_ID_RE.match(second)
        assert first != second

    @pytest.mark.parametrize(
        ("error", "status_code", "error_code"),
        [
            (AITimeoutError("slow"), 504, "ai_timeout"),
            (AITransientError("boom"), 503, "ai_unavailable"),
            (AIInvalidResponseError("bad"), 502, "ai_invalid_response"),
            (AINonTransientError("nope"), 502, "ai_error"),
        ],
    )
    def test_safe_detail_maps_classes_to_stable_codes(
        self, error, status_code, error_code
    ):
        from services.ai_errors import GENERIC_MESSAGES, safe_detail

        resolved_status, detail = safe_detail(error, correlation_id="abc123abc123")

        assert resolved_status == status_code
        assert detail["error_code"] == error_code
        assert detail["message"] == GENERIC_MESSAGES[error_code]
        assert str(error) not in detail["message"]
        assert detail["reference"] == "abc123abc123"

    def test_safe_detail_handles_base_and_foreign_exceptions(self):
        from services.ai_client import AIClientError
        from services.ai_errors import safe_detail

        status_code, detail = safe_detail(
            AIClientError("provider exploded"), correlation_id="abc123abc123"
        )
        assert status_code == 502
        assert detail["error_code"] == "ai_error"

        # Non-AI exceptions degrade to a 500 internal error, never a 502.
        status_code, detail = safe_detail(
            RuntimeError("db down"), correlation_id="abc123abc123"
        )
        assert status_code == 500
        assert detail["error_code"] == "internal_error"

    def test_log_ai_failure_includes_original_error(self, caplog):
        from services.ai_errors import log_ai_failure

        cause = ValueError(f"root cause {SENTINEL}")
        error = AINonTransientError(
            f"wrapped {SENTINEL}", original_error=cause
        )

        with caplog.at_level(logging.ERROR):
            log_ai_failure(
                "workouts.generate", error, correlation_id="abc123abc123", user_id="u1"
            )

        assert "abc123abc123" in caplog.text
        assert "workouts.generate" in caplog.text
        assert "user=u1" in caplog.text
        assert SENTINEL in caplog.text
        assert "root cause" in caplog.text

    def test_sse_event_is_leak_free(self, caplog):
        from services.ai_errors import ai_sse_error_event, internal_sse_error_event

        with caplog.at_level(logging.ERROR):
            event = ai_sse_error_event(
                "workouts.generate.stream",
                AINonTransientError(f"401 {SENTINEL}"),
                user_id="u1",
            )
            internal_event = internal_sse_error_event(
                "workouts.generate.stream", RuntimeError(f"500 {SENTINEL}"), user_id="u1"
            )

        assert event["type"] == "error"
        assert event["error_code"] == "ai_error"
        assert SENTINEL not in str(event)
        assert internal_event["error_code"] == "internal_error"
        assert SENTINEL not in str(internal_event)
        assert internal_event["reference"] in caplog.text


# ---------------------------------------------------------------------------
# Chat path
# ---------------------------------------------------------------------------

class TestChatErrorExposure:
    """Coach H fallbacks stay generic when the provider call fails."""

    async def test_chat_failure_never_echoes_provider_text(self, caplog):
        """A provider exception mid-chat yields generic guidance, never raw text."""
        from services import gemini_service

        mock_chat = MagicMock()
        mock_chat.send_message_stream.side_effect = RuntimeError(
            f"401 Unauthorized: {SENTINEL}"
        )
        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with caplog.at_level(logging.ERROR), patch.object(
            gemini_service, "_load_knowledge_base", return_value="KB"
        ), patch.object(gemini_service, "genai_client", mock_client):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="Make it shorter",
                history=[],
                internal_call=True,
                context={"title": "WOD", "markdownContent": "## Main"},
            ):
                events.append(event)

        assert events, "chat must always yield at least one event"
        for event in events:
            assert SENTINEL not in str(event)
        assert any(event["type"] == "text" for event in events)

    async def test_chat_mid_stream_failure_never_echoes_provider_text(self, caplog):
        """A failure while iterating chunks also stays generic."""
        from services import gemini_service

        def _broken_stream():
            chunk = MagicMock()
            chunk.text = "Starting"
            chunk.parts = [MagicMock(function_call=None)]
            yield chunk
            raise RuntimeError(f"connection reset: {SENTINEL}")

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = _broken_stream()
        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with caplog.at_level(logging.ERROR), patch.object(
            gemini_service, "_load_knowledge_base", return_value="KB"
        ), patch.object(gemini_service, "genai_client", mock_client):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="How should I pace this?",
                history=[],
                internal_call=True,
                context={"title": "WOD", "markdownContent": "## Main"},
            ):
                events.append(event)

        assert events
        for event in events:
            assert SENTINEL not in str(event)
