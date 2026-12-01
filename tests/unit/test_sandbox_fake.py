"""Task 1.3/1.4/1.5: fake adapter, idempotent create, safe double destroy, untrusted refuse."""

from uuid import uuid4

import pytest

from agentproof.domain.enums import SandboxRole, WorkloadClass
from agentproof.sandbox.fake import FakeSandboxManager
from agentproof.sandbox.types import GKE_GVISOR, InvalidWorkload, SandboxSpec


def _spec(
    role: SandboxRole = SandboxRole.AGENT,
    workload=WorkloadClass.TRUSTED_FIXTURE,
) -> SandboxSpec:
    return SandboxSpec(
        attempt_id=uuid4(),
        role=role,
        image_digest="sha256:test",
        workload_class=workload,
    )


def test_create_is_idempotent_for_same_id() -> None:
    mgr = FakeSandboxManager()
    spec = _spec()
    first = mgr.create(spec)
    second = mgr.create(spec)
    assert first.resource_id == second.resource_id
    assert mgr.containers_started == 1


def test_destroy_is_safe_twice() -> None:
    mgr = FakeSandboxManager()
    handle = mgr.create(_spec())
    assert mgr.destroy(handle) == "succeeded"
    assert mgr.destroy(handle) == "succeeded"


def test_untrusted_agent_is_rejected() -> None:
    mgr = FakeSandboxManager()
    with pytest.raises(InvalidWorkload):
        mgr.create(_spec(workload=WorkloadClass.UNTRUSTED_AGENT))
    assert mgr.containers_started == 0


def test_fake_sandbox_is_not_gke_gvisor() -> None:
    mgr = FakeSandboxManager()
    spec = SandboxSpec(
        attempt_id=uuid4(),
        role=SandboxRole.AGENT,
        image_digest="sha256:test",
        workload_class=WorkloadClass.TRUSTED_FIXTURE,
        profile=GKE_GVISOR,
    )
    with pytest.raises(InvalidWorkload, match="gke-containerd-gvisor"):
        mgr.create(spec)
