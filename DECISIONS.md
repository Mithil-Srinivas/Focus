# Architectural Decisions

This file records significant architectural decisions and the reasoning behind them.

## ADR-001: Backend-first, platform-independent monorepo
- **Decision:** Put all integrations, normalization, sync, preferences, project metadata, and dashboard bucketing in a standalone Python/FastAPI service under `backend/`. Reserve `desktop/` (Phase 3) and `android/` (Phase 4) as thin clients sharing the same REST API.
- **Why:** Both Windows and Android must never duplicate sync or task logic. The backend can run independently on a home server, VPS, or secondary machine without the desktop widget open.

## ADR-002: FastAPI + SQLAlchemy 2.0 + SQLite (WAL), PostgreSQL-ready
- **Decision:** Use FastAPI, Pydantic v2, and SQLAlchemy 2.0 with portable column types (`String`, `Text`, `Boolean`, `Integer`, `DateTime(timezone=True)`). Default to SQLite in WAL mode; support PostgreSQL via `DATABASE_URL`.
- **Why:** Fast startup and zero external infrastructure for the initial personal release, while preserving a straightforward migration path to PostgreSQL later. OpenAPI 3.1 is emitted automatically for TypeScript (Windows) and Kotlin (Android) client generation.

## ADR-003: Composite external identity with opaque internal UUID
- **Decision:** Every task has an internal UUID `id` and a `UNIQUE (source, external_id)` constraint.
- **Why:** Guarantees zero duplicate copies of external tasks regardless of repeated syncs or webhook bursts, keeps URL paths uniform across platforms, and preserves each platform's authoritative identifier.

## ADR-004: Date-only vs. timestamp due fields
- **Decision:** Store `due_date` (`YYYY-MM-DD`), `due_datetime` (UTC ISO 8601), and `has_due_time` separately. Compute `overdue`, `today`, and `upcoming` deterministically on the backend using an IANA timezone (`zoneinfo`, with `tzdata` for Windows compatibility).
- **Why:** Mixing date-only deadlines (e.g., university assignments) with UTC timestamps causes off-by-one day bugs across timezones and clients.

## ADR-005: Normalized priority string enum
- **Decision:** Represent priority in the API as `"urgent" | "high" | "medium" | "low" | "none"` with a deterministic numeric rank (`4..0`) for sorting.
- **Why:** Todoist uses an inverted scale (`4` = urgent, `1` = default) while ClickUp uses `1` = urgent, `4` = low. Normalizing at the adapter boundary eliminates priority inversion bugs in both desktop and Android UIs.

## ADR-006: Authoritative write-through with optimistic concurrency & idempotency
- **Decision:**
  - External services (Todoist, ClickUp) remain the source of truth. Mutations call the upstream API *first* and only update the local cache once upstream succeeds.
  - Every task carries a monotonically increasing integer `version`. Clients may send `expected_version` on updates/completions; mismatches return `409 Conflict` with the latest server task.
  - Task creation accepts an optional `client_request_id` backed by the `idempotency_keys` table so mobile/desktop retries on flaky networks never create duplicate upstream tasks.
- **Why:** Prevents silent data loss, stale-cache overwrites, and duplicate task creation — especially critical once Android offline caching arrives.

## ADR-007: Per-device hashed bearer tokens
- **Decision:** Authenticate clients with opaque per-device bearer tokens stored as SHA-256 hashes in `device_tokens`. Tokens are created/revoked using `FOCUS_ADMIN_TOKEN` (never hardcoded).
- **Why:** Simple, stateless-friendly for both Tauri and Android widgets, supports revoking one lost device independently, and avoids exposing plaintext secrets in the database.

## ADR-008: Official Todoist API v1 and ClickUp API v2 adapters
- **Decision:** Use `https://api.todoist.com/api/v1` (cursor-paginated `results`/`next_cursor`, `POST /tasks/{id}/close`) for Todoist and `https://api.clickup.com/api/v2` (`team`→`space`→`folder`/`list` metadata + paginated `GET /team/{team_id}/task`) for ClickUp.
- **Why:** Uses official, current APIs. Caching ClickUp open/closed status names per list/space in the `projects` table allows marking ClickUp tasks complete without guessing status strings or issuing extra lookup requests.

## ADR-009: Deterministic core, optional LLM boundary
- **Decision:** Zero LLM libraries or cloud AI dependencies in the core backend. Any future Phase 5 LLM runs behind a replaceable local adapter (Ollama / llama.cpp) and cannot mutate tasks or control sync without explicit user confirmation.
- **Why:** Reliability, privacy, offline/CPU usability, and clear separation of concerns.

## ADR-010: Single-call dashboard endpoint + delta sync fields
- **Decision:** Expose `GET /api/v1/dashboard` returning `overdue`, `today`, `upcoming`, `active_projects`, and `sync_status` in one response, and support `?updated_since=` on `GET /api/v1/tasks`.
- **Why:** Minimizes round-trips and battery/network use for the Windows floating widget and Android home-screen widget.

## ADR-011: Secret-verified webhook trigger with periodic fallback
- **Decision:** Provide `POST /api/v1/sync/webhook/{source}` authenticated via per-source shared secret headers (`X-Webhook-Secret`) that triggers a coalesced sync, paired with optional periodic polling (`SYNC_INTERVAL_SECONDS`) and manual refresh (`POST /api/v1/sync`).
- **Why:** Avoids brittle vendor-specific payload parsing and still cuts polling latency while respecting rate limits via sync cooldowns.

## ADR-012: ClickUp `loaf` Space for Habits & Learning + Read-Only Project Docs
- **Decision:** Keep Habits (weekly recurring tasks inside a `loaf` Habits list), Learning (subject folders inside the `loaf` space with ordered subtopics and chapter tags), and normal Tasks/Projects strictly separated into three independent recommendation pipelines, while using ClickUp itself as the single source of truth. Pull existing ClickUp Project Docs (API v3, read-only, TTL-cached) for normal project folders.
- **Why:** Reuses ClickUp's native recurrence, manual ordering (`orderindex`), tags (chapters), and Docs without duplicating data into separate local management forms. Finishing all subtopics under a chapter tag automatically rotates the next Learning suggestion to a different subject. Accepting (`Yes`) never completes a ClickUp task; only explicit `Done` triggers write-through completion.

## Decisions That Would Be Expensive to Change Later
1. `(source, external_id)` identity & internal UUID scheme (ADR-003).
2. `due_date` vs. `due_datetime` timezone representation (ADR-004).
3. Normalized API enums & versioned `/api/v1/` contract shared by Windows and Android (ADR-005, ADR-010).
4. Optimistic concurrency (`version`) and `client_request_id` idempotency (ADR-006).
5. Per-device auth model (ADR-007).
