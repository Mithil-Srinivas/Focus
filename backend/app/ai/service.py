"""High-level orchestration service for cached AI plans, async refresh, memory sync, and feedback."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.context_manager import build_planning_context
from app.ai.llm_provider import LLMProvider, OpenAICompatibleLLMProvider
from app.ai.memory_store import ClickUpMemoryStore
from app.ai.planning_engine import generate_recommendations
from app.ai.schemas import (
    DailyPlanResponse,
    MemorySyncResponse,
    PlanningStatus,
    RecommendationResponse,
    RecommendationStatus,
    RecommendationType,
)
from app.config import Settings
from app.db.models import (
    AILearningGoalModel,
    AIPlanningStateModel,
    AIRecommendationModel,
    TaskModel,
    utcnow,
)
from app.errors import NotFoundError
from app.schemas.common import ensure_utc
from app.schemas.tasks import TaskResponse
from app.services.preferences import get_or_create_preferences

logger = logging.getLogger(__name__)


class PlanningService:
    """Thread-safe / async-safe coordinator for Phase 5 AI planning."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        settings: Settings,
        llm_provider: LLMProvider | None = None,
        memory_store: ClickUpMemoryStore | None = None,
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
        self._lock = asyncio.Lock()
        self._bg_task: asyncio.Task[None] | None = None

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
        goal_ids = {r.associated_learning_goal_id for r in rows if r.associated_learning_goal_id}

        tasks_map = {
            t.id: t
            for t in session.scalars(select(TaskModel).where(TaskModel.id.in_(task_ids))).all()
        } if task_ids else {}
        goals_map = {
            g.id: g
            for g in session.scalars(
                select(AILearningGoalModel).where(AILearningGoalModel.id.in_(goal_ids))
            ).all()
        } if goal_ids else {}

        result: list[RecommendationResponse] = []
        for r in rows:
            t = tasks_map.get(r.associated_task_id) if r.associated_task_id else None
            g = goals_map.get(r.associated_learning_goal_id) if r.associated_learning_goal_id else None
            result.append(
                RecommendationResponse(
                    id=r.id,
                    plan_date=r.plan_date,
                    recommendation_type=RecommendationType(r.recommendation_type),
                    title=r.title,
                    reason=r.reason,
                    associated_task_id=r.associated_task_id,
                    associated_task_url=t.external_url if t else None,
                    associated_task_source=t.source if t else None,
                    associated_learning_goal_id=r.associated_learning_goal_id,
                    associated_learning_goal_name=g.name if g else None,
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
            pending = [r for r in enriched if r.status == RecommendationStatus.PENDING]
            accepted = [
                r
                for r in enriched
                if r.status in (RecommendationStatus.ACCEPTED, RecommendationStatus.COMPLETED)
            ]

            primary = pending[0] if pending else None
            secondary = pending[1:] if len(pending) > 1 else []

            return DailyPlanResponse(
                plan_date=plan_date,
                timezone=tz.key,
                status=PlanningStatus(state.status) if state else PlanningStatus.IDLE,
                source=state.last_source if state else None,
                llm_configured=self._llm.is_configured(),
                generated_at=state.last_generated_at if state else None,
                last_error=state.last_error if state else None,
                mandatory_tasks=[TaskResponse.model_validate(t) for t in ctx.mandatory_tasks],
                primary_recommendation=primary,
                secondary_recommendations=secondary,
                accepted_today=accepted,
            )

    async def refresh_plan(self, *, force: bool = False, tz_override: str | None = None) -> DailyPlanResponse:
        """Generate (or reuse cached) recommendations asynchronously with single-flight lock."""
        if self._lock.locked():
            return self.get_current_plan(tz_override=tz_override)

        async with self._lock:
            # Pull latest [GOAL]/[ACTIVITY] memory from ClickUp non-fatally before building context.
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
                )

                state = session.get(AIPlanningStateModel, 1)
                if state is None:
                    state = AIPlanningStateModel(id=1)
                    session.add(state)

                # Change-only execution: skip the LLM entirely if nothing changed today
                # (same date + identical context_hash + last run succeeded).
                same_day_and_context = (
                    state.plan_date == plan_date and state.context_hash == ctx.context_hash
                )
                if not force and same_day_and_context and state.status == PlanningStatus.OK.value:
                    return self.get_current_plan(tz_override=tz_override)

                # If the last run failed/fell back, respect cooldown before retrying automatically.
                next_allowed = ensure_utc(state.next_allowed_at)
                if not force and next_allowed and now < next_allowed:
                    return self.get_current_plan(tz_override=tz_override)

                state.status = PlanningStatus.GENERATING.value
                state.last_error = None
                session.commit()

            try:
                recs, origin, err = await generate_recommendations(
                    ctx,
                    llm_provider=self._llm,
                    max_recommendations=self._settings.ai_max_recommendations,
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

                order = 0
                for rec in recs:
                    if rec.subject_key in existing_keys_today:
                        continue
                    session.add(
                        AIRecommendationModel(
                            plan_date=ctx.plan_date,
                            recommendation_type=rec.recommendation_type.value,
                            title=rec.title,
                            reason=rec.reason,
                            associated_task_id=rec.associated_task_id,
                            associated_learning_goal_id=rec.associated_learning_goal_id,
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
                state.last_source = origin
                state.context_hash = ctx.context_hash
                state.last_generated_at = finished_at
                state.next_allowed_at = finished_at + timedelta(
                    seconds=self._settings.ai_plan_cooldown_seconds
                )
                state.last_error = err
                state.status = (
                    PlanningStatus.FALLBACK.value
                    if (origin == "deterministic" and self._llm.is_configured())
                    else PlanningStatus.OK.value
                )
                session.commit()

        return self.get_current_plan(tz_override=tz_override)

    def schedule_refresh(self, *, force: bool = False, tz_override: str | None = None) -> bool:
        """Kick off background refresh without blocking HTTP callers."""
        if self._bg_task is not None and not self._bg_task.done():
            return False
        self._bg_task = asyncio.create_task(
            self.refresh_plan(force=force, tz_override=tz_override)
        )
        return True

    def record_feedback(self, rec_id: str, *, accepted: bool) -> RecommendationResponse:
        """Record simple Yes/No feedback without ever modifying external tasks."""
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
