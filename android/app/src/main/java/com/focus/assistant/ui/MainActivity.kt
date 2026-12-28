package com.focus.assistant.ui

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.RadioButtonUnchecked
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.focus.assistant.FocusApplication
import com.focus.assistant.data.model.DailyPlanResponseDto
import com.focus.assistant.data.model.RecommendationDto
import com.focus.assistant.data.model.RecommendationSectionDto
import com.focus.assistant.data.model.TaskDto
import com.focus.assistant.data.model.WidgetStyle
import com.focus.assistant.data.model.WidgetView
import com.focus.assistant.data.prefs.FocusSettings
import com.focus.assistant.data.repo.ActionOutcome
import com.focus.assistant.data.repo.DashboardSnapshot
import com.focus.assistant.ui.theme.ClickUpViolet
import com.focus.assistant.ui.theme.FocusAccent
import com.focus.assistant.ui.theme.FocusBg
import com.focus.assistant.ui.theme.FocusMuted
import com.focus.assistant.ui.theme.FocusOverdue
import com.focus.assistant.ui.theme.FocusSurface
import com.focus.assistant.ui.theme.FocusSurfaceAlt
import com.focus.assistant.ui.theme.FocusText
import com.focus.assistant.ui.theme.FocusTheme
import com.focus.assistant.ui.theme.TodoistRed
import com.focus.assistant.widget.FocusGlanceWidget
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit

class MainActivity : ComponentActivity() {
    private val notifPermissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) {}

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        val app = application as FocusApplication

        setContent {
            FocusTheme {
                val settings by app.preferences.settingsFlow.collectAsState(initial = FocusSettings())
                var snapshot by remember { mutableStateOf(DashboardSnapshot(null, null, 0)) }
                var dailyPlan by remember { mutableStateOf<DailyPlanResponseDto?>(null) }
                var activeView by remember { mutableStateOf(WidgetView.TODAY) }
                var refreshing by remember { mutableStateOf(false) }
                var showSettings by remember { mutableStateOf(false) }
                val scope = rememberCoroutineScope()

                suspend fun reload(triggerSync: Boolean) {
                    refreshing = true
                    snapshot = app.repository.refreshDashboard(triggerUpstreamSync = triggerSync)
                    dailyPlan = app.repository.getCachedPlan()
                    refreshing = false
                }

                LaunchedEffect(Unit) {
                    val saved = app.preferences.current()
                    activeView = saved.widgetView
                    snapshot = app.repository.getCachedSnapshot()
                    dailyPlan = app.repository.getCachedPlan()
                    if (saved.isConfigured) {
                        reload(triggerSync = false)
                    } else {
                        showSettings = true
                    }
                }

                MainScreen(
                    settings = settings,
                    snapshot = snapshot,
                    dailyPlan = dailyPlan,
                    activeView = activeView,
                    refreshing = refreshing,
                    onSelectView = { view ->
                        activeView = view
                        scope.launch {
                            app.preferences.update(widgetView = view)
                            FocusGlanceWidget.updateAllWidgets(this@MainActivity)
                        }
                    },
                    onRefresh = {
                        scope.launch {
                            if (activeView == WidgetView.FOCUS) {
                                refreshing = true
                                dailyPlan = app.repository.refreshPlan(force = true)
                                refreshing = false
                            } else {
                                reload(triggerSync = true)
                            }
                        }
                    },
                    onRecommendationFeedback = { recId, decision ->
                        scope.launch {
                            val outcome = app.repository.submitRecommendationFeedback(recId, decision)
                            dailyPlan = app.repository.getCachedPlan()
                            val msg = when (outcome) {
                                is ActionOutcome.Success -> outcome.message
                                is ActionOutcome.Error -> outcome.message
                                else -> null
                            }
                            if (!msg.isNullOrBlank()) {
                                Toast.makeText(this@MainActivity, msg, Toast.LENGTH_SHORT).show()
                            }
                        }
                    },
                    onLogHabitSession = { habitId ->
                        scope.launch {
                            val outcome = app.repository.logHabitSession(habitId)
                            dailyPlan = app.repository.getCachedPlan()
                            val msg = when (outcome) {
                                is ActionOutcome.Success -> outcome.message
                                is ActionOutcome.Error -> outcome.message
                                else -> null
                            }
                            if (!msg.isNullOrBlank()) {
                                Toast.makeText(this@MainActivity, msg, Toast.LENGTH_SHORT).show()
                            }
                        }
                    },
                    onLogLearningSession = { goalId, topicId ->
                        scope.launch {
                            val outcome = app.repository.logLearningSession(goalId, topicId)
                            dailyPlan = app.repository.getCachedPlan()
                            val msg = when (outcome) {
                                is ActionOutcome.Success -> outcome.message
                                is ActionOutcome.Error -> outcome.message
                                else -> null
                            }
                            if (!msg.isNullOrBlank()) {
                                Toast.makeText(this@MainActivity, msg, Toast.LENGTH_SHORT).show()
                            }
                        }
                    },
                    onOpenSettings = { showSettings = true },
                    onQuickCapture = {
                        startActivity(Intent(this, QuickCaptureActivity::class.java))
                    },
                    onComplete = { task ->
                        scope.launch {
                            val outcome = app.repository.completeTask(task.id, task.version)
                            snapshot = app.repository.getCachedSnapshot()
                            val msg = when (outcome) {
                                is ActionOutcome.Success -> outcome.message
                                is ActionOutcome.QueuedOffline -> outcome.message
                                is ActionOutcome.Conflict -> outcome.message
                                is ActionOutcome.Error -> outcome.message
                            }
                            if (!msg.isNullOrBlank()) {
                                Toast.makeText(this@MainActivity, msg, Toast.LENGTH_SHORT).show()
                            }
                        }
                    },
                    onOpenTask = { task ->
                        val url = task.externalUrl
                        if (!url.isNullOrBlank()) {
                            runCatching {
                                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                            }
                        }
                    },
                )

                if (showSettings) {
                    SettingsDialog(
                        current = settings,
                        onDismiss = { showSettings = false },
                        onSave = { url, token, style, notifications ->
                            scope.launch {
                                app.preferences.update(
                                    apiBaseUrl = url,
                                    bearerToken = token,
                                    widgetStyle = style,
                                    notificationsEnabled = notifications,
                                )
                                FocusGlanceWidget.updateAllWidgets(this@MainActivity)
                                showSettings = false
                                reload(triggerSync = true)
                            }
                        },
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun MainScreen(
    settings: FocusSettings,
    snapshot: DashboardSnapshot,
    dailyPlan: DailyPlanResponseDto?,
    activeView: WidgetView,
    refreshing: Boolean,
    onSelectView: (WidgetView) -> Unit,
    onRefresh: () -> Unit,
    onRecommendationFeedback: (String, String) -> Unit,
    onLogHabitSession: (String) -> Unit,
    onLogLearningSession: (String, String?) -> Unit,
    onOpenSettings: () -> Unit,
    onQuickCapture: () -> Unit,
    onComplete: (TaskDto) -> Unit,
    onOpenTask: (TaskDto) -> Unit,
) {
    val syncedClock = remember(snapshot.cachedAtIso) { formatClock(snapshot.cachedAtIso) }

    Scaffold(
        containerColor = FocusBg,
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text("Focus", fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
                        val sub = when {
                            refreshing -> "Syncing…"
                            snapshot.pendingCount > 0 -> "${snapshot.pendingCount} offline queued"
                            snapshot.lastError != null -> "Offline · cached ${syncedClock ?: ""}".trim()
                            syncedClock != null -> "Synced $syncedClock"
                            else -> "Todoist + ClickUp"
                        }
                        Text(sub, fontSize = 11.sp, color = FocusMuted)
                    }
                },
                actions = {
                    IconButton(onClick = onRefresh, enabled = !refreshing) {
                        Icon(Icons.Default.Refresh, contentDescription = "Sync")
                    }
                    IconButton(onClick = onOpenSettings) {
                        Icon(Icons.Default.Settings, contentDescription = "Settings")
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = FocusSurface,
                    titleContentColor = FocusText,
                    actionIconContentColor = FocusText,
                ),
            )
        },
        floatingActionButton = {
            FloatingActionButton(
                onClick = onQuickCapture,
                containerColor = FocusAccent,
                contentColor = Color.White,
            ) {
                Icon(Icons.Default.Add, contentDescription = "Quick capture")
            }
        },
    ) { padding ->
        val data = snapshot.data
        if (!settings.isConfigured || data == null) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(padding)
                    .padding(24.dp),
                contentAlignment = Alignment.Center,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        text = if (!settings.isConfigured) {
                            "Connect your Focus backend"
                        } else {
                            snapshot.lastError ?: "No synced tasks yet."
                        },
                        color = FocusText,
                        fontWeight = FontWeight.Medium,
                    )
                    Spacer(Modifier.height(10.dp))
                    Button(onClick = if (!settings.isConfigured) onOpenSettings else onRefresh) {
                        Text(if (!settings.isConfigured) "Open Settings" else "Sync Now")
                    }
                }
            }
            return@Scaffold
        }

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
        ) {
            // Switchable view tabs mirroring the Niagara widget
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(FocusSurface)
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 12.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                WidgetView.entries.forEach { view ->
                    FilterChip(
                        selected = view == activeView,
                        onClick = { onSelectView(view) },
                        label = { Text(view.shortLabel, fontSize = 12.sp) },
                    )
                }
            }

            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(14.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                when (activeView) {
                    WidgetView.TODAY -> {
                        if (data.overdue.isNotEmpty()) {
                            item { SectionHeader("Overdue", data.overdue.size, FocusOverdue) }
                            items(data.overdue, key = { it.id }) { task ->
                                TaskCard(task, isOverdue = true, onComplete = onComplete, onOpen = onOpenTask)
                            }
                            item { Spacer(Modifier.height(6.dp)) }
                        }
                        item { SectionHeader("Today", data.today.size, FocusMuted) }
                        if (data.today.isEmpty()) {
                            item {
                                Text("All clear for today.", color = FocusMuted, fontSize = 13.sp, modifier = Modifier.padding(horizontal = 4.dp))
                            }
                        } else {
                            items(data.today, key = { it.id }) { task ->
                                TaskCard(task, isOverdue = false, onComplete = onComplete, onOpen = onOpenTask)
                            }
                        }
                    }

                    WidgetView.FOCUS -> {
                        val mandatory = dailyPlan?.mandatoryTasks.orEmpty()
                        if (mandatory.isNotEmpty()) {
                            item { SectionHeader("Do First · Obligations", mandatory.size, FocusOverdue) }
                            items(mandatory, key = { "mand:${it.id}" }) { task ->
                                TaskCard(task, isOverdue = true, onComplete = onComplete, onOpen = onOpenTask)
                            }
                            item { Spacer(Modifier.height(6.dp)) }
                        }

                        val tasksSec = dailyPlan?.tasksSection ?: RecommendationSectionDto(
                            section = "tasks",
                            primary = dailyPlan?.primaryRecommendation,
                            alternatives = dailyPlan?.secondaryRecommendations.orEmpty(),
                            accepted = dailyPlan?.acceptedToday.orEmpty(),
                        )
                        val learningSec = dailyPlan?.learningSection ?: RecommendationSectionDto(section = "learning")
                        val habitsSec = dailyPlan?.habitsSection ?: RecommendationSectionDto(section = "habits")

                        val pools = listOf(
                            Triple("tasks", "Tasks", tasksSec),
                            Triple("learning", "Learning", learningSec),
                            Triple("habits", "Habits", habitsSec),
                        )

                        items(pools, key = { "pool:${it.first}" }) { (_, label, sec) ->
                            var expanded by remember(sec.section) { mutableStateOf(false) }
                            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable { expanded = !expanded }
                                        .padding(horizontal = 2.dp, vertical = 2.dp),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                ) {
                                    val chevron = if (expanded) "▾" else "▸"
                                    val extra = if (sec.alternatives.isNotEmpty()) " (+${sec.alternatives.size})" else ""
                                    Text(
                                        "$chevron ${label.uppercase()}$extra",
                                        color = FocusMuted,
                                        fontSize = 11.sp,
                                        fontWeight = FontWeight.Bold,
                                    )
                                    if (sec.source == "llm") {
                                        Text("AI", color = FocusAccent, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                                    }
                                }

                                if (sec.primary != null) {
                                    val shown = if (expanded) listOf(sec.primary) + sec.alternatives else listOf(sec.primary)
                                    shown.forEach { rec ->
                                        RecommendationCard(
                                            rec = rec,
                                            onFeedback = onRecommendationFeedback,
                                            onLogHabit = onLogHabitSession,
                                            onLogLearning = onLogLearningSession,
                                            onOpenUrl = { url ->
                                                if (!url.isNullOrBlank()) {
                                                    runCatching {
                                                        onOpenTask(
                                                            TaskDto(
                                                                id = "",
                                                                source = rec.associatedTaskSource ?: "clickup",
                                                                externalId = "",
                                                                title = rec.title,
                                                                externalUrl = url,
                                                                lastSyncedAt = "",
                                                                updatedAt = "",
                                                                version = 1,
                                                            )
                                                        )
                                                    }
                                                }
                                            },
                                        )
                                    }
                                } else if (sec.accepted.isNotEmpty()) {
                                    sec.accepted.forEach { rec ->
                                        Surface(
                                            shape = RoundedCornerShape(12.dp),
                                            color = FocusSurfaceAlt,
                                            modifier = Modifier.fillMaxWidth(),
                                        ) {
                                            Row(
                                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                                                verticalAlignment = Alignment.CenterVertically,
                                            ) {
                                                Text(
                                                    text = "✓ ${rec.title}",
                                                    color = FocusText,
                                                    fontSize = 13.sp,
                                                    modifier = Modifier.weight(1f),
                                                )
                                                val habitId = rec.associatedHabitId?.takeIf { it.isNotBlank() }
                                                val goalId = rec.associatedLearningGoalId?.takeIf { it.isNotBlank() }
                                                if (rec.section == "habits" && habitId != null) {
                                                    TextButton(onClick = { onLogHabitSession(habitId) }) {
                                                        Text("Log")
                                                    }
                                                } else if (rec.section == "learning" && goalId != null) {
                                                    TextButton(onClick = { onLogLearningSession(goalId, rec.associatedLearningTopicId) }) {
                                                        Text("Log")
                                                    }
                                                }
                                            }
                                        }
                                    }
                                } else {
                                    Surface(
                                        shape = RoundedCornerShape(12.dp),
                                        color = FocusSurface,
                                        modifier = Modifier.fillMaxWidth().clickable { onRefresh() },
                                    ) {
                                        Text(
                                            text = sec.emptyReason ?: "No suggestion right now.",
                                            color = FocusMuted,
                                            fontSize = 12.sp,
                                            modifier = Modifier.padding(12.dp),
                                        )
                                    }
                                }
                            }
                            Spacer(Modifier.height(4.dp))
                        }
                    }

                    WidgetView.UPCOMING -> {
                        item { SectionHeader("Upcoming", data.upcoming.size, FocusMuted) }
                        if (data.upcoming.isEmpty()) {
                            item {
                                Text("Nothing upcoming.", color = FocusMuted, fontSize = 13.sp, modifier = Modifier.padding(horizontal = 4.dp))
                            }
                        } else {
                            items(data.upcoming, key = { it.id }) { task ->
                                TaskCard(task, isOverdue = false, onComplete = onComplete, onOpen = onOpenTask)
                            }
                        }
                    }

                    WidgetView.PROJECTS -> {
                        item { SectionHeader("ClickUp Projects", data.activeProjects.size, FocusMuted) }
                        if (data.activeProjects.isEmpty()) {
                            item {
                                Text("No active ClickUp projects synced.", color = FocusMuted, fontSize = 13.sp, modifier = Modifier.padding(horizontal = 4.dp))
                            }
                        } else {
                            items(data.activeProjects, key = { it.project.id }) { summary ->
                                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Surface(
                                        shape = RoundedCornerShape(12.dp),
                                        color = FocusSurfaceAlt,
                                        modifier = Modifier.fillMaxWidth(),
                                    ) {
                                        Row(
                                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp),
                                            verticalAlignment = Alignment.CenterVertically,
                                        ) {
                                            Box(
                                                Modifier
                                                    .size(8.dp)
                                                    .background(ClickUpViolet, CircleShape)
                                            )
                                            Spacer(Modifier.width(8.dp))
                                            Column(Modifier.weight(1f)) {
                                                Text(summary.project.name, color = FocusText, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                                                summary.project.parentName?.let {
                                                    Text(it, color = FocusMuted, fontSize = 11.sp)
                                                }
                                            }
                                            Text("${summary.project.openTaskCount}", color = FocusMuted, fontSize = 12.sp)
                                        }
                                    }
                                    summary.tasks.forEach { task ->
                                        TaskCard(task, isOverdue = false, onComplete = onComplete, onOpen = onOpenTask)
                                    }
                                }
                            }
                        }
                    }

                    WidgetView.INBOX -> {
                        val inbox = data.unscheduled.filter { it.source == "todoist" }
                        item { SectionHeader("Inbox / No Date", inbox.size, FocusMuted) }
                        if (inbox.isEmpty()) {
                            item {
                                Text("Inbox is empty.", color = FocusMuted, fontSize = 13.sp, modifier = Modifier.padding(horizontal = 4.dp))
                            }
                        } else {
                            items(inbox, key = { it.id }) { task ->
                                TaskCard(task, isOverdue = false, onComplete = onComplete, onOpen = onOpenTask)
                            }
                        }
                    }
                }

                item { Spacer(Modifier.height(72.dp)) }
            }
        }
    }
}

@Composable
private fun RecommendationCard(
    rec: RecommendationDto,
    onFeedback: (String, String) -> Unit,
    onLogHabit: (String) -> Unit,
    onLogLearning: (String, String?) -> Unit,
    onOpenUrl: (String?) -> Unit,
) {
    Surface(
        shape = RoundedCornerShape(12.dp),
        color = FocusSurface,
        modifier = Modifier
            .fillMaxWidth()
            .clickable { if (!rec.associatedTaskUrl.isNullOrBlank()) onOpenUrl(rec.associatedTaskUrl) },
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Text(rec.title, color = FocusText, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(4.dp))
            Text(rec.reason, color = FocusMuted, fontSize = 12.5.sp)
            val goalName = rec.associatedLearningGoalName
            val docUsed = rec.projectDocUsed
            val effort = rec.estimatedEffort
            val meta = buildList {
                if (!goalName.isNullOrBlank()) add(goalName)
                if (!docUsed.isNullOrBlank()) add("Doc: $docUsed")
                if (!effort.isNullOrBlank()) add(effort)
            }.joinToString(" · ")
            if (meta.isNotBlank()) {
                Spacer(Modifier.height(4.dp))
                Text(meta, color = FocusMuted, fontSize = 11.sp)
            }
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val habitId = rec.associatedHabitId?.takeIf { it.isNotBlank() }
                val goalId = rec.associatedLearningGoalId?.takeIf { it.isNotBlank() }
                if (rec.section == "habits" && habitId != null) {
                    TextButton(onClick = { onLogHabit(habitId) }) {
                        Text("Log", color = FocusText)
                    }
                } else if (rec.section == "learning" && goalId != null) {
                    TextButton(onClick = { onLogLearning(goalId, rec.associatedLearningTopicId) }) {
                        Text("Log", color = FocusText)
                    }
                }
                Button(onClick = { onFeedback(rec.id, "yes") }) {
                    Text("Yes")
                }
                TextButton(onClick = { onFeedback(rec.id, "no") }) {
                    Text("No", color = FocusMuted)
                }
            }
        }
    }
}

@Composable
private fun SectionHeader(title: String, count: Int, color: Color) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 2.dp, vertical = 2.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(title.uppercase(), color = color, fontSize = 11.sp, fontWeight = FontWeight.Bold)
        Text("$count", color = FocusMuted, fontSize = 11.sp)
    }
}

@Composable
private fun TaskCard(
    task: TaskDto,
    isOverdue: Boolean,
    onComplete: (TaskDto) -> Unit,
    onOpen: (TaskDto) -> Unit,
) {
    val dotColor = if (task.source == "clickup") ClickUpViolet else TodoistRed
    val dueText = formatTaskDueDateOnly(task)
    val timeOnly = formatTimeOnly(task)

    Surface(
        shape = RoundedCornerShape(12.dp),
        color = FocusSurface,
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onOpen(task) },
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(
                onClick = { onComplete(task) },
                modifier = Modifier.size(32.dp),
            ) {
                Icon(
                    imageVector = Icons.Default.RadioButtonUnchecked,
                    contentDescription = "Complete ${task.title}",
                    tint = when (task.priority) {
                        "urgent" -> Color(0xFFEF4444)
                        "high" -> Color(0xFFF59E0B)
                        else -> FocusMuted
                    },
                    modifier = Modifier.size(20.dp),
                )
            }
            Spacer(Modifier.width(4.dp))
            Column(Modifier.weight(1f)) {
                Text(task.title, color = FocusText, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Box(Modifier.size(7.dp).background(dotColor, CircleShape))
                    val meta = buildList {
                        add(if (task.source == "clickup") "ClickUp" else "Todoist")
                        if (dueText != null) add(dueText)
                        if (!task.projectName.isNullOrBlank()) add(task.projectName)
                    }.joinToString(" · ")
                    Text(
                        text = meta,
                        color = if (isOverdue) FocusOverdue else FocusMuted,
                        fontSize = 11.sp,
                    )
                }
            }
            if (timeOnly != null) {
                Spacer(Modifier.width(8.dp))
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = FocusSurfaceAlt,
                ) {
                    Text(
                        text = timeOnly,
                        color = if (isOverdue) FocusOverdue else FocusText,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.padding(horizontal = 7.dp, vertical = 3.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun SettingsDialog(
    current: FocusSettings,
    onDismiss: () -> Unit,
    onSave: (String, String, WidgetStyle, Boolean) -> Unit,
) {
    var url by remember(current) { mutableStateOf(current.apiBaseUrl) }
    var token by remember(current) { mutableStateOf(current.bearerToken) }
    var style by remember(current) { mutableStateOf(current.widgetStyle) }
    var notifications by remember(current) { mutableStateOf(current.notificationsEnabled) }

    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = FocusSurface,
        title = { Text("Focus Settings", color = FocusText) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(
                    value = url,
                    onValueChange = { url = it },
                    label = { Text("Backend URL") },
                    placeholder = { Text("https://focus.yourdomain or http://100.x.x.x:8000") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = token,
                    onValueChange = { token = it },
                    label = { Text("Device Bearer Token") },
                    visualTransformation = PasswordVisualTransformation(),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Text("Niagara Widget Style", color = FocusMuted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                WidgetStyle.entries.forEach { option ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { style = option },
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        RadioButton(selected = style == option, onClick = { style = option })
                        Text(option.label, color = FocusText, fontSize = 13.sp)
                    }
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text("Overdue & priority notifications", color = FocusText, fontSize = 13.sp)
                    Switch(checked = notifications, onCheckedChange = { notifications = it })
                }
            }
        },
        confirmButton = {
            Button(onClick = { onSave(url, token, style, notifications) }) {
                Text("Save")
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text("Cancel")
            }
        },
    )
}

private fun formatClock(iso: String?): String? {
    if (iso.isNullOrBlank()) return null
    val instant = runCatching { Instant.parse(iso) }.getOrNull() ?: return null
    return instant.atZone(ZoneId.systemDefault())
        .format(DateTimeFormatter.ofPattern("h:mm a"))
}

private fun formatTimeOnly(task: TaskDto): String? {
    if (!task.hasDueTime || task.dueDatetime.isNullOrBlank()) return null
    val instant = runCatching { Instant.parse(task.dueDatetime) }.getOrNull() ?: return null
    return instant.atZone(ZoneId.systemDefault())
        .format(DateTimeFormatter.ofPattern("h:mm a"))
}

private fun formatTaskDueDateOnly(task: TaskDto): String? {
    val zone = ZoneId.systemDefault()
    val today = LocalDate.now(zone)

    val targetDate = if (task.hasDueTime && !task.dueDatetime.isNullOrBlank()) {
        runCatching { Instant.parse(task.dueDatetime).atZone(zone).toLocalDate() }.getOrNull()
    } else {
        task.dueDate?.let { runCatching { LocalDate.parse(it) }.getOrNull() }
    } ?: return task.dueDate

    val diff = ChronoUnit.DAYS.between(today, targetDate)
    return when {
        diff == 0L -> "Today"
        diff == 1L -> "Tomorrow"
        diff == -1L -> "Yesterday"
        diff < -1L -> "${-diff}d ago"
        else -> targetDate.format(DateTimeFormatter.ofPattern("MMM d"))
    }
}
