package com.blitz.app.conversation

import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.local.BlitzDao
import com.blitz.app.data.local.ConversationEntity
import com.blitz.app.data.local.HandledCommandEntity
import com.blitz.app.data.local.MessageEntity
import com.blitz.app.data.model.*
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.Response

class ConversationStreamTest {
    @Test
    fun `duplicate done events produce one completion`() = runBlocking {
        val user = Message("u1", "c1", "user", "hi", createdAt = "2026-01-01T00:00:00Z")
        val assistant = Message("a1", "c1", "assistant", "hello", createdAt = "2026-01-01T00:00:01Z")
        val doneData = Json.encodeToString(
            StreamDone.serializer(),
            StreamDone(assistant, "fake", "m", Usage()),
        )
        val sse = buildString {
            append("event: start\ndata: {\"conversation_id\":\"c1\",\"user_message_id\":\"u1\"}\n\n")
            append("event: delta\ndata: {\"text\":\"hello\"}\n\n")
            append("event: done\ndata: $doneData\n\n")
            append("event: done\ndata: $doneData\n\n")
        }
        val api = FakeApi(sse)
        val dao = FakeDao()
        val repository = ConversationRepository(api, dao)

        val events = repository.streamChat("c1", "hi", "client-1").toList()

        assertEquals(1, events.count { it is ChatEvent.Completed })
        assertEquals(1, events.count { it is ChatEvent.Started })
        assertEquals(assistant.content, (events.last() as ChatEvent.Completed).assistantMessage.content)
        assertEquals(2, dao.savedMessages.size) // user + assistant, stored once
    }

    @Test
    fun `server error event does not persist assistant response`() = runBlocking {
        val sse = "event: error\ndata: {\"code\":\"PROVIDER_UNAVAILABLE\",\"message\":\"down\"}\n\n"
        val dao = FakeDao()
        val repository = ConversationRepository(FakeApi(sse), dao)
        val events = repository.streamChat("c1", "hi", "client-2").toList()
        assertTrue(events.any { it is ChatEvent.Failure })
        assertEquals(0, events.count { it is ChatEvent.Completed })
        assertEquals(0, dao.savedMessages.size)
    }

    @Test
    fun `http error before streaming is reported without persistence`() = runBlocking {
        val dao = FakeDao()
        val api = FakeApi("").copy(errorCode = 503)
        val repository = ConversationRepository(api, dao)
        val events = repository.streamChat("c1", "hi", "client-3").toList()
        assertTrue(events.any { it is ChatEvent.Failure })
        assertEquals(0, events.count { it is ChatEvent.Completed })
    }
}

private data class FakeApi(val sse: String, val errorCode: Int? = null) : BlitzApi {
    private fun <T> response(body: T): Response<T> =
        if (errorCode != null) Response.error(errorCode!!, "{}".toResponseBody("application/json".toMediaType()))
        else Response.success(body)

    override suspend fun me() = response(Me("u1"))
    override suspend fun registerDevice(body: DeviceCreate) = response(Device("d1", "Phone", "android"))
    override suspend fun deactivateDevice(deviceId: String) = voidResponse()
    override suspend fun createConversation(body: Map<String, String>) = response(Conversation("c1"))
    override suspend fun conversations(limit: Int) = response(Page<Conversation>())
    override suspend fun conversation(id: String) = response(Conversation(id))
    override suspend fun deleteConversation(id: String) = voidResponse()
    override suspend fun createMessage(id: String, body: Map<String, String>) =
        response(Message("m", id, "user", "hi", createdAt = "2026-01-01T00:00:00Z"))
    override suspend fun messages(id: String, limit: Int) = response(Page<Message>())
    override suspend fun chat(id: String, body: Map<String, String>) = TODO()
    override suspend fun chatStream(id: String, body: Map<String, String>): Response<okhttp3.ResponseBody> =
        response(sse.toResponseBody("text/event-stream".toMediaType()))
    override suspend fun workflows(limit: Int) = response(Page<Workflow>())
    override suspend fun workflow(id: String) = TODO()
    override suspend fun executions(id: String) = response(Page<WorkflowExecution>())
    override suspend fun approvals(limit: Int) = response(Page<Approval>())
    override suspend fun approval(id: String) = TODO()
    override suspend fun approve(id: String) = TODO()
    override suspend fun reject(id: String) = TODO()
    override suspend fun notifications(limit: Int) = response(Page<AppNotification>())
    override suspend fun markRead(id: String) = TODO()
    override suspend fun markAllRead() = response(mapOf("marked" to 0))
    override suspend fun notification(id: String) = TODO()
    override suspend fun notificationPreferences() =
        response(com.blitz.app.data.model.NotificationPreferences())
    override suspend fun updateNotificationPreferences(
        body: com.blitz.app.data.model.NotificationPreferencesUpdate,
    ) = TODO()
    override suspend fun registerPushToken(
        deviceId: String,
        body: com.blitz.app.data.model.PushTokenUpdate,
    ) = voidResponse()
    override suspend fun unregisterPushToken(deviceId: String) = voidResponse()
    override suspend fun commands(limit: Int) = response(Page<DeviceCommand>())
    override suspend fun pollCommands(deviceId: String, limit: Int) = response(emptyList<DeviceCommand>())
    override suspend fun acknowledge(id: String, deviceId: String, body: DeviceAck) = TODO()
    override suspend fun memories(
        limit: Int,
        offset: Int,
        kind: String?,
        query: String?,
        archived: Boolean,
    ) = response(Page<com.blitz.app.data.model.Memory>())
    override suspend fun memory(id: String) = TODO()
    override suspend fun updateMemory(
        id: String,
        body: com.blitz.app.data.model.MemoryUpdate,
    ) = TODO()
    override suspend fun archiveMemory(id: String) = TODO()
    override suspend fun deleteMemory(id: String) = voidResponse()
    override suspend fun permanentlyDeleteMemory(id: String) = voidResponse()
    override suspend fun clearMemories() =
        response(com.blitz.app.data.model.MemoryClearResult())
    override suspend fun memoryPreferences() =
        response(com.blitz.app.data.model.MemoryPreferences())
    override suspend fun updateMemoryPreferences(
        body: com.blitz.app.data.model.MemoryPreferencesUpdate,
    ) = TODO()
    override suspend fun integrations() =
        response(emptyList<com.blitz.app.data.model.Integration>())
    override suspend fun authorizeGoogle() = TODO()
    override suspend fun disconnectIntegration(id: String) = voidResponse()
    override suspend fun previewPlan(
        body: com.blitz.app.data.model.PlanPreviewRequest,
    ) = TODO()
    override suspend fun plans(limit: Int, offset: Int) =
        response(Page<com.blitz.app.data.model.PlanDraft>())
    override suspend fun plan(id: String) = TODO()
    override suspend fun clarifyPlan(
        id: String,
        body: com.blitz.app.data.model.PlanClarifyRequest,
    ) = TODO()
    override suspend fun executePlan(id: String) = TODO()
    override suspend fun discardPlan(id: String) = voidResponse()
    override suspend fun proactiveSuggestions(status: String, limit: Int, offset: Int) =
        response(Page<com.blitz.app.data.model.ProactiveSuggestion>())
    override suspend fun dismissSuggestion(id: String) = voidResponse()
    override suspend fun proactivePreferences() =
        response(com.blitz.app.data.model.ProactivePreferences())
    override suspend fun updateProactivePreferences(
        body: com.blitz.app.data.model.ProactivePreferencesUpdate,
    ) = TODO()
    override suspend fun projects(limit: Int, offset: Int) =
        response(Page<com.blitz.app.data.model.Project>())
    override suspend fun project(id: String) = TODO()
    override suspend fun createProject(body: com.blitz.app.data.model.ProjectCreateRequest) = TODO()
    override suspend fun addProjectTask(
        id: String,
        body: com.blitz.app.data.model.ProjectTaskRequest,
    ) = TODO()
    override suspend fun approveProjectTask(id: String, taskId: String) = TODO()
    override suspend fun completeProjectTask(
        id: String,
        taskId: String,
        body: com.blitz.app.data.model.ProjectTaskNote,
    ) = TODO()
    override suspend fun retryProjectTask(id: String, taskId: String) = TODO()
    override suspend fun pauseProject(id: String) = TODO()
    override suspend fun resumeProject(id: String) = TODO()
    override suspend fun cancelProject(id: String) = TODO()
    override suspend fun verifyProject(
        id: String,
        body: com.blitz.app.data.model.ProjectVerifyRequest,
    ) = TODO()
    override suspend fun addProjectNote(
        id: String,
        body: com.blitz.app.data.model.ProjectNoteRequest,
    ) = TODO()
}

private fun voidResponse(): Response<Void> = Response.success(null)

private class FakeDao : BlitzDao {
    val savedMessages = mutableListOf<MessageEntity>()
    override suspend fun messages(conversationId: String) = savedMessages.filter { it.conversationId == conversationId }
    override suspend fun messageById(id: String) = savedMessages.firstOrNull { it.id == id }
    override suspend fun upsertMessages(messages: List<MessageEntity>) {
        messages.forEach { message ->
            savedMessages.removeAll { it.id == message.id }
            savedMessages.add(message)
        }
    }
    override suspend fun conversations() = emptyList<ConversationEntity>()
    override suspend fun conversation(id: String) = null
    override suspend fun upsertConversations(items: List<ConversationEntity>) = Unit
    override suspend fun clearMessages(conversationId: String) {
        savedMessages.removeAll { it.conversationId == conversationId }
    }
    override suspend fun wasHandled(id: String) = null
    override suspend fun markHandled(entity: HandledCommandEntity) = Unit
    override suspend fun unmarkHandled(id: String) = Unit
    override suspend fun activeLocalSchedules() = emptyList<com.blitz.app.data.local.LocalScheduleEntity>()
    override suspend fun activeLocalSchedulesForOwner(ownerId: String) = emptyList<com.blitz.app.data.local.LocalScheduleEntity>()
    override suspend fun localSchedule(id: String) = null
    override suspend fun allLocalSchedules() = emptyList<com.blitz.app.data.local.LocalScheduleEntity>()
    override suspend fun ownedLocalSchedule(id: String, ownerId: String) = null
    override suspend fun upsertLocalSchedule(schedule: com.blitz.app.data.local.LocalScheduleEntity) = Unit
    override suspend fun setLocalScheduleStatus(id: String, status: String, now: Long) = Unit
    override suspend fun setOwnedLocalScheduleStatus(id: String, status: String, now: Long, ownerId: String) = Unit
    override suspend fun activeByType(type: String, ownerId: String) = emptyList<com.blitz.app.data.local.LocalScheduleEntity>()
    override suspend fun visibleForOwner(ownerId: String) = emptyList<com.blitz.app.data.local.LocalScheduleEntity>()
}
