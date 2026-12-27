"""User preference schemas shared across clients."""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import TaskSource, ensure_utc


class PreferencesResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    timezone: str
    default_capture_source: TaskSource
    default_todoist_project_id: str | None = None
    default_clickup_list_id: str | None = None
    upcoming_days: int
    include_important_in_today: bool
    widget_config: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime

    @field_validator("updated_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class UpdatePreferencesRequest(BaseModel):
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    default_capture_source: TaskSource | None = None
    default_todoist_project_id: str | None = None
    default_clickup_list_id: str | None = None
    upcoming_days: int | None = Field(default=None, ge=1, le=90)
    include_important_in_today: bool | None = None
    widget_config: dict[str, Any] | None = None

    @field_validator("timezone")
    @classmethod
    def _validate_tz(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: '{v}'.") from exc
        return v
