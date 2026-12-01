# GKE + gVisor throwaway cluster (Phase 6)

**Do not `terraform apply` without explicit approval.** This module is checked in so the cluster is reproducible; it is not provisioned by CI or the worker. The Python adapter never opens a live cluster unless a kube client is injected.

## What it creates

- **Zonal** GKE Standard cluster (`us-central1-a` default), labels `agentproof=1`, `isolation=gvisor-untrusted`
- One gVisor (GKE Sandbox) node pool, `node_count=1`, COS_CONTAINERD
- Dataplane V2 (`ADVANCED_DATAPATH`) so NetworkPolicy is available (PV-003)
- Workload Identity enabled; default runc node pool removed
- Optional billing budget alarm (`billing_account` + `budget_amount_usd`, default $20)

GKE Sandbox installs RuntimeClass `gvisor`. The Python adapter **fails closed** if that RuntimeClass is absent (no silent runc).

## Prerequisites (when approved)

1. A throwaway GCP project (prefer a project you can delete)
2. APIs: `container.googleapis.com`, `compute.googleapis.com`, `artifactregistry.googleapis.com`, `storage.googleapis.com` (plus `billingbudgets.googleapis.com` if using the budget resource)
3. Artifact Registry images pinned by **digest** (`image@sha256:…`). Tag-only images are rejected by the adapter.
4. Credentials via Application Default Credentials or `GOOGLE_APPLICATION_CREDENTIALS` (gitignored). Never commit keys. Model keys: `AGENTPROOF_MODEL_API_KEY` only (AD-018).
5. `terraform` >= 1.5, `gcloud`
6. Confirm GKE Sandbox is available in the chosen zone

## Estimated cost (order of magnitude, not a quote)

- GKE cluster management: about **$0.10/hour**
- One `e2-standard-4` node: about **$0.13–0.16/hour** plus ~100 GB boot disk
- A few hours of validation plus Artifact Registry/GCS: typically **$5–20** if destroyed the same day
- Forgotten nodes dominate cost — product kill-switch lifetime is **4 hours** (`AGENTPROOF_MAX_CLUSTER_LIFETIME_S=14400`)

Set `AGENTPROOF_SPEND_KILLSWITCH=1` to refuse further sandbox creates.

Zonal (this module) is cheaper than a regional cluster. Do not change `location` to a region without expecting ~3× node cost.

## Apply / destroy (approved sessions only)

```bash
cd infra/gke
cp terraform.tfvars.example terraform.tfvars   # edit project_id
terraform init
terraform plan
# terraform apply only after written approval
APPROVE_DESTROY=1 ./destroy.sh          # bash
# or: $env:APPROVE_DESTROY="1"; .\destroy.ps1
```

Leftover object count after destroy must be **0** (nodes, node pools, cluster, budgets you created).

## Isolation claims

Applying this module is **necessary but not sufficient** for a gVisor isolation claim. Unit tests against FakeKube are adapter contracts only. Real PV-002 / PV-003 / PV-010 measurements require a running cluster. Mocked tests do **not** establish gVisor isolation.
