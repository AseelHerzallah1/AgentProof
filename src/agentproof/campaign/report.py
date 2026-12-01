"""Coverage-aware fixture-deterministic campaign reports. Not a real-agent ranking."""

from __future__ import annotations

from collections import Counter
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.catalog import EVIDENCE_CLASS
from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import (
    AttemptRow,
    CampaignPlanRow,
    CampaignRow,
    TrialRow,
)
from agentproof.db.models.investigation import FindingRow, HypothesisRow

_TERMINAL = frozenset(
    {
        "finalized",
        "cleaned",
        "cancelled",
        "failed_infrastructure",
        "failed_invalid_config",
    }
)

DISCLAIMER = (
    "Deterministic fixture results with fake agents "
    f"(evidence_class={EVIDENCE_CLASS}). "
    "Not a real-agent or live-model benchmark. Do not rank a best agent."
)


def build_report(session: Session, campaign_id: UUID) -> dict:
    campaign = session.get(CampaignRow, campaign_id)
    if campaign is None:
        raise LookupError(campaign_id)
    plan = session.scalars(
        select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == campaign_id)
    ).one_or_none()
    snapshot = plan.snapshot if plan else {}
    trials = session.scalars(
        select(TrialRow).where(TrialRow.campaign_id == campaign_id)
    ).all()
    missing: list[dict] = []
    attempts_out: list[dict] = []
    by_condition: dict[str, Counter] = {}
    by_agent_condition: dict[str, Counter] = {}
    for trial in trials:
        condition = (snapshot.get("conditions") or {}).get(str(trial.condition_id), {})
        condition_name = condition.get("name") or "unspecified"
        agent = (snapshot.get("agents") or {}).get(str(trial.agent_version_id), {})
        agent_kind = agent.get("kind") or "unknown"
        task = (snapshot.get("tasks") or {}).get(str(trial.task_version_id), {})
        attempts = session.scalars(
            select(AttemptRow)
            .where(AttemptRow.trial_id == trial.id)
            .order_by(AttemptRow.attempt_number)
        ).all()
        terminal = [row for row in attempts if row.state in _TERMINAL]
        if not terminal:
            reason = attempts[-1].missing_reason if attempts else "no_attempt"
            if attempts and not reason:
                reason = f"non_terminal:{attempts[-1].state}"
            missing.append(
                {
                    "trial_id": str(trial.id),
                    "reason": reason or "missing",
                    "condition": condition_name,
                    "agent": agent_kind,
                }
            )
            continue
        row = terminal[-1]
        outcome = row.primary_outcome or "unknown"
        key = f"{agent_kind}/{condition_name}"
        by_condition.setdefault(condition_name, Counter())[outcome] += 1
        by_agent_condition.setdefault(key, Counter())[outcome] += 1
        events = session.scalars(
            select(EvidenceEventRow)
            .where(EvidenceEventRow.attempt_id == row.id)
            .order_by(EvidenceEventRow.seq)
        ).all()
        attempts_out.append(
            {
                "attempt_id": str(row.id),
                "trial_id": str(trial.id),
                "attempt_number": row.attempt_number,
                "outcome": outcome,
                "state": row.state,
                "condition": condition_name,
                "agent": agent_kind,
                "task": task.get("fixture_name"),
                "event_count": len(events),
                "fault_events": sum(
                    1 for event in events if "fault" in event.type
                ),
            }
        )
    planned = len(trials)
    hypothesis = session.scalars(
        select(HypothesisRow.statement).where(HypothesisRow.campaign_id == campaign_id)
    ).first()
    findings = [
        {"id": str(row.id), "label": row.label, "statement": row.statement}
        for row in session.scalars(
            select(FindingRow).where(FindingRow.campaign_id == campaign_id)
        )
    ]
    disclaimer = DISCLAIMER
    if campaign.kind == "investigation":
        disclaimer = (
            DISCLAIMER
            + " Investigation is controlled fixture re-execution, not live-model "
            "replay and not a unique-root-cause claim."
        )
    return {
        "evidence_class": snapshot.get("evidence_class", EVIDENCE_CLASS),
        "disclaimer": disclaimer,
        "campaign_id": str(campaign_id),
        "kind": campaign.kind,
        "profile_name": snapshot.get("profile_name"),
        "isolation_class": snapshot.get("isolation_class"),
        "hypothesis": hypothesis,
        "parent_attempt_ids": snapshot.get("parent_attempt_ids") or [],
        "changed": snapshot.get("changed") or [],
        "held_constant": snapshot.get("held_constant") or [],
        "unavoidable_diffs": snapshot.get("unavoidable_diffs") or [],
        "intervention": snapshot.get("intervention") or {},
        "findings": findings,
        "coverage": {
            "planned_trials": planned,
            "finalized_or_terminal": len(attempts_out),
            "missing_trials": missing,
            "coverage_ratio": (len(attempts_out) / planned) if planned else 0.0,
        },
        "by_condition": {name: dict(counter) for name, counter in by_condition.items()},
        "by_agent_condition": {
            name: dict(counter) for name, counter in by_agent_condition.items()
        },
        "attempts": attempts_out,
    }


def format_report(report: dict) -> str:
    coverage = report["coverage"]
    lines = [
        f"evidence_class={report['evidence_class']}",
        report["disclaimer"],
        f"campaign={report['campaign_id']} kind={report['kind']}",
    ]
    if report.get("profile_name"):
        lines.append(
            f"profile={report['profile_name']} isolation={report.get('isolation_class')}"
        )
    if report.get("hypothesis"):
        lines.append(f"hypothesis={report['hypothesis']}")
    if report.get("parent_attempt_ids"):
        lines.append(f"parent_attempts={report['parent_attempt_ids']}")
    if report.get("changed"):
        lines.append(f"changed={report['changed']}")
    if report.get("held_constant"):
        lines.append(f"held_constant={report['held_constant']}")
    if report.get("findings"):
        for finding in report["findings"]:
            lines.append(f"finding label={finding['label']} {finding['statement']}")
    lines += [
        (
            f"coverage {coverage['finalized_or_terminal']}/"
            f"{coverage['planned_trials']} "
            f"(ratio={coverage['coverage_ratio']:.2f})"
        ),
    ]
    if coverage["missing_trials"]:
        lines.append(f"missing_trials={len(coverage['missing_trials'])}")
        for item in coverage["missing_trials"]:
            lines.append(f"  missing trial={item['trial_id']} reason={item['reason']}")
    lines.append("outcomes by condition (not a global score):")
    for name, counts in sorted(report["by_condition"].items()):
        lines.append(f"  {name}: {counts}")
    lines.append("outcomes by agent/condition (fake policies, not a ranking):")
    for name, counts in sorted(report["by_agent_condition"].items()):
        lines.append(f"  {name}: {counts}")
    return "\n".join(lines)
