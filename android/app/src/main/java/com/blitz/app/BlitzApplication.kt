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
import com.blitz.app.data.local.MIGRATION_1_2
import com.blitz.app.data.local.MIGRATION_2_3
import com.blitz.app.data.local.BlitzDatabase
import com.blitz.app.devicecommands.DeviceCommandRepository
import com.blitz.app.notifications.NotificationRepository
import com.blitz.app.workflow.WorkflowRepository

import com.blitz.app.local.AndroidPermissionChecker
import com.blitz.app.local.AndroidScheduleDriver
import com.blitz.app.local.LocalActionExecutor
import com.blitz.app.local.LocalActionParser
import com.blitz.app.local.LocalNotifier
import com.blitz.app.local.LocalPermissionChecker
import com.blitz.app.local.LocalScheduleRepository
import com.blitz.app.local.SystemLocalClock

class AppContainer(context: Context) {
    val session = SessionManager(context)
    val api: BlitzApi = NetworkModule.create(session)
    val authApi: AuthApi = NetworkModule.createAuthApi()
    val auth = AuthRepository(authApi, api, session)
    val database: BlitzDatabase = Room.databaseBuilder(
        context.applicationContext,
        BlitzDatabase::class.java,
        "blitz.db",
    ).addMigrations(MIGRATION_1_2, MIGRATION_2_3).build()

    val localNotifier = LocalNotifier(context)
    val localPermissions: LocalPermissionChecker = AndroidPermissionChecker(context)
    private val localDriver = AndroidScheduleDriver(context, localPermissions)
    private val localClock = SystemLocalClock()
    private val localParser = LocalActionParser(localClock)
    val localSchedules = LocalScheduleRepository(
        dao = database.dao(),
        driver = localDriver,
        permissions = localPermissions,
        clock = localClock,
        ownerId = { session.currentUserId() ?: "local" },
    )
    val localActions = LocalActionExecutor(localParser, localSchedules, localPermissions)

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
        // Re-arm persisted schedules after process/app restart and after exact-alarm
        // permission revocation (the OS cancels exact alarms when permission is lost).
        runCatching {
            androidx.work.WorkManager.getInstance(this).enqueueUniqueWork(
                com.blitz.app.local.LocalScheduleResyncWorker.NAME,
                androidx.work.ExistingWorkPolicy.KEEP,
                androidx.work.OneTimeWorkRequestBuilder<com.blitz.app.local.LocalScheduleResyncWorker>()
                    .build(),
            )
        }
    }
}
