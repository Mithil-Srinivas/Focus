"""Tests for the official Todoist API v1 adapter."""

import json

import httpx
import pytest

from app.errors import UpstreamAuthError, UpstreamRateLimitError
from app.integrations.base import CreateExternalTask, UpdateExternalTask
from app.integrations.todoist import TodoistProvider
from app.schemas.common import Priority


async def test_todoist_pagination_and_priority_normalization() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.headers["Authorization"] == "Bearer td_test"
        if request.url.path == "/api/v1/projects":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"id": "p1", "name": "University", "is_archived": False},
                        {"id": "p2", "name": "Old", "is_archived": True},
                    ],
                    "next_cursor": None,
                },
            )
        if request.url.path == "/api/v1/tasks":
            cursor = request.url.params.get("cursor")
            if cursor is None:
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "id": "t1",
                                "content": "Exam Prep",
                                "description": "Chapters 1-5",
                                "priority": 4,  # P1 Urgent in Todoist
                                "due": {"date": "2026-12-28"},
                                "project_id": "p1",
                                "labels": ["exam"],
                                "checked": False,
                            }
                        ],
                        "next_cursor": "page2",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "t2",
                            "content": "Buy milk",
                            "priority": 1,  # P4 Default/None in Todoist
                            "due": {"date": "2026-12-29T18:30:00Z"},
                            "project_id": "p1",
                            "labels": [],
                            "checked": False,
                        }
                    ],
                    "next_cursor": None,
                },
            )
        return httpx.Response(404)

    provider = TodoistProvider(api_token="td_test", transport=httpx.MockTransport(handler))
    projects = await provider.fetch_projects()
    assert [p.external_id for p in projects] == ["p1"]

    tasks = await provider.fetch_tasks()
    assert len(tasks) == 2
    assert tasks[0].priority == Priority.URGENT
    assert tasks[0].due_date == "2026-12-28"
    assert tasks[0].has_due_time is False
    assert tasks[1].priority == Priority.NONE
    assert tasks[1].has_due_time is True
    assert tasks[1].due_datetime is not None


async def test_todoist_create_update_close() -> None:
    seen: list[tuple[str, str, dict | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == "POST" and request.url.path == "/api/v1/tasks":
            return httpx.Response(
                200,
                json={
                    "id": "t10",
                    "content": body["content"],
                    "priority": body["priority"],
                    "due": {"date": body["due_date"]},
                    "labels": body["labels"],
                    "checked": False,
                },
            )
        if request.method == "POST" and request.url.path == "/api/v1/tasks/t10":
            return httpx.Response(
                200,
                json={"id": "t10", "content": body["content"], "priority": 3, "checked": False},
            )
        if request.method == "POST" and request.url.path == "/api/v1/tasks/t10/close":
            return httpx.Response(204)
        return httpx.Response(404)

    provider = TodoistProvider(api_token="td_test", transport=httpx.MockTransport(handler))
    created = await provider.create_task(
        CreateExternalTask(
            title="Submit lab",
            due_date="2026-12-30",
            priority=Priority.HIGH,
            labels=["cs301"],
        )
    )
    assert created.priority == Priority.HIGH
    assert seen[0][2]["priority"] == 3

    updated = await provider.update_task(
        "t10", UpdateExternalTask(title="Submit lab v2", clear_due=True)
    )
    assert updated.title == "Submit lab v2"
    assert seen[1][2]["due_string"] == "no date"

    result = await provider.set_completed("t10", True)
    assert result is None
    assert seen[2][:2] == ("POST", "/api/v1/tasks/t10/close")


async def test_todoist_error_mapping() -> None:
    def auth_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Unauthorized"})

    p_auth = TodoistProvider(api_token="bad", transport=httpx.MockTransport(auth_handler))
    with pytest.raises(UpstreamAuthError):
        await p_auth.fetch_tasks()

    def rate_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "12"})

    p_rate = TodoistProvider(api_token="ok", transport=httpx.MockTransport(rate_handler))
    with pytest.raises(UpstreamRateLimitError):
        await p_rate.fetch_tasks()


async def test_todoist_native_quick_add_and_floating_timezone() -> None:
    seen: list[tuple[str, str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        seen.append((request.method, request.url.path, body))
        return httpx.Response(
            200,
            json={
                "id": "t99",
                "content": "assignment",
                "priority": 4,
                "due": {
                    "date": "2026-12-29T19:00:00",  # floating local time in IST
                    "timezone": "Asia/Kolkata",
                    "string": "tomorrow at 7 pm",
                },
                "checked": False,
            },
        )

    provider = TodoistProvider(
        api_token="td_test",
        default_timezone="Asia/Kolkata",
        transport=httpx.MockTransport(handler),
    )
    created = await provider.create_task(
        CreateExternalTask(
            title="assignment tom at 7 pm",
            priority=Priority.URGENT,
            use_native_quick_add=True,
        )
    )
    assert seen[0][0] == "POST"
    assert seen[0][1] == "/api/v1/tasks/quick"
    assert seen[0][2]["text"] == "assignment tom at 7 pm p1"
    assert seen[0][2]["auto_reminder"] is True
    assert created.title == "assignment"
    assert created.has_due_time is True
    assert created.due_datetime is not None
    # 19:00 IST == 13:30 UTC
    assert created.due_datetime.hour == 13
    assert created.due_datetime.minute == 30
