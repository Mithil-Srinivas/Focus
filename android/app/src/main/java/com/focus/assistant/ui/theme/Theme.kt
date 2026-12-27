package com.focus.assistant.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val FocusBg = Color(0xFF0F1117)
val FocusSurface = Color(0xFF171A23)
val FocusSurfaceAlt = Color(0xFF1F2431)
val FocusAccent = Color(0xFF6366F1)
val FocusText = Color(0xFFEEF1F6)
val FocusMuted = Color(0xFF94A3B8)
val FocusOverdue = Color(0xFFFCA5A5)
val TodoistRed = Color(0xFFE44332)
val ClickUpViolet = Color(0xFF7B68EE)

private val DarkColors = darkColorScheme(
    primary = FocusAccent,
    onPrimary = Color.White,
    background = FocusBg,
    onBackground = FocusText,
    surface = FocusSurface,
    onSurface = FocusText,
    surfaceVariant = FocusSurfaceAlt,
    onSurfaceVariant = FocusMuted,
    error = FocusOverdue,
)

@Composable
fun FocusTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = DarkColors,
        content = content,
    )
}
