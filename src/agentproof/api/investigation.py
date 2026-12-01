"""Attempt timeline and finding endpoints (Phase 5)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from agentproof.api.auth import require_api_key
from agentproof.api.deps import get_session
from agentproof.campaign.diff import first_divergence
from agentproof.campaign.finding import record_finding
from agentproof.campaign.timeline import attempt_timeline
from agentproof.domain.enums import FindingLabel

router = APIRouter(prefix="/v1", dependencies=[Depends(require_api_key)])
SessionDep = Annotated[Session, Depends(get_session)]


class FindingCreate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    label: FindingLabel
    statement: str = Field(min_length=1)
    linked_attempt_ids: list[UUID] = Field(default_factory=list)


class FindingRead(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    campaign_id: UUID
    label: str
    statement: str
    linked_attempt_ids: list[str]


@router.get("/attempts/{attempt_id}/timeline")
def get_timeline(attempt_id: UUID, session: SessionDep) -> dict:
    try:
        return attempt_timeline(session, attempt_id)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found") from None


@router.get("/attempts/{left_id}/diff/{right_id}")
def get_diff(left_id: UUID, right_id: UUID, session: SessionDep) -> dict:
    try:
        return first_divergence(session, left_id, right_id)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found") from None


@router.post("/campaigns/{campaign_id}/findings", status_code=status.HTTP_201_CREATED)
def create_finding(
    campaign_id: UUID, body: FindingCreate, session: SessionDep
) -> FindingRead:
    try:
        row = record_finding(
            session,
            campaign_id=campaign_id,
            label=body.label,
            statement=body.statement,
            linked_attempt_ids=body.linked_attempt_ids,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from None
    return FindingRead(
        id=row.id,
        campaign_id=row.campaign_id,
        label=row.label,
        statement=row.statement,
        linked_attempt_ids=row.linked_attempt_ids,
    )
