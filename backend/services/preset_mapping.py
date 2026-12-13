"""
Preset mapping for workout generation.

Each preset carries only intent — no hardcoded movement lists.
Movement selection is delegated entirely to Gemini via the system instruction.
"""

from typing import Dict, Optional, TypedDict


class PresetConfig(TypedDict, total=False):
    """Configuration for a workout preset."""
    prompt_suffix: str
    category: str


PRESET_MAPPING: Dict[str, PresetConfig] = {
    # --- Endurance & Hybrid ---
    "endurance": {
        "prompt_suffix": "Focus on long-duration, steady-state intensity and aerobic capacity. Prioritise rowing, ski erg, running, and light carries. Keep heart rate in Zone 2-3 throughout.",
        "category": "endurance",
    },
    "running": {
        "prompt_suffix": "Focus on aerobic capacity and running efficiency. Use interval structures, tempo work, cadence drills, and hill sprints.",
        "category": "endurance",
    },
    "race_sim": {
        "prompt_suffix": "Simulate the demands of a full hybrid endurance race. Combine sled work, sandbag lunges, wall balls, burpee broad jumps, and monostructural cardio with race-pace transitions.",
        "category": "endurance",
    },
    "stations": {
        "prompt_suffix": "Focus on functional fitness stations (sleds, burpees, lunges, wall balls, kettlebells, farmers carry, box jumps). Vary the order and loading each session.",
        "category": "endurance",
    },
    "weight_loss": {
        "prompt_suffix": "Focus on maximum calorie burn and metabolic stress. Prioritise high heart-rate movements, short rest periods, and full-body compound exercises.",
        "category": "endurance",
    },

    # --- Strength & Technical ---
    "strength_tech": {
        "prompt_suffix": "Focus on absolute strength, power, and technical functional movement. Include heavy barbell work, gymnastic skill work, and Olympic lifting derivatives.",
        "category": "strength",
    },
    "olympic": {
        "prompt_suffix": "Focus on explosive power and technical proficiency in Olympic lifts. Feature snatches, clean & jerk, hang pulls, and power cleans with supporting accessory work.",
        "category": "strength",
    },
    "gymnastics": {
        "prompt_suffix": "Focus on gymnastic and calisthenic skills and core stability. Feature muscle-ups, handstand work, L-sits, strict pull-ups, and toes-to-bar.",
        "category": "strength",
    },
    "metcon_grind": {
        "prompt_suffix": "High-power output metcons. Move heavy weights fast. Feature thrusters, chest-to-bar, deadlift intervals, and wall walks with aggressive pacing.",
        "category": "strength",
    },
    "base_strength": {
        "prompt_suffix": "Focus on raw absolute strength and powerlifting fundamentals. Feature back squats, deadlifts, bench press, and overhead press with low rep ranges.",
        "category": "strength",
    },
    "func_bodybuilding": {
        "prompt_suffix": "Focus on functional hypertrophy and structural balance. Feature split squats, strict press, weighted pull-ups, and dumbbell rows with controlled tempo.",
        "category": "strength",
    },

    # --- General/Shared ---
    "sweat": {
        "prompt_suffix": "Maximum intensity and grit. Non-stop movement. Feature wall balls, box jumps, burpees, and monostructural cardio with minimal rest.",
        "category": "endurance",
    },
    "metabolism": {
        "prompt_suffix": "Focus on short, explosive bursts to maximise EPOC. Feature deadlifts, kettlebell swings, plyometrics, and row sprints.",
        "category": "strength",
    },
    "partner": {
        "prompt_suffix": "Designed for 2 athletes. Focus on synergy and complementary movement. Feature synchronised burpees, partner carries, split row/run, and med ball work.",
        "category": "endurance",
    },
    "easy": {
        "prompt_suffix": "Low complexity, moderate intensity. Active recovery focus — yoga flow, zone 1-2 row, dynamic stretching, and light carries.",
        "category": "endurance",
    },
    "grip": {
        "prompt_suffix": "Focus on grip strength and forearm endurance. Feature farmers carry, pull-up bar hangs, towel pull-ups, and suitcase carries.",
        "category": "strength",
    },
}


def get_preset_config(preset_id: Optional[str]) -> Optional[PresetConfig]:
    """Get the preset configuration for a given preset ID."""
    if not preset_id:
        return None
    return PRESET_MAPPING.get(preset_id)


def get_preset_prompt_suffix(preset_id: Optional[str]) -> str:
    """Get the prompt suffix for a given preset ID."""
    config = get_preset_config(preset_id)
    return config["prompt_suffix"] if config else ""


def get_preset_category(preset_id: Optional[str]) -> str:
    """Get the category for a given preset ID."""
    config = get_preset_config(preset_id)
    return config["category"] if config else "general"
