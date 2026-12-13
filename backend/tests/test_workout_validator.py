import pytest

from models.workout import GeneratedWorkout, TimerConfig
from services.ai_client import AIInvalidResponseError
from services.workout_validator import validate_generated_workout_semantics


def _make_workout(*, markdown_content: str, timer_config: TimerConfig) -> GeneratedWorkout:
    return GeneratedWorkout(
        title="Validator Test Workout",
        markdownContent=markdown_content,
        timerConfig=timer_config,
        coachNotes="Stay smooth and consistent.",
    )


VALID_MARKDOWN = """## Warm-up
- 20 jumping jacks

## Main Workout
- 20 air squats
- 10 push-ups

## Cool-down
- 3 min breathing
"""


class TestWorkoutValidator:
    def test_valid_workout_passes(self):
        workout = _make_workout(
            markdown_content=VALID_MARKDOWN,
            timer_config=TimerConfig(type="AMRAP", durationMinutes=20),
        )

        result = validate_generated_workout_semantics(workout, equipment=[])

        assert result is workout

    def test_amrap_requires_duration(self):
        workout = _make_workout(
            markdown_content=VALID_MARKDOWN,
            timer_config=TimerConfig(type="AMRAP"),
        )

        with pytest.raises(AIInvalidResponseError, match="AMRAP workouts require durationMinutes"):
            validate_generated_workout_semantics(workout)

    def test_emom_requires_interval_and_rounds(self):
        workout = _make_workout(
            markdown_content=VALID_MARKDOWN,
            timer_config=TimerConfig(type="EMOM", intervalSeconds=60),
        )

        with pytest.raises(AIInvalidResponseError, match="EMOM workouts require rounds"):
            validate_generated_workout_semantics(workout)

    def test_tabata_missing_rest_seconds_defaults_to_10(self):
        workout = _make_workout(
            markdown_content=VALID_MARKDOWN,
            timer_config=TimerConfig(type="TABATA", intervalSeconds=20, rounds=8),
        )

        result = validate_generated_workout_semantics(workout)
        assert result.timerConfig.restSeconds == 10
        assert result.timerConfig.durationMinutes == round(8 * (20 + 10) / 60)

    def test_tabata_still_requires_interval_seconds(self):
        workout = _make_workout(
            markdown_content=VALID_MARKDOWN,
            timer_config=TimerConfig(type="TABATA", restSeconds=10, rounds=8),
        )

        with pytest.raises(AIInvalidResponseError, match="TABATA workouts require intervalSeconds"):
            validate_generated_workout_semantics(workout)

    def test_missing_main_workout_section_fails(self):
        workout = _make_workout(
            markdown_content="## Warm-up\n- Jog\n\n## Cool-down\n- Stretch",
            timer_config=TimerConfig(type="FOR_TIME"),
        )

        with pytest.raises(AIInvalidResponseError, match="actionable workout content"):
            validate_generated_workout_semantics(workout)

    def test_empty_main_workout_section_fails(self):
        workout = _make_workout(
            markdown_content="## Warm-up\n- Jog\n\n## Main Workout\n\n## Cool-down\n- Stretch",
            timer_config=TimerConfig(type="FOR_TIME"),
        )

        with pytest.raises(AIInvalidResponseError, match="actionable workout content"):
            validate_generated_workout_semantics(workout)

    def test_bodyweight_only_rejects_equipment_mentions(self):
        workout = _make_workout(
            markdown_content="""## Warm-up
- Jog

## Main Workout
- 500m row

## Cool-down
- Stretch
""",
            timer_config=TimerConfig(type="FOR_TIME"),
        )

        with pytest.raises(AIInvalidResponseError, match="bodyweight-only request"):
            validate_generated_workout_semantics(workout, equipment=[])

    def test_explicit_equipment_rejects_unavailable_item(self):
        workout = _make_workout(
            markdown_content="""## Warm-up
- Jog

## Main Workout
- 20 wall balls

## Cool-down
- Stretch
""",
            timer_config=TimerConfig(type="FOR_TIME"),
        )

        with pytest.raises(AIInvalidResponseError, match="not listed as available"):
            validate_generated_workout_semantics(workout, equipment=["Kettlebell"])

    def test_main_heading_variants_are_accepted(self):
        workout = _make_workout(
            markdown_content="## Warm-up\n- Jog\n\n## Conditioning\n- 20 air squats\n\n## Cool-down\n- Stretch",
            timer_config=TimerConfig(type="AMRAP", durationMinutes=20, transitionSeconds=15),
        )

        result = validate_generated_workout_semantics(workout, equipment=[])

        assert result is workout

    def test_main_content_without_explicit_main_heading_is_accepted(self):
        workout = _make_workout(
            markdown_content="## Warm-up\n- Jog\n- Leg swings\n\n- 20 air squats\n- 10 burpees\n- 200m row\n\n## Cool-down\n- Stretch",
            timer_config=TimerConfig(type="AMRAP", durationMinutes=20),
        )

        result = validate_generated_workout_semantics(workout, equipment=["Row"])

        assert result is workout

    def test_amrap_tolerates_extra_timer_fields(self):
        workout = _make_workout(
            markdown_content=VALID_MARKDOWN,
            timer_config=TimerConfig(type="AMRAP", durationMinutes=20, restSeconds=10, transitionSeconds=15),
        )

        result = validate_generated_workout_semantics(workout, equipment=[])

        assert result is workout
