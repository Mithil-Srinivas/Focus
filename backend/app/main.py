"""FastAPI application factory and lifecycle management."""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.llm_provider import LLMProvider
from app.ai.service import PlanningService
from app.api import health
from app.api.v1.router import api_v1_router
from app.config import Settings, get_settings
from app.db.session import build_session_factory, create_db_engine, init_db
from app.errors import AppError
from app.integrations.base import TaskProvider
from app.integrations.clickup_docs import ClickUpDocsService
from app.integrations.registry import build_providers
from app.schemas.common import TaskSource
from app.services.sync import SyncService, run_periodic_sync_loop

logger = logging.getLogger(__name__)


def create_app(
    *,
    settings: Settings | None = None,
    providers_override: dict[TaskSource, TaskProvider] | None = None,
    llm_provider_override: LLMProvider | None = None,
    clickup_docs_service_override: ClickUpDocsService | None = None,
    enable_background_sync: bool = True,
) -> FastAPI:
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg.ensure_sqlite_parent_dir()
        engine = create_db_engine(cfg.database_url)
        init_db(engine)
        session_factory = build_session_factory(engine)
        providers = providers_override if providers_override is not None else build_providers(cfg)
        clickup_docs_service = (
            clickup_docs_service_override
            if clickup_docs_service_override is not None
            else ClickUpDocsService(settings=cfg)
        )
        planning_service = PlanningService(
            session_factory=session_factory,
            settings=cfg,
            llm_provider=llm_provider_override,
            clickup_docs_service=clickup_docs_service,
        )
        planning_service.set_loop(asyncio.get_running_loop())
        sync_service = SyncService(
            session_factory=session_factory,
            providers=providers,
            settings=cfg,
            on_tasks_changed=lambda: planning_service.schedule_refresh(force=False),
        )
        sync_service.ensure_sync_state_rows()

        app.state.settings = cfg
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.providers = providers
        app.state.clickup_docs_service = clickup_docs_service
        app.state.sync_service = sync_service
        app.state.planning_service = planning_service

        bg_task: asyncio.Task[None] | None = None
        if enable_background_sync and cfg.sync_interval_seconds > 0:
            bg_task = asyncio.create_task(
                run_periodic_sync_loop(sync_service, cfg.sync_interval_seconds)
            )

        try:
            yield
        finally:
            await planning_service.shutdown()
            if bg_task is not None:
                bg_task.cancel()
                try:
                    await bg_task
                except asyncio.CancelledError:
                    pass
            engine.dispose()

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description=(
            "Platform-independent backend unifying tasks from Todoist and ClickUp "
            "for Windows desktop and Android clients."
        ),
        lifespan=lifespan,
    )

    origins = cfg.parsed_cors_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors: list[dict[str, Any]] = [
            {
                "loc": list(err.get("loc", ())),
                "msg": str(err.get("msg", "")),
                "type": str(err.get("type", "")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed.",
                    "retryable": False,
                    "details": {"errors": sanitized_errors},
                }
            },
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(_request: Request, _exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception")
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An unexpected internal error occurred.",
                    "retryable": False,
                    "details": {},
                }
            },
        )

    app.include_router(health.router)
    app.include_router(api_v1_router)
    return app


app = create_app()
