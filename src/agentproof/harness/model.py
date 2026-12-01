"""ModelAccess port, fake backend, and evaluation-safe telemetry (AD-008)."""

from __future__ import annotations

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
    def complete(self, request: ModelRequest) -> ModelCallResult:
        raise RuntimeError("direct backend is not implemented in Phase 2")


def bind_model_access(
    backend: ModelBackend,
    profile: str,
    *,
    plan: list[dict[str, Any]] | None = None,
) -> ModelAccess:
    if profile == LOCAL_DOCKER_DEV and backend == ModelBackend.DIRECT:
        raise InvalidWorkload("direct ModelAccess is blocked on local-docker-dev")
    if backend == ModelBackend.FAKE:
        return FakeModelAccess(plan or [])
    if backend == ModelBackend.DIRECT:
        return DirectModelAccess()
    raise InvalidWorkload(f"unsupported model backend {backend}")
