"""DB-backed runtime AI settings (Phase 4).

Resolution order (``get_effective_ai_config()``), per field:

1. Explicitly set AI env vars (``AI_PROVIDER``, ``GEMINI_API_KEY`` /
   ``AI_API_KEY``, ``GEMINI_MODEL`` / ``AI_MODEL``, ``AI_BASE_URL``,
   ``AI_TIMEOUT_SECONDS``, tri-state flags) — an env-driven deployment
   (``.env`` next to the compose file) keeps working even when the admin
   dashboard or the setup wizard saved settings earlier.
2. ``app_settings["ai_config"]`` row (admin dashboard / setup wizard) —
   used for fields the env does not set explicitly, and only when
   ``ALLOW_UI_AI_CONFIG`` is enabled (self-hosted default).
3. Environment defaults (:class:`config.Settings`).

The stored API key is encrypted at rest with a deterministic Fernet key
derived from ``AI_ENCRYPTION_KEY`` when set, falling back explicitly to
``SECRET_KEY`` (SHA-256 -> urlsafe base64) so existing deployments keep
working without a dedicated key (issue #36). Plaintext keys are never
returned by any API response; only ``hasApiKey`` and a masked preview
(e.g. ``"sk-...1234"``).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

import httpx
from cryptography.fernet import Fernet, InvalidToken

from config import _DEV_FALLBACK_SECRET_KEY, get_settings
from db.models import AppSetting
from db.session import get_db_session
from services.ai_client import AITimeoutError
from services.providers.base import mask_api_key

logger = logging.getLogger(__name__)

AI_SETTINGS_KEY = "ai_config"

Provider = Literal["gemini", "openai_compatible"]
TriState = Literal["auto", "true", "false"]


@dataclass
class AiConfig:
    """Fully resolved runtime AI configuration."""

    provider: str
    base_url: str
    model: str
    api_key: str
    timeout_seconds: float
    supports_json_mode: str
    supports_tools: str
    source: Literal["database", "env"]


# ---------------------------------------------------------------------------
# Encryption helpers
# ---------------------------------------------------------------------------

def fernet_from_secret(secret: str) -> Fernet:
    """Derive a deterministic Fernet key from an arbitrary secret string.

    The derivation is SHA-256 -> urlsafe base64; it is shared by the runtime
    encryption path and the ``cli rotate-ai-key`` command so both agree.

    Args:
        secret: The raw secret (``AI_ENCRYPTION_KEY`` or ``SECRET_KEY``).

    Returns:
        A ``Fernet`` instance derived from the secret.
    """
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


# Log the SECRET_KEY fallback warning only once per process so request-heavy
# paths (encrypted key resolution on every chat call) do not spam the logs.
_ai_key_fallback_warned = False


def _fernet() -> Fernet:
    """Build a Fernet from AI_ENCRYPTION_KEY, falling back to SECRET_KEY.

    The key is deterministic so entries survive process restarts;
    ``AI_ENCRYPTION_KEY`` (>= 32 chars in production) is preferred and
    ``SECRET_KEY`` keeps pre-#36 deployments working. The fallback is logged
    once in production so operators know stored AI keys still depend on
    ``SECRET_KEY`` rotation.
    """
    global _ai_key_fallback_warned
    settings = get_settings()
    secret = settings.ai_encryption_key
    if secret:
        return fernet_from_secret(secret)

    secret = settings.secret_key or _DEV_FALLBACK_SECRET_KEY
    if not _ai_key_fallback_warned:
        _ai_key_fallback_warned = True
        if settings.environment == "production":
            logger.warning(
                "AI_ENCRYPTION_KEY is not set; encrypting stored AI provider "
                "keys with a key derived from SECRET_KEY (issue #36 "
                "fallback). Rotating SECRET_KEY will make stored AI keys "
                "undecryptable — set a dedicated AI_ENCRYPTION_KEY (>= 32 "
                "chars) and, if needed, re-encrypt with: "
                "python -m cli rotate-ai-key --from-key <old-SECRET_KEY>"
            )
        else:
            logger.debug(
                "AI_ENCRYPTION_KEY not set; using SECRET_KEY-derived Fernet "
                "key for stored AI provider keys (development fallback)."
            )
    return fernet_from_secret(secret)


def encrypt_api_key(api_key: str) -> str:
    """Encrypt an API key for storage in ``app_settings``."""
    return _fernet().encrypt(api_key.encode("utf-8")).decode("utf-8")


def decrypt_api_key(token: str) -> Optional[str]:
    """Decrypt a stored API key; returns None when undecryptable.

    An undecryptable entry (e.g. the encryption key rotated) is treated as
    "no key stored" so the operator is never locked out by a bad secret. A
    clear, actionable error is logged with the recovery options.
    """
    try:
        return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError) as error:
        logger.error(
            "Could not decrypt stored AI API key (%s). The AI encryption key "
            "(AI_ENCRYPTION_KEY or SECRET_KEY) probably changed. Restore the "
            "previous key and re-encrypt with: python -m cli rotate-ai-key "
            "--from-key <previous-key> — or simply re-save the provider API "
            "key in the Admin UI. Correlation detail: %s",
            type(error).__name__,
            error,
        )
        return None


# ---------------------------------------------------------------------------
# DB row access
# ---------------------------------------------------------------------------

def _load_ai_settings_row() -> Optional[Dict[str, Any]]:
    """Read the ``ai_config`` row, returning its value dict or None."""
    try:
        with get_db_session() as session:
            row = session.get(AppSetting, AI_SETTINGS_KEY)
            if row is None or not isinstance(row.value_json, dict):
                return None
            return dict(row.value_json)
    except Exception as error:  # noqa: BLE001 - missing table must not kill requests
        logger.warning("Could not load AI settings row: %s", error)
        return None


def _save_ai_settings_row(value: Dict[str, Any], updated_by: Optional[str]) -> None:
    """Upsert the ``ai_config`` row."""
    with get_db_session() as session:
        row = session.get(AppSetting, AI_SETTINGS_KEY)
        if row is None:
            row = AppSetting(key=AI_SETTINGS_KEY)
            session.add(row)
        row.value_json = value
        row.updated_at = datetime.now(timezone.utc)
        row.updated_by = updated_by or None
        session.commit()
    invalidate_ai_config_cache()


def _delete_ai_settings_row() -> None:
    """Remove the ``ai_config`` row (falls back to env defaults)."""
    with get_db_session() as session:
        row = session.get(AppSetting, AI_SETTINGS_KEY)
        if row is not None:
            session.delete(row)
            session.commit()
    invalidate_ai_config_cache()


# ---------------------------------------------------------------------------
# Effective config resolution
# ---------------------------------------------------------------------------

def _env_ai_config() -> AiConfig:
    """Build the environment-default AiConfig."""
    settings = get_settings()
    provider = settings.ai_provider
    if provider == "gemini":
        api_key = settings.ai_api_key or settings.gemini_api_key
        model = settings.ai_model or settings.gemini_model
    else:
        api_key = settings.ai_api_key or settings.openai_api_key
        model = settings.ai_model
    return AiConfig(
        provider=provider,
        base_url=settings.ai_base_url,
        model=model,
        api_key=api_key,
        timeout_seconds=settings.ai_timeout_seconds,
        supports_json_mode=settings.ai_supports_json_mode,
        supports_tools=settings.ai_supports_tools,
        source="env",
    )


def _db_field(value: Any) -> bool:
    """Whether a stored field is present enough to override the env value."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _env_explicit(*names: str) -> bool:
    """Whether any of the given env vars is set to a non-empty value.

    Used to implement the env-over-DB precedence: an operator who sets an AI
    variable in ``.env`` (next to the compose file) gets exactly that value,
    while unset variables keep falling back to the admin-stored settings.

    Args:
        names: Environment variable names to check.

    Returns:
        ``True`` when at least one variable is set to a non-blank value.
    """
    return any((os.getenv(name) or "").strip() for name in names)


def get_effective_ai_config() -> AiConfig:
    """Resolve the active AI configuration.

    Precedence, field by field (highest first): an explicitly set AI env var
    beats the stored ``ai_config`` row, which beats the env defaults. A
    stored row therefore never shadows an operator-managed ``.env`` key or
    model, while a UI-only deployment (no AI env vars set) keeps the
    admin-dashboard behavior of previous releases.

    Returns:
        AiConfig with ``source`` set to ``"database"`` or ``"env"``
        (``"database"`` when at least one stored field was applied).
    """
    settings = get_settings()
    config = _env_ai_config()
    if not settings.allow_ui_ai_config:
        return config

    stored = _load_ai_settings_row()
    if not stored:
        return config

    applied_db = False

    # Provider: an explicit AI_PROVIDER env var wins; otherwise the stored
    # row may switch the provider.
    stored_provider = stored.get("provider")
    if (
        not _env_explicit("AI_PROVIDER")
        and _db_field(stored_provider)
        and stored_provider in ("gemini", "openai_compatible")
    ):
        config.provider = stored_provider
        applied_db = True

    # Provider switch changes which env fallbacks apply for key/model, so
    # recompute env fallbacks against the (possibly DB-overridden) provider.
    # Provider-specific names only: a generic AI_API_KEY / AI_MODEL never
    # crosses providers (that would leak a Gemini key to a third-party
    # OpenAI-compatible endpoint, or vice versa).
    switched = config.provider != settings.ai_provider
    if switched:
        env_for_provider = _env_ai_config_for_provider(config.provider)
        config.model = env_for_provider.model
        config.api_key = env_for_provider.api_key

    if config.provider == "gemini":
        env_key = settings.gemini_api_key if switched else (settings.ai_api_key or settings.gemini_api_key)
        env_model = settings.gemini_model if switched else (settings.ai_model or settings.gemini_model)
        key_env_names: tuple[str, ...] = ("GEMINI_API_KEY",) if switched else ("AI_API_KEY", "GEMINI_API_KEY")
        model_env_names: tuple[str, ...] = ("GEMINI_MODEL",) if switched else ("AI_MODEL", "GEMINI_MODEL")
    else:
        env_key = settings.openai_api_key if switched else (settings.ai_api_key or settings.openai_api_key)
        env_model = "" if switched else settings.ai_model
        key_env_names = ("OPENAI_API_KEY",) if switched else ("AI_API_KEY", "OPENAI_API_KEY")
        model_env_names = () if switched else ("AI_MODEL",)

    # --- Base URL: explicit env wins, else the stored row. ---
    if _env_explicit("AI_BASE_URL"):
        config.base_url = settings.ai_base_url
    elif _db_field(stored.get("baseUrl")):
        config.base_url = stored["baseUrl"].strip()
        applied_db = True

    # --- Model: explicit env wins, else the stored row. ---
    if _env_explicit(*model_env_names):
        config.model = env_model
    elif _db_field(stored.get("model")):
        config.model = stored["model"].strip()
        applied_db = True

    # --- API key: explicit env wins (also over an explicit admin "clear
    # key" — to run keyless, unset the env var), else the stored row.
    if _env_explicit(*key_env_names):
        config.api_key = env_key
    else:
        encrypted = stored.get("api_key_encrypted")
        if isinstance(encrypted, str) and encrypted:
            decrypted = decrypt_api_key(encrypted)
            if decrypted:
                config.api_key = decrypted
                applied_db = True

        # An explicit admin "clear key" removes any stored key so a
        # blank-key setup does not silently fall back to it.
        if stored.get("api_key_cleared"):
            config.api_key = ""
            applied_db = True

    # --- Timeout: explicit env wins, else the stored row. ---
    if _env_explicit("AI_TIMEOUT_SECONDS"):
        config.timeout_seconds = settings.ai_timeout_seconds
    elif _db_field(stored.get("timeoutSeconds")):
        try:
            timeout = float(stored["timeoutSeconds"])
            if timeout > 0:
                config.timeout_seconds = timeout
                applied_db = True
        except (TypeError, ValueError):
            logger.warning("Ignoring invalid stored timeoutSeconds: %r", stored.get("timeoutSeconds"))

    # --- Tri-state flags: a hard env value (true/false) wins; "auto" is
    # "not set" and keeps falling back to the stored row.
    for flag_name, env_value, attr_name in (
        ("supportsJsonMode", settings.ai_supports_json_mode, "supports_json_mode"),
        ("supportsTools", settings.ai_supports_tools, "supports_tools"),
    ):
        if env_value in ("true", "false"):
            setattr(config, attr_name, env_value)
        else:
            value = stored.get(flag_name)
            if value in ("auto", "true", "false"):
                setattr(config, attr_name, value)
                applied_db = True

    config.source = "database" if applied_db else "env"
    return config


def _env_ai_config_for_provider(provider: str) -> AiConfig:
    """Env defaults computed for a specific provider (ignores stored rows).

    Strictly provider-specific: when the DB switches the provider, the other
    provider's generic ``AI_API_KEY`` / ``AI_MODEL`` env values are never
    copied across (that would leak a Gemini key to a third-party
    OpenAI-compatible endpoint, or vice versa).
    """
    settings = get_settings()
    if provider == "gemini":
        return AiConfig(
            provider=provider,
            base_url="",
            model=settings.gemini_model,
            api_key=settings.gemini_api_key,
            timeout_seconds=settings.ai_timeout_seconds,
            supports_json_mode=settings.ai_supports_json_mode,
            supports_tools=settings.ai_supports_tools,
            source="env",
        )
    return AiConfig(
        provider=provider,
        base_url=settings.ai_base_url,
        model="",
        api_key=settings.openai_api_key,
        timeout_seconds=settings.ai_timeout_seconds,
        supports_json_mode=settings.ai_supports_json_mode,
        supports_tools=settings.ai_supports_tools,
        source="env",
    )


# ---------------------------------------------------------------------------
# Effective-config cache (short-lived, thread-safe)
# ---------------------------------------------------------------------------

# The async request paths resolve the configuration through
# :func:`get_effective_ai_config_async`, which serves hits from this cache
# without touching SQLAlchemy. The cache is invalidated immediately whenever
# the ``ai_config`` row is saved or deleted, so admin changes apply on the
# very next request instead of after the TTL elapses.
AI_CONFIG_CACHE_TTL_SECONDS = 30.0

_ai_config_cache_lock = threading.Lock()
_ai_config_cache_entry: Optional[tuple[float, AiConfig]] = None


def invalidate_ai_config_cache() -> None:
    """Drop the cached effective AI configuration.

    Called whenever the ``ai_config`` row is written or deleted (admin
    save/reset) and from the test isolation fixtures, so a cache hit can
    never outlive the settings that produced it.
    """
    global _ai_config_cache_entry
    with _ai_config_cache_lock:
        _ai_config_cache_entry = None


def peek_ai_config_cache() -> Optional[AiConfig]:
    """Return the cached config when fresh, without any database access.

    Returns:
        The cached :class:`AiConfig`, or ``None`` on miss/expiry.
    """
    with _ai_config_cache_lock:
        entry = _ai_config_cache_entry
    if entry is None:
        return None
    expires_at, config = entry
    if time.monotonic() >= expires_at:
        return None
    return config


def store_ai_config_cache(config: AiConfig) -> None:
    """Store a freshly resolved config in the TTL cache."""
    global _ai_config_cache_entry
    with _ai_config_cache_lock:
        _ai_config_cache_entry = (
            time.monotonic() + AI_CONFIG_CACHE_TTL_SECONDS,
            config,
        )


async def get_effective_ai_config_async() -> AiConfig:
    """Resolve the active AI configuration without blocking the event loop.

    Cache hits return immediately without touching SQLAlchemy; misses offload
    the synchronous resolution to a worker thread and populate the cache.
    The cached entry is dropped by :func:`invalidate_ai_config_cache` on every
    ``save_ai_settings()`` / reset, so admin changes apply immediately.

    Returns:
        AiConfig with ``source`` set to ``"database"`` or ``"env"``.
    """
    cached = peek_ai_config_cache()
    if cached is not None:
        return cached
    config = await asyncio.to_thread(get_effective_ai_config)
    store_ai_config_cache(config)
    return config


# ---------------------------------------------------------------------------
# Active provider cache
# ---------------------------------------------------------------------------

_active_provider_cache: Optional[tuple[tuple, Any]] = None
_provider_cache_lock = threading.Lock()


def reset_active_ai_provider() -> None:
    """Drop the cached provider (and config cache) so the next call rebuilds."""
    global _active_provider_cache
    with _provider_cache_lock:
        _active_provider_cache = None
    invalidate_ai_config_cache()


def _provider_cache_key(config: AiConfig) -> tuple:
    """Fingerprint a config for provider instance caching.

    The API key is hashed so rotating the key always produces a fresh
    provider instance (never a stale cached client with the old key).
    """
    return (
        config.provider,
        config.base_url,
        config.model,
        hashlib.sha256((config.api_key or "").encode("utf-8")).hexdigest(),
        config.timeout_seconds,
        config.supports_json_mode,
        config.supports_tools,
    )


def _provider_for_config(config: AiConfig):
    """Build (or reuse) the provider instance for an already-resolved config.

    No database access: the caller supplies the resolved :class:`AiConfig`.
    The instance cache is keyed by the config fingerprint, so rotating the
    API key still yields a fresh provider (never a stale cached client with
    the old key).

    Args:
        config: Fully resolved runtime AI configuration.

    Returns:
        A ``BaseAIProvider`` instance matching the configuration.
    """
    global _active_provider_cache
    key = _provider_cache_key(config)
    with _provider_cache_lock:
        if _active_provider_cache is not None and _active_provider_cache[0] == key:
            return _active_provider_cache[1]

        if config.provider == "openai_compatible":
            from services.providers.openai_compatible_provider import (
                OpenAICompatibleProvider,
            )

            provider = OpenAICompatibleProvider(
                base_url=config.base_url,
                api_key=config.api_key,
                model=config.model,
                timeout_seconds=config.timeout_seconds,
                supports_json_mode=config.supports_json_mode,
                supports_tools=config.supports_tools,
            )
        else:
            from services.providers.gemini_provider import GeminiProvider

            provider = GeminiProvider(
                api_key=config.api_key,
                model=config.model,
                timeout_seconds=config.timeout_seconds,
            )
        _active_provider_cache = (key, provider)
        return provider


def get_active_ai_provider():
    """Build (or reuse) the provider instance for the effective config.

    Returns:
        A ``BaseAIProvider`` instance matching the active configuration.
    """
    config = get_effective_ai_config()
    return _provider_for_config(config)


# ---------------------------------------------------------------------------
# Settings view / persistence
# ---------------------------------------------------------------------------

def get_ai_settings_view() -> Dict[str, Any]:
    """Build the admin GET response payload (no plaintext secrets)."""
    config = get_effective_ai_config()
    has_key, preview = mask_api_key(config.api_key)
    return {
        "provider": config.provider,
        "baseUrl": config.base_url,
        "model": config.model,
        "hasApiKey": has_key,
        "apiKeyPreview": preview,
        "timeoutSeconds": config.timeout_seconds,
        "supportsJsonMode": config.supports_json_mode,
        "supportsTools": config.supports_tools,
        "source": config.source,
        "editable": get_settings().allow_ui_ai_config,
    }


def validate_ai_settings_payload(
    *,
    provider: str,
    base_url: str,
    model: str,
    timeout_seconds: float,
    supports_json_mode: str,
    supports_tools: str,
) -> Optional[str]:
    """Validate an admin AI-settings payload; returns an error message or None.

    Args:
        provider: ``gemini`` or ``openai_compatible``.
        base_url: Base URL (only meaningful for ``openai_compatible``).
        model: Model identifier (required for ``openai_compatible``).
        timeout_seconds: Request timeout (> 0).
        supports_json_mode / supports_tools: Tri-state flags.

    Returns:
        ``None`` when valid, otherwise a human-readable error message.
    """
    if provider not in ("gemini", "openai_compatible"):
        return "provider must be 'gemini' or 'openai_compatible'."
    if supports_json_mode not in ("auto", "true", "false"):
        return "supportsJsonMode must be 'auto', 'true' or 'false'."
    if supports_tools not in ("auto", "true", "false"):
        return "supportsTools must be 'auto', 'true' or 'false'."
    if timeout_seconds <= 0 or timeout_seconds > 600:
        return "timeoutSeconds must be between 1 and 600."
    if provider == "openai_compatible":
        url = (base_url or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return "baseUrl must start with http:// or https:// for openai_compatible."
        if not (model or "").strip():
            return "model is required for openai_compatible."
    return None


def save_ai_settings(payload: Dict[str, Any], admin_user_id: Optional[str]) -> Dict[str, Any]:
    """Persist admin AI settings and refresh the provider cache.

    Args:
        payload: Dict with provider/baseUrl/model/apiKey/clearApiKey/
            timeoutSeconds/supportsJsonMode/supportsTools.
        admin_user_id: ID of the admin performing the change.

    Returns:
        The refreshed settings view (same shape as ``get_ai_settings_view``).

    Raises:
        ValueError: On an invalid payload.
    """
    error = validate_ai_settings_payload(
        provider=payload.get("provider", ""),
        base_url=payload.get("baseUrl", "") or "",
        model=payload.get("model", "") or "",
        timeout_seconds=float(payload.get("timeoutSeconds") or 0),
        supports_json_mode=payload.get("supportsJsonMode", ""),
        supports_tools=payload.get("supportsTools", ""),
    )
    if error:
        raise ValueError(error)

    stored = _load_ai_settings_row() or {}
    stored["provider"] = payload["provider"]
    stored["baseUrl"] = (payload.get("baseUrl") or "").strip()
    stored["model"] = (payload.get("model") or "").strip()
    stored["timeoutSeconds"] = float(payload["timeoutSeconds"])
    stored["supportsJsonMode"] = payload["supportsJsonMode"]
    stored["supportsTools"] = payload["supportsTools"]

    api_key = payload.get("apiKey")
    if payload.get("clearApiKey"):
        stored.pop("api_key_encrypted", None)
        # Remember the explicit clear so env fallback keys are also ignored
        # at runtime until a new key is saved.
        stored["api_key_cleared"] = True
    elif isinstance(api_key, str) and api_key.strip():
        stored["api_key_encrypted"] = encrypt_api_key(api_key.strip())
        stored.pop("api_key_cleared", None)
    # else: keep the existing encrypted key untouched.

    _save_ai_settings_row(stored, admin_user_id)
    reset_active_ai_provider()
    return get_ai_settings_view()


# ---------------------------------------------------------------------------
# Connectivity test (admin "Test Connection")
# ---------------------------------------------------------------------------

async def test_ai_connection(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Run a minimal completion against the given (or stored) AI settings.

    Nothing is persisted. When ``apiKey`` is omitted, the stored encrypted
    key (if any) or the env key is used as fallback. ``clearApiKey: true``
    tests WITHOUT any stored/env key (proving a blank-key setup fails fast).
    Invalid payloads (bad provider, missing model/baseUrl for
    ``openai_compatible``) fail cleanly without touching the network.

    Args:
        payload: Same shape as the save payload.

    Returns:
        ``{ok, latencyMs, model, error}``.
    """
    started = time.monotonic()
    model = (payload.get("model") or "").strip()
    provider = payload.get("provider", "gemini")

    def _fail(message: str) -> Dict[str, Any]:
        return {
            "ok": False,
            "latencyMs": int((time.monotonic() - started) * 1000),
            "model": model,
            "error": message,
        }

    if provider not in ("gemini", "openai_compatible"):
        return _fail("provider must be 'gemini' or 'openai_compatible'.")

    if provider == "openai_compatible":
        base_url = (payload.get("baseUrl") or "").strip()
        if not (base_url.startswith("http://") or base_url.startswith("https://")):
            return _fail("baseUrl must start with http:// or https:// for openai_compatible.")
        if not model:
            return _fail("model is required for openai_compatible.")

    # Resolve fallback key/model from the effective config when not supplied.
    effective = get_effective_ai_config()
    if payload.get("clearApiKey"):
        # Explicit clear: test WITHOUT any stored/env key.
        api_key = ""
    elif payload.get("apiKey"):
        api_key = str(payload["apiKey"]).strip()
    else:
        api_key = effective.api_key if effective.provider == provider else ""
    timeout_seconds = min(float(payload.get("timeoutSeconds") or effective.timeout_seconds), 15.0)
    if provider == "gemini" and not model:
        model = effective.model if effective.provider == "gemini" else get_settings().gemini_model
    if not model:
        model = get_settings().gemini_model

    try:
        from services.providers.gemini_provider import GeminiProvider
        from services.providers.openai_compatible_provider import (
            OpenAICompatibleProvider,
        )

        if provider == "openai_compatible":
            test_provider = OpenAICompatibleProvider(
                base_url=base_url,
                api_key=api_key,
                model=model,
                timeout_seconds=timeout_seconds,
                supports_json_mode="false",
                supports_tools="false",
                retry_attempts=1,
            )
        else:
            test_provider = GeminiProvider(
                api_key=api_key,
                model=model,
                timeout_seconds=timeout_seconds,
            )
        await test_provider.health_ping(timeout_seconds=timeout_seconds)
        latency_ms = int((time.monotonic() - started) * 1000)
        return {"ok": True, "latencyMs": latency_ms, "model": model, "error": None}
    except Exception as error:  # noqa: BLE001 - any failure is a failed test
        latency_ms = int((time.monotonic() - started) * 1000)
        logger.warning("AI connection test failed: %s", error)
        message = str(error)
        if isinstance(error, AITimeoutError):
            message = "Connection timed out."
        return {
            "ok": False,
            "latencyMs": latency_ms,
            "model": model,
            "error": message or error.__class__.__name__,
        }


# ---------------------------------------------------------------------------
# Model discovery (SetupWizard / Admin "Fetch models")
# ---------------------------------------------------------------------------

def _resolve_probe_api_key(payload: Dict[str, Any], provider: str) -> str:
    """Resolve the API key for a non-persisted probe (test/model listing)."""
    if payload.get("clearApiKey"):
        return ""
    if payload.get("apiKey"):
        return str(payload["apiKey"]).strip()
    effective = get_effective_ai_config()
    return effective.api_key if effective.provider == provider else ""


async def list_ai_models(
    payload: Dict[str, Any],
    *,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> Dict[str, Any]:
    """Query the selected provider for available chat/generation models.

    Nothing is persisted. Returns ``{ok, models, error}``; errors never leak
    the API key.
    """
    provider = payload.get("provider", "gemini")
    if provider not in ("gemini", "openai_compatible"):
        return {"ok": False, "models": [], "error": "provider must be 'gemini' or 'openai_compatible'."}

    base_url = (payload.get("baseUrl") or "").strip().rstrip("/")
    if provider == "openai_compatible" and not (
        base_url.startswith("http://") or base_url.startswith("https://")
    ):
        return {
            "ok": False,
            "models": [],
            "error": "baseUrl must start with http:// or https:// for openai_compatible.",
        }

    api_key = _resolve_probe_api_key(payload, provider)
    if provider == "gemini" and not api_key:
        return {"ok": False, "models": [], "error": "API key is required to list Gemini models."}

    if provider == "openai_compatible":
        url = f"{base_url}/models"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    else:
        url = "https://generativelanguage.googleapis.com/v1beta/models"
        headers = {"x-goog-api-key": api_key}

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=5.0),
            transport=transport,
        ) as client:
            response = await client.get(url, headers=headers)
    except httpx.TimeoutException:
        return {"ok": False, "models": [], "error": "Timed out fetching models from provider."}
    except httpx.HTTPError as error:
        return {"ok": False, "models": [], "error": f"Connection failed: {type(error).__name__}"}

    if response.status_code >= 400:
        return {
            "ok": False,
            "models": [],
            "error": f"Provider returned HTTP {response.status_code}.",
        }

    try:
        body = response.json()
    except ValueError:
        return {"ok": False, "models": [], "error": "Provider returned malformed JSON."}

    models: List[str] = []
    if provider == "openai_compatible":
        raw_items = body.get("data") if isinstance(body, dict) else None
        if isinstance(raw_items, list):
            for item in raw_items:
                if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip():
                    models.append(item["id"].strip())
    else:
        raw_items = body.get("models") if isinstance(body, dict) else None
        if isinstance(raw_items, list):
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                methods = item.get("supportedGenerationMethods")
                if isinstance(methods, list) and "generateContent" not in methods:
                    continue
                name = item.get("name")
                if isinstance(name, str) and name.strip():
                    clean_name = name.strip().removeprefix("models/")
                    if clean_name:
                        models.append(clean_name)

    unique_sorted = sorted(set(models))
    return {"ok": True, "models": unique_sorted, "error": None}
