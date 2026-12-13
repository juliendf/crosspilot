# PLAN

Goals, environment model and decisions only. Status lives in [GitHub milestones](https://github.com/juliendf/hyrox-coach.ai/milestones) and issues; see [Working on issues](AGENTS.md#working-on-issues) for the session workflow. Historical scorecards, iteration boards and progress logs are in [`planning/plan-history.md`](planning/plan-history.md).

## 1. Goal

Ship a controlled beta of CrossPilot with a stable core user flow, reduced launch risk, and a repeatable deployment process.

Success for this phase means:
- users can sign up, pass beta approval, generate a workout, start the timer, use coach chat, save the workout, and find it again in history
- critical security and access-control issues are fixed
- Firestore rules and indexes are tracked in Git
- deployments are reproducible and safer than the current script-only/manual process
- product scope, UI copy, and docs reflect reality

## 2. Environment model

**`crosspilot.app` is served by DEV (`crosspilot-dev`). `crosspilot-prod` does not exist yet.**

| Environment | GCP project | Frontend | Backend | Secrets |
|---|---|---|---|---|
| DEV (live) | `crosspilot-dev` | `crosspilot.app` (custom DNS via Hostinger) / `crosspilot-dev.web.app` (Firebase default) | Cloud Run, `europe-west6`, auto-assigned URL | Non-prod secrets |
| PROD (planned) | `crosspilot-prod` — not created | None | None | None |

- No custom API domain: the Cloud Run URL is the canonical API endpoint.
- DEV is deployed and usable end-to-end. PROD is only a target for [M3 Prod split](https://github.com/juliendf/hyrox-coach.ai/milestone/5).
- GCP projects are created manually; Terraform configures resources inside them. One Terraform state bucket per environment, hosted in that environment's project.
- Infrastructure is declared under `terraform/`. DEV changes go through `scripts/deploy.sh --env dev`; the PROD path in that script is intentionally blocked until safeguards exist.
- Project/billing creation, DNS changes, live-env deploys and destructive cleanup are `needs-human` steps and are tracked as issues, not performed by AI sessions.

## 3. Decisions

- 2026-03-13: prioritise a controlled beta over feature expansion; no full infrastructure-as-code rebuild before hardening the existing release workflow. Dev/prod is enough for beta, no staging environment. Defer non-essential features until the core launch path is stable.
- 2026-03-14: canonical domains as in the table above; separate Firebase projects, Cloud Run services and Terraform state buckets per environment; DEV app updates via the manual-but-automated `scripts/deploy.sh` wrapper rather than immediate CI/CD.
- 2026-03-18: the DEV deploy wrapper includes smoke checks, rollback and revision pruning; the PROD execution path remains blocked.
- 2026-12-04: status moves to GitHub issues and milestones; the old scorecard, iteration board, launch-blocker status and progress log are preserved in `planning/plan-history.md`.

## 4. Milestones

- [M0 Bearings](https://github.com/juliendf/hyrox-coach.ai/milestone/3) — recover local dev, green CI, know what is deployed.
- [M1 Updates](https://github.com/juliendf/hyrox-coach.ai/milestone/2) — security and keep-alive updates: deps, Gemini SDK, CI green.
- [M2 Security](https://github.com/juliendf/hyrox-coach.ai/milestone/4) — targeted security review of the real attack surface.
- [M3 Prod split](https://github.com/juliendf/hyrox-coach.ai/milestone/5) — create PROD, move live users off DEV, retire the old project.

## 5. Working rules

- Keep this file short and operational; do not reintroduce status tables here.
- Pick work from `agent-ready` issues and follow [Working on issues](AGENTS.md#working-on-issues).
- Move non-launch-critical ideas to `planning/future_work.md` using `planning/templates/future_work_template.md`.
