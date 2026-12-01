"""Attempt timelines: events by store-owned seq, artifacts, and outcomes."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.catalog import EVIDENCE_CLASS
from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow, CampaignPlanRow, TrialRow


def attempt_timeline(session: Session, attempt_id: UUID) -> dict:
    row = session.get(AttemptRow, attempt_id)
    if row is None:
        raise LookupError(attempt_id)
    trial = session.get(TrialRow, row.trial_id)
    events = session.scalars(
        select(EvidenceEventRow)
        .where(EvidenceEventRow.attempt_id == attempt_id)
        .order_by(EvidenceEventRow.seq)
    ).all()
    snapshot: dict = {}
    if trial is not None:
        plan = session.scalars(
            select(CampaignPlanRow).where(CampaignPlanRow.campaign_id == trial.campaign_id)
        ).one_or_none()
        snapshot = plan.snapshot if plan else {}
    return {
        "attempt_id": str(attempt_id),
        "trial_id": str(row.trial_id),
        "state": row.state,
        "primary_outcome": row.primary_outcome,
        "attempt_number": row.attempt_number,
        "evidence_class": snapshot.get("evidence_class", EVIDENCE_CLASS),
        "events": [
            {
                "event_id": str(event.id),
                "seq": event.seq,
                "type": event.type,
                "source": event.source,
                "provenance": event.provenance,
                "payload": event.payload,
                "causal_event_ids": event.causal_event_ids or [],
                "artifact_ids": event.artifact_ids or [],
                "ts_utc": event.ts_utc.isoformat() if event.ts_utc else None,
            }
            for event in events
        ],
    }


def format_timeline(timeline: dict) -> str:
    lines = [
        f"attempt={timeline['attempt_id']} state={timeline['state']} "
        f"outcome={timeline['primary_outcome']}",
        f"evidence_class={timeline['evidence_class']} events={len(timeline['events'])}",
    ]
    for event in timeline["events"]:
        causal = ",".join(event["causal_event_ids"]) or "-"
        artifacts = ",".join(event["artifact_ids"]) or "-"
        lines.append(
            f"  seq={event['seq']} {event['type']} source={event['source']} "
            f"causal={causal} artifacts={artifacts}"
        )
    return "\n".join(lines)
