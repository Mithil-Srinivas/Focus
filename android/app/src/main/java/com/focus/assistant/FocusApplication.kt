package com.focus.assistant

import android.app.Application
import com.focus.assistant.data.db.FocusDatabase
import com.focus.assistant.data.prefs.FocusPreferences
import com.focus.assistant.data.repo.FocusRepository
import com.focus.assistant.work.NotificationHelper
import com.focus.assistant.work.SyncWorker

class FocusApplication : Application() {
    lateinit var preferences: FocusPreferences
        private set
    lateinit var database: FocusDatabase
        private set
    lateinit var repository: FocusRepository
        private set

    override fun onCreate() {
        super.onCreate()
        preferences = FocusPreferences(this)
        database = FocusDatabase.getInstance(this)
        repository = FocusRepository(this, preferences, database)

        NotificationHelper.ensureChannel(this)
        SyncWorker.schedulePeriodic(this)
    }
}
