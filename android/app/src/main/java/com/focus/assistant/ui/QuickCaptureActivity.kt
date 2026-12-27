package com.focus.assistant.ui

import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.focus.assistant.FocusApplication
import com.focus.assistant.data.repo.ActionOutcome
import com.focus.assistant.ui.theme.ClickUpViolet
import com.focus.assistant.ui.theme.FocusAccent
import com.focus.assistant.ui.theme.FocusMuted
import com.focus.assistant.ui.theme.FocusSurface
import com.focus.assistant.ui.theme.FocusText
import com.focus.assistant.ui.theme.FocusTheme
import com.focus.assistant.ui.theme.TodoistRed
import com.focus.assistant.work.SyncWorker
import kotlinx.coroutines.launch
import java.time.LocalDate

/**
 * Translucent floating Quick Capture sheet launched directly from the Niagara widget '+' button
 * or from Android's system Share menu (ACTION_SEND).
 */
class QuickCaptureActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as FocusApplication
        val sharedText = if (intent?.action == Intent.ACTION_SEND && intent.type == "text/plain") {
            intent.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
        } else {
            ""
        }

        setContent {
            FocusTheme {
                var defaultSource by remember { mutableStateOf("todoist") }
                LaunchedEffect(Unit) {
                    defaultSource = app.preferences.current().defaultCaptureSource
                }
                QuickCaptureSheet(
                    initialText = sharedText,
                    defaultSource = defaultSource,
                    onDismiss = { finish() },
                    onSubmit = { text, source, dueDate ->
                        val outcome = app.repository.createTask(
                            title = text,
                            source = source,
                            dueDate = dueDate,
                            parseNaturalDate = dueDate == null,
                        )
                        val msg = when (outcome) {
                            is ActionOutcome.Success -> outcome.message ?: "Task added"
                            is ActionOutcome.QueuedOffline -> {
                                SyncWorker.enqueueImmediate(this)
                                outcome.message
                            }
                            is ActionOutcome.Conflict -> outcome.message
                            is ActionOutcome.Error -> outcome.message
                        }
                        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
                        if (outcome !is ActionOutcome.Error) {
                            finish()
                        }
                    },
                )
            }
        }
    }
}

@Composable
private fun QuickCaptureSheet(
    initialText: String,
    defaultSource: String,
    onDismiss: () -> Unit,
    onSubmit: suspend (title: String, source: String, dueDate: String?) -> Unit,
) {
    var title by remember { mutableStateOf(initialText) }
    var source by remember(defaultSource) { mutableStateOf(defaultSource) }
    var dueDate by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val focusRequester = remember { FocusRequester() }
    val scope = rememberCoroutineScope()

    val todayIso = remember { LocalDate.now().toString() }
    val tomorrowIso = remember { LocalDate.now().plusDays(1).toString() }

    LaunchedEffect(Unit) {
        runCatching { focusRequester.requestFocus() }
    }

    fun submit() {
        val trimmed = title.trim()
        if (trimmed.isEmpty() || busy) return
        busy = true
        scope.launch {
            onSubmit(trimmed, source, dueDate)
            busy = false
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Transparent)
            .imePadding()
            .clickable(
                interactionSource = remember { MutableInteractionSource() },
                indication = null,
                onClick = onDismiss,
            ),
        contentAlignment = Alignment.BottomCenter,
    ) {
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .padding(12.dp)
                .clickable(
                    interactionSource = remember { MutableInteractionSource() },
                    indication = null,
                    onClick = {},
                ),
            shape = RoundedCornerShape(20.dp),
            color = FocusSurface,
            tonalElevation = 6.dp,
        ) {
            Column(modifier = Modifier.padding(16.dp)) {
                Text(
                    text = "Quick Capture",
                    color = FocusText,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Spacer(modifier = Modifier.height(10.dp))

                OutlinedTextField(
                    value = title,
                    onValueChange = { title = it },
                    modifier = Modifier
                        .fillMaxWidth()
                        .focusRequester(focusRequester),
                    placeholder = {
                        Text(
                            if (source == "todoist") {
                                "e.g. assignment tom at 7 pm p1"
                            } else {
                                "e.g. fix bug tomorrow at 5 pm"
                            },
                            color = FocusMuted,
                            fontSize = 13.sp,
                        )
                    },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { submit() }),
                )

                Spacer(modifier = Modifier.height(8.dp))

                // Source pills
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(
                        selected = source == "todoist",
                        onClick = { source = "todoist" },
                        leadingIcon = {
                            Box(
                                Modifier
                                    .size(8.dp)
                                    .background(TodoistRed, CircleShape)
                            )
                        },
                        label = { Text("Todoist") },
                    )
                    FilterChip(
                        selected = source == "clickup",
                        onClick = { source = "clickup" },
                        leadingIcon = {
                            Box(
                                Modifier
                                    .size(8.dp)
                                    .background(ClickUpViolet, CircleShape)
                            )
                        },
                        label = { Text("ClickUp") },
                    )
                }

                // Quick date chips
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    FilterChip(
                        selected = dueDate == todayIso,
                        onClick = { dueDate = if (dueDate == todayIso) null else todayIso },
                        label = { Text("Today", fontSize = 12.sp) },
                    )
                    FilterChip(
                        selected = dueDate == tomorrowIso,
                        onClick = { dueDate = if (dueDate == tomorrowIso) null else tomorrowIso },
                        label = { Text("Tomorrow", fontSize = 12.sp) },
                    )
                    Spacer(modifier = Modifier.weight(1f))
                    Button(
                        onClick = { submit() },
                        enabled = title.isNotBlank() && !busy,
                        colors = ButtonDefaults.buttonColors(containerColor = FocusAccent),
                    ) {
                        Text(if (busy) "Adding…" else "Add")
                    }
                }

                if (source == "todoist" && dueDate == null) {
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = "Uses Todoist native Quick Add (dates, times, p1–p4, @labels, #project)",
                        color = FocusMuted,
                        fontSize = 11.sp,
                    )
                }
            }
        }
    }
}
