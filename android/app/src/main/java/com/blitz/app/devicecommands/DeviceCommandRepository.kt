package com.blitz.app.devicecommands

import com.blitz.app.auth.errorFrom
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.local.BlitzDao
import com.blitz.app.data.local.HandledCommandEntity
import com.blitz.app.data.model.DeviceAck
import com.blitz.app.data.model.DeviceCommand
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive

/** Executor for the small set of commands Android may safely perform. */
class DeviceCommandRepository(
    private val api: BlitzApi,
    private val dao: BlitzDao,
    private val notifier: CommandNotifier,
) {
    fun interface CommandNotifier {
        fun showNotification(title: String, body: String)
    }
    suspend fun poll(deviceId: String): AppResult<List<DeviceCommand>> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.pollCommands(deviceId)
                if (!response.isSuccessful) return@withContext errorFrom(response)
                val commands = response.body().orEmpty().filter { !supported(it.toolId) || notHandled(it.id) }
                AppResult.Success(commands)
            } catch (exc: Exception) {
                AppResult.Failure(exc.message ?: "Network error")
            }
        }

    suspend fun execute(deviceId: String, command: DeviceCommand): AppResult<Unit> =
        withContext(Dispatchers.IO) {
            if (dao.wasHandled(command.id) != null) {
                return@withContext AppResult.Failure("Command already handled")
            }
            val result = runCatching { validateAndExecute(command) }
            val ack = result.fold(
                onSuccess = { DeviceAck(result = it) },
                onFailure = {
                    DeviceAck(errorCategory = "UNSUPPORTED_OR_INVALID_PAYLOAD")
                },
            )
            dao.markHandled(HandledCommandEntity(command.id, if (result.isSuccess) "acked" else "failed"))
            val response = try {
                api.acknowledge(command.id, deviceId, ack)
            } catch (exc: Exception) {
                dao.unmarkHandled(command.id)
                return@withContext AppResult.Failure(exc.message ?: "Network error")
            }
            if (!response.isSuccessful) {
                val failure = errorFrom(response)
                // A 409 means the backend already recorded this ack; otherwise
                // allow the next poll to retry. Execution is at-least-once.
                if (failure.code != "409") dao.unmarkHandled(command.id)
                failure
            } else {
                AppResult.Success(Unit)
            }
        }

    private suspend fun notHandled(id: String) = dao.wasHandled(id) == null

    /** No shell, scripts or arbitrary intents. Only explicitly modelled tools. */
    private fun validateAndExecute(command: DeviceCommand): Map<String, JsonElement> {
        if (!CommandValidator.isFresh(command.expiresAt)) error("COMMAND_EXPIRED")
        return when (command.toolId) {
            "device.notification.show" -> {
                val title = CommandValidator.titleOf(command.payload).takeIf { it.isNotBlank() }
                    ?: error("INVALID_PAYLOAD")
                val body = CommandValidator.bodyOf(command.payload)
                notifier.showNotification(title, body)
                mapOf(
                    "shown" to JsonPrimitive(true),
                    "title" to JsonPrimitive(title),
                    "body" to JsonPrimitive(body),
                )
            }
            else -> error("UNSUPPORTED_TOOL")
        }
    }

    private fun supported(toolId: String) = CommandValidator.isSupported(toolId)
}
