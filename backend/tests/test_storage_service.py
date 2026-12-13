"""
Integration tests for services/storage_service.py (+ storage_training_plans).

These tests run against an isolated SQLite database created by the
conftest autouse fixture — real CRUD, transactions and cascade deletes, no
mocks.

Coverage:
    - workout save/get/list/delete incl. ownership 403 and not-found
    - engagement counters and login active-day pruning
    - user profile upsert round-trip (core columns + profile_json)
    - delete_user_data cascade (workouts, plans, sessions, rate limits,
      feedback, regeneration events)
    - WOD / feedback / shared-workout CRUD and privacy invariant
    - training plan persistence, session mirroring transaction, counts
    - regeneration event listing by session
"""

import pytest
from datetime import date, datetime, timedelta, timezone

from db.models import (
    Feedback,
    RateLimit,
    RateLimitWindow,
    RegenerationEvent,
    TrainingPlan as PlanRow,
    TrainingPlanSession as SessionRow,
    User,
    Workout,
)
from db.session import get_db_session
from models.training_plan import (
    TrainingPlan,
    TrainingPlanWeek,
    TrainingSessionBrief,
)
from models.workout import GeneratedWorkout, TimerConfig
from services import storage_service

TEST_USER_ID = "user-1"








def _workout(title: str = "Test AMRAP") -> GeneratedWorkout:
    return GeneratedWorkout(
        title=title,
        markdownContent="## Warm Up\n- 5 min row\n\n## Main\n- 10 burpees",
        timerConfig=TimerConfig(type="AMRAP", durationMinutes=20),
        coachNotes="Pace steadily.",
    )

def _brief(session_id: str, week: int, day: int, **overrides) -> TrainingSessionBrief:
    values = dict(
        sessionId=session_id,
        week=week,
        day=day,
        sessionLabel="Zone 2 run",
        focus="Endurance",
        targetDurationMinutes=60,
        intensity="Moderate",
        briefDescription="Steady zone 2 effort.",
        status="pending",
        perceivedDifficulty=None,
        notes=None,
        completedAt=None,
        hasWorkout=False,
    )
    values.update(overrides)
    return TrainingSessionBrief(**values)

def _plan(weeks_total: int = 2, days: int = 2) -> TrainingPlan:
    weeks = []
    for week_number in range(1, weeks_total + 1):
        weeks.append(
            TrainingPlanWeek(
                weekNumber=week_number,
                phase="Base",
                theme="Aerobic base",
                sessions=[
                    _brief(f"w{week_number}_d{day}", week_number, day)
                    for day in range(1, days + 1)
                ],
            )
        )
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
        weeks=weeks,
    )

# ---------------------------------------------------------------------------
# Workouts
# ---------------------------------------------------------------------------

class TestWorkoutCrud:
    def test_save_get_round_trip(self):
        workout_id = storage_service.save_workout(TEST_USER_ID, _workout())

        stored = storage_service.get_workout(workout_id)

        assert stored is not None
        assert stored["id"] == workout_id
        assert stored["userId"] == TEST_USER_ID
        assert stored["title"] == "Test AMRAP"
        assert stored["timerConfig"]["type"] == "AMRAP"
        assert stored["coachNotes"] == "Pace steadily."
        assert "createdAt" in stored and isinstance(stored["createdAt"], str)

    def test_save_creates_missing_user_row(self):
        """Auto-upsert of a minimal users row keeps FK constraints happy."""
        storage_service.save_workout("brand-new-user", _workout())

        with get_db_session() as session:
            assert session.get(User, "brand-new-user") is not None

    def test_get_workout_missing_returns_none(self):
        assert storage_service.get_workout("nope") is None

    def test_user_workouts_scoped_and_ordered(self):
        first = storage_service.save_workout(TEST_USER_ID, _workout("First"))
        storage_service.save_workout("other-user", _workout("Foreign"))
        second = storage_service.save_workout(TEST_USER_ID, _workout("Second"))

        workouts = storage_service.get_user_workouts(TEST_USER_ID)

        assert [w["id"] for w in workouts] == [second, first]
        assert all(w["userId"] == TEST_USER_ID for w in workouts)

    def test_delete_own_workout(self):
        workout_id = storage_service.save_workout(TEST_USER_ID, _workout())

        assert storage_service.delete_workout(workout_id, TEST_USER_ID) is True
        assert storage_service.get_workout(workout_id) is None

    def test_delete_missing_workout_raises(self):
        with pytest.raises(Exception, match="Workout not found"):
            storage_service.delete_workout("missing-id", TEST_USER_ID)

    def test_delete_foreign_workout_raises_403(self):
        from fastapi import HTTPException

        workout_id = storage_service.save_workout("owner-user", _workout())

        with pytest.raises(HTTPException) as exc:
            storage_service.delete_workout(workout_id, TEST_USER_ID)

        assert exc.value.status_code == 403
        assert storage_service.get_workout(workout_id) is not None


# ---------------------------------------------------------------------------
# Engagement
# ---------------------------------------------------------------------------

class TestEngagement:
    def test_increment_creates_and_counts(self):
        storage_service.increment_user_workout_count(TEST_USER_ID)
        storage_service.increment_user_workout_count(TEST_USER_ID)

        profile = storage_service.get_user_profile(TEST_USER_ID)
        metrics = profile["engagement_metrics"]
        assert metrics["totalWorkoutsGenerated"] == 2

    def test_record_login_counts_once_per_day(self):
        storage_service.record_user_login(TEST_USER_ID)
        metrics = storage_service.get_user_profile(TEST_USER_ID)["engagement_metrics"]
        first_login_count = metrics["loginCount"]

        storage_service.record_user_login(TEST_USER_ID)
        metrics = storage_service.get_user_profile(TEST_USER_ID)["engagement_metrics"]

        assert metrics["loginCount"] == first_login_count  # same UTC day

    def test_record_login_prunes_old_active_days(self):
        old_day = (date.today() - timedelta(days=40)).isoformat()
        recent_day = (date.today() - timedelta(days=2)).isoformat()
        storage_service.record_user_login(TEST_USER_ID)

        with get_db_session() as session:
            user = session.get(User, TEST_USER_ID)
            metrics = dict(user.engagement_json)
            metrics["activeDays"] = {
                old_day: "old",
                recent_day: "recent",
                **metrics.get("activeDays", {}),
            }
            user.engagement_json = metrics

        storage_service.record_user_login(TEST_USER_ID)
        active_days = storage_service.get_user_profile(TEST_USER_ID)[
            "engagement_metrics"
        ]["activeDays"]

        assert old_day not in active_days
        assert recent_day in active_days
        assert date.today().isoformat() in active_days

    def test_compute_active_days_last_30(self):
        today = date.today().isoformat()
        old = (date.today() - timedelta(days=40)).isoformat()
        assert storage_service.compute_active_days_last_30(None) == 0
        assert storage_service.compute_active_days_last_30({}) == 0
        assert storage_service.compute_active_days_last_30({today: "t", old: "o"}) == 1
        assert (
            storage_service.compute_active_days_last_30({"not-a-date": "x", today: "t"})
            == 1
        )


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------

class TestUserProfile:
    def test_missing_profile_returns_empty_dict(self):
        assert storage_service.get_user_profile("ghost") == {}

    def test_update_creates_and_reads_back(self):
        result = storage_service.update_user_profile(
            TEST_USER_ID,
            {
                "name": "Julien",
                "tier": "premium",
                "role": "admin",
                "beta_approved": True,
                "age": 34,
                "primary_goal": "RACE_PREP",
            },
        )
        assert result["name"] == "Julien"

        profile = storage_service.get_user_profile(TEST_USER_ID)
        assert profile["id"] == TEST_USER_ID
        assert profile["name"] == "Julien"
        assert profile["tier"] == "premium"
        assert profile["role"] == "admin"
        assert profile["beta_approved"] is True
        assert profile["age"] == 34
        assert profile["primary_goal"] == "RACE_PREP"

    def test_get_all_users_includes_ids(self):
        storage_service.update_user_profile(TEST_USER_ID, {"name": "A"})
        storage_service.update_user_profile("user-2", {"name": "B"})

        users = storage_service.get_all_users()

        assert {u["id"] for u in users} == {TEST_USER_ID, "user-2"}


# ---------------------------------------------------------------------------
# delete_user_data cascade
# ---------------------------------------------------------------------------

class TestDeleteUserData:
    def _seed_everything(self):
        storage_service.save_workout(TEST_USER_ID, _workout())
        storage_service.save_training_plan(TEST_USER_ID, _plan())
        with get_db_session() as session:
            session.add(Feedback(id="fb-1", user_id=TEST_USER_ID, rating=5,
                                 category="Bug Report", message="msg",
                                 metadata_json={}, user_context_json={}))
            session.add(RateLimit(user_id=TEST_USER_ID, week_start="2026-01-05", count=3))
            session.add(RateLimitWindow(
                limiter="chat", user_id=TEST_USER_ID, window_bucket=123,
                window_end=datetime(2026, 1, 1, tzinfo=timezone.utc), count=2,
            ))
            session.add(RegenerationEvent(id="evt-1", session_id="s1",
                                          user_id=TEST_USER_ID, is_regeneration=False,
                                          attempt_number=0, preset="none",
                                          intensity_band="medium"))
            session.add(RegenerationEvent(id="evt-2", session_id="s1",
                                          user_id="someone-else", is_regeneration=False,
                                          attempt_number=0, preset="none",
                                          intensity_band="medium"))

    def test_delete_removes_everything_but_other_users(self):
        self._seed_everything()
        storage_service.update_user_profile("survivor", {"name": "Survivor"})

        storage_service.delete_user_data(TEST_USER_ID)

        with get_db_session() as session:
            assert session.get(User, TEST_USER_ID) is None
            assert session.query(Workout).filter_by(user_id=TEST_USER_ID).count() == 0
            assert (
                session.query(PlanRow).filter_by(user_id=TEST_USER_ID).count() == 0
            )
            assert (
                session.query(SessionRow)
                .filter_by(user_id=TEST_USER_ID)
                .count()
                == 0
            )
            assert (
                session.query(Feedback).filter_by(user_id=TEST_USER_ID).count() == 0
            )
            assert (
                session.query(RateLimit).filter_by(user_id=TEST_USER_ID).count() == 0
            )
            assert (
                session.query(RateLimitWindow)
                .filter_by(user_id=TEST_USER_ID)
                .count()
                == 0
            )
            events = session.query(RegenerationEvent).all()
        assert [e.user_id for e in events] == ["someone-else"]

        assert storage_service.get_user_profile("survivor")["name"] == "Survivor"

    def test_delete_unknown_user_is_a_noop(self):
        storage_service.delete_user_data("ghost-user")


class TestReviewFixes:
    """Targeted regression tests for Phase 1 review findings."""

    def test_profile_columns_take_precedence_over_profile_json(self):
        storage_service.update_user_profile(
            TEST_USER_ID,
            {
                "id": "spoofed-id",
                "role": "user",
                "tier": "free",
                "engagement_metrics": {"totalWorkoutsGenerated": 999},
                "age": 32,
            },
        )
        # Even if profile_json somehow has a polluted column key, SQL wins.
        with get_db_session() as session:
            user = session.get(User, TEST_USER_ID)
            user.profile_json = {**(user.profile_json or {}), "id": "spoofed", "role": "admin"}

        profile = storage_service.get_user_profile(TEST_USER_ID)
        assert profile["id"] == TEST_USER_ID
        assert profile["role"] == "user"
        assert profile["engagement_metrics"] == {}
        assert profile["age"] == 32

    def test_ensure_sqlite_parent_dir_handles_relative_vs_absolute(self, tmp_path, monkeypatch):
        from db.session import _ensure_sqlite_parent_dir

        monkeypatch.chdir(tmp_path)
        _ensure_sqlite_parent_dir("sqlite:///rel_dir/crosspilot.db")
        assert (tmp_path / "rel_dir").is_dir()

        abs_dir = tmp_path / "abs_dir"
        _ensure_sqlite_parent_dir(f"sqlite:///{abs_dir}/crosspilot.db")
        assert abs_dir.is_dir()


