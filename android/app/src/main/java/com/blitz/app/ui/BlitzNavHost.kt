package com.blitz.app.ui

import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Alarm
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Checklist
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.navigation.NavDestination.Companion.hierarchy
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import com.blitz.app.AppContainer
import com.blitz.app.auth.SessionState
import com.blitz.app.push.DeepLinkRouter
import com.blitz.app.push.DeepLinks
import com.blitz.app.ui.screens.ActivityScreen
import com.blitz.app.ui.screens.ApprovalsScreen
import com.blitz.app.ui.screens.AssistantScreen
import com.blitz.app.ui.screens.IntegrationsScreen
import com.blitz.app.ui.screens.LocalSchedulesScreen
import com.blitz.app.ui.screens.MemoryScreen
import com.blitz.app.ui.screens.NotificationsScreen
import com.blitz.app.ui.screens.PlannerScreen
import com.blitz.app.ui.screens.ProactiveScreen
import com.blitz.app.ui.screens.ProjectsScreen
import com.blitz.app.ui.screens.SettingsScreen

private data class Destination(val route: String, val label: String, val icon: ImageVector)

private val destinations = listOf(
    Destination("assistant", "Assistant", Icons.Default.Chat),
    Destination("schedule", "Schedule", Icons.Default.Alarm),
    Destination("activity", "Activity", Icons.Default.Checklist),
    Destination("approvals", "Approvals", Icons.Default.Checklist),
    Destination("settings", "Settings", Icons.Default.AccountCircle),
)

@Composable
fun BlitzNavHost(
    container: AppContainer,
    onRequestNotificationPermission: () -> Unit,
    pendingDeepLink: String? = null,
    onDeepLinkConsumed: () -> Unit = {},
) {
    val navController = rememberNavController()
    val session by container.session.state.collectAsState()
    val deepLinkRouter = remember(container) { DeepLinkRouter(container.notifications) }

    // A deep link is preserved while signed out and routed after sign-in.
    LaunchedEffect(pendingDeepLink, session) {
        val raw = pendingDeepLink ?: return@LaunchedEffect
        if (session !is SessionState.SignedIn) return@LaunchedEffect
        val target = DeepLinks.parse(raw)
        onDeepLinkConsumed()
        if (target == null) return@LaunchedEffect
        val route = deepLinkRouter.route(target)
        navController.navigate(route) {
            popUpTo(navController.graph.findStartDestination().id) { saveState = true }
            launchSingleTop = true
        }
    }

    if (session is SessionState.SignedOut) {
        SignInScreen(container)
        return
    }

    Scaffold(
        bottomBar = {
            val backStack by navController.currentBackStackEntryAsState()
            val current = backStack?.destination
            NavigationBar {
                destinations.forEach { destination ->
                    val selected = current?.hierarchy?.any { it.route == destination.route } == true
                    NavigationBarItem(
                        selected = selected,
                        onClick = {
                            navController.navigate(destination.route) {
                                popUpTo(navController.graph.findStartDestination().id) { saveState = true }
                                launchSingleTop = true
                            }
                        },
                        icon = { Icon(destination.icon, contentDescription = destination.label) },
                        label = { Text(destination.label) },
                    )
                }
            }
        },
    ) { padding ->
        NavHost(
            navController = navController,
            startDestination = "assistant",
            modifier = Modifier.padding(padding),
        ) {
            composable("assistant") { AssistantScreen(container) }
            composable("schedule") { LocalSchedulesScreen(container) }
            composable("activity") { ActivityScreen(container) }
            composable("approvals") { ApprovalsScreen(container) }
            composable("notifications") { NotificationsScreen(container) }
            composable("memory") { MemoryScreen(container) }
            composable("integrations") { IntegrationsScreen(container) }
            composable("planner") { PlannerScreen(container) }
            composable("proactive") { ProactiveScreen(container) }
            composable("projects") { ProjectsScreen(container) }
            composable("settings") {
                SettingsScreen(
                    container = container,
                    onOpenNotifications = { navController.navigate("notifications") },
                    onOpenMemory = { navController.navigate("memory") },
                    onOpenIntegrations = { navController.navigate("integrations") },
                    onOpenPlanner = { navController.navigate("planner") },
                    onOpenProactive = { navController.navigate("proactive") },
                    onOpenProjects = { navController.navigate("projects") },
                    onRequestNotificationPermission = onRequestNotificationPermission,
                )
            }
        }
    }
}
