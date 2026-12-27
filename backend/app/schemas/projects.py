"""Project metadata schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import TaskSource, ensure_utc


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source: TaskSource
    external_id: str
    name: str
    parent_name: str | None = None
    external_url: str | None = None
    is_active: bool = True
    pinned: bool = False
    notes: str | None = None
    open_task_count: int = 0
    last_synced_at: datetime

    @field_validator("last_synced_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class ProjectListResponse(BaseModel):
    projects: list[ProjectResponse]


class UpdateProjectMetadataRequest(BaseModel):
    is_active: bool | None = None
    pinned: bool | None = None
    notes: str | None = Field(default=None, max_length=5000)
