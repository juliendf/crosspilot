"""Analytics service for regeneration KPI tracking.

Design (Phase 1): every generation (initial + regenerate) writes one raw
event row into ``regeneration_events``. The KPI dashboard aggregates those
rows with SQL queries at read time — the Firestore aggregate document is no
longer needed and was removed with the collection.

``regeneration_events`` columns:
    session_id:      client-generated UUID grouping a session
    user_id:         verified user identifier
    is_regeneration: False for initial generation, True for re-rolls
    attempt_number:  0 = initial, 1 = first regen, 2 = second regen
    preset:          preset id, or "none" when absent
    intensity_band:  "low" | "medium" | "high"
    created_at:      UTC timestamp
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select

from db.models import RegenerationEvent
from db.session import get_db_session
from models.analytics import (
    IntensityBreakdown,
    PresetBreakdown,
    RegenerationAnalytics,
)

logger = logging.getLogger(__name__)

# Intensity band thresholds (matches the spec: low 0–3, medium 4–6, high 7–10)
def _intensity_band(intensity: int) -> str:
    """Map a 0–10 intensity value to a named band."""
    if intensity <= 3:
        return "low"
    if intensity <= 6:
        return "medium"
    return "high"


def log_generation_event(
    *,
    session_id: str,
    user_id: str,
    is_regeneration: bool,
    attempt_number: int,
    preset: Optional[str],
    intensity: int,
) -> None:
    """Insert one raw event row.

    This is a fire-and-forget helper — callers should wrap it in a
    try/except so that analytics failures never block the workout response.

    Args:
        session_id: Client UUID that groups initial generation + its re-rolls.
        user_id: Verified user identifier.
        is_regeneration: False for the initial /generate call, True for /regenerate.
        attempt_number: 0 for initial, 1 for first regen, 2 for second regen.
        preset: The training preset ID (e.g. "running", "stations"), or None.
        intensity: Raw 0–10 intensity value from the request.
    """
    band = _intensity_band(intensity)
    preset_key = preset or "none"

    try:
        with get_db_session() as session:
            session.add(
                RegenerationEvent(
                    id=uuid.uuid4().hex,
                    session_id=session_id,
                    user_id=user_id,
                    is_regeneration=is_regeneration,
                    attempt_number=attempt_number,
                    preset=preset_key,
                    intensity_band=band,
                    created_at=datetime.now(timezone.utc),
                )
            )
    except Exception as exc:
        logger.error("log_generation_event failed for session %s: %s", session_id, exc)
        raise


def _empty_summary() -> dict[str, dict[str, int]]:
    """Zeroed breakdown bucket keyed by ``generations``/``regenerations``."""
    return {}


def get_regeneration_analytics() -> RegenerationAnalytics:
    """Return the regeneration KPI dashboard data.

    All-time totals, 30-day window and breakdowns are computed with SQL
    aggregate queries over ``regeneration_events``.

    Returns:
        RegenerationAnalytics response model.
    """
    now = datetime.now(timezone.utc)
    cutoff_30d = now - timedelta(days=30)

    with get_db_session() as session:
        # --- All-time totals ---
        total_gen = int(
            session.execute(
                select(func.count())
                .select_from(RegenerationEvent)
                .where(RegenerationEvent.is_regeneration.is_(False))
            ).scalar_one()
        )
        total_regen = int(
            session.execute(
                select(func.count())
                .select_from(RegenerationEvent)
                .where(RegenerationEvent.is_regeneration.is_(True))
            ).scalar_one()
        )

        # --- 30-day window ---
        gen_30d = int(
            session.execute(
                select(func.count())
                .select_from(RegenerationEvent)
                .where(
                    RegenerationEvent.is_regeneration.is_(False),
                    RegenerationEvent.created_at >= cutoff_30d,
                )
            ).scalar_one()
        )
        regen_30d = int(
            session.execute(
                select(func.count())
                .select_from(RegenerationEvent)
                .where(
                    RegenerationEvent.is_regeneration.is_(True),
                    RegenerationEvent.created_at >= cutoff_30d,
                )
            ).scalar_one()
        )

        # --- Breakdowns (all-time, grouped in SQL) ---
        preset_rows = session.execute(
            select(
                RegenerationEvent.preset,
                RegenerationEvent.is_regeneration,
                func.count(),
            ).group_by(RegenerationEvent.preset, RegenerationEvent.is_regeneration)
        ).all()
        band_rows = session.execute(
            select(
                RegenerationEvent.intensity_band,
                RegenerationEvent.is_regeneration,
                func.count(),
            ).group_by(RegenerationEvent.intensity_band, RegenerationEvent.is_regeneration)
        ).all()

    def _accumulate(rows) -> dict[str, dict[str, int]]:
        summary: dict[str, dict[str, int]] = _empty_summary()
        for key, is_regen, count in rows:
            bucket = summary.setdefault(key, {"generations": 0, "regenerations": 0})
            bucket["regenerations" if is_regen else "generations"] += int(count)
        return summary

    by_preset_raw = _accumulate(preset_rows)
    by_band_raw = _accumulate(band_rows)

    total_gen = int(total_gen)
    total_regen = int(total_regen)
    overall_rate = (total_regen / total_gen) if total_gen > 0 else 0.0

    gen_30d = int(gen_30d)
    regen_30d = int(regen_30d)
    rate_30d = (regen_30d / gen_30d) if gen_30d > 0 else 0.0

    # --- Build breakdown lists ---
    by_preset = [
        PresetBreakdown(
            preset=p,
            totalGenerations=v.get("generations", 0),
            totalRegenerations=v.get("regenerations", 0),
            regenerationRate=(
                v.get("regenerations", 0) / v.get("generations", 1)
                if v.get("generations", 0) > 0
                else 0.0
            ),
        )
        for p, v in by_preset_raw.items()
    ]
    by_preset.sort(key=lambda x: x.totalRegenerations, reverse=True)

    band_order = {"low": 0, "medium": 1, "high": 2}
    by_band = [
        IntensityBreakdown(
            band=b,
            totalGenerations=v.get("generations", 0),
            totalRegenerations=v.get("regenerations", 0),
            regenerationRate=(
                v.get("regenerations", 0) / v.get("generations", 1)
                if v.get("generations", 0) > 0
                else 0.0
            ),
        )
        for b, v in by_band_raw.items()
    ]
    by_band.sort(key=lambda x: band_order.get(x.band, 99))

    return RegenerationAnalytics(
        totalGenerations=total_gen,
        totalRegenerations=total_regen,
        overallRegenerationRate=round(overall_rate, 4),
        last30DaysGenerations=gen_30d,
        last30DaysRegenerations=regen_30d,
        last30DaysRate=round(rate_30d, 4),
        byPreset=by_preset,
        byIntensityBand=by_band,
        computedAt=now.isoformat(),
    )
