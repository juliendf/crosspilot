# Backend Testing Guide

This document explains how the CrossPilot backend test suite works, how to run it, and how to maintain it as the codebase evolves.

## Overview

The test suite uses **pytest** with **pytest-asyncio** to test the FastAPI backend. All external services (Firebase Auth, Firestore, Gemini AI) are mocked so tests run offline, require no API keys, and complete in under a second.

| Metric | Value |
|--------|-------|
| Framework | pytest 8.x + pytest-asyncio |
| Test files | 14 |
| Total tests | 224 |
| Runtime | ~1.6s |
| Coverage | ~96% (models 100%, routes 90-100%, services 82-100%, middleware 99%) |

### What is tested

| File | Tests | Covers |
|------|-------|--------|
| `test_auth.py` | 12 | Auth middleware, token validation (invalid/expired), admin authorization, public endpoints |
| `test_workouts.py` | 20 | Workout generation, saving, history, retrieval, deletion, rate limit on generate |
| `test_workouts_routes.py` | 7 | Workout route edge cases: auto-create profile, profile fetch failure, engagement increment failure, Gemini failure, tenant bug, Firestore save error |
| `test_chat.py` | 7 | Chat SSE streaming, context validation, history passthrough, Gemini failure handling, workout update duration preservation |
| `test_rate_limit.py` | 13 | Rate limit tier config, enforcement, user profile CRUD, beta code validation |
| `test_rate_limit_middleware.py` | 17 | Rate limit middleware internals: get_user_usage, get_users_usage_batch, check_rate_limit (new user, under/at limit, unlimited, DB error) |
| `test_users_routes.py` | 18 | User profile GET/PUT edge cases: missing profile default creation, login recording failure, tier normalization, Firestore errors, beta code when not configured/already approved |
| `test_feedback.py` | 15 | Feedback submission (validation, context capture, Firestore failure), admin list, admin delete |
| `test_wods.py` | 12 | WOD creation (admin-only), get today's WOD, delete, history listing |
| `test_admin.py` | 11 | Admin user management: list users, update user (tier/role), delete user |
| `test_firestore_service.py` | 54 | Unit tests for every function in firestore_service.py: save/get/delete workout, user profile CRUD, record_user_login with transactional logic, active days computation, WOD operations, feedback operations |
| `test_admin_service.py` | 18 | Unit tests for admin_service.py: list_users_service (enrichment, batch errors, chunked auth), update_user_service (tier/role/404), delete_user_service (auth failure handling) |
| `test_gemini_service.py` | 19 | Unit tests for gemini_service.py: knowledge base loading, generate_custom_workout (all parameter combos, group workouts, intensity levels, failures), chat_with_coach (profile injection, history, tool calls, errors) |

---

## Running Tests

### Prerequisites

Activate the Python virtual environment before running tests:

```bash
source venv/bin/activate
```

No API keys, Firebase credentials, or running Docker containers are needed.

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

### The Firebase bootstrap problem

The most important design decision in this test suite is how Firebase is mocked. The challenge:

1. `services/firestore_service.py` calls `db = firestore.client()` **at module level** (line 9).
2. This runs the moment any code imports `firestore_service`, which happens transitively when the FastAPI app starts.
3. If Firebase Admin SDK is not initialized, this crashes immediately.

The solution lives in `conftest.py` and executes **before any backend module is imported**:

```python
# conftest.py (simplified)

# 1. Fake that Firebase is already initialized
firebase_admin._apps = {"[DEFAULT]": MagicMock()}

# 2. Patch firestore.client() to return a mock DB
patch.object(firestore_module, "client", return_value=mock_db).start()

# 3. Patch auth.verify_id_token for token verification
patch.object(auth_module, "verify_id_token", return_value={"uid": "mock-uid"}).start()

# 4. Set dummy env vars
os.environ.setdefault("GEMINI_API_KEY", "test-key")
os.environ.setdefault("BETA_CODE", "TESTBETA")

# 5. NOW import the app
from main import app
```

This ordering is critical. If you rearrange imports or add new module-level Firebase calls, tests may break.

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

#### Pattern 1: Module import (`from services import firestore_service`)

Used by `workouts.py` and `chat.py`. Functions are accessed as `firestore_service.save_workout(...)`.

**Patch target:** Replace the entire module reference.

```python
patch("api.routes.workouts.firestore_service", fake_module)
```

For `chat.py`, which does the module import inline inside a function body, patch the source:

```python
patch("services.firestore_service.get_user_profile", mock_fn)
```

#### Pattern 2: Named import (`from services.firestore_service import get_user_profile`)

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
| `workouts.py` | `firestore_service.*` | `api.routes.workouts.firestore_service` (module) |
| `workouts.py` | `generate_custom_workout` | `api.routes.workouts.generate_custom_workout` |
| `workouts.py` | `check_rate_limit` | `api.routes.workouts.check_rate_limit` |
| `chat.py` | `chat_with_coach` | `api.routes.chat.chat_with_coach` |
| `chat.py` | `firestore_service` | `services.firestore_service.get_user_profile` (inline import) |
| `users.py` | `get_user_profile` | `api.routes.users.get_user_profile` |
| `users.py` | `update_user_profile` | `api.routes.users.update_user_profile` |
| `users.py` | `record_user_login` | `api.routes.users.record_user_login` |
| `users.py` | `get_user_usage` | `api.routes.users.get_user_usage` |
| `feedback.py` | `save_feedback` | `api.routes.feedback.save_feedback` |
| `feedback.py` | `get_all_feedback` | `api.routes.feedback.get_all_feedback` |
| `feedback.py` | `get_user_profile` | `api.routes.feedback.get_user_profile` |
| `wods.py` | `save_wod` | `api.routes.wods.save_wod` |
| `wods.py` | `get_wod_by_date` | `api.routes.wods.get_wod_by_date` |
| `wods.py` | `get_recent_wods` | `api.routes.wods.get_recent_wods` |
| `wods.py` | `delete_wod_service` | `api.routes.wods.delete_wod_service` |
| `deps.py` | `get_user_profile` | `api.deps.get_user_profile` |
| `admin_service.py` | `list_users_service` | `api.routes.admin.list_users_service` |
| `admin_service.py` | `update_user_service` | `api.routes.admin.update_user_service` |
| `admin_service.py` | `delete_user_service` | `api.routes.admin.delete_user_service` |
| `training_plans.py` | `firestore_service.*` | `api.routes.training_plans.firestore_service` (module) |
| `training_plans.py` | `generate_training_plan_skeleton` | `api.routes.training_plans.generate_training_plan_skeleton` |
| `training_plans.py` | `check_rate_limit` | `api.routes.training_plans.check_rate_limit` |

#### Service-layer unit tests (patch at the source)

Service-layer tests patch dependencies directly on the service module rather than at import sites:

| Test File | Symbol | Patch Target |
|---|---|---|
| `test_firestore_service.py` | `db` | `services.firestore_service.db` (via `patch.object`) |
| `test_firestore_service.py` | `firestore.transactional` | `services.firestore_service.firestore.transactional` |
| `test_admin_service.py` | `get_all_users` | `services.admin_service.get_all_users` |
| `test_admin_service.py` | `get_users_usage_batch` | `services.admin_service.get_users_usage_batch` |
| `test_admin_service.py` | `auth` | `services.admin_service.auth` |
| `test_admin_service.py` | `compute_active_days_last_30` | `services.admin_service.compute_active_days_last_30` |
| `test_admin_service.py` | `get_user_profile` | `services.admin_service.get_user_profile` |
| `test_admin_service.py` | `update_user_profile` | `services.admin_service.update_user_profile` |
| `test_admin_service.py` | `delete_user_data` | `services.admin_service.delete_user_data` |
| `test_gemini_service.py` | module-level `genai.Client` | `services.gemini_service.genai_client` (via `patch.object`) |
| `test_gemini_service.py` | `client.models.generate_content` | `services.gemini_service.genai_client.models.generate_content` |
| `test_gemini_service.py` | `client.chats.create` | `services.gemini_service.genai_client.chats.create` |
| `test_training_plans.py` | `db` | `services.firestore_service.db` (via `patch.object`) |
| `test_training_plans.py` | module-level Gemini client | `services.training_plan_service.training_plan_client` (via `patch.object`) |
| `test_gemini_service.py` | `_load_knowledge_base` | `services.gemini_service._load_knowledge_base` |
| `test_ai_client.py` | `client.models.generate_content` | `services.ai_client` `GeminiClient.generate_content` takes a mocked provider client |

---

## Key Fixtures (conftest.py)

### HTTP clients

| Fixture | Description |
|---------|-------------|
| `client` | Authenticated as `test-user-123`, all services mocked, rate limit allowed |
| `admin_client` | Authenticated as `admin-user-456` with admin role, all services mocked |
| `unauthenticated_client` | No auth overrides. Dependency overrides are cleared so the real `verify_firebase_token` runs. |

The `client` fixture composes several other fixtures:

```
client
  -> override_auth          (Firebase token -> "test-user-123")
  -> mock_firestore         (all Firestore functions mocked)
  -> mock_rate_limit_allowed (check_rate_limit returns True)
  -> mock_rate_limit_usage  (get_user_usage returns canned stats)
```

### Authentication

| Fixture | What it does |
|---------|-------------|
| `override_auth` | Overrides `verify_firebase_token` dependency to return `"test-user-123"` |
| `override_admin_auth` | Overrides both `verify_firebase_token` (returns admin ID) and `get_current_admin` (returns admin `UserProfile`) |

### Mocking services

| Fixture | What it does |
|---------|-------------|
| `mock_firestore` | Patches all `firestore_service` functions at every import site. Returns a namespace object so tests can customize: `mock_firestore.get_user_profile.return_value = {...}` |
| `mock_gemini` | Patches `generate_custom_workout` to return `sample_workout` |
| `mock_chat_with_coach` | Patches `chat_with_coach` with a fake async generator yielding two text chunks |
| `mock_rate_limit_allowed` | `check_rate_limit` returns `True` |
| `mock_rate_limit_exceeded` | `check_rate_limit` returns `False` |
| `mock_rate_limit_usage` | `get_user_usage` returns `{"count": 2, "limit": 7, "weekStart": "2026-01-01"}` |
| `mock_admin_service` | Patches `list_users_service`, `update_user_service`, `delete_user_service` on admin routes. Returns namespace for test customisation. |
| `mock_feedback_delete` | Patches the inline-imported `delete_feedback_service` in the feedback delete endpoint. |

### Data

| Fixture | What it does |
|---------|-------------|
| `sample_workout` | A deterministic `GeneratedWorkout` (AMRAP, 20 min) for assertions |
| `mock_user_id` | Returns the string `"test-user-123"` |

---

## Writing New Tests

### Step-by-step

1. **Identify the endpoint** and which route file handles it.
2. **Check the imports** at the top of that route file to determine the correct patch targets.
3. **Choose a client fixture**: `client` (authenticated), `admin_client` (admin), or `unauthenticated_client` (no auth).
4. **Write the test** as an `async def test_*` method inside a `Test*` class.
5. **Customize mocks** via `mock_firestore.some_function.return_value = ...` in the test body.
6. **Assert** on status code, response body, and mock call counts.

### Example: Testing a new endpoint

Suppose you add `POST /api/workouts/favorite` in `workouts.py`:

```python
# In workouts.py
@router.post("/favorite")
async def favorite_workout(
    workout_id: str,
    user_id: str = Depends(verify_firebase_token)
):
    firestore_service.favorite_workout(user_id, workout_id)
    return {"status": "favorited"}
```

Because `workouts.py` uses `from services import firestore_service` (module import), and `conftest.py` already patches the entire module, you just need to add the new function to the `fake_module` in `conftest.py`:

```python
# In conftest.py mock_firestore fixture
favorite_workout_mock = MagicMock(return_value=None)
fake_module.favorite_workout = favorite_workout_mock
```

Then write the test:

```python
# In test_workouts.py
class TestFavoriteWorkout:
    async def test_favorite_success(self, client, mock_firestore):
        """Successfully favorite a workout."""
        response = await client.post("/api/workouts/favorite", json={
            "workout_id": "w1",
        })
        assert response.status_code == 200
        assert response.json()["status"] == "favorited"
        mock_firestore.favorite_workout.assert_called_once()
```

### Example: Testing a new route file

If you create a new route file like `api/routes/analytics.py` with named imports:

```python
# analytics.py
from services.firestore_service import get_user_analytics
```

You must add a patch for the import site in `conftest.py`:

```python
# In mock_firestore fixture patches list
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
async def test_rate_limited(self, override_auth, mock_firestore, mock_rate_limit_usage):
    with patch("api.routes.workouts.check_rate_limit", new_callable=AsyncMock, return_value=False):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            response = await ac.post("/api/workouts/generate", json={"duration": 30})
    assert response.status_code == 429
```

---

## Maintenance Checklist

### When you add a new route or endpoint

1. Determine the import pattern (module vs. named) and add patch targets to `mock_firestore` in `conftest.py`.
2. If the route imports a new service function via named import, add a `patch("api.routes.<module>.<function>", mock)` entry.
3. Register the mock on the `fake_module` namespace if the route uses module-style imports.
4. Write at least one success test, one validation/edge case, and one failure test.

### When you add a new service function

1. Create a `MagicMock` for it in `conftest.py`'s `mock_firestore` fixture.
2. Attach it to `fake_module` (for module-style importers).
3. Add patch entries for every route that imports it by name.

### When you change an import pattern in a route file

This is the most common source of test breakage. If you change:

```python
# FROM (module import)
from services import firestore_service
firestore_service.do_thing()

# TO (named import)
from services.firestore_service import do_thing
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
| `ImportError` or `ModuleNotFoundError` | Firebase mock not running before import. Check conftest.py ordering. |
| Test gets 500 instead of expected code | A mock is missing or patched at the wrong location. Check import pattern in the route file. |
| Test hits real Firestore/Gemini | Patch target is wrong (source vs. import site). |
| `MagicMock` not callable as async | Use `AsyncMock` instead of `MagicMock` for `async def` functions. |
| Rate limit test gets 200 instead of 429 | The `client` fixture injects `mock_rate_limit_allowed` which overrides your rate limit mock. Use a separate client. |

### Keeping coverage healthy

Current coverage by area:

| Area | Coverage | Notes |
|------|----------|-------|
| `models/*` | 100% | All Pydantic models fully covered |
| `services/admin_service.py` | 100% | Full unit test coverage |
| `services/firestore_service.py` | 99% | Missing: double-exception fallback in `get_recent_wods` (lines 316-317) |
| `api/routes/admin.py` | 100% | — |
| `api/routes/feedback.py` | 100% | — |
| `api/routes/training_plans.py` | 99% | Missing: save-failure branch of the count helper |
| `services/training_plan_service.py` | 98% | Missing: empty-response guard and metric-restriction fallback |
| `models/training_plan.py` | 97% | Missing: blank/empty targetDate guards |
| `api/routes/wods.py` | 100% | — |
| `api/routes/users.py` | 99% | Missing: HTTPException re-raise in update_profile (line 108) |
| `api/routes/workouts.py` | 92% | Missing: sharing/favorites endpoints (lines 120-122, 137-139) |
| `api/routes/chat.py` | 90% | Missing: profile fetch exception branch (lines 31-32) |
| `api/middleware/rate_limit.py` | 99% | Missing: line 88 |
| `services/gemini_service.py` | 82% | Missing: fallback update regex logic (lines 376-391), some logging paths |
| `api/deps.py` | 69% | Missing: admin dependency paths (partially tested via route tests but overridden) |
| `api/middleware/auth.py` | 64% | Missing: Firebase SDK init code (lines 13-24), generic exception handler (lines 49-50) |
| `main.py` | 93% | Missing: lines 26, 58-59 |
| **TOTAL** | **96%** | |

Remaining low-coverage areas are diminishing returns:
- `auth.py` lines 13-24 are the Firebase SDK initialization that runs at import time — would require mocking `firebase_admin._apps` state.
- `deps.py` lines 20-22, 33 are `get_current_admin` dependency paths that are overridden in tests.
- `gemini_service.py` lines 376-391 are the fallback regex-based intent detection in `chat_with_coach` when Gemini doesn't call the tool.

---

## File Layout

```
backend/
  pytest.ini              # pytest configuration (asyncio_mode=auto, verbose)
  tests/
    __init__.py           # Package marker
    conftest.py           # Shared fixtures, Firebase mocking, client setup
    test_training_plans.py # Training plan models, service, persistence and routes (78)
    test_admin.py         # Admin user management route tests (11)
    test_admin_service.py # Admin service unit tests (18)
    test_auth.py          # Authentication and authorization tests (12)
    test_chat.py          # Chat SSE streaming tests (7)
    test_feedback.py      # Feedback submission and admin management tests (15)
    test_firestore_service.py  # Firestore service unit tests (54)
    test_gemini_service.py     # Gemini service unit tests (19)
    test_rate_limit.py         # Rate limiting and user profile endpoint tests (13)
    test_rate_limit_middleware.py  # Rate limit middleware unit tests (17)
    test_users_routes.py       # User profile route edge case tests (18)
    test_wods.py               # Workout of the Day CRUD tests (12)
    test_workouts.py           # Workout CRUD tests (20)
    test_workouts_routes.py    # Workout route edge case tests (7)
```

## CI Integration

The repository includes a GitHub Actions workflow at `.github/workflows/backend-tests.yml` that:

1. Runs on PRs and pushes to `main` when backend files change.
2. Installs Python 3.11 and dependencies from `requirements.txt` and `requirements-dev.txt`.
3. Runs the full test suite with coverage.
4. Enforces a minimum coverage threshold of 90%.

## Dependencies

Testing dependencies live in `backend/requirements-dev.in` / `backend/requirements-dev.txt` (kept out of the production Docker image):

```
pytest==9.2.0
pytest-asyncio==1.5.0
pytest-cov==7.1.0
```

The test suite also relies on `httpx` (for `AsyncClient` / `ASGITransport`) which is already a backend dependency.
