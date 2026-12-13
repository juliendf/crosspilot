#!/usr/bin/env bash

set -euo pipefail
IFS=$'\n\t'

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# This script lives at deploy/gcp/deploy.sh, so the repo root is two levels up.
readonly REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
readonly TERRAFORM_DIR="${REPO_ROOT}/deploy/gcp/terraform"
readonly ARTIFACT_REPO="crosspilot"
readonly IMAGE_NAME="crosspilot-backend"
readonly FRONTEND_DIR="${REPO_ROOT}/frontend"
readonly BACKEND_DIR="${REPO_ROOT}/backend"
readonly ALL_STEPS=("backend" "terraform" "firestore" "frontend" "smoke")
readonly TF_VARS_EXAMPLE_NAME="terraform.tfvars.example"

ENVIRONMENT=""
AUTO_APPROVE=false
ALLOW_DIRTY=false
DRY_RUN=false
PLAN_ONLY=false
NO_BUILD=false
SKIP_BACKEND=false
SKIP_TERRAFORM=false
SKIP_FIRESTORE=false
SKIP_FRONTEND=false
SKIP_SMOKE=false
OUTPUT_FILE=""
IMAGE_TAG=""
TAG_WAS_PROVIDED=false
FROM_STEP=""
TO_STEP=""
SELECTED_STEPS=()
CONFIRM_PROD=""
ROLLBACK=false
KEEP_REVISIONS=3
SERVICE_NAME="crosspilot-backend"

PROJECT_ID=""
REGION=""
TF_DIR=""
FRONTEND_URL=""
FIREBASE_PROJECT_ID=""
FRONTEND_AUTH_DOMAIN=""

GIT_SHA=""
WORKTREE_DIRTY=false
DEPLOYED_BY=""
DEPLOYED_AT=""
ACTIVE_ACCOUNT=""
ACTIVE_PROJECT=""
BACKEND_IMAGE=""
BACKEND_URL=""
IMAGE_DIGEST=""
TF_VAR_ARGS=()

usage() {
  cat <<'EOF'
Usage: ./deploy/gcp/deploy.sh --env <dev|prod> [options]

Deploy the CrossPilot application update flow from a local machine or CI.

Options:
  --env <env>            Target environment (required: dev or prod)
  --tag <tag>            Override backend image tag (default: <env>-<git-sha>[-dirty on dirty DEV])
  --no-build             Skip backend Docker build and reuse the existing local image for --tag
  --step <name>          Run only the named step (repeatable)
  --from <name>          Run from a step through the end
  --to <name>            Run from the start through a step
  --skip-backend         Skip backend build and push
  --skip-terraform       Skip Terraform Cloud Run apply
  --skip-firestore       Skip Firestore rules and indexes deploy
  --skip-frontend        Skip frontend build and hosting deploy
  --skip-smoke           Skip smoke checks
  --plan-only            Run Terraform plan only and stop before apply/deploy follow-up steps
  --auto-approve         Non-interactive mode (recommended for CI)
  --allow-dirty          Allow running with a dirty git working tree (never allowed for prod)
  --confirm-prod <id>    Required for prod execution (must be crosspilot-prod)
  --output <file>        Write a small JSON deployment summary
  --dry-run              Print actions without executing them
  --rollback             Roll back to the previous Cloud Run revision
  --list-steps           Print the available step names
  -h, --help             Show this help

Available steps:
  backend, terraform, firestore, frontend, smoke

Selection rules:
  - preflight always runs
  - use --step multiple times to run only specific steps
  - use --from/--to for an inclusive range of steps
  - skip flags still apply after step selection

Safety rules:
  - prod never defaults; you must pass --env prod explicitly
  - prod apply/deploy execution is blocked for now unless using --plan-only or --dry-run
  - prod runs never allow --allow-dirty
  - dirty DEV trees append -dirty to the SHA used in labels and the default image tag

Examples:
  ./deploy/gcp/deploy.sh --env dev
  ./deploy/gcp/deploy.sh --env dev --auto-approve --output build/deploy-dev-summary.json
  ./deploy/gcp/deploy.sh --env dev --no-build --tag dev-abc1234 --step backend --step terraform
  ./deploy/gcp/deploy.sh --env dev --step frontend --step smoke
  ./deploy/gcp/deploy.sh --env dev --from terraform --to smoke --tag dev-abc1234
  ./deploy/gcp/deploy.sh --env prod --plan-only --tag prod-abc1234
EOF
}

list_steps() {
  printf '%s\n' "${ALL_STEPS[@]}"
}

log() {
  printf '[deploy:%s] %s\n' "${ENVIRONMENT:-unknown}" "$*"
}

print_section() {
  local title="$1"
  printf '\n[deploy:%s] ==================== %s ====================\n' "${ENVIRONMENT:-unknown}" "$title"
}

warn() {
  printf '[deploy:%s] WARNING: %s\n' "${ENVIRONMENT:-unknown}" "$*" >&2
}

fatal() {
  printf '[deploy:%s] ERROR: %s\n' "${ENVIRONMENT:-unknown}" "$*" >&2
  exit 1
}

run_cmd() {
  if [[ "$DRY_RUN" == true ]]; then
    printf '[dry-run]'
    for arg in "$@"; do
      printf ' %q' "$arg"
    done
    printf '\n'
    return 0
  fi

  "$@"
}

run_subshell() {
  local command="$1"
  if [[ "$DRY_RUN" == true ]]; then
    printf '[dry-run] %s\n' "$command"
    return 0
  fi

  bash -lc "$command"
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || fatal "Required command not found: $1"
}

is_valid_step() {
  local candidate="$1"
  local step

  for step in "${ALL_STEPS[@]}"; do
    if [[ "$step" == "$candidate" ]]; then
      return 0
    fi
  done

  return 1
}

step_index() {
  local candidate="$1"
  local index=0
  local step

  for step in "${ALL_STEPS[@]}"; do
    if [[ "$step" == "$candidate" ]]; then
      printf '%s\n' "$index"
      return 0
    fi
    index=$((index + 1))
  done

  return 1
}

contains_step() {
  local candidate="$1"
  shift
  local step

  for step in "$@"; do
    if [[ "$step" == "$candidate" ]]; then
      return 0
    fi
  done

  return 1
}

should_run_step() {
  local step="$1"
  local step_pos
  local from_pos=0
  local to_pos=$((${#ALL_STEPS[@]} - 1))

  if [[ ${#SELECTED_STEPS[@]} -gt 0 ]]; then
    contains_step "$step" "${SELECTED_STEPS[@]}"
    return $?
  fi

  step_pos="$(step_index "$step")"

  if [[ -n "$FROM_STEP" ]]; then
    from_pos="$(step_index "$FROM_STEP")"
  fi

  if [[ -n "$TO_STEP" ]]; then
    to_pos="$(step_index "$TO_STEP")"
  fi

  [[ "$step_pos" -ge "$from_pos" && "$step_pos" -le "$to_pos" ]]
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --env)
        [[ $# -ge 2 ]] || fatal "--env requires a value"
        ENVIRONMENT="$2"
        shift 2
        ;;
      --tag)
        [[ $# -ge 2 ]] || fatal "--tag requires a value"
        IMAGE_TAG="$2"
        TAG_WAS_PROVIDED=true
        shift 2
        ;;
      --no-build)
        NO_BUILD=true
        shift
        ;;
      --step)
        [[ $# -ge 2 ]] || fatal "--step requires a value"
        is_valid_step "$2" || fatal "Invalid step: $2"
        SELECTED_STEPS+=("$2")
        shift 2
        ;;
      --from)
        [[ $# -ge 2 ]] || fatal "--from requires a value"
        is_valid_step "$2" || fatal "Invalid step: $2"
        FROM_STEP="$2"
        shift 2
        ;;
      --to)
        [[ $# -ge 2 ]] || fatal "--to requires a value"
        is_valid_step "$2" || fatal "Invalid step: $2"
        TO_STEP="$2"
        shift 2
        ;;
      --skip-backend)
        SKIP_BACKEND=true
        shift
        ;;
      --plan-only)
        PLAN_ONLY=true
        shift
        ;;
      --skip-terraform)
        SKIP_TERRAFORM=true
        shift
        ;;
      --skip-firestore)
        SKIP_FIRESTORE=true
        shift
        ;;
      --skip-frontend)
        SKIP_FRONTEND=true
        shift
        ;;
      --skip-smoke)
        SKIP_SMOKE=true
        shift
        ;;
      --auto-approve)
        AUTO_APPROVE=true
        shift
        ;;
      --allow-dirty)
        ALLOW_DIRTY=true
        shift
        ;;
      --confirm-prod)
        [[ $# -ge 2 ]] || fatal "--confirm-prod requires a value"
        CONFIRM_PROD="$2"
        shift 2
        ;;
      --output)
        [[ $# -ge 2 ]] || fatal "--output requires a file path"
        OUTPUT_FILE="$2"
        shift 2
        ;;
      --dry-run)
        DRY_RUN=true
        shift
        ;;
      --rollback)
        ROLLBACK=true
        shift
        ;;
      --list-steps)
        list_steps
        exit 0
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        fatal "Unknown argument: $1"
        ;;
    esac
  done

  [[ -n "$ENVIRONMENT" ]] || fatal "--env is required"
  [[ "$ENVIRONMENT" == "dev" || "$ENVIRONMENT" == "prod" ]] || fatal "--env must be dev or prod"

  if [[ ${#SELECTED_STEPS[@]} -gt 0 && ( -n "$FROM_STEP" || -n "$TO_STEP" ) ]]; then
    fatal "Use either --step or --from/--to, not both"
  fi

  if [[ -n "$FROM_STEP" && -n "$TO_STEP" ]]; then
    local from_index
    local to_index
    from_index="$(step_index "$FROM_STEP")"
    to_index="$(step_index "$TO_STEP")"
    if [[ "$from_index" -gt "$to_index" ]]; then
      fatal "--from ${FROM_STEP} cannot come after --to ${TO_STEP}"
    fi
  fi

  if [[ "$PLAN_ONLY" == true ]]; then
    SKIP_FIRESTORE=true
    SKIP_FRONTEND=true
    SKIP_SMOKE=true
  fi

  if [[ "$NO_BUILD" == true && "$TAG_WAS_PROVIDED" == false ]]; then
    fatal "--no-build requires an explicit --tag so the existing image can be reused safely"
  fi
}

configure_environment() {
  case "$ENVIRONMENT" in
    dev)
      PROJECT_ID="crosspilot-dev"
      REGION="europe-west6"
      TF_DIR="${TERRAFORM_DIR}/environments/dev"
      FRONTEND_URL="https://crosspilot-dev.web.app"
      FIREBASE_PROJECT_ID="crosspilot-dev"
      FRONTEND_AUTH_DOMAIN="crosspilot-dev.firebaseapp.com"
      ;;
    prod)
      PROJECT_ID="crosspilot-prod"
      REGION="europe-west6"
      TF_DIR="${TERRAFORM_DIR}/environments/prod"
      FRONTEND_URL="https://crosspilot.app"
      FIREBASE_PROJECT_ID="crosspilot-prod"
      FRONTEND_AUTH_DOMAIN="crosspilot-prod.firebaseapp.com"
      ;;
  esac
}

enforce_prod_guardrails() {
  if [[ "$ENVIRONMENT" != "prod" ]]; then
    return 0
  fi

  if [[ "$ALLOW_DIRTY" == true ]]; then
    fatal "--allow-dirty is never allowed for prod"
  fi

  if [[ "$DRY_RUN" == true || "$PLAN_ONLY" == true ]]; then
    return 0
  fi

  [[ "$CONFIRM_PROD" == "$PROJECT_ID" ]] || fatal "Prod execution requires --confirm-prod ${PROJECT_ID}"
  fatal "Prod execution is not enabled yet in this wrapper. Use --plan-only or --dry-run for prod for now."
}

resolve_deploy_metadata() {
  GIT_SHA="$(git -C "$REPO_ROOT" rev-parse --short HEAD)"
  WORKTREE_DIRTY=false
  if [[ -n "$(git -C "$REPO_ROOT" status --porcelain)" ]]; then
    WORKTREE_DIRTY=true
  fi

  # Only DEV may deploy a dirty tree; the suffix keeps the artifact traceable.
  if [[ "$ENVIRONMENT" == "dev" && "$WORKTREE_DIRTY" == true ]]; then
    GIT_SHA="${GIT_SHA}-dirty"
  fi

  DEPLOYED_BY="${ACTIVE_ACCOUNT:-${USER:-unknown}}"
  if [[ "$DEPLOYED_BY" == "(unset)" ]]; then
    DEPLOYED_BY="${USER:-unknown}"
  fi
  DEPLOYED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

  if [[ -z "$IMAGE_TAG" ]]; then
    IMAGE_TAG="${ENVIRONMENT}-${GIT_SHA}"
  fi
}

ensure_clean_worktree() {
  # Dry-run performs no writes, so a dirty tree is safe and is reflected in the -dirty SHA.
  if [[ "$DRY_RUN" == true || "$ALLOW_DIRTY" == true ]]; then
    return 0
  fi

  if [[ -n "$(git -C "$REPO_ROOT" status --porcelain)" ]]; then
    fatal "Git working tree is dirty. Commit/stash changes or rerun with --allow-dirty."
  fi
}

check_secret_version() {
  local secret_name="$1"
  local version_name

  if [[ "$DRY_RUN" == true ]]; then
    log "[dry-run] Would verify secret version exists for ${secret_name}"
    return 0
  fi

  version_name="$(gcloud secrets versions list "$secret_name" --project="$PROJECT_ID" --limit=1 --format='value(name)' 2>/dev/null || true)"

  [[ -n "$version_name" ]] || fatal "Secret ${secret_name} has no versions in project ${PROJECT_ID}."
}

preflight() {
  print_section "PREFLIGHT"
  log "Running preflight checks"

  for command in git docker gcloud terraform firebase npm curl; do
    require_command "$command"
  done

  [[ -f "${FRONTEND_DIR}/.env.production" ]] || fatal "Missing frontend/.env.production"
  if [[ ! -f "${TF_DIR}/terraform.tfvars" ]]; then
    if [[ -f "${TF_DIR}/${TF_VARS_EXAMPLE_NAME}" ]]; then
      fatal "Missing ${TF_DIR}/terraform.tfvars (copy ${TF_VARS_EXAMPLE_NAME} first)"
    fi
    fatal "Missing ${TF_DIR}/terraform.tfvars"
  fi

  ACTIVE_ACCOUNT="$(gcloud config get-value account 2>/dev/null || true)"
  ACTIVE_PROJECT="$(gcloud config get-value project 2>/dev/null || true)"

  [[ -n "$ACTIVE_ACCOUNT" ]] || fatal "No active gcloud account configured"
  [[ "$ACTIVE_PROJECT" == "$PROJECT_ID" ]] || fatal "Active gcloud project must be ${PROJECT_ID}, got ${ACTIVE_PROJECT:-<none>}"

  resolve_deploy_metadata
  enforce_prod_guardrails
  ensure_clean_worktree

  BACKEND_IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${ARTIFACT_REPO}/${IMAGE_NAME}:${IMAGE_TAG}"
  TF_VAR_ARGS=(
    "-var=backend_image=${BACKEND_IMAGE}"
    "-var=commit_sha=${GIT_SHA}"
    "-var=deployed_by=${DEPLOYED_BY}"
    "-var=deployed_at=${DEPLOYED_AT}"
  )

  if [[ "$(should_run_step "terraform" && printf yes || printf no)" == "yes" && "$(should_run_step "backend" && printf yes || printf no)" == "no" && "$TAG_WAS_PROVIDED" == false ]]; then
    fatal "Skipping backend build requires an explicit --tag when Terraform apply is enabled."
  fi

  if should_run_step "backend" || should_run_step "terraform"; then
    check_secret_version "GEMINI_API_KEY"
    check_secret_version "BETA_CODE"
  fi

  if [[ "$DRY_RUN" == false ]]; then
    firebase apps:list --project "$FIREBASE_PROJECT_ID" --json >/dev/null
  else
    log "[dry-run] Would verify Firebase access for project ${FIREBASE_PROJECT_ID}"
  fi

  log "Target env     : ${ENVIRONMENT}"
  log "Target project : ${PROJECT_ID}"
  log "Target region  : ${REGION}"
  log "Active account : ${ACTIVE_ACCOUNT}"
  log "Backend image  : ${BACKEND_IMAGE}"
  log "Frontend URL   : ${FRONTEND_URL}"
  log "Commit SHA     : ${GIT_SHA}"
  log "Git dirty      : ${WORKTREE_DIRTY}"
  log "Revision labels     : commit-sha=${GIT_SHA}"
  log "Revision annotations: deployed-by=${DEPLOYED_BY}, deployed-at=${DEPLOYED_AT}"
  if [[ ${#SELECTED_STEPS[@]} -gt 0 ]]; then
    log "Selected steps: $(printf '%s, ' "${SELECTED_STEPS[@]}" | sed 's/, $//')"
  elif [[ -n "$FROM_STEP" || -n "$TO_STEP" ]]; then
    log "Selected range: ${FROM_STEP:-backend} -> ${TO_STEP:-smoke}"
  else
    log "Selected steps: full deploy flow"
  fi
}

confirm_or_continue() {
  if [[ "$AUTO_APPROVE" == true || "$DRY_RUN" == true ]]; then
    return 0
  fi

  if ! should_run_step "backend" && ! should_run_step "terraform" && ! should_run_step "firestore" && ! should_run_step "frontend"; then
    return 0
  fi

  printf 'Do you want to continue? [y/N]: '
  read -r confirmation
  confirmation="$(printf '%s' "$confirmation" | tr '[:upper:]' '[:lower:]')"
  case "$confirmation" in
    y|yes)
      ;;
    *)
      fatal "Aborted by user"
      ;;
  esac
}

deploy_backend() {
  if [[ "$SKIP_BACKEND" == true ]]; then
    log "Skipping backend build and push"
    return 0
  fi

  print_section "BACKEND"

  log "Configuring Docker auth for Artifact Registry"
  run_cmd gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet

  if [[ "$NO_BUILD" == true ]]; then
    log "Skipping backend build and reusing existing local image"
    if [[ "$DRY_RUN" == false ]]; then
      docker image inspect "$BACKEND_IMAGE" >/dev/null 2>&1 || fatal "Local image not found for ${BACKEND_IMAGE}"
    fi
  else
    log "Building backend image"
    run_cmd docker build --platform linux/amd64 -t "$BACKEND_IMAGE" "$BACKEND_DIR"
  fi

  log "Pushing backend image"
  run_cmd docker push "$BACKEND_IMAGE"

  if [[ "$DRY_RUN" == false ]]; then
    IMAGE_DIGEST="$(gcloud artifacts docker images describe "$BACKEND_IMAGE" --project="$PROJECT_ID" --format='value(image_summary.fully_qualified_digest)' 2>/dev/null || true)"
  fi
}

apply_terraform() {
  if [[ "$SKIP_TERRAFORM" == true ]]; then
    log "Skipping Terraform apply"
    return 0
  fi

  print_section "TERRAFORM"

  log "Initializing Terraform"
  run_cmd terraform -chdir="$TF_DIR" init -input=false

  log "Planning Terraform changes"
  run_cmd terraform -chdir="$TF_DIR" plan -input=false -compact-warnings -var-file="terraform.tfvars" "${TF_VAR_ARGS[@]}"

  if [[ "$PLAN_ONLY" == true ]]; then
    log "Plan-only mode enabled; skipping Terraform apply and downstream deploy steps"
    return 0
  fi

  log "Applying Terraform changes"
  run_cmd terraform -chdir="$TF_DIR" apply -input=false -compact-warnings -auto-approve -var-file="terraform.tfvars" "${TF_VAR_ARGS[@]}"

  if [[ "$DRY_RUN" == false ]]; then
    BACKEND_URL="$(terraform -chdir="$TF_DIR" output -raw backend_url)"
  fi

  prune_old_revisions
}

deploy_firestore() {
  if [[ "$SKIP_FIRESTORE" == true ]]; then
    log "Skipping Firestore rules and indexes deploy"
    return 0
  fi

  print_section "FIRESTORE"

  log "Deploying Firestore rules and indexes"
  run_cmd firebase deploy --only firestore:rules,firestore:indexes --project "$FIREBASE_PROJECT_ID"
}

deploy_frontend() {
  if [[ "$SKIP_FRONTEND" == true ]]; then
    log "Skipping frontend build and deploy"
    return 0
  fi

  print_section "FRONTEND"

  log "Building frontend"
  run_subshell "cd \"${FRONTEND_DIR}\" && npm ci && VITE_COMMIT_SHA=\"${GIT_SHA}\" npm run build"

  log "Deploying Firebase Hosting"
  run_cmd firebase deploy --only hosting --project "$FIREBASE_PROJECT_ID"
}

retry_http_check() {
  local label="$1"
  local url="$2"
  local expected_status="$3"
  local attempts=10
  local sleep_seconds=5
  local status_code=""

  if [[ "$DRY_RUN" == true ]]; then
    log "[dry-run] Would check ${label} (${url}) expects ${expected_status}"
    return 0
  fi

  for ((attempt=1; attempt<=attempts; attempt++)); do
    status_code="$(curl -sS -o /dev/null -w '%{http_code}' "$url" || true)"
    if [[ "$status_code" == "$expected_status" ]]; then
      log "${label} OK (${status_code})"
      return 0
    fi

    warn "${label} attempt ${attempt}/${attempts} returned ${status_code:-<no response>}"
    sleep "$sleep_seconds"
  done

  fatal "${label} failed after ${attempts} attempts"
}

run_smoke_checks() {
  if [[ "$SKIP_SMOKE" == true ]]; then
    log "Skipping smoke checks"
    return 0
  fi

  print_section "SMOKE CHECKS"

  if [[ "$DRY_RUN" == true && -z "$BACKEND_URL" ]]; then
    BACKEND_URL="https://<backend-url-from-terraform-output>"
  fi

  if [[ "$DRY_RUN" == false && -z "$BACKEND_URL" ]]; then
    BACKEND_URL="$(terraform -chdir="$TF_DIR" output -raw backend_url 2>/dev/null || true)"
  fi

  [[ -n "$BACKEND_URL" || "$DRY_RUN" == true ]] || fatal "Unable to determine backend URL for smoke checks"

  log "Running smoke checks"
  retry_http_check "Backend /health" "${BACKEND_URL}/health" "200"
  retry_http_check "Backend /readyz" "${BACKEND_URL}/readyz" "200"
  retry_http_check "Frontend /" "${FRONTEND_URL}/" "200"
  retry_http_check "Frontend /login" "${FRONTEND_URL}/login" "200"
  retry_http_check "Backend protected profile rejects anonymous" "${BACKEND_URL}/api/users/profile" "403"
}

write_summary() {
  if [[ -z "$OUTPUT_FILE" || "$DRY_RUN" == true ]]; then
    return 0
  fi

  mkdir -p "$(dirname "$OUTPUT_FILE")"
  cat > "$OUTPUT_FILE" <<EOF
{
  "environment": "${ENVIRONMENT}",
  "project_id": "${PROJECT_ID}",
  "firebase_project_id": "${FIREBASE_PROJECT_ID}",
  "git_sha": "${GIT_SHA}",
  "commit_sha": "${GIT_SHA}",
  "deployed_by": "${DEPLOYED_BY}",
  "image_tag": "${IMAGE_TAG}",
  "backend_image": "${BACKEND_IMAGE}",
  "image_digest": "${IMAGE_DIGEST}",
  "backend_url": "${BACKEND_URL}",
  "frontend_url": "${FRONTEND_URL}",
  "deployed_at": "${DEPLOYED_AT}"
}
EOF
}

print_summary() {
  print_section "SUMMARY"
  log "Deployment flow complete"
  log "Frontend URL : ${FRONTEND_URL}"
  if [[ -n "$BACKEND_URL" ]]; then
    log "Backend URL  : ${BACKEND_URL}"
  fi
  log "Image tag    : ${IMAGE_TAG}"
  if [[ -n "$IMAGE_DIGEST" ]]; then
    log "Image digest : ${IMAGE_DIGEST}"
  fi
  log "Rollback cmd : ./deploy/gcp/deploy.sh --env ${ENVIRONMENT} --rollback"
}

do_rollback() {
  print_section "ROLLBACK"

  log "Listing last 5 Cloud Run revisions for ${SERVICE_NAME} in ${PROJECT_ID}/${REGION}"

  if [[ "$DRY_RUN" == true ]]; then
    log "[dry-run] Would list revisions and shift traffic to previous one"
    return 0
  fi

  local revisions
  revisions="$(gcloud run revisions list \
    --service="$SERVICE_NAME" \
    --project="$PROJECT_ID" \
    --region="$REGION" \
    --format='value(metadata.name)' \
    --limit=5 2>/dev/null)" || true

  if [[ -z "$revisions" ]]; then
    fatal "No revisions found for ${SERVICE_NAME}"
  fi

  local rev_array=()
  while IFS= read -r line; do
    [[ -n "$line" ]] && rev_array+=("$line")
  done <<< "$revisions"

  log "Recent revisions:"
  local i=0
  for rev in "${rev_array[@]}"; do
    log "  [${i}] ${rev}"
    i=$((i + 1))
  done

  if [[ ${#rev_array[@]} -lt 2 ]]; then
    fatal "Need at least 2 revisions to roll back"
  fi

  local current_rev="${rev_array[0]}"
  local prev_rev="${rev_array[1]}"

  log "Current revision : ${current_rev}"
  log "Rolling back to  : ${prev_rev}"

  run_cmd gcloud run services update-traffic "$SERVICE_NAME" \
    --project="$PROJECT_ID" \
    --region="$REGION" \
    --to-revisions="${prev_rev}=100"

  log "Traffic shifted to ${prev_rev}"

  # Re-run smoke checks to confirm rollback succeeded
  if [[ "$DRY_RUN" == false ]]; then
    BACKEND_URL="$(gcloud run services describe "$SERVICE_NAME" \
      --project="$PROJECT_ID" \
      --region="$REGION" \
      --format='value(status.url)' 2>/dev/null || true)"
  fi

  run_smoke_checks
  log "Rollback confirmed OK"
}

prune_old_revisions() {
  print_section "PRUNE REVISIONS"

  if [[ "$DRY_RUN" == true ]]; then
    log "[dry-run] Would delete Cloud Run revisions older than the ${KEEP_REVISIONS} most recent"
    return 0
  fi

  log "Listing all revisions for ${SERVICE_NAME}"

  local all_revisions
  all_revisions="$(gcloud run revisions list \
    --service="$SERVICE_NAME" \
    --project="$PROJECT_ID" \
    --region="$REGION" \
    --format='value(metadata.name)' 2>/dev/null)" || true

  if [[ -z "$all_revisions" ]]; then
    log "No revisions found — skipping prune"
    return 0
  fi

  local rev_array=()
  while IFS= read -r line; do
    [[ -n "$line" ]] && rev_array+=("$line")
  done <<< "$all_revisions"
  local total="${#rev_array[@]}"

  if [[ "$total" -le "$KEEP_REVISIONS" ]]; then
    log "Only ${total} revision(s) — nothing to prune (keeping ${KEEP_REVISIONS})"
    return 0
  fi

  # Identify revisions currently serving traffic to avoid deleting them
  local serving_revisions
  serving_revisions="$(gcloud run services describe "$SERVICE_NAME" \
    --project="$PROJECT_ID" \
    --region="$REGION" \
    --format='value(spec.traffic[].revisionName)' 2>/dev/null | tr ';' '\n' | sort -u)" || true

  local deleted=0
  local skipped=0
  local index=0

  for rev in "${rev_array[@]}"; do
    if [[ "$index" -lt "$KEEP_REVISIONS" ]]; then
      index=$((index + 1))
      continue
    fi

    # Skip if currently serving traffic
    if printf '%s\n' "$serving_revisions" | grep -qx "$rev"; then
      log "Skipping ${rev} — currently serving traffic"
      skipped=$((skipped + 1))
      index=$((index + 1))
      continue
    fi

    log "Deleting revision ${rev}"
    if run_cmd gcloud run revisions delete "$rev" \
      --project="$PROJECT_ID" \
      --region="$REGION" \
      --quiet 2>/dev/null; then
      deleted=$((deleted + 1))
    else
      warn "Failed to delete revision ${rev} — skipping"
    fi
    index=$((index + 1))
  done

  log "Prune complete: deleted=${deleted} skipped=${skipped}"
}

on_exit() {
  local exit_code=$?
  if [[ $exit_code -ne 0 && -n "$ENVIRONMENT" && "$ROLLBACK" == false ]]; then
    printf '[deploy:%s] ROLLBACK: ./deploy/gcp/deploy.sh --env %s --rollback\n' "$ENVIRONMENT" "$ENVIRONMENT" >&2
  fi
}

main() {
  parse_args "$@"
  configure_environment

  if [[ "$ROLLBACK" == true ]]; then
    do_rollback
    exit 0
  fi

  trap on_exit EXIT

  preflight
  confirm_or_continue

  if should_run_step "backend"; then
    deploy_backend
  else
    log "Skipping backend step (selection)"
  fi

  if should_run_step "terraform"; then
    apply_terraform
  else
    log "Skipping terraform step (selection)"
  fi

  if should_run_step "firestore"; then
    deploy_firestore
  else
    log "Skipping firestore step (selection)"
  fi

  if should_run_step "frontend"; then
    deploy_frontend
  else
    log "Skipping frontend step (selection)"
  fi

  if should_run_step "smoke"; then
    run_smoke_checks
  else
    log "Skipping smoke step (selection)"
  fi

  write_summary
  print_summary
}

main "$@"
