# Backend Testing Guide

This document explains how the CrossPilot backend test suite works, how to run it, and how to maintain it as the codebase evolves.

## Overview

The test suite uses **pytest** with **pytest-asyncio** to test the FastAPI backend. It runs fully offline against a temporary **file-backed SQLite** database through SQLAlchemy, with local email/password auth (Argon2id + JWT) mocked at the FastAPI dependency boundary and AI providers mocked at the client boundary. No API keys, no external services, no Docker required.

| Metric | Value |
|--------|-------|
| Framework | pytest 9.x + pytest-asyncio (asyncio_mode = auto) |
| Test files | 41 |
| Total tests | 1076 |
| Runtime | ~24s |
| Database | temporary file-backed SQLite (`Base.metadata.create_all`, `AUTO_MIGRATE=false`) |
| Coverage floor | 90% enforced in CI (`--cov-fail-under=90`) |

### Test file map

| File | Tests | Covers |
|------|-------|--------|
| `test_admin.py` | 11 | Admin user management routes: list, update (tier/role), delete |
| `test_admin_service.py` | 19 | `admin_service.py`: list_users, update_user, delete_user |
| `test_ai_client.py` | 11 | `ai_client.py` abstraction layer and provider selection |
| `test_ai_error_exposure.py` | 21 | `ai_errors.py` client-safe error mapping: no upstream text in HTTP or SSE bodies, correlation ids logged server-side |
| `test_ai_providers.py` | 42 | Gemini + OpenAI-compatible providers: content generation, streaming, JSON mode / tools fallbacks |
| `test_ai_settings.py` | 81 | `ai_settings_service.py` + admin AI-settings routes: encryption at rest, env override precedence, connection test, model listing |
| `test_analytics_service.py` | 20 | `analytics_service.py`: generation events, regeneration analytics |
| `test_auth_routes.py` | 53 | `/api/auth/*`: register, login, refresh rotation, logout, change-password, me, invite codes, ADMIN_EMAIL / bootstrap-admin promotion |
| `test_auth.py` | 17 | Auth middleware: JWT validation (invalid/expired), `AUTH_MODE=none`, public endpoints |
| `test_authorization_audit.py` | 65 | Cross-route ownership/authorization invariants (owner-only reads, admin gating, token-version revocation) |
| `test_chat.py` | 10 | Chat SSE streaming, context validation, history passthrough, coach failure handling |
| `test_config.py` | 19 | `config.py` Settings parsing: env coercion, defaults, startup validation |
| `test_cost_guardrails.py` | 25 | Prompt/input size caps and truncation guardrails |
| `test_fallback_workout_service.py` | 5 | Deterministic fallback generator when the AI is unavailable |
| `test_feedback.py` | 15 | Feedback submission (validation, context capture), admin list, admin delete |
| `test_gemini_service.py` | 58 | `gemini_service.py`: knowledge base loading, workout generation, streaming chat, tool-call fallbacks |
| `test_payload_bounds.py` | 47 | Request-body size limits, oversized-payload rejection |
| `test_rate_limit.py` | 14 | Rate limit tier config, enforcement, user profile endpoints |
| `test_rate_limit_middleware.py` | 29 | Rate limit middleware internals: usage counters, `check_rate_limit`, atomic upserts |
| `test_regenerate_routes.py` | 25 | `/api/workouts/regenerate` with previous-workout context |
| `test_release_versions.py` | 16 | Version source of truth (`frontend/package.json` vs CHANGELOG vs `APP_VERSION` vs FastAPI), CHANGELOG format/dates, release and Docker publish workflow gating |
| `test_retention.py` | 24 | `retention_service.py` batched cleanup (expired tokens/windows/events/legacy shares, dry-run, `cli prune`, migration 0006) |
| `test_self_hosted_phase3.py` | 48 | Self-hosting migration invariants: SQLAlchemy storage, JWT auth, refresh rotation, token-version checks |
| `test_static_spa.py` | 16 | Static SPA serving, catch-all routing, cache headers |
| `test_storage_content.py` | 9 | `storage_content.py`: WOD + feedback persistence |
| `test_storage_service.py` | 18 | `storage_service.py`: user, workout and shared-workout CRUD |
| `test_storage_training_plans.py` | 17 | `storage_training_plans.py`: plan + session persistence, counters |
| `test_token_version.py` | 9 | Token-version invalidation on password change / reset |
| `test_training_plan_sessions.py` | 54 | Per-session generation, adaptive feedback context, PATCH status/difficulty/notes |
| `test_training_plans.py` | 79 | Training plan models, skeleton generation service, persistence and routes |
| `test_users_routes.py` | 21 | User profile GET/PUT edge cases: default profile creation, tier normalization, usage stats |
| `test_wods.py` | 13 | WOD creation, get today's WOD, delete, history listing |
| `test_workout_validator.py` | 12 | `workout_validator.py`: structure and safety validation of generated workouts |
| `test_workouts.py` | 29 | Workout generation, saving, history, retrieval, deletion, share links |
| `test_workouts_routes.py` | 19 | Workout route edge cases: profile auto-create, storage failure, AI failure |

---

## Running Tests

### Prerequisites

Activate the Python virtual environment before running tests:

```bash
source venv/bin/activate
```

No API keys or running Docker containers are needed.

### Commands

```bash
# Full suite
cd backend && python -m pytest

# Verbose output (default via pytest.ini)
cd backend && python -m pytest -v

# With coverage report
cd backend && python -m pytest --cov=. --cov-report=term-missing

# Coverage with HTML report (opens in browser)
cd backend && python -m pytest --cov=. --cov-report=html
# then open backend/htmlcov/index.html

# Run a single test file
cd backend && python -m pytest tests/test_workouts.py

# Run a single test class
cd backend && python -m pytest tests/test_workouts.py::TestGenerateWorkout

# Run a single test method
cd backend && python -m pytest tests/test_workouts.py::TestGenerateWorkout::test_generate_success

# Filter by keyword
cd backend && python -m pytest -k "rate_limit"
cd backend && python -m pytest -k "admin"
```

### Makefile targets

```bash
make test        # Run all tests
make test-v      # Verbose output
make test-cov    # Coverage with terminal + HTML reports
```

---

## Architecture

### Environment-before-import ordering

`db/session.py` builds the SQLAlchemy engine at import time from `DATABASE_URL`, so `conftest.py` configures the environment **before any backend module is imported**:

```python
# conftest.py (simplified)

# 1. Point DATABASE_URL at a file-backed SQLite DB in a temp directory
#    (file-backed, not in-memory, so per-connection transactions behave
#    correctly for the atomic rate-limit upserts)
_TEST_DB_DIR = tempfile.mkdtemp(prefix="crosspilot-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_DIR}/test.db"

# 2. Disable Alembic auto-migration: schema comes from create_all
os.environ["AUTO_MIGRATE"] = "false"

# 3. Dummy env vars so dotenv doesn't interfere; force the development
#    profile so the production SECRET_KEY guard does not abort import
os.environ.setdefault("GEMINI_API_KEY", "test-key")
os.environ["ENVIRONMENT"] = "development"

# 4. NOW import the app
from main import app
```

An `autouse` `test_database` fixture drops and recreates all tables around every test, so each test starts from a clean schema. The temp directory is removed at process exit via `atexit`.

### Patch where it's looked up, not where it's defined

This is the single most important rule for maintaining the test suite.

Python caches name bindings at import time. When a route module does:

```python
from services.gemini_service import generate_custom_workout
```

...the name `generate_custom_workout` is bound to the route module's namespace. Patching `services.gemini_service.generate_custom_workout` afterward has **no effect** on the route because it already has its own reference.

You must patch at the **import site**:

```python
# WRONG - patches the source, but the route already has its own copy
patch("services.gemini_service.generate_custom_workout", ...)

# CORRECT - patches the name in the route module's namespace
patch("api.routes.workouts.generate_custom_workout", ...)
```

### Import patterns and their patch targets

The codebase uses two import patterns, and the correct patch target differs:

#### Pattern 1: Module import (`from services import storage_service`)

Used by `workouts.py` and `chat.py`. Functions are accessed as `storage_service.save_workout(...)`.

**Patch target:** Replace the entire module reference.

```python
patch("api.routes.workouts.storage_service", fake_module)
```

#### Pattern 2: Named import (`from services.storage_service import get_user_profile`)

Used by `users.py`, `feedback.py`, `wods.py`, and `deps.py`. The function is bound directly.

**Patch target:** The name in the importing module.

```python
patch("api.routes.users.get_user_profile", mock_fn)
patch("api.routes.feedback.save_feedback", mock_fn)
patch("api.deps.get_user_profile", mock_fn)
```

### Complete patch target reference

| Route/Module | Symbol | Patch Target |
|---|---|---|
| `workouts.py` | `storage_service.*` | `api.routes.workouts.storage_service` (module) |
| `workouts.py` | `generate_custom_workout` | `api.routes.workouts.generate_custom_workout` |
| `workouts.py` | `check_rate_limit` | `api.routes.workouts.check_rate_limit` |
| `workouts.py` | `analytics_service.*` | `api.routes.workouts.analytics_service` (module) |
| `chat.py` | `storage_service.*` | `api.routes.chat.storage_service` (module) |
| `chat.py` | `chat_with_coach` | `api.routes.chat.chat_with_coach` |
| `chat.py` | `chat_limiter.is_allowed` | `api.routes.chat.chat_limiter.is_allowed` |
| `users.py` | `get_user_profile` | `api.routes.users.get_user_profile` |
| `users.py` | `update_user_profile` | `api.routes.users.update_user_profile` |
| `users.py` | `record_user_login` | `api.routes.users.record_user_login` |
| `users.py` | `get_user_usage` | `api.routes.users.get_user_usage` |
| `users.py` | `beta_code_limiter.is_allowed` | `api.routes.users.beta_code_limiter.is_allowed` |
| `feedback.py` | `save_feedback` | `api.routes.feedback.save_feedback` |
| `feedback.py` | `get_all_feedback` | `api.routes.feedback.get_all_feedback` |
| `feedback.py` | `get_user_profile` | `api.routes.feedback.get_user_profile` |
| `feedback.py` (inline import) | `delete_feedback_service` | `services.storage_service.delete_feedback_service` |
| `wods.py` | `save_wod` | `api.routes.wods.save_wod` |
| `wods.py` | `get_wod_by_date` | `api.routes.wods.get_wod_by_date` |
| `wods.py` | `get_recent_wods` | `api.routes.wods.get_recent_wods` |
| `wods.py` | `get_user_profile` | `api.routes.wods.get_user_profile` |
| `wods.py` | `delete_wod_service` | `api.routes.wods.delete_wod_service` |
| `deps.py` | `get_user_profile` | `api.deps.get_user_profile` |
| `admin.py` | `list_users_service` | `api.routes.admin.list_users_service` |
| `admin.py` | `update_user_service` | `api.routes.admin.update_user_service` |
| `admin.py` | `delete_user_service` | `api.routes.admin.delete_user_service` |
| `admin.py` | `get_regeneration_analytics` | `api.routes.admin.get_regeneration_analytics` |

Auth dependencies are never patched with `patch()`: they are replaced with FastAPI **dependency overrides** (`app.dependency_overrides[get_current_user_id] = ...`), see the fixtures below.

---

## Key Fixtures (conftest.py)

### HTTP clients

| Fixture | Description |
|---------|-------------|
| `client` | Authenticated as `test-user-123`, all services mocked, rate limit allowed |
| `admin_client` | Authenticated as `admin-user-456` with admin role, all services mocked |
| `unauthenticated_client` | No auth overrides. Dependency overrides are cleared so the real JWT verification runs. |
| `regen_client` | Authenticated client pre-configured for regenerate-endpoint tests (supply events via `mock_storage.list_regeneration_events_by_session`) |

The `client` fixture composes several other fixtures:

```
client
  -> override_auth           (JWT verification -> "test-user-123")
  -> mock_storage            (all storage_service functions mocked)
  -> mock_rate_limit_allowed (check_rate_limit returns True)
  -> mock_rate_limit_usage   (get_user_usage returns canned stats)
  -> mock_analytics_service  (analytics logging + regeneration analytics mocked)
```

### Authentication

| Fixture | What it does |
|---------|-------------|
| `override_auth` | Overrides the `get_current_user_id` dependency to return `"test-user-123"` |
| `override_admin_auth` | Overrides both `get_current_user_id` (admin ID) and `get_current_admin` (returns admin `UserProfile`) |
| `mock_user_id` | Returns the string `"test-user-123"` |

### Database

| Fixture | What it does |
|---------|-------------|
| `test_database` (autouse) | Drops and recreates all tables around every test (clean schema per test) |
| `reset_rate_limit_breaker_between_tests` (autouse) | Resets the process-global rate-limit circuit breaker between tests |

### Mocking services

| Fixture | What it does |
|---------|-------------|
| `mock_storage` | Patches all `storage_service` functions at every import site. Returns a namespace object so tests can customize: `mock_storage.get_user_profile.return_value = {...}` |
| `mock_gemini` | Patches `generate_custom_workout` at the workouts route import site to return `sample_workout` |
| `mock_chat_with_coach` | Patches `chat_with_coach` with a fake async generator yielding two text chunks |
| `mock_analytics_service` | Patches `analytics_service` at the workouts import site and `get_regeneration_analytics` on admin routes |
| `mock_admin_service` | Patches `list_users_service`, `update_user_service`, `delete_user_service` on admin routes. Returns namespace for test customisation. |
| `mock_feedback_delete` | Patches the inline-imported `delete_feedback_service` in the feedback delete endpoint. |
| `mock_rate_limit_allowed` | `check_rate_limit` returns `True` |
| `mock_rate_limit_exceeded` | `check_rate_limit` returns `False` |
| `mock_rate_limit_usage` | `get_user_usage` returns `{"count": 2, "limit": 7, "weekStart": "2026-01-01"}` |
| `mock_chat_rate_limiter` | Allows all per-minute chat rate-limit checks |
| `mock_beta_code_limiter` | Allows all beta-code rate-limit checks |

### Settings / environment

| Fixture | What it does |
|---------|-------------|
| `saas_rate_limits` | Forces `ENABLE_RATE_LIMITS=true` for one test and resets the lru-cached `get_settings()` afterwards |
| `custom_knowledge_env` | Points `CUSTOM_KNOWLEDGE_PATH` at a temp file and clears the knowledge-base caches. Returns the path; tests write/edit the file to exercise reloads. |

### Data

| Fixture | What it does |
|---------|-------------|
| `sample_workout` | A deterministic `GeneratedWorkout` (AMRAP, 20 min) for assertions |

---

## Writing New Tests

### Step-by-step

1. **Identify the endpoint** and which route file handles it.
2. **Check the imports** at the top of that route file to determine the correct patch targets.
3. **Choose a client fixture**: `client` (authenticated), `admin_client` (admin), or `unauthenticated_client` (no auth).
4. **Write the test** as an `async def test_*` method inside a `Test*` class (`asyncio_mode = auto` in `pytest.ini` means no `@pytest.mark.asyncio` needed).
5. **Customize mocks** via `mock_storage.some_function.return_value = ...` in the test body.
6. **Assert** on status code, response body, and mock call counts.

### Example: Testing a new endpoint

Suppose you add `POST /api/workouts/favorite` in `workouts.py`:

```python
# In workouts.py
@router.post("/favorite")
async def favorite_workout(
    workout_id: str,
    user_id: str = Depends(get_current_user_id)
):
    storage_service.favorite_workout(user_id, workout_id)
    return {"status": "favorited"}
```

Because `workouts.py` uses `from services import storage_service` (module import), and `conftest.py` already patches the entire module, you just need to add the new function to the `fake_module` in `conftest.py`:

```python
# In conftest.py mock_storage fixture
favorite_workout_mock = MagicMock(return_value=None)
fake_module.favorite_workout = favorite_workout_mock
```

Then write the test:

```python
# In test_workouts.py
class TestFavoriteWorkout:
    async def test_favorite_success(self, client, mock_storage):
        """Successfully favorite a workout."""
        response = await client.post("/api/workouts/favorite", json={
            "workout_id": "w1",
        })
        assert response.status_code == 200
        assert response.json()["status"] == "favorited"
        mock_storage.favorite_workout.assert_called_once()
```

### Example: Testing a new route file

If you create a new route file like `api/routes/analytics.py` with named imports:

```python
# analytics.py
from services.storage_service import get_user_analytics
```

You must add a patch for the import site in `conftest.py`:

```python
# In mock_storage fixture patches list
patch("api.routes.analytics.get_user_analytics", some_mock),
```

### SSE streaming endpoints

The chat endpoint uses `StreamingResponse`, which always returns HTTP 200. Errors inside the async generator cannot change the status code. To test error scenarios:

- Mock the generator to yield error-type chunks (matching the real service behavior).
- Assert on the SSE body content, not the HTTP status.

```python
async def _failing_chat(*args, **kwargs):
    yield {"type": "text", "content": "Sorry, I'm having trouble..."}

with patch("api.routes.chat.chat_with_coach", side_effect=_failing_chat):
    response = await client.post("/api/chat/message", json={...})

assert response.status_code == 200  # Always 200 for SSE
assert "trouble" in response.text
```

### Testing rate limit scenarios

The `client` fixture injects `mock_rate_limit_allowed` by default. To test rate-limited behavior, either:

1. **Add `mock_rate_limit_exceeded` as a fixture parameter** (it overrides the client's default):

```python
async def test_blocked(self, client, mock_gemini, mock_rate_limit_exceeded):
    response = await client.post("/api/workouts/generate", json={"duration": 30})
    assert response.status_code == 429
```

2. **Create a fresh client with its own patch** (for isolation):

```python
async def test_rate_limited(self, override_auth, mock_storage, mock_rate_limit_usage):
    with patch("api.routes.workouts.check_rate_limit", new_callable=AsyncMock, return_value=False):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            response = await ac.post("/api/workouts/generate", json={"duration": 30})
    assert response.status_code == 429
```

---

## Maintenance Checklist

### When you add a new route or endpoint

1. Determine the import pattern (module vs. named) and add patch targets to the appropriate `mock_*` fixture in `conftest.py`.
2. If the route imports a new service function via named import, add a `patch("api.routes.<module>.<function>", mock)` entry.
3. Register the mock on the `fake_module` namespace if the route uses module-style imports.
4. Write at least one success test, one validation/edge case, and one failure test.

### When you add a new service function

1. Create a `MagicMock` for it in the relevant `conftest.py` fixture.
2. Attach it to `fake_module` (for module-style importers).
3. Add patch entries for every route that imports it by name.

### When you change an import pattern in a route file

This is the most common source of test breakage. If you change:

```python
# FROM (module import)
from services import storage_service
storage_service.do_thing()

# TO (named import)
from services.storage_service import do_thing
do_thing()
```

You must update `conftest.py` to patch at the new location: `api.routes.<module>.do_thing`.

### When you add a new dependency override

If you add a new FastAPI `Depends()` that needs mocking, follow the pattern of `override_auth` / `override_admin_auth`:

```python
@pytest.fixture
def override_new_dep():
    async def _mock():
        return some_value
    app.dependency_overrides[new_dependency] = _mock
    yield
    app.dependency_overrides.pop(new_dependency, None)
```

### When tests unexpectedly fail

Common causes:

| Symptom | Likely cause |
|---------|-------------|
| `ImportError` or `ModuleNotFoundError` | Environment not configured before import. Check conftest.py ordering — `DATABASE_URL` must be set before `from main import app`. |
| Test gets 500 instead of expected code | A mock is missing or patched at the wrong location. Check import pattern in the route file. |
| Test hits the real Gemini/OpenAI-compatible provider | Patch target is wrong (source vs. import site). |
| `MagicMock` not callable as async | Use `AsyncMock` instead of `MagicMock` for `async def` functions. |
| Rate limit test gets 200 instead of 429 | The `client` fixture injects `mock_rate_limit_allowed` which overrides your rate limit mock. Use a separate client. |
| Test leaks state into the next test | Write to the real DB instead of a mocked storage function; the autouse `test_database` fixture only resets schema, not mocked return values. |

---

## File Layout

```
backend/
  pytest.ini              # pytest configuration (asyncio_mode=auto, verbose, warning filters)
  tests/
    __init__.py           # Package marker
    conftest.py           # Shared fixtures, SQLite env setup, patch sites, client setup
    test_admin.py         # Admin user management route tests (11)
    test_admin_service.py # Admin service unit tests (19)
    test_ai_client.py     # AI client abstraction layer tests (11)
    test_ai_error_exposure.py # Client-safe AI error mapping tests (21)
    test_ai_providers.py  # Gemini + OpenAI-compatible provider tests (42)
    test_ai_settings.py   # Admin-managed AI settings tests (81)
    test_analytics_service.py # Analytics service tests (20)
    test_auth.py          # Auth middleware and authorization tests (17)
    test_auth_routes.py   # /api/auth/* route tests (53)
    test_authorization_audit.py # Cross-route authorization invariants (65)
    test_chat.py          # Chat SSE streaming tests (10)
    test_config.py        # Settings/config parsing tests (19)
    test_cost_guardrails.py # Prompt-size guardrail tests (25)
    test_fallback_workout_service.py # Fallback generator tests (5)
    test_feedback.py      # Feedback submission and admin management tests (15)
    test_gemini_service.py     # Gemini service unit tests (58)
    test_payload_bounds.py     # Payload size limit tests (47)
    test_rate_limit.py         # Rate limiting and user profile endpoint tests (14)
    test_rate_limit_middleware.py  # Rate limit middleware unit tests (29)
    test_regenerate_routes.py  # Regenerate endpoint tests (25)
    test_release_versions.py   # Version source of truth and release workflow tests (16)
    test_self_hosted_phase3.py # Self-hosting storage/auth invariants (48)
    test_static_spa.py         # Static SPA serving tests (16)
    test_storage_content.py    # WOD/feedback persistence tests (9)
    test_storage_service.py    # User/workout persistence tests (18)
    test_storage_training_plans.py # Plan persistence tests (17)
    test_token_version.py      # Token-version revocation tests (9)
    test_training_plan_sessions.py # Session generation tests (54)
    test_training_plans.py     # Training plan model/service/route tests (79)
    test_users_routes.py       # User profile route edge case tests (21)
    test_wods.py               # Workout of the Day CRUD tests (13)
    test_workout_validator.py  # Workout validation tests (12)
    test_workouts.py           # Workout CRUD tests (29)
    test_workouts_routes.py    # Workout route edge case tests (19)
```

## CI Integration

The repository includes a GitHub Actions workflow at `.github/workflows/backend-tests.yml` that:

1. Runs on PRs and pushes to `main` when backend files change.
2. Installs Python and dependencies from `requirements.txt` and `requirements-dev.txt`.
3. Runs the full test suite with coverage.
4. Enforces a minimum coverage threshold of 90% (`--cov-fail-under=90`).

The tag-driven `.github/workflows/release.yml` and the `test` job of `.github/workflows/docker-publish.yml` run the same suite before anything is published.

## Dependencies

Testing dependencies live in `backend/requirements-dev.txt` (kept out of the production Docker image):

```
pytest
pytest-asyncio
pytest-cov
```

The test suite also relies on `httpx` (for `AsyncClient` / `ASGITransport`) which is already a backend dependency.
