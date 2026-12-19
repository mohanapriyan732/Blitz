package com.blitz.app.conversation

import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.local.BlitzDao
import com.blitz.app.data.local.ConversationEntity
import com.blitz.app.data.local.HandledCommandEntity
import com.blitz.app.data.local.LocalScheduleEntity
import com.blitz.app.data.local.MessageEntity
import com.blitz.app.data.model.Message
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Test
import java.lang.reflect.Proxy

class ConversationLocalExchangeTest {
    private val dao = LocalExchangeFakeDao()
    private val api = Proxy.newProxyInstance(
        BlitzApi::class.java.classLoader,
        arrayOf(BlitzApi::class.java),
    ) { _, _, _ -> null } as BlitzApi
    private val repository = ConversationRepository(api, dao)

    @Test
    fun `local exchange preserves existing conversation title`() = runBlocking {
        dao.conversations["c1"] = ConversationEntity("c1", "Trip planning", "2026-12-18T09:00:00Z")
        val user = Message("u1", "c1", "user", "Set an alarm", createdAt = "2026-12-18T10:00:00Z")
        val assistant = Message("a1", "c1", "assistant", "Scheduled", createdAt = "2026-12-18T10:00:00Z")

        repository.saveLocalExchange("c1", user, assistant)

        assertEquals("Trip planning", dao.conversations["c1"]?.title)
        assertEquals("2026-12-18T10:00:00Z", dao.conversations["c1"]?.lastMessageAt)
        assertEquals(2, dao.messages.size)
    }

    @Test
    fun `local exchange creates a local conversation when absent`() = runBlocking {
        val user = Message("u1", "local", "user", "Set an alarm", createdAt = "2026-12-18T10:00:00Z")
        val assistant = Message("a1", "local", "assistant", "Scheduled", createdAt = "2026-12-18T10:00:00Z")

        repository.saveLocalExchange("local", user, assistant)

        assertEquals("Local actions", dao.conversations["local"]?.title)
        assertEquals("2026-12-18T10:00:00Z", dao.conversations["local"]?.lastMessageAt)
    }
}

private class LocalExchangeFakeDao : BlitzDao {
    val conversations = linkedMapOf<String, ConversationEntity>()
    val messages = mutableListOf<MessageEntity>()
    override suspend fun messageById(id: String) = messages.firstOrNull { it.id == id }
    override suspend fun messages(conversationId: String) =
        messages.filter { it.conversationId == conversationId }
    override suspend fun upsertMessages(messages: List<MessageEntity>) {
        messages.forEach { message ->
            this.messages.removeAll { it.id == message.id }
            this.messages.add(message)
        }
    }
    override suspend fun conversations() = conversations.values.toList()
    override suspend fun conversation(id: String) = conversations[id]
    override suspend fun upsertConversations(items: List<ConversationEntity>) {
        items.forEach { conversations[it.id] = it }
    }
    override suspend fun clearMessages(conversationId: String) {
        messages.removeAll { it.conversationId == conversationId }
    }
    override suspend fun wasHandled(id: String) = null
    override suspend fun markHandled(entity: HandledCommandEntity) = Unit
    override suspend fun unmarkHandled(id: String) = Unit
    override suspend fun activeLocalSchedules() = emptyList<LocalScheduleEntity>()
    override suspend fun activeLocalSchedulesForOwner(ownerId: String) = emptyList<LocalScheduleEntity>()
    override suspend fun localSchedule(id: String) = null
    override suspend fun allLocalSchedules() = emptyList<LocalScheduleEntity>()
    override suspend fun ownedLocalSchedule(id: String, ownerId: String) = null
    override suspend fun upsertLocalSchedule(schedule: LocalScheduleEntity) = Unit
    override suspend fun setLocalScheduleStatus(id: String, status: String, now: Long) = Unit
    override suspend fun setOwnedLocalScheduleStatus(
        id: String,
        status: String,
        now: Long,
        ownerId: String,
    ) = Unit
    override suspend fun activeByType(type: String, ownerId: String) = emptyList<LocalScheduleEntity>()
    override suspend fun visibleForOwner(ownerId: String) = emptyList<LocalScheduleEntity>()
}
