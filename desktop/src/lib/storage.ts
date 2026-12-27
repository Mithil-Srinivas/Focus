import type { AppSettings, CachedDashboard, DashboardResponse, WidgetMode } from "../types";

const SETTINGS_KEY = "focus.settings.v1";
const DASHBOARD_CACHE_KEY = "focus.dashboard_cache.v1";
const MODE_KEY = "focus.widget_mode.v1";

export const DEFAULT_SETTINGS: AppSettings = {
  apiBaseUrl: "http://127.0.0.1:8000",
  bearerToken: "",
  theme: "dark",
  density: "compact",
  opacity: 0.96,
  surfaceAlpha: 0.36,
  defaultCaptureSource: "todoist",
  upcomingDays: 7,
  autoRefreshMinutes: 5,
};

export function loadSettings(): AppSettings {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    const parsed = JSON.parse(raw) as Partial<AppSettings>;
    return {
      ...DEFAULT_SETTINGS,
      ...parsed,
      opacity:
        typeof parsed.opacity === "number"
          ? Math.min(1, Math.max(0.72, parsed.opacity))
          : DEFAULT_SETTINGS.opacity,
      surfaceAlpha:
        typeof parsed.surfaceAlpha === "number"
          ? Math.min(0.95, Math.max(0.12, parsed.surfaceAlpha))
          : DEFAULT_SETTINGS.surfaceAlpha,
      upcomingDays:
        typeof parsed.upcomingDays === "number"
          ? Math.min(90, Math.max(1, parsed.upcomingDays))
          : DEFAULT_SETTINGS.upcomingDays,
    };
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function saveSettings(settings: AppSettings): void {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    // Ignore quota errors gracefully.
  }
}

export function loadCachedDashboard(): CachedDashboard | null {
  try {
    const raw = localStorage.getItem(DASHBOARD_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedDashboard;
    if (!parsed?.data?.server_time) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function saveCachedDashboard(data: DashboardResponse): CachedDashboard {
  const entry: CachedDashboard = {
    data,
    cachedAt: new Date().toISOString(),
  };
  try {
    localStorage.setItem(DASHBOARD_CACHE_KEY, JSON.stringify(entry));
  } catch {
    // Ignore quota errors gracefully.
  }
  return entry;
}

export function loadWidgetMode(): WidgetMode {
  try {
    const raw = localStorage.getItem(MODE_KEY);
    if (raw === "float" || raw === "expanded" || raw === "desktop") return raw;
    return "desktop";
  } catch {
    return "desktop";
  }
}

export function saveWidgetMode(mode: WidgetMode): void {
  try {
    localStorage.setItem(MODE_KEY, mode);
  } catch {
    // Ignore quota errors gracefully.
  }
}
