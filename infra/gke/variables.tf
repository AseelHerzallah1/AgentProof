variable "project_id" {
  type        = string
  description = "Throwaway GCP project. Do not apply without explicit approval."
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "zone" {
  type        = string
  default     = "us-central1-a"
  description = "Zonal cluster (cheaper than regional). Must support GKE Sandbox."
}

variable "cluster_name" {
  type    = string
  default = "agentproof-sandbox"
}

variable "node_machine_type" {
  type    = string
  default = "e2-standard-4"
}

variable "node_count" {
  type    = number
  default = 1
}

variable "max_cluster_lifetime_hours" {
  type    = number
  default = 4
}

variable "billing_account" {
  type        = string
  default     = ""
  description = "Optional billing account for a budget alarm. Empty skips the alarm."
}

variable "budget_amount_usd" {
  type    = number
  default = 20
}
