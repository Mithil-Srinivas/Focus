"""API endpoints for the optional Phase 5 lightweight AI planning engine."""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.schemas import (
    ActivityRecordResponse,
    DailyPlanResponse,
    FeedbackRequest,
    LearningGoalResponse,
    MemorySyncResponse,
    RecommendationResponse,
    RefreshPlanRequest,
)
from app.auth import AuthPrincipal, get_db_session, require_client_auth
from app.db.models import AIActivityLogModel, AILearningGoalModel

router = APIRouter(prefix="/planning", tags=["planning"])


@router.get("/plan", response_model=DailyPlanResponse)
def get_daily_plan(
    request: Request,
    tz: str | None = Query(default=None, description="Optional IANA timezone override."),
    _principal: AuthPrincipal = Depends(require_client_auth),
) -> DailyPlanResponse:
    """Instant cached read — never blocks on local LLM inference."""
    return request.app.state.planning_service.get_current_plan(tz_override=tz)


@router.post("/refresh", response_model=DailyPlanResponse)
async def refresh_daily_plan(
    request: Request,
    payload: RefreshPlanRequest | None = None,
    sync_wait: bool = Query(
        default=False,
        description="If false (default), runs inference in background and returns immediately.",
    ),
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
) -> DailyPlanResponse:
    service = request.app.state.planning_service
    body = payload or RefreshPlanRequest()
    if sync_wait:
        return await service.refresh_plan(force=body.force, tz_override=tz)
    service.schedule_refresh(force=body.force, tz_override=tz)
    return service.get_current_plan(tz_override=tz)


@router.post("/recommendations/{rec_id}/feedback", response_model=RecommendationResponse)
def submit_recommendation_feedback(
    rec_id: str,
    payload: FeedbackRequest,
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
) -> RecommendationResponse:
    """Simple Yes/No feedback only — never mutates external Todoist/ClickUp tasks."""
    return request.app.state.planning_service.record_feedback(
        rec_id,
        accepted=(payload.decision == "yes"),
    )


@router.get("/goals", response_model=list[LearningGoalResponse])
def list_learning_goals(
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> list[LearningGoalResponse]:
    rows = session.scalars(select(AILearningGoalModel).order_by(AILearningGoalModel.name.asc())).all()
    return [LearningGoalResponse.model_validate(r) for r in rows]


@router.get("/activity", response_model=list[ActivityRecordResponse])
def list_recent_activity(
    limit: int = Query(default=30, ge=1, le=200),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> list[ActivityRecordResponse]:
    rows = session.scalars(
        select(AIActivityLogModel)
        .order_by(AIActivityLogModel.activity_date.desc(), AIActivityLogModel.created_at.desc())
        .limit(limit)
    ).all()
    return [ActivityRecordResponse.model_validate(r) for r in rows]


@router.post("/memory/sync", response_model=MemorySyncResponse)
async def sync_ai_memory(
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
) -> MemorySyncResponse:
    return await request.app.state.planning_service.sync_memory()
