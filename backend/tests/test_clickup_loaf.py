"""Tests for ClickUp `loaf` space: Habits recurring tasks and Learning chapter-tag subject rotation."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.config import Settings
from app.db.models import ProjectModel, TaskModel
from app.main import create_app
from app.schemas.common import TaskSource
from app.services.clickup_loaf import (
    classify_clickup_projects,
    select_clickup_habit_candidates,
    select_clickup_learning_candidates,
)
from conftest import ADMIN_TOKEN, FakeProvider


def test_loaf_auto_discovery_excludes_from_dashboard_and_rotates_on_finished_chapter(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        clickup_api_token="",
        clickup_ai_memory_list_id="list-mem",
        clickup_loaf_space_name="loaf",
        sync_interval_seconds=0,
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        enable_background_sync=False,
    )
    with TestClient(app) as client:
        headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
        today = date(2026, 12, 28)
        tz = ZoneInfo("UTC")

        with app.state.session_factory() as session:
            normal_proj = ProjectModel(
                source="clickup",
                external_id="list-eng",
                name="Fluid Sim",
                parent_name="Engineering / CUDA",
                space_id="space-eng",
                folder_id="folder-cuda-proj",
            )
            habits_proj = ProjectModel(
                source="clickup",
                external_id="list-habits",
                name="Habits",
                parent_name="loaf",
                space_id="space-loaf",
                folder_id=None,
            )
            compiler_proj = ProjectModel(
                source="clickup",
                external_id="list-compiler",
                name="Syllabus",
                parent_name="loaf / Compiler Design",
                space_id="space-loaf",
                folder_id="folder-compiler",
            )
            cuda_learn_proj = ProjectModel(
                source="clickup",
                external_id="list-cuda-learn",
                name="Syllabus",
                parent_name="loaf / CUDA Learning",
                space_id="space-loaf",
                folder_id="folder-cuda-learn",
            )
            session.add_all([normal_proj, habits_proj, compiler_proj, cuda_learn_proj])

            # Normal task
            session.add(
                TaskModel(
                    source="clickup",
                    external_id="eng-1",
                    title="Kernel profiling",
                    project_external_id="list-eng",
                    project_name="Fluid Sim",
                )
            )
            # Recurring habit tasks
            session.add_all(
                [
                    TaskModel(
                        source="clickup",
                        external_id="h-art-done",
                        title="Art",
                        project_external_id="list-habits",
                        project_name="Habits",
                        is_completed=True,
                        completed_at=datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc),
                    ),
                    TaskModel(
                        source="clickup",
                        external_id="h-art-open",
                        title="Art",
                        project_external_id="list-habits",
                        project_name="Habits",
                        due_date="2026-12-28",
                    ),
                    TaskModel(
                        source="clickup",
                        external_id="h-guitar",
                        title="Guitar",
                        project_external_id="list-habits",
                        project_name="Habits",
                        due_date="2026-12-27",  # overdue!
                    ),
                ]
            )
            # Learning tasks: Compiler Design has ch-1 subtopic A (done) + subtopic B (open) + ch-2 (open)
            c_a = TaskModel(
                source="clickup",
                external_id="c-a",
                title="Lexer basics",
                project_external_id="list-compiler",
                labels=["ch-1"],
                order_index=1.0,
                is_completed=True,
                completed_at=datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc),
            )
            c_b = TaskModel(
                source="clickup",
                external_id="c-b",
                title="DFA minimization",
                project_external_id="list-compiler",
                labels=["ch-1"],
                order_index=2.0,
            )
            c_2 = TaskModel(
                source="clickup",
                external_id="c-2",
                title="LR Parsing",
                project_external_id="list-compiler",
                labels=["ch-2"],
                order_index=3.0,
            )
            cuda_1 = TaskModel(
                source="clickup",
                external_id="cuda-1",
                title="Thread blocks",
                project_external_id="list-cuda-learn",
                labels=["ch-1"],
                order_index=1.0,
            )
            session.add_all([c_a, c_b, c_2, cuda_1])
            session.commit()

            # Dashboard excludes all `loaf` projects and tasks from normal views!
            dash = client.get("/api/v1/dashboard?tz=UTC", headers=headers).json()
            assert [p["project"]["external_id"] for p in dash["active_projects"]] == ["list-eng"]

            cls = classify_clickup_projects(
                [normal_proj, habits_proj, compiler_proj, cuda_learn_proj], settings
            )
            assert cls.habits_list_ids == {"list-habits"}
            assert cls.learning_list_ids == {"list-compiler", "list-cuda-learn"}

            # Habits: Art already completed today -> skipped; Guitar (overdue) picked!
            habits = select_clickup_habit_candidates(session, cls, tz=tz, reference_date=today)
            assert [h.title for h in habits] == ["Guitar"]
            assert habits[0].pace_status == "overdue"

            # Learning Phase 1: ch-1 of Compiler Design still has "DFA minimization" -> STAY in ch-1!
            learn1 = select_clickup_learning_candidates(session, cls, tz=tz, reference_date=today)
            assert learn1[0].subject_name == "Compiler Design"
            assert learn1[0].topic_title == "DFA minimization"
            assert learn1[0].chapter_tag == "ch-1"
            assert learn1[0].selection_reason == "continue_chapter"

            # Learning Phase 2: Complete "DFA minimization" (finishing ch-1!) -> ROTATE to CUDA Learning!
            c_b.is_completed = True
            c_b.completed_at = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
            session.commit()
            learn2 = select_clickup_learning_candidates(session, cls, tz=tz, reference_date=today)
            assert learn2[0].subject_name == "CUDA Learning"
            assert learn2[0].topic_title == "Thread blocks"
            assert learn2[0].selection_reason == "rotate_subject"
            assert learn2[0].chapter_tag == "ch-1"
            assert learn2[0].chapter_remaining == 1
            assert "next_in_order" not in learn2[0].context_note

            # Untagged subject works cleanly in ClickUp order without requiring chapter tags.
            untagged_proj = ProjectModel(
                source="clickup",
                external_id="list-math",
                name="Topics",
                parent_name="loaf / Linear Algebra",
                space_id="space-loaf",
                folder_id="folder-math",
            )
            m1 = TaskModel(
                source="clickup",
                external_id="m-1",
                title="Vectors",
                project_external_id="list-math",
                labels=[],
                order_index=1.0,
            )
            m2 = TaskModel(
                source="clickup",
                external_id="m-2",
                title="Eigenvalues",
                project_external_id="list-math",
                labels=[],
                order_index=2.0,
            )
            session.add_all([untagged_proj, m1, m2])
            session.commit()
            cls2 = classify_clickup_projects(
                [normal_proj, habits_proj, compiler_proj, cuda_learn_proj, untagged_proj], settings
            )
            learn3 = select_clickup_learning_candidates(session, cls2, tz=tz, reference_date=today)
            math_cand = next(c for c in learn3 if c.subject_name == "Linear Algebra")
            assert math_cand.topic_title == "Vectors"
            assert math_cand.chapter_tag is None
            assert math_cand.chapter_remaining is None
            assert math_cand.subject_open_count == 2
            assert "Linear Algebra" in math_cand.context_note
            assert "next_in_order" not in math_cand.context_note
            assert "rotate_subject" not in math_cand.context_note
