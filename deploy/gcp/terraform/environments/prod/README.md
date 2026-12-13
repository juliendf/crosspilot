# CrossPilot PROD Environment

This Terraform configuration creates the production environment for CrossPilot.

## Backend State

- Bucket: `gs://crosspilot-prod-terraform-state`
- Prefix: `prod`

## Resources

- GCP Project: `crosspilot-prod`
- Firebase Project
- Cloud Run Service
- Secret Manager Secrets
- Firestore Database

## Usage

```bash
cd terraform/environments/prod
terraform init
terraform plan
terraform apply
```

## Variables

Copy `terraform.tfvars.example` to `terraform.tfvars` and fill in the values.

If you changed backend configuration, run:

```bash
terraform init -reconfigure
```
