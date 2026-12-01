"""Store-owned evidence append with atomic per-attempt ``seq`` (AD-009)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow
from agentproof.domain.ids import new_id
from agentproof.evidence.artifacts import ArtifactRef, LocalFilesystemArtifactStore
from agentproof.evidence.models import EvidenceEvent, EvidenceEventDraft


class AttemptNotFound(LookupError):
    """Append targeted an attempt that does not exist."""


class EvidenceWriter:
    def __init__(self, artifact_store: LocalFilesystemArtifactStore | None = None) -> None:
        self._artifact_store = artifact_store

    def put_artifact(self, data: bytes, kind: str) -> ArtifactRef:
        if self._artifact_store is None:
            raise RuntimeError("artifact store is not configured")
        return self._artifact_store.put(data, kind)

    def append(self, session: Session, draft: EvidenceEventDraft) -> EvidenceEvent:
        try:
            seq = session.execute(
                update(AttemptRow)
                .where(AttemptRow.id == draft.attempt_id)
                .values(event_seq_counter=AttemptRow.event_seq_counter + 1)
                .returning(AttemptRow.event_seq_counter)
            ).scalar_one_or_none()
            if seq is None:
                raise AttemptNotFound(str(draft.attempt_id))

            event_id = new_id()
            ts_utc = datetime.now(UTC)
            session.add(
                EvidenceEventRow(
                    id=event_id,
                    schema_version=draft.schema_version,
                    type=draft.type,
                    source=draft.source,
                    campaign_id=draft.campaign_id,
                    trial_id=draft.trial_id,
                    attempt_id=draft.attempt_id,
                    trace_id=draft.trace_id,
                    seq=seq,
                    ts_utc=ts_utc,
                    provenance=draft.provenance.value,
                    payload=draft.payload,
                    artifact_ids=[str(item) for item in draft.artifact_ids],
                    causal_event_ids=[str(item) for item in draft.causal_event_ids],
                )
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        return EvidenceEvent(
            event_id=event_id,
            seq=seq,
            ts_utc=ts_utc,
            type=draft.type,
            source=draft.source,
            campaign_id=draft.campaign_id,
            trial_id=draft.trial_id,
            attempt_id=draft.attempt_id,
            provenance=draft.provenance,
            schema_version=draft.schema_version,
            trace_id=draft.trace_id,
            payload=draft.payload,
            artifact_ids=draft.artifact_ids,
            causal_event_ids=draft.causal_event_ids,
        )
