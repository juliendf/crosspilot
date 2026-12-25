---
title: Local development & testing
description: make dev, the Vite /api proxy, pytest with a 90% coverage floor, frontend build and lint, and how to contribute.
---

## Prerequisites

Python 3.11+, Node.js 24 LTS+, Docker.

## Hot-reload stack

```bash
git clone https://github.com/juliendf/crosspilot.git
cd crosspilot
make dev          # docker compose -f docker-compose.dev.yml up -d
make logs         # follow logs
make down         # stop
```

`make dev` runs the development compose file: the **backend on :8000** and the **Vite frontend on :5173**. The frontend dev server proxies `/api` requests to the backend, so the SPA behaves like production. Frontend runtime flags still come from `GET /api/config`, not build-time env vars.

## Backend tests

```bash
source venv/bin/activate          # create with: python3 -m venv venv
cd backend && pip install -r requirements.txt -r requirements-dev.txt

make test                         # full suite (1076 tests, ~24s, offline)
make test-v                       # verbose
make test-cov                     # coverage + HTML report
```

Single targets:

```bash
cd backend && python -m pytest tests/test_workouts.py                       # one file
cd backend && python -m pytest tests/test_workouts.py::TestGenerateWorkout  # one class
cd backend && python -m pytest -k "rate_limit"                              # keyword filter
```

Key design points of the test infrastructure (`backend/tests/conftest.py`):

- **No external services.** Tests run against a temporary file-backed SQLite database with `AUTO_MIGRATE=false`, and AI providers are mocked — no API keys needed, the suite runs offline.
- **Auth is mocked at the dependency boundary** (`get_current_user_id` / `get_current_admin` overrides).
- **"Patch where it's looked up"** — patch the symbol in the module that uses it, not in its source module.
- **SSE endpoints always return HTTP 200**; errors appear inside the stream body.

CI enforces a **90% coverage floor** (`--cov-fail-under=90`) on PRs to `main`. Every new backend module needs at least one success test, one edge case and one failure test. See `docs/testing.md` in the repository for the full guide.

## Versioning and releases

`frontend/package.json` `version` is the single source of truth (SemVer `0.x` until 1.0) and `docs/CHANGELOG.md` follows Keep a Changelog with dated sections. A backend test (`tests/test_release_versions.py`) fails when the newest changelog section, `APP_VERSION` and the package manifest disagree. Release-worthy changes bump `frontend/package.json` and add a dated changelog section in the same PR; pushing the matching `vX.Y.Z` tag then runs `.github/workflows/release.yml`, which re-checks the version, runs the tests and the frontend build, renders the notes from the changelog and creates a draft GitHub Release to review and publish.

## Frontend

```bash
cd frontend && npm install
npm run build               # tsc && vite build (must pass before merge)
npm run lint                # eslint --max-warnings 0
```

Avoid `any`; extend `src/types.ts` for shared interfaces. Styling is Tailwind with the `cp` palette (gold `#EAB308`, dark `#09090B`, card `#18181B`).

## Documentation site

The site in `site/` is Astro 7 + Starlight:

```bash
cd site
npm install
npm run dev           # local preview
npm run build         # static build
npm run check:links   # post-build link check (base path, dead pages, anchors)
```

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](https://github.com/juliendf/crosspilot/blob/main/CONTRIBUTING.md) for branch naming (`feat|fix|chore/<slug>`), commit conventions and the PR checklist. CI runs backend pytest with coverage plus frontend lint and build on every PR.

Found a vulnerability? Report it privately per [SECURITY.md](https://github.com/juliendf/crosspilot/blob/main/SECURITY.md) — not as a public issue.
