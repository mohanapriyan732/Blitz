package com.blitz.app.push

import android.content.Context
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import kotlin.coroutines.resume
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext

/**
 * Reads the FCM registration token. Returns null when Firebase is not
 * configured (local development without google-services.json), so the rest of
 * the app works unchanged. The token is never logged.
 */
class FirebaseTokenProvider(private val context: Context) {
    suspend fun token(): String? = withContext(Dispatchers.IO) {
        if (FirebaseApp.getApps(context).isEmpty()) return@withContext null
        suspendCancellableCoroutine { continuation ->
            FirebaseMessaging.getInstance().token.addOnCompleteListener { task ->
                val token = if (task.isSuccessful) task.result?.takeIf { it.isNotBlank() } else null
                continuation.resume(token)
            }
        }
    }
}
