"""Dashboard bucketing (timezone-aware) and user preference tests."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.integrations.base import ExternalProject, ExternalTask
from app.schemas.common import Priority, TaskSource
from app.services.dashboard import build_dashboard
from tests.conftest import FakeProvider


def test_dashboard_buckets_and_timezone_accuracy(
    client: TestClient,
    device_headers: dict[str, str],
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    # Choose a fixed moment: 2026-12-27T20:00:00Z -> 2026-12-28T01:30:00+05:30 in Asia/Kolkata.
    now_utc = datetime(2026, 12, 27, 20, 0, 0, tzinfo=timezone.utc)
    kolkata_today = now_utc.astimezone(ZoneInfo("Asia/Kolkata")).date()

    fake_todoist.tasks = [
        ExternalTask(
            source=TaskSource.TODOIST,
            external_id="overdue-1",
            title="Overdue quiz",
            due_date=(kolkata_today - timedelta(days=1)).isoformat(),
            priority=Priority.HIGH,
        ),
        ExternalTask(
            source=TaskSource.TODOIST,
            external_id="today-timed",
            title="Early morning call",
            due_date="2026-12-27",
            due_datetime=datetime(2026, 12, 27, 22, 0, 0, tzinfo=timezone.utc),  # 03:30 IST on Dec 28
            has_due_time=True,
            priority=Priority.MEDIUM,
        ),
        ExternalTask(
            source=TaskSource.TODOIST,
            external_id="upcoming-1",
            title="Next week lab",
            due_date=(kolkata_today + timedelta(days=3)).isoformat(),
        ),
        ExternalTask(
            source=TaskSource.TODOIST,
            external_id="far-future",
            title="Later exam",
            due_date=(kolkata_today + timedelta(days=30)).isoformat(),
        ),
        ExternalTask(
            source=TaskSource.TODOIST,
            external_id="unscheduled-urgent",
            title="Important idea",
            priority=Priority.URGENT,
        ),
    ]
    fake_clickup.projects = [
        ExternalProject(source=TaskSource.CLICKUP, external_id="cu-p1", name="Alpha")
    ]
    fake_clickup.tasks = [
        ExternalTask(
            source=TaskSource.CLICKUP,
            external_id="cu-t1",
            title="Ship feature",
            project_external_id="cu-p1",
            due_date=kolkata_today.isoformat(),
        )
    ]

    client.post("/api/v1/sync", json={"force": True}, headers=device_headers)

    with client.app.state.session_factory() as session:
        dash = build_dashboard(
            session,
            settings=client.app.state.settings,
            sync_statuses=client.app.state.sync_service.get_sync_statuses(),
            tz_override="Asia/Kolkata",
            now_utc=now_utc,
        )

    assert [t.external_id for t in dash.overdue] == ["overdue-1"]
    assert {t.external_id for t in dash.today} == {"today-timed", "cu-t1"}
    assert [t.external_id for t in dash.upcoming] == ["upcoming-1"]
    assert len(dash.active_projects) == 1
    assert dash.active_projects[0].project.open_task_count == 1

    # Enabling include_important_in_today brings unscheduled urgent task into Today.
    pref_resp = client.patch(
        "/api/v1/preferences",
        json={"timezone": "Asia/Kolkata", "include_important_in_today": True, "upcoming_days": 5},
        headers=device_headers,
    )
    assert pref_resp.status_code == 200
    assert pref_resp.json()["timezone"] == "Asia/Kolkata"

    with client.app.state.session_factory() as session:
        dash2 = build_dashboard(
            session,
            settings=client.app.state.settings,
            sync_statuses=client.app.state.sync_service.get_sync_statuses(),
            now_utc=now_utc,
        )
    assert "unscheduled-urgent" in {t.external_id for t in dash2.today}


def test_preferences_reject_invalid_timezone(
    client: TestClient, device_headers: dict[str, str]
) -> None:
    resp = client.patch(
        "/api/v1/preferences",
        json={"timezone": "Not/A_Timezone"},
        headers=device_headers,
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"
