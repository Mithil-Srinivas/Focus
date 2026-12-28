"""Pydantic schemas for the dedicated Learning system (separate from Habits and Tasks)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ensure_utc

TopicStatus = Literal["not_started", "in_progress", "completed"]


class LearningGoalCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1500)
    is_active: bool = True
    notes: str | None = Field(default=None, max_length=2000)
    sort_order: int = 0


class LearningGoalUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1500)
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)
    sort_order: int | None = None


class LearningTopicCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    parent_topic_id: str | None = None
    description: str | None = Field(default=None, max_length=1500)
    status: TopicStatus = "not_started"
    sort_order: int | None = None
    prerequisite_ids: list[str] = Field(default_factory=list)
    notes: str | None = Field(default=None, max_length=2000)


class LearningTopicUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    parent_topic_id: str | None = None
    description: str | None = Field(default=None, max_length=1500)
    status: TopicStatus | None = None
    sort_order: int | None = None
    prerequisite_ids: list[str] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class TopicReorderItem(BaseModel):
    topic_id: str
    sort_order: int
    parent_topic_id: str | None = None


class TopicReorderRequest(BaseModel):
    items: list[TopicReorderItem] = Field(min_length=1)


class LearningSessionCreateRequest(BaseModel):
    topic_id: str | None = None
    session_date: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Local date YYYY-MM-DD; defaults to today in user timezone.",
    )
    duration_minutes: int | None = Field(default=None, ge=1, le=600)
    notes: str | None = Field(default=None, max_length=1000)


class LearningSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    goal_id: str
    topic_id: str | None = None
    topic_title: str | None = None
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


class LearningTopicNodeResponse(BaseModel):
    id: str
    goal_id: str
    parent_topic_id: str | None = None
    title: str
    description: str | None = None
    status: TopicStatus
    sort_order: int
    prerequisite_ids: list[str] = Field(default_factory=list)
    prerequisites_met: bool
    is_leaf: bool
    notes: str | None = None
    children: list["LearningTopicNodeResponse"] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class LearningGoalSummaryResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    is_active: bool
    notes: str | None = None
    sort_order: int
    total_topics: int
    completed_topics: int
    in_progress_topics: int
    percent_complete: int
    last_session_date: str | None = None
    days_since_last_session: int | None = None
    last_topic_id: str | None = None
    last_topic_title: str | None = None
    next_eligible_topic_id: str | None = None
    next_eligible_topic_title: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class LearningGoalDetailResponse(LearningGoalSummaryResponse):
    topics: list[LearningTopicNodeResponse] = Field(default_factory=list)


LearningTopicNodeResponse.model_rebuild()
