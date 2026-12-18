# BLITZ Android application

Kotlin + Jetpack Compose client for BLITZ. M5 is the first functional version.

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

## Limitations

No FCM push, no alarms/timers/reminders, no automation creation UI, no memory
centre, no OAuth providers. No emulator test run occurred in the build
environment; Compose tests were compiled into `app-debug-androidTest.apk` but
not executed.
