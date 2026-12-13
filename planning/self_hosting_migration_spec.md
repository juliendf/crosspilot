# CrossPilot — Self-Hosting & Dual-Mode Open-Source Migration Specification

> **Purpose:** Implementation-ready engineering spec to migrate CrossPilot from a GCP/Firebase-coupled SaaS to a **zero-cloud-account, single-container, self-hostable open-source application** (`docker compose up -d` + 1 `.env` file) while preserving a **single codebase** that can also run as a managed hosted SaaS (`crosspilot.app`) via environment flags.

---

## 1. How to Use This Specification

### 1.1 Execution Rules for Coding Agents
This spec is divided into **8 sequential phases (Phase 0 → Phase 7)**. Each phase should be implemented on its own branch/PR and verified before starting the next phase.

1. **Read repository conventions first:** Always read [AGENTS.md](../AGENTS.md) before editing code.
2. **Preserve existing API contracts:** Unless a phase explicitly adds or modifies an endpoint, keep existing REST paths, HTTP status codes (including `403` on missing auth header, `401` on invalid/expired token, `429` on quota exceeded, `503` on backend unavailability), and Pydantic JSON schemas identical so the React frontend and test suite do not break.
3. **One phase per session/PR:** Do not implement future phases early. Complete the current phase's verification checks (`pytest`, `npm run build`, `npm run lint`) before moving on.
4. **Stay under ~500 lines per file** and follow the Python/TypeScript style guidelines in `AGENTS.md`.

### 1.2 Copy-Pasteable Prompt Template for Another AI

```text
Read AGENTS.md and planning/self_hosting_migration_spec.md carefully.

Implement ONLY Phase <N> (<Phase Title>) from planning/self_hosting_migration_spec.md.

Constraints:
- Follow all exact file paths, schemas, env vars, and error contracts specified in Phase <N>.
- Do not implement work belonging to later phases.
- Maintain existing API JSON response formats and status codes unless explicitly changed in Phase <N>.
- Update or add unit/integration tests for all new/modified backend code (maintain >=90% backend coverage).

After implementing, run and report the exact output of:
1. cd backend && python -m pytest
2. cd frontend && npm run build && npm run lint
(plus any phase-specific verification commands listed in the spec).
```

### 1.3 Architecture Comparison

| Layer | Current (GCP / Firebase SaaS) | Target (Dual-Mode: Self-Hosted Default + Optional SaaS) |
|---|---|---|
| **Database** | Cloud Firestore (`firebase-admin`) | **SQLAlchemy 2.0 + Alembic** — **SQLite** (`/data/crosspilot.db`) default; **PostgreSQL** via `DATABASE_URL` |
| **Authentication** | Firebase Auth (`firebase_admin.auth` + `firebase/auth` JS SDK) | **Built-in Local Auth** (Argon2id + HS256 JWT + HttpOnly refresh cookie) OR **`AUTH_MODE=none`** (single-user homelab); optional OIDC in Phase 7 |
| **Access Gating** | Mandatory `beta_approved=False` + `BETA_CODE` | **Open by default** (`REQUIRE_INVITE_CODE=false`), optional invite code & registration lock (`ALLOW_REGISTRATION`) |
| **Rate Limits / Tiers** | Always-on Firestore counters (`free` 7/wk, `premium` 30/wk, `elite` ∞) | **Off by default** (`ENABLE_RATE_LIMITS=false`, `DEFAULT_USER_TIER=elite`); **On in SaaS** (`ENABLE_RATE_LIMITS=true`, `DEFAULT_USER_TIER=free`) |
| **Landing Page** | `/` always renders SaaS marketing `LandingPage.tsx` | **Off by default** (`SHOW_LANDING_PAGE=false` → `/` redirects to `/app`); **On in SaaS** (`SHOW_LANDING_PAGE=true`) |
| **Packaging / Serving** | Cloud Run + Firebase Hosting + baked `VITE_API_URL` | **Single multi-arch Docker image** (`linux/amd64`, `linux/arm64`), FastAPI serves `frontend/dist` + `/api/*` on port `8000` with relative URLs |
| **AI Provider** | `google.genai` hardcoded in `gemini_service.py` / `training_plan_service.py` | **Multi-provider (Phase 4, pre-launch)**: **Gemini** OR **any OpenAI-compatible endpoint** (OpenAI, OpenRouter, Ollama, vLLM), configurable via `.env` or Admin UI |

### 1.4 Phase Dependency Overview

```text
Phase 0 (Centralized Config + GET /api/config)
   │
   ▼
Phase 1 (Firestore ──► SQLAlchemy + Alembic: SQLite default / Postgres optional)
   │
   ▼
Phase 2 (Firebase Auth ──► Local JWT/Cookie Auth + AUTH_MODE=none)
   │
   ▼
Phase 3 (Dual-Mode UX: Hide SaaS Gating/Quotas/Landing by Default)
   │
   ▼
Phase 4 (Multi-Provider AI: Gemini + Any OpenAI-Compatible Endpoint + Admin UI)
   │
   ▼
Phase 5 (Single-Container Docker + Relative API URLs + GHCR Multi-Arch CI)
   │
   ▼
Phase 6 (Secret Audit + LICENSE + OSS README/Cleanup ──► Public Release)
   │
   ▼
Phase 7 (Post-Launch: Optional Homelab OIDC SSO)
```

---

## 2. Target Environment Variables & Dual-Mode Configuration Matrix

All runtime configuration is centralized in `backend/config.py` (Phase 0). The frontend fetches non-secret flags at runtime from `GET /api/config`—**never** bake runtime behavior into Vite build-time `VITE_*` env vars.

| Variable | Type | Self-Hosted Default | Hosted SaaS (`crosspilot.app`) | Purpose |
|---|---|---|---|---|
| `ENVIRONMENT` | `str` | `production` | `production` | `development` or `production`. Controls reload/dev warnings. |
| `DATABASE_URL` | `str` | `sqlite:////data/crosspilot.db` | `postgresql+psycopg://user:pass@host:5432/crosspilot` | SQLAlchemy DB URL. Parent directory for SQLite is auto-created. |
| `SECRET_KEY` | `str` | *(required in `AUTH_MODE=local`)* | Random 64-char secret | HMAC key for signing JWTs. Required when `AUTH_MODE=local`. |
| `AUTH_MODE` | `local \| none` | `local` | `local` | `local`: email/password accounts. `none`: single-user no-login mode (homelab behind LAN/VPN/reverse-proxy auth). |
| `ALLOW_REGISTRATION` | `bool` | `true` | `true` | If `false`, `POST /api/auth/register` returns `403` and UI hides Sign Up. |
| `REQUIRE_INVITE_CODE` | `bool` | `false` | `false` (or `true` for closed beta) | If `true`, registration requires `INVITE_CODE` (or `BETA_CODE`). |
| `INVITE_CODE` | `str` | `""` | `""` (or secret code) | Invite code required when `REQUIRE_INVITE_CODE=true`. Falls back to legacy `BETA_CODE` if set. |
| `ADMIN_EMAIL` | `str` | `""` | `admin@crosspilot.app` | Email auto-promoted to `role=admin` on registration. If unset, the **first registered user** becomes `admin`. |
| `ENABLE_RATE_LIMITS` | `bool` | `false` | `true` | Enables weekly tier generation limits and 1-active-plan free-tier cap. |
| `DEFAULT_USER_TIER` | `free \| premium \| elite` | `elite` (when rate limits off) / `free` | `free` | Default tier assigned on registration/profile creation. |
| `SHOW_LANDING_PAGE` | `bool` | `false` | `true` | If `false`, `/` routes directly to `/app` (or `/login`). |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `int` | `60` | `60` | JWT access token lifetime in minutes. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `int` | `30` | `30` | Opaque refresh cookie lifetime in days. |
| `COOKIE_SECURE` | `bool` | `false` | `true` | Sets `Secure` flag on refresh cookie (`false` allows plain HTTP on `localhost`/LAN). |
| `AI_PROVIDER` | `gemini \| openai_compatible` | `gemini` | `gemini` | Active LLM backend (`gemini` or any OpenAI-compatible `/v1` API). |
| `GEMINI_API_KEY` | `str` | *(user's key if `gemini`)* | SaaS Gemini key | Google Gemini API key (used when `AI_PROVIDER=gemini`). |
| `GEMINI_MODEL` | `str` | `gemini-3.5-flash-lite` | `gemini-3.5-flash-lite` | Gemini model identifier. |
| `AI_BASE_URL` | `str` | `""` | `""` | Base URL for `openai_compatible` (e.g. `https://api.openai.com/v1`, `https://openrouter.ai/api/v1`, `http://host.docker.internal:11434/v1`). |
| `AI_API_KEY` | `str` | `""` | `""` | API key for `openai_compatible` (falls back to `OPENAI_API_KEY`; optional for local Ollama/vLLM). |
| `AI_MODEL` | `str` | `""` | `""` | Model name for `openai_compatible` (e.g. `gpt-4o-mini`, `llama3.1:8b`, `qwen2.5:14b`). |
| `AI_TIMEOUT_SECONDS` | `float` | `20.0` | `20.0` | Per-request LLM timeout in seconds (set `90.0`+ for local CPU/GPU Ollama). |
| `AI_SUPPORTS_JSON_MODE` | `auto \| true \| false` | `auto` | `auto` | Controls `response_format={"type": "json_object"}` on OpenAI-compatible endpoints (`auto` retries without it on 400/422). |
| `AI_SUPPORTS_TOOLS` | `auto \| true \| false` | `auto` | `auto` | Controls OpenAI `tools` function-calling for Coach H `update_workout` (`auto` falls back gracefully on 400/422). |
| `ALLOW_UI_AI_CONFIG` | `bool` | `true` | `false` | Allows admin users to configure/test the LLM provider from the Admin UI (`false` locks SaaS to env vars). |
| `ALLOWED_ORIGINS` | `str` | `http://localhost:5173` | `https://crosspilot.app` | Comma-separated CORS origins (only needed when UI & API are on different origins). |
| `STATIC_DIR` | `str` | `/app/static` | `/app/static` | Directory containing built `frontend/dist`. If present, FastAPI serves the SPA. |
| `TZ` | `str` | `UTC` | `UTC` | Standard IANA timezone (e.g. `Europe/Paris`, `America/New_York`) for local-day WOD lookup, login active-day tracking, and weekly reset boundaries (falls back to `UTC` if invalid). |
| `CUSTOM_KNOWLEDGE_PATH` | `str` | `/data/custom_knowledge.md` | `""` | Optional user-mounted Markdown file appended to the AI coaching knowledge base (capped at 20,000 chars). |

---

## 3. Phase 0 — Centralized Config & Public Runtime Config Endpoint

**Goal:** Replace scattered `os.getenv(...)` lookups with a typed, testable configuration module and expose non-secret runtime flags to the frontend via `GET /api/config`.

### 3.1 Files to Create / Modify
1. **Create `backend/config.py`**
   - Define `Settings(BaseModel)` (using explicit env parsing or `pydantic-settings`; `BaseModel` with `@lru_cache def get_settings() -> Settings` avoids adding extra deps if preferred, or add `pydantic-settings` to `requirements.in`).
   - Include all variables from Section 2 with exact types and defaults.
   - Add helper logic:
     - `effective_invite_code`: returns `INVITE_CODE or BETA_CODE` (preserving backward compatibility with `BETA_CODE`).
     - `effective_default_tier`: if `DEFAULT_USER_TIER` is unset, return `"elite"` when `not enable_rate_limits`, else `"free"`.
     - `validate_startup()`: if `auth_mode == "local"` and (`not secret_key` or `len(secret_key) < 32`) when `environment == "production"`, log a clear error and raise `RuntimeError` (in `development` or `pytest`, allow a deterministic dev fallback with a warning so tests don't break).
   - Provide `reset_settings_cache()` for tests.
2. **Create `backend/api/routes/config.py`**
   - Define `PublicConfigResponse(BaseModel)` (camelCase JSON fields matching project style):
     ```python
     class PublicConfigResponse(BaseModel):
         authMode: Literal["local", "none"]
         allowRegistration: bool
         requireInviteCode: bool
         enableRateLimits: bool
         showLandingPage: bool
         allowUiAiConfig: bool
         needsSetup: bool
         aiProvider: str
         version: str
     ```
   - `needsSetup`: `True` when `authMode == "local"` and the `users` table has `0` users; always `False` when `authMode == "none"` or once at least 1 user exists (default to `False` in Phase 0 before Phase 1 DB exists, then wire the `users` count check in Phase 2).
   - Implement `GET /api/config` (no auth dependency) reading `get_settings()`. Never return `secret_key`, `gemini_api_key`, `database_url`, `invite_code`, or `admin_email`.
3. **Modify `backend/main.py`**
   - Register `config.router`.
   - Update `ALLOWED_ORIGINS` parsing to read from `get_settings().allowed_origins_list`.
   - Keep existing `GET /`, `/health`, `/healthz`, `/readyz` intact.

### 3.2 Phase 0 Verification
- Add `backend/tests/test_config.py` covering:
  - Self-hosted default values (`enableRateLimits=False`, `requireInviteCode=False`, `showLandingPage=False`, `authMode="local"`).
  - SaaS env overrides (`ENABLE_RATE_LIMITS=true`, `SHOW_LANDING_PAGE=true`, `INVITE_CODE` / `BETA_CODE` fallback).
  - `GET /api/config` returns HTTP 200 with expected keys and never exposes secret fields.
- Run:
  - `cd backend && python -m pytest`
  - `cd frontend && npm run build && npm run lint`

---

## 4. Phase 1 — Replace Firestore with SQLAlchemy (SQLite Default + PostgreSQL Optional)

**Goal:** Eliminate all Firestore reads/writes/transactions while preserving **100% of existing route contracts and data shapes**. Keep `firebase-admin` temporarily *only* for `auth` (`verify_firebase_token` and `admin_service` auth calls), which are removed in Phase 2.

### 4.1 Dependencies (`backend/requirements.in` & `backend/requirements.txt`)
Add to `backend/requirements.in`:
- `sqlalchemy>=2.0.30,<3.0`
- `alembic>=1.13,<2.0`
- `psycopg[binary]>=3.2,<4.0` (enables `postgresql+psycopg://...` without needing `libpq-dev` at build time)

Regenerate `backend/requirements.txt` (e.g. `uv pip compile requirements.in -o requirements.txt --python-version 3.11 --no-header` or `pip-compile`).

### 4.2 Relational Database Schema (`backend/db/models.py`)

Use SQLAlchemy 2.0 `DeclarativeBase` + `Mapped[]` / `mapped_column()`. Store nested/polymorphic objects (`TimerConfig`, `TrainingPlan.weeks`, `FeedbackMetadata`, `engagement_metrics`) in `JSON` columns so schemas remain clean and PostgreSQL/SQLite compatible.

1. **`users`**
   - `id: Mapped[str]` — `String(128)`, PK (UUID string, or Firebase UID during transitional Phase 1)
   - `email: Mapped[Optional[str]]` — `String(320)`, unique, nullable, indexed
   - `password_hash: Mapped[Optional[str]]` — `String(255)`, nullable (populated in Phase 2)
   - `name: Mapped[str]` — `String(100)`, default `"Athlete"`
   - `fitness_level: Mapped[str]` — `String(32)`, default `"Intermediate"`
   - `tier: Mapped[str]` — `String(16)`, default `"free"`
   - `role: Mapped[str]` — `String(16)`, default `"user"`
   - `beta_approved: Mapped[bool]` — `Boolean`, default `True`
   - `profile_json: Mapped[dict]` — `JSON`, default `dict` (stores `age`, `gender`, `additional_info`, `primary_goal`, `target_race_date`, `training_days_per_week`, `preferred_session_duration`, `current_injuries`, `movement_restrictions`, `medical_conditions`, `hyrox_experience`, `running_background`, `strength_background`, `weakest_station`, `strongest_station`)
   - `engagement_json: Mapped[dict]` — `JSON`, default `dict` (stores `totalWorkoutsGenerated`, `loginCount`, `lastLoginAt`, `activeDays`)
   - `created_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default
   - `updated_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default + onupdate

2. **`workouts`**
   - `id: Mapped[str]` — `String(64)`, PK (UUID)
   - `user_id: Mapped[str]` — `String(128)`, `ForeignKey("users.id", ondelete="CASCADE")`, indexed
   - `title: Mapped[str]` — `String(255)`
   - `markdown_content: Mapped[str]` — `Text`
   - `timer_config_json: Mapped[dict]` — `JSON`
   - `coach_notes: Mapped[Optional[str]]` — `Text`, nullable
   - `completed: Mapped[bool]` — `Boolean`, default `False`
   - `completed_at: Mapped[Optional[str]]` — `String(64)`, nullable
   - `score: Mapped[Optional[str]]` — `String(255)`, nullable
   - `rating: Mapped[Optional[int]]` — `Integer`, nullable
   - `created_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default
   - Index: `ix_workouts_user_created` on `(user_id, created_at)`

3. **`shared_workouts`**
   - `id: Mapped[str]` — `String(64)`, PK (`secrets.token_urlsafe(16)`)
   - `workout_json: Mapped[dict]` — `JSON` (**must NOT store `user_id`**, preserving the privacy invariant in `firestore_service.create_shared_workout`)
   - `created_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default

4. **`training_plans`**
   - `id: Mapped[str]` — `String(64)`, PK (UUID)
   - `user_id: Mapped[str]` — `String(128)`, `ForeignKey("users.id", ondelete="CASCADE")`, indexed
   - `goal: Mapped[str]` — `String(200)`
   - `target_date: Mapped[Optional[str]]` — `String(64)`, nullable
   - `weeks_total: Mapped[int]` — `Integer`
   - `training_days_per_week: Mapped[int]` — `Integer`
   - `status: Mapped[str]` — `String(32)`, default `"active"`
   - `completed_sessions_count: Mapped[int]` — `Integer`, default `0`
   - `total_sessions_count: Mapped[int]` — `Integer`, default `0`
   - `weeks_json: Mapped[list]` — `JSON`, default `list` (macrocycle week objects + mirrored session briefs)
   - `created_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default
   - Indexes: `(user_id, created_at)`, `(user_id, status)`

5. **`training_plan_sessions`**
   - `plan_id: Mapped[str]` — `String(64)`, `ForeignKey("training_plans.id", ondelete="CASCADE")`, primary_key=True
   - `session_id: Mapped[str]` — `String(32)`, primary_key=True (e.g. `w1_d2`)
   - `user_id: Mapped[str]` — `String(128)`, indexed
   - `week_number: Mapped[int]` — `Integer`
   - `day: Mapped[int]` — `Integer`
   - `phase: Mapped[str]` — `String(40)`
   - `session_label: Mapped[str]` — `String(140)`
   - `focus: Mapped[str]` — `String(80)`
   - `target_duration_minutes: Mapped[int]` — `Integer`
   - `intensity: Mapped[str]` — `String(40)`
   - `brief_description: Mapped[str]` — `String(220)`
   - `status: Mapped[str]` — `String(32)`, default `"pending"`
   - `perceived_difficulty: Mapped[Optional[str]]` — `String(32)`, nullable
   - `notes: Mapped[Optional[str]]` — `Text`, nullable
   - `completed_at: Mapped[Optional[str]]` — `String(64)`, nullable
   - `has_workout: Mapped[bool]` — `Boolean`, default `False`
   - `workout_json: Mapped[Optional[dict]]` — `JSON`, nullable (cached `GeneratedWorkout` dict)

6. **`wods`**
   - `id: Mapped[str]` — `String(64)`, PK (UUID)
   - `date: Mapped[str]` — `String(10)`, indexed (`YYYY-MM-DD`)
   - `workout_json: Mapped[dict]` — `JSON`
   - `created_by: Mapped[str]` — `String(128)`
   - `created_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default

7. **`feedback`**
   - `id: Mapped[str]` — `String(64)`, PK (UUID)
   - `user_id: Mapped[str]` — `String(128)`, indexed (no FK cascade required if anonymous feedback retention is desired, or cascade on delete—keep consistent with `delete_user_data`)
   - `rating: Mapped[int]` — `Integer`
   - `category: Mapped[str]` — `String(64)`
   - `message: Mapped[str]` — `Text`
   - `metadata_json: Mapped[dict]` — `JSON`
   - `user_context_json: Mapped[dict]` — `JSON`
   - `read: Mapped[bool]` — `Boolean`, default `False`
   - `created_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default, indexed

8. **`rate_limits`**
   - `user_id: Mapped[str]` — `String(256)`, primary_key=True
   - `week_start: Mapped[str]` — `String(10)`, primary_key=True (`YYYY-MM-DD`)
   - `count: Mapped[int]` — `Integer`, default `0`

9. **`rate_limit_windows`**
   - `limiter: Mapped[str]` — `String(64)`, primary_key=True
   - `user_id: Mapped[str]` — `String(256)`, primary_key=True
   - `window_bucket: Mapped[int]` — `BigInteger`, primary_key=True
   - `window_end: Mapped[datetime]` — `DateTime(timezone=True)`, indexed
   - `count: Mapped[int]` — `Integer`, default `0`

10. **`regeneration_events`**
    - `id: Mapped[str]` — `String(64)`, PK (UUID)
    - `session_id: Mapped[str]` — `String(128)`, indexed (replaces direct Firestore query in `workouts.py:370`)
    - `user_id: Mapped[str]` — `String(128)`, indexed
    - `is_regeneration: Mapped[bool]` — `Boolean`
    - `attempt_number: Mapped[int]` — `Integer`
    - `preset: Mapped[str]` — `String(100)`
    - `intensity_band: Mapped[str]` — `String(16)` (`low` | `medium` | `high`)
    - `created_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default
    - Index: `(is_regeneration, created_at)`

*(Note: `refresh_tokens` table is added in Phase 2 via a second Alembic migration.)*

### 4.3 Engine, SQLite Pragmas & Alembic Setup
1. **Create `backend/db/__init__.py` and `backend/db/session.py`:**
   - Build engine from `get_settings().database_url`.
   - If URL starts with `sqlite`:
     - Ensure parent directory exists for file-backed SQLite (`sqlite:///...` or `sqlite:////data/...`, ignore `:memory:`).
     - Pass `connect_args={"check_same_thread": False}` (and `StaticPool` when `:memory:` in tests).
     - Attach `@event.listens_for(engine, "connect")` listener setting:
       - `PRAGMA journal_mode=WAL;`
       - `PRAGMA foreign_keys=ON;`
       - `PRAGMA busy_timeout=5000;`
   - Expose `SessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False)` and `@contextmanager def get_db_session() -> Iterator[Session]`.
   - Note for Phase 1 transitional compatibility: **do not** enforce `FOREIGN KEY` failures when saving workouts/plans for a Firebase UID that hasn't hit `/profile` yet, OR ensure `storage_service` auto-upserts a minimal `users` row (`_ensure_user_exists(session, user_id)`) before inserting child rows (`workouts`, `training_plans`, `rate_limits`). **Auto-upserting the `users` row inside `storage_service` is strongly recommended** so `ON DELETE CASCADE` works cleanly without breaking existing routes or tests.
2. **Initialize Alembic (`backend/alembic.ini` + `backend/alembic/`):**
   - `env.py` reads `get_settings().database_url` and imports `Base.metadata` from `db.models`.
   - Generate `0001_initial_schema.py` covering all 10 tables above.
   - Add a `run_migrations()` helper called during FastAPI `lifespan` (only for file-backed DBs or controlled via `AUTO_MIGRATE=true`, default `true`).

### 4.4 Service-by-Service Migration Details

1. **Create `backend/services/storage_service.py` (replacing `backend/services/firestore_service.py`):**
   Implement the exact same function names, parameter lists, and return dicts as `firestore_service.py`:
   - `save_workout(user_id: str, workout_data: GeneratedWorkout) -> str`
   - `increment_user_workout_count(user_id: str) -> None`
   - `record_user_login(user_id: str) -> None` (prune `activeDays` > 29 days, increment `loginCount` once per UTC day)
   - `compute_active_days_last_30(active_days: dict | None) -> int` (pure helper, unchanged)
   - `get_user_workouts(user_id: str, limit: int = 20) -> list[dict]` (return dicts with `id`, `userId`, `createdAt` as ISO string, `title`, `markdownContent`, `timerConfig`, `coachNotes`, `completed`, `completedAt`, `score`, `rating`)
   - `get_workout(workout_id: str) -> dict | None`
   - `delete_workout(workout_id: str, user_id: str) -> bool` (preserve `HTTPException(403)` when owner differs; raise `ValueError`/`Exception("Workout not found")` or `HTTPException(404)` matching existing test expectations—check `tests/test_workouts_routes.py` & `tests/test_firestore_service.py`)
   - `get_user_profile(user_id: str) -> dict` (return `{}` if not found, else merged flat dict of core columns + `profile_json` + `engagement_metrics: engagement_json` + `id`)
   - `update_user_profile(user_id: str, profile_data: dict) -> dict` (upsert user row, splitting known columns vs `profile_json` keys; use `flag_modified` when mutating JSON fields)
   - `get_all_users() -> list[dict]`
   - `delete_user_data(user_id: str) -> None` (delete user row—cascade cleans workouts & training plans—plus delete user's `rate_limits`, `rate_limit_windows`, `feedback`, `regeneration_events`)
   - `save_wod(wod_data: dict) -> str`, `get_wod_by_date(date: str) -> dict | None`, `get_recent_wods(limit: int = 30) -> list[dict]`, `delete_wod_service(wod_id: str) -> bool`
   - `is_safe_document_id(value: object) -> bool` (keep exact validation `bool(value) and isinstance(value, str) and "/" not in value and len(value) <= 1500` for input safety)
   - `create_shared_workout(user_id: str, workout_data: dict) -> str` (uses `secrets.token_urlsafe(16)`, stores NO `user_id`)
   - `get_shared_workout(share_id: str) -> dict | None`
   - `save_feedback(feedback_data: dict) -> str`, `get_all_feedback(limit: int = 100) -> list[dict]`, `delete_feedback_service(feedback_id: str) -> bool`
   - `save_training_plan(user_id: str, plan: TrainingPlan) -> TrainingPlan`
   - `get_training_plan(plan_id: str) -> Optional[dict]`
   - `list_user_training_plans(user_id: str, limit: int = 50) -> list[dict]`
   - `list_training_plan_sessions(plan_id: str) -> list[dict]`
   - `get_training_plan_session(plan_id: str, session_id: str) -> Optional[dict]`
   - `update_training_plan_session(plan_id: str, session_id: str, updates: dict) -> Optional[dict]`
     - **CRITICAL:** Must run in a single DB transaction: update `training_plan_sessions`, mirror `_MIRRORED_SESSION_KEYS` (`status`, `perceivedDifficulty`, `notes`, `completedAt`, `hasWorkout`) into `training_plans.weeks_json`, recompute `completed_sessions_count`, and call `sqlalchemy.orm.attributes.flag_modified(plan_row, "weeks_json")` so SQLAlchemy persists the JSON update.
   - `count_active_training_plans(user_id: str) -> int`
   - `delete_training_plan(plan_id: str) -> bool`
   - **New helper:** `list_regeneration_events_by_session(session_id: str) -> list[dict]` (returns `[{"userId": ..., "isRegeneration": ..., ...}]`).

2. **Update `backend/api/routes/workouts.py`:**
   - Replace `from services import firestore_service` → `from services import storage_service`.
   - At line 370 (`_query_session_events`), replace `__import__("firebase_admin").firestore.client()` with `storage_service.list_regeneration_events_by_session(request.sessionId)` and update `_session_owners` / `_count_regens` helpers to read plain dicts instead of Firestore DocumentSnapshots.
   - Check `settings.enable_rate_limits` when deciding whether weekly quotas apply (or delegate cleanly inside `rate_limit.py` so route code stays clean).

3. **Update all other route & service imports:**
   - `backend/api/deps.py`, `backend/api/routes/users.py`, `backend/api/routes/feedback.py`, `backend/api/routes/wods.py`, `backend/api/routes/chat.py`, `backend/api/routes/training_plans.py`, `backend/api/routes/training_plan_sessions.py`, `backend/services/admin_service.py`: switch imports from `services.firestore_service` to `services.storage_service`.
   - Delete `backend/services/firestore_service.py` once no imports remain.

4. **Update `backend/api/middleware/rate_limit.py`:**
   - Replace `FirestoreRateLimiter` with `DatabaseRateLimiter` backed by `rate_limits` and `rate_limit_windows` tables using atomic DB transactions:
     - On SQLite, use `BEGIN IMMEDIATE` (or `session.connection().execute(text("BEGIN IMMEDIATE"))` / retry on lock) so concurrent requests cannot race past `max_requests`.
     - On PostgreSQL, use `SELECT ... FOR UPDATE` (or `INSERT ... ON CONFLICT DO UPDATE`).
   - Preserve public symbols expected by routes/tests: `LIMITS`, `RateLimitUnavailable`, `check_rate_limit`, `get_user_usage`, `get_users_usage_batch`, `reset_rate_limit_circuit_breaker`, `chat_limiter`, `beta_code_limiter`, `regen_free_limiter` (keep `FirestoreRateLimiter` as a deprecated alias to `DatabaseRateLimiter` only if tests import it directly, otherwise update those tests too).
   - **Dual-mode behavior:**
     - When `get_settings().enable_rate_limits` is `False`:
       - `get_user_usage(user_id, tier)` returns `{"count": <count>, "limit": -1, "weekStart": week_str}`.
       - `check_rate_limit(user_id, tier, skip_increment=...)` still validates `user_id`, records count if not `skip_increment`, and returns `True` (unlimited).
       - Keep `chat_limiter`, `beta_code_limiter`, and `login_limiter` active as basic abuse/brute-force protection (or configurable), while `regen_free_limiter` isn't needed when weekly quota is disabled.

5. **Update `backend/services/analytics_service.py`:**
   - `log_generation_event(...)`: insert a row into `regeneration_events`.
   - `get_regeneration_analytics()`: compute `totalGenerations`, `totalRegenerations`, `last30DaysGenerations`, `last30DaysRegenerations`, `byPreset`, and `byIntensityBand` via SQL queries on `regeneration_events` (return the exact `RegenerationAnalytics` Pydantic model).

6. **Update `backend/main.py`:**
   - Remove `from firebase_admin import firestore`.
   - In `GET /readyz`, run `await asyncio.to_thread(_check_db)` executing `SELECT 1` via SQLAlchemy and return `{"status": "ready", "checks": {"api": "healthy", "database": "healthy"}}` (503 on failure). Note: if any existing test asserts `"firestore"` key in `/readyz`, update `tests/test_auth.py` accordingly.

7. **Update `backend/tests/conftest.py` and test suite:**
   - Remove `_fb_firestore_module` patching; keep Firebase Auth mock *only* until Phase 2.
   - Add an autouse or fixture-scoped in-memory SQLite engine (`sqlite:///:memory:` with `StaticPool` + `Base.metadata.create_all`) so all service/route tests run deterministically with zero external services.
   - Replace `backend/tests/test_firestore_service.py` with `backend/tests/test_storage_service.py` testing real SQLite CRUD, transactions, cascade deletes, `update_training_plan_session` mirroring, and `list_regeneration_events_by_session`.
   - Update `test_rate_limit.py`, `test_rate_limit_middleware.py`, `test_analytics_service.py`, `test_regenerate_routes.py`, `test_auth.py` where they previously mocked Firestore internals.

### 4.5 Phase 1 Verification
- `grep -rn "firestore" backend/ --exclude-dir=__pycache__ --exclude-dir=htmlcov` returns **zero** matches.
- `cd backend && alembic upgrade head` succeeds against a clean SQLite file.
- `cd backend && python -m pytest --cov=. --cov-fail-under=90` passes completely.
- `cd frontend && npm run build && npm run lint` passes.

---

## 5. Phase 2 — Replace Firebase Auth with Local Auth + Single-User Mode (`AUTH_MODE=none`)

**Goal:** Remove `firebase-admin` (backend) and `firebase` (frontend) completely, replacing them with self-contained email/password authentication + single-user no-auth homelab mode.

### 5.1 Backend Dependencies
- Add to `backend/requirements.in`:
  - `pwdlib[argon2]>=0.2.1` (Argon2id password hashing)
  - `pyjwt>=2.9,<3.0` (promote to direct dependency; already used transitively)
- Remove from `backend/requirements.in`:
  - `firebase-admin`
  - Update `httpx` comment (`httpx==0.28.1` or `>=0.28.1`).
- Recompile `backend/requirements.txt` (this also drops `google-cloud-firestore`, `google-cloud-storage`, `grpcio`, etc., shrinking the Docker image significantly).

### 5.2 Database Migration `0002_refresh_tokens.py`
Add `refresh_tokens` table to `backend/db/models.py`:
- `id: Mapped[str]` — `String(64)`, PK (UUID)
- `user_id: Mapped[str]` — `String(128)`, `ForeignKey("users.id", ondelete="CASCADE")`, indexed
- `token_hash: Mapped[str]` — `String(64)`, unique, indexed (SHA-256 hex digest of raw opaque token)
- `expires_at: Mapped[datetime]` — `DateTime(timezone=True)`
- `revoked_at: Mapped[Optional[datetime]]` — `DateTime(timezone=True)`, nullable
- `created_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default

### 5.3 Backend Auth Implementation
1. **Create `backend/models/auth.py`:**
   - `RegisterRequest`: `email` (normalized lowercase, validated), `password` (`min_length=8, max_length=128`), `name` (`min_length=1, max_length=100`), `inviteCode: Optional[str] = None`.
   - `LoginRequest`: `email`, `password`.
   - `AuthUser`: `id: str`, `email: Optional[str]`, `name: str`, `role: UserRole`, `tier: UserTier`, `beta_approved: bool`.
   - `AuthResponse`: `accessToken: str`, `tokenType: str = "bearer"`, `user: AuthUser`.
   - `TokenRefreshResponse`: `accessToken: str`, `tokenType: str = "bearer"`.
2. **Create `backend/services/auth_service.py`:**
   - `hash_password(password: str) -> str` & `verify_password(plain: str, hashed: str) -> bool` using `pwdlib.PasswordHash.recommended()` (Argon2id).
   - `create_access_token(user_id: str, role: str) -> str` (HS256 via `pyjwt`, claims: `sub`, `role`, `type="access"`, `iat`, `exp`).
   - `decode_access_token(token: str) -> dict` (validates signature, `exp`, `type == "access"`).
   - `issue_refresh_token(user_id: str) -> str` (generates `secrets.token_urlsafe(48)`, stores SHA-256 hash in `refresh_tokens`).
   - `rotate_refresh_token(raw_token: str) -> tuple[str, AuthUser]` (verifies not expired/revoked, revokes old token, issues new refresh token + returns user).
   - `revoke_refresh_token(raw_token: str) -> None`.
   - `register_user(...)`:
     - Check `settings.allow_registration` (raise `403` if false).
     - Check `settings.require_invite_code`: if true, compare `inviteCode` with `settings.effective_invite_code` using `hmac.compare_digest` (raise `403` if invalid).
     - Reject duplicate email with `409 Conflict`.
     - Inside a transaction, check if `users` table is empty (`SELECT COUNT(*) FROM users`): **if 0 users exist OR `email == settings.admin_email.lower()`, assign `role="admin"`**; otherwise `role="user"`.
     - Set `tier = settings.effective_default_tier` and `beta_approved = True` (since invite code was already verified when required, or not required).
   - `authenticate_user(email: str, password: str) -> AuthUser`: constant-time password verify; raise `401` on invalid credentials.
   - `ensure_local_single_user() -> AuthUser`: for `AUTH_MODE=none`, atomically get-or-create user `id="local-user"` with `name="Athlete"`, `role="admin"`, `tier="elite"`, `beta_approved=True`.
3. **Create `backend/api/routes/auth.py`:**
   - `POST /api/auth/register` (rate-limited by client IP or global register limiter; sets `cp_refresh_token` `HttpOnly`, `SameSite=lax`, `Path=/api/auth`, `Secure=settings.cookie_secure` cookie; returns `AuthResponse`).
   - `POST /api/auth/login` (rate-limited via `DatabaseRateLimiter("login", 10, 300)` keyed by normalized email/IP; sets refresh cookie; returns `AuthResponse`).
   - `POST /api/auth/refresh` (reads `cp_refresh_token` cookie; rotates token; sets new cookie; returns `TokenRefreshResponse`; returns `401` if missing/invalid/revoked).
   - `POST /api/auth/logout` (revokes refresh token from cookie and deletes cookie).
   - `POST /api/auth/change-password` (authenticated via `get_current_user_id`; returns `400` in `AUTH_MODE=none`; accepts `{ currentPassword, newPassword }`, verifies current password, updates `password_hash`, revokes all existing `refresh_tokens` for the user, and issues a fresh refresh cookie).
   - `GET /api/auth/me` (depends on `get_current_user_id`; returns `AuthUser`).
   - Register `auth.router` in `backend/main.py`.
   - Also wire `needsSetup` in `GET /api/config` (`authMode == "local"` and `COUNT(users) == 0`).
4. **Update `backend/api/middleware/auth.py`:**
   - Remove all `firebase_admin` imports and `_EmulatorCredential`.
   - Rename `verify_firebase_token` → `get_current_user_id`:
     - If `settings.auth_mode == "none"`: call `ensure_local_single_user()` (cached after first check or lightweight query) and return `"local-user"`.
     - If `settings.auth_mode == "local"`:
       - If `credentials is None`: raise `HTTPException(403, "Not authenticated")` (preserves existing missing-header status code contract).
       - Decode JWT via `auth_service.decode_access_token(token)`:
         - `jwt.ExpiredSignatureError` → `401 "Token expired"`
         - `jwt.InvalidTokenError` → `401 "Invalid token"`
         - Return `payload["sub"]`.
   - Update all imports of `verify_firebase_token` across `api/deps.py` and `api/routes/*.py` to `get_current_user_id`.
5. **Update `backend/services/admin_service.py` & `backend/api/routes/admin.py`:**
   - Remove `from firebase_admin import auth`.
   - `list_users_service`: `email` is already in `users` returned by `storage_service.get_all_users()` — delete `_fetch_email_map()` Firebase batch call!
   - `delete_user_service`: `storage_service.delete_user_data(target_user_id)` deletes the user row (cascading workouts, training plans, refresh tokens) — remove `auth.delete_user(...)`.
   - Add `POST /api/admin/users/{user_id}/reset-password` (admin-only): generates a cryptographically random 16-char temporary password, updates `password_hash`, revokes all `refresh_tokens` for that user, and returns `{ temporaryPassword }` once for out-of-band sharing (no SMTP needed).
6. **Create `backend/cli.py` (No-SMTP Recovery Escape Hatch):**
   - Run via `docker exec crosspilot python -m cli <command>`:
     - `python -m cli reset-password <email> [--password <new_pw>]`: generates a random password if `--password` is omitted (or prompts interactively), hashes with Argon2id, updates `users.password_hash`, and revokes all `refresh_tokens` for that user.
     - `python -m cli promote-admin <email>`: sets `role="admin"` and `beta_approved=True` for the matching account.

### 5.4 Frontend Auth Implementation
1. **Remove Firebase SDK:**
   - Remove `firebase` from `frontend/package.json` and run `npm install` to update `package-lock.json`.
   - Delete `frontend/src/firebase.ts`.
   - Remove `'firebase-auth': ['firebase/app', 'firebase/auth']` from `manualChunks` in `frontend/vite.config.ts`.
   *(Note: Google OAuth login is removed here; optional homelab OIDC SSO is added in Phase 7.)*
2. **Rewrite `frontend/src/services/authService.ts`:**
   - Keep in-memory `accessToken: string | null` + `getAccessToken()` / `setAccessToken(token)`. (Never store JWTs in `localStorage` if refresh uses `HttpOnly` cookies, or use short-lived in-memory access token + cookie refresh on page reload.)
   - Implement:
     - `fetchPublicConfig(): Promise<PublicConfig>` (`GET /api/config`)
     - `register(email, password, name, inviteCode?)` → `POST /api/auth/register` (`withCredentials: true`), stores access token, returns `AuthUser`
     - `login(email, password)` → `POST /api/auth/login` (`withCredentials: true`), stores access token, returns `AuthUser`
     - `refreshAccessToken(): Promise<string | null>` → `POST /api/auth/refresh` (`withCredentials: true`), deduplicated via a single in-flight promise so parallel 401s only trigger one refresh call
     - `logout()` → `POST /api/auth/logout` (`withCredentials: true`), clears in-memory access token
     - `getMe(): Promise<AuthUser>` → `GET /api/auth/me`
3. **Update `frontend/src/services/apiClient.ts`:**
   - Default `API_BASE_URL` to `import.meta.env.VITE_API_URL ?? ''` (empty string = **same-origin relative `/api/...` paths** in production!).
   - Set `withCredentials: true` on the Axios instance so refresh cookies work cleanly in both same-origin and CORS dev setups.
   - Request interceptor: attach `Authorization: Bearer ${getAccessToken()}` if present.
   - Response interceptor: on `401` (excluding `/api/auth/login`, `/api/auth/register`, `/api/auth/refresh`), call `refreshAccessToken()` once, retry original request with new token; on refresh failure, clear session/redirect to `/login`.
4. **Update `frontend/src/services/workoutService.ts`:**
   - Replace all 3 occurrences of `getAuth().currentUser.getIdToken()` and hardcoded `VITE_API_URL` (`generateWorkoutStream`, `streamCoachChat`, and regenerate/save fetch calls) with `getAccessToken()` (plus a single `refreshAccessToken()` retry if token missing) and `${API_BASE_URL}/api/...` imported from `apiClient.ts` (defaulting to `''`).
5. **Update `frontend/src/context/AuthContext.tsx`:**
   - Replace `firebase/auth` `User` with `AuthUser` (`{ id: string; email?: string | null; name: string; role: 'user' | 'admin' }`).
   - On mount:
     1. Load `config` from `/api/config` (or `ConfigContext`).
     2. If `config.authMode === 'none'`: call `getMe()` + `getUserProfile()` directly → user is immediately authenticated with no login screen.
     3. If `config.authMode === 'local'`: call `refreshAccessToken()`; if it succeeds, call `getMe()` + `getUserProfile()`; if it returns `null`, set `currentUser = null` and `loading = false`.
   - Expose `login`, `register`, `logout` methods on `AuthContext` so components don't talk to auth state ad-hoc.
6. **Update UI Auth Components:**
   - `frontend/src/components/Login.tsx`: remove `firebase/auth` and Google Sign-In button; call `useAuth().login(email, password)`; hide "Create an account" link when `!config.allowRegistration`.
   - `frontend/src/components/Signup.tsx`: remove `firebase/auth` and Google Sign-Up button; call `useAuth().register(email, password, name, inviteCode)`; show invite code input when `config.requireInviteCode === true`; if `!config.allowRegistration`, show "Registration is disabled by the administrator" message.
   - `frontend/src/components/LandingPage.tsx`: remove `signOut` from `firebase/auth` and use `useAuth().logout()`.
   - `frontend/src/components/Navbar.tsx` (and pages passing `onLogout`): when `config.authMode === 'none'`, hide the Sign Out button.
   - `frontend/src/components/Profile.tsx`: add a **"Change Password"** card calling `POST /api/auth/change-password` (hidden when `config.authMode === 'none'`).
   - `frontend/src/components/AdminDashboard.tsx`: add a **"Reset Password"** action button per user row calling `POST /api/admin/users/{user_id}/reset-password` and displaying a copyable one-time temporary password modal.

### 5.5 Phase 2 Verification
- `grep -rn "firebase\|firestore" backend/ frontend/src/` returns **zero** matches.
- Add `backend/tests/test_auth_routes.py` covering:
  - Register first user → promoted to `admin`; second user → `user`.
  - Duplicate email → `409`; `ALLOW_REGISTRATION=false` → `403`; `REQUIRE_INVITE_CODE=true` with wrong/missing code → `403` and valid code → `200`.
  - Login → refresh token rotation → old refresh token rejected → logout revokes token.
  - `POST /api/auth/change-password`, `POST /api/admin/users/{user_id}/reset-password`, and `backend/cli.py` (`reset-password`, `promote-admin`) revoking existing refresh tokens.
  - `AUTH_MODE=none` → unauthenticated requests resolve to `"local-user"` (`admin`) automatically.
- Run `cd backend && python -m pytest --cov=. --cov-fail-under=90` and `cd frontend && npm run build && npm run lint`.

---

## 6. Phase 3 — Dual-Mode SaaS / Self-Hosted UX Polish

**Goal:** Make self-hosted defaults feel purpose-built (no SaaS marketing pages, beta locks, or "upgrade" nags) while keeping SaaS mode 100% functional via environment variables.

### 6.1 Backend Adjustments
1. **`backend/api/routes/users.py`:**
   - On auto-profile creation (if ever triggered), use `tier=settings.effective_default_tier` and `beta_approved=not settings.require_invite_code`.
   - In `POST /api/users/validate-beta-code`, check `settings.effective_invite_code` instead of raw `os.getenv("BETA_CODE")`.
2. **`backend/api/routes/training_plans.py`:**
   - In `_enforce_active_plan_limit(user_id, tier)`: return immediately if `not get_settings().enable_rate_limits` (self-hosters can hold multiple active training plans regardless of tier).
3. **`backend/api/routes/workouts.py`:**
   - Ensure when `not settings.enable_rate_limits`, weekly quota exhaustion (`429`) is never triggered on `/generate`, `/generate/stream`, `/regenerate`, or `chat_with_coach` internal workout updates.
4. **Units (`preferred_units`), Timezone (`TZ`), & Custom Coaching Knowledge (`CUSTOM_KNOWLEDGE_PATH`):**
   - **`backend/models/user.py`:** Add `preferred_units: Literal["metric", "imperial"] = Field(default="metric")` to `UserProfile` and `Optional[Literal["metric", "imperial"]] = None` to `UserProfileUpdate` (stored inside `users.profile_json`; no Alembic migration required).
   - **Prompts (`backend/services/gemini_service.py`, `backend/services/training_plan_service.py`):** Inject the athlete's `preferred_units` into the prompt context (`"Use metric units (kg, m, km)"` vs `"Use imperial units (lb, ft, mi)"`).
   - **Timezone (`TZ`):** Add a `local_today()` helper using `zoneinfo.ZoneInfo(get_settings().tz)` (falling back to UTC on invalid zone) and use it in `storage_service.record_user_login` / `compute_active_days_last_30`, daily WOD "today" checks, and weekly rate-limit week start.
   - **Custom Knowledge (`_load_knowledge_base()` in `backend/services/gemini_service.py`):** When `CUSTOM_KNOWLEDGE_PATH` points to an existing readable file (e.g. `/data/custom_knowledge.md`), append up to 20,000 chars under a `## Custom Coach / Gym Instructions` heading (reloaded when file `mtime` changes so edits apply without container restarts).

### 6.2 Frontend Adjustments
1. **Create `frontend/src/context/ConfigContext.tsx`:**
   - Fetches `GET /api/config` once at app startup (before `AuthProvider` finishes loading) and provides `{ config, configLoading }`.
2. **Update `frontend/src/App.tsx`:**
   - Route `/`: if `config.showLandingPage` is `true`, render `<LandingPage />`; otherwise `<Navigate to="/app" replace />`.
   - In `AUTH_MODE === 'none'`, `/login` and `/signup` redirect to `/app`.
3. **Update `frontend/src/components/ProtectedRoute.tsx`:**
   - Gate `<BetaCodeEntry />` behind `if (config.requireInviteCode && !userProfile?.beta_approved)`.
4. **Update `frontend/src/components/Profile.tsx`, `CustomWorkout.tsx`, `TrainingPlanPage.tsx`:**
   - In `Profile.tsx`: hide the subscription tier badge & weekly usage progress card when `!config.enableRateLimits`; add a **Units (`Metric kg/m` vs `Imperial lb/mi`)** selector bound to `preferred_units`.
   - In `CustomWorkout.tsx`: hide "X sessions remaining" / quota warnings when `!config.enableRateLimits` or `usage.limit === -1`.
   - In `TrainingPlanPage.tsx`: treat `canHoldMultiplePlans = !config.enableRateLimits || tier === 'premium' || tier === 'elite'`, and hide `"Free tier: delete this plan to build another, or upgrade."` when `!config.enableRateLimits`.

### 6.3 Phase 3 Verification
- Test both runtime profiles manually or via integration tests:
  1. **Self-hosted profile:** `AUTH_MODE=none`, `ENABLE_RATE_LIMITS=false`, `SHOW_LANDING_PAGE=false`, `REQUIRE_INVITE_CODE=false` → `/` opens `/app` directly, no sign-out button, no beta gate, no quota/upgrade text, unlimited plans/workouts.
  2. **SaaS profile:** `AUTH_MODE=local`, `ENABLE_RATE_LIMITS=true`, `SHOW_LANDING_PAGE=true`, `REQUIRE_INVITE_CODE=true` → `/` shows `LandingPage`, signup asks for invite code, `free` user capped at 7 workouts/week and 1 active plan.
- Run `cd backend && python -m pytest` and `cd frontend && npm run build && npm run lint`.

---

## 7. Phase 4 — Multi-Provider AI (Gemini + Any OpenAI-Compatible Endpoint + Admin Settings UI)

**Goal:** Let self-hosters plug in **any OpenAI-compatible endpoint** (OpenAI, OpenRouter, Groq, Mistral, DeepSeek, local Ollama, LM Studio, vLLM, LiteLLM) via `.env` **or** via an in-app Admin Settings tab with a **"Test Connection"** button, while keeping Gemini as the zero-config default and locking UI overrides off in SaaS mode (`ALLOW_UI_AI_CONFIG=false`).

### 7.1 Dependencies (`backend/requirements.in` & `backend/requirements.txt`)
Add to `backend/requirements.in`:
- `openai>=1.50,<2.0`
- `cryptography>=43.0` (promote to direct dependency; used for Fernet encryption of DB-stored API keys)

Recompile `backend/requirements.txt`.

### 7.2 Provider Abstraction (`backend/services/ai_client.py` & `backend/services/providers/`)
Refactor [gemini_service.py](../backend/services/gemini_service.py) and [training_plan_service.py](../backend/services/training_plan_service.py) so all LLM calls go through a clean provider interface covering CrossPilot's **3 exact primitives**:

1. **Create `backend/services/providers/base.py`:**
   - Define `ChatTurn(BaseModel)` (`role: Literal["user", "assistant"]`, `content: str`), `ToolDefinition`, and `ChatProviderEvent(BaseModel)` (`type: Literal["text_delta", "tool_call"]`, `text: Optional[str] = None`, `tool_name: Optional[str] = None`, `arguments: Optional[dict] = None`).
   - Define `BaseAIProvider` (Protocol / ABC):
     - `async def generate_json(self, prompt: str, *, system_instruction: str, temperature: float, timeout_seconds: float, max_output_tokens: Optional[int] = None) -> str`
       - Used by `generate_custom_workout` and `generate_training_plan_skeleton`.
     - `async def stream_json(self, prompt: str, *, system_instruction: str, temperature: float, timeout_seconds: float) -> AsyncIterator[str]`
       - Used by `generate_custom_workout_stream`.
     - `async def stream_chat(self, messages: list[ChatTurn], *, system_instruction: str, tools: list[ToolDefinition], timeout_seconds: float) -> AsyncIterator[ChatProviderEvent]`
       - Used by `chat_with_coach`.
     - `async def health_ping(self, *, timeout_seconds: float) -> str`
       - Sends a minimal 1-sentence ping (`"Reply with OK"`) for the Admin "Test Connection" endpoint.

2. **Create `backend/services/providers/gemini_provider.py`:**
   - Wraps `google.genai.Client(api_key=...)` with the existing timeout, retry, and error classification (`AITimeoutError`, `AITransientError`, `AINonTransientError`, `AIInvalidResponseError`) from [ai_client.py](../backend/services/ai_client.py).
   - Preserves existing `response_mime_type="application/json"`, streaming chunks, and `_UPDATE_WORKOUT_TOOL` function-calling behavior.

3. **Create `backend/services/providers/openai_compatible_provider.py`:**
   - Uses `openai.AsyncOpenAI(base_url=base_url, api_key=api_key or "not-needed", timeout=timeout_seconds)` targeting `model=ai_model`.
   - **JSON mode compatibility (`generate_json` & `stream_json`):**
     - When `supports_json_mode == "true"` or `"auto"`, send `response_format={"type": "json_object"}`.
     - When `supports_json_mode == "auto"` and the endpoint rejects `response_format` (HTTP `400` or `422`), retry once without `response_format` and log a warning.
     - Add a shared `_strip_markdown_fences(text: str) -> str` helper before `json.loads()` in `gemini_service.py` / `training_plan_service.py` (small local Ollama/LM Studio models often wrap JSON in ```` ```json ... ``` ```` fences even when asked for raw JSON).
     - Keep `workout_validator.py` and `fallback_workout_service.py` intact as the safety net.
   - **Tool-calling compatibility (`stream_chat`):**
     - Pass OpenAI-formatted `tools=[{"type": "function", "function": {...}}]` for `update_workout` when `supports_tools in ("true", "auto")`.
     - Accumulate streamed `delta.tool_calls` fragments across SSE chunks by `index` and emit `ChatProviderEvent(type="tool_call", tool_name="update_workout", arguments=...)` once complete.
     - When `supports_tools == "auto"` and the provider rejects `tools` with HTTP `400`/`422`, retry immediately without `tools` and stream plain text.
     - **CRITICAL:** Preserve CrossPilot's existing `_is_update_request` / `_attempt_safe_update_fallback` recovery path in `gemini_service.py` so small local models that ignore tool schemas still apply workout modifications cleanly!
   - **Error mapping:** Classify `openai.APITimeoutError` → `AITimeoutError`, `openai.RateLimitError` / `APIConnectionError` / 5xx → `AITransientError`, 401/403/404 → `AINonTransientError` (never leak API keys in error messages).

4. **Update `backend/services/ai_client.py`, `gemini_service.py`, and `training_plan_service.py`:**
   - Replace direct `genai_client` / `GEMINI_MODEL` module globals with `get_active_ai_provider() -> BaseAIProvider` (and `get_effective_ai_config()`).
   - Keep `AI_TIMEOUT_SECONDS` configurable (default `20.0`, `training_plan_service.py` uses `max(35.0, ai_timeout_seconds)` so slow local models have time to output multi-week skeletons).

### 7.3 DB-Backed Runtime AI Settings (`0003_app_settings.py`)
1. **Add `app_settings` table to `backend/db/models.py` + Alembic migration `0003_app_settings.py`:**
   - `key: Mapped[str]` — `String(64)`, PK (e.g. `"ai_config"`)
   - `value_json: Mapped[dict]` — `JSON`, default `dict`
   - `updated_at: Mapped[datetime]` — `DateTime(timezone=True)`, UTC default + onupdate
   - `updated_by: Mapped[Optional[str]]` — `String(128)`, nullable
2. **Create `backend/services/ai_settings_service.py`:**
   - Derive a deterministic 32-byte Fernet key from `get_settings().secret_key` via `base64.urlsafe_b64encode(hashlib.sha256(secret_key.encode()).digest())` to encrypt/decrypt `api_key_encrypted` inside `value_json`.
   - `get_effective_ai_config()`: if `allow_ui_ai_config` is `True` and `"ai_config"` exists in `app_settings`, merge DB values over `.env` defaults; otherwise use `.env` settings only.
   - `save_ai_settings(payload, admin_user_id)`:
     - Validate URL scheme (`http` or `https` only) when `provider == "openai_compatible"`.
     - If `apiKey` is provided (non-empty string), encrypt and store it; if omitted/empty, preserve existing encrypted key; if `clearApiKey=true`, clear it.
     - Call `reset_active_ai_provider()` cache so the next request immediately uses the updated provider without restarting the container.
   - Never return plaintext `apiKey` in any API response; return `hasApiKey: bool` and `apiKeyPreview: Optional[str]` (e.g. `"sk-••••1234"`).

### 7.4 Admin AI Settings Endpoints (`backend/api/routes/admin.py`)
Add 3 admin-only endpoints (protected by `Depends(get_current_admin)`):
1. `GET /api/admin/ai-settings` → returns `{ provider, baseUrl, model, hasApiKey, apiKeyPreview, timeoutSeconds, supportsJsonMode, supportsTools, source: "database" | "env", editable: bool }`.
2. `PUT /api/admin/ai-settings` → returns `403` if `not settings.allow_ui_ai_config`; otherwise validates, persists to `app_settings`, refreshes provider cache, and returns the updated view.
3. `POST /api/admin/ai-settings/test` → returns `403` if `not settings.allow_ui_ai_config`; instantiates a transient provider from the request body (falling back to saved key if `apiKey` is omitted), calls `health_ping(timeout_seconds=min(timeout, 15.0))`, and returns `{ ok: bool, latencyMs: int, model: str, error?: str }`.

### 7.5 Frontend Admin UI (`frontend/src/components/AiSettingsTab.tsx`, `AdminDashboard.tsx`, `adminService.ts`)
1. **Update `frontend/src/services/adminService.ts`:** add `getAiSettings()`, `updateAiSettings()`, and `testAiConnection()` types & calls.
2. **Create `frontend/src/components/AiSettingsTab.tsx`:**
   - Provider selector: **Google Gemini** vs **OpenAI-Compatible**.
   - Quick-fill preset chips when OpenAI-Compatible is selected: **OpenAI** (`https://api.openai.com/v1`), **OpenRouter** (`https://openrouter.ai/api/v1`), **Ollama (Local)** (`http://host.docker.internal:11434/v1`), **Custom**.
   - Fields: Base URL, Model name, API Key (`type="password"`, placeholder `"Leave blank to keep existing key"` when `hasApiKey` is true + "Clear key" option), Timeout (seconds), JSON Mode (`auto` / `true` / `false`), Tool Calling (`auto` / `true` / `false`).
   - **"Test Connection"** button displaying green latency badge (`Connected in 340 ms`) or clear inline error, plus **"Save Settings"** button.
3. **Update `frontend/src/components/AdminDashboard.tsx`:**
   - Render the **"AI Provider"** tab (`activeTab === 'ai'`) only when `config.allowUiAiConfig` is `true` (so SaaS admins don't see self-host provider controls when `ALLOW_UI_AI_CONFIG=false`).

### 7.6 First-Run Onboarding Wizard (`frontend/src/components/SetupWizard.tsx`)
- Mount `/setup` in `frontend/src/App.tsx`.
- When `config.needsSetup === true` (0 users exist in `AUTH_MODE=local`), `/` and `/login` redirect to `/setup`; once `needsSetup` becomes `false`, `/setup` redirects to `/app`.
- **Step 1 — Create Admin Account:** Calls `useAuth().register(email, password, name, inviteCode)` (the first registered user is automatically assigned `role="admin"`), refreshes config (`needsSetup` becomes `false`), and advances to Step 2 (or `/app` if `!config.allowUiAiConfig`).
- **Step 2 — Configure & Test AI Provider:** Shown when `config.allowUiAiConfig === true`. Reuses the `AiSettingsTab` form (pre-filled from `.env` if already configured) with **"Test Connection"**, **"Save & Continue"**, and **"Skip for now"** (both navigate to `/app`).

### 7.7 Phase 4 Verification
- Add `backend/tests/test_ai_providers.py` & `backend/tests/test_ai_settings.py` covering:
  - `OpenAICompatibleProvider` JSON generation, fence stripping, 400 fallback when `response_format` is unsupported, streaming JSON, and `stream_chat` tool-call accumulation + 400 fallback when `tools` is unsupported.
  - `ai_settings_service` encrypted key round-trip, key preservation on blank update, `ALLOW_UI_AI_CONFIG=false` returning `403` on `PUT`/`POST /test`, and `GET /api/admin/ai-settings` never leaking plaintext keys.
- Verify first-run setup flow against an empty DB: `GET /api/config` returns `needsSetup: true` → `/setup` creates admin account → configures/tests AI provider → `needsSetup` flips to `false`.
- Run `cd backend && python -m pytest --cov=. --cov-fail-under=90` and `cd frontend && npm run build && npm run lint`.

---

## 8. Phase 5 — Single-Container Docker Packaging & Multi-Arch CI

**Goal:** Deliver a one-command self-hosted deployment (`docker compose up -d`) with zero build-time `VITE_API_URL` baking, zero CORS headaches, persistent `/data`, and automated `amd64`/`arm64` image publishing.

### 8.1 Single All-in-One `Dockerfile` (at repo root)
Replace/complement per-service Dockerfiles with a unified multi-stage root `Dockerfile`:
- **Stage 1 (`node:20-alpine`):**
  - `WORKDIR /frontend`
  - `COPY frontend/package*.json ./` → `RUN npm ci`
  - `COPY frontend/ ./`
  - `ENV VITE_API_URL=""` → `RUN npm run build`
- **Stage 2 (`python:3.11-slim`):**
  - `WORKDIR /app`
  - `COPY backend/requirements.txt ./` → `RUN pip install --no-cache-dir -r requirements.txt`
  - `COPY backend/ ./`
  - `COPY --from=frontend-builder /frontend/dist /app/static`
  - `RUN mkdir -p /data && python -m compileall -q .`
  - Create non-root user (e.g., `appuser`) owning `/app` and `/data` (note: document UID/GID or volume permissions for bind mounts).
  - `EXPOSE 8000`
  - `HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz')"`
  - Entrypoint command:
    `sh -c "alembic upgrade head && exec uvicorn main:app --host 0.0.0.0 --port \${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"`

### 8.2 Serve Static SPA from FastAPI (`backend/main.py`)
- Check `static_dir = Path(get_settings().static_dir)`.
- When `static_dir.is_dir()` (in Docker prod image; absent in local Vite dev):
  - Mount `static_dir / "assets"` at `/assets` (`StaticFiles`).
  - Register a catch-all GET route `/{full_path:path}` **after all API routers** (`/api/*`, `/health`, `/healthz`, `/readyz`, `/docs`, `/openapi.json`):
    - Reject paths starting with `api/` (return 404 JSON so missing API routes never return `index.html`).
    - Prevent path traversal (`(static_dir / full_path).resolve().is_relative_to(static_dir.resolve())`).
    - If matching static file exists (e.g. `manifest.webmanifest`, `sw.js`, `favicon.ico`, `pwa-192x192.png`), serve via `FileResponse`; otherwise serve `static_dir / "index.html"`.
- **SSE & Reverse Proxy Note:** `_NonSSEResponseGZipMiddleware` in `backend/main.py` already skips GZip for `text/event-stream`. Add `X-Accel-Buffering: no` response header on SSE routes (`workouts.py` `/generate/stream` and `chat.py` `/message`) so Nginx reverse proxies in front of the container stream tokens immediately without buffering.

### 8.3 Compose Files & Local Dev Workflow
1. **Production self-host `docker-compose.yml` (repo root):**
   ```yaml
   services:
     crosspilot:
       image: ghcr.io/<OWNER>/crosspilot:latest
       # build: .   # uncomment to build locally
       container_name: crosspilot
       restart: unless-stopped
       ports:
         - "${CROSSPILOT_PORT:-8000}:8000"
       env_file:
         - .env
       volumes:
         - ./data:/data
       healthcheck:
         test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz')"]
         interval: 30s
         timeout: 5s
         retries: 3
         start_period: 15s
   ```
2. **Optional PostgreSQL override `docker-compose.postgres.yml`:**
   - Adds `postgres:16-alpine` service + `pgdata` volume + sets `DATABASE_URL=postgresql+psycopg://crosspilot:${POSTGRES_PASSWORD}@postgres:5432/crosspilot` with `depends_on: postgres: condition: service_healthy`.
3. **Root `.env.example`:**
   - Minimal 2-option quickstart: `SECRET_KEY` (with `openssl rand -hex 32` instruction) + either `GEMINI_API_KEY` **or** `AI_PROVIDER=openai_compatible` (`AI_BASE_URL`, `AI_MODEL`, optional `AI_API_KEY`), plus commented optional flags (`AUTH_MODE=none`, `ENABLE_RATE_LIMITS`, `SHOW_LANDING_PAGE`, `DATABASE_URL`).
4. **Dev workflow (`docker-compose.dev.yml` + `Makefile` + `frontend/vite.config.ts`):**
   - Delete `Dockerfile.emulator` and remove `firebase-emulator` from dev compose.
   - Move hot-reload backend (`:8000`) + Vite dev (`:5173`) into `docker-compose.dev.yml`.
   - In `frontend/vite.config.ts`, configure `server.proxy` for `/api` → `process.env.VITE_PROXY_TARGET || 'http://localhost:8000'` (in Docker dev: `http://backend:8000`) so even local dev works with relative `/api/...` URLs and cookie auth! Also remove `apiPreconnectPlugin` if `VITE_API_URL` is empty.
   - Update `Makefile` targets (`dev`, `up`, `down`, `logs`) to use `-f docker-compose.dev.yml`, and remove `shell-emulator`, `logs-emulator`, `emulator-clean`.

### 8.4 GitHub Actions CI/CD
1. **Update `.github/workflows/backend-tests.yml`:**
   - Remove `FIREBASE_PROJECT_ID` env var; set `SECRET_KEY: test-secret-key-at-least-32-characters-long` and `DATABASE_URL: sqlite:///:memory:`.
   - Add a `frontend` job running `npm ci`, `npm run lint`, and `npm run build` on `frontend/**` changes.
2. **Create `.github/workflows/docker-publish.yml`:**
   - Trigger on push to `main` and tags `v*.*.*`.
   - Uses `docker/setup-qemu-action`, `docker/setup-buildx-action`, `docker/login-action` (GHCR), and `docker/build-push-action` targeting `platforms: linux/amd64,linux/arm64`.
   - Tags: `latest` (on `main`), semver (`v1.0.0`, `1.0`), and `sha`.

### 8.5 Phase 5 Verification
- Build locally: `docker build -t crosspilot:local .`
- Smoke test with clean temp dir and ONLY `SECRET_KEY` + either `GEMINI_API_KEY` or `AI_PROVIDER=openai_compatible` (`AI_BASE_URL` + `AI_MODEL`):
  - `GET http://localhost:8000/` serves React app (HTTP 200).
  - `GET http://localhost:8000/readyz` returns `{"status":"ready","checks":{"api":"healthy","database":"healthy"}}`.
  - Register first user → verified `role=admin`, test Admin → **AI Provider** tab (`Test Connection`), create workout/plan, restart container, verify data persists in `./data/crosspilot.db`.
  - Verify SSE streaming on `/api/workouts/generate/stream` and `/api/chat/message` delivers incremental chunks.

---

## 9. Phase 6 — Open-Source Hygiene, Security Audit & Launch Checklist

**Goal:** Prepare the repository to be safely flipped from private to public and maximize self-hoster adoption.

### 9.1 Security & Git History Audit *(Human + Verification Step)*
Before making the repo public:
1. Check git history for any accidentally committed secrets/credentials (`serviceAccountKey.json`, `.env`, `.env.production`, `.firebaserc`):
   ```bash
   git log --all --full-history -- "**/serviceAccountKey.json" "**/.env*" ".firebaserc"
   gitleaks detect --source . --verbose
   ```
2. Delete untracked local secrets or ensure `.gitignore` covers them (`backend/serviceAccountKey.json`, `backend/.env`, `frontend/.env`, `frontend/.env.production`).
3. If any real secret/key ever existed in git history, **rotate the key in GCP/Gemini** AND scrub history with `git filter-repo` before pushing to a public repo.
4. Audit [PrivacyPolicy.tsx](../frontend/src/components/PrivacyPolicy.tsx) and [TermsOfService.tsx](../frontend/src/components/TermsOfService.tsx) so self-hosted instances either hide SaaS-specific legal links when `SHOW_LANDING_PAGE=false` or display generic/configurable notices.

### 9.2 Licensing & Community Files
1. **Add `LICENSE` at repo root:**
   - **Recommended:** `AGPL-3.0` (allows free self-hosting and contributions while preventing third parties from running a closed-source competing paid SaaS; keeps the door open for your own commercial hosted `crosspilot.app` as copyright holder).
   - **Alternative:** `MIT` (zero friction if you prefer maximum permissiveness).
2. **Rewrite `README.md`:**
   - Clear value proposition + feature list + screenshots/GIFs (workout builder, smart timer, Coach H chat, training plans).
   - **3-step Self-Hosting Quickstart** (`curl` `docker-compose.yml` + `.env.example`, set `SECRET_KEY` + `GEMINI_API_KEY` or Ollama/OpenAI-compatible endpoint, `docker compose up -d`).
   - Environment variable reference table (including `AUTH_MODE=none` for single-user homelab and `AI_PROVIDER=openai_compatible` for Ollama/OpenRouter/OpenAI).
   - Reverse proxy snippet (Caddy / Nginx with `proxy_buffering off` for SSE).
   - Optional *"Prefer not to self-host? Try crosspilot.app"* link (when live).
   - Developer & testing quickstart + License section.
3. **Add `CONTRIBUTING.md`, `SECURITY.md`, and `.github/ISSUE_TEMPLATE/`** (bug report + feature request).

### 9.3 Repository Cleanup
- **Delete obsolete Firebase/migration scripts:**
  - `backend/check_users.py`
  - `backend/migrate_users.py`
  - `firebase.json`, `.firebaserc`, `firestore.rules`, `firestore.indexes.json`
- **Organize or retire GCP deployment artifacts:**
  - Either move `terraform/`, `scripts/deploy.sh`, and `DEPLOYMENT.md` into `deploy/gcp/` (if keeping GCP Cloud Run for `crosspilot.app`) or remove them if switching `crosspilot.app` to the new Docker container + managed Postgres.
- **Tidy root markdown clutter:**
  - Move `PLAN.md`, `backend_code_review.md`, and `ideas.md` into `planning/archive/` or `docs/` so the repo root stays clean.
- **Update `AGENTS.md`:**
  - Reflect SQLAlchemy/SQLite/PostgreSQL, local JWT auth, single-container Docker packaging, and updated test setup.

### 9.4 Phase 6 Verification
- Fresh clone test: `git clone` into a clean directory, follow `README.md` verbatim, and verify everything works from scratch with zero undocumented steps.

---

## 10. Phase 7 — Post-Launch Expansion (Optional Ideas for Later)

**Goal:** Optional high-value self-hoster features to add after launch based on community demand (homelab SSO and portable data export/backup).

### 10.1 Optional Homelab OIDC SSO (`AUTH_MODE=oidc`)
- Add `authlib` + `itsdangerous` (if session middleware needed) to `requirements.in`.
- Env vars: `OIDC_ISSUER_URL`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_PROVIDER_NAME` (e.g. `"Authentik"`, `"Authelia"`, `"Pocket ID"`).
- Routes: `GET /api/auth/oidc/login` (redirects to IdP with PKCE/state) and `GET /api/auth/oidc/callback` (exchanges code, upserts user by `oidc_sub` or verified `email`, issues the same local JWT + refresh cookie).
- Frontend: `/api/config` exposes `oidcEnabled` + `oidcProviderName`; `Login.tsx` renders `"Sign in with <OIDC_PROVIDER_NAME>"` button when enabled.

### 10.2 Data Export & Database Backup (Optional Idea for Later)
- **User Self-Service Export (`GET /api/users/export`):** Authenticated endpoint returning a downloadable JSON bundle (`Content-Disposition: attachment; filename="crosspilot-export-YYYY-MM-DD.json"`) containing the caller's profile, saved workouts, and training plans + sessions. Triggered via an **"Export My Data"** button in `Profile.tsx` (Markdown zip export can also be added later).
- **Admin SQLite Backup (`GET /api/admin/backup`):** Admin-only endpoint (enabled only when `DATABASE_URL` uses SQLite; returns `400` on Postgres) that creates a consistent snapshot via Python's `sqlite3.Connection.backup()` to a temporary file, streams it as `crosspilot-backup-YYYY-MM-DD.db`, and cleans up the temp file via `BackgroundTasks`. Triggered from `AdminDashboard.tsx`.

### 10.3 Reverse-Proxy Header Auth (`AUTH_MODE=proxy` / ForwardAuth) (Optional Idea for Later)
- **Use case:** Plug CrossPilot directly behind **Authentik Proxy Provider**, **Authelia**, **Tinyauth**, or **Tailscale** via Traefik/Caddy/Nginx ForwardAuth without OIDC setup.
- **Env vars:**
  - `AUTH_MODE=proxy`
  - `PROXY_AUTH_USER_HEADER` (default `Remote-User`; for Authentik set `X-authentik-username`)
  - `PROXY_AUTH_EMAIL_HEADER` (default `Remote-Email`; for Authentik set `X-authentik-email`)
  - `PROXY_AUTH_NAME_HEADER` (default `Remote-Name`; for Authentik set `X-authentik-name`)
  - `PROXY_AUTH_GROUPS_HEADER` (optional, e.g. `X-authentik-groups`) & `PROXY_AUTH_ADMIN_GROUP` (optional group name granting `role="admin"`)
  - `PROXY_AUTH_LOGOUT_URL` (optional redirect target for the UI Sign Out button)
- **Backend (`backend/api/middleware/auth.py`):** When `AUTH_MODE=proxy`, read the configured `PROXY_AUTH_USER_HEADER` (return `401` if missing/blank), look up or auto-provision the user in `users` (promoting the first user, `ADMIN_EMAIL` match, or `PROXY_AUTH_ADMIN_GROUP` member to `role="admin"`), and return their `user_id`.
- **Frontend:** Treat `authMode === "proxy"` like `none` for hiding `/login` and `/signup` screens (auto-bootstrapping via `GET /api/auth/me`); if `PROXY_AUTH_LOGOUT_URL` is set, point Sign Out to it.
- **Security Warning:** `AUTH_MODE=proxy` **must only** be enabled when CrossPilot's port (`8000`) is unreachable directly from untrusted clients (bound to localhost/internal Docker network) and sits strictly behind a trusted reverse proxy that strips and overwrites auth headers.

---

## 11. Appendix: File Touch Map & Verification Commands

### 11.1 File Touch Map by Phase

| Phase | Files Created | Files Modified | Files Deleted |
|---|---|---|---|
| **0** | `backend/config.py`, `backend/api/routes/config.py`, `backend/tests/test_config.py` | `backend/main.py` | — |
| **1** | `backend/db/__init__.py`, `backend/db/models.py`, `backend/db/session.py`, `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/versions/0001_initial_schema.py`, `backend/services/storage_service.py`, `backend/tests/test_storage_service.py` | `backend/requirements.in`, `backend/requirements.txt`, `backend/main.py`, `backend/api/deps.py`, `backend/api/middleware/rate_limit.py`, `backend/api/routes/{workouts,chat,users,feedback,wods,training_plans,training_plan_sessions}.py`, `backend/services/{admin_service,analytics_service}.py`, `backend/tests/conftest.py` (+ Firestore-mocking tests) | `backend/services/firestore_service.py`, `backend/tests/test_firestore_service.py` |
| **2** | `backend/models/auth.py`, `backend/services/auth_service.py`, `backend/api/routes/auth.py`, `backend/cli.py`, `backend/alembic/versions/0002_refresh_tokens.py`, `backend/tests/test_auth_routes.py` | `backend/requirements.in`, `backend/requirements.txt`, `backend/db/models.py`, `backend/main.py`, `backend/api/deps.py`, `backend/api/middleware/auth.py`, `backend/api/routes/*.py`, `backend/services/admin_service.py`, `backend/tests/conftest.py`, `frontend/package.json`, `frontend/vite.config.ts`, `frontend/src/context/AuthContext.tsx`, `frontend/src/services/{apiClient,authService,workoutService}.ts`, `frontend/src/components/{Login,Signup,LandingPage,Navbar,Profile,AdminDashboard}.tsx` | `frontend/src/firebase.ts` |
| **3** | `frontend/src/context/ConfigContext.tsx` | `backend/models/user.py`, `backend/services/{gemini_service,training_plan_service,storage_service}.py`, `backend/api/routes/{users,workouts,training_plans}.py`, `frontend/src/App.tsx`, `frontend/src/components/{ProtectedRoute,Profile,CustomWorkout,TrainingPlanPage}.tsx` | — |
| **4** | `backend/services/providers/{__init__,base,gemini_provider,openai_compatible_provider}.py`, `backend/services/ai_settings_service.py`, `backend/alembic/versions/0003_app_settings.py`, `backend/tests/test_ai_{providers,settings}.py`, `frontend/src/components/{AiSettingsTab,SetupWizard}.tsx` | `backend/requirements.{in,txt}`, `backend/db/models.py`, `backend/services/{ai_client,gemini_service,training_plan_service}.py`, `backend/api/routes/admin.py`, `frontend/src/App.tsx`, `frontend/src/services/adminService.ts`, `frontend/src/components/AdminDashboard.tsx` | — |
| **5** | `Dockerfile`, `docker-compose.postgres.yml`, `docker-compose.dev.yml`, `.env.example`, `.github/workflows/docker-publish.yml` | `docker-compose.yml`, `Makefile`, `backend/main.py`, `backend/api/routes/{workouts,chat}.py`, `frontend/vite.config.ts`, `.github/workflows/backend-tests.yml` | `Dockerfile.emulator` |
| **6** | `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, `.github/ISSUE_TEMPLATE/*` | `README.md`, `AGENTS.md`, `frontend/src/components/{PrivacyPolicy,TermsOfService}.tsx` | `backend/check_users.py`, `backend/migrate_users.py`, `firebase.json`, `.firebaserc`, `firestore.rules`, `firestore.indexes.json` |
| **7** | `backend/tests/{test_oidc,test_proxy_auth}.py` *(+ optional `test_export_backup.py`)* | `backend/requirements.{in,txt}`, `backend/config.py`, `backend/api/middleware/auth.py`, `backend/api/routes/{auth,config,users,admin}.py`, `frontend/src/components/{Login,Profile,AdminDashboard}.tsx` | — |

### 11.2 Standard Verification Commands

```bash
# Backend unit & integration tests (must stay >=90% coverage)
cd backend && python -m pytest --cov=. --cov-fail-under=90

# Frontend type-check, build, and strict lint (0 warnings allowed)
cd frontend && npm run build && npm run lint

# Single-container Docker build & smoke test (Phase 5+)
docker build -t crosspilot:local .
docker run --rm -p 8000:8000 \
  -e GEMINI_API_KEY=your_key \
  -e SECRET_KEY=$(openssl rand -hex 32) \
  -v $(pwd)/tmp-data:/data \
  crosspilot:local

# Health & runtime config checks
curl -fsS http://localhost:8000/readyz
curl -fsS http://localhost:8000/api/config
```
