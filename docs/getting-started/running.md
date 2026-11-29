# Run Orbit

1. [Documentation index](../README.md)
2. [Firebase setup](firebase.md)
3. [Using Orbit](using-orbit.md)

This guide takes a fresh checkout through dependencies, Firebase, the backend, each client, provider connections and first-use checks. Start with web and the backend, verify them, then add native clients and integrations. You can use one client or all four targets; they share one Firebase project, one account identity and one FastAPI backend.

## Before you start

### Accounts and access

You need a Firebase project you can configure, an email inbox for Orbit verification, and internet access for Firebase/model calls and initial dependency downloads. Google Workspace, Maps, Notion and GitHub each need their own configuration or consent. A Firebase login does not grant access to those services.

A Mac is required to build both Apple apps. An Android phone is required for the phone-specific acceptance checks. Local models require supported hardware/OS/browser features; installing Orbit does not make an unsupported device run Gemini Nano or Apple Intelligence.

### Toolchain

| Component | Requirement | Check |
| --- | --- | --- |
| Source | Git | `git --version` |
| Web and Firebase CLI | Node.js satisfying the web package's `^20.19` or `>=22.12` engine; use a supported Node 22.12+ installation for the shared tooling | `node --version`, `npm --version` |
| Backend and helpers | Python 3.11+ and uv | `python3 --version`, `uv --version` |
| Product browser | Installed Google Chrome; desktop Chrome also supplies supported web Nano inference | Open Chrome and check its version/settings |
| Android | JDK 17, Android SDK Platform 36, Build Tools 36.0.0, Platform Tools | `java -version`, `adb version` |
| macOS | Swift 6 with the macOS 26 SDK or later (Xcode 26+ or its Command Line Tools); app runtime macOS 14+ | `swift --version`, `xcrun --sdk macosx --show-sdk-version` |
| iOS | Xcode 26.2+ with an iOS Simulator runtime, XcodeGen; app runtime iOS 17+ | `xcodebuild -version`, `xcodegen --version` |
| Apple local AI | macOS/iOS 26+, eligible Apple Intelligence hardware, enabled/downloaded system model | Orbit's local-model availability check |

Install Node from [Node.js](https://nodejs.org/en/download), uv using [its installation guide](https://docs.astral.sh/uv/getting-started/installation/), and Chrome from [Google](https://www.google.com/chrome/). Android SDK installation is covered step by step in [Android from VS Code](../platforms/android/android-vscode.md). On macOS with Homebrew, `brew install uv` and `brew install xcodegen` install those two tools. Xcode is installed separately; opening it once completes platform/toolchain installation.

The launcher commands use Bash. Web/backend can also be run on other operating systems using the equivalent npm/uv commands below. Native Apple builds require macOS; the Android launcher defaults to the Mac SDK location unless `ANDROID_HOME` or `ANDROID_SDK_ROOT` is set.

## Get the source and install dependencies

Clone with the repository URL, or open an existing checkout:

```sh
git clone "YOUR_REPOSITORY_URL" orbit
cd orbit
```

The repository root contains `README.md`, `firebase.json`, `backend/`, `frontends/`, `shared/` and `scripts/`. Open this `orbit` folder in your editor and run the remaining commands from it unless a block explicitly changes directory. Every new terminal should start here.

Install the web dependencies:

```sh
cd frontends/web
npm ci
cd ../..
```

Install the backend and development checks:

```sh
cd backend
uv sync --extra dev
cd ..
```

Native dependencies are resolved by Gradle or Swift/Xcode during their builds. The Android build also prepares the pinned wake-word assets. Initial builds need internet and may take several minutes. The local vision model for Android is downloaded separately when enabling screen awareness.

**Expected result:** `frontends/web/node_modules/` and `backend/.venv/` exist, and both install commands finish successfully. Resolve dependency errors before proceeding; the small run scripts do not install npm packages for you.

## Firebase setup

Follow [Configure Firebase for Orbit](firebase.md) in full. It covers using your own project, registering the four app identities, enabling Email/Password Auth, provisioning AI Logic and registering App Check debug tokens.

The required order is:

1. Sign the Firebase CLI into an account with access to the intended project.
2. Register or identify the app IDs and update `shared/config/apps.json` and `.firebaserc`.
3. Enable Authentication and AI Logic in that project; enable/check App Check.
4. Run `python3 scripts/configure-firebase.py` for all mapped clients, or pass `web`, `android`, `macos` or `ios` to configure selected targets.
5. Match `ORBIT_FIREBASE_PROJECT_ID` in the backend to this project.

The helper writes ignored SDK configs and registered development tokens. A public source checkout does not include them. Do not copy another developer's App Check tokens. The guide includes the exact filenames, model settings, project-switching behavior and failure checks.

**Expected result:** the helper reports saved configuration for each requested client and Firebase Authentication has Email/Password enabled. Continue with the backend before testing reminder sync.

## Shared backend

### Create local configuration

From the root, copy the example only if `backend/.env` does not exist:

```sh
cp -n backend/.env.example backend/.env
```

Open `backend/.env` locally. Match its Firebase project and configure persistent encryption:

```dotenv
ORBIT_FIREBASE_PROJECT_ID=YOUR_FIREBASE_PROJECT_ID
ORBIT_GOOGLE_TOKEN_KEY=PASTE_A_GENERATED_FERNET_KEY
ORBIT_DATA_KEY=
```

Generate the key using the installed backend environment:

```sh
cd backend
uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
cd ..
```

Copy that output into `ORBIT_GOOGLE_TOKEN_KEY`. The name refers to the integration encryption key: Notion and GitHub use it too. Memory/private workflow values use `ORBIT_DATA_KEY` if set, otherwise this key. To separate the data key, generate another Fernet key and put it in `ORBIT_DATA_KEY`. Keep these keys with the database; changing them makes encrypted records unreadable.

Reminders alone do not need provider credentials or an encryption key. Memory needs a usable data/integration key. Google, Notion and GitHub cannot store connection tokens without the integration key. Do not leave placeholder text as a key; it must be an actual Fernet key.

To validate the integration key's format without printing it:

```sh
cd backend
uv run python - <<'PY'
import os
from dotenv import load_dotenv
from cryptography.fernet import Fernet
load_dotenv('.env')
key = os.environ.get('ORBIT_GOOGLE_TOKEN_KEY', '')
if not key:
    raise SystemExit('Set ORBIT_GOOGLE_TOKEN_KEY before checking its format')
Fernet(key.encode())
print('Integration key format is valid')
PY
cd ..
```

This checks the configured string, not whether it decrypts an existing database. Keep the matching key for existing records.

### Start and check the service

In its own terminal, from the root:

```sh
./scripts/run-backend.sh
```

Equivalent manual command:

```sh
cd backend
uv run uvicorn orbit.main:app --host 0.0.0.0 --port 8000 --reload --no-access-log
```

Keep this terminal open. In another terminal:

```sh
curl --fail http://127.0.0.1:8000/api/health
```

**Expected result:** `{"status":"ok","app":"orbit"}`. Open [the API documentation](http://127.0.0.1:8000/docs) to inspect routes. Private routes require a verified Firebase token; health does not. Health proves the process is running, not that Google or other provider credentials work.

The backend loads `backend/.env` at startup. Restart it after editing environment variables, encryption keys, OAuth credentials or shared configuration. Exported shell/IDE environment variables can take precedence over `.env`. Use one backend process for the local setup; browser/MCP sessions and provider concurrency coordination are in-process.

### Persistent data

The default database is `backend/.data/orbit.sqlite3`; `ORBIT_DB_PATH` overrides it. Workflow documents use `backend/.data/documents` unless `ORBIT_DOCUMENTS_DIR` is set. Browser working folders use `backend/.data/browser-sessions`. Google tokens, memory and private values are encrypted according to their respective key settings.

Keep `.data/`, `.secrets/` and `.env` private. Back up the database, document directory and the matching encryption keys together if you want to preserve your installation. Firestore, Cloud Functions and a Firebase service-account private key are not required for this backend. It verifies Firebase ID tokens using public certificates.

## Web

With the backend running, open another terminal at the root:

```sh
./scripts/run-web.sh
```

Or run `cd frontends/web` followed by `npm run dev`. Open **[http://127.0.0.1:5173](http://127.0.0.1:5173)**. Vite binds IPv4 loopback on port 5173 and proxies `/api` to `http://127.0.0.1:8000`. If the port is occupied, it stops instead of choosing another one. Use this exact address when checking that Orbit is the page you opened.

Sign up using the flow below. Type a request before enabling the microphone: a reply should play and a caption should appear without requesting microphone permission. Tap the orb/microphone to start capture explicitly.

Microphone and screen APIs require localhost or HTTPS. The default Vite server is not exposed to your LAN. Opening another machine's HTTP address is not an equivalent microphone-capable setup. Hiding the tab ends voice; returning requires explicit input.

To check the bundle:

```sh
cd frontends/web
npm run build
```

The bundle is written to `frontends/web/dist/`. Production serving requires HTTPS, `/api` forwarding to FastAPI, Firebase Auth authorized domains and the production App Check provider/site key. The dev-server setup does not deploy any hosting.

## Native macOS

Complete the Mac Firebase configuration first. Verify `swift --version` and the selected Apple developer directory, then run from the root:

```sh
./scripts/run-macos.sh --build-only
./scripts/run-macos.sh
```

The first command resolves Swift dependencies, builds, stages resources and signs `frontends/macos/dist/Orbit.app`; the second builds and opens it. The runner restarts a running Orbit when launching so bundled configuration is loaded. The Mac client reaches `http://127.0.0.1:8000/api` by default.

Allow login-keychain access if macOS asks while restoring/signing in. Microphone permission is requested only after you start voice. Screen Recording is only needed for screen awareness, not ordinary conversation. Switching windows keeps an explicitly started conversation running; hiding/closing Orbit, lock, sleep or End conversation stops it.

For diagnostics after configuration:

```sh
./scripts/run-macos.sh --check-typed
./scripts/run-macos.sh --check-prompt-voice
./scripts/run-macos.sh --check-voice
./scripts/run-macos.sh --check-audio
```

The typed/cloud voice checks use real Firebase and can consume API quota. Generated-speech checks leave microphone capture off; the audio check starts capture and needs microphone permission, but discards its local diagnostic frames. These are optional diagnostics, not setup prerequisites. See [the Mac guide](../../frontends/macos/README.md).

### Mac permissions after a rebuild

macOS ties Screen Recording, Microphone and keychain access to the app's code signature. By default `run-macos.sh` signs ad hoc, which gives every build a new signature. System Settings can still show Orbit switched on while macOS refuses it; the system log says `Failed to match existing code requirement for subject com.orbit.macos`.

**Fix it once, until the next build:** quit Orbit. In System Settings → Privacy & Security → Screen & System Audio Recording, select Orbit and remove it with **−**. Do the same under Microphone if voice stops working. Then open Orbit, ask to see your screen, allow it when macOS asks, and reopen Orbit if macOS says so.

**Keychain password prompt after a build:** Orbit keeps its sign-in session and device credential in one login-keychain item (`com.orbit.macos.secrets`), read once per launch, so an ad-hoc build asks for your Mac password once. Choose **Always Allow** so the rest of that launch doesn't ask again. A stable signature (below) stops the prompt altogether.

**Keep permissions across builds:** give the build a stable signature.

1. Open Keychain Access and choose **Keychain Access → Certificate Assistant → Create a Certificate…**.
2. Name it exactly `Orbit Local Signing`, set Identity Type to **Self-Signed Root** and Certificate Type to **Code Signing**, then create it.
3. Double-click the new certificate, open **Trust**, set **Code Signing** to **Always Trust**, and close the window. macOS asks for your password.
4. Run `./scripts/run-macos.sh`. It prints `Signed with "Orbit Local Signing"`.
5. Grant Screen Recording and Microphone once more, for the stable signing identity. Later builds keep them.

To use a different identity, set `ORBIT_SIGN_IDENTITY` (for example an Apple Development certificate). The certificate stays in your login keychain; delete it there to undo this.

## iPhone and iPad

Install Xcode 26.2+ with an iOS Simulator runtime and XcodeGen. Select the full Xcode toolchain:

```sh
sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
sudo xcodebuild -license accept
brew install xcodegen
xcodebuild -version
xcrun simctl list devices available
```

Complete `python3 scripts/configure-firebase.py ios`, then:

```sh
./scripts/run-ios.sh --build-only
./scripts/run-ios.sh
```

The runner generates `frontends/ios/Orbit.xcodeproj`, builds, and installs/launches on a booted Simulator or the first available iPhone Simulator. `ORBIT_IOS_SIMULATOR` chooses a named Simulator when none is booted. Both Apple targets compile `frontends/macos/Orbit/`; resources come from `scripts/apple-resources.sh`.

**Expected result:** Orbit opens in the Simulator and uses the Mac's backend at `127.0.0.1:8000`. An iOS build without Firebase files can compile but cannot sign in or use AI; complete Firebase setup before a runtime check.

For a physical device, connect/unlock/trust it, enable Developer Mode, configure your Apple signing team and supply the Mac's reachable LAN address:

```sh
ORBIT_IOS_TEAM=YOUR_TEAM_ID ORBIT_IOS_BACKEND=http://192.168.1.20:8000/api ./scripts/run-ios.sh --device
```

Replace the sample IP. The backend must be listening on `0.0.0.0`, and the network/firewall must allow port 8000. `ORBIT_IOS_BACKEND` is applied to device builds, not Simulator builds. The device runner selects an available connected iPhone/iPad; use one connected target when installing.

iOS needs 17+ for the app and 26+ with Apple Intelligence for local short tasks. Screen awareness and Hey Orbit are unavailable, and voice stops on backgrounding. See [the iOS guide](../platforms/ios/README.md) for signing, capabilities and physical-device acceptance still to perform.

## Android from VS Code

Use the [Android SDK guide](../platforms/android/android-vscode.md) for JDK/SDK installation. Required packages are Platform Tools, `platforms;android-36` and `build-tools;36.0.0`. Accept licenses using `sdkmanager --licenses`. The app targets API 36, runs on API 26+ and builds `arm64-v8a` by default; use a matching phone. Android Studio is optional.

After configuring the Android Firebase app:

```sh
./scripts/run-android.sh --build-only
```

Enable Developer options and USB debugging on the phone. Connect it, unlock it, accept the computer's RSA authorization prompt and check:

```sh
adb devices -l
```

The target must say `device`, not `unauthorized` or `offline`. Install and launch:

```sh
./scripts/run-android.sh
```

With several authorized devices:

```sh
ANDROID_SERIAL=YOUR_DEVICE_SERIAL ./scripts/run-android.sh
```

The APK is `frontends/android/app/build/outputs/apk/debug/app-debug.apk`. The runner installs it, runs `adb reverse tcp:8000 tcp:8000` and opens `com.orbit.app/.MainActivity`. The phone's backend address stays `http://127.0.0.1:8000/api`; adb forwards it to the development computer. Live calls use the phone's internet connection directly.

Check `adb reverse --list` if sign-in/Live works but sync fails. Re-establish forwarding after reconnecting a device. About 2 GB free is useful installation headroom; FastVLM setup needs additional model storage. The first build prepares wake-word assets. Enable Background conversation or Hey Orbit explicitly only after ordinary conversation works. See [background voice](../platforms/android/android-background-voice.md).

A debug APK allows local HTTP development. Release builds retain HTTPS-only traffic and need production signing/App Check configuration. For a debug phone without adb forwarding, change its backend entry in `shared/config/service.json` to a reachable development address and rebuild. For release use HTTPS.

## Sign up and sign in

1. Open a configured client and choose signup. Enter your name if desired, email and a manually typed password.
2. Open the Firebase verification email, complete its link, return to Orbit and select **I've verified my email**. Use resend and check spam if needed.
3. Finish guided setup or choose **Set up later**. Deferring onboarding does not configure integrations; connect them separately when ready.
4. Type `What is 7 times 8?`. Expect an audible answer/caption without microphone capture.
5. Tap the microphone, grant access and ask a short question. Use **End conversation** to release capture/playback.
6. On another client, sign in with the same Orbit email/password rather than creating another account. Shared records are owned by this Firebase UID.

Use **Already use Orbit? Sign in** for existing accounts and **Forgot password?** for recovery. Firebase Console/CLI login is a developer setup identity, not the Orbit user's login. Google service accounts/connections and Chrome profiles are also separate identities.

For settings, controls and example requests, continue with [Using Orbit](using-orbit.md). The [onboarding reference](onboarding.md) explains account persistence, optional dictation and permission boundaries.

## Network and device connections

| Caller | Backend URL | What must be running |
| --- | --- | --- |
| Web on the server computer | `/api` through Vite | Vite on 5173 and FastAPI on 8000 |
| Mac app | `http://127.0.0.1:8000/api` | FastAPI on that Mac |
| Android with adb | `http://127.0.0.1:8000/api` | FastAPI, authorized adb connection and reverse forwarding |
| iOS Simulator | `http://127.0.0.1:8000/api` | FastAPI on the Simulator's Mac |
| Physical iPhone/iPad | Reachable Mac/server URL through `ORBIT_IOS_BACKEND` | FastAPI, network reachability and local-network permission |
| Remote/deployed clients | Your HTTPS backend | Reachable server and correct web proxy/native configuration |

`localhost` names the machine opening the address. A phone browser following a provider callback to `localhost:8000` needs its own forwarding; reaching the API through a Mac LAN IP does not fix a localhost OAuth callback.

Google, GitHub and Notion backend callbacks accept HTTPS or loopback HTTP. For physical iOS or phones without suitable forwarding, use a reachable HTTPS callback, update the provider's registered callback where applicable and set its matching backend redirect variable. A plain LAN HTTP callback is not accepted by these validators. See each integration's setup guide before connecting from a phone.

## Turn on the remaining features

Complete the rows you intend to use. Provider secrets belong in `backend/.env`/`.secrets`, not the frontend. Restart FastAPI after changes, then connect your account inside Orbit.

| Feature | Operator setup | User setup and first check |
| --- | --- | --- |
| Reminders and task plans | Running backend, matched Firebase project | Enable notifications; create a reminder, then review a reminder plan |
| Memory | Valid data/integration Fernet key | Settings → Memory → enable; save a test fact and inspect it |
| Google Workspace/Drive | Web OAuth client, enabled APIs/scopes, integration key, callback | Accept disclosure, choose services, connect account, read a chosen resource; [complete guide](../integrations/google-workspace.md#server-configuration-when-ready) |
| Maps | Billing/API enabled and `ORBIT_MAPS_API_KEY` | Ask weather for a named city before trying location; [guide](../integrations/google-maps.md#setup) |
| Notion | Integration key, valid redirect; dynamic OAuth registration handled by Orbit | Open Notion workspaces, connect, read a page; [guide](../integrations/notion.md#setup-from-a-fresh-checkout) |
| GitHub | GitHub App client ID/secret/slug, integration key, callback | Authorize and install the App on selected repositories, read an issue; [guide](../integrations/github.md#set-up) |
| Orbit browser | Backend Node/npx and Chrome | Ask to browse `https://example.com`; review interactions; [guide](../integrations/browser-automation.md#setup) |
| Local Chrome | Installed Chrome; native launch or loopback web/backend | Open a page; profiles/Guest/windows depend on platform; [guide](../integrations/browser-actions.md) |
| Hybrid short tasks | Ready Nano or Apple model, or permitted cloud fallback | Check the fallback setting and source label; [setup](../features/hybrid-inference.md#platform-requirements) |
| Private screen awareness | Supported client/local model and OS source permission | Prepare model, approve, choose a source, analyze, then Stop; [guide](../features/screen-awareness.md#platform-setup) |
| Workflows | Backend; browser/providers needed by the recorded steps | Do a task, request a workflow draft, review/save/run it; [guide](../features/workflows.md) |
| Cross-device actions | Same verified Orbit account and reachable backend on each active client | Show a test note on the other device; Mac page opening needs approval there |

Kiro is development tooling and is not required by an Orbit end user. Developers can follow [Kiro setup and workflow](../development/kiro.md). [Firebase AI Logic architecture](../architecture/firebase-ai-logic.md) explains which requests run locally or in the cloud.

## Check the complete setup

Use a test resource you own for each connected provider. Start with reads; only approve a write whose exact review matches what you intend.

- Backend health returns the expected JSON and the API docs open.
- Signup/verification and typed Live replies work on the chosen client; microphone input is checked separately.
- A reminder reports synced, remains after reopening Orbit and appears on a second signed-in client.
- Notification permission is enabled and a short future reminder actually alerts on the intended device.
- Memory is available and can save/list/delete a test fact when enabled.
- Every connected provider returns a read card naming the correct account/workspace/repository. A connection badge alone is not an execution check.
- An approved test write reports its actual result; cancelled/expired reviews produce no success claim. Gmail retains its configured undo window.
- The Orbit browser can load a public page; its isolated session is distinct from your signed-in Chrome.
- A hybrid task shows its inference source. Local-only screen analysis succeeds on supported hardware or gives an explicit local-unavailable result.
- Stop screen access, stop listening and sign out release the relevant device/session state.

The steps in [Using Orbit](using-orbit.md#check-your-setup-with-example-requests) provide concrete requests and expected results. Features marked unavailable on a platform cannot be enabled by supplying more credentials. Slack has no runtime integration; iOS screen awareness and locked-screen voice are not implemented.

## Starting, updating and stopping

For ordinary use, start the backend and your chosen client in separate root terminals. Leave the backend running while clients need shared data. Native app launchers build and install/open development apps; closing an app does not stop FastAPI.

`./scripts/update-apps.sh` refreshes the web dependencies, backend dependency/config loading and Mac/Android builds; select `--mac`, `--android`, `--web` or `--backend`, or use `--no-launch`. It does not start the web/backend servers. Use `run-ios.sh` for iOS. Native shared-config changes require a rebuild; model settings take effect on a fresh Live connection.

Quit Mac with Cmd+Q, stop web/backend terminal processes with Ctrl+C, and stop Android background listening from Orbit or its ongoing notification. Keep the database/config files if you want to resume the same installation.

## Troubleshooting

| Symptom | Next check |
| --- | --- |
| `npm`/`uv`/`python3` not found | Install the prerequisites and reopen the integrated terminal so PATH is refreshed |
| Port 5173 or 8000 is occupied | Identify the process with your OS port tools, stop the intended service and restart; Vite uses strict port 5173 |
| SDK config file missing | Complete the Firebase mapping and run the helper for that client |
| App Check `SERVICE_DISABLED` or token rejected | Follow [Firebase troubleshooting](firebase.md#troubleshooting); check the same project and app registration |
| Login works but reminders say unauthorized | Backend project ID, verified email, current login token and reachable API |
| Memory/Notion/GitHub not configured | Valid Fernet integration/data key and provider-specific settings; restart backend |
| Google `not_configured` | Valid Web OAuth JSON with a `web` object, readable configured path and integration key |
| OAuth `redirect_uri_mismatch` or callback cannot load | Exact registered URI, backend redirect variable, correct port/host/scheme and phone callback reachability |
| Android is `unauthorized` or install fails | Unlock/authorize USB debugging, select one device, check ABI/API and free storage |
| Android sync fails while Live works | Running backend and `adb reverse --list`; the two use separate network paths |
| iPhone uses its own localhost | Set `ORBIT_IOS_BACKEND` with `--device`, rebuild, check network permission/firewall |
| iOS only compiles but AI fails | Supply both Firebase plists and a registered debug token; Simulator build success does not validate them |
| Mac keychain `-34018` | Check the documented debug/limited-use App Check path and signing; see [Mac permissions](#mac-permissions-after-a-rebuild) |
| Mic/capture fails after a Mac rebuild | Stable signing identity and Privacy & Security grants; optionally use `--check-audio` |
| Local model unavailable | Check supported hardware/OS/browser, model readiness/download and foreground requirements; no cloud fallback exists for screen content |
| A setting/config edit has no effect | Restart the relevant service/client, rebuild native bundles and check shell environment overrides |

## Verification and current limits

Read the generated regression evidence for the exact checkout and distinguish builds, mocked boundaries and real service checks. Real Nano on supported Android hardware/Chrome, physical iPhone/iPad audio/notification acceptance and broader provider writes still need their documented acceptance checks. Public HTTPS hosting, release signing and production App Check must be configured separately from this local setup.

## Regression checks

`scripts/regression.py` runs the suites affected by your uncommitted changes:

| Suite | What it runs |
| --- | --- |
| backend | pytest with fakes (`-m "not playwright"`), then the real Playwright tests (`-m playwright`) with `--real` or when browser automation files changed |
| contracts | `scripts/check-tool-parity.py` and `scripts/check-screen-boundary.py`: static checks across web, Kotlin and shared Apple code, under a second |
| web | TypeScript, then every `test:*` script. `test:auth` runs only when `VITE_FIREBASE_AUTH_EMULATOR_URL` is set |
| android | Gradle unit tests and Kotlin compile |
| macos | `swift build` and standalone Swift checks, including a real local hybrid check when available |
| ios | Catalyst compile and Simulator build when Xcode, XcodeGen and private Firebase config are present |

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
