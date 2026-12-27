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
import androidx.compose.foundation.layout.Arrangement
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
import com.focus.assistant.data.model.TaskDto
import com.focus.assistant.data.model.WidgetStyle
import com.focus.assistant.data.prefs.FocusSettings
import com.focus.assistant.data.repo.ActionOutcome
import com.focus.assistant.data.repo.DashboardSnapshot
import com.focus.assistant.ui.theme.ClickUpViolet
import com.focus.assistant.ui.theme.FocusAccent
import com.focus.assistant.ui.theme.FocusBg
import com.focus.assistant.ui.theme.FocusMuted
import com.focus.assistant.ui.theme.FocusOverdue
import com.focus.assistant.ui.theme.FocusSurface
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
                var refreshing by remember { mutableStateOf(false) }
                var showSettings by remember { mutableStateOf(false) }
                val scope = rememberCoroutineScope()

                suspend fun reload(triggerSync: Boolean) {
                    refreshing = true
                    snapshot = app.repository.refreshDashboard(triggerUpstreamSync = triggerSync)
                    refreshing = false
                }

                LaunchedEffect(Unit) {
                    snapshot = app.repository.getCachedSnapshot()
                    if (app.preferences.current().isConfigured) {
                        reload(triggerSync = false)
                    } else {
                        showSettings = true
                    }
                }

                MainScreen(
                    settings = settings,
                    snapshot = snapshot,
                    refreshing = refreshing,
                    onRefresh = { scope.launch { reload(triggerSync = true) } },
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
    refreshing: Boolean,
    onRefresh: () -> Unit,
    onOpenSettings: () -> Unit,
    onQuickCapture: () -> Unit,
    onComplete: (TaskDto) -> Unit,
    onOpenTask: (TaskDto) -> Unit,
) {
    Scaffold(
        containerColor = FocusBg,
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text("Focus", fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
                        val sub = when {
                            refreshing -> "Syncing…"
                            snapshot.pendingCount > 0 -> "${snapshot.pendingCount} offline action(s) queued"
                            snapshot.lastError != null -> "Offline · showing cache"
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

        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
            contentPadding = PaddingValues(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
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

            item { Spacer(Modifier.height(6.dp)) }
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

            val inbox = data.unscheduled.filter { it.source == "todoist" }
            if (inbox.isNotEmpty()) {
                item { Spacer(Modifier.height(6.dp)) }
                item { SectionHeader("Inbox / No Date", inbox.size, FocusMuted) }
                items(inbox, key = { it.id }) { task ->
                    TaskCard(task, isOverdue = false, onComplete = onComplete, onOpen = onOpenTask)
                }
            }

            if (data.activeProjects.isNotEmpty()) {
                item { Spacer(Modifier.height(6.dp)) }
                item { SectionHeader("Active Projects", data.activeProjects.size, FocusMuted) }
                items(data.activeProjects, key = { it.project.id }) { summary ->
                    Surface(
                        shape = RoundedCornerShape(12.dp),
                        color = FocusSurface,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Box(
                                Modifier
                                    .size(8.dp)
                                    .background(ClickUpViolet, CircleShape)
                            )
                            Spacer(Modifier.width(8.dp))
                            Column(Modifier.weight(1f)) {
                                Text(summary.project.name, color = FocusText, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                                summary.project.parentName?.let {
                                    Text(it, color = FocusMuted, fontSize = 11.sp)
                                }
                            }
                            Text("${summary.project.openTaskCount}", color = FocusMuted, fontSize = 12.sp)
                        }
                    }
                }
            }

            item { Spacer(Modifier.height(72.dp)) }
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
    val dueText = formatTaskDue(task)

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
        }
    }
}

@Composable
private fun SettingsDialog(
    current: FocusSettings,
    onDismiss: () -> Unit,
    onSave: (String, String, WidgetStyle, Boolean) -> Unit,
) {
    var url by remember { mutableStateOf(current.apiBaseUrl) }
    var token by remember { mutableStateOf(current.bearerToken) }
    var style by remember { mutableStateOf(current.widgetStyle) }
    var notifications by remember { mutableStateOf(current.notificationsEnabled) }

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

private fun formatTaskDue(task: TaskDto): String? {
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
