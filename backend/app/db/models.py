"""Portable SQLAlchemy 2.0 ORM models for normalized tasks, projects, sync, auth, and preferences."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid4())


class TaskModel(Base):
    """Unified normalized representation of an external task."""

    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_tasks_source_external_id"),
        Index("ix_tasks_due_date", "due_date"),
        Index("ix_tasks_source_completed", "source", "is_completed"),
        Index("ix_tasks_updated_at", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Separate date-only and timestamp due fields to prevent timezone off-by-one bugs.
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)  # YYYY-MM-DD
    due_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    has_due_time: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    priority_rank: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    is_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project_external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    project_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    labels: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    order_index: Mapped[float | None] = mapped_column(Float, nullable=True)

    external_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    external_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_deleted_remotely: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ProjectModel(Base):
    """Cached external project/list metadata paired with app-specific preferences."""

    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_projects_source_external_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # External hierarchy IDs (used to match read-only ClickUp Project Docs to folders/lists/spaces).
    workspace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    space_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # Cached platform status metadata (used notably by ClickUp completion/reopen).
    default_open_status: Mapped[str | None] = mapped_column(String(128), nullable=True)
    default_closed_status: Mapped[str | None] = mapped_column(String(128), nullable=True)
    statuses: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)

    # App-specific metadata preserved across syncs.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    pinned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class SyncStateModel(Base):
    """Per-source synchronization status and throttling state."""

    __tablename__ = "sync_state"

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="idle")
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_allowed_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    items_synced: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cursor: Mapped[str | None] = mapped_column(String(255), nullable=True)


class DeviceTokenModel(Base):
    """Hashed per-device bearer tokens for Windows, Android, and other clients."""

    __tablename__ = "device_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserPreferenceModel(Base):
    """Singleton application preferences shared across all connected clients."""

    __tablename__ = "user_preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    default_capture_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="todoist"
    )
    default_todoist_project_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    default_clickup_list_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    upcoming_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    include_important_in_today: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    widget_config: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class IdempotencyKeyModel(Base):
    """Stores client_request_id mappings to prevent duplicate task creation on retries."""

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class AILearningGoalModel(Base):
    """Local cache of established learning goals synced from the ClickUp AI Memory list."""

    __tablename__ = "ai_learning_goals"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)  # ClickUp task ID or local slug
    clickup_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_stage: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recent_progress: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggested_next_topic: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_activity_date: Mapped[str | None] = mapped_column(String(10), nullable=True)  # YYYY-MM-DD
    resources: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class AIActivityLogModel(Base):
    """Verified completed activity history (never invented by the LLM)."""

    __tablename__ = "ai_activity_logs"
    __table_args__ = (
        Index("ix_ai_activity_date", "activity_date"),
        UniqueConstraint("dedup_key", name="uq_ai_activity_dedup_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    dedup_key: Mapped[str] = mapped_column(String(255), nullable=False)
    clickup_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    activity: Mapped[str] = mapped_column(String(500), nullable=False)
    goal_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    project_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    activity_date: Mapped[str] = mapped_column(String(10), nullable=False)  # YYYY-MM-DD
    effort: Mapped[str | None] = mapped_column(String(64), nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    synced_to_clickup: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class AIRecommendationModel(Base):
    """Cached planning recommendations and simple Yes/No user feedback."""

    __tablename__ = "ai_recommendations"
    __table_args__ = (
        Index("ix_ai_recs_plan_date", "plan_date"),
        Index("ix_ai_recs_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    plan_date: Mapped[str] = mapped_column(String(10), nullable=False)  # YYYY-MM-DD in user tz
    section: Mapped[str] = mapped_column(String(24), nullable=False, default="tasks")  # tasks | habits | learning
    recommendation_type: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    associated_task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    associated_habit_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    associated_learning_goal_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    associated_learning_topic_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    estimated_effort: Mapped[str | None] = mapped_column(String(64), nullable=True)
    origin: Mapped[str] = mapped_column(String(24), nullable=False, default="deterministic")  # llm | deterministic
    rank_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")  # pending | accepted | dismissed | completed
    subject_key: Mapped[str] = mapped_column(String(255), nullable=False)  # stable key for feedback/suppression
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AIPlanningStateModel(Base):
    """Singleton status tracking for cached planning runs (prevents redundant inference)."""

    __tablename__ = "ai_planning_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    plan_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="idle")  # idle | generating | ok | fallback | error
    last_source: Mapped[str | None] = mapped_column(String(24), nullable=True)  # llm | deterministic
    context_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_allowed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_memory_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    memory_summary: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------------------------------------------------------------------------
# Read-Only ClickUp Project Docs Cache (API v3)
# ---------------------------------------------------------------------------


class ClickUpDocCacheModel(Base):
    """Cached read-only ClickUp Doc excerpts associated with folders/lists/spaces."""

    __tablename__ = "clickup_docs_cache"
    __table_args__ = (
        Index("ix_clickup_docs_parent", "parent_type", "parent_id"),
    )

    doc_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_type: Mapped[str] = mapped_column(String(32), nullable=False)  # FOLDER | LIST | SPACE | WORKSPACE
    parent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    date_updated_ms: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    fetch_error: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---------------------------------------------------------------------------
# Dedicated Habits System (kept strictly separate from Learning & Tasks)
# ---------------------------------------------------------------------------


class HabitModel(Base):
    """Configurable recurring personal activity with weekly target."""

    __tablename__ = "habits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    weekly_target: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    estimated_duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class HabitSessionModel(Base):
    """Explicitly recorded habit session (the ONLY source of completion/weekly counts)."""

    __tablename__ = "habit_sessions"
    __table_args__ = (
        Index("ix_habit_sessions_habit_date", "habit_id", "session_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    habit_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("habits.id", ondelete="CASCADE"), nullable=False
    )
    session_date: Mapped[str] = mapped_column(String(10), nullable=False)  # YYYY-MM-DD in user tz
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ---------------------------------------------------------------------------
# Dedicated Learning System (goals, nested roadmap topics, prerequisites, sessions)
# ---------------------------------------------------------------------------


class LearningGoalModel(Base):
    """Long-term manually managed learning subject/skill."""

    __tablename__ = "learning_goals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class LearningTopicModel(Base):
    """Ordered roadmap topic or nested subtopic with manual prerequisites & status."""

    __tablename__ = "learning_topics"
    __table_args__ = (
        Index("ix_learning_topics_goal_order", "goal_id", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    goal_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_goals.id", ondelete="CASCADE"), nullable=False
    )
    parent_topic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("learning_topics.id", ondelete="CASCADE"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="not_started"
    )  # not_started | in_progress | completed
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prerequisite_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class LearningSessionModel(Base):
    """Explicitly recorded study session tied to a learning goal and optional topic."""

    __tablename__ = "learning_sessions"
    __table_args__ = (
        Index("ix_learning_sessions_goal_date", "goal_id", "session_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    goal_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_goals.id", ondelete="CASCADE"), nullable=False
    )
    topic_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("learning_topics.id", ondelete="SET NULL"), nullable=True
    )
    session_date: Mapped[str] = mapped_column(String(10), nullable=False)  # YYYY-MM-DD in user tz
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
