# CrossPilot DEV Environment

This Terraform configuration creates the development environment for CrossPilot.

## Backend State

- Bucket: `gs://crosspilot-dev-terraform-state`
- Prefix: `dev`

## Resources

- GCP Project: `crosspilot-dev`
- Firebase Project
- Cloud Run Service
- Secret Manager Secrets
- Firestore Database

## Usage

```bash
cd terraform/environments/dev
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
