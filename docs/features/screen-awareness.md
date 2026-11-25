# Local screen awareness

[Documentation index](../README.md)

Orbit asks for screen access **once per app/tab initialization and signed-in account**. Later screenshot and watch requests reuse that approval and the selected OS source. Use **See my screen** or **Watch my screen** from the account menu, type “Describe my screen,” or ask by voice.

## Screen access flow

App approval and OS source permission are separate. Approval is remembered only for the current app/tab initialization and account.

```mermaid
flowchart TD
    Request["See or watch screen request"] --> Approved{"Orbit session approval already granted?"}
    Approved -->|"No"| Prepare["Show pending card; user prepares or checks local model"]
    Prepare --> Allow["User presses Allow screen access for this session"]
    Allow --> Remember["Remember approval in memory"]
    Approved -->|"Yes"| Reuse["Reuse approval; prepare model again if needed"]
    Remember --> Source{"Selected OS source is still available?"}
    Reuse --> Source
    Source -->|"No"| Picker["User chooses a source in the OS picker"]
    Source -->|"Yes"| Pause["Wait for cloud voice to stop; Android also disarms Hey Orbit"]
    Picker --> Pause
    Pause --> Capture["Read a bounded frame and analyze on this device"]
    Capture --> Answer["Show answer only in the private local panel"]
    Answer -->|"Another question or watch sample"| Capture
    Answer -->|"Done"| Keep["Pause analysis and clear local text; keep approval and source"]
    Keep --> Request
    Answer -->|"Stop screen access"| Revoke["Revoke approval; release source and local model session"]
    Revoke --> Request
    Reset["Sign-out or app/tab initialization ends"] --> Revoke
```

A typed message that asks for the screen goes straight to this flow instead of the assistant. Each client applies the same rule, `intentRule` in `shared/fixtures/screen-consent.json`, and replays its `intents` vectors. The text is split into sentences, and a sentence counts only when it names the screen, has a request verb such as look, read or watch, and isn't negated by words such as don't, never, stop or can't. So "do not look at my screen" goes to the assistant, and "stop. look at my screen" asks for a snapshot.

The capture path requires both model readiness and user permission. An ended OS source must be selected again, but does not by itself erase Orbit's in-memory approval. Watch samples are sequential, at least five seconds apart. Capture/model failures stay local; late results after Stop cannot reappear. No local question, frame, OCR text, or answer is returned to the cloud tool.

## Consent and data flow

1. The first screen request opens **Allow screen access for this session?**. Enter a local question, prepare the local model, and press **Allow screen access for this session**. Only this user button grants Orbit approval. Its initial pending card expires after one minute; approval itself does not expire after each screenshot.
2. Choose a screen/window/tab/app in the OS picker. Orbit retains that source in memory for the session. Later requests reuse it without another Orbit confirmation or source picker while the OS source remains available.
3. Cloud voice stops before local analysis; Android also disarms Hey Orbit. Images and local answers never enter Gemini cloud, FastAPI, Google integrations, task-card tools, history, or cloud speech synthesis. Answers are read aloud with the device's own speech engine: the Mac's system voice, a voice installed on the Android phone with network synthesis off, or a browser voice marked as local. **Read answers aloud** in the panel turns this off and is remembered on the device. If no on-device voice exists, the answer is only shown. In Watch mode an unchanged answer isn't repeated, and Done or Stop stops speech.
4. Use **Analyze screen** for another screenshot or **Watch screen** for repeated local analysis. The local question field supports follow-ups without another approval. Watch analysis samples one frame at a time, with at least five seconds between samples, until you pause/stop it. There is no two-minute consent timeout.
5. **Done · keep screen access** clears the local question/answer and pauses processing while preserving session approval and the OS source. You can then explicitly resume normal voice or type another request. **Stop screen access** revokes approval and releases the source. The next request after explicit Stop asks again.

Closing/reloading the web tab, ending the native app initialization, or signing out clears approval. On Android, swiping the app task away, force-stop, reboot, or process death ends access; the source service is nonsticky and cannot restore permission. On macOS, closing the last workspace window ends its screen session; multiple open workspace windows share approval for the same account.

The OS may end sharing when you lock the device, stop the OS sharing indicator, remove notification access, or revoke permission. Orbit releases that source and clears local results. App approval is still remembered within the same initialization/account, but reconnecting needs a user gesture and a **fresh OS source picker**. Android projection tokens are never reused to create another virtual display. Browser screen-sharing permission cannot be permanently saved. These OS prompts cannot be bypassed. See [Android projection consent](https://developer.android.com/media/grow/media-projection) and the [screen-capture specification](https://w3c.github.io/mediacapture-screen-share/).

Retaining a source keeps its sharing indicator/control visible: the Android ongoing Stop notification, the Mac **◉ Orbit screen** menu item, or the browser sharing indicator. Done keeps this access; use Stop to release it completely. Keeping permission does not give a model authority to approve access, switch sources, or execute actions.

A spoken screen request still uses the existing cloud voice session until local processing starts. For a private screen question, open the local panel using the menu and type there. Local model inference runs only on the capturing device, with no cloud or phone-to-Mac fallback. The model is read-only and treats screen text as untrusted data. Cloud tool replies contain session metadata, never local questions, images, OCR, or answers.

Frames are scaled to at most 1440 pixels on the long edge. Orbit does not create screenshot files or recordings. Model weights are persistent; local questions/answers are cleared by Done or Stop. Operating-system memory management is outside Orbit’s control.

## Local model routes

These routes only run after the approval and source-selection flow above. They are separate from ordinary cloud voice/text requests.

```mermaid
flowchart TD
    Frame["Approved frame and private local question"] --> Device{"Capturing client"}
    Device -->|"Desktop Chrome web"| JPEG["Create bounded JPEG inline data in memory"]
    JPEG --> Firebase["Firebase AI Logic: ONLY_ON_DEVICE"]
    Firebase --> Nano["Chrome Gemini Nano with image input"]
    Device -->|"Native macOS"| OCR["Apple Vision extracts visible text locally"]
    OCR --> Apple["Apple SystemLanguageModel receives OCR text only"]
    Device -->|"Native Android, AICore supported"| NanoA["Firebase AI Logic ONLY_ON_DEVICE: Gemini Nano on the phone"]
    Device -->|"Native Android, no Gemini Nano"| LiteRT["LiteRT-LM runs FastVLM on the phone"]
    NanoA --> Answer
    NanoA -.->|"fails during a session"| LiteRT
    Nano --> Answer["Private local text answer; no tools or history sync"]
    Apple --> Answer
    LiteRT --> Answer
    Nano -.-> Failure["Unavailable model or inference failure: local error, no cloud fallback"]
    Apple -.-> Failure
    LiteRT -.-> Failure
```

The Mac path reads text rather than interpreting images or chart shapes. Firebase 13 removed its older Apple system-model wrappers, so native macOS uses the Foundation Models API alongside the current Firebase SDK. Chrome manages Nano's model download; macOS manages Apple Intelligence; Android stores its separately verified model in Orbit's private storage.

## Platform setup

| Client | Local processing | First-use download | Capture and stop controls |
| --- | --- | --- | --- |
| macOS | Apple on-device Foundation Models, using text extracted by local Vision OCR | Managed by Apple Intelligence | macOS screen/window picker; Orbit card and menu-bar Stop control |
| Web | Gemini Nano through Firebase AI Logic in desktop Chrome, `ONLY_ON_DEVICE` | Managed by Chrome; size varies | Browser source picker; Orbit card and browser sharing indicator |
| Android | Gemini Nano through Firebase AI Logic `ONLY_ON_DEVICE` (answers must report `inferenceSource == ON_DEVICE`) on phones AICore supports; otherwise FastVLM 0.5B through LiteRT-LM inside Orbit | Gemini Nano: managed by AICore. FastVLM: 1,156,342,768 bytes | Android MediaProjection source picker; Orbit card and ongoing Stop notification |

### macOS / M5 MacBook Air

Enable **System Settings → Apple Intelligence & Siri → Apple Intelligence** on an eligible Mac with macOS 26 or later. The OS downloads its model; Orbit cannot enable Apple Intelligence or trigger its download. The M5 MacBook Air meets the hardware class, but actual readiness is checked at runtime. Then run:

```sh
./scripts/run-macos.sh
```

Choose **Check Apple on-device model** in the screen card before approving capture. Unavailable-device, disabled-Apple-Intelligence, and model-preparing states have distinct messages. No Ollama server or Qwen download is used. Existing downloaded Qwen files are left untouched and unused; the old runtime-launch script has been removed.

The approved image stays in memory. Apple's Vision framework extracts its visible text locally; only that OCR text and the local question are passed to Apple's system model. OCR is bounded to 6,000 UTF-8 bytes, and answers to 192 generated tokens. A fresh model session is used for each frame, with no tools or cloud fallback. Dense or long screens may be truncated. This is **text-oriented screen awareness**: it cannot interpret pictures, icons, chart shapes, or visual layout, and empty/unreadable OCR produces an explicit error.

Firebase Apple SDK 13 removed its experimental `FirebaseAI.SystemLanguageModel` and `GenerativeModelSession` wrappers. Orbit keeps SDK 13.2.0 and uses the native `FoundationModels.LanguageModelSession(model: SystemLanguageModel.default)` API alongside Firebase AI Logic, following the current framework integration. It does **not** instantiate Firebase's cloud `GeminiLanguageModel` for private screen processing, and does not downgrade the working voice SDK. See [Firebase 13 release notes](https://firebase.google.com/support/release-notes/ios#version_1300_-_october_7_2026) and [current Foundation Models integration](https://firebase.google.com/docs/ai-logic/apple-foundation-models-framework/get-started).

The macOS picker, one approval per initialization/account, Done/Stop behavior, and menu-bar Stop control remain in place. Closing the last workspace or signing out clears approval. Lock/sleep releases the source; selecting a source again reuses the same session approval. A rebuilt development executable can require a fresh Keychain approval for sign-in, separate from screen permission.

### Web on the Mac

```sh
./scripts/run-web.sh
```

Use **desktop Google Chrome** on localhost or HTTPS. Firebase's on-device web API uses Chrome's built-in Prompt API and Gemini Nano, not the Gemini Nano Banana cloud image model. Safari, Firefox, native WKWebView, and mobile browsers do not provide this supported path.

1. Use a recent desktop Chrome (Firebase documents 139+; Chrome's current Prompt API documentation lists the current feature rollout). On this Mac Chrome 157 is installed.
2. Follow the [Firebase web setup](https://firebase.google.com/docs/ai-logic/hybrid/web/get-started): enable `chrome://flags/#prompt-api-for-gemini-nano-multimodal-input` if required by your Chrome version, then relaunch Chrome. Orbit does not edit browser profiles or restart your browser automatically.
3. Sign in to Orbit, open **See my screen**, and click **Prepare Gemini Nano**. This user gesture checks image-and-English-text availability and calls Firebase's `initializeDeviceModel()`. Chrome downloads/manages the model and Orbit displays progress. `chrome://on-device-internals` shows Chrome's model status.
4. Once ready, press **Allow screen access for this session**, then select a source in the browser picker. Preparing a model never grants screen permission. A long initial download refreshes the pending confirmation window, but still requires that explicit approval.

Chrome's [current requirements](https://developer.chrome.com/docs/ai/prompt-api#hardware_requirements) include a supported desktop OS, at least 22 GB free on the Chrome-profile volume, an eligible GPU or a CPU configuration with at least 16 GB RAM and four cores, and an unmetered connection for the initial download. Orbit checks availability instead of treating hardware specifications as proof. Model size changes with Chrome updates. Unsupported, unavailable, missing-flag, or download-error states stay local and show setup guidance. No SmolVLM fallback/download remains.

Orbit uses Firebase AI Logic `InferenceMode.ONLY_ON_DEVICE` with text+image inputs and English text output. Frames become bounded in-memory JPEG inline data; no image URL or upload API is used. Responses must report `InferenceSource.ON_DEVICE`. A non-network fallback endpoint additionally prevents upload if an SDK loses its Chrome adapter. Stop aborts the Chrome sessions; late results after Stop/sign-out cannot appear. No private model question, OCR, image, or local answer is copied into Gemini Live, account sync, or graph tools.

Use **Done** to close the panel and preserve session source/approval, or **Stop screen access** to release both. Chrome's sharing indicator can revoke the source independently. Reload, tab closure, or sign-out clears approval. As before, another OS source selection requires a user click when the old source has ended.

Gemini Nano does not support Orbit's Gemini Live audio transport or its tool-calling assistant. Voice, ordinary typed requests, graphs, and connected-service actions keep their existing cloud Live path; only private local screen analysis switches models. This scope is the same on native macOS, where the local model is Apple's rather than Nano.

### Android / Samsung S23 FE

No Android Studio is required. Build/install the app using `./scripts/run-android.sh`. In Orbit, sign in and open **See my screen**. Choose **Download local vision model (1.2 GB)**. The public pinned weights download directly into Orbit’s private storage and are verified by size and SHA-256. This does not grant screen access. Download setup can take longer than the one-minute confirmation; use **Request fresh confirmation** afterward.

The private model needs about 1.2 GB; keep at least 3 GB free before first setup to leave room for the app and Android. If you already have the public `.litertlm` file, **Import an existing model file** is available. Android’s native runtime needs an ordinary private file and cannot reopen the system picker’s protected descriptor, so importing copies the file and temporarily requires space for both copies. The picker opens at **Internal storage → Download → Orbit**, with all file types allowed. A Recent/Images filter can hide model files.

For a development phone connected by USB, download on the Mac and install directly in the debug app instead. This stores one copy on the phone and avoids browsing for a file:

```sh
./scripts/run-android.sh --build-only
adb install -r frontends/android/app/build/outputs/apk/debug/app-debug.apk
python3 scripts/download-screen-model.py
python3 scripts/install-android-screen-model.py
```

The installer requires the debug build (`run-as`) and verifies the transferred file on the phone before making it active. Add `--serial DEVICE_SERIAL` with multiple devices. If `adb` is not on PATH, the installer uses `$ANDROID_HOME/platform-tools/adb` or the conventional Mac SDK path. It does not delete existing files from Downloads. On this S23 FE, the staged public model created during setup was replaced with the private copy to avoid duplicate storage. Open a new screen card after installing so Orbit refreshes model availability.

Model weights are in Orbit’s `no_backup/local-vision/` directory and are excluded from app backups. App-data clearing/uninstallation removes them; ordinary APK updates preserve them. Frames never use this directory. Cancel clears an unapproved initial request. Done cancels unfinished analysis/setup and keeps any existing session approval/source; an installed model remains available.

Then enter a question, press **Allow screen access for this session**, and wait for local model initialization. Nothing is captured while the model loads. Android’s source picker appears next. Permit the visible screen-sharing notification and select a source. Stop from the card or notification. Secure windows remain protected by Android.

### Gemini Nano attempt on this S23 FE

On 17 November 2026, the official Google Play listing for **Android AICore** reported “Your device isn’t compatible with this version.” An actual in-app probe using Google’s `com.google.mlkit:genai-prompt:1.0.0-beta5` returned **`FeatureStatus.UNAVAILABLE`**. Google offered no model download and Nano inference could not proceed. Orbit therefore uses the separately downloaded local model on this phone. Qwen2-VL 2B subsequently passed an actual generated-image check, but its cold run took several minutes and created about 1 GB of runtime caches. Those test caches were removed. The smaller FastVLM 0.5B passed the same actual on-device fixture check in about 11 seconds including initialization, with disk caching disabled. It is now the phone default. Qwen test weights/caches were removed from the phone; verified original weights remain on the development Mac. No unsupported runtime APK was sideloaded.

This is a result from this phone’s current OS/services, rather than an assumption that all Samsung AI devices behave the same way. [Google’s current supported-device list](https://developers.google.com/ml-kit/genai/#device_support) does not list the S23 FE. AICore/model availability must be checked for the required API; Galaxy AI branding alone does not establish third-party image-prompt support. The debug probe can be rerun after relevant system updates:

```sh
adb shell am start -W --activity-clear-top --activity-single-top -n com.orbit.app/.MainActivity --ez check_nano_model true
adb logcat -d -s OrbitNanoCheck:V '*:S'
```

Keep Orbit open, idle, and unlocked. The probe checks availability first, requests the official model download only when Google reports it downloadable, and uses an internally generated image only when ready. It has no screen-capture API. This diagnostic is excluded from release builds. [ML Kit also requires the app to be the top foreground application for inference](https://developers.google.com/ml-kit/genai/#background_usage); an Android foreground service alone does not satisfy that requirement for future Nano screen support.

LiteRT-LM uses a CPU text decoder and GPU vision encoder, with a local CPU-vision fallback if GPU initialization fails. It uses a 1280-token context and disables disk inference caches to limit storage use. This uses Orbit’s downloaded model, rather than requiring Gemini Nano/AICore support. Available RAM, Android graphics drivers, thermal throttling, and model latency still affect operation. Failure displays a local error; it never sends the frame to the Mac or a cloud model.

The capture service is nonsticky and has no boot receiver. Consent and projection tokens exist only in memory. Force-stop, reboot, process death, account changes, or explicit Stop clear approval/access. Locking the phone, disabling the notification, or OS revocation releases the current source; the same app initialization remembers approval but requires a fresh OS picker when reconnecting. Hey Orbit stays off after entering screen mode; re-enable it explicitly afterward if wanted.

## Verification and limitations

The implementation includes shared first-approval vectors, rejection of model-controlled approval, account/ID/initial-expiry checks, and Android single-frame/concurrent-callback checks. Session checks cover repeated screenshots after the initial card expires, source reuse, Done versus Stop, reset on new initialization/account, and OS source reconnection without a second Orbit confirmation. Web tests cover late source-picker results, canceled inference, track shutdown, and isolation from the cloud controller. Native debug/release builds and the web production build validate the platform adapters.

The Nano adapter check runs the **actual Firebase browser SDK** against a fake Chrome Prompt API with HTTP networking blocked. It verifies image routing, model availability, response origin, download progress, cancellation, and a simulated missing-SDK-adapter failure. It is not evidence that the real Nano weights ran in Chrome. This session had no connected interactive browser; real Chrome initialization/inference must be tried after the browser setup above. Previous SmolVLM and Qwen fixture results apply only to the removed implementations.

The Swift generated-image check uses the same Vision OCR and Apple system-model adapter as the app, without capturing a real display. On 17 November 2026, the M5 MacBook Air passed the actual local pipeline on a generated image containing “Status: READY” and “Total: 42”; both values were verified in the model answer. Apple Intelligence was ready on this Mac. The S23 FE's existing FastVLM fixture check is unchanged. Real OS screen selection remains a user action.

Local models can hallucinate and miss small text. Their answers are advisory; no actions execute from them. Current screen answers are text only, are not synchronized across devices, and cannot be followed up through the cloud voice conversation. Enter another question in the local panel or request a new screenshot/watch session; the existing session approval and source are reused.

For the Mac synthetic check (Apple Intelligence must be ready):

```sh
mkdir -p .cache
swiftc -parse-as-library frontends/macos/Orbit/Features/Screen/ScreenPolicy.swift frontends/macos/Orbit/Features/Screen/LocalVision.swift scripts/check-local-vision.swift -o .cache/check-local-vision
.cache/check-local-vision
```

Web checks: `cd frontends/web && npm run test:nano && npm run test:screen && npm run test:screen-canary && npm run test:assistant`. The Nano adapter check uses no real screen, accounts, or network inference. Android policy checks run through the existing Gradle `testDebugUnitTest` task.

The screen canary check (`test:screen-canary`) and the static boundary check (`python3 scripts/check-screen-boundary.py`, all three clients) show that a synthetic question, image and answer never reach the cloud conversation, a log, browser storage or synced memory. `python3 scripts/regression.py --privacy` runs every screen check, and the `privacy-on-save` hook runs it when screen code changes. See [regression checks](../getting-started/running.md#screen-privacy-checks) for what each one covers and its limits.

## Primary references and model revisions

- [Android MediaProjection consent and foreground-service requirements](https://developer.android.com/media/grow/media-projection)
- [Apple system content-sharing picker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker)
- [LiteRT-LM Android SDK](https://developers.google.com/edge/litert-lm/android), pinned at `0.19.1`
- [Converted FastVLM model and license](https://huggingface.co/litert-community/FastVLM-0.5B), revision `460013246392191f8532e45e518576bb6513eace` (Apple Machine Learning Research Model License)
- [Firebase on-device web setup](https://firebase.google.com/docs/ai-logic/hybrid/web/get-started) and [Chrome Prompt API](https://developer.chrome.com/docs/ai/prompt-api)
- [Apple Foundation Models](https://developer.apple.com/documentation/foundationmodels) and [Vision](https://developer.apple.com/documentation/vision)
