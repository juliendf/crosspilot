"""Tests for SPA static serving (Phase 5, self-hosting migration).

Covers:
- `main.mount_spa_static` mount/skip behaviour with a temp static dir.
- `GET /` returning JSON in dev mode and index.html when the SPA is built.
- Catch-all route: assets, root static files, client-route fallback,
  `/api/*` 404 JSON and path-traversal rejection.
- SSE reverse-proxy headers (`X-Accel-Buffering`, `Cache-Control`) on the
  two streaming endpoints.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from main import app as main_app
from main import mount_spa_static

INDEX_HTML = "<!doctype html><html><body><div id='root'></div></body></html>"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_static_dir(tmp_path: Path) -> Path:
    """Create a realistic built-SPA directory under tmp_path."""
    static_dir = tmp_path / "static"
    (static_dir / "assets").mkdir(parents=True)
    (static_dir / "index.html").write_text(INDEX_HTML)
    (static_dir / "assets" / "app.js").write_text("console.log('app');")
    (static_dir / "manifest.webmanifest").write_text('{"name": "CrossPilot"}')
    (static_dir / "sw.js").write_text("self.addEventListener('install', () => {})")
    return static_dir


def _build_test_app(static_dir: Path) -> FastAPI:
    """Fresh FastAPI app with an API route plus the SPA mounted on it."""
    test_app = FastAPI()

    @test_app.get("/api/known")
    async def known_route():
        return {"ok": True}

    assert mount_spa_static(test_app, static_dir) is True
    return test_app


async def _get_client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


# ---------------------------------------------------------------------------
# mount_spa_static
# ---------------------------------------------------------------------------

class TestMountSpaStatic:
    async def test_returns_false_when_dir_missing(self, tmp_path):
        assert mount_spa_static(FastAPI(), tmp_path / "does-not-exist") is False

    async def test_returns_false_when_index_html_missing(self, tmp_path):
        empty = tmp_path / "empty"
        empty.mkdir()
        assert mount_spa_static(FastAPI(), empty) is False

    async def test_returns_true_when_spa_present(self, tmp_path):
        static_dir = _build_static_dir(tmp_path)
        test_app = FastAPI()
        assert mount_spa_static(test_app, static_dir) is True


# ---------------------------------------------------------------------------
# GET / behaviour
# ---------------------------------------------------------------------------

class TestRootEndpoint:
    async def test_root_returns_json_when_no_static_dir(self):
        """Local dev mode: /app/static does not exist, JSON payload is kept."""
        async with await _get_client(main_app) as client:
            resp = await client.get("/")

        assert resp.status_code == 200
        assert "running" in resp.json()["message"].lower()

    async def test_root_returns_index_html_when_built(self, tmp_path, monkeypatch):
        """Self-hosted mode: settings.static_dir containing index.html wins."""
        from config import reset_settings_cache

        static_dir = _build_static_dir(tmp_path)
        monkeypatch.setenv("STATIC_DIR", str(static_dir))
        reset_settings_cache()
        try:
            async with await _get_client(main_app) as client:
                resp = await client.get("/")
        finally:
            reset_settings_cache()

        assert resp.status_code == 200
        assert resp.text == INDEX_HTML


# ---------------------------------------------------------------------------
# Catch-all route behaviour (fresh app mounted on tmp_path)
# ---------------------------------------------------------------------------

class TestSpaCatchAll:
    @pytest.fixture
    async def spa_client(self, tmp_path):
        async with await _get_client(_build_test_app(_build_static_dir(tmp_path))) as ac:
            yield ac

    async def test_serves_built_asset(self, spa_client):
        resp = await spa_client.get("/assets/app.js")
        assert resp.status_code == 200
        assert resp.text == "console.log('app');"

    async def test_serves_root_static_files(self, spa_client):
        manifest = await spa_client.get("/manifest.webmanifest")
        assert manifest.status_code == 200
        assert json.loads(manifest.text)["name"] == "CrossPilot"

        sw = await spa_client.get("/sw.js")
        assert sw.status_code == 200
        assert "install" in sw.text

    @pytest.mark.parametrize("route", ["/app/custom", "/setup"])
    async def test_client_routes_fall_back_to_index_html(self, spa_client, route):
        resp = await spa_client.get(route)
        assert resp.status_code == 200
        assert resp.text == INDEX_HTML

    @pytest.mark.parametrize("route", ["/api/nonexistent", "/api"])
    async def test_api_paths_return_404_json(self, spa_client, route):
        resp = await spa_client.get(route)
        assert resp.status_code == 404
        assert resp.json() == {"detail": "Not found"}

    async def test_real_api_route_still_resolves(self, spa_client):
        resp = await spa_client.get("/api/known")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}

    async def test_path_traversal_is_blocked(self, tmp_path):
        static_dir = _build_static_dir(tmp_path)
        secret = tmp_path / "secret.txt"
        secret.write_text("TOP SECRET")
        async with await _get_client(_build_test_app(static_dir)) as client:
            for path in ["/%2e%2e/secret.txt", "/..%2Fsecret.txt"]:
                resp = await client.get(path)
                assert resp.status_code == 404
                assert resp.json() == {"detail": "Not found"}
                assert "TOP SECRET" not in resp.text

    async def test_unknown_root_level_path_falls_back_to_index(self, spa_client):
        resp = await spa_client.get("/totally-unknown-page")
        assert resp.status_code == 200
        assert resp.text == INDEX_HTML


# ---------------------------------------------------------------------------
# SSE reverse-proxy headers
# ---------------------------------------------------------------------------

class TestSseProxyHeaders:
    async def test_generate_stream_headers(self, client, sample_workout):
        async def _fake_stream(*args, **kwargs):
            yield {"type": "workout", "data": sample_workout.model_dump()}

        with patch(
            "api.routes.workouts.generate_custom_workout_stream",
            side_effect=_fake_stream,
        ):
            resp = await client.post(
                "/api/workouts/generate/stream", json={"intensity": 6, "duration": 45}
            )

        assert resp.status_code == 200
        assert resp.headers["x-accel-buffering"] == "no"
        assert resp.headers["cache-control"] == "no-cache"

    async def test_chat_message_headers(self, client, mock_chat_rate_limiter, mock_chat_with_coach):
        resp = await client.post(
            "/api/chat/message",
            json={
                "workoutId": "w123",
                "message": "Help me",
                "context": {"title": "Test", "timerConfig": {"type": "AMRAP"}},
                "history": [],
            },
        )

        assert resp.status_code == 200
        assert resp.headers["x-accel-buffering"] == "no"
        assert resp.headers["cache-control"] == "no-cache"
