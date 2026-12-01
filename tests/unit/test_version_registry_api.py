"""Task 0.8: register/get immutable task, agent, and environment versions."""

from fastapi.testclient import TestClient
from tests.conftest import TEST_API_KEY

AUTH = {"X-API-Key": TEST_API_KEY}


def _create_verifier(client: TestClient) -> str:
    response = client.post("/v1/verifier-versions", json={"name": "hidden-v1"}, headers=AUTH)
    assert response.status_code == 201
    return response.json()["id"]


def test_register_and_get_task_agent_environment(api_client: TestClient) -> None:
    verifier_id = _create_verifier(api_client)
    task = api_client.post(
        "/v1/task-versions",
        json={"objective": "serve /health", "verifier_version_id": verifier_id},
        headers=AUTH,
    )
    assert task.status_code == 201
    task_id = task.json()["id"]
    got_task = api_client.get(f"/v1/task-versions/{task_id}", headers=AUTH)
    assert got_task.status_code == 200
    assert got_task.json()["objective"] == "serve /health"
    assert got_task.json()["verifier_version_id"] == verifier_id

    agent = api_client.post(
        "/v1/agent-versions", json={"adapter_name": "inhouse"}, headers=AUTH
    )
    assert agent.status_code == 201
    agent_id = agent.json()["id"]
    got_agent = api_client.get(f"/v1/agent-versions/{agent_id}", headers=AUTH)
    assert got_agent.json()["adapter_name"] == "inhouse"

    env = api_client.post(
        "/v1/environment-versions",
        json={"image_digest": "sha256:abc", "platform": "linux/amd64"},
        headers=AUTH,
    )
    assert env.status_code == 201
    env_id = env.json()["id"]
    got_env = api_client.get(f"/v1/environment-versions/{env_id}", headers=AUTH)
    assert got_env.json()["image_digest"] == "sha256:abc"
    assert "image_tag" not in got_env.json()


def test_create_is_immutable_put_rejected(api_client: TestClient) -> None:
    verifier_id = _create_verifier(api_client)
    created = api_client.post(
        "/v1/task-versions",
        json={"objective": "obj", "verifier_version_id": verifier_id},
        headers=AUTH,
    )
    task_id = created.json()["id"]
    put = api_client.put(
        f"/v1/task-versions/{task_id}",
        json={"objective": "mutated", "verifier_version_id": verifier_id},
        headers=AUTH,
    )
    patch = api_client.patch(
        f"/v1/task-versions/{task_id}", json={"objective": "mutated"}, headers=AUTH
    )
    assert put.status_code == 405
    assert patch.status_code == 405
    still = api_client.get(f"/v1/task-versions/{task_id}", headers=AUTH)
    assert still.json()["objective"] == "obj"


def test_second_create_is_a_new_version(api_client: TestClient) -> None:
    verifier_id = _create_verifier(api_client)
    first = api_client.post(
        "/v1/task-versions",
        json={"objective": "obj", "verifier_version_id": verifier_id},
        headers=AUTH,
    )
    second = api_client.post(
        "/v1/task-versions",
        json={"objective": "obj", "verifier_version_id": verifier_id},
        headers=AUTH,
    )
    assert first.json()["id"] != second.json()["id"]


def test_unknown_version_is_404(api_client: TestClient) -> None:
    response = api_client.get(
        "/v1/task-versions/00000000-0000-4000-8000-000000000001", headers=AUTH
    )
    assert response.status_code == 404


def test_task_requires_existing_verifier(api_client: TestClient) -> None:
    response = api_client.post(
        "/v1/task-versions",
        json={
            "objective": "obj",
            "verifier_version_id": "00000000-0000-4000-8000-000000000002",
        },
        headers=AUTH,
    )
    assert response.status_code == 400


def test_version_routes_require_auth(api_client: TestClient) -> None:
    assert api_client.post("/v1/agent-versions", json={"adapter_name": "x"}).status_code == 401
