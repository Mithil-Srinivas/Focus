"""Synchronization engine, deduplication, error isolation, cooldown, and webhook tests."""

from fastapi.testclient import TestClient

from app.errors import UpstreamAuthError
from app.integrations.base import ExternalProject, ExternalTask
from app.schemas.common import Priority, SyncStatus, TaskSource
from tests.conftest import FakeProvider


def test_sync_deduplicates_preserves_metadata_and_handles_remote_removal(
    client: TestClient,
    device_headers: dict[str, str],
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    fake_clickup.projects = [
        ExternalProject(
            source=TaskSource.CLICKUP,
            external_id="list-eng",
            name="Engine",
            default_open_status="to do",
            default_closed_status="done",
        )
    ]
    fake_clickup.tasks = [
        ExternalTask(
            source=TaskSource.CLICKUP,
            external_id="c1",
            title="Implement parser",
            priority=Priority.HIGH,
            project_external_id="list-eng",
        )
    ]
    fake_todoist.projects = [
        ExternalProject(source=TaskSource.TODOIST, external_id="p1", name="Uni")
    ]
    fake_todoist.tasks = [
        ExternalTask(
            source=TaskSource.TODOIST,
            external_id="t1",
            title="Read paper",
            project_external_id="p1",
        )
    ]

    first = client.post("/api/v1/sync", json={"force": True}, headers=device_headers)
    assert first.status_code == 200
    assert all(r["status"] == SyncStatus.OK for r in first.json()["results"])

    tasks_resp = client.get("/api/v1/tasks", headers=device_headers).json()
    assert tasks_resp["total"] == 2
    by_ext = {t["external_id"]: t for t in tasks_resp["tasks"]}
    assert by_ext["t1"]["project_name"] == "Uni"
    assert by_ext["c1"]["project_name"] == "Engine"
    assert by_ext["c1"]["version"] == 1

    # Pin a project locally and verify sync preserves it.
    proj = client.get("/api/v1/projects?source=clickup", headers=device_headers).json()["projects"][0]
    patched = client.patch(
        f"/api/v1/projects/{proj['id']}",
        json={"pinned": True, "notes": "Thesis repo"},
        headers=device_headers,
    )
    assert patched.status_code == 200

    # Sync again with identical data -> no duplicates, no version bump.
    client.post("/api/v1/sync", json={"force": True}, headers=device_headers)
    tasks_resp2 = client.get("/api/v1/tasks", headers=device_headers).json()
    assert tasks_resp2["total"] == 2
    c1_after = next(t for t in tasks_resp2["tasks"] if t["external_id"] == "c1")
    assert c1_after["version"] == 1

    # Project local metadata survived sync.
    proj_after = client.get("/api/v1/projects?source=clickup", headers=device_headers).json()["projects"][0]
    assert proj_after["pinned"] is True
    assert proj_after["notes"] == "Thesis repo"

    # Remove Todoist task upstream -> marked deleted remotely, excluded from active list.
    fake_todoist.tasks = []
    client.post("/api/v1/sync", json={"source": "todoist", "force": True}, headers=device_headers)
    active = client.get("/api/v1/tasks", headers=device_headers).json()
    assert active["total"] == 1
    with_deleted = client.get("/api/v1/tasks?include_deleted=true", headers=device_headers).json()
    assert with_deleted["total"] == 2
    removed = next(t for t in with_deleted["tasks"] if t["external_id"] == "t1")
    assert removed["is_deleted_remotely"] is True


def test_sync_cooldown_and_error_isolation(
    client: TestClient,
    device_headers: dict[str, str],
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    fake_todoist.fail_fetch = UpstreamAuthError("todoist")
    fake_clickup.tasks = [
        ExternalTask(source=TaskSource.CLICKUP, external_id="c1", title="Still works")
    ]

    resp = client.post("/api/v1/sync", json={"force": True}, headers=device_headers)
    assert resp.status_code == 200
    by_source = {r["source"]: r for r in resp.json()["results"]}
    assert by_source["todoist"]["status"] == "error"
    assert by_source["todoist"]["error_code"] == "upstream_auth_failed"
    assert by_source["clickup"]["status"] == "ok"

    # Non-forced repeat hits cooldown.
    resp2 = client.post("/api/v1/sync", json={"force": False}, headers=device_headers)
    assert all(r["skipped"] is True and r["reason"] == "cooldown_active" for r in resp2.json()["results"])


def test_webhook_secret_verification(client: TestClient) -> None:
    assert client.post("/api/v1/sync/webhook/todoist").status_code == 401
    assert (
        client.post(
            "/api/v1/sync/webhook/todoist", headers={"X-Webhook-Secret": "wrong"}
        ).status_code
        == 401
    )
    ok = client.post(
        "/api/v1/sync/webhook/todoist",
        headers={"X-Webhook-Secret": "todoist-hook-secret"},
    )
    assert ok.status_code == 200
    assert ok.json()["accepted"] is True

    # ClickUp webhook secret is empty -> disabled (403).
    assert client.post("/api/v1/sync/webhook/clickup").status_code == 403
