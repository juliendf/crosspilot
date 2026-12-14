"""
Unit tests for services/gemini_service.py

Tests the AI service functions (generate_custom_workout, chat_with_coach)
with the Gemini API fully mocked.

Coverage target: 80%+ (from 12%).
"""

import hashlib
import json
import time
from types import SimpleNamespace
from unittest.mock import patch, MagicMock, AsyncMock

import pytest

from config import reset_settings_cache
from services import gemini_service
from models.workout import GeneratedWorkout
from services.ai_client import AIInvalidResponseError, AINonTransientError, AITransientError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SAMPLE_WORKOUT_JSON = json.dumps({
    "title": "Endurance Blitz",
    "markdownContent": "## Warm Up\n- Row 500m\n\n## Main\n- 21-15-9 Thrusters & Burpees\n\n## Cool-down\n- Walk 3 minutes",
    "timerConfig": {"type": "FOR_TIME", "durationMinutes": 25},
    "coachNotes": "Push the pace on thrusters, control the burpees."
})


def _make_mock_response(text: str = SAMPLE_WORKOUT_JSON):
    """Create a mock Gemini response."""
    response = MagicMock()
    response.text = text
    return response


def _make_mock_client(response=None):
    """Create a mock google-genai Client."""
    client = MagicMock()
    client.models.generate_content.return_value = response or _make_mock_response()
    return client


# ---------------------------------------------------------------------------
# _load_knowledge_base
# ---------------------------------------------------------------------------

class TestLoadKnowledgeBase:
    def setup_method(self):
        gemini_service._knowledge_base_cache = None

    def test_loads_from_file(self, tmp_path):
        """When the knowledge file exists, it should be read."""
        kb_dir = tmp_path / "knowledge"
        kb_dir.mkdir()
        kb_file = kb_dir / "ai_knowledge_summary.md"
        kb_file.write_text("# Training Knowledge\nHybrid approach.")

        with patch("os.path.dirname", return_value=str(tmp_path / "services")):
            with patch("os.path.abspath", return_value=str(tmp_path / "services" / "gemini_service.py")):
                with patch("builtins.open", MagicMock(
                    return_value=MagicMock(
                        __enter__=MagicMock(return_value=MagicMock(read=MagicMock(return_value="# KB Content"))),
                        __exit__=MagicMock(return_value=False),
                    )
                )):
                    result = gemini_service._load_knowledge_base()
        # The function tries to open a file; if it succeeds it returns contents
        assert isinstance(result, str)

    def test_returns_fallback_on_error(self):
        """When file can't be read, returns fallback string."""
        with patch("builtins.open", side_effect=FileNotFoundError("no file")):
            result = gemini_service._load_knowledge_base()
        assert "Philosophy" in result
        assert "Hybrid Training" in result



# ---------------------------------------------------------------------------
# _build_regeneration_context
# ---------------------------------------------------------------------------

class TestBuildRegenerationContext:
    """Unit tests for the regeneration context prompt builder."""

    PREV1 = "## Main Workout\n20 cal Air Bike\n15 Thrusters\n10 Burpees"
    PREV2 = "## Main Workout\nSkiErg 500m\n20 Kettlebell Swings\n15 Box Jumps"

    def test_includes_previous_workout_content(self):
        """All previous workout markdown strings must appear in the output."""
        result = gemini_service._build_regeneration_context([self.PREV1])
        assert self.PREV1 in result

    def test_includes_multiple_previous_workouts(self):
        """When multiple workouts are provided, all appear in the output."""
        result = gemini_service._build_regeneration_context([self.PREV1, self.PREV2])
        assert self.PREV1 in result
        assert self.PREV2 in result
        assert "Workout 1" in result
        assert "Workout 2" in result

    def test_empty_list_returns_empty_string(self):
        """An empty list produces an empty string (no regeneration block)."""
        result = gemini_service._build_regeneration_context([])
        assert result == ""

    def test_format_diversity_rule_present_when_no_workout_type(self):
        """Without a pinned format, rule #1 asks for a DIFFERENT workout format."""
        result = gemini_service._build_regeneration_context([self.PREV1], workout_type=None)
        assert "DIFFERENT workout format" in result
        assert "Keep the workout format" not in result

    def test_format_locked_when_workout_type_provided(self):
        """With a pinned format, rule #1 says to KEEP the selected format."""
        result = gemini_service._build_regeneration_context([self.PREV1], workout_type="AMRAP")
        assert "Keep the workout format" in result
        assert "DIFFERENT workout format" not in result

    def test_format_locked_applies_to_all_timer_types(self):
        """Format lock works for every valid timer type."""
        for timer_type in ("FOR_TIME", "EMOM", "TABATA", "AMRAP"):
            result = gemini_service._build_regeneration_context([self.PREV1], workout_type=timer_type)
            assert "Keep the workout format" in result

    def test_diversity_rules_always_present(self):
        """Core diversity rules are present regardless of format lock."""
        for workout_type in (None, "AMRAP"):
            result = gemini_service._build_regeneration_context([self.PREV1], workout_type=workout_type)
            assert "DIFFERENT category" in result
            assert "primary role" in result
            assert "rep scheme" in result
            assert "at most 1 secondary movement" in result

    def test_format_mention_in_closing_line_when_locked(self):
        """The closing 'parameters respected' line mentions 'format' when it is locked."""
        result = gemini_service._build_regeneration_context([self.PREV1], workout_type="FOR_TIME")
        assert ", format" in result

    def test_format_not_mentioned_in_closing_line_when_free(self):
        """The closing line does NOT mention 'format' when the user left it free."""
        result = gemini_service._build_regeneration_context([self.PREV1], workout_type=None)
        assert ", format" not in result


# ---------------------------------------------------------------------------
# generate_custom_workout
# ---------------------------------------------------------------------------

class TestGenerateCustomWorkout:
    @pytest.mark.asyncio
    async def test_basic_generation(self):
        """Basic workout generation with minimal parameters."""
        mock_client = _make_mock_client()

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            result = await gemini_service.generate_custom_workout(
                user_input="Give me a burpee workout"
            )

        assert isinstance(result, GeneratedWorkout)
        assert result.title == "Endurance Blitz"
        mock_client.models.generate_content.assert_called_once()

    @pytest.mark.asyncio
    async def test_generation_with_all_parameters(self):
        """Test with every parameter provided."""
        mock_client = _make_mock_client()

        profile = {
            "name": "TestAthlete",
            "age": 30,
            "gender": "Male",
            "fitness_level": "Advanced",
            "primary_goal": "Hyrox Prep",
            "target_race_date": "2026-06-01",
            "training_days_per_week": 5,
            "preferred_session_duration": 90,
            "current_injuries": "None",
            "movement_restrictions": ["overhead press"],
            "medical_conditions": "None",
            "running_background": "Marathon runner",
            "strength_background": "Olympic lifting",
            "additional_info": "Prefers rowing over running",
        }

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            result = await gemini_service.generate_custom_workout(
                user_input="Hard endurance session",
                preset_id="endurance",  # Using preset ID instead of context
                workout_type="AMRAP",
                intensity=9,
                user_profile=profile,
                equipment=["Rower", "Kettlebell", "Pull-up Bar"],
                duration=90,
                base_workout=None,
                number_of_athletes=1,
            )

        assert isinstance(result, GeneratedWorkout)

    @pytest.mark.asyncio
    async def test_generation_with_base_workout(self):
        """When a base_workout is provided, the prompt should differ."""
        mock_client = _make_mock_client()

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            result = await gemini_service.generate_custom_workout(
                user_input="",
                base_workout="5 rounds: 10 KB swings, 200m run",
                intensity=7,
                number_of_athletes=1,
            )

        assert isinstance(result, GeneratedWorkout)
        # Verify the prompt included the base workout
        call_args = mock_client.models.generate_content.call_args.kwargs["contents"]
        assert "DO NOT CHANGE THIS" in call_args

    @pytest.mark.asyncio
    async def test_generation_group_workout(self):
        """When number_of_athletes > 1, prompt should include group instructions."""
        mock_client = _make_mock_client()

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            result = await gemini_service.generate_custom_workout(
                user_input="Partner workout",
                number_of_athletes=3,
            )

        assert isinstance(result, GeneratedWorkout)
        call_args = mock_client.models.generate_content.call_args.kwargs["contents"]
        assert "GROUP WORKOUT" in call_args
        assert "3" in call_args

    @pytest.mark.asyncio
    async def test_generation_group_with_base_workout(self):
        """Group workout with base_workout should include both."""
        mock_client = _make_mock_client()

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            result = await gemini_service.generate_custom_workout(
                user_input="",
                base_workout="3 rounds: 15 wall balls, 10 box jumps",
                number_of_athletes=4,
            )

        call_args = mock_client.models.generate_content.call_args.kwargs["contents"]
        assert "GROUP WORKOUT" in call_args
        assert "4" in call_args

    @pytest.mark.asyncio
    async def test_generation_no_equipment(self):
        """Empty equipment list should generate bodyweight prompt."""
        response = _make_mock_response(text=json.dumps({
            "title": "Bodyweight Burner",
            "markdownContent": "## Warm Up\n- Jog in place\n\n## Main Workout\n- 20 air squats\n- 10 push-ups\n\n## Cool-down\n- Stretch",
            "timerConfig": {"type": "FOR_TIME", "durationMinutes": 20},
            "coachNotes": "Stay moving.",
        }))
        mock_client = _make_mock_client(response=response)

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            await gemini_service.generate_custom_workout(
                user_input="Bodyweight session",
                equipment=[],
            )

        call_args = mock_client.models.generate_content.call_args.kwargs["contents"]
        assert "Bodyweight Only" in call_args

    @pytest.mark.asyncio
    async def test_generation_null_equipment_uses_default(self):
        """None equipment should use standard gear description."""
        mock_client = _make_mock_client()

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            await gemini_service.generate_custom_workout(
                user_input="Standard workout",
                equipment=None,
            )

        call_args = mock_client.models.generate_content.call_args.kwargs["contents"]
        assert "Standard Fitness Gear" in call_args

    @pytest.mark.asyncio
    async def test_intensity_levels(self):
        """Different intensity levels should produce different prompt descriptions."""
        mock_client = _make_mock_client()

        for intensity, expected_keyword in [(1, "SCALED"), (5, "STANDARD"), (9, "ELITE")]:
            with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
                 patch.object(gemini_service, "genai_client", mock_client):
                await gemini_service.generate_custom_workout(
                    user_input="Test",
                    intensity=intensity,
                )

            call_args = mock_client.models.generate_content.call_args.kwargs["contents"]
            assert expected_keyword in call_args

    @pytest.mark.asyncio
    async def test_generation_failure_raises(self):
        """When Gemini returns an error, it should raise with context."""
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = Exception("API rate limit")

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            with pytest.raises(AITransientError):
                await gemini_service.generate_custom_workout(
                    user_input="Test workout"
                )

    @pytest.mark.asyncio
    async def test_invalid_json_response_raises(self):
        """When Gemini returns invalid JSON, it should raise."""
        response = _make_mock_response(text="not valid json {{{")
        mock_client = _make_mock_client(response=response)

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            with pytest.raises(AIInvalidResponseError):
                await gemini_service.generate_custom_workout(
                    user_input="Test workout"
                )

    @pytest.mark.asyncio
    async def test_invalid_schema_response_raises(self):
        """Valid JSON with invalid schema should raise AIInvalidResponseError."""
        response = _make_mock_response(text=json.dumps({
            "title": "Bad Workout",
            "markdownContent": "## Warm Up",
            "coachNotes": "Notes only",
        }))
        mock_client = _make_mock_client(response=response)

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            with pytest.raises(AIInvalidResponseError):
                await gemini_service.generate_custom_workout(
                    user_input="Test workout"
                )

    @pytest.mark.asyncio
    async def test_semantic_validator_failure_raises(self):
        """Schema-valid but semantically invalid workouts should be rejected."""
        response = _make_mock_response(text=json.dumps({
            "title": "Broken Workout",
            "markdownContent": "## Warm Up\n- Jog\n\n## Main Workout\n- 20 air squats\n\n## Cool-down\n- Stretch",
            "timerConfig": {"type": "AMRAP"},
            "coachNotes": "Push hard.",
        }))
        mock_client = _make_mock_client(response=response)

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            with pytest.raises(AIInvalidResponseError, match="AMRAP workouts require durationMinutes"):
                await gemini_service.generate_custom_workout(
                    user_input="Test workout"
                )

    @pytest.mark.asyncio
    async def test_base_workout_with_empty_equipment_does_not_raise(self):
        """base_workout + equipment=[] must not trigger equipment validator (Half Race 502 fix)."""
        half_race_content = (
            "## Main Workout\n"
            "- SkiErg 1000m\n"
            "- Sled Push 50m\n"
            "- 30 Wall Balls\n"
        )
        mock_client = _make_mock_client()

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            result = await gemini_service.generate_custom_workout(
                user_input="",
                base_workout=half_race_content,
                equipment=[],
            )

        assert isinstance(result, GeneratedWorkout)
        # Equipment constraint string should reference the workout, not bodyweight
        call_args = mock_client.models.generate_content.call_args.kwargs["contents"]
        assert "Bodyweight Only" not in call_args
        assert "main workout requires" in call_args

    @pytest.mark.asyncio
    async def test_user_profile_with_no_restrictions(self):
        """Profile with empty movement_restrictions list."""
        mock_client = _make_mock_client()
        profile = {
            "name": "Athlete",
            "movement_restrictions": [],
        }

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            result = await gemini_service.generate_custom_workout(
                user_input="Test",
                user_profile=profile,
            )

        assert isinstance(result, GeneratedWorkout)

    @pytest.mark.asyncio
    async def test_previous_workouts_injected_into_prompt(self):
        """When previous_workouts is provided, the content appears in the Gemini prompt."""
        mock_client = _make_mock_client()
        captured: list[str] = []

        def _capture_prompt(**kwargs):
            captured.append(kwargs["contents"])
            return _make_mock_response()

        mock_client.models.generate_content.side_effect = _capture_prompt

        prev1 = "## Main Workout\n20 cal Air Bike\n15 Burpees"
        prev2 = "## Main Workout\nSkiErg 500m\n20 KB Swings"

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            await gemini_service.generate_custom_workout(
                user_input="Weight loss session",
                preset_id="weight_loss",
                previous_workouts=[prev1, prev2],
            )

        assert captured, "No prompt captured"
        prompt = captured[0]
        assert prev1 in prompt
        assert prev2 in prompt
        assert "Workout 1" in prompt
        assert "Workout 2" in prompt

    @pytest.mark.asyncio
    async def test_no_previous_workouts_no_regen_block(self):
        """When previous_workouts is None or empty, no REGENERATION CONTEXT block appears."""
        mock_client = _make_mock_client()
        captured: list[str] = []

        def _capture_prompt(**kwargs):
            captured.append(kwargs["contents"])
            return _make_mock_response()

        mock_client.models.generate_content.side_effect = _capture_prompt

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            await gemini_service.generate_custom_workout(
                user_input="Weight loss session",
                preset_id="weight_loss",
                previous_workouts=None,
            )

        assert captured, "No prompt captured"
        assert "REGENERATION CONTEXT" not in captured[0]



# ---------------------------------------------------------------------------
# chat_with_coach
# ---------------------------------------------------------------------------

class TestChatWithCoach:
    @pytest.mark.asyncio
    async def test_basic_text_response(self):
        """Normal text streaming response from chat."""
        chunk = MagicMock()
        chunk.text = "Keep pushing! Focus on form."
        chunk.parts = [MagicMock(function_call=None)]
        # Make function_call falsy
        chunk.parts[0].function_call = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        context = {"title": "Test WOD", "timerConfig": {"type": "AMRAP", "durationMinutes": 20}}

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="How should I pace this?",
                history=[],
                internal_call=True,
                context=context,
            ):
                events.append(event)

        # Should have at least one text event
        assert any(e["type"] == "text" for e in events)

    @pytest.mark.asyncio
    async def test_chat_with_user_profile(self):
        """Chat should accept and use user_profile context."""
        chunk = MagicMock()
        chunk.text = "Based on your profile..."
        chunk.parts = [MagicMock(function_call=None)]
        chunk.parts[0].function_call = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        context = {"title": "WOD"}
        profile = {"name": "TestAthlete", "fitness_level": "Advanced"}

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="Scaling advice?",
                history=[],
                internal_call=True,
                context=context,
                user_profile=profile,
            ):
                events.append(event)

        # Verify the system instruction included profile
        chat_config = mock_client.chats.create.call_args.kwargs["config"]
        assert "TestAthlete" in chat_config.system_instruction

    @pytest.mark.asyncio
    async def test_chat_with_history(self):
        """Chat should pass history to Gemini model."""
        chunk = MagicMock()
        chunk.text = "As I mentioned..."
        chunk.parts = [MagicMock(function_call=None)]
        chunk.parts[0].function_call = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        history_msg = MagicMock()
        history_msg.role = "user"
        history_msg.text = "What about scaling?"

        model_msg = MagicMock()
        model_msg.role = "model"
        model_msg.text = "Scale to 50% weights."

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="More details?",
                history=[history_msg, model_msg],
                internal_call=True,
                context={"title": "WOD"},
            ):
                events.append(event)

        # Verify history was passed to chats.create
        gemini_history = mock_client.chats.create.call_args.kwargs["history"]
        assert len(gemini_history) == 2
        assert gemini_history[0]["role"] == "user"
        assert gemini_history[1]["role"] == "model"
        assert gemini_history[0]["parts"] == [{"text": "What about scaling?"}]
        assert gemini_history[1]["parts"] == [{"text": "Scale to 50% weights."}]

    @pytest.mark.asyncio
    async def test_chat_gemini_error_yields_error_message(self):
        """When Gemini fails, chat should yield a friendly error message."""
        mock_chat = MagicMock()
        mock_chat.send_message_stream.side_effect = Exception("API error")

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="Help!",
                history=[],
                internal_call=True,
                context={"title": "WOD"},
            ):
                events.append(event)

        assert len(events) == 1
        assert events[0]["type"] == "text"
        assert "trouble responding" in events[0]["content"].lower()

    @pytest.mark.asyncio
    async def test_chat_tool_call_update_workout(self):
        """When Gemini calls update_workout tool, it should regenerate."""
        # First chunk has a function call
        fn_call = MagicMock()
        fn_call.name = "update_workout"
        fn_call.args = {"modification_instruction": "Replace burpees with squats"}

        part = MagicMock()
        part.function_call = fn_call

        chunk = MagicMock()
        chunk.parts = [part]
        chunk.text = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        context = {
            "title": "Original WOD",
            "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
            "duration": 20,
            "intensity": 7,
        }

        new_workout = GeneratedWorkout(
            title="Updated WOD",
            markdownContent="## Modified",
            timerConfig={"type": "AMRAP", "durationMinutes": 20},
            coachNotes="Updated notes",
        )

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service, "generate_custom_workout", new_callable=AsyncMock, return_value=new_workout):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="Replace burpees with squats",
                history=[],
                internal_call=True,
                context=context,
            ):
                events.append(event)

        # Should have: status, workout_update, text
        event_types = [e["type"] for e in events]
        assert "status" in event_types
        assert "workout_update" in event_types
        assert "text" in event_types

    @pytest.mark.asyncio
    async def test_text_preamble_then_tool_call_uses_direct_update_path(self):
        """A text preamble before update_workout must not trigger the confirmation proposal."""
        text_part = MagicMock()
        text_part.function_call = None
        preamble_chunk = MagicMock()
        preamble_chunk.parts = [text_part]
        preamble_chunk.text = "Sure, let me shorten that session."

        fn_call = MagicMock()
        fn_call.name = "update_workout"
        fn_call.args = {"modification_instruction": "make it shorter"}
        tool_part = MagicMock()
        tool_part.function_call = fn_call
        tool_chunk = MagicMock()
        tool_chunk.parts = [tool_part]
        tool_chunk.text = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [preamble_chunk, tool_chunk]
        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        updated_workout = GeneratedWorkout(
            title="Shorter WOD",
            markdownContent="## Shorter",
            timerConfig={"type": "AMRAP", "durationMinutes": 10},
            coachNotes="Updated notes",
        )

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service, "generate_custom_workout", new_callable=AsyncMock, return_value=updated_workout):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="make it shorter",
                history=[],
                internal_call=True,
                context={"title": "Original WOD", "timerConfig": {"type": "AMRAP", "durationMinutes": 20}},
            ):
                events.append(event)

        event_types = [event["type"] for event in events]
        assert event_types[0] == "text"
        assert event_types[1] == "status"
        assert "workout_update" in event_types
        assert "confirmation_required" not in event_types

    @pytest.mark.asyncio
    async def test_chat_tool_call_failure_yields_error(self):
        """When tool call regeneration fails, keep workout unchanged and yield guidance."""
        fn_call = MagicMock()
        fn_call.name = "update_workout"
        fn_call.args = {"modification_instruction": "Make it harder"}

        part = MagicMock()
        part.function_call = fn_call

        chunk = MagicMock()
        chunk.parts = [part]
        chunk.text = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service, "generate_custom_workout", new_callable=AsyncMock, side_effect=Exception("Gen fail")):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="Make it harder",
                history=[],
                internal_call=True,
                context={"title": "WOD"},
            ):
                events.append(event)

        # Should contain the error message
        assert not any(e.get("type") == "workout_update" for e in events)
        assert any("unchanged" in e.get("content", "").lower() for e in events)

    @pytest.mark.asyncio
    async def test_chat_stream_interrupt_preserves_partial_text(self):
        """If streaming breaks after partial text, emit a recovery message."""

        first_chunk = MagicMock()
        first_chunk.text = "Keep your cadence smooth."
        first_chunk.parts = [MagicMock(function_call=None)]
        first_chunk.parts[0].function_call = None

        def broken_stream():
            yield first_chunk
            raise RuntimeError("stream dropped")

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = broken_stream()

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="How should I pace this?",
                history=[],
                internal_call=True,
                context={"title": "WOD"},
            ):
                events.append(event)

        assert events[0]["content"] == "Keep your cadence smooth."
        assert any("connection dropped" in event.get("content", "").lower() for event in events)

    @pytest.mark.asyncio
    async def test_chat_missing_tool_args_uses_safe_update_fallback(self):
        """Missing tool args should not crash and should keep workout unchanged."""

        fn_call = MagicMock()
        fn_call.name = "update_workout"
        fn_call.args = {}

        part = MagicMock()
        part.function_call = fn_call

        chunk = MagicMock()
        chunk.parts = [part]
        chunk.text = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="Make it shorter",
                history=[],
                internal_call=True,
                context={"title": "WOD", "timerConfig": {"type": "AMRAP", "durationMinutes": 30}},
            ):
                events.append(event)

        assert not any(event["type"] == "workout_update" for event in events)
        assert any("unchanged" in event.get("content", "").lower() for event in events)


# ---------------------------------------------------------------------------
# _is_update_request unit tests
# ---------------------------------------------------------------------------


class TestIsUpdateRequest:
    @pytest.mark.parametrize("message,expected", [
        # Existing patterns (regression)
        ("replace burpees with squats", True),
        ("make it harder", True),
        ("add more weight", True),
        ("remove the running", True),
        # New natural-language patterns
        ("I prefer rowing over running", True),
        ("something instead of wall balls", True),
        ("without the sled work", True),
        ("can we skip the squats?", True),
        ("avoid the burpees", True),
        ("go lighter on the barbell", True),
        ("make the kettlebell heavier", True),
        ("is there an alternative to the ski erg?", True),
        ("can you adjust the reps?", True),
        ("modify the warm-up", True),
        # Should NOT match
        ("what is the pacing strategy?", False),
        ("how many rounds?", False),
        ("what weights should I use?", False),
        ("explain the movement standards", False),
    ])
    def test_is_update_request_patterns(self, message, expected):
        from services.gemini_service import _is_update_request
        assert _is_update_request(message) == expected

    @pytest.mark.asyncio
    async def test_indirect_request_without_tool_emits_confirmation_required(self):
        """Indirect update request (prefer) without tool call should produce a confirmation proposal."""

        text_part = MagicMock()
        text_part.function_call = None

        chunk = MagicMock()
        chunk.parts = [text_part]
        chunk.text = "Sure, I can swap running for rowing — great choice for a lower-impact option."

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        proposed_workout = GeneratedWorkout(
            title="Updated Workout",
            markdownContent="## Warm-up\n- Jog\n\n## Main Workout\n- Row Erg: 500m\n\n## Cool-down\n- Stretch",
            timerConfig={"type": "AMRAP", "durationMinutes": 20},
            coachNotes="Updated.",
        )

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service, "generate_custom_workout", AsyncMock(return_value=proposed_workout)):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="I prefer rowing over running",
                history=[],
                internal_call=True,
                context={"title": "WOD", "timerConfig": {"type": "AMRAP", "durationMinutes": 20}},
            ):
                events.append(event)

        assert any(event["type"] == "text" for event in events)
        assert any(event["type"] == "confirmation_required" for event in events)
    @pytest.mark.asyncio
    async def test_chat_update_request_without_tool_emits_confirmation_required(self):
        """Explicit update request without tool call should produce a confirmation proposal."""

        text_part = MagicMock()
        text_part.function_call = None

        chunk = MagicMock()
        chunk.parts = [text_part]
        chunk.text = "I can swap Burpee Broad Jumps for kettlebell swings and keep the same stimulus."

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        proposed_workout = GeneratedWorkout(
            title="Updated Workout",
            markdownContent="## Warm-up\n- Jog\n\n## Main Workout\n- Kettlebell swings\n\n## Cool-down\n- Stretch",
            timerConfig={"type": "AMRAP", "durationMinutes": 20},
            coachNotes="Updated.",
        )

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service, "generate_custom_workout", AsyncMock(return_value=proposed_workout)):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="switch burpee broad jumps",
                history=[],
                internal_call=True,
                context={"title": "WOD", "timerConfig": {"type": "AMRAP", "durationMinutes": 20}},
            ):
                events.append(event)

        assert any(event["type"] == "text" for event in events)
        assert any(event["type"] == "confirmation_required" for event in events)

    @pytest.mark.asyncio
    async def test_chat_similarity_proposal_prefers_matching_modality(self):
        """Swap requests should propose a similar exercise instead of vague alternatives."""
        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = []

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        proposed_workout = GeneratedWorkout(
            title="Updated Workout",
            markdownContent="## Warm-up\n- Jog\n\n## Main Workout\n- Row Erg: 200m\n\n## Cool-down\n- Stretch",
            timerConfig={"type": "AMRAP", "durationMinutes": 20},
            coachNotes="Updated.",
        )

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service, "generate_custom_workout", AsyncMock(return_value=proposed_workout)):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="Change the Ski Erg: 200m",
                history=[],
                internal_call=True,
                context={
                    "title": "WOD",
                    "equipment": ["Row", "Bike", "Ski Erg"],
                    "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
                    "markdownContent": "## Warm-up\n- Mobility\n\n## Main Workout\n- Ski Erg: 200m\n- 10 Burpees\n\n## Cool-down\n- Stretch",
                },
            ):
                events.append(event)

        proposal = next(event for event in events if event["type"] == "confirmation_required")
        assert "Replace Ski Erg: 200m with Row Erg: 200m" in proposal["summary"]

    @pytest.mark.asyncio
    async def test_chat_update_fallback_failure_keeps_workout_unchanged(self):
        """If safe fallback update also fails, chat should say the workout is unchanged."""
        mock_chat = MagicMock()
        mock_chat.send_message_stream.side_effect = Exception("chat down")

        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client), \
             patch.object(gemini_service, "build_fallback_workout", side_effect=Exception("fallback failed")):
            events = []
            async for event in gemini_service.chat_with_coach(
                message="Make it harder",
                history=[],
                internal_call=True,
                context={"title": "WOD", "timerConfig": {"type": "AMRAP", "durationMinutes": 20}},
            ):
                events.append(event)

        assert not any(event["type"] == "workout_update" for event in events)
        assert any("unchanged" in event.get("content", "").lower() for event in events)


# ---------------------------------------------------------------------------
# Chat streaming timeouts + transport-level HTTP options (issue #26)
# ---------------------------------------------------------------------------

class _StalledStream:
    """Iterable stream that stalls on ``__next__`` and records ``close()``."""

    def __init__(self, chunks=None, stall_seconds: float = 2.0):
        self._chunks = list(chunks or [])
        self._stall_seconds = stall_seconds
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        if self._chunks:
            return self._chunks.pop(0)
        time.sleep(self._stall_seconds)
        raise StopIteration

    def close(self):
        self.closed = True


class TestChatStreamTimeouts:
    """A stalled Gemini chat stream must terminate within the chat timeout."""

    TIMEOUT = 0.05
    CONTEXT = {"title": "WOD", "timerConfig": {"type": "AMRAP", "durationMinutes": 20}}

    def _patched(self, client, chat_timeout=TIMEOUT):
        return patch.object(
            gemini_service,
            "_get_gemini_runtime",
            return_value=(client, "gemini-test-model", chat_timeout),
        )

    @pytest.mark.asyncio
    async def test_stream_open_timeout_emits_recovery_event(self):
        """A stalled send_message_stream terminates within the timeout."""
        chat = MagicMock()
        chat.send_message_stream.side_effect = lambda *_args, **_kwargs: time.sleep(2)
        client = MagicMock()
        client.chats.create.return_value = chat

        start = time.monotonic()
        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             self._patched(client):
            events = [
                e
                async for e in gemini_service.chat_with_coach(
                    message="How should I pace this?",
                    history=[],
                    internal_call=True,
                    context=self.CONTEXT,
                )
            ]
        elapsed = time.monotonic() - start

        assert elapsed < 5
        assert events == [{
            "type": "text",
            "content": "I'm having trouble responding right now. Please try again in a moment.",
        }]

    @pytest.mark.asyncio
    async def test_chunk_read_timeout_closes_stream_and_recovers(self):
        """A stalled _next_chunk terminates, closes the stream and recovers."""
        stream = _StalledStream()
        chat = MagicMock()
        chat.send_message_stream.return_value = stream
        client = MagicMock()
        client.chats.create.return_value = chat

        start = time.monotonic()
        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             self._patched(client):
            events = [
                e
                async for e in gemini_service.chat_with_coach(
                    message="How should I pace this?",
                    history=[],
                    internal_call=True,
                    context=self.CONTEXT,
                )
            ]
        elapsed = time.monotonic() - start

        assert elapsed < 5
        assert stream.closed is True
        assert events == [{
            "type": "text",
            "content": "I'm having trouble responding right now. Please try again in a moment.",
        }]

    @pytest.mark.asyncio
    async def test_mid_stream_timeout_after_partial_text(self):
        """Timeout after partial text mentions the dropped connection."""
        first_chunk = SimpleNamespace(parts=[SimpleNamespace(function_call=None)], text="Keep pushing!")
        stream = _StalledStream(chunks=[first_chunk])
        chat = MagicMock()
        chat.send_message_stream.return_value = stream
        client = MagicMock()
        client.chats.create.return_value = chat

        start = time.monotonic()
        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             self._patched(client):
            events = [
                e
                async for e in gemini_service.chat_with_coach(
                    message="How should I pace this?",
                    history=[],
                    internal_call=True,
                    context=self.CONTEXT,
                )
            ]
        elapsed = time.monotonic() - start

        assert elapsed < 5
        assert stream.closed is True
        assert events == [
            {"type": "text", "content": "Keep pushing!"},
            {"type": "text", "content": "Connection dropped before I could finish. Send that again and I'll retry."},
        ]

    @pytest.mark.asyncio
    async def test_stream_open_timeout_on_update_request_recovers(self):
        """A stalled stream during an update request yields the unchanged guidance."""
        chat = MagicMock()
        chat.send_message_stream.side_effect = lambda *_args, **_kwargs: time.sleep(2)
        client = MagicMock()
        client.chats.create.return_value = chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             self._patched(client):
            events = [
                e
                async for e in gemini_service.chat_with_coach(
                    message="Make it shorter",
                    history=[],
                    internal_call=True,
                    context=self.CONTEXT,
                )
            ]

        assert events == [{
            "type": "text",
            "content": "I couldn't safely change the workout right now. Your current workout is unchanged. Try again with a simpler request like 'make it shorter' or 'swap running for rowing'.",
        }]


class TestGenaiTransportTimeout:
    """``genai.Client`` must carry a transport-level HTTP timeout (ms)."""

    def test_build_genai_client_converts_seconds_to_milliseconds(self, monkeypatch):
        monkeypatch.setenv("AI_TIMEOUT_SECONDS", "55")
        reset_settings_cache()
        try:
            with patch.object(gemini_service.genai, "Client", return_value=MagicMock()) as client_cls:
                gemini_service._build_genai_client("key")
            kwargs = client_cls.call_args.kwargs
            assert kwargs["http_options"].timeout == 55000
        finally:
            reset_settings_cache()

    def test_db_gemini_client_has_transport_timeout(self):
        unique_key = "transport-timeout-check-key"
        try:
            with patch.object(gemini_service.genai, "Client", return_value=MagicMock()) as client_cls:
                gemini_service._get_db_gemini_client(unique_key)
            kwargs = client_cls.call_args.kwargs
            assert kwargs["http_options"].timeout == 20000
        finally:
            gemini_service._gemini_db_client_cache.pop(
                hashlib.sha256(unique_key.encode("utf-8")).hexdigest(), None
            )

    def test_http_options_helper_converts_and_floors(self):
        assert gemini_service._genai_http_options(20.0).timeout == 20000
        assert gemini_service._genai_http_options(0.5).timeout == 500
