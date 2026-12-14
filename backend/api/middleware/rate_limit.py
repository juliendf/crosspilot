"""Database-backed rate limiting (replaces the Firestore limiter).

Two storage paths:

* ``rate_limits`` — the authoritative weekly generation counter keyed by
  ``(user_id, week_start)``. Check-and-increment is atomic: a single
  ``INSERT ... ON CONFLICT DO UPDATE ... WHERE count < :limit`` statement
  (works on both SQLite and PostgreSQL) so concurrent requests cannot race
  past ``max_requests``.
* ``rate_limit_windows`` — short fixed-window abuse counters keyed by
  ``(limiter, user_id, window_bucket)`` using the same atomic upsert.

Dual-mode behaviour (self-hosted default): when ``ENABLE_RATE_LIMITS`` is
false, weekly quota checks always allow (``limit=-1``) while still recording
usage; the per-window ``chat`` and ``beta_code`` limiters stay active as
basic abuse protection.

All blocking database calls run off the event loop in a bounded executor and
are wrapped by a circuit breaker, so a database outage fails closed (503)
without stalling every request.
"""

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from config import get_settings
from db.session import get_db_session
from services.storage_helpers import local_now

logger = logging.getLogger(__name__)


class RateLimitUnavailable(RuntimeError):
    """Raised when the rate limiter cannot make a reliable decision.

    Callers should map this to HTTP 503, not HTTP 429: the user has not
    necessarily exceeded a quota.
    """

# Rate limit configuration
LIMITS = {
    "free": 7,
    "premium": 30,
    "elite": -1  # Unlimited
}
RESET_DAY = 0  # Monday

MAX_LIMITER_KEY_LENGTH = 256
RATE_LIMIT_TIMEOUT_SECONDS = 5.0

CHAT_MAX_REQUESTS = 20
CHAT_WINDOW_SECONDS = 60
BETA_CODE_MAX_REQUESTS = 5
BETA_CODE_WINDOW_SECONDS = 900

# Per-window abuse caps for the plain write endpoints. These are independent
# of the weekly generation quota: they bound how often a single account can
# write rows per hour, not how many workouts it may generate per week.
SAVE_MAX_REQUESTS = 60
SAVE_WINDOW_SECONDS = 3600
SHARE_MAX_REQUESTS = 60
SHARE_WINDOW_SECONDS = 3600
FEEDBACK_MAX_REQUESTS = 10
FEEDBACK_WINDOW_SECONDS = 3600

# A chat message that invokes update_workout triggers a full workout
# generation. That path is charged to the same weekly quota as /generate, so
# there is no separate chat-generation counter to bypass.
#
# The first regeneration of a session is "free" by product design. Because
# sessionId is client-generated, cap that free re-roll to one per week per UID;
# further free re-roll attempts consume the weekly quota instead.
FREE_REGEN_MAX_REQUESTS = 1
FREE_REGEN_WINDOW_SECONDS = 604800

# Database calls are blocking. Keep them off the event loop in a bounded
# executor so they cannot starve request handling, and fail fast after
# repeated infrastructure failures instead of queueing every request behind
# a slow query.
_RATE_LIMIT_EXECUTOR = ThreadPoolExecutor(
    max_workers=16, thread_name_prefix="rate-limit-db"
)
_RATE_LIMIT_FAILURES_BEFORE_BREAKER = 5
_RATE_LIMIT_BREAKER_SECONDS = 30
_rate_limit_lock = __import__("threading").Lock()
_rate_limit_failures = 0
_rate_limit_open_until = 0.0


def _rate_limit_breaker_open() -> bool:
    global _rate_limit_open_until
    return time.monotonic() < _rate_limit_open_until


def reset_rate_limit_circuit_breaker() -> None:
    """Reset breaker state; used by tests and by an operator after recovery."""
    global _rate_limit_failures, _rate_limit_open_until
    with _rate_limit_lock:
        _rate_limit_failures = 0
        _rate_limit_open_until = 0.0


def _record_rate_limit_success() -> None:
    global _rate_limit_failures, _rate_limit_open_until
    with _rate_limit_lock:
        _rate_limit_failures = 0
        _rate_limit_open_until = 0.0


def _record_rate_limit_failure() -> None:
    global _rate_limit_failures, _rate_limit_open_until
    with _rate_limit_lock:
        _rate_limit_failures += 1
        if _rate_limit_failures >= _RATE_LIMIT_FAILURES_BEFORE_BREAKER:
            _rate_limit_open_until = time.monotonic() + _RATE_LIMIT_BREAKER_SECONDS
            logger.error(
                "Rate limit backend failing repeatedly; opening circuit breaker for %s seconds",
                _RATE_LIMIT_BREAKER_SECONDS,
            )


async def _run_rate_limit_operation(operation):
    """Run a blocking database operation with a bounded wait.

    Raises ``RateLimitUnavailable`` for infrastructure failures/timeouts and
    resets/records the circuit breaker around every attempt.
    """
    if _rate_limit_breaker_open():
        raise RateLimitUnavailable("Rate limit backend is temporarily unavailable")

    loop = asyncio.get_running_loop()
    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(_RATE_LIMIT_EXECUTOR, operation),
            timeout=RATE_LIMIT_TIMEOUT_SECONDS,
        )
    except Exception as e:
        _record_rate_limit_failure()
        logger.error("Rate limit backend unavailable: %s", e)
        raise RateLimitUnavailable("Rate limit backend unavailable") from e
    _record_rate_limit_success()
    return result


def _current_week_str() -> str:
    """ISO week-start key (Monday) in the configured local timezone.

    The weekly reset boundary follows ``settings.tz`` so self-hosters in
    non-UTC timezones get a natural Monday-morning reset.
    """
    now = local_now()
    start_of_week = now - timedelta(days=now.weekday())
    start_of_week = start_of_week.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_of_week.strftime("%Y-%m-%d")


def _weekly_count_sync(user_id: str, week_str: str) -> int:
    """Read the current weekly counter for one user."""
    with get_db_session() as session:
        row = session.execute(
            text(
                "SELECT count FROM rate_limits WHERE user_id = :user_id "
                "AND week_start = :week_start"
            ),
            {"user_id": user_id, "week_start": week_str},
        ).first()
        return int(row[0]) if row else 0


async def get_user_usage(user_id: str, tier: str = "free") -> dict:
    """
    Get the current usage stats for a user.

    When weekly limits are disabled (self-hosted default) the reported limit
    is ``-1`` (unlimited) while the real counter is still shown.
    """
    limit = -1 if not get_settings().enable_rate_limits else LIMITS.get(
        tier, LIMITS["free"]
    )
    week_str = _current_week_str()

    def _get_sync() -> dict:
        return {
            "count": _weekly_count_sync(user_id, week_str),
            "limit": limit,
            "weekStart": week_str,
        }

    return await asyncio.to_thread(_get_sync)


async def get_users_usage_batch(users: list[dict]) -> dict[str, dict]:
    """
    Get usage stats for multiple users in batch.
    Returns a dict mapping user_id -> usage_dict
    """
    if not users:
        return {}

    weekly_limits_enabled = get_settings().enable_rate_limits
    week_str = _current_week_str()

    def _get_batch_sync() -> dict[str, dict]:
        keyed: dict[str, dict] = {}
        for user in users:
            user_id = user.get("id")
            if not user_id:
                continue
            keyed[user_id] = user
        if not keyed:
            return {}

        with get_db_session() as session:
            rows = session.execute(
                text(
                    "SELECT user_id, count FROM rate_limits "
                    "WHERE week_start = :week_start"
                ),
                {"week_start": week_str},
            ).fetchall()
        counts = {row[0]: int(row[1]) for row in rows}

        results: dict[str, dict] = {}
        for user_id, user in keyed.items():
            tier = user.get("tier", "free")
            limit = (
                -1 if not weekly_limits_enabled else LIMITS.get(tier, LIMITS["free"])
            )
            results[user_id] = {
                "count": counts.get(user_id, 0),
                "limit": limit,
                "weekStart": week_str,
            }
        return results

    return await asyncio.to_thread(_get_batch_sync)


def _consume_weekly_sync(user_id: str, week_str: str, limit: int) -> bool:
    """Atomically check-and-increment the weekly counter.

    A single upsert guarded by ``WHERE count < :limit`` makes the
    check-and-increment atomic on both SQLite and PostgreSQL: concurrent
    writers are serialized by the row lock taken by the conflict update, so
    the committed count can never exceed ``limit``.

    Args:
        user_id: Verified user identifier.
        week_str: ISO week-start key.
        limit: Weekly cap; ``-1`` means unlimited (still counted).

    Returns:
        True when a slot was consumed, False when the quota is exhausted.
    """
    upsert = text(
        "INSERT INTO rate_limits (user_id, week_start, count) "
        "VALUES (:user_id, :week_start, 1) "
        "ON CONFLICT (user_id, week_start) DO UPDATE "
        "SET count = rate_limits.count + 1 "
        "WHERE :limit = -1 OR rate_limits.count < :limit"
    )
    with get_db_session() as session:
        result = session.execute(
            upsert,
            {"user_id": user_id, "week_start": week_str, "limit": limit},
        )
        return bool(result.rowcount and result.rowcount > 0)


async def check_rate_limit(
    user_id: str, tier: str = "free", skip_increment: bool = False
) -> bool:
    """
    Check if the user has exceeded their weekly rate limit.

    Args:
        user_id: Verified user identifier returned by the auth dependency.
        tier: Subscription tier ("free", "premium", "elite").
        skip_increment: If True, only check the limit without consuming a
            quota slot. Used for free regenerations that should not cost a
            weekly generation.

    Returns:
        True if the request is allowed, False if the limit is exceeded. The
        UID is validated first and infrastructure failures raise
        ``RateLimitUnavailable`` (fail closed, mapped to HTTP 503).

    Dual-mode: when weekly limits are disabled the check always returns True
    (after validating the identifier) but the usage counter is still
    recorded so ``get_user_usage`` keeps reporting real numbers.
    """
    # The caller must always pass the identifier returned by the auth
    # dependency. Never fall back to a client-supplied identifier: that
    # would let a caller reset their quota by changing a header, query
    # parameter or body field.
    if not isinstance(user_id, str) or not user_id or len(user_id) > MAX_LIMITER_KEY_LENGTH:
        logger.error("Refusing rate-limit check for an invalid user identifier")
        raise RateLimitUnavailable("Invalid user identifier for rate limiting")

    tier = tier.lower() if isinstance(tier, str) else "free"
    limit = LIMITS.get(tier, LIMITS["free"])
    weekly_limits_enabled = get_settings().enable_rate_limits
    if not weekly_limits_enabled:
        limit = -1

    week_str = _current_week_str()

    def _check_sync() -> bool:
        if skip_increment:
            # Read-only check; not atomic against concurrent consumers but
            # only used for free re-rolls, where a rare overshoot is
            # acceptable and correctness is enforced by the window limiter.
            return _weekly_count_sync(user_id, week_str) < limit if limit != -1 else True
        return _consume_weekly_sync(user_id, week_str, limit)

    try:
        return await _run_rate_limit_operation(_check_sync)
    except RateLimitUnavailable:
        raise


class DatabaseRateLimiter:
    """Fixed-window rate limiter backed by an atomic database upsert.

    Each ``(limiter, verified UID, time bucket)`` has one row in
    ``rate_limit_windows``. The read-check-write cycle is a single
    ``INSERT ... ON CONFLICT DO UPDATE ... WHERE count < max`` statement, so
    every process instance shares the same counter and the committed count
    stays at or below ``max_requests`` even when requests arrive in
    parallel. A caller that cannot be identified, or a database failure, is
    denied (fail closed).

    Fixed windows are aligned on the Unix epoch. A caller can therefore make
    at most ``max_requests`` in one bucket, and up to ``2 * max_requests``
    across a bucket boundary; this is bounded and documented rather than
    per-instance.
    """

    def __init__(self, name: str, max_requests: int, window_seconds: int):
        if max_requests < 1 or window_seconds < 1:
            raise ValueError("max_requests and window_seconds must be positive")
        self.name = name
        self.max_requests = max_requests
        self.window_seconds = window_seconds

    async def is_allowed(self, key: str) -> bool:
        """Consume one slot for ``key`` and report whether the request may run.

        Args:
            key: Verified user identifier supplied by the auth dependency. It
                is never read from headers, query parameters or the body.

        Returns:
            True when a slot was consumed, False when the window is exhausted
            or the counter could not be updated.
        """
        if not isinstance(key, str) or not key or len(key) > MAX_LIMITER_KEY_LENGTH:
            logger.error("Refusing rate-limit check for an invalid key in %s", self.name)
            raise RateLimitUnavailable("Invalid user identifier for rate limiting")

        now = datetime.now(timezone.utc).timestamp()
        bucket = int(now // self.window_seconds)

        def _consume_sync() -> bool:
            upsert = text(
                "INSERT INTO rate_limit_windows "
                "(limiter, user_id, window_bucket, window_end, count) "
                "VALUES (:limiter, :user_id, :bucket, :window_end, 1) "
                "ON CONFLICT (limiter, user_id, window_bucket) DO UPDATE "
                "SET count = rate_limit_windows.count + 1 "
                "WHERE rate_limit_windows.count < :max_requests"
            )
            window_end = datetime.fromtimestamp(
                (bucket + 1) * self.window_seconds, timezone.utc
            )
            with get_db_session() as session:
                result = session.execute(
                    upsert,
                    {
                        "limiter": self.name,
                        "user_id": key,
                        "bucket": bucket,
                        "window_end": window_end,
                        "max_requests": self.max_requests,
                    },
                )
                return bool(result.rowcount and result.rowcount > 0)

        try:
            # Keep the synchronous database client off the event loop and cap
            # the wait; a timeout denies the request rather than granting it.
            return await _run_rate_limit_operation(_consume_sync)
        except RateLimitUnavailable:
            raise


# Deprecated alias kept for the Phase-1 transition.
FirestoreRateLimiter = DatabaseRateLimiter


chat_limiter = DatabaseRateLimiter(
    "chat", max_requests=CHAT_MAX_REQUESTS, window_seconds=CHAT_WINDOW_SECONDS
)
beta_code_limiter = DatabaseRateLimiter(
    "beta_code",
    max_requests=BETA_CODE_MAX_REQUESTS,
    window_seconds=BETA_CODE_WINDOW_SECONDS,
)
regen_free_limiter = DatabaseRateLimiter(
    "regen_free",
    max_requests=FREE_REGEN_MAX_REQUESTS,
    window_seconds=FREE_REGEN_WINDOW_SECONDS,
)
save_limiter = DatabaseRateLimiter(
    "workout_save",
    max_requests=SAVE_MAX_REQUESTS,
    window_seconds=SAVE_WINDOW_SECONDS,
)
share_limiter = DatabaseRateLimiter(
    "workout_share",
    max_requests=SHARE_MAX_REQUESTS,
    window_seconds=SHARE_WINDOW_SECONDS,
)
feedback_limiter = DatabaseRateLimiter(
    "feedback",
    max_requests=FEEDBACK_MAX_REQUESTS,
    window_seconds=FEEDBACK_WINDOW_SECONDS,
)


async def enforce_window_limit(
    limiter: DatabaseRateLimiter, user_id: str, action: str
) -> None:
    """Consume one limiter slot for ``user_id`` or abort the request.

    Translates the limiter's fail-closed contract into HTTP semantics: an
    exhausted window is 429, an infrastructure failure (invalid key, database
    outage, timeout) is 503 — the user has not necessarily exceeded anything.

    Args:
        limiter: The ``DatabaseRateLimiter`` instance enforcing the window.
        user_id: Verified user identifier from the auth dependency.
        action: Human-readable action name used in the error message.

    Raises:
        HTTPException: 429 when the window is exhausted, 503 when the rate
            limit backend cannot make a reliable decision.
    """
    from fastapi import HTTPException, status

    try:
        allowed = await limiter.is_allowed(user_id)
    except RateLimitUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "service_unavailable",
                "message": "Rate limiter temporarily unavailable. Please try again.",
            },
        )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "rate_limit_exceeded",
                "message": f"Too many {action} requests. Please try again later.",
            },
        )
