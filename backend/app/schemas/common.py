"""Shared enums, helpers, and error response envelopes."""

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class TaskSource(StrEnum):
    TODOIST = "todoist"
    CLICKUP = "clickup"


class Priority(StrEnum):
    URGENT = "urgent"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"


PRIORITY_RANK: dict[Priority, int] = {
    Priority.URGENT: 4,
    Priority.HIGH: 3,
    Priority.MEDIUM: 2,
    Priority.LOW: 1,
    Priority.NONE: 0,
}


class SyncStatus(StrEnum):
    IDLE = "idle"
    SYNCING = "syncing"
    OK = "ok"
    ERROR = "error"
    UNCONFIGURED = "unconfigured"


def priority_to_rank(priority: Priority) -> int:
    return PRIORITY_RANK[priority]


def ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] = {}


class ErrorEnvelope(BaseModel):
    error: ErrorDetail
