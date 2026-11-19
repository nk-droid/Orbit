# Android from VS Code on the Mac

[Documentation index](../../README.md)

The current app includes account onboarding and Firebase Live voice. Firebase Auth 25 requires Kotlin 2.4 metadata, so the project now uses the Kotlin/Compose compiler 2.4.21 with AGP’s built-in Kotlin support. Gradle, the Android SDK, and the existing memory limits are preserved.

Use VS Code to edit, the command-line Android SDK and Gradle to build, and the physical S23 FE to run the app. Android Studio and an emulator are optional. This avoids running their processes; compilation still uses temporary memory and disk caches. [Android command-line tools](https://developer.android.com/tools), [command-line builds](https://developer.android.com/build/building-cmdline).

## Build and install flow

The same runner supports a build without a phone and an install/run on one selected authorized device. Android Studio is not part of either path.

```mermaid
flowchart TD
    Start["Run scripts/run-android.sh"] --> Tools{"JDK, SDK platform, and build tools available?"}
    Tools -->|"No"| Setup["Complete SDK setup below; rerun the script"]
    Tools -->|"Yes"| Mode{"Build only or run?"}
    Mode -->|"--build-only"| Gradle["Gradle wrapper assembles debug APK"]
    Mode -->|"Run"| Device["Check one authorized USB or wireless ADB device; use ANDROID_SERIAL if needed"]
    Device -->|"Ready"| Gradle
    Device -->|"Missing, unauthorized, or ambiguous"| FixDevice["Fix connection or select a device; nothing is installed"]
    Gradle -->|"Success"| APK["app/build/outputs/apk/debug/app-debug.apk"]
    Gradle -->|"Build failure"| FixBuild["Read build error; nothing is installed"]
    APK --> InstallMode{"Run mode?"}
    InstallMode -->|"No"| Ready["APK is ready; phone unchanged"]
    InstallMode -->|"Yes"| Install["ADB installs or updates Orbit"]
    Install -->|"Storage or installation error"| FixInstall["Keep built APK; fix phone storage or install issue"]
    Install -->|"Success"| Reverse["Forward device port 8000 to Mac backend using adb reverse"]
    Reverse --> Launch["Launch Orbit MainActivity"]
```

Port forwarding allows native reminder/Google requests to reach FastAPI running on the Mac. It does not start FastAPI and does not relay Gemini Live audio. See [the system overview](../../architecture/flows.md#system-overview) and [backend routes](../../architecture/api.md#protected-request-flow).

## 1. Install only the SDK tools

Java is already installed on this Mac, and the project's Gradle 9.1.0 configuration was verified with Java 25. Check `java -version`; no second JDK is needed for this setup.

Go to Google's [Command line tools only download section](https://developer.android.com/studio#command-tools). Download the **Mac (ARM)** SDK tools ZIP for the M5 MacBook Air. Downloading this SDK package does not require installing the Android Studio app.

Extract the ZIP in Downloads. Its `cmdline-tools` directory contains `bin`, `lib`, and `source.properties`. From VS Code's integrated terminal:

```sh
mkdir -p "$HOME/Library/Android/sdk/cmdline-tools/latest"
ditto "$HOME/Downloads/cmdline-tools" "$HOME/Library/Android/sdk/cmdline-tools/latest"
export ANDROID_HOME="$HOME/Library/Android/sdk"
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH"
```

Adjust the source path if Finder extracted the directory somewhere else. The executable should now be at `$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager`, with no extra nested `cmdline-tools` level.

Install only what the project uses:

```sh
sdkmanager --sdk_root="$ANDROID_HOME" --licenses
sdkmanager --sdk_root="$ANDROID_HOME" --install "platform-tools" "platforms;android-36" "build-tools;36.0.0"
```

Read and respond to Google's license prompts yourself. No emulator, system image, or NDK package is needed for the current app; Vosk supplies its Android native libraries prebuilt. These commands use `sdkmanager`, still included in the command-line tools package; Google's newer documentation recommends its newer `android sdk` interface as the successor. [SDK manager instructions](https://developer.android.com/tools/sdkmanager).

To make the SDK commands available in future integrated terminals, add the two `export` lines above to your `~/.zshrc` and reopen the terminal. The Orbit runner also detects the default `$HOME/Library/Android/sdk` location without those exports.

### Setup completed on this Mac

Step 1 was completed on 15 November 2026. The downloaded Mac ARM ZIP matched Google's published SHA-256 checksum. The following tools are installed under `/Users/nidhishkumar/Library/Android/sdk`:

| Package | Installed version |
| --- | --- |
| Command-line tools | 22.0, in `cmdline-tools/latest` |
| Platform Tools / adb | 37.0.1 |
| Android SDK Platform 36 | Revision 2 |
| Build Tools | 36.0.0 |

The required Android SDK license was accepted with your approval. `ANDROID_HOME` and the two Android tool directories were added in a marked block in `~/.zshrc`. Its previous contents are backed up at `~/.zshrc.orbit-android-20261115T092405Z.bak`. A fresh interactive zsh session resolves `sdkmanager` and `adb` correctly, and both `adb` and `aapt2` run successfully.

Orbit's debug APK also built successfully with the installed SDK and the project's lower-concurrency settings. The output is `frontends/android/app/build/outputs/apk/debug/app-debug.apk`. Subsequent builds have been installed on the S23 FE, and typed and microphone-driven Live conversations have been confirmed.

Open a new VS Code terminal, or refresh an existing one with:

```sh
source ~/.zshrc
```

Continue with step 2 below when ready to connect the phone.

## 2. Connect the S23 FE

### USB

On the phone, enable Developer options by tapping **Settings → About phone → Software information → Build number** seven times. Enable **USB debugging**, connect a data-capable USB cable, and accept the authorization prompt.

Check the connection:

```sh
"$HOME/Library/Android/sdk/platform-tools/adb" devices
```

The phone must appear with status `device`. `unauthorized` means you still need to accept the prompt; an empty list usually means the cable or USB connection needs checking.

### Wi-Fi (Android 11 and later)

USB authorization and Wi-Fi pairing are separate. With Developer options already enabled:

1. Connect the Mac and phone to the same Wi-Fi network.
2. On the phone, open **Settings → Developer options → Wireless debugging**, enable it, and allow debugging on this network.
3. Tap **Pair device with pairing code**. Keep that popup open. In the VS Code terminal, replace `PHONE_IP:PAIRING_PORT` with the popup's address and run:

   ```sh
   "$HOME/Library/Android/sdk/platform-tools/adb" pair PHONE_IP:PAIRING_PORT
   ```

   Enter the six-digit code when prompted.
4. Return to the main **Wireless debugging** screen. Use its **IP address & port** to connect:

   ```sh
   "$HOME/Library/Android/sdk/platform-tools/adb" connect PHONE_IP:CONNECTION_PORT
   ```

   The connection port is separate from the pairing port. Use the value on the main screen.
5. Unplug USB and verify the wireless connection:

   ```sh
   "$HOME/Library/Android/sdk/platform-tools/adb" devices -l
   ```

   The phone must appear with status `device`. Continue with step 3 below. [Android wireless adb instructions](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi).

For later sessions, enable Wireless debugging and check `adb devices`. If automatic discovery fails, rerun `adb connect` using the current address and connection port; these can change. Guest or corporate Wi-Fi can block communication between devices; try another shared network if the connection times out. [Wireless connection troubleshooting](https://developer.android.com/studio/run/device#resolve-wireless-connection-issues).

## 3. Run from VS Code

Open the **`orbit` folder** in VS Code using **File → Open Folder**. That makes `orbit/.vscode/tasks.json` available; opening only the parent hackathon folder will not load these folder tasks.

Firebase SDK configuration and a registered App Check development token are already present on this Mac. On another checkout, complete [Firebase setup](../../getting-started/running.md#firebase-setup) first. FastAPI does not need to run for Live voice.

Choose **Terminal → Run Task → Orbit: Android run on phone (USB or Wi-Fi)**. The task builds the debug APK, installs it on the connected phone, forwards port 8000 over adb, and opens Orbit. It opens Orbit’s account flow. Sign up or sign in and verify your email; the assistant opens directly. Then tap Orbit/the microphone, allow access, and speak to Gemini Live through Firebase AI Logic. Orbit plays a spoken response and shows the latest response transcript. Backgrounding stops voice by default. Enable **Account and controls → Background conversation** to continue while switching apps, or **Hey Orbit · local wake phrase** for on-device activation. See [background voice and wake setup](android-background-voice.md). Losing Live audio focus stops all listening.

You can also run the same task directly in a second terminal:

```sh
./scripts/run-android.sh
```

If multiple devices are attached, select one explicitly using its first-column identifier from `adb devices -l`:

```sh
ANDROID_SERIAL=YOUR_DEVICE_SERIAL ./scripts/run-android.sh
```

This also applies when the same phone appears over both USB and Wi-Fi. Use the wireless identifier to select Wi-Fi, or unplug USB so the runner can select the sole connected device automatically.

For only an APK, with no phone attached, use **Orbit: Android build APK** or:

```sh
./scripts/run-android.sh --build-only
```

The first build also uses Python 3 to download and verify the offline wake model (about 39 MiB); later builds reuse it. The APK is written to `frontends/android/app/build/outputs/apk/debug/app-debug.apk`. All commands above run from `orbit/`. No VS Code extension is required to invoke these tasks; Kotlin language support is optional.

Live voice uses the phone's internet connection directly; adb reverse port forwarding works over either USB or Wi-Fi and is only for future FastAPI features. Avoid using an emulator for this memory-conscious workflow. Debug builds use a registered local App Check debug token. A public release will need Play Integrity setup and release signing.

## Installation fails with insufficient storage

If Gradle reports `BUILD SUCCESSFUL` but `adb install` reports `Requested internal only, but not enough space` or `INSTALL_FAILED_INSUFFICIENT_STORAGE`, the phone rejected the installation. The APK has already built successfully. Android needs installation headroom beyond the APK file size.

On 15 November 2026, the connected S23 FE had roughly 250 MiB free on `/data`, and Android's storage monitor reported `LOW`; Orbit's APK was approximately 9.8 MB. This was a phone storage issue. No phone files, apps, or caches were removed during diagnosis.

Open **Settings → Device care → Storage** and review unused apps or files you can move off the phone. As a practical target, bring available internal storage above roughly 2 GB; this is headroom guidance rather than a fixed Android requirement. For an individual app, **Settings → Apps → [app] → Storage → Clear cache** removes its temporary cache; **Clear data** resets that app and is a different operation. [Samsung storage guidance](https://www.samsung.com/us/support/answer/ANS10002029/), [low-storage troubleshooting](https://www.samsung.com/us/support/troubleshoot/TSG10001534/).

Then rerun `./scripts/run-android.sh`. Its install failure handler displays the phone's current storage when this error occurs and stops before opening the app. Building without a phone remains available using `--build-only`.

## Build memory and editor tradeoffs

The project's `gradle.properties` now uses one worker, no parallel project builds, a 1,536 MiB Java heap maximum, and Kotlin compilation in the Gradle process. Gradle is configured not to keep a reusable daemon after the command finishes; it may still start a temporary build JVM. The heap maximum is not a cap on total machine/process memory. A complete debug APK build passed with these settings on 15 November 2026. Builds can be slower in exchange for lower concurrency. [Gradle worker options](https://docs.gradle.org/current/userguide/command_line_interface.html#sec:command_line_performance), [daemon behavior](https://docs.gradle.org/current/userguide/gradle_daemon.html), [Kotlin compiler strategy](https://kotlinlang.org/docs/gradle-compilation-and-caches.html#defining-kotlin-compiler-execution-strategy).

The runner keeps downloaded Gradle artifacts under `frontends/android/.cache/gradle` unless you set `GRADLE_USER_HOME` yourself. Reusing this cache saves repeated downloads. If compilation reports a Java heap shortage, raise `-Xmx1536m` to `-Xmx2048m` in the project properties.

VS Code tasks provide build/install/run rather than Android Studio's integrated Compose design preview, visual layout tooling, and profiling. Use the physical phone to inspect the UI, and `adb logcat` when logs are needed. There is no automatic hot reload; rebuild and reinstall after code changes.
