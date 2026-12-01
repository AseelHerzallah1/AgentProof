"""GCS artifact adapter. Same ArtifactRef contract as the local filesystem store.

Requires an injected bucket client. Does not open GCP on import.
"""

from __future__ import annotations

import hashlib

from agentproof.evidence.artifacts import ArtifactNotFound, ArtifactRef


class FakeGcsBucket:
    def __init__(self, name: str = "agentproof-artifacts") -> None:
        self.name = name
        self.objects: dict[str, bytes] = {}

    def upload(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def download(self, key: str) -> bytes | None:
        return self.objects.get(key)


class GcsArtifactStore:
    def __init__(self, bucket: FakeGcsBucket) -> None:
        self.bucket = bucket

    def put(self, data: bytes, kind: str) -> ArtifactRef:
        if not kind:
            raise ValueError("artifact kind must be non-empty")
        digest = hashlib.sha256(data).hexdigest()
        key = f"sha256/{digest[:2]}/{digest}"
        if self.bucket.download(key) is None:
            self.bucket.upload(key, data)
        return ArtifactRef(
            digest=digest,
            uri=f"gs://{self.bucket.name}/{key}",
            kind=kind,
        )

    def get(self, digest: str) -> bytes:
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ArtifactNotFound(digest)
        key = f"sha256/{digest[:2]}/{digest}"
        data = self.bucket.download(key)
        if data is None:
            raise ArtifactNotFound(digest)
        return data
