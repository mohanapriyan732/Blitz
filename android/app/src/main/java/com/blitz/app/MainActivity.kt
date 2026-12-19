package com.blitz.app

import android.Manifest
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import com.blitz.app.devicecommands.CommandPollWorker
import com.blitz.app.settings.SettingsStore
import com.blitz.app.ui.BlitzNavHost
import com.blitz.app.ui.neon.BlitzSplash
import com.blitz.app.ui.neon.animationsEnabled
import com.blitz.app.ui.neon.rememberSystemAnimationsEnabled
import com.blitz.app.ui.theme.BlitzTheme

class MainActivity : ComponentActivity() {
    // Kept across sign-in so a deep link is not lost while signed out.
    private var pendingDeepLink by mutableStateOf<String?>(null)

    private val notificationPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { /* outcome reflected by Android notification manager; no false claim */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pendingDeepLink = savedInstanceState?.getString(KEY_DEEP_LINK) ?: intent?.dataString
        val container = (application as BlitzApplication).container
        if (container.session.accessToken() != null) CommandPollWorker.schedule(this)

        setContent {
            val store = remember { SettingsStore(this) }
            val dark by store.darkThemeFlow.collectAsState(initial = true)
            val neon by store.neonAnimationsFlow.collectAsState(initial = true)
            val systemAnimations = rememberSystemAnimationsEnabled()
            val animations = animationsEnabled(neon, systemAnimations)
            var showSplash by rememberSaveable { mutableStateOf(true) }

            BlitzTheme(darkTheme = dark) {
                Crossfade(
                    targetState = showSplash,
                    animationSpec = tween(durationMillis = if (animations) 450 else 0),
                ) { splash ->
                    if (splash) {
                        BlitzSplash(animationsEnabled = animations) { showSplash = false }
                    } else {
                        Surface(
                            modifier = Modifier.fillMaxSize(),
                            color = MaterialTheme.colorScheme.background,
                        ) {
                            BlitzNavHost(
                                container = container,
                                onRequestNotificationPermission = {
                                    notificationPermission.launch(
                                        Manifest.permission.POST_NOTIFICATIONS
                                    )
                                },
                                pendingDeepLink = pendingDeepLink,
                                onDeepLinkConsumed = { pendingDeepLink = null },
                            )
                        }
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        pendingDeepLink = intent.dataString
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        // A pending link survives process death during sign-in.
        outState.putString(KEY_DEEP_LINK, pendingDeepLink)
    }

    private companion object {
        const val KEY_DEEP_LINK = "pending_deep_link"
    }
}
