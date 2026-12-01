"""P6 isolation/adapter contracts. FakeKube is not a gVisor isolation claim."""

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.campaign.seed import gvisor_runtime_profile
from agentproof.cloud.spend import SpendGuard
from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow
from agentproof.db.models.versions import RuntimeProfileRevisionRow
from agentproof.domain.enums import PrimaryOutcome, SandboxRole, WorkloadClass
from agentproof.evidence.writer import EvidenceWriter
from agentproof.paths import FIXTURE_HTTP_ECHO
from agentproof.sandbox.gke import FakeKube, GkeGvisorSandbox, pod_manifest
from agentproof.sandbox.profiles import (
    GVISOR_ISOLATION,
    GVISOR_RUNTIME_CLASS,
    enforce_profile,
)
from agentproof.sandbox.types import GKE_GVISOR, LOCAL_DOCKER_DEV, InvalidWorkload, SandboxSpec
from agentproof.verify.http import SandboxBytesVerifier
from agentproof.worker.executor import AttemptExecutor
from agentproof.worker.gke_sweep import sweep_gke_orphans

DIGEST = "sha256:" + "ab" * 32


def _spec(**kwargs) -> SandboxSpec:
    values = dict(
        attempt_id=uuid4(),
        role=SandboxRole.AGENT,
        image_digest=DIGEST,
        workload_class=WorkloadClass.TRUSTED_FIXTURE,
        profile=GKE_GVISOR,
        runtime_class=GVISOR_RUNTIME_CLASS,
        isolation_class=GVISOR_ISOLATION,
    )
    values.update(kwargs)
    return SandboxSpec(**values)


def test_untrusted_on_local_docker_dev_rejected() -> None:
    with pytest.raises(InvalidWorkload, match="local-docker-dev"):
        enforce_profile(
            _spec(profile=LOCAL_DOCKER_DEV, workload_class=WorkloadClass.UNTRUSTED_AGENT),
            runtime_class=None,
        )


def test_untrusted_without_gvisor_runtimeclass_rejected() -> None:
    sandbox = GkeGvisorSandbox(FakeKube(runtime_classes=set()))
    with pytest.raises(InvalidWorkload, match="RuntimeClass"):
        sandbox.create(_spec(workload_class=WorkloadClass.UNTRUSTED_AGENT))


def test_untrusted_runc_rejected() -> None:
    sandbox = GkeGvisorSandbox(FakeKube())
    with pytest.raises(InvalidWorkload, match="runc"):
        sandbox.create(
            _spec(
                workload_class=WorkloadClass.UNTRUSTED_AGENT,
                runtime_class="runc",
                isolation_class="runc-benchmark",
            )
        )


def test_untrusted_with_gvisor_is_accepted_by_adapter_only() -> None:
    """Adapter contract: workload class is allowed. Not a gVisor isolation proof."""
    sandbox = GkeGvisorSandbox(FakeKube())
    handle = sandbox.create(_spec(workload_class=WorkloadClass.UNTRUSTED_AGENT))
    assert "gvisor" == sandbox.kube.pods[handle.container_name]["spec"]["runtimeClassName"]
    assert sandbox.destroy(handle) == "succeeded"


def test_tag_only_image_rejected() -> None:
    sandbox = GkeGvisorSandbox(FakeKube())
    with pytest.raises(InvalidWorkload, match="digest"):
        sandbox.create(_spec(image_digest="python:3.11"))


def test_pod_spec_is_unprivileged_and_selects_gvisor() -> None:
    spec = _spec()
    manifest = pod_manifest(spec, namespace="agentproof", runtime_class=GVISOR_RUNTIME_CLASS)
    assert manifest["spec"]["runtimeClassName"] == "gvisor"
    assert manifest["spec"]["automountServiceAccountToken"] is False
    assert manifest["spec"]["hostNetwork"] is False
    assert manifest["spec"]["hostPID"] is False
    assert manifest["spec"]["hostIPC"] is False
    ctx = manifest["spec"]["containers"][0]["securityContext"]
    assert ctx["privileged"] is False
    assert ctx["allowPrivilegeEscalation"] is False
    assert ctx["runAsNonRoot"] is True
    assert str(spec.attempt_id) in manifest["metadata"]["name"]


def test_candidate_has_no_egress_and_verifier_ingress() -> None:
    kube = FakeKube()
    sandbox = GkeGvisorSandbox(kube)
    handle = sandbox.create(_spec(role=SandboxRole.CANDIDATE))
    policy = kube.policies[f"np-{handle.attempt_id}-cand"]
    assert policy["spec"]["egress"] == []
    from_role = policy["spec"]["ingress"][0]["from"][0]["podSelector"]["matchLabels"]["role"]
    assert from_role == "verifier"
    assert policy["spec"]["ingress"][0]["ports"][0]["port"] == 8000
    assert sandbox.probe_egress(handle) is False


def test_kill_switch_blocks_create() -> None:
    sandbox = GkeGvisorSandbox(FakeKube(), spend_guard=SpendGuard(kill_switch=True))
    with pytest.raises(InvalidWorkload, match="kill-switch"):
        sandbox.create(_spec())


def test_lifetime_exceeded_blocks_create() -> None:
    sandbox = GkeGvisorSandbox(
        FakeKube(), spend_guard=SpendGuard(started_at=0, max_lifetime_s=1)
    )
    with pytest.raises(InvalidWorkload, match="lifetime"):
        sandbox.create(_spec())


def test_idempotent_create_and_destroy() -> None:
    kube = FakeKube()
    sandbox = GkeGvisorSandbox(kube)
    spec = _spec()
    first = sandbox.create(spec)
    second = sandbox.create(spec)
    assert first.resource_id == second.resource_id
    assert sandbox.destroy(first) == "succeeded"
    assert sandbox.destroy(first) == "succeeded"
    assert sandbox.status(first) == "missing"


def test_gke_adapter_fixture_path_is_not_an_isolation_claim(tmp_path) -> None:
    """Same executor outcomes as fake sandbox. Not a gVisor isolation proof."""
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    kube = FakeKube()
    sandbox = GkeGvisorSandbox(kube)
    expected = (FIXTURE_HTTP_ECHO / "known_correct" / "app.py").read_bytes()
    executor = AttemptExecutor(
        sandbox,
        EvidenceWriter(),
        verifier=SandboxBytesVerifier(sandbox, expected),
        fixture_dir=FIXTURE_HTTP_ECHO,
        profile_name=GKE_GVISOR,
    )
    plan = [
        {
            "tool": "write",
            "args": {
                "path": "/workspace/app.py",
                "content": expected.decode("utf-8"),
            },
        },
        {"tool": "submit", "args": {}},
    ]
    with Session(engine) as session:
        outcome = executor.run_mediated(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            profile_id=ids["profile"],
            image_digest=DIGEST,
            workload_class=WorkloadClass.TRUSTED_FIXTURE,
            plan=plan,
        )
        events = session.scalars(
            select(EvidenceEventRow).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        created = next(e for e in events if e.type == "sandbox.created")
        assert created.payload["profile"] == GKE_GVISOR
    assert outcome is PrimaryOutcome.SUCCESS
    leftovers = kube.list_pods()
    assert leftovers == []
    engine.dispose()


def test_gke_sweeper_removes_orphan(tmp_path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    kube = FakeKube()
    sandbox = GkeGvisorSandbox(kube)
    spec = _spec(attempt_id=ids["attempt"], role=SandboxRole.CANDIDATE)
    sandbox.create(spec)
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        assert row is not None
        row.state = "cleaned"
        row.primary_outcome = "success"
        session.commit()
        results = sweep_gke_orphans(kube, session)
    assert any(item["removed"] for item in results)
    assert kube.list_pods() == []
    assert kube.policies == {}
    engine.dispose()


def test_runtime_profile_revision_wires_gvisor(tmp_path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    with Session(engine) as session:
        row = gvisor_runtime_profile()
        session.add(row)
        session.commit()
        loaded = session.get(RuntimeProfileRevisionRow, row.id)
        assert loaded is not None
        assert loaded.name == "gke-containerd-gvisor"
        assert loaded.isolation_class == "gvisor-untrusted"
        assert loaded.runtime_class == "gvisor"
    engine.dispose()


def test_worker_refuses_implicit_gke_cluster() -> None:
    from agentproof.config import Settings
    from agentproof.worker.run import _sandbox

    with pytest.raises(InvalidWorkload, match="implicit GKE"):
        _sandbox(Settings(sandbox_mode="gke", api_key="x"))
