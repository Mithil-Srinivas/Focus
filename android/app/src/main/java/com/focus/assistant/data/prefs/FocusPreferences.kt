package com.focus.assistant.data.prefs

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import com.focus.assistant.data.model.WidgetStyle
import com.focus.assistant.data.model.WidgetView
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore(name = "focus_prefs")

data class FocusSettings(
    val apiBaseUrl: String = "http://10.0.2.2:8000",
    val bearerToken: String = "",
    val defaultCaptureSource: String = "todoist",
    val widgetStyle: WidgetStyle = WidgetStyle.TRANSPARENT,
    val widgetView: WidgetView = WidgetView.TODAY,
    val widgetShowCompletedHint: Boolean = false,
    val notificationsEnabled: Boolean = true,
    val upcomingDays: Int = 7,
    val cachedPlanJson: String? = null,
) {
    val isConfigured: Boolean
        get() = apiBaseUrl.isNotBlank() && bearerToken.isNotBlank()
}

class FocusPreferences(private val context: Context) {
    private object Keys {
        val API_BASE_URL = stringPreferencesKey("api_base_url")
        val BEARER_TOKEN = stringPreferencesKey("bearer_token")
        val DEFAULT_SOURCE = stringPreferencesKey("default_capture_source")
        val WIDGET_STYLE = stringPreferencesKey("widget_style")
        val WIDGET_VIEW = stringPreferencesKey("widget_view")
        val NOTIFICATIONS = booleanPreferencesKey("notifications_enabled")
        val UPCOMING_DAYS = intPreferencesKey("upcoming_days")
        val CACHED_PLAN_JSON = stringPreferencesKey("cached_plan_json")
    }

    val settingsFlow: Flow<FocusSettings> = context.dataStore.data.map { prefs ->
        FocusSettings(
            apiBaseUrl = prefs[Keys.API_BASE_URL] ?: "http://10.0.2.2:8000",
            bearerToken = prefs[Keys.BEARER_TOKEN] ?: "",
            defaultCaptureSource = prefs[Keys.DEFAULT_SOURCE] ?: "todoist",
            widgetStyle = WidgetStyle.fromKey(prefs[Keys.WIDGET_STYLE]),
            widgetView = WidgetView.fromKey(prefs[Keys.WIDGET_VIEW]),
            notificationsEnabled = prefs[Keys.NOTIFICATIONS] ?: true,
            upcomingDays = prefs[Keys.UPCOMING_DAYS] ?: 7,
            cachedPlanJson = prefs[Keys.CACHED_PLAN_JSON],
        )
    }

    suspend fun current(): FocusSettings = settingsFlow.first()

    suspend fun update(
        apiBaseUrl: String? = null,
        bearerToken: String? = null,
        defaultCaptureSource: String? = null,
        widgetStyle: WidgetStyle? = null,
        widgetView: WidgetView? = null,
        notificationsEnabled: Boolean? = null,
        upcomingDays: Int? = null,
        cachedPlanJson: String? = null,
    ) {
        context.dataStore.edit { prefs ->
            if (apiBaseUrl != null) prefs[Keys.API_BASE_URL] = apiBaseUrl.trim().trimEnd('/')
            if (bearerToken != null) prefs[Keys.BEARER_TOKEN] = bearerToken.trim()
            if (defaultCaptureSource != null) prefs[Keys.DEFAULT_SOURCE] = defaultCaptureSource
            if (widgetStyle != null) prefs[Keys.WIDGET_STYLE] = widgetStyle.key
            if (widgetView != null) prefs[Keys.WIDGET_VIEW] = widgetView.key
            if (notificationsEnabled != null) prefs[Keys.NOTIFICATIONS] = notificationsEnabled
            if (upcomingDays != null) prefs[Keys.UPCOMING_DAYS] = upcomingDays.coerceIn(1, 90)
            if (cachedPlanJson != null) prefs[Keys.CACHED_PLAN_JSON] = cachedPlanJson
        }
    }
}
