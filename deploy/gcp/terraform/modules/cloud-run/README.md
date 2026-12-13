# Cloud Run Module

This module deploys the CrossPilot backend to Cloud Run.

## Resources Created

- Cloud Run service
- Cloud Run IAM policy (allow unauthenticated access)
- Artifact Registry repository (if not exists)

## Usage

```hcl
module "cloud_run" {
  source = "../modules/cloud-run"

  project_id          = "crosspilot-prod"
  region              = "europe-west6"
  service_account_email = "crosspilot-run-sa@crosspilot-prod.iam.gserviceaccount.com"
  secrets = {
    GEMINI_API_KEY = "projects/crosspilot-prod/secrets/GEMINI_API_KEY"
    BETA_CODE      = "projects/crosspilot-prod/secrets/BETA_CODE"
  }
}
```