from __future__ import annotations

from typing import Annotated, Optional, Literal, List
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# Bounds on client-controlled prompt material. Every field that ends up in a
# Gemini prompt is capped here so a single request cannot submit an unbounded
# payload; service-layer callers apply the same caps defensively.
MAX_CUSTOM_INSTRUCTIONS_CHARS = 1000
MAX_BASE_WORKOUT_CHARS = 4000
MAX_PREVIOUS_WORKOUT_CHARS = 4000
MAX_EQUIPMENT_ITEMS = 50
MAX_EQUIPMENT_ITEM_CHARS = 100
MAX_PREVIOUS_WORKOUTS = 2

# Bounds on client-supplied workout payloads (save/share write models). The
# caps sit far above anything the AI generates (a large multi-section Hyrox
# workout stays well under the markdown limit) but reject unbounded abuse.
MAX_TITLE_CHARS = 200
MAX_MARKDOWN_CONTENT_CHARS = 50000
MAX_COACH_NOTES_CHARS = 4000
MAX_SCORE_CHARS = 200
MAX_COMPLETED_AT_CHARS = 64
MAX_WORKOUT_ID_CHARS = 128
MIN_RATING = 1
MAX_RATING = 5

# Timer bounds are generous: they must accept every timer the AI legitimately
# produces (long Hyrox simulations, EMOM ladders) while rejecting absurd
# values. None remains allowed for fields a timer type does not use.
MAX_DURATION_MINUTES = 600
MAX_INTERVAL_SECONDS = 3600
MAX_REST_SECONDS = 3600
MAX_TRANSITION_SECONDS = 3600
MAX_ROUNDS = 200


class TimerConfig(BaseModel):
    type: Literal["FOR_TIME", "AMRAP", "EMOM", "TABATA"]
    durationMinutes: Optional[int] = Field(default=None, ge=1, le=MAX_DURATION_MINUTES)
    intervalSeconds: Optional[int] = Field(default=None, ge=1, le=MAX_INTERVAL_SECONDS)
    restSeconds: Optional[int] = Field(default=None, ge=0, le=MAX_REST_SECONDS)
    transitionSeconds: Optional[int] = Field(default=None, ge=0, le=MAX_TRANSITION_SECONDS)
    rounds: Optional[int] = Field(default=None, ge=1, le=MAX_ROUNDS)


class GeneratedWorkout(BaseModel):
    title: str
    markdownContent: str
    timerConfig: TimerConfig
    coachNotes: Optional[str] = None
    completed: bool = False
    completedAt: Optional[str] = None
    score: Optional[str] = None
    rating: Optional[int] = None


class _WorkoutWritePayload(BaseModel):
    """Bounded write schema shared by the save and share endpoints.

    This is intentionally NOT ``GeneratedWorkout``: the AI output schema is an
    internal contract with the model and must not double as a public write
    schema. Write payloads reject unknown fields and cap every string so a
    single request cannot persist an unbounded blob.
    """

    model_config = ConfigDict(extra="forbid")

    title: str = Field(max_length=MAX_TITLE_CHARS)
    markdownContent: str = Field(max_length=MAX_MARKDOWN_CONTENT_CHARS)
    timerConfig: TimerConfig
    coachNotes: Optional[str] = Field(default=None, max_length=MAX_COACH_NOTES_CHARS)
    completed: bool = False
    completedAt: Optional[str] = Field(default=None, max_length=MAX_COMPLETED_AT_CHARS)
    score: Optional[str] = Field(default=None, max_length=MAX_SCORE_CHARS)
    rating: Optional[int] = Field(default=None, ge=MIN_RATING, le=MAX_RATING)


class SaveWorkoutRequest(_WorkoutWritePayload):
    """Request body for POST /api/workouts/save."""


class ShareWorkoutRequest(_WorkoutWritePayload):
    """Request body for POST /api/workouts/share.

    ``id`` is optional because unsaved workouts have none.
    """

    id: Optional[str] = Field(default=None, max_length=MAX_WORKOUT_ID_CHARS)


class WorkoutRequest(BaseModel):
    preset: Optional[str] = Field(default=None, max_length=100)
    structure: Optional[str] = Field(default=None, max_length=100)
    intensity: int = Field(default=5, ge=0, le=10)
    customInstructions: Optional[str] = Field(default=None, max_length=MAX_CUSTOM_INSTRUCTIONS_CHARS)
    equipment: Optional[List[Annotated[str, StringConstraints(max_length=MAX_EQUIPMENT_ITEM_CHARS)]]] = Field(
        default=None, max_length=MAX_EQUIPMENT_ITEMS
    )
    duration: int = Field(default=60, ge=15, le=120)
    baseWorkout: Optional[str] = Field(default=None, max_length=MAX_BASE_WORKOUT_CHARS)
    numberOfAthletes: Optional[int] = Field(default=1, ge=1, le=100)


class RegenerateRequest(BaseModel):
    """Request body for POST /api/workouts/regenerate."""

    sessionId: str = Field(
        max_length=128,
        description="Client-generated UUID that groups an initial generation and its re-rolls."
    )
    preset: Optional[str] = Field(default=None, max_length=100)
    structure: Optional[str] = Field(default=None, max_length=100)
    intensity: int = Field(default=5, ge=0, le=10)
    customInstructions: Optional[str] = Field(default=None, max_length=MAX_CUSTOM_INSTRUCTIONS_CHARS)
    equipment: Optional[List[Annotated[str, StringConstraints(max_length=MAX_EQUIPMENT_ITEM_CHARS)]]] = Field(
        default=None, max_length=MAX_EQUIPMENT_ITEMS
    )
    duration: int = Field(default=60, ge=15, le=120)
    baseWorkout: Optional[str] = Field(default=None, max_length=MAX_BASE_WORKOUT_CHARS)
    numberOfAthletes: Optional[int] = Field(default=1, ge=1, le=100)
    previousWorkouts: Optional[List[Annotated[str, StringConstraints(max_length=MAX_PREVIOUS_WORKOUT_CHARS)]]] = Field(
        default=None,
        max_length=MAX_PREVIOUS_WORKOUTS,
        description="Ordered list of markdownContent strings for all previous workouts in this session."
    )
