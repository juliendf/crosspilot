# CrossPilot DEV Environment

terraform {
  required_version = ">= 1.5.0"

  backend "gcs" {
    bucket = "crosspilot-dev-terraform-state"
    prefix = "dev"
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
  description = "Base domain for DEV environment"
  type        = string
  default     = "crosspilot.app"
}

variable "backend_image" {
  description = "Immutable Artifact Registry image to deploy to Cloud Run"
  type        = string
  default     = ""

  validation {
    condition     = trimspace(var.backend_image) == "" || !can(regex(":latest$", trimspace(var.backend_image)))
    error_message = "backend_image must not use :latest."
  }
}

variable "enable_cloud_run" {
  description = "Set to false for initial bootstrap apply before image and secret versions exist"
  type        = bool
  default     = false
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
  project_id   = "crosspilot-dev"
  project_name = "CrossPilot Development"
  environment  = "dev"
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
  count  = var.enable_cloud_run ? 1 : 0
  source = "../../modules/cloud-run"

  project_id            = module.gcp_project.project_id
  region                = var.region
  service_name          = "crosspilot-backend"
  service_account_email = module.gcp_project.runtime_service_account_email
  image                 = var.backend_image
  commit_sha            = var.commit_sha
  deployed_by           = var.deployed_by
  deployed_at           = var.deployed_at
  allowed_origins       = "http://localhost:5173,https://${var.domain},https://crosspilot-dev.web.app,https://crosspilot-dev.firebaseapp.com,https://crosspilot.app"
  secrets = {
    GEMINI_API_KEY = module.secrets.secret_names["GEMINI_API_KEY"]
    BETA_CODE      = module.secrets.secret_names["BETA_CODE"]
  }
  environment_variables = {
    FIREBASE_PROJECT_ID = module.gcp_project.project_id
    GEMINI_MODEL        = "gemini-3.5-flash-lite"
    COMMIT_SHA          = var.commit_sha
  }
  # DEV-specific: scale to zero for cost savings and cap instances explicitly
  # so an abusive traffic spike cannot fan out to the module default of 10.
  min_instances = 0
  max_instances = 3
  cpu_limit     = "1"
  memory_limit  = "512Mi"

  depends_on = [module.firebase, module.secrets]
}

# Outputs
output "project_id" {
  value = module.gcp_project.project_id
}

output "backend_url" {
  value = var.enable_cloud_run ? module.cloud_run[0].service_url : ""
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
  value = var.enable_cloud_run ? module.cloud_run[0].service_name : ""
}

output "artifact_registry_url" {
  value = module.gcp_project.artifact_registry_url
}
