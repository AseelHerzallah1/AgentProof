"""Runtime profile names and fail-closed isolation checks (AD-006, P6)."""

from __future__ import annotations

from agentproof.domain.enums import WorkloadClass
from agentproof.sandbox.types import GKE_GVISOR, LOCAL_DOCKER_DEV, InvalidWorkload, SandboxSpec

GVISOR_RUNTIME_CLASS = "gvisor"
GVISOR_ISOLATION = "gvisor-untrusted"
RUNC_ISOLATION = "runc-benchmark"


def require_digest(image: str) -> None:
    digest = image.startswith("sha256:") or "@sha256:" in image
    if not digest:
        raise InvalidWorkload("tag-only image rejected; pin by digest")


def isolation_for(profile: str) -> str:
    if profile == GKE_GVISOR:
        return GVISOR_ISOLATION
    if profile == LOCAL_DOCKER_DEV:
        return "non-conforming"
    return RUNC_ISOLATION


def enforce_profile(spec: SandboxSpec, *, runtime_class: str | None) -> None:
    untrusted = spec.workload_class == WorkloadClass.UNTRUSTED_AGENT
    if spec.profile == LOCAL_DOCKER_DEV and untrusted:
        raise InvalidWorkload("local-docker-dev refuses untrusted_agent")
    if untrusted and spec.profile != GKE_GVISOR:
        raise InvalidWorkload("untrusted_agent requires gke-containerd-gvisor")
    if spec.profile == GKE_GVISOR:
        require_digest(spec.image_digest)
        if runtime_class != GVISOR_RUNTIME_CLASS:
            raise InvalidWorkload("gVisor RuntimeClass missing; no silent runc")
        if spec.isolation_class == RUNC_ISOLATION:
            raise InvalidWorkload("gke-containerd-gvisor cannot use runc-benchmark")
    if untrusted and runtime_class != GVISOR_RUNTIME_CLASS:
        raise InvalidWorkload("untrusted_agent requires RuntimeClass gvisor")
