# Orbit

<p align="center">
  <a href="#clients"><img src="https://img.shields.io/badge/Clients-Web%20%7C%20Android%20%7C%20macOS%20%7C%20iOS-5FDCFF?style=flat-square" alt="Clients: Web, Android, macOS and iOS" /></a>
  <a href="#firebase-ai-logic"><img src="https://img.shields.io/badge/Firebase-AI%20Logic-FFCA28?style=flat-square&amp;logo=firebase" alt="Firebase AI Logic" /></a>
  <a href="#kiro"><img src="https://img.shields.io/badge/Kiro-Specs%20%26%20Hooks-8B5CF6?style=flat-square" alt="Kiro: Specs and Hooks" /></a>
</p>

<p align="center">
  <a href="frontends/web/README.md"><img src="https://img.shields.io/badge/React-19-149ECA?style=flat-square&amp;logo=react" alt="React 19" /></a>
  <a href="frontends/android/README.md"><img src="https://img.shields.io/badge/Kotlin-Compose-7F52FF?style=flat-square&amp;logo=kotlin" alt="Kotlin and Compose" /></a>
  <a href="frontends/macos/README.md"><img src="https://img.shields.io/badge/Swift-6-F05138?style=flat-square&amp;logo=swift" alt="Swift 6" /></a>
  <a href="backend/README.md"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&amp;logo=python" alt="Python 3.11 or later" /></a>
</p>

<p align="center">
  <img src="docs/assets/orbit.png" alt="Orbit app icon: a cyan planet and orbit with an amber satellite" width="160" height="160" />
</p>

<p align="center"><strong>Voice, memory and actions across your devices.</strong></p>

Orbit is a voice and text personal assistant for web, Android, macOS, iPhone and iPad. It is built for people who move between a phone and a computer while managing email, schedules, notes and project work. One verified Firebase account connects your reminders, task plans, service connections, saved workflows and opt-in conversation memory.

Start with a conversation, turn useful context into a plan, and review actions on cards. Short tasks use a ready device model first, with cloud inference governed by your device setting. Your account's reminders, plans and pending approvals are accessible across signed-in devices, so you can start on your phone and review the work on your computer.

1. [Demo](#demo)
2. [Features](#features)
3. [Architecture](#how-orbit-works)
4. [Firebase AI Logic](#firebase-ai-logic)
5. [Kiro](#kiro)
6. [Setup](#run-locally)
7. [Documentation](docs/README.md)

## Demo

| Video walkthrough | Animated preview |
| :---: | :---: |
| ![Orbit demo video coming soon](docs/assets/demo-video-placeholder.svg) | ![Orbit animated GIF coming soon](docs/assets/demo-gif-placeholder.svg) |

<!-- DEMO_VIDEO: Replace the video placeholder with a thumbnail linked to the walkthrough. -->
<!-- DEMO_GIF: Replace the animated-preview placeholder with the actual GIF. -->

## One workflow, across devices

A project email can become a summary, a reminder plan and an approved reply within the same assistant:

| Step | Try it | What Orbit brings together |
| --- | --- | --- |
| Find the context | Ask for a project email after connecting Google Workspace | Gmail results and thread content in a dedicated card |
| Make it concise | Tap **Summarize** on the thread | A short summary with **On this device** or **In the cloud** attribution |
| Plan the follow-up | Ask for a reminder plan to review the proposal and prepare a response | A reviewable plan with account-owned, synchronized reminders |
| Continue on a computer | Open Orbit on a second device using the same account | The shared task plan and pending approvals |
| Take the action | Ask Orbit to prepare a reply, inspect its recipients and text, then approve | A draft review, explicit send confirmation and the recorded execution result |

For repeated routines, saved workflows combine supported browser, Google Workspace, reminder, card and device steps. Choices, private inputs and consequential actions have their own user controls. See [example requests](docs/getting-started/using-orbit.md), [task continuation](docs/features/task-continuation.md) and [workflows](docs/features/workflows.md).

## Features

- **Talk or type:** Gemini Live streams spoken replies and captions. Typed requests work with the microphone off; voice capture starts with your explicit action and permission.
- **Remember and continue:** opt-in Memory keeps conversation turns for 24 hours, supports continuation on another device, and stores explicit or learned facts with evidence checks and encryption.
- **Plan and remind:** create, edit, complete, snooze and cancel reminders. Review a reminder plan on another signed-in device; durable outboxes keep prepared reminder/task changes while offline.
- **Use connected services:** Gmail, Calendar, Docs, Sheets, Chat and Drive use the Google Workspace gateway. Notion, GitHub and Maps add workspace, repository, place, route and weather tools.
- **Keep control of changes:** cards show the target, account, proposed action and actual result. Your own supported spoken/typed confirmation or card action approves a review; sensitive GitHub actions need a typed repository name.
- **Work with contextual cards:** notes, checklists, charts, file previews and provider results share one stage with minimize, maximize, close and Undo.
- **Browse and repeat:** a separate signed-out Playwright MCP browser supports approved interactions. Saved workflows pause for choices, private values and approvals.
- **Act across devices:** show a card on another active Orbit device or ask a Mac to open a page, with approval on that Mac.
- **Use local inference:** short tasks prefer supported device models. Screen awareness on supported web, Android and Mac configurations runs entirely on the capturing device.

## Clients

| Client or service | Technology | Guide |
| --- | --- | --- |
| Web | React 19, TypeScript, Vite | [Web](frontends/web/README.md) |
| Android | Kotlin, Jetpack Compose | [Android](frontends/android/README.md) |
| macOS | Swift 6, SwiftUI, Swift Package Manager | [macOS](frontends/macos/README.md) |
| iPhone and iPad | SwiftUI, shared Apple sources, XcodeGen | [iOS](docs/platforms/ios/README.md) |
| Backend | Python 3.11+, FastAPI, SQLite | [Backend](backend/README.md) |

macOS and iOS compile the same Swift feature stores, tool declarations and card models, with platform adapters for audio, links, capture and app lifecycle. Shared configuration and fixtures keep the TypeScript, Kotlin and Swift implementations aligned.

### A consistent voice and card interface

The Orbit orb makes listening, working and speaking states visible. Captions and typed input sit alongside voice, while contextual cards hold the details: a mail thread, a reminder plan, a chart, a draft or an approval. Cards share minimize, maximize, close and Undo controls.

The clients use the same [design tokens](shared/design/glass.json), bundled Chakra Petch and IBM Plex fonts, and shared card-layout rules. React, Compose and SwiftUI provide native interaction patterns; reduced-motion handling and labeled controls support the card experience. See [card behavior and design](docs/features/task-cards.md) and [rich text](docs/features/rich-text.md).

## How Orbit works

The clients connect directly to Firebase AI Logic for conversation. FastAPI authenticates account-owned operations, persists data and coordinates provider access.

```mermaid
flowchart LR
    User["You"] --> Clients["Orbit clients<br/>Web / Android / macOS / iOS"]
    Clients --> Auth["Firebase Authentication<br/>Verified account identity"]
    Clients <-->|"Voice, text and tool events"| Live["Firebase AI Logic<br/>Gemini Live + App Check"]
    Clients <-->|"Account data and commands"| API["FastAPI"]
    API --> Data["SQLite<br/>Reminders, tasks, workflows<br/>Encrypted memory and tokens"]
    API --> Google["Google Workspace<br/>REST / optional preview MCP"]
    API --> Providers["Notion / GitHub / Maps<br/>Remote MCP"]
    API --> Browser["Isolated browser<br/>Playwright MCP"]
```

A single account owns records across devices. Live audio flows directly between the client and Firebase AI Logic; FastAPI handles authenticated data, synchronization and service operations. Local models run on the client through the inference paths below. See [system flows](docs/architecture/flows.md) and the [backend API](docs/architecture/api.md).

### From a request to an approved action

Reads can return immediately. A write first becomes a review bound to its exact target, arguments and digest. The assistant prepares the review, and your approval authorizes execution.

```mermaid
sequenceDiagram
    actor User
    participant Client as Orbit client
    participant Model as Gemini Live
    participant API as FastAPI
    participant Provider as Connected service
    User->>Client: Request a change
    Client->>Model: Send the request
    Model->>Client: Function call and arguments
    Client->>API: Prepare an account-owned action
    API-->>Client: Review, exact fields and digest
    Client-->>User: Show the exact change for review
    User->>Client: Approve using a supported user control
    Client->>API: Approve the displayed digest
    API->>API: Validate ownership, review and provider guards
    API->>Provider: Execute the approved operation
    Provider-->>API: Operation result
    API-->>Client: Record and return the outcome
    Client-->>User: Show the actual outcome on the card
```

Approval comes from your own card action or supported spoken/typed response. GitHub high-tier actions use a typed `owner/name` confirmation; Gmail sends have a dedicated confirmation and an undo window. OS permission dialogs, private fields and receiving-device page opening use their own direct controls. The review and execution record keep the requested change and its outcome visible. [Confirmation rules](docs/features/confirmations.md)

## Firebase AI Logic

Firebase AI Logic powers cloud inference across all four clients and Gemini Nano inference on supported web and Android devices. Cloud calls use the **Gemini Developer API** backend and **limited-use App Check tokens**. Firebase Authentication provides the Orbit identity; App Check protects model requests. The shared Apple runner pairs native Apple Foundation Models with Firebase AI Logic for its permitted cloud path.

### What uses it

| Workload | Model or runtime | Behavior |
| --- | --- | --- |
| Live voice and typed conversation | `gemini-3.1-flash-live-preview`, Puck | Streaming audio, transcription and function calling through each client's Live SDK |
| Fixed account/setup speech | `gemini-3.8-flash-tts` | Fixed prompt text, with system speech fallback; passwords remain manually typed |
| Short tasks | Ready local model, otherwise permitted `gemini-3.8-flash` | Learning, summaries, draft rewrites, conversation titles and workflow names |
| Local screen analysis | Nano through Firebase AI Logic on web/supported Android | `ONLY_ON_DEVICE` and strict inference-source checks keep this path local |

Model, voice, instructions and task budgets live in [`voice.json`](shared/config/voice.json), [`hybrid-tasks.json`](shared/config/hybrid-tasks.json) and [`memory-tool.json`](shared/config/memory-tool.json). Native apps bundle these settings, so changes require a rebuild and a fresh Live session.

### Six practical hybrid tasks

The shared task contracts apply device readiness, input limits, structured-output validation and source attribution to everyday work:

| Task | Where it helps |
| --- | --- |
| `memory_learning` | Extracts evidence-backed facts from opted-in conversation turns; the backend validates facts before saving |
| `card_summary` | Summarizes a mail thread or Chat messages directly on its card |
| `draft_rewrite` | Makes an email or Chat draft shorter or friendlier and prepares a fresh review for approval |
| `offline_reminder` | Interprets a typed reminder locally on supported web and Apple clients and queues it for synchronization |
| `continue_title` | Gives a conversation-continuation card a concise title |
| `workflow_title` | Suggests an editable name and description for a saved-workflow draft |

### How inference is routed

The six short-task contracts check platform support, local readiness, input budget and the device's **Use the cloud when this device can't run it** setting. Web and Android use `PREFER_ON_DEVICE` when fallback is permitted and `ONLY_ON_DEVICE` for a local-only choice. Eligible requests take a direct cloud route when input size or local model readiness calls for it.

```mermaid
flowchart TD
    Request["Request"] --> Kind{"Workload"}
    Kind -->|"Voice or ordinary typed conversation"| Live["Firebase AI Logic<br/>Cloud Gemini Live"]
    Kind -->|"Supported short task"| Ready{"Local model ready<br/>and input within budget?"}
    Ready -->|"Yes"| Local["On-device task<br/>Nano / Apple Foundation Models"]
    Ready -->|"No"| Allowed{"Cloud fallback allowed<br/>for this task and device?"}
    Allowed -->|"Yes"| Cloud["Firebase AI Logic<br/>Cloud task model"]
    Allowed -->|"Local only"| Keep["Keep the request on this device<br/>Explain the local model requirement"]
    Local --> Label["Validated result<br/>On this device / In the cloud"]
    Cloud --> Label
    Kind -->|"Screen: web / Android / macOS"| Consent["User approval<br/>and OS source selection"]
    Consent --> Screen["Local model only<br/>Nano / FastVLM / Mac OCR + Foundation Models"]
    Screen --> Private["Private local panel<br/>Screen data stays on this device"]
```

Eligible tasks can use the configured cloud path when local execution needs it, subject to the per-device setting. Memory learning also validates structured output and permits one cloud retry when configured. Results display **On this device** or **In the cloud**. Rewrites prepare a fresh review, and summaries stay on their cards.

| Platform | Local short-task implementation |
| --- | --- |
| Supported desktop Chrome | Gemini Nano through Firebase AI Logic |
| Supported Android phone | Nano through `firebase-ai-ondevice` and AICore |
| macOS 26+ with Apple Intelligence | Native Apple Foundation Models, with the per-device setting governing Firebase cloud fallback |
| iOS 26+ with Apple Intelligence | Shared Apple runner with the same task contracts and cloud setting |

Screen awareness has a separate, strictly local path: Nano on supported Chrome, Nano or installed FastVLM through LiteRT-LM on Android, and Vision OCR plus Foundation Models on macOS. Captured content and the local panel's questions and answers stay on the capturing device. Screen analysis pauses cloud voice and keeps its context private to that panel. Offline reminder capture is also local-only on supported web and Apple clients. Live conversation uses cloud Gemini.

### Runtime integration

The [web hybrid adapter](frontends/web/src/lib/hybrid-task.ts) imports `getAI`, `getGenerativeModel`, `InferenceMode` and `InferenceSource` from `firebase/ai`. Its core text-generation call uses task settings supplied by the runner:

```ts
const model = getGenerativeModel(
  getAI(hybridApp(), {
    backend: new GoogleAIBackend(),
    useLimitedUseAppCheckTokens: true,
  }),
  {
    mode: InferenceMode.PREFER_ON_DEVICE,
    inCloudParams: {
      model: params.cloudModel,
      systemInstruction: params.instruction,
      generationConfig: { maxOutputTokens: params.maxOutputTokens },
    },
    onDeviceParams: {
      createOptions: {
        ...textOnly,
        initialPrompts: [{
          role: 'system',
          content: [{ type: 'text', value: params.instruction }],
        }],
      },
    },
  },
)
const result = await model.generateContent(prompt)
const source = result.response.inferenceSource
```

The production adapter selects `PREFER_ON_DEVICE`, `ONLY_ON_DEVICE` or `ONLY_IN_CLOUD` from the routing decision and applies JSON constraints for structured tasks. [Android's runner](frontends/android/app/src/main/kotlin/com/orbit/app/HybridTask.kt) uses the corresponding Firebase inference modes; the [Apple runner](frontends/macos/Orbit/Features/Hybrid/HybridTask.swift) implements the same shared task contract.

Live streaming, transcription, audio replies and function calls use the client SDK directly: [web Live setup](frontends/web/src/lib/firebase.ts), [Android Live controller](frontends/android/app/src/main/kotlin/com/orbit/app/VoiceViewModel.kt) and [Apple Live session](frontends/macos/Orbit/Features/Voice/VoiceSession.swift). Dependencies are `firebase` ^13.3 on web, Android BoM 35.2.0 plus `firebase-ai-ondevice` 16.0.0-beta08, and `firebase-ios-sdk` 13.2.0 on Apple.

Read [Firebase project setup](docs/getting-started/firebase.md), [AI Logic architecture](docs/architecture/firebase-ai-logic.md), [hybrid tasks](docs/features/hybrid-inference.md) and [screen privacy](docs/features/screen-awareness.md) for configuration and platform requirements.

## Kiro

Kiro is used for spec-driven development, persistent project guidance, automated checks and tool-assisted inspection. Orbit's [`.kiro/`](.kiro/) directory keeps requirements, design decisions and implementation tasks beside the application code, so the development workflow follows explicit product contracts across the backend and all four clients.

| Capability | Repository artifacts | Role |
| --- | --- | --- |
| Specifications | [13 feature spec sets](.kiro/specs/), including hybrid [requirements](.kiro/specs/hybrid-inference/requirements.md), [design](.kiro/specs/hybrid-inference/design.md) and [tasks](.kiro/specs/hybrid-inference/tasks.md) | Acceptance criteria, architecture and implementation/acceptance checklists |
| Steering | [Five always-included documents](.kiro/steering/) | Product scope, stack, structure, frontend parity and inference/privacy boundaries |
| Hooks | [Four event hooks](.kiro/hooks/) | Targeted regression, screen privacy, tool-schema parity and affected-suite verification |
| MCP | [Workspace server configuration](.kiro/settings/mcp.json) | Firebase inspection/documentation, read-only Orbit diagnostics and developer Playwright tools |
| Skills | [Firebase AI Logic, Auth and setup skills](.kiro/skills/) | Platform-specific development guidance |

### Development flow

```mermaid
flowchart TD
    Requirements["Requirements"] --> Design["Design"]
    Design --> Tasks["Implementation tasks"]
    Tasks --> Code["Backend + TypeScript + Kotlin<br/>Shared Swift for macOS / iOS"]
    Steering["Steering<br/>Product, contracts and privacy"] --> Code
    MCP["MCP tools<br/>Firebase / diagnostics / Playwright"] --> Code
    Shared["Shared config and fixtures"] --> Code
    Code --> Hooks["Save and completion hooks"]
    Hooks --> Checks["Static / mocked / build / real checks"]
    Checks --> Evidence["Evidence report<br/>Results, fingerprints and skips"]
    Evidence --> Tasks
```

A feature task follows its numbered requirements and design, then updates shared configuration, backend rules and matching client implementations. For example, the hybrid-inference spec turns a user's preference for local execution into concrete routing rules, result labels, structured-output checks and a local-only screen boundary:

| Product contract | Spec and implementation evidence |
| --- | --- |
| Prefer a ready local model and honor the user's cloud setting | [Requirements 1–2](.kiro/specs/hybrid-inference/requirements.md), [shared task settings](shared/config/hybrid-tasks.json) and [routing fixtures](shared/fixtures/hybrid-routing.json) |
| Keep summaries contextual and rewrites reviewable | Requirement 4, card-level summaries and fresh draft reviews |
| Keep captured screen content on its device | Requirement 7 and the [screen-boundary checker](scripts/check-screen-boundary.py) |
| Give each client the same routing behavior | Requirement 8 and fixture replays in [TypeScript](frontends/web/scripts/check-hybrid.mjs), [Kotlin](frontends/android/app/src/test/kotlin/com/orbit/app/HybridTaskTest.kt) and [Swift](scripts/check-hybrid.swift) |

The five always-included steering documents cover product scope, technology, repository structure, cross-platform contracts and inference privacy. In particular, [cross-platform steering](.kiro/steering/cross-platform-contracts.md) makes shared tool schemas, user approval, operation IDs and fixture parity part of each implementation task. [Inference steering](.kiro/steering/hybrid-inference.md) gives each data class its permitted execution path.

### Hooks and verification

| Hook | Command |
| --- | --- |
| Save matching backend/web/shared files | `python3 scripts/regression.py --hook-save` |
| Save matching screen-related files | `python3 scripts/regression.py --privacy` |
| Save matching tool declarations/config | `python3 scripts/check-tool-parity.py` |
| Finish an agent run | `python3 scripts/regression.py` |

Hooks use explicit filename matchers. The runner selects affected suites and records results under `.cache/regression-evidence/`, including check kind, duration, checkout fingerprint and the scope of each run. Reports identify static checks, mocked contract tests, builds and real-component checks so each result has a clear meaning.

### MCP tools and development guidance

- **Firebase MCP** is pinned in the [workspace configuration](.kiro/settings/mcp.json) and scoped to authentication/environment tools and Developer Knowledge. It exposes project/app configuration and primary documentation during development.
- **Orbit diagnostics MCP** exposes `check_demo_readiness`, `get_client_capabilities` and `get_verification_report` for inspecting client support and recorded verification evidence.
- **Playwright MCP** provides browser tooling for development and interface inspection. Orbit's user-facing browser integration has its own backend session and approval flow.
- **Firebase skills** in [`.kiro/skills/`](.kiro/skills/) provide AI Logic, Authentication and project-setup guidance alongside the specs and steering.

Development MCP tools use the developer environment; Orbit's runtime integrations use the signed-in user's backend connections. Kiro supports the build process, and the shipped clients use their application SDKs and tools.

### Property-based testing

Specs also define invariants that are exercised with generated inputs and action sequences. Python uses **Hypothesis** and the web task outbox uses **fast-check**:

| Area | Generated cases and checked properties | Source |
| --- | --- | --- |
| Memory | Varied evidence, names, numbers and sensitive strings exercise factual anchoring and the sensitive-data filter | [Memory properties](backend/tests/test_memory_properties.py) |
| Task plans | Multi-device commands, revisions and approvals exercise ordered events, idempotent execution and stable completed steps | [Task state machine](backend/tests/test_tasks_properties.py) |
| Offline task outbox | Interleaved enqueue, retry and acknowledgement sequences preserve per-task order, command identity and the latest acknowledged card state | [Outbox properties](frontends/web/scripts/check-tasks-properties.mjs) |
| Saved workflows | Generated template values and run sequences exercise approved URL origins, private-value masking and checkpoint recovery | [Workflow properties](backend/tests/test_workflows_properties.py) |

To use this workflow, open the repository root in Kiro, follow a feature's `requirements.md` → `design.md` → `tasks.md`, and keep the matching shared contracts and client implementations together. The hooks run the relevant checks as matching files are saved and when an agent run finishes.

For editor setup, MCP prerequisites and task examples, see [Develop with Kiro](docs/development/kiro.md) and [implementation evidence](docs/implementation.md#kiro).

## Run locally

Start with web and the backend, then add native clients and integrations. The steps below cover the core installation; the [complete setup guide](docs/getting-started/running.md) includes detailed permissions, networking, provider consent and troubleshooting.

### 1. Install prerequisites and dependencies

| Target | Prerequisites |
| --- | --- |
| Web and backend | Git, Node/npm compatible with the web package (Node 22.12+ is supported), Python 3.11+, uv and a browser |
| Android | JDK 17, SDK Platform 36, Build Tools 36.0.0 and an authorized arm64 phone for installation |
| macOS | Swift 6-compatible Apple toolchain; app runtime macOS 14+ |
| iPhone/iPad | Xcode 26.2+, iOS Simulator runtime and XcodeGen; app runtime iOS 17+ |

Clone the repository, then install the backend and web dependencies. If you already have a checkout, start with `cd backend` from its root:

```sh
git clone https://github.com/nk-droid/Orbit.git orbit
cd orbit
cd backend
uv sync --extra dev
cd ../frontends/web
npm ci
cd ../..
```

Keep every following command at the repository root unless its block changes directory. See [Android SDK setup](docs/platforms/android/android-vscode.md) and [Apple setup](docs/getting-started/running.md#native-macos) for platform-specific tools.

### 2. Register and configure Firebase

Use a Firebase project you can administer. Sign in, select the project and inspect its registrations:

```sh
export ORBIT_SETUP_PROJECT=YOUR_FIREBASE_PROJECT_ID
npx -y firebase-tools@latest login
npx -y firebase-tools@latest projects:list
npx -y firebase-tools@latest use "$ORBIT_SETUP_PROJECT"
npx -y firebase-tools@latest apps:list --project "$ORBIT_SETUP_PROJECT"
```

Register missing clients under Firebase Project settings → Your apps, or use the [registration commands](docs/getting-started/firebase.md#2-register-each-client-app). Match these identities:

| Client | Firebase registration |
| --- | --- |
| Web | Web app |
| Android | Android package `com.orbit.app` |
| macOS | Apple app, bundle `com.orbit.macos` |
| iPhone/iPad | Apple app, bundle `com.orbit.ios` |

Update `shared/config/apps.json` with your project ID and the corresponding Firebase app IDs. These IDs look like `1:…:web:…`, `1:…:android:…` or `1:…:ios:…`; each identifies a Firebase app registration. The CLI's selected project is recorded in `.firebaserc`. Keep the app mapping, CLI project and backend project ID aligned with the project you administer.

In Firebase Authentication, enable **Email/Password**, configure the development authorized domains and verify that email actions work. Provision AI Logic with the **Gemini Developer API**:

```sh
npx -y firebase-tools@latest init ailogic --project "$ORBIT_SETUP_PROJECT"
```

Enable/check the **Firebase App Check API** in the same project. Then generate the local configuration for your first client:

```sh
python3 scripts/configure-firebase.py web
```

The helper downloads SDK configuration and registers a private development App Check token. For native clients pass `android`, `macos` or `ios`; omit platform arguments to configure all mapped apps. It writes ignored local files and keeps the tokens private. [Full Firebase setup and generated-file reference](docs/getting-started/firebase.md)

### 3. Configure backend identity and encryption

Copy the example without overwriting an existing local environment, then generate a Fernet key:

```sh
cp -n backend/.env.example backend/.env
cd backend
uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
cd ..
```

Edit `backend/.env` with your own values:

```dotenv
ORBIT_FIREBASE_PROJECT_ID=YOUR_FIREBASE_PROJECT_ID
ORBIT_GOOGLE_TOKEN_KEY=YOUR_GENERATED_FERNET_KEY
ORBIT_DATA_KEY=
```

The backend project must match the clients. The integration key encrypts Google/Notion/GitHub tokens; Memory and private workflow values use `ORBIT_DATA_KEY` when supplied, otherwise that integration key. Preserve matching keys with the database. Provider credentials are configured in step 5.

### 4. Start and verify web

In one root terminal:

```sh
./scripts/run-backend.sh
```

In another root terminal:

```sh
./scripts/run-web.sh
```

Check the backend from a third terminal:

```sh
curl --fail http://127.0.0.1:8000/api/health
```

Expected response: `{"status":"ok","app":"orbit"}`. Open **[http://127.0.0.1:5173](http://127.0.0.1:5173)**, create an Orbit account, verify its email, and finish/defer onboarding. Type `What is 7 times 8?`: expect speech and a caption while microphone capture stays off. Start the microphone explicitly for a separate voice check.

Keep the backend running for sync and integrations. Live conversation connects directly to Firebase. Use localhost for local development and HTTPS for a remotely served page so browser microphone permissions work.

### 5. Add native clients and integrations

Configure each target's Firebase files before running its launcher:

```sh
./scripts/run-macos.sh
./scripts/run-android.sh
./scripts/run-ios.sh
```

Choose the client you want; native launchers also accept `--build-only`. Android installs on an authorized phone and forwards port 8000 through adb. Check the phone connection with `adb devices -l` and the backend forwarding with `adb reverse --list`.

The iOS Simulator reaches the Mac's localhost. A physical iPhone/iPad needs a signing team and the Mac's reachable address:

```sh
ORBIT_IOS_TEAM=YOUR_TEAM_ID ORBIT_IOS_BACKEND=http://192.168.1.20:8000/api ./scripts/run-ios.sh --device
```

Replace the sample IP. All clients whose data should sync must reach the same backend and sign in to the same verified Orbit account. Provider OAuth callbacks must also be reachable from the browser completing consent; phones without localhost forwarding need the documented HTTPS callback configuration.

| Feature | Backend/user configuration | Detailed guide |
| --- | --- | --- |
| Google Workspace and Drive | Web OAuth client JSON, `ORBIT_GOOGLE_TOKEN_KEY`, enabled APIs/scopes and exact redirect URI; connect the user's account | [Google setup](docs/integrations/google-workspace.md#server-configuration-when-ready) |
| Maps | Billing/API access and `ORBIT_MAPS_API_KEY` | [Maps setup](docs/integrations/google-maps.md#setup) |
| Notion | Integration encryption key, reachable callback and workspace consent; Orbit handles dynamic OAuth registration | [Notion setup](docs/integrations/notion.md#setup-from-a-fresh-checkout) |
| GitHub | `ORBIT_GITHUB_APP_CLIENT_ID`, `ORBIT_GITHUB_APP_CLIENT_SECRET`, App installation, encryption key and callback | [GitHub setup](docs/integrations/github.md#set-up) |
| Orbit browser | Node/npx and Chrome on the backend computer | [Browser setup](docs/integrations/browser-automation.md#setup) |
| Local inference and screen | Ready supported model, explicit consent and OS source selection | [Hybrid requirements](docs/features/hybrid-inference.md#platform-requirements), [screen setup](docs/features/screen-awareness.md#platform-setup) |

Restart FastAPI after editing its environment. Native shared configuration changes need a rebuild. Keep SDK configs, debug tokens, OAuth secrets, encryption keys and databases outside Git.

### 6. Try the complete flow

1. **Capture a task:** create a short future reminder, confirm its synced status, enable notifications and check the alert.
2. **Continue across devices:** sign in on another client with the same account and open the synchronized reminder or task plan.
3. **Personalize the assistant:** enable Memory if desired, save a test preference and inspect it in Settings.
4. **Use real context:** connect a provider, read a known resource and review a proposed change. Approve an intended test action and inspect its result.
5. **See hybrid inference:** summarize a supported card or rewrite a draft and read its **On this device** or **In the cloud** label.
6. **Try local awareness:** on a supported web, Android or Mac configuration, approve screen access, choose its source and ask a question in the local panel. Stop access with its control when finished.

See [Using Orbit](docs/getting-started/using-orbit.md) for example requests and expected results, and [network/device setup](docs/getting-started/running.md#network-and-device-connections) for phone connections. The launchers produce local development builds; public hosting, production App Check and release signing have separate [configuration requirements](docs/getting-started/firebase.md#8-production-provider-configuration).

## Quality and verification

Orbit keeps shared contracts and repeatable checks alongside its implementation. Tool-schema parity, screen-data boundaries, fixture replays, property-based tests and client builds all have repository commands:

```sh
python3 scripts/check-tool-parity.py
python3 scripts/check-screen-boundary.py
python3 scripts/regression.py
```

Use `--all` for all regression suites, `--real` for optional browser/backend integration checks and `--privacy` for screen checks. Read `.cache/regression-evidence/latest.md` for that run's commands, outcomes, check types and scope.

Shared fixtures cover model routing, card layout, approval phrases, tool scheduling, provider contracts and task/workflow state. The same contracts are replayed in TypeScript, Kotlin and Swift. Hypothesis and fast-check extend those examples with generated inputs and state transitions.

Browse the [documentation index](docs/README.md), [implementation guide](docs/implementation.md) and [Kiro development guide](docs/development/kiro.md) for the full technical reference.
