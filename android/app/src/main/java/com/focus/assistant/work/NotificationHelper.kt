package com.focus.assistant.work

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.focus.assistant.R
import com.focus.assistant.data.model.DashboardResponseDto
import com.focus.assistant.ui.MainActivity

object NotificationHelper {
    private const val CHANNEL_ID = "focus_reminders"
    private const val SUMMARY_ID = 1001
    private const val PREFS_NAME = "focus_notif_state"
    private const val KEY_LAST_SIGNATURE = "last_sig"

    fun ensureChannel(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "Task Reminders",
                NotificationManager.IMPORTANCE_DEFAULT,
            ).apply {
                description = "Alerts for overdue and urgent tasks due today"
            }
            context.getSystemService(NotificationManager::class.java)
                ?.createNotificationChannel(channel)
        }
    }

    fun notifyIfNeeded(context: Context, dashboard: DashboardResponseDto) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) return
        }

        val overdueCount = dashboard.overdue.size
        val urgentTodayCount = dashboard.today.count {
            it.priority == "urgent" || it.priority == "high"
        }
        if (overdueCount == 0 && urgentTodayCount == 0) return

        // Avoid repeating identical summary notifications every 15-minute sync cycle.
        val signature = buildString {
            append(dashboard.overdue.map { it.id }.sorted().joinToString(","))
            append("|")
            append(
                dashboard.today
                    .filter { it.priority == "urgent" || it.priority == "high" }
                    .map { it.id }
                    .sorted()
                    .joinToString(",")
            )
        }
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        if (prefs.getString(KEY_LAST_SIGNATURE, null) == signature) return
        prefs.edit().putString(KEY_LAST_SIGNATURE, signature).apply()

        val parts = mutableListOf<String>()
        if (overdueCount > 0) parts += "$overdueCount overdue"
        if (urgentTodayCount > 0) parts += "$urgentTodayCount priority today"
        val topTask = dashboard.overdue.firstOrNull() ?: dashboard.today.firstOrNull()

        val intent = Intent(context, MainActivity::class.java)
        val pi = PendingIntent.getActivity(
            context,
            0,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_focus_logo)
            .setContentTitle(parts.joinToString(" · "))
            .setContentText(topTask?.title ?: "Tap to view your Focus tasks")
            .setContentIntent(pi)
            .setAutoCancel(true)
            .build()

        NotificationManagerCompat.from(context).notify(SUMMARY_ID, notification)
    }
}
