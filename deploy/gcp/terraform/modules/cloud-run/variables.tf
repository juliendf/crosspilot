variable "project_id" {
  description = "The GCP project ID"
  type        = string
}

variable "region" {
  description = "GCP region for Cloud Run"
  type        = string
  default     = "europe-west6"
}

variable "service_name" {
  description = "Name of the Cloud Run service"
  type        = string
  default     = "crosspilot-backend"
}

variable "service_account_email" {
  description = "Service account email for Cloud Run"
  type        = string
}

variable "image" {
  description = "Docker image URL (must be provided during deployment)"
  type        = string

  validation {
    condition     = length(trimspace(var.image)) > 0 && !can(regex(":latest$", trimspace(var.image)))
    error_message = "image must be a non-empty immutable image reference and must not use the :latest tag."
  }
}

variable "secrets" {
  description = "Map of secret names to secret resource IDs"
  type        = map(string)
  default     = {}
}

variable "environment_variables" {
  description = "Environment variables for the service"
  type        = map(string)
  default     = {}
}

variable "allowed_origins" {
  description = "Allowed CORS origins"
  type        = string
}

variable "cpu_limit" {
  description = "CPU limit for Cloud Run"
  type        = string
  default     = "1"
}

variable "memory_limit" {
  description = "Memory limit for Cloud Run"
  type        = string
  default     = "512Mi"
}

variable "min_instances" {
  description = "Minimum number of instances (0 for scale-to-zero)"
  type        = number
  default     = 0
}

variable "max_instances" {
  description = "Maximum number of instances"
  type        = number
  default     = 10
}

variable "commit_sha" {
  description = "Git SHA of the commit being deployed, used for revision traceability"
  type        = string
  default     = ""
}

variable "deployed_by" {
  description = "Identity that triggered the deployment, recorded as a revision annotation"
  type        = string
  default     = ""
}

variable "deployed_at" {
  description = "UTC timestamp of the deployment, recorded as a revision annotation"
  type        = string
  default     = ""
}
