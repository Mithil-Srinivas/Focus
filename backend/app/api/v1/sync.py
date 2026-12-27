"""Synchronization status, manual refresh, and webhook-hint endpoints."""

import hmac

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request

from app.auth import AuthPrincipal, get_settings_dep, require_client_auth
from app.config import Settings
from app.errors import ForbiddenError, UnauthorizedError
from app.schemas.common import TaskSource
from app.schemas.sync import (
    SyncStateResponse,
    SyncTriggerRequest,
    SyncTriggerResponse,
    WebhookAckResponse,
)

router = APIRouter(prefix="/sync", tags=["sync"])


@router.get("/status", response_model=list[SyncStateResponse])
def get_sync_status(
    request: Request,
    _principal: AuthPrincipal = Depends(require_client_auth),
) -> list[SyncStateResponse]:
    return request.app.state.sync_service.get_sync_statuses()


@router.post("", response_model=SyncTriggerResponse)
async def trigger_sync(
    request: Request,
    payload: SyncTriggerRequest | None = None,
    _principal: AuthPrincipal = Depends(require_client_auth),
) -> SyncTriggerResponse:
    sync_service = request.app.state.sync_service
    body = payload or SyncTriggerRequest()
    results = await sync_service.sync_all(source=body.source, force=body.force)
    return SyncTriggerResponse(
        results=results,
        sync_status=sync_service.get_sync_statuses(),
    )


@router.post("/webhook/{source}", response_model=WebhookAckResponse)
async def receive_webhook_trigger(
    source: TaskSource,
    request: Request,
    background_tasks: BackgroundTasks,
    x_webhook_secret: str | None = Header(default=None),
    settings: Settings = Depends(get_settings_dep),
) -> WebhookAckResponse:
    expected = (
        settings.todoist_webhook_secret.get_secret_value().strip()
        if source == TaskSource.TODOIST
        else settings.clickup_webhook_secret.get_secret_value().strip()
    )
    if not expected:
        raise ForbiddenError(f"Webhook trigger is not enabled for '{source.value}'.")
    if not x_webhook_secret or not hmac.compare_digest(x_webhook_secret, expected):
        raise UnauthorizedError("Invalid webhook secret.")

    sync_service = request.app.state.sync_service
    background_tasks.add_task(sync_service.sync_source, source, force=False)
    return WebhookAckResponse(accepted=True, source=source, scheduled=True)
