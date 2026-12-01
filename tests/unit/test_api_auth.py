"""Task 0.7: health is public; missing/wrong API key is 401."""

from fastapi.testclient import TestClient
from tests.conftest import TEST_API_KEY


def test_health_does_not_require_api_key(api_client: TestClient) -> None:
    response = api_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_missing_api_key_is_401(api_client: TestClient) -> None:
    assert api_client.get("/v1/status").status_code == 401


def test_wrong_api_key_is_401(api_client: TestClient) -> None:
    response = api_client.get("/v1/status", headers={"X-API-Key": "nope"})
    assert response.status_code == 401


def test_valid_api_key_is_ok(api_client: TestClient) -> None:
    response = api_client.get("/v1/status", headers={"X-API-Key": TEST_API_KEY})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_bearer_api_key_is_ok(api_client: TestClient) -> None:
    response = api_client.get("/v1/status", headers={"Authorization": f"Bearer {TEST_API_KEY}"})
    assert response.status_code == 200
