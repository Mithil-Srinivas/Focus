"""Tests for the dedicated Learning system: nested roadmaps, prerequisite cycle checks, and candidate priority."""

from datetime import date

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas.common import TaskSource
from app.services.learning import select_learning_candidates
from conftest import ADMIN_TOKEN, FakeProvider


def test_learning_roadmap_prerequisites_cycle_rejection_and_leaf_selection(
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

        # Create Compiler Design goal with nested parent + 2 subtopics (SSA depends on IR).
        goal = client.post("/api/v1/learning/goals", json={"name": "Compiler Design"}, headers=headers).json()
        gid = goal["id"]

        parent = client.post(
            f"/api/v1/learning/goals/{gid}/topics",
            json={"title": "Middle End"},
            headers=headers,
        ).json()
        ir = client.post(
            f"/api/v1/learning/goals/{gid}/topics",
            json={"title": "Three-Address IR", "parent_topic_id": parent["id"], "status": "in_progress"},
            headers=headers,
        ).json()
        ssa = client.post(
            f"/api/v1/learning/goals/{gid}/topics",
            json={
                "title": "SSA Form",
                "parent_topic_id": parent["id"],
                "prerequisite_ids": [ir["id"]],
            },
            headers=headers,
        ).json()

        # Cycle check: making IR depend on SSA must fail with 422.
        cycle_res = client.patch(
            f"/api/v1/learning/topics/{ir['id']}",
            json={"prerequisite_ids": [ssa["id"]]},
            headers=headers,
        )
        assert cycle_res.status_code == 422

        # Create second neglected goal (CUDA).
        cuda = client.post("/api/v1/learning/goals", json={"name": "CUDA"}, headers=headers).json()
        cuda_topic = client.post(
            f"/api/v1/learning/goals/{cuda['id']}/topics",
            json={"title": "Shared Memory Basics"},
            headers=headers,
        ).json()

        # Log a study session on Compiler Design -> IR. Must NOT auto-complete IR!
        sess = client.post(
            f"/api/v1/learning/goals/{gid}/sessions",
            json={"topic_id": ir["id"], "duration_minutes": 45},
            headers=headers,
        )
        assert sess.status_code == 201
        detail = client.get(f"/api/v1/learning/goals/{gid}", headers=headers).json()
        ir_node = detail["topics"][0]["children"][0]
        assert ir_node["status"] == "in_progress"
        assert detail["completed_topics"] == 0

        # Candidate selection prefers leaf subtopic IR (continue_last_session), never parent "Middle End" or blocked SSA.
        with app.state.session_factory() as session:
            cands = select_learning_candidates(session, date(2026, 12, 28))
            assert cands[0].topic_id == ir["id"]
            assert cands[0].selection_reason == "continue_last_session"
            assert cands[0].parent_title == "Middle End"
            assert all(c.topic_id != parent["id"] for c in cands)
            assert all(c.topic_id != ssa["id"] for c in cands)

        # Completing IR unlocks SSA and keeps continuity in Compiler Design ahead of neglected CUDA.
        client.patch(f"/api/v1/learning/topics/{ir['id']}", json={"status": "completed"}, headers=headers)
        with app.state.session_factory() as session:
            cands2 = select_learning_candidates(session, date(2026, 12, 28))
            assert cands2[0].topic_id == ssa["id"]
            assert cands2[0].selection_reason == "next_in_roadmap"
            assert cands2[1].topic_id == cuda_topic["id"]
            assert cands2[1].selection_reason == "neglected_goal"

        # Pausing Compiler Design removes it from candidates.
        client.patch(f"/api/v1/learning/goals/{gid}", json={"is_active": False}, headers=headers)
        with app.state.session_factory() as session:
            cands3 = select_learning_candidates(session, date(2026, 12, 28))
            assert [c.goal_name for c in cands3] == ["CUDA"]
