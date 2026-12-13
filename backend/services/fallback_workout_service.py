from __future__ import annotations

from typing import Dict, List, Optional

try:
    from models.workout import GeneratedWorkout, TimerConfig
    from services.workout_validator import validate_generated_workout_semantics
except Exception:
    from backend.models.workout import GeneratedWorkout, TimerConfig
    from backend.services.workout_validator import validate_generated_workout_semantics


BODYWEIGHT_MOVEMENTS = [
    "20 air squats",
    "15 push-ups",
    "12 reverse lunges (each side)",
    "10 burpees",
    "30 mountain climbers",
    "40-second plank hold",
]

EQUIPMENT_MOVEMENTS = {
    "rower": "300m row",
    "ski erg": "250m ski erg",
    "bike": "45-second bike effort",
    "kettlebell": "16 kettlebell swings",
    "dumbbell": "12 dumbbell thrusters",
    "barbell": "10 barbell front squats",
    "wall ball": "20 wall balls",
    "sled": "20m sled push",
    "sandbag": "12 sandbag shouldering reps",
    "pull-up bar": "8 pull-ups",
    "box": "16 box step-overs",
    "jump rope": "60 single unders",
}

DEFAULT_EQUIPMENT_PRIORITY = ["rower", "ski erg", "bike", "kettlebell", "dumbbell", "wall ball", "box"]


def build_fallback_workout(
    structure: Optional[str],
    duration: int,
    equipment: Optional[List[str]],
    intensity: int,
    preset: Optional[str],
    number_of_athletes: int = 1,
    user_profile: Optional[dict] = None,
) -> GeneratedWorkout:
    """Build a deterministic fallback workout when AI generation fails."""
    normalized_structure = (structure or "AMRAP").upper()
    normalized_equipment = _normalize_equipment(equipment)
    is_bodyweight_only = equipment == []

    main_lines = _build_main_workout_lines(
        structure=normalized_structure,
        duration=duration,
        equipment=normalized_equipment,
        is_bodyweight_only=is_bodyweight_only,
        preset=preset,
    )
    warm_up = _build_warm_up(normalized_equipment, is_bodyweight_only, preset)
    cool_down = _build_cool_down()
    markdown_content = "\n".join([
        "## Warm-up",
        *[f"- {line}" for line in warm_up],
        "",
        "## Main Workout",
        *[f"- {line}" for line in main_lines],
        "",
        "## Cool-down",
        *[f"- {line}" for line in cool_down],
    ])

    workout = GeneratedWorkout(
        title=_build_title(normalized_structure, preset),
        markdownContent=markdown_content,
        timerConfig=_build_timer_config(normalized_structure, duration),
        coachNotes=_build_coach_notes(
            duration=duration,
            intensity=intensity,
            number_of_athletes=number_of_athletes,
            user_profile=user_profile,
        ),
    )
    return validate_generated_workout_semantics(workout, equipment=equipment)


def _build_main_workout_lines(
    *,
    structure: str,
    duration: int,
    equipment: List[str],
    is_bodyweight_only: bool,
    preset: Optional[str],
) -> List[str]:
    movement_pool = _select_movements(equipment, is_bodyweight_only, preset)

    if structure == "FOR_TIME":
        reps = "3 rounds for time"
        return [
            reps,
            movement_pool[0],
            movement_pool[1],
            movement_pool[2],
            "Rest only as needed and keep transitions crisp.",
        ]

    if structure == "EMOM":
        rounds = max(12, duration)
        return [
            f"EMOM {rounds} minutes",
            f"Minute 1: {movement_pool[0]}",
            f"Minute 2: {movement_pool[1]}",
            f"Minute 3: {movement_pool[2]}",
            "Repeat until complete.",
        ]

    if structure == "TABATA":
        return [
            "8 rounds of 20 seconds on / 10 seconds off",
            movement_pool[0],
            "Rest 1 minute",
            "8 rounds of 20 seconds on / 10 seconds off",
            movement_pool[1],
        ]

    minutes = _duration_band_minutes(duration)
    return [
        f"{minutes}-minute AMRAP",
        movement_pool[0],
        movement_pool[1],
        movement_pool[2],
        "Move steadily and aim for consistent rounds.",
    ]


def _select_movements(equipment: List[str], is_bodyweight_only: bool, preset: Optional[str]) -> List[str]:
    preset_text = (preset or "").lower()

    if is_bodyweight_only:
        if "station" in preset_text:
            return [
                BODYWEIGHT_MOVEMENTS[0],
                BODYWEIGHT_MOVEMENTS[1],
                BODYWEIGHT_MOVEMENTS[5],
            ]
        return BODYWEIGHT_MOVEMENTS[:3]

    selected: List[str] = []
    for equipment_name in equipment:
        movement = EQUIPMENT_MOVEMENTS.get(equipment_name)
        if movement and movement not in selected:
            selected.append(movement)

    if "station" in preset_text:
        selected = [movement for movement in selected if "row" not in movement.lower() and "run" not in movement.lower()]

    if not selected:
        for equipment_name in DEFAULT_EQUIPMENT_PRIORITY:
            movement = EQUIPMENT_MOVEMENTS.get(equipment_name)
            if movement:
                selected.append(movement)
            if len(selected) >= 3:
                break

    while len(selected) < 3:
        fallback_movement = BODYWEIGHT_MOVEMENTS[len(selected)]
        if fallback_movement not in selected:
            selected.append(fallback_movement)

    return selected[:3]


def _build_warm_up(equipment: List[str], is_bodyweight_only: bool, preset: Optional[str]) -> List[str]:
    preset_text = (preset or "").lower()

    if is_bodyweight_only:
        return [
            "2 minutes easy marching or jogging in place",
            "10 inchworms",
            "10 air squats",
            "20 seconds plank hold",
        ]

    if "station" in preset_text:
        primer = "60 seconds light movement prep"
    else:
        primer = EQUIPMENT_MOVEMENTS.get(equipment[0], "60 seconds easy cardio") if equipment else "60 seconds easy cardio"
    return [
        "3 minutes easy cyclical work",
        primer,
        "10 walking lunges",
        "10 shoulder circles each direction",
    ]


def _build_cool_down() -> List[str]:
    return [
        "2 minutes easy nasal breathing",
        "30 seconds quad stretch each side",
        "30 seconds hip opener each side",
        "30 seconds chest and lat stretch",
    ]


def _build_timer_config(structure: str, duration: int) -> TimerConfig:
    if structure == "FOR_TIME":
        return TimerConfig(type="FOR_TIME", durationMinutes=_duration_band_minutes(duration))

    if structure == "EMOM":
        rounds = max(12, duration)
        return TimerConfig(type="EMOM", intervalSeconds=60, rounds=rounds, durationMinutes=rounds)

    if structure == "TABATA":
        rounds = 8
        return TimerConfig(type="TABATA", intervalSeconds=20, restSeconds=10, rounds=rounds, durationMinutes=4)

    return TimerConfig(type="AMRAP", durationMinutes=_duration_band_minutes(duration))


def _build_title(structure: str, preset: Optional[str]) -> str:
    if preset and "station" in preset.lower():
        return "Station Engine Builder"

    title_map = {
        "FOR_TIME": "Race Pace Builder",
        "AMRAP": "Engine Builder",
        "EMOM": "Steady Power Builder",
        "TABATA": "Quick Fire Finisher",
    }
    return title_map.get(structure, "Balanced Hybrid Session")


def _build_coach_notes(
    *,
    duration: int,
    intensity: int,
    number_of_athletes: int,
    user_profile: Optional[dict],
) -> str:
    athlete_name = user_profile.get("name") if user_profile else None
    intro = f"{athlete_name}, " if athlete_name else "Athlete, "
    intensity_line = "push the pace" if intensity >= 7 else "stay smooth and consistent"
    group_line = "Work with clean handoffs and clear communication." if number_of_athletes > 1 else "Own your transitions and stay composed."
    return f"{intro}this is a fallback {duration}-minute session to keep training momentum high. {intensity_line.capitalize()}, and {group_line}"


def _normalize_equipment(equipment: Optional[List[str]]) -> List[str]:
    if not equipment:
        return []

    normalized: List[str] = []
    for item in equipment:
        lowered = item.lower().strip()
        if "row" in lowered:
            normalized.append("rower")
        elif "ski" in lowered:
            normalized.append("ski erg")
        elif "bike" in lowered:
            normalized.append("bike")
        elif "kettlebell" in lowered or lowered == "kb":
            normalized.append("kettlebell")
        elif "dumbbell" in lowered or lowered == "db":
            normalized.append("dumbbell")
        elif "barbell" in lowered:
            normalized.append("barbell")
        elif "wall" in lowered:
            normalized.append("wall ball")
        elif "sled" in lowered:
            normalized.append("sled")
        elif "sandbag" in lowered:
            normalized.append("sandbag")
        elif "pull" in lowered or "rig" in lowered:
            normalized.append("pull-up bar")
        elif "box" in lowered:
            normalized.append("box")
        elif "rope" in lowered:
            normalized.append("jump rope")

    seen = set()
    deduped: List[str] = []
    for item in normalized:
        if item not in seen:
            deduped.append(item)
            seen.add(item)
    return deduped


def _duration_band_minutes(duration: int) -> int:
    if duration <= 25:
        return 20
    if duration <= 40:
        return 30
    return 45
