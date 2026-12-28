"""API endpoints for the dedicated Learning system (manual roadmaps, prerequisites, and sessions)."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.auth import AuthPrincipal, get_db_session, require_client_auth
from app.schemas.learning import (
    LearningGoalCreateRequest,
    LearningGoalDetailResponse,
    LearningGoalSummaryResponse,
    LearningGoalUpdateRequest,
    LearningSessionCreateRequest,
    LearningSessionResponse,
    LearningTopicCreateRequest,
    LearningTopicNodeResponse,
    LearningTopicUpdateRequest,
    TopicReorderRequest,
)
from app.services import learning as learning_service
from app.services.preferences import get_or_create_preferences

router = APIRouter(prefix="/learning", tags=["learning"])


def _resolve_tz_and_today(session: Session, request: Request, tz_override: str | None) -> tuple[ZoneInfo, date]:
    prefs = get_or_create_preferences(session, request.app.state.settings)
    tz_name = tz_override or prefs.timezone or request.app.state.settings.default_timezone or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    return tz, datetime.now(timezone.utc).astimezone(tz).date()


def _notify_planning(request: Request) -> None:
    planning = getattr(request.app.state, "planning_service", None)
    if planning is not None:
        planning.schedule_refresh(force=False)


@router.get("/goals", response_model=list[LearningGoalSummaryResponse])
def list_learning_goals(
    request: Request,
    active_only: bool = False,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> list[LearningGoalSummaryResponse]:
    _, today = _resolve_tz_and_today(session, request, tz)
    return learning_service.list_learning_goals(session, today, active_only=active_only)


@router.post("/goals", response_model=LearningGoalDetailResponse, status_code=status.HTTP_201_CREATED)
def create_learning_goal(
    payload: LearningGoalCreateRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> LearningGoalDetailResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    created = learning_service.create_learning_goal(session, payload, today)
    _notify_planning(request)
    return created


@router.get("/goals/{goal_id}", response_model=LearningGoalDetailResponse)
def get_learning_goal(
    goal_id: str,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> LearningGoalDetailResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    return learning_service.get_learning_goal_detail(session, goal_id, today)


@router.patch("/goals/{goal_id}", response_model=LearningGoalDetailResponse)
def update_learning_goal(
    goal_id: str,
    payload: LearningGoalUpdateRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> LearningGoalDetailResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    updated = learning_service.update_learning_goal(session, goal_id, payload, today)
    _notify_planning(request)
    return updated


@router.delete("/goals/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_learning_goal(
    goal_id: str,
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> Response:
    learning_service.delete_learning_goal(session, goal_id)
    _notify_planning(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/goals/{goal_id}/topics",
    response_model=LearningTopicNodeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_learning_topic(
    goal_id: str,
    payload: LearningTopicCreateRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> LearningTopicNodeResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    created = learning_service.create_learning_topic(session, goal_id, payload, today)
    _notify_planning(request)
    return created


@router.post("/goals/{goal_id}/topics/reorder", response_model=LearningGoalDetailResponse)
def reorder_learning_topics(
    goal_id: str,
    payload: TopicReorderRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> LearningGoalDetailResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    updated = learning_service.reorder_learning_topics(session, goal_id, payload, today)
    _notify_planning(request)
    return updated


@router.patch("/topics/{topic_id}", response_model=LearningTopicNodeResponse)
def update_learning_topic(
    topic_id: str,
    payload: LearningTopicUpdateRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> LearningTopicNodeResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    updated = learning_service.update_learning_topic(session, topic_id, payload, today)
    _notify_planning(request)
    return updated


@router.delete("/topics/{topic_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_learning_topic(
    topic_id: str,
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> Response:
    learning_service.delete_learning_topic(session, topic_id)
    _notify_planning(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/goals/{goal_id}/sessions", response_model=list[LearningSessionResponse])
def list_learning_sessions(
    goal_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> list[LearningSessionResponse]:
    return learning_service.list_learning_sessions(session, goal_id, limit=limit)


@router.post(
    "/goals/{goal_id}/sessions",
    response_model=LearningSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def log_learning_session(
    goal_id: str,
    payload: LearningSessionCreateRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> LearningSessionResponse:
    zone, _ = _resolve_tz_and_today(session, request, tz)
    logged = learning_service.log_learning_session(session, goal_id, payload, zone)
    _notify_planning(request)
    return logged


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_learning_session(
    session_id: str,
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> Response:
    learning_service.delete_learning_session(session, session_id)
    _notify_planning(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
