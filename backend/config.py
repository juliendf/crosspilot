"""
Centralized application configuration (Phase 0 of the self-hosting migration).

All runtime configuration is read from environment variables into a typed
`Settings` model. Non-secret runtime flags are exposed to the frontend via
`GET /api/config` (see `api/routes/config.py`) — never bake runtime behavior
into build-time `VITE_*` env vars.

Usage:
    from config import get_settings

    settings = get_settings()

The settings object is cached with `@lru_cache`; tests can invalidate it with
`reset_settings_cache()` after mutating `os.environ`.
"""

import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Literal, Optional

from pydantic import BaseModel

logger = logging.getLogger(__name__)

# `frontend/package.json` is the single source of truth for the project version.
# In the repo the backend runs from `backend/`; in the container the Dockerfile
# copies the frontend manifest to `/app/frontend/package.json`. A test in
# `tests/test_release_versions.py` enforces that this value matches the newest
# `docs/CHANGELOG.md` section and the release tag check.
_VERSION_FALLBACK = "0.0.0"
_VERSION_CANDIDATES = (
    Path(__file__).resolve().parent.parent / "frontend" / "package.json",
    Path(__file__).resolve().parent / "frontend" / "package.json",
)


def read_project_version(candidates: Iterable[Path] = _VERSION_CANDIDATES) -> str:
    """Read the project version from the frontend package manifest.

    Args:
        candidates: Manifest paths to try in order; the first readable file with a
            string ``version`` field wins.

    Returns:
        The ``version`` string, or ``"0.0.0"`` when no manifest is found.
    """
    for candidate in candidates:
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        version = data.get("version")
        if isinstance(version, str) and version.strip():
            return version.strip()
    logger.warning("Project version manifest not found; reporting %s", _VERSION_FALLBACK)
    return _VERSION_FALLBACK


APP_VERSION = read_project_version()

# Deterministic fallback secret used ONLY in development/pytest so tests and
# local dev servers keep working without a configured SECRET_KEY.
_DEV_FALLBACK_SECRET_KEY = "crosspilot-dev-secret-key-change-me-0123456789"


def _get_bool(name: str, default: bool) -> bool:
    """Read a boolean env var accepting common truthy/falsy spellings.

    Args:
        name: Environment variable name.
        default: Value used when the variable is unset or empty.

    Returns:
        Parsed boolean value.

    Raises:
        ValueError: If the value is not a recognized boolean spelling.
    """
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    if raw.lower() in ("1", "true", "yes", "on"):
        return True
    if raw.lower() in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"Invalid boolean for {name}: {raw!r}")


def _get_int(name: str, default: int) -> int:
    """Read an integer env var with a default fallback.

    Args:
        name: Environment variable name.
        default: Value used when the variable is unset or empty.

    Returns:
        Parsed integer value.

    Raises:
        ValueError: If the value is not a valid integer.
    """
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    return int(raw)


def _get_float(name: str, default: float) -> float:
    """Read a float env var with a default fallback.

    Args:
        name: Environment variable name.
        default: Value used when the variable is unset or empty.

    Returns:
        Parsed float value.

    Raises:
        ValueError: If the value is not a valid float.
    """
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    return float(raw)


def _get_choice(
    name: str,
    default: str,
    choices: tuple[str, ...],
) -> str:
    """Read an enum-like env var restricted to a fixed set of values.

    Args:
        name: Environment variable name.
        default: Value used when the variable is unset or empty.
        choices: Allowed values.

    Returns:
        The validated string value.

    Raises:
        ValueError: If the value is not one of `choices`.
    """
    raw = os.getenv(name, "").strip()
    value = raw or default
    if value not in choices:
        raise ValueError(f"Invalid value for {name}: {raw!r} (allowed: {choices})")
    return value


def _get_optional_secret(name: str) -> Optional[str]:
    """Read a secret env var, stripping whitespace; empty/unset becomes None.

    Args:
        name: Environment variable name.

    Returns:
        The trimmed value, or ``None`` when unset or empty.
    """
    value = os.getenv(name, "").strip()
    return value or None


def _get_public_base_url(raw: str) -> Optional[str]:
    """Normalize the PUBLIC_BASE_URL env var into an absolute base URL or None.

    Args:
        raw: Raw environment value (may be unset or empty).

    Returns:
        The URL without surrounding whitespace or a trailing ``/``; ``None``
        when the value is empty or unset.

    Raises:
        ValueError: If a non-empty value does not start with ``http://`` or
            ``https://``.
    """
    value = raw.strip()
    if not value:
        return None
    if not (value.startswith("http://") or value.startswith("https://")):
        raise ValueError(
            f"Invalid PUBLIC_BASE_URL: {raw!r} (must start with http:// or https://)"
        )
    return value.rstrip("/")


class Settings(BaseModel):
    """Typed application settings loaded from environment variables.

    Field defaults match the self-hosted profile from the migration spec
    (Section 2 env matrix). Hosted SaaS overrides everything via env vars.
    """

    # --- Core / deployment ---
    environment: Literal["development", "production"] = "production"
    database_url: str = "sqlite:////data/crosspilot.db"
    secret_key: str = ""
    auth_mode: Literal["local", "none"] = "local"

    # --- Access gating ---
    allow_registration: bool = True
    allow_insecure_single_user: bool = False
    require_invite_code: bool = False
    invite_code: str = ""
    beta_code: str = ""
    admin_email: str = ""

    # --- Rate limits / tiers ---
    enable_rate_limits: bool = False
    default_user_tier: Literal["free", "premium", "elite", ""] = ""

    # --- UI mode ---
    show_landing_page: bool = False

    # --- Auth tokens ---
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30
    # Field default kept False for direct instantiation (tests); from_env()
    # derives the real default from ENVIRONMENT (see cookie_secure_default).
    cookie_secure: bool = False

    # --- AI provider ---
    # Optional dedicated encryption key for stored AI provider keys
    # (app_settings.ai_config). Falls back to SECRET_KEY when unset so
    # existing deployments keep working; issue #36 separates the two secrets.
    ai_encryption_key: Optional[str] = None
    ai_provider: Literal["gemini", "openai_compatible"] = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str = ""
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    ai_timeout_seconds: float = 20.0
    ai_supports_json_mode: Literal["auto", "true", "false"] = "auto"
    ai_supports_tools: Literal["auto", "true", "false"] = "auto"
    allow_ui_ai_config: bool = True

    # --- Data retention (issue #29) ---
    # Days after which cleanup deletes expired/revoked rows. 0 disables the
    # rule (rows are kept forever). `retention_shared_workouts_days` applies
    # to *owned* shares only (0 = keep owned shares, the self-hosted default);
    # legacy orphan shares always follow `retention_legacy_shares_days`.
    retention_refresh_tokens_days: int = 7
    retention_rate_limit_windows_days: int = 7
    retention_regeneration_events_days: int = 90
    retention_legacy_shares_days: int = 90
    retention_shared_workouts_days: int = 0
    retention_batch_size: int = 500
    # Off by default: startup is the wrong place for a potentially long
    # cleanup on a busy database. Run `python -m cli prune` from cron instead.
    enable_startup_retention_cleanup: bool = False

    # --- Serving / misc ---
    allowed_origins: str = "http://localhost:5173"
    public_base_url: Optional[str] = None
    static_dir: str = "/app/static"
    tz: str = "UTC"
    custom_knowledge_path: str = "/data/custom_knowledge.md"

    @classmethod
    def from_env(cls) -> "Settings":
        """Build a Settings instance from the current environment.

        Returns:
            Settings populated from environment variables with spec defaults.

        Raises:
            ValueError: On malformed or disallowed env values, including a
                wildcard ``*`` in ``ALLOWED_ORIGINS`` in production.
        """
        environment = _get_choice(
            "ENVIRONMENT", "production", ("development", "production")
        )
        settings = cls(
            environment=environment,
            database_url=os.getenv("DATABASE_URL", "sqlite:////data/crosspilot.db"),
            secret_key=os.getenv("SECRET_KEY", ""),
            auth_mode=_get_choice("AUTH_MODE", "local", ("local", "none")),
            allow_insecure_single_user=_get_bool("ALLOW_INSECURE_SINGLE_USER", False),
            allow_registration=_get_bool("ALLOW_REGISTRATION", True),
            require_invite_code=_get_bool("REQUIRE_INVITE_CODE", False),
            invite_code=os.getenv("INVITE_CODE", ""),
            beta_code=os.getenv("BETA_CODE", ""),
            admin_email=os.getenv("ADMIN_EMAIL", ""),
            enable_rate_limits=_get_bool("ENABLE_RATE_LIMITS", False),
            default_user_tier=_get_choice(
                "DEFAULT_USER_TIER", "", ("free", "premium", "elite", "")
            ),
            show_landing_page=_get_bool("SHOW_LANDING_PAGE", False),
            access_token_expire_minutes=_get_int("ACCESS_TOKEN_EXPIRE_MINUTES", 60),
            refresh_token_expire_days=_get_int("REFRESH_TOKEN_EXPIRE_DAYS", 30),
            # Secure-by-default: cookies are marked Secure in production (an
            # HTTPS deployment) unless COOKIE_SECURE is explicitly set, so an
            # operator who forgets the flag behind TLS is still safe. Local
            # development (ENVIRONMENT=development) defaults to False because
            # plain-HTTP browsers refuse to send Secure cookies.
            cookie_secure=_get_bool(
                "COOKIE_SECURE", environment == "production"
            ),
            ai_provider=_get_choice(
                "AI_PROVIDER", "gemini", ("gemini", "openai_compatible")
            ),
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            openai_api_key=os.getenv("OPENAI_API_KEY", ""),
            ai_base_url=os.getenv("AI_BASE_URL", ""),
            ai_api_key=os.getenv("AI_API_KEY", ""),
            ai_model=os.getenv("AI_MODEL", ""),
            ai_timeout_seconds=_get_float("AI_TIMEOUT_SECONDS", 20.0),
            ai_supports_json_mode=_get_choice(
                "AI_SUPPORTS_JSON_MODE", "auto", ("auto", "true", "false")
            ),
            ai_supports_tools=_get_choice(
                "AI_SUPPORTS_TOOLS", "auto", ("auto", "true", "false")
            ),
            allow_ui_ai_config=_get_bool("ALLOW_UI_AI_CONFIG", True),
            ai_encryption_key=_get_optional_secret("AI_ENCRYPTION_KEY"),
            retention_refresh_tokens_days=_get_int(
                "RETENTION_REFRESH_TOKENS_DAYS", 7
            ),
            retention_rate_limit_windows_days=_get_int(
                "RETENTION_RATE_LIMIT_WINDOWS_DAYS", 7
            ),
            retention_regeneration_events_days=_get_int(
                "RETENTION_REGENERATION_EVENTS_DAYS", 90
            ),
            retention_legacy_shares_days=_get_int(
                "RETENTION_LEGACY_SHARES_DAYS", 90
            ),
            retention_shared_workouts_days=_get_int(
                "RETENTION_SHARED_WORKOUTS_DAYS", 0
            ),
            retention_batch_size=_get_int("RETENTION_BATCH_SIZE", 500),
            enable_startup_retention_cleanup=_get_bool(
                "ENABLE_STARTUP_RETENTION_CLEANUP", False
            ),
            allowed_origins=os.getenv("ALLOWED_ORIGINS", "http://localhost:5173"),
            public_base_url=_get_public_base_url(os.getenv("PUBLIC_BASE_URL", "")),
            static_dir=os.getenv("STATIC_DIR", "/app/static"),
            tz=os.getenv("TZ", "UTC"),
            custom_knowledge_path=os.getenv(
                "CUSTOM_KNOWLEDGE_PATH", "/data/custom_knowledge.md"
            ),
        )
        settings._validate_allowed_origins()
        settings._validate_retention()
        settings._validate_ai_encryption_key()
        return settings

    def _validate_allowed_origins(self) -> None:
        """Reject a wildcard ``*`` CORS origin in production.

        ``allow_credentials=True`` plus a wildcard origin would let any site
        make credentialed cross-origin calls to the API. Development keeps the
        wildcard allowed (it is convenient for local tooling); production
        must list explicit origins.

        Raises:
            ValueError: In production when ``*`` appears as an origin entry.
        """
        if self.environment != "production":
            return
        if "*" in self.allowed_origins_list:
            raise ValueError(
                "ALLOWED_ORIGINS must not contain '*' in production. List "
                "explicit origins, e.g. ALLOWED_ORIGINS=https://crosspilot.example.com"
            )

    def _validate_ai_encryption_key(self) -> None:
        """Require a full-strength AI_ENCRYPTION_KEY in production.

        The AI encryption key protects stored provider API keys; a weak value
        would undo the key-separation work of issue #36. Like SECRET_KEY, it
        must be at least 32 characters when set in production. Development has
        no minimum so tests and local runs stay friction-free.

        Raises:
            ValueError: In production when AI_ENCRYPTION_KEY is set but
                shorter than 32 characters.
        """
        if self.environment != "production" or self.ai_encryption_key is None:
            return
        if len(self.ai_encryption_key) < 32:
            raise ValueError(
                "AI_ENCRYPTION_KEY must be at least 32 characters in production. "
                'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )

    def _validate_retention(self) -> None:
        """Reject nonsensical retention settings.

        A negative ``RETENTION_*_DAYS`` would silently disable a rule (rows
        grow unbounded) and ``RETENTION_BATCH_SIZE < 1`` would abort every
        cleanup pass, so both are rejected at startup with a clear message.

        Raises:
            ValueError: When a retention day window is negative or the batch
                size is not a positive integer.
        """
        for field_name in (
            "retention_refresh_tokens_days",
            "retention_rate_limit_windows_days",
            "retention_regeneration_events_days",
            "retention_legacy_shares_days",
            "retention_shared_workouts_days",
        ):
            if getattr(self, field_name) < 0:
                raise ValueError(
                    f"{field_name} must be >= 0 (0 disables the rule), got "
                    f"{getattr(self, field_name)}"
                )
        if self.retention_batch_size < 1:
            raise ValueError(
                "RETENTION_BATCH_SIZE must be >= 1, got "
                f"{self.retention_batch_size}"
            )

    @property
    def allowed_origins_list(self) -> list[str]:
        """Parse the comma-separated ALLOWED_ORIGINS env var into a list.

        Returns:
            List of trimmed, non-empty CORS origins.
        """
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def effective_invite_code(self) -> str:
        """Return the invite code, falling back to the legacy BETA_CODE.

        Returns:
            INVITE_CODE when set, otherwise BETA_CODE, otherwise "".
        """
        return self.invite_code or self.beta_code

    @property
    def effective_default_tier(self) -> Literal["free", "premium", "elite"]:
        """Resolve the default tier assigned on registration.

        Returns:
            DEFAULT_USER_TIER when explicitly set; otherwise "elite" when rate
            limits are off (self-hosted) and "free" when they are on (SaaS).
        """
        if self.default_user_tier:
            return self.default_user_tier  # type: ignore[return-value]
        return "elite" if not self.enable_rate_limits else "free"

    def validate_startup(self) -> None:
        """Validate settings required for a safe production start.

        Raises:
            RuntimeError: In production with AUTH_MODE=local when SECRET_KEY is
                missing or shorter than 32 characters. Also in production with
                AUTH_MODE=none unless ALLOW_INSECURE_SINGLE_USER=true was set
                explicitly (an unauthenticated admin API must never be exposed
                to production traffic by accident). In development (and
                therefore in pytest, which runs with ENVIRONMENT=development) a
                deterministic fallback key is applied with a warning instead so
                local runs and the test suite keep working.
        """
        secret_ok = bool(self.secret_key) and len(self.secret_key) >= 32
        if self.auth_mode == "local" and not secret_ok:
            if self.environment == "production":
                logger.error(
                    "SECRET_KEY must be set to at least 32 characters in production "
                    'when AUTH_MODE=local. Generate one with: python -c '
                    '"import secrets; print(secrets.token_urlsafe(48))"'
                )
                raise RuntimeError(
                    "Invalid configuration: SECRET_KEY is required (>= 32 chars) in "
                    "production when AUTH_MODE=local."
                )

            self.secret_key = _DEV_FALLBACK_SECRET_KEY
            logger.warning(
                "SECRET_KEY is missing or too short; using a deterministic "
                "development-only fallback. Never use this in production."
            )

        # AUTH_MODE=none guardrails (issue #30): an unauthenticated admin API
        # requires an explicit operator opt-in and is refused in production
        # without it. Do not try to infer network exposure here — make the
        # operator acknowledge it with ALLOW_INSECURE_SINGLE_USER=true.
        if self.auth_mode != "none":
            return

        if not self.allow_insecure_single_user:
            if self.environment == "production":
                logger.error(
                    "AUTH_MODE=none authenticates every request as a single "
                    "admin user without any credentials. Refusing to start in "
                    "production without ALLOW_INSECURE_SINGLE_USER=true. For a "
                    "trusted homelab LAN, set ALLOW_INSECURE_SINGLE_USER=true "
                    "and bind the published port to 127.0.0.1 (see "
                    "docker-compose.homelab.yml); otherwise use AUTH_MODE=local."
                )
                raise RuntimeError(
                    "Invalid configuration: AUTH_MODE=none requires "
                    "ALLOW_INSECURE_SINGLE_USER=true in production (or switch "
                    "to AUTH_MODE=local)."
                )
            logger.warning(
                "AUTH_MODE=none without ALLOW_INSECURE_SINGLE_USER=true: "
                "allowed in development only; this configuration is rejected "
                "at startup in production."
            )
            return

        logger.warning(
            "AUTH_MODE=none (ALLOW_INSECURE_SINGLE_USER=true): every request "
            "is authenticated as the single admin user WITHOUT credentials. "
            "Bind the published port to 127.0.0.1 (see "
            "docker-compose.homelab.yml) and never expose this deployment to "
            "the internet."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached Settings instance built from the environment.

    Returns:
        The process-wide Settings singleton.
    """
    settings = Settings.from_env()
    settings.validate_startup()
    return settings


def reset_settings_cache() -> None:
    """Invalidate the cached settings (used by tests after env changes)."""
    get_settings.cache_clear()
