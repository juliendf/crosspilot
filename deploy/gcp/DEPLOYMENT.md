# Deployment Guide

Step-by-step manual deployment guide for bringing up a fresh **DEV** environment for CrossPilot on GCP/Firebase.

This guide assumes:
- the GCP project is created manually first
- the Terraform state bucket is bootstrapped manually in that project
- Terraform then configures resources **inside** the existing project
- application artifacts are still deployed manually, but Firebase app/auth setup can be assisted with CLI/API

## Environment summary

| Environment | GCP Project | Frontend | Backend | Terraform State |
|---|---|---|---|---|
| DEV | `crosspilot-dev` | `crosspilot.app` / `crosspilot-dev.web.app` | Cloud Run `crosspilot-backend` | `gs://crosspilot-dev-terraform-state/dev` |
| PROD | `crosspilot-prod` | *(not deployed yet)* | Cloud Run `crosspilot-backend` | `gs://crosspilot-prod-terraform-state/prod` |

## Requirements

Before you start, you need:

### Access
- permission to create GCP projects
- permission to attach billing
- permission to manage Firebase, Secret Manager, Cloud Run, and Artifact Registry

### Tools installed locally
- `terraform`
- `gcloud`
- `firebase-tools`
- `docker`
- `npm`

### Values you must know in advance
- `billing_account`
- `GEMINI_API_KEY`
- `BETA_CODE`

### Safety rules
- manual deployment only for now
- never put secrets directly in docs or committed files
- always pass `--project <project-id>` to Firebase commands
- Cloud Run should use attached service account / ADC, not `serviceAccountKey.json`
- prefer `./terraform/deploy-terraform.sh <env> <command>` for routine Terraform `init`, `plan`, and `apply`

---

## Step 1 — Authenticate and check access

### What this does
Confirms your local machine is authenticated and that you can see the billing account you will use.

### Commands

```bash
gcloud auth login
gcloud beta billing accounts list
```

### Expected result
- you are logged in with the right Google account
- your billing account ID is visible

---

## Step 2 — Create the DEV project manually

### What this does
Creates the DEV GCP project and links billing before Terraform is used.

The main Terraform stack assumes the project already exists.

### Commands

```bash
gcloud projects create crosspilot-dev --name="CrossPilot Dev"
gcloud beta billing projects link crosspilot-dev --billing-account=01B97D-F76264-2917E1
```

### Expected result
- project `crosspilot-dev` exists
- billing is enabled for `crosspilot-dev`

Verify with:

```bash
gcloud projects describe crosspilot-dev
gcloud beta billing projects describe crosspilot-dev
```

---

## Step 3 — Create the DEV Terraform state bucket

### What this does
Creates the remote GCS bucket used by Terraform to store DEV state inside the DEV project itself.

### Commands

```bash
cd terraform
./bootstrap.sh --env dev
```

### Expected result
The script creates or confirms this bucket:
- `gs://crosspilot-dev-terraform-state`

And enables:
- object versioning
- uniform bucket-level access
- public access prevention

---

## Step 4 — Create the DEV Terraform variables file

### What this does
Provides Terraform with the environment-specific values it needs for DEV.

### Commands

```bash
cp terraform/environments/dev/terraform.tfvars.example terraform/environments/dev/terraform.tfvars
```

Edit `terraform/environments/dev/terraform.tfvars` to look like this:

```hcl
billing_account = "01B97D-F76264-2917E1"
region = "europe-west6"
domain = "crosspilot.app"

enable_cloud_run = false
backend_image = ""
```

Do not add `organization_id`; it is not declared by the current root module and only produces warnings.

### Why `enable_cloud_run = false`
The first apply is only a bootstrap apply.

At this point:
- the Artifact Registry repo does not exist yet
- the backend image does not exist yet
- secret values do not exist yet

So Cloud Run must be skipped during the first apply.

### Expected result
A valid file exists at:
- `terraform/environments/dev/terraform.tfvars`

---

## Step 5 — Initialize Terraform for DEV

### What this does
Initializes Terraform against the DEV remote state bucket.

### Commands

```bash
./terraform/deploy-terraform.sh dev init
```

### Expected result
Terraform should initialize successfully and report the backend as:
- bucket: `crosspilot-dev-terraform-state`
- prefix: `dev`

If the Terraform backend configuration changes later, rerun:

```bash
cd terraform/environments/dev
terraform init -reconfigure
```

---

## Step 6 — Bootstrap DEV infrastructure

### What this does
Creates the base DEV infrastructure inside the existing `crosspilot-dev` project, but **not Cloud Run** yet.

This should create:
- required APIs
- Firebase project setup
- Firestore database
- Secret Manager secret containers
- Artifact Registry repository
- service accounts
- IAM bindings

### Commands

```bash
./terraform/deploy-terraform.sh dev plan
./terraform/deploy-terraform.sh dev apply
```

### Expected result
Terraform apply completes successfully.

You should then be able to verify:

```bash
gcloud secrets list --project=crosspilot-dev
gcloud artifacts repositories list --project=crosspilot-dev --location=europe-west6
```

You should see:
- secrets `GEMINI_API_KEY` and `BETA_CODE`
- Artifact Registry repo `crosspilot`

---

## Step 7 — Add secret values

### What this does
Adds the actual secret contents into the Secret Manager containers created by Terraform.

Without this step:
- backend will not be able to access Gemini
- beta-code validation will fail
- Cloud Run will not be correctly configured later

### Commands

```bash
echo -n "YOUR_GEMINI_API_KEY" | gcloud secrets versions add GEMINI_API_KEY --data-file=- --project=crosspilot-dev
echo -n "YOUR_BETA_CODE" | gcloud secrets versions add BETA_CODE --data-file=- --project=crosspilot-dev
```

### Expected result
Each command creates secret version `1`.

You can verify with:

```bash
gcloud secrets versions list GEMINI_API_KEY --project=crosspilot-dev
gcloud secrets versions list BETA_CODE --project=crosspilot-dev
```

---

## Step 8 — Build and push the backend image

### What this does
Builds the FastAPI backend as a container image and pushes it to Artifact Registry.

Terraform will later use this exact immutable image reference when creating Cloud Run.

### Commands

```bash
gcloud config set project crosspilot-dev
gcloud auth configure-docker europe-west6-docker.pkg.dev

TAG=dev-$(git rev-parse --short HEAD)

docker build --platform linux/amd64 \
  -t europe-west6-docker.pkg.dev/crosspilot-dev/crosspilot/crosspilot-backend:${TAG} \
  ./backend

docker push europe-west6-docker.pkg.dev/crosspilot-dev/crosspilot/crosspilot-backend:${TAG}
```

### Expected result
- Docker build succeeds
- Docker push succeeds
- the image is visible in Artifact Registry

Verify with:

```bash
gcloud artifacts docker images list europe-west6-docker.pkg.dev/crosspilot-dev/crosspilot --project=crosspilot-dev
```

---

## Step 9 — Enable Cloud Run in Terraform

### What this does
Now that the backend image exists and secrets have values, Terraform can safely create the Cloud Run service.

### Update file

Edit `terraform/environments/dev/terraform.tfvars`:

```hcl
billing_account = "01B97D-F76264-2917E1"
region = "europe-west6"
domain = "crosspilot.app"

enable_cloud_run = true
backend_image = "europe-west6-docker.pkg.dev/crosspilot-dev/crosspilot/crosspilot-backend:dev-<git-sha>"
```

### Apply again

```bash
./terraform/deploy-terraform.sh dev plan
./terraform/deploy-terraform.sh dev apply
```

### Expected result
Terraform creates the public Cloud Run service:
- `crosspilot-backend`

### Important current Cloud Run settings
The DEV Cloud Run service currently requires at least:

```hcl
cpu_limit = "1"
memory_limit = "512Mi"
```

`1 CPU` with `256Mi` is rejected by Cloud Run for this service configuration.

Verify with:

```bash
gcloud run services list --project=crosspilot-dev --region=europe-west6
```

---

## Step 10 — Verify backend health

### What this does
Confirms the backend starts correctly and can talk to Firestore.

### Commands

```bash
BACKEND_URL=$(terraform -chdir=terraform/environments/dev output -raw backend_url)

echo "$BACKEND_URL"

curl -fsS "${BACKEND_URL}/health"
curl -fsS "${BACKEND_URL}/readyz"
```

### Expected result

`/health` should return:

```json
{"status":"healthy"}
```

`/readyz` should return something like:

```json
{"status":"ready","checks":{"api":"healthy","firestore":"healthy"}}
```

---

## Step 11 — Create the Firebase Web App manually

### What this does
Creates the browser-side Firebase app config required by the frontend.

Terraform does not currently create this Firebase Web App.

### Recommended CLI flow

```bash
firebase apps:list --project crosspilot-dev --json
firebase apps:create WEB crosspilot-dev-web --project crosspilot-dev --json
firebase apps:list --project crosspilot-dev --json
firebase apps:sdkconfig WEB <APP_ID> --project crosspilot-dev --json
```

You can also do this in Firebase Console if preferred.

You will need:
- `VITE_FIREBASE_API_KEY`
- `VITE_FIREBASE_AUTH_DOMAIN`
- `VITE_FIREBASE_PROJECT_ID`
- `VITE_FIREBASE_STORAGE_BUCKET`
- `VITE_FIREBASE_MESSAGING_SENDER_ID`
- `VITE_FIREBASE_APP_ID`

---

## Step 12 — Configure Firebase Authentication

### What this does
Enables the sign-in methods used by the frontend.

### Recommended action in Firebase Console
Enable providers:
- Email/Password
- Google

Add authorized domains:
- `localhost`
- `crosspilot-dev.web.app`
- `crosspilot-dev.firebaseapp.com`
- `crosspilot.app`

Notes:
- Email/Password and authorized domains can also be managed through the Identity Toolkit / Identity Platform API.
- In practice, enabling Google sign-in is simplest through Firebase Console because it provisions the underlying OAuth client cleanly.

---

## Step 13 — Deploy Firestore rules and indexes

### What this does
Publishes the Git-tracked Firestore security rules and indexes.

### Command

```bash
firebase deploy --only firestore:rules,firestore:indexes --project crosspilot-dev
```

### Expected result
Firebase confirms:
- rules deployed
- indexes deployed

Current repo note:
- `firestore.indexes.json` intentionally omits unnecessary single-field indexes such as `wods.date DESC` and `feedback.created_at DESC`, because Firestore rejects them with `this index is not necessary`.

---

## Step 14 — Configure frontend environment

### What this does
Points the frontend to:
- the correct backend URL
- the correct Firebase project / web app

### Example env file

Create or update `frontend/.env.production` with:

```env
VITE_API_URL=<BACKEND_URL>
VITE_FIREBASE_API_KEY=<from Firebase web app>
VITE_FIREBASE_AUTH_DOMAIN=crosspilot-dev.firebaseapp.com
VITE_FIREBASE_PROJECT_ID=crosspilot-dev
VITE_FIREBASE_STORAGE_BUCKET=<from Firebase web app>
VITE_FIREBASE_MESSAGING_SENDER_ID=<from Firebase web app>
VITE_FIREBASE_APP_ID=<from Firebase web app>
```

Notes:
- Even for DEV deployment, `npm run build` uses Vite production mode, so `.env.production` is the correct file.
- Keep `VITE_FIREBASE_AUTH_DOMAIN=crosspilot-dev.firebaseapp.com`. Changing it to `crosspilot-dev.web.app` requires matching Google OAuth redirect URI updates and caused `redirect_uri_mismatch` during the DEV rollout.

---

## Step 15 — Build and deploy frontend

### What this does
Builds the React frontend and publishes it to Firebase Hosting for `crosspilot-dev`.

### Commands

```bash
cd frontend
npm install
npm run build
cd ..
firebase deploy --only hosting --project crosspilot-dev
```

Notes:
- The PWA service worker must not intercept Firebase reserved URLs under `/__/`. The current `frontend/vite.config.ts` already excludes those paths from navigation fallback.
- After deploying auth-related frontend changes, clear the old service worker / site data on test devices before retesting Google sign-in.

---

## Step 16 — Smoke test the full DEV environment

### Backend checks

```bash
BACKEND_URL=$(terraform -chdir=terraform/environments/dev output -raw backend_url)

curl -fsS "${BACKEND_URL}/health"
curl -fsS "${BACKEND_URL}/readyz"
```

### Frontend / user flow checks
- open the hosted frontend URL
- sign up with email/password
- validate beta code
- sign in with Google
- generate a workout
- start timer
- save workout
- open workout history

If Google sign-in was previously broken on a device, clear browser cache / site data or unregister the stale service worker before retesting.

---

## Routine DEV updates — local or CI wrapper

Once the initial DEV environment exists, use the wrapper below for repeatable backend/frontend updates.

### Full DEV update

```bash
./scripts/deploy.sh --env dev
```

This wrapper will:
- validate local gcloud/Firebase context
- build and push the backend image
- apply Terraform for DEV with the new immutable backend image
- deploy Firestore rules and indexes
- build and deploy the frontend to Firebase Hosting
- run smoke checks against backend and frontend

### CI / non-interactive usage

```bash
./scripts/deploy.sh --env dev --auto-approve --output build/deploy-dev-summary.json
```

### Terraform plan-only preview

```bash
./scripts/deploy.sh --env dev --plan-only --tag dev-<git-sha>
```

This runs preflight, backend build/push if not skipped, and Terraform plan only.
It skips apply, Firestore deploy, frontend deploy, and smoke checks.

### Useful partial runs

```bash
# Frontend-only update
./scripts/deploy.sh --env dev --skip-backend --skip-terraform --skip-firestore

# Backend-only update using an already-built image tag
./scripts/deploy.sh --env dev --skip-backend --skip-firestore --skip-frontend --tag dev-<git-sha>

# Reuse an existing local backend image for the given tag and push/apply it
./scripts/deploy.sh --env dev --no-build --tag dev-<git-sha> --step backend --step terraform

# Run only specific steps
./scripts/deploy.sh --env dev --step frontend --step smoke

# Run an inclusive range of steps
./scripts/deploy.sh --env dev --from terraform --to smoke --tag dev-<git-sha>

# Preview actions without executing them
./scripts/deploy.sh --env dev --dry-run
```

### Commit traceability

Routine deploys default the backend image tag to `<env>-<short-sha>` (for example `dev-38a981c`); pass `--tag` to override it. On DEV, a dirty working tree appends `-dirty` to the SHA, so the tag becomes `dev-38a981c-dirty`. Real dirty deploys still require `--allow-dirty`; `--dry-run` is allowed with a dirty tree and shows the suffixed tag.

Each Cloud Run revision created by Terraform carries:

- label `commit-sha`: the short git SHA, with `-dirty` when applicable
- annotation `deployed-by`: the active gcloud account (or local user)
- annotation `deployed-at`: UTC timestamp in ISO-8601 format

Read them for the revision currently serving traffic:

```bash
REV=$(gcloud run services describe crosspilot-backend \
  --project crosspilot-dev --region europe-west6 \
  --format='value(status.latestReadyRevisionName)')

gcloud run revisions describe "$REV" \
  --project crosspilot-dev --region europe-west6 \
  --format='value(metadata.labels)'

gcloud run revisions describe "$REV" \
  --project crosspilot-dev --region europe-west6 \
  --format='value(metadata.annotations)'
```

The frontend build receives `VITE_COMMIT_SHA=<sha>`, and the backend `/health` response includes a `commit_sha` field sourced from the `COMMIT_SHA` container variable. The Terraform variables `commit_sha`, `deployed_by` and `deployed_at` default to empty strings, so a plain `terraform plan` still works; `deploy.sh` passes them on both plan and apply.

Notes:
- the wrapper expects `gcloud config get-value project` to already be `crosspilot-dev`
- by default it refuses to run with a dirty git working tree; use `--allow-dirty` only when you really mean it
- the wrapper does not replace the initial bootstrap flow above; it is for routine DEV updates after the environment already exists
- available step names are: `backend`, `terraform`, `firestore`, `frontend`, `smoke`

## Notes

- the project is a manual prerequisite; Terraform does not create it in this flow
- `firebase.json` already points to `firestore.rules` and `firestore.indexes.json`
- Terraform manages infrastructure shape; manual deployment still handles application artifacts and Firebase config
- the Terraform provider configuration in this repo sets `billing_project` and `user_project_override` to avoid Identity Toolkit quota-project errors during Firebase/Auth resource operations
- admin-only features may still require follow-up because runtime Cloud Run no longer has `firebaseauth.admin`
