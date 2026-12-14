"""Concurrency and migration tests for the atomic generation limits (issue #25).

Covered here:

* ``services.storage_training_plans.reserve_regeneration_attempt`` allocates
  attempt numbers 1 then 2 and returns ``None`` once the cap is reached.
* Concurrent ``POST /api/workouts/regenerate`` calls for one ``sessionId``
  never exceed two successful generations; the extra request gets a 429.
* A failed AI call releases the reservation, so the cap is not burned.
* Concurrent ``POST /api/training-plan/generate`` calls by a free-tier athlete
  create at most one active plan; the loser gets a 409.
* Alembic migration ``0006`` upgrades, downgrades and re-upgrades cleanly on
  SQLite, deduplicating pre-existing duplicate regeneration rows.

These tests deliberately use the *real* storage layer (no ``mock_storage``)
against the file-backed SQLite test database, because the point is to exercise
the database constraints and locks rather than the route mocks.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import pytest
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from db.session import engine, get_db_session
from db.models import RegenerationEvent
from models.workout import GeneratedWorkout, TimerConfig
from services import storage_training_plans


TEST_USER_ID = "test-user-123"  # matches the conftest auth override
SESSION_ID = "atomic-limits-session"

REGEN_PAYLOAD = {
    "sessionId": SESSION_ID,
    "preset": "hyrox_simulation",
    "structure": "AMRAP",
    "intensity": 7,
    "duration": 30,
    "equipment": ["Row", "SkiErg"],
    "numberOfAthletes": 1,
}


@pytest.fixture
def existing_profile():
    """Create the caller's profile row up front.

    Concurrent first-ever ``/profile`` creation is a separate, pre-existing
    race; these tests isolate the limit enforcement, so the row already exists.
    """
    from services import storage_service

    storage_service.update_user_profile(
        TEST_USER_ID, {"name": "Atomic Athlete", "tier": "free"}
    )


def _sample_workout() -> GeneratedWorkout:
    return GeneratedWorkout(
        title="Atomic AMRAP",
        markdownContent="## Main\n- 10 burpees",
        timerConfig=TimerConfig(type="AMRAP", durationMinutes=20),
        coachNotes="Keep moving.",
    )


def _regen_rows() -> list[RegenerationEvent]:
    with get_db_session() as session:
        return session.query(RegenerationEvent).all()


def _count_active_plans() -> int:
    with get_db_session() as session:
        return (
            session.query(storage_training_plans.TrainingPlan)
            .filter(
                storage_training_plans.TrainingPlan.user_id == TEST_USER_ID,
                storage_training_plans.TrainingPlan.status == "active",
            )
            .count()
        )


# ---------------------------------------------------------------------------
# Storage-level reservation
# ---------------------------------------------------------------------------

class TestReserveRegenerationAttempt:
    def test_allocates_one_then_two_then_rejects(self):
        assert storage_training_plans.reserve_regeneration_attempt(
            session_id=SESSION_ID, user_id=TEST_USER_ID, preset="running", intensity=2
        ) == 1
        assert storage_training_plans.reserve_regeneration_attempt(
            session_id=SESSION_ID, user_id=TEST_USER_ID, preset="running", intensity=8
        ) == 2
        assert storage_training_plans.reserve_regeneration_attempt(
            session_id=SESSION_ID, user_id=TEST_USER_ID, preset="running", intensity=5
        ) is None

        rows = _regen_rows()
        assert {row.attempt_number for row in rows} == {1, 2}
        assert all(row.is_regeneration for row in rows)

    def test_attempt_numbers_are_scoped_per_session(self):
        assert storage_training_plans.reserve_regeneration_attempt(
            session_id="session-a", user_id=TEST_USER_ID, preset=None, intensity=5
        ) == 1
        assert storage_training_plans.reserve_regeneration_attempt(
            session_id="session-b", user_id=TEST_USER_ID, preset=None, intensity=5
        ) == 1

    def test_release_frees_the_attempt(self):
        assert storage_training_plans.reserve_regeneration_attempt(
            session_id=SESSION_ID, user_id=TEST_USER_ID, preset=None, intensity=5
        ) == 1

        storage_training_plans.release_regeneration_attempt(
            session_id=SESSION_ID, user_id=TEST_USER_ID, attempt_number=1
        )

        assert _regen_rows() == []
        assert storage_training_plans.reserve_regeneration_attempt(
            session_id=SESSION_ID, user_id=TEST_USER_ID, preset=None, intensity=5
        ) == 1


# ---------------------------------------------------------------------------
# Concurrent regeneration against the real route + database
# ---------------------------------------------------------------------------

class TestConcurrentRegeneration:
    async def test_concurrent_regenerations_never_exceed_two(
        self, override_auth, existing_profile
    ):
        from httpx import ASGITransport, AsyncClient
        from main import app

        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            return_value=_sample_workout(),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                responses = await asyncio.gather(
                    *[
                        client.post("/api/workouts/regenerate", json=REGEN_PAYLOAD)
                        for _ in range(3)
                    ]
                )

        statuses = sorted(response.status_code for response in responses)
        assert statuses == [200, 200, 429]
        rejected = [r for r in responses if r.status_code == 429]
        assert (
            rejected[0].json()["detail"]["error_code"]
            == "regeneration_limit_exceeded"
        )

        rows = _regen_rows()
        assert len(rows) == 2
        assert {row.attempt_number for row in rows} == {1, 2}

    async def test_ai_failure_releases_the_reservation(
        self, override_auth, existing_profile
    ):
        from httpx import ASGITransport, AsyncClient
        from main import app
        from services.ai_client import AITimeoutError

        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            side_effect=AITimeoutError("timed out"),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                failed = await client.post("/api/workouts/regenerate", json=REGEN_PAYLOAD)

        assert failed.status_code == 504
        assert _regen_rows() == []

        # The failed attempt did not burn the cap: a retry still succeeds.
        with patch(
            "api.routes.workouts.generate_custom_workout",
            new_callable=AsyncMock,
            return_value=_sample_workout(),
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                retried = await client.post(
                    "/api/workouts/regenerate", json=REGEN_PAYLOAD
                )

        assert retried.status_code == 200
        assert [row.attempt_number for row in _regen_rows()] == [1]


# ---------------------------------------------------------------------------
# Concurrent active-plan creation against the real route + database
# ---------------------------------------------------------------------------

def _weeks_payload(weeks: int = 2, days: int = 2) -> list:
    from services.training_plan_service import parse_training_plan_skeleton

    raw = {
        "weeks": [
            {
                "phase": "Base",
                "theme": f"Week {week}",
                "sessions": [
                    {
                        "focus": f"Session {day}",
                        "targetDurationMinutes": 45,
                        "intensity": "Moderate",
                        "briefDescription": "Brief.",
                    }
                    for day in range(1, days + 1)
                ],
            }
            for week in range(1, weeks + 1)
        ]
    }
    return parse_training_plan_skeleton(
        raw, weeks_total=weeks, training_days_per_week=days
    )


class TestConcurrentPlanGeneration:
    async def test_concurrent_generation_creates_one_active_plan(
        self, override_auth, existing_profile, saas_rate_limits
    ):
        from httpx import ASGITransport, AsyncClient
        from main import app

        weeks = _weeks_payload()

        async def _fake_skeleton(**_kwargs):
            return weeks

        with patch(
            "api.routes.training_plans.generate_training_plan_skeleton",
            new_callable=AsyncMock,
            side_effect=_fake_skeleton,
        ):
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                responses = await asyncio.gather(
                    *[
                        client.post(
                            "/api/training-plan/generate",
                            json={
                                "goal": "Sub-90 Hyrox",
                                "weeksTotal": 2,
                                "trainingDaysPerWeek": 2,
                            },
                        )
                        for _ in range(2)
                    ]
                )

        statuses = sorted(response.status_code for response in responses)
        assert statuses == [200, 409]
        rejected = [r for r in responses if r.status_code == 409]
        assert rejected[0].json()["detail"]["error_code"] == "active_plan_limit_reached"
        assert _count_active_plans() == 1


# ---------------------------------------------------------------------------
# Alembic migration 0006
# ---------------------------------------------------------------------------

class TestMigration0006:
    def _config(self, backend_dir: Path, db_url: str):
        from alembic.config import Config

        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))
        return cfg

    def test_upgrade_downgrade_upgrade_on_sqlite(self, tmp_path, monkeypatch):
        from alembic import command

        backend_dir = Path(__file__).resolve().parent.parent
        db_url = f"sqlite:///{tmp_path / 'migration-0006.db'}"
        monkeypatch.setenv("DATABASE_URL", db_url)
        cfg = self._config(backend_dir, db_url)

        def _indexes() -> set[str]:
            migration_engine = create_engine(db_url)
            try:
                return {
                    index["name"]
                    for index in inspect(migration_engine).get_indexes(
                        "regeneration_events"
                    )
                }
            finally:
                migration_engine.dispose()

        command.upgrade(cfg, "0006")
        assert "uq_regeneration_events_session_attempt" in _indexes()

        command.downgrade(cfg, "0005")
        assert "uq_regeneration_events_session_attempt" not in _indexes()

        command.upgrade(cfg, "0006")
        assert "uq_regeneration_events_session_attempt" in _indexes()

    def test_upgrade_deduplicates_existing_regeneration_rows(
        self, tmp_path, monkeypatch
    ):
        from alembic import command

        backend_dir = Path(__file__).resolve().parent.parent
        db_url = f"sqlite:///{tmp_path / 'migration-0006-dedup.db'}"
        monkeypatch.setenv("DATABASE_URL", db_url)
        cfg = self._config(backend_dir, db_url)

        command.upgrade(cfg, "0005")

        migration_engine = create_engine(db_url)
        try:
            with migration_engine.begin() as connection:
                for index in range(3):
                    connection.execute(
                        text(
                            "INSERT INTO regeneration_events "
                            "(id, session_id, user_id, is_regeneration, "
                            " attempt_number, preset, intensity_band, created_at) "
                            "VALUES (:id, :session, :user, 1, 1, 'none', 'low', "
                            "        :created_at)"
                        ),
                        {
                            "id": f"dup-{index}",
                            "session": SESSION_ID,
                            "user": TEST_USER_ID,
                            "created_at": datetime.now(timezone.utc),
                        },
                    )
                # Initial generations are excluded from the unique index.
                connection.execute(
                    text(
                        "INSERT INTO regeneration_events "
                        "(id, session_id, user_id, is_regeneration, "
                        " attempt_number, preset, intensity_band, created_at) "
                        "VALUES ('initial-1', :session, :user, 0, 0, 'none', 'low', "
                        "        :created_at)"
                    ),
                    {
                        "session": SESSION_ID,
                        "user": TEST_USER_ID,
                        "created_at": datetime.now(timezone.utc),
                    },
                )
        finally:
            migration_engine.dispose()

        command.upgrade(cfg, "head")

        migration_engine = create_engine(db_url)
        try:
            with migration_engine.connect() as connection:
                regen_count = connection.execute(
                    text(
                        "SELECT COUNT(*) FROM regeneration_events "
                        "WHERE is_regeneration = 1"
                    )
                ).scalar_one()
                initial_count = connection.execute(
                    text(
                        "SELECT COUNT(*) FROM regeneration_events "
                        "WHERE is_regeneration = 0"
                    )
                ).scalar_one()
            assert regen_count == 1
            assert initial_count == 1

            # The unique index now rejects a second regeneration attempt 1.
            with pytest.raises(IntegrityError):
                with migration_engine.begin() as connection:
                    connection.execute(
                        text(
                            "INSERT INTO regeneration_events "
                            "(id, session_id, user_id, is_regeneration, "
                            " attempt_number, preset, intensity_band, created_at) "
                            "VALUES ('dup-late', :session, :user, 1, 1, 'none', "
                            "        'low', :created_at)"
                        ),
                        {
                            "session": SESSION_ID,
                            "user": TEST_USER_ID,
                            "created_at": datetime.now(timezone.utc),
                        },
                    )
        finally:
            migration_engine.dispose()
