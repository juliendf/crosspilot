"""Retention cleanup for unbounded and expired rows (issue #29).

Deletes, in bounded batches (never one unbounded ``DELETE``):

- Expired or revoked ``refresh_tokens`` older than
  ``RETENTION_REFRESH_TOKENS_DAYS`` (default 7 days after expiry/revocation,
  so a revoked token still serves as short-term replay-forensics evidence).
- Expired ``rate_limit_windows`` rows whose ``window_end`` is older than
  ``RETENTION_RATE_LIMIT_WINDOWS_DAYS``.
- ``regeneration_events`` older than ``RETENTION_REGENERATION_EVENTS_DAYS``
  (default 90 days, the analytics retention window).
- Legacy orphan ``shared_workouts`` (``owner_id IS NULL``, shares created
  before ownership was recorded) older than ``RETENTION_LEGACY_SHARES_DAYS``
  (default 90 days — the policy documented in the self-hosting guide).
- Optionally, *owned* ``shared_workouts`` older than
  ``RETENTION_SHARED_WORKOUTS_DAYS`` (0 = keep owned shares forever, the
  self-hosted default).

Every rule can be disabled with ``0`` days. Each deletion batch selects at
most ``batch_size`` primary keys first, then deletes exactly those rows and
commits, so long transactions and lock pressure stay minimal on both SQLite
and PostgreSQL.

Run on demand with ``python -m cli prune`` (cron-friendly), or opt into a
startup pass with ``ENABLE_STARTUP_RETENTION_CLEANUP=true``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence, Type

from sqlalchemy import tuple_
from sqlalchemy.orm import Session as OrmSession

from config import Settings, get_settings
from db.models import (
    RateLimitWindow,
    RefreshToken,
    RegenerationEvent,
    SharedWorkout,
)
from db.session import get_db_session

logger = logging.getLogger(__name__)

# Clamp for composite-primary-key batches: each key expands to one bind
# parameter per column, and drivers cap the statement's bind count
# (SQLite 999 legacy / 32766, PostgreSQL 65535). 1000 keys x 3 columns is
# safely under every supported driver.
_MAX_TUPLE_IN_KEYS = 1000


@dataclass
class RetentionReport:
    """Structured deletion counts per pruned table (0 when disabled)."""

    refresh_tokens: int = 0
    rate_limit_windows: int = 0
    regeneration_events: int = 0
    # Legacy orphan shares (owner_id IS NULL).
    shared_workouts_legacy: int = 0
    # Owned shares past RETENTION_SHARED_WORKOUTS_DAYS (0 when disabled).
    shared_workouts_owned: int = 0
    dry_run: bool = False
    disabled_rules: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, int]:
        """Row counts only, keyed by table (suitable for logs/CLI output)."""
        return {
            "refresh_tokens": self.refresh_tokens,
            "rate_limit_windows": self.rate_limit_windows,
            "regeneration_events": self.regeneration_events,
            "shared_workouts_legacy": self.shared_workouts_legacy,
            "shared_workouts_owned": self.shared_workouts_owned,
        }


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _delete_in_batches(
    session: OrmSession,
    model: Type[Any],
    criteria: Sequence[Any],
    pk_columns: Sequence[Any],
    batch_size: int,
) -> int:
    """Delete rows matching ``criteria`` in bounded primary-key batches.

    Each iteration selects at most ``batch_size`` primary keys, deletes the
    matching rows in one statement and commits, then repeats until nothing is
    left. This keeps every DELETE bounded and every transaction short.

    For composite primary keys the per-batch size is clamped further (see
    ``_MAX_TUPLE_IN_KEYS``) so the ``tuple_ ... IN`` statement stays under
    driver bind-parameter limits (SQLite 999/32766, PostgreSQL 65535).

    Args:
        session: Active SQLAlchemy session.
        model: ORM model to delete from.
        criteria: SQLAlchemy filter expressions (already applied).
        pk_columns: Primary-key columns to select and match on.
        batch_size: Maximum rows per DELETE statement.

    Returns:
        Total number of rows deleted.
    """
    if len(pk_columns) > 1:
        # Each key expands to one bind parameter per column.
        batch_size = min(batch_size, _MAX_TUPLE_IN_KEYS)

    total = 0
    while True:
        keys = session.query(*pk_columns).filter(*criteria).limit(batch_size).all()
        if not keys:
            break
        if len(pk_columns) == 1:
            match_expr: Any = pk_columns[0].in_([row[0] for row in keys])
        else:
            # tuple_.in_ works on both SQLite and PostgreSQL.
            match_expr = tuple_(*pk_columns).in_([tuple(row) for row in keys])
        deleted = (
            session.query(model)
            .filter(match_expr)
            .delete(synchronize_session=False)
        )
        session.commit()
        total += deleted
        if deleted == 0:
            # Every selected key vanished between SELECT and DELETE (a
            # concurrent pruner raced us); re-looping would spin forever.
            break
    return total


def run_retention_cleanup(
    settings: Optional[Settings] = None,
    batch_size: Optional[int] = None,
    dry_run: bool = False,
    now: Optional[datetime] = None,
) -> RetentionReport:
    """Prune expired/unbounded rows in batches and return structured counts.

    Args:
        settings: Settings source for retention windows; defaults to
            ``get_settings()``.
        batch_size: Override for ``RETENTION_BATCH_SIZE`` (must be >= 1).
        dry_run: Count matching rows without deleting anything.
        now: Injected clock for tests; defaults to the current UTC time.

    Returns:
        RetentionReport with per-table counts. In dry-run mode the counts are
        computed with ``COUNT(*)`` and no row is modified.

    Raises:
        ValueError: If ``batch_size`` is not a positive integer.
    """
    settings = settings or get_settings()
    if batch_size is None:
        batch_size = settings.retention_batch_size
    if batch_size < 1:
        raise ValueError(f"batch_size must be >= 1, got {batch_size}")

    now = now or _utcnow()
    report = RetentionReport(dry_run=dry_run)

    with get_db_session() as session:

        def _prune(
            name: str,
            model: Type[Any],
            count_criteria: Sequence[Any],
            delete_passes: Sequence[tuple[Sequence[Any], Sequence[Any]]],
            target: str,
            days: int,
        ) -> None:
            """Apply one retention rule.

            In dry-run mode the rows are only counted (one COUNT query).
            In delete mode every pass in ``delete_passes`` is batch-deleted
            sequentially and the total is reported — no unbounded COUNT is
            paid for.
            """
            if days <= 0:
                report.disabled_rules.append(name)
                return
            if dry_run:
                setattr(
                    report,
                    target,
                    session.query(model).filter(*count_criteria).count(),
                )
                return
            deleted = 0
            for criteria, pk_columns in delete_passes:
                deleted += _delete_in_batches(
                    session, model, criteria, pk_columns, batch_size
                )
            setattr(report, target, deleted)

        cutoff_rt = now - timedelta(days=settings.retention_refresh_tokens_days)
        expired_tokens = (RefreshToken.expires_at < cutoff_rt,)
        revoked_tokens = (
            RefreshToken.revoked_at.isnot(None),
            RefreshToken.revoked_at < cutoff_rt,
        )
        _prune(
            "refresh_tokens",
            RefreshToken,
            # Single OR filter for the dry-run COUNT so a token that is both
            # expired and revoked is not double-counted. Deletion runs two
            # index-friendly passes (expires_at, then revoked_at); the first
            # pass removes any overlap before the second selects.
            (expired_tokens[0] | (revoked_tokens[0] & revoked_tokens[1]),),
            (
                (expired_tokens, (RefreshToken.id,)),
                (revoked_tokens, (RefreshToken.id,)),
            ),
            "refresh_tokens",
            settings.retention_refresh_tokens_days,
        )

        # 2. Expired rate-limit windows.
        cutoff_w = now - timedelta(days=settings.retention_rate_limit_windows_days)
        window_criteria = (RateLimitWindow.window_end < cutoff_w,)
        window_pks = (
            RateLimitWindow.limiter,
            RateLimitWindow.user_id,
            RateLimitWindow.window_bucket,
        )
        _prune(
            "rate_limit_windows",
            RateLimitWindow,
            window_criteria,
            ((window_criteria, window_pks),),
            "rate_limit_windows",
            settings.retention_rate_limit_windows_days,
        )

        # 3. Old regeneration analytics events.
        cutoff_e = now - timedelta(
            days=settings.retention_regeneration_events_days
        )
        event_criteria = (RegenerationEvent.created_at < cutoff_e,)
        _prune(
            "regeneration_events",
            RegenerationEvent,
            event_criteria,
            ((event_criteria, (RegenerationEvent.id,)),),
            "regeneration_events",
            settings.retention_regeneration_events_days,
        )

        # 4. Legacy orphan shares (owner_id IS NULL), 90-day policy.
        cutoff_l = now - timedelta(days=settings.retention_legacy_shares_days)
        legacy_criteria = (
            SharedWorkout.owner_id.is_(None),
            SharedWorkout.created_at < cutoff_l,
        )
        _prune(
            "shared_workouts_legacy",
            SharedWorkout,
            legacy_criteria,
            ((legacy_criteria, (SharedWorkout.id,)),),
            "shared_workouts_legacy",
            settings.retention_legacy_shares_days,
        )

        # 5. Optional TTL for owned shares (0 = keep them, the default).
        cutoff_o = now - timedelta(
            days=settings.retention_shared_workouts_days
        )
        owned_criteria = (
            SharedWorkout.owner_id.isnot(None),
            SharedWorkout.created_at < cutoff_o,
        )
        _prune(
            "shared_workouts_owned",
            SharedWorkout,
            owned_criteria,
            ((owned_criteria, (SharedWorkout.id,)),),
            "shared_workouts_owned",
            settings.retention_shared_workouts_days,
        )

    if dry_run:
        logger.info(
            "Retention dry-run counts: %s (disabled rules: %s)",
            report.as_dict(),
            report.disabled_rules,
        )
    else:
        logger.info(
            "Retention cleanup deleted: %s (disabled rules: %s)",
            report.as_dict(),
            report.disabled_rules,
        )
    return report
