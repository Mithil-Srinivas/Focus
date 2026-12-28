"""Deterministic dashboard bucketing shared by Windows and Android clients."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ProjectModel, TaskModel, utcnow
from app.errors import ValidationAppError
from app.schemas.common import Priority, TaskSource, ensure_utc
from app.schemas.dashboard import ActiveProjectSummary, DashboardResponse
from app.schemas.projects import ProjectResponse
from app.schemas.sync import SyncStateResponse
from app.schemas.tasks import TaskResponse
from app.services.clickup_loaf import classify_clickup_projects
from app.services.preferences import get_or_create_preferences


def _resolve_timezone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValidationAppError(f"Unknown IANA timezone: '{tz_name}'.") from exc


def _effective_due_date(task: TaskModel, tz: ZoneInfo) -> date | None:
    if task.has_due_time and task.due_datetime is not None:
        return ensure_utc(task.due_datetime).astimezone(tz).date()  # type: ignore[union-attr]
    if task.due_date:
        try:
            return date.fromisoformat(task.due_date)
        except ValueError:
            return None
    return None


def _due_sort_key(task: TaskModel, tz: ZoneInfo) -> tuple[date, int, str]:
    due = _effective_due_date(task, tz) or date.max
    return (due, -task.priority_rank, task.title.lower())


def _today_sort_key(task: TaskModel, tz: ZoneInfo) -> tuple[int, int, str, str]:
    due = _effective_due_date(task, tz)
    is_unscheduled = 1 if due is None else 0
    time_key = (
        ensure_utc(task.due_datetime).astimezone(tz).strftime("%H:%M")  # type: ignore[union-attr]
        if task.has_due_time and task.due_datetime is not None
        else "99:99"
    )
    return (is_unscheduled, -task.priority_rank, time_key, task.title.lower())


def build_dashboard(
    session: Session,
    *,
    settings: Settings,
    sync_statuses: list[SyncStateResponse],
    tz_override: str | None = None,
    upcoming_days_override: int | None = None,
    now_utc: datetime | None = None,
) -> DashboardResponse:
    prefs = get_or_create_preferences(session, settings)
    tz_name = tz_override or prefs.timezone or settings.default_timezone or "UTC"
    tz = _resolve_timezone(tz_name)
    upcoming_days = upcoming_days_override if upcoming_days_override is not None else prefs.upcoming_days

    now = ensure_utc(now_utc or utcnow())
    assert now is not None
    local_today = now.astimezone(tz).date()
    upcoming_cutoff = local_today + timedelta(days=upcoming_days)

    all_clickup_projects = list(
        session.scalars(
            select(ProjectModel).where(ProjectModel.source == TaskSource.CLICKUP.value)
        ).all()
    )
    loaf_cls = classify_clickup_projects(all_clickup_projects, settings)
    excluded_list_ids = loaf_cls.all_excluded_from_normal_tasks

    open_tasks = session.scalars(
        select(TaskModel).where(
            TaskModel.is_completed.is_(False),
            TaskModel.is_deleted_remotely.is_(False),
        )
    ).all()

    overdue: list[TaskModel] = []
    today: list[TaskModel] = []
    upcoming: list[TaskModel] = []
    unscheduled: list[TaskModel] = []

    important_priorities = {Priority.URGENT.value, Priority.HIGH.value}

    for task in open_tasks:
        # Keep `loaf` Habits/Learning/Memory tasks out of the main assignment/deadline dashboard.
        if (
            task.source == TaskSource.CLICKUP.value
            and task.project_external_id
            and task.project_external_id in excluded_list_ids
        ):
            continue
        eff_date = _effective_due_date(task, tz)
        if eff_date is None:
            if prefs.include_important_in_today and task.priority in important_priorities:
                today.append(task)
            else:
                unscheduled.append(task)
            continue

        if eff_date < local_today:
            overdue.append(task)
        elif eff_date == local_today:
            today.append(task)
        elif eff_date <= upcoming_cutoff:
            upcoming.append(task)

    overdue.sort(key=lambda t: _due_sort_key(t, tz))
    today.sort(key=lambda t: _today_sort_key(t, tz))
    upcoming.sort(key=lambda t: _due_sort_key(t, tz))
    unscheduled.sort(key=lambda t: (-t.priority_rank, t.title.lower()))

    # Build Active Projects overview (ClickUp projects by default).
    open_counts_rows = session.execute(
        select(TaskModel.source, TaskModel.project_external_id, func.count(TaskModel.id))
        .where(
            TaskModel.is_completed.is_(False),
            TaskModel.is_deleted_remotely.is_(False),
            TaskModel.project_external_id.is_not(None),
        )
        .group_by(TaskModel.source, TaskModel.project_external_id)
    ).all()
    open_counts: dict[tuple[str, str], int] = {
        (row[0], str(row[1])): int(row[2]) for row in open_counts_rows
    }

    clickup_projects = [
        p
        for p in all_clickup_projects
        if p.is_active and p.external_id not in excluded_list_ids
    ]

    tasks_by_project: dict[str, list[TaskModel]] = {}
    for task in open_tasks:
        if task.source == TaskSource.CLICKUP.value and task.project_external_id:
            tasks_by_project.setdefault(task.project_external_id, []).append(task)

    active_summaries: list[ActiveProjectSummary] = []
    for project in clickup_projects:
        count = open_counts.get((project.source, project.external_id), 0)
        proj_tasks = sorted(
            tasks_by_project.get(project.external_id, []),
            key=lambda t: _due_sort_key(t, tz),
        )[:5]
        proj_resp = ProjectResponse(
            id=project.id,
            source=TaskSource(project.source),
            external_id=project.external_id,
            name=project.name,
            parent_name=project.parent_name,
            external_url=project.external_url,
            is_active=project.is_active,
            pinned=project.pinned,
            notes=project.notes,
            open_task_count=count,
            last_synced_at=project.last_synced_at,
        )
        active_summaries.append(
            ActiveProjectSummary(
                project=proj_resp,
                tasks=[TaskResponse.model_validate(t) for t in proj_tasks],
            )
        )

    active_summaries.sort(
        key=lambda s: (not s.project.pinned, -s.project.open_task_count, s.project.name.lower())
    )

    return DashboardResponse(
        server_time=now,
        timezone=tz_name,
        overdue=[TaskResponse.model_validate(t) for t in overdue],
        today=[TaskResponse.model_validate(t) for t in today],
        upcoming=[TaskResponse.model_validate(t) for t in upcoming],
        unscheduled=[TaskResponse.model_validate(t) for t in unscheduled],
        active_projects=active_summaries,
        sync_status=sync_statuses,
    )
