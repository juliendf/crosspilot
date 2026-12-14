---
title: Authentication & security
description: AUTH_MODE=local vs AUTH_MODE=none, SECRET_KEY, COOKIE_SECURE, invite codes, ADMIN_EMAIL and the management CLI.
---

## Two auth modes

| `AUTH_MODE` | Who can use it | What happens |
|---|---|---|
| `local` (default) | Default; required for anything reachable beyond your LAN | Email/password accounts. Login issues a short-lived JWT access token plus an opaque refresh token in an HttpOnly cookie. Passwords are hashed with Argon2id. |
| `none` | Single-user homelab on a LAN you trust | No login at all: every request is authenticated as the single default user. **Never expose an `AUTH_MODE=none` instance to the internet.** |

With `AUTH_MODE=local`, `SECRET_KEY` is required in production (`ENVIRONMENT=production`, the default) and must be at least 32 characters, or the container refuses to start. Generate one with:

```bash
openssl rand -hex 32
```

Development environments (`ENVIRONMENT=development`) apply a deterministic fallback key with a warning so local runs keep working — never rely on that in production.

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
| `COOKIE_SECURE` | `false` | Mark the auth cookie `Secure`. Set **`true` once HTTPS is active** behind a reverse proxy. |

`COOKIE_SECURE=true` over plain HTTP breaks login (the browser refuses to send the cookie) — flip it only after TLS terminates correctly. See [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/).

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

## Practical hardening

- Generate `SECRET_KEY` with `openssl rand -hex 32`; treat it like a password.
- Keep `AUTH_MODE=none` instances off the public internet, or front them with a proxy that enforces access control.
- Set `ALLOW_REGISTRATION=false` after your household's accounts exist.
- Put TLS in front of the container (see [Reverse proxy](/self-hosting/reverse-proxy/)) and then set `COOKIE_SECURE=true`.
- Rate limits (`ENABLE_RATE_LIMITS`) are off by default for self-hosting; turn them on if you expose registration publicly.
