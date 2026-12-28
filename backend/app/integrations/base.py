"""Provider protocol and normalized external transfer objects."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.schemas.common import Priority, TaskSource


@dataclass(frozen=True)
class ExternalProject:
    source: TaskSource
    external_id: str
    name: str
    parent_name: str | None = None
    external_url: str | None = None
    workspace_id: str | None = None
    space_id: str | None = None
    folder_id: str | None = None
    default_open_status: str | None = None
    default_closed_status: str | None = None
    statuses: list[dict[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class ExternalTask:
    source: TaskSource
    external_id: str
    title: str
    description: str | None = None
    due_date: str | None = None  # YYYY-MM-DD
    due_datetime: datetime | None = None
    has_due_time: bool = False
    priority: Priority = Priority.NONE
    is_completed: bool = False
    status_label: str | None = None
    completed_at: datetime | None = None
    project_external_id: str | None = None
    project_name: str | None = None
    labels: list[str] = field(default_factory=list)
    order_index: float | None = None
    external_url: str | None = None
    external_updated_at: datetime | None = None


@dataclass(frozen=True)
class CreateExternalTask:
    title: str
    description: str | None = None
    project_external_id: str | None = None
    due_date: str | None = None
    due_datetime: datetime | None = None
    priority: Priority = Priority.NONE
    labels: list[str] = field(default_factory=list)
    use_native_quick_add: bool = False


@dataclass(frozen=True)
class UpdateExternalTask:
    title: str | None = None
    description: str | None = None
    due_date: str | None = None
    due_datetime: datetime | None = None
    clear_due: bool = False
    priority: Priority | None = None
    labels: list[str] | None = None


@dataclass(frozen=True)
class ProjectContext:
    external_id: str
    default_open_status: str | None = None
    default_closed_status: str | None = None
    statuses: list[dict[str, str]] = field(default_factory=list)


class TaskProvider(Protocol):
    """Contract implemented by every external task platform integration."""

    source: TaskSource

    def is_configured(self) -> bool: ...

    async def fetch_projects(self) -> list[ExternalProject]: ...

    async def fetch_tasks(self) -> list[ExternalTask]: ...

    async def create_task(self, payload: CreateExternalTask) -> ExternalTask: ...

    async def update_task(
        self,
        external_id: str,
        payload: UpdateExternalTask,
        project: ProjectContext | None = None,
    ) -> ExternalTask: ...

    async def set_completed(
        self,
        external_id: str,
        completed: bool,
        project: ProjectContext | None = None,
    ) -> ExternalTask | None:
        """Complete or reopen a task upstream.

        May return the refreshed ExternalTask or None if the upstream API returns 204 No Content.
        """
        ...
