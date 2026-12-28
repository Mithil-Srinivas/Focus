"""Pydantic schemas for the Phase 5 lightweight AI planning engine."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import ensure_utc
from app.schemas.tasks import TaskResponse


class RecommendationType(StrEnum):
    CONTINUITY = "continuity"
    PROJECT_TASK = "project_task"
    LEARNING = "learning"
    VARIETY = "variety"
    WORKLOAD_REDUCTION = "workload_reduction"


class RecommendationStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    COMPLETED = "completed"


class PlanningStatus(StrEnum):
    IDLE = "idle"
    GENERATING = "generating"
    OK = "ok"
    FALLBACK = "fallback"
    ERROR = "error"


class LLMRecommendationDraft(BaseModel):
    """Structured recommendation returned by the LLM before strict validation."""

    recommendation_type: RecommendationType
    title: str = Field(min_length=2, max_length=200)
    reason: str = Field(min_length=4, max_length=500)
    associated_task_id: str | None = None
    associated_learning_goal_id: str | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    estimated_effort: str | None = Field(default=None, max_length=48)


class LLMPlanOutput(BaseModel):
    """Top-level constrained JSON schema expected from the local LLM."""

    recommendations: list[LLMRecommendationDraft] = Field(default_factory=list, max_length=5)


class RecommendationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    plan_date: str
    recommendation_type: RecommendationType
    title: str
    reason: str
    associated_task_id: str | None = None
    associated_task_url: str | None = None
    associated_task_source: str | None = None
    associated_learning_goal_id: str | None = None
    associated_learning_goal_name: str | None = None
    priority: str
    estimated_effort: str | None = None
    origin: str  # "llm" | "deterministic"
    rank_order: int
    status: RecommendationStatus
    created_at: datetime
    responded_at: datetime | None = None

    @field_validator("created_at", "responded_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class LearningGoalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    clickup_task_id: str | None = None
    name: str
    description: str | None = None
    current_stage: str | None = None
    recent_progress: str | None = None
    suggested_next_topic: str | None = None
    last_activity_date: str | None = None
    resources: list[str] = Field(default_factory=list)
    updated_at: datetime

    @field_validator("updated_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class ActivityRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    activity: str
    goal_id: str | None = None
    project_name: str | None = None
    source_task_id: str | None = None
    activity_date: str
    effort: str | None = None
    completed: bool
    notes: str | None = None
    synced_to_clickup: bool


class DailyPlanResponse(BaseModel):
    """Single compact payload consumed identically by Windows and Android widgets."""

    plan_date: str
    timezone: str
    status: PlanningStatus
    source: str | None = None  # "llm" | "deterministic"
    llm_configured: bool
    generated_at: datetime | None = None
    last_error: str | None = None
    mandatory_tasks: list[TaskResponse] = Field(default_factory=list)
    primary_recommendation: RecommendationResponse | None = None
    secondary_recommendations: list[RecommendationResponse] = Field(default_factory=list)
    accepted_today: list[RecommendationResponse] = Field(default_factory=list)

    @field_validator("generated_at", mode="before")
    @classmethod
    def _normalize_tz(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return ensure_utc(v)
        return v


class RefreshPlanRequest(BaseModel):
    force: bool = False


class FeedbackRequest(BaseModel):
    """Simple Yes/No feedback only — never opens a text conversation."""

    decision: Literal["yes", "no"]


class MemorySyncResponse(BaseModel):
    configured: bool
    goals_synced: int = 0
    activities_pulled: int = 0
    activities_pushed: int = 0
    summary_updated: bool = False
    message: str | None = None
