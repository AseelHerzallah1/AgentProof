"""Local filesystem content-addressed artifact store (sha256 + URI)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class ArtifactNotFound(LookupError):
    """No blob exists for the requested digest."""


class ArtifactRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    digest: str
    uri: str
    kind: str = Field(min_length=1)


class LocalFilesystemArtifactStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, data: bytes, kind: str) -> ArtifactRef:
        if not kind:
            raise ValueError("artifact kind must be non-empty")
        digest = hashlib.sha256(data).hexdigest()
        path = self._path(digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            tmp = path.with_name(f".{digest}.{os.getpid()}.tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        return ArtifactRef(digest=digest, uri=path.resolve().as_uri(), kind=kind)

    def get(self, digest: str) -> bytes:
        path = self._path(digest)
        if not path.is_file():
            raise ArtifactNotFound(digest)
        return path.read_bytes()

    def _path(self, digest: str) -> Path:
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ArtifactNotFound(digest)
        return self.root / "sha256" / digest[:2] / digest
