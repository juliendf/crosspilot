# Firebase Module
# Configures Firebase services for CrossPilot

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
  }
}

# Enable Firebase for the project
resource "google_firebase_project" "firebase" {
  provider = google-beta
  project  = var.project_id
}

# Create Firestore database
resource "google_firestore_database" "database" {
  project     = var.project_id
  name        = "(default)"
  location_id = var.location
  type        = "FIRESTORE_NATIVE"

  depends_on = [google_firebase_project.firebase]
}

# Expire short-window rate-limit documents once their window has closed.
# Firestore only applies TTL to Timestamp fields; the backend writes
# `windowEnd` as a timezone-aware datetime for that reason.
resource "google_firestore_field" "rate_limit_windows_ttl" {
  project    = var.project_id
  database   = google_firestore_database.database.name
  collection = "rate_limit_windows"
  field      = "windowEnd"

  ttl_config {}

  depends_on = [google_firestore_database.database]
}

# Create Firebase Authentication configuration
resource "google_identity_platform_config" "auth" {
  provider = google-beta
  project  = var.project_id

  sign_in {
    allow_duplicate_emails = false
  }

  depends_on = [google_firebase_project.firebase]
}

# Enable email/password authentication
resource "google_identity_platform_project_default_config" "default" {
  provider = google-beta
  project  = var.project_id

  sign_in {
    email {
      enabled           = true
      password_required = true
    }
  }

  depends_on = [google_identity_platform_config.auth]
}

# Note: Custom domain verification for Firebase Hosting
# must be done manually via Firebase Console or gcloud CLI
# after the domain is verified in Google Domains

# Outputs
output "firebase_project_id" {
  value = google_firebase_project.firebase.project
}

output "firestore_database_name" {
  value = google_firestore_database.database.name
}