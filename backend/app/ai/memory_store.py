"""Dedicated ClickUp AI Planning Memory store (strictly isolated from normal user tasks).

Each task in CLICKUP_AI_MEMORY_LIST_ID stores one structured JSON record identified by prefix/tag:
- [GOAL] <name>           -> established learning goal (never created autonomously by the LLM)
- [ACTIVITY] <date> · ... -> verified completed activity record
- [SUMMARY]               -> compact rolling summary of older activity records
"""

import json
import logging
from datetime import date, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.schemas import MemorySyncResponse
from app.config import Settings
from app.db.models import (
    AIActivityLogModel,
    AILearningGoalModel,
    AIPlanningStateModel,
    utcnow,
)
from app.integrations.http import request_json

logger = logging.getLogger(__name__)

GOAL_PREFIX = "[GOAL]"
ACTIVITY_PREFIX = "[ACTIVITY]"
SUMMARY_PREFIX = "[SUMMARY]"


def _parse_json_body(description: str | None) -> dict[str, Any] | None:
    if not description:
        return None
    text = description.strip()
    if text.startswith("```"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    elif not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


class ClickUpMemoryStore:
    """Reads and writes structured AI planning memory inside a dedicated ClickUp list."""

    def __init__(
        self,
        *,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_token = settings.clickup_api_token.get_secret_value().strip()
        self._base_url = settings.clickup_base_url.rstrip("/")
        self._memory_list_id = (settings.clickup_ai_memory_list_id or "").strip() or None
        self._timeout = settings.http_timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self._api_token and self._memory_list_id)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": self._api_token,
            "Content-Type": "application/json",
        }

    async def _fetch_memory_tasks(self) -> list[dict[str, Any]]:
        assert self._memory_list_id is not None
        items: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            for page in range(20):
                data = await request_json(
                    client,
                    source="clickup_ai_memory",
                    method="GET",
                    url=f"{self._base_url}/list/{self._memory_list_id}/task",
                    headers=self._headers(),
                    params={"page": str(page), "include_closed": "true"},
                )
                tasks = data.get("tasks") if isinstance(data, dict) else []
                if not isinstance(tasks, list):
                    break
                items.extend(tasks)
                if data.get("last_page", True) or not tasks:
                    break
        return items

    async def _create_memory_task(
        self, *, name: str, description: str, tag: str
    ) -> dict[str, Any] | None:
        assert self._memory_list_id is not None
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            data = await request_json(
                client,
                source="clickup_ai_memory",
                method="POST",
                url=f"{self._base_url}/list/{self._memory_list_id}/task",
                headers=self._headers(),
                json_body={
                    "name": name[:200],
                    "description": description,
                    "tags": [tag],
                },
            )
            return data if isinstance(data, dict) else None

    async def _update_memory_task(self, task_id: str, *, name: str, description: str) -> None:
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            await request_json(
                client,
                source="clickup_ai_memory",
                method="PUT",
                url=f"{self._base_url}/task/{task_id}",
                headers=self._headers(),
                json_body={"name": name[:200], "description": description},
            )

    def _build_older_activity_summary(self, session: Session, reference_date: date) -> str | None:
        cutoff = (reference_date - timedelta(days=14)).isoformat()
        older = session.scalars(
            select(AIActivityLogModel)
            .where(AIActivityLogModel.activity_date < cutoff)
            .order_by(AIActivityLogModel.activity_date.desc())
            .limit(200)
        ).all()
        if not older:
            return None

        counts: dict[str, int] = {}
        latest: dict[str, str] = {}
        for row in older:
            label = row.project_name or row.goal_id or row.activity
            counts[label] = counts.get(label, 0) + 1
            if label not in latest or row.activity_date > latest[label]:
                latest[label] = row.activity_date

        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]
        parts = [f"{name}: {cnt}x (last {latest[name]})" for name, cnt in top]
        return f"Earlier activity (>14d): " + "; ".join(parts)

    async def sync_memory(self, session: Session, reference_date: date) -> MemorySyncResponse:
        if not self.is_configured():
            return MemorySyncResponse(
                configured=False,
                message="CLICKUP_AI_MEMORY_LIST_ID is not configured; using local cache only.",
            )

        remote_tasks = await self._fetch_memory_tasks()
        goals_synced = 0
        activities_pulled = 0
        summary_task_id: str | None = None

        for raw in remote_tasks:
            task_id = str(raw.get("id", ""))
            if not task_id:
                continue
            name = str(raw.get("name", "")).strip()
            tags = {
                str(t.get("name", "")).lower()
                for t in (raw.get("tags") or [])
                if isinstance(t, dict)
            }
            desc = raw.get("text_content") or raw.get("description") or ""
            body = _parse_json_body(desc)

            if name.startswith(GOAL_PREFIX) or "ai-goal" in tags or (body and body.get("kind") == "goal"):
                goal_name = (
                    str(body.get("name")) if body and body.get("name") else name.removeprefix(GOAL_PREFIX).strip()
                )
                if not goal_name:
                    continue
                existing = session.get(AILearningGoalModel, task_id)
                if existing is None:
                    existing = AILearningGoalModel(id=task_id, clickup_task_id=task_id, name=goal_name)
                    session.add(existing)
                existing.clickup_task_id = task_id
                existing.name = goal_name
                existing.description = str(body["description"]) if body and body.get("description") else (None if body else (desc.strip() or None))
                existing.current_stage = str(body["current_stage"]) if body and body.get("current_stage") else existing.current_stage
                existing.recent_progress = str(body["recent_progress"]) if body and body.get("recent_progress") else existing.recent_progress
                existing.suggested_next_topic = str(body["suggested_next_topic"]) if body and body.get("suggested_next_topic") else existing.suggested_next_topic
                existing.last_activity_date = str(body["last_activity_date"])[:10] if body and body.get("last_activity_date") else existing.last_activity_date
                if body and isinstance(body.get("resources"), list):
                    existing.resources = [str(r) for r in body["resources"]]
                goals_synced += 1

            elif name.startswith(ACTIVITY_PREFIX) or "ai-activity" in tags or (body and body.get("kind") == "activity"):
                if not body or not body.get("activity") or not body.get("date"):
                    continue
                dedup_key = f"cu:{task_id}"
                existing_act = session.scalar(
                    select(AIActivityLogModel).where(AIActivityLogModel.clickup_task_id == task_id)
                )
                if existing_act is None:
                    existing_act = session.scalar(
                        select(AIActivityLogModel).where(AIActivityLogModel.dedup_key == dedup_key)
                    )
                if existing_act is None:
                    session.add(
                        AIActivityLogModel(
                            dedup_key=dedup_key,
                            clickup_task_id=task_id,
                            activity=str(body["activity"])[:500],
                            goal_id=str(body["goal_id"]) if body.get("goal_id") else None,
                            project_name=str(body["project_name"]) if body.get("project_name") else None,
                            source_task_id=str(body["source_task_id"]) if body.get("source_task_id") else None,
                            activity_date=str(body["date"])[:10],
                            effort=str(body["effort"]) if body.get("effort") else None,
                            completed=bool(body.get("completed", True)),
                            notes=str(body["notes"]) if body.get("notes") else None,
                            synced_to_clickup=True,
                        )
                    )
                    activities_pulled += 1

            elif name.startswith(SUMMARY_PREFIX) or "ai-summary" in tags:
                summary_task_id = task_id

        session.commit()

        # Push unsynced verified local activity records to the dedicated ClickUp AI Memory list.
        unsynced = session.scalars(
            select(AIActivityLogModel)
            .where(AIActivityLogModel.synced_to_clickup.is_(False))
            .order_by(AIActivityLogModel.activity_date.asc())
            .limit(25)
        ).all()
        pushed = 0
        for row in unsynced:
            payload = {
                "kind": "activity",
                "activity": row.activity,
                "goal_id": row.goal_id,
                "project_name": row.project_name,
                "date": row.activity_date,
                "effort": row.effort,
                "completed": row.completed,
                "notes": row.notes,
                "source_task_id": row.source_task_id,
            }
            created = await self._create_memory_task(
                name=f"{ACTIVITY_PREFIX} {row.activity_date} · {row.activity}",
                description=json.dumps(payload, indent=2),
                tag="ai-activity",
            )
            if created and created.get("id"):
                row.clickup_task_id = str(created["id"])
                row.synced_to_clickup = True
                pushed += 1

        # Maintain compact rolling summary for older history.
        summary_text = self._build_older_activity_summary(session, reference_date)
        summary_updated = False
        state = session.get(AIPlanningStateModel, 1)
        if state is None:
            state = AIPlanningStateModel(id=1)
            session.add(state)
        state.last_memory_sync_at = utcnow()
        if summary_text and summary_text != state.memory_summary:
            state.memory_summary = summary_text
            summary_payload = json.dumps({"kind": "summary", "summary": summary_text}, indent=2)
            if summary_task_id:
                await self._update_memory_task(
                    summary_task_id, name=f"{SUMMARY_PREFIX} Rolling Activity History", description=summary_payload
                )
            else:
                await self._create_memory_task(
                    name=f"{SUMMARY_PREFIX} Rolling Activity History",
                    description=summary_payload,
                    tag="ai-summary",
                )
            summary_updated = True

        session.commit()
        return MemorySyncResponse(
            configured=True,
            goals_synced=goals_synced,
            activities_pulled=activities_pulled,
            activities_pushed=pushed,
            summary_updated=summary_updated,
        )
