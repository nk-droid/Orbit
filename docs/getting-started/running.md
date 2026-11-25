# Run Orbit

[Documentation index](../README.md)

Orbit has React web and native SwiftUI macOS clients on the MacBook Air, and a Kotlin Android client for the S23 FE. All three use Firebase AI Logic Live for cloud voice. FastAPI stores and syncs account-owned reminders; it does not relay Live audio and does not need to run for voice. Start `./scripts/run-backend.sh` for reminder sync. All clients must reach this same backend; its local SQLite database is durable between restarts.

## Sign up and sign in

The same Orbit account works on web, Android, and macOS. Orbit welcomes new users and asks name, then email, then a manually entered password with Orbit on the left and one question at a time on the right. Use **Already use Orbit? Sign in** for an existing account. Open Firebase’s verification email and return to **I’ve verified my email**. Verified accounts first see integration onboarding on a new device. Complete it or choose Set up later to open the main assistant; saved completion/defer skips it on later launches. Microphone permission is requested only when you start voice. Use **Forgot password?** for a reset link or the overflow menu → **Sign out** to change accounts.

Sessions are restored on future launches. The Mac keeps the refresh token in its own login-keychain item, avoiding the Apple SDK’s Keychain Sharing requirement in this local build. End users need no Firebase developer credentials or Google/Slack connection for voice. See [the onboarding guide](onboarding.md) for platform differences and release requirements.

## Firebase setup

Project `my-first-firebase-projec-901d0` has AI Logic provisioned, the App Check API enabled, and three registered apps listed in `shared/config/apps.json`. This Mac already has their SDK configs and registered development App Check tokens.

On another checkout, install Node/npm, sign into Firebase with an account that can access this project, and fetch local configuration:

```sh
cd "/Users/nidhishkumar/Personal/hackathons/BuildHybridAI 2026/orbit"
DEBUG= npx -y firebase-tools@latest login
python3 scripts/configure-firebase.py
```

The helper downloads platform SDK configs, registers a separate private App Check debug token per client for this installation, and writes ignored local files with restricted permissions. It reuses existing tokens on subsequent runs. Do not share `.firebase/voice-secrets.json`, `frontends/web/.env.local`, `frontends/android/firebase-debug.properties`, or `frontends/macos/Support/FirebaseDebug.plist`.

For a different Firebase project, update the app mapping after registering all three apps and provision AI Logic with `DEBUG= npx -y firebase-tools@latest init ailogic --project YOUR_PROJECT_ID`. SDK configuration alone does not enable the service. The current project is already provisioned.

The model, voice, and instruction are shared in `shared/config/voice.json`; native builds bundle them, so rebuild after changing them. The current model is `gemini-3.1-flash-live-preview`, using Puck and audio output. This first feature uses cloud inference; on-device routing is future work.

## Reminders and backend

Run `./scripts/run-backend.sh` from `orbit/`. The default database is `backend/.data/orbit.sqlite3`; keep this private directory and use a persistent volume when deploying. `ORBIT_DB_PATH` overrides its path. SQLite is the first persistence adapter; Firestore is not required or provisioned for reminders.

Client endpoints are in `shared/config/service.json`. Web uses `/api` with the Vite development proxy to port 8000; production hosting must proxy `/api` to the deployed FastAPI server. Native apps default to `http://127.0.0.1:8000/api`. The Android runner forwards port 8000 over USB. Without USB, configure a reachable backend URL and rebuild; production must use HTTPS. Native builds bundle configuration, so rebuild after changing it. The local backend on the Mac must stay running for the phone to sync.

Type or say a reminder request on the single assistant screen. The overflow menu enables notifications; Android offers optional precise timing access. Saved reminders do not require Calendar or Google account connections. Natural-language requests need internet. Pending operations remain cached offline, and conflicts appear inline. See [reminder behavior and limits](../features/reminders.md).

## Web

```sh
cd "/Users/nidhishkumar/Personal/hackathons/BuildHybridAI 2026/orbit/frontends/web"
npm ci
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). Vite binds only `127.0.0.1:5173` with `strictPort`, so it stops with an error if another program holds the port instead of moving to a new one; `localhost` may resolve to `::1` and reach a different app. Type into **Ask Orbit…** without granting microphone access, or tap Orbit/the microphone to speak. Tap again or choose **End conversation** in the overflow menu to stop. The Live SDK handles model transport; Orbit manages separate capture/playback graphs and displays the latest output transcript.

Microphone access requires localhost or HTTPS. A plain HTTP URL using the Mac's Wi-Fi address does not provide microphone access on another device. Hiding or closing the tab, navigating away, or going offline ends the session. Type or tap Orbit to reconnect explicitly.

`npm run build` checks TypeScript and produces the web bundle. The production bundle excludes the development debug token; to use it publicly, register reCAPTCHA Enterprise for the web app and set `VITE_FIREBASE_RECAPTCHA_ENTERPRISE_SITE_KEY` when building. A successful production build alone does not configure that provider.

## Native macOS

```sh
cd "/Users/nidhishkumar/Personal/hackathons/BuildHybridAI 2026/orbit"
./scripts/run-macos.sh
```

**Updating running apps.** `./scripts/update-apps.sh` brings everything up to the code in this checkout:
- **macOS:** quits a running Orbit, rebuilds it and reopens it. A running app keeps its old executable and bundled config until it restarts, and `run-macos.sh` now quits and reopens it too.
- **Android:** rebuilds, reinstalls and reopens Orbit on the one connected device. With no device connected, it only builds.
- **Web:** installs npm packages when `package-lock.json` changed. Vite serves the new code, so refresh the tab.
- **Backend:** syncs Python dependencies when they changed, and reloads a running server so it re-reads `shared/config` (uvicorn `--reload` only watches `.py` files).

Use `--mac`, `--android`, `--web` or `--backend` to update only some parts, and `--no-launch` to build without reopening anything. The script never starts the backend or web servers; `run-backend.sh` and `run-web.sh` do that.

The script builds, signs (ad hoc unless a stable identity is set up; see [Mac permissions after a rebuild](#mac-permissions-after-a-rebuild)), and opens `frontends/macos/dist/Orbit.app`. The app explicitly loads its bundled color icon into the Dock at launch/activation, including dark appearance; reopen a running older build to load this fix. macOS 14+, Swift 6+, and Apple's command-line tools are required for this local development build. Add `--build-only` to build without opening a window.

Type into **Ask Orbit…**, or tap Orbit/the microphone, allow access, and speak. A short transcript appears as the conversation proceeds. Orbit uses Apple's voice processing for echo cancellation. The audio graph explicitly negotiates mono input and output client formats, converts captured audio to 16 kHz PCM for Gemini, and plays the model's 24 kHz PCM through the mixer. It does not downmix the Mac voice processor's initial aggregate microphone/reference channels, which previously produced silent input. Switching windows keeps an explicitly started conversation running. Hiding Orbit, putting the Mac to sleep, locking the session, closing the workspace, or ending voice stops capture and playback.

Developer checks are available:

```sh
./scripts/run-macos.sh --check-voice
./scripts/run-macos.sh --check-typed
./scripts/run-macos.sh --check-prompt-voice   # Firebase TTS for the account greeting, no playback
./scripts/run-macos.sh --check-audio
```

`--check-voice` generates a spoken question through the same native Firebase setup, streams that generated speech back through the realtime audio API at 16 kHz, and verifies a complete nonempty spoken response. It uses the cloud model but does not open the microphone or play sound. `--check-audio` requires microphone permission to have already been granted; it starts the local audio engine, verifies 32 converted frames, and reports byte counts and peak amplitude. It discards the audio without saving or sending it. Both checks have a 45-second timeout and suppress SDK logs that may contain credentials.

The development build uses the registered App Check debug provider with fresh limited-use tokens requested by AI Logic. It does not request or periodically refresh a separate cached session token. Firebase's cached-token path uses the Data Protection Keychain and requires proper signing and Keychain Sharing on macOS. Before adding Firebase services that need that path, configure an Apple signing identity, the matching provisioning profile, and Keychain Sharing. The release provider is App Attest, but signed release distribution and provider registration still need verification. [Firebase macOS keychain requirements](https://firebase.google.com/docs/ios/troubleshooting-faq#macos-keychain-sharing), [AI Logic limited-use tokens](https://firebase.google.com/docs/ai-logic/app-check#enhance-protection-by-adding-replay-protection).

### Mac permissions after a rebuild

macOS ties Screen Recording, Microphone and keychain access to the app's code signature. By default `run-macos.sh` signs ad hoc, which gives every build a new signature. System Settings can still show Orbit switched on while macOS refuses it; the system log says `Failed to match existing code requirement for subject com.orbit.macos`.

**Fix it once, until the next build:** quit Orbit. In System Settings → Privacy & Security → Screen & System Audio Recording, select Orbit and remove it with **−**. Do the same under Microphone if voice stops working. Then open Orbit, ask to see your screen, allow it when macOS asks, and reopen Orbit if macOS says so.

**Keychain password prompt after a build:** Orbit keeps its sign-in session and device credential in one login-keychain item (`com.orbit.macos.secrets`), read once per launch, so an ad-hoc build asks for your Mac password once. Choose **Always Allow** so the rest of that launch doesn't ask again. The first launch after updating moves the two items older builds used (`com.orbit.macos.firebase-auth`, `com.orbit.macos.device`) into the new one and deletes them, so that launch can still ask for each. A stable signature (below) stops the prompt altogether.

**Keep permissions across builds:** give the build a stable signature.

1. Open Keychain Access and choose **Keychain Access → Certificate Assistant → Create a Certificate…**.
2. Name it exactly `Orbit Local Signing`, set Identity Type to **Self-Signed Root** and Certificate Type to **Code Signing**, then create it.
3. Double-click the new certificate, open **Trust**, set **Code Signing** to **Always Trust**, and close the window. macOS asks for your password.
4. Run `./scripts/run-macos.sh`. It prints `Signed with "Orbit Local Signing"`.
5. Grant Screen Recording and Microphone once more, because the signature changed one last time. Later builds keep them.

To use a different identity, set `ORBIT_SIGN_IDENTITY` (for example an Apple Development certificate). The certificate stays in your login keychain; delete it there to undo this.

## Android from VS Code

The command-line SDK, Java, Gradle wrapper, and VS Code tasks are configured on this Mac. Android Studio and an emulator are optional. Open `orbit` as the VS Code folder so its tasks are available; follow [the Android guide](../platforms/android/android-vscode.md) for USB authorization, Wi-Fi pairing, and SDK details.

```sh
cd "/Users/nidhishkumar/Personal/hackathons/BuildHybridAI 2026/orbit"
./scripts/run-android.sh --build-only
./scripts/run-android.sh
```

The first command builds without a phone. The second builds, installs, and opens Orbit on one connected authorized device over USB or Wi-Fi. `ANDROID_SERIAL=YOUR_SERIAL ./scripts/run-android.sh` selects a device using its identifier from `adb devices -l` when more than one is attached. The APK is written to `frontends/android/app/build/outputs/apk/debug/app-debug.apk`.

Type directly with the microphone off, or tap Orbit/the microphone, allow capture, and speak. The Firebase Live SDK handles model transport. Orbit separately manages 16 kHz capture, 24 kHz output, interruption, and playback-driven states. The latest output transcript appears below the mark. Backgrounding ends voice by default. Enable **Account and controls → Background conversation** to keep the current session active through a microphone foreground service with a Stop notification. **Hey Orbit · local wake phrase** also provides offline wake detection. Losing Live audio focus ends all listening. See [Android background voice](../platforms/android/android-background-voice.md) for usage, permissions, model size, and lifecycle behavior.

The default SDK root is `$HOME/Library/Android/sdk`; the runner detects it automatically. `source ~/.zshrc` also enables `adb` and `sdkmanager` in an existing terminal. adb reverse port forwarding remains available over USB or Wi-Fi for backend features; Live voice uses the phone's internet connection directly.

The S23 FE previously rejected installation for insufficient internal storage. Free some storage on the phone before retrying; around 2 GB free is a practical headroom target. The launcher reports that error and stops before opening the app. See [installation troubleshooting](../platforms/android/android-vscode.md#installation-fails-with-insufficient-storage). No phone data was removed during diagnosis. The debug build uses a registered local App Check debug token; a public Android release needs Play Integrity registration and release signing.

## Shared backend

```sh
cd "/Users/nidhishkumar/Personal/hackathons/BuildHybridAI 2026/orbit/backend"
uv sync --extra dev
uv run uvicorn orbit.main:app --host 0.0.0.0 --port 8000 --reload
```

Health is at [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health); [API docs](http://127.0.0.1:8000/docs) show implemented endpoints. The echo route is removed. Account-owned reminder routes are implemented. Provider integrations, persistent conversation history, and workflows remain planned. The new `GET /api/me` identity endpoint verifies Firebase ID tokens and requires a verified email. Private integration and stored-data APIs must use that identity and enforce ownership. See [the backend API](../architecture/api.md).

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Mac build succeeds with `CommandLineTools/Developer/...` search-path warnings | These two linker warnings are a [reported Swift 6.4 Command Line Tools build-system issue](https://github.com/swiftlang/swift-package-manager/issues/10557). If the output ends with `Built .../Orbit.app`, the app was built successfully. No Xcode installation or system-directory changes are needed for these warnings. |
| App Check HTTP 403 with `SERVICE_DISABLED` | Enable the [Firebase App Check API for this project](https://console.developers.google.com/apis/api/firebaseappcheck.googleapis.com/overview?project=270482381937), wait for propagation, and restart Orbit. |
| App Check rejects a debug token | Confirm the token is registered against the matching app in Firebase App Check. Re-run the configuration helper to restore local files; revoked tokens require replacement. |
| Mac `SecItemAdd (-34018)` | Rebuild this version. Start voice now uses AI Logic's limited-use token flow; the previous explicit cached-token request required a keychain entitlement absent from the ad-hoc build. |
| Mac audio error `-10875` | Rebuild this version, which matches the voice processor's input and output client formats. Check selected devices in System Settings → Sound if initialization still fails. |
| Microphone permission denied | Allow Orbit in macOS Privacy & Security → Microphone, the Android app's permissions, or the browser's site permissions; then retry. |
| Mac connects but no transcript or voice appears | Rebuild this version, which explicitly negotiates a mono microphone format. The earlier aggregate format produced zero-valued PCM. Use `--check-audio` to inspect sustained capture; a very quiet room can still produce a low peak. |
| Session disconnects or expires | End it and type or tap Orbit again; microphone capture never automatically resumes. |
| Phone installation fails for storage | Follow the Android guide, free internal space, and rerun the installer. |

## Verification and current limits

All three clients have compiled with Firebase Live. The cloud audio-to-audio protocol and the native Swift SDK's spoken response have been checked. Native Mac audio initialization and sustained microphone capture/resampling passed on this Mac after explicitly negotiating matching mono voice-processing formats. The user also confirmed a full microphone-to-Gemini-to-speaker conversation works in the native Mac app on 15 November 2026. The cloud SDK check independently passed audio-to-audio using generated speech. A cloud connection check alone does not prove device playback. Android hardware voice still requires an installed build on the S23 FE; browser microphone playback needs an interactive browser check.

Debug Mac builds log frame counts, signal peaks, and whether response/transcript parts arrived to the `com.orbit.macos` / `LiveVoice` logging category. These diagnostic messages do not contain audio, conversation text, or credentials.

Conversation memory is off by default and needs `ORBIT_DATA_KEY` on the backend; see [memory](../features/memory.md). Native transcripts are bounded in memory and reset when a new session starts; all clients show only the latest response caption. Google accounts are not preconnected. After backend configuration, users can connect several Google accounts and use Gmail, Chat, Calendar, Docs, and Sheets through the shared MCP gateway with explicit write review. Slack remains planned. The model also manages Orbit reminders through the authenticated reminder tool. See [Google Workspace](../integrations/google-workspace.md). App code does not save audio; cloud processing follows the selected Firebase/Gemini service's terms and configuration.

Quit the Mac app with **Cmd+Q**. Stop Vite and FastAPI with **Ctrl+C**. No client owns the backend process.

The single-screen interaction and runtime states are described in [assistant behavior](../features/assistant.md). `--check-typed` verifies actual native typed input from idle, spoken PCM, transcript, and disabled microphone capture with diagnostic playback muted.

## Google MCP configuration

The three clients compile without Google OAuth credentials. Run the backend for account/task cards; before configuration they show an explicit unavailable state. Add the backend-only environment and web OAuth client later using [Google Workspace setup](../integrations/google-workspace.md#server-configuration-when-ready). Google's preview program, API enablement, AI-agent OAuth client setting, and Chat configuration are separate from the existing Firebase setup.

Use one backend process. A native app's browser callback must reach the same backend; Android USB development needs `adb reverse tcp:8000 tcp:8000`, while other devices need a reachable HTTPS callback and matching registered redirect. No Android Studio installation is needed. Do not copy the OAuth client secret or encryption key into any frontend.

## Regression checks

`scripts/regression.py` runs the suites affected by your uncommitted changes:

| Suite | What it runs |
| --- | --- |
| backend | pytest with fakes (`-m "not playwright"`), then the real Playwright tests (`-m playwright`) with `--real` or when browser automation files changed |
| contracts | `scripts/check-tool-parity.py` and `scripts/check-screen-boundary.py`: static checks across all three clients, under a second |
| web | TypeScript, then every `test:*` script. `test:auth` runs only when `VITE_FIREBASE_AUTH_EMULATOR_URL` is set |
| android | Gradle unit tests and Kotlin compile |
| macos | `swift build` and the Swift check scripts |

```sh
python3 scripts/regression.py            # suites whose files changed since their last passing run
python3 scripts/regression.py --all      # everything
python3 scripts/regression.py --suite web
python3 scripts/regression.py --real     # include the real Playwright and real-backend checks
python3 scripts/regression.py --privacy  # screen privacy checks on every client (see below)
```

A suite that passed is skipped until its files change again. The state is kept in `.cache/regression-state.json`. Four Kiro hooks in `.kiro/hooks/` run checks automatically:

| Hook | When it runs | What it runs |
| --- | --- | --- |
| `regression-on-save` | After saving a backend, web or shared contract file | A fast, targeted run: the backend suite, or TypeScript plus the matching web checks |
| `privacy-on-save` | After saving screen-awareness code, or web code that could carry screen data to the cloud or memory (`live-voice`, `conversation`, `memory`) | `regression.py --privacy` for the saved client: the static screen boundary for all clients, then web `test:screen`, `test:nano` and `test:screen-canary`; Android `ScreenPolicyTest`; macOS `check-screen-policy` and the real on-device `check-local-vision` (recorded as skipped when Apple Intelligence isn't ready) |
| `tool-contract-parity` | After saving a shared tool config or a file that declares a Live tool or its enums | `check-tool-parity.py` |
| `regression-on-stop` | When an agent run finishes | Every affected suite, including the native builds, with an evidence report |

### Screen privacy checks

- **`test:screen-canary`** (web) runs the real `LiveVoice`, `ScreenAwareness`, `NanoVision` with the Firebase AI browser SDK, `ConversationLog` and `MemoryStore` together, with a fake Live socket, Prompt API, picker and backend. It plants unique tokens in the question typed on the screen card, the image and the local answer, then scans every sink: Live messages and tool responses, `fetch`, XHR, WebSocket, beacons, console output, browser storage, the conversation log, cards, memory uploads and the learning model's input. Tokens are searched raw, URL-encoded, JSON-escaped and inside base64. Positive controls fail the check if a sink isn't actually wired (ordinary typed text must reach memory) or if the tokens never reached the local model.
- **`check-screen-boundary.py`** (all clients, static) fails when screen code uses a network client (other than the pinned Android model download), a logger, a cloud or memory client, or storage for private values; when the screen tool's result references the answer, question or frame; or when code outside the screen modules reads a screen member that isn't on its reviewed list.
- Both checks were verified by planting leaks (a status result carrying the answer, a `console.info` of the answer, an Android `Log.d`, a Swift `print`, a tool result `put("last", answer)`, `screen.answer` read from `MainActivity` and `live-voice.ts`); each one was caught.
- **Limits:** the canary check is web-only, because the native screen classes need Android and macOS frameworks that don't run in a unit test. Native clients get the static boundary check, `ScreenPolicyTest` and `check-screen-policy`.

### Tool contract parity

`check-tool-parity.py` parses the declarations in `firebase.ts`, `VoiceViewModel.kt` and the Swift tool files, resolves each tool name and enum to its real values (a literal, a constant in the client's source, or a field in `shared/config`) and compares tools, parameter names, types, nesting, nullability, required fields and enum values, plus the `browse_web` and `workflows` model-field allowlists. An expression it can't resolve fails the check with the entry to add in the script, so nothing is skipped silently. `--dump` prints the parsed declarations.

### Evidence reports

Every run except `--hook-save` writes `.cache/regression-evidence/<time>-<mode>-<commit>.json` (the last 50 are kept); full runs, including the Stop hook, also write `latest.json` and `latest.md`. A report records:

- the commit, branch, the uncommitted files and a fingerprint of their contents, so results are tied to the exact tree;
- each command with its exit code, duration, the lines that show success or failure, and test counts where the runner reports them (pytest counts and skip reasons, Gradle JUnit totals, or a note when Gradle reused an earlier result instead of running the tests);
- every skipped check and why (unchanged since its last pass, not requested, no Auth emulator, not on macOS, local model unavailable);
- the kind of each check: **static**, **mocked** (fakes at the edges), **real** (a real external component on this machine, named in the note) or **build**;
- what no automated run covers, such as real Gemini Live, real Firebase Auth, real Google APIs and physical devices.
