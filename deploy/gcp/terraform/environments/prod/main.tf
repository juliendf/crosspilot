# CrossPilot PROD Environment

terraform {
  required_version = ">= 1.5.0"

  backend "gcs" {
    bucket = "crosspilot-prod-terraform-state"
    prefix = "prod"
  }

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
    google-beta = {
      source  = "hashicorp/google-beta"
      version = "~> 5.0"
    }
  }
}

# Provider configuration
provider "google" {
  project               = local.project_id
  region                = var.region
  billing_project       = local.project_id
  user_project_override = true
}

provider "google-beta" {
  project               = local.project_id
  region                = var.region
  billing_project       = local.project_id
  user_project_override = true
}

# Variables
variable "billing_account" {
  description = "GCP Billing Account ID"
  type        = string
}

variable "region" {
  description = "GCP region"
  type        = string
  default     = "europe-west6"
}

variable "domain" {
  description = "Base domain for PROD environment"
  type        = string
  default     = "crosspilot.app"
}

variable "backend_image" {
  description = "Immutable Artifact Registry image to deploy to Cloud Run"
  type        = string

  validation {
    condition     = length(trimspace(var.backend_image)) > 0 && !can(regex(":latest$", trimspace(var.backend_image)))
    error_message = "backend_image must be set to a non-empty immutable image reference and must not use :latest."
  }
}

variable "commit_sha" {
  description = "Git SHA of the commit being deployed (set by scripts/deploy.sh)"
  type        = string
  default     = ""
}

variable "deployed_by" {
  description = "Identity that triggered the deployment (set by scripts/deploy.sh)"
  type        = string
  default     = ""
}

variable "deployed_at" {
  description = "UTC deployment timestamp (set by scripts/deploy.sh)"
  type        = string
  default     = ""
}

# Local values
locals {
  project_id   = "crosspilot-prod"
  project_name = "CrossPilot Production"
  environment  = "prod"
}

# GCP Project Module
module "gcp_project" {
  source = "../../modules/gcp-project"

  project_id      = local.project_id
  project_name    = local.project_name
  billing_account = var.billing_account
  region          = var.region
  environment     = local.environment
}

# Firebase Module
module "firebase" {
  source = "../../modules/firebase"

  project_id = module.gcp_project.project_id
  location   = var.region
  domain     = var.domain

  depends_on = [module.gcp_project]
}

# Secrets Module
module "secrets" {
  source = "../../modules/secrets"

  project_id                    = module.gcp_project.project_id
  runtime_service_account_email = module.gcp_project.runtime_service_account_email
  secrets = {
    GEMINI_API_KEY = "Google Gemini API key for workout generation"
    BETA_CODE      = "Beta access code for user registration"
  }

  depends_on = [module.gcp_project]
}

# Cloud Run Module
module "cloud_run" {
  source = "../../modules/cloud-run"

  project_id            = module.gcp_project.project_id
  region                = var.region
  service_name          = "crosspilot-backend"
  service_account_email = module.gcp_project.runtime_service_account_email
  image                 = var.backend_image
  commit_sha            = var.commit_sha
  deployed_by           = var.deployed_by
  deployed_at           = var.deployed_at
  allowed_origins       = "https://${var.domain}"
  secrets = {
    GEMINI_API_KEY = module.secrets.secret_names["GEMINI_API_KEY"]
    BETA_CODE      = module.secrets.secret_names["BETA_CODE"]
  }
  environment_variables = {
    FIREBASE_PROJECT_ID = module.gcp_project.project_id
    COMMIT_SHA          = var.commit_sha
  }
  # PROD-specific: higher resources, min instances for availability
  min_instances = 1
  cpu_limit     = "1"
  memory_limit  = "512Mi"
  max_instances = 10

  depends_on = [module.firebase, module.secrets]
}

# Outputs
output "project_id" {
  value = module.gcp_project.project_id
}

output "backend_url" {
  value = module.cloud_run.service_url
}

output "frontend_domain" {
  value = var.domain
}

output "runtime_service_account" {
  value = module.gcp_project.runtime_service_account_email
}

output "deployer_service_account" {
  value = module.gcp_project.deployer_service_account_email
}

output "region" {
  value = var.region
}

output "cloud_run_service_name" {
  value = module.cloud_run.service_name
}

output "artifact_registry_url" {
  value = module.gcp_project.artifact_registry_url
}
