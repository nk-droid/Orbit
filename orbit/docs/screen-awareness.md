# Local screen awareness

Orbit asks for screen access **once per app/tab initialization and signed-in account**. Later screenshot and watch requests reuse that approval and the selected OS source. Use **See my screen** or **Watch my screen** from the account menu, type “Describe my screen,” or ask by voice.

## Consent and data flow

1. The first screen request opens **Allow screen access for this session?**. Enter a local question, prepare the local model, and press **Allow screen access for this session**. Only this user button grants Orbit approval. Its initial pending card expires after one minute; approval itself does not expire after each screenshot.
2. Choose a screen/window/tab/app in the OS picker. Orbit retains that source in memory for the session. Later requests reuse it without another Orbit confirmation or source picker while the OS source remains available.
3. Cloud voice stops before local analysis; Android also disarms Hey Orbit. Images and local answers never enter Gemini cloud, FastAPI, Google integrations, task-card tools, history, or cloud speech synthesis.
4. Use **Analyze screen** for another screenshot or **Watch screen** for repeated local analysis. The local question field supports follow-ups without another approval. Watch analysis samples one frame at a time, with at least five seconds between samples, until you pause/stop it. There is no two-minute consent timeout.
5. **Done · keep screen access** clears the local question/answer and pauses processing while preserving session approval and the OS source. You can then explicitly resume normal voice or type another request. **Stop screen access** revokes approval and releases the source. The next request after explicit Stop asks again.

Closing/reloading the web tab, ending the native app initialization, or signing out clears approval. On Android, swiping the app task away, force-stop, reboot, or process death ends access; the source service is nonsticky and cannot restore permission. On macOS, closing the last workspace window ends its screen session; multiple open workspace windows share approval for the same account.

The OS may end sharing when you lock the device, stop the OS sharing indicator, remove notification access, or revoke permission. Orbit releases that source and clears local results. App approval is still remembered within the same initialization/account, but reconnecting needs a user gesture and a **fresh OS source picker**. Android projection tokens are never reused to create another virtual display. Browser screen-sharing permission cannot be permanently saved. These OS prompts cannot be bypassed. See [Android projection consent](https://developer.android.com/media/grow/media-projection) and the [screen-capture specification](https://w3c.github.io/mediacapture-screen-share/).

Retaining a source keeps its sharing indicator/control visible: the Android ongoing Stop notification, the Mac **◉ Orbit screen** menu item, or the browser sharing indicator. Done keeps this access; use Stop to release it completely. Keeping permission does not give a model authority to approve access, switch sources, or execute actions.

A spoken screen request still uses the existing cloud voice session until local processing starts. For a private screen question, open the local panel using the menu and type there. Local model inference runs only on the capturing device, with no cloud or phone-to-Mac fallback. The model is read-only and treats screen text as untrusted data. Cloud tool replies contain session metadata, never local questions, images, OCR, or answers.

Frames are scaled to at most 1440 pixels on the long edge. Orbit does not create screenshot files or recordings. Model weights are persistent; local questions/answers are cleared by Done or Stop. Operating-system memory management is outside Orbit’s control.

## Platform setup

| Client | Local processing | First-use download | Capture and stop controls |
| --- | --- | --- | --- |
| macOS | Qwen3-VL 2B through a dedicated local-only Ollama server | About 1.9 GB | macOS screen/window picker; Orbit card and menu-bar Stop control |
| Web | Quantized SmolVLM 500M inside a worker using WASM on the current computer | About 511 MB of model files, plus runtime | Browser source picker; Orbit card and browser sharing indicator |
| Android | FastVLM 0.5B through LiteRT-LM inside Orbit on the phone | 1,156,342,768 bytes | Android MediaProjection source picker; Orbit card and ongoing Stop notification |

### macOS / M5 MacBook Air

Install [Ollama](https://ollama.com/download/mac) if it is unavailable, then run from `orbit/`:

```sh
./scripts/run-local-vision.sh --download
./scripts/run-macos.sh
```

The runner uses `127.0.0.1:11437`, sets `OLLAMA_NO_CLOUD=1`, disables request-body debugging, and stores model weights under `.cache/local-vision/models/`. It leaves an existing Ollama instance on port 11434 and its models unchanged. Run `./scripts/run-local-vision.sh` after restarting the Mac to start Orbit’s runtime again; screen capture itself never starts automatically.

In the confirmation card, choose **Check local vision model**, then approve a capture and choose a screen or window in macOS. Orbit rejects remote model aliases, uses a fixed loopback address with redirects/proxies disabled, and unloads the inference runner after each answer. The card’s local answer stays separate from the normal voice transcript. The menu-bar **◉ Orbit screen** control is available while capture/analysis is active.

Closing the last workspace or signing out clears session approval. Locking the Mac or sleep releases the source and clears local results; the same app initialization remembers approval but requires selecting an OS source again. Switching to another application is allowed so the chosen source can be inspected. A development rebuild may trigger the existing macOS Keychain approval for sign-in restoration; that permission is separate from screen consent.

### Web on the Mac

```sh
./scripts/run-web.sh
```

Open `http://localhost:5173`, sign in, and open the screen card from the account menu. Choose **Load local vision model** before approving capture. Public model assets download from Hugging Face before capture, and the browser caches them where supported. Clearing site storage can require downloading again. Remote model loading is disabled after initialization. Inference runs on the current computer, without an image-upload endpoint.

Use a desktop browser that implements `getDisplayMedia`, on localhost or HTTPS. The app checks screen-sharing availability before downloading the model. Mobile browsers that lack this API should use the native Android app. A browser may let you choose a tab, window, or display; its available choices are controlled by the browser/OS. Done clears local results and keeps the source available. Stop from the card/account menu releases approval and source; the browser sharing indicator can also end the OS source. Reloading/closing the page or signing out clears approval. Device-lock and page-suspension behavior varies by browser; an ended source must be selected again. No background browser extension/service is installed.

The browser model is smaller than the native models. Expect less reliable fine text, code, tables, and dense screens. It uses a single WASM thread for broad desktop compatibility and can be slower than native inference. The UI remains in a worker-backed local mode while analysis runs.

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

Actual model checks passed on the Mac (Qwen3-VL), browser-model runtime (SmolVLM), and S23 FE (FastVLM), using generated images showing “Status: READY” and “Total: 42”; they did not capture a real display. The browser check runs the actual model in Node’s CPU backend; browser WASM capture/inference still needs an interactive user test. Native Mac confirmation/model-readiness/Cancel UI and Android installed-model/Cancel UI were checked without approving any capture. Actual OS capture/source selection remains for the user to approve and try. The browser-model inference check disables fetch during generation. The Swift check uses the same loopback adapter as the app. On Android, a debug-only `check_screen_model` diagnostic uses an internally generated bitmap and the imported model; it has no capture API or arbitrary image-input option.

Local models can hallucinate and miss small text. Their answers are advisory; no actions execute from them. Current screen answers are text only, are not synchronized across devices, and cannot be followed up through the cloud voice conversation. Enter another question in the local panel or request a new screenshot/watch session; the existing session approval and source are reused.

For the Mac synthetic check after starting the runtime:

```sh
mkdir -p .cache
swiftc -parse-as-library frontends/macos/Orbit/Features/Screen/ScreenPolicy.swift frontends/macos/Orbit/Features/Screen/LocalVision.swift scripts/check-local-vision.swift -o .cache/check-local-vision
.cache/check-local-vision
```

Web consent checks: `cd frontends/web && npm run test:screen && npm run test:assistant`. The real model check is `node scripts/check-local-vision.mjs`; first generate the fixture from the repository root with `swift scripts/make-screen-fixture.swift .cache/screen-fixture.png`. It may download the public model on first run. Android policy checks run through the existing Gradle `testDebugUnitTest` task.

## Primary references and model revisions

- [Android MediaProjection consent and foreground-service requirements](https://developer.android.com/media/grow/media-projection)
- [Apple system content-sharing picker](https://developer.apple.com/documentation/screencapturekit/sccontentsharingpicker)
- [LiteRT-LM Android SDK](https://developers.google.com/edge/litert-lm/android), pinned at `0.19.1`
- [Converted FastVLM model and license](https://huggingface.co/litert-community/FastVLM-0.5B), revision `460013246392191f8532e45e518576bb6513eace` (Apple Machine Learning Research Model License)
- [SmolVLM model and license](https://huggingface.co/HuggingFaceTB/SmolVLM-500M-Instruct), revision `753c1752602b5e739af7a7fa6947a635051897a3`; Transformers.js `3.8.1`, ONNX q8
- [Ollama Qwen3-VL 2B](https://ollama.com/library/qwen3-vl:2b) and [local-only configuration](https://github.com/ollama/ollama/blob/main/docs/faq.mdx)
