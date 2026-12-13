variable "project_id" {
  description = "GCP project ID"
  type        = string
}

variable "runtime_service_account_email" {
  description = "Email of the Cloud Run runtime service account that needs secret access"
  type        = string
}

variable "secrets" {
  description = "Map of secret_id => description. Containers are created by Terraform; values are added manually via gcloud."
  type        = map(string)
}
