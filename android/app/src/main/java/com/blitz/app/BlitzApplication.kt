package com.blitz.app

import android.app.Application
import android.content.Context
import androidx.room.Room
import androidx.work.BackoffPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import com.blitz.app.agentactivity.AgentActivityRepository
import com.blitz.app.agentactivity.CloudAgentActivityRepository
import com.blitz.app.auth.AuthApi
import com.blitz.app.auth.AuthRepository
import com.blitz.app.auth.SessionManager
import com.blitz.app.conversation.ConversationRepository
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.core.network.NetworkModule
import com.blitz.app.data.local.MIGRATION_1_2
import com.blitz.app.data.local.MIGRATION_2_3
import com.blitz.app.data.local.MIGRATION_3_4
import com.blitz.app.data.local.BlitzDatabase
import com.blitz.app.devicecommands.DeviceCommandRepository
import com.blitz.app.workflow.WorkflowRepository
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.sync.Mutex
import java.util.concurrent.TimeUnit

import com.blitz.app.local.AndroidPermissionChecker
import com.blitz.app.local.AndroidScheduleDriver
import com.blitz.app.local.LocalActionExecutor
import com.blitz.app.local.LocalActionParser
import com.blitz.app.local.LocalNotifier
import com.blitz.app.local.LocalPermissionChecker
import com.blitz.app.local.LocalScheduleAccountCoordinator
import com.blitz.app.local.LocalScheduleRepository
import com.blitz.app.local.OccurrenceHandler
import com.blitz.app.local.SystemLocalClock
import com.blitz.app.memory.ApiMemoryRepository
import com.blitz.app.memory.MemoryRepository
import com.blitz.app.integrations.ApiIntegrationRepository
import com.blitz.app.integrations.IntegrationRepository
import com.blitz.app.planning.ApiPlanningRepository
import com.blitz.app.planning.PlanningRepository
import com.blitz.app.proactive.ApiProactiveRepository
import com.blitz.app.proactive.ProactiveRepository
import com.blitz.app.projects.ApiProjectsRepository
import com.blitz.app.projects.ProjectsRepository
import com.blitz.app.notifications.ApiNotificationRepository
import com.blitz.app.notifications.NotificationRepository
import com.blitz.app.push.AndroidPushNotifier
import com.blitz.app.push.ApiNotificationPreferencesRepository
import com.blitz.app.push.ApiPushTokenApi
import com.blitz.app.push.FirebaseTokenProvider
import com.blitz.app.push.NotificationPreferencesRepository
import com.blitz.app.push.PushDisplayHandler
import com.blitz.app.push.PushTokenRegistrar

class AppContainer(context: Context) {
    val session = SessionManager(context)
    val api: BlitzApi = NetworkModule.create(session)
    val authApi: AuthApi = NetworkModule.createAuthApi()
    val auth = AuthRepository(authApi, api, session)
    val database: BlitzDatabase = Room.databaseBuilder(
        context.applicationContext,
        BlitzDatabase::class.java,
        "blitz.db",
    ).addMigrations(MIGRATION_1_2, MIGRATION_2_3, MIGRATION_3_4).build()

    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    val localNotifier = LocalNotifier(context)
    val localPermissions: LocalPermissionChecker = AndroidPermissionChecker(context)
    private val localDriver = AndroidScheduleDriver(context, localPermissions)
    private val localClock = SystemLocalClock()
    private val localParser = LocalActionParser(localClock)
    private fun currentOwner(): String = session.currentUserId() ?: "local"
    private val localMutex = Mutex()
    val localSchedules = LocalScheduleRepository(
        dao = database.dao(),
        driver = localDriver,
        permissions = localPermissions,
        clock = localClock,
        ownerId = ::currentOwner,
        notifier = localNotifier,
        mutex = localMutex,
    )
    val occurrenceHandler = OccurrenceHandler(
        dao = database.dao(),
        driver = localDriver,
        notifier = localNotifier,
        permissions = localPermissions,
        clock = localClock,
        ownerId = ::currentOwner,
        mutex = localMutex,
    )
    val localActions = LocalActionExecutor(localParser, localSchedules, localPermissions)
    private val localAccounts = LocalScheduleAccountCoordinator(
        sessionState = session.state,
        repository = localSchedules,
        scope = appScope,
    )

    init {
        // Applies the single-active-owner policy on startup and every
        // sign-in/sign-out/account switch.
        localAccounts.start()
    }

    val conversations = ConversationRepository(api, database.dao())
    val memories: MemoryRepository = ApiMemoryRepository(api)
    val integrations: IntegrationRepository = ApiIntegrationRepository(api)
    val planning: PlanningRepository = ApiPlanningRepository(api)
    val proactive: ProactiveRepository = ApiProactiveRepository(api)
    val projects: ProjectsRepository = ApiProjectsRepository(api)
    val notifications: NotificationRepository = ApiNotificationRepository(api)
    val pushPreferences: NotificationPreferencesRepository =
        ApiNotificationPreferencesRepository(api)
    private val firebaseTokens = FirebaseTokenProvider(context)
    val pushTokens = PushTokenRegistrar(
        deviceId = { session.deviceId() },
        hasSession = { session.accessToken() != null },
        tokenProvider = { firebaseTokens.token() },
        api = ApiPushTokenApi(api),
    )
    val pushDisplay = PushDisplayHandler(
        notifications = notifications,
        notifier = AndroidPushNotifier(context),
    )
    val workflows = WorkflowRepository(api)
    val agentActivity: AgentActivityRepository =
        CloudAgentActivityRepository(workflows, notifications)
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
            WorkManager.getInstance(this).enqueueUniqueWork(
                com.blitz.app.local.LocalScheduleResyncWorker.NAME,
                ExistingWorkPolicy.KEEP,
                OneTimeWorkRequestBuilder<com.blitz.app.local.LocalScheduleResyncWorker>()
                    .setBackoffCriteria(
                        BackoffPolicy.EXPONENTIAL,
                        30,
                        TimeUnit.SECONDS,
                    )
                    .build(),
            )
        }
    }
}
