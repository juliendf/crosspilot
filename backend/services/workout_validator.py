from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Set

try:
    from models.workout import GeneratedWorkout, TimerConfig
    from services.ai_client import AIInvalidResponseError
except Exception:
    from backend.models.workout import GeneratedWorkout, TimerConfig
    from backend.services.ai_client import AIInvalidResponseError


SECTION_PATTERNS: Dict[str, tuple[str, ...]] = {
    "warm-up": (r"warm[\s-]?up",),
    "main": (
        r"main(?:\s+workout)?",
        r"workout",
        r"main\s+set",
        r"conditioning",
        r"metcon",
    ),
    "cool-down": (r"cool[\s-]?down",),
}

EQUIPMENT_KEYWORDS: Dict[str, tuple[str, ...]] = {
    "rower": ("rower", "rowing machine", "erg", "row"),
    "ski erg": ("ski erg", "skierg", "ski-erg", "ski"),
    "bike": ("bike", "echo bike", "air bike", "assault bike"),
    "kettlebell": ("kettlebell", "kb"),
    "dumbbell": ("dumbbell", "db", "dumbbells"),
    "barbell": ("barbell",),
    "wall ball": ("wall ball", "wallball", "wall balls"),
    "sled": ("sled",),
    "sandbag": ("sandbag",),
    "pull-up bar": ("pull-up bar", "pull up bar", "rig", "bar"),
    "box": ("box jump", "plyo box", "box"),
    "jump rope": ("jump rope", "rope", "double unders", "double-unders"),
}


def validate_generated_workout_semantics(
    workout: GeneratedWorkout,
    equipment: Optional[List[str]] = None,
    is_augmentation: bool = False,
) -> GeneratedWorkout:
    """Validate high-value semantic constraints for generated workouts.

    Args:
        workout: Parsed generated workout.
        equipment: Equipment list supplied to generation.
        is_augmentation: True when augmenting an existing workout (warm-up/cool-down
            are added around a benchmark whose heading won't match generic keywords).

    Returns:
        The validated workout unchanged.

    Raises:
        AIInvalidResponseError: If the workout is semantically inconsistent.
    """
    _validate_timer_config(workout.timerConfig)
    _validate_markdown_sections(workout.markdownContent, is_augmentation=is_augmentation)
    _validate_equipment_constraints(workout.markdownContent, equipment)
    return workout


def _validate_timer_config(timer_config: TimerConfig) -> None:
    timer_type = timer_config.type

    if timer_type == "AMRAP":
        if not _positive(timer_config.durationMinutes):
            raise AIInvalidResponseError("AMRAP workouts require durationMinutes.")
        return

    if timer_type == "FOR_TIME":
        return

    if timer_type == "EMOM":
        # Recover missing intervalSeconds from durationMinutes + rounds
        if not _positive(timer_config.intervalSeconds):
            if _positive(timer_config.durationMinutes) and _positive(timer_config.rounds):
                timer_config.intervalSeconds = (timer_config.durationMinutes * 60) // timer_config.rounds
            elif _positive(timer_config.durationMinutes):
                # Default: 1-minute intervals
                timer_config.intervalSeconds = 60
                timer_config.rounds = timer_config.durationMinutes
            else:
                raise AIInvalidResponseError("EMOM workouts require intervalSeconds.")
        # Recover missing rounds from durationMinutes + intervalSeconds
        if not _positive(timer_config.rounds):
            if _positive(timer_config.durationMinutes):
                timer_config.rounds = (timer_config.durationMinutes * 60) // timer_config.intervalSeconds
            else:
                raise AIInvalidResponseError("EMOM workouts require rounds.")
        # Gemini occasionally sets restSeconds on EMOM — strip it rather than fail
        timer_config.restSeconds = None
        # Fix inconsistent durationMinutes rather than fail
        expected_seconds = timer_config.rounds * (timer_config.intervalSeconds + (timer_config.transitionSeconds or 0))
        expected_minutes = expected_seconds / 60
        if timer_config.durationMinutes is None or math.fabs(timer_config.durationMinutes - expected_minutes) > 1:
            timer_config.durationMinutes = round(expected_minutes)
        return

    if timer_type == "TABATA":
        if not _positive(timer_config.intervalSeconds):
            raise AIInvalidResponseError("TABATA workouts require intervalSeconds.")
        # Default missing restSeconds to standard TABATA rest rather than fail
        if timer_config.restSeconds is None or timer_config.restSeconds < 0:
            timer_config.restSeconds = 10
        if not _positive(timer_config.rounds):
            raise AIInvalidResponseError("TABATA workouts require rounds.")
        # Gemini occasionally sets transitionSeconds on TABATA — strip it rather than fail
        timer_config.transitionSeconds = None
        # Fix inconsistent durationMinutes rather than fail
        expected_seconds = timer_config.rounds * (timer_config.intervalSeconds + timer_config.restSeconds)
        expected_minutes = expected_seconds / 60
        if timer_config.durationMinutes is None or math.fabs(timer_config.durationMinutes - expected_minutes) > 1:
            timer_config.durationMinutes = round(expected_minutes)


def _validate_markdown_sections(markdown_content: str, is_augmentation: bool = False) -> None:
    normalized = markdown_content.lower()
    if not markdown_content.strip():
        raise AIInvalidResponseError("Workout markdown must not be empty.")

    missing_sections = [
        section_name
        for section_name, patterns in SECTION_PATTERNS.items()
        if not any(re.search(pattern, normalized) for pattern in patterns)
    ]
    if missing_sections and len(missing_sections) >= 2:
        raise AIInvalidResponseError(
            f"Workout markdown is missing required section(s): {', '.join(missing_sections)}."
        )

    bullet_lines = [line.strip() for line in markdown_content.splitlines() if line.strip().startswith(("-", "*", "•"))]
    if len(bullet_lines) < 3:
        raise AIInvalidResponseError("Workout markdown must contain enough actionable workout content.")

    heading_lines = [line.strip() for line in markdown_content.splitlines() if line.strip().startswith("#")]
    has_main_heading = any(
        re.search(r"(main(?:\s+workout)?|workout|main\s+set|conditioning|metcon)", line, re.IGNORECASE)
        for line in heading_lines
    )

    body_after_warmup = _extract_body_after_section(markdown_content, r"warm[\s-]?up")
    if not is_augmentation and not has_main_heading and not body_after_warmup:
        raise AIInvalidResponseError("Workout markdown must include a non-empty main workout section.")


def _extract_body_after_section(markdown_content: str, section_pattern: str) -> str:
    match = re.search(
        rf"^##?\s*{section_pattern}.*?$",
        markdown_content,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if not match:
        return ""

    remaining = markdown_content[match.end():]
    next_heading = re.search(r"^##?\s*", remaining, flags=re.MULTILINE)
    content = remaining[:next_heading.start()] if next_heading else remaining
    return content.strip()


def _validate_equipment_constraints(markdown_content: str, equipment: Optional[List[str]]) -> None:
    if equipment is None:
        return

    text = markdown_content.lower()
    mentioned_equipment = _extract_mentioned_equipment(text)

    if not equipment:
        if mentioned_equipment:
            raise AIInvalidResponseError(
                f"Workout uses equipment despite bodyweight-only request: {', '.join(sorted(mentioned_equipment))}."
            )
        return

    allowed_keywords = _normalize_allowed_equipment(equipment)
    unsupported = sorted(item for item in mentioned_equipment if item not in allowed_keywords)
    if unsupported:
        raise AIInvalidResponseError(
            f"Workout uses equipment not listed as available: {', '.join(unsupported)}."
        )


def _extract_mentioned_equipment(text: str) -> Set[str]:
    mentioned: Set[str] = set()
    for canonical_name, keywords in EQUIPMENT_KEYWORDS.items():
        if any(keyword in text for keyword in keywords):
            mentioned.add(canonical_name)
    return mentioned


def _normalize_allowed_equipment(equipment: List[str]) -> Set[str]:
    allowed: Set[str] = set()
    for raw_item in equipment:
        normalized_item = raw_item.lower().strip()
        for canonical_name, keywords in EQUIPMENT_KEYWORDS.items():
            if normalized_item == canonical_name or any(keyword in normalized_item for keyword in keywords):
                allowed.add(canonical_name)
    return allowed


def _positive(value: Optional[int]) -> bool:
    return value is not None and value > 0
