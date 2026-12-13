"""Shared helpers for the storage service modules.

Keeping these in one place avoids duplicated logic between
``storage_service`` (workouts/users/misc) and ``storage_training_plans``.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError

from config import get_settings
from db.models import User

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    """Timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def _local_tz() -> timezone | ZoneInfo:
    """Resolve the configured IANA timezone, falling back to UTC.

    Returns:
        The :class:`ZoneInfo` for ``settings.tz``, or UTC when the zone name
        is unknown/invalid on this system.
    """
    tz_name = get_settings().tz
    if not tz_name:
        return timezone.utc
    try:
        return ZoneInfo(tz_name)
    except Exception:
        logger.warning("Invalid TZ %r; falling back to UTC", tz_name)
        return timezone.utc


def local_now() -> datetime:
    """Current timestamp in the configured local timezone (settings.tz)."""
    return datetime.now(_local_tz())


def local_today() -> date:
    """Current calendar date in the configured local timezone (settings.tz)."""
    return local_now().date()


def iso_to_local_date(value: str) -> Optional[date]:
    """Convert an ISO-8601 timestamp/date string to a local calendar date.

    Timezone-aware timestamps (e.g. ``2026-02-28T18:00:00+00:00`` written by a
    UTC-based writer while ``settings.tz`` is ahead) are converted to the
    configured local timezone before taking the date, so the day boundary
    matches ``local_today()``. Naive and date-only strings are used as-is.

    Args:
        value: ISO-8601 datetime or date string.

    Returns:
        The local calendar date, or ``None`` when the value cannot be parsed.
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(_local_tz()).date()
    return parsed.date()


def iso_utc(value: Optional[datetime]) -> Optional[str]:
    """ISO-serialize a datetime; naive values (SQLite) are treated as UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def ensure_user_exists(session, user_id: str) -> User:
    """Upsert a minimal ``users`` row before inserting child records.

    Firebase UIDs may reach workout/plan writes without having hit
    ``/profile`` first; auto-creating the parent row keeps the
    ``ON DELETE CASCADE`` foreign keys functional.

    The check-then-insert runs inside a SAVEPOINT so that two concurrent
    first-writers for the same UID cannot crash one of them: the loser of
    the insert race rolls back only its savepoint and re-reads the winner's
    row.

    Args:
        session: Active SQLAlchemy Session.
        user_id: Owner identifier.

    Returns:
        The existing or newly created (flushed) user row.
    """
    user = session.get(User, user_id)
    if user is not None:
        return user

    candidate = User(id=user_id)
    try:
        with session.begin_nested():
            session.add(candidate)
            session.flush()
    except IntegrityError:
        logger.debug("User %s already created concurrently; re-reading", user_id)
        user = session.get(User, user_id)
        if user is not None:
            return user
        # Concurrent insert neither committed nor visible yet — re-raise.
        raise
    return candidate
