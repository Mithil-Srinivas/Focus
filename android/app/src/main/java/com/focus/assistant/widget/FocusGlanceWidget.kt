package com.focus.assistant.widget

import android.content.Context
import android.content.Intent
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.longPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.GlanceTheme
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.LocalSize
import androidx.glance.action.actionParametersOf
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetManager
import androidx.glance.appwidget.SizeMode
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.lazy.LazyColumn
import androidx.glance.appwidget.lazy.items
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.state.updateAppWidgetState
import androidx.glance.background
import androidx.glance.currentState
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.size
import androidx.glance.layout.width
import androidx.glance.state.PreferencesGlanceStateDefinition
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import com.focus.assistant.FocusApplication
import com.focus.assistant.R
import com.focus.assistant.data.model.DailyPlanResponseDto
import com.focus.assistant.data.model.DashboardResponseDto
import com.focus.assistant.data.model.RecommendationDto
import com.focus.assistant.data.model.RecommendationSectionDto
import com.focus.assistant.data.model.TaskDto
import com.focus.assistant.data.model.WidgetStyle
import com.focus.assistant.data.model.WidgetView
import com.focus.assistant.ui.MainActivity
import com.focus.assistant.ui.QuickCaptureActivity
import kotlinx.serialization.json.Json
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit

private val STATE_REV_KEY = longPreferencesKey("state_rev")
private val STATE_STYLE_KEY = stringPreferencesKey("state_style")
private val STATE_VIEW_KEY = stringPreferencesKey("state_view")

internal fun focusSectionExpandedKey(section: String) =
    booleanPreferencesKey("focus_exp_$section")

/**
 * Niagara-Launcher-first Jetpack Glance widget:
 * - Reactive DataStore + Room flows + Glance state revision so theme/view changes
 *   always take effect immediately (no stale cached RemoteViews).
 * - Single switchable widget with view pills (Today / Soon / Projects / Inbox).
 * - Shows task due times even in compact height.
 */
class FocusGlanceWidget : GlanceAppWidget() {

    override val sizeMode: SizeMode = SizeMode.Exact
    override val stateDefinition = PreferencesGlanceStateDefinition

    private val json = Json { ignoreUnknownKeys = true }

    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val app = context.applicationContext as FocusApplication
        val initialSettings = app.preferences.current()
        val initialCache = app.database.dashboardCacheDao().get()
        val initialPending = app.database.pendingActionDao().count()

        provideContent {
            // Observe live flows inside provideContent so theme/view/task updates ALWAYS recompose.
            val settings by app.preferences.settingsFlow.collectAsState(initial = initialSettings)
            val cacheRow by app.database.dashboardCacheDao().observe().collectAsState(initial = initialCache)
            val pendingCount by app.database.pendingActionDao().observeCount().collectAsState(initial = initialPending)
            val glancePrefs = currentState<Preferences>()

            val effectiveStyle = glancePrefs[STATE_STYLE_KEY]
                ?.let { WidgetStyle.fromKey(it) }
                ?: settings.widgetStyle
            val effectiveView = glancePrefs[STATE_VIEW_KEY]
                ?.let { WidgetView.fromKey(it) }
                ?: settings.widgetView

            val dashboard = cacheRow?.payloadJson?.let { raw ->
                runCatching { json.decodeFromString<DashboardResponseDto>(raw) }.getOrNull()
            }
            val dailyPlan = settings.cachedPlanJson?.let { raw ->
                runCatching { json.decodeFromString<DailyPlanResponseDto>(raw) }.getOrNull()
            }

            val expandedSections = setOfNotNull(
                if (glancePrefs[focusSectionExpandedKey("tasks")] == true) "tasks" else null,
                if (glancePrefs[focusSectionExpandedKey("learning")] == true) "learning" else null,
                if (glancePrefs[focusSectionExpandedKey("habits")] == true) "habits" else null,
            )

            GlanceTheme {
                WidgetContent(
                    context = context,
                    dashboard = dashboard,
                    dailyPlan = dailyPlan,
                    cachedAtIso = cacheRow?.cachedAtIso,
                    pendingCount = pendingCount,
                    style = effectiveStyle,
                    activeView = effectiveView,
                    expandedSections = expandedSections,
                    isConfigured = settings.isConfigured,
                )
            }
        }
    }

    companion object {
        suspend fun updateAllWidgets(context: Context) {
            val app = context.applicationContext as? FocusApplication
            val currentSettings = app?.preferences?.current()
            val manager = GlanceAppWidgetManager(context)
            val ids = manager.getGlanceIds(FocusGlanceWidget::class.java)
            val now = System.currentTimeMillis()
            val widget = FocusGlanceWidget()
            for (glanceId in ids) {
                updateAppWidgetState(context, PreferencesGlanceStateDefinition, glanceId) { prefs ->
                    prefs.toMutablePreferences().apply {
                        this[STATE_REV_KEY] = now
                        if (currentSettings != null) {
                            this[STATE_STYLE_KEY] = currentSettings.widgetStyle.key
                            this[STATE_VIEW_KEY] = currentSettings.widgetView.key
                        }
                    }
                }
                widget.update(context, glanceId)
            }
        }
    }
}

private data class WidgetPalette(
    val bg: ColorProvider,
    val rowBg: ColorProvider,
    val pillBg: ColorProvider,
    val pillActiveBg: ColorProvider,
    val primaryText: ColorProvider,
    val mutedText: ColorProvider,
    val overdueText: ColorProvider,
    val accentBg: ColorProvider,
)

@Composable
private fun paletteFor(style: WidgetStyle): WidgetPalette = when (style) {
    WidgetStyle.TRANSPARENT -> WidgetPalette(
        bg = ColorProvider(Color(0x00000000)),
        rowBg = ColorProvider(Color(0x2E0F1117)),
        pillBg = ColorProvider(Color(0x240F1117)),
        pillActiveBg = ColorProvider(Color(0xCC6366F1)),
        primaryText = ColorProvider(Color(0xFFF8FAFC)),
        mutedText = ColorProvider(Color(0xCCE2E8F0)),
        overdueText = ColorProvider(Color(0xFFFCA5A5)),
        accentBg = ColorProvider(Color(0xCC6366F1)),
    )
    WidgetStyle.FROSTED_DARK -> WidgetPalette(
        bg = ColorProvider(Color(0x940F1117)),
        rowBg = ColorProvider(Color(0x2EFFFFFF)),
        pillBg = ColorProvider(Color(0x26FFFFFF)),
        pillActiveBg = ColorProvider(Color(0xEE6366F1)),
        primaryText = ColorProvider(Color(0xFFF8FAFC)),
        mutedText = ColorProvider(Color(0xBFE2E8F0)),
        overdueText = ColorProvider(Color(0xFFFCA5A5)),
        accentBg = ColorProvider(Color(0xEE6366F1)),
    )
    WidgetStyle.SOLID_DARK -> WidgetPalette(
        bg = ColorProvider(Color(0xFF0F1117)),
        rowBg = ColorProvider(Color(0xFF171A23)),
        pillBg = ColorProvider(Color(0xFF1F2431)),
        pillActiveBg = ColorProvider(Color(0xFF6366F1)),
        primaryText = ColorProvider(Color(0xFFEEF1F6)),
        mutedText = ColorProvider(Color(0xFF94A3B8)),
        overdueText = ColorProvider(Color(0xFFFCA5A5)),
        accentBg = ColorProvider(Color(0xFF6366F1)),
    )
    WidgetStyle.MATERIAL_YOU -> WidgetPalette(
        bg = GlanceTheme.colors.widgetBackground,
        rowBg = GlanceTheme.colors.surfaceVariant,
        pillBg = GlanceTheme.colors.secondaryContainer,
        pillActiveBg = GlanceTheme.colors.primary,
        primaryText = GlanceTheme.colors.onSurface,
        mutedText = GlanceTheme.colors.onSurfaceVariant,
        overdueText = GlanceTheme.colors.error,
        accentBg = GlanceTheme.colors.primary,
    )
}

@Composable
private fun WidgetContent(
    context: Context,
    dashboard: DashboardResponseDto?,
    dailyPlan: DailyPlanResponseDto?,
    cachedAtIso: String?,
    pendingCount: Int,
    style: WidgetStyle,
    activeView: WidgetView,
    expandedSections: Set<String>,
    isConfigured: Boolean,
) {
    val size = LocalSize.current
    val isUltraCompact = size.height < 130.dp
    val palette = paletteFor(style)

    val rootModifier = GlanceModifier
        .fillMaxSize()
        .background(palette.bg)
        .cornerRadius(18.dp)
        .padding(
            horizontal = if (style == WidgetStyle.TRANSPARENT) 4.dp else 10.dp,
            vertical = if (style == WidgetStyle.TRANSPARENT) 2.dp else 8.dp,
        )

    Column(modifier = rootModifier) {
        WidgetHeader(
            context = context,
            dashboard = dashboard,
            cachedAtIso = cachedAtIso,
            pendingCount = pendingCount,
            activeView = activeView,
            palette = palette,
            isUltraCompact = isUltraCompact,
        )

        if (!isUltraCompact) {
            Spacer(modifier = GlanceModifier.height(5.dp))
            WidgetViewTabs(activeView = activeView, palette = palette)
        }

        Spacer(modifier = GlanceModifier.height(if (isUltraCompact) 4.dp else 6.dp))

        if (!isConfigured) {
            Box(
                modifier = GlanceModifier
                    .fillMaxWidth()
                    .background(palette.rowBg)
                    .cornerRadius(12.dp)
                    .padding(10.dp)
                    .clickable(actionStartActivity(Intent(context, MainActivity::class.java))),
            ) {
                Text(
                    text = "Tap to connect your Focus backend",
                    style = TextStyle(
                        color = palette.primaryText,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Medium,
                    ),
                )
            }
            return@Column
        }

        if (activeView == WidgetView.FOCUS) {
            WidgetFocusView(
                dailyPlan = dailyPlan,
                expandedSections = expandedSections,
                palette = palette,
            )
            return@Column
        }

        if (dashboard == null) {
            Text(
                text = "Tap refresh to sync tasks",
                style = TextStyle(color = palette.mutedText, fontSize = 12.sp),
                modifier = GlanceModifier.padding(horizontal = 4.dp, vertical = 4.dp),
            )
            return@Column
        }

        val itemsList: List<WidgetEntry> = when (activeView) {
            WidgetView.TODAY -> buildList {
                dashboard.overdue.forEach { add(WidgetEntry.TaskItem(it, isOverdue = true)) }
                dashboard.today.forEach { add(WidgetEntry.TaskItem(it, isOverdue = false)) }
            }
            WidgetView.FOCUS -> emptyList()
            WidgetView.UPCOMING -> dashboard.upcoming.map { WidgetEntry.TaskItem(it, isOverdue = false) }
            WidgetView.PROJECTS -> buildList {
                dashboard.activeProjects.forEach { summary ->
                    add(WidgetEntry.ProjectHeader(summary.project.name, summary.project.openTaskCount))
                    summary.tasks.take(3).forEach { add(WidgetEntry.TaskItem(it, isOverdue = false)) }
                }
            }
            WidgetView.INBOX -> dashboard.unscheduled
                .filter { it.source == "todoist" }
                .map { WidgetEntry.TaskItem(it, isOverdue = false) }
        }

        if (itemsList.isEmpty()) {
            val emptyText = when (activeView) {
                WidgetView.TODAY -> "All clear today — tap + to capture"
                WidgetView.FOCUS -> "No suggestions yet"
                WidgetView.UPCOMING -> "Nothing upcoming"
                WidgetView.PROJECTS -> "No active ClickUp projects"
                WidgetView.INBOX -> "Inbox is empty"
            }
            Box(
                modifier = GlanceModifier
                    .fillMaxWidth()
                    .background(palette.rowBg)
                    .cornerRadius(12.dp)
                    .padding(horizontal = 10.dp, vertical = 8.dp)
                    .clickable(actionStartActivity(Intent(context, QuickCaptureActivity::class.java))),
            ) {
                Text(
                    text = emptyText,
                    style = TextStyle(color = palette.mutedText, fontSize = 12.sp),
                )
            }
            return@Column
        }

        LazyColumn(modifier = GlanceModifier.fillMaxSize()) {
            items(
                items = if (isUltraCompact) itemsList.take(2) else itemsList,
                itemId = { it.stableId },
            ) { entry ->
                Column(modifier = GlanceModifier.fillMaxWidth()) {
                    when (entry) {
                        is WidgetEntry.ProjectHeader -> {
                            Row(
                                modifier = GlanceModifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 4.dp, vertical = 3.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Image(
                                    provider = ImageProvider(R.drawable.ic_dot_clickup),
                                    contentDescription = "ClickUp",
                                    modifier = GlanceModifier.size(7.dp),
                                )
                                Spacer(modifier = GlanceModifier.width(5.dp))
                                Text(
                                    text = "${entry.name} (${entry.count})",
                                    style = TextStyle(
                                        color = palette.mutedText,
                                        fontSize = 11.sp,
                                        fontWeight = FontWeight.Bold,
                                    ),
                                    maxLines = 1,
                                )
                            }
                        }
                        is WidgetEntry.TaskItem -> {
                            WidgetTaskRow(
                                task = entry.task,
                                isOverdue = entry.isOverdue,
                                palette = palette,
                                compact = isUltraCompact,
                            )
                        }
                    }
                    Spacer(modifier = GlanceModifier.height(4.dp))
                }
            }
        }
    }
}

@Composable
private fun WidgetFocusView(
    dailyPlan: DailyPlanResponseDto?,
    expandedSections: Set<String>,
    palette: WidgetPalette,
) {
    val mandatory = dailyPlan?.mandatoryTasks.orEmpty()
    val tasksSection = dailyPlan?.tasksSection ?: RecommendationSectionDto(
        section = "tasks",
        primary = dailyPlan?.primaryRecommendation,
        alternatives = dailyPlan?.secondaryRecommendations.orEmpty(),
        accepted = dailyPlan?.acceptedToday.orEmpty(),
    )
    val learningSection = dailyPlan?.learningSection ?: RecommendationSectionDto(section = "learning")
    val habitsSection = dailyPlan?.habitsSection ?: RecommendationSectionDto(section = "habits")

    val hasAnyContent = mandatory.isNotEmpty() ||
        listOf(tasksSection, learningSection, habitsSection).any {
            it.primary != null || it.accepted.isNotEmpty()
        }

    if (!hasAnyContent) {
        Box(
            modifier = GlanceModifier
                .fillMaxWidth()
                .background(palette.rowBg)
                .cornerRadius(12.dp)
                .padding(10.dp)
                .clickable(actionRunCallback<RefreshPlanWidgetAction>()),
        ) {
            Text(
                text = "Tap to generate today's focus plan",
                style = TextStyle(color = palette.mutedText, fontSize = 12.sp),
            )
        }
        return
    }

    val sections = listOf(
        Triple("tasks", "TASKS", tasksSection),
        Triple("learning", "LEARNING", learningSection),
        Triple("habits", "HABITS", habitsSection),
    )

    LazyColumn(modifier = GlanceModifier.fillMaxSize()) {
        // 1. Mandatory obligations (assignments due today/overdue/tomorrow) ALWAYS first.
        if (mandatory.isNotEmpty()) {
            item(itemId = -101L) {
                Text(
                    text = "DO FIRST (${mandatory.size})",
                    style = TextStyle(
                        color = palette.overdueText,
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                    ),
                    modifier = GlanceModifier.padding(horizontal = 4.dp, vertical = 2.dp),
                )
            }
            items(mandatory.take(3), itemId = { ("mand:${it.id}").hashCode().toLong() }) { task ->
                Column(modifier = GlanceModifier.fillMaxWidth()) {
                    WidgetTaskRow(
                        task = task,
                        isOverdue = true,
                        palette = palette,
                        compact = false,
                    )
                    Spacer(modifier = GlanceModifier.height(4.dp))
                }
            }
        }

        // 2. Three strictly separate expandable sections (1 item per section by default).
        sections.forEachIndexed { idx, (key, label, sec) ->
            val isExpanded = key in expandedSections
            val altCount = sec.alternatives.size
            val chevron = if (isExpanded) "▾" else "▸"
            val countSuffix = if (altCount > 0) " (+$altCount)" else ""

            item(itemId = (-200L - idx)) {
                Row(
                    modifier = GlanceModifier
                        .fillMaxWidth()
                        .padding(horizontal = 4.dp, vertical = 3.dp)
                        .clickable(
                            actionRunCallback<ToggleFocusSectionAction>(
                                actionParametersOf(WidgetParamKeys.FocusSection to key)
                            )
                        ),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "$chevron $label$countSuffix",
                        style = TextStyle(
                            color = palette.mutedText,
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                        ),
                    )
                }
            }

            val primary = sec.primary
            if (primary != null) {
                item(itemId = ("rec:${primary.id}").hashCode().toLong()) {
                    Column(modifier = GlanceModifier.fillMaxWidth()) {
                        WidgetRecommendationCard(rec = primary, palette = palette)
                        Spacer(modifier = GlanceModifier.height(4.dp))
                    }
                }
                if (isExpanded && sec.alternatives.isNotEmpty()) {
                    items(sec.alternatives, itemId = { ("alt:${it.id}").hashCode().toLong() }) { alt ->
                        Column(modifier = GlanceModifier.fillMaxWidth()) {
                            WidgetRecommendationCard(rec = alt, palette = palette)
                            Spacer(modifier = GlanceModifier.height(4.dp))
                        }
                    }
                }
            } else if (sec.accepted.isNotEmpty()) {
                items(sec.accepted, itemId = { ("acc:${it.id}").hashCode().toLong() }) { rec ->
                    val acceptedHabitId = rec.associatedHabitId?.takeIf { it.isNotBlank() }
                    val acceptedGoalId = rec.associatedLearningGoalId?.takeIf { it.isNotBlank() }
                    Column(modifier = GlanceModifier.fillMaxWidth()) {
                        Row(
                            modifier = GlanceModifier
                                .fillMaxWidth()
                                .background(palette.rowBg)
                                .cornerRadius(10.dp)
                                .padding(horizontal = 9.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "✓ ${rec.title}",
                                style = TextStyle(
                                    color = palette.primaryText,
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.Medium,
                                ),
                                maxLines = 1,
                                modifier = GlanceModifier.defaultWeight(),
                            )
                            if (rec.section == "habits" && acceptedHabitId != null) {
                                Spacer(modifier = GlanceModifier.width(6.dp))
                                Box(
                                    modifier = GlanceModifier
                                        .background(palette.pillBg)
                                        .cornerRadius(999.dp)
                                        .padding(horizontal = 8.dp, vertical = 3.dp)
                                        .clickable(
                                            actionRunCallback<LogHabitSessionAction>(
                                                actionParametersOf(WidgetParamKeys.HabitId to acceptedHabitId)
                                            )
                                        ),
                                ) {
                                    Text(
                                        text = "Log",
                                        style = TextStyle(color = palette.primaryText, fontSize = 10.5.sp, fontWeight = FontWeight.Bold),
                                    )
                                }
                            } else if (rec.section == "learning" && acceptedGoalId != null) {
                                Spacer(modifier = GlanceModifier.width(6.dp))
                                Box(
                                    modifier = GlanceModifier
                                        .background(palette.pillBg)
                                        .cornerRadius(999.dp)
                                        .padding(horizontal = 8.dp, vertical = 3.dp)
                                        .clickable(
                                            actionRunCallback<LogLearningSessionAction>(
                                                actionParametersOf(
                                                    WidgetParamKeys.GoalId to acceptedGoalId,
                                                    WidgetParamKeys.TopicId to (rec.associatedLearningTopicId ?: ""),
                                                )
                                            )
                                        ),
                                ) {
                                    Text(
                                        text = "Log",
                                        style = TextStyle(color = palette.primaryText, fontSize = 10.5.sp, fontWeight = FontWeight.Bold),
                                    )
                                }
                            }
                        }
                        Spacer(modifier = GlanceModifier.height(4.dp))
                    }
                }
            }
        }
    }
}

@Composable
private fun WidgetRecommendationCard(
    rec: RecommendationDto,
    palette: WidgetPalette,
) {
    Column(
        modifier = GlanceModifier
            .fillMaxWidth()
            .background(palette.rowBg)
            .cornerRadius(12.dp)
            .padding(10.dp),
    ) {
        Text(
            text = rec.title,
            style = TextStyle(
                color = palette.primaryText,
                fontSize = 13.sp,
                fontWeight = FontWeight.Bold,
            ),
            maxLines = 2,
            modifier = GlanceModifier.clickable(
                actionRunCallback<OpenTaskAction>(
                    actionParametersOf(
                        WidgetParamKeys.TaskUrl to (rec.associatedTaskUrl ?: ""),
                    )
                )
            ),
        )
        Spacer(modifier = GlanceModifier.height(3.dp))
        Text(
            text = rec.reason,
            style = TextStyle(color = palette.mutedText, fontSize = 11.sp),
            maxLines = 3,
        )
        Spacer(modifier = GlanceModifier.height(7.dp))
        Row(
            modifier = GlanceModifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            val habitId = rec.associatedHabitId?.takeIf { it.isNotBlank() }
            val goalId = rec.associatedLearningGoalId?.takeIf { it.isNotBlank() }
            if (rec.section == "habits" && habitId != null) {
                Box(
                    modifier = GlanceModifier
                        .background(palette.pillBg)
                        .cornerRadius(999.dp)
                        .padding(horizontal = 10.dp, vertical = 5.dp)
                        .clickable(
                            actionRunCallback<LogHabitSessionAction>(
                                actionParametersOf(WidgetParamKeys.HabitId to habitId)
                            )
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = "Log",
                        style = TextStyle(
                            color = palette.primaryText,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold,
                        ),
                    )
                }
                Spacer(modifier = GlanceModifier.width(5.dp))
            } else if (rec.section == "learning" && goalId != null) {
                Box(
                    modifier = GlanceModifier
                        .background(palette.pillBg)
                        .cornerRadius(999.dp)
                        .padding(horizontal = 10.dp, vertical = 5.dp)
                        .clickable(
                            actionRunCallback<LogLearningSessionAction>(
                                actionParametersOf(
                                    WidgetParamKeys.GoalId to goalId,
                                    WidgetParamKeys.TopicId to (rec.associatedLearningTopicId ?: ""),
                                )
                            )
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = "Log",
                        style = TextStyle(
                            color = palette.primaryText,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold,
                        ),
                    )
                }
                Spacer(modifier = GlanceModifier.width(5.dp))
            }
            Box(
                modifier = GlanceModifier
                    .defaultWeight()
                    .background(palette.pillActiveBg)
                    .cornerRadius(999.dp)
                    .padding(vertical = 5.dp)
                    .clickable(
                        actionRunCallback<RecommendationFeedbackAction>(
                            actionParametersOf(
                                WidgetParamKeys.RecId to rec.id,
                                WidgetParamKeys.RecDecision to "yes",
                            )
                        )
                    ),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "Yes",
                    style = TextStyle(
                        color = ColorProvider(Color.White),
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                    ),
                )
            }
            Spacer(modifier = GlanceModifier.width(5.dp))
            Box(
                modifier = GlanceModifier
                    .defaultWeight()
                    .background(palette.pillBg)
                    .cornerRadius(999.dp)
                    .padding(vertical = 5.dp)
                    .clickable(
                        actionRunCallback<RecommendationFeedbackAction>(
                            actionParametersOf(
                                WidgetParamKeys.RecId to rec.id,
                                WidgetParamKeys.RecDecision to "no",
                            )
                        )
                    ),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "No",
                    style = TextStyle(
                        color = palette.primaryText,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Medium,
                    ),
                )
            }
        }
    }
}

private sealed class WidgetEntry(val stableId: Long) {
    data class TaskItem(val task: TaskDto, val isOverdue: Boolean) :
        WidgetEntry(task.id.hashCode().toLong())

    data class ProjectHeader(val name: String, val count: Int) :
        WidgetEntry(("proj:$name").hashCode().toLong())
}

@Composable
private fun WidgetViewTabs(activeView: WidgetView, palette: WidgetPalette) {
    Row(
        modifier = GlanceModifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        WidgetView.entries.forEach { view ->
            val selected = view == activeView
            Box(
                modifier = GlanceModifier
                    .defaultWeight()
                    .background(if (selected) palette.pillActiveBg else palette.pillBg)
                    .cornerRadius(999.dp)
                    .padding(vertical = 4.dp)
                    .clickable(
                        actionRunCallback<SetWidgetViewAction>(
                            actionParametersOf(WidgetParamKeys.ViewKey to view.key)
                        )
                    ),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = view.shortLabel,
                    style = TextStyle(
                        color = if (selected) ColorProvider(Color.White) else palette.mutedText,
                        fontSize = 10.5.sp,
                        fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                    ),
                    maxLines = 1,
                )
            }
            if (view != WidgetView.entries.last()) {
                Spacer(modifier = GlanceModifier.width(4.dp))
            }
        }
    }
}

@Composable
private fun WidgetHeader(
    context: Context,
    dashboard: DashboardResponseDto?,
    cachedAtIso: String?,
    pendingCount: Int,
    activeView: WidgetView,
    palette: WidgetPalette,
    isUltraCompact: Boolean,
) {
    val overdueCount = dashboard?.overdue?.size ?: 0
    val todayCount = dashboard?.today?.size ?: 0
    val syncedClock = formatSyncClock(cachedAtIso)

    val subtitle = when {
        dashboard == null -> "Focus"
        activeView == WidgetView.TODAY -> buildString {
            if (overdueCount > 0) append("$overdueCount overdue · ")
            append("$todayCount today")
            if (syncedClock != null) append(" · $syncedClock")
            if (pendingCount > 0) append(" · $pendingCount queued")
        }
        else -> buildString {
            if (syncedClock != null) append("Synced $syncedClock")
            if (pendingCount > 0) append(" · $pendingCount queued")
        }.ifBlank { "Focus" }
    }

    Row(
        modifier = GlanceModifier
            .fillMaxWidth()
            .padding(horizontal = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(
            modifier = GlanceModifier
                .defaultWeight()
                .clickable(actionStartActivity(Intent(context, MainActivity::class.java))),
        ) {
            Text(
                text = activeView.title,
                style = TextStyle(
                    color = palette.primaryText,
                    fontSize = if (isUltraCompact) 13.sp else 15.sp,
                    fontWeight = FontWeight.Bold,
                ),
                maxLines = 1,
            )
            if (!isUltraCompact && dashboard != null) {
                Text(
                    text = subtitle,
                    style = TextStyle(
                        color = if (activeView == WidgetView.TODAY && overdueCount > 0) {
                            palette.overdueText
                        } else {
                            palette.mutedText
                        },
                        fontSize = 10.5.sp,
                    ),
                    maxLines = 1,
                )
            }
        }

        Box(
            modifier = GlanceModifier
                .size(30.dp)
                .cornerRadius(15.dp)
                .clickable(
                    if (activeView == WidgetView.FOCUS) {
                        actionRunCallback<RefreshPlanWidgetAction>()
                    } else {
                        actionRunCallback<RefreshWidgetAction>()
                    }
                ),
            contentAlignment = Alignment.Center,
        ) {
            Image(
                provider = ImageProvider(R.drawable.ic_widget_refresh),
                contentDescription = "Refresh tasks",
                modifier = GlanceModifier.size(16.dp),
            )
        }

        Spacer(modifier = GlanceModifier.width(4.dp))

        Box(
            modifier = GlanceModifier
                .size(30.dp)
                .background(palette.accentBg)
                .cornerRadius(15.dp)
                .clickable(actionStartActivity(Intent(context, QuickCaptureActivity::class.java))),
            contentAlignment = Alignment.Center,
        ) {
            Image(
                provider = ImageProvider(R.drawable.ic_widget_add),
                contentDescription = "Quick capture task",
                modifier = GlanceModifier.size(17.dp),
            )
        }
    }
}

@Composable
private fun WidgetTaskRow(
    task: TaskDto,
    isOverdue: Boolean,
    palette: WidgetPalette,
    compact: Boolean,
) {
    val checkRes = when (task.priority) {
        "urgent" -> R.drawable.ic_widget_check_urgent
        "high" -> R.drawable.ic_widget_check_high
        else -> R.drawable.ic_widget_check_empty
    }
    val dotRes = if (task.source == "clickup") R.drawable.ic_dot_clickup else R.drawable.ic_dot_todoist
    val dueText = formatWidgetDue(task)
    val shortTime = formatShortTimeOnly(task)

    Row(
        modifier = GlanceModifier
            .fillMaxWidth()
            .background(palette.rowBg)
            .cornerRadius(12.dp)
            .padding(horizontal = 8.dp, vertical = if (compact) 5.dp else 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = GlanceModifier
                .size(28.dp)
                .clickable(
                    actionRunCallback<CompleteTaskAction>(
                        actionParametersOf(
                            WidgetParamKeys.TaskId to task.id,
                            WidgetParamKeys.TaskVersion to task.version,
                        )
                    )
                ),
            contentAlignment = Alignment.Center,
        ) {
            Image(
                provider = ImageProvider(checkRes),
                contentDescription = "Complete ${task.title}",
                modifier = GlanceModifier.size(18.dp),
            )
        }

        Spacer(modifier = GlanceModifier.width(4.dp))

        Column(
            modifier = GlanceModifier
                .defaultWeight()
                .clickable(
                    actionRunCallback<OpenTaskAction>(
                        actionParametersOf(
                            WidgetParamKeys.TaskUrl to (task.externalUrl ?: ""),
                        )
                    )
                ),
        ) {
            Row(
                modifier = GlanceModifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = task.title,
                    style = TextStyle(
                        color = palette.primaryText,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Medium,
                    ),
                    maxLines = 1,
                    modifier = GlanceModifier.defaultWeight(),
                )
                // Always show scheduled time badge even in compact mode.
                if (shortTime != null && compact) {
                    Spacer(modifier = GlanceModifier.width(6.dp))
                    Text(
                        text = shortTime,
                        style = TextStyle(
                            color = if (isOverdue) palette.overdueText else palette.mutedText,
                            fontSize = 10.5.sp,
                            fontWeight = FontWeight.Medium,
                        ),
                        maxLines = 1,
                    )
                }
            }
            if (!compact && (dueText != null || task.projectName != null)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Image(
                        provider = ImageProvider(dotRes),
                        contentDescription = task.source,
                        modifier = GlanceModifier.size(6.dp),
                    )
                    Spacer(modifier = GlanceModifier.width(4.dp))
                    val meta = buildList {
                        if (dueText != null) add(dueText)
                        if (!task.projectName.isNullOrBlank()) add(task.projectName)
                    }.joinToString(" · ")
                    Text(
                        text = meta,
                        style = TextStyle(
                            color = if (isOverdue) palette.overdueText else palette.mutedText,
                            fontSize = 10.5.sp,
                        ),
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

private fun formatSyncClock(iso: String?): String? {
    if (iso.isNullOrBlank()) return null
    val instant = runCatching { Instant.parse(iso) }.getOrNull() ?: return null
    return instant.atZone(ZoneId.systemDefault())
        .format(DateTimeFormatter.ofPattern("h:mm a"))
}

private fun formatShortTimeOnly(task: TaskDto): String? {
    if (!task.hasDueTime || task.dueDatetime.isNullOrBlank()) return null
    val instant = runCatching { Instant.parse(task.dueDatetime) }.getOrNull() ?: return null
    return instant.atZone(ZoneId.systemDefault())
        .format(DateTimeFormatter.ofPattern("h:mm a"))
}

private fun formatWidgetDue(task: TaskDto): String? {
    val zone = ZoneId.systemDefault()
    val today = LocalDate.now(zone)

    if (task.hasDueTime && !task.dueDatetime.isNullOrBlank()) {
        val instant = runCatching { Instant.parse(task.dueDatetime) }.getOrNull()
        if (instant != null) {
            val zdt = instant.atZone(zone)
            val timeStr = zdt.format(DateTimeFormatter.ofPattern("h:mm a"))
            val diff = ChronoUnit.DAYS.between(today, zdt.toLocalDate())
            return when (diff) {
                0L -> "Today · $timeStr"
                1L -> "Tomorrow · $timeStr"
                -1L -> "Yesterday · $timeStr"
                else -> "${zdt.format(DateTimeFormatter.ofPattern("MMM d"))} · $timeStr"
            }
        }
    }

    val rawDate = task.dueDate ?: return null
    val parsed = runCatching { LocalDate.parse(rawDate) }.getOrNull() ?: return rawDate
    val diff = ChronoUnit.DAYS.between(today, parsed)
    return when {
        diff == 0L -> "Today"
        diff == 1L -> "Tomorrow"
        diff == -1L -> "Yesterday"
        diff < -1L -> "${-diff}d ago"
        else -> parsed.format(DateTimeFormatter.ofPattern("MMM d"))
    }
}
