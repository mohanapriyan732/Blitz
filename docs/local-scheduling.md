# Local scheduling design (M6/M7)

Local alarms, timers and reminders run entirely on the Android device. They do
not depend on the backend, FCM or the Chief agent. Cloud automations (M4C) are a
separate mechanism.

## Architecture

```
User text
  -> AssistantViewModel.send()
     -> LocalActionParser (deterministic, injectable clock)
        -> typed LocalActionProposal (never executable by the LLM)
           -> LocalActionExecutor
              -> LocalScheduleRepository
                 -> Room local_schedules   (authoritative)
                 -> ScheduleDriver         (AlarmManager projection)
                 -> ScheduleNotifier      (local notifications)

AlarmManager broadcast
  -> LocalScheduleReceiver
     -> OccurrenceHandler
        -> owner check, stale-occurrence check
        -> notify (truthful result)
        -> advance recurring occurrence / finish one-time
        -> re-arm exactly one next occurrence
```

Room is authoritative. AlarmManager holds at most one PendingIntent per
schedule, always for the next occurrence. Everything else is reconstructed by
reconciliation.

## Room schema

`local_schedules` (schema version 4):

| Column | Meaning |
| --- | --- |
| `id` | Stable UUID derived from type, owner, zone, time, recurrence and (for reminders) label |
| `type` | ALARM, TIMER, REMINDER |
| `label` | User-facing label |
| `targetEpochMillis` | Next (or only) occurrence, UTC millis |
| `timezoneId` | IANA zone captured at creation |
| `durationMillis` | Timer duration only |
| `status` | scheduled, paused, delivered, missed, failed, cancelled |
| `exactRequested` | User asked for exact timing |
| `exactScheduled` | AlarmManager actually accepted an exact alarm |
| `ownerId` | Account id, or `local` while signed out |
| `recurrenceKind` | NONE, DAILY, WEEKLY, MONTHLY |
| `recurrenceWeekdays` | WEEKLY ISO days, e.g. `1,5` |
| `recurrenceDayOfMonth` | MONTHLY day, 1-31 |
| `recurrenceHour` / `recurrenceMinute` | Intended wall-clock time, DST-stable |
| `lastOccurrenceEpochMillis` | Last handled occurrence |
| `lastOutcome` | delivered, missed, blocked |
| `missedCount` | Skipped occurrences (capped accounting) |
| `createdAtMillis` / `updatedAtMillis` | Audit timestamps |

Migrations are forward-only: `MIGRATION_1_2` (create table), `MIGRATION_2_3`
(ownership + actual exactness + index names), `MIGRATION_3_4` (recurrence and
occurrence state; legacy `fired` becomes `missed` because `fired` never proved a
notification was displayed). A Robolectric test opens a real v1 and v3 database
and verifies that messages, conversations, handled commands and schedule rows
survive.

## Recurrence contract

Supported and nothing else:

- **Daily**: every day at a wall-clock time.
- **Weekly**: one or more ISO weekdays (Monday = 1).
- **Monthly**: a day 1-31.

Rules:

- Occurrences are wall-clock times in the **stored** IANA zone. A device
  timezone change does not re-anchor an existing schedule.
- DST gap: `java.time` shifts the occurrence forward (02:30 becomes 03:30).
- DST overlap: the earlier offset is used; the repeated wall time is not
  delivered twice.
- Monthly day missing from a month (31st in February, 29 February in non-leap
  years): that month is **skipped**, never clamped to the last day.
- Only the next occurrence is armed. After delivery the next one is computed
  and armed. There is no unbounded set of AlarmManager requests.
- Recurring timers are rejected by the parser and not representable.
- Recurrence is structured data; no free-form text is ever executed.

## Notification delivery semantics

What the app can actually know, in order:

1. **Occurrence scheduled** - Room holds the target and AlarmManager holds one
   PendingIntent carrying that occurrence.
2. **Occurrence broadcast received** - `OccurrenceHandler` ran for that id and
   occurrence.
3. **Notification submitted** - `NotificationManager.notify()` did not throw.
4. **Notification active** - `getActiveNotifications()` contains the id. The
   notifier reports success only after this check where the API allows it.
5. **User saw it** - not verifiable by Android; never claimed.

Persisted `status = delivered` means step 4 (UI label: "Notification posted"),
not that the user looked. `lastOutcome` distinguishes `posted`, `blocked`
(permission, channel disabled, or not active) and `missed` (time elapsed with
no handling). A blocked reminder is therefore distinguishable from a plain
missed occurrence.

## Account-switch race and residual behavior

Delivery and reconciliation share one process-wide Mutex. The owner is checked
before posting and again immediately after. If the account changed during
posting, the notification is retracted and nothing is persisted. The account
coordinator then reconciles under the same lock, cancelling every notification
id that may belong to a non-owner (including already-posted and terminal rows)
and the aggregate summary.

Residual: the session itself changes outside the lock, so for the microseconds
between the second check and the persist there is no notification left to leak
(the retraction already happened), and a notification posted by a concurrently
dying process could survive until the next reconciliation. Strict atomicity
would require the session mutation to participate in the same lock; it is not
claimed. No path exposes another account's content in the normal flow.

## Recurrence recovery boundaries

- Notification then persist is not atomic. A crash in between can cause a
  duplicate notification on retry (at-least-once), but never a silent skip:
  the row stays `scheduled` and is re-handled.
- Persist then re-arm is also not atomic. A crash in between leaves a future
  target without an alarm; the next reconciliation (startup, boot, time
  change, account change) re-arms it.
- A rejected re-arm sets `failed`, which the UI exposes with a Retry action;
  retry re-arms or advances without duplicating occurrences.
- Duplicate or concurrent broadcasts are serialized and rejected by the
  occurrence extra, so a recurring schedule advances exactly once.

## Account-switch policy (single active owner)

Policy: at any moment only the current owner's schedules are armed. The owner
is the signed-in user id, or `local` while signed out.

- Sign-in, sign-out and account switch trigger reconciliation through
  `LocalScheduleAccountCoordinator` observing `SessionManager.state`.
- Other owners' PendingIntents and notifications are **cancelled**, but rows
  are never deleted nor re-owned. Their status is unchanged.
- Returning to an account re-arms its future occurrences; occurrences that
  elapsed in the meantime are marked missed (or advanced for recurring).
- The `local` bucket (signed-out and legacy rows) is not transferred to a
  signed-in account. Legacy rows stay in `local`.
- A broadcast that arrives stale checks the current owner and refuses to show
  the notification.
- Trade-off: another account's alarm does not ring while it is signed out.
  This is deliberate: privacy wins over ringing an alarm that belongs to
  someone else. Schedules are retained and recoverable on sign-in.

## Missed-schedule policy

| Kind | Policy |
| --- | --- |
| One-time alarm | Marked `missed`; no retroactive ring |
| One-time reminder | Delivered late only within 30 minutes of the target, else `missed` |
| Recurring alarm | Advance to next future occurrence, count skipped, one summary |
| Recurring reminder | Same as recurring alarm |

Reconciliation posts **at most one** aggregate missed notification, never a
burst. Status is explicit: Scheduled, Delivered, Missed, Failed, Paused,
Cancelled. A notification is recorded as delivered only when
`NotificationManager` accepted it; a blocked notification is recorded as
`missed`/`blocked`.

## Permissions and Android behavior

- `SCHEDULE_EXACT_ALARM` (Android 12+): if denied or revoked, the driver falls
  back to `setAndAllowWhileIdle` and the UI says "Approximate timing". A
  `SecurityException` race also falls back to inexact instead of discarding the
  alarm. "Grant exact alarms" opens the system page for this package.
- `POST_NOTIFICATIONS` (Android 13+): checked at report and delivery time, plus
  channel importance. Denial is reported truthfully.
- `RECEIVE_BOOT_COMPLETED`: boot/timezone/time broadcasts enqueue a unique
  WorkManager resync with exponential backoff. Rows are retried if scheduling
  is rejected.
- Reboot: alarms are lost by Android and re-armed on resync. Because the
  database is credential-encrypted, this happens after first unlock.
- Force-stop: Android cancels alarms and blocks broadcasts until the app is
  opened again. Nothing can promise delivery after force-stop.
- Doze/OEM battery managers may delay inexact or even exact alarms. No exact
  delivery promise is made.
- No foreground service is used for countdowns. Timers are absolute
  timestamps rendered from the clock.

## PendingIntent identity

One PendingIntent per schedule: explicit receiver, unique action, data URI
`blitz://schedule/<id>`, request code `id.hashCode()`, `FLAG_IMMUTABLE`.
Cancellation uses `FLAG_NO_CREATE`. The intent carries the intended occurrence
millis; a stale or duplicate broadcast whose occurrence does not match the
stored target is ignored.

## Verification

JVM/Robolectric tests cover recurrence (daily, weekdays, selected days,
monthly, invalid months, leap years, DST gap/overlap, stored zone, advance with
cap), parser (recurrence phrases, ambiguity, recurring timer rejection,
ordinary conversation), repository (creation, duplicate prevention, pause,
resume, missed handling, grace delivery, account isolation, legacy bucket,
idempotent reconcile, exactness), occurrence delivery (duplicate/stale/owner
mismatch/paused/blocked/late/advance) and account switching. Instrumentation
APKs compile but no emulator or device is available in this environment, so
AlarmManager delivery, notifications, reboot and settings flows are verified
by the manual checklist in `android/README.md`, not claimed as tested.
