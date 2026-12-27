package com.focus.assistant.widget

import android.content.Context
import android.content.Intent
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.GlanceTheme
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.LocalSize
import androidx.glance.action.actionParametersOf
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.SizeMode
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.lazy.LazyColumn
import androidx.glance.appwidget.lazy.items
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.updateAll
import androidx.glance.background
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
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import com.focus.assistant.FocusApplication
import com.focus.assistant.R
import com.focus.assistant.data.model.TaskDto
import com.focus.assistant.data.model.WidgetStyle
import com.focus.assistant.data.repo.DashboardSnapshot
import com.focus.assistant.ui.MainActivity
import com.focus.assistant.ui.QuickCaptureActivity
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit

/**
 * Niagara-Launcher-first Jetpack Glance widget:
 * - Zero heavy outer padding (fits cleanly in Niagara's center column)
 * - Transparent wallpaper-blend default (switchable in Settings)
 * - SizeMode.Exact adapts gracefully from compact peek (1-2 rows) to tall agenda
 * - Direct one-tap Complete, Refresh, Open-in-source, and floating '+' Quick Capture
 */
class FocusGlanceWidget : GlanceAppWidget() {

    override val sizeMode: SizeMode = SizeMode.Exact

    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val app = context.applicationContext as FocusApplication
        val settings = app.preferences.current()
        val snapshot = app.repository.getCachedSnapshot()

        provideContent {
            GlanceTheme {
                WidgetContent(
                    context = context,
                    snapshot = snapshot,
                    style = settings.widgetStyle,
                    isConfigured = settings.isConfigured,
                )
            }
        }
    }

    companion object {
        suspend fun updateAllWidgets(context: Context) {
            FocusGlanceWidget().updateAll(context)
        }
    }
}

private data class WidgetPalette(
    val bg: ColorProvider,
    val rowBg: ColorProvider,
    val primaryText: ColorProvider,
    val mutedText: ColorProvider,
    val overdueText: ColorProvider,
    val accentBg: ColorProvider,
)

@Composable
private fun paletteFor(style: WidgetStyle): WidgetPalette = when (style) {
    WidgetStyle.TRANSPARENT -> WidgetPalette(
        bg = ColorProvider(Color(0x00000000)),
        rowBg = ColorProvider(Color(0x280F1117)),
        primaryText = ColorProvider(Color(0xFFF8FAFC)),
        mutedText = ColorProvider(Color(0xCCE2E8F0)),
        overdueText = ColorProvider(Color(0xFFFCA5A5)),
        accentBg = ColorProvider(Color(0xCC6366F1)),
    )
    WidgetStyle.FROSTED_DARK -> WidgetPalette(
        bg = ColorProvider(Color(0x8A0F1117)),
        rowBg = ColorProvider(Color(0x3DFFFFFF)),
        primaryText = ColorProvider(Color(0xFFF8FAFC)),
        mutedText = ColorProvider(Color(0xBFE2E8F0)),
        overdueText = ColorProvider(Color(0xFFFCA5A5)),
        accentBg = ColorProvider(Color(0xEE6366F1)),
    )
    WidgetStyle.SOLID_DARK -> WidgetPalette(
        bg = ColorProvider(Color(0xFF0F1117)),
        rowBg = ColorProvider(Color(0xFF171A23)),
        primaryText = ColorProvider(Color(0xFFEEF1F6)),
        mutedText = ColorProvider(Color(0xFF94A3B8)),
        overdueText = ColorProvider(Color(0xFFFCA5A5)),
        accentBg = ColorProvider(Color(0xFF6366F1)),
    )
    WidgetStyle.MATERIAL_YOU -> WidgetPalette(
        bg = GlanceTheme.colors.widgetBackground,
        rowBg = GlanceTheme.colors.surfaceVariant,
        primaryText = GlanceTheme.colors.onSurface,
        mutedText = GlanceTheme.colors.onSurfaceVariant,
        overdueText = GlanceTheme.colors.error,
        accentBg = GlanceTheme.colors.primary,
    )
}

@Composable
private fun WidgetContent(
    context: Context,
    snapshot: DashboardSnapshot,
    style: WidgetStyle,
    isConfigured: Boolean,
) {
    val size = LocalSize.current
    val isUltraCompact = size.height < 130.dp
    val palette = paletteFor(style)

    // Keep outer root padding minimal so Niagara Launcher doesn't double-pad the widget.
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
            snapshot = snapshot,
            palette = palette,
            isUltraCompact = isUltraCompact,
        )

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

        val data = snapshot.data
        if (data == null) {
            Text(
                text = snapshot.lastError ?: "Tap refresh to sync tasks",
                style = TextStyle(color = palette.mutedText, fontSize = 12.sp),
                modifier = GlanceModifier.padding(horizontal = 4.dp, vertical = 4.dp),
            )
            return@Column
        }

        val combined = buildList {
            data.overdue.forEach { add(WidgetRowItem(it, isOverdue = true)) }
            data.today.forEach { add(WidgetRowItem(it, isOverdue = false)) }
            if (size.height >= 240.dp) {
                data.upcoming.take(4).forEach { add(WidgetRowItem(it, isOverdue = false)) }
            }
        }

        if (combined.isEmpty()) {
            Box(
                modifier = GlanceModifier
                    .fillMaxWidth()
                    .background(palette.rowBg)
                    .cornerRadius(12.dp)
                    .padding(horizontal = 10.dp, vertical = 8.dp)
                    .clickable(actionStartActivity(Intent(context, QuickCaptureActivity::class.java))),
            ) {
                Text(
                    text = "All clear today — tap + to capture",
                    style = TextStyle(color = palette.mutedText, fontSize = 12.sp),
                )
            }
            return@Column
        }

        // Scrollable LazyColumn works seamlessly on Android 12+ and fits Niagara's clean column.
        LazyColumn(modifier = GlanceModifier.fillMaxSize()) {
            items(
                items = if (isUltraCompact) combined.take(2) else combined,
                itemId = { it.task.id.hashCode().toLong() },
            ) { item ->
                Column(modifier = GlanceModifier.fillMaxWidth()) {
                    WidgetTaskRow(item = item, palette = palette, compact = isUltraCompact)
                    Spacer(modifier = GlanceModifier.height(4.dp))
                }
            }
        }
    }
}

private data class WidgetRowItem(val task: TaskDto, val isOverdue: Boolean)

@Composable
private fun WidgetHeader(
    context: Context,
    snapshot: DashboardSnapshot,
    palette: WidgetPalette,
    isUltraCompact: Boolean,
) {
    val overdueCount = snapshot.data?.overdue?.size ?: 0
    val todayCount = snapshot.data?.today?.size ?: 0
    val summary = when {
        overdueCount > 0 -> "$overdueCount overdue · $todayCount today"
        snapshot.data != null -> "$todayCount today"
        else -> "Focus"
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
                text = if (isUltraCompact) summary else "Today",
                style = TextStyle(
                    color = palette.primaryText,
                    fontSize = if (isUltraCompact) 13.sp else 15.sp,
                    fontWeight = FontWeight.Bold,
                ),
                maxLines = 1,
            )
            if (!isUltraCompact && snapshot.data != null) {
                val pendingSuffix = if (snapshot.pendingCount > 0) " · ${snapshot.pendingCount} queued" else ""
                Text(
                    text = summary + pendingSuffix,
                    style = TextStyle(
                        color = if (overdueCount > 0) palette.overdueText else palette.mutedText,
                        fontSize = 11.sp,
                    ),
                    maxLines = 1,
                )
            }
        }

        // Refresh button
        Box(
            modifier = GlanceModifier
                .size(30.dp)
                .cornerRadius(15.dp)
                .clickable(actionRunCallback<RefreshWidgetAction>()),
            contentAlignment = Alignment.Center,
        ) {
            Image(
                provider = ImageProvider(R.drawable.ic_widget_refresh),
                contentDescription = "Refresh tasks",
                modifier = GlanceModifier.size(16.dp),
            )
        }

        Spacer(modifier = GlanceModifier.width(4.dp))

        // Floating Quick Capture '+' button (opens compact overlay right over Niagara!)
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
    item: WidgetRowItem,
    palette: WidgetPalette,
    compact: Boolean,
) {
    val task = item.task
    val checkRes = when (task.priority) {
        "urgent" -> R.drawable.ic_widget_check_urgent
        "high" -> R.drawable.ic_widget_check_high
        else -> R.drawable.ic_widget_check_empty
    }
    val dotRes = if (task.source == "clickup") R.drawable.ic_dot_clickup else R.drawable.ic_dot_todoist
    val dueText = formatWidgetDue(task)

    Row(
        modifier = GlanceModifier
            .fillMaxWidth()
            .background(palette.rowBg)
            .cornerRadius(12.dp)
            .padding(horizontal = 8.dp, vertical = if (compact) 5.dp else 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        // One-tap Complete circle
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

        // Task body — tapping opens original Todoist/ClickUp task URL directly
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
            Text(
                text = task.title,
                style = TextStyle(
                    color = palette.primaryText,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Medium,
                ),
                maxLines = 1,
            )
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
                            color = if (item.isOverdue) palette.overdueText else palette.mutedText,
                            fontSize = 10.5.sp,
                        ),
                        maxLines = 1,
                    )
                }
            }
        }
    }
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
