"""Three independent recommendation pipelines backed directly by ClickUp + Todoist:

1. Tasks & Projects (+ relevant read-only ClickUp Project Docs)
2. Habits (weekly recurring ClickUp tasks in `loaf`)
3. Learning (subject folders in `loaf` with ordered subtopics & chapter-tag rotation)
"""

import logging
from dataclasses import dataclass

from pydantic import ValidationError

from app.ai.context_manager import PlanningContext, _status_sort_rank
from app.ai.llm_provider import LLMProvider, LLMUnavailableError
from app.ai.schemas import (
    LLMHabitDraft,
    LLMLearningDraft,
    LLMPlanOutput,
    LLMTaskDraft,
    RecommendationSection,
    RecommendationType,
)

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """Return JSON ONLY.

Pick recommendations inside THREE SEPARATE sections using ONLY the supplied data. Never mix sections.

Schema:
{"tasks":[{"recommendation_type":"project_task|continuity|workload_reduction","title":"Short actionable task","reason":"1 sentence why","associated_task_id":"id or null","priority":"high|medium|low","estimated_effort":"30m or null"}],"habits":[{"title":"Habit task title","reason":"1 sentence why","associated_task_id":"id","priority":"high|medium|low","estimated_effort":"20m or null"}],"learning":[{"recommendation_type":"learning|continuity|variety","title":"Specific subtopic title","reason":"1 sentence why","associated_task_id":"id","priority":"high|medium|low","estimated_effort":"45m or null"}]}

General rules:
- Return at most 1 best pick per section (up to 2 only if clearly useful). Empty list [] is valid if no candidate fits.
- Copy every associated_task_id verbatim from its own candidate list. Never invent IDs, tasks, habits, topics, deadlines, or progress.
- Never modify tasks, deadlines, statuses, or lists.
- Skip avoid_keys. Prefer quality over quantity.
- Recent activity is supporting context, not proof that a task is relevant.
- Reasons must explain a concrete connection using only the supplied data. Never fabricate progress, upcoming work, or project relationships.
- Write natural reasons; never quote internal JSON keys or snake_case labels like next_in_order.

Section 1 — tasks (use task_candidates and project_docs):
- Use project_docs to tell active focus apart from long-term ideas or low-priority items. Never assume a task is important merely because it exists in a project.
- Prefer In Progress/Progress tasks, especially recently started ones. Todo tasks are good candidates when achievable. Future tasks are valid but lower priority.
- Evaluate each task independently based on its description, project_docs context, status, and available activity history.
- Use tags as supporting context, not as proof of urgency.
- Do not recommend multiple tasks merely because they share the same project.
- If workload.mandatory_count>=4 or workload.overdue_count>=2, prefer a single workload_reduction item.

Section 2 — habits (use habit_candidates ONLY):
- Prefer overdue or due_today recurring habits, or habits not completed recently.

Section 3 — learning (use learning_candidates ONLY):
- Prefer continue_in_progress and continue_chapter first; when a chapter is finished (rotate_subject), pick the rotated subject to keep variety across subjects.
- Never invent subtopics outside learning_candidates."""


@dataclass(frozen=True)
class ValidatedRecommendation:
    section: RecommendationSection
    recommendation_type: RecommendationType
    title: str
    reason: str
    associated_task_id: str | None
    associated_habit_id: str | None
    associated_learning_goal_id: str | None
    associated_learning_topic_id: str | None
    priority: str
    estimated_effort: str | None
    subject_key: str
    origin: str  # "llm" | "deterministic"


# ---------------------------------------------------------------------------
# Independent Section 1: Tasks & Projects (+ ClickUp Docs)
# ---------------------------------------------------------------------------


def validate_task_drafts(
    drafts: list[LLMTaskDraft],
    ctx: PlanningContext,
    *,
    max_items: int,
    origin: str,
) -> list[ValidatedRecommendation]:
    validated: list[ValidatedRecommendation] = []
    seen: set[str] = set()

    for draft in drafts:
        if len(validated) >= max_items:
            break

        rec_type = RecommendationType(draft.recommendation_type)
        task_id = (draft.associated_task_id or "").strip() or None

        if rec_type == RecommendationType.WORKLOAD_REDUCTION:
            subject_key = "system:workload_reduction"
            task_id = None
        else:
            if not task_id or task_id in ctx.mandatory_task_ids or task_id not in ctx.valid_task_ids:
                logger.info("Rejected task recommendation with invalid task_id=%s", task_id)
                continue
            subject_key = f"task:{task_id}"
            if subject_key in ctx.recently_dismissed_keys:
                continue

        if subject_key in seen:
            continue
        seen.add(subject_key)

        validated.append(
            ValidatedRecommendation(
                section=RecommendationSection.TASKS,
                recommendation_type=rec_type,
                title=draft.title.strip(),
                reason=draft.reason.strip(),
                associated_task_id=task_id,
                associated_habit_id=None,
                associated_learning_goal_id=None,
                associated_learning_topic_id=None,
                priority=draft.priority,
                estimated_effort=draft.estimated_effort,
                subject_key=subject_key,
                origin=origin,
            )
        )
    return validated


def build_deterministic_task_recs(
    ctx: PlanningContext,
    *,
    max_items: int = 3,
) -> list[ValidatedRecommendation]:
    overdue_count = sum(
        1 for t in ctx.mandatory_tasks if t.due_date and t.due_date < ctx.plan_date
    )
    if len(ctx.mandatory_tasks) >= 4 or overdue_count >= 2:
        draft = LLMTaskDraft(
            recommendation_type="workload_reduction",
            title="Focus on urgent obligations today",
            reason=(
                f"You have {len(ctx.mandatory_tasks)} pressing deadline(s)"
                + (f" ({overdue_count} overdue)" if overdue_count else "")
                + ". Finish those before starting optional project work."
            ),
            priority="high",
            estimated_effort=None,
        )
        return validate_task_drafts([draft], ctx, max_items=1, origin="deterministic")

    scored = sorted(
        (t for t in ctx.candidate_tasks if f"task:{t.id}" not in ctx.recently_dismissed_keys),
        key=lambda t: (
            _status_sort_rank(t.status_label),
            -t.priority_rank,
            ctx.dismissed_counts.get(f"task:{t.id}", 0)
            - ctx.accepted_counts.get(f"task:{t.id}", 0),
            t.due_date or "9999-99-99",
            t.title.lower(),
        ),
    )

    drafts: list[LLMTaskDraft] = []
    for task in scored[:max_items]:
        proj = f" in {task.project_name}" if task.project_name else ""
        status_note = f" ({task.status_label})" if task.status_label else ""
        doc_ctx = (
            ctx.project_docs.get(task.project_external_id)
            if task.project_external_id
            else None
        )
        reason = f"Actionable next step{proj}{status_note}."
        if doc_ctx is not None:
            reason += f" Project context from '{doc_ctx.doc_name}'."
        drafts.append(
            LLMTaskDraft(
                recommendation_type="project_task",
                title=task.title,
                reason=reason,
                associated_task_id=task.id,
                priority="high" if task.priority in ("urgent", "high") else "medium",
            )
        )
    return validate_task_drafts(drafts, ctx, max_items=max_items, origin="deterministic")


# ---------------------------------------------------------------------------
# Independent Section 2: Habits (ClickUp recurring tasks in `loaf`)
# ---------------------------------------------------------------------------


def validate_habit_drafts(
    drafts: list[LLMHabitDraft],
    ctx: PlanningContext,
    *,
    max_items: int,
    origin: str,
) -> list[ValidatedRecommendation]:
    validated: list[ValidatedRecommendation] = []
    seen: set[str] = set()

    for draft in drafts:
        if len(validated) >= max_items:
            break
        task_id = (draft.associated_task_id or "").strip() or None
        if not task_id or task_id not in ctx.valid_habit_task_ids:
            logger.info("Rejected habit recommendation with invalid task_id=%s", task_id)
            continue
        subject_key = f"task:{task_id}"
        if subject_key in ctx.recently_dismissed_keys or subject_key in seen:
            continue
        seen.add(subject_key)

        habit = ctx.habit_by_task_id[task_id]
        validated.append(
            ValidatedRecommendation(
                section=RecommendationSection.HABITS,
                recommendation_type=RecommendationType.HABIT,
                title=habit.title,
                reason=draft.reason.strip(),
                associated_task_id=task_id,
                associated_habit_id=None,
                associated_learning_goal_id=None,
                associated_learning_topic_id=None,
                priority=draft.priority,
                estimated_effort=draft.estimated_effort,
                subject_key=subject_key,
                origin=origin,
            )
        )
    return validated


def build_deterministic_habit_recs(
    ctx: PlanningContext,
    *,
    max_items: int = 3,
) -> list[ValidatedRecommendation]:
    drafts: list[LLMHabitDraft] = []
    for h in ctx.habit_candidates[:max_items]:
        if h.pace_status == "overdue":
            reason = f"Recurring habit overdue (was due {h.due_date})."
            prio = "high"
        elif h.pace_status == "due_today":
            reason = "Scheduled for today in your Habits list."
            prio = "high"
        elif h.pace_status == "due_soon":
            reason = f"Coming up soon (due {h.due_date})."
            prio = "medium"
        else:
            gap = (
                f" Last completed {h.days_since_last_completed}d ago."
                if h.days_since_last_completed is not None
                else ""
            )
            reason = f"Recurring habit ({h.completed_this_week} done this week).{gap}"
            prio = "low"

        drafts.append(
            LLMHabitDraft(
                title=h.title,
                reason=reason,
                associated_task_id=h.task_id,
                priority=prio,  # type: ignore[arg-type]
            )
        )
    return validate_habit_drafts(drafts, ctx, max_items=max_items, origin="deterministic")


# ---------------------------------------------------------------------------
# Independent Section 3: Learning (ClickUp folders in `loaf`, chapter tags)
# ---------------------------------------------------------------------------


def validate_learning_drafts(
    drafts: list[LLMLearningDraft],
    ctx: PlanningContext,
    *,
    max_items: int,
    origin: str,
) -> list[ValidatedRecommendation]:
    validated: list[ValidatedRecommendation] = []
    seen: set[str] = set()

    for draft in drafts:
        if len(validated) >= max_items:
            break
        task_id = (draft.associated_task_id or "").strip() or None
        if not task_id or task_id not in ctx.valid_learning_task_ids:
            logger.info("Rejected learning recommendation with invalid task_id=%s", task_id)
            continue
        subject_key = f"task:{task_id}"
        if subject_key in ctx.recently_dismissed_keys or subject_key in seen:
            continue
        seen.add(subject_key)

        learning = ctx.learning_by_task_id[task_id]
        validated.append(
            ValidatedRecommendation(
                section=RecommendationSection.LEARNING,
                recommendation_type=RecommendationType(draft.recommendation_type),
                title=learning.topic_title,
                reason=draft.reason.strip(),
                associated_task_id=task_id,
                associated_habit_id=None,
                associated_learning_goal_id=None,
                associated_learning_topic_id=None,
                priority=draft.priority,
                estimated_effort=draft.estimated_effort,
                subject_key=subject_key,
                origin=origin,
            )
        )
    return validated


def build_deterministic_learning_recs(
    ctx: PlanningContext,
    *,
    max_items: int = 3,
) -> list[ValidatedRecommendation]:
    drafts: list[LLMLearningDraft] = []
    for c in ctx.learning_candidates[:max_items]:
        ch_part = f" ({c.chapter_tag})" if c.chapter_tag else ""
        if c.selection_reason == "continue_in_progress":
            reason = f"Continue your in-progress subtopic in {c.subject_name}{ch_part}."
            rec_type = "continuity"
            prio = "high"
        elif c.selection_reason == "continue_chapter":
            reason = f"Next subtopic in {c.subject_name}{ch_part} to finish the current chapter."
            rec_type = "continuity"
            prio = "medium"
        elif c.selection_reason == "rotate_subject":
            gap = (
                f" (last studied {c.days_since_last_study}d ago)"
                if c.days_since_last_study is not None
                else ""
            )
            reason = f"Finished your previous chapter — switching to {c.subject_name}{ch_part}{gap}."
            rec_type = "variety"
            prio = "medium"
        else:
            reason = f"Next ordered subtopic in {c.subject_name}{ch_part}."
            rec_type = "learning"
            prio = "low"

        drafts.append(
            LLMLearningDraft(
                recommendation_type=rec_type,  # type: ignore[arg-type]
                title=c.topic_title,
                reason=reason,
                associated_task_id=c.task_id,
                priority=prio,  # type: ignore[arg-type]
            )
        )
    return validate_learning_drafts(drafts, ctx, max_items=max_items, origin="deterministic")


# ---------------------------------------------------------------------------
# Combined Coordinator (single LLM pass returning 3 separate validated pools)
# ---------------------------------------------------------------------------


@dataclass
class ThreePoolResult:
    tasks: list[ValidatedRecommendation]
    habits: list[ValidatedRecommendation]
    learning: list[ValidatedRecommendation]
    overall_source: str  # "llm" | "deterministic"
    section_sources: dict[RecommendationSection, str]
    error: str | None = None


async def generate_recommendations(
    ctx: PlanningContext,
    *,
    llm_provider: LLMProvider | None,
    max_per_section: int = 3,
) -> ThreePoolResult:
    """Run 3 independent pipelines using one compact LLM call when configured, else deterministic."""
    has_any_candidates = bool(
        ctx.candidate_tasks or ctx.habit_candidates or ctx.learning_candidates
    )

    if llm_provider is not None and llm_provider.is_configured() and has_any_candidates:
        try:
            raw_json = await llm_provider.generate_json(
                system_prompt=_SYSTEM_PROMPT,
                user_prompt=ctx.to_compact_prompt_json(),
            )
            parsed = LLMPlanOutput.model_validate(raw_json)

            task_valid = validate_task_drafts(
                parsed.tasks, ctx, max_items=max_per_section, origin="llm"
            )
            if parsed.tasks and not task_valid:
                tasks_out = build_deterministic_task_recs(ctx, max_items=max_per_section)
                tasks_src = "deterministic"
            else:
                tasks_out = task_valid
                tasks_src = "llm"

            habit_valid = validate_habit_drafts(
                parsed.habits, ctx, max_items=max_per_section, origin="llm"
            )
            if parsed.habits and not habit_valid:
                habits_out = build_deterministic_habit_recs(ctx, max_items=max_per_section)
                habits_src = "deterministic"
            else:
                habits_out = habit_valid
                habits_src = "llm"

            learning_valid = validate_learning_drafts(
                parsed.learning, ctx, max_items=max_per_section, origin="llm"
            )
            if parsed.learning and not learning_valid:
                learning_out = build_deterministic_learning_recs(ctx, max_items=max_per_section)
                learning_src = "deterministic"
            else:
                learning_out = learning_valid
                learning_src = "llm"

            srcs = {
                RecommendationSection.TASKS: tasks_src,
                RecommendationSection.HABITS: habits_src,
                RecommendationSection.LEARNING: learning_src,
            }
            overall = "llm" if any(s == "llm" for s in srcs.values()) else "deterministic"
            err = (
                None
                if all(s == "llm" for s in srcs.values())
                else "One or more sections failed validation; used deterministic fallback for those sections."
            )
            return ThreePoolResult(
                tasks=tasks_out,
                habits=habits_out,
                learning=learning_out,
                overall_source=overall,
                section_sources=srcs,
                error=err,
            )
        except (LLMUnavailableError, ValidationError) as exc:
            logger.warning("Local LLM unavailable or invalid (%s); using deterministic fallback.", exc)
            return ThreePoolResult(
                tasks=build_deterministic_task_recs(ctx, max_items=max_per_section),
                habits=build_deterministic_habit_recs(ctx, max_items=max_per_section),
                learning=build_deterministic_learning_recs(ctx, max_items=max_per_section),
                overall_source="deterministic",
                section_sources={
                    RecommendationSection.TASKS: "deterministic",
                    RecommendationSection.HABITS: "deterministic",
                    RecommendationSection.LEARNING: "deterministic",
                },
                error=str(exc),
            )

    return ThreePoolResult(
        tasks=build_deterministic_task_recs(ctx, max_items=max_per_section),
        habits=build_deterministic_habit_recs(ctx, max_items=max_per_section),
        learning=build_deterministic_learning_recs(ctx, max_items=max_per_section),
        overall_source="deterministic",
        section_sources={
            RecommendationSection.TASKS: "deterministic",
            RecommendationSection.HABITS: "deterministic",
            RecommendationSection.LEARNING: "deterministic",
        },
        error=None,
    )
