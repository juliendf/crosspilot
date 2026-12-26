# CrossPilot

AI-powered Hyrox and CrossFit hybrid training in a single Docker container. Self-hosted, with your choice of AI backend.

Pre-1.0 alpha · AGPL-3.0 · Docker (self-hosted)

[Documentation](https://crosspilot.julien.cloud/) · [Latest release](https://github.com/juliendf/crosspilot/releases/latest) · [Quickstart](https://crosspilot.julien.cloud/start/quickstart/) · [Guide](https://crosspilot.julien.cloud/start/why/)

![CrossPilot workout screen with a generated session, smart timer and Coach H chat](site/public/shots/hero-workout.png)

CrossPilot generates Hyrox and CrossFit sessions from 16 presets around your fitness level, intensity and equipment, paces them with a smart timer (FOR_TIME, AMRAP, EMOM, TABATA), coaches you through them in a streaming chat (Coach H, with in-place workout edits), and builds adaptive multi-week training plans.

## What it is

- Self-hosted: one Docker image runs the FastAPI backend and serves the React frontend. SQLite by default, PostgreSQL optional.
- Provider-agnostic: Gemini by default, or any OpenAI-compatible endpoint — OpenAI, OpenRouter, Ollama, LM Studio.
- Local-first: no telemetry; your data stays in `./data/crosspilot.db` (or your PostgreSQL) and AI requests go only to the provider you configure.

## What it is not

- Not a hosted service: there is no managed offering, you run it on your own hardware.
- Not a native mobile app: the frontend is an installable web PWA.
- Not a multi-tenant or billing platform: local accounts per instance, no tenant isolation, no billing.
- Not 1.0: pre-1.0 alpha, only the latest image is supported, no API-stability guarantee.
- No calendar, Strava/Garmin or social integrations yet.

## Install

```bash
curl -fsSLO https://raw.githubusercontent.com/juliendf/crosspilot/main/docker-compose.yml
curl -fsSLO https://raw.githubusercontent.com/juliendf/crosspilot/main/.env.example
cp .env.example .env   # set SECRET_KEY and GEMINI_API_KEY (or AI_PROVIDER=openai_compatible)
docker compose up -d   # → http://localhost:8000
```

Full instructions, local image build and PostgreSQL: [Quickstart](https://crosspilot.julien.cloud/start/quickstart/).

## Privacy

No telemetry, no account outside your instance. The provider API key saved in the admin dashboard is encrypted at rest (Fernet); the database itself is plain SQLite/PostgreSQL. Full details: [Privacy](https://crosspilot.julien.cloud/privacy/).

## AI providers

Gemini is the default (`GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`). Any OpenAI-compatible endpoint works with `AI_PROVIDER=openai_compatible`, `AI_BASE_URL`, `AI_MODEL` and an optional `AI_API_KEY`. Explicit env vars win over admin-dashboard settings; see [AI providers](https://crosspilot.julien.cloud/self-hosting/ai-providers/).

## Features

- **AI Workout Generation** — personalized Hyrox/CrossFit sessions based on your fitness level, intensity, focus (16 presets including long intensity, race simulation, strength & tech, gymnastic skill, duo session, grip) and available equipment.
- **Smart Timer** — automatically configured per workout format: `FOR_TIME`, `AMRAP`, `EMOM`, `TABATA`.
- **Coach H Chat** — an AI coach that knows your workout and can adjust intensity or duration, swap exercises for your equipment, give pacing strategies, and explain movement standards. Streaming responses; the coach can modify the workout in place mid-conversation.
- **Adaptive Training Plans** — multi-week plans whose sessions are generated on demand and adapted from your recent completed/skipped sessions and perceived difficulty.
- **Multi-Provider AI** — bring your own model:
  - **Gemini** (managed API, default), or
  - any **OpenAI-compatible endpoint**: OpenAI, OpenRouter, or a local **Ollama**.
- **First-Run Setup Wizard** — the first admin account is created through the UI; no CLI bootstrap needed.
- **Admin Dashboard** — AI provider settings, analytics and user management behind the admin role (`ADMIN_EMAIL` or the Setup Wizard bootstrap).
- Single-user homelab mode (`AUTH_MODE=none`) that skips login entirely — requires the explicit `ALLOW_INSECURE_SINGLE_USER=true` opt-in and the loopback-only `docker-compose.homelab.yml`.
- Mobile-friendly, installable PWA (React 18 + TypeScript + Vite + Tailwind CSS; FastAPI backend).

## Self-hosting guide

Prerequisite: Docker (with the `docker compose` plugin) and `openssl`.

### 1. Get the Compose files

Either download just the two files you need:

```bash
curl -fsSLO https://raw.githubusercontent.com/juliendf/crosspilot/main/docker-compose.yml
curl -fsSLO https://raw.githubusercontent.com/juliendf/crosspilot/main/docker-compose.postgres.yml
curl -fsSLO https://raw.githubusercontent.com/juliendf/crosspilot/main/.env.example
cp .env.example .env
```

...or clone the whole repository:

```bash
git clone https://github.com/juliendf/crosspilot.git
cd crosspilot
cp .env.example .env
```

### 2. Configure `.env`

Set a secret key and choose an AI provider — either a Gemini API key, or any OpenAI-compatible endpoint:

```bash
# Required for auth (generate with: openssl rand -hex 32)
SECRET_KEY=$(openssl rand -hex 32)

# Option A — Gemini
GEMINI_API_KEY=your-gemini-api-key
#GEMINI_MODEL=gemini-3.5-flash-lite   # optional model override

# Option B — OpenAI-compatible (OpenAI, OpenRouter, Ollama, ...)
#AI_PROVIDER=openai_compatible
#AI_BASE_URL=http://host.docker.internal:11434/v1   # example: local Ollama
#AI_MODEL=llama3.1
#AI_API_KEY=                                        # optional (Ollama needs none)
```

### 3. Run it

Pull the published image (default):

```bash
docker compose up -d
```

Or build the image locally from the root `Dockerfile` and run that instead — no wait for a fresh GHCR push, works offline, and you run exactly the code you checked out:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

The local image is tagged `crosspilot:local` (set `CROSSPILOT_IMAGE` in `.env` to change it); building requires the cloned repository. To go back to the pulled image, run plain `docker compose up -d` again (or `docker compose pull && docker compose up -d`).

Then open `http://localhost:8000` and complete the **First-Run Setup Wizard** to create the admin account. API docs are at `http://localhost:8000/docs`.

### Optional: single-user homelab (no login, loopback only)

`AUTH_MODE=none` skips login entirely and treats every request as the single admin user. It requires an explicit opt-in, and the port must stay on loopback:

```bash
# .env
AUTH_MODE=none
ALLOW_INSECURE_SINGLE_USER=true

docker compose -f docker-compose.homelab.yml up -d
```

The container refuses to start in production with `AUTH_MODE=none` but no `ALLOW_INSECURE_SINGLE_USER=true`, and `docker-compose.homelab.yml` binds the published port to `127.0.0.1`. Never expose that profile to the internet — see [Authentication & security](https://crosspilot.julien.cloud/self-hosting/auth-and-security/).

### Optional: PostgreSQL instead of SQLite

The default `DATABASE_URL` uses a SQLite file persisted to `./data/`. To use PostgreSQL:

```bash
POSTGRES_PASSWORD=your-db-password docker compose \
  -f docker-compose.yml -f docker-compose.postgres.yml up -d
```

The override spins up `postgres:16-alpine` and points `DATABASE_URL` at it automatically.

## Environment Variables

All configuration comes from environment variables (see `backend/config.py`). Non-secret runtime flags are also exposed to the frontend via `GET /api/config`.

### Core

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | *(none)* | Required in production when `AUTH_MODE=local`. At least 32 characters; signs session tokens. Generate with `openssl rand -hex 32`. |
| `ENVIRONMENT` | `production` | `development` or `production`. `development` applies a fallback `SECRET_KEY` with a warning (dev/tests only). |
| `DATABASE_URL` | `sqlite:////data/crosspilot.db` | SQLAlchemy database URL. Use `postgresql+psycopg://...` for PostgreSQL (handled by `docker-compose.postgres.yml`). |
| `AUTO_MIGRATE` | `true` | Apply pending Alembic migrations at application start (`run_migrations()`). Set `false` to manage migrations manually. The container image ships `AUTO_MIGRATE=false`: its CMD already runs `alembic upgrade head`, which is the single migration entry point in the container. |
| `PORT` | `8000` | Port uvicorn binds to inside the container (`${PORT:-8000}`). Keep `8000` unless you also change the `docker-compose.yml` mapping; use `CROSSPILOT_PORT` for the host port. |
| `CROSSPILOT_PORT` | `8000` | Host port published by `docker-compose.yml`. |
| `CROSSPILOT_IMAGE` | *(compose-only; not read by the app)* | Image used by `docker-compose.yml` / `docker-compose.homelab.yml`. Defaults to `ghcr.io/juliendf/crosspilot:latest`; set to e.g. `crosspilot:local` to run a locally built image (see "Run it" above and [Docker & PostgreSQL](https://crosspilot.julien.cloud/self-hosting/docker/#pull-vs-build-the-image-locally)). |
| `COMMIT_SHA` | *(none)* | Build/commit identifier reported by `GET /health` and `GET /healthz` (`"unknown"` when unset). |
| `TZ` | `UTC` | Container timezone (affects workout scheduling and week boundaries). |

### Auth & access

| Variable | Default | Description |
|---|---|---|
| `AUTH_MODE` | `local` | `local` = email/password accounts with JWT + refresh cookie. `none` = no login at all (single-user homelab; do not expose to the internet). |
| `ALLOW_INSECURE_SINGLE_USER` | `false` | Explicit opt-in required for `AUTH_MODE=none`: startup is refused in production without it (`AUTH_MODE=none` authenticates every request as a single admin user without credentials). Pair it with the loopback-only `docker-compose.homelab.yml`. |
| `ALLOW_REGISTRATION` | `true` | Allow new sign-ups. |
| `REQUIRE_INVITE_CODE` | `false` | Require an invite code at registration. |
| `INVITE_CODE` | *(none)* | The invite code checked when `REQUIRE_INVITE_CODE=true`. Legacy `BETA_CODE` is still accepted as a fallback. |
| `BETA_CODE` | *(none)* | Legacy alias for `INVITE_CODE`, still accepted as a fallback at registration. |
| `ADMIN_EMAIL` | *(none)* | When set, only a registration with this exact email is promoted to admin (unlocks `/api/admin` and the admin dashboard). Promotion happens at registration only, never on login. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Access token lifetime. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Refresh token lifetime. |
| `COOKIE_SECURE` | `true` in production, `false` in development | Mark the auth cookie `Secure`. Defaults to `true` when `ENVIRONMENT=production` (HTTPS deployments); set `COOKIE_SECURE=false` explicitly only while serving over plain HTTP (local dev). An explicit value always wins over the default. |

### Rate limits & tiers

| Variable | Default | Description |
|---|---|---|
| `ENABLE_RATE_LIMITS` | `false` | Enable weekly AI-generation quotas. Self-hosted default is off (unlimited). |
| `DEFAULT_USER_TIER` | *(auto)* | `free`, `premium` or `elite`. Defaults to `elite` when rate limits are off, `free` when they are on. |

### UI mode

| Variable | Default | Description |
|---|---|---|
| `SHOW_LANDING_PAGE` | `false` | Show the hosted SaaS landing page. Keep `false` for a personal instance. |
| `ALLOW_UI_AI_CONFIG` | `true` | Allow admins to edit AI provider settings from the admin dashboard. Set `false` to lock AI settings to environment variables. |

### AI provider

| Variable | Default | Description |
|---|---|---|
| `AI_PROVIDER` | `gemini` | `gemini` or `openai_compatible`. |
| `AI_ENCRYPTION_KEY` | *(none; falls back to `SECRET_KEY`)* | Optional dedicated key (at least 32 characters in production) used to encrypt the AI provider API key saved from the admin dashboard (`app_settings` row `ai_config`). When unset, a key is derived from `SECRET_KEY` so existing deployments keep working; a warning is logged once in production. Rotating either secret makes stored AI keys undecryptable — re-encrypt with `docker exec crosspilot python -m cli rotate-ai-key --from-key <previous-key>` (see the [auth & security guide](https://crosspilot.julien.cloud/self-hosting/auth-and-security/)). |
| `GEMINI_API_KEY` | *(none)* | Required when `AI_PROVIDER=gemini`. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model id used when `AI_PROVIDER=gemini`. |
| `AI_BASE_URL` | *(none)* | OpenAI-compatible base URL, e.g. `http://host.docker.internal:11434/v1` (Ollama), `https://openrouter.ai/api/v1` (OpenRouter). |
| `AI_MODEL` | *(none)* | Model id for the OpenAI-compatible provider. |
| `AI_API_KEY` | *(none)* | API key for the OpenAI-compatible provider (optional for local Ollama). |
| `OPENAI_API_KEY` | *(none)* | Legacy alias read into settings; prefer `AI_API_KEY`. |
| `AI_TIMEOUT_SECONDS` | `20` | Request timeout for AI calls. |
| `AI_SUPPORTS_JSON_MODE` | `auto` | `auto`, `true` or `false`. Force `false` for endpoints that do not support structured/JSON output. |
| `AI_SUPPORTS_TOOLS` | `auto` | `auto`, `true` or `false`. Controls tool calling (Coach H workout updates). Force `false` for endpoints without tool support. |
| `CUSTOM_KNOWLEDGE_PATH` | `/data/custom_knowledge.md` | Optional markdown file (inside the persisted `/data` volume) appended to the AI system context — add your own training templates, constraints or preferences. |

Precedence: an explicitly set AI variable above wins over AI settings saved in the admin dashboard / setup wizard; the stored settings only apply to fields the environment does not set. So putting `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`) in `.env` preconfigures the provider with no admin step, and editing `.env` + restarting the container always takes effect. See [AI providers](https://crosspilot.julien.cloud/self-hosting/ai-providers/#precedence-env-vs-admin-settings).

### Serving (advanced)

| Variable | Default | Description |
|---|---|---|
| `ALLOWED_ORIGINS` | `http://localhost:5173` | Comma-separated CORS origins (mostly relevant for frontend development). A wildcard `*` is rejected at startup in production. |
| `PUBLIC_BASE_URL` | unset | Absolute origin of the running instance (e.g. `https://crosspilot.example.com`). Used to build absolute share URLs returned by `POST /api/workouts/share`; when unset, share URLs are relative (`/shared/{id}`) and the frontend resolves them against `window.location.origin`. Trailing whitespace and `/` are stripped; a non-empty value must start with `http://` or `https://`. |
| `STATIC_DIR` | `/app/static` | Directory containing the built frontend served by the backend container. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | Uvicorn `--forwarded-allow-ips` (container CMD). Peers on this list may set `X-Forwarded-For`/`X-Forwarded-Proto`; `request.client` (used by IP-based registration rate limiting) is then rewritten from the header. Set it to your reverse-proxy IP or CIDR (e.g. `172.16.0.0/12`) when the proxy reaches the container over a Docker bridge network. |

### Data retention (issue #29)

Retention cleanup prunes expired/unbounded rows in bounded batches (run it on demand with `docker exec crosspilot python -m cli prune [--dry-run]`, e.g. from cron). `0` disables a rule (rows are kept forever).

| Variable | Default | Description |
|---|---|---|
| `RETENTION_REFRESH_TOKENS_DAYS` | `7` | Delete refresh tokens expired or revoked for more than this many days. |
| `RETENTION_RATE_LIMIT_WINDOWS_DAYS` | `7` | Delete rate-limit windows whose `window_end` is older than this. |
| `RETENTION_REGENERATION_EVENTS_DAYS` | `90` | Delete generation/regeneration analytics events older than this. |
| `RETENTION_LEGACY_SHARES_DAYS` | `90` | Delete legacy orphan shares (`owner_id IS NULL`, created before ownership was recorded) older than this. |
| `RETENTION_SHARED_WORKOUTS_DAYS` | `0` | Optional TTL for **owned** shares. `0` (default) keeps owned shares forever. |
| `RETENTION_BATCH_SIZE` | `500` | Rows per DELETE batch (cleanup never issues a single unbounded `DELETE`). |
| `ENABLE_STARTUP_RETENTION_CLEANUP` | `false` | Run one retention-cleanup pass at application startup (after migrations). Failures are logged and ignored; prefer the `cli prune` command on cron for large databases. |

## Reverse Proxy (HTTPS + SSE)

CrossPilot streams AI responses over Server-Sent Events (`/api/chat/message` and `/api/workouts/generate/stream`). **Buffering must be disabled** on the proxy or responses will appear frozen until completion.

### Caddy

```
crosspilot.example.com {
    reverse_proxy localhost:8000 {
        flush_interval -1
    }
}
```

`flush_interval -1` disables buffering; automatic HTTPS is included.

### Nginx

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    # Required for SSE streaming (chat + workout generation):
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 3600s;
}
```

Terminate TLS with certbot or your usual setup. Once HTTPS is active, auth cookies are marked `Secure` automatically (`ENVIRONMENT=production` defaults `COOKIE_SECURE` to `true`); set `COOKIE_SECURE=false` in `.env` only if you deliberately serve over plain HTTP.

## Local Development

Prerequisites: Python 3.11+, Node.js 24 LTS+, Docker.

The dev stack loads **`backend/.env`** (not the root `.env`): `docker-compose.dev.yml` sets `ENVIRONMENT=development` and a SQLite `DATABASE_URL` inline, and reads optional overrides from `./backend/.env` (for example `GEMINI_API_KEY`). The root `.env` (copied from `.env.example`) is for the self-hosted `docker-compose.yml` stack, which loads it via `env_file`.

```bash
git clone https://github.com/juliendf/crosspilot.git
cd crosspilot
make dev                    # hot-reload stack: backend :8000, frontend :5173
make logs                   # follow logs
make down                   # stop
```

### Testing

```bash
source venv/bin/activate    # create with: python3 -m venv venv
make test                   # backend pytest suite (runs offline, no API keys)
make test-cov               # with coverage report

cd frontend && npm install
npm run build               # tsc && vite build (must pass before merge)
npm run lint                # eslint --max-warnings 0
```

CI enforces a 90% backend coverage floor on PRs to `main`.

## Documentation

- Published documentation site: <https://crosspilot.julien.cloud/> (source in `site/src/content/docs/`)
- Agent and contributor instructions: [AGENTS.md](AGENTS.md)
- Backend testing guide: [docs/testing.md](docs/testing.md)

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, branch naming, commit conventions and the PR checklist. Documentation must be updated in the same PR as the code change — see the Documentation Sync rule in [AGENTS.md](AGENTS.md).

## Security

Found a vulnerability? Please report it privately — see [SECURITY.md](SECURITY.md). Do not open a public issue for security reports.

## License

CrossPilot is licensed under the **GNU Affero General Public License v3.0** (`AGPL-3.0`). See [LICENSE](LICENSE) for the full text. This allows free self-hosting and contributions while requiring that anyone offering CrossPilot as a network service makes the modified source available.
