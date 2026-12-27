"""Tests for the official ClickUp API v2 adapter."""

import json

import httpx
import pytest

from app.errors import ValidationAppError
from app.integrations.base import ProjectContext, UpdateExternalTask
from app.integrations.clickup import ClickUpProvider
from app.schemas.common import Priority


async def test_clickup_discovery_and_task_normalization() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        # ClickUp personal API token uses raw Authorization header without Bearer.
        assert request.headers["Authorization"] == "pk_test"
        path = request.url.path
        if path == "/api/v2/team":
            return httpx.Response(200, json={"teams": [{"id": "team1", "name": "Eng"}]})
        if path == "/api/v2/team/team1/space":
            return httpx.Response(
                200,
                json={
                    "spaces": [
                        {
                            "id": "space1",
                            "name": "Engineering",
                            "statuses": [
                                {"status": "backlog", "type": "open"},
                                {"status": "done", "type": "closed"},
                            ],
                        }
                    ]
                },
            )
        if path == "/api/v2/space/space1/folder":
            return httpx.Response(
                200,
                json={
                    "folders": [
                        {
                            "id": "f1",
                            "name": "Core",
                            "lists": [
                                {
                                    "id": "list1",
                                    "name": "Backend",
                                    "statuses": [
                                        {"status": "to do", "type": "open"},
                                        {"status": "complete", "type": "closed"},
                                    ],
                                }
                            ],
                        }
                    ]
                },
            )
        if path == "/api/v2/space/space1/list":
            return httpx.Response(200, json={"lists": [{"id": "list2", "name": "Ideas"}]})
        if path == "/api/v2/team/team1/task":
            page = request.url.params.get("page")
            if page == "0":
                return httpx.Response(
                    200,
                    json={
                        "tasks": [
                            {
                                "id": "cu1",
                                "name": "Fix sync race condition",
                                "text_content": "Add per-source lock",
                                "status": {"status": "in progress", "type": "custom"},
                                "priority": {"id": "1"},  # Urgent
                                "due_date": "1766880000000",  # 2025-12-28T00:00:00Z
                                "list": {"id": "list1", "name": "Backend"},
                                "tags": [{"name": "bug"}],
                                "url": "https://app.clickup.com/t/cu1",
                            }
                        ],
                        "last_page": False,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "tasks": [
                        {
                            "id": "cu2",
                            "name": "Polish docs",
                            "status": {"status": "to do", "type": "open"},
                            "priority": {"id": "4"},  # Low
                            "list": {"id": "list2", "name": "Ideas"},
                            "tags": [],
                        }
                    ],
                    "last_page": True,
                },
            )
        return httpx.Response(404)

    provider = ClickUpProvider(api_token="pk_test", transport=httpx.MockTransport(handler))
    projects = await provider.fetch_projects()
    assert len(projects) == 2
    by_id = {p.external_id: p for p in projects}
    assert by_id["list1"].default_closed_status == "complete"
    assert by_id["list1"].parent_name == "Engineering / Core"
    assert by_id["list2"].default_closed_status == "done"  # Inherited from space

    tasks = await provider.fetch_tasks()
    assert len(tasks) == 2
    assert tasks[0].priority == Priority.URGENT
    assert tasks[0].status_label == "in progress"
    assert tasks[0].labels == ["bug"]
    assert tasks[1].priority == Priority.LOW


async def test_clickup_complete_uses_cached_status_and_rejects_label_replace() -> None:
    seen_body: dict | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen_body
        seen_body = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "id": "cu1",
                "name": "Fix bug",
                "status": {"status": "shipped", "type": "closed"},
                "list": {"id": "list1", "name": "Backend"},
            },
        )

    provider = ClickUpProvider(api_token="pk_test", transport=httpx.MockTransport(handler))
    ctx = ProjectContext(
        external_id="list1",
        default_open_status="open",
        default_closed_status="shipped",
    )
    updated = await provider.set_completed("cu1", True, project=ctx)
    assert seen_body == {"status": "shipped"}
    assert updated is not None
    assert updated.is_completed is True

    with pytest.raises(ValidationAppError):
        await provider.update_task("cu1", UpdateExternalTask(labels=["new"]))
