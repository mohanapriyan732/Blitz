"""Database lifecycle and transaction semantics."""

import pytest

from app.db import Database, DatabaseUnavailable


async def test_transaction_commits(db, users):
    async with db.transaction() as conn:
        row = await conn.fetchrow(
            """
            insert into public.memories (user_id, kind, content, source)
            values ($1, 'fact', 'kept', 'manual')
            returning id
            """,
            users["alice"],
        )
    async with db.connection() as conn:
        assert (
            await conn.fetchval("select content from public.memories where id = $1", row["id"])
            == "kept"
        )


async def test_transaction_rolls_back_on_exception(db, users):
    with pytest.raises(RuntimeError):
        async with db.transaction() as conn:
            await conn.execute(
                """
                insert into public.memories (user_id, kind, content, source)
                values ($1, 'fact', 'discarded', 'manual')
                """,
                users["alice"],
            )
            raise RuntimeError("simulated failure after the write")

    async with db.connection() as conn:
        assert await conn.fetchval("select count(*) from public.memories") == 0


async def test_unreachable_database_degrades_safely():
    database = Database(
        "postgresql://postgres@127.0.0.1:1/postgres",
        acquire_timeout=0.5,
        retry_seconds=0,
    )
    await database.start()  # must not raise
    assert await database.ping() is None
    with pytest.raises(DatabaseUnavailable):
        async with database.connection():
            pass
    await database.close()


async def test_missing_database_url_is_unavailable():
    database = Database("")
    await database.start()
    with pytest.raises(DatabaseUnavailable):
        async with database.connection():
            pass
    await database.close()
