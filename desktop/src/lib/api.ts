import type {
  ApiErrorEnvelope,
  CreateTaskPayload,
  DailyPlanResponse,
  DashboardResponse,
  Habit,
  HabitSession,
  LearningGoalDetail,
  LearningGoalSummary,
  LearningSession,
  LearningTopicNode,
  Project,
  Recommendation,
  SyncState,
  Task,
  TaskSource,
  TopicStatus,
  UpdateTaskPayload,
} from "../types";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryable: boolean;
  readonly currentTask?: Task;

  constructor(
    status: number,
    code: string,
    message: string,
    retryable = false,
    currentTask?: Task
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryable = retryable;
    this.currentTask = currentTask;
  }
}

function normalizeBaseUrl(baseUrl: string): string {
  return baseUrl.trim().replace(/\/+$/, "");
}

function clientTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export class FocusApiClient {
  private readonly baseUrl: string;
  private readonly token: string;

  constructor(baseUrl: string, token: string) {
    this.baseUrl = normalizeBaseUrl(baseUrl);
    this.token = token.trim();
  }

  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    if (!this.token) {
      throw new ApiError(
        401,
        "missing_token",
        "Add your backend bearer token in Settings to connect."
      );
    }

    const headers: Record<string, string> = {
      Authorization: `Bearer ${this.token}`,
      ...(init.headers as Record<string, string> | undefined),
    };
    if (init.body !== undefined && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }

    let response: Response;
    try {
      response = await fetch(`${this.baseUrl}${path}`, {
        ...init,
        headers,
      });
    } catch {
      throw new ApiError(
        0,
        "network_error",
        `Cannot reach backend at ${this.baseUrl}. Check that the server is running.`,
        true
      );
    }

    if (response.ok) {
      if (response.status === 204) {
        return undefined as T;
      }
      return (await response.json()) as T;
    }

    let payload: ApiErrorEnvelope | null = null;
    try {
      payload = (await response.json()) as ApiErrorEnvelope;
    } catch {
      payload = null;
    }

    const detail = payload?.error;
    throw new ApiError(
      response.status,
      detail?.code ?? "http_error",
      detail?.message ?? `Request failed with HTTP ${response.status}.`,
      detail?.retryable ?? response.status >= 500,
      detail?.details?.current_task
    );
  }

  async getDashboard(upcomingDays = 7): Promise<DashboardResponse> {
    const params = new URLSearchParams({
      tz: clientTimezone(),
      upcoming_days: String(upcomingDays),
    });
    return this.request<DashboardResponse>(`/api/v1/dashboard?${params.toString()}`);
  }

  async triggerSync(source?: TaskSource, force = true): Promise<{ sync_status: SyncState[] }> {
    return this.request<{ sync_status: SyncState[] }>("/api/v1/sync", {
      method: "POST",
      body: JSON.stringify({ source: source ?? null, force }),
    });
  }

  async createTask(payload: CreateTaskPayload): Promise<Task> {
    return this.request<Task>("/api/v1/tasks", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  async updateTask(taskId: string, payload: UpdateTaskPayload): Promise<Task> {
    return this.request<Task>(`/api/v1/tasks/${encodeURIComponent(taskId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  }

  async completeTask(taskId: string, expectedVersion?: number): Promise<Task> {
    return this.request<Task>(`/api/v1/tasks/${encodeURIComponent(taskId)}/complete`, {
      method: "POST",
      body: JSON.stringify(
        expectedVersion !== undefined ? { expected_version: expectedVersion } : {}
      ),
    });
  }

  async reopenTask(taskId: string, expectedVersion?: number): Promise<Task> {
    return this.request<Task>(`/api/v1/tasks/${encodeURIComponent(taskId)}/reopen`, {
      method: "POST",
      body: JSON.stringify(
        expectedVersion !== undefined ? { expected_version: expectedVersion } : {}
      ),
    });
  }

  async listProjects(source?: TaskSource): Promise<Project[]> {
    const qs = source ? `?source=${encodeURIComponent(source)}` : "";
    const res = await this.request<{ projects: Project[] }>(`/api/v1/projects${qs}`);
    return res.projects;
  }

  async getDailyPlan(): Promise<DailyPlanResponse> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<DailyPlanResponse>(`/api/v1/planning/plan?${params.toString()}`);
  }

  async refreshDailyPlan(force = true): Promise<DailyPlanResponse> {
    const params = new URLSearchParams({ tz: clientTimezone(), sync_wait: "false" });
    return this.request<DailyPlanResponse>(`/api/v1/planning/refresh?${params.toString()}`, {
      method: "POST",
      body: JSON.stringify({ force }),
    });
  }

  async submitRecommendationFeedback(
    recId: string,
    decision: "yes" | "no"
  ): Promise<Recommendation> {
    return this.request<Recommendation>(
      `/api/v1/planning/recommendations/${encodeURIComponent(recId)}/feedback`,
      {
        method: "POST",
        body: JSON.stringify({ decision }),
      }
    );
  }

  // ---- Habits API ----

  async listHabits(): Promise<Habit[]> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<Habit[]>(`/api/v1/habits?${params.toString()}`);
  }

  async createHabit(payload: {
    name: string;
    description?: string | null;
    weekly_target: number;
    estimated_duration_minutes?: number | null;
    notes?: string | null;
  }): Promise<Habit> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<Habit>(`/api/v1/habits?${params.toString()}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  async updateHabit(
    habitId: string,
    payload: Partial<{
      name: string;
      description: string | null;
      weekly_target: number;
      estimated_duration_minutes: number | null;
      is_active: boolean;
      notes: string | null;
    }>
  ): Promise<Habit> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<Habit>(
      `/api/v1/habits/${encodeURIComponent(habitId)}?${params.toString()}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  }

  async deleteHabit(habitId: string): Promise<void> {
    await this.request<void>(`/api/v1/habits/${encodeURIComponent(habitId)}`, {
      method: "DELETE",
    });
  }

  async logHabitSession(
    habitId: string,
    payload: { session_date?: string; duration_minutes?: number | null; notes?: string | null } = {}
  ): Promise<HabitSession> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<HabitSession>(
      `/api/v1/habits/${encodeURIComponent(habitId)}/sessions?${params.toString()}`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  }

  async listHabitSessions(habitId: string): Promise<HabitSession[]> {
    return this.request<HabitSession[]>(
      `/api/v1/habits/${encodeURIComponent(habitId)}/sessions`
    );
  }

  // ---- Learning API ----

  async listLearningGoals(): Promise<LearningGoalSummary[]> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<LearningGoalSummary[]>(`/api/v1/learning/goals?${params.toString()}`);
  }

  async getLearningGoal(goalId: string): Promise<LearningGoalDetail> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<LearningGoalDetail>(
      `/api/v1/learning/goals/${encodeURIComponent(goalId)}?${params.toString()}`
    );
  }

  async createLearningGoal(payload: {
    name: string;
    description?: string | null;
    notes?: string | null;
  }): Promise<LearningGoalDetail> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<LearningGoalDetail>(`/api/v1/learning/goals?${params.toString()}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  async updateLearningGoal(
    goalId: string,
    payload: Partial<{
      name: string;
      description: string | null;
      is_active: boolean;
      notes: string | null;
    }>
  ): Promise<LearningGoalDetail> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<LearningGoalDetail>(
      `/api/v1/learning/goals/${encodeURIComponent(goalId)}?${params.toString()}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  }

  async deleteLearningGoal(goalId: string): Promise<void> {
    await this.request<void>(`/api/v1/learning/goals/${encodeURIComponent(goalId)}`, {
      method: "DELETE",
    });
  }

  async createLearningTopic(
    goalId: string,
    payload: {
      title: string;
      parent_topic_id?: string | null;
      status?: TopicStatus;
      prerequisite_ids?: string[];
      notes?: string | null;
    }
  ): Promise<LearningTopicNode> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<LearningTopicNode>(
      `/api/v1/learning/goals/${encodeURIComponent(goalId)}/topics?${params.toString()}`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  }

  async updateLearningTopic(
    topicId: string,
    payload: Partial<{
      title: string;
      status: TopicStatus;
      sort_order: number;
      prerequisite_ids: string[];
      notes: string | null;
    }>
  ): Promise<LearningTopicNode> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<LearningTopicNode>(
      `/api/v1/learning/topics/${encodeURIComponent(topicId)}?${params.toString()}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    );
  }

  async reorderLearningTopics(
    goalId: string,
    items: Array<{ topic_id: string; sort_order: number; parent_topic_id?: string | null }>
  ): Promise<LearningGoalDetail> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<LearningGoalDetail>(
      `/api/v1/learning/goals/${encodeURIComponent(goalId)}/topics/reorder?${params.toString()}`,
      { method: "POST", body: JSON.stringify({ items }) }
    );
  }

  async deleteLearningTopic(topicId: string): Promise<void> {
    await this.request<void>(`/api/v1/learning/topics/${encodeURIComponent(topicId)}`, {
      method: "DELETE",
    });
  }

  async logLearningSession(
    goalId: string,
    payload: { topic_id?: string | null; duration_minutes?: number | null; notes?: string | null } = {}
  ): Promise<LearningSession> {
    const params = new URLSearchParams({ tz: clientTimezone() });
    return this.request<LearningSession>(
      `/api/v1/learning/goals/${encodeURIComponent(goalId)}/sessions?${params.toString()}`,
      { method: "POST", body: JSON.stringify(payload) }
    );
  }

  async listLearningSessions(goalId: string): Promise<LearningSession[]> {
    return this.request<LearningSession[]>(
      `/api/v1/learning/goals/${encodeURIComponent(goalId)}/sessions`
    );
  }

  async refreshProjectDocs(force = true): Promise<{ docs_checked: number; docs_updated: number; errors: number }> {
    return this.request(`/api/v1/projects/docs/refresh?force=${force ? "true" : "false"}`, {
      method: "POST",
    });
  }
}

export function generateRequestId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `req-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
