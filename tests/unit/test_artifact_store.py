"""Task 0.6: content-addressed local artifact store."""

import hashlib
from pathlib import Path

import pytest

from agentproof.evidence import EvidenceWriter
from agentproof.evidence.artifacts import (
    ArtifactNotFound,
    LocalFilesystemArtifactStore,
)


def test_put_get_round_trip(tmp_path: Path) -> None:
    store = LocalFilesystemArtifactStore(tmp_path)
    data = b"candidate-export"
    ref = store.put(data, kind="export")
    assert ref.digest == hashlib.sha256(data).hexdigest()
    assert store.get(ref.digest) == data
    assert ref.uri.startswith("file:")
    assert ref.kind == "export"


def test_identical_bytes_same_digest_and_uri(tmp_path: Path) -> None:
    store = LocalFilesystemArtifactStore(tmp_path)
    payload = b"same-bytes"
    first = store.put(payload, kind="log")
    second = store.put(payload, kind="trace")
    assert first.digest == second.digest
    assert first.uri == second.uri
    assert store.get(first.digest) == payload


def test_different_bytes_different_digest(tmp_path: Path) -> None:
    store = LocalFilesystemArtifactStore(tmp_path)
    a = store.put(b"one", kind="log")
    b = store.put(b"two", kind="log")
    assert a.digest != b.digest


def test_missing_digest_raises(tmp_path: Path) -> None:
    store = LocalFilesystemArtifactStore(tmp_path)
    missing = hashlib.sha256(b"absent").hexdigest()
    with pytest.raises(ArtifactNotFound):
        store.get(missing)


def test_rejects_malformed_digest(tmp_path: Path) -> None:
    store = LocalFilesystemArtifactStore(tmp_path)
    with pytest.raises(ArtifactNotFound):
        store.get("../secret")


def test_writer_put_artifact_delegates(tmp_path: Path) -> None:
    store = LocalFilesystemArtifactStore(tmp_path)
    writer = EvidenceWriter(artifact_store=store)
    ref = writer.put_artifact(b"blob", kind="report")
    assert store.get(ref.digest) == b"blob"
