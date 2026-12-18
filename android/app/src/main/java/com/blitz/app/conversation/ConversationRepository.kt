package com.blitz.app.conversation

import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.local.BlitzDao
import com.blitz.app.data.local.ConversationEntity
import com.blitz.app.data.local.MessageEntity
import com.blitz.app.data.model.Conversation
import com.blitz.app.data.model.Message
import com.blitz.app.data.model.StreamDelta
import com.blitz.app.data.model.StreamDone
import com.blitz.app.data.model.StreamError
import com.blitz.app.data.model.StreamStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import java.util.UUID

class ConversationRepository(
    private val api: BlitzApi,
    private val dao: BlitzDao,
    private val json: Json = Json { ignoreUnknownKeys = true },
) {
    suspend fun create(title: String = ""): AppResult<Conversation> = withContext(Dispatchers.IO) {
        try {
            val response = api.createConversation(mapOf("title" to title))
            if (!response.isSuccessful) return@withContext com.blitz.app.auth.errorFrom(response)
            val conversation = response.body()
                ?: return@withContext AppResult.Failure("Empty conversation response")
            dao.upsertConversations(
                listOf(
                    ConversationEntity(
                        id = conversation.id,
                        title = conversation.title,
                        lastMessageAt = conversation.lastMessageAt,
                    )
                )
            )
            AppResult.Success(conversation)
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun list(): AppResult<List<Conversation>> = withContext(Dispatchers.IO) {
        try {
            val response = api.conversations()
            if (!response.isSuccessful) return@withContext com.blitz.app.auth.errorFrom(response)
            val items = response.body()?.items ?: emptyList()
            dao.upsertConversations(
                items.map {
                    ConversationEntity(it.id, it.title, it.lastMessageAt)
                }
            )
            AppResult.Success(items)
        } catch (exc: Exception) {
            val cached = dao.conversations().map {
                Conversation(it.id, it.title, it.lastMessageAt)
            }
            if (cached.isNotEmpty()) AppResult.Success(cached)
            else AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun loadMessages(conversationId: String): AppResult<List<Message>> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.messages(conversationId)
                if (!response.isSuccessful) {
                    val cached = dao.messages(conversationId).map(::toMessage)
                    return@withContext if (cached.isNotEmpty()) AppResult.Success(cached)
                    else com.blitz.app.auth.errorFrom(response)
                }
                val messages = response.body()?.items ?: emptyList()
                dao.clearMessages(conversationId)
                dao.upsertMessages(messages.map(::toEntity))
                AppResult.Success(messages)
            } catch (exc: Exception) {
                val cached = dao.messages(conversationId).map(::toMessage)
                if (cached.isNotEmpty()) AppResult.Success(cached)
                else AppResult.Failure(exc.message ?: "Network error")
            }
        }

    suspend fun saveLocalExchange(conversationId: String, user: Message, assistant: Message) =
        withContext(Dispatchers.IO) {
            val existing = dao.conversation(conversationId)
            dao.upsertConversations(
                listOf(
                    existing?.copy(lastMessageAt = assistant.createdAt)
                        ?: ConversationEntity(
                            conversationId,
                            "Local actions",
                            assistant.createdAt,
                        )
                )
            )
            dao.upsertMessages(listOf(toEntity(user), toEntity(assistant)))
        }

    suspend fun acknowledgeUserMessage(conversationId: String, message: Message) =
        withContext(Dispatchers.IO) {
            dao.upsertMessages(listOf(toEntity(message)))
        }

    suspend fun markFailed(localId: String) = withContext(Dispatchers.IO) {
        val entity = dao.messageById(localId)
        entity?.copy(deliveryStatus = "failed")?.let { dao.upsertMessages(listOf(it)) }
    }

    /** Streams real SSE events; never fabricates assistant text. */
    fun streamChat(
        conversationId: String,
        text: String,
        clientMessageId: String = UUID.randomUUID().toString(),
    ): Flow<ChatEvent> = flow {
        emit(ChatEvent.UserQueued(localId = "local-$clientMessageId", text = text))
        try {
            val response = api.chatStream(
                conversationId,
                mapOf("content" to text, "client_message_id" to clientMessageId),
            )
            if (!response.isSuccessful) {
                emit(ChatEvent.Failure(com.blitz.app.auth.errorFrom(response)))
                return@flow
            }
            val body = response.body() ?: run {
                emit(ChatEvent.Failure(AppResult.Failure("Empty stream response")))
                return@flow
            }
            val parser = SseParser()
            var confirmedUserId: String? = null
            val flags = StreamFlags()
            body.source().use { source ->
                while (!source.exhausted()) {
                    val line = source.readUtf8Line() ?: break
                    parser.feed("$line\n").forEach { event ->
                        if (event.name == "start") {
                            confirmedUserId = json.decodeFromString<StreamStart>(event.data).userMessageId
                        }
                        emitParsed(event, this@flow, text, confirmedUserId, flags)
                    }
                }
            }
            parser.flush().forEach { event ->
                emitParsed(event, this@flow, text, confirmedUserId, flags)
            }
        } catch (exc: Exception) {
            emit(ChatEvent.Failure(AppResult.Failure(exc.message ?: "Connection interrupted")))
        }
    }.flowOn(Dispatchers.IO)

    private suspend fun emitParsed(
        event: SseParser.Event,
        collector: kotlinx.coroutines.flow.FlowCollector<ChatEvent>,
        userText: String,
        userId: String?,
        flags: StreamFlags,
    ) {
        when (event.name) {
            "start" -> {
                val start = json.decodeFromString<StreamStart>(event.data)
                collector.emit(ChatEvent.Started(start.userMessageId))
            }
            "delta" -> {
                val delta = json.decodeFromString<StreamDelta>(event.data)
                collector.emit(ChatEvent.Delta(delta.text))
            }
            "done" -> {
                if (flags.completed) return
                flags.completed = true
                val done = json.decodeFromString<StreamDone>(event.data)
                dao.clearMessages(done.assistantMessage.conversationId)
                val confirmed = userId?.let { id ->
                    MessageEntity(
                        id = id,
                        conversationId = done.assistantMessage.conversationId,
                        role = "user",
                        content = userText,
                        createdAt = done.assistantMessage.createdAt,
                    )
                }
                dao.upsertMessages(
                    listOfNotNull(confirmed, toEntity(done.assistantMessage))
                )
                collector.emit(ChatEvent.Completed(done.assistantMessage))
            }
            "error" -> {
                val error = json.decodeFromString<StreamError>(event.data)
                collector.emit(ChatEvent.Failure(AppResult.Failure(error.message, error.code)))
            }
        }
    }

    private fun toEntity(message: Message) = MessageEntity(
        id = message.id,
        conversationId = message.conversationId,
        role = message.role,
        content = message.content,
        createdAt = message.createdAt,
        clientMessageId = message.clientMessageId,
    )

    private fun toMessage(entity: MessageEntity) = Message(
        id = entity.id,
        conversationId = entity.conversationId,
        role = entity.role,
        content = entity.content,
        clientMessageId = entity.clientMessageId,
        createdAt = entity.createdAt,
    )
}

class StreamFlags(var completed: Boolean = false)

sealed interface ChatEvent {
    data class UserQueued(val localId: String, val text: String) : ChatEvent
    data class Started(val userMessageId: String) : ChatEvent
    data class Delta(val text: String) : ChatEvent
    data class Completed(val assistantMessage: Message) : ChatEvent
    data class Failure(val failure: AppResult.Failure) : ChatEvent
}
