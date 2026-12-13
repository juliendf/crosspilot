# Secret Manager Module
# Creates Secret Manager secret containers and grants access to the runtime SA.
# Secret *values* are added manually via gcloud after apply.

terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

# Create one secret container per entry in var.secrets
resource "google_secret_manager_secret" "secrets" {
  for_each = var.secrets

  project   = var.project_id
  secret_id = each.key

  labels = {
    managed-by = "terraform"
  }

  replication {
    auto {}
  }
}

# Grant the runtime SA access to read all secrets
resource "google_secret_manager_secret_iam_member" "runtime_access" {
  for_each = var.secrets

  project   = var.project_id
  secret_id = google_secret_manager_secret.secrets[each.key].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${var.runtime_service_account_email}"
}
