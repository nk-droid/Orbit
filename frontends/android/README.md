# Orbit Android client

Orbit for Android phones: Kotlin, Jetpack Compose and the Firebase Android SDK (BoM 35.2.0, `firebase-ai`, `firebase-auth`, App Check). The separate `firebase-ai-ondevice` 16.0.0-beta08 dependency supplies Nano support. Voice and typed chat connect straight to Gemini Live through Firebase AI Logic; account data goes through the [backend](../../backend/README.md).

Android-only features: background conversation (a microphone foreground service), offline "Hey Orbit" wake word (Vosk), native Chrome launch, and on-device screen awareness with Gemini Nano through Firebase AI Logic on supported AICore devices, or FastVLM-0.5B through LiteRT-LM.

A fresh checkout needs [Firebase registration/debug tokens](../../docs/getting-started/firebase.md), [SDK/phone setup](../../docs/platforms/android/android-vscode.md) and a [reachable backend](../../docs/getting-started/running.md#network-and-device-connections). The [usage guide](../../docs/getting-started/using-orbit.md) covers first-use checks.

## Requirements

- JDK 17 and the Android command-line SDK (default `$HOME/Library/Android/sdk`). Android Studio is optional.
- An arm64 phone (`arm64-v8a` only by default), Android 8.0 / API 26 or later; the app targets API 36
- Local Firebase configuration (see below)

## Build and run

From the repository root:

```sh
./scripts/run-android.sh --build-only   # build the debug APK, no phone needed
./scripts/run-android.sh                # build, install and open on one connected, authorized phone
ANDROID_SERIAL=YOUR_SERIAL ./scripts/run-android.sh   # choose a phone when several are connected
```

The script also runs `adb reverse tcp:8000 tcp:8000`, so the app reaches the backend at `http://127.0.0.1:8000/api` over USB or Wi-Fi debugging. Start the backend with `./scripts/run-backend.sh`. Live voice uses the phone's own internet connection.

The APK is written to `app/build/outputs/apk/debug/app-debug.apk`. Leave about 2 GB free on the phone; the screen-awareness model is a separate 1.1 GB download from inside the app, verified by size and SHA-256.

USB and Wi-Fi pairing, SDK paths and VS Code tasks: [Android from VS Code](../../docs/platforms/android/android-vscode.md).

## Firebase configuration

These files are ignored and must never be committed:

- `app/google-services.json`: the Android app's Firebase config;
- `firebase-debug.properties`: the registered App Check debug token.

On a new checkout, `python3 scripts/configure-firebase.py` from the repository root writes both. See [Firebase setup](../../docs/getting-started/running.md#firebase-setup). The debug build uses the App Check debug provider; a release needs Play Integrity registration and release signing, which aren't set up.

## Layout

```
app/src/main/kotlin/com/orbit/app/
  OrbitRuntime.kt          Process-wide coordinator (voice, wake word, background service, screen, Chrome)
  VoiceViewModel.kt        Live session, tool declarations and tool-call dispatch
  *ViewModel.kt, *Store.kt Feature state: accounts, reminders, setup, workspace, cards, memory, tasks
  *Model.kt                Pure feature rules shared with the JVM tests
  GeminiNano.kt, NanoVision.kt    Firebase AI Logic Nano availability/download and local-only screen
  HybridTask.kt, HybridTaskModel.kt   Prefer-local short tasks and routing
  HybridUi.kt                     Card actions and inference-source badges
  VoiceControls.kt, SettingsControls.kt, RuntimeSettings.kt   User controls and reviewed settings
  Screen*.kt, LocalScreenModel.kt   MediaProjection capture and LiteRT-LM inference
  BackgroundVoiceService.kt, WakeWordEngine.kt, ListeningPolicy.kt   Background voice and Hey Orbit
app/src/debug/, app/src/release/   App Check provider and diagnostics per build type
app/src/test/kotlin/com/orbit/app/ JVM unit tests that replay ../../shared/fixtures/
```

`shared/config/*.json` is baked into `BuildConfig` at build time, so rebuild after changing it. Tool parameter schemas are hand-written in `VoiceViewModel.kt` and must match web and macOS; `python3 scripts/check-tool-parity.py` checks that.

## Tests

```sh
cd frontends/android
./gradlew testDebugUnitTest assembleDebug compileReleaseKotlin
```

The JVM unit tests replay shared contract fixtures and test pure rules, including Nano routing, grouped confirmations, voice controls and settings. There are no instrumented tests. FastVLM, MediaProjection, Hey Orbit and background voice require manual phone checks; real Nano acceptance on a supported phone remains pending.

See [Android from VS Code](../../docs/getting-started/running.md#android-from-vs-code), [background voice](../../docs/platforms/android/android-background-voice.md) and [app actions](../../docs/platforms/android/android-app-actions.md).
