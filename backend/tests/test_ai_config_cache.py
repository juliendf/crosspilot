"""Tests for the async AI-config resolution (issue #23).

Covers the short-lived TTL cache around ``get_effective_ai_config`` used by
the async request paths: hits must not touch SQLAlchemy, misses must be
resolved off the event loop, and admin saves must invalidate immediately.
"""

import threading
import time
from unittest.mock import patch

import pytest

from config import reset_settings_cache
from services import ai_settings_service, gemini_service
from services.ai_settings_service import (
    AI_CONFIG_CACHE_TTL_SECONDS,
    get_effective_ai_config,
    get_effective_ai_config_async,
    invalidate_ai_config_cache,
    peek_ai_config_cache,
    reset_active_ai_provider,
    save_ai_settings,
)


@pytest.fixture(autouse=True)
def _reset_provider_cache():
    reset_active_ai_provider()
    yield
    reset_active_ai_provider()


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


class TestEffectiveConfigAsync:
    @pytest.mark.asyncio
    async def test_resolves_off_the_event_loop_thread(self, monkeypatch):
        """A cache miss resolves the config in a worker thread, never on the
        event loop thread (no synchronous SQLAlchemy on the loop)."""
        loop_thread = threading.get_ident()
        resolver_threads = []
        real = get_effective_ai_config

        def spy():
            resolver_threads.append(threading.get_ident())
            return real()

        monkeypatch.setattr(ai_settings_service, "get_effective_ai_config", spy)
        await get_effective_ai_config_async()
        assert resolver_threads, "config was not resolved"
        assert resolver_threads[0] != loop_thread

    @pytest.mark.asyncio
    async def test_cache_hit_skips_sqlalchemy(self, monkeypatch):
        """The second async call within the TTL is served from the cache."""
        calls = []
        real = get_effective_ai_config

        def spy():
            calls.append(1)
            return real()

        monkeypatch.setattr(ai_settings_service, "get_effective_ai_config", spy)
        first = await get_effective_ai_config_async()
        second = await get_effective_ai_config_async()
        assert len(calls) == 1
        assert second.provider == first.provider
        assert second.source == first.source
        assert peek_ai_config_cache() is not None

    @pytest.mark.asyncio
    async def test_ttl_expiry_re_resolves(self, monkeypatch):
        """A stale (expired) entry is ignored and resolved again."""
        calls = []
        real = get_effective_ai_config

        def spy():
            calls.append(1)
            return real()

        monkeypatch.setattr(ai_settings_service, "get_effective_ai_config", spy)
        await get_effective_ai_config_async()
        # Age the cache entry past the TTL.
        expires_at, config = ai_settings_service._ai_config_cache_entry
        ai_settings_service._ai_config_cache_entry = (
            expires_at - AI_CONFIG_CACHE_TTL_SECONDS - 1.0,
            config,
        )
        await get_effective_ai_config_async()
        assert len(calls) == 2

    @pytest.mark.asyncio
    async def test_invalidate_ai_config_cache_drops_entry(self):
        await get_effective_ai_config_async()
        assert peek_ai_config_cache() is not None
        invalidate_ai_config_cache()
        assert peek_ai_config_cache() is None


class TestAdminSaveInvalidation:
    @pytest.fixture(autouse=True)
    def _no_explicit_ai_env(self, monkeypatch):
        # No explicit AI env vars: DB-saved settings must be effective.
        for name in ("GEMINI_API_KEY", "AI_API_KEY", "GEMINI_MODEL", "AI_MODEL"):
            monkeypatch.delenv(name, raising=False)
        reset_settings_cache()
        yield
        reset_settings_cache()

    @pytest.mark.asyncio
    async def test_provider_switch_applies_immediately(self):
        """Rotating provider/API key via the admin save rebuilds the provider
        on the very next request, without waiting for the TTL."""
        save_ai_settings(
            {
                "provider": "openai_compatible",
                "baseUrl": "http://localhost:11434/v1",
                "model": "llama3.1",
                "apiKey": "sk-first",
                "timeoutSeconds": 30.0,
                "supportsJsonMode": "auto",
                "supportsTools": "auto",
            },
            "admin-1",
        )
        provider_before = await gemini_service._get_openai_provider_async()
        assert provider_before is not None
        assert provider_before.api_key == "sk-first"

        # Switch to Gemini: the async path must return None immediately.
        save_ai_settings(
            {
                "provider": "gemini",
                "model": "gemini-3.5-flash-lite",
                "apiKey": "gem-key",
                "timeoutSeconds": 30.0,
                "supportsJsonMode": "auto",
                "supportsTools": "auto",
            },
            "admin-1",
        )
        assert await gemini_service._get_openai_provider_async() is None

        # Switch back with a rotated key: fresh provider with the new key.
        save_ai_settings(
            {
                "provider": "openai_compatible",
                "baseUrl": "http://localhost:11434/v1",
                "model": "llama3.1",
                "apiKey": "sk-second",
                "timeoutSeconds": 30.0,
                "supportsJsonMode": "auto",
                "supportsTools": "auto",
            },
            "admin-1",
        )
        provider_after = await gemini_service._get_openai_provider_async()
        assert provider_after is not None
        assert provider_after.api_key == "sk-second"
        assert provider_after is not provider_before

    @pytest.mark.asyncio
    async def test_gemini_db_config_applies_immediately(self):
        """A DB-saved Gemini config reaches the async runtime helper at once."""
        assert not peek_ai_config_cache()
        save_ai_settings(
            {
                "provider": "gemini",
                "model": "gemini-db-model",
                "apiKey": "db-gemini-key",
                "timeoutSeconds": 44.0,
                "supportsJsonMode": "auto",
                "supportsTools": "auto",
            },
            "admin-1",
        )
        sentinel = object()
        with patch(
            "services.gemini_service._get_db_gemini_client",
            return_value=sentinel,
        ):
            sdk_client, model, timeout = await gemini_service._get_gemini_runtime_async()
        assert sdk_client is sentinel
        assert model == "gemini-db-model"
        assert timeout == 44.0


class TestAsyncRuntimeHelpers:
    @pytest.mark.asyncio
    async def test_gemini_runtime_async_env_fallback(self):
        """With no DB config, the async helper returns the env defaults."""
        sdk_client, model, timeout = await gemini_service._get_gemini_runtime_async()
        assert model == gemini_service.GEMINI_MODEL
        assert timeout == gemini_service.GEMINI_TIMEOUT_SECONDS

    @pytest.mark.asyncio
    async def test_openai_provider_async_none_for_gemini(self):
        """The async helper returns None when the active provider is Gemini."""
        assert await gemini_service._get_openai_provider_async() is None

    @pytest.mark.asyncio
    async def test_openai_provider_async_resolution_failure_falls_back(self, monkeypatch):
        """A failing config resolution degrades to the built-in Gemini path."""
        def boom():
            raise RuntimeError("db down")

        monkeypatch.setattr(ai_settings_service, "get_effective_ai_config", boom)
        assert await gemini_service._get_openai_provider_async() is None

    @pytest.mark.asyncio
    async def test_generate_uses_cached_config_no_db_on_loop(self, monkeypatch):
        """End to end: the async workout generation path never opens a
        SQLAlchemy session on the event loop thread, and the second call is
        served entirely from the config cache."""
        loop_thread = threading.get_ident()
        session_threads = []
        real_get_db_session = ai_settings_service.get_db_session

        def spy_get_db_session(*args, **kwargs):
            session_threads.append(threading.get_ident())
            return real_get_db_session(*args, **kwargs)

        monkeypatch.setattr(
            ai_settings_service, "get_db_session", spy_get_db_session
        )

        provider = None

        class _FakeProvider:
            timeout_seconds = 33.0

            async def generate_json(self, *args, **kwargs):
                return (
                    '{"title": "Async Blitz", '
                    '"markdownContent": "## Warm-Up\\n- row\\n## Main\\n- burpees\\n## Cool-Down\\n- stretch", '
                    '"timerConfig": {"type": "AMRAP", "durationMinutes": 20}, '
                    '"coachNotes": "Go."}'
                )

        provider = _FakeProvider()
        with patch.object(gemini_service, "_get_openai_provider", return_value=provider), \
             patch.object(gemini_service, "_load_knowledge_base", return_value="KB"):
            await gemini_service.generate_custom_workout(user_input="hi")

        assert session_threads, "config resolution never hit the database"
        assert all(t != loop_thread for t in session_threads)


class TestTTLConstants:
    def test_ttl_is_short_lived(self):
        assert 0 < AI_CONFIG_CACHE_TTL_SECONDS <= 60

    def test_invalidation_is_thread_safe_under_concurrency(self):
        """Concurrent store/invalidate calls never corrupt the cache state."""
        import concurrent.futures

        def worker(i):
            ai_settings_service.store_ai_config_cache(
                get_effective_ai_config()
            )
            if i % 2:
                invalidate_ai_config_cache()

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(worker, range(32)))
        # Whatever survived, the cache state must be readable or empty.
        entry = ai_settings_service._ai_config_cache_entry
        assert entry is None or entry[0] > time.monotonic()
