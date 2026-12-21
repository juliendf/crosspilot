---
title: Quickstart
description: Run CrossPilot with Docker Compose in three steps — files, .env, Setup Wizard.
---

Prerequisites: Docker with the `docker compose` plugin, and `openssl` (to generate a secret key).

## 1. Get the Compose files

Either download just the three files you need:

```bash
curl -fsSLO https://raw.githubusercontent.com/juliendf/crosspilot/main/docker-compose.yml
curl -fsSLO https://raw.githubusercontent.com/juliendf/crosspilot/main/docker-compose.postgres.yml
curl -fsSLO https://raw.githubusercontent.com/juliendf/crosspilot/main/.env.example
cp .env.example .env
```

…or clone the whole repository:

```bash
git clone https://github.com/juliendf/crosspilot.git
cd crosspilot
cp .env.example .env
```

## 2. Configure `.env`

Set a secret key and choose an AI provider — a Gemini API key, or any OpenAI-compatible endpoint:

```bash
# Required for auth (generate with: openssl rand -hex 32)
SECRET_KEY=$(openssl rand -hex 32)

# Option A — Gemini
GEMINI_API_KEY=your-gemini-api-key
#GEMINI_MODEL=gemini-3.5-flash-lite   # optional model override

# Option B — OpenAI-compatible (OpenAI, OpenRouter, Ollama, ...)
#AI_PROVIDER=openai_compatible
#AI_BASE_URL=http://host.docker.internal:11434/v1   # example: local Ollama
#AI_MODEL=llama3.1
#AI_API_KEY=                                        # optional (Ollama needs none)
```

`SECRET_KEY` must be at least 32 characters; the container refuses to start in production without it. Setting `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`) in `.env` preconfigures the AI provider — no admin-dashboard step needed; explicitly set AI variables always win over AI settings saved later in the admin dashboard (see [AI providers → precedence](/self-hosting/ai-providers/#precedence-env-vs-admin-settings)). Security is on by default: with `ENVIRONMENT=production` (the default), auth cookies are marked `Secure` (`COOKIE_SECURE` defaults to `true`) and the API attaches baseline security headers, including HSTS once HTTPS is active — see [Authentication & security](/self-hosting/auth-and-security/). If you first try the stack over plain `http://localhost:8000` and login seems broken, set `COOKIE_SECURE=false` in `.env` or put TLS in front (see [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/)). See the [AI providers guide](/self-hosting/ai-providers/) for model choices and the [environment reference](/reference/environment/) for every variable.

## 3. Run it

Pull the published image (default):

```bash
docker compose up -d
```

…or, if you cloned the repository, build the image locally from the root `Dockerfile` and run that instead — no wait for a fresh GHCR push, works offline, and you run exactly the code you checked out:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

The local image is tagged `crosspilot:local` (set `CROSSPILOT_IMAGE` in `.env` to change it). See [Docker & PostgreSQL](/self-hosting/docker/#pull-vs-build-the-image-locally) for the details.

Then open <http://localhost:8000> and complete the **First-Run Setup Wizard** to create the admin account. The API docs are at <http://localhost:8000/docs>.

The image runs as a non-root user (UID/GID 1000). On Linux, if the container cannot write to `./data`, fix the ownership once:

```bash
sudo chown -R 1000:1000 ./data
```

## Optional: run without login (single-user homelab)

`AUTH_MODE=none` skips login entirely and treats every request as the single admin user. It needs an explicit opt-in, and the port must stay on loopback:

```bash
# .env
AUTH_MODE=none
ALLOW_INSECURE_SINGLE_USER=true

docker compose -f docker-compose.homelab.yml up -d
```

The container refuses to start in production with `AUTH_MODE=none` but no `ALLOW_INSECURE_SINGLE_USER=true`, and `docker-compose.homelab.yml` binds the port to `127.0.0.1` so the unauthenticated API is only reachable from this machine. Never expose that profile to the internet — use the normal `AUTH_MODE=local` setup for anything reachable beyond localhost. See [Authentication & security](/self-hosting/auth-and-security/).

## Optional: PostgreSQL instead of SQLite

The default `DATABASE_URL` uses a SQLite file persisted to `./data/`. To use PostgreSQL:

```bash
POSTGRES_PASSWORD=your-db-password docker compose \
  -f docker-compose.yml -f docker-compose.postgres.yml up -d
```

The override spins up `postgres:16-alpine` and points `DATABASE_URL` at it automatically. See [Docker & PostgreSQL](/self-hosting/docker/).

## Local test build (`crosspilot:local`)

If you want to test the current `main` instead of the published image, build it locally and point compose at it:

```bash
git clone https://github.com/juliendf/crosspilot.git
cd crosspilot
docker build -t crosspilot:local .
```

Then edit `docker-compose.yml` (or create a `docker-compose.override.yml`) to replace the `image:` line:

```yaml
    image: crosspilot:local
    # build: .   # or simply uncomment this line instead of tagging manually
```

and run `docker compose up -d` as above.

## First-run Setup Wizard

When `ADMIN_EMAIL` is **unset**, the first account created through the wizard becomes the **admin** (guarded by a one-time bootstrap marker, so concurrent registrations yield at most one admin). If `ADMIN_EMAIL` is **set**, the first registrant is a regular user and only a registration matching that exact email is promoted — admin promotion happens at registration only, never on login. The wizard walks you through:

1. Creating the admin account (email + password).
2. Confirming the AI provider settings — you can also manage them later from the Admin Dashboard (`GET /api/config` exposes which features are enabled at runtime).

After that: [generate your first workout](/start/first-workout/).

## Verify

```bash
curl -s http://localhost:8000/readyz
```

returns:

```json
{"status":"ready","checks":{"api":"healthy","database":"healthy"}}
```

(or HTTP 503 with `{"status":"not_ready","checks":{"api":"healthy","database":"unhealthy"}}` if the database is unreachable). The container healthcheck uses the same endpoint. `GET /healthz` and its legacy alias `GET /health` return `{"status":"healthy","commit_sha":"..."}` for a basic liveness check.
