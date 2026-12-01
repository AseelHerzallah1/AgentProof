# Destroy the throwaway AgentProof GKE module. Refuses unless APPROVE_DESTROY=1.
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if ($env:APPROVE_DESTROY -ne "1") {
    Write-Error "Refusing to destroy. Set APPROVE_DESTROY=1 after explicit approval."
    exit 1
}
terraform destroy -auto-approve
Write-Host "terraform destroy completed. Confirm leftover GKE/GCS objects in the project console."
