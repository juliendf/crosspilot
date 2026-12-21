"""
Tests for centralized configuration (backend/config.py) and the public
runtime config endpoint (GET /api/config).

Covers (spec Phase 0, Section 3.2):
    - Self-hosted default values.
    - Hosted SaaS env overrides (ENABLE_RATE_LIMITS, SHOW_LANDING_PAGE,
      INVITE_CODE / BETA_CODE fallback).
    - GET /api/config returns 200 with the expected keys and never exposes
      secret fields.
    - validate_startup() production guard + development/pytest fallback.
"""

import logging
import os
from contextlib import contextmanager

import pytest

from config import (
    APP_VERSION,
    Settings,
    get_settings,
    reset_settings_cache,
)
from db.models import AppSetting
from db.session import get_db_session
from services.ai_settings_service import AI_SETTINGS_KEY


# Every env var read by Settings.from_env() — saved/restored around tests so
# mutations never leak into other test modules.
CONFIG_ENV_KEYS = [
    "ENVIRONMENT",
    "DATABASE_URL",
    "SECRET_KEY",
    "AUTH_MODE",
    "ALLOW_INSECURE_SINGLE_USER",
    "ALLOW_REGISTRATION",
    "REQUIRE_INVITE_CODE",
    "INVITE_CODE",
    "BETA_CODE",
    "ADMIN_EMAIL",
    "ENABLE_RATE_LIMITS",
    "DEFAULT_USER_TIER",
    "SHOW_LANDING_PAGE",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "REFRESH_TOKEN_EXPIRE_DAYS",
    "COOKIE_SECURE",
    "AI_PROVIDER",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "AI_BASE_URL",
    "AI_API_KEY",
    "AI_MODEL",
    "AI_TIMEOUT_SECONDS",
    "AI_SUPPORTS_JSON_MODE",
    "AI_SUPPORTS_TOOLS",
    "ALLOW_UI_AI_CONFIG",
    "AI_ENCRYPTION_KEY",
    "ALLOWED_ORIGINS",
    "PUBLIC_BASE_URL",
    "STATIC_DIR",
    "TZ",
    "CUSTOM_KNOWLEDGE_PATH",
]


@contextmanager
def configure_env(default_environment="development", **overrides):
    """Temporarily clear config env vars, apply overrides, rebuild settings.

    Args:
        default_environment: ENVIRONMENT value applied unless overridden. Pass
            None to leave ENVIRONMENT unset (to observe the raw production
            default).
        **overrides: Env var name -> raw string value to set.

    Yields:
        None. Restores the previous environment and settings cache on exit.
    """
    saved = {key: os.environ.get(key) for key in CONFIG_ENV_KEYS}
    for key in CONFIG_ENV_KEYS:
        os.environ.pop(key, None)
    if default_environment:
        overrides.setdefault("ENVIRONMENT", default_environment)
    for key, value in overrides.items():
        os.environ[key] = value
    reset_settings_cache()
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        reset_settings_cache()


def fresh_settings(**overrides) -> Settings:
    """Build a Settings instance from a temporary environment.

    Args:
        **overrides: Env var name -> raw string value to set.

    Returns:
        Settings built under the temporary environment (already restored).
    """
    with configure_env(**overrides):
        return get_settings()


class TestSelfHostedDefaults:
    """Self-hosted defaults (no env vars set)."""

    def test_defaults_match_spec(self):
        """Self-hosted profile: rate limits off, open registration, no landing."""
        with configure_env(default_environment=None):
            assert Settings.from_env().environment == "production"

        settings = fresh_settings()

        assert settings.enable_rate_limits is False
        assert settings.require_invite_code is False
        assert settings.show_landing_page is False
        assert settings.auth_mode == "local"
        assert settings.allow_registration is True
        assert settings.allow_ui_ai_config is True
        assert settings.ai_provider == "gemini"

    def test_default_tier_is_elite_when_rate_limits_off(self):
        """Unset DEFAULT_USER_TIER resolves to elite when limits are off."""
        settings = fresh_settings()
        assert settings.effective_default_tier == "elite"

    def test_cors_defaults_to_local_dev_origin(self):
        """ALLOWED_ORIGINS defaults to the Vite dev server origin."""
        settings = fresh_settings()
        assert settings.allowed_origins_list == ["http://localhost:5173"]


class TestSaaSOverrides:
    """Hosted SaaS profile via environment overrides."""

    def test_saas_flags(self):
        """SaaS env vars flip the self-hosted defaults."""
        settings = fresh_settings(
            ENABLE_RATE_LIMITS="true",
            SHOW_LANDING_PAGE="true",
            ALLOWED_ORIGINS="https://crosspilot.app",
        )

        assert settings.enable_rate_limits is True
        assert settings.show_landing_page is True
        assert settings.allowed_origins_list == ["https://crosspilot.app"]

    def test_default_tier_is_free_when_rate_limits_on(self):
        """Unset DEFAULT_USER_TIER resolves to free when limits are on."""
        settings = fresh_settings(ENABLE_RATE_LIMITS="true")
        assert settings.effective_default_tier == "free"

    def test_explicit_default_tier_wins(self):
        """An explicit DEFAULT_USER_TIER always takes precedence."""
        settings = fresh_settings(ENABLE_RATE_LIMITS="true", DEFAULT_USER_TIER="premium")
        assert settings.effective_default_tier == "premium"

    def test_invite_code_fallback_to_beta_code(self):
        """INVITE_CODE wins, otherwise legacy BETA_CODE is used."""
        settings = fresh_settings(INVITE_CODE="NEWCODE", BETA_CODE="LEGACY")
        assert settings.effective_invite_code == "NEWCODE"

        settings = fresh_settings(BETA_CODE="LEGACY")
        assert settings.effective_invite_code == "LEGACY"

        settings = fresh_settings()
        assert settings.effective_invite_code == ""

    def test_invalid_choice_raises(self):
        """Disallowed enum values are rejected at construction time."""
        with configure_env(AUTH_MODE="openid"):
            with pytest.raises(ValueError):
                get_settings()


class TestWildcardOriginsProductionGuard:
    """ALLOWED_ORIGINS='*' is rejected in production, allowed in development."""

    def test_production_wildcard_raises_at_config_load(self):
        """get_settings() raises ValueError when ALLOWED_ORIGINS='*' in production."""
        with configure_env(ENVIRONMENT="production", ALLOWED_ORIGINS="*"):
            with pytest.raises(ValueError, match="ALLOWED_ORIGINS"):
                get_settings()

    def test_production_mixed_wildcard_raises(self):
        """'*' as one entry among several origins is also rejected in production."""
        with configure_env(
            ENVIRONMENT="production",
            ALLOWED_ORIGINS="https://crosspilot.app, *",
        ):
            with pytest.raises(ValueError, match="ALLOWED_ORIGINS"):
                Settings.from_env()

    def test_development_wildcard_allowed(self):
        """Development (and pytest) keeps the wildcard for local tooling."""
        settings = fresh_settings(ENVIRONMENT="development", ALLOWED_ORIGINS="*")
        assert settings.allowed_origins_list == ["*"]

    def test_production_explicit_origins_pass(self):
        """Explicit origins validate cleanly in production."""
        settings = fresh_settings(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 32,
            ALLOWED_ORIGINS="https://crosspilot.app,https://www.crosspilot.app",
        )
        assert settings.allowed_origins_list == [
            "https://crosspilot.app",
            "https://www.crosspilot.app",
        ]


class TestValidateStartup:
    """Production guard and dev fallback for SECRET_KEY."""

    def test_production_missing_secret_key_raises(self):
        """Production + AUTH_MODE=local without SECRET_KEY raises RuntimeError."""
        with configure_env(ENVIRONMENT="production"):
            settings = Settings.from_env()
            with pytest.raises(RuntimeError):
                settings.validate_startup()

    def test_production_short_secret_key_raises(self):
        """A SECRET_KEY shorter than 32 chars is rejected in production."""
        with configure_env(ENVIRONMENT="production", SECRET_KEY="too-short"):
            settings = Settings.from_env()
            with pytest.raises(RuntimeError):
                settings.validate_startup()

    def test_production_valid_secret_key_passes(self):
        """A long enough SECRET_KEY validates cleanly."""
        with configure_env(ENVIRONMENT="production", SECRET_KEY="x" * 32):
            settings = Settings.from_env()
            settings.validate_startup()

    def test_development_missing_secret_key_falls_back(self, caplog):
        """Development applies a deterministic fallback with a warning."""
        with configure_env(ENVIRONMENT="development"):
            first = get_settings()
            assert len(first.secret_key) >= 32
            assert any("fallback" in record.message.lower() for record in caplog.records)

            reset_settings_cache()
            second = get_settings()
            assert second.secret_key == first.secret_key  # deterministic

    def test_production_auth_mode_none_without_opt_in_raises(self, caplog):
        """Production + AUTH_MODE=none without the explicit opt-in is refused."""
        with configure_env(ENVIRONMENT="production", AUTH_MODE="none"):
            settings = Settings.from_env()
            with pytest.raises(RuntimeError):
                settings.validate_startup()
        assert any(
            "ALLOW_INSECURE_SINGLE_USER" in record.message
            and record.levelno >= logging.WARNING
            for record in caplog.records
        )

    def test_production_auth_mode_none_with_opt_in_passes_and_warns(self, caplog):
        """The explicit ALLOW_INSECURE_SINGLE_USER=true opt-in allows startup."""
        with configure_env(
            ENVIRONMENT="production",
            AUTH_MODE="none",
            ALLOW_INSECURE_SINGLE_USER="true",
        ):
            settings = Settings.from_env()
            settings.validate_startup()
        assert settings.allow_insecure_single_user is True
        warnings = [
            record
            for record in caplog.records
            if record.levelno >= logging.WARNING and "AUTH_MODE=none" in record.message
        ]
        assert warnings, "a prominent startup warning must be logged"

    def test_development_auth_mode_none_without_opt_in_warns(self, caplog):
        """Development stays permissive but logs a nudge toward the opt-in."""
        with configure_env(ENVIRONMENT="development", AUTH_MODE="none"):
            settings = Settings.from_env()
            settings.validate_startup()
        assert any(
            "ALLOW_INSECURE_SINGLE_USER" in record.message
            and record.levelno == logging.WARNING
            for record in caplog.records
        )


class TestAiEncryptionKey:
    """AI_ENCRYPTION_KEY parsing and validation (issue #36)."""

    def test_unset_defaults_to_none(self):
        settings = fresh_settings()
        assert settings.ai_encryption_key is None

    def test_value_is_trimmed_and_empty_becomes_none(self):
        assert fresh_settings(AI_ENCRYPTION_KEY="   ").ai_encryption_key is None
        assert fresh_settings(AI_ENCRYPTION_KEY="  abc  ").ai_encryption_key == "abc"

    def test_development_short_key_allowed(self):
        settings = fresh_settings(ENVIRONMENT="development", AI_ENCRYPTION_KEY="short")
        assert settings.ai_encryption_key == "short"

    def test_production_short_key_raises(self):
        with configure_env(
            ENVIRONMENT="production",
            AUTH_MODE="none",
            ALLOW_INSECURE_SINGLE_USER="true",
            AI_ENCRYPTION_KEY="too-short",
        ):
            with pytest.raises(ValueError):
                get_settings()

    def test_production_valid_key_passes(self):
        settings = fresh_settings(
            ENVIRONMENT="production",
            AUTH_MODE="none",
            ALLOW_INSECURE_SINGLE_USER="true",
            AI_ENCRYPTION_KEY="k" * 32,
        )
        assert settings.ai_encryption_key == "k" * 32


class TestPublicBaseUrl:
    """PUBLIC_BASE_URL parsing, normalization and validation."""

    def test_unset_defaults_to_none(self):
        """PUBLIC_BASE_URL is optional: unset resolves to None."""
        settings = fresh_settings()
        assert settings.public_base_url is None

    def test_empty_string_treated_as_none(self):
        """An empty PUBLIC_BASE_URL is treated as unset."""
        settings = fresh_settings(PUBLIC_BASE_URL="   ")
        assert settings.public_base_url is None

    def test_trailing_slash_and_whitespace_stripped(self):
        """Surrounding whitespace and a trailing '/' are stripped."""
        settings = fresh_settings(PUBLIC_BASE_URL="  https://gym.example.com/  ")
        assert settings.public_base_url == "https://gym.example.com"

    def test_valid_http_url_kept(self):
        """Plain http:// URLs are accepted."""
        settings = fresh_settings(PUBLIC_BASE_URL="http://localhost:8000")
        assert settings.public_base_url == "http://localhost:8000"

    def test_invalid_scheme_raises(self):
        """Values without an http(s) scheme fail validation."""
        with configure_env(PUBLIC_BASE_URL="gym.example.com"):
            with pytest.raises(ValueError, match="PUBLIC_BASE_URL"):
                get_settings()


class TestPublicConfigEndpoint:
    """GET /api/config returns non-secret runtime flags."""

    SECRET_FIELDS = [
        "secret_key",
        "secretKey",
        "gemini_api_key",
        "geminiApiKey",
        "database_url",
        "databaseUrl",
        "invite_code",
        "inviteCode",
        "admin_email",
        "adminEmail",
    ]

    async def test_get_config_defaults(self, client):
        """200 with expected keys and self-hosted defaults."""
        with configure_env():
            response = await client.get("/api/config")

        assert response.status_code == 200
        data = response.json()
        assert set(data.keys()) == {
            "authMode",
            "allowRegistration",
            "insecureSingleUser",
            "requireInviteCode",
            "enableRateLimits",
            "showLandingPage",
            "allowUiAiConfig",
            "needsSetup",
            "aiProvider",
            "version",
        }
        assert data["authMode"] == "local"
        assert data["enableRateLimits"] is False
        assert data["requireInviteCode"] is False
        assert data["showLandingPage"] is False
        # Phase 2: needsSetup is now wired to the users table; the test
        # database is empty, so the first admin signup screen is expected.
        assert data["needsSetup"] is True
        assert data["version"] == APP_VERSION

    async def test_get_config_saas_overrides(self, client):
        """Env overrides are reflected in the public payload."""
        with configure_env(ENABLE_RATE_LIMITS="true", SHOW_LANDING_PAGE="true"):
            response = await client.get("/api/config")

        assert response.status_code == 200
        data = response.json()
        assert data["enableRateLimits"] is True
        assert data["showLandingPage"] is True

    async def test_get_config_insecure_single_user(self, client):
        """AUTH_MODE=none (opted in) is exposed as insecureSingleUser=true."""
        with configure_env(
            AUTH_MODE="none",
            ALLOW_INSECURE_SINGLE_USER="true",
        ):
            response = await client.get("/api/config")

        assert response.status_code == 200
        data = response.json()
        assert data["authMode"] == "none"
        assert data["insecureSingleUser"] is True
        assert data["needsSetup"] is False

    async def test_get_config_ai_provider_reflects_db_row(self, client):
        """aiProvider reports the effective provider, not just the env default."""
        with configure_env():
            with get_db_session() as session:
                session.merge(
                    AppSetting(
                        key=AI_SETTINGS_KEY,
                        value_json={"provider": "openai_compatible"},
                    )
                )
            response = await client.get("/api/config")
            assert response.status_code == 200
            assert response.json()["aiProvider"] == "openai_compatible"

    async def test_get_config_never_exposes_secrets(self, client):
        """Secret values are absent from keys and body, even when set."""
        with configure_env(
            SECRET_KEY="x" * 40,
            GEMINI_API_KEY="super-secret",
            INVITE_CODE="SECRET-CODE",
            ADMIN_EMAIL="admin@crosspilot.app",
            DATABASE_URL="postgresql://user:pass@host/db",
        ):
            response = await client.get("/api/config")

        assert response.status_code == 200
        body = response.text
        for field in self.SECRET_FIELDS:
            assert field not in body
        for secret in ("super-secret", "SECRET-CODE", "admin@crosspilot.app", "x" * 40):
            assert secret not in body
