"""Sweep GKE pods labeled agentproof=1 when the attempt is terminal or missing."""

from __future__ import annotations

from sqlalchemy.orm import Session

from agentproof.db.models.execution import AttemptRow
from agentproof.sandbox.gke import FakeKube
from agentproof.worker.sweeper import _TERMINAL, _attempt_id_from_name


def sweep_gke_orphans(kube: FakeKube, session: Session) -> list[dict]:
    results: list[dict] = []
    for pod in list(kube.list_pods()):
        name = pod["metadata"]["name"]
        attempt_id = _attempt_id_from_name(name)
        orphan = True
        if attempt_id is not None:
            row = session.get(AttemptRow, attempt_id)
            if row is not None and row.state not in _TERMINAL:
                orphan = False
        if not orphan:
            continue
        try:
            kube.delete_pod(name)
            if attempt_id is not None:
                kube.delete_network_policy(f"np-{attempt_id}-cand")
            results.append({"name": name, "removed": True})
        except Exception as exc:
            results.append({"name": name, "removed": False, "error": str(exc)})
    return results
