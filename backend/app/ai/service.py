"""High-level orchestration service for cached AI plans across Tasks, Habits, and Learning."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.context_manager import PlanningContext, build_planning_context
from app.ai.llm_provider import LLMProvider, OpenAICompatibleLLMProvider
from app.ai.memory_store import ClickUpMemoryStore
from app.ai.planning_engine import generate_recommendations
from app.ai.schemas import (
    DailyPlanResponse,
    MemorySyncResponse,
    PlanningStatus,
    RecommendationResponse,
    RecommendationSection,
    RecommendationSectionResponse,
    RecommendationStatus,
    RecommendationType,
)
from app.config import Settings
from app.db.models import (
    AILearningGoalModel,
    AIPlanningStateModel,
    AIRecommendationModel,
    HabitModel,
    LearningGoalModel,
    LearningTopicModel,
    ProjectModel,
    TaskModel,
    utcnow,
)
from app.errors import NotFoundError
from app.integrations.clickup_docs import ClickUpDocsService, get_doc_for_project
from app.schemas.common import TaskSource, ensure_utc
from app.schemas.tasks import TaskResponse
from app.services.preferences import get_or_create_preferences

logger = logging.getLogger(__name__)


class PlanningService:
    """Thread-safe / async-safe coordinator for cached 3-pool planning."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        settings: Settings,
        llm_provider: LLMProvider | None = None,
        memory_store: ClickUpMemoryStore | None = None,
        clickup_docs_service: ClickUpDocsService | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._llm = llm_provider or OpenAICompatibleLLMProvider(
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key.get_secret_value(),
            timeout_seconds=settings.llm_timeout_seconds,
            max_tokens=settings.llm_max_tokens,
        )
        self._memory = memory_store or ClickUpMemoryStore(settings=settings)
        self._docs = clickup_docs_service or ClickUpDocsService(settings=settings)
        self._lock = asyncio.Lock()
        self._bg_task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def shutdown(self) -> None:
        if self._bg_task is not None and not self._bg_task.done():
            self._bg_task.cancel()
            try:
                await self._bg_task
            except asyncio.CancelledError:
                pass
        self._bg_task = None

    def _resolve_tz(self, session: Session, tz_override: str | None = None) -> ZoneInfo:
        prefs = get_or_create_preferences(session, self._settings)
        name = tz_override or prefs.timezone or self._settings.default_timezone or "UTC"
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            return ZoneInfo("UTC")

    def _enrich_recommendations(
        self, session: Session, rows: list[AIRecommendationModel]
    ) -> list[RecommendationResponse]:
        task_ids = {r.associated_task_id for r in rows if r.associated_task_id}
        habit_ids = {r.associated_habit_id for r in rows if r.associated_habit_id}
        goal_ids = {r.associated_learning_goal_id for r in rows if r.associated_learning_goal_id}
        topic_ids = {r.associated_learning_topic_id for r in rows if r.associated_learning_topic_id}

        tasks_map = (
            {
                t.id: t
                for t in session.scalars(select(TaskModel).where(TaskModel.id.in_(task_ids))).all()
            }
            if task_ids
            else {}
        )
        habits_map = (
            {
                h.id: h
                for h in session.scalars(select(HabitModel).where(HabitModel.id.in_(habit_ids))).all()
            }
            if habit_ids
            else {}
        )
        learning_goals_map = (
            {
                g.id: g.name
                for g in session.scalars(
                    select(LearningGoalModel).where(LearningGoalModel.id.in_(goal_ids))
                ).all()
            }
            if goal_ids
            else {}
        )
        if goal_ids:
            # Fallback to legacy AI memory goal names if referenced by older cached rows.
            for lg in session.scalars(
                select(AILearningGoalModel).where(AILearningGoalModel.id.in_(goal_ids))
            ).all():
                learning_goals_map.setdefault(lg.id, lg.name)

        topics_map = (
            {
                t.id: t
                for t in session.scalars(
                    select(LearningTopicModel).where(LearningTopicModel.id.in_(topic_ids))
                ).all()
            }
            if topic_ids
            else {}
        )

        # Look up cached ClickUp Doc names for task recommendations (if any).
        clickup_proj_ids = {
            t.project_external_id
            for t in tasks_map.values()
            if t.source == TaskSource.CLICKUP.value and t.project_external_id
        }
        projects_map = (
            {
                p.external_id: p
                for p in session.scalars(
                    select(ProjectModel).where(
                        ProjectModel.source == TaskSource.CLICKUP.value,
                        ProjectModel.external_id.in_(clickup_proj_ids),
                    )
                ).all()
            }
            if clickup_proj_ids
            else {}
        )
        doc_names_by_proj: dict[str, str] = {}
        for ext_id, proj in projects_map.items():
            doc = get_doc_for_project(session, proj)
            if doc is not None and doc.content_excerpt:
                doc_names_by_proj[ext_id] = doc.name

        result: list[RecommendationResponse] = []
        for r in rows:
            t = tasks_map.get(r.associated_task_id) if r.associated_task_id else None
            h = habits_map.get(r.associated_habit_id) if r.associated_habit_id else None
            topic = (
                topics_map.get(r.associated_learning_topic_id)
                if r.associated_learning_topic_id
                else None
            )
            goal_name = (
                learning_goals_map.get(r.associated_learning_goal_id)
                if r.associated_learning_goal_id
                else None
            )
            doc_used = (
                doc_names_by_proj.get(t.project_external_id)
                if (t and t.project_external_id and r.section == RecommendationSection.TASKS.value)
                else None
            )
            subject_name: str | None = None
            chapter_tag: str | None = None
            if t is not None and r.section == RecommendationSection.LEARNING.value:
                proj_obj = projects_map.get(t.project_external_id) if t.project_external_id else None
                if proj_obj is not None and proj_obj.parent_name and " / " in proj_obj.parent_name:
                    subject_name = proj_obj.parent_name.split(" / ", 1)[1].strip() or proj_obj.name
                else:
                    subject_name = t.project_name
                if t.labels:
                    chapter_tag = str(t.labels[0]).strip() or None
            section_val = r.section or RecommendationSection.TASKS.value
            try:
                section_enum = RecommendationSection(section_val)
            except ValueError:
                section_enum = RecommendationSection.TASKS

            result.append(
                RecommendationResponse(
                    id=r.id,
                    plan_date=r.plan_date,
                    section=section_enum,
                    recommendation_type=RecommendationType(r.recommendation_type),
                    title=r.title,
                    reason=r.reason,
                    associated_task_id=r.associated_task_id,
                    associated_task_url=t.external_url if t else None,
                    associated_task_source=t.source if t else None,
                    associated_habit_id=r.associated_habit_id,
                    associated_habit_name=h.name if h else None,
                    associated_learning_goal_id=r.associated_learning_goal_id,
                    associated_learning_goal_name=goal_name,
                    associated_learning_topic_id=r.associated_learning_topic_id,
                    associated_learning_topic_title=topic.title if topic else None,
                    subject_name=subject_name,
                    chapter_tag=chapter_tag,
                    project_doc_used=doc_used,
                    priority=r.priority,
                    estimated_effort=r.estimated_effort,
                    origin=r.origin,
                    rank_order=r.rank_order,
                    status=RecommendationStatus(r.status),
                    created_at=r.created_at,
                    responded_at=r.responded_at,
                )
            )
        return result

    @staticmethod
    def _build_section(
        section: RecommendationSection,
        enriched: list[RecommendationResponse],
        ctx: PlanningContext,
    ) -> RecommendationSectionResponse:
        items = [r for r in enriched if r.section == section]
        pending = [r for r in items if r.status == RecommendationStatus.PENDING]
        accepted = [
            r
            for r in items
            if r.status in (RecommendationStatus.ACCEPTED, RecommendationStatus.COMPLETED)
        ]
        primary = pending[0] if pending else None
        alternatives = pending[1:] if len(pending) > 1 else []
        source = (primary.origin if primary else (accepted[0].origin if accepted else None))

        empty_reason: str | None = None
        if primary is None and not accepted:
            if section == RecommendationSection.TASKS and not ctx.candidate_tasks:
                empty_reason = "No optional project tasks open right now."
            elif section == RecommendationSection.HABITS and not ctx.habit_candidates:
                empty_reason = "No habits due in your ClickUp Habits list right now."
            elif section == RecommendationSection.LEARNING and not ctx.learning_candidates:
                empty_reason = "No open subtopics found in your ClickUp `loaf` learning folders."

        return RecommendationSectionResponse(
            section=section,
            primary=primary,
            alternatives=alternatives,
            accepted=accepted,
            source=source,
            empty_reason=empty_reason,
        )

    def get_current_plan(self, *, tz_override: str | None = None) -> DailyPlanResponse:
        """Instant cached read — never blocks on LLM inference."""
        with self._session_factory() as session:
            tz = self._resolve_tz(session, tz_override)
            today = datetime.now(timezone.utc).astimezone(tz).date()
            plan_date = today.isoformat()

            ctx = build_planning_context(
                session,
                tz=tz,
                reference_date=today,
                memory_list_id=self._settings.clickup_ai_memory_list_id,
                settings=self._settings,
            )

            state = session.get(AIPlanningStateModel, 1)
            today_rows = list(
                session.scalars(
                    select(AIRecommendationModel)
                    .where(AIRecommendationModel.plan_date == plan_date)
                    .order_by(AIRecommendationModel.rank_order.asc())
                ).all()
            )
            enriched = self._enrich_recommendations(session, today_rows)

            tasks_sec = self._build_section(RecommendationSection.TASKS, enriched, ctx)
            habits_sec = self._build_section(RecommendationSection.HABITS, enriched, ctx)
            learning_sec = self._build_section(RecommendationSection.LEARNING, enriched, ctx)

            # Backwards-compatible flat view across the 3 sections.
            primaries = [
                sec.primary
                for sec in (tasks_sec, learning_sec, habits_sec)
                if sec.primary is not None
            ]
            accepted_all = [
                r
                for r in enriched
                if r.status in (RecommendationStatus.ACCEPTED, RecommendationStatus.COMPLETED)
            ]

            return DailyPlanResponse(
                plan_date=plan_date,
                timezone=tz.key,
                status=PlanningStatus(state.status) if state else PlanningStatus.IDLE,
                source=state.last_source if state else None,
                llm_configured=self._llm.is_configured(),
                generated_at=state.last_generated_at if state else None,
                last_error=state.last_error if state else None,
                mandatory_tasks=[TaskResponse.model_validate(t) for t in ctx.mandatory_tasks],
                tasks_section=tasks_sec,
                habits_section=habits_sec,
                learning_section=learning_sec,
                primary_recommendation=primaries[0] if primaries else None,
                secondary_recommendations=primaries[1:] if len(primaries) > 1 else [],
                accepted_today=accepted_all,
            )

    async def refresh_plan(
        self, *, force: bool = False, tz_override: str | None = None
    ) -> DailyPlanResponse:
        """Generate (or reuse cached) 3-pool recommendations asynchronously with single-flight lock."""
        if self._lock.locked():
            return self.get_current_plan(tz_override=tz_override)

        async with self._lock:
            # Non-fatally refresh read-only ClickUp Project Docs cache (respects TTL).
            if self._docs.is_configured():
                try:
                    with self._session_factory() as docs_session:
                        await self._docs.sync_docs_for_projects(docs_session, force=force)
                except Exception:
                    logger.warning("ClickUp Docs refresh failed; continuing with cached docs.")

            # Pull latest legacy [GOAL]/[ACTIVITY] memory from ClickUp non-fatally.
            if self._memory.is_configured():
                try:
                    with self._session_factory() as mem_session:
                        tz_mem = self._resolve_tz(mem_session, tz_override)
                        today_mem = utcnow().astimezone(tz_mem).date()
                        await self._memory.sync_memory(mem_session, today_mem)
                except Exception:
                    logger.warning("AI memory sync failed during refresh; continuing with local cache.")

            now = utcnow()
            with self._session_factory() as session:
                tz = self._resolve_tz(session, tz_override)
                today = now.astimezone(tz).date()
                plan_date = today.isoformat()
                ctx = build_planning_context(
                    session,
                    tz=tz,
                    reference_date=today,
                    memory_list_id=self._settings.clickup_ai_memory_list_id,
                    settings=self._settings,
                )

                state = session.get(AIPlanningStateModel, 1)
                if state is None:
                    state = AIPlanningStateModel(id=1)
                    session.add(state)

                # Change-only execution: skip the LLM entirely if nothing changed today.
                same_day_and_context = (
                    state.plan_date == plan_date and state.context_hash == ctx.context_hash
                )
                if not force and same_day_and_context and state.status == PlanningStatus.OK.value:
                    return self.get_current_plan(tz_override=tz_override)

                next_allowed = ensure_utc(state.next_allowed_at)
                if not force and next_allowed and now < next_allowed:
                    return self.get_current_plan(tz_override=tz_override)

                state.status = PlanningStatus.GENERATING.value
                state.last_error = None
                session.commit()

            try:
                result = await generate_recommendations(
                    ctx,
                    llm_provider=self._llm,
                    max_per_section=self._settings.ai_max_recommendations,
                )
            except Exception:
                logger.exception("Unexpected error in planning engine")
                with self._session_factory() as session:
                    state = session.get(AIPlanningStateModel, 1)
                    if state is not None:
                        state.status = PlanningStatus.ERROR.value
                        state.last_error = "Planning engine encountered an unexpected error."
                        session.commit()
                return self.get_current_plan(tz_override=tz_override)

            finished_at = utcnow()
            with self._session_factory() as session:
                # Preserve accepted/dismissed history for today; replace only stale pending items.
                existing_today = session.scalars(
                    select(AIRecommendationModel).where(
                        AIRecommendationModel.plan_date == ctx.plan_date,
                        AIRecommendationModel.status == RecommendationStatus.PENDING.value,
                    )
                ).all()
                for row in existing_today:
                    session.delete(row)
                session.flush()

                existing_keys_today = {
                    row.subject_key
                    for row in session.scalars(
                        select(AIRecommendationModel).where(
                            AIRecommendationModel.plan_date == ctx.plan_date
                        )
                    ).all()
                }

                for rec_list in (result.tasks, result.habits, result.learning):
                    order = 0
                    for rec in rec_list:
                        if rec.subject_key in existing_keys_today:
                            continue
                        session.add(
                            AIRecommendationModel(
                                plan_date=ctx.plan_date,
                                section=rec.section.value,
                                recommendation_type=rec.recommendation_type.value,
                                title=rec.title,
                                reason=rec.reason,
                                associated_task_id=rec.associated_task_id,
                                associated_habit_id=rec.associated_habit_id,
                                associated_learning_goal_id=rec.associated_learning_goal_id,
                                associated_learning_topic_id=rec.associated_learning_topic_id,
                                priority=rec.priority,
                                estimated_effort=rec.estimated_effort,
                                origin=rec.origin,
                                rank_order=order,
                                status=RecommendationStatus.PENDING.value,
                                subject_key=rec.subject_key,
                            )
                        )
                        order += 1

                state = session.get(AIPlanningStateModel, 1)
                if state is None:
                    state = AIPlanningStateModel(id=1)
                    session.add(state)
                state.plan_date = ctx.plan_date
                state.last_source = result.overall_source
                state.context_hash = ctx.context_hash
                state.last_generated_at = finished_at
                state.next_allowed_at = finished_at + timedelta(
                    seconds=self._settings.ai_plan_cooldown_seconds
                )
                state.last_error = result.error
                state.status = (
                    PlanningStatus.FALLBACK.value
                    if (result.overall_source == "deterministic" and self._llm.is_configured())
                    else PlanningStatus.OK.value
                )
                session.commit()

        return self.get_current_plan(tz_override=tz_override)

    def schedule_refresh(self, *, force: bool = False, tz_override: str | None = None) -> bool:
        """Kick off background refresh without blocking HTTP callers (thread-safe)."""
        if self._bg_task is not None and not self._bg_task.done():
            return False

        def _spawn() -> None:
            if self._bg_task is None or self._bg_task.done():
                self._bg_task = asyncio.create_task(
                    self.refresh_plan(force=force, tz_override=tz_override)
                )

        try:
            running = asyncio.get_running_loop()
            self._bg_task = running.create_task(
                self.refresh_plan(force=force, tz_override=tz_override)
            )
            return True
        except RuntimeError:
            if self._loop is not None and not self._loop.is_closed():
                self._loop.call_soon_threadsafe(_spawn)
                return True
            return False

    def record_feedback(self, rec_id: str, *, accepted: bool) -> RecommendationResponse:
        """Record simple Yes/No feedback ONLY.

        Never completes tasks, never logs habit sessions, and never updates learning progress.
        """
        with self._session_factory() as session:
            row = session.get(AIRecommendationModel, rec_id)
            if row is None:
                raise NotFoundError("Recommendation not found.")

            row.status = (
                RecommendationStatus.ACCEPTED.value
                if accepted
                else RecommendationStatus.DISMISSED.value
            )
            row.responded_at = utcnow()
            session.commit()
            session.refresh(row)
            return self._enrich_recommendations(session, [row])[0]

    async def sync_memory(self) -> MemorySyncResponse:
        with self._session_factory() as session:
            tz = self._resolve_tz(session)
            today = datetime.now(timezone.utc).astimezone(tz).date()
            return await self._memory.sync_memory(session, today)
