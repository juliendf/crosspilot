"""Cost-abuse guardrails for the public backend.

Covers the distributed rate limiters, the weekly quota endpoint, request caps
on prompt material and hard output-token ceilings on Gemini calls.

Storage is a real SQLite database (created by the conftest
autouse fixture). The limiter's check-and-increment is a single atomic
upsert, so concurrent requests are serialized by the database and the
``max_requests`` bound cannot be raced past.
"""

import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from api.middleware.rate_limit import (
    BETA_CODE_MAX_REQUESTS,
    CHAT_MAX_REQUESTS,
    FREE_REGEN_WINDOW_SECONDS,
    DatabaseRateLimiter,
    RateLimitUnavailable,
    _current_week_str,
    check_rate_limit,
)
from config import Settings
from db.models import RateLimit, RateLimitWindow
from db.session import get_db_session
from services import gemini_service

TEST_USER_ID = "test-user-123"

SAMPLE_WORKOUT_JSON = json.dumps({
    "title": "Endurance Blitz",
    "markdownContent": (
        "## Warm Up\n- Row 500m\n- 10 air squats\n\n"
        "## Main\n- 21-15-9 Thrusters & Burpees\n- 500m row\n\n"
        "## Cool-down\n- Walk 3 minutes\n- Stretch hips"
    ),
    "timerConfig": {"type": "FOR_TIME", "durationMinutes": 25},
    "coachNotes": "Push the pace on thrusters.",
})


def _generation_client():
    client = MagicMock()
    client.models.generate_content.return_value.text = SAMPLE_WORKOUT_JSON
    return client


# ---------------------------------------------------------------------------
# Weekly-limit helpers (SaaS profile: ENABLE_RATE_LIMITS=true)
# ---------------------------------------------------------------------------

def _enable_weekly_limits():
    """Force the SaaS profile (weekly limits on) for a single test."""
    settings = Settings(enable_rate_limits=True)
    return patch("api.middleware.rate_limit.get_settings", return_value=settings)


def _seed_weekly_count(user_id: str, week: str, count: int) -> None:
    with get_db_session() as session:
        session.add(RateLimit(user_id=user_id, week_start=week, count=count))


def _seed_window_count(limiter: str, user_id: str, bucket: int, count: int) -> None:
    from datetime import timedelta

    from db.models import RateLimitWindow

    with get_db_session() as session:
        session.add(
            RateLimitWindow(
                limiter=limiter,
                user_id=user_id,
                window_bucket=bucket,
                window_end=datetime.now(timezone.utc) + timedelta(seconds=60),
                count=count,
            )
        )


def _http_client():
    from main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _chat_payload(message="How should I pace this?"):
    return {
        "workoutId": "current",
        "message": message,
        "context": {"title": "Test WOD", "timerConfig": {"type": "AMRAP"}},
        "history": [],
    }


# ---------------------------------------------------------------------------
# Distributed limiter
# ---------------------------------------------------------------------------

class TestDatabaseRateLimiter:
    def test_over_limit_denies_without_incrementing(self):
        bucket = int(datetime.now(timezone.utc).timestamp() // 60)
        _seed_window_count("chat", TEST_USER_ID, bucket, CHAT_MAX_REQUESTS)
        limiter = DatabaseRateLimiter("chat", CHAT_MAX_REQUESTS, 60)

        assert asyncio.run(limiter.is_allowed(TEST_USER_ID)) is False

        with get_db_session() as session:
            row = session.get(
                RateLimitWindow, ("chat", TEST_USER_ID, bucket)
            )
        assert row.count == CHAT_MAX_REQUESTS

    def test_key_is_the_verified_uid(self):
        limiter = DatabaseRateLimiter("chat", CHAT_MAX_REQUESTS, 60)

        assert asyncio.run(limiter.is_allowed(TEST_USER_ID)) is True

        with get_db_session() as session:
            rows = session.query(RateLimitWindow).all()
        assert len(rows) == 1
        assert rows[0].user_id == TEST_USER_ID

    def test_window_end_is_a_timestamp_not_a_string(self):
        limiter = DatabaseRateLimiter("chat", CHAT_MAX_REQUESTS, 60)

        assert asyncio.run(limiter.is_allowed(TEST_USER_ID)) is True

        with get_db_session() as session:
            row = session.query(RateLimitWindow).one()
        assert isinstance(row.window_end, datetime), type(row.window_end)
        assert row.window_end.tzinfo is not None

    def test_invalid_key_is_denied_without_db_access(self):
        limiter = DatabaseRateLimiter("chat", CHAT_MAX_REQUESTS, 60)

        with patch(
            "api.middleware.rate_limit.get_db_session"
        ) as mock_session:
            with pytest.raises(RateLimitUnavailable):
                asyncio.run(limiter.is_allowed(""))
            mock_session.assert_not_called()

    def test_db_failure_is_denied(self):
        limiter = DatabaseRateLimiter("chat", CHAT_MAX_REQUESTS, 60)

        with patch(
            "api.middleware.rate_limit.get_db_session",
            side_effect=RuntimeError("database unavailable"),
        ):
            with pytest.raises(RateLimitUnavailable):
                asyncio.run(limiter.is_allowed(TEST_USER_ID))

    @pytest.mark.asyncio
    async def test_parallel_requests_cannot_exceed_limit(self):
        """12 concurrent callers share one counter and only 5 succeed.

        The limiter dispatches its blocking database work to a bounded thread
        pool. The check-and-increment is one atomic upsert, so the database
        serializes the competing writers and the committed count stays at or
        below the configured maximum.
        """
        workers = 12
        limiter = DatabaseRateLimiter("chat", 5, 60)

        results = await asyncio.gather(
            *(limiter.is_allowed(TEST_USER_ID) for _ in range(workers))
        )

        assert sum(results) == 5, results
        bucket = int(datetime.now(timezone.utc).timestamp() // 60)
        with get_db_session() as session:
            row = session.get(RateLimitWindow, ("chat", TEST_USER_ID, bucket))
        assert row.count == 5

    def test_beta_code_limiter_is_distributed_and_bounded(self):
        bucket = int(datetime.now(timezone.utc).timestamp() // 900)
        limiter = DatabaseRateLimiter("beta_code", BETA_CODE_MAX_REQUESTS, 900)

        results = [
            asyncio.run(limiter.is_allowed(TEST_USER_ID))
            for _ in range(BETA_CODE_MAX_REQUESTS + 1)
        ]

        assert results == [True] * BETA_CODE_MAX_REQUESTS + [False]
        with get_db_session() as session:
            row = session.get(RateLimitWindow, ("beta_code", TEST_USER_ID, bucket))
        assert row.count == BETA_CODE_MAX_REQUESTS


# ---------------------------------------------------------------------------
# Route-level enforcement with the real limiter
# ---------------------------------------------------------------------------

class TestRateLimitsAtRoutes:
    @pytest.mark.asyncio
    async def test_chat_is_limited_across_requests(
        self, override_auth, mock_storage, mock_chat_with_coach
    ):
        async with _http_client() as ac:
            responses = [
                await ac.post("/api/chat/message", json=_chat_payload())
                for _ in range(CHAT_MAX_REQUESTS + 1)
            ]

        assert [r.status_code for r in responses] == [200] * CHAT_MAX_REQUESTS + [429]
        assert "slow down" in responses[-1].json()["detail"].lower()
        assert mock_chat_with_coach.call_count == CHAT_MAX_REQUESTS
        assert mock_chat_with_coach.call_args.kwargs["user_id"] == TEST_USER_ID

    @pytest.mark.asyncio
    async def test_generate_over_weekly_limit_returns_429(
        self, override_auth, mock_storage, mock_gemini
    ):
        # The middleware stores weekly counters in the "rate_limits" table
        # keyed by (user_id, week_start).
        _seed_weekly_count(TEST_USER_ID, _current_week_str(), 7)

        payload = {
            "preset": None,
            "structure": None,
            "intensity": 5,
            "customInstructions": "Give me a workout",
            "equipment": ["Row"],
            "duration": 60,
            "baseWorkout": None,
            "numberOfAthletes": 1,
        }

        with _enable_weekly_limits():
            async with _http_client() as ac:
                response = await ac.post("/api/workouts/generate", json=payload)

        assert response.status_code == 429
        assert response.json()["detail"]["error_code"] == "rate_limit_exceeded"
        mock_gemini.assert_not_called()

    @pytest.mark.asyncio
    async def test_free_regen_capped_per_week_falls_back_to_weekly_quota(
        self, override_auth, mock_storage, mock_gemini, mock_analytics_service,
        saas_rate_limits,
    ):
        """A second 'free' first-regeneration in the same week must cost a slot."""
        bucket = int(datetime.now(timezone.utc).timestamp() // FREE_REGEN_WINDOW_SECONDS)
        _seed_window_count("regen_free", TEST_USER_ID, bucket, 1)
        weekly_check = AsyncMock(return_value=False)

        with patch("api.routes.workouts.check_rate_limit", weekly_check):
            async with _http_client() as ac:
                response = await ac.post(
                    "/api/workouts/regenerate", json={"sessionId": "new-session"}
                )

        assert response.status_code == 429
        weekly_check.assert_awaited_once()
        mock_gemini.assert_not_called()

    @pytest.mark.asyncio
    async def test_generate_rate_limiter_failure_returns_503_not_429(
        self, client, mock_gemini
    ):
        with patch(
            "api.routes.workouts.check_rate_limit",
            new=AsyncMock(side_effect=RateLimitUnavailable("backend down")),
        ):
            response = await client.post("/api/workouts/generate", json={
                "preset": None,
                "structure": None,
                "intensity": 5,
                "customInstructions": "Give me a workout",
                "equipment": ["Row"],
                "duration": 60,
                "baseWorkout": None,
                "numberOfAthletes": 1,
            })

        assert response.status_code == 503
        assert response.json()["detail"]["error_code"] == "service_unavailable"
        mock_gemini.assert_not_called()

    @pytest.mark.asyncio
    async def test_chat_rate_limiter_failure_returns_503_not_429(
        self, client, mock_chat_with_coach
    ):
        with patch(
            "api.routes.chat.chat_limiter.is_allowed",
            new=AsyncMock(side_effect=RateLimitUnavailable("backend down")),
        ):
            response = await client.post("/api/chat/message", json=_chat_payload())

        assert response.status_code == 503
        assert response.json()["detail"]["error_code"] == "service_unavailable"
        mock_chat_with_coach.assert_not_called()

    @pytest.mark.asyncio
    async def test_beta_code_over_limit_returns_429(self, override_auth, mock_storage):
        from api.routes import users as users_route

        real_limiter = users_route.beta_code_limiter
        limited = DatabaseRateLimiter("beta_code", 2, 900)
        users_route.beta_code_limiter = limited
        try:
            async with _http_client() as ac:
                responses = [
                    await ac.post(
                        "/api/users/validate-beta-code", json={"code": "TESTBETA"}
                    )
                    for _ in range(3)
                ]
        finally:
            users_route.beta_code_limiter = real_limiter

        assert [r.status_code for r in responses] == [200, 200, 429]


# ---------------------------------------------------------------------------
# Input caps
# ---------------------------------------------------------------------------

class TestInputCaps:
    def test_long_context_keeps_modification_instruction(self):
        """A realistic workout markdown must not truncate the instruction away."""
        from services.gemini_service import (
            MAX_PROMPT_INPUT_CHARS,
            _build_generation_kwargs_from_context,
        )

        context = {
            "title": "Long workout",
            "markdownContent": "## Main\n" + ("wall ball 20 reps; run 400m\n" * 100),
            "timerConfig": {"type": "FOR_TIME", "durationMinutes": 45},
            "coachNotes": "Keep moving.",
        }

        kwargs = _build_generation_kwargs_from_context(context, "make it easier", None)

        assert kwargs["user_input"].startswith("Modification: make it easier.")
        assert "Modification: make it easier" in kwargs["user_input"]
        assert len(kwargs["user_input"]) <= MAX_PROMPT_INPUT_CHARS

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "payload",
        [
            {"message": "x" * 1001},
            {"history": [{"role": "user", "text": "x"}] * 21},
            {"context": {"blob": "x" * 10001}},
        ],
    )
    async def test_oversized_chat_payload_rejected(
        self, client, mock_chat_rate_limiter, payload
    ):
        body = _chat_payload()
        body.update(payload)
        response = await client.post("/api/chat/message", json=body)
        assert response.status_code == 422

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "field,value",
        [
            ("customInstructions", "x" * 1001),
            ("baseWorkout", "x" * 4001),
            ("equipment", ["x"] * 51),
        ],
    )
    async def test_oversized_workout_payload_rejected(self, client, mock_gemini, field, value):
        body = {
            "preset": None,
            "structure": None,
            "intensity": 5,
            "customInstructions": None,
            "equipment": ["Row"],
            "duration": 60,
            "baseWorkout": None,
            "numberOfAthletes": 1,
        }
        body[field] = value
        response = await client.post("/api/workouts/generate", json=body)
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_too_many_previous_workouts_rejected(self, client, mock_gemini):
        response = await client.post(
            "/api/workouts/regenerate",
            json={"sessionId": "abc", "previousWorkouts": ["a", "b", "c"]},
        )
        assert response.status_code == 422


# ---------------------------------------------------------------------------
# Chat-triggered generation cap (tool path bypasses the weekly quota)
# ---------------------------------------------------------------------------

class TestChatGenerationCap:
    @pytest.mark.asyncio
    async def test_chat_tool_call_denied_when_weekly_quota_exhausted(
        self, saas_rate_limits,
    ):
        fn_call = MagicMock()
        fn_call.name = "update_workout"
        fn_call.args = {"modification_instruction": "make it shorter"}
        part = MagicMock()
        part.function_call = fn_call
        chunk = MagicMock()
        chunk.parts = [part]
        chunk.text = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]
        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service, "generate_custom_workout", new_callable=AsyncMock) as generate, \
             patch.object(
                 gemini_service,
                 "check_rate_limit",
                 new_callable=AsyncMock,
                 return_value=False,
             ) as weekly_check:
            events = []
            async for event in gemini_service.chat_with_coach(
                message="make it shorter",
                history=[],
                context={"title": "WOD"},
                user_id=TEST_USER_ID,
            ):
                events.append(event)

        generate.assert_not_called()
        weekly_check.assert_awaited_once_with(TEST_USER_ID, "free")
        assert "workout_update" not in [event["type"] for event in events]
        assert any("unchanged" in event.get("content", "").lower() for event in events)


# ---------------------------------------------------------------------------
# Output caps
# ---------------------------------------------------------------------------

class TestOutputCaps:
    @pytest.mark.asyncio
    async def test_generation_sets_max_output_tokens(self):
        mock_client = _generation_client()
        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            await gemini_service.generate_custom_workout(user_input="Short session")

        config = mock_client.models.generate_content.call_args.kwargs["config"]
        assert config.max_output_tokens == gemini_service.GENERATION_MAX_OUTPUT_TOKENS

    @pytest.mark.asyncio
    async def test_chat_sets_max_output_tokens(self):
        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = []
        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            async for _event in gemini_service.chat_with_coach(
                message="How should I pace this?", history=[], context={"title": "WOD"}
            ):
                pass

        config = mock_client.chats.create.call_args.kwargs["config"]
        assert config.max_output_tokens == gemini_service.CHAT_MAX_OUTPUT_TOKENS

    @pytest.mark.asyncio
    async def test_oversized_service_inputs_are_truncated(self):
        mock_client = _generation_client()
        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            await gemini_service.generate_custom_workout(
                user_input="a" * 5000,
                base_workout="b" * 9000,
                previous_workouts=["c" * 9000] * 6,
            )

        prompt = mock_client.models.generate_content.call_args.kwargs["contents"]
        assert "a" * 5000 not in prompt
        assert "b" * 9000 not in prompt
        assert "b" * gemini_service.MAX_PROMPT_BASE_WORKOUT_CHARS in prompt

        mock_client = _generation_client()
        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            await gemini_service.generate_custom_workout(
                user_input="Short session",
                previous_workouts=["c" * 9000] * 6,
            )

        prompt = mock_client.models.generate_content.call_args.kwargs["contents"]
        assert prompt.count("--- Workout ") == 2
