"""SQLAlchemy-backed training plan storage (part of storage_service).

Mirrors the pre-migration layout of the training plan storage:

* ``training_plans`` rows hold the plan metadata plus the macrocycle
  skeleton in ``weeks_json`` (the plan document remains the source of truth
  for reads).
* ``training_plan_sessions`` rows mirror each session brief so a single
  session can be updated later without rewriting the whole plan.
* ``regeneration_events`` rows are queried by session id for regeneration
  attempt counting.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.attributes import flag_modified

from config import get_settings
from db.models import RegenerationEvent, TrainingPlan, TrainingPlanSession, User
from db.session import get_db_session
from services.analytics_service import intensity_band
from services.storage_helpers import ensure_user_exists, iso_utc
from models.training_plan import TrainingPlan as TrainingPlanModel

logger = logging.getLogger(__name__)

TRAINING_PLAN_STATUS_ACTIVE = "active"
DEFAULT_TRAINING_PLANS_LIST_LIMIT = 50
MAX_TRAINING_PLANS_LIST_LIMIT = 100

# Product caps enforced inside the write transaction (issue #25).
MAX_REGENERATIONS_PER_SESSION = 2
FREE_TIER_ACTIVE_PLAN_LIMIT = 1
UNLIMITED_PLAN_TIERS = frozenset({"premium", "elite"})


class ActivePlanLimitReached(Exception):
    """Raised when a free-tier athlete already holds an active plan.

    Raised from inside the plan-insertion transaction so callers must map it
    to HTTP 409 ``active_plan_limit_reached`` instead of a generic 500.
    """


# Keys mirrored from a session update back into the parent plan brief. The
# full generated workout stays on the session row only, so the plan never
# bloats with per-session workout payloads.
_MIRRORED_SESSION_KEYS = (
    "status",
    "perceivedDifficulty",
    "notes",
    "completedAt",
    "hasWorkout",
)

# camelCase API key -> session row column
_SESSION_COLUMN_MAP = {
    "status": "status",
    "perceivedDifficulty": "perceived_difficulty",
    "notes": "notes",
    "completedAt": "completed_at",
    "hasWorkout": "has_workout",
    "workout": "workout_json",
}


def is_safe_document_id(value: object) -> bool:
    """Return True when the value can be used as a storage identifier."""
    return bool(value) and isinstance(value, str) and "/" not in value and len(value) <= 1500


def _iso_timestamp(value: object) -> Optional[str]:
    """Normalise a datetime or ISO string into an ISO string."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        return iso_utc(value)
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        return isoformat()
    logger.warning("Unexpected timestamp type %s in training plan", type(value))
    return str(value)


def _session_to_dict(session_row: TrainingPlanSession) -> dict:
    """Serialize a session row into the Firestore-era document shape."""
    return {
        "sessionId": session_row.session_id,
        "planId": session_row.plan_id,
        "userId": session_row.user_id,
        "week": session_row.week_number,
        "weekNumber": session_row.week_number,
        "day": session_row.day,
        "phase": session_row.phase,
        "sessionLabel": session_row.session_label,
        "focus": session_row.focus,
        "targetDurationMinutes": session_row.target_duration_minutes,
        "intensity": session_row.intensity,
        "briefDescription": session_row.brief_description,
        "status": session_row.status,
        "perceivedDifficulty": session_row.perceived_difficulty,
        "notes": session_row.notes,
        "completedAt": session_row.completed_at,
        "hasWorkout": session_row.has_workout,
        "workout": session_row.workout_json,
    }


def _plan_to_dict(plan_row: TrainingPlan) -> dict:
    """Serialize a plan row into the Firestore-era document shape."""
    return {
        "planId": plan_row.id,
        "userId": plan_row.user_id,
        "goal": plan_row.goal,
        "targetDate": plan_row.target_date,
        "weeksTotal": plan_row.weeks_total,
        "trainingDaysPerWeek": plan_row.training_days_per_week,
        "status": plan_row.status,
        "createdAt": _iso_timestamp(plan_row.created_at),
        "completedSessionsCount": plan_row.completed_sessions_count,
        "totalSessionsCount": plan_row.total_sessions_count,
        "weeks": plan_row.weeks_json or [],
    }


# ---------------------------------------------------------------------------
# Write path
# ---------------------------------------------------------------------------

def _begin_sqlite_write_transaction(session) -> None:
    """Acquire SQLite's write lock before the active-plan count is read.

    SQLite has no row-level locking, so ``BEGIN IMMEDIATE`` takes the
    database write lock up front. Concurrent plan insertions are then
    serialized: each one re-checks the active count after the previous
    writer committed, and the loser of the race sees the winning plan.

    Must be the first statement on the session (SQLite rejects a nested
    ``BEGIN``); PostgreSQL uses a row lock instead, see
    :func:`_lock_user_row`.
    """
    if session.get_bind().dialect.name == "sqlite":
        session.execute(text("BEGIN IMMEDIATE"))


def _lock_user_row(session, user_id: str) -> None:
    """Lock the owner row so concurrent plan insertions serialize.

    On PostgreSQL the lock blocks a second writer until the first commits;
    on SQLite ``BEGIN IMMEDIATE`` already serialized the whole transaction.
    """
    if session.get_bind().dialect.name != "sqlite":
        session.execute(select(User.id).where(User.id == user_id).with_for_update())


def _enforce_active_plan_limit_locked(session, user_id: str) -> None:
    """Re-check the free-tier active-plan cap inside the write transaction.

    The route also pre-checks before the (slow) AI generation call to fail
    fast. This second check runs under the writer lock, so two concurrent
    plan creations cannot both observe zero active plans.

    Args:
        session: Open session owning the insertion transaction.
        user_id: Owner of the plan about to be inserted.

    Raises:
        ActivePlanLimitReached: When a free-tier athlete already has an
            active plan. Premium/elite tiers are exempt.
    """
    _lock_user_row(session, user_id)
    user_row = session.get(User, user_id)
    tier = (getattr(user_row, "tier", None) or "free").lower()
    if tier in UNLIMITED_PLAN_TIERS:
        return

    active = int(
        session.query(TrainingPlan)
        .filter(
            TrainingPlan.user_id == user_id,
            TrainingPlan.status == TRAINING_PLAN_STATUS_ACTIVE,
        )
        .count()
    )
    if active >= FREE_TIER_ACTIVE_PLAN_LIMIT:
        raise ActivePlanLimitReached(
            f"User {user_id} already holds {active} active training plan(s)"
        )


def save_training_plan(user_id: str, plan: TrainingPlanModel) -> TrainingPlanModel:
    """Persist a plan skeleton plus one mirrored session row per brief.

    The free-tier active-plan cap is enforced atomically here, in the same
    transaction as the insert (issue #25). It is skipped when
    ``ENABLE_RATE_LIMITS`` is false (self-hosted mode, no plan cap).

    Args:
        user_id: Authenticated owner of the plan.
        plan: Plan to store. ``planId``/``createdAt`` are assigned here.

    Returns:
        The stored plan, with its generated ``planId`` and ISO ``createdAt``.

    Raises:
        ActivePlanLimitReached: When a free-tier athlete already has an
            active plan (map to HTTP 409).
    """
    plan_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc)
    stored = plan.model_copy(
        update={
            "planId": plan_id,
            "userId": user_id,
            "createdAt": created_at.isoformat(),
        }
    )

    with get_db_session() as session:
        enforce_active_limit = get_settings().enable_rate_limits
        if enforce_active_limit:
            # Must run before any other statement on this session.
            _begin_sqlite_write_transaction(session)
        ensure_user_exists(session, user_id)
        if enforce_active_limit:
            _enforce_active_plan_limit_locked(session, user_id)
        session.add(
            TrainingPlan(
                id=plan_id,
                user_id=user_id,
                goal=stored.goal,
                target_date=stored.targetDate,
                weeks_total=stored.weeksTotal,
                training_days_per_week=stored.trainingDaysPerWeek,
                status=stored.status,
                completed_sessions_count=stored.completedSessionsCount,
                total_sessions_count=stored.totalSessionsCount,
                weeks_json=[week.model_dump(mode="json") for week in stored.weeks],
                created_at=created_at,
            )
        )
        for week in stored.weeks:
            for brief in week.sessions:
                session.add(
                    TrainingPlanSession(
                        plan_id=plan_id,
                        session_id=brief.sessionId,
                        user_id=user_id,
                        week_number=week.weekNumber,
                        day=brief.day,
                        phase=week.phase,
                        session_label=brief.sessionLabel,
                        focus=brief.focus,
                        target_duration_minutes=brief.targetDurationMinutes,
                        intensity=brief.intensity,
                        brief_description=brief.briefDescription,
                        status=brief.status,
                        perceived_difficulty=brief.perceivedDifficulty,
                        notes=brief.notes,
                        completed_at=brief.completedAt,
                        has_workout=brief.hasWorkout,
                        workout_json=None,
                    )
                )
    return stored


# ---------------------------------------------------------------------------
# Read path
# ---------------------------------------------------------------------------

def get_training_plan(plan_id: str) -> Optional[dict]:
    """Return a stored plan document, or None when it does not exist."""
    if not is_safe_document_id(plan_id):
        return None
    with get_db_session() as session:
        row = session.get(TrainingPlan, plan_id)
        if row is None:
            return None
        return _plan_to_dict(row)


def list_user_training_plans(
    user_id: str, limit: int = DEFAULT_TRAINING_PLANS_LIST_LIMIT
) -> list[dict]:
    """Return the caller's plan summaries, newest first."""
    safe_limit = max(1, min(MAX_TRAINING_PLANS_LIST_LIMIT, int(limit)))
    with get_db_session() as session:
        rows = (
            session.query(TrainingPlan)
            .filter(TrainingPlan.user_id == user_id)
            .order_by(TrainingPlan.created_at.desc())
            .limit(safe_limit)
            .all()
        )
        summaries = []
        for row in rows:
            document = _plan_to_dict(row)
            summaries.append(
                {
                    "planId": document["planId"],
                    "goal": document["goal"],
                    "targetDate": document["targetDate"],
                    "weeksTotal": document["weeksTotal"],
                    "trainingDaysPerWeek": document["trainingDaysPerWeek"],
                    "status": document["status"],
                    "createdAt": document["createdAt"],
                    "completedSessionsCount": document["completedSessionsCount"],
                    "totalSessionsCount": document["totalSessionsCount"],
                }
            )
        return summaries


def list_training_plan_sessions(plan_id: str) -> list[dict]:
    """Return the mirrored session rows of a plan (empty when none)."""
    if not is_safe_document_id(plan_id):
        return []
    with get_db_session() as session:
        rows = (
            session.query(TrainingPlanSession)
            .filter(TrainingPlanSession.plan_id == plan_id)
            .order_by(TrainingPlanSession.week_number, TrainingPlanSession.day)
            .all()
        )
        return [_session_to_dict(row) for row in rows]


def get_training_plan_session(plan_id: str, session_id: str) -> Optional[dict]:
    """Return one mirrored session document, or None when it does not exist."""
    if not is_safe_document_id(plan_id) or not is_safe_document_id(session_id):
        return None
    with get_db_session() as session:
        row = session.get(TrainingPlanSession, (plan_id, session_id))
        if row is None:
            return None
        return _session_to_dict(row)


# ---------------------------------------------------------------------------
# Single-transaction session update with plan mirroring
# ---------------------------------------------------------------------------

def update_training_plan_session(
    plan_id: str,
    session_id: str,
    updates: dict,
) -> Optional[dict]:
    """Update one session and its mirrored brief inside the plan document.

    Runs in a single DB transaction: applies ``updates`` to the
    ``training_plan_sessions`` row, mirrors ``_MIRRORED_SESSION_KEYS`` into
    ``training_plans.weeks_json`` (via ``flag_modified``), recomputes
    ``completedSessionsCount`` on the plan and returns the merged session
    document with plan counts.

    Args:
        plan_id: Plan id.
        session_id: Session id (e.g. ``w1_d2``).
        updates: camelCase field/value pairs to set on the session document.

    Returns:
        The merged session document plus ``completedSessionsCount`` and
        ``totalSessionsCount``, or None when the session does not exist.
    """
    if not is_safe_document_id(plan_id) or not is_safe_document_id(session_id):
        return None

    with get_db_session() as session:
        # Serialize concurrent session updates on the same plan before any
        # read: on SQLite, take the write lock with a no-op UPDATE BEFORE any
        # SELECT so a deferred WAL transaction cannot fail its read->write
        # lock upgrade or read a stale snapshot; on PostgreSQL, ``FOR UPDATE``
        # locks the row.
        if session.bind.dialect.name == "sqlite":
            lock_result = session.execute(
                text(
                    "UPDATE training_plans SET completed_sessions_count = "
                    "completed_sessions_count WHERE id = :pid"
                ),
                {"pid": plan_id},
            )
            if not lock_result.rowcount:
                return None
        plan_row = session.get(TrainingPlan, plan_id, with_for_update=True)
        if plan_row is None:
            return None

        session_row = session.get(TrainingPlanSession, (plan_id, session_id))
        if session_row is None:
            return None

        # 1. Apply updates to the session row. Only mapped columns are
        #    applied; unmapped keys would otherwise be silently dropped
        #    from both storage and the response (current routes never
        #    send any), mirroring the mapped keys back into the plan.
        applied: dict = {}
        for key, value in updates.items():
            column = _SESSION_COLUMN_MAP.get(key)
            if column is not None:
                setattr(session_row, column, value)
                applied[key] = value

        # 2. Mirror brief fields into the plan skeleton (in place +
        #    flag_modified so SQLAlchemy persists the mutated JSON).
        weeks = plan_row.weeks_json or []
        mirrored = {key: updates[key] for key in _MIRRORED_SESSION_KEYS if key in updates}
        for week in weeks:
            if not isinstance(week, dict):
                continue
            for brief in week.get("sessions") or []:
                if isinstance(brief, dict) and brief.get("sessionId") == session_id:
                    brief.update(mirrored)
        plan_row.weeks_json = weeks
        flag_modified(plan_row, "weeks_json")

        # 3. Recompute the completed counter from the mirrored skeleton.
        completed = sum(
            1
            for week in weeks
            if isinstance(week, dict)
            for brief in week.get("sessions") or []
            if isinstance(brief, dict) and brief.get("status") == "completed"
        )
        plan_row.completed_sessions_count = completed

        # 4. Single commit (get_db_session commits on exit).

        merged = _session_to_dict(session_row)
        merged.update(applied)
        merged["sessionId"] = session_row.session_id or session_id
        merged["planId"] = session_row.plan_id or plan_id
        merged["completedSessionsCount"] = completed
        merged["totalSessionsCount"] = plan_row.total_sessions_count
        return merged


def count_active_training_plans(user_id: str) -> int:
    """Count the caller's plans whose status is ``active``."""
    with get_db_session() as session:
        return int(
            session.query(TrainingPlan)
            .filter(
                TrainingPlan.user_id == user_id,
                TrainingPlan.status == TRAINING_PLAN_STATUS_ACTIVE,
            )
            .count()
        )


def delete_training_plan(plan_id: str) -> bool:
    """Delete a plan and its mirrored sessions (FK cascade).

    Args:
        plan_id: Plan id.

    Returns:
        False when the id cannot be a storage identifier, True otherwise.
    """
    if not is_safe_document_id(plan_id):
        return False
    with get_db_session() as session:
        row = session.get(TrainingPlan, plan_id)
        if row is not None:
            session.delete(row)
    return True


# ---------------------------------------------------------------------------
# Regeneration events
# ---------------------------------------------------------------------------

def list_regeneration_events_by_session(session_id: str) -> list[dict]:
    """Return the regeneration events of one client-generated session.

    Args:
        session_id: Client UUID grouping an initial generation and re-rolls.

    Returns:
        Plain dicts (``sessionId``, ``userId``, ``isRegeneration``,
        ``attemptNumber``, ``preset``, ``intensityBand``, ``createdAt``).
    """
    if not isinstance(session_id, str) or not session_id:
        return []
    with get_db_session() as session:
        rows = (
            session.query(RegenerationEvent)
            .filter(RegenerationEvent.session_id == session_id)
            .all()
        )
        return [
            {
                "sessionId": row.session_id,
                "userId": row.user_id,
                "isRegeneration": row.is_regeneration,
                "attemptNumber": row.attempt_number,
                "preset": row.preset,
                "intensityBand": row.intensity_band,
                "createdAt": _iso_timestamp(row.created_at),
            }
            for row in rows
        ]


def reserve_regeneration_attempt(
    *,
    session_id: str,
    user_id: str,
    preset: Optional[str],
    intensity: int,
) -> Optional[int]:
    """Atomically reserve the next regeneration attempt for a session.

    The cap is enforced by inserting the analytics row *before* the AI call,
    under the partial unique index
    ``uq_regeneration_events_session_attempt`` on
    ``(session_id, user_id, attempt_number)`` (regenerations only). A
    concurrent request that loses the insert race retries the next attempt
    number, so the allocation order is decided by the database rather than by
    a racy count read.

    The row is written with the request's preset/intensity band so it doubles
    as the analytics event once the generation succeeds. Callers must call
    :func:`release_regeneration_attempt` when the AI call or quota check
    fails, so a failed regeneration does not burn the cap.

    Args:
        session_id: Client UUID grouping an initial generation and re-rolls.
        user_id: Authenticated owner of the session.
        preset: Training preset id, or None.
        intensity: Raw 0-10 intensity value from the request.

    Returns:
        The reserved attempt number (1 or 2), or ``None`` when the session
        already used all ``MAX_REGENERATIONS_PER_SESSION`` attempts.
    """
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("session_id is required to reserve a regeneration")

    preset_key = preset or "none"
    band = intensity_band(intensity)

    with get_db_session() as session:
        for attempt in range(1, MAX_REGENERATIONS_PER_SESSION + 1):
            try:
                with session.begin_nested():
                    session.add(
                        RegenerationEvent(
                            id=uuid.uuid4().hex,
                            session_id=session_id,
                            user_id=user_id,
                            is_regeneration=True,
                            attempt_number=attempt,
                            preset=preset_key,
                            intensity_band=band,
                            created_at=datetime.now(timezone.utc),
                        )
                    )
                    session.flush()
                return attempt
            except IntegrityError:
                # Another request reserved this attempt first; try the next.
                continue
        return None


def release_regeneration_attempt(
    *, session_id: str, user_id: str, attempt_number: int
) -> None:
    """Delete a reservation whose generation did not complete.

    Called when the weekly quota rejects the request or the AI call fails, so
    an unsuccessful regeneration does not consume one of the two allowed
    attempts. Safe to call more than once (delete of a missing row is a noop).
    """
    if not isinstance(session_id, str) or not session_id:
        return
    with get_db_session() as session:
        (
            session.query(RegenerationEvent)
            .filter(
                RegenerationEvent.session_id == session_id,
                RegenerationEvent.user_id == user_id,
                RegenerationEvent.is_regeneration.is_(True),
                RegenerationEvent.attempt_number == attempt_number,
            )
            .delete(synchronize_session=False)
        )


