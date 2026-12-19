package com.blitz.app.local

import com.blitz.app.data.local.BlitzDao
import com.blitz.app.data.local.ConversationEntity
import com.blitz.app.data.local.HandledCommandEntity
import com.blitz.app.data.local.LocalScheduleEntity
import com.blitz.app.data.local.MessageEntity
import java.time.ZonedDateTime

class MutableLocalClock(var current: ZonedDateTime) : LocalClock {
    override fun now(): ZonedDateTime = current
    override fun zoneId() = current.zone
}

class FakeScheduleDriver : ScheduleDriver {
    val scheduled = mutableListOf<LocalScheduleEntity>()
    val cancelled = mutableListOf<LocalScheduleEntity>()
    var accept = true
    var exact = true

    override fun schedule(entity: LocalScheduleEntity): ScheduleOutcome =
        if (accept) {
            scheduled.add(entity)
            ScheduleOutcome(true, exact = exact)
        } else {
            ScheduleOutcome(false, reason = "Android rejected the alarm request")
        }

    override fun cancel(entity: LocalScheduleEntity) {
        cancelled.add(entity)
    }

    override fun rescheduleAll(entities: List<LocalScheduleEntity>) = entities.forEach(::schedule)
}

class FakeNotifier : ScheduleNotifier {
    val shown = mutableListOf<Triple<String, String, Int>>()
    val cancelled = mutableListOf<Int>()
    var accept = true
    var onShow: (() -> Unit)? = null
    var throwAfterShow = false

    override fun show(title: String, body: String, notificationId: Int): Boolean {
        onShow?.invoke()
        if (!accept) return false
        shown.add(Triple(title, body, notificationId))
        if (throwAfterShow) throw IllegalStateException("simulated crash after posting")
        return true
    }

    override fun cancel(notificationId: Int) {
        cancelled.add(notificationId)
    }
}

class FakeScheduleDao : BlitzDao {
    val schedules = linkedMapOf<String, LocalScheduleEntity>()
    val conversations = linkedMapOf<String, ConversationEntity>()
    val messages = mutableListOf<MessageEntity>()
    val handled = mutableSetOf<String>()

    fun seed(vararg items: LocalScheduleEntity) {
        items.forEach { schedules[it.id] = it }
    }

    override suspend fun messageById(id: String): MessageEntity? =
        messages.firstOrNull { it.id == id }

    override suspend fun messages(conversationId: String): List<MessageEntity> =
        messages.filter { it.conversationId == conversationId }

    override suspend fun upsertMessages(messages: List<MessageEntity>) {
        messages.forEach { message ->
            this.messages.removeAll { it.id == message.id }
            this.messages.add(message)
        }
    }

    override suspend fun conversations(): List<ConversationEntity> = conversations.values.toList()

    override suspend fun conversation(id: String): ConversationEntity? = conversations[id]

    override suspend fun upsertConversations(items: List<ConversationEntity>) {
        items.forEach { conversations[it.id] = it }
    }

    override suspend fun clearMessages(conversationId: String) {
        messages.removeAll { it.conversationId == conversationId }
    }

    override suspend fun wasHandled(id: String): Int? = if (id in handled) 1 else null

    override suspend fun markHandled(entity: HandledCommandEntity) {
        handled.add(entity.commandId)
    }

    override suspend fun unmarkHandled(id: String) {
        handled.remove(id)
    }

    override suspend fun activeLocalSchedules(): List<LocalScheduleEntity> =
        schedules.values.filter { it.status == "scheduled" }

    override suspend fun activeLocalSchedulesForOwner(ownerId: String): List<LocalScheduleEntity> =
        schedules.values.filter { it.ownerId == ownerId && it.status == "scheduled" }

    override suspend fun localSchedule(id: String): LocalScheduleEntity? = schedules[id]

    override suspend fun allLocalSchedules(): List<LocalScheduleEntity> = schedules.values.toList()

    override suspend fun ownedLocalSchedule(id: String, ownerId: String): LocalScheduleEntity? =
        schedules[id]?.takeIf { it.ownerId == ownerId }

    override suspend fun upsertLocalSchedule(schedule: LocalScheduleEntity) {
        schedules[schedule.id] = schedule
    }

    override suspend fun setLocalScheduleStatus(id: String, status: String, now: Long) {
        schedules[id]?.copy(status = status, updatedAtMillis = now)?.let { schedules[id] = it }
    }

    override suspend fun setOwnedLocalScheduleStatus(
        id: String,
        status: String,
        now: Long,
        ownerId: String,
    ) {
        schedules[id]?.takeIf { it.ownerId == ownerId }
            ?.copy(status = status, updatedAtMillis = now)?.let { schedules[id] = it }
    }

    override suspend fun activeByType(type: String, ownerId: String): List<LocalScheduleEntity> =
        schedules.values.filter {
            it.type == type && it.status == "scheduled" && it.ownerId == ownerId
        }

    override suspend fun visibleForOwner(ownerId: String): List<LocalScheduleEntity> =
        schedules.values.filter {
            it.ownerId == ownerId && it.status in setOf("scheduled", "paused", "missed", "failed")
        }
}
