output "cluster_name" {
  value = google_container_cluster.agentproof.name
}

output "location" {
  value = var.zone
}

output "gvisor_node_pool" {
  value = google_container_node_pool.gvisor.name
}

output "runtime_class" {
  value       = "gvisor"
  description = "GKE Sandbox installs RuntimeClass gvisor. The adapter fails closed if it is missing."
}

output "max_cluster_lifetime_hours" {
  value = var.max_cluster_lifetime_hours
}

output "destroy_hint" {
  value = "From infra/gke: APPROVE_DESTROY=1 ./destroy.sh  (only after an approved apply)"
}
