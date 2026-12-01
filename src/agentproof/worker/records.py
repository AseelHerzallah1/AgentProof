"""Attempt and sandbox-resource persistence helpers."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from agentproof.db.models.execution import AttemptRow, SandboxResourceRow, TrialRow
from agentproof.domain.enums import AttemptState, PrimaryOutcome
from agentproof.domain.ids import new_id
from agentproof.sandbox.types import SandboxHandle

_EXCLUSIVE_DONE = frozenset(
    {
        AttemptState.FINALIZED.value,
        AttemptState.CLEANED.value,
        AttemptState.CANCELLED.value,
        AttemptState.FAILED_INFRASTRUCTURE.value,
        AttemptState.FAILED_INVALID_CONFIG.value,
    }
)


def set_attempt(
    session: Session,
    attempt_id: UUID,
    *,
    state: AttemptState,
    outcome: PrimaryOutcome | None = None,
) -> None:
    row = session.get(AttemptRow, attempt_id)
    if row is None:
        raise LookupError(attempt_id)
    row.state = state.value
    if outcome is not None:
        row.primary_outcome = outcome.value
    session.commit()


def finalize_attempt(
    session: Session,
    attempt_id: UUID,
    outcome: PrimaryOutcome,
    *,
    state: AttemptState | None = None,
) -> bool:
    """Exactly-one terminal outcome. Returns False if another finalizer won."""
    if state is None:
        state = _state_for_outcome(outcome)
    won = session.execute(
        update(AttemptRow)
        .where(
            AttemptRow.id == attempt_id,
            AttemptRow.primary_outcome.is_(None),
            AttemptRow.state.notin_(_EXCLUSIVE_DONE),
        )
        .values(state=state.value, primary_outcome=outcome.value)
        .returning(AttemptRow.id)
    ).scalar_one_or_none()
    session.commit()
    return won is not None


def _state_for_outcome(outcome: PrimaryOutcome) -> AttemptState:
    if outcome is PrimaryOutcome.CANCELLED:
        return AttemptState.CANCELLED
    if outcome is PrimaryOutcome.INFRASTRUCTURE_ERROR:
        return AttemptState.FAILED_INFRASTRUCTURE
    if outcome is PrimaryOutcome.INVALID_CONFIG:
        return AttemptState.FAILED_INVALID_CONFIG
    return AttemptState.FINALIZED


def persist_sandbox(
    session: Session,
    handle: SandboxHandle,
    profile_id: UUID,
    *,
    lifecycle: str,
    cleanup: str = "pending",
) -> None:
    existing = session.scalars(
        select(SandboxResourceRow).where(
            SandboxResourceRow.attempt_id == handle.attempt_id,
            SandboxResourceRow.role == handle.role.value,
        )
    ).one_or_none()
    if existing is None:
        session.add(
            SandboxResourceRow(
                id=new_id(),
                attempt_id=handle.attempt_id,
                role=handle.role.value,
                runtime_profile_revision_id=profile_id,
                lifecycle_state=lifecycle,
                cleanup_state=cleanup,
            )
        )
    else:
        existing.lifecycle_state = lifecycle
        existing.cleanup_state = cleanup
    session.commit()


def load_trial(session: Session, attempt_id: UUID) -> TrialRow:
    attempt = session.get(AttemptRow, attempt_id)
    if attempt is None:
        raise LookupError(attempt_id)
    trial = session.get(TrialRow, attempt.trial_id)
    if trial is None:
        raise LookupError(attempt.trial_id)
    return trial
