from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from models.workout import GeneratedWorkout

# A macrocycle must be long enough to contain at least one build phase and
# short enough that a single Gemini skeleton call stays inside the billed
# output ceiling (12 weeks x 7 days = 84 session briefs).
MIN_PLAN_WEEKS = 2
MAX_PLAN_WEEKS = 12

MAX_PLAN_GOAL_CHARS = 200
MAX_PLAN_NOTES_CHARS = 500
MAX_SESSION_FOCUS_CHARS = 80
MAX_SESSION_INTENSITY_CHARS = 40
MAX_SESSION_BRIEF_CHARS = 220
MAX_SESSION_LABEL_CHARS = 140
MAX_WEEK_PHASE_CHARS = 40
MAX_WEEK_THEME_CHARS = 120
MAX_SESSION_NOTES_CHARS = 500

MIN_SESSION_DURATION_MINUTES = 10
MAX_SESSION_DURATION_MINUTES = 180

SessionStatus = Literal["pending", "generated", "completed", "skipped"]
PerceivedDifficulty = Literal["too_easy", "just_right", "too_hard"]
PlanStatus = Literal["active", "completed", "archived"]


def _parse_iso_date(value: str) -> date:
    """Parse an ISO-8601 date (or datetime) string into a calendar date.

    Accepts ``YYYY-MM-DD`` as well as full ISO timestamps, including a
    trailing ``Z`` which ``datetime.fromisoformat`` rejects before Python 3.11
    handles it inconsistently.
    """
    text = value.strip()
    if not text:
        raise ValueError("targetDate must not be empty")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError as exc:
        raise ValueError("targetDate must be an ISO-8601 date (YYYY-MM-DD)") from exc


def weeks_until(target_date: str, *, today: Optional[date] = None) -> int:
    """Return the whole number of weeks between today and ``target_date``.

    Args:
        target_date: ISO-8601 date string in the future.
        today: Optional reference date (defaults to the current UTC date).

    Returns:
        The number of weeks, rounded up, so a partially covered week still
        counts as a training week.

    Raises:
        ValueError: If the date is malformed or not in the future.
    """
    parsed = _parse_iso_date(target_date)
    reference = today or datetime.now(timezone.utc).date()
    days = (parsed - reference).days
    if days <= 0:
        raise ValueError("targetDate must be in the future")
    return math.ceil(days / 7)


class TrainingPlanGenerateRequest(BaseModel):
    """Request body for ``POST /api/training-plan/generate``.

    Either ``weeksTotal`` or a future ``targetDate`` must be supplied. A
    ``targetDate`` must resolve to between :data:`MIN_PLAN_WEEKS` and
    :data:`MAX_PLAN_WEEKS` weeks so the generated macrocycle stays inside the
    supported range. When both are supplied, ``weeksTotal`` wins: it is the
    explicit plan length, ``targetDate`` is only used to anchor the taper.
    """

    goal: str = Field(
        ...,
        min_length=1,
        max_length=MAX_PLAN_GOAL_CHARS,
        description="Training goal, e.g. 'Sub-90 Hyrox finish'.",
    )
    weeksTotal: Optional[int] = Field(
        default=None,
        ge=MIN_PLAN_WEEKS,
        le=MAX_PLAN_WEEKS,
        description="Plan length in weeks (2-12). Required unless targetDate is given.",
    )
    targetDate: Optional[str] = Field(
        default=None,
        description="ISO-8601 race/target date in the future (2-12 weeks out).",
    )
    trainingDaysPerWeek: int = Field(
        ...,
        ge=1,
        le=7,
        description="Number of training sessions scheduled per week.",
    )
    notes: Optional[str] = Field(
        default=None,
        max_length=MAX_PLAN_NOTES_CHARS,
        description="Free-form constraints (equipment, travel, preferences).",
    )

    @field_validator("goal")
    @classmethod
    def _strip_goal(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("goal must not be blank")
        return stripped

    @field_validator("notes", "targetDate")
    @classmethod
    def _strip_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def _validate_horizon(self) -> "TrainingPlanGenerateRequest":
        target_weeks = self.weeks_from_target_date()
        if target_weeks is not None and not MIN_PLAN_WEEKS <= target_weeks <= MAX_PLAN_WEEKS:
            raise ValueError(
                f"targetDate must resolve to between {MIN_PLAN_WEEKS} and "
                f"{MAX_PLAN_WEEKS} weeks from today (got {target_weeks})"
            )
        if self.weeksTotal is None and target_weeks is None:
            raise ValueError("Provide weeksTotal or a future targetDate")
        return self

    def weeks_from_target_date(self, *, today: Optional[date] = None) -> Optional[int]:
        """Return the week count implied by ``targetDate``, or None."""
        if not self.targetDate:
            return None
        return weeks_until(self.targetDate, today=today)

    def resolved_weeks_total(self, *, today: Optional[date] = None) -> int:
        """Return the plan length, deriving it from ``targetDate`` when needed."""
        if self.weeksTotal is not None:
            return self.weeksTotal
        weeks = self.weeks_from_target_date(today=today)
        if weeks is None:  # pragma: no cover - guarded by _validate_horizon
            raise ValueError("Provide weeksTotal or a future targetDate")
        return weeks


class TrainingSessionBrief(BaseModel):
    """Macrocycle-level description of one session (no workout content yet)."""

    sessionId: str = Field(..., description="Deterministic id, e.g. 'w1_d2'.")
    week: int = Field(..., ge=1, description="1-indexed week number.")
    day: int = Field(..., ge=1, le=7, description="1-indexed training day of the week.")
    sessionLabel: str = Field(..., max_length=MAX_SESSION_LABEL_CHARS)
    focus: str = Field(..., max_length=MAX_SESSION_FOCUS_CHARS)
    targetDurationMinutes: int = Field(
        ...,
        ge=MIN_SESSION_DURATION_MINUTES,
        le=MAX_SESSION_DURATION_MINUTES,
    )
    intensity: str = Field(..., max_length=MAX_SESSION_INTENSITY_CHARS)
    briefDescription: str = Field(..., max_length=MAX_SESSION_BRIEF_CHARS)
    status: SessionStatus = Field(default="pending")
    perceivedDifficulty: Optional[PerceivedDifficulty] = None
    notes: Optional[str] = Field(default=None, max_length=MAX_SESSION_NOTES_CHARS)
    completedAt: Optional[str] = None
    hasWorkout: bool = Field(default=False)


class TrainingPlanWeek(BaseModel):
    """One week of the macrocycle with its phase and session briefs."""

    weekNumber: int = Field(..., ge=1, le=MAX_PLAN_WEEKS)
    phase: str = Field(..., max_length=MAX_WEEK_PHASE_CHARS)
    theme: str = Field(..., max_length=MAX_WEEK_THEME_CHARS)
    sessions: List[TrainingSessionBrief] = Field(default_factory=list)


class TrainingPlan(BaseModel):
    """Full training plan (metadata + macrocycle skeleton)."""

    planId: str
    userId: str
    goal: str = Field(..., max_length=MAX_PLAN_GOAL_CHARS)
    targetDate: Optional[str] = None
    weeksTotal: int = Field(..., ge=MIN_PLAN_WEEKS, le=MAX_PLAN_WEEKS)
    trainingDaysPerWeek: int = Field(..., ge=1, le=7)
    status: PlanStatus = Field(default="active")
    createdAt: Optional[str] = None
    completedSessionsCount: int = Field(default=0, ge=0)
    totalSessionsCount: int = Field(default=0, ge=0)
    weeks: List[TrainingPlanWeek] = Field(default_factory=list)


class TrainingPlanSummary(BaseModel):
    """Lightweight plan representation for list views."""

    planId: str
    goal: str
    targetDate: Optional[str] = None
    weeksTotal: int
    trainingDaysPerWeek: int
    status: PlanStatus
    createdAt: Optional[str] = None
    completedSessionsCount: int = 0
    totalSessionsCount: int = 0


class SessionGenerateRequest(BaseModel):
    """Request body for ``POST /api/training-plan/{plan_id}/sessions/{id}/generate``."""

    forceRegenerate: bool = Field(
        default=False,
        description="When True, bypass the cached workout and generate a new one.",
    )


class SessionGenerateResponse(BaseModel):
    """One session of a plan, optionally carrying its generated workout.

    ``cached`` is True when the stored workout was returned without calling
    Gemini (and without consuming weekly quota).
    """

    sessionId: str
    planId: str
    week: int = Field(..., ge=1)
    day: int = Field(..., ge=1, le=7)
    sessionLabel: str
    focus: str
    targetDurationMinutes: int
    intensity: str
    briefDescription: str
    status: SessionStatus
    perceivedDifficulty: Optional[PerceivedDifficulty] = None
    notes: Optional[str] = None
    completedAt: Optional[str] = None
    hasWorkout: bool = False
    workout: Optional[GeneratedWorkout] = None
    cached: bool = False


class SessionUpdateRequest(BaseModel):
    """Request body for ``PATCH /api/training-plan/{plan_id}/sessions/{id}``.

    At least one field must be provided. ``notes`` is trimmed; a blank value
    clears the stored notes.
    """

    status: Optional[SessionStatus] = None
    perceivedDifficulty: Optional[PerceivedDifficulty] = None
    notes: Optional[str] = Field(
        default=None,
        max_length=MAX_SESSION_NOTES_CHARS,
    )

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="before")
    @classmethod
    def _validate_at_least_one_field(cls, data: object) -> object:
        if isinstance(data, dict) and not any(
            data.get(key) is not None
            for key in ("status", "perceivedDifficulty", "notes")
        ):
            raise ValueError(
                "Provide at least one of status, perceivedDifficulty or notes."
            )
        return data


class SessionUpdateResponse(BaseModel):
    """Result of a session completion/feedback update."""

    sessionId: str
    planId: str
    status: SessionStatus
    perceivedDifficulty: Optional[PerceivedDifficulty] = None
    notes: Optional[str] = None
    completedAt: Optional[str] = None
    completedSessionsCount: int = Field(default=0, ge=0)
    totalSessionsCount: int = Field(default=0, ge=0)
