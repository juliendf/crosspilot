"""Phase 4 tests: DB-backed AI settings, admin endpoints and provider routing."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from config import get_settings, reset_settings_cache
from db.models import AppSetting
from db.session import get_db_session
from services import ai_settings_service, gemini_service, training_plan_service
from tests.test_config import configure_env
from services.ai_settings_service import (
    AI_SETTINGS_KEY,
    decrypt_api_key,
    encrypt_api_key,
    get_active_ai_provider,
    get_ai_settings_view,
    get_effective_ai_config,
    reset_active_ai_provider,
    save_ai_settings,
    validate_ai_settings_payload,
)
from services.ai_settings_service import test_ai_connection as run_connection_test


@pytest.fixture
def openai_env(monkeypatch):
    """Point the environment at an OpenAI-compatible provider."""
    monkeypatch.setenv("AI_PROVIDER", "openai_compatible")
    monkeypatch.setenv("AI_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("AI_API_KEY", "sk-env")
    monkeypatch.setenv("AI_MODEL", "llama3.1")
    reset_settings_cache()
    yield
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("AI_BASE_URL", raising=False)
    monkeypatch.delenv("AI_API_KEY", raising=False)
    monkeypatch.delenv("AI_MODEL", raising=False)
    reset_settings_cache()


@pytest.fixture
def ui_ai_config_disabled(monkeypatch):
    """Simulate the SaaS profile: UI AI configuration locked."""
    monkeypatch.setenv("ALLOW_UI_AI_CONFIG", "false")
    reset_settings_cache()
    yield
    monkeypatch.delenv("ALLOW_UI_AI_CONFIG", raising=False)
    reset_settings_cache()


@pytest.fixture(autouse=True)
def _reset_provider_cache():
    reset_active_ai_provider()
    yield
    reset_active_ai_provider()


def _put_row(value, updated_by="admin-1"):
    with get_db_session() as session:
        session.merge(
            AppSetting(
                key=AI_SETTINGS_KEY,
                value_json=value,
                updated_by=updated_by,
            )
        )


def _get_row():
    with get_db_session() as session:
        row = session.get(AppSetting, AI_SETTINGS_KEY)
        return None if row is None else row.value_json


OPENAI_PAYLOAD = {
    "provider": "openai_compatible",
    "baseUrl": "https://api.openai.com/v1",
    "model": "gpt-4o-mini",
    "apiKey": "sk-secret-12345678",
    "timeoutSeconds": 45.0,
    "supportsJsonMode": "auto",
    "supportsTools": "auto",
}


def _completion(content):
    return {"choices": [{"message": {"content": content}}]}


def _make_provider(handler, **kwargs):
    from services.providers.openai_compatible_provider import OpenAICompatibleProvider

    transport = httpx.MockTransport(handler)
    defaults = dict(
        base_url="https://api.openai.com/v1",
        api_key="sk-test",
        model="gpt-4o-mini",
        timeout_seconds=5.0,
        transport=transport,
    )
    defaults.update(kwargs)
    return OpenAICompatibleProvider(**defaults)


# ---------------------------------------------------------------------------
# Encryption
# ---------------------------------------------------------------------------

class TestEncryption:
    def test_roundtrip(self):
        token = encrypt_api_key("sk-abc")
        assert token != "sk-abc"
        assert decrypt_api_key(token) == "sk-abc"

    def test_decrypt_with_wrong_secret_returns_none(self, monkeypatch):
        token = encrypt_api_key("sk-abc")
        monkeypatch.setenv("SECRET_KEY", "x" * 40)
        reset_settings_cache()
        try:
            assert decrypt_api_key(token) is None
        finally:
            monkeypatch.delenv("SECRET_KEY", raising=False)
            reset_settings_cache()

    def test_decrypt_garbage_returns_none(self):
        assert decrypt_api_key("not-a-fernet-token") is None

    # -- issue #36: AI_ENCRYPTION_KEY separation ---------------------------

    def test_ai_encryption_key_overrides_secret_key(self, monkeypatch):
        """AI_ENCRYPTION_KEY wins; rotating SECRET_KEY keeps AI keys working."""
        monkeypatch.setenv("SECRET_KEY", "old-secret-" + "s" * 24)
        monkeypatch.setenv("AI_ENCRYPTION_KEY", "a" * 40)
        reset_settings_cache()
        try:
            token = encrypt_api_key("sk-abc")

            monkeypatch.setenv("SECRET_KEY", "new-secret-" + "t" * 24)
            reset_settings_cache()
            assert decrypt_api_key(token) == "sk-abc"
        finally:
            monkeypatch.delenv("SECRET_KEY", raising=False)
            monkeypatch.delenv("AI_ENCRYPTION_KEY", raising=False)
            reset_settings_cache()

    def test_fallback_to_secret_key_when_ai_key_unset(self, monkeypatch):
        """Without AI_ENCRYPTION_KEY the SECRET_KEY derivation is used."""
        monkeypatch.setenv("SECRET_KEY", "s" * 40)
        monkeypatch.delenv("AI_ENCRYPTION_KEY", raising=False)
        reset_settings_cache()
        try:
            token = encrypt_api_key("sk-abc")
            assert decrypt_api_key(token) == "sk-abc"
            secret = get_settings().secret_key
            cross = ai_settings_service.fernet_from_secret(secret).encrypt(b"cross-check")
            assert ai_settings_service._fernet().decrypt(cross) == b"cross-check"
        finally:
            monkeypatch.delenv("SECRET_KEY", raising=False)
            reset_settings_cache()

    def test_secret_key_token_fails_once_ai_key_is_set(self, monkeypatch):
        """A key encrypted under SECRET_KEY is NOT decryptable with AI_ENCRYPTION_KEY."""
        monkeypatch.setenv("SECRET_KEY", "s" * 40)
        monkeypatch.delenv("AI_ENCRYPTION_KEY", raising=False)
        reset_settings_cache()
        try:
            token = encrypt_api_key("sk-abc")
            monkeypatch.setenv("AI_ENCRYPTION_KEY", "a" * 40)
            reset_settings_cache()
            assert decrypt_api_key(token) is None
        finally:
            monkeypatch.delenv("SECRET_KEY", raising=False)
            monkeypatch.delenv("AI_ENCRYPTION_KEY", raising=False)
            reset_settings_cache()

    def test_decrypt_failure_logs_actionable_error(self, caplog):
        with caplog.at_level(logging.ERROR):
            decrypt_api_key("not-a-fernet-token")
        messages = [record.message for record in caplog.records]
        assert any("rotate-ai-key" in message for message in messages)
        assert any("AI_ENCRYPTION_KEY" in message for message in messages)


class TestProductionFallbackWarning:
    """The SECRET_KEY fallback is announced once in production."""

    @pytest.fixture
    def _reset_fallback_flag(self):
        ai_settings_service._ai_key_fallback_warned = False
        yield
        ai_settings_service._ai_key_fallback_warned = False

    def test_production_fallback_warns_once(self, monkeypatch, caplog, _reset_fallback_flag):
        with configure_env(
            ENVIRONMENT="production",
            SECRET_KEY="s" * 40,
        ):
            with caplog.at_level(logging.WARNING):
                ai_settings_service._fernet()
                ai_settings_service._fernet()
        warnings = [
            record
            for record in caplog.records
            if record.levelno >= logging.WARNING and "AI_ENCRYPTION_KEY" in record.message
        ]
        assert len(warnings) == 1
        assert "SECRET_KEY" in warnings[0].message

    def test_development_fallback_stays_quiet(self, monkeypatch, caplog, _reset_fallback_flag):
        with configure_env(ENVIRONMENT="development", SECRET_KEY="s" * 40):
            with caplog.at_level(logging.WARNING):
                ai_settings_service._fernet()
        assert not [
            record
            for record in caplog.records
            if record.levelno >= logging.WARNING and "AI_ENCRYPTION_KEY" in record.message
        ]


# ---------------------------------------------------------------------------
# Effective config resolution
# ---------------------------------------------------------------------------

class TestEffectiveConfig:
    def test_env_source_gemini(self):
        config = get_effective_ai_config()
        assert config.provider == "gemini"
        assert config.source == "env"
        assert config.api_key == "test-key"  # conftest sets GEMINI_API_KEY
        assert config.model == "gemini-3.5-flash-lite"

    def test_env_source_openai(self, openai_env):
        config = get_effective_ai_config()
        assert config.provider == "openai_compatible"
        assert config.base_url == "http://localhost:11434/v1"
        assert config.api_key == "sk-env"
        assert config.model == "llama3.1"

    def test_explicit_env_wins_over_db(self, openai_env):
        # Env-driven deployment (.env): explicitly set AI_* vars shadow a
        # previously saved admin row.
        _put_row(
            {
                "provider": "openai_compatible",
                "baseUrl": "https://openrouter.ai/api/v1",
                "model": "mistral-large",
                "timeoutSeconds": 90.0,
                "supportsJsonMode": "false",
                "supportsTools": "true",
                "api_key_encrypted": encrypt_api_key("sk-db"),
            }
        )
        config = get_effective_ai_config()
        assert config.provider == "openai_compatible"
        assert config.base_url == "http://localhost:11434/v1"
        assert config.model == "llama3.1"
        assert config.api_key == "sk-env"
        # Fields with no explicit env var still come from the stored row.
        assert config.timeout_seconds == 90.0
        assert config.supports_json_mode == "false"
        assert config.supports_tools == "true"
        assert config.source == "database"

    def test_db_overrides_env_when_env_unset(self, monkeypatch):
        # Without explicit AI env vars the stored admin row keeps winning.
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        reset_settings_cache()
        try:
            _put_row(
                {
                    "provider": "gemini",
                    "model": "gemini-custom",
                    "timeoutSeconds": 90.0,
                    "supportsJsonMode": "false",
                    "supportsTools": "true",
                    "api_key_encrypted": encrypt_api_key("sk-db"),
                }
            )
            config = get_effective_ai_config()
            assert config.source == "database"
            assert config.provider == "gemini"
            assert config.model == "gemini-custom"
            assert config.api_key == "sk-db"
            assert config.timeout_seconds == 90.0
            assert config.supports_json_mode == "false"
            assert config.supports_tools == "true"
        finally:
            reset_settings_cache()

    def test_env_gemini_key_wins_over_cleared_flag(self, monkeypatch):
        # An explicit .env key also beats a stored admin "clear key": to run
        # keyless, unset the env var.
        monkeypatch.delenv("AI_API_KEY", raising=False)
        reset_settings_cache()
        try:
            _put_row(
                {
                    "provider": "gemini",
                    "model": "gemini-custom",
                    "api_key_cleared": True,
                    "api_key_encrypted": encrypt_api_key("sk-db"),
                }
            )
            # conftest sets GEMINI_API_KEY=test-key.
            config = get_effective_ai_config()
            assert config.api_key == "test-key"
            assert config.model == "gemini-custom"
            assert config.source == "database"
        finally:
            reset_settings_cache()

    def test_env_key_not_leaked_across_provider_switch(self, monkeypatch):
        # A Gemini .env key must not leak to a stored openai_compatible row.
        monkeypatch.delenv("AI_API_KEY", raising=False)
        reset_settings_cache()
        try:
            _put_row(
                {
                    "provider": "openai_compatible",
                    "baseUrl": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                }
            )
            config = get_effective_ai_config()
            assert config.provider == "openai_compatible"
            assert config.api_key == ""  # GEMINI_API_KEY never crosses providers
            assert config.model == "gpt-4o-mini"
        finally:
            reset_settings_cache()

    def test_db_ignored_when_ui_config_disabled(self, ui_ai_config_disabled):
        _put_row({"provider": "openai_compatible", "baseUrl": "https://x/v1", "model": "m"})
        config = get_effective_ai_config()
        assert config.source == "env"
        assert config.provider == "gemini"

    def test_empty_db_fields_fall_back_to_env(self):
        _put_row({"provider": "openai_compatible", "baseUrl": "", "model": "", "timeoutSeconds": 0})
        config = get_effective_ai_config()
        # Provider switches to openai_compatible but blank fields fall back.
        assert config.provider == "openai_compatible"
        assert config.base_url == ""
        assert config.model == ""
        assert config.timeout_seconds == 20.0

    def test_missing_row_returns_env(self):
        assert _get_row() is None
        assert get_effective_ai_config().source == "env"

    def test_corrupt_row_ignored(self):
        with get_db_session() as session:
            session.merge(AppSetting(key=AI_SETTINGS_KEY, value_json=None))
        # value_json None -> treated as no row -> env fallback (no crash)
        assert get_effective_ai_config().source == "env"


class TestAiSettingsPayloadValidation:
    def test_valid_openai(self):
        assert (
            validate_ai_settings_payload(
                provider="openai_compatible",
                base_url="https://api.openai.com/v1",
                model="gpt-4o-mini",
                timeout_seconds=60.0,
                supports_json_mode="auto",
                supports_tools="auto",
            )
            is None
        )

    def test_invalid_scheme_rejected(self):
        error = validate_ai_settings_payload(
            provider="openai_compatible",
            base_url="ftp://bad",
            model="m",
            timeout_seconds=60.0,
            supports_json_mode="auto",
            supports_tools="auto",
        )
        assert "baseUrl" in error

    def test_missing_model_rejected(self):
        error = validate_ai_settings_payload(
            provider="openai_compatible",
            base_url="https://api.openai.com/v1",
            model="",
            timeout_seconds=60.0,
            supports_json_mode="auto",
            supports_tools="auto",
        )
        assert "model" in error

    def test_bad_provider_and_flags_and_timeout(self):
        base = dict(
            provider="nope",
            base_url="https://x/v1",
            model="m",
            timeout_seconds=60.0,
            supports_json_mode="maybe",
            supports_tools="auto",
        )
        assert "provider" in validate_ai_settings_payload(**base)
        base.update(provider="gemini", supports_json_mode="maybe")
        assert "supportsJsonMode" in validate_ai_settings_payload(**base)
        base.update(supports_json_mode="auto", supports_tools="maybe")
        assert "supportsTools" in validate_ai_settings_payload(**base)
        base.update(supports_tools="auto", timeout_seconds=0)
        assert "timeoutSeconds" in validate_ai_settings_payload(**base)
        base.update(timeout_seconds=1000)
        assert "timeoutSeconds" in validate_ai_settings_payload(**base)


# ---------------------------------------------------------------------------
# save_ai_settings
# ---------------------------------------------------------------------------

class TestSaveAiSettings:
    def test_save_persists_encrypted_key_and_returns_view(self):
        view = save_ai_settings(OPENAI_PAYLOAD, "admin-1")
        assert view["provider"] == "openai_compatible"
        assert view["source"] == "database"
        assert view["hasApiKey"] is True
        assert view["apiKeyPreview"] == "sk-...5678"
        assert "sk-secret-12345678" not in json.dumps(view)

        stored = _get_row()
        assert stored["api_key_encrypted"] != "sk-secret-12345678"
        assert decrypt_api_key(stored["api_key_encrypted"]) == "sk-secret-12345678"

        config = get_effective_ai_config()
        assert config.api_key == "sk-secret-12345678"
        assert config.timeout_seconds == 45.0

    def test_blank_key_preserves_existing(self):
        save_ai_settings(OPENAI_PAYLOAD, "admin-1")
        updated = dict(OPENAI_PAYLOAD, apiKey=None, model="gpt-4.1-mini")
        view = save_ai_settings(updated, "admin-1")
        assert view["hasApiKey"] is True
        assert view["model"] == "gpt-4.1-mini"
        assert decrypt_api_key(_get_row()["api_key_encrypted"]) == "sk-secret-12345678"

    def test_empty_string_key_preserves_existing(self):
        save_ai_settings(OPENAI_PAYLOAD, "admin-1")
        updated = dict(OPENAI_PAYLOAD, apiKey="   ")
        save_ai_settings(updated, "admin-1")
        assert decrypt_api_key(_get_row()["api_key_encrypted"]) == "sk-secret-12345678"

    def test_clear_api_key_removes_it(self):
        save_ai_settings(OPENAI_PAYLOAD, "admin-1")
        updated = dict(OPENAI_PAYLOAD, apiKey=None, clearApiKey=True)
        view = save_ai_settings(updated, "admin-1")
        assert view["hasApiKey"] is False
        assert view["apiKeyPreview"] is None
        assert "api_key_encrypted" not in _get_row()

    def test_invalid_payload_raises(self):
        with pytest.raises(ValueError):
            save_ai_settings(
                dict(OPENAI_PAYLOAD, baseUrl="javascript:alert(1)"), "admin-1"
            )

    def test_updated_by_recorded(self):
        save_ai_settings(OPENAI_PAYLOAD, "admin-42")
        with get_db_session() as session:
            row = session.get(AppSetting, AI_SETTINGS_KEY)
            assert row.updated_by == "admin-42"
            assert row.updated_at is not None


# ---------------------------------------------------------------------------
# Admin GET view
# ---------------------------------------------------------------------------

class TestSettingsView:
    def test_view_env_source(self):
        view = get_ai_settings_view()
        assert view["source"] == "env"
        assert view["editable"] is True
        assert view["hasApiKey"] is True  # conftest test GEMINI_API_KEY
        assert view["provider"] == "gemini"

    def test_view_masking_never_leaks_key(self):
        save_ai_settings(OPENAI_PAYLOAD, "admin-1")
        view = get_ai_settings_view()
        assert view["apiKeyPreview"] == "sk-...5678"
        assert "sk-secret-12345678" not in json.dumps(view)


# ---------------------------------------------------------------------------
# Active provider
# ---------------------------------------------------------------------------

class TestActiveProvider:
    def test_gemini_provider_by_default(self):
        from services.providers.gemini_provider import GeminiProvider

        provider = get_active_ai_provider()
        assert isinstance(provider, GeminiProvider)
        # Cached instance on second call with unchanged config.
        assert get_active_ai_provider() is provider

    def test_openai_provider_when_configured(self, openai_env):
        from services.providers.openai_compatible_provider import (
            OpenAICompatibleProvider,
        )

        provider = get_active_ai_provider()
        assert isinstance(provider, OpenAICompatibleProvider)
        assert provider.base_url == "http://localhost:11434/v1"
        assert provider.api_key == "sk-env"
        assert get_active_ai_provider() is provider

    def test_reset_cache_after_save(self):
        provider = get_active_ai_provider()
        save_ai_settings(dict(OPENAI_PAYLOAD, apiKey=None, baseUrl="https://changed/v1"), "a")
        new_provider = get_active_ai_provider()
        assert new_provider is not provider
        assert new_provider.base_url == "https://changed/v1"


# ---------------------------------------------------------------------------
# Connectivity test helper
# ---------------------------------------------------------------------------

class TestAiConnection:
    def _openai_provider_cls(self, health=None):
        cls = MagicMock()
        instance = MagicMock()
        instance.health_ping = AsyncMock(return_value="OK") if health is None else health
        cls.return_value = instance
        return cls, instance

    @pytest.mark.asyncio
    async def test_openai_ok_and_ping_awaited(self):
        cls, instance = self._openai_provider_cls()
        with patch(
            "services.providers.openai_compatible_provider.OpenAICompatibleProvider", cls
        ):
            result = await run_connection_test(
                {
                    "provider": "openai_compatible",
                    "baseUrl": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "apiKey": "sk-test",
                    "timeoutSeconds": 60.0,
                }
            )
        assert result["ok"] is True
        assert result["model"] == "gpt-4o-mini"
        assert result["error"] is None
        assert result["latencyMs"] >= 0
        # The health ping was actually awaited (network call executed).
        instance.health_ping.assert_awaited_once()
        # Health ping timeout is capped at 15s.
        assert instance.health_ping.await_args.kwargs["timeout_seconds"] == 15.0

    @pytest.mark.asyncio
    async def test_openai_failure_returns_error(self):
        cls, instance = self._openai_provider_cls(
            health=AsyncMock(side_effect=RuntimeError("boom"))
        )
        with patch(
            "services.providers.openai_compatible_provider.OpenAICompatibleProvider", cls
        ):
            result = await run_connection_test(
                {
                    "provider": "openai_compatible",
                    "baseUrl": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "apiKey": "sk-test",
                    "timeoutSeconds": 60.0,
                }
            )
        assert result["ok"] is False
        assert "boom" in result["error"]
        instance.health_ping.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_real_http_unauthorized(self):
        def handler(request):
            return httpx.Response(401, json={"error": "bad key"})

        provider_cls = MagicMock(return_value=_make_provider(handler))
        with patch(
            "services.providers.openai_compatible_provider.OpenAICompatibleProvider",
            provider_cls,
        ):
            result = await run_connection_test(
                {
                    "provider": "openai_compatible",
                    "baseUrl": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "apiKey": "sk-bad",
                    "timeoutSeconds": 60.0,
                }
            )
        assert result["ok"] is False
        assert "401" in result["error"]

    @pytest.mark.asyncio
    async def test_real_http_server_error(self):
        calls = {"n": 0}

        def handler(request):
            calls["n"] += 1
            return httpx.Response(500, text="boom")

        provider_cls = MagicMock(
            return_value=_make_provider(handler, retry_attempts=1)
        )
        with patch(
            "services.providers.openai_compatible_provider.OpenAICompatibleProvider",
            provider_cls,
        ):
            result = await run_connection_test(
                {
                    "provider": "openai_compatible",
                    "baseUrl": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "apiKey": "sk-x",
                    "timeoutSeconds": 60.0,
                }
            )
        assert result["ok"] is False
        assert calls["n"] == 1  # retry_attempts=1 for connection tests

    @pytest.mark.asyncio
    async def test_real_http_success(self):
        def handler(request):
            return httpx.Response(200, json=_completion("OK"))

        provider_cls = MagicMock(return_value=_make_provider(handler))
        with patch(
            "services.providers.openai_compatible_provider.OpenAICompatibleProvider",
            provider_cls,
        ):
            result = await run_connection_test(
                {
                    "provider": "openai_compatible",
                    "baseUrl": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "apiKey": "sk-ok",
                    "timeoutSeconds": 60.0,
                }
            )
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_invalid_openai_payload_fails_without_network(self):
        cls, instance = self._openai_provider_cls()
        with patch(
            "services.providers.openai_compatible_provider.OpenAICompatibleProvider", cls
        ):
            bad_url = await run_connection_test(
                {"provider": "openai_compatible", "baseUrl": "ftp://x", "model": "m"}
            )
            no_model = await run_connection_test(
                {"provider": "openai_compatible", "baseUrl": "https://x/v1", "model": ""}
            )
            bad_provider = await run_connection_test({"provider": "wat"})
        assert bad_url["ok"] is False and "baseUrl" in bad_url["error"]
        assert no_model["ok"] is False and "model" in no_model["error"]
        assert bad_provider["ok"] is False and "provider" in bad_provider["error"]
        instance.health_ping.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_clear_api_key_tests_blank_setup(self):
        # A stored key exists, but clearApiKey must test WITHOUT any key.
        save_ai_settings(dict(OPENAI_PAYLOAD, apiKey="sk-stored-key"), "admin-1")
        assert get_effective_ai_config().api_key == "sk-stored-key"
        cls, instance = self._openai_provider_cls()
        with patch(
            "services.providers.openai_compatible_provider.OpenAICompatibleProvider", cls
        ):
            result = await run_connection_test(
                {
                    "provider": "openai_compatible",
                    "baseUrl": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "clearApiKey": True,
                }
            )
        assert cls.call_args.kwargs["api_key"] == ""

    @pytest.mark.asyncio
    async def test_timeout_failure_is_friendly(self):
        from services.ai_client import AITimeoutError

        cls, _ = self._openai_provider_cls(
            health=AsyncMock(side_effect=AITimeoutError("timeout"))
        )
        with patch(
            "services.providers.openai_compatible_provider.OpenAICompatibleProvider", cls
        ):
            result = await run_connection_test(
                {
                    "provider": "openai_compatible",
                    "baseUrl": "https://api.openai.com/v1",
                    "model": "gpt-4o-mini",
                    "apiKey": "sk-test",
                    "timeoutSeconds": 60.0,
                }
            )
        assert result["ok"] is False
        assert result["error"] == "Connection timed out."

    @pytest.mark.asyncio
    async def test_gemini_path_uses_fallback_key(self):
        from services.providers.gemini_provider import GeminiProvider

        with patch("services.providers.gemini_provider.GeminiProvider") as cls:
            instance = MagicMock()
            instance.health_ping = AsyncMock(return_value="OK")
            cls.return_value = instance
            result = await run_connection_test({"provider": "gemini", "model": ""})
        assert result["ok"] is True
        instance.health_ping.assert_awaited_once()
        # Falls back to the effective (env) Gemini key when apiKey omitted.
        assert cls.call_args.kwargs["api_key"] == "test-key"
        assert result["model"] == "gemini-3.5-flash-lite"

    @pytest.mark.asyncio
    async def test_gemini_model_not_stolen_by_openai_config(self, openai_env):
        # Effective config is openai_compatible; testing gemini must not use
        # the openai model (cross-provider isolation).
        from services.providers.gemini_provider import GeminiProvider

        with patch("services.providers.gemini_provider.GeminiProvider") as cls:
            instance = MagicMock()
            instance.health_ping = AsyncMock(return_value="OK")
            cls.return_value = instance
            result = await run_connection_test({"provider": "gemini", "model": ""})
        assert cls.call_args.kwargs["model"] == "gemini-3.5-flash-lite"
        assert result["ok"] is True


# ---------------------------------------------------------------------------
# Admin API routes
# ---------------------------------------------------------------------------

class TestAdminAiSettingsRoutes:
    @pytest.mark.asyncio
    async def test_get_returns_env_defaults(self, admin_client):
        response = await admin_client.get("/api/admin/ai-settings")
        assert response.status_code == 200
        body = response.json()
        assert body["provider"] == "gemini"
        assert body["source"] == "env"
        assert body["editable"] is True
        assert body["hasApiKey"] is True
        assert body["apiKeyPreview"]
        assert "test-key" not in json.dumps(body)

    @pytest.mark.asyncio
    async def test_put_persists_and_get_returns_database(self, admin_client):
        put = await admin_client.put("/api/admin/ai-settings", json=OPENAI_PAYLOAD)
        assert put.status_code == 200
        body = put.json()
        assert body["provider"] == "openai_compatible"
        assert body["source"] == "database"
        assert body["hasApiKey"] is True
        assert body["apiKeyPreview"] == "sk-...5678"

        get = await admin_client.get("/api/admin/ai-settings")
        assert get.status_code == 200
        assert get.json()["source"] == "database"

    @pytest.mark.asyncio
    async def test_put_invalid_payload_422(self, admin_client):
        response = await admin_client.put(
            "/api/admin/ai-settings",
            json=dict(OPENAI_PAYLOAD, baseUrl="notaurl"),
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_put_requires_auth(self, client):
        # `client` is authenticated as a normal (non-admin) user.
        response = await client.put("/api/admin/ai-settings", json=OPENAI_PAYLOAD)
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test_put_and_test_forbidden_when_locked(self, admin_client, ui_ai_config_disabled):
        put = await admin_client.put("/api/admin/ai-settings", json=OPENAI_PAYLOAD)
        assert put.status_code == 403
        test = await admin_client.post(
            "/api/admin/ai-settings/test",
            json=dict(OPENAI_PAYLOAD, apiKey=None),
        )
        assert test.status_code == 403

    @pytest.mark.asyncio
    async def test_get_still_allowed_when_locked(self, admin_client, ui_ai_config_disabled):
        response = await admin_client.get("/api/admin/ai-settings")
        assert response.status_code == 200
        assert response.json()["editable"] is False

    @pytest.mark.asyncio
    async def test_test_route_ok(self, admin_client):
        with patch(
            "services.ai_settings_service.test_ai_connection",
            new=AsyncMock(return_value={"ok": True, "latencyMs": 123, "model": "m", "error": None}),
        ):
            response = await admin_client.post(
                "/api/admin/ai-settings/test", json=OPENAI_PAYLOAD
            )
        assert response.status_code == 200
        body = response.json()
        assert body == {"ok": True, "latencyMs": 123, "model": "m", "error": None}

    @pytest.mark.asyncio
    async def test_test_route_failure_result(self, admin_client):
        with patch(
            "services.ai_settings_service.test_ai_connection",
            new=AsyncMock(
                return_value={"ok": False, "latencyMs": 9, "model": "m", "error": "down"}
            ),
        ):
            response = await admin_client.post(
                "/api/admin/ai-settings/test", json=OPENAI_PAYLOAD
            )
        assert response.status_code == 200
        assert response.json()["ok"] is False


# ---------------------------------------------------------------------------
# gemini_service routing (OpenAI-compatible branch)
# ---------------------------------------------------------------------------

WORKOUT_JSON = json.dumps(
    {
        "title": "OpenAI Blitz",
        "markdownContent": "## Warm-Up\n- row\n## Main\n- burpees\n## Cool-Down\n- stretch",
        "coachNotes": "Go.",
        "timerConfig": {"type": "AMRAP", "durationMinutes": 20},
    }
)


def _mock_openai_provider(timeout_seconds: float = 42.0):
    provider = MagicMock()
    provider.timeout_seconds = timeout_seconds
    provider.generate_json = AsyncMock(return_value=WORKOUT_JSON)

    def _stream_json(*args, **kwargs):
        async def _gen():
            yield WORKOUT_JSON[:20]
            yield WORKOUT_JSON[20:]

        return _gen()

    provider.stream_json = MagicMock(side_effect=_stream_json)

    def _stream_chat(*args, **kwargs):
        async def _gen():
            from services.providers.base import ChatProviderEvent

            yield ChatProviderEvent(type="text_delta", text="On it.")
            yield ChatProviderEvent(
                type="tool_call",
                tool_name="update_workout",
                arguments={"modification_instruction": "make it shorter"},
            )

        return _gen()

    provider.stream_chat = MagicMock(side_effect=_stream_chat)
    return provider


class TestGeminiServiceOpenAIRouting:
    @pytest.mark.asyncio
    async def test_generate_custom_workout_routes_to_provider(self):
        provider = _mock_openai_provider()
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            workout = await gemini_service.generate_custom_workout(user_input="hi")
        assert workout.title == "OpenAI Blitz"
        assert provider.generate_json.await_count == 1
        kwargs = provider.generate_json.await_args.kwargs
        assert kwargs["system_instruction"].startswith("You are an expert hybrid")

    @pytest.mark.asyncio
    async def test_generate_routes_fence_wrapped_output(self):
        provider = _mock_openai_provider()
        provider.generate_json = AsyncMock(return_value=f"```json\n{WORKOUT_JSON}\n```")
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            workout = await gemini_service.generate_custom_workout(user_input="hi")
        assert workout.title == "OpenAI Blitz"

    @pytest.mark.asyncio
    async def test_generate_equipment_retry_uses_provider_raw_call(self):
        from models.workout import GeneratedWorkout, TimerConfig

        provider = _mock_openai_provider()
        first = json.loads(WORKOUT_JSON)
        second = dict(first, markdownContent="## Main\n- row")
        provider.generate_json = AsyncMock(side_effect=[json.dumps(first), json.dumps(second)])
        good_workout = GeneratedWorkout(
            title="OpenAI Blitz",
            markdownContent="## Main\n- row",
            timerConfig=TimerConfig(type="AMRAP", durationMinutes=20),
            coachNotes="Go.",
        )
        calls = {"n": 0}

        def fake_validate(workout, *, equipment, is_augmentation):
            calls["n"] += 1
            if calls["n"] == 1:
                raise gemini_service.AIInvalidResponseError("Equipment mismatch: treadmill")
            return good_workout

        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(gemini_service, "validate_generated_workout_semantics", side_effect=fake_validate):
            workout = await gemini_service.generate_custom_workout(
                user_input="", equipment=["Rower"]
            )
        assert workout.title == "OpenAI Blitz"
        assert provider.generate_json.await_count == 2
        # The retry prompt carries the explicit equipment reminder.
        assert "CRITICAL REMINDER" in provider.generate_json.await_args_list[1].args[0]

    @pytest.mark.asyncio
    async def test_generate_invalid_json_raises(self):
        provider = _mock_openai_provider()
        provider.generate_json = AsyncMock(return_value="definitely not json")
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            with pytest.raises(gemini_service.AIInvalidResponseError):
                await gemini_service.generate_custom_workout(user_input="hi")

    @pytest.mark.asyncio
    async def test_stream_routes_to_provider(self):
        provider = _mock_openai_provider()
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            events = [
                e
                async for e in gemini_service.generate_custom_workout_stream(
                    user_input="hi"
                )
            ]
        types = [e["type"] for e in events]
        assert types[0] == "partial"
        assert types[-1] == "workout"
        assert events[-1]["data"]["title"] == "OpenAI Blitz"

    @pytest.mark.asyncio
    async def test_chat_tool_call_updates_workout(self):
        provider = _mock_openai_provider()
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            events = [
                e
                async for e in gemini_service.chat_with_coach(
                    "make it shorter", [], {"title": "t"}
                )
            ]
        types = [e["type"] for e in events]
        assert "status" in types
        assert "workout_update" in types
        update_event = next(e for e in events if e["type"] == "workout_update")
        assert update_event["data"]["title"] == "OpenAI Blitz"
        payload = provider.stream_chat.call_args
        assert payload.kwargs["tools"][0].name == "update_workout"

    @pytest.mark.asyncio
    async def test_chat_text_only_response(self):
        provider = _mock_openai_provider()

        def _text_only(*args, **kwargs):
            async def _gen():
                from services.providers.base import ChatProviderEvent

                yield ChatProviderEvent(type="text_delta", text="Hello athlete!")
                yield ChatProviderEvent(type="text_delta", text=" Keep going.")

            return _gen()

        provider.stream_chat = MagicMock(side_effect=_text_only)
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            events = [
                e
                async for e in gemini_service.chat_with_coach("motivate me", [], {})
            ]
        assert [e["content"] for e in events] == ["Hello athlete!", " Keep going."]

    @pytest.mark.asyncio
    async def test_chat_update_request_without_tool_builds_proposal(self):
        provider = _mock_openai_provider()

        def _text_only(*args, **kwargs):
            async def _gen():
                from services.providers.base import ChatProviderEvent

                yield ChatProviderEvent(type="text_delta", text="ok")

            return _gen()

        provider.stream_chat = MagicMock(side_effect=_text_only)
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"), \
             patch.object(
                 gemini_service,
                 "generate_custom_workout",
                 new=AsyncMock(return_value=_generated_workout()),
             ):
            events = [
                e
                async for e in gemini_service.chat_with_coach(
                    "replace running with rowing", [], {"title": "t"}
                )
            ]
        proposal = [e for e in events if e.get("type") == "confirmation_required"]
        assert proposal, f"expected proposal, got {events}"

    @pytest.mark.asyncio
    async def test_chat_missing_tool_instruction_falls_back(self):
        provider = _mock_openai_provider()

        def _toolless_args(*args, **kwargs):
            async def _gen():
                from services.providers.base import ChatProviderEvent

                yield ChatProviderEvent(type="tool_call", tool_name="update_workout", arguments={})

            return _gen()

        provider.stream_chat = MagicMock(side_effect=_toolless_args)
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            events = [
                e async for e in gemini_service.chat_with_coach("swap x", [], {})
            ]
        assert any("unchanged" in e["content"] for e in events)

    @pytest.mark.asyncio
    async def test_chat_stream_error_recovers(self):
        provider = _mock_openai_provider()

        def _boom(*args, **kwargs):
            async def _gen():
                raise RuntimeError("stream died")
                yield  # pragma: no cover

            return _gen()

        provider.stream_chat = MagicMock(side_effect=_boom)
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            events = [e async for e in gemini_service.chat_with_coach("hi", [], {})]
        assert events, "recovery events expected"


def _generated_workout():
    from models.workout import GeneratedWorkout, TimerConfig

    return GeneratedWorkout(
        title="Proposed",
        markdownContent="## Main\n- row",
        timerConfig=TimerConfig(type="AMRAP", durationMinutes=15),
        coachNotes="ok",
    )


# ---------------------------------------------------------------------------
# training_plan_service routing
# ---------------------------------------------------------------------------

PLAN_JSON = json.dumps(
    {
        "weeks": [
            {
                "phase": "Base",
                "theme": "Aerobic base",
                "sessions": [
                    {
                        "focus": "Easy Run",
                        "targetDurationMinutes": 45,
                        "intensity": "Easy",
                        "briefDescription": "Zone 2 run.",
                    }
                ],
            }
        ]
    }
)


class TestTrainingPlanRouting:
    @pytest.mark.asyncio
    async def test_provider_path_generates_skeleton(self):
        provider = MagicMock()
        provider.timeout_seconds = 40.0
        provider.generate_json = AsyncMock(return_value=f"```json\n{PLAN_JSON}\n```")
        with patch.object(training_plan_service, "get_effective_ai_config", return_value=SimpleNamespace(provider="openai_compatible", base_url="http://x/v1", api_key="k", model="m", timeout_seconds=40.0, supports_json_mode="auto", supports_tools="auto", source="env")), \
             patch.object(training_plan_service, "get_active_ai_provider", return_value=provider):
            weeks = await training_plan_service.generate_training_plan_skeleton(
                goal="get fit", weeks_total=1, training_days_per_week=1
            )
        assert len(weeks) == 1
        assert weeks[0].sessions[0].focus == "Easy Run"
        kwargs = provider.generate_json.await_args.kwargs
        # Slow-provider timeout floor applies.
        assert kwargs["timeout_seconds"] == 40.0

    @pytest.mark.asyncio
    async def test_provider_timeout_floor(self):
        with patch.object(
            training_plan_service,
            "get_effective_ai_config",
            return_value=SimpleNamespace(provider="openai_compatible", timeout_seconds=10.0, source="env"),
        ):
            assert training_plan_service.get_training_plan_timeout_seconds() == 35.0
        with patch.object(
            training_plan_service,
            "get_effective_ai_config",
            return_value=SimpleNamespace(provider="gemini", timeout_seconds=10.0, source="env"),
        ):
            assert training_plan_service.get_training_plan_timeout_seconds() == 30.0
        with patch.object(
            training_plan_service,
            "get_effective_ai_config",
            return_value=SimpleNamespace(provider="gemini", timeout_seconds=50.0, source="database"),
        ):
            assert training_plan_service.get_training_plan_timeout_seconds() == 50.0

    @pytest.mark.asyncio
    async def test_gemini_path_still_used_by_default(self):
        client = MagicMock()
        client.generate_content = AsyncMock(return_value=PLAN_JSON)
        with patch.object(training_plan_service, "get_effective_ai_config", side_effect=RuntimeError("db down")), \
             patch.object(training_plan_service, "training_plan_client", client):
            weeks = await training_plan_service.generate_training_plan_skeleton(
                goal="get fit", weeks_total=1, training_days_per_week=1
            )
        assert len(weeks) == 1
        call = client.generate_content.await_args
        assert call.kwargs["timeout_seconds"] == 30.0

    @pytest.mark.asyncio
    async def test_db_gemini_config_routes_with_db_values(self):
        """A DB-saved Gemini config (key/model/timeout) is honoured at runtime."""
        save_ai_settings(
            {
                "provider": "gemini",
                "baseUrl": "",
                "model": "gemini-db-model",
                "apiKey": "db-gemini-key",
                "timeoutSeconds": 44.0,
                "supportsJsonMode": "auto",
                "supportsTools": "auto",
            },
            "admin-1",
        )
        sentinel = MagicMock(name="db_genai_client")
        client = MagicMock()
        client.generate_content = AsyncMock(return_value=PLAN_JSON)
        with patch("services.gemini_service._get_db_gemini_client", return_value=sentinel), \
             patch.object(training_plan_service, "training_plan_client", client):
            weeks = await training_plan_service.generate_training_plan_skeleton(
                goal="get fit", weeks_total=1, training_days_per_week=1
            )
        assert len(weeks) == 1
        call = client.generate_content.await_args
        assert call.args[0] is sentinel
        assert call.args[1] == "gemini-db-model"
        assert call.kwargs["timeout_seconds"] == 44.0  # max(30, 44)


# ---------------------------------------------------------------------------
# Cross-provider key isolation, clearApiKey, cache-key rotation
# ---------------------------------------------------------------------------

class TestProviderKeyIsolation:
    def test_db_provider_switch_never_copies_generic_env_key(self, monkeypatch):
        # Scenario 1: Gemini env values set (no AI_PROVIDER) and a DB row
        # saved earlier switches to openai_compatible. The Gemini
        # key/model must NOT leak to the third-party OpenAI-compatible
        # endpoint, and the generic AI_* vars are not copied across either.
        monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
        monkeypatch.setenv("GEMINI_MODEL", "gemini-env-model")
        monkeypatch.setenv("AI_API_KEY", "generic-key")
        monkeypatch.setenv("AI_MODEL", "generic-model")
        reset_settings_cache()
        try:
            _put_row({"provider": "openai_compatible", "baseUrl": "https://x/v1"})
            config = get_effective_ai_config()
            assert config.provider == "openai_compatible"
            assert config.api_key == ""  # only OPENAI_API_KEY would apply
            assert config.model == ""  # generic AI_MODEL not copied across
        finally:
            reset_settings_cache()

        # Scenario 2: an explicit AI_PROVIDER env var beats a stored gemini
        # row; the operator's own generic AI_* vars apply to the provider the
        # env explicitly selected.
        monkeypatch.setenv("AI_PROVIDER", "openai_compatible")
        monkeypatch.setenv("AI_BASE_URL", "https://api.openai.com/v1")
        monkeypatch.setenv("AI_API_KEY", "generic-key")
        monkeypatch.setenv("AI_MODEL", "generic-model")
        reset_settings_cache()
        try:
            _put_row(
                {
                    "provider": "gemini",
                    "api_key_encrypted": encrypt_api_key("gem-db-key"),
                }
            )
            config = get_effective_ai_config()
            assert config.provider == "openai_compatible"
            assert config.api_key == "generic-key"
            assert config.model == "generic-model"
        finally:
            for name in (
                "AI_PROVIDER", "GEMINI_API_KEY", "GEMINI_MODEL", "AI_BASE_URL",
                "OPENAI_API_KEY", "AI_API_KEY", "AI_MODEL",
            ):
                monkeypatch.delenv(name, raising=False)
            reset_settings_cache()

    def test_clear_api_key_overrides_env_key(self, monkeypatch):
        # The admin "clear key" removes the stored key; with no explicit env
        # key left, the effective setup is keyless (blank-key setup).
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("AI_API_KEY", raising=False)
        reset_settings_cache()
        try:
            save_ai_settings(
                {
                    "provider": "gemini",
                    "model": "gemini-3.5-flash-lite",
                    "apiKey": "db-key",
                    "timeoutSeconds": 30.0,
                    "supportsJsonMode": "auto",
                    "supportsTools": "auto",
                },
                "admin-1",
            )
            assert get_effective_ai_config().api_key == "db-key"
            save_ai_settings(
                {
                    "provider": "gemini",
                    "model": "gemini-3.5-flash-lite",
                    "clearApiKey": True,
                    "timeoutSeconds": 30.0,
                    "supportsJsonMode": "auto",
                    "supportsTools": "auto",
                },
                "admin-1",
            )
            config = get_effective_ai_config()
            assert config.api_key == ""
            view = get_ai_settings_view()
            assert view["hasApiKey"] is False
            assert view["apiKeyPreview"] is None
        finally:
            reset_settings_cache()

    def test_env_key_wins_over_stored_and_cleared(self, monkeypatch):
        # An explicit .env key beats both a stored admin key and a stored
        # admin "clear key" (to run keyless, unset the env var).
        monkeypatch.setenv("GEMINI_API_KEY", "env-key")
        reset_settings_cache()
        try:
            save_ai_settings(
                {
                    "provider": "gemini",
                    "model": "gemini-db-model",
                    "apiKey": "db-key",
                    "timeoutSeconds": 30.0,
                    "supportsJsonMode": "auto",
                    "supportsTools": "auto",
                },
                "admin-1",
            )
            assert get_effective_ai_config().api_key == "env-key"
            save_ai_settings(
                {
                    "provider": "gemini",
                    "model": "gemini-db-model",
                    "clearApiKey": True,
                    "timeoutSeconds": 30.0,
                    "supportsJsonMode": "auto",
                    "supportsTools": "auto",
                },
                "admin-1",
            )
            assert get_effective_ai_config().api_key == "env-key"
        finally:
            reset_settings_cache()

    def test_cache_key_hashes_api_key(self):
        from services.ai_settings_service import _provider_cache_key

        base = dict(provider="openai_compatible", base_url="https://x/v1", model="m",
                    timeout_seconds=30.0, supports_json_mode="auto", supports_tools="auto")
        key_a = _provider_cache_key(_config_with_key("key-a", base))
        key_b = _provider_cache_key(_config_with_key("key-b", base))
        key_a2 = _provider_cache_key(_config_with_key("key-a", base))
        assert key_a != key_b
        assert key_a == key_a2
        assert "key-a" not in str(key_a)

    def test_key_rotation_busts_provider_cache(self):
        first = get_active_ai_provider()
        save_ai_settings(dict(OPENAI_PAYLOAD, apiKey="sk-rotated"), "admin-1")
        second = get_active_ai_provider()
        assert first is not second
        assert second.api_key == "sk-rotated"


def _config_with_key(api_key, base):
    from services.ai_settings_service import AiConfig

    return AiConfig(api_key=api_key, source="env", **base)


# ---------------------------------------------------------------------------
# gemini_service: DB-backed Gemini settings honoured at runtime
# ---------------------------------------------------------------------------

class TestGeminiServiceDbGeminiRouting:
    GEMINI_PAYLOAD = {
        "provider": "gemini",
        "baseUrl": "",
        "model": "gemini-db-model",
        "apiKey": "db-gemini-key",
        "timeoutSeconds": 44.0,
        "supportsJsonMode": "auto",
        "supportsTools": "auto",
    }

    @pytest.fixture(autouse=True)
    def _saved_db_gemini(self, monkeypatch):
        # No explicit AI env vars: the DB-saved config must be effective.
        for name in ("GEMINI_API_KEY", "AI_API_KEY", "GEMINI_MODEL", "AI_MODEL"):
            monkeypatch.delenv(name, raising=False)
        reset_settings_cache()
        save_ai_settings(dict(self.GEMINI_PAYLOAD), "admin-1")
        reset_active_ai_provider()
        yield
        reset_active_ai_provider()
        reset_settings_cache()

    @pytest.mark.asyncio
    async def test_generate_custom_workout_uses_db_gemini(self):
        sentinel = MagicMock(name="db_genai_client")
        gemini_client_mock = MagicMock()
        gemini_client_mock.generate_content = AsyncMock(return_value=WORKOUT_JSON)
        with patch("services.gemini_service._get_db_gemini_client", return_value=sentinel) as get_client, \
             patch.object(gemini_service, "gemini_client", gemini_client_mock), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            workout = await gemini_service.generate_custom_workout(user_input="hi")
        assert workout.title == "OpenAI Blitz"
        get_client.assert_called_with("db-gemini-key")
        call = gemini_client_mock.generate_content.await_args
        assert call.args[0] is sentinel
        assert call.args[1] == "gemini-db-model"
        assert call.kwargs["timeout_seconds"] == 44.0

    @pytest.mark.asyncio
    async def test_stream_uses_db_gemini(self):
        sentinel = MagicMock(name="db_genai_client")
        chunk = MagicMock()
        chunk.text = WORKOUT_JSON
        sentinel.models.generate_content_stream = MagicMock(return_value=[chunk])
        with patch("services.gemini_service._get_db_gemini_client", return_value=sentinel), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            events = [
                e
                async for e in gemini_service.generate_custom_workout_stream(
                    user_input="hi"
                )
            ]
        assert events[-1]["type"] == "workout"
        stream_call = sentinel.models.generate_content_stream.call_args
        assert stream_call.kwargs["model"] == "gemini-db-model"

    @pytest.mark.asyncio
    async def test_chat_uses_db_gemini(self):
        sentinel = MagicMock(name="db_genai_client")
        text_part = SimpleNamespace(function_call=None)
        chunk = SimpleNamespace(parts=[text_part], text="Hello!")
        fake_chat = MagicMock()
        fake_chat.send_message_stream = MagicMock(return_value=[chunk])
        sentinel.chats.create = MagicMock(return_value=fake_chat)
        with patch("services.gemini_service._get_db_gemini_client", return_value=sentinel), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            events = [
                e
                async for e in gemini_service.chat_with_coach("hello", [], {})
            ]
        assert events == [{"type": "text", "content": "Hello!"}]
        create_call = sentinel.chats.create.call_args
        assert create_call.kwargs["model"] == "gemini-db-model"

    def test_db_client_cached_by_key_hash(self):
        sentinel = MagicMock(name="sdk")
        with patch("services.gemini_service.genai.Client", return_value=sentinel) as client_cls:
            first = gemini_service._get_db_gemini_client("k1")
            second = gemini_service._get_db_gemini_client("k1")
            third = gemini_service._get_db_gemini_client("k2")
        assert first is second is sentinel
        assert third is not first or client_cls.call_count == 2


class TestOpenAITimeoutHonored:
    def test_resolver_builds_provider_with_configured_timeout(self, monkeypatch):
        monkeypatch.setenv("AI_PROVIDER", "openai_compatible")
        monkeypatch.setenv("AI_BASE_URL", "https://api.example.com/v1")
        monkeypatch.setenv("AI_API_KEY", "sk-env")
        monkeypatch.setenv("AI_MODEL", "llama3.1")
        monkeypatch.setenv("AI_TIMEOUT_SECONDS", "55")
        reset_settings_cache()
        reset_active_ai_provider()
        try:
            provider = gemini_service._get_openai_provider()
            assert provider is not None
            assert provider.timeout_seconds == 55.0
        finally:
            for name in ("AI_PROVIDER", "AI_BASE_URL", "AI_API_KEY", "AI_MODEL", "AI_TIMEOUT_SECONDS"):
                monkeypatch.delenv(name, raising=False)
            reset_settings_cache()
            reset_active_ai_provider()

    @pytest.mark.asyncio
    async def test_generate_uses_provider_timeout_not_gemini_default(self):
        provider = _mock_openai_provider(timeout_seconds=33.0)
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            await gemini_service.generate_custom_workout(user_input="hi")
        assert provider.generate_json.await_args.kwargs["timeout_seconds"] == 33.0

    @pytest.mark.asyncio
    async def test_chat_uses_provider_timeout_not_gemini_default(self):
        provider = _mock_openai_provider(timeout_seconds=33.0)
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            async for _ in gemini_service.chat_with_coach("hi", [], {}):
                pass
        assert provider.stream_chat.call_args.kwargs["timeout_seconds"] == 33.0


# ---------------------------------------------------------------------------
# AppSetting model
# ---------------------------------------------------------------------------

class TestAppSettingModel:
    def test_upsert_and_read(self):
        _put_row({"provider": "gemini"}, updated_by="admin-9")
        row_value = _get_row()
        assert row_value == {"provider": "gemini"}
        _put_row({"provider": "openai_compatible"}, updated_by="admin-9")
        assert _get_row() == {"provider": "openai_compatible"}

    def test_delete_row(self):
        _put_row({"provider": "gemini"})
        with get_db_session() as session:
            row = session.get(AppSetting, AI_SETTINGS_KEY)
            session.delete(row)
        assert _get_row() is None
        assert get_effective_ai_config().source == "env"


# ---------------------------------------------------------------------------
# Model discovery (POST /api/admin/ai-settings/models + list_ai_models)
# ---------------------------------------------------------------------------

class TestListAiModels:
    @pytest.mark.asyncio
    async def test_openai_compatible_lists_sorted_models(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "http://localhost:11434/v1/models"
            assert request.headers.get("authorization") == "Bearer dummy-token"
            return httpx.Response(
                200,
                json={"data": [{"id": "qwen2.5:7b"}, {"id": "llama3.1"}, {"id": "llama3.1"}]},
            )

        res = await ai_settings_service.list_ai_models(
            {
                "provider": "openai_compatible",
                "baseUrl": "http://localhost:11434/v1/",
                "model": "",
                "apiKey": "dummy-token",
            },
            transport=httpx.MockTransport(handler),
        )
        assert res == {"ok": True, "models": ["llama3.1", "qwen2.5:7b"], "error": None}

    @pytest.mark.asyncio
    async def test_openai_compatible_http_error(self):
        res = await ai_settings_service.list_ai_models(
            {"provider": "openai_compatible", "baseUrl": "https://api.example.com/v1", "apiKey": "bad"},
            transport=httpx.MockTransport(lambda req: httpx.Response(401, json={"error": "nope"})),
        )
        assert res["ok"] is False
        assert res["models"] == []
        assert "401" in res["error"]

    @pytest.mark.asyncio
    async def test_openai_compatible_invalid_url_skips_network(self):
        res = await ai_settings_service.list_ai_models(
            {"provider": "openai_compatible", "baseUrl": "ftp://invalid"}
        )
        assert res["ok"] is False
        assert res["models"] == []
        assert "http://" in res["error"]

    @pytest.mark.asyncio
    async def test_openai_compatible_timeout(self):
        def handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow")

        res = await ai_settings_service.list_ai_models(
            {"provider": "openai_compatible", "baseUrl": "http://localhost:11434/v1"},
            transport=httpx.MockTransport(handler),
        )
        assert res == {"ok": False, "models": [], "error": "Timed out fetching models from provider."}

    @pytest.mark.asyncio
    async def test_gemini_lists_generate_content_models(self):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers.get("x-goog-api-key") == "gem-dummy"
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-2.5-flash",
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/embedding-001",
                            "supportedGenerationMethods": ["embedContent"],
                        },
                    ]
                },
            )

        res = await ai_settings_service.list_ai_models(
            {"provider": "gemini", "apiKey": "gem-dummy"},
            transport=httpx.MockTransport(handler),
        )
        assert res == {"ok": True, "models": ["gemini-2.5-flash"], "error": None}

    @pytest.mark.asyncio
    async def test_gemini_missing_key_returns_error(self):
        res = await ai_settings_service.list_ai_models(
            {"provider": "gemini", "clearApiKey": True}
        )
        assert res["ok"] is False
        assert res["models"] == []
        assert "API key" in res["error"]

    @pytest.mark.asyncio
    async def test_admin_models_route_and_locked_403(self, admin_client, monkeypatch):
        with patch.object(
            ai_settings_service,
            "list_ai_models",
            new=AsyncMock(return_value={"ok": True, "models": ["llama3.1"], "error": None}),
        ):
            resp = await admin_client.post(
                "/api/admin/ai-settings/models",
                json={"provider": "openai_compatible", "baseUrl": "http://localhost:11434/v1"},
            )
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "models": ["llama3.1"], "error": None}

        monkeypatch.setenv("ALLOW_UI_AI_CONFIG", "false")
        reset_settings_cache()
        try:
            locked = await admin_client.post(
                "/api/admin/ai-settings/models",
                json={"provider": "openai_compatible", "baseUrl": "http://localhost:11434/v1"},
            )
            assert locked.status_code == 403
        finally:
            monkeypatch.delenv("ALLOW_UI_AI_CONFIG", raising=False)
            reset_settings_cache()


class TestNormalizeWorkoutPayload:
    def test_coerces_local_llm_quirks(self):
        raw = {
            "title": "Quick Burner",
            "markdownContent": ["## Warm-up", "- Jumping Jacks"],
            "coachNotes": ["Stay steady.", "Breathe."],
            "timerConfig": {
                "type": "for time",
                "durationMinutes": "20",
                "rounds": 4.0,
                "restSeconds": "not-a-number",
            },
        }
        normalized = gemini_service._normalize_workout_payload(raw)
        assert normalized["markdownContent"] == "## Warm-up\n- Jumping Jacks"
        assert normalized["coachNotes"] == "Stay steady.\nBreathe."
        assert normalized["timerConfig"]["type"] == "FOR_TIME"
        assert normalized["timerConfig"]["durationMinutes"] == 20
        assert normalized["timerConfig"]["rounds"] == 4
        assert normalized["timerConfig"]["restSeconds"] is None

    def test_missing_or_unknown_timer_defaults_to_for_time(self):
        normalized = gemini_service._normalize_workout_payload(
            {"title": "T", "markdownContent": "M", "timerConfig": {"type": "unknown"}}
        )
        assert normalized["timerConfig"] == {"type": "FOR_TIME"}

    def test_zero_or_negative_timer_fields_coerced_to_none(self):
        from models.workout import GeneratedWorkout

        raw = {
            "title": "Functional Engine Builder AMRAP",
            "markdownContent": "## Main\n- Row 500m",
            "timerConfig": {
                "type": "AMRAP",
                "durationMinutes": 20,
                "intervalSeconds": 0,
                "rounds": 0,
                "restSeconds": 0,
                "transitionSeconds": -5,
            },
        }
        normalized = gemini_service._normalize_workout_payload(raw)
        workout = GeneratedWorkout(**normalized)
        assert workout.timerConfig.durationMinutes == 20
        assert workout.timerConfig.intervalSeconds is None
        assert workout.timerConfig.rounds is None
        assert workout.timerConfig.restSeconds == 0
        assert workout.timerConfig.transitionSeconds is None

    @pytest.mark.asyncio
    async def test_invalid_payload_error_message_is_provider_agnostic(self):
        from services.ai_client import AIInvalidResponseError

        provider = _mock_openai_provider()
        provider.generate_json = AsyncMock(return_value="not json")
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            with pytest.raises(AIInvalidResponseError) as exc_info:
                await gemini_service.generate_custom_workout(user_input="hi")
        assert "AI provider" in str(exc_info.value)
        assert "Gemini" not in str(exc_info.value)

    def test_flattens_dict_markdown_content(self):
        raw = {
            "title": "EMOM Functional Hybrid",
            "markdownContent": {
                "warm-up": "## Warm-up\n- 5-min Bike Erg",
                "main-workout": "## Main Workout\n- EMOM 20",
                "cool-down": "Stretch for 5 min",
            },
            "timerConfig": {"type": "EMOM", "rounds": 20},
        }
        normalized = gemini_service._normalize_workout_payload(raw)
        assert "## Warm-up\n- 5-min Bike Erg" in normalized["markdownContent"]
        assert "## Main Workout\n- EMOM 20" in normalized["markdownContent"]
        assert "## Cool Down\nStretch for 5 min" in normalized["markdownContent"]
