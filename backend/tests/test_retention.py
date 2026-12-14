"""Retention cleanup for unbounded and expired rows (issue #29).

Covers:

    - batched deletion of expired/revoked refresh tokens, expired
      rate-limit windows, old regeneration events and legacy orphan
      shared_workouts (owner_id IS NULL, 90-day policy)
    - recent/live rows and owned shares stay untouched
    - RETENTION_*_DAYS=0 disables a rule
    - --dry-run reports counts without deleting anything
    - CLI `python -m cli prune` exit codes and output
    - Alembic migration 0007 upgrades, downgrades and re-upgrades cleanly
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import inspect

from config import Settings
from db.models import (
    RateLimitWindow,
    RefreshToken,
    RegenerationEvent,
    SharedWorkout,
    User,
)
from db.session import get_db_session
from services.retention_service import run_retention_cleanup

pytestmark = pytest.mark.usefixtures("test_database")

TEST_USER_ID = "retention-user"

NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


def _days_ago(days: int) -> datetime:
    return NOW - timedelta(days=days)


def _settings(**overrides) -> Settings:
    """Retention settings matching the documented defaults, overridable."""
    base = dict(
        environment="development",
        secret_key="test-secret-key-0123456789-abcdefghij",
        retention_refresh_tokens_days=7,
        retention_rate_limit_windows_days=7,
        retention_regeneration_events_days=90,
        retention_legacy_shares_days=90,
        retention_shared_workouts_days=0,
        retention_batch_size=500,
        enable_startup_retention_cleanup=False,
    )
    base.update(overrides)
    return Settings(**base)


def _seed_user() -> None:
    with get_db_session() as session:
        session.add(User(id=TEST_USER_ID, email="retention@example.com"))


def _add_refresh_token(token_id, *, expires_at, revoked_at=None):
    with get_db_session() as session:
        session.add(
            RefreshToken(
                id=token_id,
                user_id=TEST_USER_ID,
                token_hash=f"hash-{token_id}",
                expires_at=expires_at,
                revoked_at=revoked_at,
            )
        )


def _add_window(key, window_end):
    with get_db_session() as session:
        session.add(
            RateLimitWindow(
                limiter="workout_generate",
                user_id=key,
                window_bucket=int(window_end.timestamp()),
                window_end=window_end,
                count=1,
            )
        )


def _add_event(event_id, created_at):
    with get_db_session() as session:
        session.add(
            RegenerationEvent(
                id=event_id,
                session_id=f"session-{event_id}",
                user_id=TEST_USER_ID,
                is_regeneration=False,
                attempt_number=1,
                preset="hyrox",
                intensity_band="moderate",
                created_at=created_at,
            )
        )


def _add_share(share_id, *, created_at, owner_id=None):
    with get_db_session() as session:
        session.add(
            SharedWorkout(
                id=share_id,
                owner_id=owner_id,
                workout_json={"title": share_id},
                created_at=created_at,
            )
        )


def _ids(model) -> set:
    with get_db_session() as session:
        mapper = model.__mapper__
        pk_cols = [c.name for c in mapper.primary_key]
        rows = session.query(*[getattr(model, c) for c in pk_cols]).all()
        if len(pk_cols) == 1:
            return {row[0] for row in rows}
        return {tuple(row) for row in rows}


# ---------------------------------------------------------------------------
# Service: batched cleanup
# ---------------------------------------------------------------------------


class TestRetentionCleanup:
    def test_deletes_expired_rows_and_keeps_live_rows(self):
        _seed_user()
        # Refresh tokens: expired / revoked-old / revoked-recent / active.
        _add_refresh_token("tok-expired", expires_at=_days_ago(10))
        _add_refresh_token("tok-revoked-old", expires_at=_days_ago(2), revoked_at=_days_ago(9))
        _add_refresh_token("tok-revoked-recent", expires_at=_days_ago(2), revoked_at=_days_ago(1))
        _add_refresh_token("tok-active", expires_at=NOW + timedelta(days=10))
        # Rate-limit windows: expired / recent.
        _add_window("win-old", _days_ago(8))
        _add_window("win-new", _days_ago(1))
        # Regeneration events: old / recent.
        _add_event("ev-old", _days_ago(100))
        _add_event("ev-new", _days_ago(10))
        # Shares: legacy orphan old/recent, owned old/recent.
        _add_share("share-orphan-old", created_at=_days_ago(100))
        _add_share("share-orphan-new", created_at=_days_ago(10))
        _add_share("share-owned-old", created_at=_days_ago(100), owner_id=TEST_USER_ID)
        _add_share("share-owned-new", created_at=_days_ago(10), owner_id=TEST_USER_ID)

        report = run_retention_cleanup(settings=_settings(), now=NOW)

        assert report.as_dict() == {
            "refresh_tokens": 2,  # tok-expired + tok-revoked-old
            "rate_limit_windows": 1,
            "regeneration_events": 1,
            "shared_workouts_legacy": 1,
            "shared_workouts_owned": 0,  # TTL disabled by default
        }
        assert _ids(RefreshToken) == {"tok-revoked-recent", "tok-active"}
        assert _ids(RateLimitWindow) == {("workout_generate", "win-new", int(_days_ago(1).timestamp()))}
        assert _ids(RegenerationEvent) == {"ev-new"}
        assert _ids(SharedWorkout) == {
            "share-orphan-new",
            "share-owned-old",
            "share-owned-new",
        }

    def test_dry_run_counts_without_deleting(self):
        _seed_user()
        _add_refresh_token("tok-expired", expires_at=_days_ago(10))
        _add_refresh_token("tok-active", expires_at=NOW + timedelta(days=10))
        _add_window("win-old", _days_ago(8))
        _add_event("ev-old", _days_ago(100))
        _add_share("share-orphan-old", created_at=_days_ago(100))
        _add_share("share-owned-old", created_at=_days_ago(100), owner_id=TEST_USER_ID)

        report = run_retention_cleanup(settings=_settings(), now=NOW, dry_run=True)

        assert report.dry_run is True
        assert report.as_dict() == {
            "refresh_tokens": 1,
            "rate_limit_windows": 1,
            "regeneration_events": 1,
            "shared_workouts_legacy": 1,
            "shared_workouts_owned": 0,
        }
        # Nothing was deleted.
        assert _ids(RefreshToken) == {"tok-expired", "tok-active"}
        assert _ids(RateLimitWindow) == {("workout_generate", "win-old", int(_days_ago(8).timestamp()))}
        assert _ids(RegenerationEvent) == {"ev-old"}
        assert _ids(SharedWorkout) == {"share-orphan-old", "share-owned-old"}

    def test_zero_days_disable_rules(self):
        _seed_user()
        _add_refresh_token("tok-expired", expires_at=_days_ago(10))
        _add_window("win-old", _days_ago(8))
        _add_event("ev-old", _days_ago(100))
        _add_share("share-orphan-old", created_at=_days_ago(100))
        _add_share("share-owned-old", created_at=_days_ago(100), owner_id=TEST_USER_ID)

        report = run_retention_cleanup(
            settings=_settings(
                retention_refresh_tokens_days=0,
                retention_rate_limit_windows_days=0,
                retention_regeneration_events_days=0,
                retention_legacy_shares_days=0,
                retention_shared_workouts_days=0,
            ),
            now=NOW,
        )

        assert set(report.disabled_rules) == {
            "refresh_tokens",
            "rate_limit_windows",
            "regeneration_events",
            "shared_workouts_legacy",
            "shared_workouts_owned",
        }
        assert report.as_dict() == {
            "refresh_tokens": 0,
            "rate_limit_windows": 0,
            "regeneration_events": 0,
            "shared_workouts_legacy": 0,
            "shared_workouts_owned": 0,
        }
        assert _ids(RefreshToken) == {"tok-expired"}
        assert _ids(RateLimitWindow) == {("workout_generate", "win-old", int(_days_ago(8).timestamp()))}
        assert _ids(RegenerationEvent) == {"ev-old"}
        assert _ids(SharedWorkout) == {"share-orphan-old", "share-owned-old"}

    def test_owned_share_ttl_when_configured(self):
        _seed_user()
        _add_share("share-owned-old", created_at=_days_ago(100), owner_id=TEST_USER_ID)
        _add_share("share-owned-new", created_at=_days_ago(10), owner_id=TEST_USER_ID)
        _add_share("share-orphan-old", created_at=_days_ago(100))

        report = run_retention_cleanup(
            settings=_settings(
                retention_shared_workouts_days=30,
                retention_legacy_shares_days=0,  # isolate the owned-share TTL
            ),
            now=NOW,
        )

        assert report.shared_workouts_owned == 1
        assert _ids(SharedWorkout) == {"share-owned-new", "share-orphan-old"}

    def test_small_batch_size_still_deletes_everything(self):
        _seed_user()
        for i in range(5):
            _add_event(f"ev-{i}", _days_ago(100))

        report = run_retention_cleanup(settings=_settings(), now=NOW, batch_size=2)

        assert report.regeneration_events == 5
        assert _ids(RegenerationEvent) == set()

    def test_expired_and_revoked_token_deleted_once(self):
        """A token both expired and revoked is neither double-counted nor
        left behind by the two deletion passes."""
        _seed_user()
        _add_refresh_token(
            "tok-both", expires_at=_days_ago(20), revoked_at=_days_ago(15)
        )

        report = run_retention_cleanup(settings=_settings(), now=NOW)

        assert report.refresh_tokens == 1
        assert _ids(RefreshToken) == set()

    def test_invalid_batch_size_raises(self):
        with pytest.raises(ValueError):
            run_retention_cleanup(settings=_settings(), batch_size=0)

    def test_empty_database_is_a_noop(self):
        report = run_retention_cleanup(settings=_settings(), now=NOW)
        assert report.as_dict() == {
            "refresh_tokens": 0,
            "rate_limit_windows": 0,
            "regeneration_events": 0,
            "shared_workouts_legacy": 0,
            "shared_workouts_owned": 0,
        }


# ---------------------------------------------------------------------------
# CLI: python -m cli prune
# ---------------------------------------------------------------------------


class TestCliPrune:
    def test_prune_deletes_and_reports_counts(self):
        import cli

        _seed_user()
        _add_refresh_token("tok-expired", expires_at=_days_ago(10))
        _add_event("ev-old", _days_ago(100))

        assert cli.main(["prune"]) == 0
        assert _ids(RefreshToken) == set()
        assert _ids(RegenerationEvent) == set()

    def test_prune_dry_run_keeps_rows(self, capsys):
        import cli

        _seed_user()
        _add_refresh_token("tok-expired", expires_at=_days_ago(10))

        assert cli.main(["prune", "--dry-run"]) == 0
        output = capsys.readouterr().out
        assert "refresh_tokens: would delete (dry run) 1" in output
        assert _ids(RefreshToken) == {"tok-expired"}

    def test_prune_cleanup_retention_alias(self, capsys):
        import cli

        _seed_user()
        _add_event("ev-old", _days_ago(100))
        assert cli.main(["cleanup-retention"]) == 0
        assert "regeneration_events: deleted 1" in capsys.readouterr().out
        assert _ids(RegenerationEvent) == set()

    def test_prune_rejects_non_positive_batch_size(self):
        import cli

        assert cli.main(["prune", "--batch-size", "0"]) == 1

    def test_prune_reports_failure_cleanly(self, capsys):
        import cli

        with patch(
            "services.retention_service.run_retention_cleanup",
            side_effect=RuntimeError("db busy"),
        ):
            assert cli.main(["prune"]) == 1
        assert "Error: retention cleanup failed" in capsys.readouterr().err

    def test_prune_batch_size_override_reaches_service(self):
        import cli

        _seed_user()
        for i in range(3):
            _add_event(f"ev-{i}", _days_ago(100))

        assert cli.main(["prune", "--batch-size", "1"]) == 0
        assert _ids(RegenerationEvent) == set()


# ---------------------------------------------------------------------------
# Startup cleanup wiring (main.py lifespan)
# ---------------------------------------------------------------------------


class TestStartupCleanup:
    async def test_startup_cleanup_runs_when_enabled(self, monkeypatch):
        from config import reset_settings_cache
        from main import app

        monkeypatch.setenv("ENABLE_STARTUP_RETENTION_CLEANUP", "true")
        reset_settings_cache()
        try:
            with patch(
                "services.retention_service.run_retention_cleanup",
                return_value=MagicMock(as_dict=lambda: {}),
            ) as mock_cleanup:
                async with app.router.lifespan_context(app):
                    pass
            mock_cleanup.assert_called_once()
        finally:
            reset_settings_cache()

    async def test_startup_cleanup_skipped_by_default(self, monkeypatch):
        from config import reset_settings_cache
        from main import app

        monkeypatch.delenv("ENABLE_STARTUP_RETENTION_CLEANUP", raising=False)
        reset_settings_cache()
        try:
            with patch(
                "services.retention_service.run_retention_cleanup"
            ) as mock_cleanup:
                async with app.router.lifespan_context(app):
                    pass
            mock_cleanup.assert_not_called()
        finally:
            reset_settings_cache()

    async def test_startup_cleanup_failure_does_not_block_startup(self, monkeypatch):
        from config import reset_settings_cache
        from main import app

        monkeypatch.setenv("ENABLE_STARTUP_RETENTION_CLEANUP", "true")
        reset_settings_cache()
        try:
            with patch(
                "services.retention_service.run_retention_cleanup",
                side_effect=RuntimeError("boom"),
            ):
                # Lifespan startup must not raise.
                async with app.router.lifespan_context(app):
                    pass
        finally:
            reset_settings_cache()


# ---------------------------------------------------------------------------
# Settings validation
# ---------------------------------------------------------------------------


class TestRetentionSettings:
    def test_negative_days_are_rejected(self, monkeypatch):
        from config import Settings

        monkeypatch.setenv("RETENTION_REGENERATION_EVENTS_DAYS", "-90")
        with pytest.raises(ValueError, match="must be >= 0"):
            Settings.from_env()

    def test_non_positive_batch_size_is_rejected(self, monkeypatch):
        from config import Settings

        monkeypatch.setenv("RETENTION_BATCH_SIZE", "0")
        with pytest.raises(ValueError, match="RETENTION_BATCH_SIZE"):
            Settings.from_env()

    def test_documented_defaults(self):
        from config import Settings

        settings = Settings.from_env()
        assert settings.retention_refresh_tokens_days == 7
        assert settings.retention_rate_limit_windows_days == 7
        assert settings.retention_regeneration_events_days == 90
        assert settings.retention_legacy_shares_days == 90
        assert settings.retention_shared_workouts_days == 0
        assert settings.retention_batch_size == 500
        assert settings.enable_startup_retention_cleanup is False


# ---------------------------------------------------------------------------
# Alembic migration 0007 (retention indexes)
# ---------------------------------------------------------------------------


class TestMigration0007:
    def test_upgrade_downgrade_upgrade_on_sqlite(self, tmp_path, monkeypatch):
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine

        backend_dir = Path(__file__).resolve().parent.parent
        db_url = f"sqlite:///{tmp_path / 'migration.db'}"
        monkeypatch.setenv("DATABASE_URL", db_url)

        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        def _index_names():
            engine = create_engine(db_url)
            try:
                names: set[str] = set()
                for table in (
                    "refresh_tokens",
                    "regeneration_events",
                    "shared_workouts",
                ):
                    names |= {
                        ix["name"] for ix in inspect(engine).get_indexes(table)
                    }
                return names
            finally:
                engine.dispose()

        expected = {
            "ix_refresh_tokens_expires_at",
            "ix_refresh_tokens_revoked_at",
            "ix_regeneration_events_created_at",
            "ix_shared_workouts_created_at",
        }

        command.upgrade(cfg, "head")
        assert expected <= _index_names()

        command.downgrade(cfg, "-1")
        assert expected.isdisjoint(_index_names())

        # Re-upgrading (and re-running upgrade on an already-migrated DB
        # state) must be idempotent thanks to the inspector guard.
        command.upgrade(cfg, "head")
        assert expected <= _index_names()

    def test_upgrade_skips_indexes_that_already_exist(self, tmp_path, monkeypatch):
        """Re-running 0007 with the indexes present must not abort.

        Rewinds the recorded revision to 0006 so Alembic re-applies 0007 on a
        database that already has the indexes (e.g. schema bootstrapped from
        Base.metadata.create_all): the inspector guard skips them.
        """
        from alembic import command
        from alembic.config import Config
        from sqlalchemy import create_engine, text

        backend_dir = Path(__file__).resolve().parent.parent
        db_url = f"sqlite:///{tmp_path / 'migration.db'}"
        monkeypatch.setenv("DATABASE_URL", db_url)

        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        command.upgrade(cfg, "head")
        engine = create_engine(db_url)
        try:
            with engine.begin() as conn:
                conn.execute(
                    text("UPDATE alembic_version SET version_num = '0006'")
                )
        finally:
            engine.dispose()
        command.upgrade(cfg, "head")  # must not raise on existing indexes

    def test_rate_limit_windows_window_end_is_indexed(self):
        engine_index_names = {
            ix.name
            for ix in RateLimitWindow.__table__.indexes
        }
        assert "ix_rate_limit_windows_window_end" in engine_index_names

    def test_refresh_token_retention_columns_are_indexed(self):
        token_index_names = {ix.name for ix in RefreshToken.__table__.indexes}
        assert "ix_refresh_tokens_expires_at" in token_index_names
        assert "ix_refresh_tokens_revoked_at" in token_index_names
