"""API request/response models for the immutable version registry."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Immutable(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class VerifierVersionCreate(_Immutable):
    name: str = Field(min_length=1)


class VerifierVersionRead(_Immutable):
    id: UUID
    name: str
    created_at: datetime


class TaskVersionCreate(_Immutable):
    objective: str = Field(min_length=1)
    verifier_version_id: UUID


class TaskVersionRead(_Immutable):
    id: UUID
    objective: str
    verifier_version_id: UUID
    created_at: datetime


class AgentVersionCreate(_Immutable):
    adapter_name: str = Field(min_length=1)


class AgentVersionRead(_Immutable):
    id: UUID
    adapter_name: str
    created_at: datetime


class EnvironmentVersionCreate(_Immutable):
    image_digest: str = Field(min_length=1)
    platform: str = Field(min_length=1)


class EnvironmentVersionRead(_Immutable):
    id: UUID
    image_digest: str
    platform: str
    created_at: datetime
