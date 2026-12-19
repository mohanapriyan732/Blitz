package com.blitz.app.push

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

/**
 * Receives FCM data messages. It never trusts payload text: only the opaque
 * notification id is used, and a durable worker fetches the authoritative
 * notification from FastAPI before displaying anything.
 */
class BlitzMessagingService : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        // Never log the token. A worker re-registers it for the current account.
        PushTokenSyncWorker.enqueue(applicationContext)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val parsed = PushPayloadParser.parse(message.data) ?: return
        PushDisplayWorker.enqueue(applicationContext, parsed.notificationId)
    }
}
