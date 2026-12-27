import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { openUrl } from "@tauri-apps/plugin-opener";

import type { WidgetMode } from "../types";

export function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export async function setAlwaysOnTop(enabled: boolean): Promise<void> {
  if (!isTauriRuntime()) return;
  try {
    await getCurrentWindow().setAlwaysOnTop(enabled);
  } catch {
    // Ignore outside desktop shell.
  }
}

export async function hideToTray(): Promise<void> {
  if (!isTauriRuntime()) return;
  try {
    await invoke("hide_widget");
  } catch {
    try {
      await getCurrentWindow().hide();
    } catch {
      // Ignore outside desktop shell.
    }
  }
}

export async function getWidgetMode(): Promise<WidgetMode | null> {
  if (!isTauriRuntime()) return null;
  try {
    const mode = await invoke<string>("get_widget_mode");
    if (mode === "float" || mode === "expanded" || mode === "desktop") {
      return mode;
    }
    return "desktop";
  } catch {
    return null;
  }
}

export async function startWindowDrag(): Promise<void> {
  if (!isTauriRuntime()) return;
  try {
    await getCurrentWindow().startDragging();
  } catch {
    // Ignore outside desktop shell.
  }
}

export async function applyWidgetMode(mode: WidgetMode): Promise<void> {
  if (!isTauriRuntime()) return;
  try {
    await invoke("set_widget_mode", { mode });
  } catch {
    // Fallback ignored in browser preview.
  }
}

export async function openExternalUrl(url: string): Promise<void> {
  if (isTauriRuntime()) {
    try {
      await openUrl(url);
      return;
    } catch {
      // Fall through to browser open.
    }
  }
  window.open(url, "_blank", "noopener,noreferrer");
}

export async function subscribeTrayEvents(handlers: {
  onModeChange: (mode: WidgetMode) => void;
  onRefresh: () => void;
}): Promise<() => void> {
  if (!isTauriRuntime()) {
    return () => {};
  }
  const unlisteners: UnlistenFn[] = [];
  unlisteners.push(
    await listen<string>("focus:mode-change", (event) => {
      const m = event.payload;
      handlers.onModeChange(
        m === "float" || m === "expanded" || m === "desktop" ? m : "desktop"
      );
    })
  );
  unlisteners.push(
    await listen("focus:refresh", () => {
      handlers.onRefresh();
    })
  );
  return () => {
    for (const unlisten of unlisteners) {
      unlisten();
    }
  };
}
