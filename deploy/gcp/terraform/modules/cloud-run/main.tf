# Cloud Run Module
# Deploys CrossPilot backend to Cloud Run

terraform {
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

# Cloud Run service
resource "google_cloud_run_v2_service" "backend" {
  project  = var.project_id
  location = var.region
  name     = var.service_name

  lifecycle {
    precondition {
      condition     = length(trimspace(var.image)) > 0 && !can(regex(":latest$", trimspace(var.image)))
      error_message = "An explicit immutable Artifact Registry image is required for Cloud Run deployment."
    }
  }

  template {
    service_account = var.service_account_email

    # Traceability: Cloud Run v2 exposes template.labels / template.annotations on each revision.
    # Provider docs: https://registry.terraform.io/providers/hashicorp/google/latest/docs/resources/cloud_run_v2_service
    # Empty values are omitted so a plain `terraform plan` keeps working with variable defaults.
    labels = {
      for key, value in {
        "commit-sha" = var.commit_sha
      } : key => value if value != ""
    }

    annotations = {
      for key, value in {
        "deployed-by" = var.deployed_by
        "deployed-at" = var.deployed_at
      } : key => value if value != ""
    }

    containers {
      image = var.image

      env {
        name  = "FIREBASE_PROJECT_ID"
        value = var.project_id
      }

      env {
        name  = "ALLOWED_ORIGINS"
        value = var.allowed_origins
      }

      dynamic "env" {
        for_each = var.environment_variables
        content {
          name  = env.key
          value = env.value
        }
      }

      # Secret references
      dynamic "env" {
        for_each = var.secrets
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = split("/", env.value)[length(split("/", env.value)) - 1]
              version = "latest"
            }
          }
        }
      }

      resources {
        limits = {
          cpu    = var.cpu_limit
          memory = var.memory_limit
        }
        startup_cpu_boost = true
      }

      startup_probe {
        http_get {
          path = "/healthz"
        }
        initial_delay_seconds = 0
        period_seconds        = 2
        timeout_seconds       = 2
        failure_threshold     = 15
      }
    }

    scaling {
      min_instance_count = var.min_instances
      max_instance_count = var.max_instances
    }
  }

  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }
}

# Allow unauthenticated access (public API)
resource "google_cloud_run_v2_service_iam_member" "public" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.backend.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# Outputs
output "service_url" {
  value = google_cloud_run_v2_service.backend.uri
}

output "service_name" {
  value = google_cloud_run_v2_service.backend.name
}
