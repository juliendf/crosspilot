---
title: Status & known limits
description: The limits moved off the landing page — encryption at rest, AUTH_MODE=none, AI failure behaviour and deliberate non-goals — with the doc that covers each one.
---

The landing page keeps the three limits a self-hoster must know before running CrossPilot (pre-1.0 status, no password-reset email, backups are yours). This page lists the rest, each with the guide that covers it in detail.

## Encryption at rest

- The AI provider API key saved from the admin dashboard is encrypted at rest (Fernet, key from `AI_ENCRYPTION_KEY` or derived from `SECRET_KEY`). The rest of the database is not encrypted by the app — that is the job of your disk or volume. See [AI key encryption](/self-hosting/auth-and-security/#ai-key-encryption-ai_encryption_key) and [Privacy & data](/privacy/).

## Single-user mode (`AUTH_MODE=none`)

- `AUTH_MODE=none` skips login entirely and is meant for a single user on a LAN. It binds nowhere by default, `docker-compose.homelab.yml` publishes the port on loopback only, and startup is refused in production without `ALLOW_INSECURE_SINGLE_USER=true`. Never expose it to the internet. See [Authentication & security](/self-hosting/auth-and-security/) and [Quickstart: optional run without login](/start/quickstart/#optional-run-without-login-single-user-homelab).

## AI failure behaviour

- When the AI provider fails, the API returns a generic client error with a stable `error_code` (`ai_timeout`, `ai_unavailable`, `ai_invalid_response`, `ai_error`, `internal_error`). Raw provider text, upstream bodies and prompt fragments are never shown. See [API reference: error payloads](/reference/api/#error-payloads).

## Deliberately out of scope

- Multi-tenant SaaS billing, native mobile apps and social features are not planned; the landing page's [Who it is not for](/#who-it-is-not-for) states the same limits from the user's side.
