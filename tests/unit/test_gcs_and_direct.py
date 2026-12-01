"""GCS artifact adapter and recorded-HTTP direct ModelAccess. No live cloud/provider."""

import json
from pathlib import Path

import pytest

from agentproof.domain.enums import ModelBackend
from agentproof.evidence.artifacts import ArtifactNotFound
from agentproof.evidence.gcs import FakeGcsBucket, GcsArtifactStore
from agentproof.harness.model import DirectModelAccess, ModelRequest, bind_model_access
from agentproof.sandbox.types import GKE_GVISOR, LOCAL_DOCKER_DEV, InvalidWorkload

RECORDED = Path(__file__).resolve().parents[1] / "recorded"


class _Resp:
    def __init__(self, body: dict) -> None:
        self._body = body

    def json(self) -> dict:
        return self._body


class _Http:
    def __init__(self, body: dict) -> None:
        self.body = body
        self.calls: list[dict] = []

    def post(self, url, json, headers, timeout):
        self.calls.append(
            {"url": url, "json": json, "timeout": timeout, "auth": "Authorization" in headers}
        )
        return _Resp(self.body)


def _recorded(name: str) -> dict:
    return json.loads((RECORDED / name).read_text(encoding="utf-8"))


def test_gcs_put_get_round_trip() -> None:
    store = GcsArtifactStore(FakeGcsBucket("ap-test"))
    data = b"export-bytes"
    ref = store.put(data, kind="export")
    assert ref.digest == store.put(data, kind="log").digest
    assert ref.uri.startswith("gs://ap-test/sha256/")
    assert store.get(ref.digest) == data


def test_gcs_missing_digest() -> None:
    store = GcsArtifactStore(FakeGcsBucket())
    with pytest.raises(ArtifactNotFound):
        store.get("ab" * 32)


def test_gcs_kind_required() -> None:
    store = GcsArtifactStore(FakeGcsBucket())
    with pytest.raises(ValueError):
        store.put(b"x", kind="")


def test_direct_recorded_http_pins_and_records_usage() -> None:
    http = _Http(_recorded("openai_chat_write.json"))
    access = DirectModelAccess(
        pinned_model="gpt-4.1-mini", api_key="sk-test", http=http, timeout_s=5
    )
    result = access.complete(
        ModelRequest(requested_model="gpt-4.1-mini", messages=[{"role": "user", "content": "fix"}])
    )
    assert result.tool == "write"
    assert result.args["path"] == "/workspace/app.py"
    assert result.usage_missing is False
    assert result.usage == {"prompt_tokens": 11, "completion_tokens": 4}
    assert result.cached is False
    assert result.fallback_used is False
    assert result.requested_model == "gpt-4.1-mini"
    assert result.effective_model == "gpt-4.1-mini"
    assert http.calls[0]["json"]["model"] == "gpt-4.1-mini"
    assert http.calls[0]["timeout"] == 5
    assert "sk-test" not in str(http.calls)


def test_direct_missing_usage_is_not_zero() -> None:
    access = DirectModelAccess(
        pinned_model="gpt-4.1-mini",
        api_key="sk-test",
        http=_Http(_recorded("openai_chat_submit_no_usage.json")),
    )
    result = access.complete(ModelRequest(requested_model="gpt-4.1-mini", messages=[]))
    assert result.tool == "submit"
    assert result.done is True
    assert result.usage_missing is True
    assert result.usage is None


def test_direct_pin_mismatch_is_not_fallback() -> None:
    access = DirectModelAccess(
        pinned_model="gpt-4.1-mini",
        api_key="sk-test",
        http=_Http(_recorded("openai_chat_write.json")),
    )
    with pytest.raises(InvalidWorkload, match="pin"):
        access.complete(ModelRequest(requested_model="gpt-other", messages=[]))


def test_direct_without_client_refuses_live_call() -> None:
    access = DirectModelAccess(pinned_model="gpt-4.1-mini", api_key="sk-test")
    with pytest.raises(InvalidWorkload, match="no HTTP client"):
        access.complete(ModelRequest(requested_model="gpt-4.1-mini", messages=[]))


def test_direct_still_blocked_on_local_docker_dev() -> None:
    with pytest.raises(InvalidWorkload, match="local-docker-dev"):
        bind_model_access(ModelBackend.DIRECT, LOCAL_DOCKER_DEV)


def test_direct_on_gke_requires_injected_client() -> None:
    with pytest.raises(InvalidWorkload, match="injected"):
        bind_model_access(ModelBackend.DIRECT, GKE_GVISOR)
