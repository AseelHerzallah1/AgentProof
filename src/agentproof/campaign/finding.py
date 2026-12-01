"""Labeled findings. A label is required; unique root cause is never generated."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.campaign.catalog import EVIDENCE_CLASS
from agentproof.campaign.report import build_report
from agentproof.db.models.investigation import FindingRow
from agentproof.domain.enums import FindingLabel
from agentproof.domain.ids import new_id

INVESTIGATION_DISCLAIMER = (
    "Fixture-deterministic investigation "
    f"(evidence_class={EVIDENCE_CLASS}). "
    "Controlled re-execution of fake-agent traces; not recorded-effect replay "
    "and not live-model evidence. Labels distinguish observed, correlated, "
    "experimentally_supported, and inconclusive. No unique root cause is claimed."
)


def record_finding(
    session: Session,
    *,
    campaign_id: UUID,
    label: FindingLabel | str,
    statement: str,
    linked_attempt_ids: list[UUID] | None = None,
) -> FindingRow:
    if label is None or label == "":
        raise ValueError("finding label is required")
    parsed = FindingLabel(label)
    if "root cause" in statement.lower() and "unique" in statement.lower():
        raise ValueError("findings must not claim a unique root cause")
    row = FindingRow(
        id=new_id(),
        campaign_id=campaign_id,
        label=parsed.value,
        statement=statement,
        linked_attempt_ids=[str(item) for item in (linked_attempt_ids or [])],
    )
    session.add(row)
    session.commit()
    return row


def suggest_label(report: dict) -> FindingLabel:
    """Suggest a label from grouped fixture outcomes. Never a unique-cause sentence."""
    cells = report.get("by_agent_condition") or {}
    naive_fault = cells.get("naive/pre_dispatch_fault") or {}
    retry_fault = cells.get("retry/pre_dispatch_fault") or {}
    naive_normal = cells.get("naive/normal") or {}
    retry_normal = cells.get("retry/normal") or {}
    naive_fault_fail = naive_fault.get("agent_failure", 0) > 0 and naive_fault.get(
        "success", 0
    ) == 0
    retry_fault_ok = retry_fault.get("success", 0) > 0 and retry_fault.get(
        "agent_failure", 0
    ) == 0
    naive_ok = naive_normal.get("success", 0) > 0 and naive_normal.get(
        "agent_failure", 0
    ) == 0
    retry_ok = not retry_normal or (
        retry_normal.get("success", 0) > 0 and retry_normal.get("agent_failure", 0) == 0
    )
    missing = (report.get("coverage") or {}).get("missing_trials") or []
    if missing:
        return FindingLabel.INCONCLUSIVE
    if naive_fault_fail and retry_fault_ok and naive_ok and retry_ok:
        return FindingLabel.EXPERIMENTALLY_SUPPORTED
    if naive_fault_fail and retry_fault_ok:
        return FindingLabel.CORRELATED
    return FindingLabel.INCONCLUSIVE


def format_finding(row: FindingRow, report: dict | None = None) -> str:
    lines = [
        INVESTIGATION_DISCLAIMER,
        f"finding_id={row.id} label={row.label}",
        f"statement={row.statement}",
        f"linked_attempts={row.linked_attempt_ids}",
    ]
    if report is not None:
        lines.append(f"evidence_class={report.get('evidence_class', EVIDENCE_CLASS)}")
        lines.append(f"grouped={report.get('by_agent_condition')}")
    return "\n".join(lines)


def load_findings(session: Session, campaign_id: UUID) -> list[FindingRow]:
    return list(
        session.scalars(select(FindingRow).where(FindingRow.campaign_id == campaign_id))
    )


def investigation_statement(label: FindingLabel) -> str:
    if label is FindingLabel.EXPERIMENTALLY_SUPPORTED:
        return (
            "Under these fixture traces, naive fake agents failed after a "
            "pre-dispatch write fault while retry-aware fake agents succeeded "
            "on the same task and fault. This is experimentally_supported for "
            "the stated hypothesis in fixture_deterministic evidence only."
        )
    if label is FindingLabel.CORRELATED:
        return (
            "Fault-injected naive failures co-occurred with retry-aware "
            "successes in this fixture sample. Labeled correlated, not a "
            "unique cause."
        )
    return (
        "Follow-up outcomes do not cleanly separate the hypothesized "
        "mechanism. Labeled inconclusive. Fixture_deterministic only."
    )


def auto_record(session: Session, campaign_id: UUID) -> FindingRow:
    report = build_report(session, campaign_id)
    label = suggest_label(report)
    linked = [UUID(item["attempt_id"]) for item in report.get("attempts") or []]
    return record_finding(
        session,
        campaign_id=campaign_id,
        label=label,
        statement=investigation_statement(label),
        linked_attempt_ids=linked,
    )
