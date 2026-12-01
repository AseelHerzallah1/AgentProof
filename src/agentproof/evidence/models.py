"""Evidence event draft (caller) vs stored event (store assigns id, seq, ts)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from agentproof.domain.enums import FactProvenance


class EvidenceEventDraft(BaseModel):
    """Caller-supplied event. ``seq`` is not a field and extra keys are forbidden."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: str
    source: str
    campaign_id: UUID
    trial_id: UUID
    attempt_id: UUID
    provenance: FactProvenance
    schema_version: int = 1
    trace_id: UUID | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    artifact_ids: list[UUID] = Field(default_factory=list)
    causal_event_ids: list[UUID] = Field(default_factory=list)


class EvidenceEvent(EvidenceEventDraft):
    event_id: UUID
    seq: int
    ts_utc: datetime
