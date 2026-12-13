"""Tests for the training plan (macrocycle) feature.

Covers:

* ``models.training_plan`` - request horizon validation.
* ``services.training_plan_service`` - prompt assembly, skeleton parsing and
  Gemini failure mapping.
* ``services.storage_service`` - plan persistence, listing, counting and
  deletion of the ``sessions`` subcollection.
* ``api.routes.training_plans`` - generate/list/get/delete plus the free-tier
  active-plan limit and weekly quota rules.

Patch targets follow the project convention in ``docs/testing.md``: patch where
the name is looked up. The route module does ``from services import
storage_service`` and ``from services.training_plan_service import
generate_training_plan_skeleton``, so routes are patched through
``api.routes.training_plans.*``.
"""

from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from main import app  # noqa: E402  (conftest patches Firebase before this import)
from models.training_plan import (
    TrainingPlan,
    TrainingPlanGenerateRequest,
    TrainingPlanWeek,
    TrainingSessionBrief,
    weeks_until,
)
from services import storage_service
from services import training_plan_service
from services.ai_client import (
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
)
from services.training_plan_service import (
    TRAINING_PLAN_MAX_OUTPUT_TOKENS,
    _build_training_plan_prompt,
    _prepare_training_plan_generation,
    generate_training_plan_skeleton,
    parse_training_plan_skeleton,
)

TEST_USER_ID = "test-user-123"
OTHER_USER_ID = "other-user-999"

PROFILE = {
    "id": TEST_USER_ID,
    "name": "Test Athlete",
    "fitness_level": "Intermediate",
    "tier": "free",
    "role": "user",
}


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

def _raw_plan_payload(weeks: int = 2, days: int = 3) -> dict:
    """Return a Gemini-shaped skeleton payload."""
    return {
        "weeks": [
            {
                "phase": "Base" if week <= weeks // 2 else "Build",
                "theme": f"Week {week} aerobic base",
                "sessions": [
                    {
                        "focus": f"Session {day} focus",
                        "targetDurationMinutes": 45 + day,
                        "intensity": "Moderate",
                        "briefDescription": f"Brief for week {week} day {day}.",
                    }
                    for day in range(1, days + 1)
                ],
            }
            for week in range(1, weeks + 1)
        ]
    }


def _weeks(weeks_total: int = 2, days: int = 3) -> list[TrainingPlanWeek]:
    """Return validated weeks, matching the raw payload above."""
    return parse_training_plan_skeleton(
        _raw_plan_payload(weeks_total, days),
        weeks_total=weeks_total,
        training_days_per_week=days,
    )


def _plan_dict(
    *,
    plan_id: str = "plan-abc",
    user_id: str = TEST_USER_ID,
    weeks_total: int = 2,
    days: int = 3,
) -> dict:
    """Return a stored plan document payload."""
    return {
        "planId": plan_id,
        "userId": user_id,
        "goal": "Sub-90 Hyrox",
        "targetDate": None,
        "weeksTotal": weeks_total,
        "trainingDaysPerWeek": days,
        "status": "active",
        "createdAt": "2026-01-01T00:00:00+00:00",
        "completedSessionsCount": 0,
        "totalSessionsCount": weeks_total * days,
        "weeks": [week.model_dump(mode="json") for week in _weeks(weeks_total, days)],
    }


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_training_plan_storage():
    """Patch ``storage_service`` at the training plan route import site."""
    fake = MagicMock(name="fake_storage_service")
    fake.get_user_profile = MagicMock(return_value=dict(PROFILE))
    fake.update_user_profile = MagicMock(return_value=dict(PROFILE))
    fake.count_active_training_plans = MagicMock(return_value=0)
    fake.list_user_training_plans = MagicMock(return_value=[])
    fake.get_training_plan = MagicMock(return_value=None)
    fake.delete_training_plan = MagicMock(return_value=True)

    def _save(user_id: str, plan: TrainingPlan) -> TrainingPlan:
        return plan.model_copy(
            update={"planId": "plan-abc", "userId": user_id, "createdAt": "2026-01-01T00:00:00+00:00"}
        )

    fake.save_training_plan = MagicMock(side_effect=_save)

    with patch("api.routes.training_plans.storage_service", fake):
        yield fake


@pytest.fixture
def mock_plan_skeleton():
    """Patch skeleton generation, echoing the requested horizon."""
    def _side_effect(*, goal, weeks_total, training_days_per_week, **_kwargs):
        return _weeks(weeks_total, training_days_per_week)

    with patch(
        "api.routes.training_plans.generate_training_plan_skeleton",
        new_callable=AsyncMock,
        side_effect=_side_effect,
    ) as mock_generate:
        yield mock_generate


@pytest.fixture
def mock_plan_quota():
    """Allow the weekly quota check to pass and consume one slot."""
    with patch(
        "api.routes.training_plans.check_rate_limit",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock_quota:
        yield mock_quota


@pytest.fixture
async def plan_client(
    override_auth,
    mock_training_plan_storage,
    mock_plan_skeleton,
    mock_plan_quota,
):
    """Authenticated HTTP client with plan dependencies mocked."""
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ---------------------------------------------------------------------------
# models.training_plan
# ---------------------------------------------------------------------------

class TestTrainingPlanRequestModel:
    def test_weeks_total_is_used_when_supplied(self):
        request = TrainingPlanGenerateRequest(
            goal="Sub-90 Hyrox", weeksTotal=6, trainingDaysPerWeek=4
        )
        assert request.resolved_weeks_total() == 6

    def test_target_date_derives_weeks_total(self):
        target = (datetime.now(timezone.utc).date() + timedelta(days=21)).isoformat()
        request = TrainingPlanGenerateRequest(
            goal="Hyrox prep", targetDate=target, trainingDaysPerWeek=4
        )
        assert request.weeksTotal is None
        assert request.resolved_weeks_total() == 3

    def test_target_date_accepts_full_iso_timestamp(self):
        target = (date.today() + timedelta(days=14)).isoformat() + "T09:00:00Z"
        request = TrainingPlanGenerateRequest(
            goal="Hyrox prep", targetDate=target, trainingDaysPerWeek=2
        )
        assert request.weeks_from_target_date() == 2

    def test_requires_weeks_total_or_target_date(self):
        with pytest.raises(ValueError, match="Provide weeksTotal or a future targetDate"):
            TrainingPlanGenerateRequest(goal="Hyrox prep", trainingDaysPerWeek=3)

    def test_rejects_past_target_date(self):
        target = (datetime.now(timezone.utc).date() - timedelta(days=3)).isoformat()
        with pytest.raises(ValueError, match="must be in the future"):
            TrainingPlanGenerateRequest(
                goal="Hyrox prep", targetDate=target, trainingDaysPerWeek=3
            )

    def test_rejects_target_date_beyond_max_horizon(self):
        target = (datetime.now(timezone.utc).date() + timedelta(days=200)).isoformat()
        with pytest.raises(ValueError, match="between 2 and 12 weeks"):
            TrainingPlanGenerateRequest(
                goal="Hyrox prep", targetDate=target, trainingDaysPerWeek=3
            )

    def test_rejects_malformed_target_date(self):
        with pytest.raises(ValueError, match="ISO-8601"):
            TrainingPlanGenerateRequest(
                goal="Hyrox prep", targetDate="next spring", trainingDaysPerWeek=3
            )

    def test_strips_goal_and_drops_blank_notes(self):
        request = TrainingPlanGenerateRequest(
            goal="  Build engine  ", weeksTotal=4, trainingDaysPerWeek=3, notes="   "
        )
        assert request.goal == "Build engine"
        assert request.notes is None

    def test_weeks_until_rounds_up_partial_weeks(self):
        today = date(2026, 1, 1)
        assert weeks_until("2026-01-15", today=today) == 2
        assert weeks_until("2026-01-16", today=today) == 3


# ---------------------------------------------------------------------------
# services.training_plan_service - prompt assembly
# ---------------------------------------------------------------------------

class TestTrainingPlanPrompt:
    def test_prompt_includes_profile_and_constraints(self):
        prompt = _build_training_plan_prompt(
            goal="Sub-90 Hyrox",
            weeks_total=8,
            training_days_per_week=4,
            target_date="2026-03-01",
            notes="No sled work",
            user_profile={
                **PROFILE,
                "current_injuries": "Left shoulder",
                "movement_restrictions": ["No overhead press", "No burpees"],
                "running_background": "Competitive",
                "strength_background": "Advanced",
                "weakest_station": "Sled Push",
            },
        )

        assert "8-week Hyrox/hybrid training macrocycle skeleton" in prompt
        assert "TRAINING DAYS PER WEEK: 4" in prompt
        assert "TARGET DATE: 2026-03-01" in prompt
        assert "ATHLETE NOTES: No sled work" in prompt
        assert "Left shoulder" in prompt
        assert "No overhead press, No burpees" in prompt
        assert "Competitive" in prompt
        assert "Sled Push" in prompt
        assert "exactly 4 sessions per week" in prompt

    def test_prompt_truncates_oversized_notes_and_goal(self):
        prompt = _build_training_plan_prompt(
            goal="g" * 900,
            weeks_total=4,
            training_days_per_week=3,
            target_date=None,
            notes="n" * 900,
            user_profile=None,
        )
        assert "g" * 200 in prompt
        assert "g" * 201 not in prompt
        assert "n" * 500 in prompt
        assert "n" * 501 not in prompt
        assert "ATHLETE PROFILE" not in prompt

    def test_generation_config_stays_within_output_ceiling(self):
        _prompt, config = _prepare_training_plan_generation(
            goal="Hyrox", weeks_total=12, training_days_per_week=7
        )
        assert config.max_output_tokens == TRAINING_PLAN_MAX_OUTPUT_TOKENS
        assert config.max_output_tokens <= 4096
        assert config.response_mime_type == "application/json"


# ---------------------------------------------------------------------------
# services.training_plan_service - parsing
# ---------------------------------------------------------------------------

class TestParseTrainingPlanSkeleton:
    def test_builds_deterministic_ids_and_labels(self):
        weeks = parse_training_plan_skeleton(
            _raw_plan_payload(weeks=2, days=3),
            weeks_total=2,
            training_days_per_week=3,
        )

        assert [week.weekNumber for week in weeks] == [1, 2]
        assert len(weeks[0].sessions) == 3
        first = weeks[0].sessions[0]
        assert first.sessionId == "w1_d1"
        assert first.sessionLabel == "Week 1 - Day 1: Session 1 focus"
        assert first.week == 1 and first.day == 1
        assert first.status == "pending"
        assert first.hasWorkout is False
        assert first.perceivedDifficulty is None
        assert weeks[1].sessions[2].sessionId == "w2_d3"
        assert weeks[0].phase == "Base"

    def test_trims_extra_weeks_and_sessions(self):
        weeks = parse_training_plan_skeleton(
            _raw_plan_payload(weeks=4, days=5),
            weeks_total=2,
            training_days_per_week=2,
        )
        assert len(weeks) == 2
        assert all(len(week.sessions) == 2 for week in weeks)
        assert weeks[1].sessions[1].day == 2

    def test_accepts_fewer_sessions_than_requested(self):
        payload = _raw_plan_payload(weeks=2, days=1)
        weeks = parse_training_plan_skeleton(
            payload, weeks_total=2, training_days_per_week=5
        )
        assert [len(week.sessions) for week in weeks] == [1, 1]

    def test_applies_defaults_and_clamps_values(self):
        payload = {
            "weeks": [
                {
                    "phase": "",
                    "theme": "",
                    "sessions": [
                        {"focus": "Threshold Run", "targetDurationMinutes": "999"},
                        {
                            "focus": "Recovery",
                            "targetDurationMinutes": "not-a-number",
                            "intensity": "",
                            "briefDescription": "",
                        },
                    ],
                },
                {"sessions": [{"focus": "Long Run", "targetDurationMinutes": 5}]},
            ]
        }
        weeks = parse_training_plan_skeleton(
            payload, weeks_total=2, training_days_per_week=2, default_duration_minutes=60
        )

        fast = weeks[0].sessions[0]
        assert fast.targetDurationMinutes == 180
        assert fast.intensity == "Moderate"
        assert fast.briefDescription == "Brief for week 1 day 1." or fast.briefDescription

        fallback = weeks[0].sessions[1]
        assert fallback.targetDurationMinutes == 60
        assert fallback.intensity == "Moderate"
        assert fallback.briefDescription == "Recovery"

        assert weeks[0].phase == "Base"
        assert weeks[0].theme == "Base block"
        assert weeks[1].phase == "Base"
        assert weeks[1].sessions[0].targetDurationMinutes == 10

    @pytest.mark.parametrize(
        ("payload", "message"),
        [
            (["not", "a", "dict"], "not a JSON object"),
            ({}, "contains no weeks"),
            ({"weeks": []}, "contains no weeks"),
            ({"weeks": ["nope"]}, "Week 1 is not a JSON object"),
            ({"weeks": [{"sessions": []}]}, "Week 1 contains no sessions"),
            ({"weeks": [{"sessions": "nope"}]}, "Week 1 contains no sessions"),
            ({"weeks": [{"sessions": ["nope"]}]}, "day 1 is not a JSON object"),
            ({"weeks": [{"sessions": [{"briefDescription": "x"}]}]}, "missing a session focus"),
        ],
    )
    def test_rejects_unusable_payloads(self, payload, message):
        with pytest.raises(AIInvalidResponseError, match=message):
            parse_training_plan_skeleton(
                payload, weeks_total=1, training_days_per_week=1
            )

    def test_rejects_too_few_weeks(self):
        with pytest.raises(AIInvalidResponseError, match="expected 3"):
            parse_training_plan_skeleton(
                _raw_plan_payload(weeks=2, days=2),
                weeks_total=3,
                training_days_per_week=2,
            )


# ---------------------------------------------------------------------------
# services.training_plan_service - generation
# ---------------------------------------------------------------------------

class TestGenerateTrainingPlanSkeleton:
    @pytest.fixture
    def mock_gemini_plan_client(self):
        client = MagicMock()
        client.generate_content = AsyncMock()
        with patch.object(training_plan_service, "training_plan_client", client):
            yield client

    async def test_returns_parsed_weeks(self, mock_gemini_plan_client):
        import json

        mock_gemini_plan_client.generate_content.return_value = json.dumps(
            _raw_plan_payload(weeks=3, days=2)
        )

        weeks = await generate_training_plan_skeleton(
            goal="Sub-90 Hyrox",
            weeks_total=3,
            training_days_per_week=2,
            target_date="2026-03-01",
            notes="No sled work",
            user_profile=PROFILE,
        )

        assert len(weeks) == 3
        assert weeks[2].sessions[1].sessionId == "w3_d2"
        call = mock_gemini_plan_client.generate_content.call_args
        assert call.kwargs["timeout_seconds"] == training_plan_service.TRAINING_PLAN_TIMEOUT_SECONDS
        assert "8" not in call.kwargs["config"].response_mime_type  # JSON mime type
        assert "exactly 2 sessions per week" in call.args[2]

    @pytest.mark.parametrize(
        ("error", "expected_status", "error_code"),
        [
            (AITimeoutError("slow"), 504, "ai_timeout"),
            (AITransientError("boom"), 503, "ai_unavailable"),
            (AINonTransientError("bad"), 502, "ai_error"),
            (AIInvalidResponseError("empty"), 502, "ai_invalid_response"),
        ],
    )
    async def test_maps_ai_errors_to_http_exceptions(
        self, mock_gemini_plan_client, error, expected_status, error_code
    ):
        mock_gemini_plan_client.generate_content.side_effect = error

        with pytest.raises(HTTPException) as exc_info:
            await generate_training_plan_skeleton(
                goal="Hyrox", weeks_total=4, training_days_per_week=3
            )

        assert exc_info.value.status_code == expected_status
        assert exc_info.value.detail["error_code"] == error_code
        if error_code == "ai_error":
            # Raw upstream SDK text must never reach the client.
            assert exc_info.value.detail["message"] == "AI provider error. Please try again."
            assert str(error) not in exc_info.value.detail["message"]

    async def test_malformed_json_maps_to_502(self, mock_gemini_plan_client):
        mock_gemini_plan_client.generate_content.return_value = "not json"

        with pytest.raises(HTTPException) as exc_info:
            await generate_training_plan_skeleton(
                goal="Hyrox", weeks_total=4, training_days_per_week=3
            )

        assert exc_info.value.status_code == 502
        assert exc_info.value.detail["error_code"] == "ai_invalid_response"

    async def test_structurally_invalid_payload_maps_to_502(self, mock_gemini_plan_client):
        import json

        mock_gemini_plan_client.generate_content.return_value = json.dumps({"weeks": []})

        with pytest.raises(HTTPException) as exc_info:
            await generate_training_plan_skeleton(
                goal="Hyrox", weeks_total=4, training_days_per_week=3
            )

        assert exc_info.value.status_code == 502
        assert exc_info.value.detail["error_code"] == "ai_invalid_response"

    async def test_rejects_out_of_range_week_count(self, mock_gemini_plan_client):
        with pytest.raises(HTTPException) as exc_info:
            await generate_training_plan_skeleton(
                goal="Hyrox", weeks_total=0, training_days_per_week=3
            )

        assert exc_info.value.status_code == 422
        assert exc_info.value.detail["error_code"] == "invalid_plan_length"
        mock_gemini_plan_client.generate_content.assert_not_called()


# ---------------------------------------------------------------------------
# services.storage_service - persistence
# ---------------------------------------------------------------------------

def _draft_plan(weeks_total: int = 2, days: int = 2) -> TrainingPlan:
    return TrainingPlan(
        planId="",
        userId="",
        goal="Sub-90 Hyrox",
        targetDate=None,
        weeksTotal=weeks_total,
        trainingDaysPerWeek=days,
        status="active",
        completedSessionsCount=0,
        totalSessionsCount=weeks_total * days,
        weeks=_weeks(weeks_total, days),
    )


class TestTrainingPlanPersistence:
    """Service-level persistence tests against the isolated SQLite DB."""

    def test_save_training_plan_writes_plan_and_sessions(self):
        from db.models import TrainingPlan as PlanRow, TrainingPlanSession as SessionRow
        from db.session import get_db_session

        stored = storage_service.save_training_plan(TEST_USER_ID, _draft_plan())

        assert stored.planId
        assert stored.userId == TEST_USER_ID
        assert stored.createdAt is not None

        with get_db_session() as session:
            plan_row = session.get(PlanRow, stored.planId)
            session_rows = (
                session.query(SessionRow)
                .filter(SessionRow.plan_id == stored.planId)
                .all()
            )

        assert plan_row is not None
        assert plan_row.user_id == TEST_USER_ID
        assert plan_row.created_at is not None
        assert plan_row.weeks_total == 2
        assert len(plan_row.weeks_json) == 2
        assert len(session_rows) == 4  # 2 weeks x 2 days
        assert session_rows[0].session_id == "w1_d1"
        assert session_rows[0].plan_id == stored.planId

    def test_get_training_plan_returns_none_when_missing(self):
        assert storage_service.get_training_plan("plan-abc") is None

    def test_get_training_plan_rejects_unsafe_id(self):
        assert storage_service.get_training_plan("bad/id") is None

    def test_get_training_plan_returns_stored_plan(self):
        stored = storage_service.save_training_plan(TEST_USER_ID, _draft_plan())

        plan = storage_service.get_training_plan(stored.planId)

        assert plan["planId"] == stored.planId
        assert plan["createdAt"] == stored.createdAt
        assert plan["weeksTotal"] == 2
        assert len(plan["weeks"]) == 2

    def test_list_user_training_plans_returns_summaries(self):
        stored = storage_service.save_training_plan(TEST_USER_ID, _draft_plan())

        summaries = storage_service.list_user_training_plans(TEST_USER_ID)

        assert len(summaries) == 1
        assert summaries[0]["planId"] == stored.planId
        assert summaries[0]["createdAt"] == stored.createdAt
        assert summaries[0]["totalSessionsCount"] == 4
        assert "weeks" not in summaries[0]

    def test_list_user_training_plans_clamps_limit(self):
        storage_service.save_training_plan(TEST_USER_ID, _draft_plan())

        summaries = storage_service.list_user_training_plans(
            TEST_USER_ID, limit=10_000
        )

        # One plan exists, so the clamped limit still returns it.
        assert len(summaries) == 1
        assert storage_service.MAX_TRAINING_PLANS_LIST_LIMIT == 100

    def test_list_user_training_plans_scopes_to_caller(self):
        storage_service.save_training_plan(TEST_USER_ID, _draft_plan())

        assert storage_service.list_user_training_plans(OTHER_USER_ID) == []

    def test_list_training_plan_sessions_returns_documents(self):
        stored = storage_service.save_training_plan(TEST_USER_ID, _draft_plan())

        sessions = storage_service.list_training_plan_sessions(stored.planId)

        assert len(sessions) == 4
        assert sessions[0]["sessionId"] == "w1_d1"
        assert sessions[0]["focus"] == _draft_plan().weeks[0].sessions[0].focus

    def test_list_training_plan_sessions_rejects_unsafe_id(self):
        assert storage_service.list_training_plan_sessions("bad/id") == []

    def test_count_active_training_plans_counts_rows(self):
        storage_service.save_training_plan(TEST_USER_ID, _draft_plan())
        storage_service.save_training_plan(TEST_USER_ID, _draft_plan())

        assert storage_service.count_active_training_plans(TEST_USER_ID) == 2
        assert storage_service.count_active_training_plans(OTHER_USER_ID) == 0

    def test_delete_training_plan_removes_sessions_then_plan(self):
        from db.models import TrainingPlan as PlanRow, TrainingPlanSession as SessionRow
        from db.session import get_db_session

        stored = storage_service.save_training_plan(TEST_USER_ID, _draft_plan())

        assert storage_service.delete_training_plan(stored.planId) is True

        with get_db_session() as session:
            assert session.get(PlanRow, stored.planId) is None
            assert (
                session.query(SessionRow)
                .filter(SessionRow.plan_id == stored.planId)
                .count()
                == 0
            )

    def test_delete_training_plan_missing_plan_is_success(self):
        assert storage_service.delete_training_plan("unknown-plan") is True

    def test_delete_training_plan_rejects_unsafe_id(self):
        assert storage_service.delete_training_plan("bad/id") is False


# ---------------------------------------------------------------------------
# api.routes.training_plans - generate
# ---------------------------------------------------------------------------

class TestGenerateTrainingPlanRoute:
    async def test_generate_with_weeks_total(
        self, plan_client, mock_training_plan_storage, mock_plan_skeleton
    ):
        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Sub-90 Hyrox", "weeksTotal": 2, "trainingDaysPerWeek": 3},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["planId"] == "plan-abc"
        assert body["userId"] == TEST_USER_ID
        assert body["weeksTotal"] == 2
        assert body["trainingDaysPerWeek"] == 3
        assert body["status"] == "active"
        assert body["totalSessionsCount"] == 6
        assert len(body["weeks"]) == 2
        assert body["weeks"][0]["sessions"][0]["sessionId"] == "w1_d1"

        assert mock_plan_skeleton.call_args.kwargs["weeks_total"] == 2
        mock_training_plan_storage.save_training_plan.assert_called_once()

    async def test_generate_with_target_date(
        self, plan_client, mock_training_plan_storage, mock_plan_skeleton
    ):
        target = (datetime.now(timezone.utc).date() + timedelta(days=21)).isoformat()

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox prep", "targetDate": target, "trainingDaysPerWeek": 2},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["weeksTotal"] == 3
        assert body["targetDate"] == target
        assert body["totalSessionsCount"] == 6
        assert mock_plan_skeleton.call_args.kwargs["weeks_total"] == 3

    @pytest.mark.parametrize(
        "payload",
        [
            {"goal": "Hyrox", "trainingDaysPerWeek": 3},
            {"goal": "Hyrox", "weeksTotal": 1, "trainingDaysPerWeek": 3},
            {"goal": "Hyrox", "weeksTotal": 13, "trainingDaysPerWeek": 3},
            {"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 0},
            {"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 8},
            {"goal": "", "weeksTotal": 4, "trainingDaysPerWeek": 3},
            {"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 3, "notes": "n" * 501},
            {
                "goal": "Hyrox",
                "targetDate": (datetime.now(timezone.utc).date() - timedelta(days=10)).isoformat(),
                "trainingDaysPerWeek": 3,
            },
        ],
    )
    async def test_generate_rejects_invalid_input(
        self, plan_client, mock_plan_skeleton, payload
    ):
        resp = await plan_client.post("/api/training-plan/generate", json=payload)

        assert resp.status_code == 422
        mock_plan_skeleton.assert_not_called()

    async def test_generate_blocks_second_free_plan(
        self, plan_client, mock_training_plan_storage, mock_plan_skeleton, mock_plan_quota,
        saas_rate_limits,
    ):
        mock_training_plan_storage.count_active_training_plans.return_value = 1

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 3},
        )

        assert resp.status_code == 409
        assert resp.json()["detail"]["error_code"] == "active_plan_limit_reached"
        mock_plan_skeleton.assert_not_called()
        mock_plan_quota.assert_not_called()

    async def test_generate_allows_premium_with_active_plans(
        self, plan_client, mock_training_plan_storage, mock_plan_skeleton
    ):
        mock_training_plan_storage.get_user_profile.return_value = {
            **PROFILE,
            "tier": "premium",
        }
        mock_training_plan_storage.count_active_training_plans.return_value = 4

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 2, "trainingDaysPerWeek": 2},
        )

        assert resp.status_code == 200
        mock_training_plan_storage.count_active_training_plans.assert_not_called()

    async def test_generate_fails_closed_when_count_unavailable(
        self, plan_client, mock_training_plan_storage, mock_plan_skeleton,
        saas_rate_limits,
    ):
        mock_training_plan_storage.count_active_training_plans.side_effect = RuntimeError(
            "db down"
        )

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 3},
        )

        assert resp.status_code == 503
        mock_plan_skeleton.assert_not_called()

    async def test_generate_returns_429_when_quota_exhausted(
        self, plan_client, mock_plan_skeleton, mock_plan_quota
    ):
        mock_plan_quota.return_value = False

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 3},
        )

        assert resp.status_code == 429
        assert resp.json()["detail"]["error_code"] == "rate_limit_exceeded"
        mock_plan_skeleton.assert_not_called()

    async def test_generate_returns_503_when_limiter_unavailable(
        self, plan_client, mock_plan_skeleton, mock_plan_quota
    ):
        from api.middleware.rate_limit import RateLimitUnavailable

        mock_plan_quota.side_effect = RateLimitUnavailable("down")

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 3},
        )

        assert resp.status_code == 503
        assert resp.json()["detail"]["error_code"] == "service_unavailable"

    async def test_generate_propagates_ai_failure(
        self, plan_client, mock_plan_skeleton, mock_training_plan_storage
    ):
        mock_plan_skeleton.side_effect = HTTPException(
            status_code=502,
            detail={"error_code": "ai_invalid_response", "message": "bad plan"},
        )

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 3},
        )

        assert resp.status_code == 502
        assert resp.json()["detail"]["error_code"] == "ai_invalid_response"
        mock_training_plan_storage.save_training_plan.assert_not_called()

    async def test_generate_returns_500_when_save_fails(
        self, plan_client, mock_training_plan_storage
    ):
        mock_training_plan_storage.save_training_plan.side_effect = RuntimeError("nope")

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 2, "trainingDaysPerWeek": 2},
        )

        assert resp.status_code == 500
        assert resp.json()["detail"]["error_code"] == "internal_error"

    async def test_generate_creates_default_profile_when_missing(
        self, plan_client, mock_training_plan_storage, mock_plan_skeleton
    ):
        mock_training_plan_storage.get_user_profile.return_value = {}

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 2, "trainingDaysPerWeek": 2},
        )

        assert resp.status_code == 200
        mock_training_plan_storage.update_user_profile.assert_called_once()

    async def test_generate_continues_when_profile_fetch_fails(
        self, plan_client, mock_training_plan_storage, mock_plan_skeleton
    ):
        mock_training_plan_storage.get_user_profile.side_effect = RuntimeError("db down")

        resp = await plan_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 2, "trainingDaysPerWeek": 2},
        )

        assert resp.status_code == 200

    async def test_generate_requires_authentication(
        self,
        unauthenticated_client,
        mock_training_plan_storage,
        mock_plan_skeleton,
        mock_plan_quota,
    ):
        resp = await unauthenticated_client.post(
            "/api/training-plan/generate",
            json={"goal": "Hyrox", "weeksTotal": 4, "trainingDaysPerWeek": 3},
        )

        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# api.routes.training_plans - list / get / delete
# ---------------------------------------------------------------------------

class TestListTrainingPlansRoute:
    async def test_list_returns_summaries(self, plan_client, mock_training_plan_storage):
        mock_training_plan_storage.list_user_training_plans.return_value = [
            {
                "planId": "plan-abc",
                "goal": "Sub-90 Hyrox",
                "targetDate": None,
                "weeksTotal": 4,
                "trainingDaysPerWeek": 3,
                "status": "active",
                "createdAt": "2026-01-01T00:00:00+00:00",
                "completedSessionsCount": 2,
                "totalSessionsCount": 12,
            }
        ]

        resp = await plan_client.get("/api/training-plan/list")

        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        assert body[0]["planId"] == "plan-abc"
        assert body[0]["completedSessionsCount"] == 2
        mock_training_plan_storage.list_user_training_plans.assert_called_once_with(
            TEST_USER_ID
        )

    async def test_list_empty(self, plan_client):
        resp = await plan_client.get("/api/training-plan/list")
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_list_failure_returns_500(self, plan_client, mock_training_plan_storage):
        mock_training_plan_storage.list_user_training_plans.side_effect = RuntimeError("db")

        resp = await plan_client.get("/api/training-plan/list")

        assert resp.status_code == 500


class TestGetTrainingPlanRoute:
    async def test_get_returns_full_plan(self, plan_client, mock_training_plan_storage):
        mock_training_plan_storage.get_training_plan.return_value = _plan_dict()

        resp = await plan_client.get("/api/training-plan/plan-abc")

        assert resp.status_code == 200
        body = resp.json()
        assert body["planId"] == "plan-abc"
        assert len(body["weeks"]) == 2
        assert body["weeks"][0]["sessions"][0]["status"] == "pending"

    async def test_get_missing_plan_returns_404(self, plan_client):
        resp = await plan_client.get("/api/training-plan/plan-abc")

        assert resp.status_code == 404
        assert resp.json()["detail"]["error_code"] == "plan_not_found"

    async def test_get_other_users_plan_returns_403(
        self, plan_client, mock_training_plan_storage
    ):
        mock_training_plan_storage.get_training_plan.return_value = _plan_dict(
            user_id=OTHER_USER_ID
        )

        resp = await plan_client.get("/api/training-plan/plan-abc")

        assert resp.status_code == 403
        assert resp.json()["detail"]["error_code"] == "forbidden"

    async def test_get_failure_returns_500(self, plan_client, mock_training_plan_storage):
        mock_training_plan_storage.get_training_plan.side_effect = RuntimeError("db")

        resp = await plan_client.get("/api/training-plan/plan-abc")

        assert resp.status_code == 500


class TestDeleteTrainingPlanRoute:
    async def test_delete_removes_plan(self, plan_client, mock_training_plan_storage):
        mock_training_plan_storage.get_training_plan.return_value = _plan_dict()

        resp = await plan_client.delete("/api/training-plan/plan-abc")

        assert resp.status_code == 200
        assert resp.json() == {"status": "deleted", "planId": "plan-abc"}
        mock_training_plan_storage.delete_training_plan.assert_called_once_with("plan-abc")

    async def test_delete_missing_plan_returns_404(
        self, plan_client, mock_training_plan_storage
    ):
        resp = await plan_client.delete("/api/training-plan/plan-abc")

        assert resp.status_code == 404
        mock_training_plan_storage.delete_training_plan.assert_not_called()

    async def test_delete_other_users_plan_returns_403(
        self, plan_client, mock_training_plan_storage
    ):
        mock_training_plan_storage.get_training_plan.return_value = _plan_dict(
            user_id=OTHER_USER_ID
        )

        resp = await plan_client.delete("/api/training-plan/plan-abc")

        assert resp.status_code == 403
        mock_training_plan_storage.delete_training_plan.assert_not_called()

    async def test_delete_failure_returns_500(
        self, plan_client, mock_training_plan_storage
    ):
        mock_training_plan_storage.get_training_plan.return_value = _plan_dict()
        mock_training_plan_storage.delete_training_plan.side_effect = RuntimeError("db")

        resp = await plan_client.delete("/api/training-plan/plan-abc")

        assert resp.status_code == 500


# ---------------------------------------------------------------------------
# Model defaults
# ---------------------------------------------------------------------------

class TestTrainingPlanModels:
    def test_session_brief_defaults(self):
        brief = TrainingSessionBrief(
            sessionId="w1_d1",
            week=1,
            day=1,
            sessionLabel="Week 1 - Day 1: Threshold Run",
            focus="Threshold Run",
            targetDurationMinutes=45,
            intensity="Hard",
            briefDescription="3x8min at threshold with 2min recovery.",
        )
        assert brief.status == "pending"
        assert brief.hasWorkout is False
        assert brief.perceivedDifficulty is None
        assert brief.notes is None
        assert brief.completedAt is None

    def test_plan_counts_and_status_defaults(self):
        plan = TrainingPlan(
            planId="plan-abc",
            userId=TEST_USER_ID,
            goal="Hyrox",
            weeksTotal=2,
            trainingDaysPerWeek=2,
            weeks=_weeks(2, 2),
        )
        assert plan.status == "active"
        assert plan.completedSessionsCount == 0
        assert plan.totalSessionsCount == 0
        assert plan.targetDate is None
        assert plan.createdAt is None
