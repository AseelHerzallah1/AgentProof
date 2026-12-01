"""Create investigation campaigns from failed attempts. Same executor as reliability."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.catalog import EVIDENCE_CLASS
from agentproof.campaign.planner import expand_trials, freeze_plan
from agentproof.db.models.execution import (
    AttemptRow,
    CampaignPlanRow,
    CampaignRow,
    TrialRow,
)
from agentproof.db.models.investigation import (
    HypothesisRow,
    InterventionRow,
    InvestigationParentRow,
)
from agentproof.domain.enums import CampaignKind
from agentproof.domain.ids import new_id

HELD_CONSTANT = (
    "task_version",
    "environment_version",
    "runtime_profile",
    "verifier_version",
    "fixture",
    "image_digest",
    "workload_class",
)

UNAVOIDABLE_DIFFS = (
    "new campaign, trial, and attempt identities",
    "per-attempt evidence seq is append order and is not shared with the parent",
    "fake scripted plans may skip steps when agent kind changes",
    "controlled re-execution is not recorded-effect replay or live-model replay",
)

DEFAULT_HYPOTHESIS = "agent never retries after pre-dispatch error"


def failed_naive_fault_attempt(session: Session, campaign_id: UUID) -> UUID | None:
    plan = session.scalars(
        select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == campaign_id)
    ).one_or_none()
    if plan is None:
        return None
    snapshot = plan.snapshot
    for trial in session.scalars(select(TrialRow).where(TrialRow.campaign_id == campaign_id)):
        agent = (snapshot.get("agents") or {}).get(str(trial.agent_version_id), {})
        condition = (snapshot.get("conditions") or {}).get(str(trial.condition_id), {})
        if agent.get("kind") != "naive" or condition.get("name") != "pre_dispatch_fault":
            continue
        attempt = session.scalars(
            select(AttemptRow)
            .where(AttemptRow.trial_id == trial.id)
            .order_by(AttemptRow.attempt_number)
        ).first()
        if attempt is not None and attempt.primary_outcome == "agent_failure":
            return attempt.id
    return None


def create_investigation(
    session: Session,
    *,
    parent_attempt_id: UUID,
    hypothesis: str,
    intervention: dict | None = None,
    repetitions: int = 3,
) -> UUID:
    parent = session.get(AttemptRow, parent_attempt_id)
    if parent is None:
        raise LookupError(parent_attempt_id)
    trial = session.get(TrialRow, parent.trial_id)
    if trial is None:
        raise LookupError(parent.trial_id)
    parent_plan = session.scalars(
        select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == trial.campaign_id)
    ).one_or_none()
    if parent_plan is None:
        raise LookupError(trial.campaign_id)
    snapshot = parent_plan.snapshot
    spec = dict(intervention or {"vary_agents": True, "vary_conditions": True})
    agent_ids, condition_ids, changed = _select_factors(snapshot, trial, spec)
    child = CampaignRow(id=new_id(), kind=CampaignKind.INVESTIGATION.value)
    session.add(child)
    session.flush()
    session.add(HypothesisRow(id=new_id(), campaign_id=child.id, statement=hypothesis))
    session.add(InterventionRow(id=new_id(), campaign_id=child.id, spec=spec))
    session.add(
        InvestigationParentRow(campaign_id=child.id, attempt_id=parent_attempt_id)
    )
    session.commit()
    conditions = {
        cid: snapshot["conditions"][cid]
        for cid in condition_ids
        if cid in (snapshot.get("conditions") or {})
    }
    extra = {
        "parent_campaign_id": str(trial.campaign_id),
        "parent_attempt_ids": [str(parent_attempt_id)],
        "hypothesis": hypothesis,
        "intervention": spec,
        "changed": changed,
        "held_constant": list(HELD_CONSTANT),
        "unavoidable_diffs": list(UNAVOIDABLE_DIFFS),
        "evidence_class": EVIDENCE_CLASS,
    }
    freeze_plan(
        session,
        campaign_id=child.id,
        task_ids=[trial.task_version_id],
        agent_ids=[UUID(item) for item in agent_ids],
        condition_ids=[UUID(item) for item in condition_ids],
        environment_id=trial.environment_version_id,
        profile_id=trial.runtime_profile_revision_id,
        verifier_id=trial.verifier_version_id,
        repetitions=repetitions,
        budgets=spec.get("budgets") or snapshot.get("budgets"),
        conditions=conditions,
        extra=extra,
    )
    expand_trials(session, child.id)
    return child.id


def _select_factors(
    snapshot: dict, trial: TrialRow, spec: dict
) -> tuple[list[str], list[str], list[str]]:
    agents = snapshot.get("agents") or {}
    conditions = snapshot.get("conditions") or {}
    parent_agent = str(trial.agent_version_id)
    parent_condition = str(trial.condition_id) if trial.condition_id else None
    if spec.get("vary_agents"):
        agent_ids = list(snapshot.get("agent_version_ids") or agents)
    elif spec.get("agent_kind"):
        agent_ids = [
            aid
            for aid, meta in agents.items()
            if meta.get("kind") == spec["agent_kind"]
        ]
        if not agent_ids:
            raise ValueError(f"no agent with kind {spec['agent_kind']}")
    else:
        agent_ids = [parent_agent]
    if spec.get("vary_conditions"):
        condition_ids = list(snapshot.get("condition_ids") or conditions)
    elif spec.get("remove_fault"):
        condition_ids = [
            cid
            for cid, meta in conditions.items()
            if meta.get("name") == "normal"
        ]
        if not condition_ids:
            raise ValueError("parent snapshot has no normal condition")
    else:
        if parent_condition is None:
            raise ValueError("parent trial has no condition")
        condition_ids = [parent_condition]
    changed: list[str] = []
    if agent_ids != [parent_agent]:
        changed.append("agent_policy")
    if parent_condition is None or condition_ids != [parent_condition]:
        changed.append("condition")
    if spec.get("budgets"):
        changed.append("budgets")
    if not changed:
        changed.append("repetitions")
    return agent_ids, condition_ids, changed
