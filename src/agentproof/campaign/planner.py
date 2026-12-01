"""Freeze resolved versions into an immutable snapshot and expand the trial matrix."""

from __future__ import annotations

from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.catalog import (
    DEFAULT_BUDGETS,
    EVIDENCE_CLASS,
    REPETITIONS,
)
from agentproof.db.models.execution import (
    AttemptRow,
    CampaignPlanRow,
    CampaignRow,
    TrialRow,
)
from agentproof.db.models.versions import (
    AgentVersionRow,
    EnvironmentVersionRow,
    RuntimeProfileRevisionRow,
    TaskVersionRow,
    VerifierVersionRow,
)
from agentproof.domain.enums import AttemptState, WorkloadClass
from agentproof.domain.ids import new_id

_NAMESPACE = UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")  # URL namespace


def freeze_plan(
    session: Session,
    *,
    campaign_id: UUID,
    task_ids: list[UUID],
    agent_ids: list[UUID],
    condition_ids: list[UUID],
    environment_id: UUID,
    profile_id: UUID,
    verifier_id: UUID,
    repetitions: int = REPETITIONS,
    budgets: dict | None = None,
    conditions: dict[str, dict] | None = None,
    extra: dict | None = None,
) -> dict:
    existing = session.scalars(
        select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == campaign_id)
    ).one_or_none()
    if existing is not None:
        return existing.snapshot
    campaign = session.get(CampaignRow, campaign_id)
    if campaign is None:
        raise LookupError(campaign_id)
    env = session.get(EnvironmentVersionRow, environment_id)
    profile = session.get(RuntimeProfileRevisionRow, profile_id)
    verifier = session.get(VerifierVersionRow, verifier_id)
    if env is None or profile is None or verifier is None:
        raise LookupError("environment, profile, or verifier missing")
    tasks: dict[str, dict] = {}
    for task_id in task_ids:
        row = session.get(TaskVersionRow, task_id)
        if row is None:
            raise LookupError(task_id)
        tasks[str(task_id)] = {
            "fixture_name": row.fixture_name,
            "objective": row.objective,
        }
    agents: dict[str, dict] = {}
    for agent_id in agent_ids:
        row = session.get(AgentVersionRow, agent_id)
        if row is None:
            raise LookupError(agent_id)
        policy = dict(row.policy_json or {})
        agents[str(agent_id)] = {
            "kind": policy.get("kind", "naive"),
            "adapter_name": row.adapter_name,
        }
    snapshot = {
        "evidence_class": EVIDENCE_CLASS,
        "kind": campaign.kind,
        "repetitions": repetitions,
        "task_version_ids": [str(item) for item in task_ids],
        "agent_version_ids": [str(item) for item in agent_ids],
        "condition_ids": [str(item) for item in condition_ids],
        "environment_version_id": str(environment_id),
        "runtime_profile_revision_id": str(profile_id),
        "verifier_version_id": str(verifier_id),
        "image_digest": env.image_digest,
        "profile_name": profile.name,
        "isolation_class": profile.isolation_class,
        "runtime_class": profile.runtime_class,
        "budgets": dict(budgets or DEFAULT_BUDGETS),
        "tasks": tasks,
        "agents": agents,
        "conditions": conditions or {},
        "workload_class": WorkloadClass.TRUSTED_FIXTURE.value,
    }
    if extra:
        snapshot.update(extra)
    snapshot["evidence_class"] = EVIDENCE_CLASS
    session.add(CampaignPlanRow(id=new_id(), campaign_id=campaign_id, snapshot=snapshot))
    session.commit()
    return snapshot


def expand_trials(session: Session, campaign_id: UUID) -> list[UUID]:
    plan = _load_plan(session, campaign_id)
    snapshot = plan.snapshot
    campaign = session.get(CampaignRow, campaign_id)
    if campaign is None:
        raise LookupError(campaign_id)
    ids: list[UUID] = []
    workload = snapshot.get("workload_class", WorkloadClass.TRUSTED_FIXTURE.value)
    for task_id in snapshot["task_version_ids"]:
        for agent_id in snapshot["agent_version_ids"]:
            for condition_id in snapshot["condition_ids"]:
                for rep in range(1, int(snapshot["repetitions"]) + 1):
                    tid = stable_trial_id(
                        campaign_id, UUID(task_id), UUID(agent_id), UUID(condition_id), rep
                    )
                    ids.append(tid)
                    if session.get(TrialRow, tid) is not None:
                        continue
                    session.add(
                        TrialRow(
                            id=tid,
                            campaign_id=campaign_id,
                            task_version_id=UUID(task_id),
                            agent_version_id=UUID(agent_id),
                            environment_version_id=UUID(snapshot["environment_version_id"]),
                            runtime_profile_revision_id=UUID(
                                snapshot["runtime_profile_revision_id"]
                            ),
                            verifier_version_id=UUID(snapshot["verifier_version_id"]),
                            repetition_index=rep,
                            workload_class=workload,
                            condition_id=UUID(condition_id),
                        )
                    )
                    session.flush()
                    session.add(
                        AttemptRow(
                            id=stable_attempt_id(tid, 1),
                            trial_id=tid,
                            attempt_number=1,
                            workload_class=workload,
                            state=AttemptState.CREATED.value,
                        )
                    )
    session.commit()
    return ids


def stable_trial_id(
    campaign_id: UUID, task_id: UUID, agent_id: UUID, condition_id: UUID, rep: int
) -> UUID:
    key = f"agentproof:trial:{campaign_id}:{task_id}:{agent_id}:{condition_id}:{rep}"
    return uuid5(_NAMESPACE, key)


def stable_attempt_id(trial_id: UUID, attempt_number: int) -> UUID:
    return uuid5(_NAMESPACE, f"agentproof:attempt:{trial_id}:{attempt_number}")


def _load_plan(session: Session, campaign_id: UUID) -> CampaignPlanRow:
    row = session.scalars(
        select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == campaign_id)
    ).one_or_none()
    if row is None:
        raise LookupError(campaign_id)
    return row
