package com.blitz.app.planning

import com.blitz.app.auth.errorFrom
import com.blitz.app.core.AppResult
import com.blitz.app.core.network.BlitzApi
import com.blitz.app.data.model.Page
import com.blitz.app.data.model.PlanClarifyRequest
import com.blitz.app.data.model.PlanDraft
import com.blitz.app.data.model.PlanExecution
import com.blitz.app.data.model.PlanPreviewRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Plan previews are persisted server-side; execution goes through workflows. */
interface PlanningRepository {
    suspend fun preview(instruction: String): AppResult<PlanDraft>
    suspend fun clarify(id: String, answers: List<String>): AppResult<PlanDraft>
    suspend fun execute(id: String): AppResult<PlanExecution>
    suspend fun discard(id: String): AppResult<Unit>
    suspend fun get(id: String): AppResult<PlanDraft>
    suspend fun list(limit: Int = 50, offset: Int = 0): AppResult<Page<PlanDraft>>
}

class ApiPlanningRepository(private val api: BlitzApi) : PlanningRepository {
    private suspend fun <T> call(block: suspend () -> retrofit2.Response<T>): AppResult<T> =
        withContext(Dispatchers.IO) {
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

    override suspend fun preview(instruction: String): AppResult<PlanDraft> =
        call { api.previewPlan(PlanPreviewRequest(instruction)) }

    override suspend fun clarify(id: String, answers: List<String>): AppResult<PlanDraft> =
        call { api.clarifyPlan(id, PlanClarifyRequest(answers)) }

    override suspend fun execute(id: String): AppResult<PlanExecution> =
        call { api.executePlan(id) }

    override suspend fun discard(id: String): AppResult<Unit> = withContext(Dispatchers.IO) {
        try {
            val response = api.discardPlan(id)
            if (!response.isSuccessful) errorFrom(response) else AppResult.Success(Unit)
        } catch (exc: Exception) {
            AppResult.Failure(exc.message ?: "Network error")
        }
    }

    override suspend fun get(id: String): AppResult<PlanDraft> = call { api.plan(id) }

    override suspend fun list(limit: Int, offset: Int): AppResult<Page<PlanDraft>> =
        call { api.plans(limit, offset) }
}
