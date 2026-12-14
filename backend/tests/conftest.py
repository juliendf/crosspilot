"""
Shared test fixtures for CrossPilot backend tests.

Phase 2 (self-hosting migration): authentication is local (Argon2id +
HS256 JWT + opaque refresh tokens); all storage goes through SQLAlchemy
against an isolated SQLite database — no external services are needed.

Key principle: "Patch where it's looked up, not where it's defined."
Because route modules do `from services.storage_service import get_user_profile`,
we patch `api.routes.users.get_user_profile` (the import site),
NOT `services.storage_service.get_user_profile` (the source).

Usage:
    - `client` fixture: Async HTTP client with auth + storage + rate limit mocked
    - `mock_storage`: Direct access to mocked storage_service functions
    - `mock_gemini`: Mocked Gemini AI generation returning a sample workout
    - `override_auth`: Overrides local token verification
    - `sample_workout`: A deterministic GeneratedWorkout for assertions
"""

import atexit
import os
import shutil
import sys
import tempfile
from unittest.mock import patch, MagicMock, AsyncMock

import pytest

# ---------------------------------------------------------------------------
# 1. Ensure the backend package is importable from the tests directory
# ---------------------------------------------------------------------------
BACKEND_DIR = os.path.dirname(os.path.dirname(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# ---------------------------------------------------------------------------
# 2. Configure the environment BEFORE any backend module is imported.
#
#    db/session.py builds the SQLAlchemy engine at import time from
#    DATABASE_URL, so the test database (a file-backed SQLite DB in a temp
#    directory: proper per-connection transaction semantics for the atomic
#    rate-limit upserts) must be selected first. AUTO_MIGRATE is disabled:
#    the schema comes from Base.metadata.create_all.
# ---------------------------------------------------------------------------
_TEST_DB_DIR = tempfile.mkdtemp(prefix="crosspilot-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_DIR}/test.db"
os.environ["AUTO_MIGRATE"] = "false"

# Set dummy env vars so dotenv doesn't interfere
os.environ.setdefault("GEMINI_API_KEY", "test-key")
os.environ.setdefault("BETA_CODE", "TESTBETA")
# Test runs use the development profile so the production SECRET_KEY guard in
# config.validate_startup() does not abort app import. Force (not setdefault):
# an exported ENVIRONMENT=production must not break the suite.
os.environ["ENVIRONMENT"] = "development"

# ---------------------------------------------------------------------------
# 3. NOW it is safe to import the FastAPI app and backend modules
# ---------------------------------------------------------------------------
from main import app  # noqa: E402
from api.middleware.auth import get_current_user_id  # noqa: E402
from api.deps import get_current_admin  # noqa: E402
from db import models as db_models  # noqa: E402
from db.session import engine  # noqa: E402


def _cleanup_test_db_dir() -> None:
    engine.dispose()
    shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)


atexit.register(_cleanup_test_db_dir)
from models.workout import GeneratedWorkout, TimerConfig  # noqa: E402
from models.analytics import RegenerationAnalytics  # noqa: E402
from models.user import UserProfile, UserRole, UserTier, FitnessLevel  # noqa: E402

# ---------------------------------------------------------------------------
# Test constants
# ---------------------------------------------------------------------------
TEST_USER_ID = "test-user-123"
TEST_ADMIN_ID = "admin-user-456"

DEFAULT_PROFILE = {
    "id": TEST_USER_ID,
    "name": "Test Athlete",
    "fitness_level": "Intermediate",
    "tier": "free",
    "role": "user",
    "beta_approved": True,
}


# ---------------------------------------------------------------------------
# Database fixture (file-backed SQLite in a temp directory)
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def test_database():
    """Give every test a clean database schema.

    The engine is process-wide over one file-backed SQLite database, so
    tests reset state by dropping and recreating all tables.
    """
    db_models.Base.metadata.drop_all(engine)
    db_models.Base.metadata.create_all(engine)
    yield
    db_models.Base.metadata.drop_all(engine)


# ---------------------------------------------------------------------------
# Auth fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_user_id():
    """Return the standard test user ID."""
    return TEST_USER_ID


@pytest.fixture
def override_auth():
    """Override local token verification to return a test user ID."""
    async def _mock_verify():
        return TEST_USER_ID

    app.dependency_overrides[get_current_user_id] = _mock_verify
    yield
    app.dependency_overrides.pop(get_current_user_id, None)


@pytest.fixture
def override_admin_auth():
    """Override both token verification and admin check."""
    async def _mock_verify():
        return TEST_ADMIN_ID

    async def _mock_admin():
        return UserProfile(
            id=TEST_ADMIN_ID,
            name="Admin User",
            fitness_level=FitnessLevel.ADVANCED,
            tier=UserTier.ELITE,
            role=UserRole.ADMIN,
            beta_approved=True,
        )

    app.dependency_overrides[get_current_user_id] = _mock_verify
    app.dependency_overrides[get_current_admin] = _mock_admin
    yield
    app.dependency_overrides.pop(get_current_user_id, None)
    app.dependency_overrides.pop(get_current_admin, None)


# ---------------------------------------------------------------------------
# Storage fixtures
#
# We patch at *every import site* because Python caches the name binding.
# E.g. workouts.py does `from services import storage_service` so we patch
# the module reference, while users.py does
# `from services.storage_service import get_user_profile` so we patch
# the name directly on `api.routes.users`.
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_storage():
    """
    Patch all storage_service functions at their import sites.

    Returns a namespace so tests can customise return values:
        mock_storage.get_user_profile.return_value = {...}
    """
    profile_mock = MagicMock(return_value=dict(DEFAULT_PROFILE))
    update_profile_mock = MagicMock(return_value=dict(DEFAULT_PROFILE))
    record_login_mock = MagicMock(return_value=None)
    get_all_users_mock = MagicMock(return_value=[])
    delete_user_data_mock = MagicMock(return_value=None)
    save_workout_mock = MagicMock(return_value="workout-id-abc")
    get_user_workouts_mock = MagicMock(return_value=[])
    get_workout_mock = MagicMock(return_value=None)
    delete_workout_mock = MagicMock(return_value=True)
    increment_count_mock = MagicMock(return_value=None)
    save_wod_mock = MagicMock(return_value="wod-id-abc")
    get_wod_by_date_mock = MagicMock(return_value=None)
    get_recent_wods_mock = MagicMock(return_value=[])
    delete_wod_mock = MagicMock(return_value=True)
    save_feedback_mock = MagicMock(return_value="feedback-id-abc")
    get_all_feedback_mock = MagicMock(return_value=[])
    delete_feedback_mock = MagicMock(return_value=True)
    create_shared_workout_mock = MagicMock(return_value="share-id-abc")
    get_shared_workout_mock = MagicMock(return_value=None)
    delete_shared_workout_mock = MagicMock(return_value=None)
    regen_events_mock = MagicMock(return_value=[])

    # Build a fake storage_service module that routes using
    # `from services import storage_service` will reference
    fake_module = MagicMock()
    fake_module.get_user_profile = profile_mock
    fake_module.update_user_profile = update_profile_mock
    fake_module.record_user_login = record_login_mock
    fake_module.get_all_users = get_all_users_mock
    fake_module.delete_user_data = delete_user_data_mock
    fake_module.save_workout = save_workout_mock
    fake_module.get_user_workouts = get_user_workouts_mock
    fake_module.get_workout = get_workout_mock
    fake_module.delete_workout = delete_workout_mock
    fake_module.increment_user_workout_count = increment_count_mock
    fake_module.save_wod = save_wod_mock
    fake_module.get_wod_by_date = get_wod_by_date_mock
    fake_module.get_recent_wods = get_recent_wods_mock
    fake_module.delete_wod_service = delete_wod_mock
    fake_module.save_feedback = save_feedback_mock
    fake_module.get_all_feedback = get_all_feedback_mock
    fake_module.delete_feedback_service = delete_feedback_mock
    fake_module.create_shared_workout = create_shared_workout_mock
    fake_module.get_shared_workout = get_shared_workout_mock
    fake_module.delete_shared_workout = delete_shared_workout_mock
    fake_module.is_safe_document_id = MagicMock(return_value=True)
    fake_module.list_regeneration_events_by_session = regen_events_mock

    def _reserve_regeneration_attempt(
        *, session_id: str, user_id: str, preset=None, intensity=0
    ):
        """Mimic the atomic reservation using the configured event fixture."""
        events = regen_events_mock.return_value or []
        used = sum(
            1
            for event in events
            if isinstance(event, dict)
            and event.get("userId") == user_id
            and event.get("isRegeneration") is True
        )
        next_attempt = used + 1
        return next_attempt if next_attempt <= 2 else None

    fake_module.reserve_regeneration_attempt = MagicMock(
        side_effect=_reserve_regeneration_attempt
    )
    fake_module.release_regeneration_attempt = MagicMock(return_value=None)

    patches = [
        # --- workouts.py uses `from services import storage_service` ---
        # So we replace the module attribute on the routes module
        patch("api.routes.workouts.storage_service", fake_module),

        # --- chat.py does `from services import storage_service` at module level ---
        patch("api.routes.chat.storage_service", fake_module),

        # --- users.py uses direct imports ---
        patch("api.routes.users.get_user_profile", profile_mock),
        patch("api.routes.users.update_user_profile", update_profile_mock),
        patch("api.routes.users.record_user_login", record_login_mock),

        # --- feedback.py uses direct imports ---
        patch("api.routes.feedback.save_feedback", save_feedback_mock),
        patch("api.routes.feedback.get_all_feedback", get_all_feedback_mock),
        patch("api.routes.feedback.get_user_profile", profile_mock),

        # --- deps.py uses direct import ---
        patch("api.deps.get_user_profile", profile_mock),

        # --- wods.py uses direct imports ---
        patch("api.routes.wods.save_wod", save_wod_mock),
        patch("api.routes.wods.get_wod_by_date", get_wod_by_date_mock),
        patch("api.routes.wods.get_recent_wods", get_recent_wods_mock),
        patch("api.routes.wods.get_user_profile", profile_mock),
        patch("api.routes.wods.delete_wod_service", delete_wod_mock),
    ]

    for p in patches:
        p.start()

    # Return namespace for test customisation
    yield fake_module

    for p in patches:
        p.stop()


# ---------------------------------------------------------------------------
# Rate limit fixtures
#
# check_rate_limit is imported directly in workouts.py, so we must patch
# at the import site: `api.routes.workouts.check_rate_limit`
# get_user_usage is imported directly in users.py
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_rate_limit_breaker_between_tests():
    """Keep the process-global circuit breaker from leaking across tests."""
    try:
        from api.middleware.rate_limit import reset_rate_limit_circuit_breaker

        reset_rate_limit_circuit_breaker()
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def reset_ai_config_cache_between_tests():
    """Keep the async AI-config TTL cache from leaking across tests.

    The cache is invalidated by ``save_ai_settings()``/reset in production;
    the blanket reset here guarantees isolation even for tests that write
    ``app_settings`` rows directly or rotate environment variables.
    """
    try:
        from services.ai_settings_service import invalidate_ai_config_cache

        invalidate_ai_config_cache()
    except Exception:
        pass
    yield
    try:
        invalidate_ai_config_cache()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Settings-mode fixtures
#
# get_settings() is an lru_cache over the environment, so tests that need a
# specific deployment profile set env vars via monkeypatch and then rebuild
# the cached Settings. The cache is cleared again at teardown so later tests
# keep seeing the default self-hosted profile.
# ---------------------------------------------------------------------------

@pytest.fixture
def saas_rate_limits(monkeypatch):
    """Force the SaaS profile for a single test: ENABLE_RATE_LIMITS=true."""
    from config import reset_settings_cache

    monkeypatch.setenv("ENABLE_RATE_LIMITS", "true")
    reset_settings_cache()
    yield
    monkeypatch.delenv("ENABLE_RATE_LIMITS", raising=False)
    reset_settings_cache()


@pytest.fixture
def custom_knowledge_env(monkeypatch, tmp_path):
    """Point CUSTOM_KNOWLEDGE_PATH at a temp file and reset both caches.

    Returns the path object; tests write/edit the file to exercise reloads.
    """
    from config import reset_settings_cache
    from services import gemini_service

    path = tmp_path / "custom_knowledge.md"
    monkeypatch.setenv("CUSTOM_KNOWLEDGE_PATH", str(path))
    gemini_service._custom_knowledge_cache = None
    gemini_service._knowledge_base_cache = None
    reset_settings_cache()
    yield path
    monkeypatch.delenv("CUSTOM_KNOWLEDGE_PATH", raising=False)
    gemini_service._custom_knowledge_cache = None
    gemini_service._knowledge_base_cache = None
    reset_settings_cache()


@pytest.fixture
def mock_rate_limit_allowed():
    """Allow all rate-limit checks to pass (workout weekly quota only)."""
    rl_mock = AsyncMock(return_value=True)
    with patch("api.routes.workouts.check_rate_limit", rl_mock):
        yield rl_mock


@pytest.fixture
def mock_rate_limit_exceeded():
    """Simulate workout weekly rate limit exceeded."""
    rl_mock = AsyncMock(return_value=False)
    with patch("api.routes.workouts.check_rate_limit", rl_mock):
        yield rl_mock


@pytest.fixture
def mock_chat_rate_limiter():
    """Allow all per-minute chat rate-limit checks to pass."""
    with patch(
        "api.routes.chat.chat_limiter.is_allowed",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock_limiter:
        yield mock_limiter


@pytest.fixture
def mock_beta_code_limiter():
    """Allow all beta code rate-limit checks to pass."""
    with patch(
        "api.routes.users.beta_code_limiter.is_allowed",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock_limiter:
        yield mock_limiter


@pytest.fixture
def mock_rate_limit_usage():
    """Mock the get_user_usage function used by profile endpoints."""
    with patch(
        "api.routes.users.get_user_usage",
        new_callable=AsyncMock,
        return_value={"count": 2, "limit": 7, "weekStart": "2026-01-01"},
    ) as mock_usage:
        yield mock_usage


# ---------------------------------------------------------------------------
# Gemini / AI fixtures
#
# generate_custom_workout is imported directly in workouts.py:
#   `from services.gemini_service import generate_custom_workout`
# chat_with_coach is imported directly in chat.py:
#   `from services.gemini_service import chat_with_coach`
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_workout():
    """Return a deterministic GeneratedWorkout for test assertions."""
    return GeneratedWorkout(
        title="Test AMRAP Workout",
        markdownContent=(
            "## Warm Up\n- 5 min row\n\n"
            "## Main\n- 10 burpees\n- 15 box jumps\n- 20 wall balls"
        ),
        timerConfig=TimerConfig(type="AMRAP", durationMinutes=20),
        coachNotes="Scale as needed. Focus on consistent pacing.",
    )


@pytest.fixture
def mock_gemini(sample_workout):
    """Mock the Gemini generate_custom_workout at the workouts route import site."""
    with patch(
        "api.routes.workouts.generate_custom_workout",
        new_callable=AsyncMock,
        return_value=sample_workout,
    ) as mock_gen:
        yield mock_gen


@pytest.fixture
def mock_chat_with_coach():
    """Mock the Gemini chat_with_coach at the chat route import site."""
    async def _fake_chat(*args, **kwargs):
        yield {"type": "text", "content": "Great question! "}
        yield {"type": "text", "content": "Here's my coaching advice."}

    with patch(
        "api.routes.chat.chat_with_coach",
        side_effect=_fake_chat,
    ) as mock_chat:
        yield mock_chat


# ---------------------------------------------------------------------------
# Admin service fixtures
#
# admin.py uses `from services.admin_service import list_users_service, ...`
# so we patch at `services.admin_service.<func>` (the import site on admin.py
# resolves to the module attribute since it uses named imports from the module).
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_admin_service():
    """
    Mock admin_service functions used by admin routes.

    Returns a namespace for test customisation:
        mock_admin_service.list_users.return_value = [...]
    """
    list_users_mock = AsyncMock(return_value=[])
    update_user_mock = AsyncMock(return_value=UserProfile(
        id="target-user-1",
        name="Updated User",
        fitness_level=FitnessLevel.INTERMEDIATE,
        tier=UserTier.FREE,
        role=UserRole.USER,
        beta_approved=False,
    ))
    delete_user_mock = AsyncMock(return_value={"message": "User deleted successfully", "user_id": "target-user-1"})

    patches = [
        patch("api.routes.admin.list_users_service", list_users_mock),
        patch("api.routes.admin.update_user_service", update_user_mock),
        patch("api.routes.admin.delete_user_service", delete_user_mock),
    ]

    for p in patches:
        p.start()

    ns = MagicMock()
    ns.list_users = list_users_mock
    ns.update_user = update_user_mock
    ns.delete_user = delete_user_mock

    yield ns

    for p in patches:
        p.stop()


# ---------------------------------------------------------------------------
# Feedback delete inline-import fixture
#
# feedback.py delete endpoint does `from services.storage_service import delete_feedback_service`
# inside the function body, so we need to patch the source module.
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_feedback_delete():
    """Mock the inline-imported delete_feedback_service in feedback route."""
    with patch(
        "services.storage_service.delete_feedback_service",
        return_value=True,
    ) as mock_del:
        yield mock_del


# ---------------------------------------------------------------------------
# HTTP client fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
async def client(override_auth, mock_storage, mock_rate_limit_allowed, mock_rate_limit_usage, mock_analytics_service):
    """
    Async HTTP test client with all external services mocked.

    Includes:
    - Local auth overridden to return TEST_USER_ID
    - All storage_service functions mocked
    - Rate limiting set to allow
    - Usage stats mocked
    - Analytics service mocked
    """
    from httpx import AsyncClient, ASGITransport

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def admin_client(override_admin_auth, mock_storage, mock_rate_limit_allowed, mock_rate_limit_usage, mock_analytics_service):
    """
    Async HTTP test client with admin-level authentication.
    """
    from httpx import AsyncClient, ASGITransport

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def unauthenticated_client():
    """
    Async HTTP test client with NO auth overrides.
    Useful for testing that endpoints reject unauthenticated requests.
    """
    from httpx import AsyncClient, ASGITransport

    # Clear any leftover overrides
    app.dependency_overrides.clear()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Analytics service fixtures
#
# workouts.py does `from services import analytics_service`, so we patch the
# module attribute at `api.routes.workouts.analytics_service`.
# admin.py does `from services.analytics_service import get_regeneration_analytics`,
# so we patch the name directly at `api.routes.admin.get_regeneration_analytics`.
# ---------------------------------------------------------------------------

SAMPLE_REGENERATION_ANALYTICS = RegenerationAnalytics(
    totalGenerations=100,
    totalRegenerations=25,
    overallRegenerationRate=0.25,
    last30DaysGenerations=40,
    last30DaysRegenerations=10,
    last30DaysRate=0.25,
    byPreset=[],
    byIntensityBand=[],
    computedAt="2026-01-01T00:00:00+00:00",
)


@pytest.fixture
def mock_analytics_service():
    """
    Patch analytics_service at the workouts route import site.

    Returns a MagicMock module namespace so tests can customise calls:
        mock_analytics_service.log_generation_event.assert_called_once()
    """
    fake_analytics = MagicMock(name="mock_analytics_service")
    # log_generation_event is a regular (synchronous) function
    fake_analytics.log_generation_event = MagicMock(return_value=None)
    # get_regeneration_analytics is also synchronous
    fake_analytics.get_regeneration_analytics = MagicMock(
        return_value=SAMPLE_REGENERATION_ANALYTICS
    )

    patches = [
        patch("api.routes.workouts.analytics_service", fake_analytics),
        patch(
            "api.routes.admin.get_regeneration_analytics",
            fake_analytics.get_regeneration_analytics,
        ),
    ]

    for p in patches:
        p.start()

    yield fake_analytics

    for p in patches:
        p.stop()


@pytest.fixture
async def regen_client(override_auth, mock_storage, mock_rate_limit_allowed, mock_analytics_service):
    """
    Async HTTP test client pre-configured for regenerate endpoint tests.

    Includes all standard mocks; existing regeneration events are supplied
    by mutating ``mock_storage.list_regeneration_events_by_session``.
    """
    from httpx import AsyncClient, ASGITransport

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
