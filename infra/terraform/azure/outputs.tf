output "resource_group" {
  value = azurerm_resource_group.this.name
}

output "registry" {
  description = "Login server for az acr build."
  value       = azurerm_container_registry.this.login_server
}

output "registry_name" {
  value = azurerm_container_registry.this.name
}

output "key_vault" {
  value = azurerm_key_vault.this.name
}

output "web_app" {
  value = azurerm_container_app.web.name
}

output "web_default_fqdn" {
  description = "Target of the CNAME record for app_domain."
  value       = azurerm_container_app.web.ingress[0].fqdn
}

output "custom_domain_verification_id" {
  description = "Value of the TXT record asuid.<app_domain> (terraform output -raw shows it)."
  value       = azurerm_container_app.web.custom_domain_verification_id
  sensitive   = true
}

output "migrate_job" {
  value = azurerm_container_app_job.migrate.name
}

output "postgres_host" {
  value = azurerm_postgresql_flexible_server.this.fqdn
}

output "postgres_server" {
  description = "Server name for az postgres flexible-server stop/start (README, Pause)."
  value       = azurerm_postgresql_flexible_server.this.name
}

output "container_app_environment" {
  value = azurerm_container_app_environment.this.name
}

output "mail_domain_id" {
  description = "Azure id of the sending domain (the deploy verifies it)."
  value       = azurerm_email_communication_service_domain.this.id
}

output "mail_verification_records" {
  description = "DNS records Azure needs to verify the sending domain (domain, SPF, DKIM, DKIM2, DMARC)."
  value       = azurerm_email_communication_service_domain.this.verification_records
}

output "gpu_job" {
  description = "Name of the serverless GPU job (empty without var.gpu)."
  value       = var.gpu ? azurerm_container_app_job.gpu[0].name : ""
}

output "modal_ball_model" {
  description = "Bucket key and SHA-256 of the ball net the Modal app holds (deploy workflow)."
  value = {
    on            = var.modal_ball
    environment   = var.modal_environment
    key           = local.modal_net
    sha256        = local.modal_net_sha256
    bucket        = var.s3_bucket_artifacts
    s3_endpoint   = var.s3_endpoint_url
    s3_access_key = var.s3_access_key
  }
}
