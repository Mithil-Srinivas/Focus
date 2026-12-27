"""Tests for Todoist native Quick Add delegation and ClickUp natural date+time fallback."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.services.natural_date import parse_natural_due_date
from tests.conftest import FakeProvider


def test_parse_common_natural_date_and_time_phrases() -> None:
    ref = date(2026, 12, 28)  # Monday
    ist = ZoneInfo("Asia/Kolkata")
    now_local = datetime(2026, 12, 28, 10, 0, tzinfo=ist)

    r_today = parse_natural_due_date("homework today", ref, tz=ist, now_local=now_local)
    assert r_today is not None
    assert r_today.cleaned_title == "homework"
    assert r_today.due_date == "2026-12-28"
    assert r_today.due_datetime is None

    r_tom_time = parse_natural_due_date(
        "assignment tom at 7 pm", ref, tz=ist, now_local=now_local
    )
    assert r_tom_time is not None
    assert r_tom_time.cleaned_title == "assignment"
    assert r_tom_time.due_date == "2026-12-29"
    assert r_tom_time.due_datetime is not None
    # 19:00 IST == 13:30 UTC
    assert r_tom_time.due_datetime.hour == 13
    assert r_tom_time.due_datetime.minute == 30

    r_time_only_future = parse_natural_due_date("call at 5pm", ref, tz=ist, now_local=now_local)
    assert r_time_only_future is not None
    assert r_time_only_future.cleaned_title == "call"
    assert r_time_only_future.due_date == "2026-12-28"
    assert r_time_only_future.due_datetime is not None
    assert r_time_only_future.due_datetime.astimezone(ist).hour == 17

    r_time_only_past = parse_natural_due_date("standup at 8am", ref, tz=ist, now_local=now_local)
    assert r_time_only_past is not None
    assert r_time_only_past.due_date == "2026-12-29"

    r_24h = parse_natural_due_date("quiz tomorrow 14:30", ref, tz=ist, now_local=now_local)
    assert r_24h is not None
    assert r_24h.cleaned_title == "quiz"
    assert r_24h.due_datetime is not None
    assert r_24h.due_datetime.astimezone(ist).hour == 14
    assert r_24h.due_datetime.astimezone(ist).minute == 30

    # Bare trailing chapter number must NOT be misparsed as a time.
    assert parse_natural_due_date("Read chapter 4", ref, tz=ist, now_local=now_local) is None
    assert parse_natural_due_date("today", ref, tz=ist, now_local=now_local) is None
    assert parse_natural_due_date("Regular task", ref, tz=ist, now_local=now_local) is None


def test_todoist_delegates_to_native_quick_add_while_clickup_parses_locally(
    client: TestClient,
    device_headers: dict[str, str],
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    # Todoist: raw text forwarded directly with use_native_quick_add=True
    td_resp = client.post(
        "/api/v1/tasks",
        json={"title": "assignment tom at 7 pm p1", "source": "todoist"},
        headers=device_headers,
    )
    assert td_resp.status_code == 201
    assert fake_todoist.create_calls[-1].title == "assignment tom at 7 pm p1"
    assert fake_todoist.create_calls[-1].use_native_quick_add is True
    assert fake_todoist.create_calls[-1].due_date is None

    # Empty-string default_todoist_project_id (from blank .env) must still use Quick Add
    td_empty_proj = client.post(
        "/api/v1/tasks",
        json={"title": "lab tomorrow at 5 pm", "source": "todoist", "project_external_id": ""},
        headers=device_headers,
    )
    assert td_empty_proj.status_code == 201
    assert fake_todoist.create_calls[-1].use_native_quick_add is True
    assert fake_todoist.create_calls[-1].project_external_id is None

    # Opting out disables native quick add
    td_raw = client.post(
        "/api/v1/tasks",
        json={
            "title": "Read article tomorrow",
            "source": "todoist",
            "parse_natural_date": False,
        },
        headers=device_headers,
    )
    assert td_raw.status_code == 201
    assert fake_todoist.create_calls[-1].use_native_quick_add is False

    # ClickUp: parsed deterministically into title + due_datetime
    cu_resp = client.post(
        "/api/v1/tasks",
        json={"title": "fix bug tom at 7 pm", "source": "clickup"},
        headers=device_headers,
    )
    assert cu_resp.status_code == 201
    last_cu = fake_clickup.create_calls[-1]
    assert last_cu.title == "fix bug"
    assert last_cu.due_datetime is not None
    assert last_cu.use_native_quick_add is False
