"""Tests for the dedicated Habits system: CRUD, weekly stats, no-backlog reset, and candidate selection."""

from datetime import date

from fastapi.testclient import TestClient

from app.config import Settings
from app.db.models import HabitModel, HabitSessionModel
from app.main import create_app
from app.schemas.common import TaskSource
from app.services.habits import compute_habit_stats, select_habit_candidates
from conftest import ADMIN_TOKEN, FakeProvider


def test_habits_crud_sessions_and_weekly_pace(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        clickup_api_token="",
        clickup_ai_memory_list_id="",
        sync_interval_seconds=0,
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        enable_background_sync=False,
    )
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}

        created = client.post(
            "/api/v1/habits",
            json={"name": "Guitar", "weekly_target": 2, "estimated_duration_minutes": 25},
            headers=headers,
        )
        assert created.status_code == 201
        habit = created.json()
        hid = habit["id"]
        assert habit["stats"]["completed_this_week"] == 0
        assert habit["stats"]["remaining_this_week"] == 2

        # Logging a session explicitly increments weekly count and marks completed_today.
        s1 = client.post(f"/api/v1/habits/{hid}/sessions", json={"notes": "Scales"}, headers=headers)
        assert s1.status_code == 201
        assert s1.json()["duration_minutes"] == 25

        after = client.get(f"/api/v1/habits/{hid}", headers=headers).json()
        assert after["stats"]["completed_this_week"] == 1
        assert after["stats"]["remaining_this_week"] == 1
        assert after["stats"]["completed_today"] is True

        # Pause habit updates status.
        paused = client.patch(f"/api/v1/habits/{hid}", json={"is_active": False}, headers=headers).json()
        assert paused["stats"]["pace_status"] == "paused"

        # Delete session decrements count back to 0.
        del_res = client.delete(f"/api/v1/habits/sessions/{s1.json()['id']}", headers=headers)
        assert del_res.status_code == 204
        assert client.get(f"/api/v1/habits/{hid}", headers=headers).json()["stats"]["completed_this_week"] == 0


def test_habit_candidate_selection_and_no_missed_week_backlog(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        clickup_api_token="",
        clickup_ai_memory_list_id="",
        sync_interval_seconds=0,
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        enable_background_sync=False,
    )
    with TestClient(app):
        with app.state.session_factory() as session:
            # Monday Dec 28, 2026
            monday = date(2026, 12, 28)

            art = HabitModel(name="Art", weekly_target=2, is_active=True)
            reading = HabitModel(name="Reading", weekly_target=1, is_active=True)
            guitar = HabitModel(name="Guitar", weekly_target=3, is_active=True)
            paused = HabitModel(name="Running", weekly_target=3, is_active=False)
            session.add_all([art, reading, guitar, paused])
            session.flush()

            # Last week had 0 Art sessions — must NOT create a backlog (> weekly_target).
            stats_art = compute_habit_stats(art, [], monday)
            assert stats_art.remaining_this_week == 2

            # Reading already met its weekly target today -> skipped.
            session.add(HabitSessionModel(habit_id=reading.id, session_date="2026-12-28"))
            # Art logged 10 days ago (previous week) -> eligible & neglected.
            session.add(HabitSessionModel(habit_id=art.id, session_date="2026-12-18"))
            # Guitar logged yesterday (Sunday of prev week) -> eligible, not neglected as long as Art.
            session.add(HabitSessionModel(habit_id=guitar.id, session_date="2026-12-27"))
            session.commit()

            candidates = select_habit_candidates(session, monday)
            names = [c.name for c in candidates]
            assert "Reading" not in names
            assert "Running" not in names
            assert names[0] == "Art"  # longest gap surfaces first
            assert "Guitar" in names

            # Dismissed habit is suppressed cleanly.
            filtered = select_habit_candidates(session, monday, recently_dismissed_keys={f"habit:{art.id}"})
            assert [c.name for c in filtered] == ["Guitar"]
