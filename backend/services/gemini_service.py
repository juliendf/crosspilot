import asyncio
import hashlib
import json
import logging
import os
import re
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional, Tuple

from google import genai
from google.genai import types
from pydantic import ValidationError

# Import GeneratedWorkout with fallback so module resolution works both inside
# the container (where package path is `models`) and during local tests
try:
    from models.workout import GeneratedWorkout
except Exception:
    from backend.models.workout import GeneratedWorkout

try:
    from services.ai_client import (
        AIInvalidResponseError,
        AITimeoutError,
        AITransientError,
        GeminiClient,
        classify_gemini_error,
    )
    from api.middleware.rate_limit import check_rate_limit
    from config import get_settings
    from services.fallback_workout_service import build_fallback_workout
    from services.workout_validator import validate_generated_workout_semantics
    from services.preset_mapping import (
        get_preset_config, get_preset_prompt_suffix,
    )
    from services.ai_settings_service import (
        _provider_for_config,
        get_effective_ai_config,
        get_effective_ai_config_async,
    )
    from services.providers.base import parse_json_payload
    from services.providers.openai_compatible_provider import (
        OpenAICompatibleProvider,
    )
    from services.providers.base import ChatTurn, ToolDefinition
    from services.ai_errors import log_internal_failure, new_correlation_id
except Exception:
    from backend.services.ai_client import (
        AIInvalidResponseError,
        AITimeoutError,
        AITransientError,
        GeminiClient,
        classify_gemini_error,
    )
    from backend.api.middleware.rate_limit import check_rate_limit
    from backend.config import get_settings
    from backend.services.fallback_workout_service import build_fallback_workout
    from backend.services.workout_validator import validate_generated_workout_semantics
    from backend.services.preset_mapping import (
        get_preset_config, get_preset_prompt_suffix,
    )
    from backend.services.ai_settings_service import (
        _provider_for_config,
        get_effective_ai_config,
        get_effective_ai_config_async,
    )
    from backend.services.providers.base import parse_json_payload
    from backend.services.providers.openai_compatible_provider import (
        OpenAICompatibleProvider,
    )
    from backend.services.providers.base import ChatTurn, ToolDefinition
    from backend.services.ai_errors import log_internal_failure, new_correlation_id

from dotenv import load_dotenv

logger = logging.getLogger(__name__)
gemini_client = GeminiClient()
GEMINI_TIMEOUT_SECONDS = 20.0

# Hard ceilings on billed output and on prompt material assembled from
# client-controlled values (including values coming from the chat tool path).
GENERATION_MAX_OUTPUT_TOKENS = 4096
CHAT_MAX_OUTPUT_TOKENS = 1024
MAX_PROMPT_CONTEXT_CHARS = 4000
MAX_PROMPT_INPUT_CHARS = 1000
MAX_PROMPT_BASE_WORKOUT_CHARS = 4000
MAX_PROMPT_PREVIOUS_WORKOUTS = 2
MAX_PROMPT_PREVIOUS_WORKOUT_CHARS = 4000
MAX_PROMPT_PROFILE_INFO_CHARS = 500
MAX_PROMPT_EQUIPMENT_ITEMS = 50
MAX_PROMPT_EQUIPMENT_ITEM_CHARS = 100
MAX_PROMPT_HISTORY_MESSAGES = 20
MAX_PROMPT_HISTORY_MESSAGE_CHARS = 1000

UPDATE_REQUEST_PATTERN = re.compile(
    r"\b(replace|swap|switch|change|substitut|remove|harder|easier|shorter|longer|reduce|increase|add|scale|prefer|instead|without|skip|avoid|lighter|heavier|alternative|modify|adjust)\b",
    re.IGNORECASE,
)
ACCEPT_REQUEST_PATTERN = re.compile(r"\b(yes|yeah|yep|ok|okay|go|do it|apply|apply it|sounds good|sure)\b", re.IGNORECASE)
RETRY_REQUEST_PATTERN = re.compile(r"\b(try again|another option|something else|different option)\b", re.IGNORECASE)
EXERCISE_LINE_PATTERN = re.compile(r"[-*•]\s*(.+)")

SIMILAR_EXERCISE_MAP = {
    "ski erg": [
        ("row", "Row Erg: 200m"),
        ("bike", "Bike Erg: 45 sec"),
        ("run", "Run: 200m"),
    ],
    "row": [
        ("ski", "Ski Erg: 200m"),
        ("bike", "Bike Erg: 45 sec"),
        ("run", "Run: 200m"),
    ],
    "run": [
        ("row", "Row Erg: 200m"),
        ("ski", "Ski Erg: 200m"),
        ("bike", "Bike Erg: 45 sec"),
    ],
    "bike": [
        ("row", "Row Erg: 200m"),
        ("ski", "Ski Erg: 200m"),
        ("run", "Run: 200m"),
    ],
    "burpee broad jump": [
        ("jump", "Jump Lunges: 12 reps"),
        ("kettlebell", "Kettlebell Swings: 15 reps"),
        ("box", "Box Jump Overs: 10 reps"),
    ],
}

load_dotenv()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

def _genai_http_options(timeout_seconds: float) -> types.HttpOptions:
    """Build transport-level HTTP options for a ``genai.Client``.

    ``google.genai.types.HttpOptions.timeout`` is expressed in **milliseconds**.
    The asyncio-level ``wait_for`` timeouts bound the wait but cannot kill the
    underlying blocking HTTP connection, so the SDK client itself carries the
    deadline and actually aborts stalled connections.

    Args:
        timeout_seconds: Request deadline in seconds (``AI_TIMEOUT_SECONDS``).

    Returns:
        ``HttpOptions`` with the timeout converted to milliseconds.
    """
    return types.HttpOptions(timeout=max(1, int(round(timeout_seconds * 1000))))


def _build_genai_client(api_key: str) -> genai.Client:
    """Build a ``genai.Client`` with the configured transport timeout.

    Args:
        api_key: Google AI Studio API key.

    Returns:
        ``genai.Client`` whose HTTP connections abort after ``AI_TIMEOUT_SECONDS``.
    """
    try:
        timeout_seconds = get_settings().ai_timeout_seconds
    except Exception:
        timeout_seconds = GEMINI_TIMEOUT_SECONDS
    return genai.Client(api_key=api_key, http_options=_genai_http_options(timeout_seconds))


# Configure Gemini
api_key = os.getenv("GEMINI_API_KEY")
genai_client: Optional[genai.Client] = None
if api_key:
    genai_client = _build_genai_client(api_key)
else:
    logger.warning("GEMINI_API_KEY not set")


def _get_openai_provider(effective: Optional[Any] = None) -> Optional[OpenAICompatibleProvider]:
    """Return the OpenAI-compatible provider for the active config, or None.

    None means "use the built-in Gemini path". Called per request so admin
    AI-settings changes apply immediately without a container restart. The
    provider instance (and its configured timeout) is built from the resolved
    config via ``_provider_for_config()`` so DB/env settings are honoured.

    Args:
        effective: Pre-resolved configuration (from the async cache); when
            omitted, the config is resolved synchronously from the database.
    """
    if effective is None:
        try:
            effective = get_effective_ai_config()
        except Exception:
            logger.exception("AI config resolution failed; falling back to Gemini")
            return None
    if effective.provider != "openai_compatible":
        return None
    provider = _provider_for_config(effective)
    if not isinstance(provider, OpenAICompatibleProvider):  # pragma: no cover
        return None
    return provider


async def _get_openai_provider_async() -> Optional[OpenAICompatibleProvider]:
    """Async variant of :func:`_get_openai_provider` for coroutine call sites.

    Resolves the configuration through the short-lived cache
    (:func:`get_effective_ai_config_async`) so a cache hit performs no
    database round trip, and a miss offloads the synchronous SQLAlchemy
    resolution to a worker thread. Admin saves invalidate the cache, so a
    provider/API-key change applies on the very next request.
    """
    try:
        effective = await get_effective_ai_config_async()
    except Exception:
        logger.exception("AI config resolution failed; falling back to Gemini")
        return None
    return await asyncio.to_thread(_get_openai_provider, effective)


# DB-backed Gemini SDK clients (source == "database"), cached by API-key hash
# so admin key rotation creates a fresh client without a restart.
_gemini_db_client_cache: Dict[str, genai.Client] = {}


def _get_db_gemini_client(api_key: str) -> genai.Client:
    """Build (or reuse) a ``genai.Client`` for a DB-configured Gemini key."""
    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    client = _gemini_db_client_cache.get(key_hash)
    if client is None:
        client = _build_genai_client(api_key)
        _gemini_db_client_cache[key_hash] = client
    return client


def _get_gemini_runtime(
    effective: Optional[Any] = None,
) -> Tuple[Optional[genai.Client], str, float]:
    """Resolve the built-in Gemini path's ``(sdk_client, model, timeout)``.

    When the admin saved a Gemini config via the DB (SetupWizard / Admin UI),
    the DB-resolved API key, model and timeout are used (SDK client cached by
    key hash). With env-only configuration the module-level ``genai_client`` /
    ``GEMINI_MODEL`` are returned so existing tests that patch those module
    attributes keep working.

    Args:
        effective: Pre-resolved configuration (from the async cache); when
            omitted, the config is resolved synchronously from the database.
    """
    if effective is None:
        try:
            effective = get_effective_ai_config()
        except Exception:
            return genai_client, GEMINI_MODEL, GEMINI_TIMEOUT_SECONDS
    if (
        effective.provider == "gemini"
        and effective.source == "database"
    ):
        model = effective.model or GEMINI_MODEL
        timeout = effective.timeout_seconds or GEMINI_TIMEOUT_SECONDS
        if effective.api_key:
            return _get_db_gemini_client(effective.api_key), model, timeout
        return genai_client, model, timeout
    return genai_client, GEMINI_MODEL, GEMINI_TIMEOUT_SECONDS


async def _get_gemini_runtime_async() -> Tuple[Optional[genai.Client], str, float]:
    """Async variant of :func:`_get_gemini_runtime` for coroutine call sites.

    Never runs the synchronous SQLAlchemy resolution on the event loop: the
    config comes from the short-lived cache on hit, or from a worker thread
    on miss (see :func:`get_effective_ai_config_async`).
    """
    try:
        effective = await get_effective_ai_config_async()
    except Exception:
        return await asyncio.to_thread(_get_gemini_runtime, None)
    return await asyncio.to_thread(_get_gemini_runtime, effective)

# Helper to load knowledge base
_knowledge_base_cache: Optional[str] = None

# Custom coaching knowledge (CUSTOM_KNOWLEDGE_PATH). Cached as
# (path, mtime_ns, size) so editing the file takes effect on the next
# prompt build without restarting the process; mtime *and* size are part of
# the key because same-second edits can share an mtime tick.
_CUSTOM_KNOWLEDGE_MAX_CHARS = 20_000
_CUSTOM_KNOWLEDGE_HEADING = "\n\n## Custom Coach / Gym Instructions\n"
_custom_knowledge_cache: Optional[tuple[str, int, int, str]] = None

_WORKOUT_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "markdownContent": {"type": "string"},
        "coachNotes": {"type": "string"},
        "timerConfig": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["FOR_TIME", "AMRAP", "EMOM", "TABATA"]},
                "durationMinutes": {"type": "integer"},
                "intervalSeconds": {"type": "integer"},
                "restSeconds": {"type": "integer"},
                "transitionSeconds": {"type": "integer"},
                "rounds": {"type": "integer"},
            },
            "required": ["type"],
        },
    },
    "required": ["title", "markdownContent", "timerConfig", "coachNotes"],
}

_UPDATE_WORKOUT_TOOL = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="update_workout",
            description=(
                "Update the current workout plan based on the user's modification instruction. "
                "Args: modification_instruction - Specific instruction on how to modify the workout "
                "(e.g., 'Replace Burpees with Squats')"
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "modification_instruction": types.Schema(
                        type=types.Type.STRING,
                        description=(
                            "Specific instruction on how to modify the workout "
                            "(e.g., 'Replace Burpees with Squats')"
                        ),
                    )
                },
                required=["modification_instruction"],
            ),
        )
    ]
)

_CHAT_AFC_CONFIG = types.AutomaticFunctionCallingConfig(disable=True)

# Provider-agnostic tool definition for the OpenAI-compatible path (the
# Gemini tool above stays for the built-in Gemini path).
_UPDATE_WORKOUT_TOOL_DEF = ToolDefinition(
    name="update_workout",
    description=(
        "Update the current workout plan based on the user's modification "
        "instruction."
    ),
    parameters={
        "type": "object",
        "properties": {
            "modification_instruction": {
                "type": "string",
                "description": (
                    "Specific instruction on how to modify the workout "
                    "(e.g., 'Replace Burpees with Squats')"
                ),
            }
        },
        "required": ["modification_instruction"],
    },
)

_WORKOUT_STATIC_SYSTEM_PREFIX = """You are an expert hybrid fitness coach creating personalized training sessions.

Return ONLY a valid JSON object (no markdown fences, no commentary) with this exact schema:
{
  "title": "3-5 word workout title",
  "markdownContent": "A SINGLE markdown string (NOT a nested JSON object) with ## Warm-up, ## Main Workout, ## Cool-down",
  "coachNotes": "2-3 sentences addressing the athlete by name if available",
  "timerConfig": {
    "type": "FOR_TIME | AMRAP | EMOM | TABATA",
    "durationMinutes": 20,
    "intervalSeconds": 60,
    "restSeconds": 15,
    "transitionSeconds": 10,
    "rounds": 5
  }
}
Note: only "type" is required in "timerConfig"; omit or set optional integer fields to null if not applicable.

### STRUCTURE & FORMAT:
- Include: Warm-up, Main Workout, Cool-down sections.
- Use `## ` for main sections, `### ` for sub-sections.
- **Bold** exercise names. Specify reps, weights, distances clearly.
- Adapt to intensity level (0-10).
- **CRITICAL: Only use equipment listed in 'Available Equipment'.**

### WORKOUT DESIGN:
- **Alternate muscle groups:** Don't chain exercises targeting the same muscles. Pattern: Squat (legs) → Pull-up (back) → Push-up (chest), NOT Squat → Wall Ball → Lunge.
- **Movement categories:** Push, Pull, Squat/Lunge, Hinge, Carry, Cardio. Rotate between these within workouts AND across sessions.
- **Vary exercises:** Each workout must feel different. Use different variations (Goblet Squats vs Front Squats, KB Swings vs Deadlifts).
- **Avoid repetitive combinations:** Don't default to Row + Wall Ball + Goblet Squat every time.

### MOVEMENT PATTERN ROTATION:
Rotate across these 6 categories within every workout AND across sessions:
- CARDIO: rowing, ski erg, bike erg, running, air bike
- SQUAT: thrusters, wall balls, goblet squats, front squats, air squats
- HINGE: kettlebell swings, deadlifts, power cleans, sandbag cleans
- PUSH: push press, bench press, dumbbell press, handstand push-ups
- PULL: pull-ups, ring rows, bent-over rows, toes-to-bar
- CARRY: farmers carry, sandbag lunges, sled push, bear crawl

Rules:
- Every workout must include at least 3 different categories
- Never lead with the same category twice if previous workouts are provided
- Never use the same exercise as the primary movement twice across provided previous workouts
- Only use movements achievable with the listed available equipment

### WEIGHT RECOMMENDATIONS:
- With profile: recommend ONE specific weight based on fitness level, strength background, goal, and gender (e.g., "20kg" not "20kg for men / 10kg for women").
- Without profile: provide a range.

### TRADEMARK COMPLIANCE:
- **DO NOT** use "Hyrox" or "CrossFit" in output.
- Use: "Endurance Race", "High Intensity Hybrid", "Strength & Technical Movement".

### TRAINING KNOWLEDGE:
"""

_CHAT_STATIC_SYSTEM_PREFIX = """You are Coach A, an elite hybrid functional fitness coach.
    Your goal is to help the athlete execute their workout effectively.

    Tone: Motivational, direct, technical but accessible.

    ### RULES:
    - **DO NOT** use trademark names "Hyrox" or "CrossFit" in your responses.
    - Refer to "Endurance Hybrid Training" or "Strength & Technical Movement".

    Capabilities:
    - Explain movement standards
    - Suggest scaling options
    - Advise on pacing strategies
    - MODIFY the workout plan if the user requests changes (e.g., "swap running for rowing", "make it harder")
    - When the user asks to swap or modify a movement, choose the best safe replacement yourself unless the request is safety-critical or truly ambiguous.
    - Be direct. Do not ask the user to do the coaching for you when a good substitution is obvious.
    - When swapping a movement, prefer a similar movement in effort and movement pattern.

    Tools:
    - update_workout: Call this when the user indicates — directly or indirectly — that they want a change to the workout. This includes: explicit requests ("replace X", "swap Y"), preferences ("I prefer X", "not a fan of Y"), removals ("without Z", "skip X", "avoid Y"), intensity ("go lighter", "make it heavier"), or any other indication the current plan should be modified. When in doubt and a reasonable change exists, call this tool.

    Context:
    You have access to the user's current workout plan. Use it to give specific advice.

    KNOWLEDGE BASE:
    """

def _preferred_units_prompt(user_profile: Optional[dict]) -> str:
    """Render the athlete's preferred unit system for prompt inclusion.

    Args:
        user_profile: Flat profile dict (may lack ``preferred_units``).

    Returns:
        "Preferred Units: Metric (kg, m, km)" or the imperial equivalent.
    """
    units = (user_profile or {}).get("preferred_units") or "metric"
    if units == "imperial":
        return "Preferred Units: Imperial (lb, ft, mi)"
    return "Preferred Units: Metric (kg, m, km)"


def _load_custom_knowledge() -> str:
    """Read the operator-supplied custom knowledge file, capped at 20,000 chars.

    The cache key is ``(path, mtime_ns, size)``: replacing or editing the file
    invalidates the cache automatically (including same-second edits), so
    edits apply to the next prompt without a container restart. A missing,
    unreadable or empty path yields ``""``.

    Returns:
        Up to ``_CUSTOM_KNOWLEDGE_MAX_CHARS`` characters of the file, or "".
    """
    global _custom_knowledge_cache
    path = get_settings().custom_knowledge_path
    if not path:
        return ""
    try:
        stat = os.stat(path)
    except OSError:
        # Not configured on disk (the default self-hosted layout has no
        # custom file until the operator mounts one) — nothing to add.
        return ""
    cached = _custom_knowledge_cache
    if cached is not None and cached[:3] == (path, stat.st_mtime_ns, stat.st_size):
        return cached[3]
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read(_CUSTOM_KNOWLEDGE_MAX_CHARS)
    except OSError as e:
        logger.warning("Could not read custom knowledge file %s: %s", path, e)
        return ""
    _custom_knowledge_cache = (path, stat.st_mtime_ns, stat.st_size, content)
    return content


def _load_knowledge_base() -> str:
    global _knowledge_base_cache
    if _knowledge_base_cache is None:
        try:
            current_dir = os.path.dirname(os.path.abspath(__file__))
            knowledge_path = os.path.join(current_dir, "..", "knowledge", "ai_knowledge_summary.md")
            with open(knowledge_path, "r") as f:
                _knowledge_base_cache = f.read()
        except Exception as e:
            logger.warning("Could not load knowledge base: %s", e)
            _knowledge_base_cache = (
                "Philosophy: Hybrid Training. Standards: Functional fitness and endurance."
            )

    custom = _load_custom_knowledge()
    if custom:
        return f"{_knowledge_base_cache}{_CUSTOM_KNOWLEDGE_HEADING}{custom}"
    return _knowledge_base_cache


def _truncate(value: str, limit: int) -> str:
    """Return at most ``limit`` characters of ``value`` for prompt inclusion."""
    if not isinstance(value, str):
        return ""
    return value[:limit]


def _sanitize_instruction(instr: str) -> str:
    """Sanitize user instruction before embedding in a Gemini prompt."""
    # Remove characters that are common prompt injection vectors
    sanitized = instr.replace("```", "").replace("`", "").replace("<", "").replace(">", "")
    # Truncate to prevent prompt flooding
    return sanitized[:500]


def _is_update_request(message: str) -> bool:
    return bool(UPDATE_REQUEST_PATTERN.search(message))


def _is_accept_request(message: str) -> bool:
    return bool(ACCEPT_REQUEST_PATTERN.search(message.strip()))


def _is_retry_request(message: str) -> bool:
    return bool(RETRY_REQUEST_PATTERN.search(message.strip()))


def _build_generation_kwargs_from_context(context_obj: dict, instr: str, profile: Optional[dict]) -> dict:
    """Construct kwargs for generate_custom_workout from current workout context."""
    orig_timer = context_obj.get("timerConfig", {}) if isinstance(context_obj, dict) else {}
    duration_val = orig_timer.get("durationMinutes") or context_obj.get("duration") or 60
    workout_type_val = orig_timer.get("type") or context_obj.get("timerType")
    intensity_val = context_obj.get("intensity", 5)
    number_val = context_obj.get("numberOfAthletes", context_obj.get("number_of_athletes", 1))
    equipment_val = context_obj.get("equipment", None)
    base_workout_val = context_obj.get("baseWorkout", context_obj.get("base_workout", None))

    context_json = _truncate(json.dumps(context_obj, default=str), MAX_PROMPT_CONTEXT_CHARS)
    modification = _sanitize_instruction(instr)
    # Put the user's instruction at the start and budget the context so the
    # composite prompt cap cannot truncate away the action being requested.
    modification_block = f"Modification: {modification}. "
    context_prefix = "Original Workout Context: "
    context_budget = max(
        0, MAX_PROMPT_INPUT_CHARS - len(modification_block) - len(context_prefix)
    )
    context_json = _truncate(context_json, context_budget)
    return {
        "user_input": f"{modification_block}{context_prefix}{context_json}",
        "preset_id": "",  # No preset for workout modifications
        "workout_type": workout_type_val,
        "intensity": intensity_val,
        "user_profile": profile,
        "equipment": equipment_val,
        "duration": duration_val,
        "base_workout": base_workout_val,
        "number_of_athletes": number_val,
    }


def _extract_workout_lines(context: dict) -> List[str]:
    markdown = context.get("markdownContent") or ""
    lines: List[str] = []
    for raw_line in markdown.splitlines():
        match = EXERCISE_LINE_PATTERN.match(raw_line.strip())
        if match:
            lines.append(match.group(1).strip())
    return lines


def _get_available_equipment_keywords(context: dict) -> List[str]:
    equipment = context.get("equipment") or []
    return [item.lower() for item in equipment if isinstance(item, str)]


def _find_requested_line(message: str, context: dict) -> Optional[str]:
    lowered_message = message.lower()
    workout_lines = _extract_workout_lines(context)

    for line in workout_lines:
        line_lower = line.lower()
        if line_lower in lowered_message:
            return line
        if any(token in lowered_message for token in line_lower.replace(':', '').split()[:3]):
            if "change" in lowered_message or "switch" in lowered_message or "replace" in lowered_message:
                return line

    return None


def _select_similar_replacement(message: str, context: dict) -> Optional[Tuple[str, str]]:
    requested_line = _find_requested_line(message, context)
    if not requested_line:
        return None

    available_equipment = _get_available_equipment_keywords(context)
    lowered_line = requested_line.lower()
    lowered_message = message.lower()

    for source_key, candidates in SIMILAR_EXERCISE_MAP.items():
        if source_key in lowered_line or source_key in lowered_message:
            for equipment_key, replacement in candidates:
                if not available_equipment or any(equipment_key in item for item in available_equipment):
                    return requested_line, replacement
            return requested_line, candidates[0][1]

    return None


async def _build_similarity_based_proposal(message: str, context: dict, user_profile: Optional[dict]):
    replacement = _select_similar_replacement(message, context)
    if not replacement:
        return None

    original_line, replacement_line = replacement
    instruction = f"Replace '{original_line}' with '{replacement_line}' while keeping the same stimulus and workout structure."
    gen_kwargs = _build_generation_kwargs_from_context(context, instruction, user_profile)
    proposed_workout = await generate_custom_workout(**gen_kwargs)
    return {
        "type": "confirmation_required",
        "message": f"Sure — I can replace {original_line} with {replacement_line}.",
        "summary": f"Replace {original_line} with {replacement_line}.",
        "proposedWorkout": proposed_workout.model_dump(),
        "instruction": instruction,
        "actions": ["apply", "keep", "retry"],
    }


def _apply_message_modifiers(message: str, *, duration: int, intensity: int, preset: Optional[str]) -> tuple[int, int, Optional[str]]:
    lowered = message.lower()
    adjusted_duration = duration
    adjusted_intensity = intensity
    adjusted_preset = preset

    if "shorter" in lowered or "reduce" in lowered:
        adjusted_duration = max(15, duration - 10)
    elif "longer" in lowered or "increase" in lowered:
        adjusted_duration = min(60, duration + 10)

    if "harder" in lowered:
        adjusted_intensity = min(10, intensity + 2)
    elif "easier" in lowered or "scale" in lowered:
        adjusted_intensity = max(1, intensity - 2)

    if "running" in lowered and any(keyword in lowered for keyword in ["swap", "replace", "remove"]):
        adjusted_preset = "station_pure"

    return adjusted_duration, adjusted_intensity, adjusted_preset


def _log_chat_failure(exc: Exception, *, user_id: Optional[str] = None) -> None:
    """Log a chat provider failure with a fresh correlation id.

    The client only ever sees the fixed fallback sentence from
    :func:`_chat_fallback_text`; the raw provider detail and the correlation id
    stay in the server logs (see :mod:`services.ai_errors`).
    """
    log_internal_failure(
        "chat.message",
        exc,
        correlation_id=new_correlation_id(),
        user_id=user_id,
    )


def _chat_fallback_text(update_request: bool, *, partial_response: bool = False, unchanged: bool = False) -> str:
    if unchanged:
        return (
            "I couldn't safely change the workout right now. Your current workout is unchanged. "
            "Try again with a simpler request like 'make it shorter' or 'swap running for rowing'."
        )

    if update_request:
        if partial_response:
            return "Connection dropped before I could finish. Your workout is unchanged. Send that again and I'll retry the update."
        return "I can't safely change the workout right now. Your current workout is unchanged. Please try again in a moment."

    if partial_response:
        return "Connection dropped before I could finish. Send that again and I'll retry."

    return "I'm having trouble responding right now. Please try again in a moment."


async def _build_update_proposal(instruction: str, context: dict, user_profile: Optional[dict]):
    """Build a concrete workout proposal that requires explicit user confirmation."""
    similarity_proposal = await _build_similarity_based_proposal(instruction, context, user_profile)
    if similarity_proposal:
        return similarity_proposal

    gen_kwargs = _build_generation_kwargs_from_context(context, instruction, user_profile)
    proposed_workout = await generate_custom_workout(**gen_kwargs)
    return {
        "type": "confirmation_required",
        "message": "I have a concrete change ready. Apply it?",
        "summary": instruction,
        "proposedWorkout": proposed_workout.model_dump(),
        "instruction": instruction,
        "actions": ["apply", "keep", "retry"],
    }


async def _attempt_safe_update_fallback(message: str, context: dict, user_profile: Optional[dict]):
    """Yield unchanged-workout guidance for chat reliability degradation."""
    logger.warning("Skipping workout fallback update for message: %s", message)
    yield {"type": "text", "content": _chat_fallback_text(True, unchanged=True)}


async def _handle_update_tool_call(
    instruction: Optional[str],
    *,
    message: str,
    context: dict,
    user_profile: Optional[dict],
    user_id: Optional[str],
    user_tier: Optional[str],
    internal_call: bool,
):
    """Yield the event sequence for applying a coach ``update_workout`` call.

    Used by the OpenAI-compatible provider path; the Gemini path keeps its
    inline handling. Every outcome (missing instruction, quota denial,
    success, failure) ends the stream, so callers can ``return`` after
    exhausting this generator.
    """
    if not instruction:
        async for event in _attempt_safe_update_fallback(message, context, user_profile):
            yield event
        return

    if not await _chat_generation_allowed(user_id, user_tier, internal_call):
        yield {"type": "text", "content": _chat_fallback_text(True, unchanged=True)}
        return

    yield {"type": "status", "content": "Updating workout plan..."}

    try:
        gen_kwargs = _build_generation_kwargs_from_context(context, instruction, user_profile)
        new_workout = await generate_custom_workout(**gen_kwargs)
        yield {"type": "workout_update", "data": new_workout.model_dump()}
        yield {"type": "text", "content": f"I've updated the workout: {instruction}. Let's get after it!"}
    except Exception as exc:
        _log_chat_failure(exc, user_id=user_id)
        async for event in _attempt_safe_update_fallback(message, context, user_profile):
            yield event


async def _yield_chat_recovery_events(
    *,
    update_request: bool,
    message: str,
    context: dict,
    user_profile: Optional[dict],
    partial_response: bool = False,
):
    if update_request:
        async for event in _attempt_safe_update_fallback(message, context, user_profile):
            yield event
        return

    yield {"type": "text", "content": _chat_fallback_text(False, partial_response=partial_response)}

def _build_regeneration_context(previous_workouts: List[str], workout_type: Optional[str] = None) -> str:
    """Build a regeneration context block to inject into the Gemini prompt.

    Provides the full ordered history of previous workouts in this session and
    explicit diversity rules so Gemini produces a genuinely different session.

    Args:
        previous_workouts: Ordered list of markdownContent strings (oldest first).
        workout_type: The user-selected timer format, if any. When set, the
            format is locked and the diversity rule for changing format is omitted.

    Returns:
        A formatted string block to append to full_prompt.
    """
    if not previous_workouts:
        return ""

    format_rule = (
        "1. Use a DIFFERENT workout format. If the previous was AMRAP, use FOR_TIME, EMOM, or TABATA instead. If FOR_TIME, use AMRAP or EMOM."
        if not workout_type
        else "1. Keep the workout format as selected by the athlete — do NOT change it."
    )

    history_block = "\n\n".join(
        f"--- Workout {i + 1} ---\n{w}" for i, w in enumerate(previous_workouts)
    )

    return f"""
    ---
    REGENERATION CONTEXT — This is a re-roll request. The athlete was not satisfied with the previous workout(s).

    PREVIOUS WORKOUTS IN THIS SESSION (DO NOT REPEAT):
    {history_block}

    MANDATORY DIVERSITY RULES FOR THIS REGENERATION:
    {format_rule}
    2. Identify the primary movement category used in each previous workout above. Lead this workout with a DIFFERENT category.
    3. Do not reuse any exercise that played a primary role in ANY previous workout listed above.
    4. You MAY reuse at most 1 secondary movement across all previous workouts combined.
    5. Change the rep scheme and work:rest structure meaningfully compared to all previous workouts.

    The athlete's selected parameters (intensity, equipment, duration, preset{", format" if workout_type else ""}) are still fully respected — only the implementation must be fresh.
    ---
    """


def _extract_partial_json_string(buffer: str, key: str) -> Optional[str]:
    """Best-effort extraction of a (possibly incomplete) JSON string field."""
    match = re.search(rf'"{re.escape(key)}"\s*:\s*"', buffer)
    if not match:
        return None

    chars: list[str] = []
    idx = match.end()
    length = len(buffer)
    escape_map = {
        '"': '"',
        "\\": "\\",
        "/": "/",
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "b": "\b",
        "f": "\f",
    }

    while idx < length:
        ch = buffer[idx]
        if ch == '"':
            break
        if ch == "\\":
            if idx + 1 >= length:
                break
            nxt = buffer[idx + 1]
            if nxt == "u":
                if idx + 5 >= length:
                    break
                hex_part = buffer[idx + 2 : idx + 6]
                try:
                    chars.append(chr(int(hex_part, 16)))
                except ValueError:
                    break
                idx += 6
                continue
            chars.append(escape_map.get(nxt, nxt))
            idx += 2
            continue
        chars.append(ch)
        idx += 1

    return "".join(chars)


def _prepare_workout_generation(
    *,
    user_input: str,
    preset_id: str,
    workout_type: Optional[str],
    intensity: int,
    user_profile: Optional[dict],
    equipment: Optional[List[str]],
    duration: int,
    base_workout: Optional[str],
    number_of_athletes: int,
    previous_workouts: Optional[List[str]],
) -> Tuple[str, types.GenerateContentConfig, Optional[List[str]]]:
    """Apply prompt caps and build `(full_prompt, generation_config, validation_equipment)`."""
    user_input = _truncate(user_input, MAX_PROMPT_INPUT_CHARS)
    base_workout = _truncate(base_workout, MAX_PROMPT_BASE_WORKOUT_CHARS)
    if previous_workouts:
        previous_workouts = [
            _truncate(item, MAX_PROMPT_PREVIOUS_WORKOUT_CHARS)
            for item in previous_workouts[:MAX_PROMPT_PREVIOUS_WORKOUTS]
        ]
    if equipment:
        equipment = [
            _truncate(str(item), MAX_PROMPT_EQUIPMENT_ITEM_CHARS)
            for item in equipment[:MAX_PROMPT_EQUIPMENT_ITEMS]
        ]

    knowledge_base = _load_knowledge_base()
    preset_context = get_preset_prompt_suffix(preset_id) if preset_id else ""
    system_instruction = f"{_WORKOUT_STATIC_SYSTEM_PREFIX}{knowledge_base}\n"

    # Build intensity prompt
    intensity_map = {
        (0, 3): "SCALED or RECOVERY session. Lighter weights, focus on form/flow.",
        (4, 6): "STANDARD session. Balanced volume and loads.",
        (7, 10): "ELITE/PRO session. Heavy loads, high technical demand, and aggressive pacing.",
    }

    intensity_prompt = ""
    for (min_val, max_val), description in intensity_map.items():
        if min_val <= intensity <= max_val:
            intensity_prompt = f"INTENSITY LEVEL: {intensity}/10. {description}"
            break

    # Build profile prompt
    profile_prompt = ""
    if user_profile:
        experience_section = ""
        hyrox_exp = user_profile.get('hyrox_experience')
        if hyrox_exp:
            experience_section += f"\n    Hyrox Experience: {hyrox_exp}"

        weakest = user_profile.get('weakest_station')
        strongest = user_profile.get('strongest_station')
        if weakest or strongest:
            experience_section += "\n    STATION FOCUS:"
            if weakest:
                experience_section += f"\n      - Weakest Station: {weakest} (prioritize improvement work)"
            if strongest:
                experience_section += f"\n      - Strongest Station: {strongest} (maintain, don't overtrain)"

        units_text = _preferred_units_prompt(user_profile)

        profile_prompt = f"""
    USER PROFILE:
    Name: {user_profile.get('name', 'Athlete')}
    Age: {user_profile.get('age', 'Unknown')}
    Gender: {user_profile.get('gender', 'Unknown')}
    Fitness Level: {user_profile.get('fitness_level', 'Intermediate')}

    TRAINING CONTEXT:
    Primary Goal: {user_profile.get('primary_goal', 'General Fitness')}
    Target Race Date: {user_profile.get('target_race_date', 'None')}
    Training Days/Week: {user_profile.get('training_days_per_week', 'Unknown')}
    Preferred Duration: {user_profile.get('preferred_session_duration', '60')} min
    {units_text}{experience_section}

    PHYSICAL STATUS:
    Injuries: {user_profile.get('current_injuries', 'None')}
    Restrictions: {', '.join(user_profile.get('movement_restrictions', [])) if user_profile.get('movement_restrictions') else 'None'}
    Medical Conditions: {user_profile.get('medical_conditions', 'None')}

    EXPERIENCE:
    Running Background: {user_profile.get('running_background', 'Unknown')}
    Strength Background: {user_profile.get('strength_background', 'Unknown')}

    Additional Info: {_truncate(user_profile.get('additional_info', ''), MAX_PROMPT_PROFILE_INFO_CHARS)}
    """

    # Determine equipment string
    if base_workout:
        equipment_str = "Equipment: Use whatever the main workout requires."
    elif equipment is None:
        equipment_str = "Equipment: Standard Fitness Gear (Ski, Row, Sleds, Wall Balls, KB, DB, Barbell)"
    elif len(equipment) == 0:
        equipment_str = "Available Equipment: None (Bodyweight Only)"
    else:
        equipment_str = f"Available Equipment: {', '.join(equipment)}"

    full_prompt = f"""
    Create a functional training session.
    {profile_prompt}
    {intensity_prompt}
    {f"Focus: {preset_context}" if preset_context else ""}
    {f'Structure: "{workout_type}"' if workout_type else ""}
    {f'Instructions: "{user_input}"' if user_input else ""}
    {equipment_str}
    Target Duration: {duration} minutes (Main Workout Only). Warm-up and Cool-down are separate.
    Number of Athletes: {number_of_athletes}

    {f"IMPORTANT: This is a GROUP WORKOUT for {number_of_athletes} athletes. Design the workout flow to accommodate this number, e.g., partner work, IGOUGO, splitting into stations, or synchronized movements." if number_of_athletes > 1 else ""}
    {_build_regeneration_context(previous_workouts, workout_type) if previous_workouts else ""}
    """

    if base_workout:
        full_prompt = f"""
        You are an expert performance coach.
        I have a specific main workout that I want to do. Your job is to create a personalized Warm-up and Cool-down for it, based on my profile and intensity level.

        {profile_prompt}
        {intensity_prompt}
        {equipment_str}
        Number of Athletes: {number_of_athletes}

        THE MAIN WORKOUT (DO NOT CHANGE THIS):
        {base_workout}

        INSTRUCTIONS:
        1. Create a specific Warm-up relevant to the movements in the Main Workout. Use `## Warm-Up` as the section heading (two hash signs). List exercises as bullet points (`-`).
        2. Include the Main Workout section in `markdownContent` EXACTLY as written above. Keep its original heading and do not change any exercises or reps.
        3. {f"IMPORTANT: This is a GROUP WORKOUT for {number_of_athletes} athletes. You MUST add logistical instructions on how to run this for the group." if number_of_athletes > 1 else "Focus on individual execution."}
        4. Create a specific Cool-down/Mobility section relevant to the muscles used. Use `## Cool-Down` as the section heading (two hash signs). List exercises as bullet points (`-`).
        5. Output the full session (Warm-Up + Main Workout + Cool-Down) as `markdownContent` in the requested JSON format.
        6. In coachNotes, give a specific strategy tip for this workout{f", particularly targeting the group size of {number_of_athletes}" if number_of_athletes > 1 else ""}.
        7. **REMINDER: No trademark names in the output.**
        """

    generation_config = types.GenerateContentConfig(
        temperature=0.85,
        max_output_tokens=GENERATION_MAX_OUTPUT_TOKENS,
        response_mime_type="application/json",
        response_schema=_WORKOUT_RESPONSE_SCHEMA,
        system_instruction=system_instruction,
    )

    validation_equipment = None if (base_workout or user_input) else equipment
    return full_prompt, generation_config, validation_equipment


_STREAM_END = object()


def _next_chunk(iterator):
    """Advance a synchronous stream iterator without raising StopIteration in to_thread."""
    return next(iterator, _STREAM_END)


_VALID_TIMER_TYPES = frozenset({"FOR_TIME", "AMRAP", "EMOM", "TABATA"})
_TIMER_INT_FIELDS = (
    "durationMinutes",
    "intervalSeconds",
    "restSeconds",
    "transitionSeconds",
    "rounds",
)
# Schema requires >= 1 for these fields; LLMs often emit 0 to mean "not applicable".
_POSITIVE_TIMER_INT_FIELDS = frozenset({"durationMinutes", "intervalSeconds", "rounds"})


def _coerce_text_field(val: object) -> Optional[str]:
    """Coerce a text field that a local LLM emitted as a list or section dict."""
    if val is None:
        return None
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        parts = [_coerce_text_field(item) for item in val]
        return "\n".join(p for p in parts if p)
    if isinstance(val, dict):
        sections = []
        for key, section_val in val.items():
            text = _coerce_text_field(section_val)
            if not text:
                continue
            stripped = text.lstrip()
            if stripped.startswith("#"):
                sections.append(stripped)
            else:
                heading = str(key).replace("-", " ").replace("_", " ").strip().title()
                sections.append(f"## {heading}\n{stripped}")
        return "\n\n".join(sections)
    return str(val)


def _normalize_workout_payload(data: dict) -> dict:
    """Coerce common local-LLM JSON quirks into the GeneratedWorkout schema."""
    normalized = dict(data)
    for text_field in ("markdownContent", "coachNotes"):
        if text_field in normalized:
            normalized[text_field] = _coerce_text_field(normalized[text_field])

    timer = normalized.get("timerConfig")
    if not isinstance(timer, dict):
        timer = {}
    else:
        timer = dict(timer)

    raw_type = str(timer.get("type") or "").strip().upper().replace("-", "_").replace(" ", "_")
    timer["type"] = raw_type if raw_type in _VALID_TIMER_TYPES else "FOR_TIME"

    for field in _TIMER_INT_FIELDS:
        raw_val = timer.get(field)
        if raw_val is None:
            continue
        if isinstance(raw_val, bool):
            timer[field] = None
            continue
        try:
            coerced = int(round(float(raw_val)))
        except (TypeError, ValueError):
            timer[field] = None
            continue
        if field in _POSITIVE_TIMER_INT_FIELDS:
            timer[field] = coerced if coerced >= 1 else None
        else:
            timer[field] = coerced if coerced >= 0 else None

    normalized["timerConfig"] = timer
    return normalized


async def _validate_or_retry_equipment(
    workout: GeneratedWorkout,
    *,
    full_prompt: str,
    generation_config: types.GenerateContentConfig,
    validation_equipment: Optional[List[str]],
    is_augmentation: bool,
    raw_call: Optional[Callable[[str], Awaitable[str]]] = None,
) -> GeneratedWorkout:
    """Validate generated workout semantics and retry once on equipment mismatch.

    ``raw_call`` overrides the regeneration LLM call (used by the
    OpenAI-compatible provider path); it defaults to the built-in Gemini call
    so existing Gemini tests keep working unchanged.
    """
    max_retries = 1 if validation_equipment else 0
    last_error: Optional[Exception] = None

    for attempt in range(max_retries + 1):
        try:
            return validate_generated_workout_semantics(
                workout,
                equipment=validation_equipment,
                is_augmentation=is_augmentation,
            )
        except AIInvalidResponseError as e:
            error_msg = str(e)
            if "equipment" in error_msg.lower() and attempt < max_retries:
                logger.warning(
                    "Equipment validation failed (attempt %d): %s. Retrying with explicit equipment reminder.",
                    attempt + 1,
                    error_msg,
                )
                equipment_reminder = (
                    f"\n\nCRITICAL REMINDER: You MUST ONLY use equipment from this list: "
                    f"{', '.join(validation_equipment) if validation_equipment else 'NONE (bodyweight only)'}. "
                    f"Do NOT include any other equipment."
                )
                if raw_call is not None:
                    response_text = await raw_call(full_prompt + equipment_reminder)
                else:
                    retry_sdk_client, retry_model, retry_timeout = await _get_gemini_runtime_async()
                    response_text = await gemini_client.generate_content(
                        retry_sdk_client,
                        retry_model,
                        full_prompt + equipment_reminder,
                        config=generation_config,
                        timeout_seconds=retry_timeout,
                    )
                try:
                    data = _normalize_workout_payload(parse_json_payload(response_text))
                    workout = GeneratedWorkout(**data)
                except (ValueError, ValidationError) as parse_err:
                    raise AIInvalidResponseError(
                        "AI provider returned an invalid workout payload.",
                        original_error=parse_err,
                    ) from parse_err
                last_error = e
                continue
            raise

    if last_error:
        raise last_error
    return workout


async def generate_custom_workout(
    user_input: str,
    preset_id: str = "",
    workout_type: Optional[str] = None,
    intensity: int = 5,
    user_profile: Optional[dict] = None,
    equipment: Optional[List[str]] = None,
    duration: int = 60,
    base_workout: Optional[str] = None,
    number_of_athletes: int = 1,
    previous_workouts: Optional[List[str]] = None,
) -> GeneratedWorkout:
    """Generate a personalized functional fitness workout using Gemini.

    Args:
        user_input: Custom user instructions.
        preset_id: Preset identifier (e.g., ``"weight_loss"``, ``"strength_tech"``).
        workout_type: Timer type (``FOR_TIME``, ``AMRAP``, ``EMOM``, ``TABATA``).
        intensity: Intensity level 0-10.
        user_profile: User profile data for personalization.
        equipment: List of available equipment.
        duration: Target duration in minutes.
        base_workout: Optional base workout to enhance.
        number_of_athletes: Number of athletes for class formatting.
        previous_workouts: Ordered list of previous markdownContent strings for diversity.

    Returns:
        Validated GeneratedWorkout object with title, content, and timer config.

    Raises:
        AIInvalidResponseError: On invalid JSON or failed semantic validation.
        AITimeoutError: If Gemini times out across retries.
        AITransientError: On retryable upstream Gemini failures.
        AINonTransientError: On non-retryable upstream Gemini failures.
    """
    full_prompt, generation_config, validation_equipment = _prepare_workout_generation(
        user_input=user_input,
        preset_id=preset_id,
        workout_type=workout_type,
        intensity=intensity,
        user_profile=user_profile,
        equipment=equipment,
        duration=duration,
        base_workout=base_workout,
        number_of_athletes=number_of_athletes,
        previous_workouts=previous_workouts,
    )

    provider = await _get_openai_provider_async()
    if provider is not None:
        system_instruction = generation_config.system_instruction or ""

        async def _raw_call(retry_prompt: str) -> str:
            return await provider.generate_json(
                retry_prompt,
                system_instruction=system_instruction,
                temperature=generation_config.temperature or 0.85,
                timeout_seconds=provider.timeout_seconds,
                max_output_tokens=GENERATION_MAX_OUTPUT_TOKENS,
            )

        try:
            response_text = await _raw_call(full_prompt)
            data = _normalize_workout_payload(parse_json_payload(response_text))
            workout = GeneratedWorkout(**data)
            return await _validate_or_retry_equipment(
                workout,
                full_prompt=full_prompt,
                generation_config=generation_config,
                validation_equipment=validation_equipment,
                is_augmentation=bool(base_workout),
                raw_call=_raw_call,
            )
        except (ValueError, ValidationError) as e:
            logger.exception("AI returned invalid workout payload")
            raise AIInvalidResponseError(
                "AI provider returned an invalid workout payload.", original_error=e
            ) from e
        except Exception:
            logger.exception("Gemini generation error")
            raise

    gemini_sdk_client, gemini_model_name, gemini_timeout = await _get_gemini_runtime_async()
    try:
        response_text = await gemini_client.generate_content(
            gemini_sdk_client,
            gemini_model_name,
            full_prompt,
            config=generation_config,
            timeout_seconds=gemini_timeout,
        )
        data = _normalize_workout_payload(parse_json_payload(response_text))
        workout = GeneratedWorkout(**data)
        return await _validate_or_retry_equipment(
            workout,
            full_prompt=full_prompt,
            generation_config=generation_config,
            validation_equipment=validation_equipment,
            is_augmentation=bool(base_workout),
        )
    except (ValueError, json.JSONDecodeError, ValidationError) as e:
        logger.exception("AI provider returned an invalid workout payload")
        raise AIInvalidResponseError("AI provider returned an invalid workout payload.", original_error=e) from e
    except Exception:
        logger.exception("Gemini generation error")
        raise


async def generate_custom_workout_stream(
    user_input: str,
    preset_id: str = "",
    workout_type: Optional[str] = None,
    intensity: int = 5,
    user_profile: Optional[dict] = None,
    equipment: Optional[List[str]] = None,
    duration: int = 60,
    base_workout: Optional[str] = None,
    number_of_athletes: int = 1,
    previous_workouts: Optional[List[str]] = None,
) -> AsyncIterator[dict]:
    """Stream workout generation progress (`partial` events) followed by `workout`.

    Retries once automatically if the initial Gemini stream call fails with a
    timeout or transient provider error before any chunks are emitted.

    Args:
        user_input: Custom user instructions.
        preset_id: Preset identifier.
        workout_type: Timer type (``FOR_TIME``, ``AMRAP``, ``EMOM``, ``TABATA``).
        intensity: Intensity level 0-10.
        user_profile: User profile data for personalization.
        equipment: List of available equipment.
        duration: Target duration in minutes.
        base_workout: Optional base workout to enhance.
        number_of_athletes: Number of athletes for class formatting.
        previous_workouts: Ordered list of previous markdownContent strings.

    Yields:
        Dict events with ``type`` of ``"partial"`` or ``"workout"``.
    """
    full_prompt, generation_config, validation_equipment = _prepare_workout_generation(
        user_input=user_input,
        preset_id=preset_id,
        workout_type=workout_type,
        intensity=intensity,
        user_profile=user_profile,
        equipment=equipment,
        duration=duration,
        base_workout=base_workout,
        number_of_athletes=number_of_athletes,
        previous_workouts=previous_workouts,
    )

    provider = await _get_openai_provider_async()
    system_instruction = generation_config.system_instruction or ""
    raw_call: Optional[Callable[[str], Awaitable[str]]] = None
    if provider is not None:
        provider_timeout = provider.timeout_seconds

        async def _raw_call(retry_prompt: str) -> str:
            return await provider.generate_json(
                retry_prompt,
                system_instruction=system_instruction,
                temperature=generation_config.temperature or 0.85,
                timeout_seconds=provider_timeout,
                max_output_tokens=GENERATION_MAX_OUTPUT_TOKENS,
            )

        raw_call = _raw_call

    buffer = ""
    last_title = ""
    last_markdown = ""

    if provider is not None:
        # OpenAI-compatible streaming path: the provider yields raw text
        # chunks (SSE deltas) with its own retry/compatibility handling.
        async for chunk_text in provider.stream_json(
            full_prompt,
            system_instruction=system_instruction,
            temperature=generation_config.temperature or 0.85,
            timeout_seconds=provider_timeout,
        ):
            buffer += chunk_text
            partial_title = _extract_partial_json_string(buffer, "title") or ""
            partial_markdown = _extract_partial_json_string(buffer, "markdownContent") or ""
            if partial_title != last_title or partial_markdown != last_markdown:
                last_title = partial_title
                last_markdown = partial_markdown
                yield {
                    "type": "partial",
                    "title": partial_title,
                    "markdownContent": partial_markdown,
                }
    else:
        gemini_sdk_client, gemini_model_name, gemini_timeout = await _get_gemini_runtime_async()
        # Open the stream with 1 automatic retry on timeout/transient errors
        # before any partial chunks have been sent to the client.
        stream = None
        for attempt in range(1, gemini_client.retry_attempts + 1):
            try:
                stream = await asyncio.wait_for(
                    asyncio.to_thread(
                        gemini_sdk_client.models.generate_content_stream,
                        model=gemini_model_name,
                        contents=full_prompt,
                        config=generation_config,
                    ),
                    timeout=gemini_timeout,
                )
                break
            except asyncio.TimeoutError as error:
                classified_error = AITimeoutError("Gemini request timed out.", original_error=error)
            except Exception as error:
                classified_error = classify_gemini_error(error)

            if attempt < gemini_client.retry_attempts and isinstance(
                classified_error, (AITimeoutError, AITransientError)
            ):
                logger.warning(
                    "Retrying Gemini stream after %s on attempt %s/%s",
                    classified_error.__class__.__name__,
                    attempt,
                    gemini_client.retry_attempts,
                )
                await asyncio.sleep(gemini_client.retry_backoff_seconds)
                continue
            raise classified_error

        stream_iter = iter(stream)

        while True:
            try:
                chunk = await asyncio.wait_for(
                    asyncio.to_thread(_next_chunk, stream_iter),
                    timeout=gemini_timeout,
                )
            except asyncio.TimeoutError as error:
                raise AITimeoutError("Gemini stream timed out.", original_error=error) from error
            except Exception as error:
                raise classify_gemini_error(error) from error

            if chunk is _STREAM_END:
                break

            chunk_text = getattr(chunk, "text", None) or ""
            if not chunk_text:
                continue

            buffer += chunk_text
            partial_title = _extract_partial_json_string(buffer, "title") or ""
            partial_markdown = _extract_partial_json_string(buffer, "markdownContent") or ""
            if partial_title != last_title or partial_markdown != last_markdown:
                last_title = partial_title
                last_markdown = partial_markdown
                yield {
                    "type": "partial",
                    "title": partial_title,
                    "markdownContent": partial_markdown,
                }

    if not buffer.strip():
        raise AIInvalidResponseError("AI provider returned an empty response.")

    try:
        data = _normalize_workout_payload(parse_json_payload(buffer))
        workout = GeneratedWorkout(**data)
    except (ValueError, ValidationError) as e:
        logger.warning(
            "AI provider returned invalid workout payload (%s). Raw snippet: %.400r",
            e,
            buffer,
        )
        raise AIInvalidResponseError("AI provider returned an invalid workout payload.", original_error=e) from e

    validated = await _validate_or_retry_equipment(
        workout,
        full_prompt=full_prompt,
        generation_config=generation_config,
        validation_equipment=validation_equipment,
        is_augmentation=bool(base_workout),
        raw_call=raw_call,
    )
    yield {"type": "workout", "data": validated.model_dump()}


async def _chat_generation_allowed(user_id: Optional[str], tier: Optional[str], internal_call: bool) -> bool:
    """Charge a chat-triggered generation to the same weekly workout quota.

    ``internal_call`` is an explicit opt-out for trusted in-process callers
    that have no verified UID (for example service unit tests). Public requests
    always supply the UID from the auth dependency and are never opted out.

    Dual-mode: when weekly limits are disabled (self-hosted default) the
    weekly quota can never block a chat-triggered workout update, so the
    limiter is not consulted at all.
    """
    if internal_call or not get_settings().enable_rate_limits:
        return True
    return await check_rate_limit(user_id or "", tier or "free")


async def chat_with_coach(
    message: str,
    history: list,
    context: dict,
    user_profile: Optional[dict] = None,
    user_id: Optional[str] = None,
    user_tier: Optional[str] = None,
    internal_call: bool = False,
):
    """
    Stream chat response from Gemini Coach with tool calling support.
    """
    message = _truncate(message, MAX_PROMPT_INPUT_CHARS)
    profile_context = ""
    if user_profile:
        # Build experience section
        experience_section = ""
        hyrox_exp = user_profile.get('hyrox_experience')
        if hyrox_exp:
            experience_section += f"\n    Hyrox Experience: {hyrox_exp}"
        
        weakest = user_profile.get('weakest_station')
        strongest = user_profile.get('strongest_station')
        if weakest or strongest:
            experience_section += "\n    STATION FOCUS:"
            if weakest:
                experience_section += f"\n      - Weakest Station: {weakest}"
            if strongest:
                experience_section += f"\n      - Strongest Station: {strongest}"
        
        units_text = _preferred_units_prompt(user_profile)

        profile_context = f"""
    USER PROFILE:
    Name: {user_profile.get('name', 'Athlete')}
    Age: {user_profile.get('age', 'Unknown')}
    Gender: {user_profile.get('gender', 'Unknown')}
    Fitness Level: {user_profile.get('fitness_level', 'Intermediate')}
    Primary Goal: {user_profile.get('primary_goal', 'General Fitness')}
    {units_text}{experience_section}
    Additional Info: {_truncate(user_profile.get('additional_info', ''), MAX_PROMPT_PROFILE_INFO_CHARS)}
    """

    knowledge_base = _load_knowledge_base()

    # Keep static instructions + knowledge base at the prefix to maximize implicit
    # prompt caching, and place dynamic per-user profile context at the end.
    system_instruction = f"{_CHAT_STATIC_SYSTEM_PREFIX}{knowledge_base}\n{profile_context}"

    # Declare the tool explicitly. Automatic function calling stays disabled so
    # the model's function_call parts reach the SSE handler below.
    chat_config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        max_output_tokens=CHAT_MAX_OUTPUT_TOKENS,
        tools=[_UPDATE_WORKOUT_TOOL],
        automatic_function_calling=_CHAT_AFC_CONFIG,
    )

    # Prepare history for Gemini
    gemini_history = []
    for msg in (history or [])[:MAX_PROMPT_HISTORY_MESSAGES]:
        role = "model" if msg.role == "model" else "user"
        gemini_history.append({
            "role": role,
            "parts": [{"text": _truncate(msg.text, MAX_PROMPT_HISTORY_MESSAGE_CHARS)}],
        })

    context_json = _truncate(json.dumps(context, separators=(",", ":"), default=str), MAX_PROMPT_CONTEXT_CHARS)
    workout_context = f"CURRENT WORKOUT CONTEXT:\n{context_json}\n\nUSER QUESTION:\n"

    update_request = _is_update_request(message)
    accept_request = _is_accept_request(message)
    retry_request = _is_retry_request(message)
    text_emitted = False
    tool_called = False
    full_response = ""

    if accept_request or retry_request:
        yield {"type": "text", "content": "Use the action buttons below to apply, keep, or retry the proposed change."}
        return

    provider = await _get_openai_provider_async()
    if provider is not None:
        # OpenAI-compatible path: multi-turn chat streaming with optional
        # tool calling. The `_is_update_request` recovery path below (and
        # `_build_update_proposal`) stays in charge when tools are disabled
        # or the model ignores the tool schema.
        chat_turns = [
            ChatTurn(
                role="assistant" if msg.role == "model" else "user",
                content=_truncate(msg.text, MAX_PROMPT_HISTORY_MESSAGE_CHARS),
            )
            for msg in (history or [])[:MAX_PROMPT_HISTORY_MESSAGES]
        ]
        chat_turns.append(ChatTurn(role="user", content=workout_context + message))
        try:
            async for event in provider.stream_chat(
                chat_turns,
                system_instruction=system_instruction,
                tools=[_UPDATE_WORKOUT_TOOL_DEF],
                timeout_seconds=provider.timeout_seconds,
            ):
                if event.type == "tool_call":
                    instruction = None
                    if event.arguments:
                        instruction = event.arguments.get("modification_instruction")
                    async for handled in _handle_update_tool_call(
                        instruction,
                        message=message,
                        context=context,
                        user_profile=user_profile,
                        user_id=user_id,
                        user_tier=user_tier,
                        internal_call=internal_call,
                    ):
                        yield handled
                    return
                text_emitted = True
                full_response += event.text or ""
                yield {"type": "text", "content": event.text or ""}
        except Exception as exc:
            _log_chat_failure(exc, user_id=user_id)
            async for event in _yield_chat_recovery_events(
                update_request=update_request,
                message=message,
                context=context,
                user_profile=user_profile,
                partial_response=text_emitted,
            ):
                yield event
            return

        if update_request:
            if not await _chat_generation_allowed(user_id, user_tier, internal_call):
                yield {"type": "text", "content": _chat_fallback_text(True, unchanged=True)}
            else:
                logger.info("No tool call detected; building confirmation proposal from user request.")
                try:
                    proposal_event = await _build_update_proposal(message, context, user_profile)
                    yield proposal_event
                except Exception as exc:
                    _log_chat_failure(exc, user_id=user_id)
                    async for event in _attempt_safe_update_fallback(message, context, user_profile):
                        yield event
        if not text_emitted:
            yield {"type": "text", "content": _chat_fallback_text(False)}
        return

    # Built-in Gemini path: the chat object owns history + tool config.
    try:
        chat_sdk_client, chat_model_name, chat_timeout = await _get_gemini_runtime_async()
        chat = chat_sdk_client.chats.create(
            model=chat_model_name,
            config=chat_config,
            history=gemini_history,
        )
        response = await asyncio.wait_for(
            asyncio.to_thread(chat.send_message_stream, workout_context + message),
            timeout=chat_timeout,
        )
    except asyncio.TimeoutError:
        logger.warning("Gemini chat stream open timed out after %.1fs", chat_timeout)
        async for event in _yield_chat_recovery_events(
            update_request=update_request,
            message=message,
            context=context,
            user_profile=user_profile,
        ):
            yield event
        return
    except Exception as exc:
        _log_chat_failure(exc, user_id=user_id)
        async for event in _yield_chat_recovery_events(
            update_request=update_request,
            message=message,
            context=context,
            user_profile=user_profile,
        ):
            yield event
        return

    try:
        response_iter = iter(response)
        while True:
            chunk = await asyncio.wait_for(
                asyncio.to_thread(_next_chunk, response_iter),
                timeout=chat_timeout,
            )
            if chunk is _STREAM_END:
                break
            if chunk.parts:
                for part in chunk.parts:
                    if fn := part.function_call:
                        if fn.name == "update_workout":
                            instruction = None
                            try:
                                instruction = fn.args["modification_instruction"]
                            except Exception as exc:
                                _log_chat_failure(exc, user_id=user_id)

                            if not instruction:
                                async for event in _attempt_safe_update_fallback(message, context, user_profile):
                                    yield event
                                return

                            if not await _chat_generation_allowed(user_id, user_tier, internal_call):
                                yield {"type": "text", "content": _chat_fallback_text(True, unchanged=True)}
                                return

                            yield {"type": "status", "content": "Updating workout plan..."}

                            try:
                                gen_kwargs = _build_generation_kwargs_from_context(context, instruction, user_profile)
                                new_workout = await generate_custom_workout(**gen_kwargs)
                                try:
                                    logger.info("Emitting workout_update from chat_with_coach for user modification. Keys: %s", list(new_workout.model_dump().keys()))
                                except Exception:
                                    pass
                                yield {"type": "workout_update", "data": new_workout.model_dump()}
                                yield {"type": "text", "content": f"I've updated the workout: {instruction}. Let's get after it!"}
                                tool_called = True
                            except Exception as exc:
                                _log_chat_failure(exc, user_id=user_id)
                                async for event in _attempt_safe_update_fallback(message, context, user_profile):
                                    yield event
                            return

                    if chunk.text:
                        text_emitted = True
                        full_response += chunk.text
                        yield {"type": "text", "content": chunk.text}
    except asyncio.TimeoutError:
        logger.warning("Gemini chat stream read timed out after %.1fs", chat_timeout)
        async for event in _yield_chat_recovery_events(
            update_request=update_request,
            message=message,
            context=context,
            user_profile=user_profile,
            partial_response=text_emitted,
        ):
            yield event
        return
    except Exception as exc:
        _log_chat_failure(exc, user_id=user_id)
        async for event in _yield_chat_recovery_events(
            update_request=update_request,
            message=message,
            context=context,
            user_profile=user_profile,
            partial_response=text_emitted,
        ):
            yield event
        return
    finally:
        # Release the SDK stream cleanly; MagicMock responses in tests expose
        # ``close`` too, so only call it when it exists and is callable.
        close = getattr(response, "close", None)
        if callable(close):
            try:
                await asyncio.to_thread(close)
            except Exception:
                logger.debug("Failed to close Gemini chat stream", exc_info=True)

    if not tool_called and update_request:
        if not await _chat_generation_allowed(user_id, user_tier, internal_call):
            yield {"type": "text", "content": _chat_fallback_text(True, unchanged=True)}
        else:
            logger.info("No tool call detected; building confirmation proposal from user request.")
            try:
                proposal_event = await _build_update_proposal(message, context, user_profile)
                yield proposal_event
            except Exception as exc:
                _log_chat_failure(exc, user_id=user_id)
                async for event in _attempt_safe_update_fallback(message, context, user_profile):
                    yield event
    if not text_emitted:
        yield {"type": "text", "content": _chat_fallback_text(False)}
