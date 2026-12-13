"""
Unit tests for services/analytics_service.py.

Tests run against an isolated SQLite database (schema created by
the conftest autouse fixture) and cover:
    - _intensity_band(): boundary values at 0, 3, 4, 6, 7, 10
    - log_generation_event(): inserts a row into regeneration_events
    - get_regeneration_analytics(): SQL aggregation of totals, 30-day
      window, byPreset and byIntensityBand breakdowns, zero-state
"""

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from db.session import get_db_session
from db.models import RegenerationEvent
from services.analytics_service import (
    _intensity_band,
    log_generation_event,
    get_regeneration_analytics,
)


def _seed_event(
    *,
    session_id: str = "sess-1",
    user_id: str = "user-1",
    is_regeneration: bool = False,
    attempt_number: int = 0,
    preset: str | None = "running",
    intensity: int = 5,
    created_at: datetime | None = None,
) -> None:
    from services.analytics_service import _intensity_band as band_of

    with get_db_session() as session:
        session.add(
            RegenerationEvent(
                id=f"evt-{session_id}-{attempt_number}-{int(created_at.timestamp()) if created_at else 0}",
                session_id=session_id,
                user_id=user_id,
                is_regeneration=is_regeneration,
                attempt_number=attempt_number,
                preset=preset or "none",
                intensity_band=band_of(intensity),
                created_at=created_at or datetime.now(timezone.utc),
            )
        )


# ---------------------------------------------------------------------------
# _intensity_band
# ---------------------------------------------------------------------------

class TestIntensityBand:
    """Boundary-value tests for the intensity → band mapping."""

    def test_zero_is_low(self):
        assert _intensity_band(0) == "low"

    def test_three_is_low(self):
        assert _intensity_band(3) == "low"

    def test_four_is_medium(self):
        assert _intensity_band(4) == "medium"

    def test_six_is_medium(self):
        assert _intensity_band(6) == "medium"

    def test_seven_is_high(self):
        assert _intensity_band(7) == "high"

    def test_ten_is_high(self):
        assert _intensity_band(10) == "high"

    def test_mid_low(self):
        assert _intensity_band(1) == "low"

    def test_mid_medium(self):
        assert _intensity_band(5) == "medium"

    def test_mid_high(self):
        assert _intensity_band(9) == "high"


# ---------------------------------------------------------------------------
# log_generation_event
# ---------------------------------------------------------------------------

class TestLogGenerationEvent:
    """Tests for the fire-and-forget event logger."""

    def test_inserts_a_row(self):
        log_generation_event(
            session_id="sess-1",
            user_id="user-1",
            is_regeneration=False,
            attempt_number=0,
            preset="running",
            intensity=5,
        )

        with get_db_session() as session:
            rows = session.query(RegenerationEvent).all()
        assert len(rows) == 1
        assert rows[0].session_id == "sess-1"
        assert rows[0].user_id == "user-1"
        assert rows[0].is_regeneration is False
        assert rows[0].attempt_number == 0
        assert rows[0].preset == "running"
        assert rows[0].intensity_band == "medium"

    def test_regeneration_flag_and_band(self):
        log_generation_event(
            session_id="sess-2",
            user_id="user-1",
            is_regeneration=True,
            attempt_number=1,
            preset="stations",
            intensity=9,
        )

        with get_db_session() as session:
            row = session.query(RegenerationEvent).one()
        assert row.is_regeneration is True
        assert row.attempt_number == 1
        assert row.intensity_band == "high"

    def test_preset_none_stored_as_none_key(self):
        """When preset is None, it is stored under the 'none' key."""
        log_generation_event(
            session_id="sess-3",
            user_id="user-1",
            is_regeneration=False,
            attempt_number=0,
            preset=None,
            intensity=2,
        )

        with get_db_session() as session:
            row = session.query(RegenerationEvent).one()
        assert row.preset == "none"

    def test_db_error_is_reraised(self):
        """If the insert fails, log_generation_event re-raises it."""
        with patch(
            "services.analytics_service.get_db_session",
            side_effect=RuntimeError("database unavailable"),
        ):
            with pytest.raises(Exception, match="database unavailable"):
                log_generation_event(
                    session_id="sess-4",
                    user_id="user-1",
                    is_regeneration=False,
                    attempt_number=0,
                    preset="running",
                    intensity=5,
                )


# ---------------------------------------------------------------------------
# get_regeneration_analytics
# ---------------------------------------------------------------------------

class TestGetRegenerationAnalytics:
    """Tests for the admin analytics read function."""

    def test_returns_regeneration_analytics_model(self):
        from models.analytics import RegenerationAnalytics

        result = get_regeneration_analytics()
        assert isinstance(result, RegenerationAnalytics)

    def test_all_time_totals(self):
        _seed_event(is_regeneration=False, attempt_number=0)
        _seed_event(session_id="s2", is_regeneration=False, attempt_number=0)
        _seed_event(session_id="s3", is_regeneration=True, attempt_number=1)

        result = get_regeneration_analytics()

        assert result.totalGenerations == 2
        assert result.totalRegenerations == 1
        assert result.overallRegenerationRate == pytest.approx(0.5, abs=1e-4)

    def test_30_day_window_excludes_old_events(self):
        recent = datetime.now(timezone.utc) - timedelta(days=1)
        old = datetime.now(timezone.utc) - timedelta(days=45)

        _seed_event(session_id="recent-gen", is_regeneration=False, created_at=recent)
        _seed_event(session_id="recent-regen", is_regeneration=True, attempt_number=1, created_at=recent)
        _seed_event(session_id="old-gen", is_regeneration=False, created_at=old)
        _seed_event(session_id="old-regen", is_regeneration=True, attempt_number=1, created_at=old)

        result = get_regeneration_analytics()

        assert result.last30DaysGenerations == 1
        assert result.last30DaysRegenerations == 1
        assert result.last30DaysRate == pytest.approx(1.0, abs=1e-4)
        # All-time totals include the old events.
        assert result.totalGenerations == 2
        assert result.totalRegenerations == 2

    def test_zero_state_when_no_events(self):
        result = get_regeneration_analytics()

        assert result.totalGenerations == 0
        assert result.totalRegenerations == 0
        assert result.overallRegenerationRate == 0.0
        assert result.last30DaysGenerations == 0
        assert result.last30DaysRegenerations == 0
        assert result.last30DaysRate == 0.0

    def test_by_preset_sorted_by_total_regenerations_desc(self):
        _seed_event(preset="running", is_regeneration=False)
        _seed_event(preset="running", is_regeneration=True, attempt_number=1, session_id="r1")
        _seed_event(preset="hyrox", is_regeneration=False, session_id="h0")
        _seed_event(preset="hyrox", is_regeneration=True, attempt_number=1, session_id="h1")
        _seed_event(preset="hyrox", is_regeneration=True, attempt_number=2, session_id="h2")

        result = get_regeneration_analytics()

        assert result.byPreset[0].preset == "hyrox"  # highest regens first
        assert result.byPreset[0].totalRegenerations == 2
        assert result.byPreset[1].preset == "running"
        assert result.byPreset[1].totalRegenerations == 1

    def test_by_intensity_band_sorted_low_medium_high(self):
        _seed_event(intensity=2, session_id="b1")   # low
        _seed_event(intensity=5, session_id="b2")   # medium
        _seed_event(intensity=8, session_id="b3")   # high

        result = get_regeneration_analytics()

        bands = [b.band for b in result.byIntensityBand]
        assert bands == ["low", "medium", "high"]

    def test_breakdown_rates_are_zero_division_safe(self):
        _seed_event(preset="running", is_regeneration=False)

        result = get_regeneration_analytics()

        assert result.byPreset[0].totalGenerations == 1
        assert result.byPreset[0].totalRegenerations == 0
        assert result.byPreset[0].regenerationRate == 0.0
