package com.blitz.app.workflow

import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.auth.errorFrom
import com.blitz.app.data.model.Approval
import com.blitz.app.data.model.Workflow
import com.blitz.app.data.model.WorkflowExecution
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

class WorkflowRepository(private val api: BlitzApi) {
    suspend fun list(): AppResult<List<Workflow>> = withContext(Dispatchers.IO) {
        try {
            val response = api.workflows()
            if (!response.isSuccessful) errorFrom(response)
            else AppResult.Success(response.body()?.items ?: emptyList())
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun detail(id: String): AppResult<Workflow> = withContext(Dispatchers.IO) {
        try {
            val response = api.workflow(id)
            if (!response.isSuccessful) errorFrom(response)
            else {
                val workflow = response.body()
                    ?: return@withContext AppResult.Failure("Empty workflow response")
                val executions = api.executions(id)
                AppResult.Success(
                    if (executions.isSuccessful) {
                        workflow.copy(status = executions.body()?.items?.firstOrNull()?.status ?: workflow.status)
                    } else workflow
                )
            }
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun executions(id: String): AppResult<List<WorkflowExecution>> =
        withContext(Dispatchers.IO) {
            try {
                val response = api.executions(id)
                if (!response.isSuccessful) errorFrom(response)
                else AppResult.Success(response.body()?.items ?: emptyList())
            } catch (exc: Exception) {
                AppResult.Failure(exc.message ?: "Network error")
            }
        }

    suspend fun approvals(): AppResult<List<Approval>> = withContext(Dispatchers.IO) {
        try {
            val response = api.approvals()
            if (!response.isSuccessful) errorFrom(response)
            else AppResult.Success(response.body()?.items ?: emptyList())
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    suspend fun decide(id: String, approve: Boolean): AppResult<Approval> =
        withContext(Dispatchers.IO) {
            try {
                val response = if (approve) api.approve(id) else api.reject(id)
                if (!response.isSuccessful) errorFrom(response)
                else {
                    val body = response.body()
                        ?: return@withContext AppResult.Failure("Empty approval response")
                    AppResult.Success(body)
                }
            } catch (exc: Exception) {
                AppResult.Failure(exc.message ?: "Network error")
            }
        }
}
