terraform {
  required_version = ">= 1.8.0"
}

variable "environment" {
  description = "Target deployment environment name."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, or prod."
  }
}

locals {
  name_prefix = "cikit-${var.environment}"
}

output "name_prefix" {
  description = "Computed resource name prefix."
  value       = local.name_prefix
}
