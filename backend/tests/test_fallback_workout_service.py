from services.fallback_workout_service import build_fallback_workout


class TestFallbackWorkoutService:
    def test_returns_valid_generated_workout(self):
        workout = build_fallback_workout(
            structure="AMRAP",
            duration=30,
            equipment=None,
            intensity=6,
            preset=None,
            number_of_athletes=1,
        )

        assert workout.title
        assert "## Warm-up" in workout.markdownContent
        assert "## Main Workout" in workout.markdownContent
        assert "## Cool-down" in workout.markdownContent
        assert workout.timerConfig.type == "AMRAP"

    def test_bodyweight_only_uses_no_equipment(self):
        workout = build_fallback_workout(
            structure="FOR_TIME",
            duration=20,
            equipment=[],
            intensity=5,
            preset=None,
        )

        lowered = workout.markdownContent.lower()
        assert "row" not in lowered
        assert "wall ball" not in lowered
        assert "kettlebell" not in lowered

    def test_explicit_equipment_stays_within_allowed_set(self):
        workout = build_fallback_workout(
            structure="EMOM",
            duration=18,
            equipment=["Kettlebell"],
            intensity=7,
            preset=None,
        )

        lowered = workout.markdownContent.lower()
        assert "kettlebell" in lowered
        assert "row" not in lowered
        assert "wall ball" not in lowered

    def test_station_pure_bias_avoids_running_style_movements(self):
        workout = build_fallback_workout(
            structure="AMRAP",
            duration=30,
            equipment=["Row", "Kettlebell"],
            intensity=6,
            preset="station_pure",
        )

        lowered = workout.markdownContent.lower()
        assert "row" not in lowered

    def test_tabata_returns_matching_timer_config(self):
        workout = build_fallback_workout(
            structure="TABATA",
            duration=15,
            equipment=[],
            intensity=8,
            preset=None,
        )

        assert workout.timerConfig.type == "TABATA"
        assert workout.timerConfig.intervalSeconds == 20
        assert workout.timerConfig.restSeconds == 10
        assert workout.timerConfig.rounds == 8
