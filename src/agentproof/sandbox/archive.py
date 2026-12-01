"""In-memory tar helpers for copy/export."""

from __future__ import annotations

import io
import tarfile


def files_to_tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name=name.replace("\\", "/"))
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def tar_to_files(archive: bytes) -> dict[str, bytes]:
    tar = tarfile.open(fileobj=io.BytesIO(archive), mode="r:*")
    files: dict[str, bytes] = {}
    for member in tar.getmembers():
        if not member.isfile():
            continue
        extracted = tar.extractfile(member)
        if extracted is None:
            continue
        files[member.name] = extracted.read()
    tar.close()
    return files
