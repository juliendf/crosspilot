# Changelog

All notable changes to CrossPilot are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
The `version` field in `frontend/package.json` is the single source of truth; this
file's newest version section must match it (enforced by the test suite), and the
tag-driven release workflow refuses a tag that does not match.

## [Unreleased]

## [0.2.0] - 2026-12-25

### Added

- Tag-driven release pipeline (`.github/workflows/release.yml`): pushing a `vX.Y.Z`
  tag checks the tag against `frontend/package.json`, runs the backend test suite
  and the frontend lint/build, renders the release notes from this file
  (`scripts/release-notes.mjs`) and creates a draft GitHub Release.
- Real-app screenshots in `site/public/shots/` captured from a fresh sample instance
  (setup wizard, workout generation, workout with smart timer, Coach H chat edit,
  training plan, admin dashboard), used by the landing page and the README.
- `/privacy/` documentation page: what is stored and where, what leaves the instance
  and when, cookies, retention defaults, how to delete data.
- `/reference/limits/` documentation page: the limits moved off the landing page
  (encryption at rest, `AUTH_MODE=none` loopback rule, AI failure behaviour, deliberate
  non-goals) with cross-links to the guides that cover each one.
- Landing page restructured to the portfolio standard: hero headline and lede,
  Get started / Read the guide / Source on GitHub CTAs (the release stays linked from
  the nav version badge and the footer Download latest) and status line, proof strip,
  demo screenshots that open full size on click, What it does cards (incl. the
  First-Run Setup Wizard), Three steps, who it is for / who it is not for, a short
  Status and limits block linking the full page, privacy section, footer CTA
  (Download latest, Changelog, Report an issue, GitHub).
- Docs sidebar links to the releases and the changelog.
- `APP_VERSION` in the backend (reported by `GET /api/config` and the OpenAPI schema)
  is now read from `frontend/package.json`, and the container image ships that file
  so the reported version matches the built app.

### Changed

- `docker-publish.yml` now runs the backend test suite and the frontend lint/build
  before publishing an image, so `latest` is no longer pushed on a push to `main`
  without tests. Tag builds also verify the tag matches the project version.
- Landing page claims corrected: "Your training data never leaves your hardware"
  (untrue with a hosted AI provider) and "The hosted SaaS is optional, not the product"
  (no hosted SaaS exists) are gone; the superlative heading and glyph icons were
  removed; the footer note is neutral.
- README restructured above the fold (title, one-liner, status line, links, one
  screenshot, what it is / is not, install, privacy, AI providers); the four stale
  `crosspilot.dev` links point at `crosspilot.julien.cloud`.
- AI provider precedence: explicitly set AI environment variables now win over the
  admin-dashboard settings per field; stored settings only apply to fields the
  environment does not set. `GEMINI_MODEL` is documented in `.env.example`.
- Local image build option: `docker-compose.build.yml` tags `crosspilot:local` and
  `CROSSPILOT_IMAGE` selects the image used by the compose files.
- Docs site custom domain `crosspilot.julien.cloud` (`CNAME`, `SITE_URL`/`SITE_BASE`).
- Node 24 LTS for the frontend build and CI images (was Node 20).
- CI hardening: secure cookies by default in production with baseline security headers,
  CORS methods/headers restricted, forwarded-IP trust limited.

### Fixed

- AI provider errors no longer leak raw provider text to API clients; failures map to
  a stable error code with a server-side correlation id.
- Gemini chat streaming now enforces timeouts; provider configuration is resolved off
  the event loop.
- OpenAI-compatible models that reject `max_tokens` fall back to `max_completion_tokens`.
- Gemini thinking tokens no longer break `health_ping`, and the model is not prefilled
  on a fresh install.
- Two-regeneration and free-tier single-active-plan limits are enforced atomically
  inside the write transaction.
- Retention cleanup for unbounded and expired rows (`python -m cli prune`).
- Admin dashboard edits to name and fitness level are persisted.
- Shared workouts record their owner, are purged on account deletion, and share URLs
  are built from the running instance when `PUBLIC_BASE_URL` is set.
- Deleted users' tokens are rejected (`token_version` invalidation); registration is
  rate-limited and the bootstrap admin is hardened; `AUTH_MODE=none` guardrails are
  explicit; client-supplied workout, share and feedback payloads are bounded.
- Single migration entry point in the container (`alembic upgrade head`), timezone-aware
  `utcnow`, removed leftover Firebase artifacts.

### Security

- AI provider API key encryption key can be separated from `SECRET_KEY`
  (`AI_ENCRYPTION_KEY`); rotating it is documented with the `rotate-ai-key` CLI.

## [0.1.0] - 2026-12-14

Catch-up notes: this release was published from the initial open-source commit with a
manually created GitHub Release, before `docs/CHANGELOG.md` and the tag-driven
`release.yml` flow existed.

### Added

- First public open-source release, licensed under AGPL-3.0.
- Single-container, multi-arch (`linux/amd64`, `linux/arm64`) Docker image running the
  FastAPI backend and serving the built React 18 PWA frontend.
- SQLite storage with Alembic migrations (`./data/crosspilot.db`), optional PostgreSQL
  via `docker-compose.postgres.yml`.
- Local email/password authentication (Argon2id, HS256 JWT, rotating HttpOnly refresh
  cookie), First-Run Setup Wizard, and `AUTH_MODE=none` single-user homelab mode.
- Multi-provider AI layer: Google Gemini by default, or any OpenAI-compatible endpoint
  (OpenAI, OpenRouter, Ollama, LM Studio), configurable from the environment or the
  admin dashboard with model discovery and connection testing.
- AI workout generation (SSE streaming), Coach H chat with live workout updates, smart
  timer (`FOR_TIME`, `AMRAP`, `EMOM`, `TABATA`), adaptive multi-week training plans,
  workout history and shareable links.
- Documentation site (Astro + Starlight) with quickstart, self-hosting, reference and
  architecture guides.
