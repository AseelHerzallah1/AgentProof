"""Phase 1 exit-gate demo against real Docker. Must not be mocked."""

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import PrimaryOutcome, WorkloadClass
from agentproof.evidence.writer import EvidenceWriter
from agentproof.sandbox.docker_dev import LocalDockerDevSandbox
from agentproof.verify.http import HttpVerifier
from agentproof.worker.executor import AttemptExecutor


def _execute(tmp_path, docker_client, agent_image, verifier_image, *, tree: str, workload):
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    ids = seed_minimal_attempt(engine)
    sandbox = LocalDockerDevSandbox(docker_client)
    verifier = HttpVerifier(docker_client, verifier_image)
    executor = AttemptExecutor(sandbox, EvidenceWriter(), verifier=verifier)
    with Session(engine) as session:
        session.get(AttemptRow, ids["attempt"]).workload_class = workload.value
        session.commit()
        outcome = executor.run_fixture(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            profile_id=ids["profile"],
            image_digest=agent_image,
            tree=tree,
            workload_class=workload,
            wait_timeout_s=15,
            verify_timeout_s=20,
        )
    return engine, ids, outcome


def test_known_correct_passes_and_cleans_containers(
    tmp_path, docker_client, agent_image, verifier_image
) -> None:
    engine, ids, outcome = _execute(
        tmp_path,
        docker_client,
        agent_image,
        verifier_image,
        tree="known_correct",
        workload=WorkloadClass.TRUSTED_FIXTURE,
    )
    assert outcome is PrimaryOutcome.SUCCESS
    leftovers = docker_client.containers.list(
        all=True, filters={"name": f"ap-{ids['attempt']}"}
    )
    assert leftovers == []
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        assert row is not None
        assert row.state == "cleaned"
        assert row.primary_outcome == "success"
        events = session.scalars(
            select(EvidenceEventRow)
            .where(EvidenceEventRow.attempt_id == ids["attempt"])
            .order_by(EvidenceEventRow.seq)
        ).all()
        types = [e.type for e in events]
        assert "verify.request" in types
        assert "verify.result" in types
        req = next(e for e in events if e.type == "verify.request")
        res = next(e for e in events if e.type == "verify.result")
        assert str(req.id) in (res.causal_event_ids or [])
    engine.dispose()


def test_known_incorrect_fails_verification(
    tmp_path, docker_client, agent_image, verifier_image
) -> None:
    engine, ids, outcome = _execute(
        tmp_path,
        docker_client,
        agent_image,
        verifier_image,
        tree="known_incorrect",
        workload=WorkloadClass.TRUSTED_FIXTURE,
    )
    assert outcome is PrimaryOutcome.AGENT_FAILURE
    with Session(engine) as session:
        assert session.get(AttemptRow, ids["attempt"]).primary_outcome == "agent_failure"
    engine.dispose()


def test_untrusted_rejected_without_running(
    tmp_path, docker_client, agent_image, verifier_image
) -> None:
    engine, ids, outcome = _execute(
        tmp_path,
        docker_client,
        agent_image,
        verifier_image,
        tree="known_correct",
        workload=WorkloadClass.UNTRUSTED_AGENT,
    )
    assert outcome is PrimaryOutcome.INVALID_CONFIG
    names = [c.name for c in docker_client.containers.list(all=True)]
    assert f"ap-{ids['attempt']}-agent" not in names
    assert f"ap-{ids['attempt']}-candidate" not in names
    engine.dispose()


def test_hung_candidate_is_killed(
    tmp_path, docker_client, agent_image, verifier_image
) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    ids = seed_minimal_attempt(engine)
    sandbox = LocalDockerDevSandbox(docker_client)
    verifier = HttpVerifier(docker_client, verifier_image)
    executor = AttemptExecutor(sandbox, EvidenceWriter(), verifier=verifier)
    with Session(engine) as session:
        outcome = executor.run_fixture(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            profile_id=ids["profile"],
            image_digest=agent_image,
            tree="hung",
            workload_class=WorkloadClass.TRUSTED_FIXTURE,
            wait_timeout_s=4,
            verify_timeout_s=5,
        )
    assert outcome is PrimaryOutcome.INFRASTRUCTURE_ERROR
    leftovers = docker_client.containers.list(
        all=True, filters={"name": f"ap-{ids['attempt']}"}
    )
    assert leftovers == []
    engine.dispose()
