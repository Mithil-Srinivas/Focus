"""Shared test fixtures and in-memory fake task providers."""

from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import UpstreamUnavailableError
from app.integrations.base import (
    CreateExternalTask,
    ExternalProject,
    ExternalTask,
    ProjectContext,
    UpdateExternalTask,
)
from app.main import create_app
from app.schemas.common import TaskSource


class FakeProvider:
    """In-memory TaskProvider fake for deterministic sync and API integration tests."""

    def __init__(self, source: TaskSource, *, configured: bool = True) -> None:
        self.source = source
        self.configured = configured
        self.projects: list[ExternalProject] = []
        self.tasks: list[ExternalTask] = []
        self.fail_fetch: Exception | None = None
        self.fail_create: Exception | None = None
        self.fail_update: Exception | None = None
        self.fail_complete: Exception | None = None
        self.create_calls: list[CreateExternalTask] = []
        self.update_calls: list[tuple[str, UpdateExternalTask, ProjectContext | None]] = []
        self.complete_calls: list[tuple[str, bool, ProjectContext | None]] = []
        self.return_task_on_complete: bool = source == TaskSource.CLICKUP
        self._seq = 1

    def is_configured(self) -> bool:
        return self.configured

    async def fetch_projects(self) -> list[ExternalProject]:
        if self.fail_fetch:
            raise self.fail_fetch
        return list(self.projects)

    async def fetch_tasks(self) -> list[ExternalTask]:
        if self.fail_fetch:
            raise self.fail_fetch
        return list(self.tasks)

    async def create_task(self, payload: CreateExternalTask) -> ExternalTask:
        if self.fail_create:
            raise self.fail_create
        self.create_calls.append(payload)
        ext_id = f"{self.source.value}-created-{self._seq}"
        self._seq += 1
        task = ExternalTask(
            source=self.source,
            external_id=ext_id,
            title=payload.title,
            description=payload.description,
            due_date=payload.due_date
            or (payload.due_datetime.date().isoformat() if payload.due_datetime else None),
            due_datetime=payload.due_datetime,
            has_due_time=payload.due_datetime is not None,
            priority=payload.priority,
            is_completed=False,
            project_external_id=payload.project_external_id,
            labels=list(payload.labels),
            external_url=f"https://example.test/{self.source.value}/{ext_id}",
            external_updated_at=datetime.now(timezone.utc),
        )
        self.tasks.append(task)
        return task

    async def update_task(
        self,
        external_id: str,
        payload: UpdateExternalTask,
        project: ProjectContext | None = None,
    ) -> ExternalTask:
        if self.fail_update:
            raise self.fail_update
        self.update_calls.append((external_id, payload, project))
        for idx, existing in enumerate(self.tasks):
            if existing.external_id == external_id:
                updated = ExternalTask(
                    source=existing.source,
                    external_id=existing.external_id,
                    title=payload.title if payload.title is not None else existing.title,
                    description=(
                        payload.description
                        if payload.description is not None
                        else existing.description
                    ),
                    due_date=None
                    if payload.clear_due
                    else (
                        payload.due_date
                        if payload.due_date is not None
                        else existing.due_date
                    ),
                    due_datetime=None
                    if payload.clear_due
                    else (
                        payload.due_datetime
                        if payload.due_datetime is not None
                        else existing.due_datetime
                    ),
                    has_due_time=(
                        False
                        if payload.clear_due
                        else (payload.due_datetime is not None or existing.has_due_time)
                    ),
                    priority=(
                        payload.priority if payload.priority is not None else existing.priority
                    ),
                    is_completed=existing.is_completed,
                    status_label=existing.status_label,
                    project_external_id=existing.project_external_id,
                    project_name=existing.project_name,
                    labels=list(payload.labels) if payload.labels is not None else list(existing.labels),
                    external_url=existing.external_url,
                    external_updated_at=datetime.now(timezone.utc),
                )
                self.tasks[idx] = updated
                return updated
        raise UpstreamUnavailableError(self.source.value, "Fake task not found.")

    async def set_completed(
        self,
        external_id: str,
        completed: bool,
        project: ProjectContext | None = None,
    ) -> ExternalTask | None:
        if self.fail_complete:
            raise self.fail_complete
        self.complete_calls.append((external_id, completed, project))
        for idx, existing in enumerate(self.tasks):
            if existing.external_id == external_id:
                status_label = (
                    (project.default_closed_status if project else "complete")
                    if completed
                    else (project.default_open_status if project else "to do")
                )
                updated = ExternalTask(
                    source=existing.source,
                    external_id=existing.external_id,
                    title=existing.title,
                    description=existing.description,
                    due_date=existing.due_date,
                    due_datetime=existing.due_datetime,
                    has_due_time=existing.has_due_time,
                    priority=existing.priority,
                    is_completed=completed,
                    status_label=status_label if self.return_task_on_complete else None,
                    completed_at=datetime.now(timezone.utc) if completed else None,
                    project_external_id=existing.project_external_id,
                    project_name=existing.project_name,
                    labels=list(existing.labels),
                    external_url=existing.external_url,
                    external_updated_at=datetime.now(timezone.utc),
                )
                self.tasks[idx] = updated
                return updated if self.return_task_on_complete else None
        return None


ADMIN_TOKEN = "test-admin-secret-token"


@pytest.fixture
def fake_todoist() -> FakeProvider:
    return FakeProvider(TaskSource.TODOIST, configured=True)


@pytest.fixture
def fake_clickup() -> FakeProvider:
    return FakeProvider(TaskSource.CLICKUP, configured=True)


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        default_timezone="UTC",
        sync_cooldown_seconds=30,
        sync_interval_seconds=0,
        todoist_webhook_secret="todoist-hook-secret",
        clickup_webhook_secret="",
    )


@pytest.fixture
def client(
    test_settings: Settings, fake_todoist: FakeProvider, fake_clickup: FakeProvider
) -> Iterator[TestClient]:
    app = create_app(
        settings=test_settings,
        providers_override={
            TaskSource.TODOIST: fake_todoist,
            TaskSource.CLICKUP: fake_clickup,
        },
        enable_background_sync=False,
    )
    with TestClient(app) as tc:
        yield tc


@pytest.fixture
def admin_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {ADMIN_TOKEN}"}


@pytest.fixture
def device_headers(client: TestClient, admin_headers: dict[str, str]) -> dict[str, str]:
    resp = client.post("/api/v1/auth/tokens", json={"name": "Test Device"}, headers=admin_headers)
    assert resp.status_code == 201
    return {"Authorization": f"Bearer {resp.json()['token']}"}
