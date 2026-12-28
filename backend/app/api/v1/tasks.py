"""Unified task CRUD and completion endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import AuthPrincipal, get_db_session, get_settings_dep, require_client_auth
from app.config import Settings
from app.db.models import TaskModel, utcnow
from app.errors import NotFoundError
from app.schemas.common import TaskSource, ensure_utc
from app.schemas.tasks import (
    CreateTaskRequest,
    TaskListResponse,
    TaskResponse,
    TaskStateActionRequest,
    UpdateTaskRequest,
)
from app.services.tasks import (
    create_task_write_through,
    set_task_completed_write_through,
    update_task_write_through,
)

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=TaskListResponse)
def list_tasks(
    source: TaskSource | None = None,
    project_external_id: str | None = None,
    include_completed: bool = False,
    include_deleted: bool = False,
    updated_since: datetime | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> TaskListResponse:
    conditions = []
    if source is not None:
        conditions.append(TaskModel.source == source.value)
    if project_external_id is not None:
        conditions.append(TaskModel.project_external_id == project_external_id)
    if not include_completed:
        conditions.append(TaskModel.is_completed.is_(False))
    if not include_deleted:
        conditions.append(TaskModel.is_deleted_remotely.is_(False))
    if updated_since is not None:
        conditions.append(TaskModel.updated_at > ensure_utc(updated_since))

    total = session.scalar(select(func.count(TaskModel.id)).where(*conditions)) or 0
    rows = session.scalars(
        select(TaskModel)
        .where(*conditions)
        .order_by(TaskModel.due_date.asc().nulls_last(), TaskModel.priority_rank.desc(), TaskModel.title.asc())
        .limit(limit)
        .offset(offset)
    ).all()

    return TaskListResponse(
        tasks=[TaskResponse.model_validate(r) for r in rows],
        total=int(total),
        server_time=utcnow(),
    )


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(
    task_id: str,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    task = session.get(TaskModel, task_id)
    if task is None:
        raise NotFoundError("Task not found.")
    return TaskResponse.model_validate(task)


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: CreateTaskRequest,
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings_dep),
) -> TaskResponse:
    record = await create_task_write_through(
        session,
        providers=request.app.state.providers,
        settings=settings,
        payload=payload,
    )
    return TaskResponse.model_validate(record)


@router.patch("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: str,
    payload: UpdateTaskRequest,
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    record = await update_task_write_through(
        session,
        providers=request.app.state.providers,
        task_id=task_id,
        payload=payload,
    )
    return TaskResponse.model_validate(record)


@router.post("/{task_id}/complete", response_model=TaskResponse)
async def complete_task(
    task_id: str,
    request: Request,
    payload: TaskStateActionRequest | None = None,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    expected_version = payload.expected_version if payload else None
    record = await set_task_completed_write_through(
        session,
        providers=request.app.state.providers,
        task_id=task_id,
        completed=True,
        expected_version=expected_version,
    )
    # Non-blocking: refresh cached planning suggestions if cooldown allows.
    planning_service = getattr(request.app.state, "planning_service", None)
    if planning_service is not None:
        planning_service.schedule_refresh(force=False)
    return TaskResponse.model_validate(record)


@router.post("/{task_id}/reopen", response_model=TaskResponse)
async def reopen_task(
    task_id: str,
    request: Request,
    payload: TaskStateActionRequest | None = None,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    expected_version = payload.expected_version if payload else None
    record = await set_task_completed_write_through(
        session,
        providers=request.app.state.providers,
        task_id=task_id,
        completed=False,
        expected_version=expected_version,
    )
    return TaskResponse.model_validate(record)
