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
}

@Database(
    entities = [MessageEntity::class, ConversationEntity::class, HandledCommandEntity::class],
    version = 1,
    exportSchema = false,
)
abstract class BlitzDatabase : RoomDatabase() {
    abstract fun dao(): BlitzDao
}
