---
title: Environment variables
description: Complete reference of every environment variable CrossPilot reads, matching backend/config.py.
---

All configuration comes from environment variables — the single source of truth is `backend/config.py`. Non-secret runtime flags are also exposed to the frontend via `GET /api/config`.

Boolean variables accept `1/true/yes/on` and `0/false/no/off`. Copy `.env.example` to `.env` to get started; `docker-compose.yml` loads it via `env_file`.

## Core

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | *(none)* | Required in production when `AUTH_MODE=local`. At least 32 characters; signs session tokens. Generate with `openssl rand -hex 32`. |
| `ENVIRONMENT` | `production` | `development` or `production`. `development` applies a fallback `SECRET_KEY` with a warning (dev/tests only). |
| `DATABASE_URL` | `sqlite:////data/crosspilot.db` | SQLAlchemy database URL. Use `postgresql+psycopg://...` for PostgreSQL (handled by `docker-compose.postgres.yml`). |
| `AUTO_MIGRATE` | `true` | Apply pending Alembic migrations at application start (FastAPI lifespan `run_migrations()`). Set `false` to manage migrations yourself (the test suite does). No-op for in-memory SQLite databases. The container image ships `AUTO_MIGRATE=false` — its CMD already runs `alembic upgrade head`. |
| `PORT` | `8000` | Port uvicorn binds to **inside** the container (`${PORT:-8000}` in the `Dockerfile` CMD). You rarely need to change it — publish a different host port with `CROSSPILOT_PORT` instead. |
| `CROSSPILOT_PORT` | `8000` | Host port published by `docker-compose.yml` (compose-only, maps to container port 8000). |
| `COMMIT_SHA` | *(none)* | Build/commit identifier reported by `GET /health` and `GET /healthz` (`"unknown"` when unset). Unset in the official image; set at runtime or in a custom build if you want a build identifier. |
| `TZ` | `UTC` | Container timezone — affects workout scheduling and week boundaries. |

## Auth & access

| Variable | Default | Description |
|---|---|---|
| `AUTH_MODE` | `local` | `local` = email/password accounts with JWT + refresh cookie. `none` = no login at all (single-user homelab; do not expose to the internet). |
| `ALLOW_INSECURE_SINGLE_USER` | `false` | Explicit opt-in required for `AUTH_MODE=none`: startup is refused in production without it (`AUTH_MODE=none` authenticates every request as a single admin user without credentials). Pair it with the loopback-only `docker-compose.homelab.yml`. |
| `ALLOW_REGISTRATION` | `true` | Allow new sign-ups. |
| `REQUIRE_INVITE_CODE` | `false` | Require an invite code at registration. |
| `INVITE_CODE` | *(none)* | The invite code checked when `REQUIRE_INVITE_CODE=true`. Legacy `BETA_CODE` is still accepted as a fallback. |
| `ADMIN_EMAIL` | *(none)* | When set, only a registration with this exact email is promoted to admin (unlocks `/api/admin` and the admin dashboard). Promotion happens at registration only, never on login. When unset, the first account created through the Setup Wizard becomes admin. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Access token lifetime. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Refresh token lifetime. |
| `COOKIE_SECURE` | `true` in production, `false` in development | Mark the auth cookie `Secure`. Defaults to `true` when `ENVIRONMENT=production`; set `COOKIE_SECURE=false` explicitly only while serving over plain HTTP. An explicit value always wins over the default. |

## Rate limits & tiers

| Variable | Default | Description |
|---|---|---|
| `ENABLE_RATE_LIMITS` | `false` | Enable weekly AI-generation quotas. Self-hosted default is off (unlimited). |
| `DEFAULT_USER_TIER` | *(auto)* | `free`, `premium` or `elite`. Defaults to `elite` when rate limits are off, `free` when they are on. |

## UI mode

| Variable | Default | Description |
|---|---|---|
| `SHOW_LANDING_PAGE` | `false` | Show the hosted SaaS landing page. Keep `false` for a personal instance. |
| `ALLOW_UI_AI_CONFIG` | `true` | Allow admins to edit AI provider settings from the admin dashboard. Set `false` to lock AI settings to environment variables. |

## AI provider

| Variable | Default | Description |
|---|---|---|
| `AI_PROVIDER` | `gemini` | `gemini` or `openai_compatible`. |
| `AI_ENCRYPTION_KEY` | *(none; falls back to `SECRET_KEY`)* | Optional dedicated key (at least 32 characters in production) used to encrypt the AI provider API key saved from the admin dashboard (`app_settings` row `ai_config`). When unset, a key is derived from `SECRET_KEY` so existing deployments keep working; a warning is logged once in production. Rotating either secret makes stored AI keys undecryptable — re-encrypt with `docker exec crosspilot python -m cli rotate-ai-key --from-key <previous-key>` (see [Authentication & security](/self-hosting/auth-and-security/)). |
| `GEMINI_API_KEY` | *(none)* | Required when `AI_PROVIDER=gemini`. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model id used when `AI_PROVIDER=gemini`. |
| `AI_BASE_URL` | *(none)* | OpenAI-compatible base URL, e.g. `http://host.docker.internal:11434/v1` (Ollama), `https://openrouter.ai/api/v1` (OpenRouter). |
| `AI_MODEL` | *(none)* | Model id for the OpenAI-compatible provider. |
| `AI_API_KEY` | *(none)* | API key for the OpenAI-compatible provider (optional for local Ollama). |
| `OPENAI_API_KEY` | *(none)* | Legacy alias read into settings; prefer `AI_API_KEY`. |
| `AI_TIMEOUT_SECONDS` | `20` | Request timeout for AI calls. |
| `AI_SUPPORTS_JSON_MODE` | `auto` | `auto`, `true` or `false`. Force `false` for endpoints that do not support structured/JSON output. |
| `AI_SUPPORTS_TOOLS` | `auto` | `auto`, `true` or `false`. Controls tool calling (Coach H workout updates). Force `false` for endpoints without tool support. |
| `CUSTOM_KNOWLEDGE_PATH` | `/data/custom_knowledge.md` | Optional markdown file (inside the persisted `/data` volume) appended to the AI system context. |

Precedence: an explicitly set AI variable above wins over AI settings saved in the admin dashboard; the stored admin settings only apply to fields the environment does not set. See [AI providers](/self-hosting/ai-providers/#precedence-env-vs-admin-settings).

## Serving (advanced)

| Variable | Default | Description |
|---|---|---|
| `ALLOWED_ORIGINS` | `http://localhost:5173` | Comma-separated CORS origins (mostly relevant for frontend development). A wildcard `*` is rejected at startup in production. |
| `PUBLIC_BASE_URL` | unset | Absolute origin of the running instance (e.g. `https://crosspilot.example.com`). Used to build absolute share URLs returned by `POST /api/workouts/share`; when unset, share URLs are relative (`/shared/{id}`) and the frontend resolves them against `window.location.origin`. Trailing whitespace and `/` are stripped; a non-empty value must start with `http://` or `https://`. |
| `STATIC_DIR` | `/app/static` | Directory containing the built frontend served by the backend container. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | Uvicorn `--forwarded-allow-ips` (container CMD). Peers on this list may set `X-Forwarded-For`/`X-Forwarded-Proto`; `request.client` (used by IP-based registration rate limiting) is then rewritten from the header. Set it to your reverse-proxy IP or CIDR (e.g. `172.16.0.0/12`) when the proxy reaches the container over a Docker bridge network. See [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/). |

## Data retention (issue #29)

Retention cleanup prunes expired/unbounded rows in bounded batches (never one unbounded `DELETE`). Run it on demand with `docker exec crosspilot python -m cli prune [--dry-run]` (cron-friendly); `ENABLE_STARTUP_RETENTION_CLEANUP=true` also runs one pass at startup. `0` disables a rule (rows are kept forever).

| Variable | Default | Description |
|---|---|---|
| `RETENTION_REFRESH_TOKENS_DAYS` | `7` | Delete refresh tokens expired or revoked for more than this many days. |
| `RETENTION_RATE_LIMIT_WINDOWS_DAYS` | `7` | Delete rate-limit windows whose `window_end` is older than this. |
| `RETENTION_REGENERATION_EVENTS_DAYS` | `90` | Delete generation/regeneration analytics events older than this. |
| `RETENTION_LEGACY_SHARES_DAYS` | `90` | Delete legacy orphan shares (`owner_id IS NULL`, created before ownership was recorded) older than this — the 90-day policy from the [security guide](/self-hosting/auth-and-security/#shared-workout-links). |
| `RETENTION_SHARED_WORKOUTS_DAYS` | `0` | Optional TTL for **owned** shares. `0` (default) keeps owned shares forever. |
| `RETENTION_BATCH_SIZE` | `500` | Rows per DELETE batch. |
| `ENABLE_STARTUP_RETENTION_CLEANUP` | `false` | Run one retention-cleanup pass at application startup (after migrations). Failures are logged and never block startup. |

## Compose-only variables

Used by the Docker Compose files rather than the app itself:

| Variable | Default | Used by |
|---|---|---|
| `POSTGRES_PASSWORD` | *(required)* | `docker-compose.postgres.yml` — no default, set it on the command line or in `.env`. |
| `POSTGRES_USER` | `crosspilot` | `docker-compose.postgres.yml`. |
| `POSTGRES_DB` | `crosspilot` | `docker-compose.postgres.yml`. |

See also: [Authentication & security](/self-hosting/auth-and-security/), [AI providers](/self-hosting/ai-providers/).
