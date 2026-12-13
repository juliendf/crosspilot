output "secret_names" {
  description = "Map of secret_id => secret_id (for use in Cloud Run --set-secrets references)"
  value       = { for k, v in google_secret_manager_secret.secrets : k => v.secret_id }
}
