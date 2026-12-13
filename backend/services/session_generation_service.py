"""Adaptive on-demand workout generation for a single training-plan session.

The plan skeleton only stores one-line session briefs. When an athlete opens a
session, a full workout is generated here from:

* the plan goal and the week phase/theme,
* the session brief (focus, target duration, planned intensity),
* the athlete profile,
* feedback (status, perceived difficulty, notes) from the last few completed
  or skipped sessions, so the next session adapts to how training actually
  felt.

The heavy lifting reuses the existing workout pipeline
(:func:`services.gemini_service.generate_custom_workout`), which already
applies prompt caps, the response schema, semantic validation and equipment
retry logic.
"""

from __future__ import annotations

import logging
from typing import Iterable, List, Optional

from models.workout import GeneratedWorkout
from services.gemini_service import MAX_PROMPT_INPUT_CHARS, generate_custom_workout

logger = logging.getLogger(__name__)

# How many past completed/skipped sessions feed the adaptive prompt.
MAX_ADAPTIVE_FEEDBACK_SESSIONS = 5

# Bounds on feedback material so the adaptive prompt stays inside the
# MAX_PROMPT_INPUT_CHARS cap enforced by the workout pipeline.
MAX_FEEDBACK_NOTE_CHARS = 120
MAX_FEEDBACK_FOCUS_CHARS = 60

DEFAULT_SESSION_DURATION = 60
MAX_SESSION_DURATION = 180
MIN_SESSION_DURATION = 10

# Planned intensity words -> the 0-10 intensity scale used by generation.
_INTENSITY_LEVELS = (
    ("max", 9),
    ("hard", 7),
    ("moderate", 5),
    ("easy", 3),
    ("recovery", 2),
)
DEFAULT_INTENSITY_LEVEL = 5

# Session statuses that carry adaptive signal.
FEEDBACK_STATUSES = frozenset({"completed", "skipped"})


def _truncate(value: object, limit: int) -> str:
    """Coerce to text and cap the length; never raises."""
    if value is None:
        return ""
    return str(value).strip()[:limit]


def intensity_to_level(intensity: object) -> int:
    """Map a planned intensity word (Recovery..Max) to the 0-10 scale."""
    text = _truncate(intensity, 40).lower()
    for keyword, level in _INTENSITY_LEVELS:
        if keyword in text:
            return level
    return DEFAULT_INTENSITY_LEVEL


def select_recent_feedback_sessions(
    sessions: Iterable[dict],
    *,
    limit: int = MAX_ADAPTIVE_FEEDBACK_SESSIONS,
) -> List[dict]:
    """Return the last ``limit`` completed/skipped sessions, oldest first.

    Args:
        sessions: Session documents (mirrored briefs) of one plan.
        limit: Maximum number of feedback entries.

    Returns:
        Sessions whose status carries feedback, ordered chronologically so the
        prompt reads like a training log.
    """
    flagged = [
        session
        for session in sessions
        if isinstance(session, dict) and session.get("status") in FEEDBACK_STATUSES
    ]
    flagged.sort(key=lambda s: (int(s.get("week") or s.get("weekNumber") or 0), int(s.get("day") or 0)))
    return flagged[-limit:]


def _format_feedback_entry(session: dict) -> str:
    """Render one feedback line: week/day, focus, status, difficulty, notes."""
    week = session.get("week") or session.get("weekNumber")
    parts = [
        f"Week {week} Day {session.get('day')}",
        _truncate(session.get("focus"), MAX_FEEDBACK_FOCUS_CHARS) or "session",
        f"status={session.get('status')}",
    ]
    if session.get("perceivedDifficulty"):
        parts.append(f"difficulty={session['perceivedDifficulty']}")
    if session.get("notes"):
        parts.append(f"notes={_truncate(session['notes'], MAX_FEEDBACK_NOTE_CHARS)}")
    return "- " + "; ".join(parts)


def build_adaptive_session_prompt(
    *,
    plan: dict,
    session: dict,
    recent_sessions: Optional[Iterable[dict]] = None,
) -> str:
    """Assemble the user prompt for one adaptive session generation.

    Args:
        plan: Stored plan document (needs ``goal`` and ``weeks``).
        session: Stored session document (mirrored brief).
        recent_sessions: Completed/skipped session documents for adaptation.

    Returns:
        A prompt capped at :data:`services.gemini_service.MAX_PROMPT_INPUT_CHARS`
        characters. The session brief comes first, adaptive feedback last, so a
        truncation can never drop what the session is about.
    """
    goal = _truncate(plan.get("goal"), 200) or "General hybrid fitness"

    phase = _truncate(session.get("phase"), 40)
    theme = ""
    for week in plan.get("weeks") or []:
        if isinstance(week, dict) and week.get("weekNumber") == session.get("week"):
            theme = _truncate(week.get("theme"), 120)
            if not phase:
                phase = _truncate(week.get("phase"), 40)
            break

    feedback_entries = [
        _format_feedback_entry(entry)
        for entry in select_recent_feedback_sessions(recent_sessions or [])
    ]
    feedback_block = "\n".join(feedback_entries) or "None yet - one of the first sessions."

    return _truncate(
        f"""Session from a structured training plan. Design exactly this session.

PLAN GOAL: {goal}
WEEK {session.get('week')} ({phase or 'current phase'}): {_truncate(session.get('sessionLabel'), 140)}
FOCUS: {_truncate(session.get('focus'), 80)}
BRIEF: {_truncate(session.get('briefDescription'), 220)}
TARGET DURATION: {session.get('targetDurationMinutes') or DEFAULT_SESSION_DURATION} minutes main workout.
PLANNED INTENSITY: {_truncate(session.get('intensity'), 40) or 'Moderate'} ({intensity_to_level(session.get('intensity'))}/10).
THEME: {theme or 'n/a'}

RECENT SESSION FEEDBACK (adapt to this):
{feedback_block}

Respect the plan phase and brief, adapt difficulty using the reported perceived difficulty and notes, and never contradict the athlete's injuries or restrictions.""",
        MAX_PROMPT_INPUT_CHARS,
    )


async def generate_session_workout(
    *,
    plan: dict,
    session: dict,
    recent_sessions: Optional[Iterable[dict]] = None,
    user_profile: Optional[dict] = None,
) -> GeneratedWorkout:
    """Generate the full workout for one plan session.

    Args:
        plan: Stored plan document.
        session: Stored session document (mirrored brief).
        recent_sessions: All session documents of the plan; the adaptive
            feedback is selected from the completed/skipped ones.
        user_profile: Athlete profile for personalisation.

    Returns:
        A validated :class:`GeneratedWorkout`.

    Raises:
        AITimeoutError, AITransientError, AINonTransientError,
        AIInvalidResponseError: Propagated from the workout pipeline so callers
            can map them to HTTP responses.
    """
    prompt = build_adaptive_session_prompt(
        plan=plan,
        session=session,
        recent_sessions=recent_sessions,
    )

    raw_duration = session.get("targetDurationMinutes")
    try:
        duration = int(raw_duration)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        duration = DEFAULT_SESSION_DURATION
    duration = max(MIN_SESSION_DURATION, min(MAX_SESSION_DURATION, duration))

    return await generate_custom_workout(
        user_input=prompt,
        intensity=intensity_to_level(session.get("intensity")),
        duration=duration,
        user_profile=user_profile,
    )
