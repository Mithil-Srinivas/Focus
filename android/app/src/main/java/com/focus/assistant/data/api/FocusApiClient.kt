package com.focus.assistant.data.api

import com.focus.assistant.data.model.CreateTaskRequestDto
import com.focus.assistant.data.model.DailyPlanResponseDto
import com.focus.assistant.data.model.DashboardResponseDto
import com.focus.assistant.data.model.ErrorEnvelopeDto
import com.focus.assistant.data.model.FeedbackRequestDto
import com.focus.assistant.data.model.HabitSessionRequestDto
import com.focus.assistant.data.model.LearningSessionRequestDto
import com.focus.assistant.data.model.RecommendationDto
import com.focus.assistant.data.model.RefreshPlanRequestDto
import com.focus.assistant.data.model.SyncTriggerRequestDto
import com.focus.assistant.data.model.TaskDto
import com.focus.assistant.data.model.TaskStateActionRequestDto
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.time.ZoneId
import java.util.concurrent.TimeUnit

class FocusApiException(
    val statusCode: Int,
    val code: String,
    override val message: String,
    val retryable: Boolean = false,
) : Exception(message)

class FocusApiClient(
    private val json: Json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    },
) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(12, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS)
        .build()

    private val jsonMedia = "application/json; charset=utf-8".toMediaType()

    private fun cleanBaseUrl(baseUrl: String): String =
        baseUrl.trim().trimEnd('/')

    private suspend inline fun <reified T> execute(
        baseUrl: String,
        token: String,
        path: String,
        method: String = "GET",
        bodyJson: String? = null,
    ): T = withContext(Dispatchers.IO) {
        if (baseUrl.isBlank() || token.isBlank()) {
            throw FocusApiException(401, "missing_config", "Configure server URL and token in Focus settings.")
        }

        val builder = Request.Builder()
            .url("${cleanBaseUrl(baseUrl)}$path")
            .header("Authorization", "Bearer ${token.trim()}")

        when (method) {
            "POST" -> builder.post((bodyJson ?: "{}").toRequestBody(jsonMedia))
            "PATCH" -> builder.patch((bodyJson ?: "{}").toRequestBody(jsonMedia))
            else -> builder.get()
        }

        val response = try {
            http.newCall(builder.build()).execute()
        } catch (e: IOException) {
            throw FocusApiException(0, "network_error", "Cannot reach Focus backend.", retryable = true)
        }

        response.use { res ->
            val raw = res.body?.string().orEmpty()
            if (res.isSuccessful) {
                return@withContext json.decodeFromString<T>(raw)
            }
            val parsedError = runCatching {
                json.decodeFromString<ErrorEnvelopeDto>(raw).error
            }.getOrNull()
            throw FocusApiException(
                statusCode = res.code,
                code = parsedError?.code ?: "http_${res.code}",
                message = parsedError?.message ?: "Server returned HTTP ${res.code}.",
                retryable = parsedError?.retryable ?: (res.code >= 500),
            )
        }
    }

    suspend fun getDashboard(
        baseUrl: String,
        token: String,
        upcomingDays: Int = 7,
    ): DashboardResponseDto {
        val tz = URLEncoder.encode(ZoneId.systemDefault().id, StandardCharsets.UTF_8.name())
        return execute(baseUrl, token, "/api/v1/dashboard?tz=$tz&upcoming_days=$upcomingDays")
    }

    suspend fun triggerSync(baseUrl: String, token: String, force: Boolean = true) {
        val payload = json.encodeToString(SyncTriggerRequestDto(source = null, force = force))
        execute<kotlinx.serialization.json.JsonObject>(
            baseUrl = baseUrl,
            token = token,
            path = "/api/v1/sync",
            method = "POST",
            bodyJson = payload,
        )
    }

    suspend fun createTask(
        baseUrl: String,
        token: String,
        request: CreateTaskRequestDto,
    ): TaskDto {
        val payload = json.encodeToString(request)
        return execute(baseUrl, token, "/api/v1/tasks", method = "POST", bodyJson = payload)
    }

    suspend fun completeTask(
        baseUrl: String,
        token: String,
        taskId: String,
        expectedVersion: Int?,
    ): TaskDto {
        val encoded = URLEncoder.encode(taskId, StandardCharsets.UTF_8.name())
        val payload = json.encodeToString(TaskStateActionRequestDto(expectedVersion = expectedVersion))
        return execute(baseUrl, token, "/api/v1/tasks/$encoded/complete", method = "POST", bodyJson = payload)
    }

    suspend fun getDailyPlan(baseUrl: String, token: String): DailyPlanResponseDto {
        val tz = URLEncoder.encode(ZoneId.systemDefault().id, StandardCharsets.UTF_8.name())
        return execute(baseUrl, token, "/api/v1/planning/plan?tz=$tz")
    }

    suspend fun refreshDailyPlan(
        baseUrl: String,
        token: String,
        force: Boolean = true,
    ): DailyPlanResponseDto {
        val tz = URLEncoder.encode(ZoneId.systemDefault().id, StandardCharsets.UTF_8.name())
        val payload = json.encodeToString(RefreshPlanRequestDto(force = force))
        return execute(
            baseUrl = baseUrl,
            token = token,
            path = "/api/v1/planning/refresh?tz=$tz&sync_wait=false",
            method = "POST",
            bodyJson = payload,
        )
    }

    suspend fun submitRecommendationFeedback(
        baseUrl: String,
        token: String,
        recId: String,
        decision: String,
    ): RecommendationDto {
        val encoded = URLEncoder.encode(recId, StandardCharsets.UTF_8.name())
        val payload = json.encodeToString(FeedbackRequestDto(decision = decision))
        return execute(
            baseUrl = baseUrl,
            token = token,
            path = "/api/v1/planning/recommendations/$encoded/feedback",
            method = "POST",
            bodyJson = payload,
        )
    }

    suspend fun logHabitSession(baseUrl: String, token: String, habitId: String) {
        val tz = URLEncoder.encode(ZoneId.systemDefault().id, StandardCharsets.UTF_8.name())
        val encoded = URLEncoder.encode(habitId, StandardCharsets.UTF_8.name())
        val payload = json.encodeToString(HabitSessionRequestDto())
        execute<kotlinx.serialization.json.JsonObject>(
            baseUrl = baseUrl,
            token = token,
            path = "/api/v1/habits/$encoded/sessions?tz=$tz",
            method = "POST",
            bodyJson = payload,
        )
    }

    suspend fun logLearningSession(
        baseUrl: String,
        token: String,
        goalId: String,
        topicId: String?,
    ) {
        val tz = URLEncoder.encode(ZoneId.systemDefault().id, StandardCharsets.UTF_8.name())
        val encoded = URLEncoder.encode(goalId, StandardCharsets.UTF_8.name())
        val payload = json.encodeToString(LearningSessionRequestDto(topicId = topicId))
        execute<kotlinx.serialization.json.JsonObject>(
            baseUrl = baseUrl,
            token = token,
            path = "/api/v1/learning/goals/$encoded/sessions?tz=$tz",
            method = "POST",
            bodyJson = payload,
        )
    }
}
