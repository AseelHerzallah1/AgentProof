"""Run hidden HTTP checks from a verifier container on the candidate network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

import docker
from agentproof.sandbox.archive import files_to_tar
from agentproof.sandbox.types import SandboxHandle

REPO = Path(__file__).resolve().parents[3]
FIXTURE_DIR = REPO / "fixtures" / "http_echo"


class VerificationResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: bool
    failures: list[dict]
    timed_out: bool = False


class Verifier(Protocol):
    def verify(
        self,
        attempt_id: UUID,
        candidate: SandboxHandle,
        *,
        timeout_s: float = 20,
    ) -> VerificationResult: ...


class SandboxBytesVerifier:
    """Compare exported candidate bytes to a known-correct fixture (fake sandbox)."""

    def __init__(self, sandbox, expected: bytes) -> None:
        self.sandbox = sandbox
        self.expected = expected
        self.calls = 0

    def verify(
        self,
        attempt_id: UUID,
        candidate: SandboxHandle,
        *,
        timeout_s: float = 20,
    ) -> VerificationResult:
        self.calls += 1
        files = getattr(self.sandbox, "files", {}).get(candidate.resource_id, {})
        data = files.get("workspace/app.py") or files.get("app.py") or b""
        ok = data == self.expected
        failures = [] if ok else [{"error": "exported bytes != known_correct"}]
        return VerificationResult(ok=ok, failures=failures)


class FakeVerifier:
    def __init__(self, result: VerificationResult | None = None) -> None:
        self.result = result or VerificationResult(ok=True, failures=[])
        self.calls = 0

    def verify(
        self,
        attempt_id: UUID,
        candidate: SandboxHandle,
        *,
        timeout_s: float = 20,
    ) -> VerificationResult:
        self.calls += 1
        return self.result


class HttpVerifier:
    def __init__(
        self,
        client: docker.DockerClient,
        verifier_image: str,
        *,
        fixture_dir: Path = FIXTURE_DIR,
    ) -> None:
        self.client = client
        self.verifier_image = verifier_image
        self.fixture_dir = fixture_dir

    def verify(
        self,
        attempt_id: UUID,
        candidate: SandboxHandle,
        *,
        timeout_s: float = 20,
    ) -> VerificationResult:
        if candidate.network_name is None:
            raise ValueError("candidate has no network")
        name = f"ap-{attempt_id}-verifier"
        base_url = f"http://{candidate.container_name}:8000"
        runner = FIXTURE_DIR / "run_checks.py"
        if (self.fixture_dir / "run_checks.py").is_file():
            runner = self.fixture_dir / "run_checks.py"
        files = {
            "run_checks.py": runner.read_bytes(),
            "hidden_checks.json": (self.fixture_dir / "hidden_checks.json").read_bytes(),
        }
        try:
            existing = self.client.containers.get(name)
            existing.remove(force=True)
        except docker.errors.NotFound:
            pass
        container = self.client.containers.create(
            image=self.verifier_image,
            name=name,
            command=["python", "/verify/run_checks.py", base_url, "/verify/hidden_checks.json"],
            working_dir="/verify",
            network=candidate.network_name,
            labels={"agentproof": "1"},
            detach=True,
        )
        container.put_archive("/verify", files_to_tar(files))
        container.start()
        try:
            wait = container.wait(timeout=timeout_s)
        except Exception:
            container.remove(force=True)
            return VerificationResult(ok=False, failures=[{"error": "timeout"}], timed_out=True)
        logs = container.logs().decode("utf-8", errors="replace")
        container.remove(force=True)
        code = int(wait.get("StatusCode", 1))
        failures: list[dict] = []
        try:
            parsed = json.loads(logs.strip().splitlines()[-1])
            failures = list(parsed.get("failures") or [])
            ok = bool(parsed.get("ok")) and code == 0
        except (json.JSONDecodeError, IndexError, ValueError):
            ok = code == 0
            if not ok:
                failures = [{"error": logs[-500:]}]
        return VerificationResult(ok=ok, failures=failures, timed_out=False)
