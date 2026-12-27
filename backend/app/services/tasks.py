"""Authoritative write-through task operations with conflict detection and idempotency."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import IdempotencyKeyModel, ProjectModel, TaskModel, utcnow
from app.errors import (
    ConflictError,
    IntegrationNotConfiguredError,
    NotFoundError,
)
from app.integrations.base import (
    CreateExternalTask,
    ProjectContext,
    TaskProvider,
    UpdateExternalTask,
)
from app.schemas.common import TaskSource
from app.schemas.tasks import CreateTaskRequest, TaskResponse, UpdateTaskRequest
from app.services.natural_date import parse_natural_due_date
from app.services.preferences import get_or_create_preferences
from app.services.sync import upsert_external_task


def _get_provider(providers: dict[TaskSource, TaskProvider], source: TaskSource) -> TaskProvider:
    provider = providers.get(source)
    if provider is None or not provider.is_configured():
        raise IntegrationNotConfiguredError(source.value)
    return provider


def _get_project_context(session: Session, task: TaskModel) -> tuple[ProjectContext | None, str | None]:
    if not task.project_external_id:
        return None, task.project_name
    project = session.scalar(
        select(ProjectModel).where(
            ProjectModel.source == task.source,
            ProjectModel.external_id == task.project_external_id,
        )
    )
    if project is None:
        return None, task.project_name
    return (
        ProjectContext(
            external_id=project.external_id,
            default_open_status=project.default_open_status,
            default_closed_status=project.default_closed_status,
            statuses=list(project.statuses or []),
        ),
        project.name,
    )


def _check_expected_version(task: TaskModel, expected_version: int | None) -> None:
    if expected_version is not None and task.version != expected_version:
        raise ConflictError(
            f"Task has been modified since version {expected_version}.",
            details={"current_task": TaskResponse.model_validate(task).model_dump(mode="json")},
        )


async def create_task_write_through(
    session: Session,
    *,
    providers: dict[TaskSource, TaskProvider],
    settings: Settings,
    payload: CreateTaskRequest,
) -> TaskModel:
    # Idempotent replay protection for flaky mobile/desktop retries.
    if payload.client_request_id:
        existing_key = session.get(IdempotencyKeyModel, payload.client_request_id)
        if existing_key is not None:
            existing_task = session.get(TaskModel, existing_key.task_id)
            if existing_task is not None:
                return existing_task

    prefs = get_or_create_preferences(session, settings)
    source = payload.source or TaskSource(prefs.default_capture_source)
    provider = _get_provider(providers, source)

    project_external_id = (payload.project_external_id or "").strip() or None
    if not project_external_id:
        if source == TaskSource.TODOIST:
            project_external_id = (
                (prefs.default_todoist_project_id or "").strip()
                or (settings.default_todoist_project_id or "").strip()
                or None
            )
        elif source == TaskSource.CLICKUP:
            project_external_id = (
                (prefs.default_clickup_list_id or "").strip()
                or (settings.default_clickup_list_id or "").strip()
                or None
            )

    title = payload.title
    due_date = payload.due_date
    due_datetime = payload.due_datetime
    use_native_quick_add = False

    if payload.parse_natural_date and due_date is None and due_datetime is None:
        if source == TaskSource.TODOIST:
            # Delegate directly to Todoist's official /tasks/quick parser (dates, times, p1-p4, @labels, #project).
            use_native_quick_add = (
                not payload.description
                and not payload.labels
                and project_external_id is None
            )
        else:
            # ClickUp has no server-side due_string parser, so parse date & time deterministically here.
            try:
                tz = ZoneInfo(prefs.timezone or settings.default_timezone or "UTC")
            except ZoneInfoNotFoundError:
                tz = ZoneInfo("UTC")
            now_local = datetime.now(timezone.utc).astimezone(tz)
            parsed = parse_natural_due_date(
                title,
                now_local.date(),
                tz=tz,
                now_local=now_local,
            )
            if parsed is not None:
                title = parsed.cleaned_title
                due_date = parsed.due_date
                due_datetime = parsed.due_datetime

    external_task = await provider.create_task(
        CreateExternalTask(
            title=title,
            description=payload.description,
            project_external_id=project_external_id,
            due_date=due_date,
            due_datetime=due_datetime,
            priority=payload.priority,
            labels=payload.labels,
            use_native_quick_add=use_native_quick_add,
        )
    )

    project_name: str | None = external_task.project_name
    if not project_name and external_task.project_external_id:
        proj = session.scalar(
            select(ProjectModel).where(
                ProjectModel.source == source.value,
                ProjectModel.external_id == external_task.project_external_id,
            )
        )
        if proj is not None:
            project_name = proj.name

    now = utcnow()
    record = upsert_external_task(session, external_task, synced_at=now, project_name=project_name)
    session.flush()

    if payload.client_request_id:
        session.add(IdempotencyKeyModel(key=payload.client_request_id, task_id=record.id))

    session.commit()
    session.refresh(record)
    return record


async def update_task_write_through(
    session: Session,
    *,
    providers: dict[TaskSource, TaskProvider],
    task_id: str,
    payload: UpdateTaskRequest,
) -> TaskModel:
    task = session.get(TaskModel, task_id)
    if task is None:
        raise NotFoundError("Task not found.")

    _check_expected_version(task, payload.expected_version)

    source = TaskSource(task.source)
    provider = _get_provider(providers, source)
    project_ctx, project_name = _get_project_context(session, task)

    updated_external = await provider.update_task(
        task.external_id,
        UpdateExternalTask(
            title=payload.title,
            description=payload.description,
            due_date=payload.due_date,
            due_datetime=payload.due_datetime,
            clear_due=payload.clear_due,
            priority=payload.priority,
            labels=payload.labels,
        ),
        project=project_ctx,
    )

    record = upsert_external_task(
        session,
        updated_external,
        synced_at=utcnow(),
        project_name=project_name,
    )
    session.commit()
    session.refresh(record)
    return record


async def set_task_completed_write_through(
    session: Session,
    *,
    providers: dict[TaskSource, TaskProvider],
    task_id: str,
    completed: bool,
    expected_version: int | None = None,
) -> TaskModel:
    task = session.get(TaskModel, task_id)
    if task is None:
        raise NotFoundError("Task not found.")

    _check_expected_version(task, expected_version)

    source = TaskSource(task.source)
    provider = _get_provider(providers, source)
    project_ctx, project_name = _get_project_context(session, task)

    updated_external = await provider.set_completed(
        task.external_id,
        completed,
        project=project_ctx,
    )

    now = utcnow()
    if updated_external is not None:
        record = upsert_external_task(
            session,
            updated_external,
            synced_at=now,
            project_name=project_name,
        )
    else:
        # Upstream returned 204 No Content (e.g., Todoist /close, /reopen).
        if task.is_completed != completed or task.is_deleted_remotely:
            task.is_completed = completed
            task.status_label = "completed" if completed else None
            task.completed_at = now if completed else None
            task.is_deleted_remotely = False
            task.updated_at = now
            task.version += 1
        task.last_synced_at = now
        record = task

    session.commit()
    session.refresh(record)
    return record
