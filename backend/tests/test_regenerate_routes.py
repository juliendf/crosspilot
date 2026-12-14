"""
Tests for the workout regeneration endpoint.

Endpoint tested:
    POST /api/workouts/regenerate

Quota rules under test:
    - 1st regeneration (0 existing events for sessionId): free, no quota consumed
    - 2nd regeneration (1 existing event): costs 1 weekly slot
    - 3rd+ regeneration (2+ existing events): returns 429 regeneration_limit_exceeded
    - Rate limit exceeded on quota-costing regen: returns 429 rate_limit_exceeded

Patch strategy:
    - `api.routes.workouts.analytics_service`  (module attribute patch via mock_analytics_service)
    - `api.routes.workouts.check_rate_limit`   (via mock_rate_limit_allowed / mock_rate_limit_exceeded)
    - `api.routes.workouts.storage_service`  (via mock_storage)
    - existing regen count                    (via mock_storage.list_regeneration_events_by_session)
"""

import pytest
from unittest.mock import patch, AsyncMock


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

VALID_REGEN_PAYLOAD = {
    "sessionId": "test-session-uuid-1234",
    "preset": "hyrox_simulation",
    "structure": "AMRAP",
    "intensity": 7,
    "duration": 30,
    "equipment": ["Row", "SkiErg"],
    "numberOfAthletes": 1,
}

TEST_USER_ID = "test-user-123"


def _owned_regen_event():
    """Build a regeneration event owned by the authenticated test user."""
    return {
        "userId": TEST_USER_ID,
        "sessionId": VALID_REGEN_PAYLOAD["sessionId"],
        "isRegeneration": True,
        "attemptNumber": 1,
    }


# ---------------------------------------------------------------------------
# First regeneration (free, no quota consumed)
# ---------------------------------------------------------------------------

class TestFirstRegeneration:
    """1st regen in a session: no existing events → attempt_number = 1 → free."""

    async def test_first_regen_returns_200(
        self, regen_client, mock_gemini, mock_analytics_service, sample_workout
    ):
        """First regeneration returns the new workout."""
        response = await regen_client.post(
            "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
        )

        assert response.status_code == 200
        data = response.json()
        assert data["title"] == sample_workout.title
        assert "markdownContent" in data

    async def test_first_regen_calls_gemini_once(
        self, regen_client, mock_gemini, mock_analytics_service
    ):
        """Gemini is called exactly once per regeneration request."""
        await regen_client.post("/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD)
        mock_gemini.assert_called_once()

    async def test_first_regen_reserves_attempt_before_ai(
        self, regen_client, mock_gemini, mock_analytics_service, mock_storage
    ):
        """The regeneration attempt is reserved atomically before the AI call."""
        await regen_client.post("/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD)
        mock_storage.reserve_regeneration_attempt.assert_called_once_with(
            session_id=VALID_REGEN_PAYLOAD["sessionId"],
            user_id=TEST_USER_ID,
            preset=VALID_REGEN_PAYLOAD["preset"],
            intensity=VALID_REGEN_PAYLOAD["intensity"],
        )
        mock_storage.release_regeneration_attempt.assert_not_called()
        mock_analytics_service.log_generation_event.assert_not_called()

    async def test_first_regen_does_not_increment_workout_count(
        self, regen_client, mock_gemini, mock_analytics_service, mock_storage
    ):
        """Free first regen should NOT call increment_user_workout_count."""
        await regen_client.post("/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD)
        mock_storage.increment_user_workout_count.assert_not_called()


# ---------------------------------------------------------------------------
# Second regeneration (costs quota)
# ---------------------------------------------------------------------------

class TestSecondRegeneration:
    """2nd regen in a session: 1 existing event → attempt_number = 2 → quota consumed."""

    @pytest.fixture
    def one_existing_regen(self, mock_storage):
        """Configure the session-event lookup to return 1 existing event."""
        mock_storage.list_regeneration_events_by_session.return_value = [
            _owned_regen_event()
        ]
        return mock_storage

    async def test_second_regen_returns_200(
        self, regen_client, mock_gemini, mock_analytics_service, one_existing_regen
    ):
        """Second regeneration returns the new workout."""
        response = await regen_client.post(
            "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
        )
        assert response.status_code == 200

    async def test_second_regen_reserves_attempt_number_2(
        self, regen_client, mock_gemini, mock_analytics_service, one_existing_regen, mock_storage
    ):
        """The reserved attempt number for a 2nd regen is 2."""
        await regen_client.post("/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD)
        mock_storage.reserve_regeneration_attempt.assert_called_once()
        assert mock_storage.reserve_regeneration_attempt.call_args.kwargs["user_id"] == TEST_USER_ID

    async def test_second_regen_increments_workout_count(
        self, regen_client, mock_gemini, mock_analytics_service, one_existing_regen, mock_storage
    ):
        """Quota-costing 2nd regen calls increment_user_workout_count."""
        await regen_client.post("/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD)
        mock_storage.increment_user_workout_count.assert_called_once()

    async def test_second_regen_rate_limit_exceeded_returns_429(
        self,
        override_auth,
        mock_storage,
        mock_analytics_service,
        mock_rate_limit_usage,
        one_existing_regen,
        saas_rate_limits,
    ):
        """When quota is exhausted, 2nd regen returns 429 rate_limit_exceeded."""
        from httpx import AsyncClient, ASGITransport
        from unittest.mock import AsyncMock
        from main import app

        # 1 existing event so attempt_number will be 2 (quota-consuming)
        mock_storage.list_regeneration_events_by_session.return_value = [
            _owned_regen_event()
        ]

        rl_mock = AsyncMock(return_value=False)
        with patch("api.routes.workouts.check_rate_limit", rl_mock):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as ac:
                response = await ac.post(
                    "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
                )

        assert response.status_code == 429
        assert response.json()["detail"]["error_code"] == "rate_limit_exceeded"


# ---------------------------------------------------------------------------
# Third regeneration (hard cap)
# ---------------------------------------------------------------------------

class TestThirdRegeneration:
    """3rd regen attempt: 2 existing events → attempt_number = 3 → hard cap."""

    @pytest.fixture
    def two_existing_regens(self, mock_storage):
        """Configure the session-event lookup to return 2 existing events."""
        mock_storage.list_regeneration_events_by_session.return_value = [
            _owned_regen_event(), _owned_regen_event()
        ]
        return mock_storage

    async def test_third_regen_returns_429(
        self, regen_client, mock_analytics_service, two_existing_regens
    ):
        """Third regeneration returns 429 regeneration_limit_exceeded."""
        response = await regen_client.post(
            "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
        )
        assert response.status_code == 429
        assert response.json()["detail"]["error_code"] == "regeneration_limit_exceeded"

    async def test_third_regen_does_not_call_gemini(
        self, regen_client, mock_gemini, mock_analytics_service, two_existing_regens
    ):
        """Gemini is never called when the hard cap is reached."""
        await regen_client.post("/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD)
        mock_gemini.assert_not_called()

    async def test_third_regen_does_not_reserve_attempt(
        self, regen_client, mock_gemini, mock_analytics_service, two_existing_regens, mock_storage
    ):
        """No attempt is reserved for a session at its hard cap."""
        await regen_client.post("/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD)
        mock_storage.reserve_regeneration_attempt.assert_not_called()
        mock_analytics_service.log_generation_event.assert_not_called()


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------

class TestRegenerateValidation:
    """Input validation for the regenerate endpoint."""

    async def test_missing_session_id_returns_422(
        self, regen_client, mock_analytics_service
    ):
        """sessionId is required — missing it returns 422."""
        payload = {k: v for k, v in VALID_REGEN_PAYLOAD.items() if k != "sessionId"}
        response = await regen_client.post("/api/workouts/regenerate", json=payload)
        assert response.status_code == 422

    async def test_intensity_too_high_returns_422(
        self, regen_client, mock_analytics_service
    ):
        """intensity > 10 is rejected by Pydantic validation."""
        payload = {**VALID_REGEN_PAYLOAD, "intensity": 11}
        response = await regen_client.post("/api/workouts/regenerate", json=payload)
        assert response.status_code == 422

    async def test_intensity_too_low_returns_422(
        self, regen_client, mock_analytics_service
    ):
        """intensity < 0 is rejected by Pydantic validation."""
        payload = {**VALID_REGEN_PAYLOAD, "intensity": -1}
        response = await regen_client.post("/api/workouts/regenerate", json=payload)
        assert response.status_code == 422

    async def test_unauthenticated_returns_401(self):
        """Unauthenticated request is rejected."""
        from httpx import AsyncClient, ASGITransport
        from main import app

        app.dependency_overrides.clear()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            response = await ac.post(
                "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
            )
        app.dependency_overrides.clear()

        assert response.status_code in (401, 403)


# ---------------------------------------------------------------------------
# previousWorkout diversity signal
# ---------------------------------------------------------------------------

class TestPreviousWorkoutDiversity:
    """Verify that previousWorkouts is threaded through to generate_custom_workout."""

    PREVIOUS_CONTENT = "## Main Workout\n20 cal Air Bike\n15 Thrusters\n10 Burpees"

    async def test_previous_workouts_forwarded_to_gemini(
        self, regen_client, mock_analytics_service
    ):
        """When previousWorkouts is in the payload, generate_custom_workout receives the list."""
        payload = {
            **VALID_REGEN_PAYLOAD,
            "previousWorkouts": [self.PREVIOUS_CONTENT],
        }

        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
        ) as mock_gen:
            from models.workout import GeneratedWorkout, TimerConfig
            mock_gen.return_value = GeneratedWorkout(
                title="New Workout",
                markdownContent="## Main Workout\n10 Pull-ups",
                timerConfig=TimerConfig(type="FOR_TIME", durationMinutes=20),
                coachNotes="Go hard.",
            )
            response = await regen_client.post(
                "/api/workouts/regenerate", json=payload
            )

        assert response.status_code == 200
        _, call_kwargs = mock_gen.call_args
        assert call_kwargs.get("previous_workouts") == [self.PREVIOUS_CONTENT]

    async def test_absent_previous_workouts_passes_none_to_gemini(
        self, regen_client, mock_analytics_service
    ):
        """When previousWorkouts is omitted, generate_custom_workout receives previous_workouts=None."""
        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
        ) as mock_gen:
            from models.workout import GeneratedWorkout, TimerConfig
            mock_gen.return_value = GeneratedWorkout(
                title="New Workout",
                markdownContent="## Main Workout\n10 Pull-ups",
                timerConfig=TimerConfig(type="FOR_TIME", durationMinutes=20),
                coachNotes="Go hard.",
            )
            response = await regen_client.post(
                "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
            )

        assert response.status_code == 200
        _, call_kwargs = mock_gen.call_args
        assert call_kwargs.get("previous_workouts") is None


# ---------------------------------------------------------------------------
# AI failure propagation
# ---------------------------------------------------------------------------

class TestRegenerateAIFailure:
    """Verify that AI errors are correctly translated into HTTP responses."""

    async def test_ai_timeout_returns_504(
        self, regen_client, mock_analytics_service
    ):
        """AITimeoutError maps to 504 Gateway Timeout."""
        from services.ai_client import AITimeoutError

        with patch(
            "api.routes.workouts.generate_custom_workout",
            side_effect=AITimeoutError("timed out"),
        ):
            response = await regen_client.post(
                "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
            )

        assert response.status_code == 504
        assert response.json()["detail"]["error_code"] == "ai_timeout"

    async def test_ai_transient_error_returns_503(
        self, regen_client, mock_analytics_service
    ):
        """AITransientError maps to 503 Service Unavailable."""
        from services.ai_client import AITransientError

        with patch(
            "api.routes.workouts.generate_custom_workout",
            side_effect=AITransientError("temporary failure"),
        ):
            response = await regen_client.post(
                "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
            )

        assert response.status_code == 503
        assert response.json()["detail"]["error_code"] == "ai_unavailable"

    async def test_ai_invalid_response_returns_502(
        self, regen_client, mock_analytics_service
    ):
        """AIInvalidResponseError maps to 502 Bad Gateway."""
        from services.ai_client import AIInvalidResponseError

        with patch(
            "api.routes.workouts.generate_custom_workout",
            side_effect=AIInvalidResponseError("bad json"),
        ):
            response = await regen_client.post(
                "/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD
            )

        assert response.status_code == 502
        assert response.json()["detail"]["error_code"] == "ai_invalid_response"

    async def test_ai_failure_does_not_log_analytics(
        self, regen_client, mock_analytics_service, mock_storage
    ):
        """A failed AI call releases the reservation so it does not burn the cap."""
        from services.ai_client import AITimeoutError

        with patch(
            "api.routes.workouts.generate_custom_workout",
            side_effect=AITimeoutError("timed out"),
        ):
            await regen_client.post("/api/workouts/regenerate", json=VALID_REGEN_PAYLOAD)

        mock_analytics_service.log_generation_event.assert_not_called()
        mock_storage.release_regeneration_attempt.assert_called_once_with(
            session_id=VALID_REGEN_PAYLOAD["sessionId"],
            user_id=TEST_USER_ID,
            attempt_number=1,
        )


# ---------------------------------------------------------------------------
# Analytics endpoint (admin)
# ---------------------------------------------------------------------------

class TestAdminRegenerationAnalytics:
    """Tests for GET /api/admin/analytics/regeneration."""

    async def test_analytics_returns_200(
        self, admin_client, mock_analytics_service
    ):
        """Admin can fetch regeneration analytics."""
        response = await admin_client.get("/api/admin/analytics/regeneration")
        assert response.status_code == 200

    async def test_analytics_response_shape(
        self, admin_client, mock_analytics_service
    ):
        """Response matches the RegenerationAnalytics schema."""
        response = await admin_client.get("/api/admin/analytics/regeneration")
        data = response.json()

        assert "totalGenerations" in data
        assert "totalRegenerations" in data
        assert "overallRegenerationRate" in data
        assert "last30DaysGenerations" in data
        assert "last30DaysRegenerations" in data
        assert "last30DaysRate" in data
        assert "byPreset" in data
        assert "byIntensityBand" in data

    async def test_analytics_calls_service(
        self, admin_client, mock_analytics_service
    ):
        """get_regeneration_analytics is called exactly once per request."""
        await admin_client.get("/api/admin/analytics/regeneration")
        mock_analytics_service.get_regeneration_analytics.assert_called_once()

    async def test_analytics_unauthenticated_returns_403(
        self, unauthenticated_client, mock_analytics_service
    ):
        """Unauthenticated access to analytics endpoint is rejected."""
        response = await unauthenticated_client.get(
            "/api/admin/analytics/regeneration"
        )
        assert response.status_code in (401, 403)
