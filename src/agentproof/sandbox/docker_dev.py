"""local-docker-dev adapter. Non-conforming; trusted fixtures only (AD-006)."""

from __future__ import annotations

import time

from docker.errors import ImageNotFound, NotFound

import docker
from agentproof.domain.enums import SandboxRole, WorkloadClass
from agentproof.sandbox.archive import files_to_tar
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

_LABEL = {"agentproof": "1"}


class LocalDockerDevSandbox:
    def __init__(self, client: docker.DockerClient | None = None) -> None:
        self.client = client or docker.from_env()

    def create(self, spec: SandboxSpec) -> SandboxHandle:
        untrusted = spec.workload_class == WorkloadClass.UNTRUSTED_AGENT
        if spec.profile == GKE_GVISOR:
            raise InvalidWorkload("local-docker-dev is not gke-containerd-gvisor")
        if spec.profile == LOCAL_DOCKER_DEV and untrusted:
            raise InvalidWorkload("local-docker-dev refuses untrusted_agent")
        name = container_name(spec.attempt_id, spec.role)
        net = network_name(spec.attempt_id) if spec.role == SandboxRole.CANDIDATE else None
        try:
            self.client.containers.get(name)
            return SandboxHandle(
                resource_id=resource_id(spec.attempt_id, spec.role),
                attempt_id=spec.attempt_id,
                role=spec.role,
                container_name=name,
                network_name=net,
            )
        except NotFound:
            pass
        if net is not None:
            self._ensure_network(net)
        command = spec.command or (
            ["python", "/workspace/app.py"]
            if spec.role == SandboxRole.CANDIDATE
            else ["sleep", "infinity"]
        )
        kwargs: dict = {
            "image": spec.image_digest,
            "name": name,
            "command": command,
            "working_dir": "/workspace",
            "detach": True,
            "labels": _LABEL,
        }
        if net is not None:
            kwargs["network"] = net
        self.client.containers.create(**kwargs)
        return SandboxHandle(
            resource_id=resource_id(spec.attempt_id, spec.role),
            attempt_id=spec.attempt_id,
            role=spec.role,
            container_name=name,
            network_name=net,
        )

    def wait_ready(self, handle: SandboxHandle, *, timeout_s: float = 20) -> None:
        container = self.client.containers.get(handle.container_name)
        if container.status != "running":
            container.start()
        deadline = time.time() + timeout_s
        if handle.role != SandboxRole.CANDIDATE:
            while time.time() < deadline:
                container.reload()
                if container.status == "running":
                    return
                time.sleep(0.2)
            raise ReadyTimeout(handle.container_name)
        probe = [
            "python",
            "-c",
            (
                "import urllib.error, urllib.request as u\n"
                "try:\n u.urlopen('http://127.0.0.1:8000/health', timeout=1)\n"
                "except urllib.error.HTTPError:\n pass"
            ),
        ]
        while time.time() < deadline:
            result = self.exec(handle, probe, timeout_s=5)
            if result.exit_code == 0:
                return
            time.sleep(0.4)
        raise ReadyTimeout(handle.container_name)

    def status(self, handle: SandboxHandle) -> str:
        try:
            container = self.client.containers.get(handle.container_name)
        except NotFound:
            return "missing"
        container.reload()
        return str(container.status)

    def destroy(self, handle: SandboxHandle) -> str:
        try:
            container = self.client.containers.get(handle.container_name)
            container.remove(force=True)
        except NotFound:
            pass
        except Exception:
            return "failed"
        if handle.network_name:
            try:
                net = self.client.networks.get(handle.network_name)
                if not net.containers:
                    net.remove()
            except NotFound:
                pass
            except Exception:
                return "failed"
        return "succeeded"

    def copy_in(self, handle: SandboxHandle, dest_dir: str, files: dict[str, bytes]) -> None:
        container = self.client.containers.get(handle.container_name)
        container.put_archive(dest_dir, files_to_tar(files))

    def export_tree(
        self,
        handle: SandboxHandle,
        *,
        allowlist: list[str],
        max_bytes: int,
    ) -> bytes:
        container = self.client.containers.get(handle.container_name)
        bits, _stat = container.get_archive("/workspace")
        archive = b"".join(bits)
        return filter_tar(archive, allowlist=allowlist, max_bytes=max_bytes)

    def exec(
        self, handle: SandboxHandle, command: list[str], *, timeout_s: float = 30
    ) -> ExecResult:
        _ = timeout_s
        container = self.client.containers.get(handle.container_name)
        if container.status != "running":
            container.start()
        exec_id = self.client.api.exec_create(container.id, command)
        output = self.client.api.exec_start(exec_id, demux=True)
        stdout, stderr = output if isinstance(output, tuple) else (output, b"")
        inspect = self.client.api.exec_inspect(exec_id)
        return ExecResult(
            exit_code=int(inspect.get("ExitCode") or 0),
            stdout=stdout or b"",
            stderr=stderr or b"",
        )

    def probe_egress(self, handle: SandboxHandle) -> bool:
        result = self.exec(
            handle,
            [
                "python",
                "-c",
                "import urllib.request; urllib.request.urlopen('http://1.1.1.1', timeout=2)",
            ],
            timeout_s=5,
        )
        return result.exit_code == 0

    def _ensure_network(self, name: str) -> None:
        try:
            self.client.networks.get(name)
        except NotFound:
            self.client.networks.create(name, internal=True, labels=_LABEL)


def image_exists(client: docker.DockerClient, digest: str) -> bool:
    try:
        client.images.get(digest)
        return True
    except ImageNotFound:
        return False
