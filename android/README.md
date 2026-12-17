# Android app (planned)

Kotlin + Jetpack Compose client for BLITZ. Not implemented yet (milestone M5).

Planned responsibilities:

- Conversation UI and voice interaction (`SpeechRecognizer` input,
  `TextToSpeech` output) during an explicit, visible voice session.
- Local device tools: alarms (`AlarmManager` with exact-alarm permission
  checks), timers, reminders; rescheduling after reboot.
- FCM data-message handling and notification channels.
- Room cache for offline reads and queued actions.
- Auth via Supabase; only the anon key and the user's session ever ship here.

Design references: `docs/architecture.md`, `docs/tool-registry.md`
(device tools), `docs/security-model.md`.

Requirements: JDK 17+, Android Studio with a recent Android SDK. The current
machine has Java 8 only - install a modern JDK before starting M5.
