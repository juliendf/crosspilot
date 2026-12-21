---
title: Docker & PostgreSQL
description: Single-container deployment, the ./data volume, UID 1000 permissions, optional PostgreSQL, upgrades and backups.
---

## The single container

The root `Dockerfile` builds one image that runs the FastAPI backend on port 8000 and serves the built React app as static files from the same process. The published image is `ghcr.io/juliendf/crosspilot:latest`.

`docker-compose.yml` (trimmed to the essentials):

```yaml
services:
  crosspilot:
    image: ${CROSSPILOT_IMAGE:-ghcr.io/juliendf/crosspilot:latest}
    container_name: crosspilot
    restart: unless-stopped
    ports:
      - "${CROSSPILOT_PORT:-8000}:8000"
    env_file:
      - .env
    volumes:
      - ./data:/data
```

On start, the container CMD runs `alembic upgrade head` (schema migrations) and then starts uvicorn. The container image sets `AUTO_MIGRATE=false`, so the FastAPI lifespan skips migrations — the CMD is the single migration entry point in the container. The healthcheck polls `/readyz` inside the container.

uvicorn is started with `--proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1,::1}"`. Loopback proxies are trusted by default; a reverse proxy running as another container (Traefik, Caddy, Nginx) must be added to `FORWARDED_ALLOW_IPS` in `.env` (its IP or the compose network CIDR) so its `X-Forwarded-For`/`X-Forwarded-Proto` headers are honored by the IP-based rate limiting and the HTTPS-aware cookie logic. See [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/#trusted-proxies-forwarded_allow_ips).

## Pull vs build the image locally

By default `docker compose up -d` pulls `ghcr.io/juliendf/crosspilot:latest`. The image name is overridable with `CROSSPILOT_IMAGE` (compose-only variable, not read by the app).

To build and run the image locally from the root `Dockerfile` (no wait for a fresh GHCR push, works offline, and you run exactly the code you checked out), add the build override file and force a build:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

The image is tagged `crosspilot:local` (the `docker-compose.build.yml` default) and picked up by the base file; set `CROSSPILOT_IMAGE=crosspilot:local` in `.env` to pin it for later plain `up -d` runs. Building requires the cloned repository — the downloaded compose files + `.env` alone only support the pull flow.

Homelab variant:

```bash
docker compose -f docker-compose.homelab.yml -f docker-compose.build.yml up -d --build
```

To go back to the published image, drop the `-f docker-compose.build.yml` flag (and `unset CROSSPILOT_IMAGE`, or remove it from `.env`) and run `docker compose pull && docker compose up -d`.

## The `./data` volume

Everything persistent lives in `/data` inside the container, bind-mounted to `./data` on the host:

- `crosspilot.db` — the SQLite database (default `DATABASE_URL=sqlite:////data/crosspilot.db`).
- `custom_knowledge.md` — optional [custom coaching knowledge](/self-hosting/ai-providers/#custom-coaching-knowledge).

### UID 1000 permissions

The container runs as a **non-root user with UID/GID 1000**. On Linux hosts, a bind-mounted `./data` created by your own user (often UID 1000 already, but not always) can be unwritable for the container. Fix it once:

```bash
sudo chown -R 1000:1000 ./data
```

Symptom of the wrong owner: the container starts but fails on database writes, or Alembic migrations crash at boot. See [Troubleshooting](/reference/troubleshooting/#the-container-cannot-write-to-data).

### Maintenance: retention cleanup (`cli prune`)

The database keeps unbounded analytics, expired rate-limit windows, expired/revoked refresh tokens and legacy orphan shares unless they are pruned. The retention cleanup (issue #29) deletes them in bounded batches; run it on demand from the host (cron-friendly):

```bash
docker exec crosspilot python -m cli prune --dry-run   # report only, deletes nothing
docker exec crosspilot python -m cli prune             # delete in batches
# e.g. nightly at 03:30 (host crontab):
# 30 3 * * * docker exec crosspilot python -m cli prune >> /var/log/crosspilot-prune.log 2>&1
```

Tune the windows with the `RETENTION_*` variables — see [Environment variables](/reference/environment/#data-retention-issue-29) and [Auth & security](/self-hosting/auth-and-security/#shared-workout-links). Alternatively, set `ENABLE_STARTUP_RETENTION_CLEANUP=true` to run one pass when the container boots (failures are logged and never block startup).

### Maintenance: AI key re-encryption (`cli rotate-ai-key`)

The AI provider API key saved from the Admin Dashboard is encrypted at rest with a key derived from `AI_ENCRYPTION_KEY` (falling back to `SECRET_KEY`). If you rotate either secret, previously stored keys become undecryptable until you re-encrypt them:

```bash
docker exec crosspilot python -m cli rotate-ai-key --from-key <old-key> [--to-key <new-key>]
```

Run it **once** after changing the key in `.env` (before or right after restarting the container — `--to-key` defaults to the key currently set in the environment). A wrong `--from-key` fails with exit code 1 and changes nothing; there is no automatic rewrite at startup. See [Auth & security](/self-hosting/auth-and-security/#ai-key-encryption-ai_encryption_key).

## Ports

- Inside the container, uvicorn listens on `${PORT:-8000}` (the `Dockerfile` CMD), so `PORT=8000` in practice.
- The host port is `CROSSPILOT_PORT` (default `8000`), mapped to container port 8000. Change it in `.env` if 8000 is taken: `CROSSPILOT_PORT=8001`.

## Single-user homelab mode (loopback only)

`AUTH_MODE=none` removes login entirely: every request is authenticated as the single admin user. It therefore requires an explicit opt-in — the container **refuses to start in production** unless `ALLOW_INSECURE_SINGLE_USER=true` is also set — and the published port must stay on loopback.

`docker-compose.homelab.yml` is a ready-made loopback-only profile (same service as `docker-compose.yml`, but bound to `127.0.0.1`):

```bash
# .env
# AUTH_MODE=none
# ALLOW_INSECURE_SINGLE_USER=true

docker compose -f docker-compose.homelab.yml up -d
```

The unauthenticated API is then reachable only from the Docker host (`http://127.0.0.1:8000`). Do not re-bind it to `0.0.0.0`, publish it through a router port-forward, or put it on a shared network — use `AUTH_MODE=local` with real accounts for anything beyond this machine. Startup logs a prominent warning in this mode, and `GET /api/config` reports `"insecureSingleUser": true`.

## PostgreSQL (optional)

SQLite is fine for a single user or a household. For multi-user or hosted use, add the PostgreSQL override:

```bash
POSTGRES_PASSWORD=your-db-password docker compose \
  -f docker-compose.yml -f docker-compose.postgres.yml up -d
```

The override adds a `postgres:16-alpine` service (with its own healthcheck and a `pgdata` named volume) and sets the app's `DATABASE_URL` to `postgresql+psycopg://crosspilot:<password>@postgres:5432/crosspilot`. `POSTGRES_USER` and `POSTGRES_DB` default to `crosspilot`.

Credentials come from your shell or `.env` — `POSTGRES_PASSWORD` is required, there is no default.

## Upgrades

```bash
docker compose pull
docker compose up -d
```

With a locally built image, upgrade by updating the checkout and rebuilding instead:

```bash
git pull
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

Migrations run automatically at container start (`alembic upgrade head`, the single migration entry point in the container — the image sets `AUTO_MIGRATE=false` so the app lifespan does not run them again), so upgrading is pull + restart. With the PostgreSQL compose files, pass both `-f` flags again.

## Backups

### SQLite

Stop writes briefly and copy the file:

```bash
docker compose stop crosspilot
tar czf crosspilot-backup-$(date +%F).tar.gz ./data
docker compose start crosspilot
```

Or hot-copy with SQLite's backup command if you cannot stop the container:

```bash
docker exec crosspilot python -c \
  "import sqlite3; sqlite3.connect('/data/crosspilot.db').backup(sqlite3.connect('/tmp/backup.db'))" \
  && docker cp crosspilot:/tmp/backup.db ./crosspilot-backup.db
```

### PostgreSQL

```bash
docker exec crosspilot-postgres \
  pg_dump -U crosspilot crosspilot > crosspilot-backup.sql
```

Restore with `psql crosspilot < crosspilot-backup.sql` into a fresh database. The `pgdata` named volume itself can also be included in host-level volume backups.
