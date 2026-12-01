"""ModelAccess port, fake backend, and evaluation-safe telemetry (AD-008)."""

from __future__ import annotations

import json
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from agentproof.domain.enums import ModelBackend
from agentproof.sandbox.types import LOCAL_DOCKER_DEV, InvalidWorkload


class ModelRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    requested_model: str
    messages: list[dict[str, str]]
    backend: ModelBackend = ModelBackend.FAKE


class ModelCallResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    requested_model: str
    effective_model: str
    tool: str | None
    args: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, int] | None = None
    usage_missing: bool = True
    cached: bool = False
    fallback_used: bool = False
    done: bool = False


class ModelAccess(Protocol):
    def complete(self, request: ModelRequest) -> ModelCallResult: ...


class FakeModelAccess:
    """Deterministic replay of a recorded plan. No provider HTTP."""

    def __init__(self, plan: list[dict[str, Any]]) -> None:
        self.plan = list(plan)
        self._i = 0

    def complete(self, request: ModelRequest) -> ModelCallResult:
        if self._i >= len(self.plan):
            return ModelCallResult(
                requested_model=request.requested_model,
                effective_model="fake",
                tool=None,
                done=True,
                usage_missing=True,
            )
        step = self.plan[self._i]
        self._i += 1
        return ModelCallResult(
            requested_model=request.requested_model,
            effective_model="fake",
            tool=step["tool"],
            args=dict(step.get("args") or {}),
            usage_missing=True,
            cached=False,
            fallback_used=False,
            done=step["tool"] == "submit",
        )


class DirectModelAccess:
    """OpenAI-compatible chat completions. Pin, timeout, usage-or-missing (P6.11).

    Live HTTP is never opened unless an http client is injected. Recorded-response
    tests do not incur provider cost.
    """

    def __init__(
        self,
        *,
        pinned_model: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        timeout_s: float = 30,
        http=None,
    ) -> None:
        if not api_key:
            raise InvalidWorkload("direct ModelAccess requires an API key")
        if not pinned_model:
            raise InvalidWorkload("direct ModelAccess requires a pinned model")
        self.pinned_model = pinned_model
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.http = http

    def complete(self, request: ModelRequest) -> ModelCallResult:
        if request.requested_model != self.pinned_model:
            raise InvalidWorkload("requested model does not match pin; no unplanned fallback")
        if self.http is None:
            raise InvalidWorkload("direct ModelAccess has no HTTP client; refusing live call")
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.pinned_model,
            "messages": list(request.messages),
            "tools": [
                {
                    "type": "function",
                    "function": {"name": "write", "parameters": {"type": "object"}},
                },
                {
                    "type": "function",
                    "function": {"name": "submit", "parameters": {"type": "object"}},
                },
            ],
        }
        response = self.http.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout_s,
        )
        body = response.json()
        effective = str(body.get("model") or self.pinned_model)
        usage_raw = body.get("usage")
        usage = None
        usage_missing = True
        if isinstance(usage_raw, dict):
            prompt = usage_raw.get("prompt_tokens")
            completion = usage_raw.get("completion_tokens")
            if isinstance(prompt, int) and isinstance(completion, int):
                usage = {"prompt_tokens": prompt, "completion_tokens": completion}
                usage_missing = False
        tool, args, done = _tool_from_openai(body)
        return ModelCallResult(
            requested_model=request.requested_model,
            effective_model=effective,
            tool=tool,
            args=args,
            usage=usage,
            usage_missing=usage_missing,
            cached=False,
            fallback_used=False,
            done=done,
        )


def _tool_from_openai(body: dict) -> tuple[str | None, dict[str, Any], bool]:
    choices = body.get("choices") or []
    if not choices:
        return None, {}, True
    message = choices[0].get("message") or {}
    calls = message.get("tool_calls") or []
    if not calls:
        return None, {}, True
    fn = calls[0].get("function") or {}
    name = fn.get("name")
    raw_args = fn.get("arguments") or "{}"
    try:
        args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
    except json.JSONDecodeError:
        args = {}
    return name, args, name == "submit"


def bind_model_access(
    backend: ModelBackend,
    profile: str,
    *,
    plan: list[dict[str, Any]] | None = None,
    direct: DirectModelAccess | None = None,
) -> ModelAccess:
    if profile == LOCAL_DOCKER_DEV and backend == ModelBackend.DIRECT:
        raise InvalidWorkload("direct ModelAccess is blocked on local-docker-dev")
    if backend == ModelBackend.FAKE:
        return FakeModelAccess(plan or [])
    if backend == ModelBackend.DIRECT:
        if direct is None:
            raise InvalidWorkload("direct ModelAccess requires an injected client")
        return direct
    raise InvalidWorkload(f"unsupported model backend {backend}")
