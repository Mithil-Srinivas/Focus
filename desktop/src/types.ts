export type TaskSource = "todoist" | "clickup";

export type Priority = "urgent" | "high" | "medium" | "low" | "none";

export type SyncStatusValue = "idle" | "syncing" | "ok" | "error" | "unconfigured";

export interface Task {
  id: string;
  source: TaskSource;
  external_id: string;
  title: string;
  description: string | null;
  due_date: string | null;
  due_datetime: string | null;
  has_due_time: boolean;
  priority: Priority;
  priority_rank: number;
  is_completed: boolean;
  status_label: string | null;
  completed_at: string | null;
  project_external_id: string | null;
  project_name: string | null;
  labels: string[];
  external_url: string | null;
  external_updated_at: string | null;
  last_synced_at: string;
  updated_at: string;
  version: number;
  is_deleted_remotely: boolean;
}

export interface Project {
  id: string;
  source: TaskSource;
  external_id: string;
  name: string;
  parent_name: string | null;
  external_url: string | null;
  is_active: boolean;
  pinned: boolean;
  notes: string | null;
  open_task_count: number;
  last_synced_at: string;
}

export interface SyncState {
  source: TaskSource;
  status: SyncStatusValue;
  last_attempt_at: string | null;
  last_success_at: string | null;
  next_allowed_sync_at: string | null;
  last_error_code: string | null;
  last_error_message: string | null;
  items_synced: number;
}

export interface ActiveProjectSummary {
  project: Project;
  tasks: Task[];
}

export interface DashboardResponse {
  server_time: string;
  timezone: string;
  overdue: Task[];
  today: Task[];
  upcoming: Task[];
  unscheduled?: Task[];
  active_projects: ActiveProjectSummary[];
  sync_status: SyncState[];
}

export interface CreateTaskPayload {
  title: string;
  description?: string | null;
  source?: TaskSource;
  project_external_id?: string | null;
  due_date?: string | null;
  priority?: Priority;
  labels?: string[];
  client_request_id: string;
  parse_natural_date?: boolean;
}

export interface UpdateTaskPayload {
  title?: string;
  description?: string | null;
  due_date?: string | null;
  clear_due?: boolean;
  priority?: Priority;
  labels?: string[];
  expected_version?: number;
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    retryable: boolean;
    details?: {
      current_task?: Task;
      [key: string]: unknown;
    };
  };
}

export type ThemeMode = "dark" | "light" | "glass" | "system";
export type DensityMode = "compact" | "comfortable";
export type WidgetMode = "desktop" | "float" | "expanded";

export interface AppSettings {
  apiBaseUrl: string;
  bearerToken: string;
  theme: ThemeMode;
  density: DensityMode;
  opacity: number; // 0.72 .. 1.0 (overall window opacity for dark/light)
  surfaceAlpha: number; // 0.12 .. 0.95 (background-only blend for Glass theme)
  defaultCaptureSource: TaskSource;
  upcomingDays: number;
  autoRefreshMinutes: number;
}

export interface CachedDashboard {
  data: DashboardResponse;
  cachedAt: string;
}

export type RecommendationSection = "tasks" | "habits" | "learning";

export type RecommendationType =
  | "continuity"
  | "project_task"
  | "habit"
  | "learning"
  | "variety"
  | "workload_reduction";

export interface Recommendation {
  id: string;
  plan_date: string;
  section: RecommendationSection;
  recommendation_type: RecommendationType;
  title: string;
  reason: string;
  associated_task_id: string | null;
  associated_task_url: string | null;
  associated_task_source: TaskSource | null;
  associated_habit_id: string | null;
  associated_habit_name: string | null;
  associated_learning_goal_id: string | null;
  associated_learning_goal_name: string | null;
  associated_learning_topic_id: string | null;
  associated_learning_topic_title: string | null;
  subject_name?: string | null;
  chapter_tag?: string | null;
  project_doc_used: string | null;
  priority: "high" | "medium" | "low";
  estimated_effort: string | null;
  origin: "llm" | "deterministic";
  rank_order: number;
  status: "pending" | "accepted" | "dismissed" | "completed";
}

export interface RecommendationSectionData {
  section: RecommendationSection;
  primary: Recommendation | null;
  alternatives: Recommendation[];
  accepted: Recommendation[];
  source: "llm" | "deterministic" | null;
  empty_reason: string | null;
}

export interface DailyPlanResponse {
  plan_date: string;
  timezone: string;
  status: "idle" | "generating" | "ok" | "fallback" | "error";
  source: "llm" | "deterministic" | null;
  llm_configured: boolean;
  generated_at: string | null;
  last_error: string | null;
  mandatory_tasks: Task[];
  tasks_section?: RecommendationSectionData;
  habits_section?: RecommendationSectionData;
  learning_section?: RecommendationSectionData;
  primary_recommendation: Recommendation | null;
  secondary_recommendations: Recommendation[];
  accepted_today: Recommendation[];
}

// ---------------------------------------------------------------------------
// Dedicated Habits System
// ---------------------------------------------------------------------------

export interface HabitStats {
  week_start: string;
  week_end: string;
  completed_this_week: number;
  remaining_this_week: number;
  completed_today: boolean;
  last_session_date: string | null;
  days_since_last_session: number | null;
  pace_status: "completed_week" | "on_track" | "behind" | "due_today" | "paused";
  total_sessions: number;
}

export interface Habit {
  id: string;
  name: string;
  description: string | null;
  weekly_target: number;
  estimated_duration_minutes: number | null;
  is_active: boolean;
  notes: string | null;
  stats: HabitStats;
  created_at: string;
  updated_at: string;
}

export interface HabitSession {
  id: string;
  habit_id: string;
  session_date: string;
  occurred_at: string;
  duration_minutes: number | null;
  notes: string | null;
  created_at: string;
}

// ---------------------------------------------------------------------------
// Dedicated Learning System
// ---------------------------------------------------------------------------

export type TopicStatus = "not_started" | "in_progress" | "completed";

export interface LearningTopicNode {
  id: string;
  goal_id: string;
  parent_topic_id: string | null;
  title: string;
  description: string | null;
  status: TopicStatus;
  sort_order: number;
  prerequisite_ids: string[];
  prerequisites_met: boolean;
  is_leaf: boolean;
  notes: string | null;
  children: LearningTopicNode[];
  created_at: string;
  updated_at: string;
}

export interface LearningGoalSummary {
  id: string;
  name: string;
  description: string | null;
  is_active: boolean;
  notes: string | null;
  sort_order: number;
  total_topics: number;
  completed_topics: number;
  in_progress_topics: number;
  percent_complete: number;
  last_session_date: string | null;
  days_since_last_session: number | null;
  last_topic_id: string | null;
  last_topic_title: string | null;
  next_eligible_topic_id: string | null;
  next_eligible_topic_title: string | null;
  created_at: string;
  updated_at: string;
}

export interface LearningGoalDetail extends LearningGoalSummary {
  topics: LearningTopicNode[];
}

export interface LearningSession {
  id: string;
  goal_id: string;
  topic_id: string | null;
  topic_title: string | null;
  session_date: string;
  occurred_at: string;
  duration_minutes: number | null;
  notes: string | null;
  created_at: string;
}
