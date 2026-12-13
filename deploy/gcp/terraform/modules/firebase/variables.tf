variable "project_id" {
  description = "The GCP project ID"
  type        = string
}

variable "location" {
  description = "Location for Firebase resources (use region like europe-west6 for regional, or nam5/europe-west for multi-region)"
  type        = string
  default     = "europe-west6"
}

variable "domain" {
  description = "Custom domain for Firebase Hosting"
  type        = string
}