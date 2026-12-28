package com.focus.assistant.widget

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.glance.GlanceId
import androidx.glance.action.ActionParameters
import androidx.glance.appwidget.action.ActionCallback
import androidx.glance.appwidget.state.updateAppWidgetState
import androidx.glance.state.PreferencesGlanceStateDefinition
import com.focus.assistant.FocusApplication
import com.focus.assistant.data.model.WidgetView
import com.focus.assistant.data.repo.ActionOutcome
import com.focus.assistant.ui.MainActivity
import com.focus.assistant.work.SyncWorker

object WidgetParamKeys {
    val TaskId = ActionParameters.Key<String>("task_id")
    val TaskVersion = ActionParameters.Key<Int>("task_version")
    val TaskUrl = ActionParameters.Key<String>("task_url")
    val ViewKey = ActionParameters.Key<String>("view_key")
    val RecId = ActionParameters.Key<String>("rec_id")
    val RecDecision = ActionParameters.Key<String>("rec_decision")
    val HabitId = ActionParameters.Key<String>("habit_id")
    val GoalId = ActionParameters.Key<String>("goal_id")
    val TopicId = ActionParameters.Key<String>("topic_id")
    val FocusSection = ActionParameters.Key<String>("focus_section")
}

class LogHabitSessionAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val habitId = parameters[WidgetParamKeys.HabitId] ?: return
        val app = context.applicationContext as? FocusApplication ?: return
        app.repository.logHabitSession(habitId)
    }
}

class LogLearningSessionAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val goalId = parameters[WidgetParamKeys.GoalId] ?: return
        val topicId = parameters[WidgetParamKeys.TopicId]?.takeIf { it.isNotBlank() }
        val app = context.applicationContext as? FocusApplication ?: return
        app.repository.logLearningSession(goalId, topicId)
    }
}

class ToggleFocusSectionAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val section = parameters[WidgetParamKeys.FocusSection] ?: return
        updateAppWidgetState(context, PreferencesGlanceStateDefinition, glanceId) { prefs ->
            prefs.toMutablePreferences().apply {
                val key = focusSectionExpandedKey(section)
                this[key] = !(this[key] ?: false)
            }
        }
        FocusGlanceWidget().update(context, glanceId)
    }
}

class RecommendationFeedbackAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val recId = parameters[WidgetParamKeys.RecId] ?: return
        val decision = parameters[WidgetParamKeys.RecDecision] ?: return
        val app = context.applicationContext as? FocusApplication ?: return
        app.repository.submitRecommendationFeedback(recId, decision)
    }
}

class RefreshPlanWidgetAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val app = context.applicationContext as? FocusApplication ?: return
        app.repository.refreshPlan(force = true)
    }
}

class SetWidgetViewAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val rawView = parameters[WidgetParamKeys.ViewKey] ?: return
        val app = context.applicationContext as? FocusApplication ?: return
        app.preferences.update(widgetView = WidgetView.fromKey(rawView))
        FocusGlanceWidget.updateAllWidgets(context)
    }
}

class CompleteTaskAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val taskId = parameters[WidgetParamKeys.TaskId] ?: return
        val version = parameters[WidgetParamKeys.TaskVersion]
        val app = context.applicationContext as? FocusApplication ?: return
        val outcome = app.repository.completeTask(taskId, version)
        if (outcome is ActionOutcome.QueuedOffline) {
            SyncWorker.enqueueImmediate(context)
        }
    }
}

class RefreshWidgetAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val app = context.applicationContext as? FocusApplication ?: return
        app.repository.refreshDashboard(triggerUpstreamSync = true)
    }
}

class OpenTaskAction : ActionCallback {
    override suspend fun onAction(
        context: Context,
        glanceId: GlanceId,
        parameters: ActionParameters,
    ) {
        val url = parameters[WidgetParamKeys.TaskUrl]
        val intent = if (!url.isNullOrBlank()) {
            Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        } else {
            Intent(context, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        }
        runCatching { context.startActivity(intent) }
    }
}
