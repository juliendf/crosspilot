# Security Policy

## Supported Versions

Self-hosting tracks the published container image; there is no long-term support of older releases.

| Version | Supported |
|---------|-----------|
| latest image on `ghcr.io/juliendf/crosspilot` | Yes |
| older images / tags | No — upgrade to `latest` |

## Reporting a Vulnerability

Please report vulnerabilities **privately** via [GitHub Security Advisories](https://github.com/juliendf/crosspilot/security/advisories/new) ("Report a vulnerability"). Do not open a public issue.

- Include a description, reproduction steps or proof of concept, and the affected component (backend route, Docker setup, frontend).
- You will receive an acknowledgment within 7 days and progress updates as the fix is developed.
- Credit will be given in the fix release if you wish.

## Self-Hosting Security Checklist

CrossPilot is designed to be safe on a home network, but a self-hosted instance exposed to the internet needs care. Before going live:

1. **Set a strong `SECRET_KEY`** (required in production when `AUTH_MODE=local`). Generate with:
   ```bash
   openssl rand -hex 32
   ```
   It signs session tokens; a weak or default key allows token forgery.

2. **Serve over TLS/HTTPS** behind a reverse proxy (Caddy or Nginx — snippets in the README). With `ENVIRONMENT=production` the default, authentication cookies are marked `Secure` automatically (`COOKIE_SECURE` defaults to `true`); set `COOKIE_SECURE=false` only for deliberate plain-HTTP use. Baseline security headers (nosniff, framing, referrer policy, permissions policy, report-only CSP) are attached by the app, and HSTS is emitted once HTTPS is active.

3. **`AUTH_MODE=none` is LAN-only.** It disables login entirely and authenticates every request as the single default user. It also requires the explicit `ALLOW_INSECURE_SINGLE_USER=true` opt-in (startup fails in production without it). Never combine it with public/internet exposure or port forwarding, and bind the port to loopback (`docker-compose.homelab.yml`). Use `AUTH_MODE=local` with real accounts for anything reachable beyond your network.

4. **Runs as non-root.** The container image runs as UID `1000`; mount `./data` with ownership writable by that UID:
   ```bash
   sudo chown -R 1000:1000 ./data
   ```

5. **Gate registration** if the instance is reachable by others: set `ALLOW_REGISTRATION=false` or `REQUIRE_INVITE_CODE=true` with an `INVITE_CODE`, and set `ADMIN_EMAIL` so only you get admin rights.

6. **Protect the database** — SQLite lives in `./data/crosspilot.db`; PostgreSQL credentials are set in `docker-compose.postgres.yml`. Back it up and do not expose the database port.

7. **Keep the image updated** (`docker compose pull && docker compose up -d`) to receive security fixes.
