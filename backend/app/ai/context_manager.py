"""Builds compact, strictly separated planning contexts from ClickUp:

1. Tasks & Projects (+ relevant read-only ClickUp Project Docs ONLY)
2. Habits (weekly recurring tasks inside ClickUp `loaf` Habits list)
3. Learning (subject folders inside ClickUp `loaf` space, ordered subtopics, chapter tags)
"""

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
from app.config import Settings, get_settings
from app.db.models import (
    AIActivityLogModel,
    AIPlanningStateModel,
    ProjectModel,
    TaskModel,
)
from app.integrations.clickup_docs import get_doc_excerpt_for_project
from app.schemas.common import Priority, TaskSource, ensure_utc
from app.services.clickup_loaf import (
    ClickUpHabitCandidate,
    ClickUpLearningCandidate,
    classify_clickup_projects,
    select_clickup_habit_candidates,
    select_clickup_learning_candidates,
)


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


@dataclass
class ProjectDocContext:
    doc_id: str
    doc_name: str
    project_name: str
    excerpt: str


@dataclass
class PlanningContext:
    plan_date: str
    timezone: str

    # Independent Pool 1: Normal Tasks & Projects (+ relevant ClickUp Project Docs ONLY)
    mandatory_tasks: list[TaskModel] = field(default_factory=list)
    candidate_tasks: list[TaskModel] = field(default_factory=list)
    project_docs: dict[str, ProjectDocContext] = field(default_factory=dict)
    recent_activities: list[AIActivityLogModel] = field(default_factory=list)

    # Independent Pool 2: Habits (ClickUp recurring tasks in `loaf` Habits list)
    habit_candidates: list[ClickUpHabitCandidate] = field(default_factory=list)

    # Independent Pool 3: Learning (ClickUp subject folders in `loaf`, chapter tags)
    learning_candidates: list[ClickUpLearningCandidate] = field(default_factory=list)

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
    def valid_habit_task_ids(self) -> set[str]:
        return {h.task_id for h in self.habit_candidates}

    @property
    def habit_by_task_id(self) -> dict[str, ClickUpHabitCandidate]:
        return {h.task_id: h for h in self.habit_candidates}

    @property
    def valid_learning_task_ids(self) -> set[str]:
        return {c.task_id for c in self.learning_candidates}

    @property
    def learning_by_task_id(self) -> dict[str, ClickUpLearningCandidate]:
        return {c.task_id: c for c in self.learning_candidates}

    def to_compact_prompt_json(self) -> str:
        """Render a compact, token-budgeted JSON payload safe for 1B–3B local quantized models.

        Only includes ClickUp Docs for projects represented in task_candidates.
        """
        task_slice = self.candidate_tasks[:6]
        represented_project_ids = {
            t.project_external_id for t in task_slice if t.project_external_id
        }

        docs_by_id: dict[str, dict[str, str]] = {}
        for proj_id in represented_project_ids:
            doc_ctx = self.project_docs.get(proj_id)
            if doc_ctx and doc_ctx.doc_id not in docs_by_id:
                docs_by_id[doc_ctx.doc_id] = {
                    "doc": doc_ctx.doc_name[:50],
                    "project": doc_ctx.project_name[:40],
                    "context": doc_ctx.excerpt[:450],
                }

        payload = {
            "date": self.plan_date,
            "workload": {
                "mandatory_count": len(self.mandatory_tasks),
                "overdue_count": sum(
                    1 for t in self.mandatory_tasks if t.due_date and t.due_date < self.plan_date
                ),
                "mandatory_titles": [
                    {"title": t.title[:50], "due": t.due_date}
                    for t in self.mandatory_tasks[:4]
                ],
            },
            "task_candidates": [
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
                for t in task_slice
            ],
            "project_docs": list(docs_by_id.values())[:3],
            "habit_candidates": [
                {
                    "id": h.task_id,
                    "title": h.title[:50],
                    "due": h.due_date,
                    "pace": h.pace_status,
                    "done_this_week": h.completed_this_week,
                    "days_since": h.days_since_last_completed,
                }
                for h in self.habit_candidates[:5]
            ],
            "learning_candidates": [
                {
                    "id": c.task_id,
                    "subject": c.subject_name,
                    "topic": c.topic_title[:60],
                    "status": c.status_label,
                    "open_in_subject": c.subject_open_count,
                    **(
                        {"chapter_tag": c.chapter_tag, "chapter_remaining": c.chapter_remaining}
                        if c.chapter_tag
                        else {}
                    ),
                    "note": c.context_note,
                    "days_since": c.days_since_last_study,
                }
                for c in self.learning_candidates[:5]
            ],
            "recent_activity": [
                {"date": a.activity_date, "activity": a.activity[:50]}
                for a in self.recent_activities[:4]
            ],
            "avoid_keys": sorted(self.recently_dismissed_keys)[:6],
        }
        return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))


def build_planning_context(
    session: Session,
    *,
    tz: ZoneInfo,
    reference_date: date,
    memory_list_id: str | None = None,
    settings: Settings | None = None,
) -> PlanningContext:
    """Gather filtered, strictly separated candidate pools from ClickUp + Todoist."""
    collect_completed_tasks_into_activity(session, tz)

    cfg = settings or get_settings()
    if memory_list_id and not cfg.clickup_ai_memory_list_id:
        cfg = cfg.model_copy(update={"clickup_ai_memory_list_id": memory_list_id})

    plan_date_str = reference_date.isoformat()
    tomorrow = reference_date + timedelta(days=1)

    clickup_projects = list(
        session.scalars(
            select(ProjectModel).where(ProjectModel.source == TaskSource.CLICKUP.value)
        ).all()
    )
    loaf_cls = classify_clickup_projects(clickup_projects, cfg)
    excluded_from_normal = loaf_cls.all_excluded_from_normal_tasks

    clickup_projects_by_ext = {p.external_id: p for p in clickup_projects}
    active_clickup_ids = {
        p.external_id
        for p in clickup_projects
        if p.is_active and p.external_id not in excluded_from_normal
    }

    open_tasks = session.scalars(
        select(TaskModel).where(
            TaskModel.is_completed.is_(False),
            TaskModel.is_deleted_remotely.is_(False),
        )
    ).all()

    mandatory: list[TaskModel] = []
    candidates: list[TaskModel] = []
    high_prios = {Priority.URGENT.value, Priority.HIGH.value}

    for task in open_tasks:
        # Keep `loaf` Habits, Learning, and AI Memory strictly out of normal Tasks pool.
        if (
            task.source == TaskSource.CLICKUP.value
            and task.project_external_id
            and task.project_external_id in excluded_from_normal
        ):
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
            is_active_proj = task.source == TaskSource.CLICKUP.value and (
                not active_clickup_ids or task.project_external_id in active_clickup_ids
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
    candidate_slice = candidates[:16]

    # Attach read-only ClickUp Project Docs ONLY for projects represented in candidate_tasks.
    project_docs: dict[str, ProjectDocContext] = {}
    for task in candidate_slice:
        if task.source != TaskSource.CLICKUP.value or not task.project_external_id:
            continue
        if task.project_external_id in project_docs:
            continue
        proj = clickup_projects_by_ext.get(task.project_external_id)
        doc_id, doc_name, excerpt = get_doc_excerpt_for_project(session, proj)
        if doc_id and doc_name and excerpt:
            project_docs[task.project_external_id] = ProjectDocContext(
                doc_id=doc_id,
                doc_name=doc_name,
                project_name=proj.name if proj else (task.project_name or ""),
                excerpt=excerpt,
            )

    accepted_counts, dismissed_counts, recently_dismissed = get_feedback_profile(
        session, reference_date
    )

    # Independent Pool 2: Habits (ClickUp recurring tasks inside `loaf`)
    habit_candidates = select_clickup_habit_candidates(
        session,
        loaf_cls,
        tz=tz,
        reference_date=reference_date,
        recently_dismissed_keys=recently_dismissed,
    )

    # Independent Pool 3: Learning (ClickUp subject folders inside `loaf` with chapter-tag rotation)
    learning_candidates = select_clickup_learning_candidates(
        session,
        loaf_cls,
        tz=tz,
        reference_date=reference_date,
        recently_dismissed_keys=recently_dismissed,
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
        candidate_tasks=candidate_slice,
        project_docs=project_docs,
        recent_activities=recent_activities,
        habit_candidates=habit_candidates,
        learning_candidates=learning_candidates,
        memory_summary=memory_summary,
        accepted_counts=accepted_counts,
        dismissed_counts=dismissed_counts,
        recently_dismissed_keys=recently_dismissed,
    )

    fingerprint_data = {
        "date": ctx.plan_date,
        "mandatory": [t.id for t in ctx.mandatory_tasks[:10]],
        "candidates": [(t.id, t.status_label, t.due_date) for t in ctx.candidate_tasks[:12]],
        "docs": sorted(
            (pid, d.doc_id, hashlib.sha1(d.excerpt.encode("utf-8")).hexdigest()[:8])
            for pid, d in ctx.project_docs.items()
        ),
        "habits": [
            (h.task_id, h.due_date, h.pace_status, h.completed_this_week)
            for h in ctx.habit_candidates
        ],
        "learning": [
            (c.task_id, c.subject_id, c.chapter_tag, c.status_label, c.selection_reason)
            for c in ctx.learning_candidates
        ],
        "recent": [a.id for a in ctx.recent_activities[:8]],
        "dismissed": sorted(ctx.recently_dismissed_keys),
    }
    ctx.context_hash = hashlib.sha256(
        json.dumps(fingerprint_data, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return ctx
