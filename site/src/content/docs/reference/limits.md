---
title: Status & known limits
description: CrossPilot's pre-1.0 status, known limits, what it deliberately does not do, and how to work around each limit.
---

CrossPilot is pre-1.0 and self-hosted. This page lists what to expect and what it deliberately does not do, so nothing on the landing page or in the guide overstates it.

## Status

- **Pre-1.0 (0.x).** Schema migrations run through Alembic, but the database schema can change between releases. Back up before upgrading (see [Privacy & data](/privacy/#deleting-your-data)).
- **Only the latest container image is supported.** There is no long-term support for older tags, and no API-stability guarantee before 1.0.
- **Workout quality depends on the model you configure.** AI failures return a generic client error with a stable error code; raw provider errors are never shown to clients.

## Account and login

- **There is no password-reset email.** A forgotten password is reset with `docker exec crosspilot python -m cli reset-password <email>` or from the admin dashboard, which returns a temporary password.
- **`AUTH_MODE=none` skips login entirely.** It is meant for a single user on a LAN: the container binds nowhere by default, `docker-compose.homelab.yml` publishes the port on loopback only, and startup is refused in production without `ALLOW_INSECURE_SINGLE_USER=true`. Never expose it to the internet.
- **Local accounts per instance.** There is no multi-tenant isolation, no billing and no email verification.

## Data and encryption

- **The database is not encrypted by the app.** It is a plain SQLite file in `./data/crosspilot.db` or your own PostgreSQL database — encrypting the disk or volume is your job.
- **The AI provider API key saved from the admin dashboard is encrypted at rest** (Fernet, key from `AI_ENCRYPTION_KEY` or derived from `SECRET_KEY`). Rotating either secret makes stored keys undecryptable; re-encrypt with `docker exec crosspilot python -m cli rotate-ai-key` (see [Authentication & security](/self-hosting/auth-and-security/)).
- **Backups are yours to run.** Copy `./data/crosspilot.db` (or back up PostgreSQL) — nothing is stored anywhere else.
- **No telemetry.** AI requests go only to the provider you configure; see [Privacy & data](/privacy/).

## Deliberately out of scope

- Multi-tenant SaaS billing and tenant administration.
- Native iOS or Android apps — the frontend is an installable web PWA.
- Calendar sync, Strava/Garmin integration and social features.
