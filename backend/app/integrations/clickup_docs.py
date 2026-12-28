"""Read-only ClickUp Project Docs integration (API v3) with TTL caching and excerpt extraction.

Strictly read-only: never creates, modifies, or deletes ClickUp Docs.
Matches existing project Docs to ClickUp Lists, Folders, and Spaces.
"""

import logging
import re
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ClickUpDocCacheModel, ProjectModel, utcnow
from app.errors import AppError
from app.integrations.http import request_json
from app.schemas.common import TaskSource, ensure_utc

logger = logging.getLogger(__name__)

CLICKUP_V3_DEFAULT_BASE_URL = "https://api.clickup.com/api/v3"

# ClickUp API v3 may return parent.type either as a string name or a numeric enum code.
_PARENT_TYPE_MAP: dict[str, str] = {
    "SPACE": "SPACE",
    "FOLDER": "FOLDER",
    "LIST": "LIST",
    "WORKSPACE": "WORKSPACE",
    "EVERYTHING": "WORKSPACE",
    "4": "SPACE",
    "5": "FOLDER",
    "6": "LIST",
    "7": "WORKSPACE",
    "12": "WORKSPACE",
}

_PRIORITY_HEADING_RE = re.compile(
    r"\b(focus|status|current|goals?|purpose|next|priority|priorities|constraints?|"
    r"state|implementation|stack|architecture|direction|near[- ]term|long[- ]term|"
    r"roadmap|future|ideas?|plans?|active|overview)\b",
    re.IGNORECASE,
)


def normalize_parent_type(raw: Any) -> str:
    if raw is None:
        return "WORKSPACE"
    key = str(raw).strip().upper()
    return _PARENT_TYPE_MAP.get(key, key or "WORKSPACE")


def _clean_markdown(text: str) -> str:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").splitlines()]
    cleaned: list[str] = []
    blank_run = 0
    for line in lines:
        if not line.strip():
            blank_run += 1
            if blank_run <= 1 and cleaned:
                cleaned.append("")
        else:
            blank_run = 0
            cleaned.append(line)
    return "\n".join(cleaned).strip()


def _truncate_clean(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    cutoff = max(0, max_chars - 3)
    slice_text = text[:cutoff]
    last_break = max(slice_text.rfind("\n"), slice_text.rfind(". "), slice_text.rfind(" "))
    if last_break > max_chars // 2:
        slice_text = slice_text[:last_break]
    return slice_text.rstrip(" ,;:-") + "..."


def extract_relevant_doc_excerpt(markdown: str | None, max_chars: int = 600) -> str | None:
    """Select the highest-signal sections of a ClickUp Doc within a compact token budget.

    Never invents or summarizes away constraints: extracts verbatim lines from relevant headings.
    """
    if not markdown or not markdown.strip():
        return None

    cleaned = _clean_markdown(markdown)
    if len(cleaned) <= max_chars:
        return cleaned

    # Split into sections anchored by markdown headings (#, ##, ###...).
    sections: list[tuple[str, str]] = []
    current_heading = ""
    current_lines: list[str] = []

    for line in cleaned.splitlines():
        if re.match(r"^#{1,4}\s+\S", line):
            if current_lines:
                sections.append((current_heading, "\n".join(current_lines).strip()))
            current_heading = line.strip()
            current_lines = [line.strip()]
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_heading, "\n".join(current_lines).strip()))

    # Prioritize sections with headings describing goals, current focus/state, constraints, or plans.
    preferred: list[str] = []
    other: list[str] = []
    for heading, body in sections:
        if not body:
            continue
        if heading and _PRIORITY_HEADING_RE.search(heading):
            preferred.append(body)
        elif not heading:
            # Leading intro paragraph is often the project purpose.
            preferred.insert(0, body)
        else:
            other.append(body)

    chosen = "\n\n".join(preferred) if preferred else "\n\n".join(other)
    if not chosen.strip():
        chosen = cleaned
    return _truncate_clean(chosen.strip(), max_chars)


def _flatten_pages(raw_pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flatten ClickUp v3 Doc pages (which may contain nested `pages` arrays)."""
    flat: list[dict[str, Any]] = []
    for page in raw_pages:
        if not isinstance(page, dict) or page.get("archived"):
            continue
        flat.append(page)
        children = page.get("pages")
        if isinstance(children, list) and children:
            flat.extend(_flatten_pages(children))
    return flat


def _extract_pages_markdown(pages_payload: Any) -> str:
    """Concatenate markdown content across all non-archived pages of a Doc."""
    if isinstance(pages_payload, dict):
        raw_pages = pages_payload.get("pages") or pages_payload.get("data") or []
    elif isinstance(pages_payload, list):
        raw_pages = pages_payload
    else:
        return ""

    if not isinstance(raw_pages, list):
        return ""

    chunks: list[str] = []
    for page in _flatten_pages(raw_pages):
        name = str(page.get("name") or "").strip()
        sub_title = str(page.get("sub_title") or "").strip()
        content = str(page.get("content") or "").strip()
        parts: list[str] = []
        if name:
            parts.append(f"# {name}")
        if sub_title:
            parts.append(sub_title)
        if content:
            parts.append(content)
        if parts:
            chunks.append("\n".join(parts))

    return "\n\n".join(chunks).strip()


def _extract_docs_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        docs = payload.get("docs") or payload.get("data") or []
    elif isinstance(payload, list):
        docs = payload
    else:
        return []
    return [d for d in docs if isinstance(d, dict) and not d.get("archived")]


class ClickUpDocsService:
    """Read-only ClickUp API v3 Docs fetcher with local SQLite/Postgres caching."""

    def __init__(
        self,
        *,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
        base_url: str = CLICKUP_V3_DEFAULT_BASE_URL,
    ) -> None:
        self._settings = settings
        self._client = client
        self._base_url = base_url.rstrip("/")

    def is_configured(self) -> bool:
        return bool(self._settings.clickup_api_token.get_secret_value().strip())

    def _headers(self) -> dict[str, str]:
        token = self._settings.clickup_api_token.get_secret_value().strip()
        return {"Authorization": token, "Content-Type": "application/json"}

    async def _get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        if self._client is not None:
            return await request_json(
                self._client,
                source="clickup_docs",
                method="GET",
                url=url,
                headers=self._headers(),
                params=params,
            )
        async with httpx.AsyncClient(timeout=self._settings.http_timeout_seconds) as client:
            return await request_json(
                client,
                source="clickup_docs",
                method="GET",
                url=url,
                headers=self._headers(),
                params=params,
            )

    async def sync_docs_for_projects(
        self,
        session: Session,
        projects: list[ProjectModel] | None = None,
        *,
        force: bool = False,
    ) -> dict[str, Any]:
        """Fetch and cache ClickUp Docs associated with active/known ClickUp projects.

        Gracefully handles missing/inaccessible docs and never raises on individual doc failures.
        """
        if not self.is_configured():
            return {
                "configured": False,
                "docs_checked": 0,
                "docs_updated": 0,
                "errors": 0,
                "message": "CLICKUP_API_TOKEN is not configured.",
            }

        if projects is None:
            projects = list(
                session.scalars(
                    select(ProjectModel).where(ProjectModel.source == TaskSource.CLICKUP.value)
                ).all()
            )

        workspace_ids: set[str] = {
            p.workspace_id.strip()
            for p in projects
            if p.workspace_id and p.workspace_id.strip()
        }
        for tid in self._settings.parsed_clickup_team_ids():
            workspace_ids.add(tid)

        if not workspace_ids:
            return {
                "configured": True,
                "docs_checked": 0,
                "docs_updated": 0,
                "errors": 0,
                "message": "No ClickUp workspace IDs available yet; sync ClickUp tasks first.",
            }

        # Only cache Docs whose parent matches a known ClickUp List, Folder, or Space.
        relevant_lists = {p.external_id for p in projects if p.external_id}
        relevant_folders = {p.folder_id for p in projects if p.folder_id}
        relevant_spaces = {p.space_id for p in projects if p.space_id}

        now = utcnow()
        ttl = timedelta(seconds=self._settings.clickup_docs_cache_ttl_seconds)
        docs_checked = 0
        docs_updated = 0
        errors = 0

        for workspace_id in sorted(workspace_ids):
            try:
                list_payload = await self._get_json(
                    f"{self._base_url}/workspaces/{workspace_id}/docs",
                    params={"archived": "false"},
                )
            except (AppError, httpx.HTTPError) as exc:
                logger.warning(
                    "Unable to list ClickUp Docs for workspace %s: %s", workspace_id, exc
                )
                errors += 1
                continue

            for doc in _extract_docs_list(list_payload):
                doc_id = str(doc.get("id") or "").strip()
                if not doc_id:
                    continue

                parent = doc.get("parent") or {}
                parent_type = normalize_parent_type(parent.get("type"))
                parent_id = str(parent.get("id") or "").strip()
                if not parent_id:
                    continue

                # Skip unrelated docs (keep docs attached to known project lists/folders/spaces).
                is_relevant = (
                    (parent_type == "LIST" and parent_id in relevant_lists)
                    or (parent_type == "FOLDER" and parent_id in relevant_folders)
                    or (parent_type == "SPACE" and parent_id in relevant_spaces)
                )
                if not is_relevant:
                    continue

                docs_checked += 1
                doc_name = str(doc.get("name") or "Untitled Doc").strip()[:255]
                date_updated_raw = doc.get("date_updated")
                date_updated_ms = str(date_updated_raw) if date_updated_raw is not None else None

                cached = session.get(ClickUpDocCacheModel, doc_id)
                if (
                    not force
                    and cached is not None
                    and cached.fetch_error is None
                    and cached.date_updated_ms == date_updated_ms
                    and (now - ensure_utc(cached.last_synced_at)) < ttl  # type: ignore[operator]
                ):
                    continue

                try:
                    pages_payload = await self._get_json(
                        f"{self._base_url}/workspaces/{workspace_id}/docs/{doc_id}/pages",
                        params={"max_page_depth": -1, "content_format": "text/md"},
                    )
                    content_raw = _extract_pages_markdown(pages_payload)
                    excerpt = extract_relevant_doc_excerpt(
                        content_raw, max_chars=self._settings.clickup_docs_max_chars
                    )
                    fetch_error = None
                except (AppError, httpx.HTTPError) as exc:
                    logger.warning("Failed to fetch ClickUp Doc %s pages: %s", doc_id, exc)
                    errors += 1
                    content_raw = cached.content_raw if cached else None
                    excerpt = cached.content_excerpt if cached else None
                    fetch_error = str(exc)[:500]

                if cached is None:
                    cached = ClickUpDocCacheModel(
                        doc_id=doc_id,
                        workspace_id=workspace_id,
                        parent_type=parent_type,
                        parent_id=parent_id,
                        name=doc_name,
                        content_raw=content_raw,
                        content_excerpt=excerpt,
                        date_updated_ms=date_updated_ms,
                        last_synced_at=now,
                        fetch_error=fetch_error,
                    )
                    session.add(cached)
                else:
                    cached.workspace_id = workspace_id
                    cached.parent_type = parent_type
                    cached.parent_id = parent_id
                    cached.name = doc_name
                    cached.content_raw = content_raw
                    cached.content_excerpt = excerpt
                    cached.date_updated_ms = date_updated_ms
                    cached.last_synced_at = now
                    cached.fetch_error = fetch_error

                docs_updated += 1

        session.commit()
        return {
            "configured": True,
            "docs_checked": docs_checked,
            "docs_updated": docs_updated,
            "errors": errors,
            "message": None,
        }


def get_doc_for_project(
    session: Session,
    project: ProjectModel | None,
) -> ClickUpDocCacheModel | None:
    """Resolve the best matching cached ClickUp Doc for a project (LIST -> FOLDER -> SPACE)."""
    if project is None:
        return None

    lookup_chain: list[tuple[str, str]] = [("LIST", project.external_id)]
    if project.folder_id:
        lookup_chain.append(("FOLDER", project.folder_id))
    if project.space_id:
        lookup_chain.append(("SPACE", project.space_id))

    for parent_type, parent_id in lookup_chain:
        docs = session.scalars(
            select(ClickUpDocCacheModel)
            .where(
                ClickUpDocCacheModel.parent_type == parent_type,
                ClickUpDocCacheModel.parent_id == parent_id,
            )
            .order_by(
                ClickUpDocCacheModel.date_updated_ms.desc(),
                ClickUpDocCacheModel.last_synced_at.desc(),
            )
        ).all()
        if not docs:
            continue
        # Prefer a doc with extracted content; otherwise return the most recent record.
        for d in docs:
            if d.content_excerpt and d.content_excerpt.strip():
                return d
        return docs[0]
    return None


def get_doc_excerpt_for_project(
    session: Session,
    project: ProjectModel | None,
) -> tuple[str | None, str | None, str | None]:
    """Return (doc_id, doc_name, content_excerpt) for a project, or (None, None, None)."""
    doc = get_doc_for_project(session, project)
    if doc is None or not doc.content_excerpt:
        return None, None, None
    return doc.doc_id, doc.name, doc.content_excerpt
