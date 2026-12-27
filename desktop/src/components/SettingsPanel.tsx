import { X } from "lucide-react";
import { useState } from "react";

import type { AppSettings, DensityMode, TaskSource, ThemeMode } from "../types";

interface SettingsPanelProps {
  settings: AppSettings;
  onSave: (next: AppSettings) => void;
  onClose: () => void;
}

export function SettingsPanel({ settings, onSave, onClose }: SettingsPanelProps) {
  const [draft, setDraft] = useState<AppSettings>(settings);

  function update<K extends keyof AppSettings>(key: K, value: AppSettings[K]) {
    setDraft((prev) => ({ ...prev, [key]: value }));
  }

  return (
    <div className="overlay" role="dialog" aria-label="Settings">
      <div className="overlay-header">
        <span>Settings</span>
        <button type="button" className="icon-btn" onClick={onClose} title="Close (Esc)">
          <X size={15} />
        </button>
      </div>

      <div className="overlay-body">
        <div className="field">
          <label htmlFor="cfg-url">Backend API URL</label>
          <input
            id="cfg-url"
            type="url"
            value={draft.apiBaseUrl}
            onChange={(e) => update("apiBaseUrl", e.target.value)}
            placeholder="http://127.0.0.1:8000"
          />
        </div>

        <div className="field">
          <label htmlFor="cfg-token">Bearer token (device or admin token)</label>
          <input
            id="cfg-token"
            type="password"
            value={draft.bearerToken}
            onChange={(e) => update("bearerToken", e.target.value)}
            placeholder="ppa_... or FOCUS_ADMIN_TOKEN"
          />
        </div>

        <div className="field-row">
          <div className="field">
            <label htmlFor="cfg-theme">Theme</label>
            <select
              id="cfg-theme"
              value={draft.theme}
              onChange={(e) => update("theme", e.target.value as ThemeMode)}
            >
              <option value="glass">Glass (Wallpaper Blend)</option>
              <option value="dark">Dark (Solid)</option>
              <option value="light">Light (Solid)</option>
              <option value="system">System</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="cfg-density">Density</label>
            <select
              id="cfg-density"
              value={draft.density}
              onChange={(e) => update("density", e.target.value as DensityMode)}
            >
              <option value="compact">Compact</option>
              <option value="comfortable">Comfortable</option>
            </select>
          </div>
        </div>

        {draft.theme === "glass" ? (
          <div className="field">
            <label htmlFor="cfg-alpha">
              Background blend ({Math.round(draft.surfaceAlpha * 100)}% dark tint · text stays sharp)
            </label>
            <input
              id="cfg-alpha"
              type="range"
              min={0.12}
              max={0.95}
              step={0.02}
              value={draft.surfaceAlpha}
              onChange={(e) => update("surfaceAlpha", Number(e.target.value))}
            />
          </div>
        ) : (
          <div className="field">
            <label htmlFor="cfg-opacity">
              Window opacity ({Math.round(draft.opacity * 100)}%)
            </label>
            <input
              id="cfg-opacity"
              type="range"
              min={0.72}
              max={1}
              step={0.02}
              value={draft.opacity}
              onChange={(e) => update("opacity", Number(e.target.value))}
            />
          </div>
        )}

        <div className="field-row">
          <div className="field">
            <label htmlFor="cfg-source">Default capture target</label>
            <select
              id="cfg-source"
              value={draft.defaultCaptureSource}
              onChange={(e) => update("defaultCaptureSource", e.target.value as TaskSource)}
            >
              <option value="todoist">Todoist</option>
              <option value="clickup">ClickUp</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="cfg-upcoming">Upcoming window (days)</label>
            <input
              id="cfg-upcoming"
              type="number"
              min={1}
              max={90}
              value={draft.upcomingDays}
              onChange={(e) => update("upcomingDays", Number(e.target.value) || 7)}
            />
          </div>
        </div>

        <div className="field">
          <label htmlFor="cfg-refresh">Auto-refresh interval (minutes, 0 = off)</label>
          <input
            id="cfg-refresh"
            type="number"
            min={0}
            max={60}
            value={draft.autoRefreshMinutes}
            onChange={(e) => update("autoRefreshMinutes", Math.max(0, Number(e.target.value) || 0))}
          />
        </div>
      </div>

      <div className="overlay-footer">
        <span style={{ fontSize: 11, color: "var(--text-faint)" }}>
          Stored locally on this device
        </span>
        <div style={{ display: "flex", gap: 6 }}>
          <button type="button" className="ghost-btn" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="primary-btn"
            onClick={() => {
              onSave({
                ...draft,
                apiBaseUrl: draft.apiBaseUrl.trim() || "http://127.0.0.1:8000",
                bearerToken: draft.bearerToken.trim(),
              });
              onClose();
            }}
          >
            Save
          </button>
        </div>
      </div>
    </div>
  );
}
