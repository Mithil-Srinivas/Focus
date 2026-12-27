"""Synchronization status and trigger schemas."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from app.schemas.common import SyncStatus, TaskSource, ensure_utc


class SyncStateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: TaskSource
    status: SyncStatus
    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None
    next_allowed_sync_at: datetime | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None
    items_synced: int = 0

    @field_validator("last_attempt_at", "last_success_at", "next_allowed_sync_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class SyncTriggerRequest(BaseModel):
    source: TaskSource | None = None
    force: bool = False


class SyncResultItem(BaseModel):
    source: TaskSource
    skipped: bool = False
    reason: str | None = None
    status: SyncStatus
    projects_synced: int = 0
    tasks_synced: int = 0
    tasks_marked_removed: int = 0
    error_code: str | None = None
    error_message: str | None = None


class SyncTriggerResponse(BaseModel):
    results: list[SyncResultItem]
    sync_status: list[SyncStateResponse]


class WebhookAckResponse(BaseModel):
    accepted: bool
    source: TaskSource
    scheduled: bool
