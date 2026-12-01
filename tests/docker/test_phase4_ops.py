"""Phase 4 cancel, recover, and sweeper against real Docker."""

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import AttemptState, FactProvenance, PrimaryOutcome, WorkloadClass
from agentproof.evidence.models import EvidenceEventDraft
from agentproof.evidence.writer import EvidenceWriter
from agentproof.sandbox.docker_dev import LocalDockerDevSandbox
from agentproof.sandbox.types import SandboxRole, SandboxSpec, container_name
from agentproof.verify.http import FakeVerifier
from agentproof.worker.coordinator import PostgresCoordinator
from agentproof.worker.executor import AttemptExecutor
from agentproof.worker.sweeper import sweep_orphans


def test_cancel_before_dispatch_leaves_no_containers(
    tmp_path, docker_client, agent_image
) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    sandbox = LocalDockerDevSandbox(docker_client)
    executor = AttemptExecutor(sandbox, EvidenceWriter(), verifier=FakeVerifier())
    with Session(engine) as session:
        session.get(AttemptRow, ids["attempt"]).cancel_requested = 1
        session.commit()
        outcome = executor.run_mediated(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            profile_id=ids["profile"],
            image_digest=agent_image,
            workload_class=WorkloadClass.TRUSTED_FIXTURE,
            plan=[{"tool": "write", "args": {"path": "/workspace/app.py", "content": "x"}}],
        )
    assert outcome is PrimaryOutcome.CANCELLED
    leftovers = docker_client.containers.list(
        all=True, filters={"name": f"ap-{ids['attempt']}"}
    )
    assert leftovers == []
    engine.dispose()


def test_sweeper_removes_injected_orphan(tmp_path, docker_client, agent_image) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    with Session(engine) as session:
        session.get(AttemptRow, ids["attempt"]).state = AttemptState.CLEANED.value
        session.get(AttemptRow, ids["attempt"]).primary_outcome = PrimaryOutcome.SUCCESS.value
        session.commit()
    name = container_name(ids["attempt"], SandboxRole.AGENT)
    docker_client.containers.create(
        image=agent_image,
        name=name,
        command=["sleep", "infinity"],
        labels={"agentproof": "1"},
        detach=True,
    )
    with Session(engine) as session:
        results = sweep_orphans(docker_client, session)
    assert any(item["name"] == name and item["removed"] for item in results)
    leftovers = docker_client.containers.list(all=True, filters={"name": name})
    assert leftovers == []
    engine.dispose()


def test_recover_after_dispatch_uses_docker_destroy(
    tmp_path, docker_client, agent_image
) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    sandbox = LocalDockerDevSandbox(docker_client)
    spec = SandboxSpec(
        attempt_id=ids["attempt"],
        role=SandboxRole.AGENT,
        image_digest=agent_image,
        workload_class=WorkloadClass.TRUSTED_FIXTURE,
    )
    handle = sandbox.create(spec)
    sandbox.wait_ready(handle, timeout_s=10)
    writer = EvidenceWriter()
    with Session(engine) as session:
        session.get(AttemptRow, ids["attempt"]).state = AttemptState.AGENT_RUNNING.value
        session.commit()
        writer.append(
            session,
            EvidenceEventDraft(
                type="tool.dispatched",
                source="broker",
                campaign_id=ids["campaign"],
                trial_id=ids["trial"],
                attempt_id=ids["attempt"],
                provenance=FactProvenance.OBSERVED,
                payload={"tool": "write"},
            ),
        )
        recovered = PostgresCoordinator().recover(
            session, writer=writer, sandbox=sandbox
        )
    assert recovered == 1
    leftovers = docker_client.containers.list(
        all=True, filters={"name": f"ap-{ids['attempt']}"}
    )
    assert leftovers == []
    with Session(engine) as session:
        crashed = session.get(AttemptRow, ids["attempt"])
        assert crashed.primary_outcome == PrimaryOutcome.UNKNOWN_AMBIGUOUS.value
        types = session.scalars(
            select(EvidenceEventRow.type).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        assert "tool.unknown" in types
    engine.dispose()
