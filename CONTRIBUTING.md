# Contributing to CrossPilot

Thanks for your interest in contributing. This document covers local setup, workflow and expectations for pull requests.

## License

By contributing, you agree that your contributions will be licensed under the AGPL-3.0 license that covers the project (see [LICENSE](LICENSE)).

## Local Development Setup

Prerequisites: Python 3.11+, Node.js 24 LTS+, Docker (with the `docker compose` plugin), GNU `make`.

Environment files: the self-hosted stack (`docker-compose.yml`) loads the root **`.env`** (copy `.env.example`). The dev stack (`docker-compose.dev.yml`) sets `ENVIRONMENT=development` and a SQLite `DATABASE_URL` inline and loads optional overrides from **`backend/.env`** — put dev-only secrets such as `GEMINI_API_KEY` there, not in the root `.env`.

### Backend

```bash
python3 -m venv venv
source venv/bin/activate
cd backend && pip install -r requirements.txt -r requirements-dev.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

No external services are required: the backend defaults to a local SQLite database and can run without any AI key (a fallback workout generator is used when the AI is unavailable).

### Frontend

```bash
cd frontend && npm install
npm run dev    # http://localhost:5173
```

### Full stack (hot reload)

```bash
make dev       # backend :8000, frontend :5173
make logs
make down
```

## Branch Naming

Work in a worktree/branch per change, named in kebab-case:

- `feat/<issue#>-<slug>` — new features
- `fix/<issue#>-<slug>` — bug fixes
- `chore/<issue#>-<slug>` — maintenance, tooling, docs

Example: `fix/53-workflow-docs`.

## Conventional Commits

Use [Conventional Commits](https://www.conventionalcommits.org/) for commit messages:

```
<type>(<scope>): <short summary>

<optional body>
```

Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`. Mention env var, command or doc updates in the body when relevant.

## Testing & Quality Gates

CI enforces these gates on PRs to `main`; run them locally before opening a PR:

```bash
# Backend: full suite with coverage (90% floor)
source venv/bin/activate
cd backend && python -m pytest --cov=. --cov-fail-under=90

# Frontend: build + lint must pass
cd frontend && npm run build && npm run lint
```

Every new backend module needs at least one success test, one edge case and one failure test. Tests must run offline — no real API keys or network calls. See `docs/testing.md` for the fixture reference and patching strategy.

## Documentation Sync (Mandatory in Same PR)

Documentation ships with the code change, not after it. Every PR that changes behavior must update the affected docs in the same PR: env vars → `.env.example`, `backend/config.py`, `README.md`, `site/src/content/docs/reference/environment.md`; routes/shapes/health endpoints → `AGENTS.md` and `site/src/content/docs/reference/api.md`; auth/security/rate limits/proxy → `AGENTS.md` and the relevant `site/src/content/docs/` pages; CLI/Docker/compose/migrations → `AGENTS.md`, `site/src/content/docs/self-hosting/docker.md`, `README.md`; presets/features/AI providers → `README.md` and the site pages; test fixtures/counts → `docs/testing.md`, `AGENTS.md`, `site/src/content/docs/architecture/development.md`. The full table lives in [AGENTS.md](AGENTS.md#documentation-sync-mandatory-in-same-pr). If any `site/` file was touched, run `cd site && ASTRO_TELEMETRY_DISABLED=1 npm run build && npm run check:links` before opening the PR.

## PR Checklist

Before opening (or requesting review on) a pull request:

- [ ] PR description explains the what and the why; linked issue is referenced (`Closes #N` when applicable)
- [ ] Branch is up to date with the target branch; no unrelated changes included
- [ ] `python -m pytest --cov=. --cov-fail-under=90` passes locally
- [ ] `npm run build` and `npm run lint` pass locally (when frontend was touched)
- [ ] `cd site && ASTRO_TELEMETRY_DISABLED=1 npm run build && npm run check:links` passes (when any `site/` file was touched)
- [ ] Documentation is updated in this PR per the Documentation Sync rule above
- [ ] New env vars are documented in `.env.example`, `backend/config.py`, `README.md` and `site/src/content/docs/reference/environment.md`
- [ ] New API routes are reflected in `AGENTS.md` and `site/src/content/docs/reference/api.md`
- [ ] No secrets committed (`.env`, API keys, database files)
- [ ] License headers/AGPL compliance considered if you vendored third-party code

## Reporting Bugs & Security Issues

- Bugs and feature requests: open a GitHub issue using the provided templates.
- Security vulnerabilities: **do not open a public issue** — see [SECURITY.md](SECURITY.md).
