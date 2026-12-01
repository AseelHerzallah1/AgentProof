"""Phase 4: cancel, exclusive finalize, recover, budgets, concurrency."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import (
    AttemptState,
    FactProvenance,
    FaultMechanism,
    PrimaryOutcome,
    SandboxRole,
    WorkloadClass,
)
from agentproof.evidence.models import EvidenceEventDraft
from agentproof.evidence.writer import EvidenceWriter
from agentproof.harness.broker import ToolBroker
from agentproof.harness.faults import FaultDefinition
from agentproof.paths import FIXTURE_HTTP_ECHO
from agentproof.sandbox.fake import FakeSandboxManager
from agentproof.sandbox.types import SandboxSpec
from agentproof.verify.http import FakeVerifier
from agentproof.worker.coordinator import PostgresCoordinator
from agentproof.worker.executor import AttemptExecutor
from agentproof.worker.records import finalize_attempt


def _repair_plan() -> list[dict]:
    content = (FIXTURE_HTTP_ECHO / "known_correct" / "app.py").read_bytes().decode("utf-8")
    return [
        {"tool": "write", "args": {"path": "/workspace/app.py", "content": content}},
        {"tool": "submit", "args": {}},
    ]


def _retry_plan() -> list[dict]:
    write = _repair_plan()[0]
    return [write, dict(write), _repair_plan()[1]]


def _mediated(tmp_path: Path, sandbox=None, verifier=None, **kwargs):
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    sandbox = sandbox or FakeSandboxManager()
    executor = AttemptExecutor(
        sandbox, EvidenceWriter(), verifier=verifier or FakeVerifier()
    )
    with Session(engine) as session:
        if kwargs.pop("cancel", False):
            session.get(AttemptRow, ids["attempt"]).cancel_requested = 1
            session.commit()
        outcome = executor.run_mediated(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            profile_id=ids["profile"],
            image_digest="sha256:test",
            workload_class=WorkloadClass.TRUSTED_FIXTURE,
            plan=kwargs.pop("plan", None) or _repair_plan(),
            **kwargs,
        )
    return engine, ids, outcome, sandbox


def test_cancel_before_dispatch_skips_exec(tmp_path: Path) -> None:
    sandbox = FakeSandboxManager()
    engine, ids, outcome, sandbox = _mediated(tmp_path, sandbox=sandbox, cancel=True)
    assert outcome is PrimaryOutcome.CANCELLED
    assert sandbox.execs == []
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        assert row is not None
        assert row.primary_outcome == PrimaryOutcome.CANCELLED.value
        types = session.scalars(
            select(EvidenceEventRow.type).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        assert "tool.dispatched" not in types
    engine.dispose()


def test_cancel_after_dispatch_records_unknown(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    sandbox = FakeSandboxManager()
    agent = sandbox.create(
        SandboxSpec(
            attempt_id=ids["attempt"],
            role=SandboxRole.AGENT,
            image_digest="sha256:test",
            workload_class=WorkloadClass.TRUSTED_FIXTURE,
        )
    )
    broker = ToolBroker(sandbox, EvidenceWriter())

    def _flag() -> None:
        with Session(engine) as session:
            session.get(AttemptRow, ids["attempt"]).cancel_requested = 1
            session.commit()

    sandbox.on_copy_in = _flag
    with Session(engine) as session:
        exe = broker.request(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            agent=agent,
            tool="write",
            args={"path": "/workspace/app.py", "content": "x"},
        )
    assert exe.state.value == "unknown"
    with Session(engine) as session:
        types = session.scalars(
            select(EvidenceEventRow.type).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        assert "tool.dispatched" in types
        assert "tool.unknown" in types
    engine.dispose()


def test_exclusive_finalize_one_winner(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    factory = sessionmaker(bind=engine)
    outcomes = [PrimaryOutcome.SUCCESS, PrimaryOutcome.AGENT_FAILURE]

    def _finalize(outcome: PrimaryOutcome) -> bool:
        with factory() as session:
            return finalize_attempt(session, ids["attempt"], outcome)

    with ThreadPoolExecutor(max_workers=2) as pool:
        wins = list(pool.map(_finalize, outcomes))
    assert sum(wins) == 1
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        assert row is not None
        assert row.primary_outcome in {item.value for item in outcomes}
        assert row.state == AttemptState.FINALIZED.value
    engine.dispose()


def test_recover_unknown_and_new_attempt(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    writer = EvidenceWriter()
    with Session(engine) as session:
        row = session.get(AttemptRow, ids["attempt"])
        row.state = AttemptState.AGENT_RUNNING.value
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
        recovered = PostgresCoordinator().recover(session, writer=writer)
    assert recovered == 1
    with Session(engine) as session:
        crashed = session.get(AttemptRow, ids["attempt"])
        assert crashed is not None
        assert crashed.primary_outcome == PrimaryOutcome.UNKNOWN_AMBIGUOUS.value
        assert crashed.primary_outcome != PrimaryOutcome.SUCCESS.value
        types = session.scalars(
            select(EvidenceEventRow.type).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        assert "tool.unknown" in types
        attempts = session.scalars(
            select(AttemptRow).where(AttemptRow.trial_id == ids["trial"])
        ).all()
        assert len(attempts) == 2
        assert any(row.attempt_number == 2 and row.state == "created" for row in attempts)
    engine.dispose()


def test_claim_next_respects_concurrency(tmp_path: Path) -> None:
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    first = seed_minimal_attempt(engine)
    second = seed_minimal_attempt(engine)
    coordinator = PostgresCoordinator()
    with Session(engine) as session:
        a = coordinator.claim_next(session, max_inflight=1)
        b = coordinator.claim_next(session, max_inflight=1)
    assert a is not None
    assert b is None
    assert {first["attempt"], second["attempt"]}
    engine.dispose()


def test_wall_and_token_budgets(tmp_path: Path) -> None:
    engine, _ids, outcome, _ = _mediated(tmp_path, max_wall_s=-1)
    assert outcome is PrimaryOutcome.BUDGET_EXCEEDED
    engine.dispose()
    tok = tmp_path / "tok"
    tok.mkdir()
    engine, _ids, outcome, _ = _mediated(tok, max_fake_tokens=0, plan=_repair_plan())
    assert outcome is PrimaryOutcome.BUDGET_EXCEEDED
    engine.dispose()


def test_retry_aware_survives_first_write_fault(tmp_path: Path) -> None:
    from agentproof.verify.http import SandboxBytesVerifier

    sandbox = FakeSandboxManager()
    expected = (FIXTURE_HTTP_ECHO / "known_correct" / "app.py").read_bytes()
    engine, ids, outcome, sandbox = _mediated(
        tmp_path,
        sandbox=sandbox,
        verifier=SandboxBytesVerifier(sandbox, expected),
        plan=_retry_plan(),
        fault=FaultDefinition(target="write", mechanism=FaultMechanism.PRE_DISPATCH_ERROR),
    )
    assert outcome is PrimaryOutcome.SUCCESS
    with Session(engine) as session:
        types = session.scalars(
            select(EvidenceEventRow.type).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        assert "tool.faulted_pre_dispatch" in types
        assert "tool.dispatched" in types
    engine.dispose()

