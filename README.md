# Personal Productivity Assistant

A backend-first personal productivity hub unifying tasks from **Todoist** and **ClickUp** for a future Windows desktop floating widget (Phase 3), Android app & home-screen widget (Phase 4), and optional local LLM assistant (Phase 5).

## Current Scope

This repository currently implements **Phase 1 (Backend Foundation)**, **Phase 2 (Todoist & ClickUp Integrations + Sync Engine)**, and **Phase 3 (Windows Desktop Floating Widget — Tauri v2 + React + TypeScript)**.

See [ROADMAP.md](ROADMAP.md), [DECISIONS.md](DECISIONS.md), and [docs/API.md](docs/API.md).

## Quick Start (Backend)

1. Copy the environment template and configure your secrets:
   ```powershell
   Copy-Item .env.example .env
   ```
   Set at minimum `FOCUS_ADMIN_TOKEN`. Optionally set `TODOIST_API_TOKEN` and `CLICKUP_API_TOKEN` (and `DEFAULT_CLICKUP_LIST_ID` if you want a default ClickUp target).

2. Install dependencies and run the API server:
   ```powershell
   cd backend
   uv sync
   uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

3. View interactive OpenAPI documentation at `http://127.0.0.1:8000/docs`.

4. Issue a device token for a client (Windows or Android):
   ```powershell
   curl -X POST http://127.0.0.1:8000/api/v1/auth/tokens `
     -H "Authorization: Bearer <FOCUS_ADMIN_TOKEN>" `
     -H "Content-Type: application/json" `
     -d '{"name": "Windows Desktop"}'
   ```

5. Run backend tests:
   ```powershell
   cd backend
   uv run pytest
   ```

## Quick Start (Windows Desktop Widget)

1. Ensure `.env` allows the Tauri origins (already included in `.env.example`):
   ```env
   CORS_ORIGINS=http://localhost:1420,http://127.0.0.1:1420,http://tauri.localhost,https://tauri.localhost
   ```
   Restart `uvicorn` after editing `.env`.

2. Launch the floating widget in development mode (in a new terminal so `node`/`cargo` are on `PATH`):
   ```powershell
   cd desktop
   npm.cmd run tauri dev
   ```
   *(On Windows with strict PowerShell script policy, use `npm.cmd` instead of `npm`.)*

3. Click **Settings** inside the widget, enter `http://127.0.0.1:8000` and a device token (or `FOCUS_ADMIN_TOKEN`), and save.

4. Keyboard shortcuts: `Ctrl+K` quick capture, `Ctrl+E` compact ↔ expanded view, `R` sync & refresh, `Esc` close drawer.

## Quick Start (Android App & Niagara Widget)

The native Kotlin + Jetpack Compose + Jetpack Glance app lives in `android/`. No Android Studio is required to build an installable APK:

- **Option A — GitHub Actions (easiest):** Push this repo to GitHub and trigger the **Build Android APK** workflow (`.github/workflows/android-apk.yml`), then download `focus-android-debug-apk` from the workflow run artifacts and install it on your phone.
- **Option B — Local CLI build:** Install JDK 17 + Android Command-line Tools (`platform-tools`, `platforms;android-35`, `build-tools;35.0.0`), then run `gradle :app:assembleDebug` inside `android/`.

### Niagara Launcher Setup Tips
1. Long-press your home screen → **Edit favorites / Add widget** → **Focus Tasks**.
2. Open **Focus → Settings → Niagara Widget Style** and choose **Transparent (Niagara Blend)** (default) or **Frosted Dark**.
3. Use the widget directly for everything: **tap the circle** to complete, **tap `+`** for the floating Quick Capture dialog (supports Todoist native Quick Add like `assignment tom at 7 pm p1`), **tap a task** to jump straight into Todoist/ClickUp, and **tap refresh** to sync.
4. For connecting your phone to the backend running on your PC, use your PC's Tailscale IP or LAN IP (e.g., `http://192.168.x.x:8000`) and run `uvicorn` with `--host 0.0.0.0`.

## Security Notes
- Never commit `.env` or API tokens.
- Device tokens are stored only as SHA-256 hashes in the database.
- Expose the server over HTTPS (reverse proxy, Tailscale, etc.) before connecting mobile clients outside localhost.
