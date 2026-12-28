"""Synchronization orchestration, deduplication, cooldowns, and error isolation."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import ProjectModel, SyncStateModel, TaskModel, utcnow
from app.errors import AppError
from app.integrations.base import ExternalProject, ExternalTask, TaskProvider
from app.schemas.common import SyncStatus, TaskSource, ensure_utc, priority_to_rank
from app.schemas.sync import SyncResultItem, SyncStateResponse

logger = logging.getLogger(__name__)


def _task_fields_changed(existing: TaskModel, incoming: ExternalTask, project_name: str | None) -> bool:
    existing_due_dt = ensure_utc(existing.due_datetime)
    incoming_due_dt = ensure_utc(incoming.due_datetime)
    existing_completed_at = ensure_utc(existing.completed_at)
    incoming_completed_at = ensure_utc(incoming.completed_at)
    existing_ext_updated = ensure_utc(existing.external_updated_at)
    incoming_ext_updated = ensure_utc(incoming.external_updated_at)

    resolved_project_name = project_name or incoming.project_name
    return any(
        [
            existing.title != incoming.title,
            existing.description != incoming.description,
            existing.due_date != incoming.due_date,
            existing_due_dt != incoming_due_dt,
            existing.has_due_time != incoming.has_due_time,
            existing.priority != incoming.priority.value,
            existing.is_completed != incoming.is_completed,
            existing.status_label != incoming.status_label,
            existing_completed_at != incoming_completed_at,
            existing.project_external_id != incoming.project_external_id,
            existing.project_name != resolved_project_name,
            list(existing.labels or []) != list(incoming.labels or []),
            existing.order_index != incoming.order_index,
            existing.external_url != incoming.external_url,
            existing_ext_updated != incoming_ext_updated,
            existing.is_deleted_remotely is True,
        ]
    )


def upsert_external_project(
    session: Session, incoming: ExternalProject, synced_at: datetime
) -> ProjectModel:
    existing = session.scalar(
        select(ProjectModel).where(
            ProjectModel.source == incoming.source.value,
            ProjectModel.external_id == incoming.external_id,
        )
    )
    if existing is None:
        record = ProjectModel(
            source=incoming.source.value,
            external_id=incoming.external_id,
            name=incoming.name,
            parent_name=incoming.parent_name,
            external_url=incoming.external_url,
            workspace_id=incoming.workspace_id,
            space_id=incoming.space_id,
            folder_id=incoming.folder_id,
            default_open_status=incoming.default_open_status,
            default_closed_status=incoming.default_closed_status,
            statuses=incoming.statuses,
            last_synced_at=synced_at,
        )
        session.add(record)
        return record

    # Preserve user-owned metadata (is_active, pinned, notes).
    existing.name = incoming.name
    existing.parent_name = incoming.parent_name
    existing.external_url = incoming.external_url
    existing.workspace_id = incoming.workspace_id or existing.workspace_id
    existing.space_id = incoming.space_id or existing.space_id
    existing.folder_id = incoming.folder_id if incoming.folder_id is not None else existing.folder_id
    existing.default_open_status = incoming.default_open_status
    existing.default_closed_status = incoming.default_closed_status
    existing.statuses = incoming.statuses
    existing.last_synced_at = synced_at
    return existing


def upsert_external_task(
    session: Session,
    incoming: ExternalTask,
    *,
    synced_at: datetime,
    project_name: str | None = None,
) -> TaskModel:
    existing = session.scalar(
        select(TaskModel).where(
            TaskModel.source == incoming.source.value,
            TaskModel.external_id == incoming.external_id,
        )
    )
    resolved_project_name = project_name or incoming.project_name

    if existing is None:
        record = TaskModel(
            source=incoming.source.value,
            external_id=incoming.external_id,
            title=incoming.title,
            description=incoming.description,
            due_date=incoming.due_date,
            due_datetime=ensure_utc(incoming.due_datetime),
            has_due_time=incoming.has_due_time,
            priority=incoming.priority.value,
            priority_rank=priority_to_rank(incoming.priority),
            is_completed=incoming.is_completed,
            status_label=incoming.status_label,
            completed_at=ensure_utc(incoming.completed_at),
            project_external_id=incoming.project_external_id,
            project_name=resolved_project_name,
            labels=list(incoming.labels),
            order_index=incoming.order_index,
            external_url=incoming.external_url,
            external_updated_at=ensure_utc(incoming.external_updated_at),
            last_synced_at=synced_at,
            updated_at=synced_at,
            version=1,
            is_deleted_remotely=False,
        )
        session.add(record)
        return record

    changed = _task_fields_changed(existing, incoming, resolved_project_name)
    existing.last_synced_at = synced_at

    if changed:
        existing.title = incoming.title
        existing.description = incoming.description
        existing.due_date = incoming.due_date
        existing.due_datetime = ensure_utc(incoming.due_datetime)
        existing.has_due_time = incoming.has_due_time
        existing.priority = incoming.priority.value
        existing.priority_rank = priority_to_rank(incoming.priority)
        existing.is_completed = incoming.is_completed
        existing.status_label = incoming.status_label
        existing.completed_at = ensure_utc(incoming.completed_at)
        existing.project_external_id = incoming.project_external_id
        existing.project_name = resolved_project_name
        existing.labels = list(incoming.labels)
        existing.order_index = incoming.order_index
        existing.external_url = incoming.external_url
        existing.external_updated_at = ensure_utc(incoming.external_updated_at)
        existing.is_deleted_remotely = False
        existing.updated_at = synced_at
        existing.version += 1

    return existing


class SyncService:
    """Coordinates pulling projects and tasks from registered providers into the local DB."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        providers: dict[TaskSource, TaskProvider],
        settings: Settings,
        on_tasks_changed: object | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._providers = providers
        self._settings = settings
        self._on_tasks_changed = on_tasks_changed
        self._locks: dict[TaskSource, asyncio.Lock] = {
            source: asyncio.Lock() for source in providers
        }

    def ensure_sync_state_rows(self) -> None:
        with self._session_factory() as session:
            for source, provider in self._providers.items():
                row = session.get(SyncStateModel, source.value)
                initial_status = (
                    SyncStatus.IDLE.value
                    if provider.is_configured()
                    else SyncStatus.UNCONFIGURED.value
                )
                if row is None:
                    session.add(SyncStateModel(source=source.value, status=initial_status))
                elif not provider.is_configured():
                    row.status = SyncStatus.UNCONFIGURED.value
                elif row.status == SyncStatus.UNCONFIGURED.value:
                    row.status = SyncStatus.IDLE.value
            session.commit()

    def get_sync_statuses(self) -> list[SyncStateResponse]:
        with self._session_factory() as session:
            rows = session.scalars(select(SyncStateModel).order_by(SyncStateModel.source)).all()
            return [SyncStateResponse.model_validate(row) for row in rows]

    async def sync_source(self, source: TaskSource, *, force: bool = False) -> SyncResultItem:
        provider = self._providers.get(source)
        if provider is None or not provider.is_configured():
            with self._session_factory() as session:
                state = self._get_or_create_state(session, source)
                state.status = SyncStatus.UNCONFIGURED.value
                state.last_error_code = None
                state.last_error_message = None
                session.commit()
            return SyncResultItem(
                source=source,
                skipped=True,
                reason="integration_not_configured",
                status=SyncStatus.UNCONFIGURED,
            )

        lock = self._locks[source]
        if lock.locked():
            return SyncResultItem(
                source=source,
                skipped=True,
                reason="sync_already_in_progress",
                status=SyncStatus.SYNCING,
            )

        async with lock:
            now = utcnow()
            with self._session_factory() as session:
                state = self._get_or_create_state(session, source)
                next_allowed = ensure_utc(state.next_allowed_sync_at)
                if not force and next_allowed is not None and now < next_allowed:
                    return SyncResultItem(
                        source=source,
                        skipped=True,
                        reason="cooldown_active",
                        status=SyncStatus(state.status),
                    )
                state.status = SyncStatus.SYNCING.value
                state.last_attempt_at = now
                state.next_allowed_sync_at = now + timedelta(
                    seconds=self._settings.sync_cooldown_seconds
                )
                session.commit()

            try:
                external_projects = await provider.fetch_projects()
                external_tasks = await provider.fetch_tasks()
            except AppError as exc:
                self._record_failure(source, exc.code, exc.message)
                logger.warning("Sync failed for source=%s code=%s", source.value, exc.code)
                return SyncResultItem(
                    source=source,
                    status=SyncStatus.ERROR,
                    error_code=exc.code,
                    error_message=exc.message,
                )
            except Exception:
                self._record_failure(source, "sync_error", f"Unexpected error syncing '{source.value}'.")
                logger.exception("Unexpected sync error for source=%s", source.value)
                return SyncResultItem(
                    source=source,
                    status=SyncStatus.ERROR,
                    error_code="sync_error",
                    error_message=f"Unexpected error syncing '{source.value}'.",
                )

            synced_at = utcnow()
            removed_count = 0
            memory_list_id = (
                self._settings.clickup_ai_memory_list_id
                if source == TaskSource.CLICKUP
                else None
            )
            with self._session_factory() as session:
                project_names: dict[str, str] = {}
                for proj in external_projects:
                    if memory_list_id and proj.external_id == memory_list_id:
                        # Keep AI planning memory strictly isolated from normal user projects.
                        continue
                    upsert_external_project(session, proj, synced_at)
                    project_names[proj.external_id] = proj.name

                seen_external_ids: set[str] = set()
                changed_count = 0
                for task in external_tasks:
                    if memory_list_id and task.project_external_id == memory_list_id:
                        # Keep AI memory records out of the user's normal task list.
                        continue
                    seen_external_ids.add(task.external_id)
                    p_name = (
                        project_names.get(task.project_external_id)
                        if task.project_external_id
                        else None
                    )
                    existing_ver = session.scalar(
                        select(TaskModel.version).where(
                            TaskModel.source == task.source.value,
                            TaskModel.external_id == task.external_id,
                        )
                    )
                    record = upsert_external_task(
                        session, task, synced_at=synced_at, project_name=p_name
                    )
                    if existing_ver is None or record.version != existing_ver:
                        changed_count += 1

                # Mark previously open tasks missing from upstream's open list as removed remotely.
                cached_open = session.scalars(
                    select(TaskModel).where(
                        TaskModel.source == source.value,
                        TaskModel.is_completed.is_(False),
                        TaskModel.is_deleted_remotely.is_(False),
                    )
                ).all()
                for row in cached_open:
                    if row.external_id not in seen_external_ids:
                        row.is_deleted_remotely = True
                        row.updated_at = synced_at
                        row.last_synced_at = synced_at
                        row.version += 1
                        removed_count += 1
                session.commit()

            # For ClickUp `loaf` Habits & Learning lists, also pull recent closed tasks
            # so habit streaks/completions and finished chapters stay accurate.
            if source == TaskSource.CLICKUP and hasattr(provider, "fetch_closed_tasks_for_lists"):
                from app.services.clickup_loaf import classify_clickup_projects

                with self._session_factory() as session:
                    all_clickup_projs = list(
                        session.scalars(
                            select(ProjectModel).where(
                                ProjectModel.source == TaskSource.CLICKUP.value
                            )
                        ).all()
                    )
                    loaf_cls = classify_clickup_projects(all_clickup_projs, self._settings)
                    target_loaf_lists = sorted(
                        loaf_cls.habits_list_ids | loaf_cls.learning_list_ids
                    )

                if target_loaf_lists:
                    closed_tasks = await provider.fetch_closed_tasks_for_lists(target_loaf_lists)
                    if closed_tasks:
                        with self._session_factory() as session:
                            for ctask in closed_tasks:
                                p_name = (
                                    project_names.get(ctask.project_external_id)
                                    if ctask.project_external_id
                                    else None
                                )
                                upsert_external_task(
                                    session,
                                    ctask,
                                    synced_at=synced_at,
                                    project_name=p_name,
                                )
                            session.commit()

            with self._session_factory() as session:
                state = self._get_or_create_state(session, source)
                state.status = SyncStatus.OK.value
                state.last_success_at = synced_at
                state.last_error_code = None
                state.last_error_message = None
                state.items_synced = len(external_tasks)
                session.commit()

            if (changed_count > 0 or removed_count > 0) and callable(self._on_tasks_changed):
                try:
                    self._on_tasks_changed()
                except Exception:
                    logger.debug("on_tasks_changed hook failed", exc_info=True)

            return SyncResultItem(
                source=source,
                status=SyncStatus.OK,
                projects_synced=len(external_projects),
                tasks_synced=len(external_tasks),
                tasks_marked_removed=removed_count,
            )

    async def sync_all(
        self, *, source: TaskSource | None = None, force: bool = False
    ) -> list[SyncResultItem]:
        targets = [source] if source is not None else list(self._providers.keys())
        results: list[SyncResultItem] = []
        for target in targets:
            results.append(await self.sync_source(target, force=force))
        return results

    def _get_or_create_state(self, session: Session, source: TaskSource) -> SyncStateModel:
        row = session.get(SyncStateModel, source.value)
        if row is None:
            row = SyncStateModel(source=source.value, status=SyncStatus.IDLE.value)
            session.add(row)
        return row

    def _record_failure(self, source: TaskSource, code: str, message: str) -> None:
        with self._session_factory() as session:
            state = self._get_or_create_state(session, source)
            state.status = SyncStatus.ERROR.value
            state.last_error_code = code
            state.last_error_message = message
            session.commit()


async def run_periodic_sync_loop(sync_service: SyncService, interval_seconds: int) -> None:
    """Background task that periodically syncs all configured integrations."""
    if interval_seconds <= 0:
        return
    # Give startup a brief moment before running the first background sync.
    await asyncio.sleep(2)
    while True:
        try:
            await sync_service.sync_all(force=False)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Unhandled error in periodic sync loop")
        await asyncio.sleep(interval_seconds)
