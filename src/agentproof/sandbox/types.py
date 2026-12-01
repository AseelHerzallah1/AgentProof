"""Sandbox identities and outcomes. resource_id is attempt_id + role."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from agentproof.domain.enums import SandboxRole, WorkloadClass

LOCAL_DOCKER_DEV = "local-docker-dev"
GKE_GVISOR = "gke-containerd-gvisor"


class InvalidWorkload(Exception):
    """Profile refuses this workload class (AD-006)."""


class ReadyTimeout(Exception):
    """Sandbox did not become ready within the wait bound."""


class ExportTooLarge(Exception):
    """Allowlisted export exceeded the size cap."""


class CleanupFailed(Exception):
    """Destroy was attempted and did not fully succeed."""


class SandboxSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt_id: UUID
    role: SandboxRole
    image_digest: str
    workload_class: WorkloadClass
    profile: str = LOCAL_DOCKER_DEV
    command: list[str] | None = None
    runtime_class: str | None = None
    isolation_class: str | None = None


class SandboxHandle(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    resource_id: str
    attempt_id: UUID
    role: SandboxRole
    container_name: str
    network_name: str | None = None


class ExecResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    exit_code: int
    stdout: bytes
    stderr: bytes


def resource_id(attempt_id: UUID, role: SandboxRole) -> str:
    return f"{attempt_id}-{role.value}"


def container_name(attempt_id: UUID, role: SandboxRole) -> str:
    return f"ap-{attempt_id}-{role.value}"


def network_name(attempt_id: UUID) -> str:
    return f"ap-{attempt_id}-cand"
