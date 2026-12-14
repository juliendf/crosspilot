"""Share ownership and purge behaviour for issue #27.

Covers the ``shared_workouts.owner_id`` column end to end:

    - the creator is recorded and account deletion purges only its own shares
    - the public read path never exposes the owner identifier
    - ``DELETE /api/workouts/share/{share_id}``: owner 200, non-owner 403,
      legacy orphan (``owner_id IS NULL``) 403, unknown 404, unauthenticated 401
    - Alembic migration 0005 upgrades, downgrades and re-upgrades cleanly
"""

from pathlib import Path

import pytest
from fastapi import HTTPException

from db.models import SharedWorkout
from db.session import get_db_session
from services import storage_service

TEST_USER_ID = "share-owner-1"
OTHER_USER_ID = "share-owner-2"

VALID_WORKOUT_BODY = {
    "title": "Shared AMRAP",
    "markdownContent": "## Main\n10 burpees",
    "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
}


def _owner_of(share_id: str):
    """Read the persisted owner_id for a share row."""
    with get_db_session() as session:
        row = session.get(SharedWorkout, share_id)
        return None if row is None else row.owner_id


# ---------------------------------------------------------------------------
# Service layer: ownership recorded, never returned publicly
# ---------------------------------------------------------------------------

class TestShareOwnership:
    def test_create_records_owner(self):
        share_id = storage_service.create_shared_workout(
            TEST_USER_ID, VALID_WORKOUT_BODY
        )

        assert _owner_of(share_id) == TEST_USER_ID

    def test_public_read_never_exposes_owner(self):
        share_id = storage_service.create_shared_workout(
            TEST_USER_ID, VALID_WORKOUT_BODY
        )

        data = storage_service.get_shared_workout(share_id)

        assert data is not None
        assert set(data) == {"workout", "createdAt"}
        assert data["workout"] == VALID_WORKOUT_BODY
        for identifier in ("owner_id", "ownerId", "userId", "createdBy"):
            assert identifier not in data
            assert identifier not in data["workout"]

    def test_owner_can_delete_share(self):
        share_id = storage_service.create_shared_workout(
            TEST_USER_ID, VALID_WORKOUT_BODY
        )

        storage_service.delete_shared_workout(share_id, TEST_USER_ID)

        assert storage_service.get_shared_workout(share_id) is None

    def test_non_owner_cannot_delete_share(self):
        share_id = storage_service.create_shared_workout(
            TEST_USER_ID, VALID_WORKOUT_BODY
        )

        with pytest.raises(HTTPException) as exc:
            storage_service.delete_shared_workout(share_id, OTHER_USER_ID)

        assert exc.value.status_code == 403
        assert storage_service.get_shared_workout(share_id) is not None

    def test_legacy_orphan_share_cannot_be_deleted(self):
        with get_db_session() as session:
            session.add(
                SharedWorkout(
                    id="legacy-share",
                    owner_id=None,
                    workout_json=VALID_WORKOUT_BODY,
                )
            )

        with pytest.raises(HTTPException) as exc:
            storage_service.delete_shared_workout("legacy-share", TEST_USER_ID)

        assert exc.value.status_code == 403
        assert storage_service.get_shared_workout("legacy-share") is not None

    def test_unknown_share_returns_404(self):
        with pytest.raises(HTTPException) as exc:
            storage_service.delete_shared_workout("nope", TEST_USER_ID)

        assert exc.value.status_code == 404


# ---------------------------------------------------------------------------
# Account deletion purges owned shares only
# ---------------------------------------------------------------------------

class TestAccountDeletionPurgesShares:
    def test_delete_user_data_removes_owned_shares_only(self):
        storage_service.update_user_profile(TEST_USER_ID, {"name": "Victim"})
        storage_service.update_user_profile(OTHER_USER_ID, {"name": "Survivor"})
        owned = storage_service.create_shared_workout(
            TEST_USER_ID, VALID_WORKOUT_BODY
        )
        kept = storage_service.create_shared_workout(
            OTHER_USER_ID, VALID_WORKOUT_BODY
        )

        storage_service.delete_user_data(TEST_USER_ID)

        assert storage_service.get_shared_workout(owned) is None
        assert storage_service.get_shared_workout(kept) is not None
        assert _owner_of(kept) == OTHER_USER_ID

    def test_delete_user_data_leaves_legacy_orphan_shares(self):
        storage_service.update_user_profile(TEST_USER_ID, {"name": "Victim"})
        with get_db_session() as session:
            session.add(
                SharedWorkout(
                    id="legacy-share",
                    owner_id=None,
                    workout_json=VALID_WORKOUT_BODY,
                )
            )

        storage_service.delete_user_data(TEST_USER_ID)

        # Legacy shares do not belong to anyone: retention policy, not
        # account deletion, removes them.
        assert storage_service.get_shared_workout("legacy-share") is not None


# ---------------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------------

class TestShareRoutes:
    async def test_create_share_passes_owner_to_storage(
        self, client, mock_storage, mock_user_id
    ):
        response = await client.post(
            "/api/workouts/share", json=VALID_WORKOUT_BODY
        )

        assert response.status_code == 200
        mock_storage.create_shared_workout.assert_called_once()
        assert (
            mock_storage.create_shared_workout.call_args.args[0] == mock_user_id
        )

    async def test_public_read_does_not_leak_owner(self, client, mock_storage):
        mock_storage.get_shared_workout.return_value = {
            "workout": VALID_WORKOUT_BODY,
            "createdAt": "2026-01-01T00:00:00+00:00",
            "owner_id": TEST_USER_ID,
            "ownerId": TEST_USER_ID,
        }

        response = await client.get("/api/workouts/shared/share-abc")

        assert response.status_code == 200
        body = response.json()
        assert "owner_id" not in body
        assert "ownerId" not in body
        assert "userId" not in body["workout"]
        assert "userId" not in str(body)

    async def test_delete_own_share_returns_200(
        self, client, mock_storage, mock_user_id
    ):
        response = await client.delete("/api/workouts/share/share-abc")

        assert response.status_code == 200
        assert response.json() == {"status": "deleted"}
        mock_storage.delete_shared_workout.assert_called_once_with(
            "share-abc", mock_user_id
        )

    async def test_delete_non_owner_returns_403(self, client, mock_storage):
        mock_storage.delete_shared_workout.side_effect = HTTPException(
            status_code=403, detail="Forbidden"
        )

        response = await client.delete("/api/workouts/share/foreign-share")

        assert response.status_code == 403

    async def test_delete_legacy_orphan_returns_403(self, client, mock_storage):
        mock_storage.delete_shared_workout.side_effect = HTTPException(
            status_code=403, detail="Forbidden: You do not own this shared workout."
        )

        response = await client.delete("/api/workouts/share/legacy-share")

        assert response.status_code == 403

    async def test_delete_unknown_share_returns_404(self, client, mock_storage):
        mock_storage.delete_shared_workout.side_effect = HTTPException(
            status_code=404, detail="Shared workout not found"
        )

        response = await client.delete("/api/workouts/share/does-not-exist")

        assert response.status_code == 404

    async def test_delete_share_requires_auth(self, unauthenticated_client):
        # Missing credentials return 403 in the repo's auth contract (the
        # middleware reserves 401 for invalid/expired bearer tokens).
        response = await unauthenticated_client.delete(
            "/api/workouts/share/share-abc"
        )

        assert response.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Alembic migration 0005
# ---------------------------------------------------------------------------

class TestMigration0005:
    def test_upgrade_downgrade_upgrade_on_sqlite(self, tmp_path, monkeypatch):
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine, inspect

        backend_dir = Path(__file__).resolve().parent.parent
        db_url = f"sqlite:///{tmp_path / 'migration.db'}"
        monkeypatch.setenv("DATABASE_URL", db_url)

        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        def _columns():
            engine = create_engine(db_url)
            try:
                return {
                    col["name"]
                    for col in inspect(engine).get_columns("shared_workouts")
                }
            finally:
                engine.dispose()

        # Target 0005 explicitly (not "head"): later migrations may exist, and
        # this test only covers the 0005 upgrade/downgrade cycle.
        command.upgrade(cfg, "0005")
        assert "owner_id" in _columns()

        # Pin the target revision: head may move past 0005 (e.g. 0006), so
        # `-1` would no longer exercise this migration's downgrade.
        command.downgrade(cfg, "0004")
        assert "owner_id" not in _columns()

        command.upgrade(cfg, "0005")
        assert "owner_id" in _columns()
