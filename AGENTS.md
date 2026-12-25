# AGENTS

CrossPilot is an AI-powered Hyrox/CrossFit hybrid training platform. This file is the single source of truth for agent instructions; for user-facing and self-hosting documentation, see `site/src/content/docs/`.

Stack: React 18 + Vite + Tailwind frontend, FastAPI + Python backend, SQLAlchemy (SQLite by default, PostgreSQL optional), local email/password auth (Argon2id + JWT), and a dual-provider AI layer (Gemini by default, any OpenAI-compatible endpoint for Ollama/OpenRouter/OpenAI). Ships as a single Docker container for self-hosting (`docker-compose.yml`).

## Architecture

### Backend (FastAPI + Python)

```
backend/
├── main.py                        # App init, CORS, static SPA serving, router registration
├── config.py                      # Typed Settings from env vars (single source of config)
├── cli.py                         # Management CLI (reset-password, promote-admin, prune, rotate-ai-key)
├── api/
│   ├── routes/                    # HTTP endpoints (config, auth, workouts, chat, users, admin, wods, feedback, training_plans, training_plan_sessions)
│   ├── middleware/auth.py         # Local JWT bearer verification (AUTH_MODE=none bypasses it)
│   ├── middleware/rate_limit.py   # Per-user/tier rate limiting (ENABLE_RATE_LIMITS)
│   └── deps.py                    # Dependency injection helpers
├── services/
│   ├── ai_client.py               # AI client abstraction layer (provider selection)
│   ├── providers/
│   │   ├── gemini_provider.py     # Gemini provider (default)
│   │   └── openai_compatible_provider.py  # OpenAI / OpenRouter / Ollama provider
│   ├── gemini_service.py          # Workout generation + streaming chat on top of ai_client
│   ├── auth_service.py            # Argon2id hashing, JWT issuance, refresh tokens
│   ├── storage_service.py         # SQLAlchemy CRUD (users, workouts, shared workouts)
│   ├── storage_training_plans.py  # Training plan + sessions persistence
│   ├── storage_content.py         # Content (WODs, feedback) persistence
│   ├── training_plan_service.py   # Plan skeleton generation
│   ├── session_generation_service.py  # Per-session workout generation w/ adaptive context
│   ├── ai_settings_service.py     # Admin-managed AI settings (DB-backed, overridable)
│   ├── admin_service.py           # Admin dashboard data + analytics
│   ├── analytics_service.py       # Usage analytics
│   ├── fallback_workout_service.py # Fallback when AI is unavailable
│   ├── retention_service.py       # Batched retention cleanup for expired/unbounded rows (issue #29)
│   ├── ai_errors.py               # Client-safe AI error mapping + correlation ids
│   └── workout_validator.py       # Workout validation logic
├── db/
│   ├── session.py                 # SQLAlchemy engine + session factory (DATABASE_URL)
│   ├── models.py                  # ORM models (users, workouts, rate_limits, shared_workouts, training plans, app_settings, ...)
│   └── migrations.py              # AUTO_MIGRATE bootstrap for bare-metal/dev runs (Alembic handles versioned migrations; the container CMD runs `alembic upgrade head` with AUTO_MIGRATE=false)
├── alembic/                       # Alembic migration scripts
└── models/                        # Pydantic models (user, workout, chat, feedback, wods, ai_settings, analytics)
```

- AI providers: `AI_PROVIDER=gemini` (default, model `gemini-3.5-flash-lite`, override with `GEMINI_MODEL`) or `AI_PROVIDER=openai_compatible` (`AI_BASE_URL`, `AI_MODEL`, optional `AI_API_KEY`) for Ollama, OpenRouter or OpenAI. Precedence: an explicitly set AI env var wins over the DB-stored admin AI settings (per field); stored settings only apply to fields the env does not set, so `.env` preconfigures the provider with no admin step. Streaming is used for chat; Coach H calls the `update_workout` tool to modify workouts mid-conversation when the endpoint supports tools (`AI_SUPPORTS_TOOLS=auto|true|false`).
- Database: SQLAlchemy via `DATABASE_URL` — default `sqlite:////data/crosspilot.db` (persisted to `./data/` in Docker), optional `postgresql+psycopg://...` via `docker-compose.postgres.yml`. Schema migrations live in `backend/alembic/`. The container CMD runs `alembic upgrade head` (single migration entry point in the image, which sets `AUTO_MIGRATE=false`); bare-metal/dev runs keep `AUTO_MIGRATE=true` so the FastAPI lifespan applies pending migrations at startup.
- Auth: local email/password (`/api/auth/*`). Argon2id password hashing, short-lived HS256 JWT access token, opaque refresh token in an HttpOnly cookie marked `Secure` whenever `cookie_secure` is on (`COOKIE_SECURE` defaults to `true` in production, `false` in development). Baseline security headers (nosniff, DENY framing, referrer policy, permissions policy, report-only CSP, HSTS in production with secure cookies) are attached by a middleware in `main.py`. `get_current_user_id` guards protected routes; in `AUTH_MODE=none` every request is authenticated as the single default user (homelab mode — never expose publicly; requires `ALLOW_INSECURE_SINGLE_USER=true`, refused at startup in production without it, loopback-only `docker-compose.homelab.yml` provided). Admin promotion happens at **registration only**: when `ADMIN_EMAIL` is set, only a registration whose email matches it exactly is promoted to admin (the first registrant stays a regular user); when `ADMIN_EMAIL` is unset, the first account created through the Setup Wizard becomes admin, guarded by a transactional bootstrap marker so concurrent registrations yield at most one admin.
- Rate limits by tier: free (7/week), premium (30/week), elite (unlimited). Disabled by default for self-hosting (`ENABLE_RATE_LIMITS=false`); atomic upsert counters in the `rate_limits` table. The two-regeneration cap and the free-tier single-active-plan cap are enforced atomically inside the write transaction (partial unique index on `regeneration_events(session_id, user_id, attempt_number)` and a locked re-check in `save_training_plan`), so concurrent requests cannot exceed them.
- AI error handling: every AI failure must be mapped through `services/ai_errors.py` to a fixed generic message plus a stable `error_code` (`ai_timeout`, `ai_unavailable`, `ai_invalid_response`, `ai_error`, `internal_error`) with a correlation id logged server-side. Raw provider error text, upstream bodies and prompt fragments must never reach HTTP or SSE clients.

### Frontend (React 18 + TypeScript + Vite)

```
frontend/src/
├── components/
│   ├── CustomWorkout.tsx   # Main workout generation + customization UI
│   ├── WorkoutChat.tsx     # Coach H chat interface
│   ├── WorkoutTimer.tsx    # Smart timer (FOR_TIME, AMRAP, EMOM, TABATA)
│   ├── AdminDashboard.tsx  # Admin: AI settings, analytics, users
│   └── ...                 # Auth, setup wizard, profile, etc.
└── services/
    ├── apiClient.ts         # Axios HTTP client (JWT bearer + refresh)
    ├── authService.ts       # Local auth (login/register/refresh)
    └── workoutService.ts    # Workout API calls
```

State: React hooks + Zustand. Styling: Tailwind CSS dark theme + Headless UI + Lucide icons. PWA support via vite-plugin-pwa. Runtime flags (auth mode, registration, AI config, landing page) are fetched from `GET /api/config` rather than baked in as `VITE_*` build vars.

### API routes

| Method | Path | Description |
|--------|------|-------------|
| GET | `/readyz` | Unauthenticated readiness: database check, 200 `{"status":"ready","checks":{...}}` / 503 `{"status":"not_ready",...}` |
| GET | `/healthz` | Unauthenticated liveness: `{"status":"healthy","commit_sha":...}` |
| GET | `/health` | Legacy alias of `/healthz` |
| GET | `/api/config` | Public non-secret runtime flags (`authMode`, `allowRegistration`, `insecureSingleUser`, `aiProvider`, `needsSetup`, ...) |
| POST | `/api/auth/register` | Create an account (invite code when `REQUIRE_INVITE_CODE=true`) |
| POST | `/api/auth/login` | Email/password login (Argon2id) -> JWT + refresh cookie |
| POST | `/api/auth/refresh` | Rotate the refresh cookie, issue a new access token |
| POST | `/api/auth/logout` | Revoke the refresh token |
| POST | `/api/auth/change-password` | Change the caller's password |
| GET | `/api/auth/me` | Current user (id, email, role, tier) |
| POST | `/api/workouts/generate` | Generate a workout (rate-limited) |
| POST | `/api/workouts/generate/stream` | Stream workout generation progress + final workout (SSE, rate-limited) |
| POST | `/api/workouts/regenerate` | Regenerate with previous-workout context |
| POST | `/api/chat/message` | Streaming Coach H response (SSE) |
| POST | `/api/workouts/save` | Save to the user's library |
| GET | `/api/workouts/history` | Saved workouts for the caller |
| GET/DELETE | `/api/workouts/{id}` | Read/delete a workout (owner-only) |
| POST | `/api/workouts/share` | Create a shareable link (records the owner, never exposed publicly; absolute `shareUrl` when `PUBLIC_BASE_URL` is set, relative `/shared/{id}` otherwise) |
| DELETE | `/api/workouts/share/{share_id}` | Delete a shared workout owned by the caller (403 for non-owners/legacy orphan shares) |
| GET | `/api/workouts/shared/{share_id}` | Public share read (no owner identifier returned) |
| GET/PUT | `/api/users/profile` | Profile incl. server-computed `usage` |
| POST | `/api/training-plan/generate` | Generate + store a training plan skeleton (rate-limited, 1 active plan for free tier) |
| GET | `/api/training-plan/list` | Caller's training plan summaries, newest first |
| GET | `/api/training-plan/{id}` | Full training plan (owner-only) |
| DELETE | `/api/training-plan/{id}` | Delete a training plan and its sessions (owner-only) |
| POST | `/api/training-plan/{id}/sessions/{sid}/generate` | Generate (or return cached) full workout for one plan session; adaptive context from recent completed/skipped feedback (rate-limited, cached hits cost no quota) |
| PATCH | `/api/training-plan/{id}/sessions/{sid}` | Update session status, perceived difficulty and notes; sets `completedAt` and recomputes `completedSessionsCount` |

Admin, WODs and feedback routers live under `/api/admin` (incl. `GET/PUT /api/admin/ai-settings`, `POST /api/admin/ai-settings/test` and `POST /api/admin/ai-settings/models`, gated by `ALLOW_UI_AI_CONFIG`), `/api/wods` and `/api/feedback`. Health endpoints: `GET /readyz` (unauthenticated readiness with database check, used by the container healthcheck), `GET /healthz` and `GET /health` (legacy alias, basic liveness).

AI key encryption: the provider API key saved in the admin dashboard is encrypted at rest (Fernet, SHA-256 -> urlsafe base64) with a key derived from `AI_ENCRYPTION_KEY` when set, falling back explicitly to `SECRET_KEY` (warning logged once in production). Rotating either secret makes stored AI keys undecryptable; re-encrypt with `python -m cli rotate-ai-key --from-key <previous-key> [--to-key <new-key>]` — never rewrite production rows at startup.

## Documentation Sync (Mandatory in Same PR)

Documentation is part of the change, not a follow-up. **Every PR that changes behavior must update the affected documentation in the same PR** — a PR that documents nothing but changes one of the surfaces below is incomplete and must not be opened. Reviewers reject PRs with stale docs.

| If the change touches... | Update in the same PR |
|---|---|
| Environment variables (new, removed, renamed, defaults) | `.env.example`, `backend/config.py`, `README.md`, `site/src/content/docs/reference/environment.md` |
| API routes, request/response schemas, health endpoints | `AGENTS.md` (routes table), `site/src/content/docs/reference/api.md` |
| Auth, security, rate limits, cookies, reverse-proxy behavior | `AGENTS.md`, `site/src/content/docs/self-hosting/auth-and-security.md`, `site/src/content/docs/self-hosting/reverse-proxy.md`, `site/src/content/docs/start/quickstart.md` |
| CLI commands, Dockerfiles, compose files, migrations | `AGENTS.md`, `site/src/content/docs/self-hosting/docker.md`, `README.md` |
| Presets, user-facing features, AI providers | `README.md`, `site/src/content/docs/start/why.md`, `site/src/content/docs/start/first-workout.md`, `site/src/content/docs/self-hosting/ai-providers.md` |
| Test fixtures, test counts, runner setup | `docs/testing.md`, `AGENTS.md`, `site/src/content/docs/architecture/development.md` |
| Version, `docs/CHANGELOG.md`, release or Docker publish workflows | `frontend/package.json`, `docs/CHANGELOG.md`, `AGENTS.md`, `README.md` |

Before opening a PR, if any `site/` file was touched, run the docs build and link check locally — both must pass:

```bash
cd site && npm ci && ASTRO_TELEMETRY_DISABLED=1 npm run build && npm run check:links
```

## Working on issues

Status lives in GitHub milestones and issues, not in `PLAN.md`. Follow these steps for every issue-driven session.

1. **Pick** - list candidates with `gh issue list --label agent-ready --milestone "<M>"` (for example `M0 Bearings`). Pick only issues whose dependencies are closed. Skip `blocked` and `needs-human` issues.
2. **Claim** - assign the issue to yourself (`gh issue edit <N> --add-assignee <your-login>`) and leave a `started` comment (`gh issue comment <N> --body "started"`) before editing, so parallel sessions do not pick the same work.
3. **Isolate** - use one worktree and one branch per issue, named `<type>/<issue#>-<slug>` in kebab-case (for example `fix/53-workflow-docs`). Always create worktrees inside the git-ignored `.worktree/` directory at the main repository root (for example `git worktree add .worktree/53-workflow-docs -b fix/53-workflow-docs`) — **never** create or attempt to create worktrees in a parent/sibling directory (`../...`) or anywhere outside the repository, and never nest a worktree inside another worktree (resolve the main repository root first if already running inside a worktree). In personal repos the branch hook accepts `feat|feature|fix|chore/<kebab-case>` (or the legacy `doc/ISSUE-...` form), so choose `<type>` accordingly.
4. **Deliver** - open a PR whose description contains `Closes #N`, requires green CI, and ticks every acceptance criterion. The merge closes the issue; do not close it manually.
5. **Hand off** - if you stop before finishing, leave a `Session notes` comment on the issue: what is done, what is left, and anything surprising. Keep the branch and worktree for the next session.
6. **Never run `needs-human` steps** - live-env deploys, billing, DNS, project creation and destructive actions belong to Julien. Prepare the commands and leave them in the issue or PR instead of executing them.

### Multi-PR features

Product features are tracked in Linear (team `CRO`); bugs, security, and maintenance live in GitHub Issues.

When a feature spans multiple PRs (e.g. backend + frontend slices):

1. Create one integration branch off `main` (e.g. `feat/<feature-slug>`).
2. Branch each slice off that integration branch (in its own `.worktree/` directory) and target its PR into `feat/<feature-slug>`, **not** `main`.
3. Validate the complete feature end-to-end on `feat/<feature-slug>` before opening a single final PR into `main`.
4. Note: GitHub Actions workflows currently trigger on `pull_request` to `main`, so run local tests/build/lint on every slice PR and rely on full CI on the final PR into `main`.

Label meanings as configured in this repo:

- `agent-ready`: fully specified; an AI session can pick it up.
- `needs-human`: requires Julien - auth, billing, DNS, live env or destructive action.
- `blocked`: waiting on another issue or decision; do not pick it until unblocked.

## Build, Lint, and Test Commands

### Docker (full stack)
```bash
make dev          # docker compose -f docker-compose.dev.yml up -d (backend :8000, frontend :5173)
make down         # stop all services
make build        # build the dev compose images
make logs         # tail logs
```

Self-hosted single-container layout lives in the root `docker-compose.yml` (+ optional `docker-compose.postgres.yml`; `docker-compose.build.yml` adds a local-build override tagging `crosspilot:local`, selectable via `CROSSPILOT_IMAGE`); the root `Dockerfile` builds the container that serves both the API and the built frontend static files.

### Backend (FastAPI + Python)
```bash
source venv/bin/activate                                                  # always activate first
cd backend && pip install -r requirements.txt -r requirements-dev.txt     # sync runtime + test deps
cd backend && uvicorn main:app --reload --host 0.0.0.0 --port 8000

# Tests (1076 tests, 90% coverage floor enforced in CI, ~24s)
make test                                         # full suite
make test-v                                       # verbose
make test-cov                                     # with coverage + HTML report

# Single test targets
cd backend && python -m pytest tests/test_workouts.py                            # one file
cd backend && python -m pytest tests/test_workouts.py::TestGenerateWorkout       # one class
cd backend && python -m pytest tests/test_workouts.py::TestGenerateWorkout::test_generate_success  # one test
cd backend && python -m pytest -k "rate_limit"                                   # keyword filter
cd backend && python -m pytest --cov=. --cov-report=term-missing                 # coverage
```

### Frontend (React + Vite + Tailwind)
```bash
cd frontend && npm install                # sync deps
cd frontend && npm run dev                # dev server at :5173
cd frontend && npm run build              # tsc && vite build (must pass before merge)
cd frontend && npm run lint               # eslint --max-warnings 0
```

### CI
GitHub Actions (`.github/workflows/backend-tests.yml`) runs pytest with coverage on PRs/pushes to `main` with a 90% coverage floor (`--cov-fail-under=90`); its `frontend` job runs `npm run lint` + `npm run build`. `docker-publish.yml` publishes the container image to `ghcr.io/juliendf/crosspilot`; a `test` job runs the same backend suite and frontend lint/build first, and `build-and-push` depends on it, so `latest` is never pushed without tests (tag builds also verify the tag matches the project version). `release.yml` is the tag-driven release: pushing `vX.Y.Z` checks the tag against `frontend/package.json`, runs the tests and frontend build, renders the release notes from the matching `docs/CHANGELOG.md` section with `scripts/release-notes.mjs`, and creates a **draft** GitHub Release (a human publishes it).

## Versioning and releases

- `frontend/package.json` `version` is the single source of truth (SemVer, `0.x` until 1.0). `docs/CHANGELOG.md` follows Keep a Changelog (dated sections, English).
- `backend/config.py` reads `APP_VERSION` from `frontend/package.json` (the Docker image copies the manifest to `/app/frontend/package.json`); `GET /api/config`, the OpenAPI schema and the docs site fall back to it.
- `backend/tests/test_release_versions.py` enforces the match between `frontend/package.json`, the newest CHANGELOG section, `APP_VERSION` and the FastAPI app version, and that the release/docker workflows stay tag-checked and test-gated. Update the CHANGELOG and bump `frontend/package.json` in the same PR as any release-worthy change.

## Code Style Guidelines

### Python (Backend)

**Imports** - grouped with blank lines between groups:
1. Standard library (`os`, `json`, `logging`, `datetime`, `typing`)
2. Third-party (`fastapi`, `pydantic`, `sqlalchemy`, `httpx`, `google.genai`)
3. Local (`models.*`, `services.*`, `api.*`)

**Types** - annotate all public functions, endpoints, and Pydantic models. Use `Optional`, `List`, `Dict`, `Literal`, `Enum` from `typing`. Use Pydantic models for request/response schemas, not raw dicts. Note: `from __future__ import annotations` is optional on Python 3.11, which supports `dict | None` syntax natively; keep it where already present for consistency.

**Naming** - `PascalCase` for classes/enums, `snake_case` for functions/variables, `SCREAMING_SNAKE` for constants. Pydantic fields use `camelCase` for JSON-facing fields (`markdownContent`, `timerConfig`) and `snake_case` for internal fields (`fitness_level`).

**Docstrings** - Google-style on all public functions:
```python
async def generate_custom_workout(user_input: str, ...) -> GeneratedWorkout:
    """Generate a personalized workout using Gemini.

    Args:
        user_input: Custom user instructions.

    Returns:
        GeneratedWorkout with title, content, and timer config.

    Raises:
        HTTPException: On Gemini failure or invalid input.
    """
```

**Error handling** - wrap external calls (database, AI providers) in `try/except`. Catch specific exceptions first, then broad `Exception`. Raise `HTTPException` with meaningful `status_code` and `detail`. Never bare `except`. Log with `logging.getLogger(__name__)` over `print`.

**Async** - use `async def` for IO-bound endpoints. Blocking SQLAlchemy calls go through `asyncio.to_thread`; AI calls include timeouts (`AI_TIMEOUT_SECONDS`) and 1 automatic retry.

**Input validation** - sanitize before hitting the AI or the database: trim whitespace, enforce length limits, validate enums. Keep validation logic in the Pydantic models or the service layer.

### TypeScript (Frontend)

**Imports** - ordered:
1. React / library imports (`react`, `react-router-dom`, `lucide-react`)
2. Local context/types (`../context/AuthContext`, `../types`)
3. Local components/services (`./WorkoutChat`, `../services/workoutService`)

**Types** - avoid `any`; extend `src/types.ts` for shared interfaces. Use union literal types for fixed choices: `'free' | 'premium' | 'elite'`.

**Naming** - `PascalCase` for components/interfaces, `camelCase` for functions/variables, `use` prefix for hooks, `SCREAMING_SNAKE` for constants.

**Styling** - Tailwind utility-first with the `cp` color palette (gold `#EAB308`, dark `#09090B`, card `#18181B`). Use `clsx` + `tailwind-merge` (the `cn()` helper) for conditional classes. Custom tokens go in `tailwind.config.js`.

**Components** - keep JSX clean by extracting logic into hooks or helpers. Split files over ~300 lines. State via hooks + Zustand stores; prefer selectors over full store dumps. Data fetching through `src/services/*` with the shared Axios client in `apiClient.ts`.

### General

- Keep files under ~500 lines; split when approaching that limit.
- Update `README.md` or `docs/` when adding commands, env vars, or APIs.
- Never commit secrets (`.env`, API keys, database files). New env vars go in `.env.example`, `backend/config.py` and the README table.
- Coordinate `Makefile`, `docker-compose.yml`, `docker-compose.dev.yml`, `docker-compose.postgres.yml` and `docker-compose.homelab.yml` - when one changes, verify the others.

## Testing

Test infrastructure lives in `backend/tests/conftest.py`. Key design decisions:

- **No external services.** `conftest.py` sets `DATABASE_URL` to a temporary file-backed SQLite database and `ENVIRONMENT=development` *before* importing backend modules, because `db/session.py` builds the SQLAlchemy engine at import time. Schema comes from `Base.metadata.create_all` (`AUTO_MIGRATE=false`).
- **Auth is mocked at the dependency boundary**: tests override `get_current_user_id` (and `get_current_admin`) rather than minting real tokens.
- **"Patch where it's looked up"** - if a route does `from services.storage_service import get_user_profile`, patch `api.routes.users.get_user_profile`, not the source. If it does `from services import storage_service`, patch the whole module reference.
- **AI providers are mocked** through `services/ai_client` / provider modules, so tests run offline without API keys. The `mock_gemini` fixture returns a deterministic sample workout.
- **SSE streaming** (chat and workout generation) always returns HTTP 200; errors are in the stream body, not the status code.

Every new backend module needs at least: one success test, one edge case, one failure test. Use `pytest` fixtures for reusable setups. See `docs/testing.md` for the full guide including fixture reference and patch target table.

## Deployment

- **Self-hosting**: root `Dockerfile` builds one image running FastAPI and serving the built frontend. `docker-compose.yml` runs it with a `./data` volume (SQLite); `docker-compose.postgres.yml` adds PostgreSQL; `docker-compose.homelab.yml` is the standalone loopback-only variant for `AUTH_MODE=none` (binds `127.0.0.1`). Published as `ghcr.io/juliendf/crosspilot` via `.github/workflows/docker-publish.yml` (gated on the test job).
- **Releases**: tag-driven `.github/workflows/release.yml` creates a draft GitHub Release from the matching `docs/CHANGELOG.md` section; the tag must equal `frontend/package.json` `version`. Never create a release by hand from a differing version — bump `frontend/package.json` and add the dated CHANGELOG section first.
- `.dockerignore` and `backend/.dockerignore` MUST exclude `.env`, `serviceAccountKey.json` and local database files.

## Collaboration

- Stage only files you touched; don't revert unrelated changes.
- Keep all git worktrees inside `.worktree/` at the main repo root (git-ignored); never create or attempt to create worktrees or working directories outside the repository (such as `../...`).
- Mention commands, env changes, or doc updates in commit messages.
- No Cursor rules (`.cursor/rules/`) or Copilot rules (`.github/copilot-instructions.md`) exist currently.
