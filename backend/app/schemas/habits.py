"""Pydantic schemas for the dedicated Habits system (separate from Learning and Tasks)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ensure_utc


class HabitCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    weekly_target: int = Field(default=2, ge=1, le=14)
    estimated_duration_minutes: int | None = Field(default=None, ge=1, le=600)
    is_active: bool = True
    notes: str | None = Field(default=None, max_length=2000)


class HabitUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    weekly_target: int | None = Field(default=None, ge=1, le=14)
    estimated_duration_minutes: int | None = Field(default=None, ge=1, le=600)
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)


class HabitSessionCreateRequest(BaseModel):
    session_date: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Local date YYYY-MM-DD; defaults to today in user timezone.",
    )
    duration_minutes: int | None = Field(default=None, ge=1, le=600)
    notes: str | None = Field(default=None, max_length=1000)


class HabitSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    habit_id: str
    session_date: str
    occurred_at: datetime
    duration_minutes: int | None = None
    notes: str | None = None
    created_at: datetime

    @field_validator("occurred_at", "created_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class HabitStatsResponse(BaseModel):
    week_start: str  # Monday YYYY-MM-DD
    week_end: str  # Sunday YYYY-MM-DD
    completed_this_week: int
    remaining_this_week: int
    completed_today: bool
    last_session_date: str | None = None
    days_since_last_session: int | None = None
    pace_status: Literal["completed_week", "on_track", "behind", "due_today", "paused"]
    total_sessions: int


class HabitResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    weekly_target: int
    estimated_duration_minutes: int | None = None
    is_active: bool
    notes: str | None = None
    stats: HabitStatsResponse
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v
