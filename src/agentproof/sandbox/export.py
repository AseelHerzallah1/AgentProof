"""Export allowlist and size cap. Paths outside the allowlist are omitted."""

from __future__ import annotations

import io
import posixpath
import tarfile

from agentproof.sandbox.types import ExportTooLarge


def is_allowed(path: str, allowlist: list[str]) -> bool:
    normalized = posixpath.normpath(path.lstrip("/"))
    if normalized.startswith("..") or "/../" in f"/{normalized}/":
        return False
    for raw in allowlist:
        allowed = posixpath.normpath(raw.lstrip("/"))
        if normalized == allowed or normalized.startswith(allowed.rstrip("/") + "/"):
            return True
    return False


def filter_tar(archive: bytes, *, allowlist: list[str], max_bytes: int) -> bytes:
    incoming = tarfile.open(fileobj=io.BytesIO(archive), mode="r:*")
    out_buf = io.BytesIO()
    total = 0
    with tarfile.open(fileobj=out_buf, mode="w") as outgoing:
        for member in incoming.getmembers():
            name = member.name
            if not member.isfile() or not is_allowed(name, allowlist):
                continue
            extracted = incoming.extractfile(member)
            if extracted is None:
                continue
            data = extracted.read()
            total += len(data)
            if total > max_bytes:
                raise ExportTooLarge(f"export exceeded {max_bytes} bytes")
            info = tarfile.TarInfo(name=posixpath.basename(name) if "/" in name else name)
            info.size = len(data)
            outgoing.addfile(info, io.BytesIO(data))
    incoming.close()
    return out_buf.getvalue()
