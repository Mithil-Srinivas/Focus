"""Official ClickUp API v2 adapter (https://api.clickup.com/api/v2)."""

from datetime import datetime, timezone
from typing import Any

import httpx

from app.errors import (
    IntegrationNotConfiguredError,
    UpstreamBadResponseError,
    ValidationAppError,
)
from app.integrations.base import (
    CreateExternalTask,
    ExternalProject,
    ExternalTask,
    ProjectContext,
    UpdateExternalTask,
)
from app.integrations.http import request_json
from app.schemas.common import Priority, TaskSource

# ClickUp API priority: 1 = Urgent, 2 = High, 3 = Normal, 4 = Low.
_CLICKUP_TO_PRIORITY: dict[int, Priority] = {
    1: Priority.URGENT,
    2: Priority.HIGH,
    3: Priority.MEDIUM,
    4: Priority.LOW,
}

_PRIORITY_TO_CLICKUP: dict[Priority, int | None] = {
    Priority.URGENT: 1,
    Priority.HIGH: 2,
    Priority.MEDIUM: 3,
    Priority.LOW: 4,
    Priority.NONE: None,
}


def _ms_to_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    try:
        ms = int(str(value))
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)


def _datetime_to_ms(dt: datetime) -> int:
    utc = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return int(utc.timestamp() * 1000)


def _date_str_to_ms(date_str: str) -> int:
    dt = datetime.fromisoformat(f"{date_str}T00:00:00+00:00")
    return _datetime_to_ms(dt)


def _extract_statuses(
    raw_statuses: list[dict[str, Any]] | None,
) -> tuple[str | None, str | None, list[dict[str, str]]]:
    if not raw_statuses:
        return None, None, []
    normalized: list[dict[str, str]] = []
    default_open: str | None = None
    default_closed: str | None = None

    for item in raw_statuses:
        status_name = str(item.get("status", "")).strip()
        status_type = str(item.get("type", "")).strip().lower()
        if not status_name:
            continue
        normalized.append({"status": status_name, "type": status_type})
        if status_type == "closed" and default_closed is None:
            default_closed = status_name
        elif status_type not in ("closed", "done") and default_open is None:
            default_open = status_name

    return default_open, default_closed, normalized


def _normalize_task(raw: dict[str, Any]) -> ExternalTask:
    task_id = str(raw.get("id", ""))
    if not task_id:
        raise UpstreamBadResponseError(TaskSource.CLICKUP, "ClickUp task missing 'id'.")

    due_dt = _ms_to_datetime(raw.get("due_date"))
    has_due_time = False
    due_date_str: str | None = None
    if due_dt is not None:
        due_date_str = due_dt.date().isoformat()
        has_due_time = due_dt.hour != 0 or due_dt.minute != 0 or due_dt.second != 0

    priority = Priority.NONE
    raw_priority = raw.get("priority")
    if isinstance(raw_priority, dict) and raw_priority.get("id") is not None:
        try:
            priority = _CLICKUP_TO_PRIORITY.get(int(raw_priority["id"]), Priority.NONE)
        except (TypeError, ValueError):
            priority = Priority.NONE

    status_obj = raw.get("status") or {}
    status_label = str(status_obj.get("status", "")).strip() or None
    status_type = str(status_obj.get("type", "")).strip().lower()
    is_completed = status_type == "closed"

    completed_at = _ms_to_datetime(raw.get("date_closed")) if is_completed else None
    updated_at = _ms_to_datetime(raw.get("date_updated"))

    list_obj = raw.get("list") or {}
    project_external_id = str(list_obj["id"]) if list_obj.get("id") else None
    project_name = str(list_obj["name"]) if list_obj.get("name") else None

    raw_tags = raw.get("tags") or []
    labels = [str(tag["name"]) for tag in raw_tags if isinstance(tag, dict) and tag.get("name")]

    description = raw.get("text_content") or raw.get("description") or None
    url = raw.get("url") or f"https://app.clickup.com/t/{task_id}"

    order_index: float | None = None
    raw_order = raw.get("orderindex")
    if raw_order is not None:
        try:
            order_index = float(str(raw_order).strip())
        except (TypeError, ValueError):
            order_index = None

    return ExternalTask(
        source=TaskSource.CLICKUP,
        external_id=task_id,
        title=str(raw.get("name", "")).strip() or "(Untitled task)",
        description=description,
        due_date=due_date_str,
        due_datetime=due_dt if has_due_time else None,
        has_due_time=has_due_time,
        priority=priority,
        is_completed=is_completed,
        status_label=status_label,
        completed_at=completed_at,
        project_external_id=project_external_id,
        project_name=project_name,
        labels=labels,
        order_index=order_index,
        external_url=url,
        external_updated_at=updated_at,
    )


class ClickUpProvider:
    source: TaskSource = TaskSource.CLICKUP

    def __init__(
        self,
        *,
        api_token: str,
        base_url: str = "https://api.clickup.com/api/v2",
        team_ids: list[str] | None = None,
        default_list_id: str | None = None,
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_token = api_token.strip()
        self._base_url = base_url.rstrip("/")
        self._configured_team_ids = [t for t in (team_ids or []) if t]
        self._default_list_id = default_list_id
        self._timeout = timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self._api_token)

    def _require_headers(self) -> dict[str, str]:
        if not self.is_configured():
            raise IntegrationNotConfiguredError(self.source)
        # ClickUp personal API tokens are sent raw without a 'Bearer ' prefix.
        return {
            "Authorization": self._api_token,
            "Content-Type": "application/json",
        }

    def _make_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def _resolve_team_ids(
        self, client: httpx.AsyncClient, headers: dict[str, str]
    ) -> list[str]:
        if self._configured_team_ids:
            return self._configured_team_ids
        data = await request_json(
            client,
            source=self.source,
            method="GET",
            url=f"{self._base_url}/team",
            headers=headers,
        )
        teams = data.get("teams") if isinstance(data, dict) else None
        if not isinstance(teams, list):
            raise UpstreamBadResponseError(self.source, "ClickUp /team response missing 'teams'.")
        return [str(team["id"]) for team in teams if team.get("id") is not None]

    async def fetch_projects(self) -> list[ExternalProject]:
        headers = self._require_headers()
        projects: list[ExternalProject] = []

        async with self._make_client() as client:
            team_ids = await self._resolve_team_ids(client, headers)
            for team_id in team_ids:
                space_data = await request_json(
                    client,
                    source=self.source,
                    method="GET",
                    url=f"{self._base_url}/team/{team_id}/space",
                    headers=headers,
                    params={"archived": "false"},
                )
                spaces = space_data.get("spaces") if isinstance(space_data, dict) else []
                for space in spaces:
                    space_id = str(space.get("id", ""))
                    if not space_id:
                        continue
                    space_name = str(space.get("name", "")).strip() or "Space"
                    space_open, space_closed, space_statuses = _extract_statuses(
                        space.get("statuses")
                    )

                    # Lists inside folders
                    folder_data = await request_json(
                        client,
                        source=self.source,
                        method="GET",
                        url=f"{self._base_url}/space/{space_id}/folder",
                        headers=headers,
                        params={"archived": "false"},
                    )
                    folders = folder_data.get("folders") if isinstance(folder_data, dict) else []
                    for folder in folders:
                        folder_id = str(folder.get("id", "")) or None
                        folder_name = str(folder.get("name", "")).strip() or "Folder"
                        for lst in folder.get("lists") or []:
                            list_id = str(lst.get("id", ""))
                            if not list_id:
                                continue
                            l_open, l_closed, l_statuses = _extract_statuses(lst.get("statuses"))
                            projects.append(
                                ExternalProject(
                                    source=TaskSource.CLICKUP,
                                    external_id=list_id,
                                    name=str(lst.get("name", "")).strip() or "(Untitled list)",
                                    parent_name=f"{space_name} / {folder_name}",
                                    workspace_id=team_id,
                                    space_id=space_id,
                                    folder_id=folder_id,
                                    default_open_status=l_open or space_open,
                                    default_closed_status=l_closed or space_closed,
                                    statuses=l_statuses or space_statuses,
                                )
                            )

                    # Folderless lists directly under the space
                    list_data = await request_json(
                        client,
                        source=self.source,
                        method="GET",
                        url=f"{self._base_url}/space/{space_id}/list",
                        headers=headers,
                        params={"archived": "false"},
                    )
                    lists = list_data.get("lists") if isinstance(list_data, dict) else []
                    for lst in lists:
                        list_id = str(lst.get("id", ""))
                        if not list_id:
                            continue
                        l_open, l_closed, l_statuses = _extract_statuses(lst.get("statuses"))
                        projects.append(
                            ExternalProject(
                                source=TaskSource.CLICKUP,
                                external_id=list_id,
                                name=str(lst.get("name", "")).strip() or "(Untitled list)",
                                parent_name=space_name,
                                workspace_id=team_id,
                                space_id=space_id,
                                folder_id=None,
                                default_open_status=l_open or space_open,
                                default_closed_status=l_closed or space_closed,
                                statuses=l_statuses or space_statuses,
                            )
                        )
        return projects

    async def fetch_tasks(self) -> list[ExternalTask]:
        headers = self._require_headers()
        tasks: list[ExternalTask] = []

        async with self._make_client() as client:
            team_ids = await self._resolve_team_ids(client, headers)
            for team_id in team_ids:
                for page in range(50):  # Safety cap
                    data = await request_json(
                        client,
                        source=self.source,
                        method="GET",
                        url=f"{self._base_url}/team/{team_id}/task",
                        headers=headers,
                        params={
                            "page": str(page),
                            "include_closed": "false",
                            "subtasks": "true",
                        },
                    )
                    if not isinstance(data, dict):
                        raise UpstreamBadResponseError(
                            self.source, "Unexpected ClickUp tasks response."
                        )
                    raw_tasks = data.get("tasks") or []
                    if not isinstance(raw_tasks, list):
                        raise UpstreamBadResponseError(
                            self.source, "ClickUp tasks response missing 'tasks' list."
                        )
                    tasks.extend(_normalize_task(t) for t in raw_tasks)
                    if data.get("last_page", True) or not raw_tasks:
                        break
        return tasks

    async def fetch_closed_tasks_for_lists(self, list_ids: list[str]) -> list[ExternalTask]:
        """Fetch recently closed tasks strictly for targeted ClickUp lists (e.g. `loaf` Habits & Learning)."""
        if not list_ids:
            return []
        headers = self._require_headers()
        closed_tasks: list[ExternalTask] = []
        async with self._make_client() as client:
            for list_id in list_ids:
                try:
                    data = await request_json(
                        client,
                        source=self.source,
                        method="GET",
                        url=f"{self._base_url}/list/{list_id}/task",
                        headers=headers,
                        params={
                            "page": "0",
                            "include_closed": "true",
                            "subtasks": "true",
                        },
                    )
                except Exception:
                    continue
                raw_tasks = data.get("tasks") if isinstance(data, dict) else []
                for raw in raw_tasks or []:
                    norm = _normalize_task(raw)
                    if norm.is_completed:
                        closed_tasks.append(norm)
        return closed_tasks

    async def create_task(self, payload: CreateExternalTask) -> ExternalTask:
        headers = self._require_headers()
        list_id = payload.project_external_id or self._default_list_id
        if not list_id:
            raise ValidationAppError(
                "ClickUp task creation requires 'project_external_id' (list ID) or a configured default ClickUp list ID."
            )

        body: dict[str, Any] = {"name": payload.title}
        if payload.description is not None:
            body["description"] = payload.description
        clickup_priority = _PRIORITY_TO_CLICKUP.get(payload.priority)
        if clickup_priority is not None:
            body["priority"] = clickup_priority
        if payload.labels:
            body["tags"] = payload.labels
        if payload.due_datetime is not None:
            body["due_date"] = _datetime_to_ms(payload.due_datetime)
            body["due_date_time"] = True
        elif payload.due_date is not None:
            body["due_date"] = _date_str_to_ms(payload.due_date)
            body["due_date_time"] = False

        async with self._make_client() as client:
            data = await request_json(
                client,
                source=self.source,
                method="POST",
                url=f"{self._base_url}/list/{list_id}/task",
                headers=headers,
                json_body=body,
            )
        if not isinstance(data, dict):
            raise UpstreamBadResponseError(self.source, "Invalid ClickUp create task response.")
        return _normalize_task(data)

    async def update_task(
        self,
        external_id: str,
        payload: UpdateExternalTask,
        project: ProjectContext | None = None,
    ) -> ExternalTask:
        headers = self._require_headers()
        if payload.labels is not None:
            raise ValidationAppError(
                "Bulk label replacement is not supported for ClickUp tasks through this endpoint."
            )

        body: dict[str, Any] = {}
        if payload.title is not None:
            body["name"] = payload.title
        if payload.description is not None:
            body["description"] = payload.description
        if payload.priority is not None:
            body["priority"] = _PRIORITY_TO_CLICKUP.get(payload.priority)
        if payload.clear_due:
            body["due_date"] = None
        elif payload.due_datetime is not None:
            body["due_date"] = _datetime_to_ms(payload.due_datetime)
            body["due_date_time"] = True
        elif payload.due_date is not None:
            body["due_date"] = _date_str_to_ms(payload.due_date)
            body["due_date_time"] = False

        async with self._make_client() as client:
            data = await request_json(
                client,
                source=self.source,
                method="PUT",
                url=f"{self._base_url}/task/{external_id}",
                headers=headers,
                json_body=body,
            )
        if not isinstance(data, dict):
            raise UpstreamBadResponseError(self.source, "Invalid ClickUp update task response.")
        return _normalize_task(data)

    async def set_completed(
        self,
        external_id: str,
        completed: bool,
        project: ProjectContext | None = None,
    ) -> ExternalTask | None:
        headers = self._require_headers()
        if completed:
            target_status = (project.default_closed_status if project else None) or "complete"
        else:
            target_status = (project.default_open_status if project else None) or "to do"

        async with self._make_client() as client:
            data = await request_json(
                client,
                source=self.source,
                method="PUT",
                url=f"{self._base_url}/task/{external_id}",
                headers=headers,
                json_body={"status": target_status},
            )
        if not isinstance(data, dict):
            raise UpstreamBadResponseError(self.source, "Invalid ClickUp status update response.")
        return _normalize_task(data)
