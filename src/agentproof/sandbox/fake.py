"""In-memory SandboxManager for unit tests. Does not talk to Docker."""

from __future__ import annotations

from agentproof.domain.enums import WorkloadClass
from agentproof.sandbox.archive import files_to_tar, tar_to_files
from agentproof.sandbox.export import filter_tar
from agentproof.sandbox.types import (
    GKE_GVISOR,
    LOCAL_DOCKER_DEV,
    ExecResult,
    InvalidWorkload,
    ReadyTimeout,
    SandboxHandle,
    SandboxSpec,
    container_name,
    network_name,
    resource_id,
)


class FakeSandboxManager:
    def __init__(self) -> None:
        self.created: dict[str, SandboxHandle] = {}
        self.files: dict[str, dict[str, bytes]] = {}
        self.states: dict[str, str] = {}
        self.ready: dict[str, bool] = {}
        self.execs: list[list[str]] = []
        self.egress_ok = False
        self.destroy_fail = False
        self.ready_hang = False
        self.containers_started = 0
        self.on_copy_in = None

    def create(self, spec: SandboxSpec) -> SandboxHandle:
        untrusted = spec.workload_class == WorkloadClass.UNTRUSTED_AGENT
        if spec.profile == GKE_GVISOR:
            raise InvalidWorkload("fake sandbox is not gke-containerd-gvisor")
        if spec.profile == LOCAL_DOCKER_DEV and untrusted:
            raise InvalidWorkload("local-docker-dev refuses untrusted_agent")
        rid = resource_id(spec.attempt_id, spec.role)
        if rid in self.created:
            return self.created[rid]
        handle = SandboxHandle(
            resource_id=rid,
            attempt_id=spec.attempt_id,
            role=spec.role,
            container_name=container_name(spec.attempt_id, spec.role),
            network_name=network_name(spec.attempt_id),
        )
        self.created[rid] = handle
        self.files.setdefault(rid, {})
        self.states[rid] = "created"
        self.containers_started += 1
        return handle

    def wait_ready(self, handle: SandboxHandle, *, timeout_s: float = 20) -> None:
        if self.ready_hang:
            raise ReadyTimeout(handle.resource_id)
        self.ready[handle.resource_id] = True
        self.states[handle.resource_id] = "running"

    def status(self, handle: SandboxHandle) -> str:
        return self.states.get(handle.resource_id, "missing")

    def destroy(self, handle: SandboxHandle) -> str:
        if self.destroy_fail:
            self.states[handle.resource_id] = "destroy_failed"
            return "failed"
        self.states[handle.resource_id] = "destroyed"
        return "succeeded"

    def copy_in(self, handle: SandboxHandle, dest_dir: str, files: dict[str, bytes]) -> None:
        bucket = self.files.setdefault(handle.resource_id, {})
        prefix = dest_dir.strip("/")
        for name, data in files.items():
            bucket[f"{prefix}/{name}".lstrip("/")] = data
        if self.on_copy_in is not None:
            self.on_copy_in()

    def export_tree(
        self,
        handle: SandboxHandle,
        *,
        allowlist: list[str],
        max_bytes: int,
    ) -> bytes:
        archive = files_to_tar(self.files.get(handle.resource_id, {}))
        return filter_tar(archive, allowlist=allowlist, max_bytes=max_bytes)

    def exec(
        self, handle: SandboxHandle, command: list[str], *, timeout_s: float = 30
    ) -> ExecResult:
        self.execs.append(command)
        return ExecResult(exit_code=0, stdout=b"", stderr=b"")

    def probe_egress(self, handle: SandboxHandle) -> bool:
        return self.egress_ok

    def exported_files(self, handle: SandboxHandle, **kwargs: object) -> dict[str, bytes]:
        return tar_to_files(self.export_tree(handle, **kwargs))  # type: ignore[arg-type]
