"""Attempt and sandbox-resource persistence helpers."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentproof.db.models.execution import AttemptRow, SandboxResourceRow, TrialRow
from agentproof.domain.enums import AttemptState, PrimaryOutcome
from agentproof.domain.ids import new_id
from agentproof.sandbox.types import SandboxHandle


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
