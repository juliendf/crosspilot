# GCP Project Module

This module configures an existing GCP project for CrossPilot.

## Resources Created

- API enablement (Cloud Run, Firebase, Secret Manager, etc.)
- Service accounts
- IAM bindings

## Usage

```hcl
module "gcp_project" {
  source = "../modules/gcp-project"

  project_id    = "crosspilot-prod"
  project_name  = "CrossPilot Production"
  billing_account = var.billing_account
}
```
