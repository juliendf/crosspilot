---
title: API reference
description: Every HTTP endpoint CrossPilot exposes — auth, workouts, chat, plans, admin, WODs, feedback and health.
---

Base URL: the container itself (default `http://localhost:8000`). All JSON routes are under `/api/`. Protected routes require the JWT access token issued by `/api/auth/login` as a `Bearer` token, except where noted. Interactive docs: `http://localhost:8000/docs`.

## Health & public config

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/readyz` | none | Readiness check: verifies the database. `200 {"status":"ready","checks":{"api":"healthy","database":"healthy"}}`, or `503 {"status":"not_ready","checks":{"api":"healthy","database":"unhealthy"}}` when the database is unreachable. Used by the container healthcheck. |
| GET | `/healthz` | none | Liveness check: `200 {"status":"healthy","commit_sha":"<commit or unknown>"}`. |
| GET | `/health` | none | Legacy alias of `/healthz`, same payload. |
| GET | `/api/config` | none | Public non-secret runtime flags: `authMode`, `allowRegistration`, `insecureSingleUser`, `aiProvider`, `needsSetup`, … `insecureSingleUser` is `true` when `AUTH_MODE=none` (unauthenticated single-user mode) is active. |

## Auth

| Method | Path | Description |
|---|---|---|
| POST | `/api/auth/register` | Create an account (invite code when `REQUIRE_INVITE_CODE=true`). |
| POST | `/api/auth/login` | Email/password login (Argon2id) → JWT access token + refresh cookie. |
| POST | `/api/auth/refresh` | Rotate the refresh cookie, issue a new access token. |
| POST | `/api/auth/logout` | Revoke the refresh token. |
| POST | `/api/auth/change-password` | Change the caller's password. |
| GET | `/api/auth/me` | Current user (id, email, role, tier). |

## Workouts

| Method | Path | Description |
|---|---|---|
| POST | `/api/workouts/generate` | Generate a workout (rate-limited). |
| POST | `/api/workouts/generate/stream` | Stream workout generation progress + final workout (SSE, rate-limited; always HTTP 200, errors inside the stream). |
| POST | `/api/workouts/regenerate` | Regenerate with previous-workout context. |
| POST | `/api/workouts/save` | Save a workout to the caller's library. |
| GET | `/api/workouts/history` | Saved workouts for the caller. |
| GET | `/api/workouts/{id}` | Read one saved workout (owner-only). |
| DELETE | `/api/workouts/{id}` | Delete a saved workout (owner-only). |
| POST | `/api/workouts/share` | Create a shareable link (records the owner for deletion, never exposed publicly). Returns `{shareId, shareUrl}`; `shareUrl` is absolute when `PUBLIC_BASE_URL` is configured, otherwise relative (`/shared/{id}`, resolve against the instance origin). |
| DELETE | `/api/workouts/share/{share_id}` | Delete a shared link owned by the caller (403 for non-owners and legacy orphan shares). |
| GET | `/api/workouts/shared/{share_id}` | Public share read (no auth; never exposes the owner). |

## Chat

| Method | Path | Description |
|---|---|---|
| POST | `/api/chat/message` | Streaming Coach H response (SSE, always HTTP 200). The coach can modify the workout in place via tool calling when the endpoint supports it. |

## Users

| Method | Path | Description |
|---|---|---|
| GET | `/api/users/profile` | Profile including server-computed `usage`. |
| PUT | `/api/users/profile` | Update the profile. |
| POST | `/api/users/validate-beta-code` | Validate a beta/invite code. |

## Training plans

| Method | Path | Description |
|---|---|---|
| POST | `/api/training-plan/generate` | Generate + store a plan skeleton (rate-limited; 1 active plan on free tier). |
| GET | `/api/training-plan/list` | Caller's plan summaries, newest first. |
| GET | `/api/training-plan/{plan_id}` | Full training plan (owner-only). |
| DELETE | `/api/training-plan/{plan_id}` | Delete a plan and its sessions (owner-only). |
| POST | `/api/training-plan/{plan_id}/sessions/{session_id}/generate` | Generate (or return cached) full workout for one session, with adaptive context from recent completed/skipped feedback (rate-limited; cached hits cost no quota). |
| PATCH | `/api/training-plan/{plan_id}/sessions/{session_id}` | Update session status, perceived difficulty and notes; sets `completedAt` and recomputes `completedSessionsCount`. |

## WODs (workout of the day)

| Method | Path | Description |
|---|---|---|
| POST | `/api/wods/` | Record a WOD. |
| GET | `/api/wods/today` | Today's WOD. |
| GET | `/api/wods/history` | WOD history. |
| DELETE | `/api/wods/{wod_id}` | Delete a WOD. |

## Feedback

| Method | Path | Description |
|---|---|---|
| POST | `/api/feedback/` | Submit feedback. |
| GET | `/api/feedback/admin` | List feedback (admin only). |
| DELETE | `/api/feedback/{feedback_id}` | Delete feedback (admin only). |

## Admin (admin role required)

| Method | Path | Description |
|---|---|---|
| GET | `/api/admin/users` | List users. |
| PUT | `/api/admin/users/{user_id}` | Update a user. |
| DELETE | `/api/admin/users/{user_id}` | Delete a user. |
| POST | `/api/admin/users/{user_id}/reset-password` | Reset a user's password. |
| GET | `/api/admin/analytics/regeneration` | Regeneration analytics. |
| GET | `/api/admin/ai-settings` | Read AI provider settings (gated by `ALLOW_UI_AI_CONFIG`). |
| PUT | `/api/admin/ai-settings` | Update AI provider settings. |
| POST | `/api/admin/ai-settings/test` | Test the configured AI connection. |
| POST | `/api/admin/ai-settings/models` | Query the configured provider for available model ids without persisting anything. |

## Error payloads

Failed AI calls (workout generation, regeneration, plan skeleton, plan session) never echo upstream provider text, SDK messages or prompt fragments. Error responses and SSE `error` events carry a fixed shape:

```json
{"error_code": "ai_unavailable", "message": "AI is temporarily unavailable. Please try again in a moment.", "reference": "9f2c4b7d1a0e"}
```

| `error_code` | HTTP status | Meaning |
|---|---|---|
| `ai_timeout` | 504 | The provider did not answer in time. |
| `ai_unavailable` | 503 | Transient provider failure (rate limit, 5xx, connection reset). |
| `ai_invalid_response` | 502 | The provider returned an unusable or unparseable payload. |
| `ai_error` | 502 | Non-retryable provider failure (auth, permission, unsupported request). |
| `internal_error` | 500 | Unexpected server failure. |

`message` is a fixed human-readable sentence per code and `reference` is a short correlation id that matches the server log entry for the incident; the full upstream detail is logged server-side under that id, never returned to the client.

The chat endpoint degrades differently: Coach H failures are delivered inside the stream as a fixed fallback sentence (never raw provider text), without an `error_code` payload. Each failure is logged server-side with a correlation id for support.

## Streaming notes

The two SSE endpoints (`/api/chat/message`, `/api/workouts/generate/stream`) always return HTTP 200; errors are delivered inside the stream body. Reverse proxies must disable buffering — see [Reverse proxy & HTTPS](/self-hosting/reverse-proxy/).
