"""First-divergence view of two attempt traces. seq is per-attempt, not shared time."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from agentproof.campaign.timeline import attempt_timeline

LIMITATION = (
    "Aligned by event-type order, not shared seq. seq is per-attempt append order, "
    "not causality. Fake scripted plans may skip steps, so traces can diverge "
    "because a plan omits a tool rather than because of wall-clock time. "
    "causal_event_ids are shown when present. Not deterministic replay of "
    "stochastic live-model behavior."
)


def first_divergence(session: Session, left_id: UUID, right_id: UUID) -> dict:
    left = attempt_timeline(session, left_id)
    right = attempt_timeline(session, right_id)
    left_events = left["events"]
    right_events = right["events"]
    limit = min(len(left_events), len(right_events))
    index = None
    for i in range(limit):
        if left_events[i]["type"] != right_events[i]["type"]:
            index = i
            break
        if _payload_key(left_events[i]) != _payload_key(right_events[i]):
            index = i
            break
    if index is None and len(left_events) != len(right_events):
        index = limit
    result: dict = {
        "left_attempt_id": str(left_id),
        "right_attempt_id": str(right_id),
        "limitation": LIMITATION,
        "evidence_class": left.get("evidence_class"),
    }
    if index is None:
        result["diverged"] = False
        result["first_index"] = None
        return result
    left_event = left_events[index] if index < len(left_events) else None
    right_event = right_events[index] if index < len(right_events) else None
    result.update(
        {
            "diverged": True,
            "first_index": index,
            "left_seq": None if left_event is None else left_event["seq"],
            "right_seq": None if right_event is None else right_event["seq"],
            "left_type": None if left_event is None else left_event["type"],
            "right_type": None if right_event is None else right_event["type"],
            "left_causal_event_ids": []
            if left_event is None
            else left_event["causal_event_ids"],
            "right_causal_event_ids": []
            if right_event is None
            else right_event["causal_event_ids"],
        }
    )
    return result


def format_diff(diff: dict) -> str:
    lines = [
        f"left={diff['left_attempt_id']} right={diff['right_attempt_id']}",
        f"evidence_class={diff.get('evidence_class')}",
        diff["limitation"],
    ]
    if not diff["diverged"]:
        lines.append("no divergence in aligned event-type order")
        return "\n".join(lines)
    lines.append(
        f"first divergence index={diff['first_index']} "
        f"left_seq={diff['left_seq']} {diff['left_type']} "
        f"right_seq={diff['right_seq']} {diff['right_type']}"
    )
    if diff["left_causal_event_ids"] or diff["right_causal_event_ids"]:
        lines.append(f"left causal={diff['left_causal_event_ids']}")
        lines.append(f"right causal={diff['right_causal_event_ids']}")
    return "\n".join(lines)


def _payload_key(event: dict) -> tuple:
    payload = event.get("payload") or {}
    return (payload.get("tool"), payload.get("mechanism"), payload.get("ok"))
