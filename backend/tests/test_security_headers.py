"""Tests for secure-cookie defaults and baseline security headers.

Covers GitHub issue #28:
    - `COOKIE_SECURE` defaults to True in production and False in
      development, with explicit env-var overrides always winning.
    - Every HTTP response carries the baseline security headers
      (X-Content-Type-Options, X-Frame-Options, Referrer-Policy,
      Permissions-Policy, CSP report-only).
    - HSTS is emitted only in production when cookie_secure is active.
    - The production refresh cookie is `Secure; HttpOnly; SameSite=lax`.
"""

import pytest
from httpx import AsyncClient, ASGITransport

from config import get_settings, reset_settings_cache
from main import app


@pytest.fixture
def env_profile(monkeypatch):
    """Set a full env profile and rebuild the cached settings for one test.

    Args:
        monkeypatch: pytest monkeypatch fixture.
        **vars: Env var name -> raw string value.

    Returns:
        Callable that applies the env vars and resets the settings cache.
    """

    def _apply(**overrides) -> None:
        for key, value in overrides.items():
            monkeypatch.setenv(key, value)
        reset_settings_cache()

    yield _apply
    reset_settings_cache()


async def _bare_client() -> AsyncClient:
    """HTTP client against the app without auth overrides."""
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


class TestCookieSecureDefaults:
    """cookie_secure derives from ENVIRONMENT unless explicitly overridden."""

    def test_development_defaults_to_false(self):
        """Development (the pytest profile) keeps Secure cookies off."""
        settings = get_settings()
        assert settings.environment == "development"
        assert settings.cookie_secure is False

    def test_production_defaults_to_true(self, env_profile):
        """Production defaults to Secure cookies on."""
        env_profile(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 32,
        )
        settings = get_settings()
        assert settings.environment == "production"
        assert settings.cookie_secure is True

    def test_explicit_false_overrides_production(self, env_profile):
        """COOKIE_SECURE=false beats the production default (local HTTP)."""
        env_profile(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 32,
            COOKIE_SECURE="false",
        )
        assert get_settings().cookie_secure is False

    def test_explicit_true_overrides_development(self, env_profile):
        """COOKIE_SECURE=true beats the development default."""
        env_profile(
            ENVIRONMENT="development",
            COOKIE_SECURE="true",
        )
        assert get_settings().cookie_secure is True


class TestSecurityHeaders:
    """Baseline security headers on every response."""

    EXPECTED_HEADERS = {
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "referrer-policy": "strict-origin-when-cross-origin",
        "permissions-policy": "camera=(), microphone=(), geolocation=()",
    }

    async def test_baseline_headers_present_in_development(self, client):
        """Development responses carry all baseline headers, no HSTS."""
        response = await client.get("/healthz")

        assert response.status_code == 200
        for name, value in self.EXPECTED_HEADERS.items():
            assert response.headers[name] == value
        csp = response.headers["content-security-policy-report-only"]
        assert csp.startswith("default-src 'self'")
        assert "frame-ancestors 'none'" in csp
        assert "strict-transport-security" not in response.headers

    async def test_headers_on_error_responses(self, unauthenticated_client):
        """Synthesized error responses (401/403) also carry the headers."""
        response = await unauthenticated_client.get("/api/auth/me")

        assert response.status_code in (401, 403)
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"

    async def test_hsts_emitted_in_production_with_secure_cookies(
        self, client, env_profile
    ):
        """Production + cookie_secure=True emits HSTS."""
        env_profile(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 32,
        )
        response = await client.get("/healthz")

        assert response.headers["strict-transport-security"] == (
            "max-age=31536000; includeSubDomains"
        )

    async def test_no_hsts_in_production_over_plain_http(
        self, client, env_profile
    ):
        """Production with COOKIE_SECURE=false (HTTP) must not emit HSTS."""
        env_profile(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 32,
            COOKIE_SECURE="false",
        )
        response = await client.get("/healthz")

        assert response.status_code == 200
        assert "strict-transport-security" not in response.headers


class TestProductionRefreshCookie:
    """The refresh cookie honours the production Secure default."""

    REGISTER_BODY = {
        "email": "athlete@example.com",
        "password": "sup3r-secret-pass",
        "name": "Athlete One",
    }

    async def test_production_cookie_is_secure_httponly_samesite_lax(
        self, env_profile
    ):
        """Production default emits `Secure; HttpOnly; SameSite=lax`."""
        env_profile(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 32,
        )
        async with await _bare_client() as ac:
            response = await ac.post("/api/auth/register", json=self.REGISTER_BODY)

        assert response.status_code == 200
        set_cookie = response.headers["set-cookie"].lower()
        assert "cp_refresh_token=" in set_cookie
        assert "secure" in set_cookie
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie

    async def test_explicit_override_removes_secure_flag(self, env_profile):
        """Explicit COOKIE_SECURE=false in production drops the Secure flag."""
        env_profile(
            ENVIRONMENT="production",
            SECRET_KEY="x" * 32,
            COOKIE_SECURE="false",
        )
        async with await _bare_client() as ac:
            response = await ac.post("/api/auth/register", json=self.REGISTER_BODY)

        assert response.status_code == 200
        set_cookie = response.headers["set-cookie"].lower()
        assert "cp_refresh_token=" in set_cookie
        assert "secure" not in set_cookie
        assert "httponly" in set_cookie
