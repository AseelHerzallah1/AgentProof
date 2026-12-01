"""Phase 0 exit-gate demo: API register, worker claim, concurrent seq, artifact digest."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker
from tests.conftest import TEST_API_KEY
from tests.helpers import migrated_engine, seed_minimal_attempt

from agentproof.api.app import create_app
from agentproof.config import Settings
from agentproof.domain.enums import AttemptState, FactProvenance
from agentproof.evidence.artifacts import LocalFilesystemArtifactStore
from agentproof.evidence.models import EvidenceEventDraft
from agentproof.evidence.writer import EvidenceWriter
from agentproof.worker.coordinator import PostgresCoordinator


def test_phase0_exit_gate(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    app = create_app(
        Settings(database_url=url, api_key=TEST_API_KEY, artifact_root=tmp_path / "artifacts"),
        engine=engine,
    )
    client = TestClient(app)
    auth = {"X-API-Key": TEST_API_KEY}

    verifier = client.post("/v1/verifier-versions", json={"name": "hidden-v1"}, headers=auth)
    assert verifier.status_code == 201
    task = client.post(
        "/v1/task-versions",
        json={"objective": "serve /health", "verifier_version_id": verifier.json()["id"]},
        headers=auth,
    )
    assert task.status_code == 201
    assert client.get("/v1/task-versions/" + task.json()["id"], headers=auth).status_code == 200
    assert client.get("/v1/task-versions/" + task.json()["id"]).status_code == 401

    ids = seed_minimal_attempt(engine)
    coordinator = PostgresCoordinator()
    with Session(engine) as session:
        claimed = coordinator.claim_attempt(session, ids["attempt"])
    assert claimed is not None
    assert claimed.state is AttemptState.ADMITTED

    writer = EvidenceWriter()
    factory = sessionmaker(bind=engine)
    draft = EvidenceEventDraft(
        type="test_event",
        source="harness",
        campaign_id=ids["campaign"],
        trial_id=ids["trial"],
        attempt_id=ids["attempt"],
        provenance=FactProvenance.OBSERVED,
    )

    def _append(_: int) -> int:
        with factory() as session:
            return writer.append(session, draft).seq

    with ThreadPoolExecutor(max_workers=2) as pool:
        seqs = sorted(pool.map(_append, range(2)))
    assert seqs == [1, 2]

    store = LocalFilesystemArtifactStore(tmp_path / "artifacts")
    payload = b"candidate-tree"
    ref = store.put(payload, kind="export")
    assert store.get(ref.digest) == payload
    assert store.put(payload, kind="export").digest == ref.digest
    engine.dispose()
