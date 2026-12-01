"""Create/get immutable version rows. PUT/PATCH are not registered (405)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agentproof.api.auth import require_api_key
from agentproof.api.deps import get_session
from agentproof.api.schemas import (
    AgentVersionCreate,
    AgentVersionRead,
    EnvironmentVersionCreate,
    EnvironmentVersionRead,
    TaskVersionCreate,
    TaskVersionRead,
    VerifierVersionCreate,
    VerifierVersionRead,
)
from agentproof.db.models.versions import (
    AgentVersionRow,
    EnvironmentVersionRow,
    TaskVersionRow,
    VerifierVersionRow,
)
from agentproof.domain.ids import new_id

router = APIRouter(prefix="/v1", dependencies=[Depends(require_api_key)])
SessionDep = Annotated[Session, Depends(get_session)]


def _get_or_404(session: Session, model: type, version_id: UUID):
    row = session.get(model, version_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not found")
    return row


@router.post("/verifier-versions", status_code=status.HTTP_201_CREATED)
def create_verifier(body: VerifierVersionCreate, session: SessionDep) -> VerifierVersionRead:
    row = VerifierVersionRow(id=new_id(), name=body.name)
    session.add(row)
    session.commit()
    session.refresh(row)
    return VerifierVersionRead(id=row.id, name=row.name, created_at=row.created_at)


@router.get("/verifier-versions/{version_id}")
def get_verifier(version_id: UUID, session: SessionDep) -> VerifierVersionRead:
    row = _get_or_404(session, VerifierVersionRow, version_id)
    return VerifierVersionRead(id=row.id, name=row.name, created_at=row.created_at)


@router.post("/task-versions", status_code=status.HTTP_201_CREATED)
def create_task(body: TaskVersionCreate, session: SessionDep) -> TaskVersionRead:
    row = TaskVersionRow(
        id=new_id(),
        objective=body.objective,
        verifier_version_id=body.verifier_version_id,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="verifier_version_id does not exist",
        ) from None
    session.refresh(row)
    return TaskVersionRead(
        id=row.id,
        objective=row.objective,
        verifier_version_id=row.verifier_version_id,
        created_at=row.created_at,
    )


@router.get("/task-versions/{version_id}")
def get_task(version_id: UUID, session: SessionDep) -> TaskVersionRead:
    row = _get_or_404(session, TaskVersionRow, version_id)
    return TaskVersionRead(
        id=row.id,
        objective=row.objective,
        verifier_version_id=row.verifier_version_id,
        created_at=row.created_at,
    )


@router.post("/agent-versions", status_code=status.HTTP_201_CREATED)
def create_agent(body: AgentVersionCreate, session: SessionDep) -> AgentVersionRead:
    row = AgentVersionRow(id=new_id(), adapter_name=body.adapter_name)
    session.add(row)
    session.commit()
    session.refresh(row)
    return AgentVersionRead(
        id=row.id, adapter_name=row.adapter_name, created_at=row.created_at
    )


@router.get("/agent-versions/{version_id}")
def get_agent(version_id: UUID, session: SessionDep) -> AgentVersionRead:
    row = _get_or_404(session, AgentVersionRow, version_id)
    return AgentVersionRead(
        id=row.id, adapter_name=row.adapter_name, created_at=row.created_at
    )


@router.post("/environment-versions", status_code=status.HTTP_201_CREATED)
def create_environment(
    body: EnvironmentVersionCreate, session: SessionDep
) -> EnvironmentVersionRead:
    row = EnvironmentVersionRow(
        id=new_id(),
        image_digest=body.image_digest,
        platform=body.platform,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return EnvironmentVersionRead(
        id=row.id,
        image_digest=row.image_digest,
        platform=row.platform,
        created_at=row.created_at,
    )


@router.get("/environment-versions/{version_id}")
def get_environment(version_id: UUID, session: SessionDep) -> EnvironmentVersionRead:
    row = _get_or_404(session, EnvironmentVersionRow, version_id)
    return EnvironmentVersionRead(
        id=row.id,
        image_digest=row.image_digest,
        platform=row.platform,
        created_at=row.created_at,
    )
