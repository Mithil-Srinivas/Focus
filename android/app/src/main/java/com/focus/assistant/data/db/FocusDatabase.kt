package com.focus.assistant.data.db

import android.content.Context
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import kotlinx.coroutines.flow.Flow

@Entity(tableName = "dashboard_cache")
data class DashboardCacheEntity(
    @PrimaryKey val id: Int = 1,
    val payloadJson: String,
    val cachedAtIso: String,
)

/** Offline mutation queue supporting idempotent retries and explicit conflict handling. */
@Entity(tableName = "pending_actions")
data class PendingActionEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val kind: String, // "complete" | "create"
    val targetTaskId: String? = null,
    val expectedVersion: Int? = null,
    val clientRequestId: String? = null,
    val payloadJson: String? = null,
    val createdAtMs: Long = System.currentTimeMillis(),
    val lastError: String? = null,
)

@Dao
interface DashboardCacheDao {
    @Query("SELECT * FROM dashboard_cache WHERE id = 1")
    suspend fun get(): DashboardCacheEntity?

    @Query("SELECT * FROM dashboard_cache WHERE id = 1")
    fun observe(): Flow<DashboardCacheEntity?>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun put(entry: DashboardCacheEntity)
}

@Dao
interface PendingActionDao {
    @Query("SELECT * FROM pending_actions ORDER BY createdAtMs ASC")
    suspend fun listAll(): List<PendingActionEntity>

    @Query("SELECT COUNT(*) FROM pending_actions")
    suspend fun count(): Int

    @Query("SELECT COUNT(*) FROM pending_actions")
    fun observeCount(): Flow<Int>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(action: PendingActionEntity): Long

    @Query("DELETE FROM pending_actions WHERE id = :id")
    suspend fun deleteById(id: Long)

    @Query("UPDATE pending_actions SET lastError = :error WHERE id = :id")
    suspend fun markError(id: Long, error: String)
}

@Database(
    entities = [DashboardCacheEntity::class, PendingActionEntity::class],
    version = 1,
    exportSchema = false,
)
abstract class FocusDatabase : RoomDatabase() {
    abstract fun dashboardCacheDao(): DashboardCacheDao
    abstract fun pendingActionDao(): PendingActionDao

    companion object {
        @Volatile
        private var INSTANCE: FocusDatabase? = null

        fun getInstance(context: Context): FocusDatabase =
            INSTANCE ?: synchronized(this) {
                INSTANCE ?: Room.databaseBuilder(
                    context.applicationContext,
                    FocusDatabase::class.java,
                    "focus_cache.db",
                ).build().also { INSTANCE = it }
            }
    }
}
