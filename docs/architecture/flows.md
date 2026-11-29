# How Orbit works

1. [Documentation index](../README.md)

Start with the overview, then follow the links for individual request flows. These diagrams describe the current implementation, including permission, failure, and retry boundaries. They are not a roadmap or a claim that every service is already configured.

Mermaid blocks render directly on GitHub. In VS Code, open Markdown Preview with Mermaid support enabled; the fenced source stays readable without a renderer.

## System overview

```mermaid
flowchart LR
    User["User"] --> Client["Orbit web, Android, macOS or iOS"]
    Client --> Auth["Firebase Authentication"]
    Client <-->|"Normal voice/text and tool events"| Live["Firebase AI Logic / cloud Gemini Live"]
    Client <-->|"Firebase ID token; account-owned data and commands"| API["One shared FastAPI backend"]
    API --> DB["Private SQLite: reminders, memory, tasks, workflows, connections and receipts"]
    API <-->|"OAuth: REST or optional preview MCP"| Google["Gmail, Chat, Calendar, Docs, Sheets, Drive"]
    API <-->|"Provider MCP"| Services["Notion, GitHub, Maps"]
    API <-->|"Playwright MCP"| Automation["Separate signed-out browser"]
    Client --> Hybrid["Short tasks: local model or permitted Firebase cloud fallback"]
    Client --> Screen["User-approved local screen panel: web, Android, macOS"]
    Screen --> Local["Gemini Nano / Apple OCR and system model / Android FastVLM"]
    Local --> PrivateAnswer["Private answer on the capturing device"]
    Client --> Browser["Local browser action or explicit native handoff"]
```

Live audio goes directly from the client to Firebase/Gemini, rather than through FastAPI. Private screen images, OCR, local questions, and local answers never enter that cloud conversation or the backend. Browser launches do not require a Google OAuth connection. FastAPI is needed for shared reminder data and Google integrations, but not just to sign in or use normal voice.

## Follow a flow

| Flow | What it explains |
| --- | --- |
| [Sign-in](../getting-started/onboarding.md#sign-in-flow) | Session restoration, verification, and onboarding before the main screen |
| [Guided setup](../getting-started/onboarding.md#guided-setup-flow) | Welcome before the main screen, integration choices, voice/text connection commands, clarification, real consent, and per-device progress |
| [Voice and text](../features/assistant.md#voice-and-text-flow) | Shared Live connection, microphone permission, tool exchange, and spoken playback |
| [Runtime states](../features/assistant.md#runtime-state-flow) | Idle, Connecting, Listening, Working, Speaking, Standby, and errors |
| [Backend authentication](api.md#protected-request-flow) | Firebase token validation, acting UID, ownership, and failure responses |
| [Reminder save and sync](../features/reminders.md#save-retry-and-sync-flow) | Durable outbox, operation receipts, offline retries, revision conflicts, and alerts |
| [Device time](timekeeping.md#scheduling-and-conversion-flow) | Calendar versus elapsed time, DST ambiguity, UTC storage, and local display |
| [Multiple Google accounts](../integrations/google-workspace.md#account-connection-flow) | User consent, encrypted backend grants, identity binding, and refresh |
| [Google tools](../integrations/google-workspace.md#tool-execution-flow) | Actual tool discovery, reads, human write review, and provider confirmation |
| [Google task states](../integrations/google-workspace.md#google-task-lifecycle) | Pending, executing, confirmation, success, failure, expiry, and unknown outcomes |
| [Chrome actions](../integrations/browser-actions.md#browser-request-flow) | Native launches, web handoffs, profiles, Guest, and Android notification taps |
| [Android wake listening](../platforms/android/android-background-voice.md#wake-and-recovery-flow) | Local standby, Live activation, idle return, recovery, force-stop, and reboot |
| [Screen access](../features/screen-awareness.md#screen-access-flow) | One approval per initialization, OS source selection, source reuse, Done, and Stop |
| [Local screen models](../features/screen-awareness.md#local-model-routes) | Chrome/Android Nano, Mac OCR with Apple's model, Android FastVLM, and no cloud fallback |
| [Task cards](../features/task-cards.md#card-data-flow) | Generated presentation versus trusted action state, minimize, restore, and dismissal |
| [Graphs](../features/graphs.md#graph-generation-flow) | Cloud-generated numeric data, validation, local chart libraries, and the data table |
| [Android build/run](../platforms/android/android-vscode.md#build-and-install-flow) | SDK checks, Gradle, APK generation, ADB installation, port forwarding, and launch |

## Important boundaries

- **Orbit login, Google connections, and Chrome profiles are different identities.** A verified Firebase account owns backend records; Google OAuth grants service access; a Chrome profile selects a local browser target.
- **A model request is not human approval.** Google writes need a prepared review and the user's own card/spoken/typed confirmation. OS source selection requires direct interaction.
- **Reminder retries and Google write retries differ.** Orbit can deduplicate its reminder transaction using a stable operation UUID. An uncertain external write stays `unknown` until its real outcome is checked.
- **Local rendering does not imply local generation.** Graph data comes from cloud Live, while chart rendering happens in each frontend. Local screen inference is a separate path with no tools or cloud fallback.
- **An open card is not saved history.** Card layout/checkmarks/captions are session state. Reminders and Google connection/action records have their own backend persistence. Sign-out clears private local workspace data; it does not delete synced reminders or undo an approved Google action.

Google flows require backend OAuth/API configuration; preview eligibility applies only to optional MCP mode. Nano requires compatible desktop Chrome and model availability; native Mac screen analysis requires Apple Intelligence and reads OCR text rather than visual scene content. Each linked guide records its setup and acceptance limits.

iOS uses shared Apple Live, task, memory, workflow and integration stores. It stops voice when backgrounded and refuses screen capture. See [iOS](../platforms/ios/README.md) and [Firebase AI Logic/Kiro evidence](../implementation.md).

## Implementation entry points

| Area | Start reading here |
| --- | --- |
| Shared tool contracts | [`shared/config`](../../shared/config/) |
| Web Live input and dispatch | [`live-voice.ts`](../../frontends/web/src/lib/live-voice.ts) |
| Android runtime and service lifetime | [`OrbitRuntime.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/OrbitRuntime.kt) |
| Apple Live input (macOS/iOS) | [`VoiceSession.swift`](../../frontends/macos/Orbit/Features/Voice/VoiceSession.swift) |
| Backend route registration and identity | [`main.py`](../../backend/src/orbit/main.py), [`accounts.py`](../../backend/src/orbit/accounts.py) |
| Reminder transaction handling | [`reminders.py`](../../backend/src/orbit/reminders.py) |
| Google OAuth and task coordination | [`auth.py`](../../backend/src/orbit/workspace/auth.py), [`gateway.py`](../../backend/src/orbit/workspace/gateway.py) |
| Local screen controllers | [`screen-awareness.ts`](../../frontends/web/src/lib/screen-awareness.ts), [`ScreenAwareness.swift`](../../frontends/macos/Orbit/Features/Screen/ScreenAwareness.swift), [`ScreenAwareness.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/ScreenAwareness.kt) |
