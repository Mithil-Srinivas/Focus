"""Core planning engine combining deterministic rules, optional local LLM, and strict validation."""

import logging
from dataclasses import dataclass

from pydantic import ValidationError

from app.ai.context_manager import PlanningContext, _status_sort_rank
from app.ai.llm_provider import LLMProvider, LLMUnavailableError
from app.ai.schemas import (
    LLMPlanOutput,
    LLMRecommendationDraft,
    RecommendationType,
)

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """Return JSON ONLY.

Recommend 1-3 optional focus items using ONLY the supplied data.

Schema:
{"recommendations":[{"recommendation_type":"continuity|project_task|learning|variety|workload_reduction","title":"Short actionable activity","reason":"1 sentence why","associated_task_id":"id or null","associated_learning_goal_id":"id or null","priority":"high|medium|low","estimated_effort":"30m or null"}]}

Rules:
- Never modify tasks or invent IDs, deadlines, activities, or learning goals.
- Copy IDs verbatim from candidate_tasks/learning_goals.
- Skip mandatory_titles and avoid_keys.
- Prefer In Progress/Progress tasks, especially recently started ones.
- Todo tasks are good candidates when relevant and achievable.
- Future tasks are valid candidates, but generally have lower priority than suitable Todo or active tasks.
- Complete tasks should not be recommended.
- Prefer continuing recent activities and making progress on existing work.
- Prefer small, concrete tasks achievable in one session.
- Avoid ambitious or difficult Future tasks when more practical alternatives exist.
- A Future task may be recommended if it is particularly relevant, achievable, or no better candidate exists.
- Never assume a task is important merely because it exists in a project.
- Use tags as supporting context, not as proof of urgency or suitability.
- Prefer quick/small tasks when appropriate.
- Balance project work, learning and established personal interests using recent activity history.
- Recommend neglected activities occasionally, without forcing variety.
- Do not invent learning topics outside supplied learning goals.
- Avoid recently rejected or repeatedly suggested activities.
- If mandatory_count>=4 or overdue_count>=2, prefer workload_reduction.
- If no suitable recommendation exists, return {"recommendations":[]}.
- Prefer quality over quantity. One good recommendation is better than three mediocre ones.
- Recent activity is supporting context, not proof that a task is relevant.
- Do not infer that a task is related to recent assignments unless the supplied data establishes that connection.
- Evaluate each task independently based on its description, project context, status, and available activity history.
- Do not recommend multiple tasks merely because they share the same project or broad category.
- Reasons must explain a concrete connection between the task and the user's current context.
- Never fabricate progress, upcoming work, or project relationships.
- If the context is insufficient to justify a recommendation, choose another candidate.
- Do not force three recommendations. Return only genuinely useful suggestions."""


@dataclass(frozen=True)
class ValidatedRecommendation:
    recommendation_type: RecommendationType
    title: str
    reason: str
    associated_task_id: str | None
    associated_learning_goal_id: str | None
    priority: str
    estimated_effort: str | None
    subject_key: str
    origin: str  # "llm" | "deterministic"


def _subject_key_for(draft: LLMRecommendationDraft) -> str:
    if draft.associated_task_id:
        return f"task:{draft.associated_task_id}"
    if draft.associated_learning_goal_id:
        return f"goal:{draft.associated_learning_goal_id}"
    if draft.recommendation_type == RecommendationType.WORKLOAD_REDUCTION:
        return "system:workload_reduction"
    return f"misc:{draft.title.strip().lower()[:64]}"


def validate_recommendations(
    drafts: list[LLMRecommendationDraft],
    ctx: PlanningContext,
    *,
    max_recommendations: int,
    origin: str,
) -> list[ValidatedRecommendation]:
    """Reject hallucinated, completed, duplicate, mandatory, or recently dismissed items."""
    validated: list[ValidatedRecommendation] = []
    seen_subjects: set[str] = set()

    for draft in drafts:
        if len(validated) >= max_recommendations:
            break

        # Validate task reference strictly against open candidate tasks.
        task_id = (draft.associated_task_id or "").strip() or None
        if task_id is not None:
            if task_id in ctx.mandatory_task_ids:
                continue  # Mandatory tasks are displayed independently.
            if task_id not in ctx.valid_task_ids:
                logger.info("Rejected LLM recommendation with invalid task_id=%s", task_id)
                continue

        # Validate learning goal reference strictly against established goals.
        goal_id = (draft.associated_learning_goal_id or "").strip() or None
        if goal_id is not None and goal_id not in ctx.valid_goal_ids:
            logger.info("Rejected LLM recommendation with invalid goal_id=%s", goal_id)
            continue

        # Learning / continuity / variety items must tie back to an established goal or real task.
        if draft.recommendation_type == RecommendationType.LEARNING and goal_id is None:
            continue
        if draft.recommendation_type == RecommendationType.PROJECT_TASK and task_id is None:
            continue

        # Reject bare hallucinated recommendations unless explicitly workload_reduction.
        if (
            draft.recommendation_type != RecommendationType.WORKLOAD_REDUCTION
            and task_id is None
            and goal_id is None
        ):
            continue

        subject_key = _subject_key_for(
            draft.model_copy(
                update={
                    "associated_task_id": task_id,
                    "associated_learning_goal_id": goal_id,
                }
            )
        )
        if subject_key in seen_subjects:
            continue
        if subject_key in ctx.recently_dismissed_keys and draft.recommendation_type != RecommendationType.WORKLOAD_REDUCTION:
            continue

        seen_subjects.add(subject_key)
        validated.append(
            ValidatedRecommendation(
                recommendation_type=draft.recommendation_type,
                title=draft.title.strip(),
                reason=draft.reason.strip(),
                associated_task_id=task_id,
                associated_learning_goal_id=goal_id,
                priority=draft.priority,
                estimated_effort=draft.estimated_effort,
                subject_key=subject_key,
                origin=origin,
            )
        )

    return validated


def build_deterministic_recommendations(
    ctx: PlanningContext,
    *,
    max_recommendations: int,
) -> list[ValidatedRecommendation]:
    """Calm, reliable fallback engine requiring zero LLM availability."""
    drafts: list[LLMRecommendationDraft] = []
    overdue_count = sum(
        1 for t in ctx.mandatory_tasks if t.due_date and t.due_date < ctx.plan_date
    )

    # Heavy workload? Recommend doing less first.
    if len(ctx.mandatory_tasks) >= 4 or overdue_count >= 2:
        drafts.append(
            LLMRecommendationDraft(
                recommendation_type=RecommendationType.WORKLOAD_REDUCTION,
                title="Focus on urgent obligations today",
                reason=(
                    f"You have {len(ctx.mandatory_tasks)} pressing deadline(s)"
                    + (f" ({overdue_count} overdue)" if overdue_count else "")
                    + ". Finish those before starting optional work."
                ),
                priority="high",
                estimated_effort=None,
            )
        )
        return validate_recommendations(
            drafts, ctx, max_recommendations=1, origin="deterministic"
        )

    # 1. Continuity: recently active learning goal (1-2 days ago) with next topic.
    recent_goals = [
        g
        for g in ctx.goals
        if g.days_since_activity is not None
        and 1 <= g.days_since_activity <= 2
        and f"goal:{g.id}" not in ctx.recently_dismissed_keys
    ]
    recent_goals.sort(key=lambda g: (g.days_since_activity or 99, -g.accepted_count, g.name))
    if recent_goals:
        g = recent_goals[0]
        next_part = f" with {g.suggested_next_topic}" if g.suggested_next_topic else ""
        drafts.append(
            LLMRecommendationDraft(
                recommendation_type=RecommendationType.CONTINUITY,
                title=f"Continue {g.name}",
                reason=f"You worked on {g.name} recently. Continuing{next_part} keeps momentum.",
                associated_learning_goal_id=g.id,
                priority="medium",
                estimated_effort="45m",
            )
        )

    # 2. Neglected learning goal (variety) not touched in >= 4 days (or never yet).
    neglected = [
        g
        for g in ctx.goals
        if (g.days_since_activity is None or g.days_since_activity >= 4)
        and f"goal:{g.id}" not in ctx.recently_dismissed_keys
        and (not recent_goals or g.id != recent_goals[0].id)
    ]
    neglected.sort(
        key=lambda g: (
            -(g.days_since_activity if g.days_since_activity is not None else 30),
            g.dismissed_count - g.accepted_count,
            g.name,
        )
    )
    if neglected:
        g = neglected[0]
        when = (
            f"in {g.days_since_activity} days"
            if g.days_since_activity is not None
            else "recently"
        )
        drafts.append(
            LLMRecommendationDraft(
                recommendation_type=RecommendationType.VARIETY,
                title=f"Spend time on {g.name}",
                reason=f"You haven't touched {g.name} {when}. A short session adds balance.",
                associated_learning_goal_id=g.id,
                priority="low",
                estimated_effort="30m",
            )
        )

    # 3. Actionable project tasks (In Progress -> Todo -> Future, then priority & feedback).
    scored_tasks = sorted(
        (t for t in ctx.candidate_tasks if f"task:{t.id}" not in ctx.recently_dismissed_keys),
        key=lambda t: (
            _status_sort_rank(t.status_label),
            -t.priority_rank,
            ctx.dismissed_counts.get(f"task:{t.id}", 0) - ctx.accepted_counts.get(f"task:{t.id}", 0),
            t.due_date or "9999-99-99",
            t.title.lower(),
        ),
    )
    for task in scored_tasks[:2]:
        proj = f" in {task.project_name}" if task.project_name else ""
        drafts.append(
            LLMRecommendationDraft(
                recommendation_type=RecommendationType.PROJECT_TASK,
                title=task.title,
                reason=f"Actionable next step{proj}.",
                associated_task_id=task.id,
                priority="high" if task.priority in ("urgent", "high") else "medium",
            )
        )

    return validate_recommendations(
        drafts, ctx, max_recommendations=max_recommendations, origin="deterministic"
    )


async def generate_recommendations(
    ctx: PlanningContext,
    *,
    llm_provider: LLMProvider | None,
    max_recommendations: int = 3,
) -> tuple[list[ValidatedRecommendation], str, str | None]:
    """Generate validated recommendations using local LLM when available, else deterministic fallback.

    Returns (recommendations, source["llm"|"deterministic"], error_message_or_none).
    """
    if llm_provider is not None and llm_provider.is_configured():
        try:
            raw_json = await llm_provider.generate_json(
                system_prompt=_SYSTEM_PROMPT,
                user_prompt=ctx.to_compact_prompt_json(max_recommendations),
            )
            parsed = LLMPlanOutput.model_validate(raw_json)
            if not parsed.recommendations:
                # Respect explicit empty result ("no suitable recommendation exists").
                return [], "llm", None
            validated = validate_recommendations(
                parsed.recommendations,
                ctx,
                max_recommendations=max_recommendations,
                origin="llm",
            )
            if validated:
                return validated, "llm", None
            logger.info("LLM returned no valid recommendations after safety check; falling back.")
            fallback = build_deterministic_recommendations(
                ctx, max_recommendations=max_recommendations
            )
            return fallback, "deterministic", "LLM suggestions failed validation; used deterministic plan."
        except (LLMUnavailableError, ValidationError) as exc:
            logger.warning("Local LLM unavailable or invalid (%s); using deterministic fallback.", exc)
            fallback = build_deterministic_recommendations(
                ctx, max_recommendations=max_recommendations
            )
            return fallback, "deterministic", str(exc)

    fallback = build_deterministic_recommendations(ctx, max_recommendations=max_recommendations)
    return fallback, "deterministic", None
