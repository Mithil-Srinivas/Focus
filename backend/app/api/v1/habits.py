"""API endpoints for the dedicated Habits system (separate from Learning and Tasks)."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.auth import AuthPrincipal, get_db_session, require_client_auth
from app.schemas.habits import (
    HabitCreateRequest,
    HabitResponse,
    HabitSessionCreateRequest,
    HabitSessionResponse,
    HabitUpdateRequest,
)
from app.services import habits as habit_service
from app.services.preferences import get_or_create_preferences

router = APIRouter(prefix="/habits", tags=["habits"])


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


@router.get("", response_model=list[HabitResponse])
def list_habits(
    request: Request,
    active_only: bool = False,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> list[HabitResponse]:
    _, today = _resolve_tz_and_today(session, request, tz)
    return habit_service.list_habits(session, today, active_only=active_only)


@router.post("", response_model=HabitResponse, status_code=status.HTTP_201_CREATED)
def create_habit(
    payload: HabitCreateRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> HabitResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    created = habit_service.create_habit(session, payload, today)
    _notify_planning(request)
    return created


@router.get("/{habit_id}", response_model=HabitResponse)
def get_habit(
    habit_id: str,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> HabitResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    return habit_service.get_habit(session, habit_id, today)


@router.patch("/{habit_id}", response_model=HabitResponse)
def update_habit(
    habit_id: str,
    payload: HabitUpdateRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> HabitResponse:
    _, today = _resolve_tz_and_today(session, request, tz)
    updated = habit_service.update_habit(session, habit_id, payload, today)
    _notify_planning(request)
    return updated


@router.delete("/{habit_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_habit(
    habit_id: str,
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> Response:
    habit_service.delete_habit(session, habit_id)
    _notify_planning(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{habit_id}/sessions", response_model=list[HabitSessionResponse])
def list_habit_sessions(
    habit_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> list[HabitSessionResponse]:
    return habit_service.list_habit_sessions(session, habit_id, limit=limit)


@router.post(
    "/{habit_id}/sessions",
    response_model=HabitSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def log_habit_session(
    habit_id: str,
    payload: HabitSessionCreateRequest,
    request: Request,
    tz: str | None = Query(default=None),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> HabitSessionResponse:
    zone, _ = _resolve_tz_and_today(session, request, tz)
    logged = habit_service.log_habit_session(session, habit_id, payload, zone)
    _notify_planning(request)
    return logged


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_habit_session(
    session_id: str,
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
) -> Response:
    habit_service.delete_habit_session(session, session_id)
    _notify_planning(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
