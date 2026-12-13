"""Negative authorization tests for issue #59 (BOLA / function-level authz).

Every user-scoped or admin route is exercised with a second user's identifier
or with a non-admin caller. The fixtures and patch targets follow the
conventions documented in tests/conftest.py.
"""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from db.session import get_db_session as storage_service_get_session

from services import storage_service

TEST_USER_ID = "test-user-123"


VALID_WORKOUT_BODY = {
    "title": "Test AMRAP Workout",
    "markdownContent": "## Main\n10 burpees",
    "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
}

VALID_CHAT_CONTEXT = {"title": "Morning AMRAP", "timerConfig": {"type": "AMRAP"}}


def _event(user_id: str, is_regeneration: bool = True):
    """Build a regeneration event dict for the session-ownership checks."""
    return {
        "userId": user_id,
        "sessionId": "session-123",
        "isRegeneration": is_regeneration,
    }


# ---------------------------------------------------------------------------
# GET/PUT /api/users/profile and /api/users/validate-beta-code
# ---------------------------------------------------------------------------

class TestProfileAuthorization:
    """A caller may only write their own, non-privileged profile fields."""

    @pytest.mark.parametrize("field,value", [
        ("role", "admin"),
        ("tier", "elite"),
        ("beta_approved", True),
        ("usage", {"count": 7, "limit": -1, "weekStart": "2026-01-01"}),
        ("engagement_metrics", {"loginCount": 999}),
        ("id", "another-user"),
        ("email", "admin@example.com"),
    ])
    async def test_server_owned_fields_are_rejected(
        self, client, mock_storage, mock_rate_limit_usage, field, value
    ):
        response = await client.put(
            "/api/users/profile", json={"name": "Legit", field: value}
        )

        assert response.status_code == 422
        mock_storage.update_user_profile.assert_not_called()

    async def test_update_writes_only_allowed_fields(
        self, client, mock_storage, mock_rate_limit_usage
    ):
        response = await client.put(
            "/api/users/profile", json={"name": "Renamed", "age": 31}
        )

        assert response.status_code == 200
        mock_storage.update_user_profile.assert_called_once_with(
            TEST_USER_ID, {"name": "Renamed", "age": 31}
        )

    async def test_cannot_target_another_user(
        self, client, mock_storage, mock_rate_limit_usage
    ):
        response = await client.put(
            "/api/users/profile",
            json={"userId": "another-user", "name": "Renamed"},
        )

        assert response.status_code == 422
        mock_storage.update_user_profile.assert_not_called()

    async def test_beta_code_cannot_target_another_user(
        self, client, mock_storage, mock_beta_code_limiter
    ):
        response = await client.post(
            "/api/users/validate-beta-code",
            json={"code": "TESTBETA", "userId": "another-user"},
        )

        assert response.status_code == 422
        mock_storage.update_user_profile.assert_not_called()

    async def test_beta_code_approves_only_caller(
        self, client, mock_storage, mock_beta_code_limiter
    ):
        mock_storage.get_user_profile.return_value = {
            "id": TEST_USER_ID, "beta_approved": False
        }

        response = await client.post(
            "/api/users/validate-beta-code", json={"code": "TESTBETA"}
        )

        assert response.status_code == 200
        mock_storage.update_user_profile.assert_called_once_with(
            TEST_USER_ID, {"beta_approved": True}
        )


# ---------------------------------------------------------------------------
# Workouts: ownership on read/write and bounded history
# ---------------------------------------------------------------------------

class TestWorkoutAuthorization:
    """A caller cannot read, delete, share or enumerate another user's data."""

    async def test_history_is_scoped_to_caller(self, client, mock_storage):
        response = await client.get("/api/workouts/history")

        assert response.status_code == 200
        mock_storage.get_user_workouts.assert_called_once_with(TEST_USER_ID, 20)

    @pytest.mark.parametrize("limit", [0, -1, 101])
    async def test_history_limit_is_bounded(self, client, limit):
        response = await client.get(f"/api/workouts/history?limit={limit}")
        assert response.status_code == 422

    async def test_delete_forwards_caller_identity(
        self, client, mock_storage
    ):
        response = await client.delete("/api/workouts/foreign-workout")

        assert response.status_code == 200
        mock_storage.delete_workout.assert_called_once_with(
            "foreign-workout", TEST_USER_ID
        )

    def test_service_delete_rejects_non_owner(self):
        """The service enforces ownership even if a future route forgets to."""
        from models.workout import GeneratedWorkout, TimerConfig
        from db.models import Workout as WorkoutRow

        owner_id = "owner-1"
        workout = GeneratedWorkout(
            title="Foreign workout",
            markdownContent="## Main\n10 burpees",
            timerConfig=TimerConfig(type="AMRAP", durationMinutes=20),
        )
        workout_id = storage_service.save_workout(owner_id, workout)

        with pytest.raises(HTTPException) as exc:
            storage_service.delete_workout(workout_id, TEST_USER_ID)

        assert exc.value.status_code == 403
        with storage_service_get_session() as session:
            assert session.get(WorkoutRow, workout_id) is not None

    def test_service_history_filters_by_owner(self):
        """History rows are scoped by the stored user_id column."""
        from models.workout import GeneratedWorkout, TimerConfig

        storage_service.save_workout(
            TEST_USER_ID,
            GeneratedWorkout(
                title="Mine",
                markdownContent="## Main\n10 burpees",
                timerConfig=TimerConfig(type="AMRAP", durationMinutes=20),
            ),
        )
        storage_service.save_workout(
            "another-user",
            GeneratedWorkout(
                title="Theirs",
                markdownContent="## Main\n10 burpees",
                timerConfig=TimerConfig(type="AMRAP", durationMinutes=20),
            ),
        )

        workouts = storage_service.get_user_workouts(TEST_USER_ID, 5)

        assert len(workouts) == 1
        assert workouts[0]["userId"] == TEST_USER_ID

    async def test_regenerate_rejects_foreign_session(
        self, regen_client, mock_storage, mock_gemini, mock_analytics_service
    ):
        mock_storage.list_regeneration_events_by_session.return_value = [
            _event("another-user")
        ]

        response = await regen_client.post(
            "/api/workouts/regenerate",
            json={"sessionId": "session-123"},
        )

        assert response.status_code == 403
        mock_gemini.assert_not_called()
        mock_analytics_service.log_generation_event.assert_not_called()

    async def test_regenerate_allows_caller_in_mixed_ownership_session(
        self, regen_client, mock_storage, mock_gemini, mock_analytics_service
    ):
        """Foreign events must not deny the rightful owner, but they must not
        count toward the caller's attempt number either."""
        mock_storage.list_regeneration_events_by_session.return_value = [
            _event("another-user"), _event(TEST_USER_ID), _event("another-user")
        ]

        response = await regen_client.post(
            "/api/workouts/regenerate",
            json={"sessionId": "session-123"},
        )

        assert response.status_code == 200
        mock_gemini.assert_called_once()

    async def test_regenerate_accepts_own_session(
        self, regen_client, mock_storage, mock_gemini, mock_analytics_service
    ):
        mock_storage.list_regeneration_events_by_session.return_value = [
            _event(TEST_USER_ID)
        ]

        response = await regen_client.post(
            "/api/workouts/regenerate",
            json={"sessionId": "session-123"},
        )

        assert response.status_code == 200
        mock_gemini.assert_called_once()

    async def test_share_rejects_foreign_saved_workout(
        self, client, mock_storage, sample_workout
    ):
        mock_storage.get_workout.return_value = {"userId": "another-user"}

        response = await client.post(
            "/api/workouts/share",
            json={**sample_workout.model_dump(), "id": "foreign-workout"},
        )

        assert response.status_code == 403
        mock_storage.create_shared_workout.assert_not_called()

    async def test_share_accepts_own_saved_workout(
        self, client, mock_storage, sample_workout
    ):
        mock_storage.get_workout.return_value = {"userId": TEST_USER_ID}

        response = await client.post(
            "/api/workouts/share",
            json={**sample_workout.model_dump(), "id": "own-workout"},
        )

        assert response.status_code == 200
        mock_storage.create_shared_workout.assert_called_once()

    def test_share_document_does_not_store_creator_uid(self):
        share_id = storage_service.create_shared_workout(
            TEST_USER_ID, VALID_WORKOUT_BODY
        )

        assert share_id
        data = storage_service.get_shared_workout(share_id)
        stored = data["workout"]
        assert "createdBy" not in stored
        assert "userId" not in stored
        assert stored == VALID_WORKOUT_BODY

    def test_public_share_service_drops_account_metadata(self):
        share_id = storage_service.create_shared_workout(
            TEST_USER_ID, VALID_WORKOUT_BODY
        )

        data = storage_service.get_shared_workout(share_id)

        assert data is not None
        assert "createdBy" not in data
        assert "createdBy" not in data["workout"]
        assert data["workout"] == VALID_WORKOUT_BODY

    async def test_public_share_route_strips_creator(self, client, mock_storage):
        mock_storage.get_shared_workout.return_value = {
            "workout": {**VALID_WORKOUT_BODY, "userId": "another-user"},
            "createdBy": "another-user",
            "createdAt": "2026-01-01T00:00:00",
        }

        response = await client.get("/api/workouts/shared/share-abc")

        assert response.status_code == 200
        assert "createdBy" not in response.json()
        assert "userId" not in response.json()["workout"]

    async def test_share_rejects_unsafe_document_id(self, client, mock_storage):
        mock_storage.is_safe_document_id.return_value = False

        response = await client.post(
            "/api/workouts/share",
            json={**VALID_WORKOUT_BODY, "id": "workout/a/b"},
        )

        assert response.status_code == 400
        mock_storage.get_workout.assert_not_called()
        mock_storage.create_shared_workout.assert_not_called()


# ---------------------------------------------------------------------------
# Chat: context and workout IDs must belong to the caller
# ---------------------------------------------------------------------------

class TestChatAuthorization:
    """SSE responses must never be generated from another user's workout."""

    async def test_foreign_workout_id_is_rejected(
        self, client, mock_storage, mock_chat_rate_limiter, mock_chat_with_coach
    ):
        mock_storage.get_workout.return_value = {"userId": "another-user"}

        response = await client.post("/api/chat/message", json={
            "workoutId": "foreign-workout",
            "message": "Make it harder",
            "context": VALID_CHAT_CONTEXT,
            "history": [],
        })

        assert response.status_code == 403
        mock_chat_with_coach.assert_not_called()

    async def test_foreign_workout_id_in_context_is_rejected(
        self, client, mock_storage, mock_chat_rate_limiter, mock_chat_with_coach
    ):
        mock_storage.get_workout.return_value = {"userId": "another-user"}

        response = await client.post("/api/chat/message", json={
            "workoutId": "current",
            "message": "Make it harder",
            "context": {**VALID_CHAT_CONTEXT, "id": "foreign-workout"},
            "history": [],
        })

        assert response.status_code == 403
        mock_chat_with_coach.assert_not_called()

    async def test_foreign_user_id_in_context_is_rejected(
        self, client, mock_storage, mock_chat_rate_limiter, mock_chat_with_coach
    ):
        response = await client.post("/api/chat/message", json={
            "workoutId": "current",
            "message": "Make it harder",
            "context": {**VALID_CHAT_CONTEXT, "userId": "another-user"},
            "history": [],
        })

        assert response.status_code == 403
        mock_chat_with_coach.assert_not_called()

    async def test_unhashable_context_id_does_not_500(
        self, client, mock_storage, mock_chat_rate_limiter, mock_chat_with_coach
    ):
        mock_storage.get_workout.return_value = None

        response = await client.post("/api/chat/message", json={
            "workoutId": "current",
            "message": "Make it harder",
            "context": {**VALID_CHAT_CONTEXT, "id": ["not-a-string"]},
            "history": [],
        })

        assert response.status_code == 200
        mock_chat_with_coach.assert_called_once()

    async def test_unsafe_document_id_is_rejected(
        self, client, mock_storage, mock_chat_rate_limiter, mock_chat_with_coach
    ):
        mock_storage.is_safe_document_id.return_value = False

        response = await client.post("/api/chat/message", json={
            "workoutId": "workout/a/b",
            "message": "Make it harder",
            "context": VALID_CHAT_CONTEXT,
            "history": [],
        })

        assert response.status_code == 400
        mock_storage.get_workout.assert_not_called()
        mock_chat_with_coach.assert_not_called()

    async def test_rate_limit_is_checked_before_workout_lookup(
        self, client, mock_storage, mock_chat_rate_limiter, mock_chat_with_coach
    ):
        mock_chat_rate_limiter.return_value = False

        response = await client.post("/api/chat/message", json={
            "workoutId": "stored-workout",
            "message": "Make it harder",
            "context": VALID_CHAT_CONTEXT,
            "history": [],
        })

        assert response.status_code == 429
        mock_storage.get_workout.assert_not_called()
        mock_chat_with_coach.assert_not_called()

    async def test_unsaved_workout_still_works(
        self, client, mock_storage, mock_chat_rate_limiter, mock_chat_with_coach
    ):
        mock_storage.get_workout.return_value = None

        response = await client.post("/api/chat/message", json={
            "workoutId": "current",
            "message": "Make it harder",
            "context": VALID_CHAT_CONTEXT,
            "history": [],
        })

        assert response.status_code == 200
        mock_chat_with_coach.assert_called_once()


# ---------------------------------------------------------------------------
# Admin routes (users, analytics, WODs, feedback)
# ---------------------------------------------------------------------------

class TestAdminAuthorization:
    """Non-admins get 403 on every admin-only route."""

    @pytest.mark.parametrize("method,path,body", [
        ("GET", "/api/admin/users", None),
        ("PUT", "/api/admin/users/other-user", {"tier": "elite"}),
        ("DELETE", "/api/admin/users/other-user", None),
        ("GET", "/api/admin/analytics/regeneration", None),
        ("POST", "/api/wods/", {"date": "2026-12-01", "workout": VALID_WORKOUT_BODY}),
        ("DELETE", "/api/wods/w1", None),
        ("GET", "/api/wods/history", None),
        ("GET", "/api/feedback/admin", None),
        ("DELETE", "/api/feedback/f1", None),
    ])
    async def test_non_admin_is_forbidden(self, client, method, path, body):
        response = await client.request(method, path, json=body)
        assert response.status_code == 403

    @pytest.mark.parametrize("limit", [0, 101])
    async def test_wod_history_limit_is_bounded(self, admin_client, limit):
        response = await admin_client.get(f"/api/wods/history?limit={limit}")
        assert response.status_code == 422

    @pytest.mark.parametrize("limit", [0, 101])
    async def test_feedback_limit_is_bounded(self, admin_client, limit):
        response = await admin_client.get(f"/api/feedback/admin?limit={limit}")
        assert response.status_code == 422

    async def test_feedback_limit_is_forwarded(self, admin_client, mock_storage):
        response = await admin_client.get("/api/feedback/admin?limit=7")
        assert response.status_code == 200
        mock_storage.get_all_feedback.assert_called_once_with(7)


# ---------------------------------------------------------------------------
# The missing-bearer-token 403 contract must stay unchanged
# ---------------------------------------------------------------------------

class TestMissingBearerContract:
    @pytest.mark.parametrize("method,path,body", [
        ("GET", "/api/users/profile", None),
        ("PUT", "/api/users/profile", {"name": "Test"}),
        ("POST", "/api/users/validate-beta-code", {"code": "TESTBETA"}),
        ("POST", "/api/chat/message", {
            "workoutId": "w1", "message": "hi",
            "context": VALID_CHAT_CONTEXT, "history": [],
        }),
        ("POST", "/api/workouts/generate", {}),
        ("POST", "/api/workouts/regenerate", {"sessionId": "s1"}),
        ("POST", "/api/workouts/save", VALID_WORKOUT_BODY),
        ("GET", "/api/workouts/history", None),
        ("GET", "/api/workouts/w1", None),
        ("DELETE", "/api/workouts/w1", None),
        ("POST", "/api/workouts/share", VALID_WORKOUT_BODY),
        ("POST", "/api/feedback/", {
            "rating": 4,
            "category": "Bug Report",
            "message": "A sufficiently long feedback message",
            "metadata": {
                "browser": "Chrome",
                "os": "macOS",
                "device_type": "desktop",
                "viewport": "1920x1080",
                "language": "en",
            },
        }),
        ("GET", "/api/wods/today", None),
        ("GET", "/api/admin/users", None),
        ("GET", "/api/admin/analytics/regeneration", None),
        ("GET", "/api/wods/history", None),
        ("GET", "/api/feedback/admin", None),
    ])
    async def test_missing_token_returns_403(self, unauthenticated_client, method, path, body):
        response = await unauthenticated_client.request(method, path, json=body)
        assert response.status_code == 403
