"""Authoritative write-through task mutation, idempotency, and conflict tests."""

from fastapi.testclient import TestClient

from app.errors import UpstreamUnavailableError
from app.integrations.base import ExternalProject, ExternalTask
from app.schemas.common import TaskSource
from tests.conftest import FakeProvider


def test_quick_capture_defaults_to_todoist_and_is_idempotent(
    client: TestClient,
    device_headers: dict[str, str],
    fake_todoist: FakeProvider,
) -> None:
    payload = {
        "title": "Finish assignment 3",
        "due_date": "2026-12-28",
        "priority": "high",
        "client_request_id": "req-abc-123",
    }
    first = client.post("/api/v1/tasks", json=payload, headers=device_headers)
    assert first.status_code == 201
    task = first.json()
    assert task["source"] == "todoist"
    assert task["priority"] == "high"
    assert len(fake_todoist.create_calls) == 1

    # Retrying with the same client_request_id must not create a duplicate upstream task.
    second = client.post("/api/v1/tasks", json=payload, headers=device_headers)
    assert second.status_code == 201
    assert second.json()["id"] == task["id"]
    assert len(fake_todoist.create_calls) == 1


def test_optimistic_concurrency_conflict_and_authoritative_failure(
    client: TestClient,
    device_headers: dict[str, str],
    fake_clickup: FakeProvider,
) -> None:
    fake_clickup.projects = [
        ExternalProject(
            source=TaskSource.CLICKUP,
            external_id="list-1",
            name="App",
            default_open_status="open",
            default_closed_status="shipped",
        )
    ]
    fake_clickup.tasks = [
        ExternalTask(
            source=TaskSource.CLICKUP,
            external_id="cu-1",
            title="Initial title",
            project_external_id="list-1",
        )
    ]
    client.post("/api/v1/sync", json={"source": "clickup", "force": True}, headers=device_headers)
    task = client.get("/api/v1/tasks", headers=device_headers).json()["tasks"][0]
    task_id = task["id"]

    # Upstream failure leaves local DB state unchanged.
    fake_clickup.fail_update = UpstreamUnavailableError("clickup")
    fail_resp = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"title": "Should not save"},
        headers=device_headers,
    )
    assert fail_resp.status_code == 503
    assert client.get(f"/api/v1/tasks/{task_id}", headers=device_headers).json()["title"] == "Initial title"

    # Successful update increments version.
    fake_clickup.fail_update = None
    ok_resp = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"title": "Updated title", "expected_version": 1},
        headers=device_headers,
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["version"] == 2

    # Stale expected_version triggers 409 Conflict with authoritative current_task.
    stale_resp = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"title": "Stale overwrite", "expected_version": 1},
        headers=device_headers,
    )
    assert stale_resp.status_code == 409
    assert stale_resp.json()["error"]["code"] == "conflict"
    assert stale_resp.json()["error"]["details"]["current_task"]["title"] == "Updated title"

    # Complete forwards cached ClickUp closed status ('shipped').
    done_resp = client.post(
        f"/api/v1/tasks/{task_id}/complete",
        json={"expected_version": 2},
        headers=device_headers,
    )
    assert done_resp.status_code == 200
    assert done_resp.json()["is_completed"] is True
    assert fake_clickup.complete_calls[0][2].default_closed_status == "shipped"
