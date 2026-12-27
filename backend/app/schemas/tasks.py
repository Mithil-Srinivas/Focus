"""Normalized task request and response schemas."""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import Priority, TaskSource, ensure_utc


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source: TaskSource
    external_id: str
    title: str
    description: str | None = None
    due_date: str | None = None
    due_datetime: datetime | None = None
    has_due_time: bool = False
    priority: Priority = Priority.NONE
    priority_rank: int = 0
    is_completed: bool = False
    status_label: str | None = None
    completed_at: datetime | None = None
    project_external_id: str | None = None
    project_name: str | None = None
    labels: list[str] = Field(default_factory=list)
    external_url: str | None = None
    external_updated_at: datetime | None = None
    last_synced_at: datetime
    updated_at: datetime
    version: int
    is_deleted_remotely: bool = False

    @field_validator("due_datetime", "completed_at", "external_updated_at", "last_synced_at", "updated_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class TaskListResponse(BaseModel):
    tasks: list[TaskResponse]
    total: int
    server_time: datetime


class CreateTaskRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=10000)
    source: TaskSource | None = None  # Falls back to user preference (default: todoist)
    project_external_id: str | None = None
    due_date: str | None = None  # YYYY-MM-DD
    due_datetime: datetime | None = None
    priority: Priority = Priority.NONE
    labels: list[str] = Field(default_factory=list)
    client_request_id: str | None = Field(default=None, min_length=1, max_length=128)
    parse_natural_date: bool = True

    @field_validator("title")
    @classmethod
    def _strip_title(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Task title cannot be blank.")
        return stripped

    @field_validator("due_date")
    @classmethod
    def _validate_due_date(cls, v: str | None) -> str | None:
        if v is None:
            return None
        date.fromisoformat(v)
        return v


class UpdateTaskRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=10000)
    due_date: str | None = None  # YYYY-MM-DD; set clear_due=True to remove
    due_datetime: datetime | None = None
    clear_due: bool = False
    priority: Priority | None = None
    labels: list[str] | None = None
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, v: str | None) -> str | None:
        if v is None:
            return None
        stripped = v.strip()
        if not stripped:
            raise ValueError("Task title cannot be blank.")
        return stripped

    @field_validator("due_date")
    @classmethod
    def _validate_due_date(cls, v: str | None) -> str | None:
        if v is None:
            return None
        date.fromisoformat(v)
        return v


class TaskStateActionRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)
