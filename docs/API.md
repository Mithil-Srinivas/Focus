# API Contract (`/api/v1`)

All endpoints (except `/health`) are versioned under `/api/v1/`.
Live OpenAPI 3.1 schema is served at `/openapi.json` (and Swagger UI at `/docs`).

Both the **Windows Desktop client** (Phase 3) and **Android app / home-screen widget** (Phase 4) use this exact same contract.

## Authentication

Use `Authorization: Bearer <token>` on all `/api/v1/...` requests:
- **Device endpoints** (`/dashboard`, `/tasks`, `/projects`, `/sync`, `/preferences`): accept any active per-device token issued via `/api/v1/auth/tokens` (or `FOCUS_ADMIN_TOKEN`).
- **Admin endpoints** (`/api/v1/auth/tokens`): require `FOCUS_ADMIN_TOKEN`.
- **Webhook trigger endpoints** (`/api/v1/sync/webhook/{source}`): require `X-Webhook-Secret` matching the configured `TODOIST_WEBHOOK_SECRET` or `CLICKUP_WEBHOOK_SECRET`.

## Error Envelope

All error responses return a consistent shape:

```json
{
  "error": {
    "code": "conflict",
    "message": "Task has been modified since version 2.",
    "retryable": false,
    "details": { "current_task": { ... } }
  }
}
```

Common codes: `unauthorized` (401), `forbidden` (403), `not_found` (404), `conflict` (409), `validation_error` (422), `rate_limited` (429), `integration_not_configured` (503), `upstream_auth_failed` (502), `upstream_unavailable` (503), `upstream_error` (502).

## Normalized Task Model

```json
{
  "id": "b7c0e3a2-...",
  "source": "todoist",
  "external_id": "8432109876",
  "title": "Submit Algorithms Lab 4",
  "description": "Upload PDF to portal",
  "due_date": "2026-12-28",
  "due_datetime": null,
  "has_due_time": false,
  "priority": "high",
  "priority_rank": 3,
  "is_completed": false,
  "status_label": null,
  "project_external_id": "234567",
  "project_name": "CS301",
  "labels": ["university", "lab"],
  "external_url": "https://app.todoist.com/app/task/8432109876",
  "last_synced_at": "2026-12-28T03:00:00Z",
  "external_updated_at": null,
  "completed_at": null,
  "version": 1,
  "is_deleted_remotely": false
}
```

- `source`: `"todoist" | "clickup"`
- `priority`: `"urgent" | "high" | "medium" | "low" | "none"` (`priority_rank`: `4..0`)
- `due_date`: `YYYY-MM-DD` (always populated when a task has a due date/time)
- `due_datetime`: ISO 8601 UTC timestamp when `has_due_time` is `true`
- `version`: monotonic integer incremented on changes; pass as `expected_version` for optimistic concurrency control.

## Endpoints

### Health
- `GET /health` — Unauthenticated liveness probe.

### Device Auth (Admin token required)
- `POST /api/v1/auth/tokens` — Issue a named per-device token (`{"name": "Android Phone"}`). Returns plaintext `token` once.
- `GET /api/v1/auth/tokens` — List active/revoked tokens (never exposes plaintext).
- `DELETE /api/v1/auth/tokens/{token_id}` — Revoke a device token immediately.

### Dashboard (Single round-trip for desktop & Android widgets)
- `GET /api/v1/dashboard?tz=Asia/Kolkata&upcoming_days=7`
  Returns:
  - `server_time`: UTC ISO 8601
  - `timezone`: effective IANA timezone
  - `overdue`: open tasks past due
  - `today`: open tasks due today (plus optional high-priority tasks marked for consideration via `include_important_unscheduled`)
  - `upcoming`: open tasks due within `upcoming_days` after today
  - `active_projects`: active ClickUp (or configured) projects with `open_task_count` and top outstanding tasks
  - `sync_status`: array of per-source sync states

### Tasks
- `GET /api/v1/tasks` — Filter by `source`, `project_external_id`, `include_completed`, `include_deleted`, `updated_since`, `limit`, `offset`. Returns `tasks`, `total`, `server_time`.
- `GET /api/v1/tasks/{task_id}` — Fetch single task by internal UUID.
- `POST /api/v1/tasks` — Quick capture. Creates the task in Todoist (default) or ClickUp *first*, stores normalized record, and returns `201`. Supports `client_request_id` for idempotent retries.
- `PATCH /api/v1/tasks/{task_id}` — Update supported fields (`title`, `description`, `priority`, `due_date`, `due_datetime`, `labels`). Writes through to the authoritative source first. Accepts `expected_version`.
- `POST /api/v1/tasks/{task_id}/complete` — Mark task complete on the authoritative source. Accepts optional `expected_version`.
- `POST /api/v1/tasks/{task_id}/reopen` — Reopen task on the authoritative source. Accepts optional `expected_version`.

### Projects & Read-Only ClickUp Docs
- `GET /api/v1/projects?source=clickup&active_only=true` — List synchronized projects/lists with open task counts.
- `PATCH /api/v1/projects/{project_id}` — Update app-specific metadata (`is_active`, `notes`, `pinned`) without modifying external service data.
- `GET /api/v1/projects/docs` — List cached read-only ClickUp Project Docs (API v3 excerpts associated with Lists/Folders/Spaces).
- `POST /api/v1/projects/docs/refresh?force=false` — Refresh cached ClickUp Project Docs (never modifies Docs).

### Habits (Separate Recurring System)
- `GET /api/v1/habits?active_only=false&tz=...` — List habits with Mon–Sun weekly stats (`completed_this_week`, `remaining_this_week`, `pace_status`, `completed_today`, `days_since_last_session`).
- `POST /api/v1/habits` — Create habit (`name`, `weekly_target`, optional `description`, `estimated_duration_minutes`, `notes`).
- `GET / PATCH / DELETE /api/v1/habits/{habit_id}` — View, edit, pause/resume (`is_active`), or delete a habit.
- `GET / POST /api/v1/habits/{habit_id}/sessions` — List or explicitly log a completed habit session (the ONLY way completion counts increment).
- `DELETE /api/v1/habits/sessions/{session_id}` — Delete a recorded session.

### Learning (Separate Manual Roadmaps)
- `GET /api/v1/learning/goals?active_only=false&tz=...` — List learning goals with progress counts, last studied topic/date, and next eligible leaf topic.
- `POST /api/v1/learning/goals` — Create a learning goal.
- `GET / PATCH / DELETE /api/v1/learning/goals/{goal_id}` — Fetch full nested topic tree, pause/resume/edit, or delete a goal.
- `POST /api/v1/learning/goals/{goal_id}/topics` — Add a topic or nested subtopic (`parent_topic_id`, `prerequisite_ids`, `status`).
- `POST /api/v1/learning/goals/{goal_id}/topics/reorder` — Manually reorder topics (validates no parent cycles).
- `PATCH / DELETE /api/v1/learning/topics/{topic_id}` — Update status (`not_started | in_progress | completed`), prerequisites (cycle-checked), or notes; delete topic.
- `GET / POST /api/v1/learning/goals/{goal_id}/sessions` — List or explicitly log a study session (never auto-completes a topic).
- `DELETE /api/v1/learning/sessions/{session_id}` — Delete a recorded study session.

### Synchronization
- `GET /api/v1/sync/status` — Current sync status, timestamps, item counts, and any sanitized error per source.
- `POST /api/v1/sync` — Manually trigger sync (`{"source": "todoist" | "clickup" | null, "force": false}`). Respects cooldown unless `force: true`.
- `POST /api/v1/sync/webhook/{source}` — Secret-verified webhook refresh trigger (`X-Webhook-Secret`).

### Preferences
- `GET /api/v1/preferences` — Returns user preferences (`timezone`, `default_capture_source`, `default_todoist_project_id`, `default_clickup_list_id`, `upcoming_days`, `widget_config`).
- `PATCH /api/v1/preferences` — Partial update to user preferences.

### Planning Engine (Optional Phase 5 — Three Independent Pipelines, Read-only over tasks, Yes/No feedback)
- `GET /api/v1/planning/plan?tz=...` — Instant cached read (never blocks on LLM inference). Returns `mandatory_tasks`, `tasks_section`, `habits_section`, `learning_section` (each with `primary`, `alternatives`, `accepted`, `source`, `empty_reason`), plus legacy flat fields (`primary_recommendation`, `secondary_recommendations`, `accepted_today`).
- `POST /api/v1/planning/refresh?sync_wait=false` — Schedules async regeneration (`{"force": false}`), refreshing ClickUp Docs cache non-fatally and respecting cooldown & context hash.
- `POST /api/v1/planning/recommendations/{rec_id}/feedback` — Simple Yes/No feedback (`{"decision": "yes" | "no"}`). Never mutates external tasks, habit sessions, or learning progress.
- `GET /api/v1/planning/goals` — List cached established learning goals.
- `GET /api/v1/planning/activity?limit=30` — List verified completed activity records.
- `POST /api/v1/planning/memory/sync` — Sync `[GOAL]`, `[ACTIVITY]`, and rolling `[SUMMARY]` records with the dedicated `CLICKUP_AI_MEMORY_LIST_ID`.

## Client Caching & Conflict Strategy
1. Cache responses locally alongside `server_time` and each task's `version`.
2. Refresh incrementally using `GET /api/v1/tasks?updated_since=<last_server_time>` or full snapshot via `GET /api/v1/dashboard`.
3. Send `expected_version` when completing or editing cached tasks. On `409 Conflict`, replace the cached record with `error.details.current_task` and surface the conflict to the user rather than silently overwriting.
4. Send a UUID `client_request_id` on `POST /api/v1/tasks` so offline/retried captures never produce duplicates.
