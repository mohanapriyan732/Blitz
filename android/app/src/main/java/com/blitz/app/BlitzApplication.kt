package com.blitz.app

import android.app.Application
import android.content.Context
import androidx.room.Room
import com.blitz.app.auth.AuthApi
import com.blitz.app.auth.AuthRepository
import com.blitz.app.auth.SessionManager
import com.blitz.app.conversation.ConversationRepository
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.core.network.NetworkModule
import com.blitz.app.data.local.BlitzDatabase
import com.blitz.app.devicecommands.DeviceCommandRepository
import com.blitz.app.notifications.NotificationRepository
import com.blitz.app.workflow.WorkflowRepository

class AppContainer(context: Context) {
    val session = SessionManager(context)
    val api: BlitzApi = NetworkModule.create(session)
    val authApi: AuthApi = NetworkModule.createAuthApi()
    val auth = AuthRepository(authApi, api, session)
    val database: BlitzDatabase = Room.databaseBuilder(
        context.applicationContext,
        BlitzDatabase::class.java,
        "blitz.db",
    ).build()

    val conversations = ConversationRepository(api, database.dao())
    val workflows = WorkflowRepository(api)
    val notifications = NotificationRepository(api)
    val deviceCommands = DeviceCommandRepository(
        api,
        database.dao(),
        notifier = object : DeviceCommandRepository.CommandNotifier {
            override fun showNotification(title: String, body: String) =
                com.blitz.app.devicecommands.AndroidCommandNotifier.show(context, title, body)
        },
    )
}

object BlitzAppContextHolder {
    lateinit var context: android.content.Context
        private set

    fun attach(context: android.content.Context) {
        this.context = context.applicationContext
    }
}

class BlitzApplication : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        BlitzAppContextHolder.attach(this)
        container = AppContainer(this)
    }
}
