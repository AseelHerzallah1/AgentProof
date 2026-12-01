"""Phase 2 exit-gate demo on real Docker: repair, pre-dispatch fault, block direct."""

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import FaultMechanism, ModelBackend, PrimaryOutcome, WorkloadClass
from agentproof.evidence.writer import EvidenceWriter
from agentproof.harness.faults import FaultDefinition
from agentproof.paths import FIXTURE_HTTP_ECHO
from agentproof.sandbox.docker_dev import LocalDockerDevSandbox
from agentproof.verify.http import HttpVerifier
from agentproof.worker.executor import AttemptExecutor


def _plan() -> list[dict]:
    content = (FIXTURE_HTTP_ECHO / "known_correct" / "app.py").read_text(encoding="utf-8")
    return [
        {"tool": "write", "args": {"path": "/workspace/app.py", "content": content}},
        {"tool": "submit", "args": {}},
    ]


def _run(tmp_path, docker_client, agent_image, verifier_image, **kwargs):
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    sandbox = LocalDockerDevSandbox(docker_client)
    executor = AttemptExecutor(
        sandbox, EvidenceWriter(), verifier=HttpVerifier(docker_client, verifier_image)
    )
    with Session(engine) as session:
        outcome = executor.run_mediated(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            profile_id=ids["profile"],
            image_digest=agent_image,
            workload_class=WorkloadClass.TRUSTED_FIXTURE,
            plan=_plan(),
            wait_timeout_s=20,
            verify_timeout_s=20,
            **kwargs,
        )
    return engine, ids, outcome


def test_fake_repair_verifies_success(
    tmp_path, docker_client, agent_image, verifier_image
) -> None:
    engine, ids, outcome = _run(tmp_path, docker_client, agent_image, verifier_image)
    assert outcome is PrimaryOutcome.SUCCESS
    leftovers = docker_client.containers.list(all=True, filters={"name": f"ap-{ids['attempt']}"})
    assert leftovers == []
    with Session(engine) as session:
        assert session.get(AttemptRow, ids["attempt"]).primary_outcome == "success"
    engine.dispose()


def test_pre_dispatch_fault_fails_verify_without_tool_exec(
    tmp_path, docker_client, agent_image, verifier_image
) -> None:
    engine, ids, outcome = _run(
        tmp_path,
        docker_client,
        agent_image,
        verifier_image,
        fault=FaultDefinition(target="write", mechanism=FaultMechanism.PRE_DISPATCH_ERROR),
    )
    assert outcome is PrimaryOutcome.AGENT_FAILURE
    with Session(engine) as session:
        types = session.scalars(
            select(EvidenceEventRow.type).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        assert "tool.faulted_pre_dispatch" in types
        assert "tool.dispatched" not in types
        assert session.get(AttemptRow, ids["attempt"]).primary_outcome == "agent_failure"
    leftovers = docker_client.containers.list(all=True, filters={"name": f"ap-{ids['attempt']}"})
    assert leftovers == []
    engine.dispose()


def test_direct_model_on_local_profile_is_rejected(
    tmp_path, docker_client, agent_image, verifier_image
) -> None:
    engine, ids, outcome = _run(
        tmp_path,
        docker_client,
        agent_image,
        verifier_image,
        backend=ModelBackend.DIRECT,
    )
    assert outcome is PrimaryOutcome.INVALID_CONFIG
    names = [c.name for c in docker_client.containers.list(all=True)]
    assert f"ap-{ids['attempt']}-agent" not in names
    engine.dispose()
