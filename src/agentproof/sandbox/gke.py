"""gke-containerd-gvisor SandboxManager. Kubernetes client stays inside this adapter.

FakeKube tests exercise pod/NetworkPolicy contracts. They do **not** prove gVisor isolation.
This adapter never opens a live cluster unless a client is injected.
"""

from __future__ import annotations

from uuid import UUID

from agentproof.domain.enums import SandboxRole
from agentproof.sandbox.archive import files_to_tar, tar_to_files
from agentproof.sandbox.export import filter_tar
from agentproof.sandbox.profiles import (
    GKE_GVISOR,
    GVISOR_ISOLATION,
    GVISOR_RUNTIME_CLASS,
    enforce_profile,
)
from agentproof.sandbox.types import (
    ExecResult,
    InvalidWorkload,
    ReadyTimeout,
    SandboxHandle,
    SandboxSpec,
    container_name,
    network_name,
    resource_id,
)

_LABELS = {"agentproof": "1"}


class FakeKube:
    """In-process Kubernetes stand-in. Not a cluster and not gVisor."""

    def __init__(self, *, runtime_classes: set[str] | None = None) -> None:
        self.runtime_classes = (
            set(runtime_classes) if runtime_classes is not None else {GVISOR_RUNTIME_CLASS}
        )
        self.pods: dict[str, dict] = {}
        self.policies: dict[str, dict] = {}
        self.files: dict[str, dict[str, bytes]] = {}
        self.deleted: list[str] = []

    def has_runtime_class(self, name: str) -> bool:
        return name in self.runtime_classes

    def create_pod(self, manifest: dict) -> dict:
        rc = (manifest.get("spec") or {}).get("runtimeClassName")
        if rc not in self.runtime_classes:
            raise InvalidWorkload("gVisor RuntimeClass missing; no silent runc")
        name = manifest["metadata"]["name"]
        self.pods[name] = manifest
        self.files.setdefault(name, {})
        return manifest

    def delete_pod(self, name: str) -> None:
        self.pods.pop(name, None)
        self.files.pop(name, None)
        self.deleted.append(name)

    def create_network_policy(self, manifest: dict) -> dict:
        name = manifest["metadata"]["name"]
        self.policies[name] = manifest
        return manifest

    def delete_network_policy(self, name: str) -> None:
        self.policies.pop(name, None)

    def list_pods(self, *, label_selector: str = "agentproof=1") -> list[dict]:
        _ = label_selector
        return list(self.pods.values())


class GkeGvisorSandbox:
    def __init__(
        self,
        kube: FakeKube,
        *,
        spend_guard=None,
        namespace: str = "agentproof",
    ) -> None:
        self.kube = kube
        self.spend_guard = spend_guard
        self.namespace = namespace

    def create(self, spec: SandboxSpec) -> SandboxHandle:
        if spec.profile != GKE_GVISOR:
            raise InvalidWorkload("GkeGvisorSandbox only serves gke-containerd-gvisor")
        runtime_class = spec.runtime_class or GVISOR_RUNTIME_CLASS
        enforce_profile(spec, runtime_class=runtime_class)
        if not self.kube.has_runtime_class(runtime_class):
            raise InvalidWorkload("gVisor RuntimeClass missing; no silent runc")
        if self.spend_guard is not None:
            self.spend_guard.check()
        name = container_name(spec.attempt_id, spec.role)
        try:
            existing = self.kube.pods[name]
            _ = existing
            return _handle(spec.attempt_id, spec.role)
        except KeyError:
            pass
        manifest = pod_manifest(spec, namespace=self.namespace, runtime_class=runtime_class)
        self.kube.create_pod(manifest)
        if spec.role is SandboxRole.CANDIDATE:
            self.kube.create_network_policy(
                candidate_network_policy(spec.attempt_id, self.namespace)
            )
        return _handle(spec.attempt_id, spec.role)

    def wait_ready(self, handle: SandboxHandle, *, timeout_s: float = 20) -> None:
        if handle.container_name not in self.kube.pods:
            raise ReadyTimeout(handle.resource_id)
        _ = timeout_s

    def status(self, handle: SandboxHandle) -> str:
        if handle.container_name in self.kube.pods:
            return "running"
        return "missing"

    def destroy(self, handle: SandboxHandle) -> str:
        self.kube.delete_pod(handle.container_name)
        if handle.network_name:
            self.kube.delete_network_policy(f"np-{handle.attempt_id}-cand")
        return "succeeded"

    def copy_in(self, handle: SandboxHandle, dest_dir: str, files: dict[str, bytes]) -> None:
        bucket = self.kube.files.setdefault(handle.container_name, {})
        prefix = dest_dir.strip("/")
        for name, data in files.items():
            bucket[f"{prefix}/{name}".lstrip("/")] = data

    def export_tree(
        self,
        handle: SandboxHandle,
        *,
        allowlist: list[str],
        max_bytes: int,
    ) -> bytes:
        archive = files_to_tar(self.kube.files.get(handle.container_name, {}))
        return filter_tar(archive, allowlist=allowlist, max_bytes=max_bytes)

    def exec(
        self, handle: SandboxHandle, command: list[str], *, timeout_s: float = 30
    ) -> ExecResult:
        _ = (command, timeout_s)
        if handle.container_name not in self.kube.pods:
            return ExecResult(exit_code=1, stdout=b"", stderr=b"missing")
        return ExecResult(exit_code=0, stdout=b"", stderr=b"")

    def probe_egress(self, handle: SandboxHandle) -> bool:
        policy = self.kube.policies.get(f"np-{handle.attempt_id}-cand")
        if policy is None:
            return True
        egress = (policy.get("spec") or {}).get("egress") or []
        return bool(egress)

    @property
    def files(self) -> dict[str, dict[str, bytes]]:
        """resource_id → files, for SandboxBytesVerifier. Not a cluster filesystem."""
        mapped: dict[str, dict[str, bytes]] = {}
        for name, data in self.kube.files.items():
            key = name[3:] if name.startswith("ap-") else name
            mapped[key] = data
        return mapped

    def exported_files(self, handle: SandboxHandle, **kwargs: object) -> dict[str, bytes]:
        return tar_to_files(self.export_tree(handle, **kwargs))  # type: ignore[arg-type]


def pod_manifest(spec: SandboxSpec, *, namespace: str, runtime_class: str) -> dict:
    name = container_name(spec.attempt_id, spec.role)
    command = spec.command or (
        ["python", "/workspace/app.py"]
        if spec.role is SandboxRole.CANDIDATE
        else ["sleep", "infinity"]
    )
    return {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": {
                **_LABELS,
                "attempt": str(spec.attempt_id),
                "role": spec.role.value,
                "isolation": GVISOR_ISOLATION,
            },
        },
        "spec": {
            "runtimeClassName": runtime_class,
            "automountServiceAccountToken": False,
            "hostNetwork": False,
            "hostPID": False,
            "hostIPC": False,
            "containers": [
                {
                    "name": spec.role.value,
                    "image": spec.image_digest,
                    "command": command,
                    "workingDir": "/workspace",
                    "securityContext": {
                        "privileged": False,
                        "allowPrivilegeEscalation": False,
                        "readOnlyRootFilesystem": False,
                        "runAsNonRoot": True,
                    },
                }
            ],
            "restartPolicy": "Never",
        },
    }


def candidate_network_policy(attempt_id: UUID, namespace: str) -> dict:
    cand = container_name(attempt_id, SandboxRole.CANDIDATE)
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": f"np-{attempt_id}-cand", "namespace": namespace},
        "spec": {
            "podSelector": {"matchLabels": {"role": "candidate", "attempt": str(attempt_id)}},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [
                {
                    "from": [{"podSelector": {"matchLabels": {"role": "verifier"}}}],
                    "ports": [{"protocol": "TCP", "port": 8000}],
                }
            ],
            "egress": [],
        },
        "target": cand,
    }


def _handle(attempt_id: UUID, role: SandboxRole) -> SandboxHandle:
    return SandboxHandle(
        resource_id=resource_id(attempt_id, role),
        attempt_id=attempt_id,
        role=role,
        container_name=container_name(attempt_id, role),
        network_name=network_name(attempt_id) if role is SandboxRole.CANDIDATE else None,
    )
