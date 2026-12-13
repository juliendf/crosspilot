# GCP Project Configuration Module
# Configures resources inside an existing GCP project for CrossPilot

terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
    google-beta = {
      source  = "hashicorp/google-beta"
      version = "~> 5.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }
}

data "google_project" "project" {
  project_id = var.project_id
}

# Enable required APIs
resource "google_project_service" "apis" {
  for_each = toset([
    "run.googleapis.com",
    "cloudbuild.googleapis.com",
    "firestore.googleapis.com",
    "firebase.googleapis.com",
    "firebasehosting.googleapis.com",
    "identitytoolkit.googleapis.com",
    "secretmanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "artifactregistry.googleapis.com",
    "dns.googleapis.com",
    "serviceusage.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
  ])

  project = var.project_id
  service = each.value

  disable_dependent_services = false
  disable_on_destroy         = false
}

# Create service account for Cloud Run runtime
resource "google_service_account" "cloudrun_runtime_sa" {
  project      = var.project_id
  account_id   = "crosspilot-runtime-sa"
  display_name = "CrossPilot Cloud Run Runtime Service Account"

  depends_on = [google_project_service.apis]
}

# Create service account for CI/CD deployment
resource "google_service_account" "deployer_sa" {
  project      = var.project_id
  account_id   = "crosspilot-deployer-sa"
  display_name = "CrossPilot CI/CD Deployer Service Account"

  depends_on = [google_project_service.apis]
}

# Grant Cloud Run runtime SA minimal permissions
resource "google_project_iam_member" "cloudrun_runtime_roles" {
  for_each = toset([
    "roles/datastore.user",      # Firestore read/write
    "roles/firebaseauth.viewer", # Read Firebase Auth users (admin email lookup)
  ])

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.cloudrun_runtime_sa.email}"

  depends_on = [google_project_service.apis]
}

# Grant deployer SA permissions for deployment
resource "google_project_iam_member" "deployer_roles" {
  for_each = toset([
    "roles/run.admin",               # Deploy Cloud Run services
    "roles/artifactregistry.writer", # Push container images
    "roles/firebasehosting.admin",   # Deploy to Firebase Hosting
    "roles/iam.serviceAccountUser",  # Act as runtime SA
  ])

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.deployer_sa.email}"

  depends_on = [google_project_service.apis]
}

# Create Artifact Registry repository for Docker images
resource "google_artifact_registry_repository" "docker" {
  project       = var.project_id
  location      = var.region
  repository_id = "crosspilot"
  description   = "Docker repository for CrossPilot images"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

# Outputs
output "project_id" {
  value = data.google_project.project.project_id
}

output "project_number" {
  value = data.google_project.project.number
}

output "runtime_service_account_email" {
  value = google_service_account.cloudrun_runtime_sa.email
}

output "deployer_service_account_email" {
  value = google_service_account.deployer_sa.email
}

output "artifact_registry_url" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/crosspilot"
}
