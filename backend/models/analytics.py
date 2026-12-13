from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel


class PresetBreakdown(BaseModel):
    """Regeneration counts broken down by training preset."""

    preset: str
    totalGenerations: int
    totalRegenerations: int
    regenerationRate: float  # 0.0–1.0


class IntensityBreakdown(BaseModel):
    """Regeneration counts broken down by intensity band."""

    band: str  # "low" | "medium" | "high"
    totalGenerations: int
    totalRegenerations: int
    regenerationRate: float  # 0.0–1.0


class RegenerationAnalytics(BaseModel):
    """Top-level response model for the admin regeneration KPI endpoint."""

    # All-time totals (from aggregate doc — O(1) read)
    totalGenerations: int
    totalRegenerations: int
    overallRegenerationRate: float  # 0.0–1.0

    # Last-30-day window (from timestamp queries on raw events)
    last30DaysGenerations: int
    last30DaysRegenerations: int
    last30DaysRate: float

    # Breakdowns (all-time)
    byPreset: List[PresetBreakdown]
    byIntensityBand: List[IntensityBreakdown]

    # Metadata
    computedAt: Optional[str] = None
