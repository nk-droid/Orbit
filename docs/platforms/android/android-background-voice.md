# Android background voice and Hey Orbit

1. [Documentation index](../../README.md)

Open Orbit, sign in, then use **Account and controls → Settings → Background conversation**. Allow microphone and notification permissions. Tap Orbit to start speaking, then switch to Chrome or another app. The active Firebase Live session continues, including spoken replies. Background mode is off by default. After enabling Hey Orbit once, the local listener stays available without Orbit’s screen open. Android may recover an already-armed listener after ordinary process reclamation during the same boot. A cold manual app launch never silently enables the microphone.

To use a wake phrase, enable **Account and controls → Settings → Hey Orbit · local wake phrase** while Orbit is visible. This also enables background conversations. Wait for **Say Hey Orbit**. Say **“Hey Orbit”** on its own, pause, and wait for the short ready tone before giving a request. The tone plays only after the Live microphone is ready; a connection failure displays an error instead. Android's microphone indicator remains visible while local standby is armed.

The **Orbit listening** notification identifies local standby, connecting, working, speaking, or Live listening. Tap it to return to Orbit. Its **Stop** button turns off both Live and local wake detection. **Stop all listening** in Orbit does the same. Ending just the conversation returns to local wake standby if it was armed. Typed input temporarily pauses an armed detector; it resumes after the typed reply finishes, without creating a Live microphone. After 30 seconds in the Live listening state without user input, work, or speaker output, an armed session closes Live and returns to local wake detection. Returning from Live starts a fresh model conversation; model history is not retained across this transition. Saved reminders remain available.

Android also supports voice/text requests to [open Chrome or a website](android-app-actions.md). A request made from the background uses a notification tap to open Chrome, while listening continues through the service.

## Wake and recovery flow

This diagram covers an explicitly armed **Hey Orbit** listener. A plain background conversation can continue without enabling the wake phrase.

```mermaid
stateDiagram-v2
    [*] --> Off
    Off --> Armed: User enables Hey Orbit while visible; permissions granted
    state Armed {
        [*] --> LocalStandby
        LocalStandby --> Connecting: Wake phrase accepted; release local microphone
        Connecting --> LiveListening: Live microphone ready; play ready tone
        LiveListening --> Working: User gives a request
        Working --> Speaking: Response audio queued
        Speaking --> LiveListening: Playback and echo tail finish
        LiveListening --> LocalStandby: 30 idle seconds; close Live
        LocalStandby --> TypedReply: Typed input pauses wake detector; microphone stays off
        TypedReply --> LocalStandby: Typed reply finishes
        Working --> LocalStandby: End conversation
        Speaking --> LocalStandby: End conversation
    }
    Armed --> Recovering: Android reclaims the process
    Recovering --> Armed: System service restart; same boot, account, and permissions valid
    Recovering --> Off: Recovery checks fail or restart is not supplied
    Armed --> Off: Stop, force-stop, reboot, account change, or permission/audio-focus loss
    note right of Off
        Opening Orbit alone never arms listening.
        Force-stop and reboot require explicit re-enabling.
    end note
```

Standby audio uses Vosk on the phone and is not uploaded. Activated Live microphone audio uses cloud Firebase AI Logic. Recovery only restores local wake detection; it does not replay a command or restore the old Live conversation. Home, another app, or dismissing Recents can leave the armed service running with its visible Stop notification.

## Audio, lifecycle, and account boundaries

- Standby uses the bundled Vosk English model on this phone. Standby audio and recognition results are discarded in memory, without uploads or recordings. After activation, microphone audio goes to Firebase AI Logic, as in normal voice mode. Detection ends and releases its microphone before Live capture starts.
- The existing speaker reply guard stays enabled by default. The ready tone is also suppressed in the captured audio. **Allow voice interruptions** still controls talk-over behavior.
- Wake mode activates voice without forcibly opening an activity over another app or unlocking the phone. Tap the notification to open the interface. Google writes still require review on their task cards; background speech cannot approve them.
- Switching apps or swiping Orbit's card out of recent apps leaves an explicitly started listening service running, with its notification. Sign-out/account change, notification Stop, or losing Live audio focus ends listening and disarms wake detection. Android's active-app Stop or Force stop also ends it. The service uses Android’s sticky foreground-service recovery only for a previously armed, account-bound wake listener in the same boot. Force-stop, Android’s user Stop, and reboot are hard stops: listening stays off until you explicitly enable it again. Boot handling clears the recovery ticket and restores reminder alarms only; it never starts microphone listening.
- A microphone foreground service is started while Orbit is visible, after permissions. It holds a partial wake lock while explicitly running so recognition can continue with the screen off. This uses CPU and battery; it is not a low-power hardware hotword detector. Android microphone privacy controls, competing microphone users, and Samsung battery/process restrictions still apply. Android may recreate an already-started sticky service after ordinary process reclamation; recovery requires matching boot/account consent, valid microphone and notification permissions, and no user-stop exit reason. If those checks fail, it stays off. Samsung battery restrictions can still prevent recovery.
- Notification permission and an enabled listening channel are required by Orbit's UI so background use has a visible Stop control. Denying microphone access still leaves foreground typed chat available. No Accessibility service, device-admin role, overlay, or default-assistant role is required.


## When listening continues

| What happens | Hey Orbit behavior |
| --- | --- |
| Home, another app, screen off, or dismiss Orbit from Recents | The armed foreground listener continues |
| Android reclaims the process during the same boot | If Android restarts the sticky service, verify the saved account/boot consent and return to local standby; recovery timing is controlled by Android |
| Notification Stop, disabling Hey Orbit, sign-out, or permission loss | Disarm and clear recovery consent |
| Force-stop or Android’s active-app Stop | Stay off; reopening Orbit alone does not re-arm it |
| Phone reboot | Stay off; explicitly enable Hey Orbit again |

Only a system service-restart callback can recover the saved consent. A normal activity launch or a broadcast cannot consume it. Recovery restarts local wake detection; it does not reconnect a lost Live conversation or replay voice commands. Any durable reminder outbox continues using its existing operation IDs.

This provides software wake listening with the microphone indicator and notification. It does not use Google’s hardware hotword path. Reference: [Android sticky foreground-service behavior](https://developer.android.com/reference/android/app/Service#START_STICKY).

## Wake accuracy and model delivery

This prototype uses Vosk's constrained English recognizer, with `hey orbit` and an unknown-word path. Only complete two-word results with both word confidences at least 0.75 activate Live. Partial transcripts and the word `orbit` alone do not activate it. Detection is not speaker verification; another person or media saying the phrase can activate it. Room noise, distance, and accents need testing on the actual phone. Speak the wake phrase separately rather than attaching the request to the same utterance.

The first Android build downloads the pinned `vosk-model-small-en-us-0.15` archive (about 39 MiB) using `scripts/prepare-wake-model.py`, verifies its SHA-256, and stages it under ignored generated assets. Subsequent builds reuse the download. Python 3 and internet access are needed for the first build; Android Studio and an NDK installation are unnecessary. Android extracts about 68 MiB to private, non-backed-up storage on the first wake activation. The APK also contains the compressed model and native Vosk/JNA libraries. Leave enough free space for Android's installation headroom.

The APK defaults to ARM64, matching the S23 FE, to avoid packaging unused native libraries for other processors. For an x86-64 emulator, set `ORG_GRADLE_PROJECT_orbitAbis=x86_64` when running the build script. A comma-separated override can package multiple supported ABIs.

Vosk and this model use Apache 2.0; see [third-party notices](../../../frontends/android/THIRD_PARTY_NOTICES.md). The model is a bundled asset, not downloaded by the phone at runtime. The wake feature is Android-only; web, macOS and iOS require explicit input to start Live. It does not require changing the phone’s default digital assistant.

## Checks

Build and install as usual:

```sh
./scripts/run-android.sh
```

The JVM policy tests cover exact phrase/confidence rejection, service lifetime, and idle-return behavior:

```sh
cd frontends/android
GRADLE_USER_HOME="$PWD/.cache/gradle" ./gradlew --no-daemon --max-workers=1 :app:testDebugUnitTest
```

The debug app also provides an explicit offline decoder check using bundled synthetic speech, without microphone capture or Firebase calls:

```sh
adb shell am start -n com.orbit.app/.MainActivity --ez check_wake true
adb logcat -d -s OrbitWakeCheck:I '*:S'
```

It checks US and Indian English synthetic wake phrases, ordinary speech, and `orbit` alone. It skips when listening is already active. Debug fixtures and the decoder diagnostic are excluded from release builds. On the S23 FE, all four offline decoder cases passed. JVM tests for listening policy, same-boot recovery boundaries, browser targets, and device time, the debug APK build, and release Kotlin compilation also passed. A real local wake activation followed by a Firebase PCM reply was also observed with zero playback underruns. The final service stayed foreground in confirmed local wake standby, with microphone capture running after Home and after removal of Orbit’s task. The user then confirmed that Hey Orbit activates from outside the app and the Chrome command opens Chrome. The same-boot recovery build was installed and tested on the S23 FE: killing only Orbit’s process (without force-stop) caused Android to recreate the foreground service and restore local wake standby with recording active, while Orbit’s screen stayed closed. A separate force-stop test left the service/microphone off; reopening Orbit alone also kept them off and cleared stale consent. Reboot prevention is covered by the boot-count guard, boot-ticket clearing, and policy tests; the phone was not rebooted for this check. All 10 Android JVM tests and debug/release compilation passed. Synthetic checks do not establish real-room wake accuracy. Device acceptance should cover waking from another app, a locked screen, long replies, notification Stop, denied permissions, sign-out, a phone call, and app dismissal.

References: [Android foreground service types](https://developer.android.com/develop/background-work/services/fgs/service-types#microphone), [background start restrictions](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start#wiu-restrictions), [Android audio focus](https://developer.android.com/media/optimize/audio-focus), [Vosk Android example](https://github.com/alphacep/vosk-android-demo), [Vosk models and licenses](https://alphacephei.com/vosk/models).
