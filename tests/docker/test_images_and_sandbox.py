"""Tasks 1.1–1.4, 1.6, 1.8: real local-docker-dev containers."""

from uuid import uuid4

import pytest

from agentproof.domain.enums import SandboxRole, WorkloadClass
from agentproof.paths import IMAGE_AGENT_DIR, REPO_ROOT
from agentproof.sandbox.archive import tar_to_files
from agentproof.sandbox.docker_dev import LocalDockerDevSandbox
from agentproof.sandbox.export import is_allowed
from agentproof.sandbox.types import ExportTooLarge, InvalidWorkload, SandboxSpec


def test_hidden_checks_absent_from_agent_image(docker_client, agent_image) -> None:
    output = docker_client.containers.run(
        agent_image,
        command=[
            "python",
            "-c",
            "import os; hits=[os.path.join(r,n) for r,_,fs in os.walk('/') "
            "for n in fs if n in ('hidden_checks.json','run_checks.py')]; print(hits)",
        ],
        remove=True,
        labels={"agentproof": "1"},
    )
    assert output.decode().strip() in {"[]", ""}


def test_environment_identity_is_digest_not_tag(agent_image) -> None:
    assert agent_image.startswith("sha256:")
    dockerfile = (IMAGE_AGENT_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "latest" not in dockerfile


def test_create_idempotent_and_destroy_twice(docker_client, agent_image) -> None:
    sandbox = LocalDockerDevSandbox(docker_client)
    spec = SandboxSpec(
        attempt_id=uuid4(),
        role=SandboxRole.AGENT,
        image_digest=agent_image,
        workload_class=WorkloadClass.TRUSTED_FIXTURE,
    )
    first = sandbox.create(spec)
    second = sandbox.create(spec)
    assert first.container_name == second.container_name
    sandbox.wait_ready(first, timeout_s=10)
    assert sandbox.destroy(first) == "succeeded"
    assert sandbox.destroy(second) == "succeeded"


def test_untrusted_does_not_start_container(docker_client, agent_image) -> None:
    sandbox = LocalDockerDevSandbox(docker_client)
    attempt_id = uuid4()
    with pytest.raises(InvalidWorkload):
        sandbox.create(
            SandboxSpec(
                attempt_id=attempt_id,
                role=SandboxRole.AGENT,
                image_digest=agent_image,
                workload_class=WorkloadClass.UNTRUSTED_AGENT,
            )
        )
    names = [c.name for c in docker_client.containers.list(all=True)]
    assert f"ap-{attempt_id}-agent" not in names


def test_candidate_has_no_egress_on_internal_network(docker_client, agent_image) -> None:
    sandbox = LocalDockerDevSandbox(docker_client)
    spec = SandboxSpec(
        attempt_id=uuid4(),
        role=SandboxRole.CANDIDATE,
        image_digest=agent_image,
        workload_class=WorkloadClass.TRUSTED_FIXTURE,
        command=["sleep", "infinity"],
    )
    handle = sandbox.create(spec)
    docker_client.containers.get(handle.container_name).start()
    try:
        assert sandbox.probe_egress(handle) is False
    finally:
        sandbox.destroy(handle)


def test_export_omits_outside_allowlist_and_caps_size(docker_client, agent_image) -> None:
    sandbox = LocalDockerDevSandbox(docker_client)
    spec = SandboxSpec(
        attempt_id=uuid4(),
        role=SandboxRole.AGENT,
        image_digest=agent_image,
        workload_class=WorkloadClass.TRUSTED_FIXTURE,
    )
    handle = sandbox.create(spec)
    sandbox.wait_ready(handle, timeout_s=10)
    try:
        sandbox.copy_in(
            handle,
            "/workspace",
            {"app.py": b"print('ok')", "secret.txt": b"nope"},
        )
        archive = sandbox.export_tree(
            handle, allowlist=["workspace/app.py", "app.py"], max_bytes=10_000
        )
        files = tar_to_files(archive)
        assert any(name.endswith("app.py") for name in files)
        assert not any("secret" in name for name in files)
        with pytest.raises(ExportTooLarge):
            sandbox.export_tree(handle, allowlist=["workspace"], max_bytes=1)
        assert is_allowed("workspace/app.py", ["workspace"])
    finally:
        sandbox.destroy(handle)


def test_hidden_checks_only_on_host(agent_image) -> None:
    assert (REPO_ROOT / "fixtures" / "http_echo" / "hidden_checks.json").is_file()
    assert not (IMAGE_AGENT_DIR / "hidden_checks.json").exists()
