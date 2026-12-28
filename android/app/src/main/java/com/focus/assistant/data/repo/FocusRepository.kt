package com.focus.assistant.data.repo

import android.content.Context
import com.focus.assistant.data.api.FocusApiClient
import com.focus.assistant.data.api.FocusApiException
import com.focus.assistant.data.db.DashboardCacheEntity
import com.focus.assistant.data.db.FocusDatabase
import com.focus.assistant.data.db.PendingActionEntity
import com.focus.assistant.data.model.CreateTaskRequestDto
import com.focus.assistant.data.model.DailyPlanResponseDto
import com.focus.assistant.data.model.DashboardResponseDto
import com.focus.assistant.data.prefs.FocusPreferences
import com.focus.assistant.data.prefs.FocusSettings
import com.focus.assistant.widget.FocusGlanceWidget
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.time.Instant
import java.util.UUID

data class DashboardSnapshot(
    val data: DashboardResponseDto?,
    val cachedAtIso: String?,
    val pendingCount: Int,
    val lastError: String? = null,
)

sealed interface ActionOutcome {
    data class Success(val message: String? = null) : ActionOutcome
    data class QueuedOffline(val message: String) : ActionOutcome
    data class Conflict(val message: String) : ActionOutcome
    data class Error(val message: String) : ActionOutcome
}

class FocusRepository(
    private val context: Context,
    val preferences: FocusPreferences,
    private val db: FocusDatabase,
    private val api: FocusApiClient = FocusApiClient(),
) {
    private val json = Json { ignoreUnknownKeys = true }

    suspend fun getCachedSnapshot(): DashboardSnapshot {
        val row = db.dashboardCacheDao().get()
        val data = row?.let {
            runCatching { json.decodeFromString<DashboardResponseDto>(it.payloadJson) }.getOrNull()
        }
        return DashboardSnapshot(
            data = data,
            cachedAtIso = row?.cachedAtIso,
            pendingCount = db.pendingActionDao().count(),
        )
    }

    suspend fun refreshDashboard(triggerUpstreamSync: Boolean = false): DashboardSnapshot {
        val settings = preferences.current()
        if (!settings.isConfigured) {
            return getCachedSnapshot().copy(lastError = "Configure server URL & token in Focus.")
        }

        // Flush any queued offline mutations before pulling the latest authoritative snapshot.
        flushPendingActions(settings)

        return try {
            if (triggerUpstreamSync) {
                runCatching { api.triggerSync(settings.apiBaseUrl, settings.bearerToken, force = true) }
            }
            val fresh = api.getDashboard(settings.apiBaseUrl, settings.bearerToken, settings.upcomingDays)
            val nowIso = Instant.now().toString()
            db.dashboardCacheDao().put(
                DashboardCacheEntity(
                    id = 1,
                    payloadJson = json.encodeToString(fresh),
                    cachedAtIso = nowIso,
                )
            )
            // Also refresh cached planning view non-fatally; kick off first run if server is idle.
            runCatching {
                val plan = api.getDailyPlan(settings.apiBaseUrl, settings.bearerToken)
                val updatedPlan = if (
                    plan.status == "idle" &&
                    plan.primaryRecommendation == null &&
                    plan.acceptedToday.isEmpty()
                ) {
                    api.refreshDailyPlan(settings.apiBaseUrl, settings.bearerToken, force = false)
                } else {
                    plan
                }
                preferences.update(cachedPlanJson = json.encodeToString(updatedPlan))
            }
            FocusGlanceWidget.updateAllWidgets(context)
            DashboardSnapshot(
                data = fresh,
                cachedAtIso = nowIso,
                pendingCount = db.pendingActionDao().count(),
            )
        } catch (e: FocusApiException) {
            FocusGlanceWidget.updateAllWidgets(context)
            getCachedSnapshot().copy(lastError = e.message)
        }
    }

    suspend fun completeTask(taskId: String, expectedVersion: Int?): ActionOutcome {
        val settings = preferences.current()
        if (!settings.isConfigured) {
            return ActionOutcome.Error("Configure server URL & token first.")
        }

        // Optimistically remove the task from the cached snapshot so the Niagara widget responds instantaneously.
        optimisticallyRemoveTask(taskId)
        FocusGlanceWidget.updateAllWidgets(context)

        return try {
            api.completeTask(settings.apiBaseUrl, settings.bearerToken, taskId, expectedVersion)
            refreshDashboard(triggerUpstreamSync = false)
            ActionOutcome.Success("Task completed")
        } catch (e: FocusApiException) {
            when {
                e.statusCode == 409 -> {
                    // Never silently overwrite newer server state; pull authoritative copy.
                    refreshDashboard(triggerUpstreamSync = false)
                    ActionOutcome.Conflict("Task changed on server — refreshed latest state.")
                }
                e.retryable -> {
                    db.pendingActionDao().insert(
                        PendingActionEntity(
                            kind = "complete",
                            targetTaskId = taskId,
                            expectedVersion = expectedVersion,
                        )
                    )
                    FocusGlanceWidget.updateAllWidgets(context)
                    ActionOutcome.QueuedOffline("Offline — completion queued to sync.")
                }
                else -> {
                    // Revert optimistic update by reloading cached server snapshot if needed.
                    refreshDashboard(triggerUpstreamSync = false)
                    ActionOutcome.Error(e.message)
                }
            }
        }
    }

    suspend fun createTask(
        title: String,
        source: String,
        dueDate: String? = null,
        priority: String = "none",
        parseNaturalDate: Boolean = true,
    ): ActionOutcome {
        val settings = preferences.current()
        if (!settings.isConfigured) {
            return ActionOutcome.Error("Configure server URL & token first.")
        }
        val req = CreateTaskRequestDto(
            title = title.trim(),
            source = source,
            dueDate = dueDate,
            priority = priority,
            clientRequestId = UUID.randomUUID().toString(),
            parseNaturalDate = parseNaturalDate,
        )
        return try {
            api.createTask(settings.apiBaseUrl, settings.bearerToken, req)
            refreshDashboard(triggerUpstreamSync = false)
            ActionOutcome.Success("Added to ${if (source == "todoist") "Todoist" else "ClickUp"}")
        } catch (e: FocusApiException) {
            if (e.retryable) {
                db.pendingActionDao().insert(
                    PendingActionEntity(
                        kind = "create",
                        clientRequestId = req.clientRequestId,
                        payloadJson = json.encodeToString(req),
                    )
                )
                FocusGlanceWidget.updateAllWidgets(context)
                ActionOutcome.QueuedOffline("Offline — task queued with idempotent ID.")
            } else {
                ActionOutcome.Error(e.message)
            }
        }
    }

    suspend fun flushPendingActions(settings: FocusSettings) {
        val pending = db.pendingActionDao().listAll()
        for (action in pending) {
            try {
                when (action.kind) {
                    "complete" -> {
                        val taskId = action.targetTaskId ?: continue
                        api.completeTask(
                            settings.apiBaseUrl,
                            settings.bearerToken,
                            taskId,
                            action.expectedVersion,
                        )
                        db.pendingActionDao().deleteById(action.id)
                    }
                    "create" -> {
                        val raw = action.payloadJson ?: continue
                        val req = json.decodeFromString<CreateTaskRequestDto>(raw)
                        api.createTask(settings.apiBaseUrl, settings.bearerToken, req)
                        db.pendingActionDao().deleteById(action.id)
                    }
                }
            } catch (e: FocusApiException) {
                if (e.statusCode == 409 || e.statusCode in 400..404) {
                    // Drop non-retryable conflicts/missing targets so the queue doesn't stall forever.
                    db.pendingActionDao().deleteById(action.id)
                } else {
                    db.pendingActionDao().markError(action.id, e.message)
                }
            }
        }
    }

    suspend fun getCachedPlan(): DailyPlanResponseDto? {
        val raw = preferences.current().cachedPlanJson ?: return null
        return runCatching { json.decodeFromString<DailyPlanResponseDto>(raw) }.getOrNull()
    }

    suspend fun refreshPlan(force: Boolean = true): DailyPlanResponseDto? {
        val settings = preferences.current()
        if (!settings.isConfigured) return null
        return runCatching {
            val fresh = api.refreshDailyPlan(settings.apiBaseUrl, settings.bearerToken, force = force)
            preferences.update(cachedPlanJson = json.encodeToString(fresh))
            FocusGlanceWidget.updateAllWidgets(context)
            fresh
        }.getOrNull()
    }

    suspend fun submitRecommendationFeedback(recId: String, decision: String): ActionOutcome {
        val settings = preferences.current()
        if (!settings.isConfigured) {
            return ActionOutcome.Error("Configure server URL & token first.")
        }
        return try {
            api.submitRecommendationFeedback(settings.apiBaseUrl, settings.bearerToken, recId, decision)
            runCatching {
                val plan = api.getDailyPlan(settings.apiBaseUrl, settings.bearerToken)
                preferences.update(cachedPlanJson = json.encodeToString(plan))
            }
            FocusGlanceWidget.updateAllWidgets(context)
            ActionOutcome.Success(if (decision == "yes") "Added to today's focus" else "Dismissed")
        } catch (e: FocusApiException) {
            ActionOutcome.Error(e.message)
        }
    }

    suspend fun logHabitSession(habitId: String): ActionOutcome {
        val settings = preferences.current()
        if (!settings.isConfigured) {
            return ActionOutcome.Error("Configure server URL & token first.")
        }
        return try {
            api.logHabitSession(settings.apiBaseUrl, settings.bearerToken, habitId)
            runCatching {
                val plan = api.getDailyPlan(settings.apiBaseUrl, settings.bearerToken)
                preferences.update(cachedPlanJson = json.encodeToString(plan))
            }
            FocusGlanceWidget.updateAllWidgets(context)
            ActionOutcome.Success("Habit session logged")
        } catch (e: FocusApiException) {
            ActionOutcome.Error(e.message)
        }
    }

    suspend fun logLearningSession(goalId: String, topicId: String?): ActionOutcome {
        val settings = preferences.current()
        if (!settings.isConfigured) {
            return ActionOutcome.Error("Configure server URL & token first.")
        }
        return try {
            api.logLearningSession(settings.apiBaseUrl, settings.bearerToken, goalId, topicId)
            runCatching {
                val plan = api.getDailyPlan(settings.apiBaseUrl, settings.bearerToken)
                preferences.update(cachedPlanJson = json.encodeToString(plan))
            }
            FocusGlanceWidget.updateAllWidgets(context)
            ActionOutcome.Success("Study session logged")
        } catch (e: FocusApiException) {
            ActionOutcome.Error(e.message)
        }
    }

    private suspend fun optimisticallyRemoveTask(taskId: String) {
        val row = db.dashboardCacheDao().get() ?: return
        val current = runCatching {
            json.decodeFromString<DashboardResponseDto>(row.payloadJson)
        }.getOrNull() ?: return
        val updated = current.copy(
            overdue = current.overdue.filterNot { it.id == taskId },
            today = current.today.filterNot { it.id == taskId },
            upcoming = current.upcoming.filterNot { it.id == taskId },
            unscheduled = current.unscheduled.filterNot { it.id == taskId },
        )
        db.dashboardCacheDao().put(
            DashboardCacheEntity(
                id = 1,
                payloadJson = json.encodeToString(updated),
                cachedAtIso = row.cachedAtIso,
            )
        )
    }
}
