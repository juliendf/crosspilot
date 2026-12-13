variable "project_id" {
  description = "The existing GCP project ID"
  type        = string
}

variable "project_name" {
  description = "The display name for the existing GCP project"
  type        = string
}

variable "billing_account" {
  description = "GCP Billing Account ID already linked to the existing project"
  type        = string
}

variable "region" {
  description = "Default region for resources"
  type        = string
  default     = "europe-west6"
}

variable "environment" {
  description = "Environment label (dev or prod)"
  type        = string
}

variable "firebase_project_location" {
  description = "Location for Firebase resources"
  type        = string
  default     = "europe-west"
}
