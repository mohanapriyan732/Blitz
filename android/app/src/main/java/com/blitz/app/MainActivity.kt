package com.blitz.app

import android.Manifest
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.ui.Modifier
import com.blitz.app.devicecommands.CommandPollWorker
import com.blitz.app.ui.BlitzNavHost
import com.blitz.app.ui.theme.BlitzTheme

class MainActivity : ComponentActivity() {
    private val notificationPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { /* outcome reflected by Android notification manager; no false claim */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val container = (application as BlitzApplication).container
        if (container.session.accessToken() != null) CommandPollWorker.schedule(this)

        setContent {
            BlitzTheme {
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    color = MaterialTheme.colorScheme.background,
                ) {
                    BlitzNavHost(
                        container = container,
                        onRequestNotificationPermission = {
                            notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
                        },
                    )
                }
            }
        }
    }
}
