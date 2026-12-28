import {
  BookOpen,
  FolderKanban,
  Maximize2,
  Minimize2,
  Minus,
  Monitor,
  Pin,
  RefreshCw,
  Repeat,
  Settings,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";

import { HabitsPanel } from "./components/HabitsPanel";
import { LearningPanel } from "./components/LearningPanel";
import { QuickCapture } from "./components/QuickCapture";
import { SettingsPanel } from "./components/SettingsPanel";
import { TaskDetailPanel } from "./components/TaskDetailPanel";
import { TaskRow } from "./components/TaskRow";
import { TodaysFocusCard } from "./components/TodaysFocusCard";
import { ApiError, FocusApiClient, generateRequestId } from "./lib/api";
import { formatRelativeTime } from "./lib/format";
import {
  applyWidgetMode,
  getWidgetMode,
  hideToTray,
  openExternalUrl,
  startWindowDrag,
  subscribeTrayEvents,
} from "./lib/platform";
import {
  loadCachedDashboard,
  loadSettings,
  loadWidgetMode,
  saveCachedDashboard,
  saveSettings,
  saveWidgetMode,
} from "./lib/storage";
import type {
  AppSettings,
  CachedDashboard,
  DailyPlanResponse,
  DashboardResponse,
  Priority,
  Task,
  TaskSource,
  UpdateTaskPayload,
  WidgetMode,
} from "./types";

function resolveTheme(mode: AppSettings["theme"]): "dark" | "light" | "glass" {
  if (mode === "glass") return "glass";
  if (mode !== "system") return mode;
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

export function App() {
  const [settings, setSettings] = useState<AppSettings>(() => loadSettings());
  const [mode, setMode] = useState<WidgetMode>(() => loadWidgetMode());
  const [cached, setCached] = useState<CachedDashboard | null>(() => loadCachedDashboard());
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [busyTaskIds, setBusyTaskIds] = useState<Set<string>>(() => new Set());
  const [captureBusy, setCaptureBusy] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);
  const [isOffline, setIsOffline] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [showHabits, setShowHabits] = useState(false);
  const [showLearning, setShowLearning] = useState(false);
  const [selectedTask, setSelectedTask] = useState<Task | null>(null);
  const [detailBusy, setDetailBusy] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [conflictTask, setConflictTask] = useState<Task | null>(null);
  const [dailyPlan, setDailyPlan] = useState<DailyPlanResponse | null>(null);
  const [planBusy, setPlanBusy] = useState(false);
  const captureInputRef = useRef<HTMLInputElement>(null);

  const client = useMemo(
    () => new FocusApiClient(settings.apiBaseUrl, settings.bearerToken),
    [settings.apiBaseUrl, settings.bearerToken]
  );

  const effectiveTheme = resolveTheme(settings.theme);
  const dashboard: DashboardResponse | null = cached?.data ?? null;

  useEffect(() => {
    void getWidgetMode().then((nativeMode) => {
      if (nativeMode) {
        setMode(nativeMode);
        saveWidgetMode(nativeMode);
      }
    });
  }, []);

  const fetchDashboard = useCallback(async () => {
    if (!settings.bearerToken) return;
    setLoading(true);
    try {
      const data = await client.getDashboard(settings.upcomingDays);
      setCached(saveCachedDashboard(data));
      setIsOffline(false);
      setBannerError(null);
    } catch (err) {
      if (err instanceof ApiError) {
        setIsOffline(err.code === "network_error");
        setBannerError(err.message);
      } else {
        setBannerError("Failed to refresh tasks.");
      }
    } finally {
      setLoading(false);
    }
  }, [client, settings.bearerToken, settings.upcomingDays]);

  const fetchDailyPlan = useCallback(async () => {
    if (!settings.bearerToken) return;
    try {
      const plan = await client.getDailyPlan();
      setDailyPlan(plan);
      // Fresh backend with no cached plan yet: quietly kick off the first background run.
      if (plan.status === "idle" && !plan.primary_recommendation && plan.accepted_today.length === 0) {
        const started = await client.refreshDailyPlan(false);
        setDailyPlan(started);
      }
    } catch {
      // Planning is strictly optional; never disrupt the core dashboard if unavailable.
    }
  }, [client, settings.bearerToken]);

  const handleSyncAndRefresh = useCallback(async () => {
    if (!settings.bearerToken) {
      setShowSettings(true);
      return;
    }
    setSyncing(true);
    try {
      await client.triggerSync(undefined, true);
      await fetchDashboard();
      await fetchDailyPlan();
    } catch (err) {
      if (err instanceof ApiError) {
        setIsOffline(err.code === "network_error");
        setBannerError(err.message);
      } else {
        setBannerError("Sync failed.");
      }
    } finally {
      setSyncing(false);
    }
  }, [client, fetchDailyPlan, fetchDashboard, settings.bearerToken]);

  const handleRefreshPlan = useCallback(async () => {
    if (!settings.bearerToken) return;
    setPlanBusy(true);
    try {
      const plan = await client.refreshDailyPlan(true);
      setDailyPlan(plan);
    } catch {
      // Ignore quietly; core dashboard remains functional.
    } finally {
      setPlanBusy(false);
    }
  }, [client, settings.bearerToken]);

  const handleRecommendationFeedback = useCallback(
    async (recId: string, decision: "yes" | "no") => {
      setPlanBusy(true);
      try {
        await client.submitRecommendationFeedback(recId, decision);
        await fetchDailyPlan();
      } catch {
        setBannerError("Could not save recommendation feedback.");
      } finally {
        setPlanBusy(false);
      }
    },
    [client, fetchDailyPlan]
  );

  const handleLogHabitSession = useCallback(
    async (habitId: string) => {
      setPlanBusy(true);
      try {
        await client.logHabitSession(habitId);
        await fetchDailyPlan();
      } catch {
        setBannerError("Could not log habit session.");
      } finally {
        setPlanBusy(false);
      }
    },
    [client, fetchDailyPlan]
  );

  const handleLogLearningSession = useCallback(
    async (goalId: string, topicId: string | null) => {
      setPlanBusy(true);
      try {
        await client.logLearningSession(goalId, { topic_id: topicId });
        await fetchDailyPlan();
      } catch {
        setBannerError("Could not log learning session.");
      } finally {
        setPlanBusy(false);
      }
    },
    [client, fetchDailyPlan]
  );

  useEffect(() => {
    if (settings.bearerToken) {
      void fetchDashboard();
      void fetchDailyPlan();
    }
  }, [fetchDailyPlan, fetchDashboard, settings.bearerToken]);

  // Gently poll cached plan while the background CPU LLM run is in progress.
  useEffect(() => {
    if (!settings.bearerToken || dailyPlan?.status !== "generating") return;
    const id = window.setInterval(() => {
      void fetchDailyPlan();
    }, 5_000);
    return () => window.clearInterval(id);
  }, [dailyPlan?.status, fetchDailyPlan, settings.bearerToken]);

  // Periodic background refresh
  useEffect(() => {
    if (!settings.bearerToken || settings.autoRefreshMinutes <= 0) return;
    const id = window.setInterval(() => {
      void fetchDashboard();
    }, settings.autoRefreshMinutes * 60_000);
    return () => window.clearInterval(id);
  }, [fetchDashboard, settings.autoRefreshMinutes, settings.bearerToken]);

  const switchMode = useCallback(
    async (nextMode?: WidgetMode) => {
      const target: WidgetMode = nextMode ?? (mode === "expanded" ? "desktop" : "expanded");
      setMode(target);
      saveWidgetMode(target);
      await applyWidgetMode(target);
    },
    [mode]
  );

  // Subscribe to Tauri system tray events
  useEffect(() => {
    let cleanup: (() => void) | undefined;
    void subscribeTrayEvents({
      onModeChange: (next) => {
        setMode(next);
        saveWidgetMode(next);
      },
      onRefresh: () => {
        void handleSyncAndRefresh();
      },
    }).then((fn) => {
      cleanup = fn;
    });
    return () => {
      cleanup?.();
    };
  }, [handleSyncAndRefresh]);

  // Keyboard shortcuts
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        if (selectedTask) {
          setSelectedTask(null);
          setConflictTask(null);
          setDetailError(null);
        } else if (showSettings) {
          setShowSettings(false);
        }
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        captureInputRef.current?.focus();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "e") {
        e.preventDefault();
        void switchMode();
        return;
      }
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        tag !== "INPUT" &&
        tag !== "TEXTAREA" &&
        tag !== "SELECT" &&
        e.key.toLowerCase() === "r"
      ) {
        e.preventDefault();
        void handleSyncAndRefresh();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleSyncAndRefresh, selectedTask, showSettings, switchMode]);

  function handleSaveSettings(next: AppSettings) {
    setSettings(next);
    saveSettings(next);
    setBannerError(null);
  }

  async function handleToggleDesktopFloat() {
    await switchMode(mode === "desktop" ? "float" : "desktop");
  }

  async function handleCapture(payload: {
    title: string;
    source: TaskSource;
    dueDate: string | null;
    priority: Priority;
    parseNaturalDate: boolean;
  }): Promise<boolean> {
    setCaptureBusy(true);
    setBannerError(null);
    try {
      await client.createTask({
        title: payload.title,
        source: payload.source,
        due_date: payload.dueDate,
        priority: payload.priority,
        parse_natural_date: payload.parseNaturalDate,
        client_request_id: generateRequestId(),
      });
      await fetchDashboard();
      return true;
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to create task.");
      return false;
    } finally {
      setCaptureBusy(false);
    }
  }

  async function handleCompleteTask(task: Task) {
    setBusyTaskIds((prev) => new Set(prev).add(task.id));
    setBannerError(null);
    try {
      await client.completeTask(task.id, task.version);
      if (selectedTask?.id === task.id) {
        setSelectedTask(null);
        setConflictTask(null);
        setDetailError(null);
      }
      await fetchDashboard();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.currentTask) {
        setSelectedTask(err.currentTask);
        setConflictTask(err.currentTask);
        setDetailError(null);
        await fetchDashboard();
      } else {
        setBannerError(err instanceof ApiError ? err.message : "Could not complete task.");
      }
    } finally {
      setBusyTaskIds((prev) => {
        const next = new Set(prev);
        next.delete(task.id);
        return next;
      });
    }
  }

  async function handleUpdateTask(taskId: string, payload: UpdateTaskPayload) {
    setDetailBusy(true);
    setDetailError(null);
    setConflictTask(null);
    try {
      const updated = await client.updateTask(taskId, payload);
      setSelectedTask(updated);
      await fetchDashboard();
      setSelectedTask(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.currentTask) {
        setConflictTask(err.currentTask);
      } else {
        setDetailError(err instanceof ApiError ? err.message : "Failed to save changes.");
      }
    } finally {
      setDetailBusy(false);
    }
  }

  function renderTaskSections(includeProjects: boolean) {
    if (!settings.bearerToken) {
      return (
        <div className="onboarding-card">
          <div className="brand-dot" style={{ width: 18, height: 18 }} />
          <h2>Connect Focus Backend</h2>
          <p>
            Point this widget at your running backend and enter your device or admin bearer
            token to view Todoist and ClickUp tasks.
          </p>
          <button type="button" className="primary-btn" onClick={() => setShowSettings(true)}>
            <Settings size={14} />
            Open Settings
          </button>
        </div>
      );
    }

    if (!dashboard) {
      return <div className="empty-note">{loading ? "Loading tasks…" : "No data yet."}</div>;
    }

    const overdueSection = dashboard.overdue.length > 0 && (
      <section className="section">
        <div className="section-header">
          <span className="section-title overdue">Overdue</span>
          <span className="section-count">{dashboard.overdue.length}</span>
        </div>
        {dashboard.overdue.map((task) => (
          <TaskRow
            key={task.id}
            task={task}
            isOverdue
            busy={busyTaskIds.has(task.id)}
            onComplete={handleCompleteTask}
            onOpenDetails={(t) => {
              setSelectedTask(t);
              setConflictTask(null);
              setDetailError(null);
            }}
            onOpenExternal={openExternalUrl}
          />
        ))}
      </section>
    );

    const todaySection = (
      <section className="section">
        <div className="section-header">
          <span className="section-title">Today</span>
          <span className="section-count">{dashboard.today.length}</span>
        </div>
        {dashboard.today.length === 0 ? (
          <div className="empty-note">All clear for today.</div>
        ) : (
          dashboard.today.map((task) => (
            <TaskRow
              key={task.id}
              task={task}
              busy={busyTaskIds.has(task.id)}
              onComplete={handleCompleteTask}
              onOpenDetails={(t) => {
                setSelectedTask(t);
                setConflictTask(null);
                setDetailError(null);
              }}
              onOpenExternal={openExternalUrl}
            />
          ))
        )}
      </section>
    );

    const upcomingSection = (
      <section className="section">
        <div className="section-header">
          <span className="section-title">Upcoming</span>
          <span className="section-count">{dashboard.upcoming.length}</span>
        </div>
        {dashboard.upcoming.length === 0 ? (
          <div className="empty-note">Nothing due in the next {settings.upcomingDays} days.</div>
        ) : (
          dashboard.upcoming.map((task) => (
            <TaskRow
              key={task.id}
              task={task}
              busy={busyTaskIds.has(task.id)}
              onComplete={handleCompleteTask}
              onOpenDetails={(t) => {
                setSelectedTask(t);
                setConflictTask(null);
                setDetailError(null);
              }}
              onOpenExternal={openExternalUrl}
            />
          ))
        )}
      </section>
    );

    const unscheduledTodoist = (dashboard.unscheduled ?? []).filter(
      (t) => t.source === "todoist"
    );
    const unscheduledSection = unscheduledTodoist.length > 0 && (
      <section className="section">
        <div className="section-header">
          <span className="section-title">Inbox / No Date</span>
          <span className="section-count">{unscheduledTodoist.length}</span>
        </div>
        {unscheduledTodoist.map((task) => (
          <TaskRow
            key={task.id}
            task={task}
            busy={busyTaskIds.has(task.id)}
            onComplete={handleCompleteTask}
            onOpenDetails={(t) => {
              setSelectedTask(t);
              setConflictTask(null);
              setDetailError(null);
            }}
            onOpenExternal={openExternalUrl}
          />
        ))}
      </section>
    );

    const projectsSection = (
      <section className="section">
        <div className="section-header">
          <span className="section-title">
            <FolderKanban size={12} />
            Active Projects
          </span>
          <span className="section-count">{dashboard.active_projects.length}</span>
        </div>
        {dashboard.active_projects.length === 0 ? (
          <div className="empty-note">No active ClickUp projects synced yet.</div>
        ) : (
          dashboard.active_projects.map(({ project, tasks }) => (
            <div className="project-card" key={project.id}>
              <div className="project-card-head">
                <div className="project-card-title">
                  <span className="source-dot clickup" />
                  <span>{project.name}</span>
                </div>
                <span className="section-count">{project.open_task_count}</span>
              </div>
              {project.parent_name && <div className="project-parent">{project.parent_name}</div>}
              {tasks.length > 0 && (
                <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  {tasks.map((task) => (
                    <TaskRow
                      key={task.id}
                      task={task}
                      showSource={false}
                      busy={busyTaskIds.has(task.id)}
                      onComplete={handleCompleteTask}
                      onOpenDetails={(t) => {
                        setSelectedTask(t);
                        setConflictTask(null);
                        setDetailError(null);
                      }}
                      onOpenExternal={openExternalUrl}
                    />
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </section>
    );

    const focusSection = (
      <TodaysFocusCard
        plan={dailyPlan}
        busy={planBusy}
        onRefresh={() => void handleRefreshPlan()}
        onFeedback={(id, decision) => void handleRecommendationFeedback(id, decision)}
        onOpenExternal={openExternalUrl}
        onLogHabitSession={(habitId) => void handleLogHabitSession(habitId)}
        onLogLearningSession={(goalId, topicId) => void handleLogLearningSession(goalId, topicId)}
        onOpenHabits={() => setShowHabits(true)}
        onOpenLearning={() => setShowLearning(true)}
      />
    );

    if (mode === "expanded") {
      return (
        <div className="expanded-grid">
          <div className="expanded-col">
            {focusSection}
            {overdueSection}
            {todaySection}
            {upcomingSection}
            {unscheduledSection}
          </div>
          <div className="expanded-col">{projectsSection}</div>
        </div>
      );
    }

    return (
      <div className="content-area">
        {focusSection}
        {overdueSection}
        {todaySection}
        {upcomingSection}
        {unscheduledSection}
        {includeProjects && projectsSection}
      </div>
    );
  }

  return (
    <div
      className="app-shell"
      data-theme={effectiveTheme}
      data-density={settings.density}
      style={
        effectiveTheme === "glass"
          ? ({ "--glass-alpha": String(settings.surfaceAlpha) } as CSSProperties)
          : { opacity: settings.opacity }
      }
    >
      {/* Draggable Custom Titlebar */}
      <header className="titlebar">
        <div
          className="titlebar-brand"
          data-tauri-drag-region
          onMouseDown={(e) => {
            if (e.button === 0) {
              void startWindowDrag();
            }
          }}
        >
          <span className="brand-dot" />
          <span>Focus</span>
          {cached && (
            <span className={`sync-pill${isOffline ? " error" : ""}`}>
              {isOffline ? "Offline · " : ""}
              {formatRelativeTime(cached.cachedAt)}
            </span>
          )}
        </div>

        <div className="titlebar-actions">
          <button
            type="button"
            className="icon-btn"
            title="Sync & refresh (R)"
            onClick={() => void handleSyncAndRefresh()}
            disabled={syncing || loading}
          >
            <RefreshCw size={14} className={syncing || loading ? "spin" : ""} />
          </button>
          <button
            type="button"
            className={`icon-btn${mode === "desktop" ? " active" : ""}`}
            title={
              mode === "desktop"
                ? "Pinned to Desktop layer (survives Win+D). Click to float on top."
                : "Floating on top. Click to pin back to Desktop layer."
            }
            onClick={() => void handleToggleDesktopFloat()}
          >
            {mode === "desktop" ? <Monitor size={14} /> : <Pin size={14} />}
          </button>
          <button
            type="button"
            className="icon-btn"
            title={mode === "expanded" ? "Return to Desktop widget (Ctrl+E)" : "Expand dashboard (Ctrl+E)"}
            onClick={() => void switchMode()}
          >
            {mode === "expanded" ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </button>
          <button
            type="button"
            className={`icon-btn${showLearning ? " active" : ""}`}
            title="Learning roadmaps"
            onClick={() => setShowLearning((s) => !s)}
          >
            <BookOpen size={13} />
          </button>
          <button
            type="button"
            className={`icon-btn${showHabits ? " active" : ""}`}
            title="Habits"
            onClick={() => setShowHabits((s) => !s)}
          >
            <Repeat size={13} />
          </button>
          <button
            type="button"
            className={`icon-btn${showSettings ? " active" : ""}`}
            title="Settings"
            onClick={() => setShowSettings((s) => !s)}
          >
            <Settings size={14} />
          </button>
          <button
            type="button"
            className="icon-btn"
            title="Hide to system tray"
            onClick={() => void hideToTray()}
          >
            <Minus size={14} />
          </button>
        </div>
      </header>

      {/* Banners */}
      {bannerError && (
        <div className={`banner${isOffline ? " warn" : " danger"}`}>
          <span>{bannerError}</span>
          {settings.bearerToken ? (
            <button type="button" onClick={() => void fetchDashboard()}>
              Retry
            </button>
          ) : (
            <button type="button" onClick={() => setShowSettings(true)}>
              Settings
            </button>
          )}
        </div>
      )}

      {/* Quick Capture */}
      {settings.bearerToken && (
        <QuickCapture
          ref={captureInputRef}
          defaultSource={settings.defaultCaptureSource}
          busy={captureBusy}
          onCapture={handleCapture}
        />
      )}

      {/* Main Content */}
      {renderTaskSections(true)}

      {/* Footer Sync Indicators */}
      {dashboard && (
        <footer className="footer-bar">
          <div className="status-dots">
            {dashboard.sync_status.map((s) => (
              <span
                key={s.source}
                className="status-item"
                title={s.last_error_message ?? `Status: ${s.status}`}
              >
                <span className={`source-dot ${s.source}`} />
                {s.source === "todoist" ? "Todoist" : "ClickUp"}:{" "}
                <strong
                  style={{
                    fontWeight: 600,
                    color:
                      s.status === "ok"
                        ? "var(--ok-text)"
                        : s.status === "error"
                        ? "var(--danger-text)"
                        : "var(--text-faint)",
                  }}
                >
                  {s.status}
                </strong>
              </span>
            ))}
          </div>
          <span>{dashboard.timezone}</span>
        </footer>
      )}

      {/* Task Details Overlay */}
      {selectedTask && (
        <TaskDetailPanel
          task={selectedTask}
          busy={detailBusy}
          conflictTask={conflictTask}
          errorMessage={detailError}
          onClose={() => {
            setSelectedTask(null);
            setConflictTask(null);
            setDetailError(null);
          }}
          onSave={handleUpdateTask}
          onComplete={handleCompleteTask}
          onOpenExternal={openExternalUrl}
          onAcceptConflictTask={(latest) => {
            setSelectedTask(latest);
            setConflictTask(null);
            setDetailError(null);
          }}
        />
      )}

      {/* Settings Overlay */}
      {showSettings && (
        <SettingsPanel
          settings={settings}
          onSave={handleSaveSettings}
          onClose={() => setShowSettings(false)}
        />
      )}

      {/* Habits Management Overlay */}
      {showHabits && (
        <HabitsPanel
          client={client}
          onClose={() => setShowHabits(false)}
          onChanged={() => void fetchDailyPlan()}
        />
      )}

      {/* Learning Roadmaps Overlay */}
      {showLearning && (
        <LearningPanel
          client={client}
          onClose={() => setShowLearning(false)}
          onChanged={() => void fetchDailyPlan()}
        />
      )}
    </div>
  );
}
