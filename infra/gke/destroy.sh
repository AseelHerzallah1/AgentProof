#!/usr/bin/env bash
# Destroy the throwaway AgentProof GKE module. Refuses unless APPROVE_DESTROY=1.
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${APPROVE_DESTROY:-}" != "1" ]]; then
  echo "Refusing to destroy. Set APPROVE_DESTROY=1 after explicit approval." >&2
  exit 1
fi
terraform destroy -auto-approve
echo "terraform destroy completed. Confirm leftover GKE/GCS objects in the project console."
