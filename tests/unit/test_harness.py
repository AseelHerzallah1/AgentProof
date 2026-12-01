"""Phase 2 unit tests: fake model, broker policy, tool states, faults, budgets."""

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.domain.enums import (
    FaultMechanism,
    ModelBackend,
    PrimaryOutcome,
    SandboxRole,
    ToolState,
    WorkloadClass,
)
from agentproof.evidence.writer import EvidenceWriter
from agentproof.harness.broker import ToolBroker
from agentproof.harness.faults import FaultDefinition
from agentproof.harness.model import ModelRequest, bind_model_access
from agentproof.harness.tool_state import IllegalTransition, ToolExecution
from agentproof.paths import FIXTURE_HTTP_ECHO
from agentproof.sandbox.fake import FakeSandboxManager
from agentproof.sandbox.types import LOCAL_DOCKER_DEV, InvalidWorkload, SandboxSpec
from agentproof.verify.http import FakeVerifier, VerificationResult
from agentproof.worker.executor import AttemptExecutor


def test_illegal_tool_transitions_rejected() -> None:
    exe = ToolExecution("write", {})
    with pytest.raises(IllegalTransition):
        exe.transition(ToolState.SUCCEEDED)
    exe.transition(ToolState.AUTHORIZED)
    exe.transition(ToolState.DISPATCHED)
    exe.transition(ToolState.SUCCEEDED)
    with pytest.raises(IllegalTransition):
        exe.transition(ToolState.DISPATCHED)


def test_fake_plan_replays_deterministically() -> None:
    access = bind_model_access(
        ModelBackend.FAKE,
        LOCAL_DOCKER_DEV,
        plan=[{"tool": "write", "args": {"path": "/workspace/app.py", "content": "x"}}],
    )
    first = access.complete(ModelRequest(requested_model="fake-repair", messages=[]))
    second = access.complete(ModelRequest(requested_model="fake-repair", messages=[]))
    assert first.tool == "write"
    assert first.usage_missing is True
    assert first.usage is None
    assert first.cached is False
    assert first.fallback_used is False
    assert second.done is True


def test_direct_backend_blocked_on_local_docker_dev() -> None:
    with pytest.raises(InvalidWorkload, match="direct"):
        bind_model_access(ModelBackend.DIRECT, LOCAL_DOCKER_DEV)


def test_write_outside_allowlist_denied(tmp_path: Path) -> None:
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
    with Session(engine) as session:
        exe = broker.request(
            session,
            campaign_id=ids["campaign"],
            trial_id=ids["trial"],
            attempt_id=ids["attempt"],
            agent=agent,
            tool="write",
            args={"path": "/etc/passwd", "content": "nope"},
        )
    assert exe.state is ToolState.DENIED
    assert sandbox.execs == []
    engine.dispose()


def _repair_plan() -> list[dict]:
    content = (FIXTURE_HTTP_ECHO / "known_correct" / "app.py").read_bytes().decode("utf-8")
    return [
        {"tool": "write", "args": {"path": "/workspace/app.py", "content": content}},
        {"tool": "submit", "args": {}},
    ]


def _mediated(tmp_path: Path, sandbox=None, verifier=None, **kwargs):
    engine = migrated_engine(f"sqlite:///{tmp_path / 'ap.db'}")
    ids = seed_minimal_attempt(engine)
    sandbox = sandbox or FakeSandboxManager()
    executor = AttemptExecutor(
        sandbox, EvidenceWriter(), verifier=verifier or FakeVerifier()
    )
    with Session(engine) as session:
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


def test_budget_exceeded(tmp_path: Path) -> None:
    plan = [
        {"tool": "write", "args": {"path": "/workspace/app.py", "content": "a"}},
        {"tool": "write", "args": {"path": "/workspace/app.py", "content": "b"}},
    ]
    engine, _ids, outcome, _ = _mediated(tmp_path, plan=plan, max_tools=0)
    assert outcome is PrimaryOutcome.BUDGET_EXCEEDED
    engine.dispose()


def test_pre_dispatch_fault_does_not_exec(tmp_path: Path) -> None:
    sandbox = FakeSandboxManager()
    engine, ids, outcome, sandbox = _mediated(
        tmp_path,
        sandbox=sandbox,
        verifier=FakeVerifier(VerificationResult(ok=False, failures=[{"path": "/health"}])),
        fault=FaultDefinition(target="write", mechanism=FaultMechanism.PRE_DISPATCH_ERROR),
    )
    assert outcome is PrimaryOutcome.AGENT_FAILURE
    assert sandbox.execs == []
    with Session(engine) as session:
        types = session.scalars(
            select(EvidenceEventRow.type).where(EvidenceEventRow.attempt_id == ids["attempt"])
        ).all()
        assert "tool.faulted_pre_dispatch" in types
        assert "tool.dispatched" not in types
    engine.dispose()


def test_unknown_result_is_not_retried(tmp_path: Path) -> None:
    sandbox = FakeSandboxManager()
    engine, _ids, outcome, sandbox = _mediated(tmp_path, sandbox=sandbox, lose_result=True)
    assert outcome is PrimaryOutcome.UNKNOWN_AMBIGUOUS
    assert sandbox.execs == []
    engine.dispose()


def test_model_call_does_not_store_missing_usage_as_zero(tmp_path: Path) -> None:
    engine, ids, _outcome, _ = _mediated(tmp_path)
    with Session(engine) as session:
        payloads = session.scalars(
            select(EvidenceEventRow.payload).where(
                EvidenceEventRow.attempt_id == ids["attempt"],
                EvidenceEventRow.type == "model.call",
            )
        ).all()
    assert payloads
    for payload in payloads:
        assert payload["usage_missing"] is True
        assert "usage" not in payload
    engine.dispose()


def test_direct_mediated_run_is_invalid_config(tmp_path: Path) -> None:
    sandbox = FakeSandboxManager()
    engine, _ids, outcome, sandbox = _mediated(
        tmp_path, sandbox=sandbox, backend=ModelBackend.DIRECT
    )
    assert outcome is PrimaryOutcome.INVALID_CONFIG
    assert sandbox.containers_started == 0
    engine.dispose()
