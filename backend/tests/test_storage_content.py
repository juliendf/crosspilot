"""
Integration tests for WOD, shared-workout and feedback storage
(part of services/storage_service, see services/storage_content.py).
"""

from datetime import datetime, timezone

from services import storage_service

TEST_USER_ID = "user-1"


# ---------------------------------------------------------------------------
# WODs
# ---------------------------------------------------------------------------

class TestWods:
    def test_save_and_get_by_date(self):
        wod_id = storage_service.save_wod({
            "date": "2026-12-01",
            "workout": {"title": "WOD"},
            "created_by": "admin-1",
            "created_at": datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc),
        })

        wod = storage_service.get_wod_by_date("2026-12-01")

        assert wod is not None
        assert wod["id"] == wod_id
        assert wod["date"] == "2026-12-01"
        assert wod["workout"] == {"title": "WOD"}
        assert wod["created_by"] == "admin-1"
        assert wod["created_at"].startswith("2026-12-01T08:00:00")

    def test_get_wod_by_date_missing_returns_none(self):
        assert storage_service.get_wod_by_date("2000-01-01") is None

    def test_recent_wods_ordered_by_date_desc(self):
        storage_service.save_wod({"date": "2026-12-02", "workout": {}, "created_by": "a"})
        storage_service.save_wod({"date": "2026-12-05", "workout": {}, "created_by": "a"})
        storage_service.save_wod({"date": "2026-12-01", "workout": {}, "created_by": "a"})

        wods = storage_service.get_recent_wods(limit=2)

        assert [w["date"] for w in wods] == ["2026-12-05", "2026-12-02"]

    def test_delete_wod(self):
        wod_id = storage_service.save_wod({"date": "2026-12-03", "workout": {}, "created_by": "a"})

        assert storage_service.delete_wod_service(wod_id) is True
        assert storage_service.get_wod_by_date("2026-12-03") is None


# ---------------------------------------------------------------------------
# Shared workouts (privacy invariant)
# ---------------------------------------------------------------------------

class TestSharedWorkouts:
    def test_create_does_not_store_user_id(self):
        payload = {"title": "Shared", "markdownContent": "## Main"}

        share_id = storage_service.create_shared_workout(TEST_USER_ID, payload)

        data = storage_service.get_shared_workout(share_id)
        assert data is not None
        assert data["workout"] == payload
        assert "userId" not in data["workout"]
        assert "createdBy" not in data["workout"]
        assert data["createdAt"].endswith("+00:00")

    def test_get_shared_workout_missing_returns_none(self):
        assert storage_service.get_shared_workout("nope") is None

    def test_is_safe_document_id(self):
        assert storage_service.is_safe_document_id("abc-123") is True
        assert storage_service.is_safe_document_id("") is False
        assert storage_service.is_safe_document_id(None) is False
        assert storage_service.is_safe_document_id("a/b") is False
        assert storage_service.is_safe_document_id("x" * 1501) is False


# ---------------------------------------------------------------------------
# Feedback
# ---------------------------------------------------------------------------

class TestFeedback:
    def test_save_and_list(self):
        feedback_id = storage_service.save_feedback({
            "userId": TEST_USER_ID,
            "rating": 4,
            "category": "Bug Report",
            "message": "Something broke",
            "metadata": {"browser": "Chrome"},
            "user_context": {"age": 34},
            "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
            "read": False,
        })

        feedback = storage_service.get_all_feedback()

        assert len(feedback) == 1
        assert feedback[0]["id"] == feedback_id
        assert feedback[0]["userId"] == TEST_USER_ID
        assert feedback[0]["metadata"] == {"browser": "Chrome"}
        assert feedback[0]["created_at"].startswith("2026-12-01")

    def test_delete_feedback(self):
        feedback_id = storage_service.save_feedback({
            "userId": TEST_USER_ID, "rating": 3, "category": "Other",
            "message": "ok", "metadata": {}, "user_context": {},
        })

        assert storage_service.delete_feedback_service(feedback_id) is True
        assert storage_service.get_all_feedback() == []


