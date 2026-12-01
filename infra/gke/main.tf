# Throwaway zonal GKE Standard cluster with a gVisor (GKE Sandbox) node pool.
# Do not terraform apply without explicit approval. Bounded: 1 node, 4h target lifetime.

resource "google_container_cluster" "agentproof" {
  name                = var.cluster_name
  location            = var.zone
  deletion_protection = false
  initial_node_count  = 1
  remove_default_node_pool = true
  datapath_provider   = "ADVANCED_DATAPATH"

  release_channel {
    channel = "REGULAR"
  }

  ip_allocation_policy {}

  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  resource_labels = {
    agentproof = "1"
    isolation  = "gvisor-untrusted"
  }
}

resource "google_container_node_pool" "gvisor" {
  name     = "gvisor"
  cluster  = google_container_cluster.agentproof.name
  location = var.zone
  node_count = var.node_count

  node_config {
    machine_type = var.node_machine_type
    image_type   = "COS_CONTAINERD"
    labels = {
      agentproof = "1"
      isolation  = "gvisor-untrusted"
    }
    metadata = {
      disable-legacy-endpoints = "true"
    }
    workload_metadata_config {
      mode = "GKE_METADATA"
    }
    sandbox_config {
      sandbox_type = "gvisor"
    }
    oauth_scopes = [
      "https://www.googleapis.com/auth/logging.write",
      "https://www.googleapis.com/auth/monitoring",
    ]
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }
}

resource "google_billing_budget" "agentproof" {
  count           = var.billing_account == "" ? 0 : 1
  provider        = google-beta
  billing_account = var.billing_account
  display_name    = "agentproof-gke-cap"

  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.budget_amount_usd)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 1.0
  }
}
