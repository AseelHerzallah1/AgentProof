"""Shared API test client."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.helpers import migrated_engine

from agentproof.api.app import create_app
from agentproof.config import Settings

TEST_API_KEY = "test-api-key"


@pytest.fixture
def api_client(tmp_path: Path) -> TestClient:
    url = f"sqlite:///{tmp_path / 'ap.db'}"
    engine = migrated_engine(url)
    app = create_app(
        Settings(database_url=url, api_key=TEST_API_KEY, artifact_root=tmp_path / "artifacts"),
        engine=engine,
    )
    return TestClient(app)
