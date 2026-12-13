"""
Integration tests for training-plan and regeneration-event storage
(part of services/storage_service, see services/storage_training_plans.py).
"""

from datetime import datetime, timezone

from db.models import (
    RegenerationEvent,
    TrainingPlan as PlanRow,
    TrainingPlanSession as SessionRow,
)
from db.session import get_db_session
from services import storage_service
from tests.test_storage_service import TEST_USER_ID, _plan, _workout




# ---------------------------------------------------------------------------
# Training plans
# ---------------------------------------------------------------------------

class TestTrainingPlanPersistence:
    def test_save_persists_plan_and_sessions(self):
        stored = storage_service.save_training_plan(TEST_USER_ID, _plan())

        assert stored.planId
        assert stored.userId == TEST_USER_ID
        assert stored.createdAt is not None

        with get_db_session() as session:
            plan_row = session.get(PlanRow, stored.planId)
            session_rows = (
                session.query(SessionRow)
                .filter_by(plan_id=stored.planId)
                .all()
            )

        assert plan_row.weeks_total == 2
        assert len(plan_row.weeks_json) == 2
        assert len(session_rows) == 4
        assert session_rows[0].user_id == TEST_USER_ID

    def test_get_training_plan_shape(self):
        stored = storage_service.save_training_plan(TEST_USER_ID, _plan())

        plan = storage_service.get_training_plan(stored.planId)

        assert plan["planId"] == stored.planId
        assert plan["userId"] == TEST_USER_ID
        assert plan["totalSessionsCount"] == 4
        assert plan["completedSessionsCount"] == 0
        assert len(plan["weeks"]) == 2
        assert plan["createdAt"] == stored.createdAt

    def test_get_training_plan_unsafe_id(self):
        assert storage_service.get_training_plan("bad/id") is None

    def test_list_summaries_scoped_and_ordered(self):
        first = storage_service.save_training_plan(TEST_USER_ID, _plan())
        second = storage_service.save_training_plan(TEST_USER_ID, _plan())
        storage_service.save_training_plan("other-user", _plan())

        summaries = storage_service.list_user_training_plans(TEST_USER_ID)

        assert [s["planId"] for s in summaries] == [second.planId, first.planId]
        assert all("weeks" not in s for s in summaries)

    def test_list_sessions_shape(self):
        stored = storage_service.save_training_plan(TEST_USER_ID, _plan())

        sessions = storage_service.list_training_plan_sessions(stored.planId)

        assert sessions[0]["sessionId"] == "w1_d1"
        assert sessions[0]["planId"] == stored.planId
        assert sessions[0]["weekNumber"] == 1
        assert sessions[0]["phase"] == "Base"
        assert sessions[0]["status"] == "pending"

    def test_get_session(self):
        stored = storage_service.save_training_plan(TEST_USER_ID, _plan())

        session_doc = storage_service.get_training_plan_session(
            stored.planId, "w1_d2"
        )

        assert session_doc is not None
        assert session_doc["sessionId"] == "w1_d2"
        assert session_doc["sessionLabel"] == "Zone 2 run"

    def test_get_session_missing(self):
        assert storage_service.get_training_plan_session("unknown", "w1_d1") is None

    def test_count_active_training_plans(self):
        storage_service.save_training_plan(TEST_USER_ID, _plan())
        storage_service.save_training_plan(TEST_USER_ID, _plan())
        storage_service.save_training_plan("other-user", _plan())

        assert storage_service.count_active_training_plans(TEST_USER_ID) == 2


class TestUpdateTrainingPlanSession:
    """The single-transaction session update + plan mirroring contract."""

    def _stored_plan(self):
        return storage_service.save_training_plan(TEST_USER_ID, _plan())

    def test_status_update_mirrors_into_plan(self):
        plan = self._stored_plan()

        merged = storage_service.update_training_plan_session(
            plan.planId, "w1_d2",
            {"status": "completed", "perceivedDifficulty": "too_hard",
             "notes": "Felt heavy", "completedAt": "2026-12-01T10:00:00"},
        )

        assert merged is not None
        assert merged["status"] == "completed"
        assert merged["perceivedDifficulty"] == "too_hard"
        assert merged["notes"] == "Felt heavy"
        assert merged["completedAt"] == "2026-12-01T10:00:00"
        assert merged["completedSessionsCount"] == 1
        assert merged["totalSessionsCount"] == 4

        plan_doc = storage_service.get_training_plan(plan.planId)
        briefs = [
            brief for week in plan_doc["weeks"] for brief in week["sessions"]
        ]
        mirrored = next(b for b in briefs if b["sessionId"] == "w1_d2")
        assert mirrored["status"] == "completed"
        assert mirrored["perceivedDifficulty"] == "too_hard"
        assert mirrored["notes"] == "Felt heavy"
        assert mirrored["completedAt"] == "2026-12-01T10:00:00"

        with get_db_session() as session:
            row = session.get(
                SessionRow, (plan.planId, "w1_d2")
            )
        assert row.status == "completed"
        assert row.completed_at == "2026-12-01T10:00:00"

    def test_move_out_of_completed_clears_and_recomputes(self):
        plan = self._stored_plan()
        storage_service.update_training_plan_session(
            plan.planId, "w1_d1", {"status": "completed"}
        )
        storage_service.update_training_plan_session(
            plan.planId, "w1_d2", {"status": "completed"}
        )
        assert storage_service.get_training_plan(plan.planId)[
            "completedSessionsCount"
        ] == 2

        storage_service.update_training_plan_session(
            plan.planId, "w1_d2",
            {"status": "skipped", "completedAt": None},
        )

        plan_doc = storage_service.get_training_plan(plan.planId)
        assert plan_doc["completedSessionsCount"] == 1

    def test_workout_cached_on_session_only(self):
        plan = self._stored_plan()
        workout = _workout("Session WOD").model_dump(mode="json")

        merged = storage_service.update_training_plan_session(
            plan.planId, "w1_d1",
            {"workout": workout, "hasWorkout": True, "status": "generated"},
        )

        assert merged["hasWorkout"] is True
        assert merged["workout"]["title"] == "Session WOD"

        plan_doc = storage_service.get_training_plan(plan.planId)
        briefs = [
            brief for week in plan_doc["weeks"] for brief in week["sessions"]
        ]
        mirrored = next(b for b in briefs if b["sessionId"] == "w1_d1")
        assert mirrored["hasWorkout"] is True
        assert "workout" not in mirrored  # workout payload never bloats the plan

    def test_missing_session_returns_none(self):
        plan = self._stored_plan()
        assert storage_service.update_training_plan_session(
            plan.planId, "w9_d9", {"status": "completed"}
        ) is None

    def test_unsafe_ids_return_none(self):
        assert storage_service.update_training_plan_session(
            "bad/id", "w1_d1", {"status": "completed"}
        ) is None
        assert storage_service.update_training_plan_session(
            "plan-1", "bad/id", {"status": "completed"}
        ) is None


class TestDeleteTrainingPlan:
    def test_delete_cascades_sessions(self):
        stored = storage_service.save_training_plan(TEST_USER_ID, _plan())

        assert storage_service.delete_training_plan(stored.planId) is True

        with get_db_session() as session:
            assert session.get(PlanRow, stored.planId) is None
            assert (
                session.query(SessionRow)
                .filter_by(plan_id=stored.planId)
                .count()
                == 0
            )

    def test_unsafe_id_returns_false(self):
        assert storage_service.delete_training_plan("bad/id") is False


# ---------------------------------------------------------------------------
# Regeneration events
# ---------------------------------------------------------------------------

class TestRegenerationEvents:
    def test_list_by_session(self):
        with get_db_session() as session:
            session.add(RegenerationEvent(
                id="evt-a", session_id="sess-1", user_id=TEST_USER_ID,
                is_regeneration=False, attempt_number=0,
                preset="running", intensity_band="medium",
                created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            ))
            session.add(RegenerationEvent(
                id="evt-b", session_id="sess-1", user_id="other-user",
                is_regeneration=True, attempt_number=1,
                preset="running", intensity_band="high",
                created_at=datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc),
            ))
            session.add(RegenerationEvent(
                id="evt-c", session_id="sess-2", user_id=TEST_USER_ID,
                is_regeneration=False, attempt_number=0,
                preset="none", intensity_band="low",
            ))

        events = storage_service.list_regeneration_events_by_session("sess-1")

        assert len(events) == 2
        assert all(e["sessionId"] == "sess-1" for e in events)
        assert events[0]["userId"] == TEST_USER_ID
        assert events[0]["isRegeneration"] is False
        assert events[0]["attemptNumber"] == 0
        assert events[0]["intensityBand"] == "medium"
        assert events[1]["userId"] == "other-user"

    def test_empty_session_returns_empty_list(self):
        assert storage_service.list_regeneration_events_by_session("nope") == []
