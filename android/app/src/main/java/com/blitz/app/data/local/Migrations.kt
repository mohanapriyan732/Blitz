package com.blitz.app.data.local

import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase

/** Adds M6 local schedule persistence without dropping existing data. */
val MIGRATION_1_2 = object : Migration(1, 2) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS local_schedules (
                id TEXT NOT NULL PRIMARY KEY,
                type TEXT NOT NULL,
                label TEXT NOT NULL,
                targetEpochMillis INTEGER NOT NULL,
                timezoneId TEXT NOT NULL,
                durationMillis INTEGER,
                status TEXT NOT NULL,
                exactRequested INTEGER NOT NULL,
                createdAtMillis INTEGER NOT NULL,
                updatedAtMillis INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS index_local_schedules_targetEpochMillis " +
                "ON local_schedules(targetEpochMillis)"
        )
    }
}

/** Adds per-account ownership and actual exact-alarm state to local schedules. */
val MIGRATION_2_3 = object : Migration(2, 3) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL(
            "ALTER TABLE local_schedules ADD COLUMN exactScheduled INTEGER NOT NULL DEFAULT 0"
        )
        db.execSQL(
            "ALTER TABLE local_schedules ADD COLUMN ownerId TEXT NOT NULL DEFAULT 'local'"
        )
        db.execSQL("DROP INDEX IF EXISTS index_local_schedules_target")
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS index_local_schedules_targetEpochMillis " +
                "ON local_schedules(targetEpochMillis)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS index_local_schedules_ownerId " +
                "ON local_schedules(ownerId)"
        )
    }
}
