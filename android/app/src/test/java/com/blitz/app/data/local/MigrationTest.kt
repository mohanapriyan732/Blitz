package com.blitz.app.data.local

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], application = android.app.Application::class)
class MigrationTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()

    private fun createLegacyBase(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE `messages` (`id` TEXT NOT NULL, `conversationId` TEXT NOT NULL, " +
                "`role` TEXT NOT NULL, `content` TEXT NOT NULL, `createdAt` TEXT NOT NULL, " +
                "`clientMessageId` TEXT, `deliveryStatus` TEXT NOT NULL, PRIMARY KEY(`id`))"
        )
        db.execSQL(
            "CREATE TABLE `conversations` (`id` TEXT NOT NULL, `title` TEXT NOT NULL, " +
                "`lastMessageAt` TEXT, PRIMARY KEY(`id`))"
        )
        db.execSQL(
            "CREATE TABLE `handled_commands` (`commandId` TEXT NOT NULL, `status` TEXT NOT NULL, " +
                "`handledAt` INTEGER NOT NULL, PRIMARY KEY(`commandId`))"
        )
        db.execSQL(
            "INSERT INTO conversations (id, title, lastMessageAt) " +
                "VALUES ('c1', 'Existing chat', '2026-12-18T09:00:00Z')"
        )
        db.execSQL(
            "INSERT INTO messages (id, conversationId, role, content, createdAt, " +
                "clientMessageId, deliveryStatus) VALUES " +
                "('m1', 'c1', 'user', 'hello', '2026-12-18T09:00:00Z', 'cm1', 'confirmed')"
        )
        db.execSQL(
            "INSERT INTO handled_commands (commandId, status, handledAt) VALUES ('cmd1', 'done', 123)"
        )
    }

    private fun open(): BlitzDatabase = Room.databaseBuilder(
        context, BlitzDatabase::class.java, DB_NAME,
    ).addMigrations(MIGRATION_1_2, MIGRATION_2_3, MIGRATION_3_4)
        .allowMainThreadQueries()
        .build()

    @Test
    fun `migration 1 to 4 preserves existing data and adds local schedules`() {
        context.deleteDatabase(DB_NAME)
        val file = context.getDatabasePath(DB_NAME)
        file.parentFile?.mkdirs()
        val legacy = SQLiteDatabase.openOrCreateDatabase(file, null)
        createLegacyBase(legacy)
        legacy.version = 1
        legacy.close()

        val db = open()
        try {
            runBlocking {
                val conversations = db.dao().conversations()
                assertEquals(1, conversations.size)
                assertEquals("Existing chat", conversations.first().title)
                val messages = db.dao().messages("c1")
                assertEquals(1, messages.size)
                assertEquals("hello", messages.first().content)
                assertEquals(1, db.dao().wasHandled("cmd1"))

                val schedule = LocalScheduleEntity(
                    id = "s1",
                    type = "ALARM",
                    label = "Wake",
                    targetEpochMillis = 1_000L,
                    timezoneId = "UTC",
                    ownerId = "user-a",
                    exactScheduled = true,
                )
                db.dao().upsertLocalSchedule(schedule)
                val loaded = db.dao().ownedLocalSchedule("s1", "user-a")
                assertEquals("Wake", loaded?.label)
                assertTrue(loaded?.exactScheduled == true)
                assertEquals("NONE", loaded?.recurrenceKind)
                assertEquals(1, db.dao().activeLocalSchedulesForOwner("user-a").size)

                // Owner-scoped SQL: another account can neither read nor mutate it.
                assertEquals(null, db.dao().ownedLocalSchedule("s1", "user-b"))
                db.dao().setOwnedLocalScheduleStatus("s1", "cancelled", 9L, "user-b")
                assertEquals("scheduled", db.dao().localSchedule("s1")?.status)
                db.dao().setOwnedLocalScheduleStatus("s1", "paused", 9L, "user-a")
                assertEquals("paused", db.dao().localSchedule("s1")?.status)
            }
        } finally {
            db.close()
            context.deleteDatabase(DB_NAME)
        }
    }

    @Test
    fun `migration 3 to 4 preserves schedules and maps fired to missed`() {
        context.deleteDatabase(DB_NAME)
        val file = context.getDatabasePath(DB_NAME)
        file.parentFile?.mkdirs()
        val legacy = SQLiteDatabase.openOrCreateDatabase(file, null)
        createLegacyBase(legacy)
        legacy.execSQL(
            """
            CREATE TABLE local_schedules (
                id TEXT NOT NULL PRIMARY KEY,
                type TEXT NOT NULL,
                label TEXT NOT NULL,
                targetEpochMillis INTEGER NOT NULL,
                timezoneId TEXT NOT NULL,
                durationMillis INTEGER,
                status TEXT NOT NULL,
                exactRequested INTEGER NOT NULL,
                exactScheduled INTEGER NOT NULL,
                ownerId TEXT NOT NULL,
                createdAtMillis INTEGER NOT NULL,
                updatedAtMillis INTEGER NOT NULL
            )
            """.trimIndent()
        )
        legacy.execSQL(
            "CREATE INDEX index_local_schedules_targetEpochMillis " +
                "ON local_schedules(targetEpochMillis)"
        )
        legacy.execSQL(
            "CREATE INDEX index_local_schedules_ownerId ON local_schedules(ownerId)"
        )
        legacy.execSQL(
            "INSERT INTO local_schedules (id, type, label, targetEpochMillis, timezoneId, " +
                "durationMillis, status, exactRequested, exactScheduled, ownerId, " +
                "createdAtMillis, updatedAtMillis) VALUES " +
                "('old', 'REMINDER', 'Legacy', 5000, 'UTC', NULL, 'fired', 0, 1, " +
                "'user-a', 1, 2)"
        )
        legacy.version = 3
        legacy.close()

        val db = open()
        try {
            runBlocking {
                val row = db.dao().localSchedule("old")!!
                assertEquals("missed", row.status) // fired never proved delivery
                assertEquals("user-a", row.ownerId)
                assertTrue(row.exactScheduled)
                assertEquals("NONE", row.recurrenceKind)
                assertEquals(0, row.missedCount)
                assertEquals(null, row.recurrenceWeekdays)

                db.dao().upsertLocalSchedule(
                    row.copy(
                        status = "scheduled",
                        recurrenceKind = "WEEKLY",
                        recurrenceWeekdays = "1,5",
                        recurrenceHour = 19,
                        recurrenceMinute = 0,
                    )
                )
                val updated = db.dao().localSchedule("old")!!
                assertEquals("WEEKLY", updated.recurrenceKind)
                assertEquals("1,5", updated.recurrenceWeekdays)
                assertEquals(1, db.dao().conversations().size)
            }
        } finally {
            db.close()
            context.deleteDatabase(DB_NAME)
        }
    }

    private companion object {
        const val DB_NAME = "migration-test.db"
    }
}
