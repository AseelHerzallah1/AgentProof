"""Register the five-task × two-agent fixture catalog and freeze a campaign plan."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.catalog import AGENTS, CONDITIONS, TASKS
from agentproof.campaign.planner import expand_trials, freeze_plan
from agentproof.db.models.execution import CampaignRow, ConditionRow
from agentproof.db.models.versions import (
    AgentVersionRow,
    EnvironmentVersionRow,
    RuntimeProfileRevisionRow,
    TaskVersionRow,
    VerifierVersionRow,
)
from agentproof.domain.enums import CampaignKind
from agentproof.domain.ids import new_id
from agentproof.sandbox.profiles import GVISOR_ISOLATION, GVISOR_RUNTIME_CLASS
from agentproof.sandbox.types import GKE_GVISOR, LOCAL_DOCKER_DEV


def register_catalog(
    session: Session,
    *,
    image_digest: str = "sha256:fixture",
    kind: CampaignKind = CampaignKind.RELIABILITY,
    repetitions: int = 3,
    evaluation_only: bool = False,
    fixtures: tuple[str, ...] | None = None,
) -> dict[str, UUID | list[UUID]]:
    verifier = VerifierVersionRow(id=new_id(), name="http-hidden-v1")
    session.add(verifier)
    session.flush()
    task_ids: list[UUID] = []
    chosen_tasks = TASKS
    if fixtures is not None:
        chosen_tasks = tuple(task for task in TASKS if task["fixture_name"] in fixtures)
    for task in chosen_tasks:
        row = TaskVersionRow(
            id=new_id(),
            objective=task["objective"],
            verifier_version_id=verifier.id,
            fixture_name=task["fixture_name"],
        )
        session.add(row)
        task_ids.append(row.id)
    agent_ids: list[UUID] = []
    for agent in AGENTS:
        row = AgentVersionRow(
            id=new_id(),
            adapter_name=agent["adapter_name"],
            policy_json={"kind": agent["kind"]},
        )
        session.add(row)
        agent_ids.append(row.id)
    env = EnvironmentVersionRow(
        id=new_id(), image_digest=image_digest, platform="linux/amd64"
    )
    profile = RuntimeProfileRevisionRow(
        id=new_id(), name=LOCAL_DOCKER_DEV, isolation_class="non-conforming"
    )
    session.add_all([env, profile])
    chosen = CONDITIONS[:1] if evaluation_only else CONDITIONS
    condition_ids: list[UUID] = []
    condition_map: dict[str, dict] = {}
    for spec in chosen:
        existing = session.scalars(
            select(ConditionRow).where(ConditionRow.name == spec["name"])
        ).one_or_none()
        if existing is None:
            existing = ConditionRow(id=new_id(), name=spec["name"], spec=spec["spec"])
            session.add(existing)
            session.flush()
        condition_ids.append(existing.id)
        condition_map[str(existing.id)] = {"name": existing.name, "spec": existing.spec}
    campaign = CampaignRow(
        id=new_id(),
        kind=CampaignKind.EVALUATION.value if evaluation_only else kind.value,
    )
    session.add(campaign)
    session.commit()
    freeze_plan(
        session,
        campaign_id=campaign.id,
        task_ids=task_ids,
        agent_ids=agent_ids,
        condition_ids=condition_ids,
        environment_id=env.id,
        profile_id=profile.id,
        verifier_id=verifier.id,
        repetitions=repetitions,
        conditions=condition_map,
    )
    expand_trials(session, campaign.id)
    return {
        "campaign": campaign.id,
        "verifier": verifier.id,
        "env": env.id,
        "profile": profile.id,
        "tasks": task_ids,
        "agents": agent_ids,
        "conditions": condition_ids,
    }


def gvisor_runtime_profile() -> RuntimeProfileRevisionRow:
    return RuntimeProfileRevisionRow(
        id=new_id(),
        name=GKE_GVISOR,
        isolation_class=GVISOR_ISOLATION,
        runtime_class=GVISOR_RUNTIME_CLASS,
    )
