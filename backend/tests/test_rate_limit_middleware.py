"""
Tests for the rate_limit middleware (api/middleware/rate_limit.py).

These tests exercise the actual middleware functions (get_user_usage,
get_users_usage_batch, check_rate_limit, DatabaseRateLimiter) against the
an isolated SQLite database (schema created by the conftest autouse
fixture).

Coverage targets:
    - get_user_usage: existing row, missing row, tier resolution, dual-mode
    - get_users_usage_batch: empty input, batch results, missing users
    - check_rate_limit: new user, under limit, at limit, unlimited tier,
      skip_increment, invalid identifier, DB failure
    - dual-mode: ENABLE_RATE_LIMITS=false reports limit=-1 and always allows
"""

import pytest
from unittest.mock import MagicMock, patch

from config import Settings
from api.middleware.rate_limit import (
    get_user_usage,
    get_users_usage_batch,
    check_rate_limit,
    DatabaseRateLimiter,
    RateLimitUnavailable,
    LIMITS,
    RESET_DAY,
)
from db.session import get_db_session
from db.models import RateLimit


def _seed_weekly_count(user_id: str, week: str, count: int) -> None:
    with get_db_session() as session:
        session.add(RateLimit(user_id=user_id, week_start=week, count=count))


def _enable_weekly_limits():
    """Force the SaaS profile (weekly limits on) for a single test."""
    settings = Settings(enable_rate_limits=True)
    return patch("api.middleware.rate_limit.get_settings", return_value=settings)


# ---------------------------------------------------------------------------
# get_user_usage
# ---------------------------------------------------------------------------

class TestGetUserUsage:
    """Tests for get_user_usage()."""

    @pytest.mark.asyncio
    async def test_existing_row(self):
        """Return count from the stored weekly counter."""
        _seed_weekly_count("user-1", _week(), 3)

        with _enable_weekly_limits():
            result = await get_user_usage("user-1", "free")

        assert result["count"] == 3
        assert result["limit"] == LIMITS["free"]
        assert result["weekStart"] == _week()

    @pytest.mark.asyncio
    async def test_missing_row(self):
        """Return count=0 when no counter row exists."""
        with _enable_weekly_limits():
            result = await get_user_usage("user-new", "free")

        assert result["count"] == 0
        assert result["limit"] == LIMITS["free"]

    @pytest.mark.asyncio
    async def test_premium_tier_limit(self):
        """Premium tier gets higher limit."""
        _seed_weekly_count("user-p", _week(), 10)

        with _enable_weekly_limits():
            result = await get_user_usage("user-p", "premium")

        assert result["limit"] == LIMITS["premium"]

    @pytest.mark.asyncio
    async def test_elite_tier_unlimited(self):
        """Elite tier shows -1 limit."""
        _seed_weekly_count("user-e", _week(), 99)

        with _enable_weekly_limits():
            result = await get_user_usage("user-e", "elite")

        assert result["limit"] == -1
        assert result["count"] == 99

    @pytest.mark.asyncio
    async def test_unknown_tier_defaults_to_free(self):
        """Unknown tier falls back to free limit."""
        with _enable_weekly_limits():
            result = await get_user_usage("user-x", "unknown_tier")

        assert result["limit"] == LIMITS["free"]

    @pytest.mark.asyncio
    async def test_weekly_limits_disabled_reports_unlimited(self):
        """Dual-mode: ENABLE_RATE_LIMITS=false reports limit=-1."""
        _seed_weekly_count("user-d", _week(), 4)

        # Default settings have enable_rate_limits=False (self-hosted).
        result = await get_user_usage("user-d", "free")

        assert result["count"] == 4
        assert result["limit"] == -1


def _week() -> str:
    from api.middleware.rate_limit import _current_week_str
    return _current_week_str()


# ---------------------------------------------------------------------------
# get_users_usage_batch
# ---------------------------------------------------------------------------

class TestGetUsersUsageBatch:
    """Tests for get_users_usage_batch()."""

    @pytest.mark.asyncio
    async def test_empty_input(self):
        """Return empty dict when no users provided."""
        result = await get_users_usage_batch([])
        assert result == {}

    @pytest.mark.asyncio
    async def test_users_without_ids(self):
        """Skip users that have no 'id' field."""
        result = await get_users_usage_batch([{"name": "no-id"}])
        assert result == {}

    @pytest.mark.asyncio
    async def test_batch_with_existing_rows(self):
        """Return usage for users with stored counters."""
        _seed_weekly_count("user-1", _week(), 5)

        with _enable_weekly_limits():
            result = await get_users_usage_batch([
                {"id": "user-1", "tier": "free"},
                {"id": "user-2", "tier": "premium"},
            ])

        assert "user-1" in result
        assert result["user-1"]["count"] == 5
        assert result["user-1"]["limit"] == LIMITS["free"]
        assert "user-2" in result
        assert result["user-2"]["count"] == 0
        assert result["user-2"]["limit"] == LIMITS["premium"]

    @pytest.mark.asyncio
    async def test_batch_disabled_limits_reports_unlimited(self):
        """Dual-mode: every user reports limit=-1 when limits are off."""
        _seed_weekly_count("user-1", _week(), 5)

        result = await get_users_usage_batch([
            {"id": "user-1", "tier": "free"},
            {"id": "user-2", "tier": "premium"},
        ])

        assert result["user-1"]["limit"] == -1
        assert result["user-2"]["limit"] == -1


# ---------------------------------------------------------------------------
# check_rate_limit
# ---------------------------------------------------------------------------

class TestCheckRateLimit:
    """Tests for check_rate_limit()."""

    @pytest.mark.asyncio
    async def test_new_user_allowed(self):
        """First request for a user creates a row and returns True."""
        with _enable_weekly_limits():
            result = await check_rate_limit("new-user", "free")

        assert result is True
        _seed_check_count("new-user", 1)

    @pytest.mark.asyncio
    async def test_under_limit_allowed_and_incremented(self):
        """User under the limit is allowed and count incremented."""
        _seed_weekly_count("user-ok", _week(), 3)

        with _enable_weekly_limits():
            result = await check_rate_limit("user-ok", "free")

        assert result is True
        _seed_check_count("user-ok", 4)

    @pytest.mark.asyncio
    async def test_at_limit_blocked(self):
        """User at the limit is blocked (returns False) and not incremented."""
        _seed_weekly_count("user-max", _week(), LIMITS["free"])

        with _enable_weekly_limits():
            result = await check_rate_limit("user-max", "free")

        assert result is False
        _seed_check_count("user-max", LIMITS["free"])

    @pytest.mark.asyncio
    async def test_elite_unlimited(self):
        """Elite tier is never blocked even with high count."""
        _seed_weekly_count("elite-user", _week(), 9999)

        with _enable_weekly_limits():
            result = await check_rate_limit("elite-user", "elite")

        assert result is True
        _seed_check_count("elite-user", 10000)

    @pytest.mark.asyncio
    async def test_skip_increment_does_not_consume(self):
        """skip_increment checks the limit without consuming a slot."""
        _seed_weekly_count("user-skip", _week(), 0)

        with _enable_weekly_limits():
            result = await check_rate_limit("user-skip", "free", skip_increment=True)

        assert result is True
        _seed_check_count("user-skip", 0)

    @pytest.mark.asyncio
    async def test_skip_increment_at_limit_blocked(self):
        """skip_increment still blocks when the quota is exhausted."""
        _seed_weekly_count("user-skip-max", _week(), LIMITS["free"])

        with _enable_weekly_limits():
            result = await check_rate_limit(
                "user-skip-max", "free", skip_increment=True
            )

        assert result is False

    @pytest.mark.asyncio
    async def test_db_error_fails_closed(self):
        """Database errors surface as RateLimitUnavailable and log at ERROR."""
        with _enable_weekly_limits(), \
             patch("api.middleware.rate_limit.get_db_session", side_effect=RuntimeError("DB down")), \
             patch("api.middleware.rate_limit.logger") as mock_logger:
            with pytest.raises(RateLimitUnavailable):
                await check_rate_limit("user-err", "free")

        mock_logger.error.assert_called_once()

    @pytest.mark.asyncio
    async def test_invalid_user_id_is_denied(self):
        """A missing or client-controlled UID never consumes a slot."""
        with patch("api.middleware.rate_limit.get_db_session") as mock_session:
            with pytest.raises(RateLimitUnavailable):
                await check_rate_limit("", "free")

        mock_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_weekly_limits_disabled_always_allows_but_counts(self):
        """Dual-mode: limits off → always True, counter still recorded."""
        result = await check_rate_limit("dual-user", "free")

        assert result is True
        _seed_check_count("dual-user", 1)

        result = await check_rate_limit("dual-user", "free")
        assert result is True
        _seed_check_count("dual-user", 2)

    @pytest.mark.asyncio
    async def test_parallel_requests_cannot_exceed_weekly_limit(self):
        """12 concurrent callers share one weekly counter; only 7 succeed.

        The check-and-increment is one atomic guarded upsert, so the
        database serializes the competing writers and the committed count
        can never exceed the tier limit.
        """
        import asyncio

        with _enable_weekly_limits():
            results = await asyncio.gather(
                *(check_rate_limit("race-user", "free") for _ in range(12))
            )

        assert sum(results) == LIMITS["free"], results
        _seed_check_count("race-user", LIMITS["free"])


def _seed_check_count(user_id: str, expected: int) -> None:
    """Assert the stored weekly counter equals ``expected``."""
    with get_db_session() as session:
        row = (
            session.query(RateLimit)
            .filter(RateLimit.user_id == user_id, RateLimit.week_start == _week())
            .one()
        )
        assert row.count == expected


# ---------------------------------------------------------------------------
# DatabaseRateLimiter (fixed-window abuse protection)
# ---------------------------------------------------------------------------

class TestDatabaseRateLimiter:
    """Tests for the fixed-window limiter used by chat/beta-code routes."""

    @pytest.mark.asyncio
    async def test_allows_up_to_max_requests(self):
        limiter = DatabaseRateLimiter("chat", 3, 60)
        results = [await limiter.is_allowed("user-w") for _ in range(4)]
        assert results == [True, True, True, False]

    @pytest.mark.asyncio
    async def test_keys_are_isolated_per_user(self):
        limiter = DatabaseRateLimiter("chat", 1, 60)
        assert await limiter.is_allowed("user-a") is True
        assert await limiter.is_allowed("user-b") is True
        assert await limiter.is_allowed("user-a") is False

    @pytest.mark.asyncio
    async def test_invalid_key_denied_without_db(self):
        limiter = DatabaseRateLimiter("chat", 3, 60)
        with patch("api.middleware.rate_limit.get_db_session") as mock_session:
            with pytest.raises(RateLimitUnavailable):
                await limiter.is_allowed("")
        mock_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_db_failure_denies(self):
        limiter = DatabaseRateLimiter("chat", 3, 60)
        with patch(
            "api.middleware.rate_limit.get_db_session",
            side_effect=RuntimeError("DB down"),
        ):
            with pytest.raises(RateLimitUnavailable):
                await limiter.is_allowed("user-x")

    def test_invalid_configuration_raises(self):
        with pytest.raises(ValueError):
            DatabaseRateLimiter("chat", 0, 60)
        with pytest.raises(ValueError):
            DatabaseRateLimiter("chat", 3, 0)


# ---------------------------------------------------------------------------
# Config constants
# ---------------------------------------------------------------------------

class TestRateLimitConstants:
    """Verify rate limit configuration values."""

    def test_free_limit(self):
        assert LIMITS["free"] == 7

    def test_premium_limit(self):
        assert LIMITS["premium"] == 30

    def test_elite_unlimited(self):
        assert LIMITS["elite"] == -1

    def test_reset_day_is_monday(self):
        assert RESET_DAY == 0
