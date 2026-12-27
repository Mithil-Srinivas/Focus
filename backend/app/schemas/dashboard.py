"""Unified dashboard payload designed for desktop and Android widgets."""

from datetime import datetime

from pydantic import BaseModel

from app.schemas.projects import ProjectResponse
from app.schemas.sync import SyncStateResponse
from app.schemas.tasks import TaskResponse


class ActiveProjectSummary(BaseModel):
    project: ProjectResponse
    tasks: list[TaskResponse]


class DashboardResponse(BaseModel):
    server_time: datetime
    timezone: str
    overdue: list[TaskResponse]
    today: list[TaskResponse]
    upcoming: list[TaskResponse]
    unscheduled: list[TaskResponse] = []
    active_projects: list[ActiveProjectSummary]
    sync_status: list[SyncStateResponse]
