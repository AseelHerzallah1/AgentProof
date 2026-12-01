"""Task 1.5/1.9/1.10/1.11: fixture executor with fake sandbox (no Docker)."""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import PrimaryOutcome, WorkloadClass
from agentproof.evidence.writer import EvidenceWriter
from agentproof.sandbox.fake import FakeSandboxManager
from agentproof.verify.http import FakeVerifier, VerificationResult
from agentproof.worker.executor import AttemptExecutor


def _run(tmp_path: Path, *, tree: str, workload, sandbox=None, verifier=None):
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    sandbox = sandbox or FakeSandboxManager()
    writer = EvidenceWriter()
    executor = AttemptExecutor(sandbox, writer, verifier=verifier or FakeVerifier())
    with Session(engine) as session:
        session.get(AttemptRow, ids["attempt"]).workload_class = workload.value
        session.commit()
        outcome = executor.run_fixture(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            profile_id=ids["profile"],
            image_digest="sha256:test",
            tree=tree,
            workload_class=workload,
        )
    return engine, ids, outcome, sandbox


def test_untrusted_fixture_is_invalid_config_without_containers(tmp_path: Path) -> None:
    sandbox = FakeSandboxManager()
    engine, ids, outcome, _ = _run(
        tmp_path,
        tree="known_correct",
        workload=WorkloadClass.UNTRUSTED_AGENT,
        sandbox=sandbox,
    )
    assert outcome is PrimaryOutcome.INVALID_CONFIG
    assert sandbox.containers_started == 0
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        assert row is not None
        assert row.state == "cleaned"
        assert row.primary_outcome == "invalid_config"
    engine.dispose()


def test_known_correct_fake_verify_success(tmp_path: Path) -> None:
    engine, ids, outcome, _ = _run(
        tmp_path, tree="known_correct", workload=WorkloadClass.TRUSTED_FIXTURE
    )
    assert outcome is PrimaryOutcome.SUCCESS
    with Session(engine) as session:
        events = session.scalars(
            select(EvidenceEventRow)
            .where(EvidenceEventRow.attempt_id == ids["attempt"])
            .order_by(EvidenceEventRow.seq)
        ).all()
        types = [e.type for e in events]
        assert types[0] == "sandbox.created"
        assert "verify.request" in types
        assert "verify.result" in types
        req = next(e for e in events if e.type == "verify.request")
        res = next(e for e in events if e.type == "verify.result")
        assert res.seq > req.seq
        assert str(req.id) in (res.causal_event_ids or [])
    engine.dispose()


def test_known_incorrect_fake_verify_agent_failure(tmp_path: Path) -> None:
    verifier = FakeVerifier(VerificationResult(ok=False, failures=[{"path": "/echo"}]))
    _engine, _ids, outcome, _ = _run(
        tmp_path,
        tree="known_incorrect",
        workload=WorkloadClass.TRUSTED_FIXTURE,
        verifier=verifier,
    )
    assert outcome is PrimaryOutcome.AGENT_FAILURE
    _engine.dispose()


def test_hung_candidate_is_infrastructure_error(tmp_path: Path) -> None:
    sandbox = FakeSandboxManager()
    sandbox.ready_hang = True
    engine, ids, outcome, _ = _run(
        tmp_path,
        tree="hung",
        workload=WorkloadClass.TRUSTED_FIXTURE,
        sandbox=sandbox,
    )
    assert outcome is PrimaryOutcome.INFRASTRUCTURE_ERROR
    with Session(engine) as session:
        assert session.get(AttemptRow, ids["attempt"]).state == "cleaned"
    engine.dispose()


def test_cleanup_failure_is_recorded(tmp_path: Path) -> None:
    sandbox = FakeSandboxManager()
    sandbox.destroy_fail = True
    engine, ids, outcome, _ = _run(
        tmp_path,
        tree="known_correct",
        workload=WorkloadClass.TRUSTED_FIXTURE,
        sandbox=sandbox,
    )
    assert outcome is PrimaryOutcome.SUCCESS
    with Session(engine) as session:
        types = session.scalars(
            select(EvidenceEventRow.type).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        assert "sandbox.cleanup_failed" in types
    engine.dispose()
