package com.blitz.app.projects

import com.blitz.app.auth.errorFrom
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.model.Project
import com.blitz.app.data.model.ProjectCreateRequest
import com.blitz.app.data.model.ProjectNoteRequest
import com.blitz.app.data.model.ProjectTaskNote
import com.blitz.app.data.model.ProjectTaskRequest
import com.blitz.app.data.model.ProjectVerifyRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Owner-scoped project operations; the backend enforces all authorization. */
interface ProjectsRepository {
    suspend fun list(): AppResult<List<Project>>
    suspend fun get(id: String): AppResult<Project>
    suspend fun create(title: String, goal: String, criteria: String): AppResult<Project>
    suspend fun addTask(projectId: String, title: String, kind: String): AppResult<Project>
    suspend fun approveTask(projectId: String, taskId: String): AppResult<Project>
    suspend fun completeTask(projectId: String, taskId: String, note: String): AppResult<Project>
    suspend fun retryTask(projectId: String, taskId: String): AppResult<Project>
    suspend fun pause(id: String): AppResult<Project>
    suspend fun resume(id: String): AppResult<Project>
    suspend fun cancel(id: String): AppResult<Project>
    suspend fun verify(id: String, note: String): AppResult<Project>
    suspend fun addNote(id: String, detail: String): AppResult<Project>
}

class ApiProjectsRepository(private val api: BlitzApi) : ProjectsRepository {
    private suspend fun call(
        block: suspend () -> retrofit2.Response<Project>,
    ): AppResult<Project> = withContext(Dispatchers.IO) {
        try {
            val response = block()
            if (!response.isSuccessful) {
                errorFrom(response)
            } else {
                response.body()?.let { AppResult.Success(it) }
                    ?: AppResult.Failure("Empty response")
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    override suspend fun list(): AppResult<List<Project>> = withContext(Dispatchers.IO) {
        try {
            val response = api.projects()
            if (!response.isSuccessful) errorFrom(response)
            else AppResult.Success(response.body()?.items ?: emptyList())
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    override suspend fun get(id: String): AppResult<Project> = call { api.project(id) }

    override suspend fun create(
        title: String,
        goal: String,
        criteria: String,
    ): AppResult<Project> = call {
        api.createProject(ProjectCreateRequest(title = title, goal = goal, completionCriteria = criteria))
    }

    override suspend fun addTask(
        projectId: String,
        title: String,
        kind: String,
    ): AppResult<Project> = call {
        api.addProjectTask(projectId, ProjectTaskRequest(title = title, kind = kind))
    }

    override suspend fun approveTask(projectId: String, taskId: String): AppResult<Project> =
        call { api.approveProjectTask(projectId, taskId) }

    override suspend fun completeTask(
        projectId: String,
        taskId: String,
        note: String,
    ): AppResult<Project> = call {
        api.completeProjectTask(projectId, taskId, ProjectTaskNote(note))
    }

    override suspend fun retryTask(projectId: String, taskId: String): AppResult<Project> =
        call { api.retryProjectTask(projectId, taskId) }

    override suspend fun pause(id: String): AppResult<Project> = call { api.pauseProject(id) }

    override suspend fun resume(id: String): AppResult<Project> = call { api.resumeProject(id) }

    override suspend fun cancel(id: String): AppResult<Project> = call { api.cancelProject(id) }

    override suspend fun verify(id: String, note: String): AppResult<Project> = call {
        api.verifyProject(id, ProjectVerifyRequest(note))
    }

    override suspend fun addNote(id: String, detail: String): AppResult<Project> = call {
        api.addProjectNote(id, ProjectNoteRequest(detail))
    }
}
