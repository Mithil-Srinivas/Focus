"""Official Todoist API v1 adapter (https://api.todoist.com/api/v1)."""

import re
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.errors import IntegrationNotConfiguredError, UpstreamBadResponseError
from app.integrations.base import (
    CreateExternalTask,
    ExternalProject,
    ExternalTask,
    ProjectContext,
    UpdateExternalTask,
)
from app.integrations.http import request_json
from app.schemas.common import Priority, TaskSource

# Todoist API priority is inverted relative to its UI:
# API 4 = P1 (Urgent), 3 = P2 (High), 2 = P3 (Medium), 1 = P4 (Default/None).
_TODOIST_TO_PRIORITY: dict[int, Priority] = {
    4: Priority.URGENT,
    3: Priority.HIGH,
    2: Priority.MEDIUM,
    1: Priority.NONE,
}

_PRIORITY_TO_TODOIST: dict[Priority, int] = {
    Priority.URGENT: 4,
    Priority.HIGH: 3,
    Priority.MEDIUM: 2,
    Priority.LOW: 1,
    Priority.NONE: 1,
}


_PRIORITY_TO_QUICK_ADD_TOKEN: dict[Priority, str] = {
    Priority.URGENT: "p1",
    Priority.HIGH: "p2",
    Priority.MEDIUM: "p3",
}

_RE_PRIORITY_TOKEN = re.compile(r"(?:^|\s)p[1-4](?:\s|$)", re.IGNORECASE)


def _safe_tz(tz_name: str | None) -> timezone | ZoneInfo:
    if not tz_name:
        return timezone.utc
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone.utc


def _parse_iso_datetime(
    value: str | None, *, fallback_tz: str | None = None
) -> datetime | None:
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_safe_tz(fallback_tz)).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def _extract_due(
    due_obj: dict[str, Any] | None, *, fallback_tz: str | None = None
) -> tuple[str | None, datetime | None, bool]:
    if not due_obj:
        return None, None, False
    tz_name = due_obj.get("timezone") or fallback_tz
    raw_datetime = due_obj.get("datetime")
    raw_date = due_obj.get("date")
    candidate = raw_datetime or raw_date
    if not candidate or not isinstance(candidate, str):
        return None, None, False
    if "T" in candidate:
        dt = _parse_iso_datetime(candidate, fallback_tz=tz_name)
        date_part = raw_date[:10] if isinstance(raw_date, str) and len(raw_date) >= 10 else candidate[:10]
        return date_part, dt, True
    return candidate[:10], None, False


def _normalize_task(raw: dict[str, Any], *, fallback_tz: str | None = None) -> ExternalTask:
    task_id = str(raw.get("id", ""))
    if not task_id:
        raise UpstreamBadResponseError(TaskSource.TODOIST, "Todoist task missing 'id'.")

    due_date, due_datetime, has_due_time = _extract_due(raw.get("due"), fallback_tz=fallback_tz)
    raw_priority = raw.get("priority", 1)
    priority = _TODOIST_TO_PRIORITY.get(int(raw_priority), Priority.NONE)
    is_completed = bool(raw.get("checked") or raw.get("is_completed"))
    completed_at = _parse_iso_datetime(raw.get("completed_at"))
    updated_at = _parse_iso_datetime(raw.get("updated_at"))
    raw_labels = raw.get("labels") or []
    labels = [str(label) for label in raw_labels]

    url = raw.get("url") or f"https://app.todoist.com/app/task/{task_id}"
    description = raw.get("description") or None

    return ExternalTask(
        source=TaskSource.TODOIST,
        external_id=task_id,
        title=str(raw.get("content", "")).strip() or "(Untitled task)",
        description=description,
        due_date=due_date,
        due_datetime=due_datetime,
        has_due_time=has_due_time,
        priority=priority,
        is_completed=is_completed,
        status_label="completed" if is_completed else None,
        completed_at=completed_at,
        project_external_id=str(raw["project_id"]) if raw.get("project_id") else None,
        labels=labels,
        external_url=url,
        external_updated_at=updated_at,
    )


def _normalize_project(raw: dict[str, Any]) -> ExternalProject:
    project_id = str(raw.get("id", ""))
    if not project_id:
        raise UpstreamBadResponseError(TaskSource.TODOIST, "Todoist project missing 'id'.")
    return ExternalProject(
        source=TaskSource.TODOIST,
        external_id=project_id,
        name=str(raw.get("name", "")).strip() or "(Untitled project)",
        external_url=raw.get("url") or f"https://app.todoist.com/app/project/{project_id}",
    )


class TodoistProvider:
    source: TaskSource = TaskSource.TODOIST

    def __init__(
        self,
        *,
        api_token: str,
        base_url: str = "https://api.todoist.com/api/v1",
        timeout_seconds: float = 15.0,
        default_project_id: str | None = None,
        default_timezone: str = "UTC",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_token = api_token.strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._default_project_id = default_project_id
        self._default_timezone = default_timezone or "UTC"
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self._api_token)

    def _require_headers(self) -> dict[str, str]:
        if not self.is_configured():
            raise IntegrationNotConfiguredError(self.source)
        return {
            "Authorization": f"Bearer {self._api_token}",
            "Content-Type": "application/json",
        }

    def _make_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def _fetch_paginated(self, path: str) -> list[dict[str, Any]]:
        headers = self._require_headers()
        items: list[dict[str, Any]] = []
        cursor: str | None = None

        async with self._make_client() as client:
            for _ in range(50):  # Safety cap against infinite cursor loops
                params: dict[str, Any] = {"limit": 200}
                if cursor:
                    params["cursor"] = cursor
                data = await request_json(
                    client,
                    source=self.source,
                    method="GET",
                    url=f"{self._base_url}{path}",
                    headers=headers,
                    params=params,
                )
                if isinstance(data, list):
                    items.extend(data)
                    break
                if not isinstance(data, dict):
                    raise UpstreamBadResponseError(
                        self.source, f"Unexpected Todoist payload for {path}."
                    )
                page_items = data.get("results")
                if not isinstance(page_items, list):
                    raise UpstreamBadResponseError(
                        self.source, f"Todoist response for {path} missing 'results' list."
                    )
                items.extend(page_items)
                cursor = data.get("next_cursor")
                if not cursor:
                    break
        return items

    async def fetch_projects(self) -> list[ExternalProject]:
        raw_projects = await self._fetch_paginated("/projects")
        return [_normalize_project(p) for p in raw_projects if not p.get("is_archived")]

    async def fetch_tasks(self) -> list[ExternalTask]:
        raw_tasks = await self._fetch_paginated("/tasks")
        return [_normalize_task(t, fallback_tz=self._default_timezone) for t in raw_tasks]

    async def create_task(self, payload: CreateExternalTask) -> ExternalTask:
        headers = self._require_headers()

        # Prefer Todoist's official Quick Add engine when creating free-form tasks.
        clean_project_id = (payload.project_external_id or "").strip() or None
        can_use_quick_add = (
            payload.use_native_quick_add
            and payload.due_date is None
            and payload.due_datetime is None
            and not payload.description
            and not payload.labels
            and clean_project_id is None
        )
        if can_use_quick_add:
            text = payload.title.strip()
            prio_token = _PRIORITY_TO_QUICK_ADD_TOKEN.get(payload.priority)
            if prio_token and not _RE_PRIORITY_TOKEN.search(text):
                text = f"{text} {prio_token}"
            async with self._make_client() as client:
                data = await request_json(
                    client,
                    source=self.source,
                    method="POST",
                    url=f"{self._base_url}/tasks/quick",
                    headers=headers,
                    json_body={"text": text, "auto_reminder": True},
                )
            if not isinstance(data, dict):
                raise UpstreamBadResponseError(self.source, "Invalid Todoist quick add response.")
            return _normalize_task(data, fallback_tz=self._default_timezone)

        body: dict[str, Any] = {
            "content": payload.title,
            "priority": _PRIORITY_TO_TODOIST.get(payload.priority, 1),
        }
        if payload.description is not None:
            body["description"] = payload.description
        project_id = clean_project_id or (self._default_project_id or "").strip() or None
        if project_id:
            body["project_id"] = project_id
        if payload.labels:
            body["labels"] = payload.labels
        if payload.due_datetime is not None:
            body["due_datetime"] = payload.due_datetime.astimezone(timezone.utc).isoformat().replace(
                "+00:00", "Z"
            )
        elif payload.due_date is not None:
            body["due_date"] = payload.due_date

        async with self._make_client() as client:
            data = await request_json(
                client,
                source=self.source,
                method="POST",
                url=f"{self._base_url}/tasks",
                headers=headers,
                json_body=body,
            )
        if not isinstance(data, dict):
            raise UpstreamBadResponseError(self.source, "Invalid Todoist create task response.")
        return _normalize_task(data, fallback_tz=self._default_timezone)

    async def update_task(
        self,
        external_id: str,
        payload: UpdateExternalTask,
        project: ProjectContext | None = None,
    ) -> ExternalTask:
        headers = self._require_headers()
        body: dict[str, Any] = {}
        if payload.title is not None:
            body["content"] = payload.title
        if payload.description is not None:
            body["description"] = payload.description
        if payload.priority is not None:
            body["priority"] = _PRIORITY_TO_TODOIST.get(payload.priority, 1)
        if payload.labels is not None:
            body["labels"] = payload.labels
        if payload.clear_due:
            body["due_string"] = "no date"
        elif payload.due_datetime is not None:
            body["due_datetime"] = payload.due_datetime.astimezone(timezone.utc).isoformat().replace(
                "+00:00", "Z"
            )
        elif payload.due_date is not None:
            body["due_date"] = payload.due_date

        async with self._make_client() as client:
            data = await request_json(
                client,
                source=self.source,
                method="POST",
                url=f"{self._base_url}/tasks/{external_id}",
                headers=headers,
                json_body=body,
            )
        if not isinstance(data, dict):
            raise UpstreamBadResponseError(self.source, "Invalid Todoist update task response.")
        return _normalize_task(data, fallback_tz=self._default_timezone)

    async def set_completed(
        self,
        external_id: str,
        completed: bool,
        project: ProjectContext | None = None,
    ) -> ExternalTask | None:
        headers = self._require_headers()
        action = "close" if completed else "reopen"
        async with self._make_client() as client:
            await request_json(
                client,
                source=self.source,
                method="POST",
                url=f"{self._base_url}/tasks/{external_id}/{action}",
                headers=headers,
                expect_empty=True,
            )
        return None
