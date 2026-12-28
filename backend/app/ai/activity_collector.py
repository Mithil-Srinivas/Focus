"""Collects real completed task activity and feedback stats (never invents history)."""

from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    AIActivityLogModel,
    AILearningGoalModel,
    AIRecommendationModel,
    TaskModel,
)
from app.schemas.common import ensure_utc


def collect_completed_tasks_into_activity(session: Session, tz: ZoneInfo) -> int:
    """Record newly completed real tasks as verified AIActivityLogModel entries."""
    completed_tasks = session.scalars(
        select(TaskModel)
        .where(TaskModel.is_completed.is_(True), TaskModel.completed_at.is_not(None))
        .order_by(TaskModel.completed_at.desc())
        .limit(100)
    ).all()

    added = 0
    goals = session.scalars(select(AILearningGoalModel)).all()

    for task in completed_tasks:
        assert task.completed_at is not None
        local_date = ensure_utc(task.completed_at).astimezone(tz).date().isoformat()  # type: ignore[union-attr]
        dedup_key = f"task:{task.source}:{task.external_id}:{local_date}"
        existing = session.scalar(
            select(AIActivityLogModel).where(AIActivityLogModel.dedup_key == dedup_key)
        )
        if existing is not None:
            continue

        # Lightweight deterministic goal matching by name/project substring.
        matched_goal_id: str | None = None
        haystack = f"{task.title} {task.project_name or ''} {' '.join(task.labels or [])}".lower()
        for goal in goals:
            if goal.name.lower() in haystack:
                matched_goal_id = goal.id
                if not goal.last_activity_date or local_date > goal.last_activity_date:
                    goal.last_activity_date = local_date
                break

        session.add(
            AIActivityLogModel(
                dedup_key=dedup_key,
                activity=task.title[:500],
                goal_id=matched_goal_id,
                project_name=task.project_name,
                source_task_id=task.id,
                activity_date=local_date,
                completed=True,
                synced_to_clickup=False,
            )
        )
        added += 1

    if added:
        session.commit()
    return added


def get_feedback_profile(session: Session, reference_date: date) -> tuple[dict[str, int], dict[str, int], set[str]]:
    """Compute accepted/dismissed counts per subject_key and recently dismissed keys (last 3 days)."""
    cutoff_30 = (reference_date - timedelta(days=30)).isoformat()
    cutoff_3 = (reference_date - timedelta(days=3)).isoformat()

    recs = session.scalars(
        select(AIRecommendationModel).where(AIRecommendationModel.plan_date >= cutoff_30)
    ).all()

    accepted: dict[str, int] = {}
    dismissed: dict[str, int] = {}
    recently_dismissed: set[str] = set()

    for rec in recs:
        if rec.status in ("accepted", "completed"):
            accepted[rec.subject_key] = accepted.get(rec.subject_key, 0) + 1
        elif rec.status == "dismissed":
            dismissed[rec.subject_key] = dismissed.get(rec.subject_key, 0) + 1
            if rec.plan_date >= cutoff_3:
                recently_dismissed.add(rec.subject_key)

    return accepted, dismissed, recently_dismissed
