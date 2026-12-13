# Plan history

Historical snapshot of `PLAN.md` as of `f4141f0` (2026-12-04), kept for context only. Status is now tracked in GitHub issues and milestones; the current plan is [`PLAN.md`](../PLAN.md).

---

# PLAN

## 1. Goal

Ship a controlled beta of CrossPilot with a stable core user flow, reduced launch risk, and a repeatable deployment process.

Success for this phase means:
- users can sign up, pass beta approval, generate a workout, start the timer, use coach chat, save the workout, and find it again in history
- critical security and access-control issues are fixed
- Firestore rules and indexes are tracked in Git
- deployments are reproducible and safer than the current script-only/manual process
- product scope, UI copy, and docs reflect reality

## 2. Current Assessment

CrossPilot has a strong backend and a meaningful AI product core, but it is not fully launch-ready yet.

Current position:
- backend is the strongest part of the project
- AI workout generation and coaching are already valuable
- frontend is functional but fragile in the most important flows
- deployment and infra management are still too manual
- security, Firebase/GCP hygiene, and documentation alignment still need work

Overall launch readiness: **2.0 / 5**

Current DEV deployment readiness: **close / staged rollout ready**
- Terraform-based DEV bootstrap is in place
- Firestore rules and indexes are tracked in Git
- core auth/access-control blockers identified in the first review are fixed
- DEV is now deployed and usable end-to-end after manual Firebase/Auth/frontend setup
- PROD is intentionally not ready yet

## 3. Scorecard

| Topic | Score /5 | Status | Summary |
|---|---:|---|---|
| Product scope clarity | 2.0 | Weak | Docs, UI, and shipped reality drift too much |
| End-to-end feature completeness | 3.0 | Fair | Core flow exists, some promised features are missing |
| UX readiness | 2.5 | Fair | Main journeys work but feel inconsistent |
| Frontend quality | 2.5 | Fair | Large components and weak quality gates |
| Backend quality | 4.0 | Strong | Best part of the codebase |
| AI / LLM readiness | 3.5 | Good | Typed errors, retry logic, semantic validation, structured error UX with feedback loop |
| Security posture | 2.0 | Weak | Real blockers remain before launch |
| GCP / Firebase readiness | 2.0 | Weak | Deployable but not hardened |
| Deployment / release maturity | 2.5 | Fair | Automated deploy wrapper with rollback, traffic shifting, revision pruning, and smoke checks |
| Operability / monitoring | 2.0 | Weak | Structured error codes with timestamps enable log correlation; still no dashboards |
| Maintainability | 2.5 | Fair | Usable now, fragile as complexity grows |
| Documentation alignment | 2.0 | Weak | Naming, limits, endpoints, and deploy truth drift |

## 4. Launch Blockers

These items should be treated as must-fix before calling the project beta launch-ready.

1. Fix access-control / authorization gaps
   - remove self-service privilege escalation paths
   - audit object-level authorization on workout reads/writes

2. Track Firestore security rules and indexes in Git
   - add `firestore.rules`
   - add `firestore.indexes.json`
   - wire them into deployment/config

3. Fix the known broken save-workout path
   - resolve the tenant-related failure path covered by tests

4. Reduce deployment risk
   - create a minimal gated deployment workflow
   - add a convenient human-triggered DEV deploy wrapper for backend/frontend updates
   - add smoke checks and rollback steps

5. Align product truth
   - docs, UI copy, pricing/limits, naming, and route expectations must match the actual product

6. Define environment and domain strategy
   - decide what exists for dev / prod
   - define the canonical frontend and backend domains per environment
   - document which Firebase project, Cloud Run service, and secrets belong to each environment

## 5. Environment Strategy

This project needs an explicit environment model so deployment, DNS, config, and release decisions stop drifting.

### Decisions Made (2026-03-14)

| Decision | Choice |
|----------|--------|
| Canonical app domain | `crosspilot.app` (custom, DNS via Hostinger) / `crosspilot-dev.web.app` (Firebase default) |
| Canonical API domain | Cloud Run URL (no custom API domain currently) |
| GCP Project IDs | `crosspilot-dev` (DEV), `crosspilot-prod` (PROD, not deployed yet) |
| Firebase Projects | Separate projects per environment |
| Cloud Run Services | Separate services per environment |
| Terraform state layout | One bucket per environment, hosted in that environment project |
| Infrastructure | Projects created manually first; Terraform configures resources inside them |

### Environment Mapping

| Environment | GCP Project | Frontend | Backend | Secrets |
|---|---|---|---|---|
| **DEV** | `crosspilot-dev` | `crosspilot.app` / `crosspilot-dev.web.app` | Cloud Run (auto-assigned URL) | Non-prod secrets |
| **PROD** | `crosspilot-prod` | *(not deployed yet)* | *(not deployed yet)* | Production secrets |

### Infrastructure as Code

All infrastructure will be managed via Terraform:
- `terraform/` directory at project root
- Separate workspaces for DEV and PROD
- Resources: GCP project, Firebase, Cloud Run, Firestore, Secret Manager, IAM, DNS

### Migration Plan

1. Create new GCP projects (`crosspilot-dev`, `crosspilot-prod`) manually
2. Deploy fresh infrastructure to both environments
3. Migrate data from old project to `crosspilot-dev`
4. Update DNS to point to new infrastructure
5. Decommission old project after verification

## 6. Prioritized Action Plan

### Now

1. Fix auth/access-control issues
2. Add Firestore rules and indexes to Git and deploy flow
3. Fix broken save-workout path
4. Create a minimal gated deployment pipeline
   - short term: add a manual-but-automated DEV deploy wrapper
   - later: reuse the same steps in CI/CD
5. Add post-deploy smoke checks and a rollback procedure
6. Remove temporary debug production behavior and clean env/CORS truth
7. Reconcile MVP scope, limits, naming, and documentation
8. Decide and document dev / prod environment model and domains

### Next

9. Add frontend CI quality gate
   - lint
   - build
   - a few critical smoke/E2E tests

10. Improve AI reliability
   - retry/fallback behavior
   - clearer failure handling
   - semantic validation of generated workouts

11. Simplify the core workout UX flow
    - reduce confusion between preview, enhance, start, chat, save

12. Standardize deployment and environment truth
    - region
    - domain
    - project IDs
    - runtime assumptions

13. Add minimum monitoring and release checklist

### Later

14. Refactor the largest frontend screens for maintainability
15. Improve backend service boundaries without broad rewrites
16. Revisit non-critical features only if still strategically relevant
    - sharing
    - favorites
    - richer progress tracking
    - premium/elite expansion

## 7. Iteration Board

| ID | Task | Priority | Status | Notes / Dependencies |
|---|---|---|---|---|
| P0-1 | Close auth/access-control gaps | P0 | Done | Backend self-service privilege escalation path closed; Firestore rules hardened |
| P0-2 | Add `firestore.rules` and `firestore.indexes.json` | P0 | Done | Files added, wired via `firebase.json`, not yet deployed to new DEV |
| P0-3 | Fix save-workout tenant failure path | P0 | Done | Broken tenant mutation removed; tests updated |
| P0-4 | Create minimal GitHub Actions deploy workflow | P0 | Deferred | Manual Terraform/app deployment chosen for now |
| P0-4a | Create a manual-but-automated app deploy wrapper | P0 | Done | `scripts/deploy.sh` now supports `--env dev|prod`, partial steps, dry-run, plan-only, CI-friendly flags; prod execution remains intentionally blocked |
| P0-5 | Add smoke checks + rollback runbook | P0 | Done | Smoke checks in `deploy.sh`; `--rollback` flag shifts traffic to previous revision and re-runs smoke checks; exit trap prints rollback command on any failure; old revisions pruned automatically after successful deploy |
| P0-6 | Clean production debug/logging/CORS behavior | P0 | Done | Debug middleware removed; env-driven CORS restored |
| P0-7 | Align docs, UI copy, limits, naming | P0 | Done | CrossPilot naming, limits, tiers, domains aligned across docs/UI/config |
| P0-8 | Decide and document dev/prod domains and environment mapping | P0 | Done | `crosspilot-dev` / `crosspilot-prod`, separate state buckets, staged DEV rollout documented |
| P1-1 | Add frontend lint/test/build gate | P1 | Todo | After scope freeze |
| P1-2 | Improve AI fallback/reliability | P1 | Done | Typed AI errors (`AITimeoutError`, `AITransientError`, `AIInvalidResponseError`, `AINonTransientError`); retry logic in `GeminiClient`; semantic workout validation (`workout_validator.py`); structured error responses (`error_code` + `message`); frontend error banner with code badge, timestamp, and feedback CTA |
| P1-3 | Simplify core workout flow UX | P1 | Todo | Focus on main happy path |
| P1-4 | Standardize env/domain/region/project config | P1 | In Progress | Region/project/domain truth mostly aligned; Firebase web app + DNS still manual |
| P1-5 | Add monitoring/release checklist | P1 | Todo | Lightweight first |
| P2-1 | Split large frontend screens | P2 | Todo | Maintainability task |
| P2-2 | Improve backend service modularity | P2 | Todo | Avoid large rewrite during launch phase |
| P2-3 | Reassess deferred features | P2 | Todo | Move to future work if not launch-critical |

## 8. Recommended 2-Week Plan

### Week 1

- fix security/authz blockers
- add Firestore rules/indexes to repo
- fix save-workout blocker
- clean production debug/config behavior
- start deployment pipeline skeleton
- perform product truth pass on docs/UI/limits
- decide environment model and canonical domains

### Week 2

- finish manual deploy wrapper / minimal deployment workflow
- add smoke checks and rollback doc
- add frontend quality gates
- improve AI reliability and error handling
- simplify core workout UX flow
- add release checklist and basic monitoring expectations

## 9. Decisions Log

### 2026-03-13

- Decision: prioritize a **controlled beta launch** over broader feature expansion.
- Decision: do **not** start with a full infrastructure-as-code rebuild; first harden the current deployment/release workflow.
- Decision: treat security/authz, Firestore Git-managed config, deployment safety, and product truth alignment as the top priorities.
- Decision: defer non-essential features until the core launch path is stable.
- Decision: explicitly define dev / prod environment ownership and domain naming before hardening deployment automation.
- Decision: for the beta phase, dev / prod is enough; staging is not required if deploy gates, smoke checks, and rollback are in place.

## 10. Open Questions

- Is the next launch target a closed beta or a broader public beta?
- Is the beta approval flow staying in place for launch?
- Are Premium/Elite tiers real launch scope or placeholder messaging?
- Is multi-tenant support actually required now, or should tenant hints be removed until properly designed?
- What is the canonical production domain, region, and product name?
- What should the exact dev and prod frontend/backend domains be?
- Should dev stay local-first only, or also have a shared cloud environment?
- Are Firestore rules/indexes already configured manually outside Git today?
- What exact pre-prod validation is required before prod deploys?

## 11. Progress Log

### 2026-03-13

- Completed a multi-angle project review across:
  - GCP
  - cloud architecture
  - security
  - AI product quality
  - fullstack product state
  - backend architecture
  - deployment engineering
- Consolidated findings into one scorecard and action plan.
- Identified deployment/release maturity as a major weakness due to manual infra setup and script-only releases.
- Added an explicit environment and domain strategy section to force dev/staging/prod clarity.
- Simplified the target environment model to dev/prod for the beta phase.

### 2026-03-14

- Fixed user-profile privilege escalation path in backend and aligned tests.
- Added `firestore.rules` and `firestore.indexes.json` to Git and wired them in `firebase.json`.
- Removed broken tenant mutation from workout save path.
- Removed debug request behavior and restored env-driven CORS.
- Added `/health`, `/healthz`, and `/readyz` behavior appropriate for deployment checks.
- Split user/admin update models so security hardening does not break admin flows.
- Created Terraform-based DEV/PROD environment layout for `crosspilot-dev` and `crosspilot-prod`.
- Switched Terraform state to separate buckets per environment:
  - `gs://crosspilot-dev-terraform-state`
  - `gs://crosspilot-prod-terraform-state`
- Added staged DEV bootstrap flow:
  - bootstrap infra first
  - add secret versions
  - build/push backend image
  - enable Cloud Run and re-apply
- Decided to keep deployment manual for now instead of building CI/CD immediately.
- Rewrote `DEPLOYMENT.md` into a step-by-step DEV deployment guide.

### Current practical status

- DEV deployment is now operational.
- Not yet ready for **beta launch / PROD rollout**.
- Remaining work before release process is comfortable and repeatable:
  - add a manual-but-automated DEV deploy wrapper for backend/frontend updates
  - add rollback steps/runbook
  - add frontend CI quality gates
  - add lightweight monitoring and release checklist

### 2026-03-15

- Completed fresh DEV deployment for `crosspilot-dev` end-to-end.
- Deployed backend to Cloud Run and verified `/health` and `/readyz`.
- Created Firebase Web App and configured Firebase Auth for Email/Password and Google.
- Deployed Firestore rules and indexes from Git.
- Built and deployed frontend to Firebase Hosting with real `VITE_FIREBASE_*` values.
- Fixed Google sign-in issues by:
  - excluding Firebase reserved `/__/` routes from the PWA service worker navigation fallback
  - keeping `VITE_FIREBASE_AUTH_DOMAIN` on `crosspilot-dev.firebaseapp.com`
- Updated deployment documentation to reflect the real DEV rollout steps and gotchas.
- Added a reusable `scripts/deploy.sh` wrapper for routine app updates:
  - `--env dev|prod`
  - step selection via `--step` and `--from/--to`
  - `--dry-run`, `--plan-only`, `--no-build`, and JSON summary output
  - local and CI-friendly usage
  - prod path intentionally blocked for real execution until stricter safeguards are added

### 2026-03-18

- Added AI reliability layer: `ai_client.py` (typed exceptions + `GeminiClient` with retry), `workout_validator.py` (semantic validation of equipment, timer config, markdown sections), `fallback_workout_service.py`.
- Updated `gemini_service.py` to raise typed AI exceptions through the client abstraction.
- Updated `backend/api/routes/workouts.py` to return structured error bodies (`error_code` + `message`) instead of plain strings.
- Updated frontend error handling end-to-end: `WorkoutApiError` class in `workoutService.ts`, error banner with code badge, ISO timestamp captured at error time, "Report this error" link pre-populates `FeedbackModal` with timestamp + error details for log correlation.
- Added `--rollback` flag to `scripts/deploy.sh`: lists recent Cloud Run revisions, shifts 100% traffic to the previous one, re-runs smoke checks to confirm.
- Added automatic revision pruning after successful smoke checks (keeps 3 most recent, skips revisions serving traffic).
- Added exit trap to print rollback command on any deploy failure.
- All 272 backend tests pass.

## 12. Working Rules For This Plan

- Keep this file short and operational.
- Update status as decisions are made or tasks are completed.
- Move non-launch-critical ideas to `planning/future_work.md`.
- If scope changes, update the scorecard and launch blockers explicitly.
