---
title: Troubleshooting & FAQ
description: Common problems and fixes — SSE buffering, data permissions, Ollama networking, cookies over HTTP, SECRET_KEY.
---

## The chat / generation stream appears frozen

**Cause:** your reverse proxy buffers Server-Sent Events. The stream arrives in one burst when generation completes.

**Fix:** disable buffering:

- Caddy: `flush_interval -1` on the reverse_proxy block.
- Nginx: `proxy_buffering off;` (plus `proxy_cache off;` and a generous `proxy_read_timeout`).

See [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/) for complete configs. Direct access on `localhost:8000` never has this problem.

## The container cannot write to `./data`

**Symptom:** container starts but migrations crash on boot or database writes fail with permission errors.

**Cause:** the container runs as non-root **UID/GID 1000**, and the host `./data` directory belongs to another user.

**Fix (Linux):**

```bash
sudo chown -R 1000:1000 ./data
docker compose restart
```

## Ollama connection refused

**Symptom:** the app logs connection errors to `http://host.docker.internal:11434/v1`, or the Test Connection fails.

**Causes and fixes:**

- On **macOS and Windows** (Docker Desktop), `host.docker.internal` works out of the box.
- On **Linux**, add to `docker-compose.yml` under the `crosspilot` service:

  ```yaml
      extra_hosts:
        - "host.docker.internal:host-gateway"
  ```

- Ollama must listen on all interfaces, not just localhost: start it with `OLLAMA_HOST=0.0.0.0`.
- If Ollama runs in its own container, put both services on the same compose network and use the **service name** as `AI_BASE_URL` host instead (e.g. `http://ollama:11434/v1`).

## Login works, then immediately logs out / 401s everywhere

**Cause 1:** cookies marked `Secure` while serving over plain HTTP. Since issue #28, `COOKIE_SECURE` defaults to `true` when `ENVIRONMENT=production`, so a plain-HTTP production deployment hits this without setting anything. Fix: either serve HTTPS (keep the default) or set `COOKIE_SECURE=false` explicitly while on HTTP. See [Authentication & security](/self-hosting/auth-and-security/).

**Cause 2 (homelab):** `AUTH_MODE=none` expects no tokens at all; if you previously logged in with `AUTH_MODE=local`, clear the old cookies/local state in the browser.

## The container refuses to start: SECRET_KEY

**Symptom:** the app exits with `Invalid configuration: SECRET_KEY is required (>= 32 chars) in production when AUTH_MODE=local.`

**Fix:** generate a real key and restart:

```bash
echo "SECRET_KEY=$(openssl rand -hex 32)" >> .env
docker compose up -d
```

Only `ENVIRONMENT=development` may run without it (a fallback key is applied with a warning). Never run a public instance in `development` mode for this reason.

## The container refuses to start: AUTH_MODE=none

**Symptom:** the app exits with `Invalid configuration: AUTH_MODE=none requires ALLOW_INSECURE_SINGLE_USER=true in production (or switch to AUTH_MODE=local).`

**Cause:** `AUTH_MODE=none` authenticates every request as a single admin user without credentials, so production startup requires an explicit acknowledgement.

**Fix:** either go back to real accounts (`AUTH_MODE=local` + `SECRET_KEY`), or, for a loopback-only homelab, opt in and bind the port to `127.0.0.1`:

```bash
# .env
AUTH_MODE=none
ALLOW_INSECURE_SINGLE_USER=true

docker compose -f docker-compose.homelab.yml up -d
```

See [Authentication & security](/self-hosting/auth-and-security/) and [Docker](/self-hosting/docker/#single-user-homelab-mode-loopback-only).

## Generated workouts ignore my instructions / are low quality

- Check the model: tiny local models struggle with structured output. Try a mid-size instruct model.
- Add persistent preferences to `./data/custom_knowledge.md` — it is appended to the AI system context (see [AI providers](/self-hosting/ai-providers/)).
- If the endpoint does not support structured output, set `AI_SUPPORTS_JSON_MODE=false` — generation then falls back to plain-text parsing.
- Verify the provider from the Admin Dashboard's **Test Connection** button (needs `ALLOW_UI_AI_CONFIG=true`).

## AI settings in the dashboard differ from my `.env`

Admin-managed AI settings are stored in the database and **override** environment variables. Edit or clear them in the Admin Dashboard, or set `ALLOW_UI_AI_CONFIG=false` to force environment-only configuration.

## Port 8000 is already in use

Set a different host port in `.env` and restart:

```bash
CROSSPILOT_PORT=8001
```

The container still listens on 8000 internally; only the published port changes.

## FAQ

**Where is my data?** In `./data` on the host: the SQLite database and `custom_knowledge.md`. With PostgreSQL, in the `pgdata` volume on the database container.

**Does anything phone home?** No telemetry. Outbound requests are limited to the AI provider you configure, plus the GitHub API at build time of the docs site (version badge).

**Which AI providers work?** Gemini and any OpenAI-compatible endpoint: OpenAI, OpenRouter, Ollama, LM Studio, vLLM.

**Can I run it without login?** Yes — `AUTH_MODE=none` is the single-user homelab mode. It requires `ALLOW_INSECURE_SINGLE_USER=true` (the container refuses to start in production without it) and the loopback-only `docker-compose.homelab.yml`. Do not expose it to the internet.

**How do I reset a forgotten admin password?** `docker exec crosspilot python -m cli reset-password <email>` — see [Authentication & security](/self-hosting/auth-and-security/).

**Is the Docker image multi-architecture?** The published image at `ghcr.io/juliendf/crosspilot` is built by CI; check the package page for available platforms. To be sure, build locally: `docker build -t crosspilot:local .`.
