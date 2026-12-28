package com.focus.assistant.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class TaskDto(
    val id: String,
    val source: String,
    @SerialName("external_id") val externalId: String,
    val title: String,
    val description: String? = null,
    @SerialName("due_date") val dueDate: String? = null,
    @SerialName("due_datetime") val dueDatetime: String? = null,
    @SerialName("has_due_time") val hasDueTime: Boolean = false,
    val priority: String = "none",
    @SerialName("priority_rank") val priorityRank: Int = 0,
    @SerialName("is_completed") val isCompleted: Boolean = false,
    @SerialName("status_label") val statusLabel: String? = null,
    @SerialName("completed_at") val completedAt: String? = null,
    @SerialName("project_external_id") val projectExternalId: String? = null,
    @SerialName("project_name") val projectName: String? = null,
    val labels: List<String> = emptyList(),
    @SerialName("external_url") val externalUrl: String? = null,
    @SerialName("external_updated_at") val externalUpdatedAt: String? = null,
    @SerialName("last_synced_at") val lastSyncedAt: String,
    @SerialName("updated_at") val updatedAt: String,
    val version: Int,
    @SerialName("is_deleted_remotely") val isDeletedRemotely: Boolean = false,
)

@Serializable
data class ProjectDto(
    val id: String,
    val source: String,
    @SerialName("external_id") val externalId: String,
    val name: String,
    @SerialName("parent_name") val parentName: String? = null,
    @SerialName("external_url") val externalUrl: String? = null,
    @SerialName("is_active") val isActive: Boolean = true,
    val pinned: Boolean = false,
    val notes: String? = null,
    @SerialName("open_task_count") val openTaskCount: Int = 0,
    @SerialName("last_synced_at") val lastSyncedAt: String,
)

@Serializable
data class SyncStateDto(
    val source: String,
    val status: String,
    @SerialName("last_attempt_at") val lastAttemptAt: String? = null,
    @SerialName("last_success_at") val lastSuccessAt: String? = null,
    @SerialName("next_allowed_sync_at") val nextAllowedSyncAt: String? = null,
    @SerialName("last_error_code") val lastErrorCode: String? = null,
    @SerialName("last_error_message") val lastErrorMessage: String? = null,
    @SerialName("items_synced") val itemsSynced: Int = 0,
)

@Serializable
data class ActiveProjectSummaryDto(
    val project: ProjectDto,
    val tasks: List<TaskDto> = emptyList(),
)

@Serializable
data class DashboardResponseDto(
    @SerialName("server_time") val serverTime: String,
    val timezone: String,
    val overdue: List<TaskDto> = emptyList(),
    val today: List<TaskDto> = emptyList(),
    val upcoming: List<TaskDto> = emptyList(),
    val unscheduled: List<TaskDto> = emptyList(),
    @SerialName("active_projects") val activeProjects: List<ActiveProjectSummaryDto> = emptyList(),
    @SerialName("sync_status") val syncStatus: List<SyncStateDto> = emptyList(),
)

@Serializable
data class CreateTaskRequestDto(
    val title: String,
    val source: String? = null,
    val description: String? = null,
    @SerialName("due_date") val dueDate: String? = null,
    val priority: String = "none",
    @SerialName("client_request_id") val clientRequestId: String,
    @SerialName("parse_natural_date") val parseNaturalDate: Boolean = true,
)

@Serializable
data class TaskStateActionRequestDto(
    @SerialName("expected_version") val expectedVersion: Int? = null,
)

@Serializable
data class SyncTriggerRequestDto(
    val source: String? = null,
    val force: Boolean = true,
)

@Serializable
data class ErrorDetailDto(
    val code: String = "unknown_error",
    val message: String = "Request failed.",
    val retryable: Boolean = false,
)

@Serializable
data class ErrorEnvelopeDto(
    val error: ErrorDetailDto,
)

enum class WidgetStyle(val key: String, val label: String) {
    TRANSPARENT("transparent", "Transparent (Niagara Blend)"),
    FROSTED_DARK("frosted_dark", "Frosted Dark"),
    SOLID_DARK("solid_dark", "Solid Dark"),
    MATERIAL_YOU("material_you", "System Theme (Material You)");

    companion object {
        fun fromKey(key: String?): WidgetStyle =
            entries.firstOrNull { it.key == key } ?: TRANSPARENT
    }
}

/** Switchable widget & app dashboard views (including Phase 5 Focus AI tab). */
enum class WidgetView(val key: String, val shortLabel: String, val title: String) {
    TODAY("today", "Today", "Today"),
    FOCUS("focus", "Focus", "Today's Focus"),
    UPCOMING("upcoming", "Soon", "Upcoming"),
    PROJECTS("projects", "Projects", "ClickUp Projects"),
    INBOX("inbox", "Inbox", "Inbox");

    companion object {
        fun fromKey(key: String?): WidgetView =
            entries.firstOrNull { it.key == key } ?: TODAY
    }
}

@Serializable
data class RecommendationDto(
    val id: String,
    @SerialName("plan_date") val planDate: String,
    val section: String = "tasks",
    @SerialName("recommendation_type") val recommendationType: String,
    val title: String,
    val reason: String,
    @SerialName("associated_task_id") val associatedTaskId: String? = null,
    @SerialName("associated_task_url") val associatedTaskUrl: String? = null,
    @SerialName("associated_task_source") val associatedTaskSource: String? = null,
    @SerialName("associated_habit_id") val associatedHabitId: String? = null,
    @SerialName("associated_habit_name") val associatedHabitName: String? = null,
    @SerialName("associated_learning_goal_id") val associatedLearningGoalId: String? = null,
    @SerialName("associated_learning_goal_name") val associatedLearningGoalName: String? = null,
    @SerialName("associated_learning_topic_id") val associatedLearningTopicId: String? = null,
    @SerialName("associated_learning_topic_title") val associatedLearningTopicTitle: String? = null,
    @SerialName("subject_name") val subjectName: String? = null,
    @SerialName("chapter_tag") val chapterTag: String? = null,
    @SerialName("project_doc_used") val projectDocUsed: String? = null,
    val priority: String = "medium",
    @SerialName("estimated_effort") val estimatedEffort: String? = null,
    val origin: String = "deterministic",
    @SerialName("rank_order") val rankOrder: Int = 0,
    val status: String = "pending",
)

@Serializable
data class RecommendationSectionDto(
    val section: String,
    val primary: RecommendationDto? = null,
    val alternatives: List<RecommendationDto> = emptyList(),
    val accepted: List<RecommendationDto> = emptyList(),
    val source: String? = null,
    @SerialName("empty_reason") val emptyReason: String? = null,
)

@Serializable
data class DailyPlanResponseDto(
    @SerialName("plan_date") val planDate: String,
    val timezone: String,
    val status: String,
    val source: String? = null,
    @SerialName("llm_configured") val llmConfigured: Boolean = false,
    @SerialName("generated_at") val generatedAt: String? = null,
    @SerialName("last_error") val lastError: String? = null,
    @SerialName("mandatory_tasks") val mandatoryTasks: List<TaskDto> = emptyList(),
    @SerialName("tasks_section") val tasksSection: RecommendationSectionDto? = null,
    @SerialName("habits_section") val habitsSection: RecommendationSectionDto? = null,
    @SerialName("learning_section") val learningSection: RecommendationSectionDto? = null,
    @SerialName("primary_recommendation") val primaryRecommendation: RecommendationDto? = null,
    @SerialName("secondary_recommendations") val secondaryRecommendations: List<RecommendationDto> = emptyList(),
    @SerialName("accepted_today") val acceptedToday: List<RecommendationDto> = emptyList(),
)

@Serializable
data class LearningSessionRequestDto(
    @SerialName("topic_id") val topicId: String? = null,
)

@Serializable
data class HabitSessionRequestDto(
    @SerialName("duration_minutes") val durationMinutes: Int? = null,
)

@Serializable
data class FeedbackRequestDto(
    val decision: String, // "yes" | "no"
)

@Serializable
data class RefreshPlanRequestDto(
    val force: Boolean = false,
)
