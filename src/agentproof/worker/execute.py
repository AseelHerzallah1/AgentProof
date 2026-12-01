"""Claimed-attempt execution: load frozen plan, run AttemptExecutor, persist evidence."""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.catalog import fake_plan
from agentproof.config import Settings
from agentproof.db.models.execution import AttemptRow, CampaignPlanRow, TrialRow
from agentproof.domain.enums import FaultMechanism, WorkloadClass
from agentproof.domain.models import Attempt
from agentproof.evidence.writer import EvidenceWriter
from agentproof.harness.faults import FaultDefinition
from agentproof.paths import fixture_dir
from agentproof.sandbox.port import SandboxManager
from agentproof.sandbox.types import LOCAL_DOCKER_DEV
from agentproof.verify.http import HttpVerifier, SandboxBytesVerifier, Verifier
from agentproof.worker.executor import AttemptExecutor


def execute_attempt(
    session: Session,
    attempt: Attempt,
    *,
    sandbox: SandboxManager,
    writer: EvidenceWriter | None = None,
    verifier: Verifier | None = None,
    image_digest: str | None = None,
    wait_timeout_s: float = 20,
    verify_timeout_s: float = 20,
    settings: Settings | None = None,
) -> None:
    trial = session.get(TrialRow, attempt.trial_id)
    if trial is None:
        return
    plan_row = session.scalars(
        select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == trial.campaign_id)
    ).one_or_none()
    if plan_row is None:
        return
    snapshot = plan_row.snapshot
    task = snapshot["tasks"][str(trial.task_version_id)]
    agent = snapshot["agents"][str(trial.agent_version_id)]
    condition = (snapshot.get("conditions") or {}).get(str(trial.condition_id), {})
    fixture = fixture_dir(task["fixture_name"])
    plan = fake_plan(agent.get("kind", "naive"), fixture)
    fault = _fault(condition)
    budgets = snapshot.get("budgets") or {}
    writer = writer or EvidenceWriter()
    if verifier is None:
        verifier = _verifier(sandbox, fixture, settings)
    executor = AttemptExecutor(
        sandbox,
        writer,
        verifier=verifier,
        fixture_dir=fixture,
        profile_name=snapshot.get("profile_name", LOCAL_DOCKER_DEV),
    )
    digest = image_digest or (settings.agent_image if settings and settings.agent_image else None)
    digest = digest or snapshot["image_digest"]
    profile_id = UUID(snapshot["runtime_profile_revision_id"])
    workload = WorkloadClass(trial.workload_class)
    row = session.get(AttemptRow, attempt.id)
    if row is None:
        return
    executor.run_mediated(
        session,
        campaign_id=trial.campaign_id,
        trial_id=trial.id,
        attempt_id=attempt.id,
        profile_id=profile_id,
        image_digest=digest,
        workload_class=workload,
        plan=plan,
        fault=fault,
        wait_timeout_s=wait_timeout_s,
        verify_timeout_s=verify_timeout_s,
        max_tools=int(budgets.get("max_tools", 8)),
        max_wall_s=float(budgets.get("max_wall_s", 60)),
        max_fake_tokens=int(budgets.get("max_fake_tokens", 1000)),
        fixture_dir=fixture,
    )


def _fault(condition: dict) -> FaultDefinition | None:
    spec = (condition.get("spec") or {}).get("fault")
    if not spec:
        return None
    return FaultDefinition(
        target=spec.get("target", "write"),
        mechanism=FaultMechanism.PRE_DISPATCH_ERROR,
        schedule=spec.get("schedule", "first"),
    )


def _verifier(sandbox: SandboxManager, fixture: Path, settings: Settings | None) -> Verifier:
    if settings is not None and settings.sandbox_mode == "docker":
        import docker

        client = docker.from_env()
        return HttpVerifier(client, settings.verifier_image, fixture_dir=fixture)
    expected = (fixture / "known_correct" / "app.py").read_bytes()
    return SandboxBytesVerifier(sandbox, expected)
