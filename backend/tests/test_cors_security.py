"""
CORS and forwarded-IP trust hardening (issue #35).

Covers:
    - CORS preflight and simple responses only allow the methods and headers
      the SPA actually uses (restricted instead of wildcard "*").
    - The forwarded-IP trust default is loopback, never "*", in the container
      CMD (Dockerfile) and its FORWARDED_ALLOW_IPS default.
"""

from pathlib import Path

import pytest
from fastapi.middleware.cors import CORSMiddleware

from main import app

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
DOCKERFILE = REPO_ROOT / "Dockerfile"

ALLOWED_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}
ALLOWED_HEADERS = {"Authorization", "Content-Type", "Accept", "X-Requested-With"}


class TestCorsRestricted:
    """CORS middleware only exposes the methods/headers actually used."""

    @staticmethod
    def _cors_middleware():
        """Extract the CORSMiddleware entry from the app middleware stack."""
        entries = [m for m in app.user_middleware if m.cls is CORSMiddleware]
        assert entries, "CORSMiddleware not registered"
        return entries[0]

    def test_middleware_kwarg_methods_are_restricted(self):
        """allow_methods lists exactly the used verbs, not '*'."""
        cors = self._cors_middleware()
        assert set(cors.kwargs["allow_methods"]) == {
            "GET",
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
            "OPTIONS",
        }

    def test_middleware_kwarg_headers_are_restricted(self):
        """allow_headers lists exactly the headers the SPA sends."""
        cors = self._cors_middleware()
        assert set(cors.kwargs["allow_headers"]) == {
            "Authorization",
            "Content-Type",
            "Accept",
            "X-Requested-With",
        }

    def test_middleware_kwarg_credentials_and_origins(self):
        """Credentials stay on and origins come from Settings."""
        cors = self._cors_middleware()
        assert cors.kwargs["allow_credentials"] is True
        assert isinstance(cors.kwargs["allow_origins"], list)
        assert "*" not in cors.kwargs["allow_origins"]


class TestCorsPreflight:
    """Preflight (OPTIONS) responses reflect the restricted policy."""

    @staticmethod
    async def _preflight(client, *, method: str, headers: dict | None = None):
        return await client.options(
            "/api/workouts/history",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": method,
                **(headers or {}),
            },
        )

    async def test_preflight_allowed_method(self, client):
        """A used verb (POST) gets a 200 with Access-Control-Allow-Methods."""
        response = await self._preflight(client, method="POST")
        assert response.status_code == 200
        assert "access-control-allow-origin" in response.headers
        allow_methods = response.headers["access-control-allow-methods"]
        assert "POST" in allow_methods
        assert allow_methods.upper() != "*"

    async def test_preflight_disallowed_method_not_advertised(self, client):
        """TRACE is not in the advertised method list."""
        response = await self._preflight(client, method="POST")
        allow_methods = response.headers["access-control-allow-methods"].upper()
        for banned in ("TRACE", "CONNECT"):
            assert banned not in allow_methods

    async def test_preflight_allowed_header_echoed(self, client):
        """Authorization is an allowed request header and is echoed back."""
        response = await self._preflight(
            client,
            method="POST",
            headers={"Access-Control-Request-Headers": "authorization, content-type"},
        )
        assert response.status_code == 200
        allow_headers = response.headers["access-control-allow-headers"].lower()
        assert "authorization" in allow_headers
        assert "content-type" in allow_headers

    async def test_preflight_disallowed_header_rejected(self, client):
        """A header outside the allow-list is not echoed back."""
        response = await self._preflight(
            client,
            method="POST",
            headers={"Access-Control-Request-Headers": "x-custom-secret-header"},
        )
        allow_headers = response.headers.get("access-control-allow-headers", "")
        assert "x-custom-secret-header" not in allow_headers.lower()

    async def test_simple_get_has_cors_origin(self, client):
        """A simple GET from an allowed origin carries the CORS origin header."""
        response = await client.get(
            "/api/workouts/history",
            headers={"Origin": "http://localhost:5173"},
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


class TestForwardedAllowIpsDefault:
    """The container never trusts '*' for forwarding headers by default."""

    def test_dockerfile_cmd_uses_env_var_default_loopback(self):
        """The CMD interpolates FORWARDED_ALLOW_IPS with a loopback fallback."""
        content = DOCKERFILE.read_text()
        assert "--proxy-headers" in content
        cmd_line = next(
            line for line in content.splitlines() if "--forwarded-allow-ips" in line
        )
        assert "${FORWARDED_ALLOW_IPS:-" in cmd_line
        default = cmd_line.split("${FORWARDED_ALLOW_IPS:-", 1)[1].split("}", 1)[0]
        assert default.strip("'\"") == "127.0.0.1,::1"
        assert "*" not in default

    def test_dockerfile_env_default_is_loopback(self):
        """ENV FORWARDED_ALLOW_IPS defaults to loopback, never '*'."""
        content = DOCKERFILE.read_text()
        env_lines = [
            line
            for line in content.splitlines()
            if line.startswith("ENV FORWARDED_ALLOW_IPS")
        ]
        assert env_lines, "Dockerfile must set a FORWARDED_ALLOW_IPS default"
        value = env_lines[-1].split("=", 1)[1].strip()
        assert value == "127.0.0.1,::1"
        assert "*" not in value

    def test_no_wildcard_forwarded_allow_ips_anywhere(self):
        """No literal forwarded-allow-ips='*' remains in the Dockerfile."""
        content = DOCKERFILE.read_text()
        for line in content.splitlines():
            if "--forwarded-allow-ips" in line:
                assert "'*'" not in line
                assert '"*"' not in line
