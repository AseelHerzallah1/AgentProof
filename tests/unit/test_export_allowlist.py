"""Task 1.6: export allowlist omits outside paths; oversized export fails."""

import pytest

from agentproof.sandbox.archive import files_to_tar
from agentproof.sandbox.export import filter_tar, is_allowed
from agentproof.sandbox.types import ExportTooLarge


def test_outside_allowlist_is_not_allowed() -> None:
    assert is_allowed("workspace/app.py", ["workspace"])
    assert not is_allowed("etc/passwd", ["workspace"])
    assert not is_allowed("../secret", ["workspace"])


def test_filter_omits_outside_paths() -> None:
    archive = files_to_tar(
        {
            "workspace/app.py": b"ok",
            "etc/passwd": b"nope",
        }
    )
    filtered = filter_tar(archive, allowlist=["workspace"], max_bytes=1000)
    from agentproof.sandbox.archive import tar_to_files

    files = tar_to_files(filtered)
    assert any(name.endswith("app.py") for name in files)
    assert not any("passwd" in name for name in files)


def test_oversized_export_fails() -> None:
    archive = files_to_tar({"workspace/app.py": b"x" * 50})
    with pytest.raises(ExportTooLarge):
        filter_tar(archive, allowlist=["workspace"], max_bytes=10)
