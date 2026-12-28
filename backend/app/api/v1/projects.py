"""Project listing and app-specific metadata endpoints."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import AuthPrincipal, get_db_session, require_client_auth
from app.db.models import ClickUpDocCacheModel, ProjectModel, TaskModel
from app.errors import NotFoundError
from app.schemas.common import TaskSource, ensure_utc
from app.schemas.projects import (
    ProjectListResponse,
    ProjectResponse,
    UpdateProjectMetadataRequest,
)

router = APIRouter(prefix="/projects", tags=["projects"])


def _load_open_counts(session: Session) -> dict[tuple[str, str], int]:
    rows = session.execute(
        select(TaskModel.source, TaskModel.project_external_id, func.count(TaskModel.id))
        .where(
            TaskModel.is_completed.is_(False),
            TaskModel.is_deleted_remotely.is_(False),
            TaskModel.project_external_id.is_not(None),
        )
        .group_by(TaskModel.source, TaskModel.project_external_id)
    ).all()
    return {(r[0], str(r[1])): int(r[2]) for r in rows}


def _to_response(project: ProjectModel, counts: dict[tuple[str, str], int]) -> ProjectResponse:
    return ProjectResponse(
        id=project.id,
        source=TaskSource(project.source),
        external_id=project.external_id,
        name=project.name,
        parent_name=project.parent_name,
        external_url=project.external_url,
        is_active=project.is_active,
        pinned=project.pinned,
        notes=project.notes,
        open_task_count=counts.get((project.source, project.external_id), 0),
        last_synced_at=project.last_synced_at,
    )


@router.get("", response_model=ProjectListResponse)
def list_projects(
    source: TaskSource | None = None,
    active_only: bool = False,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> ProjectListResponse:
    conditions = []
    if source is not None:
        conditions.append(ProjectModel.source == source.value)
    if active_only:
        conditions.append(ProjectModel.is_active.is_(True))

    projects = session.scalars(
        select(ProjectModel)
        .where(*conditions)
        .order_by(ProjectModel.pinned.desc(), ProjectModel.name.asc())
    ).all()
    counts = _load_open_counts(session)
    return ProjectListResponse(projects=[_to_response(p, counts) for p in projects])


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project_metadata(
    project_id: str,
    payload: UpdateProjectMetadataRequest,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> ProjectResponse:
    project = session.get(ProjectModel, project_id)
    if project is None:
        raise NotFoundError("Project not found.")

    if payload.is_active is not None:
        project.is_active = payload.is_active
    if payload.pinned is not None:
        project.pinned = payload.pinned
    if payload.notes is not None:
        project.notes = payload.notes

    session.commit()
    session.refresh(project)
    counts = _load_open_counts(session)
    return _to_response(project, counts)


class ProjectDocCacheResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    doc_id: str
    workspace_id: str
    parent_type: str
    parent_id: str
    name: str
    content_excerpt: str | None = None
    date_updated_ms: str | None = None
    last_synced_at: datetime
    fetch_error: str | None = None

    @field_validator("last_synced_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


@router.get("/docs", response_model=list[ProjectDocCacheResponse])
def list_cached_project_docs(
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> list[ProjectDocCacheResponse]:
    """List cached read-only ClickUp Project Docs used as task recommendation context."""
    rows = session.scalars(
        select(ClickUpDocCacheModel).order_by(ClickUpDocCacheModel.name.asc())
    ).all()
    return [ProjectDocCacheResponse.model_validate(r) for r in rows]


@router.post("/docs/refresh")
async def refresh_project_docs(
    request: Request,
    force: bool = Query(default=False),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Refresh read-only ClickUp Project Docs cache (API v3)."""
    docs_service = request.app.state.clickup_docs_service
    result = await docs_service.sync_docs_for_projects(session, force=force)
    planning = getattr(request.app.state, "planning_service", None)
    if planning is not None and result.get("docs_updated", 0) > 0:
        planning.schedule_refresh(force=False)
    return result
