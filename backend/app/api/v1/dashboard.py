"""Unified single-request dashboard endpoint."""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.auth import AuthPrincipal, get_db_session, get_settings_dep, require_client_auth
from app.config import Settings
from app.schemas.dashboard import DashboardResponse
from app.services.dashboard import build_dashboard

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("", response_model=DashboardResponse)
def get_dashboard(
    request: Request,
    tz: str | None = Query(default=None, description="Optional IANA timezone override."),
    upcoming_days: int | None = Query(default=None, ge=1, le=90),
    _principal: AuthPrincipal = Depends(require_client_auth),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings_dep),
) -> DashboardResponse:
    sync_statuses = request.app.state.sync_service.get_sync_statuses()
    return build_dashboard(
        session,
        settings=settings,
        sync_statuses=sync_statuses,
        tz_override=tz,
        upcoming_days_override=upcoming_days,
    )
