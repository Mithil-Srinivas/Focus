"""Business logic for the dedicated Habits system: CRUD, session tracking, weekly stats, and candidate selection."""

import math
from dataclasses import dataclass
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import HabitModel, HabitSessionModel, utcnow
from app.errors import NotFoundError
from app.schemas.habits import (
    HabitCreateRequest,
    HabitResponse,
    HabitSessionCreateRequest,
    HabitSessionResponse,
    HabitStatsResponse,
    HabitUpdateRequest,
)


def _week_bounds(reference_date: date) -> tuple[date, date]:
    """Return Monday–Sunday week bounds for reference_date (no missed-week backlog)."""
    week_start = reference_date - timedelta(days=reference_date.weekday())
    week_end = week_start + timedelta(days=6)
    return week_start, week_end


def _days_between(date_str: str | None, reference_date: date) -> int | None:
    if not date_str:
        return None
    try:
        d = date.fromisoformat(date_str[:10])
    except ValueError:
        return None
    return max(0, (reference_date - d).days)


def compute_habit_stats(
    habit: HabitModel,
    sessions: list[HabitSessionModel],
    reference_date: date,
) -> HabitStatsResponse:
    """Compute weekly progress strictly from recorded HabitSessionModel rows."""
    week_start, week_end = _week_bounds(reference_date)
    week_start_str = week_start.isoformat()
    week_end_str = week_end.isoformat()
    today_str = reference_date.isoformat()

    completed_this_week = sum(
        1 for s in sessions if week_start_str <= s.session_date <= week_end_str
    )
    remaining_this_week = max(0, habit.weekly_target - completed_this_week)
    completed_today = any(s.session_date == today_str for s in sessions)

    last_session_date = max((s.session_date for s in sessions), default=None)
    days_since_last = _days_between(last_session_date, reference_date)

    if not habit.is_active:
        pace_status = "paused"
    elif remaining_this_week == 0:
        pace_status = "completed_week"
    else:
        days_left_incl_today = (week_end - reference_date).days + 1
        days_elapsed_incl_today = reference_date.weekday() + 1
        expected_by_today = math.floor(habit.weekly_target * days_elapsed_incl_today / 7)
        if remaining_this_week >= days_left_incl_today:
            pace_status = "due_today"
        elif completed_this_week < expected_by_today:
            pace_status = "behind"
        else:
            pace_status = "on_track"

    return HabitStatsResponse(
        week_start=week_start_str,
        week_end=week_end_str,
        completed_this_week=completed_this_week,
        remaining_this_week=remaining_this_week,
        completed_today=completed_today,
        last_session_date=last_session_date,
        days_since_last_session=days_since_last,
        pace_status=pace_status,  # type: ignore[arg-type]
        total_sessions=len(sessions),
    )


def _to_habit_response(
    habit: HabitModel,
    sessions: list[HabitSessionModel],
    reference_date: date,
) -> HabitResponse:
    return HabitResponse(
        id=habit.id,
        name=habit.name,
        description=habit.description,
        weekly_target=habit.weekly_target,
        estimated_duration_minutes=habit.estimated_duration_minutes,
        is_active=habit.is_active,
        notes=habit.notes,
        stats=compute_habit_stats(habit, sessions, reference_date),
        created_at=habit.created_at,
        updated_at=habit.updated_at,
    )


def list_habits(session: Session, reference_date: date, *, active_only: bool = False) -> list[HabitResponse]:
    stmt = select(HabitModel).order_by(HabitModel.is_active.desc(), HabitModel.name.asc())
    if active_only:
        stmt = stmt.where(HabitModel.is_active.is_(True))
    habits = list(session.scalars(stmt).all())
    if not habits:
        return []

    habit_ids = [h.id for h in habits]
    all_sessions = list(
        session.scalars(
            select(HabitSessionModel).where(HabitSessionModel.habit_id.in_(habit_ids))
        ).all()
    )
    by_habit: dict[str, list[HabitSessionModel]] = {h.id: [] for h in habits}
    for s in all_sessions:
        by_habit[s.habit_id].append(s)

    return [_to_habit_response(h, by_habit[h.id], reference_date) for h in habits]


def get_habit(session: Session, habit_id: str, reference_date: date) -> HabitResponse:
    habit = session.get(HabitModel, habit_id)
    if habit is None:
        raise NotFoundError("Habit not found.")
    sessions = list(
        session.scalars(
            select(HabitSessionModel).where(HabitSessionModel.habit_id == habit.id)
        ).all()
    )
    return _to_habit_response(habit, sessions, reference_date)


def create_habit(session: Session, payload: HabitCreateRequest, reference_date: date) -> HabitResponse:
    habit = HabitModel(
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        weekly_target=payload.weekly_target,
        estimated_duration_minutes=payload.estimated_duration_minutes,
        is_active=payload.is_active,
        notes=payload.notes.strip() if payload.notes else None,
    )
    session.add(habit)
    session.commit()
    session.refresh(habit)
    return _to_habit_response(habit, [], reference_date)


def update_habit(
    session: Session,
    habit_id: str,
    payload: HabitUpdateRequest,
    reference_date: date,
) -> HabitResponse:
    habit = session.get(HabitModel, habit_id)
    if habit is None:
        raise NotFoundError("Habit not found.")

    fields_set = payload.model_fields_set
    if "name" in fields_set and payload.name is not None:
        habit.name = payload.name.strip()
    if "description" in fields_set:
        habit.description = payload.description.strip() if payload.description else None
    if "weekly_target" in fields_set and payload.weekly_target is not None:
        habit.weekly_target = payload.weekly_target
    if "estimated_duration_minutes" in fields_set:
        habit.estimated_duration_minutes = payload.estimated_duration_minutes
    if "is_active" in fields_set and payload.is_active is not None:
        habit.is_active = payload.is_active
    if "notes" in fields_set:
        habit.notes = payload.notes.strip() if payload.notes else None

    session.commit()
    session.refresh(habit)
    return get_habit(session, habit.id, reference_date)


def delete_habit(session: Session, habit_id: str) -> None:
    habit = session.get(HabitModel, habit_id)
    if habit is None:
        raise NotFoundError("Habit not found.")
    session.delete(habit)
    session.commit()


def list_habit_sessions(session: Session, habit_id: str, *, limit: int = 50) -> list[HabitSessionResponse]:
    habit = session.get(HabitModel, habit_id)
    if habit is None:
        raise NotFoundError("Habit not found.")
    rows = session.scalars(
        select(HabitSessionModel)
        .where(HabitSessionModel.habit_id == habit_id)
        .order_by(HabitSessionModel.session_date.desc(), HabitSessionModel.occurred_at.desc())
        .limit(limit)
    ).all()
    return [HabitSessionResponse.model_validate(r) for r in rows]


def log_habit_session(
    session: Session,
    habit_id: str,
    payload: HabitSessionCreateRequest,
    tz: ZoneInfo,
) -> HabitSessionResponse:
    habit = session.get(HabitModel, habit_id)
    if habit is None:
        raise NotFoundError("Habit not found.")

    now = utcnow()
    session_date = payload.session_date or now.astimezone(tz).date().isoformat()
    duration = (
        payload.duration_minutes
        if payload.duration_minutes is not None
        else habit.estimated_duration_minutes
    )
    row = HabitSessionModel(
        habit_id=habit_id,
        session_date=session_date,
        occurred_at=now,
        duration_minutes=duration,
        notes=payload.notes.strip() if payload.notes else None,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return HabitSessionResponse.model_validate(row)


def delete_habit_session(session: Session, session_id: str) -> None:
    row = session.get(HabitSessionModel, session_id)
    if row is None:
        raise NotFoundError("Habit session not found.")
    session.delete(row)
    session.commit()


# ---------------------------------------------------------------------------
# Independent Habit Candidate Selection (never mixed with Learning or Tasks)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HabitCandidate:
    id: str
    name: str
    description: str | None
    weekly_target: int
    completed_this_week: int
    remaining_this_week: int
    estimated_duration_minutes: int | None
    days_since_last_session: int | None
    pace_status: str  # "due_today" | "behind" | "on_track"
    last_session_date: str | None


_PACE_PRIORITY = {
    "due_today": 0,
    "behind": 1,
    "on_track": 2,
}


def select_habit_candidates(
    session: Session,
    reference_date: date,
    recently_dismissed_keys: set[str] | None = None,
) -> list[HabitCandidate]:
    """Select eligible habits needing attention this week without recommending every habit daily.

    Skips:
    - paused habits
    - habits whose weekly target is already met
    - habits already logged today
    - habits recently dismissed via No feedback
    """
    dismissed = recently_dismissed_keys or set()
    habits = list(
        session.scalars(
            select(HabitModel)
            .where(HabitModel.is_active.is_(True))
            .order_by(HabitModel.name.asc())
        ).all()
    )
    if not habits:
        return []

    habit_ids = [h.id for h in habits]
    all_sessions = list(
        session.scalars(
            select(HabitSessionModel).where(HabitSessionModel.habit_id.in_(habit_ids))
        ).all()
    )
    by_habit: dict[str, list[HabitSessionModel]] = {h.id: [] for h in habits}
    for s in all_sessions:
        by_habit[s.habit_id].append(s)

    candidates: list[HabitCandidate] = []
    for habit in habits:
        if f"habit:{habit.id}" in dismissed:
            continue
        stats = compute_habit_stats(habit, by_habit[habit.id], reference_date)
        if stats.completed_today or stats.remaining_this_week <= 0:
            continue
        candidates.append(
            HabitCandidate(
                id=habit.id,
                name=habit.name,
                description=habit.description,
                weekly_target=habit.weekly_target,
                completed_this_week=stats.completed_this_week,
                remaining_this_week=stats.remaining_this_week,
                estimated_duration_minutes=habit.estimated_duration_minutes,
                days_since_last_session=stats.days_since_last_session,
                pace_status=stats.pace_status,
                last_session_date=stats.last_session_date,
            )
        )

    candidates.sort(
        key=lambda c: (
            _PACE_PRIORITY.get(c.pace_status, 3),
            -(c.days_since_last_session if c.days_since_last_session is not None else 30),
            -c.remaining_this_week,
            c.name.lower(),
        )
    )
    return candidates


def count_habit_sessions(session: Session) -> int:
    return int(session.scalar(select(func.count(HabitSessionModel.id))) or 0)
