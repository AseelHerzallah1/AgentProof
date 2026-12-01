"""WorkflowCoordinator port and PostgreSQL-backed claim (created → admitted)."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import AttemptState, PrimaryOutcome, WorkloadClass
from agentproof.domain.models import Attempt


class WorkflowCoordinator(Protocol):
    """Worker port. Temporal later implements the same claim/recovery contract."""

    def claim_attempt(self, session: Session, attempt_id: UUID) -> Attempt | None:
        """Atomically mark ``created`` → ``admitted``. None if already claimed."""
        ...

    def claim_next(self, session: Session) -> Attempt | None:
        """Claim one created attempt, if any."""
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

    def claim_next(self, session: Session) -> Attempt | None:
        attempt_id = session.execute(
            select(AttemptRow.id).where(AttemptRow.state == AttemptState.CREATED.value).limit(1)
        ).scalar_one_or_none()
        if attempt_id is None:
            return None
        return self.claim_attempt(session, attempt_id)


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
