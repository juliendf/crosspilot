"""Tests for adaptive plan-session generation and completion feedback.

Covers ``POST /api/training-plan/{plan_id}/sessions/{session_id}/generate``
(caching, quota, forceRegenerate, adaptive context) and
``PATCH /api/training-plan/{plan_id}/sessions/{session_id}`` (status,
perceived difficulty, notes, completedAt, counters).

Patch targets follow the project convention: the route module does
``from services import storage_service`` and
``from services.session_generation_service import generate_session_workout``,
so both are patched through ``api.routes.training_plans.*``.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from main import app  # noqa: E402  (conftest patches Firebase before this import)
from models.training_plan import SessionUpdateRequest
from models.workout import GeneratedWorkout, TimerConfig
from services.session_generation_service import (
    build_adaptive_session_prompt,
    generate_session_workout,
    intensity_to_level,
    select_recent_feedback_sessions,
)

TEST_USER_ID = "test-user-123"
OTHER_USER_ID = "other-user-999"
PLAN_ID = "plan-abc"
SESSION_ID = "w1_d2"

PROFILE = {
    "id": TEST_USER_ID,
    "name": "Test Athlete",
    "fitness_level": "Intermediate",
    "tier": "free",
    "role": "user",
}

SAMPLE_WORKOUT = GeneratedWorkout(
    title="Threshold Engine",
    markdownContent=(
        "## Warm-Up\n- 10 min easy row\n\n"
        "## Main Workout\n- 3 x 8 min threshold run\n\n"
        "## Cool-Down\n- 5 min walk"
    ),
    timerConfig=TimerConfig(type="FOR_TIME", durationMinutes=45),
    coachNotes="Hold threshold pace; adjust with the notes you gave me.",
)


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

def _plan_dict(*, user_id: str = TEST_USER_ID) -> dict:
    """Return a stored plan document payload."""
    return {
        "planId": PLAN_ID,
        "userId": user_id,
        "goal": "Sub-90 Hyrox",
        "targetDate": None,
        "weeksTotal": 2,
        "trainingDaysPerWeek": 3,
        "status": "active",
        "createdAt": "2026-01-01T00:00:00+00:00",
        "completedSessionsCount": 1,
        "totalSessionsCount": 6,
        "weeks": [
            {
                "weekNumber": 1,
                "phase": "Base",
                "theme": "Aerobic base",
                "sessions": [
                    {
                        "sessionId": "w1_d1",
                        "week": 1,
                        "day": 1,
                        "sessionLabel": "Week 1 - Day 1: Long Run",
                        "focus": "Long Run",
                        "targetDurationMinutes": 70,
                        "intensity": "Moderate",
                        "briefDescription": "Easy long run.",
                        "status": "completed",
                        "perceivedDifficulty": "too_hard",
                        "notes": "Legs heavy at the end",
                        "completedAt": "2026-01-02T08:00:00+00:00",
                        "hasWorkout": True,
                    },
                    {
                        "sessionId": SESSION_ID,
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
                    },
                    {
                        "sessionId": "w1_d3",
                        "week": 1,
                        "day": 3,
                        "sessionLabel": "Week 1 - Day 3: Mobility",
                        "focus": "Mobility",
                        "targetDurationMinutes": 30,
                        "intensity": "Recovery",
                        "briefDescription": "Full-body mobility flow.",
                        "status": "skipped",
                        "perceivedDifficulty": None,
                        "notes": "Travel day",
                        "completedAt": None,
                        "hasWorkout": False,
                    },
                ],
            },
            {
                "weekNumber": 2,
                "phase": "Build",
                "theme": "Build week",
                "sessions": [
                    {
                        "sessionId": "w2_d1",
                        "week": 2,
                        "day": 1,
                        "sessionLabel": "Week 2 - Day 1: Strength",
                        "focus": "Strength",
                        "targetDurationMinutes": 60,
                        "intensity": "Hard",
                        "briefDescription": "Squat and hinge strength.",
                        "status": "pending",
                        "perceivedDifficulty": None,
                        "notes": None,
                        "completedAt": None,
                        "hasWorkout": False,
                    }
                ],
            },
        ],
    }


def _session_doc(**overrides) -> dict:
    """Return a mirrored session document (w1_d2 by default)."""
    doc = {
        "sessionId": SESSION_ID,
        "planId": PLAN_ID,
        "userId": TEST_USER_ID,
        "week": 1,
        "day": 2,
        "weekNumber": 1,
        "phase": "Base",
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
    doc.update(overrides)
    return doc


def _workout_dict() -> dict:
    return SAMPLE_WORKOUT.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_session_storage():
    """Patch ``storage_service`` at both route import sites.

    Plan/profile/quota helpers live in ``api.routes.training_plans``; session
    reads and writes live in ``api.routes.training_plan_sessions``.
    """
    fake = MagicMock(name="fake_session_storage")
    fake.get_user_profile = MagicMock(return_value=dict(PROFILE))
    fake.update_user_profile = MagicMock(return_value=dict(PROFILE))
    fake.get_training_plan = MagicMock(return_value=_plan_dict())
    fake.get_training_plan_session = MagicMock(return_value=_session_doc())
    fake.list_training_plan_sessions = MagicMock(
        return_value=_plan_dict()["weeks"][0]["sessions"]
        + _plan_dict()["weeks"][1]["sessions"]
    )
    fake.update_training_plan_session = MagicMock(
        side_effect=lambda _plan, _session, updates: {
            **_session_doc(),
            **updates,
            "completedSessionsCount": 1,
            "totalSessionsCount": 6,
        }
    )

    with patch("api.routes.training_plans.storage_service", fake), patch(
        "api.routes.training_plan_sessions.storage_service", fake
    ):
        yield fake


@pytest.fixture
def mock_session_quota():
    """Allow the weekly quota check to pass."""
    with patch(
        "api.routes.training_plans.check_rate_limit",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock_quota:
        yield mock_quota


@pytest.fixture
def mock_generate_session_workout():
    """Mock adaptive generation at the session route import site."""
    with patch(
        "api.routes.training_plan_sessions.generate_session_workout",
        new_callable=AsyncMock,
        return_value=SAMPLE_WORKOUT,
    ) as mock_gen:
        yield mock_gen


@pytest.fixture
async def session_client(
    override_auth,
    mock_session_storage,
    mock_session_quota,
    mock_generate_session_workout,
):
    """Authenticated HTTP client with plan-session dependencies mocked."""
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ---------------------------------------------------------------------------
# services.session_generation_service - adaptive prompt
# ---------------------------------------------------------------------------

class TestAdaptivePrompt:
    def test_prompt_includes_goal_brief_and_phase(self):
        plan = _plan_dict()
        prompt = build_adaptive_session_prompt(
            plan=plan,
            session=_session_doc(),
            recent_sessions=[],
        )
        assert "Sub-90 Hyrox" in prompt
        assert "Threshold Run" in prompt
        assert "3x8min at threshold." in prompt
        assert "Base" in prompt
        assert "Aerobic base" in prompt
        assert "45 minutes" in prompt

    def test_prompt_includes_recent_feedback_difficulty_and_notes(self):
        prompt = build_adaptive_session_prompt(
            plan=_plan_dict(),
            session=_session_doc(),
            recent_sessions=_plan_dict()["weeks"][0]["sessions"],
        )
        assert "status=completed" in prompt
        assert "difficulty=too_hard" in prompt
        assert "notes=Legs heavy at the end" in prompt
        assert "status=skipped" in prompt
        assert "notes=Travel day" in prompt

    def test_prompt_caps_feedback_note_length(self):
        long_note = "n" * 400
        prompt = build_adaptive_session_prompt(
            plan=_plan_dict(),
            session=_session_doc(),
            recent_sessions=[
                {
                    "week": 1,
                    "day": 1,
                    "focus": "Long Run",
                    "status": "completed",
                    "perceivedDifficulty": "just_right",
                    "notes": long_note,
                }
            ],
        )
        assert "n" * 120 in prompt
        assert "n" * 121 not in prompt

    def test_prompt_without_feedback_says_so(self):
        prompt = build_adaptive_session_prompt(
            plan=_plan_dict(),
            session=_session_doc(),
            recent_sessions=[],
        )
        assert "None yet" in prompt

    def test_prompt_stays_within_pipeline_input_cap(self):
        from services.gemini_service import MAX_PROMPT_INPUT_CHARS

        plan = _plan_dict()
        plan["goal"] = "g" * 500  # longer than the model cap; must be truncated
        prompt = build_adaptive_session_prompt(
            plan=plan,
            session=_session_doc(week=2, day=1, weekNumber=2),
            recent_sessions=_plan_dict()["weeks"][0]["sessions"],
        )
        assert len(prompt) <= MAX_PROMPT_INPUT_CHARS

    def test_select_recent_feedback_keeps_only_completed_or_skipped(self):
        sessions = [
            {"week": 1, "day": 1, "status": "generated"},
            {"week": 1, "day": 2, "status": "completed"},
            {"week": 1, "day": 3, "status": "skipped"},
            {"week": 2, "day": 1, "status": "pending"},
        ]
        selected = select_recent_feedback_sessions(sessions)
        assert [(s["week"], s["day"]) for s in selected] == [(1, 2), (1, 3)]

    def test_select_recent_feedback_limits_to_last_five(self):
        sessions = [
            {"week": 1, "day": day, "status": "completed"} for day in range(1, 8)
        ]
        selected = select_recent_feedback_sessions(sessions)
        assert len(selected) == 5
        assert selected[0]["day"] == 3 and selected[-1]["day"] == 7

    @pytest.mark.parametrize(
        ("intensity", "level"),
        [
            ("Max", 9),
            ("Hard", 7),
            ("Moderate", 5),
            ("Easy", 3),
            ("Recovery", 2),
            ("unknown", 5),
            (None, 5),
        ],
    )
    def test_intensity_to_level(self, intensity, level):
        assert intensity_to_level(intensity) == level

    async def test_generate_session_workout_uses_existing_pipeline(self):
        with patch(
            "services.session_generation_service.generate_custom_workout",
            new_callable=AsyncMock,
            return_value=SAMPLE_WORKOUT,
        ) as mock_gen:
            workout = await generate_session_workout(
                plan=_plan_dict(),
                session=_session_doc(),
                recent_sessions=_plan_dict()["weeks"][0]["sessions"],
                user_profile=PROFILE,
            )

        assert workout is SAMPLE_WORKOUT
        kwargs = mock_gen.call_args.kwargs
        # Planned intensity "Hard" maps to 7/10, duration comes from the brief.
        assert kwargs["intensity"] == 7
        assert kwargs["duration"] == 45
        assert kwargs["user_profile"] == PROFILE
        assert "Sub-90 Hyrox" in kwargs["user_input"]
        assert "difficulty=too_hard" in kwargs["user_input"]
        assert "notes=Travel day" in kwargs["user_input"]

    async def test_generate_session_workout_falls_back_on_bad_duration(self):
        with patch(
            "services.session_generation_service.generate_custom_workout",
            new_callable=AsyncMock,
            return_value=SAMPLE_WORKOUT,
        ) as mock_gen:
            await generate_session_workout(
                plan=_plan_dict(),
                session=_session_doc(targetDurationMinutes=None),
                recent_sessions=[],
                user_profile=None,
            )
        assert mock_gen.call_args.kwargs["duration"] == 60


# ---------------------------------------------------------------------------
# POST .../sessions/{id}/generate
# ---------------------------------------------------------------------------

class TestGeneratePlanSessionRoute:
    async def test_cache_miss_generates_and_caches(
        self, session_client, mock_session_storage, mock_session_quota,
        mock_generate_session_workout,
    ):
        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["cached"] is False
        assert body["sessionId"] == SESSION_ID
        assert body["planId"] == PLAN_ID
        assert body["workout"]["title"] == "Threshold Engine"
        assert body["hasWorkout"] is True
        assert body["status"] == "generated"

        mock_generate_session_workout.assert_awaited_once()
        # One quota unit consumed on cache miss.
        mock_session_quota.assert_awaited_once()
        # Workout persisted on the session doc, brief mirrored with status.
        updates = mock_session_storage.update_training_plan_session.call_args[0][2]
        assert updates["hasWorkout"] is True
        assert updates["status"] == "generated"
        assert updates["workout"]["title"] == "Threshold Engine"

    async def test_cache_hit_returns_workout_without_gemini_or_quota(
        self, session_client, mock_session_storage, mock_session_quota,
        mock_generate_session_workout,
    ):
        mock_session_storage.get_training_plan_session.return_value = _session_doc(
            status="generated",
            hasWorkout=True,
            workout=_workout_dict(),
        )

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["cached"] is True
        assert body["workout"]["title"] == "Threshold Engine"
        assert body["hasWorkout"] is True
        assert body["status"] == "generated"

        mock_generate_session_workout.assert_not_awaited()
        mock_session_quota.assert_not_awaited()
        mock_session_storage.update_training_plan_session.assert_not_called()

    async def test_force_regenerate_bypasses_cache(
        self, session_client, mock_session_storage, mock_session_quota,
        mock_generate_session_workout,
    ):
        mock_session_storage.get_training_plan_session.return_value = _session_doc(
            status="generated",
            hasWorkout=True,
            workout=_workout_dict(),
        )

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={"forceRegenerate": True},
        )

        assert resp.status_code == 200
        assert resp.json()["cached"] is False
        mock_session_quota.assert_awaited_once()
        mock_generate_session_workout.assert_awaited_once()

    async def test_generation_passes_adaptive_context(
        self, session_client, mock_generate_session_workout, mock_session_storage
    ):
        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )
        assert resp.status_code == 200

        kwargs = mock_generate_session_workout.call_args.kwargs
        recent = list(kwargs["recent_sessions"])
        completed = [s for s in recent if s.get("status") == "completed"]
        assert completed and completed[0]["notes"] == "Legs heavy at the end"
        assert completed[0]["perceivedDifficulty"] == "too_hard"
        skipped = [s for s in recent if s.get("status") == "skipped"]
        assert skipped and skipped[0]["notes"] == "Travel day"
        assert kwargs["plan"]["goal"] == "Sub-90 Hyrox"
        assert kwargs["user_profile"]["name"] == "Test Athlete"

    async def test_quota_exhausted_returns_429(
        self, session_client, mock_session_quota, mock_generate_session_workout,
    ):
        mock_session_quota.return_value = False

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 429
        assert resp.json()["detail"]["error_code"] == "rate_limit_exceeded"
        mock_generate_session_workout.assert_not_awaited()
        mock_session_quota.assert_awaited_once()

    async def test_missing_session_returns_404(
        self, session_client, mock_session_storage, mock_generate_session_workout,
    ):
        mock_session_storage.get_training_plan_session.return_value = None

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 404
        assert resp.json()["detail"]["error_code"] == "session_not_found"
        mock_generate_session_workout.assert_not_awaited()

    async def test_missing_plan_returns_404(
        self, session_client, mock_session_storage,
    ):
        mock_session_storage.get_training_plan.return_value = None

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 404
        assert resp.json()["detail"]["error_code"] == "plan_not_found"
        mock_session_storage.get_training_plan_session.assert_not_called()

    async def test_foreign_plan_returns_403(
        self, session_client, mock_session_storage, mock_generate_session_workout,
    ):
        mock_session_storage.get_training_plan.return_value = _plan_dict(
            user_id=OTHER_USER_ID
        )

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 403
        assert resp.json()["detail"]["error_code"] == "forbidden"
        mock_generate_session_workout.assert_not_awaited()

    async def test_ai_failure_maps_to_502_without_leaking_raw_error(
        self, session_client, mock_generate_session_workout,
    ):
        from services.ai_client import AINonTransientError

        mock_generate_session_workout.side_effect = AINonTransientError(
            "upstream SDK echo of the prompt"
        )

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 502
        detail = resp.json()["detail"]
        assert detail["error_code"] == "ai_error"
        assert detail["message"] == "AI provider error. Please try again."
        assert "upstream SDK echo" not in detail["message"]

    async def test_ai_timeout_maps_to_504(
        self, session_client, mock_generate_session_workout,
    ):
        from services.ai_client import AITimeoutError

        mock_generate_session_workout.side_effect = AITimeoutError("slow")

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )
        assert resp.status_code == 504
        assert resp.json()["detail"]["error_code"] == "ai_timeout"

    async def test_ai_transient_maps_to_503(
        self, session_client, mock_generate_session_workout,
    ):
        from services.ai_client import AITransientError

        mock_generate_session_workout.side_effect = AITransientError("boom")

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )
        assert resp.status_code == 503
        assert resp.json()["detail"]["error_code"] == "ai_unavailable"

    async def test_ai_invalid_response_maps_to_502(
        self, session_client, mock_generate_session_workout,
    ):
        from services.ai_client import AIInvalidResponseError

        mock_generate_session_workout.side_effect = AIInvalidResponseError("bad json")

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )
        assert resp.status_code == 502
        assert resp.json()["detail"]["error_code"] == "ai_invalid_response"

    async def test_generated_status_not_downgraded_from_skipped(
        self, session_client, mock_session_storage, mock_generate_session_workout,
    ):
        """A skipped session keeps its status; hasWorkout still flips."""
        mock_session_storage.get_training_plan_session.return_value = _session_doc(
            status="skipped"
        )

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 200
        updates = mock_session_storage.update_training_plan_session.call_args[0][2]
        assert "status" not in updates
        assert updates["hasWorkout"] is True

    async def test_requires_authentication(
        self, unauthenticated_client, mock_generate_session_workout,
    ):
        resp = await unauthenticated_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )
        assert resp.status_code == 403
        mock_generate_session_workout.assert_not_awaited()

    async def test_invalid_stored_workout_is_regenerated(
        self, session_client, mock_session_storage, mock_generate_session_workout,
    ):
        mock_session_storage.get_training_plan_session.return_value = _session_doc(
            status="generated",
            hasWorkout=True,
            workout={"title": "broken"},  # missing markdownContent/timerConfig
        )

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 200
        assert resp.json()["cached"] is False
        mock_generate_session_workout.assert_awaited_once()

    async def test_feedback_load_failure_does_not_block_generation(
        self, session_client, mock_session_storage, mock_generate_session_workout,
    ):
        mock_session_storage.list_training_plan_sessions.side_effect = RuntimeError("db")

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 200
        kwargs = mock_generate_session_workout.call_args.kwargs
        assert kwargs["recent_sessions"] == []

    async def test_session_read_failure_returns_500(
        self, session_client, mock_session_storage, mock_generate_session_workout,
    ):
        mock_session_storage.get_training_plan_session.side_effect = RuntimeError("db")

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 500
        assert resp.json()["detail"]["error_code"] == "internal_error"
        mock_generate_session_workout.assert_not_awaited()

    async def test_cache_write_failure_returns_500(
        self, session_client, mock_session_storage, mock_generate_session_workout,
    ):
        mock_session_storage.update_training_plan_session.side_effect = RuntimeError("db")

        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={},
        )

        assert resp.status_code == 500
        assert resp.json()["detail"]["error_code"] == "internal_error"


# ---------------------------------------------------------------------------
# PATCH .../sessions/{id}
# ---------------------------------------------------------------------------

class TestUpdatePlanSessionRoute:
    async def test_mark_completed_updates_completed_at_and_counts(
        self, session_client, mock_session_storage,
    ):
        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={
                "status": "completed",
                "perceivedDifficulty": "just_right",
                "notes": "Felt strong",
            },
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "completed"
        assert body["perceivedDifficulty"] == "just_right"
        assert body["notes"] == "Felt strong"
        assert body["completedSessionsCount"] == 1
        assert body["totalSessionsCount"] == 6
        # completedAt is a UTC ISO timestamp set on completion.
        parsed = datetime.fromisoformat(body["completedAt"])
        assert parsed.tzinfo is not None

        updates = mock_session_storage.update_training_plan_session.call_args[0][2]
        assert updates["status"] == "completed"
        assert updates["perceivedDifficulty"] == "just_right"
        assert updates["notes"] == "Felt strong"
        assert updates["completedAt"] == body["completedAt"]

    async def test_moving_back_to_pending_clears_completed_at(
        self, session_client, mock_session_storage,
    ):
        mock_session_storage.get_training_plan_session.return_value = _session_doc(
            status="completed",
            completedAt="2026-01-02T08:00:00+00:00",
        )
        mock_session_storage.update_training_plan_session.side_effect = None
        mock_session_storage.update_training_plan_session.return_value = {
            **_session_doc(),
            "status": "pending",
            "completedAt": None,
            "completedSessionsCount": 0,
            "totalSessionsCount": 6,
        }

        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"status": "pending"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "pending"
        assert body["completedAt"] is None
        updates = mock_session_storage.update_training_plan_session.call_args[0][2]
        assert updates["completedAt"] is None

    async def test_notes_only_update_keeps_existing_completed_at(
        self, session_client, mock_session_storage,
    ):
        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"notes": "Pacing felt good"},
        )

        assert resp.status_code == 200
        updates = mock_session_storage.update_training_plan_session.call_args[0][2]
        assert set(updates) == {"notes"}

    async def test_blank_notes_clears_existing_notes(
        self, session_client, mock_session_storage,
    ):
        mock_session_storage.get_training_plan_session.return_value = _session_doc(
            notes="Knee felt tight"
        )

        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"notes": ""},
        )

        assert resp.status_code == 200
        updates = mock_session_storage.update_training_plan_session.call_args[0][2]
        assert updates == {"notes": None}
        assert resp.json()["notes"] is None

    async def test_whitespace_notes_also_clears_existing_notes(
        self, session_client, mock_session_storage,
    ):
        mock_session_storage.get_training_plan_session.return_value = _session_doc(
            notes="Knee felt tight"
        )

        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"notes": "   "},
        )

        assert resp.status_code == 200
        updates = mock_session_storage.update_training_plan_session.call_args[0][2]
        assert updates == {"notes": None}

    async def test_missing_session_returns_404(self, session_client, mock_session_storage):
        mock_session_storage.update_training_plan_session.side_effect = None
        mock_session_storage.update_training_plan_session.return_value = None

        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"status": "completed"},
        )

        assert resp.status_code == 404
        assert resp.json()["detail"]["error_code"] == "session_not_found"

    async def test_missing_plan_returns_404(self, session_client, mock_session_storage):
        mock_session_storage.get_training_plan.return_value = None

        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"status": "completed"},
        )

        assert resp.status_code == 404
        mock_session_storage.update_training_plan_session.assert_not_called()

    async def test_foreign_plan_returns_403(
        self, session_client, mock_session_storage,
    ):
        mock_session_storage.get_training_plan.return_value = _plan_dict(
            user_id=OTHER_USER_ID
        )

        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"status": "completed"},
        )

        assert resp.status_code == 403
        mock_session_storage.update_training_plan_session.assert_not_called()

    async def test_requires_authentication(self, unauthenticated_client):
        resp = await unauthenticated_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"status": "completed"},
        )
        assert resp.status_code == 403

    async def test_update_failure_returns_500(
        self, session_client, mock_session_storage,
    ):
        mock_session_storage.update_training_plan_session.side_effect = RuntimeError("db")

        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"status": "completed"},
        )

        assert resp.status_code == 500
        assert resp.json()["detail"]["error_code"] == "internal_error"


# ---------------------------------------------------------------------------
# models.training_plan - session update request validation
# ---------------------------------------------------------------------------

class TestSessionUpdateRequestModel:
    def test_strips_and_clears_blank_notes(self):
        request = SessionUpdateRequest(notes="   ")
        assert request.notes is None

    def test_rejects_empty_update(self):
        with pytest.raises(ValueError, match="at least one"):
            SessionUpdateRequest()

    def test_accepts_notes_only(self):
        request = SessionUpdateRequest(notes="  knee felt fine  ")
        assert request.notes == "knee felt fine"

    def test_rejects_oversized_notes(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            SessionUpdateRequest(notes="n" * 501)

    def test_rejects_invalid_status_and_difficulty(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            SessionUpdateRequest(status="done")
        with pytest.raises(ValidationError):
            SessionUpdateRequest(perceivedDifficulty="brutal")


# ---------------------------------------------------------------------------
# Route-level input validation
# ---------------------------------------------------------------------------

class TestSessionRouteValidation:
    async def test_patch_empty_body_returns_422(self, session_client):
        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={},
        )
        assert resp.status_code == 422

    async def test_patch_invalid_status_returns_422(self, session_client):
        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"status": "done"},
        )
        assert resp.status_code == 422

    async def test_patch_oversized_notes_returns_422(self, session_client):
        resp = await session_client.patch(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}",
            json={"notes": "n" * 501},
        )
        assert resp.status_code == 422

    async def test_generate_invalid_force_regenerate_returns_422(self, session_client):
        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            json={"forceRegenerate": "sometimes"},
        )
        assert resp.status_code == 422

    async def test_generate_rejects_non_json_body(self, session_client):
        resp = await session_client.post(
            f"/api/training-plan/{PLAN_ID}/sessions/{SESSION_ID}/generate",
            content="not json",
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 422
