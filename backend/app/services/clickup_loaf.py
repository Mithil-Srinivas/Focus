"""ClickUp-native Habits & Learning classification and candidate selection (from the `loaf` space).

- Habits list: contains weekly recurring tasks directly in ClickUp.
- Learning folders: each folder inside `loaf` is a subject (e.g. "Compiler Design", "CUDA")
  containing ordered subtopic tasks grouped into chapters using ClickUp tags.
  Finishing a chapter rotates smoothly to a different neglected subject!
"""

from dataclasses import dataclass
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ProjectModel, TaskModel
from app.schemas.common import TaskSource, ensure_utc


def _space_name_from_parent(parent_name: str | None) -> str:
    if not parent_name:
        return ""
    return parent_name.split(" / ", 1)[0].strip().lower()


def _folder_name_from_parent(parent_name: str | None, fallback: str) -> str:
    if parent_name and " / " in parent_name:
        return parent_name.split(" / ", 1)[1].strip() or fallback
    return fallback


def _is_in_loaf_space(project: ProjectModel, settings: Settings) -> bool:
    if settings.clickup_learning_space_id and project.space_id == settings.clickup_learning_space_id:
        return True
    target_name = (settings.clickup_loaf_space_name or "loaf").strip().lower()
    if not target_name:
        return False
    return _space_name_from_parent(project.parent_name) == target_name


@dataclass(frozen=True)
class LoafClassification:
    memory_list_ids: set[str]
    habits_list_ids: set[str]
    learning_projects: dict[str, ProjectModel]  # list external_id -> ProjectModel

    @property
    def learning_list_ids(self) -> set[str]:
        return set(self.learning_projects.keys())

    @property
    def all_excluded_from_normal_tasks(self) -> set[str]:
        return self.memory_list_ids | self.habits_list_ids | self.learning_list_ids


def classify_clickup_projects(
    projects: list[ProjectModel],
    settings: Settings,
) -> LoafClassification:
    """Partition ClickUp lists into memory, habits, learning subject folders, and normal projects."""
    memory_ids: set[str] = set()
    if settings.clickup_ai_memory_list_id:
        memory_ids.add(settings.clickup_ai_memory_list_id)

    habits_ids: set[str] = set()
    if settings.clickup_habits_list_id:
        habits_ids.add(settings.clickup_habits_list_id)

    learning_projects: dict[str, ProjectModel] = {}

    for proj in projects:
        if proj.source != TaskSource.CLICKUP.value:
            continue
        if proj.external_id in memory_ids:
            continue

        in_loaf = _is_in_loaf_space(proj, settings)
        is_explicit_habit = proj.external_id in habits_ids
        is_auto_habit = (
            not settings.clickup_habits_list_id
            and in_loaf
            and "habit" in proj.name.strip().lower()
        )
        if is_explicit_habit or is_auto_habit:
            habits_ids.add(proj.external_id)
            continue

        # Learning subjects are folders inside the `loaf` space (folderless lists stay separate).
        if in_loaf and proj.folder_id is not None:
            learning_projects[proj.external_id] = proj

    return LoafClassification(
        memory_list_ids=memory_ids,
        habits_list_ids=habits_ids,
        learning_projects=learning_projects,
    )


def _local_completed_date(task: TaskModel, tz: ZoneInfo) -> date | None:
    if task.completed_at is None:
        return None
    dt = ensure_utc(task.completed_at)
    if dt is None:
        return None
    return dt.astimezone(tz).date()


def _effective_due_date(task: TaskModel, tz: ZoneInfo) -> date | None:
    if task.has_due_time and task.due_datetime is not None:
        dt = ensure_utc(task.due_datetime)
        if dt is not None:
            return dt.astimezone(tz).date()
    if task.due_date:
        try:
            return date.fromisoformat(task.due_date)
        except ValueError:
            return None
    return None


def _order_key(task: TaskModel) -> tuple[int, float, str]:
    return (
        1 if task.order_index is None else 0,
        float(task.order_index) if task.order_index is not None else 0.0,
        task.title.lower(),
    )


def _chapter_tag(task: TaskModel) -> str | None:
    """First ClickUp tag represents the chapter grouping for ordered learning subtopics."""
    for raw in task.labels or []:
        cleaned = str(raw).strip()
        if cleaned:
            return cleaned
    return None


def _is_in_progress_status(status_label: str | None) -> bool:
    s = (status_label or "").strip().lower()
    return any(tok in s for tok in ("in progress", "progress", "active", "doing", "studying"))


# ---------------------------------------------------------------------------
# ClickUp Habits Candidate Selection (weekly recurring tasks inside ClickUp)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClickUpHabitCandidate:
    task_id: str
    title: str
    list_name: str | None
    due_date: str | None
    external_url: str | None
    pace_status: str  # "overdue" | "due_today" | "due_soon" | "upcoming" | "unscheduled"
    completed_this_week: int
    days_since_last_completed: int | None


_HABIT_PACE_ORDER = {
    "overdue": 0,
    "due_today": 1,
    "due_soon": 2,
    "unscheduled": 3,
    "upcoming": 4,
}


def select_clickup_habit_candidates(
    session: Session,
    classification: LoafClassification,
    *,
    tz: ZoneInfo,
    reference_date: date,
    recently_dismissed_keys: set[str] | None = None,
) -> list[ClickUpHabitCandidate]:
    """Pick eligible recurring habit tasks from the ClickUp Habits list."""
    if not classification.habits_list_ids:
        return []

    dismissed = recently_dismissed_keys or set()
    rows = list(
        session.scalars(
            select(TaskModel).where(
                TaskModel.source == TaskSource.CLICKUP.value,
                TaskModel.project_external_id.in_(classification.habits_list_ids),
                TaskModel.is_deleted_remotely.is_(False),
            )
        ).all()
    )

    week_start = reference_date - timedelta(days=reference_date.weekday())
    week_end = week_start + timedelta(days=6)

    # Track completions by normalized title (recurring ClickUp tasks recreate/reschedule with same title).
    completed_today_titles: set[str] = set()
    week_counts_by_title: dict[str, int] = {}
    last_done_by_title: dict[str, date] = {}
    for t in rows:
        if not t.is_completed:
            continue
        cd = _local_completed_date(t, tz)
        if cd is None:
            continue
        key = t.title.strip().lower()
        if cd == reference_date:
            completed_today_titles.add(key)
        if week_start <= cd <= week_end:
            week_counts_by_title[key] = week_counts_by_title.get(key, 0) + 1
        prev = last_done_by_title.get(key)
        if prev is None or cd > prev:
            last_done_by_title[key] = cd

    candidates: list[ClickUpHabitCandidate] = []
    for t in rows:
        if t.is_completed:
            continue
        if f"task:{t.id}" in dismissed or f"habit:{t.id}" in dismissed:
            continue
        title_key = t.title.strip().lower()
        if title_key in completed_today_titles:
            continue

        due = _effective_due_date(t, tz)
        if due is None:
            pace = "unscheduled"
        elif due < reference_date:
            pace = "overdue"
        elif due == reference_date:
            pace = "due_today"
        elif due <= reference_date + timedelta(days=2):
            pace = "due_soon"
        else:
            pace = "upcoming"

        last_done = last_done_by_title.get(title_key)
        days_since = (reference_date - last_done).days if last_done else None

        candidates.append(
            ClickUpHabitCandidate(
                task_id=t.id,
                title=t.title,
                list_name=t.project_name,
                due_date=due.isoformat() if due else None,
                external_url=t.external_url,
                pace_status=pace,
                completed_this_week=week_counts_by_title.get(title_key, 0),
                days_since_last_completed=days_since,
            )
        )

    candidates.sort(
        key=lambda c: (
            _HABIT_PACE_ORDER.get(c.pace_status, 5),
            c.due_date or "9999-99-99",
            -(c.days_since_last_completed if c.days_since_last_completed is not None else 30),
            c.title.lower(),
        )
    )
    return candidates


# ---------------------------------------------------------------------------
# ClickUp Learning Candidate Selection (Folders = Subjects, Tags = Chapters)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClickUpLearningCandidate:
    task_id: str
    subject_id: str  # ClickUp folder_id
    subject_name: str  # e.g. "Compiler Design"
    list_name: str | None
    chapter_tag: str | None  # Optional: e.g. "ch-1" (None when subject doesn't use chapter tags)
    chapter_remaining: int | None  # Open subtopics left in chapter_tag (None when untagged)
    subject_open_count: int  # Total open subtopics left in this subject folder
    topic_title: str
    status_label: str | None
    external_url: str | None
    selection_reason: str  # "continue_in_progress" | "continue_chapter" | "rotate_subject" | "next_in_order"
    days_since_last_study: int | None

    @property
    def context_note(self) -> str:
        """Plain-English hint for the LLM (avoids exposing raw snake_case enum names)."""
        if self.selection_reason == "continue_in_progress":
            return f"Currently in progress in {self.subject_name}."
        if self.selection_reason == "continue_chapter" and self.chapter_tag:
            rem = self.chapter_remaining or 1
            return f"Continues chapter '{self.chapter_tag}' ({rem} left)."
        if self.selection_reason == "rotate_subject":
            return f"Previous chapter finished; switch to {self.subject_name} for variety."
        return f"Next ordered subtopic in {self.subject_name} ({self.subject_open_count} left)."


def select_clickup_learning_candidates(
    session: Session,
    classification: LoafClassification,
    *,
    tz: ZoneInfo,
    reference_date: date,
    recently_dismissed_keys: set[str] | None = None,
) -> list[ClickUpLearningCandidate]:
    """Select ordered subtopics from ClickUp learning folders with chapter-tag subject rotation.

    Behavior:
    1. If a subtopic is `in_progress`, continue it first.
    2. Otherwise check the most recently completed learning task (subject folder + chapter tag):
       - If that SAME chapter tag still has open subtopics -> stay on that chapter in order.
       - If that chapter is ALL DONE -> rotate to a DIFFERENT least-recently-studied subject!
    3. Return 1 best candidate per subject folder (ordered so primary pick is first).
    """
    if not classification.learning_projects:
        return []

    dismissed = recently_dismissed_keys or set()
    rows = list(
        session.scalars(
            select(TaskModel).where(
                TaskModel.source == TaskSource.CLICKUP.value,
                TaskModel.project_external_id.in_(classification.learning_list_ids),
                TaskModel.is_deleted_remotely.is_(False),
            )
        ).all()
    )

    # Group tasks by subject folder_id.
    subject_names: dict[str, str] = {}
    open_by_subject: dict[str, list[TaskModel]] = {}
    closed_by_subject: dict[str, list[tuple[date, TaskModel]]] = {}

    for t in rows:
        if not t.project_external_id:
            continue
        proj = classification.learning_projects.get(t.project_external_id)
        if proj is None or not proj.folder_id:
            continue
        fid = proj.folder_id
        subject_names[fid] = _folder_name_from_parent(proj.parent_name, proj.name)
        if t.is_completed:
            cd = _local_completed_date(t, tz)
            if cd is not None:
                closed_by_subject.setdefault(fid, []).append((cd, t))
        else:
            open_by_subject.setdefault(fid, []).append(t)

    # Determine the most recently completed learning task globally to drive chapter continuity / rotation.
    latest_event: tuple[date, str, str | None] | None = None  # (date, folder_id, chapter_tag)
    last_study_date_by_subject: dict[str, date] = {}
    for fid, items in closed_by_subject.items():
        items.sort(key=lambda pair: (pair[0], pair[1].completed_at or pair[1].updated_at), reverse=True)
        last_dt, last_task = items[0]
        last_study_date_by_subject[fid] = last_dt
        cand_event = (last_dt, fid, _chapter_tag(last_task))
        if latest_event is None or cand_event[0] > latest_event[0]:
            latest_event = cand_event

    # Check whether the last studied chapter still has open subtopics left.
    last_folder_id = latest_event[1] if latest_event else None
    last_chapter = latest_event[2] if latest_event else None
    should_rotate_away_from_last = False
    if last_folder_id is not None and last_chapter is not None:
        remaining_in_last_chapter = [
            t
            for t in open_by_subject.get(last_folder_id, [])
            if (_chapter_tag(t) or "").lower() == last_chapter.lower()
        ]
        if not remaining_in_last_chapter:
            # Entire chapter is finished -> rotate to another subject!
            should_rotate_away_from_last = True

    ranked: list[tuple[tuple[int, int, str], ClickUpLearningCandidate]] = []

    for fid, open_tasks in open_by_subject.items():
        eligible = [
            t for t in open_tasks if f"task:{t.id}" not in dismissed
        ]
        if not eligible:
            continue
        eligible.sort(key=_order_key)

        last_dt = last_study_date_by_subject.get(fid)
        days_since = (reference_date - last_dt).days if last_dt else None

        in_prog = [t for t in eligible if _is_in_progress_status(t.status_label)]
        chosen: TaskModel
        if in_prog:
            chosen = in_prog[0]
            reason = "continue_in_progress"
            tier = 0
            tie = days_since if days_since is not None else 0
        elif fid == last_folder_id and last_chapter is not None and not should_rotate_away_from_last:
            same_ch = [
                t for t in eligible if (_chapter_tag(t) or "").lower() == last_chapter.lower()
            ]
            chosen = same_ch[0] if same_ch else eligible[0]
            reason = "continue_chapter"
            tier = 1
            tie = days_since if days_since is not None else 0
        elif should_rotate_away_from_last and fid != last_folder_id:
            chosen = eligible[0]
            reason = "rotate_subject"
            tier = 2
            # Least recently studied (or never studied) subject rotates in first.
            tie = -(days_since if days_since is not None else 999)
        else:
            chosen = eligible[0]
            reason = "next_in_order"
            tier = 3 if (should_rotate_away_from_last and fid == last_folder_id) else 2
            tie = -(days_since if days_since is not None else 999)

        # Chapter tags are optional: if the subject uses tags, count remaining in chosen chapter.
        chosen_tag = _chapter_tag(chosen)
        chapter_remaining: int | None = None
        if chosen_tag is not None:
            chapter_remaining = sum(
                1
                for t in eligible
                if (_chapter_tag(t) or "").lower() == chosen_tag.lower()
            )

        ranked.append(
            (
                (tier, tie, subject_names[fid].lower()),
                ClickUpLearningCandidate(
                    task_id=chosen.id,
                    subject_id=fid,
                    subject_name=subject_names[fid],
                    list_name=chosen.project_name,
                    chapter_tag=chosen_tag,
                    chapter_remaining=chapter_remaining,
                    subject_open_count=len(eligible),
                    topic_title=chosen.title,
                    status_label=chosen.status_label,
                    external_url=chosen.external_url,
                    selection_reason=reason,
                    days_since_last_study=days_since,
                ),
            )
        )

    ranked.sort(key=lambda item: item[0])
    return [cand for _, cand in ranked]
