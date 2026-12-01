"""Real Docker fixtures. Skip if the daemon is not reachable — never fake E2E."""

from __future__ import annotations

import pytest

from agentproof.paths import IMAGE_AGENT_DIR, IMAGE_VERIFIER_DIR


@pytest.fixture(scope="session")
def docker_client():
    docker = pytest.importorskip("docker")
    client = docker.from_env()
    try:
        client.ping()
    except Exception as exc:
        pytest.skip(f"Docker daemon not available (PV-001): {exc}")
    return client


@pytest.fixture(scope="session")
def agent_image(docker_client) -> str:
    image, _logs = docker_client.images.build(
        path=str(IMAGE_AGENT_DIR), rm=True, tag="agentproof-agent:p1"
    )
    assert image.id.startswith("sha256:")
    return image.id


@pytest.fixture(scope="session")
def verifier_image(docker_client) -> str:
    image, _logs = docker_client.images.build(
        path=str(IMAGE_VERIFIER_DIR), rm=True, tag="agentproof-verifier:p1"
    )
    assert image.id.startswith("sha256:")
    assert image.id != docker_client.images.get("agentproof-agent:p1").id
    return image.id


@pytest.fixture(autouse=True)
def _cleanup_agentproof_containers(docker_client):
    yield
    for container in docker_client.containers.list(all=True, filters={"label": "agentproof=1"}):
        container.remove(force=True)
    for net in docker_client.networks.list(filters={"label": "agentproof=1"}):
        try:
            net.remove()
        except Exception:
            pass
