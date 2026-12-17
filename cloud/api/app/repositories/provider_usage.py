"""Provider usage ledger: one row per LLM provider attempt.

Token counts are stored only when the provider reported them. No cost is
computed because no reliable pricing configuration exists yet.
"""

from uuid import UUID

import asyncpg

from app.llm import ProviderAttempt

_INSERT = """
insert into public.provider_usage
    (user_id, provider, model, task_class, tokens_in, tokens_out,
     latency_ms, status, error_code)
values ($1, $2, $3, $4, $5, $6, $7, $8, $9)
"""


async def record_attempts(
    conn: asyncpg.Connection,
    user_id: UUID | None,
    attempts: list[ProviderAttempt],
    *,
    task_class: str = "chat",
) -> None:
    if not attempts:
        return
    rows = [
        (
            user_id,
            attempt.provider,
            attempt.model,
            task_class,
            attempt.usage.input_tokens if attempt.usage else None,
            attempt.usage.output_tokens if attempt.usage else None,
            attempt.latency_ms,
            attempt.status,
            attempt.error_code,
        )
        for attempt in attempts
    ]
    await conn.executemany(_INSERT, rows)


async def record_failure(
    conn: asyncpg.Connection,
    user_id: UUID | None,
    *,
    provider: str,
    model: str,
    task_class: str,
    error_code: str,
    latency_ms: int | None = None,
) -> None:
    await conn.execute(
        _INSERT,
        user_id,
        provider,
        model,
        task_class,
        None,
        None,
        latency_ms,
        "failed",
        error_code,
    )


async def count_succeeded_today(conn: asyncpg.Connection, user_id: UUID) -> int:
    """Successful AI generations for the user in the current UTC day."""
    return await conn.fetchval(
        """
        select count(*)
          from public.provider_usage
         where user_id = $1
           and status = 'succeeded'
           and created_at >= date_trunc('day', now() at time zone 'utc') at time zone 'utc'
        """,
        user_id,
    )
