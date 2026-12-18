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
    @Test
    fun `migration 1 to 3 preserves existing data and adds local schedules`() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val dbName = "migration-test.db"
        context.deleteDatabase(dbName)
        val file = context.getDatabasePath(dbName)
        file.parentFile?.mkdirs()
        val legacy = SQLiteDatabase.openOrCreateDatabase(file, null)
        legacy.execSQL(
            "CREATE TABLE `messages` (`id` TEXT NOT NULL, `conversationId` TEXT NOT NULL, " +
                "`role` TEXT NOT NULL, `content` TEXT NOT NULL, `createdAt` TEXT NOT NULL, " +
                "`clientMessageId` TEXT, `deliveryStatus` TEXT NOT NULL, PRIMARY KEY(`id`))"
        )
        legacy.execSQL(
            "CREATE TABLE `conversations` (`id` TEXT NOT NULL, `title` TEXT NOT NULL, " +
                "`lastMessageAt` TEXT, PRIMARY KEY(`id`))"
        )
        legacy.execSQL(
            "CREATE TABLE `handled_commands` (`commandId` TEXT NOT NULL, `status` TEXT NOT NULL, " +
                "`handledAt` INTEGER NOT NULL, PRIMARY KEY(`commandId`))"
        )
        legacy.execSQL(
            "INSERT INTO conversations (id, title, lastMessageAt) " +
                "VALUES ('c1', 'Existing chat', '2026-12-18T09:00:00Z')"
        )
        legacy.execSQL(
            "INSERT INTO messages (id, conversationId, role, content, createdAt, " +
                "clientMessageId, deliveryStatus) VALUES " +
                "('m1', 'c1', 'user', 'hello', '2026-12-18T09:00:00Z', 'cm1', 'confirmed')"
        )
        legacy.execSQL(
            "INSERT INTO handled_commands (commandId, status, handledAt) VALUES ('cmd1', 'done', 123)"
        )
        legacy.version = 1
        legacy.close()

        val db = Room.databaseBuilder(context, BlitzDatabase::class.java, dbName)
            .addMigrations(MIGRATION_1_2, MIGRATION_2_3)
            .allowMainThreadQueries()
            .build()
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
                assertEquals(1, db.dao().activeLocalSchedulesForOwner("user-a").size)
            }
        } finally {
            db.close()
            context.deleteDatabase(dbName)
        }
    }
}
