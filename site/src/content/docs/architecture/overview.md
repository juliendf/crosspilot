---
title: System architecture
description: Single-container FastAPI + React SPA, SQLAlchemy 2.0 + Alembic, dual-provider AI layer, encrypted settings, SSE streaming and runtime config flags.
---

## One container, two apps

The root `Dockerfile` is a two-stage build:

1. **Frontend stage** — `node:24-alpine` runs `npm ci && npm run build` on the React 18 + TypeScript + Vite app with an empty `VITE_API_URL`, so the SPA calls relative `/api/...` paths served by the same origin.
2. **Runtime stage** — `python:3.11-slim` installs backend requirements, copies `backend/` and the built SPA to `/app/static`, and runs uvicorn as non-root user `appuser` (UID/GID 1000).

The FastAPI app serves the SPA statically and exposes the JSON API under `/api/`. One process, one port, one healthcheck on `/readyz`.

## Backend layout

```
backend/
├── main.py                       # App init, CORS, static SPA serving, router registration
├── config.py                     # Typed Settings from env vars (single source of config)
├── cli.py                        # Management CLI (reset-password, promote-admin, prune)
├── api/
│   ├── routes/                   # HTTP endpoints per domain
│   ├── middleware/auth.py        # Local JWT bearer verification (AUTH_MODE=none bypasses it)
│   ├── middleware/rate_limit.py  # Per-user/tier rate limiting (ENABLE_RATE_LIMITS)
│   └── deps.py                   # Dependency injection helpers
├── services/
│   ├── ai_client.py              # AI provider selection
│   ├── providers/                # gemini_provider.py, openai_compatible_provider.py
│   ├── gemini_service.py         # Workout generation + streaming chat
│   ├── auth_service.py           # Argon2id hashing, JWT, refresh tokens
│   ├── storage_*.py              # SQLAlchemy CRUD per domain
│   ├── training_plan_service.py  # Plan skeleton generation
│   ├── session_generation_service.py  # Per-session generation with adaptive context
│   ├── ai_settings_service.py    # Admin-managed AI settings (DB-backed, overridable)
│   └── fallback_workout_service.py    # Fallback when the AI is unavailable
├── db/
│   ├── session.py                # Engine + session factory (DATABASE_URL)
│   ├── models.py                 # ORM models
│   └── migrations.py             # AUTO_MIGRATE bootstrap (Alembic handles versions)
├── alembic/                      # Versioned schema migrations
└── models/                       # Pydantic request/response schemas
```

## Persistence

SQLAlchemy 2.0 via a single `DATABASE_URL` — `sqlite:////data/crosspilot.db` by default, `postgresql+psycopg://...` optional. Schema changes ship as Alembic migrations; `alembic upgrade head` runs at container start. SQLite is appropriate for a single user or household; PostgreSQL for multi-user instances.

## The dual-provider AI layer

`services/ai_client.py` selects between `providers/gemini_provider.py` and `providers/openai_compatible_provider.py` based on `AI_PROVIDER`. Both implement the same interface, so workout generation, streaming chat and training plans are provider-agnostic. Capability flags (`AI_SUPPORTS_JSON_MODE`, `AI_SUPPORTS_TOOLS`) let degraded endpoints still work without structured output or tool calling.

Admin-managed AI settings live in the database (encrypted at rest in `app_settings`) and override environment variables when `ALLOW_UI_AI_CONFIG` permits dashboard editing.

## Streaming

Chat and stream generation use **Server-Sent Events**. The endpoints always return HTTP 200; errors travel inside the stream body. Reverse proxies must not buffer (see [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/)).

## Runtime configuration flags

The frontend never bakes runtime behavior into build-time `VITE_*` variables. It fetches `GET /api/config` at startup, which exposes non-secret flags: `authMode`, `allowRegistration`, `aiProvider`, `needsSetup`, and more. That is why a single published image can serve a homelab instance and the hosted SaaS unchanged.

## Rate limits

Per-user weekly quotas by tier — `free` (7/week), `premium` (30/week), `elite` (unlimited) — implemented with atomic upsert counters in the `rate_limits` table, off by default (`ENABLE_RATE_LIMITS=false`) for self-hosting.
