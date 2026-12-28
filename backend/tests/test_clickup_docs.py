"""Tests for read-only ClickUp Project Docs retrieval, parent association, caching, and excerpt extraction."""

import json
from datetime import date
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

from app.ai.context_manager import build_planning_context
from app.config import Settings
from app.db.models import ProjectModel, TaskModel
from app.integrations.clickup_docs import (
    ClickUpDocsService,
    extract_relevant_doc_excerpt,
    get_doc_excerpt_for_project,
    normalize_parent_type,
)
from app.main import create_app
from app.schemas.common import TaskSource
from conftest import ADMIN_TOKEN, FakeProvider


def test_normalize_parent_type_handles_strings_and_numeric_codes() -> None:
    assert normalize_parent_type("folder") == "FOLDER"
    assert normalize_parent_type("LIST") == "LIST"
    assert normalize_parent_type(5) == "FOLDER"
    assert normalize_parent_type("6") == "LIST"
    assert normalize_parent_type(4) == "SPACE"


def test_extract_relevant_doc_excerpt_prioritizes_focus_and_constraints() -> None:
    md = (
        "# Changelog\nLots of historical notes about version 0.1 and old commits.\n\n"
        "# Current Focus\nImplementing shared-memory bilinear interpolation in CUDA.\n\n"
        "# Constraints\nMust run on 2 GB VRAM laptops.\n\n"
        "# Random Trivia\nUnrelated appendix text that should not crowd out the focus section.\n"
    )
    excerpt = extract_relevant_doc_excerpt(md, max_chars=200)
    assert excerpt is not None
    assert "Current Focus" in excerpt
    assert "bilinear interpolation" in excerpt
    assert "Constraints" in excerpt
    assert len(excerpt) <= 200


async def test_docs_sync_caches_associates_and_sends_only_relevant_docs_to_prompt(
    fake_todoist: FakeProvider,
    fake_clickup: FakeProvider,
) -> None:
    requests_made: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests_made.append(f"{request.method} {request.url.path}")
        if request.url.path == "/api/v3/workspaces/ws-1/docs":
            return httpx.Response(
                200,
                json={
                    "docs": [
                        {
                            "id": "doc-cuda",
                            "name": "CUDA Fluid Overview",
                            "parent": {"type": 5, "id": "folder-cuda"},
                            "date_updated": "1700000000",
                        },
                        {
                            "id": "doc-other",
                            "name": "Unrelated Journal",
                            "parent": {"type": "FOLDER", "id": "folder-unrelated"},
                            "date_updated": "1700000000",
                        },
                        {
                            "id": "doc-locked",
                            "name": "Locked Folder Doc",
                            "parent": {"type": "LIST", "id": "list-locked"},
                            "date_updated": "1700000000",
                        },
                    ]
                },
            )
        if request.url.path == "/api/v3/workspaces/ws-1/docs/doc-cuda/pages":
            return httpx.Response(
                200,
                json={
                    "pages": [
                        {
                            "id": "p1",
                            "name": "Current Focus",
                            "content": "Focus on profiling and shared-memory kernel first.",
                        }
                    ]
                },
            )
        if request.url.path == "/api/v3/workspaces/ws-1/docs/doc-locked/pages":
            return httpx.Response(403, json={"err": "forbidden"})
        return httpx.Response(404)

    settings = Settings(
        focus_admin_token=ADMIN_TOKEN,
        database_url="sqlite:///:memory:",
        clickup_api_token="pk_test",
        clickup_ai_memory_list_id="",
        clickup_docs_cache_ttl_seconds=3600,
        sync_interval_seconds=0,
    )
    app = create_app(
        settings=settings,
        providers_override={TaskSource.TODOIST: fake_todoist, TaskSource.CLICKUP: fake_clickup},
        enable_background_sync=False,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        docs_svc = ClickUpDocsService(settings=settings, client=http_client)
        with TestClient(app):
            with app.state.session_factory() as session:
                proj_cuda = ProjectModel(
                    source="clickup",
                    external_id="list-cuda",
                    name="CUDA Fluid",
                    workspace_id="ws-1",
                    folder_id="folder-cuda",
                    space_id="space-1",
                )
                proj_locked = ProjectModel(
                    source="clickup",
                    external_id="list-locked",
                    name="Locked Project",
                    workspace_id="ws-1",
                    folder_id="folder-locked",
                    space_id="space-1",
                )
                session.add_all([proj_cuda, proj_locked])
                session.add(
                    TaskModel(
                        source="clickup",
                        external_id="t-cuda",
                        title="Optimize kernel",
                        status_label="In Progress",
                        project_external_id="list-cuda",
                        project_name="CUDA Fluid",
                    )
                )
                session.commit()

                # First sync fetches doc-cuda and gracefully records error on doc-locked; ignores unrelated doc-other.
                res = await docs_svc.sync_docs_for_projects(session, force=False)
                assert res["docs_checked"] == 2
                assert res["errors"] == 1
                assert not any("doc-other" in r for r in requests_made)

                # Project context resolves FOLDER doc for list-cuda.
                doc_id, doc_name, excerpt = get_doc_excerpt_for_project(session, proj_cuda)
                assert doc_id == "doc-cuda"
                assert doc_name == "CUDA Fluid Overview"
                assert excerpt and "shared-memory kernel" in excerpt

                # Second non-forced sync hits TTL cache for doc-cuda (no duplicate page fetch).
                page_fetches_before = sum(1 for r in requests_made if "doc-cuda/pages" in r)
                await docs_svc.sync_docs_for_projects(session, force=False)
                page_fetches_after = sum(1 for r in requests_made if "doc-cuda/pages" in r)
                assert page_fetches_after == page_fetches_before

                # Prompt JSON includes only matched project docs.
                ctx = build_planning_context(
                    session, tz=ZoneInfo("UTC"), reference_date=date(2026, 12, 28)
                )
                prompt = json.loads(ctx.to_compact_prompt_json())
                assert len(prompt["project_docs"]) == 1
                assert prompt["project_docs"][0]["doc"] == "CUDA Fluid Overview"
