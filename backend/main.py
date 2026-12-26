import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders

# Load environment variables
load_dotenv()

# Imported after load_dotenv() so the version lookup and settings see the env.
from config import APP_VERSION

logger = logging.getLogger(__name__)

# Ceiling for request bodies on mutating routes. Well above any legitimate
# payload (a 50k-char workout serialises to well under 128 KB of JSON) but
# tight enough that a single request cannot push hundreds of megabytes into
# the app. Responses are never touched, so SSE streaming is unaffected.
MAX_REQUEST_BODY_BYTES = 256 * 1024
_BODY_LIMIT_METHODS = frozenset({"POST", "PUT", "PATCH"})


class _PayloadTooLarge(Exception):
    """Internal signal raised when the streamed body exceeds the ceiling."""


class BodySizeLimitMiddleware:
    """Return 413 when a mutating request's body exceeds the size ceiling.

    Two layers of defence:

    * the ``Content-Length`` header is rejected up front, before the route
      runs (cheap, and what a well-behaved HTTP client always triggers);
    * while the body is streamed in, each chunk is counted so a request
      without a ``Content-Length`` (chunked encoding) still gets cut off.

    Responses are passed through untouched, so SSE and every other response
    path are completely unaffected.
    """

    def __init__(self, app, max_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope.get("method") not in _BODY_LIMIT_METHODS:
            await self.app(scope, receive, send)
            return

        headers = Headers(raw=scope.get("headers", []))
        content_length = headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > self.max_bytes:
            await self._reject(send)
            return

        received = 0
        response_started = False

        async def guarded_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        async def guarded_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    logger.warning(
                        "Rejecting request: streamed body exceeded %d bytes",
                        self.max_bytes,
                    )
                    raise _PayloadTooLarge()
            return message

        try:
            await self.app(scope, guarded_receive, guarded_send)
        except _PayloadTooLarge:
            # If the route already started responding we cannot send a clean
            # 413; re-raise so the server surfaces the broken connection.
            if response_started:
                raise
            await self._reject(send)

    async def _reject(self, send) -> None:
        payload = json.dumps(
            {
                "detail": {
                    "error_code": "payload_too_large",
                    "message": (
                        "Request body exceeds the "
                        f"{MAX_REQUEST_BODY_BYTES // 1024} KB limit."
                    ),
                }
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(payload)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Apply pending Alembic migrations on startup (AUTO_MIGRATE=true default).

    Optionally run one retention-cleanup pass (ENABLE_STARTUP_RETENTION_CLEANUP,
    default false — prefer `python -m cli prune` from cron for large tables).
    """
    try:
        from db.migrations import run_migrations

        await asyncio.to_thread(run_migrations)
    except Exception:
        logger.exception("Database migration step failed at startup")
        raise

    if get_settings().enable_startup_retention_cleanup:
        try:
            from services.retention_service import run_retention_cleanup

            report = await asyncio.to_thread(run_retention_cleanup)
            logger.info("Startup retention cleanup: %s", report.as_dict())
        except Exception:
            # Never block serving traffic because a cleanup pass failed; the
            # CLI (python -m cli prune) can finish the job.
            logger.exception("Startup retention cleanup failed (ignored)")
    yield


app = FastAPI(
    title="CrossPilot API",
    description="Backend API for CrossPilot",
    version=APP_VERSION,
    lifespan=lifespan,
)

# CORS Configuration
# Origins come from the centralized Settings (ALLOWED_ORIGINS, comma-separated)
# and default to the local development origin.
from config import get_settings

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().allowed_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-Requested-With"],
)


# Baseline security headers applied to every HTTP response (see
# site/src/content/docs/self-hosting/auth-and-security.md). The CSP ships in
# report-only mode until the SPA/PWA (inline scripts, service worker) has been
# validated against real browser reports.
_CSP_REPORT_ONLY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "worker-src 'self' blob:; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

_HSTS_VALUE = "max-age=31536000; includeSubDomains"


class SecurityHeadersMiddleware:
    """Attach baseline security headers to every HTTP response.

    Pure ASGI middleware: response messages are forwarded immediately after
    the headers are appended, nothing is buffered, so SSE streaming is
    unaffected. Settings are read per request (``get_settings()`` is cached)
    so tests can flip ``ENVIRONMENT``/``COOKIE_SECURE`` between requests.

    HSTS is emitted only when the deployment runs in production AND
    ``cookie_secure`` is enabled (i.e. HTTPS is expected) — advertising
    HSTS over plain HTTP would lock browsers into HTTPS they cannot reach.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                settings = get_settings()
                headers = MutableHeaders(raw=message.setdefault("headers", []))
                headers.append("x-content-type-options", "nosniff")
                headers.append("x-frame-options", "DENY")
                headers.append(
                    "referrer-policy", "strict-origin-when-cross-origin"
                )
                headers.append(
                    "permissions-policy",
                    "camera=(), microphone=(), geolocation=()",
                )
                headers.append(
                    "content-security-policy-report-only",
                    _CSP_REPORT_ONLY,
                )
                if settings.environment == "production" and settings.cookie_secure:
                    headers.append("strict-transport-security", _HSTS_VALUE)
            await send(message)

        await self.app(scope, receive, send_with_headers)


class _NonSSEResponseGZipMiddleware:
    """Apply GZip compression while automatically skipping SSE (`text/event-stream`) responses."""

    def __init__(self, app, minimum_size: int = 1000, compresslevel: int = 9) -> None:
        self.app = app
        self.minimum_size = minimum_size
        self.compresslevel = compresslevel

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        bypass_sse = False

        async def _guarded_app(inner_scope, inner_receive, gzip_send):
            async def _routing_send(message):
                nonlocal bypass_sse
                if message["type"] == "http.response.start":
                    headers = Headers(raw=message.get("headers", []))
                    if "text/event-stream" in headers.get("content-type", "").lower():
                        bypass_sse = True
                        await send(message)
                        return
                if bypass_sse:
                    await send(message)
                    return
                await gzip_send(message)

            await self.app(inner_scope, inner_receive, _routing_send)

        gzip_app = GZipMiddleware(
            _guarded_app,
            minimum_size=self.minimum_size,
            compresslevel=self.compresslevel,
        )
        await gzip_app(scope, receive, send)


app.add_middleware(_NonSSEResponseGZipMiddleware, minimum_size=1000)

# Reject oversized request bodies on mutating routes (413). Added last so it
# wraps the whole stack; it never inspects or modifies responses.
app.add_middleware(BodySizeLimitMiddleware)

# Baseline security headers on every response. Registered after the body-size
# middleware so it is the outermost wrapper: even synthesized responses (413
# body-limit rejections, 500s) carry the headers.
app.add_middleware(SecurityHeadersMiddleware)


@app.get("/")
async def root():
    """Serve the built SPA index.html in self-hosted mode, JSON otherwise."""
    index_file = Path(get_settings().static_dir) / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return {"message": "CrossPilot API is running"}


def mount_spa_static(target_app: FastAPI, static_dir: Path) -> bool:
    """Mount the built SPA static files onto ``target_app``.

    Registers a catch-all GET route serving static assets and falling back to
    ``index.html`` for client-side routes. Must be called AFTER all API routers
    are included so ``/api/*``, health and docs routes keep priority.

    Args:
        target_app: FastAPI application to attach the SPA to.
        static_dir: Directory containing the built frontend (with index.html).

    Returns:
        True when the SPA was mounted, False when ``static_dir`` does not
        contain a built frontend (local Vite dev mode).
    """
    static_dir = Path(static_dir)
    index_file = static_dir / "index.html"
    if not (static_dir.is_dir() and index_file.is_file()):
        return False

    assets_dir = static_dir / "assets"
    if assets_dir.is_dir():
        target_app.mount(
            "/assets", StaticFiles(directory=assets_dir), name="spa_assets"
        )

    static_root = static_dir.resolve()

    @target_app.get("/{full_path:path}", include_in_schema=False)
    async def spa_catch_all(full_path: str):
        """Serve static files or fall back to the SPA entry point.

        Args:
            full_path: Requested path relative to the static root.

        Returns:
            FileResponse for existing files or index.html; 404 JSON for
            unknown /api/* paths (so API 404s never return HTML) and for
            path-traversal attempts escaping the static root.
        """
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not found"})

        candidate = (static_root / full_path).resolve()
        if not candidate.is_relative_to(static_root):
            return JSONResponse(status_code=404, content={"detail": "Not found"})

        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(static_root / "index.html")

    return True


async def _health_payload() -> dict:
    """Basic health check - always returns 200 if the app is running."""
    return {
        "status": "healthy",
        "commit_sha": os.getenv("COMMIT_SHA") or "unknown",
    }


@app.get("/health")
async def health_check_legacy():
    return await _health_payload()


@app.get("/healthz")
async def health_check():
    return await _health_payload()


@app.get("/readyz")
async def readiness_check():
    """
    Readiness check - verifies critical dependencies are available.
    Returns 200 if all dependencies are healthy, 503 otherwise.
    """
    checks = {
        "api": "healthy",
        "database": "unknown"
    }

    try:
        from db.session import check_database_connection

        await asyncio.to_thread(check_database_connection)
        checks["database"] = "healthy"
        return {"status": "ready", "checks": checks}
    except Exception:
        logger.exception("Readiness check failed")
        checks["database"] = "unhealthy"
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "checks": checks},
        )

# Include Routers
from api.routes import workouts, chat, users, admin, wods, auth
from api.routes import config as config_routes

app.include_router(config_routes.router)
app.include_router(auth.router)
app.include_router(workouts.router)
app.include_router(chat.router)
app.include_router(users.router)
app.include_router(admin.router)
app.include_router(wods.router, prefix="/api/wods", tags=["WODs"])

from api.routes import feedback
app.include_router(feedback.router)

from api.routes import training_plans, training_plan_sessions
app.include_router(training_plans.router)
app.include_router(training_plan_sessions.router)

# Serve the built SPA (self-hosted single-container mode). No-op when the
# static directory is absent (local Vite dev mode).
mount_spa_static(app, Path(get_settings().static_dir))
