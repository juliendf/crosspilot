"""Training plan (macrocycle) skeleton generation.

The plan skeleton is deliberately *not* a set of workouts: one Gemini call
produces the periodisation only (phases, weeks, per-day session briefs), which
is far cheaper than generating a full markdown workout per session. Individual
workouts are generated later, session by session, from these briefs.

Design constraints:

* One provider call per plan, bounded by
  :data:`services.gemini_service.GENERATION_MAX_OUTPUT_TOKENS` (4096) so a
  12-week plan cannot exceed the same billed ceiling as a single workout.
* Retries and timeouts go through :class:`services.ai_client.GeminiClient`, so
  provider failures surface with the same typed errors as workout generation.
* Session ids are deterministic (``w1_d1``, ``w1_d2``, ...) and derived
  server-side, never trusted from the model.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, List, Optional

from fastapi import HTTPException, status
from google.genai import types

from models.training_plan import (
    MAX_PLAN_WEEKS,
    MAX_SESSION_BRIEF_CHARS,
    MAX_SESSION_FOCUS_CHARS,
    MAX_SESSION_INTENSITY_CHARS,
    MAX_SESSION_LABEL_CHARS,
    MAX_WEEK_PHASE_CHARS,
    MAX_WEEK_THEME_CHARS,
    MIN_SESSION_DURATION_MINUTES,
    MAX_SESSION_DURATION_MINUTES,
    TrainingPlanWeek,
    TrainingSessionBrief,
)
from services.ai_client import (
    AIClientError,
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
    GeminiClient,
)
from services.ai_settings_service import (
    get_active_ai_provider,
    get_effective_ai_config,
    peek_ai_config_cache,
)
from services.gemini_service import (
    GENERATION_MAX_OUTPUT_TOKENS,
    GEMINI_MODEL,
    genai_client,
)
from services.providers.base import parse_json_payload

logger = logging.getLogger(__name__)

# Same billed ceiling as a single workout generation: the skeleton is smaller
# than one full workout per session, so this bound is never the limiting factor.
TRAINING_PLAN_MAX_OUTPUT_TOKENS = GENERATION_MAX_OUTPUT_TOKENS

# A 12-week skeleton is a longer generation than a single workout, so allow a
# little more wall-clock time than :data:`services.gemini_service.GEMINI_TIMEOUT_SECONDS`
# while keeping the same "timeout + one retry" contract from GeminiClient.
TRAINING_PLAN_TIMEOUT_SECONDS = 30.0

# OpenAI-compatible endpoints (often small local models) need more wall-clock
# time to emit a multi-week skeleton; never below 35 seconds.
MIN_TRAINING_PLAN_PROVIDER_TIMEOUT_SECONDS = 35.0


async def _effective_config_off_loop() -> Optional[Any]:
    """Resolve the effective AI config without blocking the event loop.

    Serves the short-lived cache on hit (no SQLAlchemy access at all) and
    offloads the synchronous resolution to a worker thread on miss. The
    module-level ``get_effective_ai_config`` is looked up at call time so
    tests that patch it keep working.

    Returns:
        The resolved config, or ``None`` when resolution failed.
    """
    cached = peek_ai_config_cache()
    if cached is not None:
        return cached
    return await asyncio.to_thread(get_effective_ai_config)


def _plan_gemini_runtime(effective: Optional[Any] = None) -> tuple[object, str, float]:
    """Resolve ``(sdk_client, model, timeout)`` for the built-in Gemini path.

    DB-saved Gemini configs (SetupWizard / Admin UI) get their model, API key
    and timeout applied with the plan-level timeout floor; env-only
    configuration keeps the module-level ``genai_client`` / ``GEMINI_MODEL``
    (and the existing :data:`TRAINING_PLAN_TIMEOUT_SECONDS`) so tests that
    patch those attributes stay green.

    Args:
        effective: Pre-resolved configuration (from the async cache); when
            omitted, the config is resolved synchronously from the database.
    """
    if effective is None:
        try:
            effective = get_effective_ai_config()
        except Exception:
            return genai_client, GEMINI_MODEL, TRAINING_PLAN_TIMEOUT_SECONDS
    if effective.provider == "gemini" and effective.source == "database":
        model = effective.model or GEMINI_MODEL
        timeout = max(TRAINING_PLAN_TIMEOUT_SECONDS, effective.timeout_seconds)
        if effective.api_key:
            from services.gemini_service import _get_db_gemini_client

            return _get_db_gemini_client(effective.api_key), model, timeout
        return genai_client, model, timeout
    return genai_client, GEMINI_MODEL, TRAINING_PLAN_TIMEOUT_SECONDS


def get_training_plan_timeout_seconds(config: Optional[Any] = None) -> float:
    """Return the skeleton generation timeout for the active provider.

    The built-in Gemini path keeps :data:`TRAINING_PLAN_TIMEOUT_SECONDS`
    (raised to the configured timeout for DB-saved Gemini configs); the
    OpenAI-compatible path uses ``max(35.0, configured timeout)`` so slow
    local models have time to output multi-week skeletons.

    Args:
        config: Pre-resolved configuration; when omitted, the config is
            resolved synchronously from the database.
    """
    if config is None:
        try:
            config = get_effective_ai_config()
        except Exception:
            return TRAINING_PLAN_TIMEOUT_SECONDS
    if config.provider == "openai_compatible":
        return max(
            MIN_TRAINING_PLAN_PROVIDER_TIMEOUT_SECONDS,
            config.timeout_seconds,
        )
    if config.source == "database":
        return max(TRAINING_PLAN_TIMEOUT_SECONDS, config.timeout_seconds)
    return TRAINING_PLAN_TIMEOUT_SECONDS

DEFAULT_SESSION_DURATION_MINUTES = 60
DEFAULT_PHASE = "Base"
DEFAULT_INTENSITY = "Moderate"
MAX_PROMPT_PROFILE_INFO_CHARS = 500
MAX_PROMPT_GOAL_CHARS = 200
MAX_PROMPT_NOTES_CHARS = 500
MAX_PROMPT_RESTRICTION_ITEMS = 10
MAX_PROMPT_RESTRICTION_CHARS = 80

TRAINING_PLAN_SYSTEM_PREFIX = """You are an expert Hyrox and hybrid fitness coach designing a macrocycle.
You output a periodisation SKELETON only: phases, weeks and one-line session briefs.
Never write full workouts, warm-ups, cool-downs, set/rep schemes or coaching cues.

### DESIGN RULES
- Split the block into phases in order: Base, Build, Peak, Taper. Scale the taper to one week.
- Progressive overload: volume and intensity rise from Base to Peak, then drop in Taper.
- Weekly structures: 1-2 quality running/erg sessions, 1-2 strength sessions, 1 compromised/simulation session, plus recovery or mobility work.
- Respect every injury, restriction and medical condition in the athlete profile. Never program a loaded movement that contradicts them.
- Scale to the athlete's fitness level, running background and strength background.
- Match the requested number of weeks exactly and the requested number of training days per week exactly.
- Do not use trademarked brand names.

### OUTPUT
Return JSON with a single `weeks` array. Each week has `phase`, `theme` and `sessions`.
Each session has `focus` (2-5 words), `targetDurationMinutes` (integer, 20-120),
`intensity` (one of Recovery, Easy, Moderate, Hard, Max) and `briefDescription`
(one sentence, max 18 words, describing the stimulus and key movements only).
"""

_TRAINING_PLAN_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "weeks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "phase": {"type": "string"},
                    "theme": {"type": "string"},
                    "sessions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "focus": {"type": "string"},
                                "targetDurationMinutes": {"type": "integer"},
                                "intensity": {"type": "string"},
                                "briefDescription": {"type": "string"},
                            },
                            "required": [
                                "focus",
                                "targetDurationMinutes",
                                "intensity",
                                "briefDescription",
                            ],
                        },
                    },
                },
                "required": ["phase", "theme", "sessions"],
            },
        }
    },
    "required": ["weeks"],
}

training_plan_client = GeminiClient()


# ---------------------------------------------------------------------------
# Prompt assembly
# ---------------------------------------------------------------------------

def _truncate(value: object, limit: int) -> str:
    """Coerce to text and cap the length so prompt material stays bounded."""
    if value is None:
        return ""
    text = str(value).strip()
    return text[:limit]


def _format_profile_context(user_profile: Optional[dict]) -> str:
    """Render the athlete profile subset that shapes periodisation."""
    if not user_profile:
        return ""

    restrictions = user_profile.get("movement_restrictions") or []
    if isinstance(restrictions, (list, tuple)):
        restrictions_text = ", ".join(
            _truncate(item, MAX_PROMPT_RESTRICTION_CHARS)
            for item in restrictions[:MAX_PROMPT_RESTRICTION_ITEMS]
        )
    else:
        restrictions_text = _truncate(restrictions, MAX_PROMPT_PROFILE_INFO_CHARS)

    units = (user_profile or {}).get("preferred_units") or "metric"
    units_text = (
        "Preferred Units: Imperial (lb, ft, mi)"
        if units == "imperial"
        else "Preferred Units: Metric (kg, m, km)"
    )

    return f"""
ATHLETE PROFILE:
Name: {_truncate(user_profile.get('name') or 'Athlete', 100)}
Fitness Level: {_truncate(user_profile.get('fitness_level') or 'Intermediate', 40)}
Primary Goal: {_truncate(user_profile.get('primary_goal') or 'General Fitness', 60)}
Running Background: {_truncate(user_profile.get('running_background') or 'Unknown', 40)}
Strength Background: {_truncate(user_profile.get('strength_background') or 'Unknown', 40)}
Hyrox Experience: {_truncate(user_profile.get('hyrox_experience') or 'Unknown', 40)}
Weakest Station: {_truncate(user_profile.get('weakest_station') or 'None', 40)}
Strongest Station: {_truncate(user_profile.get('strongest_station') or 'None', 40)}
Current Injuries: {_truncate(user_profile.get('current_injuries') or 'None', 200)}
Movement Restrictions: {restrictions_text or 'None'}
Medical Conditions: {_truncate(user_profile.get('medical_conditions') or 'None', 200)}
{units_text}
Additional Info: {_truncate(user_profile.get('additional_info'), MAX_PROMPT_PROFILE_INFO_CHARS)}
"""


def _build_training_plan_prompt(
    *,
    goal: str,
    weeks_total: int,
    training_days_per_week: int,
    target_date: Optional[str],
    notes: Optional[str],
    user_profile: Optional[dict],
) -> str:
    """Assemble the user prompt for one skeleton generation call."""
    return f"""
Design a {weeks_total}-week Hyrox/hybrid training macrocycle skeleton.

GOAL: {_truncate(goal, MAX_PROMPT_GOAL_CHARS)}
PLAN LENGTH: {weeks_total} weeks
TRAINING DAYS PER WEEK: {training_days_per_week}
TARGET DATE: {_truncate(target_date, 40) or 'None'}
ATHLETE NOTES: {_truncate(notes, MAX_PROMPT_NOTES_CHARS) or 'None'}
{_format_profile_context(user_profile)}
REQUIREMENTS:
1. Output exactly {weeks_total} week objects in chronological order.
2. Output exactly {training_days_per_week} sessions per week, ordered from the hardest session to the easiest within the week.
3. Phase progression must follow Base -> Build -> Peak -> Taper, with the Taper covering the final week.
4. `theme` is a short weekly objective (max 8 words).
5. `briefDescription` is one sentence (max 18 words) naming the dominant stimulus and key movements. No sets, reps or percentages.
6. Never contradict the athlete's injuries, restrictions or medical conditions.
"""


def _prepare_training_plan_generation(
    *,
    goal: str,
    weeks_total: int,
    training_days_per_week: int,
    target_date: Optional[str] = None,
    notes: Optional[str] = None,
    user_profile: Optional[dict] = None,
) -> tuple[str, types.GenerateContentConfig]:
    """Build ``(prompt, generation_config)`` for the skeleton call."""
    prompt = _build_training_plan_prompt(
        goal=goal,
        weeks_total=weeks_total,
        training_days_per_week=training_days_per_week,
        target_date=target_date,
        notes=notes,
        user_profile=user_profile,
    )
    config = types.GenerateContentConfig(
        temperature=0.6,
        max_output_tokens=TRAINING_PLAN_MAX_OUTPUT_TOKENS,
        response_mime_type="application/json",
        response_schema=_TRAINING_PLAN_RESPONSE_SCHEMA,
        system_instruction=TRAINING_PLAN_SYSTEM_PREFIX,
    )
    return prompt, config


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------

def _coerce_int(value: object, *, default: int, minimum: int, maximum: int) -> int:
    """Best-effort int coercion with clamping; never raises."""
    if isinstance(value, bool):
        return default
    candidate: Optional[int] = None
    if isinstance(value, (int, float)):
        candidate = int(value)
    elif isinstance(value, str):
        try:
            candidate = int(float(value.strip()))
        except ValueError:
            candidate = None
    if candidate is None:
        return default
    return max(minimum, min(maximum, candidate))


def _clean_text(value: object, *, limit: int, default: str = "") -> str:
    """Trim model text to ``limit`` characters, falling back to ``default``."""
    text = _truncate(value, limit)
    return text or default


def build_session_label(week: int, day: int, focus: str) -> str:
    """Return the deterministic human label, e.g. ``Week 1 - Day 2: Threshold Run``."""
    return f"Week {week} - Day {day}: {focus}"[:MAX_SESSION_LABEL_CHARS]


def build_session_id(week: int, day: int) -> str:
    """Return the deterministic session id, e.g. ``w1_d2``."""
    return f"w{week}_d{day}"


def _parse_session(
    raw_session: object,
    *,
    week_number: int,
    day_number: int,
    default_duration_minutes: int,
) -> TrainingSessionBrief:
    """Convert one raw session object from the model into a validated brief."""
    if not isinstance(raw_session, dict):
        raise AIInvalidResponseError(
            f"Week {week_number} day {day_number} is not a JSON object."
        )

    focus = _clean_text(raw_session.get("focus"), limit=MAX_SESSION_FOCUS_CHARS)
    if not focus:
        raise AIInvalidResponseError(
            f"Week {week_number} day {day_number} is missing a session focus."
        )

    brief = _clean_text(
        raw_session.get("briefDescription"),
        limit=MAX_SESSION_BRIEF_CHARS,
        default=focus,
    )

    return TrainingSessionBrief(
        sessionId=build_session_id(week_number, day_number),
        week=week_number,
        day=day_number,
        sessionLabel=build_session_label(week_number, day_number, focus),
        focus=focus,
        targetDurationMinutes=_coerce_int(
            raw_session.get("targetDurationMinutes"),
            default=default_duration_minutes,
            minimum=MIN_SESSION_DURATION_MINUTES,
            maximum=MAX_SESSION_DURATION_MINUTES,
        ),
        intensity=_clean_text(
            raw_session.get("intensity"),
            limit=MAX_SESSION_INTENSITY_CHARS,
            default=DEFAULT_INTENSITY,
        ),
        briefDescription=brief,
    )


def parse_training_plan_skeleton(
    payload: object,
    *,
    weeks_total: int,
    training_days_per_week: int,
    default_duration_minutes: int = DEFAULT_SESSION_DURATION_MINUTES,
) -> List[TrainingPlanWeek]:
    """Validate a model payload into structured weeks with deterministic ids.

    Args:
        payload: Parsed JSON payload returned by the model.
        weeks_total: Requested number of weeks (2-12).
        training_days_per_week: Requested sessions per week (1-7).
        default_duration_minutes: Duration used when the model omits one.

    Returns:
        One :class:`TrainingPlanWeek` per week, in chronological order, with
        session ids of the form ``w<week>_d<day>``.

    Raises:
        AIInvalidResponseError: If the payload is structurally unusable (not an
            object, no weeks, fewer weeks than requested, empty sessions, or a
            session without a focus).
    """
    if not isinstance(payload, dict):
        raise AIInvalidResponseError("Training plan payload is not a JSON object.")

    raw_weeks = payload.get("weeks")
    if not isinstance(raw_weeks, list) or not raw_weeks:
        raise AIInvalidResponseError("Training plan payload contains no weeks.")

    if len(raw_weeks) < weeks_total:
        raise AIInvalidResponseError(
            f"Training plan has {len(raw_weeks)} weeks, expected {weeks_total}."
        )
    if len(raw_weeks) > weeks_total:
        logger.warning(
            "Training plan returned %s weeks for a %s-week request; ignoring the extra weeks",
            len(raw_weeks),
            weeks_total,
        )
        raw_weeks = raw_weeks[:weeks_total]

    weeks: List[TrainingPlanWeek] = []
    for week_index, raw_week in enumerate(raw_weeks, start=1):
        if not isinstance(raw_week, dict):
            raise AIInvalidResponseError(f"Week {week_index} is not a JSON object.")

        raw_sessions = raw_week.get("sessions")
        if not isinstance(raw_sessions, list) or not raw_sessions:
            raise AIInvalidResponseError(f"Week {week_index} contains no sessions.")
        if len(raw_sessions) > training_days_per_week:
            logger.warning(
                "Week %s returned %s sessions for %s training days; trimming",
                week_index,
                len(raw_sessions),
                training_days_per_week,
            )
            raw_sessions = raw_sessions[:training_days_per_week]
        elif len(raw_sessions) < training_days_per_week:
            logger.warning(
                "Week %s returned %s sessions for %s training days; keeping all %s",
                week_index,
                len(raw_sessions),
                training_days_per_week,
                len(raw_sessions),
            )

        phase = _clean_text(
            raw_week.get("phase"), limit=MAX_WEEK_PHASE_CHARS, default=DEFAULT_PHASE
        )
        sessions = [
            _parse_session(
                raw_session,
                week_number=week_index,
                day_number=day_index,
                default_duration_minutes=default_duration_minutes,
            )
            for day_index, raw_session in enumerate(raw_sessions, start=1)
        ]

        weeks.append(
            TrainingPlanWeek(
                weekNumber=week_index,
                phase=phase,
                theme=_clean_text(
                    raw_week.get("theme"),
                    limit=MAX_WEEK_THEME_CHARS,
                    default=f"{phase} block",
                ),
                sessions=sessions,
            )
        )

    return weeks


# ---------------------------------------------------------------------------
# Generation entry point
# ---------------------------------------------------------------------------

async def generate_training_plan_skeleton(
    *,
    goal: str,
    weeks_total: int,
    training_days_per_week: int,
    target_date: Optional[str] = None,
    notes: Optional[str] = None,
    user_profile: Optional[dict] = None,
) -> List[TrainingPlanWeek]:
    """Generate the macrocycle skeleton for a training plan with one Gemini call.

    Args:
        goal: Athlete goal in free text.
        weeks_total: Plan length in weeks (2-12).
        training_days_per_week: Sessions per week (1-7).
        target_date: Optional ISO target date used to anchor the taper.
        notes: Optional athlete constraints (capped at 500 chars upstream).
        user_profile: Profile data used for personalisation.

    Returns:
        Structured weeks with deterministic session ids.

    Raises:
        HTTPException: 504 on provider timeout, 503 on transient provider
            failure, 502 when the provider returns an unusable payload.
    """
    if not 1 <= weeks_total <= MAX_PLAN_WEEKS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error_code": "invalid_plan_length",
                "message": f"weeksTotal must be between 1 and {MAX_PLAN_WEEKS}.",
            },
        )

    prompt, config = _prepare_training_plan_generation(
        goal=goal,
        weeks_total=weeks_total,
        training_days_per_week=training_days_per_week,
        target_date=target_date,
        notes=notes,
        user_profile=user_profile,
    )

    try:
        provider = None
        try:
            effective = await _effective_config_off_loop()
        except Exception:
            logger.exception("AI config resolution failed; falling back to Gemini")
            effective = None
        if effective is not None and effective.provider == "openai_compatible":
            provider = await asyncio.to_thread(get_active_ai_provider)

        if provider is not None:
            response_text = await provider.generate_json(
                prompt,
                system_instruction=TRAINING_PLAN_SYSTEM_PREFIX,
                temperature=0.6,
                timeout_seconds=await asyncio.to_thread(
                    get_training_plan_timeout_seconds, effective
                ),
                max_output_tokens=TRAINING_PLAN_MAX_OUTPUT_TOKENS,
            )
        else:
            gemini_sdk_client, gemini_model_name, gemini_timeout = await asyncio.to_thread(
                _plan_gemini_runtime, effective
            )
            response_text = await training_plan_client.generate_content(
                gemini_sdk_client,
                gemini_model_name,
                prompt,
                config=config,
                timeout_seconds=gemini_timeout,
            )
    except AIInvalidResponseError as exc:
        logger.exception("Skeleton generation returned an empty provider response")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "error_code": "ai_invalid_response",
                "message": "AI returned an unusable training plan. Please try again.",
            },
        ) from exc
    except AITimeoutError as exc:
        logger.exception("Skeleton generation timed out")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail={
                "error_code": "ai_timeout",
                "message": "AI took too long to build the plan. Please try again.",
            },
        ) from exc
    except AITransientError as exc:
        logger.exception("Skeleton generation hit a transient provider failure")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "ai_unavailable",
                "message": "AI is temporarily unavailable. Please try again in a moment.",
            },
        ) from exc
    except AINonTransientError as exc:
        # Never surface raw upstream SDK text: it can echo prompt content,
        # provider internals or API-key hints back to the client.
        logger.exception("Skeleton generation hit a non-transient provider failure")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "error_code": "ai_error",
                "message": "AI provider error. Please try again.",
            },
        ) from exc
    except AIClientError as exc:  # pragma: no cover - defensive base-class guard
        logger.exception("Skeleton generation failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "error_code": "ai_error",
                "message": "AI provider error. Please try again.",
            },
        ) from exc

    try:
        payload = parse_json_payload(response_text)
    except (TypeError, ValueError) as exc:
        logger.exception("Skeleton generation returned malformed JSON")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "error_code": "ai_invalid_response",
                "message": "AI returned a malformed training plan. Please try again.",
            },
        ) from exc

    try:
        return parse_training_plan_skeleton(
            payload,
            weeks_total=weeks_total,
            training_days_per_week=training_days_per_week,
        )
    except AIInvalidResponseError as exc:
        logger.exception("Skeleton generation returned an invalid plan structure")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "error_code": "ai_invalid_response",
                "message": "AI returned an incomplete training plan. Please try again.",
            },
        ) from exc
