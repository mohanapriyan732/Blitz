package com.blitz.app.data.local

import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase

@Entity(tableName = "messages")
data class MessageEntity(
    @PrimaryKey val id: String,
    val conversationId: String,
    val role: String,
    val content: String,
    val createdAt: String,
    val clientMessageId: String? = null,
    val deliveryStatus: String = "confirmed",
)

@Entity(tableName = "conversations")
data class ConversationEntity(
    @PrimaryKey val id: String,
    val title: String,
    val lastMessageAt: String? = null,
)

@Entity(tableName = "handled_commands")
data class HandledCommandEntity(
    @PrimaryKey val commandId: String,
    val status: String,
    val handledAt: Long = System.currentTimeMillis(),
)

@Dao
interface BlitzDao {
    @Query("select * from messages where id = :id limit 1")
    suspend fun messageById(id: String): MessageEntity?

    @Query("select * from messages where conversationId = :conversationId order by createdAt asc")
    suspend fun messages(conversationId: String): List<MessageEntity>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertMessages(messages: List<MessageEntity>)

    @Query("select * from conversations order by coalesce(lastMessageAt, '') desc")
    suspend fun conversations(): List<ConversationEntity>

    @Query("select * from conversations where id = :id limit 1")
    suspend fun conversation(id: String): ConversationEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertConversations(items: List<ConversationEntity>)

    @Query("delete from messages where conversationId = :conversationId")
    suspend fun clearMessages(conversationId: String)

    @Query("select 1 from handled_commands where commandId = :id limit 1")
    suspend fun wasHandled(id: String): Int?

    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun markHandled(entity: HandledCommandEntity)

    @Query("delete from handled_commands where commandId = :id")
    suspend fun unmarkHandled(id: String)

    /** All active schedules regardless of owner: alarms are device-level timers. */
    @Query("select * from local_schedules where status = 'scheduled' order by targetEpochMillis asc")
    suspend fun activeLocalSchedules(): List<LocalScheduleEntity>

    @Query(
        "select * from local_schedules where ownerId = :ownerId and status = 'scheduled' " +
            "order by targetEpochMillis asc"
    )
    suspend fun activeLocalSchedulesForOwner(ownerId: String): List<LocalScheduleEntity>

    @Query("select * from local_schedules where id = :id")
    suspend fun localSchedule(id: String): LocalScheduleEntity?

    @Query("select * from local_schedules")
    suspend fun allLocalSchedules(): List<LocalScheduleEntity>

    @Query("select * from local_schedules where id = :id and ownerId = :ownerId")
    suspend fun ownedLocalSchedule(id: String, ownerId: String): LocalScheduleEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertLocalSchedule(schedule: LocalScheduleEntity)

    @Query("update local_schedules set status = :status, updatedAtMillis = :now where id = :id")
    suspend fun setLocalScheduleStatus(id: String, status: String, now: Long)

    @Query(
        "update local_schedules set status = :status, updatedAtMillis = :now " +
            "where id = :id and ownerId = :ownerId"
    )
    suspend fun setOwnedLocalScheduleStatus(id: String, status: String, now: Long, ownerId: String)

    @Query(
        "select * from local_schedules where ownerId = :ownerId and type = :type " +
            "and status = 'scheduled' order by targetEpochMillis asc"
    )
    suspend fun activeByType(type: String, ownerId: String): List<LocalScheduleEntity>

    @Query(
        "select * from local_schedules where ownerId = :ownerId and status in " +
            "('scheduled', 'paused', 'missed', 'failed') order by targetEpochMillis asc limit 100"
    )
    suspend fun visibleForOwner(ownerId: String): List<LocalScheduleEntity>
}

@Database(
    entities = [
        MessageEntity::class,
        ConversationEntity::class,
        HandledCommandEntity::class,
        LocalScheduleEntity::class,
    ],
    version = 4,
    exportSchema = false,
)
abstract class BlitzDatabase : RoomDatabase() {
    abstract fun dao(): BlitzDao
}
