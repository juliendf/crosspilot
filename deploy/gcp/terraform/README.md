# CrossPilot Terraform Infrastructure

This directory contains Terraform configuration for managing CrossPilot's GCP infrastructure.

## Model

This repository now uses the following model:

1. create the GCP project manually first
2. link billing manually
3. bootstrap the Terraform state bucket inside that project
4. run Terraform to configure resources inside the existing project

Terraform does **not** create the GCP project in this flow.

## Environment layout

| Environment | GCP Project | State Bucket | Prefix |
|-------------|-------------|--------------|--------|
| DEV | `crosspilot-dev` | `gs://crosspilot-dev-terraform-state` | `dev` |
| PROD | `crosspilot-prod` | `gs://crosspilot-prod-terraform-state` | `prod` |

Each state bucket is hosted inside its own environment project.

## Quick Start (DEV)

### 1. Find your billing account

```bash
gcloud auth login
gcloud beta billing accounts list
```

### 2. Create the DEV project manually

```bash
gcloud projects create crosspilot-dev --name="CrossPilot Dev"
gcloud beta billing projects link crosspilot-dev --billing-account=<YOUR_BILLING_ACCOUNT_ID>
```

### 3. Bootstrap the DEV state bucket

```bash
cd terraform
./bootstrap.sh --env dev
```

This creates:
- `gs://crosspilot-dev-terraform-state`

with:
- versioning enabled
- uniform bucket-level access
- public access prevention

### 4. Prepare DEV tfvars

```bash
cd environments/dev
cp terraform.tfvars.example terraform.tfvars
```

Edit `terraform.tfvars`:

```hcl
billing_account = "YOUR_BILLING_ACCOUNT_ID"
region = "europe-west6"
domain = "crosspilot.app"

enable_cloud_run = false
backend_image = ""
```

Do not add `organization_id`; the current root module does not declare it.

### 5. Initialize Terraform

```bash
../../deploy-terraform.sh dev init
```

If the backend configuration changes later, rerun `terraform init -reconfigure` from `terraform/environments/dev`.

### 6. Bootstrap infra inside the project

```bash
../../deploy-terraform.sh dev plan
../../deploy-terraform.sh dev apply
```

This bootstrap apply configures:
- required APIs
- Firebase project setup
- Firestore database
- Secret Manager containers
- service accounts
- IAM bindings
- Artifact Registry

Cloud Run is intentionally skipped at this stage because:
- the backend image does not exist yet
- secret versions do not exist yet

The current provider configuration also sets `billing_project` and `user_project_override` to avoid Identity Toolkit quota-project errors during Firebase/Auth operations.

### 7. Add secret values

```bash
echo -n "YOUR_GEMINI_API_KEY" | gcloud secrets versions add GEMINI_API_KEY --data-file=- --project=crosspilot-dev
echo -n "YOUR_BETA_CODE" | gcloud secrets versions add BETA_CODE --data-file=- --project=crosspilot-dev
```

### 8. Build and push the backend image

```bash
export PROJECT_ID=crosspilot-dev
export REGION=europe-west6
export REPO=crosspilot
export IMAGE_NAME=crosspilot-backend
export TAG=dev-$(git rev-parse --short HEAD)

gcloud config set project "$PROJECT_ID"
gcloud auth configure-docker ${REGION}-docker.pkg.dev
docker build --platform linux/amd64 -t ${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${IMAGE_NAME}:${TAG} ./backend
docker push ${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${IMAGE_NAME}:${TAG}
```

### 9. Enable Cloud Run and apply again

Update `terraform/environments/dev/terraform.tfvars`:

```hcl
billing_account = "YOUR_BILLING_ACCOUNT_ID"
region = "europe-west6"
domain = "crosspilot.app"

enable_cloud_run = true
backend_image = "europe-west6-docker.pkg.dev/crosspilot-dev/crosspilot/crosspilot-backend:dev-<tag>"
```

Then:

```bash
../../deploy-terraform.sh dev plan
../../deploy-terraform.sh dev apply
```

Current DEV Cloud Run settings require at least:

```hcl
cpu_limit = "1"
memory_limit = "512Mi"
```

`1 CPU` with `256Mi` is rejected by Cloud Run for this setup.

## Resources configured by Terraform

### Project configuration module
- API enablement
- service accounts
- IAM bindings
- Artifact Registry repository

### Firebase module
- Firebase project enablement
- Firestore database
- Email/password auth base config

### Secrets module
- Secret Manager containers
- IAM bindings for runtime access

### Cloud Run module
- backend service
- public invoker binding
- environment variables and secret references

## What Terraform does not do yet

- create the GCP project
- create the Firebase Web App
- enable Google auth provider in Firebase Console
- deploy Firestore rules/indexes
- build/deploy frontend hosting
- configure hosting custom domain / DNS

## After Terraform

You still need to:

1. create the Firebase Web App (Firebase CLI or Console)
2. enable Google auth (Console recommended)
3. deploy Firestore rules and indexes
4. build and deploy the frontend

Frontend deployment notes:
- use `frontend/.env.production` for DEV hosting builds because `npm run build` uses Vite production mode
- keep `VITE_FIREBASE_AUTH_DOMAIN=crosspilot-dev.firebaseapp.com` unless you also update the underlying Google OAuth redirect URIs
- `frontend/vite.config.ts` already excludes Firebase reserved `/__/` routes from the PWA navigation fallback so Google auth handlers are not intercepted by the service worker

## Useful commands

```bash
terraform fmt -recursive
terraform validate
terraform output
```

If backend config changes:

```bash
terraform init -reconfigure
```

If you ever migrate real remote state later:

```bash
terraform init -migrate-state
```
