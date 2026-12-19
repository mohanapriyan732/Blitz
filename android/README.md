# BLITZ Android application

Kotlin + Jetpack Compose client for BLITZ (Android-only track, M16 complete).

## Neon Rain UI (Cyberpunk Command Centre)

The app uses a neon-dark identity: near-black background (`#030305`), electric
cyan (`#20E6FF`) and neon pink (`#FF3D9A`) accents, muted cool-grey text, thin
blue-grey borders, monospaced terminal text and restrained bloom. A legible
light scheme remains available from Settings → Dark theme.

- **Startup**: a short (~2 s), skippable animated BLITZ title over diagonal
  rain, with staggered reveal, slow partial letter flicker and a stabilized
  glow, then a crossfade into the app.
- **Agent Activity terminal** (Assistant screen): rows are derived from real
  workflow, approval and notification records plus the live assistant state
  (streaming / local action / error). It is collapsible, bounded, refreshed
  only on open or tap, and shows honest empty, loading, disconnected and error
  states. Notification bodies are never shown; text is redacted and truncated.
- **Reduced motion**: Settings → Neon animations, combined with Android's
  animator duration scale. Rain pauses when the app is backgrounded; animation
  updates happen in the draw phase only.
- **Theme tokens**: `ui/theme/Colors.kt`, `Theme.kt`, `Neon.kt`; components in
  `ui/neon/`.

There is no live web URL for this UI - it is a native Android app. Build,
install and verify locally:

```powershell
cd android
.\gradlew.bat :app:assembleDebug
adb install -r app\build\outputs\apk\debug\app-debug.apk
```

The API base URL is configured in `android/local.properties`
(`http://10.0.2.2:8000/` from the emulator). Start the backend locally:

```powershell
cd cloud/api
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --env-file ../../.env
```

API docs are then at `http://localhost:8000/docs` (local only, no public
deployment is configured for this repository).

## Build

Requirements: JDK 17+, Android SDK platform 35 + build-tools 35.0.0.
`minSdk = 26` is chosen because the command expiry validator uses `java.time`
(API 26+) and notification channels are required on Android 8+; it also keeps
Compose/WorkManager dependency requirements comfortable.

Create `android/local.properties` (gitignored) from `local.properties.example`:

```properties
sdk.dir=<path to Android SDK>
blitz.apiBaseUrl=http://10.0.2.2:8000/
blitz.supabaseUrl=https://<project>.supabase.co
blitz.supabaseAnonKey=<public anon key>
```

Never put a service-role key, LLM provider key or internal worker secret here.

### Firebase / FCM configuration (optional)

Without Firebase the app builds and runs; push registration is simply inert.

1. Create a Firebase project (free Spark plan is enough) and add an Android app
   with package name `com.blitz.app`.
2. Download `google-services.json` and place it at
   `android/app/google-services.json`. It is gitignored and must never be
   committed. When present, the Google Services Gradle plugin is applied
   automatically; when absent, it is skipped.
3. Server side: Firebase Console → Project settings → Service accounts →
   Generate new private key. Put the JSON (or its path) in the server-only
   `FCM_SERVICE_ACCOUNT_JSON` and set `FCM_PROJECT_ID`.
4. The Android app only ever holds the public Firebase project config. The
   service-account credential stays on the server.

Token lifecycle: the app registers the FCM token against its current device
after sign-in and whenever Firebase rotates it (`onNewToken` → durable
WorkManager sync). Signing out deactivates the device and revokes the token;
registering the same token on another account detaches it from the old row, so
the previous account cannot receive pushes for that installation.

```powershell
.\gradlew.bat :app:testDebugUnitTest
.\gradlew.bat :app:assembleDebug
.\gradlew.bat :app:assembleDebugAndroidTest
```

Emulator tests require a running emulator/device:

```powershell
.\gradlew.bat :app:connectedDebugAndroidTest
```

## Architecture

```
app/src/main/java/com/blitz/app/
├── BlitzApplication.kt        AppContainer (repositories) + context holder
├── auth/                      Supabase sign-in, session, Keystore storage,
│                              AuthInterceptor + AuthAuthenticator (401 refresh)
├── core/network/              Retrofit interfaces, OkHttp, SSE client
├── data/local/                Room: messages, conversations, handled commands
├── data/model/                Kotlinx-serialization DTOs (snake_case)
├── conversation/              ConversationRepository, SSE parser, AssistantViewModel
├── voice/                     push-to-talk SpeechRecognizer + TextToSpeech
├── workflow/                  Activity/Approvals repositories + ViewModels
├── notifications/             in-app notification repository + ViewModel
├── memory/                    Memory centre repository + ViewModel
├── devicecommands/            command contract, validator, WorkManager poller
├── settings/                  DataStore preferences + SettingsViewModel
└── ui/                        navigation, screens, Material 3 theme
```

Screens never perform networking or database access directly. ViewModels expose
immutable `StateFlow` state with loading / empty / error / success states.

## Authentication

Supabase Auth `/auth/v1/token` (password grant, then refresh-token grant) using
the **public anon key**. Access and refresh tokens are stored in
`EncryptedSharedPreferences` backed by the Android Keystore. On 401 the
`AuthAuthenticator` refreshes once and retries; a failed refresh clears the
session and returns the user to sign-in. On sign-out the registered device is
deactivated through `DELETE /v1/devices/{id}` before local data is cleared.

## Voice

- Push-to-talk only; no always-listening microphone or wake word.
- `RECORD_AUDIO` is requested when the user starts listening.
- `VoiceController` requests language hints, prefers on-device recognition when
  the platform offers it (`SpeechRecognizer.isOnDeviceRecognitionAvailable`,
  API 31+) and reports whether recognition is on-device or may use the device's
  speech service. Turn-detection silence hints are best effort: the recognizer
  may ignore them.
- `SpeechController` streams replies sentence by sentence while SSE text
  arrives (`SpeechChunker`), queues utterances, and supports stop/barge-in.
- Starting to listen stops speech. "Stop speech" and "Cancel response" are
  explicit controls; the text chat stays fully functional if voice fails.
- Voice settings (spoken replies, language tag, speech rate) live in Settings.
- `VoiceSessionMachine` and `SpeechChunker` are pure and covered by JVM tests.
  Real microphone/TTS behavior was not tested on a device.
- Recognized text is placed in an editable field for review before sending.
- TextToSpeech reads replies when the preference is enabled, with stop control.

Offline speech recognition is not promised; availability depends on the device.

## Streaming

SSE from `POST /v1/conversations/{id}/chat/stream` is parsed incrementally by
`SseParser`: events are split on blank lines across arbitrary network read
boundaries, with a final `flush()` for unterminated events. Assistant text is
shown only when a real `delta` event arrives; a `done` event persists the
confirmed message. Failures keep the user's text and offer retry with the same
`client_message_id`, so a reconnect never fabricates or duplicates a reply.

## Device commands

Only `device.notification.show` is implemented (safe, no exact-alarm
permission). Other allowlisted cloud tools are reported as failures to the
backend. Commands are polled by WorkManager at most every 15 minutes while
connected, deduplicated by command id in Room, and acknowledged only after the
Android action reports success. Expired commands are never executed. Arbitrary
shell/code execution is impossible by design.

## Device-command execution guarantees

Execution is **at-least-once, not exactly-once**. The handled-command row is
written after the Android action and before the ack. If the process dies
between the action and the Room write, or if the ack fails and the marker is
removed, the next poll can repeat the action (e.g. show the notification
again). The server also keeps the command pending until an authenticated ack
arrives. This is the deliberate trade-off: a command is never marked
successful before the Android action actually succeeds, and duplicates are
limited to the one safe action we support.

Commands expire server-side; expired commands are never executed. Polling is
unique WorkManager work (15 min minimum, connected network only), so retries
and process death cannot create duplicate workers.

Permissions: `POST_NOTIFICATIONS` on Android 13+ for shown notifications;
`RECORD_AUDIO` for voice; `RECEIVE_BOOT_COMPLETED` only to re-schedule the
WorkManager poller on older Android versions.

## Security dependency note

`androidx.security:security-crypto:1.1.0` is the latest stable release, but
`EncryptedSharedPreferences` and `MasterKey` are marked deprecated in that
release. They remain functional; migration will be required when the APIs are
removed (for example, to direct Android Keystore `Cipher`-backed file storage
or Credential Manager). The app uses only these stable-but-deprecated APIs and
no alpha dependencies.

## Local actions (M6/M7)

Local scheduling is Room-authoritative (schema v4). Full design, recurrence
contract, account-switch policy and missed-schedule policy:
[docs/local-scheduling.md](../docs/local-scheduling.md).

Short version: `local_schedules` stores the schedule definition, absolute UTC
next occurrence, stored IANA zone, owner account, status and recurrence.
AlarmManager is a projection of the next occurrence. A broadcast is handled by
`OccurrenceHandler`, which verifies owner and occurrence, reports notification
outcomes truthfully, advances recurring schedules and re-arms one occurrence.
App start, boot, timezone/manual-clock changes, sign-in/out and returning from
exact-alarm settings reconcile idempotently.

Account policy: only the signed-in account (or `local` while signed out) stays
armed. Other accounts' alarms and notifications are cancelled but their rows
are retained, never re-owned or deleted.

Recurrence: daily, weekly on chosen weekdays, monthly on a day (months lacking
that day are skipped). Timers remain one-time. Exact alarms require
`SCHEDULE_EXACT_ALARM` on Android 12+; denial or revocation falls back to
inexact timing and is labeled as approximate. No action is reported successful
before AlarmManager accepts it.

Permissions: `SCHEDULE_EXACT_ALARM`, `POST_NOTIFICATIONS`,
`RECEIVE_BOOT_COMPLETED`. No foreground service is used for countdowns.

### Manual device checklist (not yet executed here)

No emulator or physical device is available in this environment. On a device:

1. Create an alarm 2 minutes ahead; verify an exact notification when the app
   is closed and the screen is locked.
2. Deny exact alarms: create another alarm; verify "Approximate timing" and
   that it still fires (possibly late).
3. Revoke exact alarms in Settings, return to the Schedule screen; verify the
   status refreshes and schedules remain recoverable.
4. Create a daily recurring alarm at +2 minutes; verify two consecutive
   occurrences and that only one PendingIntent exists.
5. Pause it, wait past the time, resume; verify the next occurrence is future.
6. Cancel it; verify no later notification arrives.
7. Reboot, unlock; verify future schedules are re-armed.
8. Change the device timezone; verify the stored schedule keeps its IANA zone
   and the next occurrence is recomputed.
9. Sign in as A, create a reminder, sign out, sign in as B; verify B cannot
   see or cancel it and no A notification appears.
10. Sign back in as A; verify the schedule is listed and a future one is armed.

## Limitations

No FCM push, no recurrence editing UI (cancel + recreate), no automation
creation UI, no OAuth providers. Local action chat still requires an active
conversation, and local exchanges are stored only in Room. Another account's
alarms do not ring while it is signed out. No emulator or physical device test
run occurred in the build environment; Compose and instrumentation APKs compile
but were not executed.

## Memory centre (M8)

Settings → Memory opens the memory management centre. It lists the signed-in
user's memories with category filters, full-text search, archived view, origin
(Explicit / Inferred / Corrected) and inferred confidence. Users can edit or
correct a memory, archive it, delete it (soft or permanent, with confirmation),
clear all memories (explicit confirmation) and toggle automatic extraction.
The Android client only calls the backend API - it never accesses the database.
Loading, empty, error and retry states are implemented; the screen uses the
existing Graphite / Midnight Navy / Electric Cobalt theme in both modes.

`MemoryViewModel` is covered by JVM tests with a fake repository (load, filter,
search, edit, archive, delete, clear-all confirmation, preference persistence,
error/retry, inferred metadata). No Compose UI instrumentation test was run.

## Integrations (M10)

Settings → Integrations connects a Google account. The screen lists connection
status and account email, opens the OAuth URL in the system browser, refreshes
on return, and disconnects with confirmation. Tokens never reach Android; the
`blitz://integrations` deep link returns from the browser. `IntegrationsViewModel`
is covered by JVM tests with a fake repository.

## Planning (M11)

Settings → Plan a task opens a plan-preview screen: enter a request, preview the
validated plan (goal, intent, risk, constraints, steps, dependencies, approval
steps), answer clarification questions if BLITZ needs more information, then
explicitly run or discard it. Nothing executes before confirmation, and
execution goes through the durable workflow engine. `PlanningViewModel` is
covered by JVM tests with a fake repository.

## Proactive suggestions (M12)

Settings → Proactive suggestions shows grounded suggestions (approvals,
workflows, goals/projects, automations, calendar conflicts) with their reason
and a Dismiss action, plus controls for the master switch, categories, quiet
hours and the daily push cap. Security boundaries stay server-side; the app
only calls the authenticated API. `ProactiveViewModel` is covered by JVM tests.

## Projects (M14)

Settings → Projects lists durable long-running projects and opens a detail view
with progress, milestones, tasks, history and controls: create, add manual or
agent tasks, approve, complete, retry, pause, resume, cancel (confirmed), save a
note, and verify completion against written criteria with evidence. The backend
enforces ownership and completion rules; `ProjectsViewModel` is covered by JVM
tests.
