---
title: Authentication & security
description: AUTH_MODE=local vs AUTH_MODE=none, SECRET_KEY, COOKIE_SECURE, invite codes, ADMIN_EMAIL and the management CLI.
---

## Two auth modes

| `AUTH_MODE` | Who can use it | What happens |
|---|---|---|
| `local` (default) | Default; required for anything reachable beyond your LAN | Email/password accounts. Login issues a short-lived JWT access token plus an opaque refresh token in an HttpOnly cookie. Passwords are hashed with Argon2id. |
| `none` | Single-user homelab on a LAN you trust | No login at all: every request is authenticated as the single default user. **Never expose an `AUTH_MODE=none` instance to the internet.** |

### The `AUTH_MODE=none` opt-in

Because `AUTH_MODE=none` turns the deployment into an unauthenticated admin API, it needs a second, explicit acknowledgement:

```bash
AUTH_MODE=none
ALLOW_INSECURE_SINGLE_USER=true
```

Without `ALLOW_INSECURE_SINGLE_USER=true`, the container **refuses to start in production**:

```text
Invalid configuration: AUTH_MODE=none requires ALLOW_INSECURE_SINGLE_USER=true
in production (or switch to AUTH_MODE=local).
```

`ENVIRONMENT=development` only logs a warning instead, so local runs keep working. When the mode is active (opt-in present), startup logs a prominent warning and `GET /api/config` returns `"authMode": "none"` with `"insecureSingleUser": true`. The exposure itself cannot be detected from inside the container, so the operator has to acknowledge it — pair it with the loopback-only `docker-compose.homelab.yml` (see [Docker](/self-hosting/docker/#single-user-homelab-mode-loopback-only)).

With `AUTH_MODE=local`, `SECRET_KEY` is required in production (`ENVIRONMENT=production`, the default) and must be at least 32 characters, or the container refuses to start. Generate one with:

```bash
openssl rand -hex 32
```

Development environments (`ENVIRONMENT=development`) apply a deterministic fallback key with a warning so local runs keep working — never rely on that in production.

## AI key encryption (`AI_ENCRYPTION_KEY`)

The provider API key saved from the Admin Dashboard is encrypted at rest in the database (Fernet, derived SHA-256 -> urlsafe base64). The encryption key is:

1. `AI_ENCRYPTION_KEY` when set — a dedicated secret, at least 32 characters in production (the container refuses to start otherwise). Generate one with `openssl rand -hex 32`.
2. Otherwise a key derived from `SECRET_KEY`, so existing deployments keep working. In production a warning is logged **once** reminding you that rotating `SECRET_KEY` would make stored AI keys undecryptable.

Rotating either secret makes already-encrypted AI keys undecryptable: the app logs an actionable error and treats the stored key as absent (you are never locked out, but the provider key must be restored). To rotate safely:

```bash
# 1. Generate and set the new key in .env (AI_ENCRYPTION_KEY=...)
# 2. Re-encrypt stored AI keys with the OLD key before startup switches over:
docker exec crosspilot python -m cli rotate-ai-key --from-key <old-AI_ENCRYPTION_KEY-or-SECRET_KEY> \
    [--to-key <new-AI_ENCRYPTION_KEY>]
#    --to-key defaults to the AI_ENCRYPTION_KEY / SECRET_KEY currently set in the environment.
```

`rotate-ai-key` runs inside a single DB transaction: a wrong `--from-key` fails with exit code 1 and rolls back (nothing is modified). When there is no stored AI key, it reports "nothing to re-encrypt" and exits 0. Nothing is ever rewritten automatically at startup — re-encryption is always an explicit operator action.

## Registration controls

| Variable | Default | Effect |
|---|---|---|
| `ALLOW_REGISTRATION` | `true` | Allow new sign-ups at all. |
| `REQUIRE_INVITE_CODE` | `false` | Registration requires a code. |
| `INVITE_CODE` | *(none)* | The code checked at registration (legacy `BETA_CODE` still accepted as fallback). |

## Admin access

- **`ADMIN_EMAIL`** — when set, only a registration whose email matches this address exactly is promoted to admin, unlocking `/api/admin` and the Admin Dashboard (AI settings, analytics, user management). The first registrant stays a regular user. Promotion happens **at registration only**; logging in with that email later does not grant admin.
- **No `ADMIN_EMAIL`** — the **first account created through the First-Run Setup Wizard** becomes admin automatically. A transactional bootstrap marker records that the slot has been used, so concurrent registrations yield at most one admin and upgraded instances are never re-bootstrapped.

## Tokens and cookies

| Variable | Default | Effect |
|---|---|---|
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Access token lifetime. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Refresh token lifetime. |
| `COOKIE_SECURE` | `true` in production, `false` in development | Mark the auth cookie `Secure`. Defaults to `true` when `ENVIRONMENT=production` (HTTPS deployments); set **`false` explicitly** only while serving over plain HTTP (local dev). An explicit value always wins over the default. |

`COOKIE_SECURE` defaults to `true` in production, so a deployment behind TLS is safe by default. Serving production over plain HTTP breaks login (the browser refuses to send a `Secure` cookie) — either terminate TLS (see [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/)) or set `COOKIE_SECURE=false` explicitly while on HTTP.

## Security headers

The backend attaches baseline security headers to every HTTP response, and the bundled `frontend/nginx.conf` sets the same headers for direct SPA serving:

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`
- `Content-Security-Policy-Report-Only` — a starter policy in report-only mode so the SPA/PWA service worker can be validated against real browser reports before enforcing.
- `Strict-Transport-Security: max-age=31536000; includeSubDomains` — emitted **only** when `ENVIRONMENT=production` and `COOKIE_SECURE=true` (i.e. HTTPS is expected). It is never sent in development or over plain HTTP, where advertising HSTS would lock browsers into HTTPS they cannot reach.

## CORS and forwarded headers

- CORS is restricted to explicit origins (`ALLOWED_ORIGINS`), the methods the SPA actually uses (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`) and the headers it sends (`Authorization`, `Content-Type`, `Accept`, `X-Requested-With`). A wildcard `*` in `ALLOWED_ORIGINS` is rejected at startup in production — credentialed requests must come from listed origins only.
- `X-Forwarded-For` is only honored from trusted peers (`FORWARDED_ALLOW_IPS`, default loopback). The IP-based registration rate limiter keys on the resulting `request.client` address, so a client cannot spoof the header to bypass it. See [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/#trusted-proxies-forwarded_allow_ips).

## User management CLI

`backend/cli.py` is the recovery escape hatch, run inside the container:

```bash
# Reset a password (prints a random temporary password when --password is omitted)
docker exec crosspilot python -m cli reset-password <email>
docker exec crosspilot python -m cli reset-password <email> --password "s3cret-pw"

# Promote an account to admin
docker exec crosspilot python -m cli promote-admin <email>
```

`reset-password` revokes every active refresh token for the account, so old sessions die with the compromised password.

## Shared workout links

Public share links (`/api/workouts/shared/{share_id}`) are readable without authentication. The share row records the creator internally (`shared_workouts.owner_id`) so the creator can delete the link (`DELETE /api/workouts/share/{share_id}`) and so deleting an account purges that account's shares. The owner identifier is never exposed by the public read path.

**Retention policy for legacy shares (created before ownership was recorded):** legacy rows have `owner_id = NULL`. They cannot be claimed or deleted by anyone and are removed automatically after **90 days** from creation (`RETENTION_LEGACY_SHARES_DAYS=90`, default on).

Automated cleanup (issue #29) prunes legacy orphan shares plus other unbounded/expired rows — expired or revoked refresh tokens (`RETENTION_REFRESH_TOKENS_DAYS=7`), expired rate-limit windows (`RETENTION_RATE_LIMIT_WINDOWS_DAYS=7`) and old generation analytics events (`RETENTION_REGENERATION_EVENTS_DAYS=90`) — in bounded batches. Owned shares are kept by default; set `RETENTION_SHARED_WORKOUTS_DAYS` to a positive number of days to give them a TTL too.

Run the cleanup on demand (cron-friendly) or let it run once at startup:

```bash
# On demand: report what would be deleted, then delete it
docker exec crosspilot python -m cli prune --dry-run
docker exec crosspilot python -m cli prune

# Or run one pass at application startup (ENABLE_STARTUP_RETENTION_CLEANUP=true in .env)
```

`0` disables any rule (rows are kept forever); see the full list in [Environment variables](/reference/environment/#data-retention-issue-29).

## Practical hardening

- Generate `SECRET_KEY` with `openssl rand -hex 32`; treat it like a password.
- Set a dedicated `AI_ENCRYPTION_KEY` so AI provider keys survive `SECRET_KEY` rotations (see [AI key encryption](#ai-key-encryption-ai_encryption_key)).
- Keep `AUTH_MODE=none` instances off the public internet, or front them with a proxy that enforces access control.
- Set `ALLOW_REGISTRATION=false` after your household's accounts exist.
- Put TLS in front of the container (see [Reverse proxy](/self-hosting/reverse-proxy/)). With `ENVIRONMENT=production` the cookie is already `Secure` by default; set `COOKIE_SECURE=false` only for deliberate plain-HTTP use.
- Rate limits (`ENABLE_RATE_LIMITS`) are off by default for self-hosting; turn them on if you expose registration publicly. When enabled, the weekly quota, the two-regeneration cap per workout session and the free-tier one-active-plan cap are all enforced atomically in the database, so parallel requests cannot exceed them.
