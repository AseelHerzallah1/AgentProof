"""Remove orphaned AgentProof containers whose attempts are gone or terminal."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from agentproof.db.models.execution import AttemptRow
from agentproof.domain.enums import AttemptState

_TERMINAL = frozenset(
    {
        AttemptState.FINALIZED.value,
        AttemptState.CLEANED.value,
        AttemptState.CANCELLED.value,
        AttemptState.FAILED_INFRASTRUCTURE.value,
        AttemptState.FAILED_INVALID_CONFIG.value,
    }
)
_SUFFIXES = ("-agent", "-candidate", "-verifier")


def sweep_orphans(client, session: Session) -> list[dict]:
    results: list[dict] = []
    for container in client.containers.list(all=True, filters={"label": "agentproof=1"}):
        name = container.name
        attempt_id = _attempt_id_from_name(name)
        orphan = True
        if attempt_id is not None:
            row = session.get(AttemptRow, attempt_id)
            if row is not None and row.state not in _TERMINAL:
                orphan = False
        if not orphan:
            continue
        try:
            container.remove(force=True)
            results.append({"name": name, "removed": True})
        except Exception as exc:
            results.append({"name": name, "removed": False, "error": str(exc)})
    return results


def _attempt_id_from_name(name: str) -> UUID | None:
    if not name.startswith("ap-"):
        return None
    for suffix in _SUFFIXES:
        if name.endswith(suffix):
            raw = name[3 : len(name) - len(suffix)]
            try:
                return UUID(raw)
            except ValueError:
                return None
    return None
