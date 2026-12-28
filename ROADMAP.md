# Personal Productivity Assistant — Roadmap

## Current Status

- **Active milestone:** Phase 5 extension (Read-only ClickUp Project Docs, separate Habits system, manual Learning roadmaps, and 3-pool Focus UI) — implemented across backend, desktop, and Android.
- **Next milestone:** Phase 6 (Future expansion, optional) — or deploy/rebuild on your server PC, Windows desktop, and GitHub Actions Android APK.

## Phases

### Phase 1 — Functional foundation (Completed)
- Monorepo layout prepared (`backend/`, `desktop/`, `android/`, `docs/`).
- Platform-independent FastAPI backend with SQLAlchemy 2.0 (SQLite WAL by default, PostgreSQL-compatible schema).
- Normalized task, project, sync state, preferences, device token, and idempotency key models.
- Per-device bearer token authentication (SHA-256 hashed tokens, admin bootstrap key for issuing/revoking tokens).
- Versioned REST API (`/api/v1/...`) with OpenAPI 3.1 schema and documented contract in [docs/API.md](docs/API.md).
- Deterministic dashboard bucketing (`overdue`, `today`, `upcoming`, `active_projects`) using IANA timezones.

### Phase 2 — External integrations (Completed)
- Modular `TaskProvider` interface and registry (`backend/app/integrations/`).
- Official **Todoist API v1** adapter (`https://api.todoist.com/api/v1`) with pagination, priority normalization (inverted 4→1 scale), create, update, close/reopen.
- Official **ClickUp API v2** adapter (`https://api.clickup.com/api/v2`) with workspace/space/folder/list discovery, status-type awareness for completion/reopening, pagination, priority normalization (1→4 scale), create, update.
- Resilient HTTP helper (`httpx`) with bounded retries, `429 Retry-After` handling, explicit error mapping, and token-safe logging.
- Sync engine with upsert deduplication by `(source, external_id)`, removal detection for completed/deleted remote tasks, cooldown throttling, per-source error isolation, optional background periodic sync, and webhook-hint endpoint.
- Authoritative write-through task operations (external API updated first) with optimistic concurrency (`expected_version`) and creation idempotency (`client_request_id`).
- Automated unit and integration test suite covering auth, both adapters, sync engine, conflict handling, idempotency, dashboard bucketing, and preferences.
- Verified live against Todoist API v1.

### Phase 3 — Windows desktop application (Completed)
- Tauri v2 + React + TypeScript floating always-on-top widget under `desktop/`.
- Frameless, movable, resizable window with custom titlebar controls (pin/always-on-top, sync, compact↔expanded toggle, settings, hide to tray).
- System tray integration (show/hide widget, switch compact/expanded view, refresh tasks, quit; window close hides to tray).
- Unified dashboard (`Overdue`, `Today`, `Upcoming`, `Active Projects`), Quick Capture (Todoist default / ClickUp selector, due date & priority, idempotent `client_request_id`), task details/edit drawer, open original URL via `tauri-plugin-opener`.
- Configurable appearance (Dark/Light/System theme, compact/comfortable density, surface opacity slider, auto-refresh interval).
- Local dashboard snapshot caching (`localStorage`) with offline banner and explicit `409 Conflict` resolution prompt.

### Phase 4 — Android application (Implemented; APK build pending JDK/Android SDK)
- Native Kotlin + Jetpack Compose + **Jetpack Glance** home-screen widget under `android/`.
- **Niagara-Launcher-first widget** (`FocusGlanceWidget.kt`):
  - `SizeMode.Exact` responsive layout adapting from compact peek (1–2 rows) to full scrollable agenda.
  - Minimal root padding to avoid double-padding in Niagara's center column.
  - Configurable widget styles: **Transparent (Niagara Blend)** (default), **Frosted Dark**, **Solid Dark**, **System Theme (Material You)**.
  - One-tap task completion, refresh, tap-to-open original Todoist/ClickUp URL, and floating `+` **Quick Capture overlay** (`QuickCaptureActivity`, also registered as Android Share `ACTION_SEND` target).
- Room local cache + `pending_actions` offline queue with `client_request_id` idempotency and `expected_version` conflict handling.
- WorkManager 15-minute background sync + deduplicated overdue/priority notifications.
- GitHub Actions workflow (`.github/workflows/android-apk.yml`) included to build `app-debug.apk` without requiring Android Studio locally.

### Phase 5 — Optional local LLM integration (Completed)
- Strictly isolated, non-conversational planning engine under `backend/app/ai/` (zero chatbot UI, zero autonomous task writes/deletes/deadline changes).
- Replaceable OpenAI-compatible HTTP provider (`llama.cpp` / `Ollama` `/v1/chat/completions`), CPU-first with optional partial GPU offload for low-VRAM hosts (e.g., GeForce 940MX 2 GB).
- Dedicated ClickUp AI Memory list (`CLICKUP_AI_MEMORY_LIST_ID`) excluded from normal task sync; stores structured `[GOAL]`, `[ACTIVITY]`, and rolling `[SUMMARY]` records with local SQLite cache.
- Deterministic filtering + mandatory obligations + strict validation gate rejecting hallucinated task/goal IDs, mandatory duplicates, and recently dismissed suggestions.
- Automatic deterministic fallback (including `workload_reduction`) when the LLM is unconfigured or offline.
- Simple **Yes/No** `Today's Focus` integration in both the Windows desktop widget and the **`Focus` tab** of the single Android Niagara widget.

### Phase 5b — ClickUp Project Docs & `loaf` Space (Habits + Learning) (Completed)
- **Read-only ClickUp Project Docs (API v3)**: `backend/app/integrations/clickup_docs.py` retrieves existing project/folder Docs, associates them via `LIST → FOLDER → SPACE`, caches with TTL (`CLICKUP_DOCS_CACHE_TTL_SECONDS`, `CLICKUP_DOCS_MAX_CHARS`), and passes only matched project Docs to the LLM.
- **ClickUp-native `loaf` space (`backend/app/services/clickup_loaf.py`)**:
  - **Habits list** (auto-detected by `"habit"` inside `loaf`, or explicit `CLICKUP_HABITS_LIST_ID`): weekly recurring tasks directly in ClickUp. Completing marks the real ClickUp task done so ClickUp handles recurrence.
  - **Learning subject folders** (every folder inside `loaf`, or explicit `CLICKUP_LEARNING_SPACE_ID`): ordered subtopics (`orderindex`) grouped into chapters by ClickUp tags. Continues `in_progress` or the current chapter tag; once a chapter finishes, automatically rotates to another least-recently-studied subject!
  - Keeps `loaf` lists (Memory, Habits, Learning) excluded from normal Tasks/Projects dashboard views.
- **Three independent recommendation pools**: `tasks_section`, `learning_section`, `habits_section` with per-section validation against real ClickUp task IDs and deterministic fallback.
- **Widget UI (Windows + Android/Niagara)**: `Today's Focus` displays three separate expandable sections (`Tasks`, `Learning`, `Habits`), showing 1 recommendation per section when collapsed, with `Open`, `Done` (authoritative ClickUp completion), `Yes`, and `No`. Rollback checkpoint tag: `checkpoint-pre-habits-learning`.

### Phase 6 — Future expansion (Not started)
- Additional integrations, calendar sync, richer project knowledge, workload analysis.

## Known Limitations
- Live end-to-end verification against Todoist and ClickUp requires user-supplied personal API tokens in `.env` (automated tests verify adapters with mocked HTTP transports matching official API contracts).
- Database migrations currently use SQLAlchemy `create_all` at startup; adopt Alembic before migrating to PostgreSQL or making breaking schema changes.
- Webhook endpoints act as secret-verified refresh triggers rather than parsing vendor-specific delta payloads, keeping synchronization deterministic and immune to webhook schema drift.
- Device auth currently issues bearer tokens via `FOCUS_ADMIN_TOKEN`; TLS termination (e.g., reverse proxy or Tailscale) is expected when exposing the backend outside localhost.
- Recurring task rescheduling semantics rely on each platform's own API behavior on completion.

## Architectural Decisions
See [DECISIONS.md](DECISIONS.md) for detailed rationale.
