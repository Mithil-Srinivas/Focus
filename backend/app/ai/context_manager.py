"""Builds compact, token-budgeted planning context from authoritative local data."""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.activity_collector import (
    collect_completed_tasks_into_activity,
    get_feedback_profile,
)
from app.db.models import (
    AIActivityLogModel,
    AILearningGoalModel,
    AIPlanningStateModel,
    ProjectModel,
    TaskModel,
)
from app.schemas.common import Priority, TaskSource, ensure_utc


def _effective_date(task: TaskModel, tz: ZoneInfo) -> date | None:
    if task.has_due_time and task.due_datetime is not None:
        return ensure_utc(task.due_datetime).astimezone(tz).date()  # type: ignore[union-attr]
    if task.due_date:
        try:
            return date.fromisoformat(task.due_date)
        except ValueError:
            return None
    return None


def _status_sort_rank(status_label: str | None) -> int:
    """Rank task status for candidate selection: active/in-progress -> todo -> other -> future."""
    s = (status_label or "").strip().lower()
    if any(tok in s for tok in ("in progress", "progress", "active", "doing")):
        return 0
    if any(tok in s for tok in ("to do", "todo", "open", "next", "ready")):
        return 1
    if any(tok in s for tok in ("future", "backlog", "someday", "icebox", "later")):
        return 3
    return 2


def _days_since(date_str: str | None, reference_date: date) -> int | None:
    if not date_str:
        return None
    try:
        d = date.fromisoformat(date_str[:10])
    except ValueError:
        return None
    return max(0, (reference_date - d).days)


@dataclass
class GoalSnapshot:
    id: str
    name: str
    current_stage: str | None
    suggested_next_topic: str | None
    last_activity_date: str | None
    days_since_activity: int | None
    accepted_count: int = 0
    dismissed_count: int = 0


@dataclass
class PlanningContext:
    plan_date: str
    timezone: str
    mandatory_tasks: list[TaskModel] = field(default_factory=list)
    candidate_tasks: list[TaskModel] = field(default_factory=list)
    goals: list[GoalSnapshot] = field(default_factory=list)
    recent_activities: list[AIActivityLogModel] = field(default_factory=list)
    memory_summary: str | None = None
    accepted_counts: dict[str, int] = field(default_factory=dict)
    dismissed_counts: dict[str, int] = field(default_factory=dict)
    recently_dismissed_keys: set[str] = field(default_factory=set)
    context_hash: str = ""

    @property
    def valid_task_ids(self) -> set[str]:
        return {t.id for t in self.candidate_tasks}

    @property
    def mandatory_task_ids(self) -> set[str]:
        return {t.id for t in self.mandatory_tasks}

    @property
    def valid_goal_ids(self) -> set[str]:
        return {g.id for g in self.goals}

    def to_compact_prompt_json(self, max_recommendations: int) -> str:
        """Render a tiny, low-token JSON payload safe for 1B-3B quantized local models."""
        payload = {
            "date": self.plan_date,
            "max_recommendations": max_recommendations,
            "mandatory_count": len(self.mandatory_tasks),
            "overdue_count": sum(
                1 for t in self.mandatory_tasks if t.due_date and t.due_date < self.plan_date
            ),
            "mandatory_titles": [
                {"title": t.title[:60], "due": t.due_date}
                for t in self.mandatory_tasks[:4]
            ],
            "candidate_tasks": [
                {
                    "id": t.id,
                    "title": t.title[:60],
                    "desc": (t.description or "").strip()[:80] or None,
                    "status": t.status_label,
                    "project": t.project_name,
                    "tags": list(t.labels or [])[:3],
                    "priority": t.priority,
                    "due": t.due_date,
                }
                for t in self.candidate_tasks[:8]
            ],
            "learning_goals": [
                {
                    "id": g.id,
                    "name": g.name,
                    "stage": g.current_stage,
                    "next_topic": g.suggested_next_topic,
                    "days_since": g.days_since_activity,
                }
                for g in self.goals[:6]
            ],
            "recent_activity": [
                {"date": a.activity_date, "activity": a.activity[:50]}
                for a in self.recent_activities[:5]
            ],
            "earlier_summary": (self.memory_summary or "")[:180] or None,
            "avoid_keys": sorted(self.recently_dismissed_keys)[:6],
        }
        return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))


def build_planning_context(
    session: Session,
    *,
    tz: ZoneInfo,
    reference_date: date,
    memory_list_id: str | None = None,
) -> PlanningContext:
    """Gather filtered, deterministic planning inputs without dumping the whole workspace."""
    collect_completed_tasks_into_activity(session, tz)

    plan_date_str = reference_date.isoformat()
    tomorrow = reference_date + timedelta(days=1)

    open_tasks = session.scalars(
        select(TaskModel).where(
            TaskModel.is_completed.is_(False),
            TaskModel.is_deleted_remotely.is_(False),
        )
    ).all()

    active_clickup_ids = {
        p.external_id
        for p in session.scalars(
            select(ProjectModel).where(
                ProjectModel.source == TaskSource.CLICKUP.value,
                ProjectModel.is_active.is_(True),
            )
        ).all()
    }

    mandatory: list[TaskModel] = []
    candidates: list[TaskModel] = []
    high_prios = {Priority.URGENT.value, Priority.HIGH.value}

    for task in open_tasks:
        # Extra safeguard: never include ClickUp AI memory records even if present.
        if memory_list_id and task.source == TaskSource.CLICKUP.value and task.project_external_id == memory_list_id:
            continue

        eff_date = _effective_date(task, tz)
        is_mandatory = False
        if eff_date is not None:
            if eff_date <= tomorrow:
                is_mandatory = True
            elif task.priority in high_prios and eff_date <= reference_date + timedelta(days=3):
                is_mandatory = True

        if is_mandatory:
            mandatory.append(task)
        else:
            is_active_proj = (
                task.source == TaskSource.CLICKUP.value
                and (not active_clickup_ids or task.project_external_id in active_clickup_ids)
            )
            if is_active_proj or task.priority in high_prios:
                candidates.append(task)

    mandatory.sort(key=lambda t: (t.due_date or "9999-99-99", -t.priority_rank, t.title.lower()))
    candidates.sort(
        key=lambda t: (
            _status_sort_rank(t.status_label),
            -t.priority_rank,
            t.due_date or "9999-99-99",
            t.title.lower(),
        )
    )

    accepted_counts, dismissed_counts, recently_dismissed = get_feedback_profile(
        session, reference_date
    )

    # Filter goals & enrich with recency and feedback profile.
    raw_goals = session.scalars(select(AILearningGoalModel)).all()
    goal_snapshots: list[GoalSnapshot] = []
    for g in raw_goals:
        skey = f"goal:{g.id}"
        goal_snapshots.append(
            GoalSnapshot(
                id=g.id,
                name=g.name,
                current_stage=g.current_stage,
                suggested_next_topic=g.suggested_next_topic,
                last_activity_date=g.last_activity_date,
                days_since_activity=_days_since(g.last_activity_date, reference_date),
                accepted_count=accepted_counts.get(skey, 0),
                dismissed_count=dismissed_counts.get(skey, 0),
            )
        )

    cutoff_14 = (reference_date - timedelta(days=14)).isoformat()
    recent_activities = list(
        session.scalars(
            select(AIActivityLogModel)
            .where(AIActivityLogModel.activity_date >= cutoff_14)
            .order_by(AIActivityLogModel.activity_date.desc(), AIActivityLogModel.created_at.desc())
            .limit(12)
        ).all()
    )

    state = session.get(AIPlanningStateModel, 1)
    memory_summary = state.memory_summary if state else None

    ctx = PlanningContext(
        plan_date=plan_date_str,
        timezone=tz.key,
        mandatory_tasks=mandatory,
        candidate_tasks=candidates[:16],
        goals=goal_snapshots,
        recent_activities=recent_activities,
        memory_summary=memory_summary,
        accepted_counts=accepted_counts,
        dismissed_counts=dismissed_counts,
        recently_dismissed_keys=recently_dismissed,
    )

    # Deterministic fingerprint so identical context doesn't trigger redundant LLM runs.
    fingerprint_data = {
        "date": ctx.plan_date,
        "mandatory": [t.id for t in ctx.mandatory_tasks[:10]],
        "candidates": [t.id for t in ctx.candidate_tasks[:12]],
        "goals": [(g.id, g.last_activity_date, g.suggested_next_topic) for g in ctx.goals],
        "recent": [a.id for a in ctx.recent_activities[:8]],
        "dismissed": sorted(ctx.recently_dismissed_keys),
    }
    ctx.context_hash = hashlib.sha256(
        json.dumps(fingerprint_data, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return ctx
