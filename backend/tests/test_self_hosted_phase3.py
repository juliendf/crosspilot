"""Phase 3 (self-hosting migration) backend tests.

Covers the dual-mode SaaS / self-hosted behaviour from
``planning/self_hosting_migration_spec.md`` Section 6.1:

* Self-hosted vs SaaS defaults on auto-profile creation (users, training
  plans) and on the reported weekly usage limit.
* ``POST /api/users/validate-beta-code`` reading ``settings.effective_invite_code``.
* Weekly quota exhaustion (429) never triggering when rate limits are off.
* ``preferred_units`` on the profile models and in the AI prompt context.
* ``local_today()`` / ``local_now()`` timezone helpers (valid/invalid TZ).
* ``CUSTOM_KNOWLEDGE_PATH`` loading, mtime reload and the 20,000-char cap.

Patch targets follow the project convention in ``docs/testing.md``: patch
where the name is looked up, not where it is defined.
"""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from config import Settings, reset_settings_cache
from models.user import (
    AdminUserProfileUpdate,
    UserProfile,
    UserProfileUpdate,
    UserTier,
)
from services import gemini_service, training_plan_service
from services.storage_helpers import (
    iso_to_local_date,
    local_now,
    local_today,
)
from services.storage_service import compute_active_days_last_30, record_user_login

TEST_USER_ID = "test-user-123"


# ---------------------------------------------------------------------------
# Settings-mode fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def self_hosted(monkeypatch):
    """Force the explicit self-hosted profile (rate limits off, open access)."""
    monkeypatch.setenv("ENABLE_RATE_LIMITS", "false")
    monkeypatch.delenv("DEFAULT_USER_TIER", raising=False)
    monkeypatch.delenv("REQUIRE_INVITE_CODE", raising=False)
    reset_settings_cache()
    yield
    monkeypatch.delenv("ENABLE_RATE_LIMITS", raising=False)
    reset_settings_cache()


@pytest.fixture
def saas_full(monkeypatch):
    """Force the SaaS profile: weekly limits on, invite code required."""
    monkeypatch.setenv("ENABLE_RATE_LIMITS", "true")
    monkeypatch.setenv("REQUIRE_INVITE_CODE", "true")
    reset_settings_cache()
    yield
    monkeypatch.delenv("ENABLE_RATE_LIMITS", raising=False)
    monkeypatch.delenv("REQUIRE_INVITE_CODE", raising=False)
    reset_settings_cache()


@pytest.fixture
def invite_code_env(monkeypatch):
    """Configure an INVITE_CODE and rebuild the settings cache."""
    monkeypatch.setenv("INVITE_CODE", "SECRETINVITE")
    reset_settings_cache()
    yield "SECRETINVITE"
    monkeypatch.delenv("INVITE_CODE", raising=False)
    reset_settings_cache()


# ---------------------------------------------------------------------------
# models.user — preferred_units
# ---------------------------------------------------------------------------

class TestPreferredUnitsModel:
    def test_user_profile_defaults_to_metric(self):
        profile = UserProfile(name="Athlete")
        assert profile.preferred_units == "metric"

    def test_user_profile_accepts_imperial(self):
        profile = UserProfile(name="Athlete", preferred_units="imperial")
        assert profile.preferred_units == "imperial"

    def test_user_profile_rejects_unknown_unit(self):
        with pytest.raises(Exception):
            UserProfile(name="Athlete", preferred_units="stones")

    def test_update_model_accepts_optional_units(self):
        update = UserProfileUpdate(preferred_units="imperial")
        assert update.preferred_units == "imperial"
        assert UserProfileUpdate().preferred_units is None

    def test_admin_update_model_accepts_optional_units(self):
        update = AdminUserProfileUpdate(preferred_units="metric")
        assert update.preferred_units == "metric"
        assert AdminUserProfileUpdate().preferred_units is None


# ---------------------------------------------------------------------------
# users.py — auto-profile defaults and usage limit
# ---------------------------------------------------------------------------

class TestUsersDualModeDefaults:
    async def test_auto_profile_self_hosted_defaults(
        self, client, mock_storage, mock_rate_limit_usage, self_hosted
    ):
        """No profile + self-hosted: tier from settings, beta gate open."""
        mock_storage.get_user_profile.side_effect = [{}, {}]

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200

        created = mock_storage.update_user_profile.call_args.args[1]
        assert created["tier"] == "elite"
        assert created["beta_approved"] is True
        assert created["role"] == "user"

        data = resp.json()
        assert data["tier"] == "elite"
        assert data["beta_approved"] is True
        assert data["usage"]["limit"] == -1

    async def test_auto_profile_saas_defaults(
        self, client, mock_storage, mock_rate_limit_usage, saas_full
    ):
        """No profile + SaaS profile: free tier, beta gate closed, limit 7."""
        mock_storage.get_user_profile.side_effect = [{}, {}]

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200

        created = mock_storage.update_user_profile.call_args.args[1]
        assert created["tier"] == "free"
        assert created["beta_approved"] is False

        data = resp.json()
        assert data["tier"] == "free"
        assert data["usage"]["limit"] == 7

    async def test_usage_limit_reports_unlimited_when_limits_off(
        self, client, mock_storage, mock_rate_limit_usage, self_hosted
    ):
        """usage.limit must be -1 in self-hosted mode, not the free cap."""
        mock_storage.get_user_profile.return_value = {
            "id": TEST_USER_ID,
            "name": "Test",
            "tier": "free",
            "role": "user",
            "beta_approved": True,
        }

        resp = await client.get("/api/users/profile")
        assert resp.status_code == 200
        assert resp.json()["usage"]["limit"] == -1
        assert resp.json()["usage"]["count"] == 2  # real counter preserved


# ---------------------------------------------------------------------------
# users.py — validate-beta-code via settings.effective_invite_code
# ---------------------------------------------------------------------------

class TestValidateBetaCodeSettings:
    async def test_correct_invite_code_approves(
        self, client, mock_storage, mock_beta_code_limiter, invite_code_env
    ):
        """A code matching INVITE_CODE approves the caller."""
        mock_storage.get_user_profile.return_value = {
            "id": TEST_USER_ID,
            "name": "Test",
            "beta_approved": False,
        }

        resp = await client.post(
            "/api/users/validate-beta-code", json={"code": "SECRETINVITE"}
        )
        assert resp.status_code == 200
        assert "approved" in resp.json()["message"].lower()
        mock_storage.update_user_profile.assert_called_once_with(
            TEST_USER_ID, {"beta_approved": True}
        )

    async def test_wrong_invite_code_rejected(
        self, client, mock_storage, mock_beta_code_limiter, invite_code_env
    ):
        resp = await client.post(
            "/api/users/validate-beta-code", json={"code": "wrong-code"}
        )
        assert resp.status_code == 403
        mock_storage.update_user_profile.assert_not_called()

    async def test_legacy_beta_code_still_used(
        self, client, mock_storage, mock_beta_code_limiter, monkeypatch
    ):
        """INVITE_CODE unset: the legacy BETA_CODE fallback still applies."""
        monkeypatch.setenv("BETA_CODE", "LEGACYBETA")
        reset_settings_cache()
        try:
            resp = await client.post(
                "/api/users/validate-beta-code", json={"code": "LEGACYBETA"}
            )
            assert resp.status_code == 200
        finally:
            reset_settings_cache()


# ---------------------------------------------------------------------------
# training_plans.py — active-plan cap and auto-profile defaults
# ---------------------------------------------------------------------------

class TestTrainingPlansDualMode:
    async def test_active_plan_limit_skipped_when_limits_off(self, self_hosted):
        from api.routes import training_plans

        with patch.object(
            training_plans.storage_service,
            "count_active_training_plans",
            side_effect=RuntimeError("db down"),
        ):
            await training_plans._enforce_active_plan_limit(TEST_USER_ID, "free")

    async def test_active_plan_limit_enforced_in_saas(self, saas_full):
        from api.routes import training_plans
        from fastapi import HTTPException

        with patch.object(
            training_plans.storage_service,
            "count_active_training_plans",
            return_value=1,
        ):
            with pytest.raises(HTTPException) as exc_info:
                await training_plans._enforce_active_plan_limit(TEST_USER_ID, "free")
        assert exc_info.value.status_code == 409

    async def test_auto_profile_self_hosted_defaults(self, self_hosted):
        from api.routes import training_plans

        with patch.object(
            training_plans.storage_service, "get_user_profile", return_value={}
        ) as mock_get, patch.object(
            training_plans.storage_service, "update_user_profile"
        ) as mock_update:
            profile = await training_plans._fetch_user_profile(TEST_USER_ID)

        mock_get.assert_called_once()
        created = mock_update.call_args.args[1]
        assert created["tier"] == "elite"
        assert created["beta_approved"] is True
        assert profile == created

    async def test_auto_profile_saas_defaults(self, saas_full):
        from api.routes import training_plans

        with patch.object(
            training_plans.storage_service, "get_user_profile", return_value={}
        ), patch.object(
            training_plans.storage_service, "update_user_profile"
        ) as mock_update:
            await training_plans._fetch_user_profile(TEST_USER_ID)

        created = mock_update.call_args.args[1]
        assert created["tier"] == "free"
        assert created["beta_approved"] is False


# ---------------------------------------------------------------------------
# Weekly quota never blocks when rate limits are off
# ---------------------------------------------------------------------------

class TestWeeklyQuotaDualMode:
    async def test_check_rate_limit_always_allows_when_limits_off(self, self_hosted):
        """Even a massively over-quota counter is allowed (and still counted)."""
        from api.middleware.rate_limit import check_rate_limit, get_user_usage
        from db.models import RateLimit
        from db.session import get_db_session
        from api.middleware import rate_limit as rl

        week_str = rl._current_week_str()
        with get_db_session() as session:
            session.add(RateLimit(user_id=TEST_USER_ID, week_start=week_str, count=999))

        assert await check_rate_limit(TEST_USER_ID, "free") is True

        usage = await get_user_usage(TEST_USER_ID, "free")
        assert usage["limit"] == -1
        assert usage["count"] == 1000  # still recorded, never blocking

    async def test_check_rate_limit_blocks_when_quota_exhausted_in_saas(
        self, saas_rate_limits
    ):
        from api.middleware.rate_limit import check_rate_limit
        from db.models import RateLimit
        from db.session import get_db_session
        from api.middleware import rate_limit as rl

        week_str = rl._current_week_str()
        with get_db_session() as session:
            session.add(RateLimit(user_id=TEST_USER_ID, week_start=week_str, count=7))

        assert await check_rate_limit(TEST_USER_ID, "free") is False

    async def test_regenerate_skips_limiters_when_limits_off(
        self, regen_client, mock_gemini, mock_analytics_service, self_hosted
    ):
        """Self-hosted: neither the free-re-roll limiter nor the weekly quota
        is consulted; a 'denied' mock cannot produce a 429."""
        with patch(
            "api.routes.workouts.regen_free_limiter.is_allowed",
            new_callable=AsyncMock,
            return_value=False,
        ), patch(
            "api.routes.workouts.check_rate_limit",
            new_callable=AsyncMock,
            return_value=False,
        ):
            resp = await regen_client.post(
                "/api/workouts/regenerate", json={"sessionId": "session-self-hosted"}
            )

        assert resp.status_code == 200
        assert resp.json()["title"]

    async def test_second_regen_self_hosted_skips_quota(
        self, regen_client, mock_storage, mock_gemini, mock_analytics_service,
        self_hosted,
    ):
        """A quota-costing 2nd regen goes through unchanged when limits are off."""
        mock_storage.list_regeneration_events_by_session.return_value = [{
            "userId": TEST_USER_ID,
            "sessionId": "session-second",
            "isRegeneration": True,
            "attemptNumber": 1,
        }]

        resp = await regen_client.post(
            "/api/workouts/regenerate", json={"sessionId": "session-second"}
        )
        assert resp.status_code == 200

    async def test_chat_generation_allowed_without_weekly_quota(self, self_hosted):
        with patch(
            "services.gemini_service.check_rate_limit", new_callable=AsyncMock
        ) as mock_check:
            assert await gemini_service._chat_generation_allowed(
                TEST_USER_ID, "free", internal_call=False
            ) is True
        mock_check.assert_not_awaited()

    async def test_chat_generation_still_charged_in_saas(self, saas_rate_limits):
        with patch(
            "services.gemini_service.check_rate_limit",
            new_callable=AsyncMock,
            return_value=False,
        ) as mock_check:
            assert await gemini_service._chat_generation_allowed(
                TEST_USER_ID, "free", internal_call=False
            ) is False
        mock_check.assert_awaited_once_with(TEST_USER_ID, "free")


# ---------------------------------------------------------------------------
# Timezone helpers (TZ)
# ---------------------------------------------------------------------------

class TestLocalTimeHelpers:
    def test_local_today_returns_date(self, monkeypatch):
        monkeypatch.setenv("TZ", "Europe/Zurich")
        reset_settings_cache()
        try:
            result = local_today()
            assert isinstance(result, date)
        finally:
            reset_settings_cache()

    def test_local_now_is_timezone_aware(self, monkeypatch):
        monkeypatch.setenv("TZ", "America/New_York")
        reset_settings_cache()
        try:
            now = local_now()
            assert now.tzinfo is not None
        finally:
            reset_settings_cache()

    def test_invalid_tz_falls_back_to_utc(self, monkeypatch):
        monkeypatch.setenv("TZ", "Mars/Olympus_Mons")
        reset_settings_cache()
        try:
            now = local_now()
            assert now.utcoffset() == timedelta(0)
            assert isinstance(local_today(), date)
        finally:
            reset_settings_cache()

    def test_record_user_login_uses_local_today(self):
        fixed = date(2026, 3, 1)
        with patch("services.storage_service.local_today", return_value=fixed):
            record_user_login(TEST_USER_ID)

        from services.storage_service import get_user_profile

        metrics = get_user_profile(TEST_USER_ID)["engagement_metrics"]
        assert fixed.isoformat() in metrics["activeDays"]

    def test_compute_active_days_last_30_uses_local_today(self):
        fixed = date(2026, 3, 1)
        active_days = {
            "2026-02-15": "2026-02-15T10:00:00+00:00",  # 14 days back: active
            "2026-01-15": "2026-01-15T10:00:00+00:00",  # 45 days back: pruned
            "not-a-date": "x",                          # unparseable: ignored
        }
        with patch("services.storage_service.local_today", return_value=fixed):
            assert compute_active_days_last_30(active_days) == 1

    def test_current_week_str_uses_local_now(self):
        from api.middleware.rate_limit import _current_week_str

        # A Thursday: week start is the Monday 3 days earlier.
        fixed = datetime(2026, 3, 5, 23, 30, tzinfo=dt_timezone.utc)
        with patch("api.middleware.rate_limit.local_now", return_value=fixed):
            assert _current_week_str() == "2026-03-02"

    async def test_wods_today_uses_local_today(self):
        from api.routes import wods

        fixed = date(2026, 6, 15)
        with patch.object(wods, "local_today", return_value=fixed), \
             patch.object(wods, "get_wod_by_date", return_value=None) as mock_get:
            await wods.get_my_wod(user_id=TEST_USER_ID)
        mock_get.assert_called_once_with(fixed.isoformat())

    def test_already_logged_in_today_uses_local_today(self):
        from api.routes import users as users_route

        profile = {"engagement_metrics": {"lastLoginAt": "2026-03-01T08:00:00+00:00"}}
        with patch.object(users_route, "local_today", return_value=date(2026, 3, 1)):
            assert users_route._already_logged_in_today(profile) is True
        with patch.object(users_route, "local_today", return_value=date(2026, 3, 2)):
            assert users_route._already_logged_in_today(profile) is False

    def test_already_logged_in_today_rejects_unparseable_timestamp(self):
        from api.routes import users as users_route

        profile = {"engagement_metrics": {"lastLoginAt": "not-a-timestamp"}}
        assert users_route._already_logged_in_today(profile) is False

    def test_iso_to_local_date_conversions(self):
        # Timezone-aware: converted to settings.tz before taking the date.
        with patch("services.storage_helpers._local_tz", return_value=ZoneInfo("Pacific/Kiritimati")):
            assert iso_to_local_date("2026-02-28T18:00:00+00:00") == date(2026, 3, 1)
        # Naive and date-only strings: used as-is.
        assert iso_to_local_date("2026-03-01T08:00:00") == date(2026, 3, 1)
        assert iso_to_local_date("2026-03-01") == date(2026, 3, 1)
        # Trailing-Z timestamps and invalid input.
        assert iso_to_local_date("2026-03-01T08:00:00Z") == date(2026, 3, 1)
        assert iso_to_local_date("not-a-date") is None
        assert iso_to_local_date(None) is None
        assert iso_to_local_date(12345) is None


# ---------------------------------------------------------------------------
# Login-day boundary across timezones (UTC behind the local day)
# ---------------------------------------------------------------------------

@pytest.fixture
def kiri_tz(monkeypatch):
    """TZ=Pacific/Kiritimati (UTC+14): the local day runs ahead of UTC."""
    monkeypatch.setenv("TZ", "Pacific/Kiritimati")
    reset_settings_cache()
    yield ZoneInfo("Pacific/Kiritimati")
    reset_settings_cache()


class TestLoginDayBoundaryTZ:
    def test_record_login_once_per_local_day_when_utc_is_behind(self, kiri_tz):
        """loginCount must not increment twice within one local day.

        08:00 local (UTC+14) is 2026-02-28T18:00Z — a UTC-based timestamp
        would carry the *previous* day's date prefix and defeat the
        already-logged-in-today check.
        """
        from services.storage_service import get_user_profile

        kiri = kiri_tz
        fixed_now = datetime(2026, 3, 1, 8, 0, 0, tzinfo=kiri)
        fixed_today = fixed_now.date()
        assert fixed_now.astimezone(dt_timezone.utc).date() == date(2026, 2, 28)

        with patch("services.storage_service.local_now", return_value=fixed_now), \
             patch("services.storage_service.local_today", return_value=fixed_today):
            record_user_login(TEST_USER_ID)
            record_user_login(TEST_USER_ID)

        metrics = get_user_profile(TEST_USER_ID)["engagement_metrics"]
        assert metrics["loginCount"] == 1
        assert metrics["lastLoginAt"] == "2026-03-01T08:00:00+14:00"
        assert fixed_today.isoformat() in metrics["activeDays"]

    def test_already_logged_in_today_converts_utc_timestamp_to_local_day(
        self, kiri_tz
    ):
        """A UTC-written timestamp is recognised as today in the local day."""
        from api.routes import users as users_route

        utc_written = "2026-02-28T18:00:00+00:00"  # 2026-03-01 08:00 +14:00

        with patch.object(users_route, "local_today", return_value=date(2026, 3, 1)):
            assert users_route._already_logged_in_today(
                {"engagement_metrics": {"lastLoginAt": utc_written}}
            ) is True
        with patch.object(users_route, "local_today", return_value=date(2026, 2, 28)):
            assert users_route._already_logged_in_today(
                {"engagement_metrics": {"lastLoginAt": utc_written}}
            ) is False


# ---------------------------------------------------------------------------
# preferred_units in the AI prompt context
# ---------------------------------------------------------------------------

class TestPreferredUnitsPrompts:
    def _prepare(self, profile):
        return gemini_service._prepare_workout_generation(
            user_input="Session",
            preset_id="",
            workout_type=None,
            intensity=5,
            user_profile=profile,
            equipment=None,
            duration=60,
            base_workout=None,
            number_of_athletes=1,
            previous_workouts=None,
        )[0]

    def test_metric_units_in_generation_prompt(self):
        prompt = self._prepare({"name": "Athlete", "preferred_units": "metric"})
        assert "Preferred Units: Metric (kg, m, km)" in prompt

    def test_imperial_units_in_generation_prompt(self):
        prompt = self._prepare({"name": "Athlete", "preferred_units": "imperial"})
        assert "Preferred Units: Imperial (lb, ft, mi)" in prompt

    def test_missing_units_defaults_to_metric(self):
        prompt = self._prepare({"name": "Athlete"})
        assert "Preferred Units: Metric (kg, m, km)" in prompt

    def test_units_in_training_plan_prompt(self):
        context = training_plan_service._format_profile_context(
            {"name": "Athlete", "preferred_units": "imperial"}
        )
        assert "Preferred Units: Imperial (lb, ft, mi)" in context

    def test_units_in_training_plan_prompt_default_metric(self):
        context = training_plan_service._format_profile_context({"name": "Athlete"})
        assert "Preferred Units: Metric (kg, m, km)" in context

    @pytest.mark.asyncio
    async def test_units_in_chat_system_instruction(self):
        chunk = MagicMock()
        chunk.text = "Ok"
        chunk.parts = [MagicMock(function_call=None)]
        chunk.parts[0].function_call = None

        mock_chat = MagicMock()
        mock_chat.send_message_stream.return_value = [chunk]
        mock_client = MagicMock()
        mock_client.chats.create.return_value = mock_chat

        with patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "genai_client", mock_client):
            async for _event in gemini_service.chat_with_coach(
                message="Advice?",
                history=[],
                internal_call=True,
                context={"title": "WOD"},
                user_profile={"name": "A", "preferred_units": "imperial"},
            ):
                pass

        system_instruction = mock_client.chats.create.call_args.kwargs["config"].system_instruction
        assert "Preferred Units: Imperial (lb, ft, mi)" in system_instruction


# ---------------------------------------------------------------------------
# CUSTOM_KNOWLEDGE_PATH
# ---------------------------------------------------------------------------

class TestCustomKnowledge:
    def test_no_file_means_no_custom_section(self, custom_knowledge_env):
        # Fixture points at a path that was never created.
        result = gemini_service._load_knowledge_base()
        assert "## Custom Coach / Gym Instructions" not in result
        assert result  # static knowledge still present

    def test_file_content_appended_under_heading(self, custom_knowledge_env):
        custom_knowledge_env.write_text("Always warm up the shoulders first.")
        result = gemini_service._load_knowledge_base()
        assert "## Custom Coach / Gym Instructions" in result
        assert "Always warm up the shoulders first." in result

    def test_mtime_reload_picks_up_edits(self, custom_knowledge_env):
        custom_knowledge_env.write_text("Version one")
        first = gemini_service._load_knowledge_base()
        assert "Version one" in first

        # Force a strictly later mtime so the cache is invalidated even if
        # both writes land inside the same filesystem timestamp tick.
        later = custom_knowledge_env.stat().st_mtime + 10
        custom_knowledge_env.write_text("Version two")
        import os
        os.utime(custom_knowledge_env, (later, later))

        second = gemini_service._load_knowledge_base()
        assert "Version two" in second
        assert "Version one" not in second

    def test_cache_hit_returns_file_text_not_cache_metadata(self, custom_knowledge_env):
        """A cache hit must return the cached text, never mtime/size integers."""
        custom_knowledge_env.write_text("Warm up hips before squatting.")

        first = gemini_service._load_knowledge_base()
        second = gemini_service._load_knowledge_base()

        assert isinstance(second, str)
        assert first == second
        custom_section = second.split("## Custom Coach / Gym Instructions\n", 1)[1]
        assert custom_section == "Warm up hips before squatting."

    def test_same_second_edit_invalidates_cache(self, custom_knowledge_env):
        """A rewrite with a different size invalidates the cache even when
        both writes share an mtime tick (key includes size + mtime_ns)."""
        custom_knowledge_env.write_text("Version one")
        first = gemini_service._load_knowledge_base()
        assert "Version one" in first

        custom_knowledge_env.write_text("V2")
        second = gemini_service._load_knowledge_base()
        assert "V2" in second
        assert "Version one" not in second

    def test_content_capped_at_20000_chars(self, custom_knowledge_env):
        custom_knowledge_env.write_text("x" * 25_000)
        result = gemini_service._load_knowledge_base()
        custom_section = result.split("## Custom Coach / Gym Instructions\n", 1)[1]
        assert len(custom_section) == 20_000

    def test_unreadable_file_yields_no_custom_section(self, custom_knowledge_env):
        custom_knowledge_env.write_text("secret")
        custom_knowledge_env.chmod(0o000)
        try:
            result = gemini_service._load_knowledge_base()
        finally:
            custom_knowledge_env.chmod(0o644)
        assert "secret" not in result

    def test_empty_path_setting_disables_feature(self, monkeypatch):
        monkeypatch.setenv("CUSTOM_KNOWLEDGE_PATH", "")
        reset_settings_cache()
        try:
            assert gemini_service._load_custom_knowledge() == ""
        finally:
            reset_settings_cache()

    def test_knowledge_base_cache_not_poisoned_by_custom_file(
        self, custom_knowledge_env
    ):
        """After removing the file, the base knowledge is returned unchanged."""
        custom_knowledge_env.write_text("Extra instructions")
        with_custom = gemini_service._load_knowledge_base()
        assert "Extra instructions" in with_custom

        custom_knowledge_env.unlink()
        without_custom = gemini_service._load_knowledge_base()
        assert "Extra instructions" not in without_custom
        assert without_custom  # static knowledge still returned
