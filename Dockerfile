# ── Stage 1: Frontend build ────────────────────────────────────
# Build static SPA once on the native host platform (output is arch-independent).
FROM --platform=$BUILDPLATFORM node:24-alpine AS frontend-builder

WORKDIR /frontend

COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./

# Empty VITE_API_URL → the SPA calls relative /api/... served by the
# same container. Nothing is baked at build time.
ENV VITE_API_URL=""
RUN npm run build

# ── Stage 2: Backend + static SPA ──────────────────────────────
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./

# Project version manifest (single source of truth): backend/config.py reads
# `frontend/package.json` so GET /api/config and OpenAPI report the real version.
COPY --from=frontend-builder /frontend/package.json /app/frontend/package.json

# Serve the built SPA from FastAPI (static_dir=/app/static in prod image)
COPY --from=frontend-builder /frontend/dist /app/static

RUN mkdir -p /data && python -m compileall -q .

# Non-root runtime user (UID/GID 1000). For bind-mounted ./data volumes,
# ensure the host directory is owned by UID 1000 (e.g. `chown -R 1000:1000 ./data`).
RUN groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app /data

USER appuser

EXPOSE 8000

# Single migration entry point: the container CMD runs `alembic upgrade head`
# before uvicorn starts. AUTO_MIGRATE (FastAPI lifespan) stays true by default
# for bare-metal `uvicorn main:app` runs, but is disabled in the container so
# the lifespan does not run the same migrations a second time.
ENV AUTO_MIGRATE=false

# Trust loopback proxies only by default. Operators fronting CrossPilot with a
# reverse proxy over a Docker bridge network (Traefik/Caddy/Nginx container)
# must set FORWARDED_ALLOW_IPS to the proxy's IP or CIDR so uvicorn's
# ProxyHeadersMiddleware rewrites request.client (used by IP-based rate
# limiting) instead of trusting spoofable client-supplied X-Forwarded-For.
ENV FORWARDED_ALLOW_IPS=127.0.0.1,::1

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/readyz')"

CMD ["sh", "-c", "alembic upgrade head && exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1,::1}\""]
