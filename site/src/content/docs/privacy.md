---
title: Privacy & data
description: What CrossPilot stores, where it lives, what leaves your instance and when, which cookies it sets, and how to delete your data.
---

CrossPilot runs on your hardware. There is no telemetry, no analytics service and no account outside your instance. This page lists exactly what the app stores, what leaves the instance, which cookies it sets, and how to delete data.

## What is stored, and where

Everything lives in the database you configure — SQLite at `./data/crosspilot.db` by default, or your own PostgreSQL (`docker-compose.postgres.yml`):

| Data | Table / location | Notes |
|---|---|---|
| Account | `users` | email, display name, Argon2id password hash, role (`user`/`admin`), tier, token version |
| Profile | `users` profile fields | age, gender, goals, fitness level, experience, injuries, notes — used as AI context |
| Workouts | `workouts` | generated workout content, timer config, completion state, the inputs that produced them |
| Training plans | `training_plans`, `training_plan_sessions` | plan skeleton and per-session status, notes, perceived difficulty |
| Chat history | sent with each Coach H request | not persisted server-side; kept in the browser tab's `sessionStorage` |
| Shared workouts | `shared_workouts` | public share links; the owner is recorded server-side and never returned publicly |
| Auth state | `refresh_tokens` | hashed refresh tokens with expiry and revocation |
| AI settings | `app_settings` (`ai_config`) | provider, model, base URL; the API key is encrypted at rest (Fernet) |
| Rate limits | `rate_limits` | weekly generation counters per user, when `ENABLE_RATE_LIMITS=true` |
| Analytics | `regeneration_events` | generation/regeneration metadata used by the admin dashboard |

The database file itself is not encrypted by the app. Encrypting it is the job of your disk or volume. The AI provider API key saved from the admin dashboard is the exception: it is encrypted at rest with a key derived from `AI_ENCRYPTION_KEY` (or `SECRET_KEY` when unset).

Backups are yours to run: copy `./data/crosspilot.db` or back up your PostgreSQL database.

## What leaves the instance

CrossPilot sends data out of your instance in exactly one case: **AI requests to the provider you configure**.

- With `AI_PROVIDER=gemini` (the default), workout generation, Coach H chat and training-plan prompts are sent to the Google Gemini API using your key — the prompt includes your profile context (goals, fitness level, equipment, injuries) and, for chat and session generation, recent workout or plan context.
- With `AI_PROVIDER=openai_compatible`, the same prompts go to the OpenAI-compatible endpoint you set in `AI_BASE_URL` — OpenAI, OpenRouter, or a local Ollama / LM Studio server.
- Point `AI_BASE_URL` at a local Ollama or LM Studio model and no training data leaves your machine at all.

Nothing else is sent anywhere: no telemetry, no usage reporting, no update check. The browser frontend talks only to the backend that served it.

## Cookies

One cookie is set: the refresh token, `HttpOnly`, `SameSite=lax`, `Path=/api/auth`, marked `Secure` whenever `COOKIE_SECURE` is on (default in production). It holds an opaque random token, not your profile or password. It is rotated on every refresh and revoked on logout. With `AUTH_MODE=none` (single-user homelab) no cookie is needed.

The frontend keeps the short-lived access token in memory only. A profile cache and the current chat transcript are kept in the browser tab's `sessionStorage` and disappear when the tab closes.

## Retention defaults

Retention cleanup prunes expired and unbounded rows in bounded batches (`docker exec crosspilot python -m cli prune [--dry-run]`, or opt in with `ENABLE_STARTUP_RETENTION_CLEANUP=true`). Defaults, each set by an environment variable (`0` disables the rule):

| Rule | Default | Variable |
|---|---|---|
| Expired or revoked refresh tokens | 7 days | `RETENTION_REFRESH_TOKENS_DAYS` |
| Old rate-limit windows | 7 days | `RETENTION_RATE_LIMIT_WINDOWS_DAYS` |
| Generation/regeneration events | 90 days | `RETENTION_REGENERATION_EVENTS_DAYS` |
| Legacy orphan shares (no recorded owner) | 90 days | `RETENTION_LEGACY_SHARES_DAYS` |
| Owned shared workouts | kept forever | `RETENTION_SHARED_WORKOUTS_DAYS` |

## Deleting your data

- **A workout** — delete it from your history (`DELETE /api/workouts/{id}`); its share link stops resolving.
- **A training plan** — delete it from the plan page (`DELETE /api/training-plan/{id}`); its sessions go with it.
- **A share link** — delete it from the workout (`DELETE /api/workouts/share/{share_id}`).
- **An account** — deleting a user from the admin dashboard purges its workouts, training plans, feedback, rate-limit counters, analytics events and owned share links.
- **The whole instance** — stop the container and delete `./data/` (or drop the PostgreSQL database). Nothing is stored anywhere else.

See the [API reference](/reference/api/) for the exact endpoints and [Authentication & security](/self-hosting/auth-and-security/) for how passwords, tokens and encryption keys are handled.
