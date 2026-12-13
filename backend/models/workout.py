from __future__ import annotations

from typing import Annotated, Optional, Literal, List
from pydantic import BaseModel, Field, StringConstraints

# Bounds on client-controlled prompt material. Every field that ends up in a
# Gemini prompt is capped here so a single request cannot submit an unbounded
# payload; service-layer callers apply the same caps defensively.
MAX_CUSTOM_INSTRUCTIONS_CHARS = 1000
MAX_BASE_WORKOUT_CHARS = 4000
MAX_PREVIOUS_WORKOUT_CHARS = 4000
MAX_EQUIPMENT_ITEMS = 50
MAX_EQUIPMENT_ITEM_CHARS = 100
MAX_PREVIOUS_WORKOUTS = 2


class TimerConfig(BaseModel):
    type: Literal["FOR_TIME", "AMRAP", "EMOM", "TABATA"]
    durationMinutes: Optional[int] = None
    intervalSeconds: Optional[int] = None
    restSeconds: Optional[int] = None
    transitionSeconds: Optional[int] = None
    rounds: Optional[int] = None


class GeneratedWorkout(BaseModel):
    title: str
    markdownContent: str
    timerConfig: TimerConfig
    coachNotes: Optional[str] = None
    completed: bool = False
    completedAt: Optional[str] = None
    score: Optional[str] = None
    rating: Optional[int] = None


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
