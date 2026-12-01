"""SandboxManager port (AD-006)."""

from __future__ import annotations

from typing import Protocol

from agentproof.sandbox.types import ExecResult, SandboxHandle, SandboxSpec


class SandboxManager(Protocol):
    def create(self, spec: SandboxSpec) -> SandboxHandle: ...

    def wait_ready(self, handle: SandboxHandle, *, timeout_s: float = 20) -> None: ...

    def status(self, handle: SandboxHandle) -> str: ...

    def destroy(self, handle: SandboxHandle) -> str: ...

    def copy_in(self, handle: SandboxHandle, dest_dir: str, files: dict[str, bytes]) -> None: ...

    def export_tree(
        self,
        handle: SandboxHandle,
        *,
        allowlist: list[str],
        max_bytes: int,
    ) -> bytes: ...

    def exec(
        self, handle: SandboxHandle, command: list[str], *, timeout_s: float = 30
    ) -> ExecResult: ...

    def probe_egress(self, handle: SandboxHandle) -> bool: ...
