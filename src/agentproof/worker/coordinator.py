"""WorkflowCoordinator port and PostgreSQL-backed claim/recover/cancel (v1)."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from agentproof.campaign.planner import stable_attempt_id
from agentproof.db.models.evidence import EvidenceEventRow
from agentproof.db.models.execution import AttemptRow, TrialRow
from agentproof.domain.enums import (
    AttemptState,
    FactProvenance,
    PrimaryOutcome,
    SandboxRole,
    WorkloadClass,
)
from agentproof.domain.models import Attempt
from agentproof.evidence.models import EvidenceEventDraft
from agentproof.evidence.writer import EvidenceWriter
from agentproof.sandbox.port import SandboxManager
from agentproof.sandbox.types import SandboxHandle, container_name, network_name, resource_id
from agentproof.worker.records import finalize_attempt

_INFLIGHT = frozenset(
    {
        AttemptState.ADMITTED.value,
        AttemptState.SANDBOX_ALLOCATED.value,
        AttemptState.AGENT_RUNNING.value,
        AttemptState.EXPORTED.value,
        AttemptState.VERIFYING.value,
    }
)
_RECOVERABLE = frozenset(
    {
        AttemptState.SANDBOX_ALLOCATED.value,
        AttemptState.AGENT_RUNNING.value,
        AttemptState.EXPORTED.value,
        AttemptState.VERIFYING.value,
    }
)
_TOOL_TERMINAL = frozenset(
    {"tool.succeeded", "tool.failed", "tool.timed_out", "tool.unknown", "tool.cancelled"}
)


class WorkflowCoordinator(Protocol):
    """Worker port. Temporal later implements the same claim/recovery contract."""

    def claim_attempt(self, session: Session, attempt_id: UUID) -> Attempt | None:
        """Atomically mark ``created`` → ``admitted``. None if already claimed."""
        ...

    def claim_next(self, session: Session, *, max_inflight: int = 1) -> Attempt | None:
        """Claim one created attempt if inflight count is below the bound."""
        ...


class PostgresCoordinator:
    def claim_attempt(self, session: Session, attempt_id: UUID) -> Attempt | None:
        try:
            row = session.execute(
                update(AttemptRow)
                .where(
                    AttemptRow.id == attempt_id,
                    AttemptRow.state == AttemptState.CREATED.value,
                )
                .values(state=AttemptState.ADMITTED.value)
                .returning(AttemptRow)
            ).scalars().one_or_none()
            if row is None:
                session.rollback()
                return None
            session.commit()
        except Exception:
            session.rollback()
            raise
        return _to_attempt(row)

    def inflight_count(self, session: Session) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(AttemptRow).where(
                    AttemptRow.state.in_(_INFLIGHT)
                )
            )
            or 0
        )

    def claim_next(self, session: Session, *, max_inflight: int = 1) -> Attempt | None:
        if self.inflight_count(session) >= max_inflight:
            return None
        attempt_id = session.execute(
            select(AttemptRow.id).where(AttemptRow.state == AttemptState.CREATED.value).limit(1)
        ).scalar_one_or_none()
        if attempt_id is None:
            return None
        return self.claim_attempt(session, attempt_id)

    def next_work(self, session: Session, *, max_inflight: int = 1) -> Attempt | None:
        admitted = session.scalars(
            select(AttemptRow).where(AttemptRow.state == AttemptState.ADMITTED.value).limit(1)
        ).first()
        if admitted is not None:
            return _to_attempt(admitted)
        return self.claim_next(session, max_inflight=max_inflight)

    def request_cancel(self, session: Session, attempt_id: UUID) -> None:
        row = session.get(AttemptRow, attempt_id)
        if row is None:
            raise LookupError(attempt_id)
        row.cancel_requested = 1
        session.commit()

    def recover(
        self,
        session: Session,
        *,
        writer: EvidenceWriter,
        sandbox: SandboxManager | None = None,
    ) -> int:
        rows = session.scalars(
            select(AttemptRow).where(AttemptRow.state.in_(_RECOVERABLE))
        ).all()
        recovered = 0
        for row in rows:
            types = list(
                session.scalars(
                    select(EvidenceEventRow.type)
                    .where(EvidenceEventRow.attempt_id == row.id)
                    .order_by(EvidenceEventRow.seq)
                )
            )
            trial = session.get(TrialRow, row.trial_id)
            if trial is None:
                continue
            if "tool.dispatched" in types and not _TOOL_TERMINAL.intersection(types):
                writer.append(
                    session,
                    EvidenceEventDraft(
                        type="tool.unknown",
                        source="coordinator",
                        campaign_id=trial.campaign_id,
                        trial_id=trial.id,
                        attempt_id=row.id,
                        provenance=FactProvenance.OBSERVED,
                        payload={"reason": "recover_after_dispatch"},
                    ),
                )
            finalize_attempt(session, row.id, PrimaryOutcome.UNKNOWN_AMBIGUOUS)
            if sandbox is not None:
                _destroy_roles(sandbox, row.id)
            nxt = (
                session.scalar(
                    select(func.max(AttemptRow.attempt_number)).where(
                        AttemptRow.trial_id == trial.id
                    )
                )
                or 0
            ) + 1
            session.add(
                AttemptRow(
                    id=stable_attempt_id(trial.id, nxt),
                    trial_id=trial.id,
                    attempt_number=nxt,
                    workload_class=row.workload_class,
                    state=AttemptState.CREATED.value,
                )
            )
            session.commit()
            recovered += 1
        return recovered


def _destroy_roles(sandbox: SandboxManager, attempt_id: UUID) -> None:
    for role in (SandboxRole.AGENT, SandboxRole.CANDIDATE):
        handle = SandboxHandle(
            resource_id=resource_id(attempt_id, role),
            attempt_id=attempt_id,
            role=role,
            container_name=container_name(attempt_id, role),
            network_name=network_name(attempt_id) if role is SandboxRole.CANDIDATE else None,
        )
        try:
            sandbox.destroy(handle)
        except Exception:
            continue


def _to_attempt(row: AttemptRow) -> Attempt:
    outcome = PrimaryOutcome(row.primary_outcome) if row.primary_outcome else None
    return Attempt(
        id=row.id,
        trial_id=row.trial_id,
        attempt_number=row.attempt_number,
        workload_class=WorkloadClass(row.workload_class),
        state=AttemptState(row.state),
        primary_outcome=outcome,
    )
