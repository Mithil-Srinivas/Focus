"""Tests for the Phase 5 lightweight local AI planning engine."""

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.llm_provider import LLMUnavailableError, extract_json_object
from app.ai.memory_store import ClickUpMemoryStore
from app.config import Settings
from app.db.models import (
    AIActivityLogModel,
    AILearningGoalModel,
    ProjectModel,
    TaskModel,
)
from app.integrations.base import ExternalProject, ExternalTask
from app.main import create_app
from app.schemas.common import Priority, TaskSource
from tests.conftest import ADMIN_TOKEN, FakeProvider


class FakeLLMProvider:
    def __init__(self, *, configured: bool = True, response: dict | None = None, fail: Exception | None = None) -> None:
        self._configured = configured
        self._response = response
        self._fail = fail
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    async def generate_json(self, *, system_prompt: str, user_prompt: str) -> dict:
        self.calls += 1
        if self._fail is not None:
            raise self._fail
        return self._response or {"recommendations": []}


def test_extract_json_object_handles_fences_and_preamble() -> None:
    assert extract_json_object('{"recommendations": []}') == {"recommendations": []}
    fenced = 'Sure! Here you go:\n```json\n{"recommendations": [{"title": "x"}]}\n```'
    assert extract_json_object(fenced)["recommendations"][0]["title"] == "x"
    prose = 'Result: {"recommendations": []} done.'
    assert extract_json_object(prose) == {"recommendations": []}
    thought = '<think>Consider {draft: "skip"} first</think>\n{"recommendations": [{"title": "ok"}]}'
    assert extract_json_object(thought)["recommendations"][0]["title"] == "ok"
    with pytest.raises(LLMUnavailableError):
        extract_json_object("no json here")


def test_clickup_ai_memory_list_is_isolated_from_normal_sync(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        sync_interval_seconds=0,
        clickup_ai_memory_list_id="mem-list-99",
    )
    fake_clickup.projects = [
        ExternalProject(source=TaskSource.CLICKUP, external_id="eng-list", name="CUDA Sim"),
        ExternalProject(source=TaskSource.CLICKUP, external_id="mem-list-99", name="Focus AI Memory"),
    ]
    fake_clickup.tasks = [
        ExternalTask(
            source=TaskSource.CLICKUP,
            external_id="cu-real",
            title="Shared-memory interpolation",
            project_external_id="eng-list",
        ),
        ExternalTask(
            source=TaskSource.CLICKUP,
            external_id="cu-goal-1",
            title="[GOAL] Compiler Design",
            project_external_id="mem-list-99",
        ),
    ]
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        enable_background_sync=False,
    )
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        client.post("/api/v1/sync", json={"source": "clickup", "force": True}, headers=headers)
        tasks = client.get("/api/v1/tasks", headers=headers).json()["tasks"]
        projects = client.get("/api/v1/projects", headers=headers).json()["projects"]
        assert [t["external_id"] for t in tasks] == ["cu-real"]
        assert [p["external_id"] for p in projects] == ["eng-list"]


def test_llm_validation_rejects_hallucinations_and_feedback_suppresses_dismissed(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    llm = FakeLLMProvider(configured=True)
    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        clickup_api_token="",
        clickup_ai_memory_list_id="",
        sync_interval_seconds=0,
        ai_plan_cooldown_seconds=0,
        ai_max_recommendations=3,
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        llm_provider_override=llm,
        enable_background_sync=False,
    )
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}

        with app.state.session_factory() as session:
            # Normal project task (outside `loaf`)
            real_task = TaskModel(
                source="clickup",
                external_id="cu-1",
                title="Bilinear interpolation",
                priority="high",
                priority_rank=3,
                project_external_id="eng",
                project_name="CUDA Sim",
            )
            mandatory_task = TaskModel(
                source="todoist",
                external_id="td-due",
                title="Quiz tomorrow",
                due_date=datetime.now(timezone.utc).date().isoformat(),
                priority="urgent",
                priority_rank=4,
            )
            # `loaf` Habits list & Learning subject folder
            habit_proj = ProjectModel(
                source="clickup",
                external_id="list-habits",
                name="Habits",
                parent_name="loaf",
                space_id="space-loaf",
                folder_id=None,
            )
            learning_proj = ProjectModel(
                source="clickup",
                external_id="list-compiler",
                name="Topics",
                parent_name="loaf / Compiler Design",
                space_id="space-loaf",
                folder_id="folder-compiler",
            )
            habit_task = TaskModel(
                source="clickup",
                external_id="h-guitar",
                title="Guitar practice",
                project_external_id="list-habits",
                project_name="Habits",
                due_date=datetime.now(timezone.utc).date().isoformat(),
            )
            learning_task = TaskModel(
                source="clickup",
                external_id="l-ssa",
                title="SSA Form",
                status_label="In Progress",
                project_external_id="list-compiler",
                project_name="Topics",
                labels=["ch-2"],
                order_index=1.0,
            )
            session.add_all([habit_proj, learning_proj, real_task, mandatory_task, habit_task, learning_task])
            session.commit()
            real_task_id = real_task.id
            mandatory_id = mandatory_task.id
            habit_task_id = habit_task.id
            learning_task_id = learning_task.id

        # GET /plan never invokes the LLM.
        cached = client.get("/api/v1/planning/plan", headers=headers).json()
        assert llm.calls == 0
        assert [t["id"] for t in cached["mandatory_tasks"]] == [mandatory_id]

        # Mix valid & invalid LLM suggestions across all 3 separate sections.
        llm._response = {
            "tasks": [
                {
                    "recommendation_type": "project_task",
                    "title": "Hallucinated task",
                    "reason": "Does not exist.",
                    "associated_task_id": "nonexistent-id",
                    "priority": "high",
                },
                {
                    "recommendation_type": "project_task",
                    "title": "Cross-pool habit leak",
                    "reason": "Should be rejected from tasks pool.",
                    "associated_task_id": habit_task_id,
                    "priority": "medium",
                },
                {
                    "recommendation_type": "project_task",
                    "title": "Work on Bilinear interpolation",
                    "reason": "Active feature in CUDA Sim.",
                    "associated_task_id": real_task_id,
                    "priority": "high",
                },
            ],
            "habits": [
                {
                    "title": "Fake habit",
                    "reason": "Not in ClickUp Habits list.",
                    "associated_task_id": real_task_id,
                    "priority": "medium",
                },
                {
                    "title": "Guitar practice",
                    "reason": "Scheduled for today in Habits.",
                    "associated_task_id": habit_task_id,
                    "priority": "medium",
                },
            ],
            "learning": [
                {
                    "recommendation_type": "learning",
                    "title": "Hallucinated topic",
                    "reason": "Not in loaf learning folders.",
                    "associated_task_id": "fake-topic",
                    "priority": "medium",
                },
                {
                    "recommendation_type": "continuity",
                    "title": "SSA Form",
                    "reason": "Continue your in-progress Compiler Design subtopic.",
                    "associated_task_id": learning_task_id,
                    "priority": "medium",
                },
            ],
        }
        refreshed = client.post(
            "/api/v1/planning/refresh?sync_wait=true",
            json={"force": True},
            headers=headers,
        )
        assert refreshed.status_code == 200
        plan = refreshed.json()
        assert plan["source"] == "llm"
        assert plan["tasks_section"]["primary"]["associated_task_id"] == real_task_id
        assert plan["habits_section"]["primary"]["associated_task_id"] == habit_task_id
        assert plan["learning_section"]["primary"]["associated_task_id"] == learning_task_id
        assert plan["learning_section"]["primary"]["subject_name"] == "Compiler Design"
        assert plan["learning_section"]["primary"]["chapter_tag"] == "ch-2"

        # Feedback "yes" MUST NOT complete any ClickUp task!
        habit_rec_id = plan["habits_section"]["primary"]["id"]
        fb_yes = client.post(
            f"/api/v1/planning/recommendations/{habit_rec_id}/feedback",
            json={"decision": "yes"},
            headers=headers,
        )
        assert fb_yes.status_code == 200
        assert fb_yes.json()["status"] == "accepted"
        assert fake_clickup.complete_calls == []

        # Dismiss learning with simple "no" — must NOT modify tasks.
        learning_rec_id = plan["learning_section"]["primary"]["id"]
        fb = client.post(
            f"/api/v1/planning/recommendations/{learning_rec_id}/feedback",
            json={"decision": "no"},
            headers=headers,
        )
        assert fb.status_code == 200
        assert fb.json()["status"] == "dismissed"
        assert fake_clickup.complete_calls == []
        assert fake_todoist.complete_calls == []

        # Next refresh suppresses the dismissed learning subtopic.
        plan2 = client.post(
            "/api/v1/planning/refresh?sync_wait=true",
            json={"force": True},
            headers=headers,
        ).json()
        assert plan2["learning_section"]["primary"] is None


def test_deterministic_fallback_when_llm_unavailable(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    llm = FakeLLMProvider(configured=True, fail=LLMUnavailableError("offline"))
    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        clickup_api_token="",
        clickup_ai_memory_list_id="",
        sync_interval_seconds=0,
        ai_plan_cooldown_seconds=0,
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        llm_provider_override=llm,
        enable_background_sync=False,
    )
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        today_str = datetime.now(timezone.utc).date().isoformat()
        with app.state.session_factory() as session:
            # 2 overdue tasks -> workload reduction recommendation
            for i in range(2):
                session.add(
                    TaskModel(
                        source="todoist",
                        external_id=f"ov-{i}",
                        title=f"Overdue {i}",
                        due_date=(datetime.now(timezone.utc).date() - timedelta(days=2)).isoformat(),
                        priority="urgent",
                        priority_rank=4,
                    )
                )
            session.add(
                AILearningGoalModel(
                    id="g-guitar",
                    name="Guitar",
                    last_activity_date=today_str,
                )
            )
            session.commit()

        plan = client.post(
            "/api/v1/planning/refresh?sync_wait=true",
            json={"force": True},
            headers=headers,
        ).json()
        assert plan["status"] == "fallback"
        assert plan["source"] == "deterministic"
        assert plan["primary_recommendation"]["recommendation_type"] == "workload_reduction"


async def test_clickup_memory_store_sync_and_summary(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    created_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/api/v2/list/mem-1/task":
            return httpx.Response(
                200,
                json={
                    "tasks": [
                        {
                            "id": "goal-1",
                            "name": "[GOAL] Compiler Design",
                            "tags": [{"name": "ai-goal"}],
                            "text_content": json.dumps(
                                {
                                    "kind": "goal",
                                    "name": "Compiler Design",
                                    "current_stage": "IR",
                                    "suggested_next_topic": "SSA",
                                }
                            ),
                        }
                    ],
                    "last_page": True,
                },
            )
        if request.method == "POST" and request.url.path == "/api/v2/list/mem-1/task":
            body = json.loads(request.content.decode())
            created_bodies.append(body)
            return httpx.Response(200, json={"id": f"new-{len(created_bodies)}"})
        return httpx.Response(404)

    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        clickup_api_token="pk_test",
        clickup_ai_memory_list_id="mem-1",
        sync_interval_seconds=0,
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        enable_background_sync=False,
    )
    with TestClient(app):
        store = ClickUpMemoryStore(settings=settings, transport=httpx.MockTransport(handler))
        with app.state.session_factory() as session:
            # Add an older verified activity (>14d) to verify rolling summary creation + push
            session.add(
                AIActivityLogModel(
                    dedup_key="old-1",
                    activity="Practised drawing",
                    activity_date="2026-11-01",
                    completed=True,
                    synced_to_clickup=False,
                )
            )
            session.commit()
            res = await store.sync_memory(session, date(2026, 12, 28))

    assert res.configured is True
    assert res.goals_synced == 1
    assert res.activities_pushed == 1
    assert res.summary_updated is True
    assert any(b["name"].startswith("[ACTIVITY]") for b in created_bodies)
    assert any(b["name"].startswith("[SUMMARY]") for b in created_bodies)


async def test_llm_provider_disables_thinking_and_reports_reasoning_exhaustion() -> None:
    from app.ai.llm_provider import OpenAICompatibleLLMProvider

    seen_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_bodies.append(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "reasoning_content": "Still thinking...",
                        }
                    }
                ]
            },
        )

    provider = OpenAICompatibleLLMProvider(
        base_url="http://local.test/v1",
        model="lfm3-1.7b",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(LLMUnavailableError, match="reasoning_content"):
        await provider.generate_json(system_prompt="sys", user_prompt="usr")
    assert seen_bodies[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_context_includes_status_tags_and_ranks_in_progress_over_future(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    from zoneinfo import ZoneInfo
    from app.ai.context_manager import build_planning_context

    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        sync_interval_seconds=0,
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        enable_background_sync=False,
    )
    with TestClient(app):
        with app.state.session_factory() as session:
            session.add_all(
                [
                    TaskModel(
                        source="clickup",
                        external_id="f1",
                        title="Ambitious future feature",
                        status_label="Future",
                        priority="urgent",
                        priority_rank=4,
                        labels=["cuda"],
                    ),
                    TaskModel(
                        source="clickup",
                        external_id="t1",
                        title="Small todo task",
                        status_label="To Do",
                        priority="low",
                        priority_rank=1,
                        labels=["quick"],
                    ),
                    TaskModel(
                        source="clickup",
                        external_id="p1",
                        title="Active WIP task",
                        status_label="In Progress",
                        priority="medium",
                        priority_rank=2,
                        labels=["graphics"],
                    ),
                ]
            )
            session.commit()
            ctx = build_planning_context(
                session,
                tz=ZoneInfo("UTC"),
                reference_date=date(2026, 12, 28),
            )
            assert [t.external_id for t in ctx.candidate_tasks] == ["p1", "t1", "f1"]
            payload = json.loads(ctx.to_compact_prompt_json())
            assert payload["task_candidates"][0]["status"] == "In Progress"
            assert payload["task_candidates"][0]["tags"] == ["graphics"]


def test_change_only_refresh_skips_llm_when_context_unchanged(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    llm = FakeLLMProvider(
        configured=True,
        response={"tasks": [], "habits": [], "learning": []},
    )
    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        clickup_api_token="",
        clickup_ai_memory_list_id="",
        sync_interval_seconds=0,
        ai_plan_cooldown_seconds=0,  # Even with 0 cooldown, unchanged context must skip LLM!
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        llm_provider_override=llm,
        enable_background_sync=False,
    )
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        with app.state.session_factory() as session:
            session.add(
                TaskModel(
                    source="clickup",
                    external_id="init-1",
                    title="Initial task",
                    status_label="To Do",
                )
            )
            session.commit()

        client.post("/api/v1/planning/refresh?sync_wait=true", json={"force": False}, headers=headers)
        assert llm.calls == 1

        # Second non-forced refresh with zero changes -> skipped!
        client.post("/api/v1/planning/refresh?sync_wait=true", json={"force": False}, headers=headers)
        assert llm.calls == 1

        # Adding a new task changes context_hash -> runs again!
        with app.state.session_factory() as session:
            session.add(
                TaskModel(
                    source="clickup",
                    external_id="new-1",
                    title="New project task",
                    status_label="In Progress",
                )
            )
            session.commit()
        client.post("/api/v1/planning/refresh?sync_wait=true", json={"force": False}, headers=headers)
        assert llm.calls == 2
