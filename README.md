# Orbit

Orbit is a voice and text personal assistant for web, Android, macOS, iPhone and iPad. One verified Firebase account connects conversations, reminders, task plans, memories and saved workflows across devices through a shared FastAPI backend.

| Client or service | Technology | Guide |
| --- | --- | --- |
| Web | React 19, TypeScript, Vite | [Web](frontends/web/README.md) |
| Android | Kotlin, Jetpack Compose | [Android](frontends/android/README.md) |
| macOS | Swift 6, SwiftUI, Swift Package Manager | [macOS](frontends/macos/README.md) |
| iPhone and iPad | SwiftUI, shared Apple sources, XcodeGen | [iOS](docs/platforms/ios/README.md) |
| Backend | Python, FastAPI, SQLite | [Backend](backend/README.md) |

## Features

- **Talk or type:** Firebase AI Logic connects each client directly to Gemini Live. Typed requests receive spoken replies without starting the microphone. Signup asks for name, email and a manually typed password, followed by email verification and optional guided setup.
- **Remember and continue:** opt-in Memory keeps conversations for 24 hours, supports continuation on another device, and stores explicit or learned facts with evidence checks and encryption.
- **Plan and remind:** create, edit, complete, snooze and cancel reminders; review a task plan on another signed-in device. Reminder and task changes have durable local outboxes and operation IDs.
- **Use connected services:** Gmail, Calendar, Docs, Sheets, Chat and Drive use the backend's Google Workspace REST gateway; preview MCP transport is optional. Notion and GitHub use hosted MCP servers. Google Maps supplies places, routes and weather.
- **Review changes:** cards show proposed actions and actual results. The user's own spoken or typed answer can approve supported reviews; sensitive GitHub actions require a typed repository name. The assistant cannot approve proposals.
- **Work with cards:** notes, checklists, charts, file previews and integration results share a stage with minimize, maximize, close and Undo. Buttons and settings can be addressed by voice or text; OS permission dialogs and private fields require direct interaction.
- **Browse and repeat:** a separate signed-out Playwright MCP browser supports approved website interactions. Saved workflows pause for choices, private values and approvals.
- **Act across devices:** show a card on another registered device or ask a Mac to open a page, with approval on that Mac. Local Chrome actions support platform-specific tabs, windows, profiles and handoffs.

See the [documentation index](docs/README.md), [system flows](docs/architecture/flows.md), and [backend API](docs/architecture/api.md) for contracts and platform limits.

## Firebase AI Logic

Firebase AI Logic is Orbit's client inference layer. The shared [voice configuration](shared/config/voice.json) selects `gemini-3.1-flash-live-preview`, Puck and the system instruction for live audio and typed conversations. Fixed account/setup prompts use `gemini-3.8-flash-tts`, with system speech fallback. Cloud calls use the Gemini Developer API backend and limited-use App Check tokens.

Memory learning, mail/Chat summaries, draft rewrites, conversation titles and workflow names prefer a ready local model. Web and supported Android phones use Gemini Nano through Firebase AI Logic. macOS and iOS use Apple Foundation Models directly, with Firebase AI Logic for permitted cloud fallback. Results report **On this device** or **In the cloud**; the per-device privacy setting controls fallback.

Screen awareness is local-only: Firebase AI Logic `ONLY_ON_DEVICE` with an inference-source check on web and supported Android phones, FastVLM through LiteRT-LM on other Android phones, and Vision OCR plus Apple Foundation Models on macOS. Screen images, OCR, questions and answers stay on the capturing device. iOS screen awareness is unavailable. Offline reminder capture is local-only on web and Apple clients.

See [Firebase AI Logic implementation evidence](docs/implementation.md#firebase-ai-logic), [hybrid inference](docs/features/hybrid-inference.md) and [screen awareness](docs/features/screen-awareness.md) for routing details and source references. The [architecture guide](docs/architecture/firebase-ai-logic.md) explains SDK initialization, Live audio/tool flow, the six hybrid task contracts and strict local-screen enforcement.

## Kiro

Orbit's Kiro workflow is recorded in [`.kiro/`](.kiro/): requirements, designs and task checklists for 13 feature specifications; five steering documents covering product, architecture and privacy; four hooks for regression, screen privacy and tool-contract checks; and MCP configuration for Firebase, Orbit diagnostics and Playwright. Firebase AI Logic, Auth and setup skills are available to the development agent.

Shared configuration and fixtures connect the specs to the web, Kotlin and shared Swift implementations. The diagnostics MCP exposes demo readiness, client capabilities and verification reports. Hooks invoke repository checks and record what ran, what used fakes, and what was skipped. See [Kiro usage and repository evidence](docs/implementation.md#kiro) for development workflow details. The [Kiro guide](docs/development/kiro.md) walks through editor prerequisites, the thirteen specs, five steering files, three MCP servers, four hook commands and recorded verification.

## Run locally

The [complete setup guide](docs/getting-started/running.md) covers a fresh checkout through all clients and integrations, including credentials, permissions, phone networking, expected results and troubleshooting. Start with web and the backend, then add the platforms you need.

### 1. Install tools and project dependencies

Use Node/npm compatible with the web package, Python 3.11+, uv and a modern browser. Native clients additionally need the [Android SDK/JDK](docs/platforms/android/android-vscode.md), the [Apple toolchain](docs/getting-started/running.md#native-macos), or [Xcode/XcodeGen for iOS](docs/platforms/ios/README.md).

From the repository root:

```sh
cd backend
uv sync --extra dev
cd ../frontends/web
npm ci
cd ../..
```

### 2. Configure your Firebase project

Follow [Firebase setup](docs/getting-started/firebase.md): register the intended app IDs, update `shared/config/apps.json`/`.firebaserc`, enable Email/Password Auth, provision AI Logic and configure App Check. The supplied project mapping does not grant a fresh checkout access to that project. After selecting a project you can administer:

```sh
npx -y firebase-tools@latest login
python3 scripts/configure-firebase.py
```

The helper downloads private SDK configs and registers development tokens for the mapped clients. Pass a platform name to configure only that client. The Firebase guide explains the exact registration commands, generated files and project-switching details.

### 3. Configure backend identity and encryption

```sh
cp -n backend/.env.example backend/.env
cd backend
uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
cd ..
```

Edit `backend/.env`: set `ORBIT_FIREBASE_PROJECT_ID` to your Firebase project and copy the generated key into `ORBIT_GOOGLE_TOKEN_KEY`. Memory uses `ORBIT_DATA_KEY` when supplied, otherwise the integration key. Preserve the keys with the database. Add provider credentials through the guides below; none belong in frontend source.

### 4. Start the backend and web

In one root terminal:

```sh
./scripts/run-backend.sh
```

In another root terminal:

```sh
./scripts/run-web.sh
```

Check [backend health](http://127.0.0.1:8000/api/health), then open **[http://127.0.0.1:5173](http://127.0.0.1:5173)**. Create an Orbit account, verify its email, finish/defer onboarding and type a short question. Typing should receive speech/caption without starting microphone capture. Enable the microphone explicitly for a separate voice check.

### 5. Add native clients and integrations

Run the launcher for each configured platform from the root:

```sh
./scripts/run-macos.sh
./scripts/run-android.sh
./scripts/run-ios.sh
```

Native launchers accept `--build-only`. Android needs an authorized arm64 phone for installation; the runner forwards backend port 8000 through adb. iOS Simulator uses the Mac's backend, while a physical device needs signing and a reachable `ORBIT_IOS_BACKEND`. [Networking and device setup](docs/getting-started/running.md#network-and-device-connections) explains the addresses and provider callbacks.

| Feature | Detailed setup |
| --- | --- |
| Google Workspace and Drive | [OAuth client, APIs/scopes, account consent and read/write checks](docs/integrations/google-workspace.md#server-configuration-when-ready) |
| Maps | [Billing/API key and named-place/location checks](docs/integrations/google-maps.md#setup) |
| Notion | [Encryption key, dynamic OAuth and workspace consent](docs/integrations/notion.md#setup-from-a-fresh-checkout) |
| GitHub | [GitHub App, callback, installation and permissions](docs/integrations/github.md#set-up) |
| Browser automation | [Backend Node/Chrome and the isolated browser](docs/integrations/browser-automation.md#setup) |
| Local inference and screen | [Hybrid model requirements](docs/features/hybrid-inference.md#platform-requirements), [screen model/permission setup](docs/features/screen-awareness.md#platform-setup) |
| Kiro development | [Specs, steering, MCP servers, skills, hooks and evidence](docs/development/kiro.md) |

After setup, follow [Using Orbit](docs/getting-started/using-orbit.md) for example requests, expected outcomes, review controls, reminders, Memory, screen access and workflows. Sign in with the same verified Orbit account on every client whose data should be shared.

Private configs, debug tokens, OAuth secrets, encryption keys and databases stay outside Git. The launchers produce local development builds. Public hosting, HTTPS, production App Check and release signing require the [distribution configuration](docs/getting-started/firebase.md#8-production-provider-configuration).

## Verification and remaining work

Run `python3 scripts/regression.py` for affected suites, `--all` for all suites, `--real` for optional browser/backend integration checks, and `--privacy` for screen boundaries. Read `.cache/regression-evidence/latest.md` for that run's results and skips.

The iOS app has simulator build and runtime evidence; physical iPhone/iPad acceptance remains pending. Real Gemini Nano on supported Android hardware and in Chrome, broader cloud-fallback acceptance, several provider writes and release distribution need validation. Slack has specifications but no application integration. The [implementation guide](docs/implementation.md#verification-limits) records implementation evidence and verification limits.
