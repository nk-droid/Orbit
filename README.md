# Orbit

A personal assistant for web, native Android, and native macOS, with one FastAPI backend.

| Application | Technology | Directory |
| --- | --- | --- |
| Web | React and TypeScript | `frontends/web/` |
| Android | Kotlin and Jetpack Compose | `frontends/android/` |
| macOS | Swift and SwiftUI | `frontends/macos/` |
| Shared backend | Python and FastAPI | `backend/` |

Each folder has its own README with setup, configuration, layout and tests: [backend](backend/README.md), [clients overview](frontends/README.md), [web](frontends/web/README.md), [Android](frontends/android/README.md) and [macOS](frontends/macos/README.md).

## Current implementation

All three clients begin with a split welcome with Orbit on the left and the current question on the right that asks for a name, then email, then a manually entered password, one question at a time. Signin and recovery remain available, and Firebase email verification is required. Verified users complete or defer integration onboarding before entering the main assistant. Returning users restore their session. After onboarding, one minimal dark glass surface, styled after the original Orbit UI, shows the Orbit mark, runtime state, and one input bar. Feature tabs and separate reminder/settings screens are removed. Account, notification, sync, and end-conversation controls live in the small overflow menu. Contextual glass cards can show notes, suggested checklists, generated graphs, real reminder results, and reminder lists without separate pages. Voice connects directly through the Firebase AI Logic client SDK to Gemini Live, using project `my-first-firebase-projec-901d0`, model `gemini-3.1-flash-live-preview`, and the Puck voice. The shared model, voice, and system instruction live in [`shared/config/voice.json`](shared/config/voice.json).

Create or sign in to an Orbit account and verify your email, then connect integrations or choose Set up later to enter the main assistant. Type a request immediately, or tap Orbit/the microphone, grant access, and speak. Typing starts speaker playback without microphone capture. Orbit streams microphone audio to the cloud model and plays its spoken response. Ending the conversation releases the microphone and closes the session. Android can continue an explicitly started session with **Background conversation** enabled; optional **Hey Orbit** uses local wake detection and an ongoing Stop notification. See [Android background voice](docs/platforms/android/android-background-voice.md). With background mode off, leaving Android ends voice. Hiding the web tab ends voice; resuming requires another explicit input. On macOS, switching windows keeps an explicitly started conversation running; hiding or closing Orbit, locking the Mac, or sleep ends it. All clients show the latest response transcript in memory. Orbit never saves raw audio. With **Memory** turned on (Settings → Memory, off by default), it remembers the conversation for 24 hours so you can carry on from another device, keeps facts you ask it to, and learns lasting facts from what you say; see [memory](docs/features/memory.md).

Reminders are available through typed and spoken requests on all three clients: create, list, edit, complete, snooze, cancel, and reopen. Type “Remind me to stretch in 10 minutes” from idle, or speak it after starting the microphone. The same signed-in account syncs through FastAPI, with a durable local outbox while offline. Android and macOS offer OS notifications; browser notifications require Orbit to stay open. See [reminders](docs/features/reminders.md) for timing, permission, and sync limits.

Android also accepts “Open Chrome,” website-opening requests, and Chrome searches through voice or text. Requests from the background show a notification to tap. See [Android app actions](docs/platforms/android/android-app-actions.md).

Screen awareness is available through one confirmation per app session and a reusable OS source picker selection on all three clients. A separate local panel uses Gemini Nano through Firebase AI Logic in desktop Chrome, or Apple’s on-device model with local OCR in the Mac app. Android retains its local FastVLM model. Screen analysis has no cloud fallback or screen content in conversation history. See [local screen awareness and model setup](docs/features/screen-awareness.md).

Plans continue across devices: ask Orbit for a task with checklist steps and reminders, review and approve it on any of your signed-in devices, and every device shows who started it, who approved it and the real result of each step. Offline approvals are delivered once when the device reconnects. See [task continuation](docs/features/task-continuation.md). You can also ask one device to act on another, for example "show this graph on my Mac" from the phone; opening a page on the Mac needs a tap there. See [device commands](docs/features/device-commands.md).

Reminders use the current device timezone for input and display, with UTC timestamps in storage. Read-only clock conversions also support current-time questions and Calendar requests. See [timekeeping](docs/architecture/timekeeping.md).

FastAPI is independent of Live audio and is not required to try voice, but must run to sync reminders or use Google integrations. Reminder records persist in a private SQLite database on the backend. Gmail, Google Chat, Calendar, Docs, and Sheets now have a shared remote MCP gateway, multiple account connections, sourced result cards, and explicit write reviews on all three clients. Google configuration is deferred; see [Google Workspace setup and behavior](docs/integrations/google-workspace.md). Google Maps (places, routes, weather) answers through the backend with an `ORBIT_MAPS_API_KEY`, and Gmail can send with a 10 second undo; see [Google Maps](docs/integrations/google-maps.md). Neither has been run against real Google yet. Slack remains planned. The earlier connectivity demo and echo endpoint are removed.

Start with the [visual flow guide](docs/architecture/flows.md) for Mermaid diagrams of request handling, permissions, local/cloud processing, and platform behavior.

The same split welcome layout continues through integrations after email verification, before the main Orbit screen. Choose integrations, type a command, or use **Talk with Orbit**. Orbit asks for missing app choices and starts Google connection preparation on command; real Google consent and device permissions remain explicit. The guide presents Google apps, reminders, voice, Chrome, and private screen awareness one step at a time, with Android-only Hey Orbit. Before sign-in, Orbit speaks its fixed prompts in its own voice through Firebase AI Logic text-to-speech (falling back to the system voice); name/email dictation uses system/browser speech recognition; passwords stay in secure manual fields and never enter AI prompts. Progress is saved per account/device. **Start using Orbit** or **Set up later** enters the main screen; **Set up Orbit again** in Settings reopens the guide. See [guided setup](docs/getting-started/onboarding.md#guided-setup-flow).

## Run locally

Local Firebase configs and registered App Check debug tokens are already configured on this Mac. They are ignored private files. On another checkout, follow [Firebase setup](docs/getting-started/running.md#firebase-setup).

From the repository root, launch the required client:

```sh
./scripts/run-web.sh
./scripts/run-macos.sh
./scripts/run-android.sh
```

Run each script in its own terminal. Web opens at [http://127.0.0.1:5173](http://127.0.0.1:5173); the Mac script builds and opens `frontends/macos/dist/Orbit.app`. Android installs on an authorized USB-connected phone; Android Studio is optional. Use `--build-only` with either native script to build without launching or installing. The phone needs enough free internal storage for installation.

Start the shared backend in another terminal to sync reminders:

```sh
./scripts/run-backend.sh
```

These are local development builds. Public distribution requires production App Check providers and platform signing; see [the run guide](docs/getting-started/running.md). No deployment is included.

## Documentation

Browse the [documentation index](docs/README.md) for getting started, architecture, features, integrations, and Android guides. Start with [running and troubleshooting](docs/getting-started/running.md), the [visual flow guide](docs/architecture/flows.md), or the [backend API reference](docs/architecture/api.md).

Chrome profile/Guest/tab/window behavior and web handoff setup: [Browser actions](docs/integrations/browser-actions.md).

Notion and GitHub connect through their MCP servers, with a review card before any change: [Notion](docs/integrations/notion.md), [GitHub](docs/integrations/github.md) (needs a GitHub App on the server).

Orbit can also browse public websites for you in a separate, signed-out browser on the Orbit server (Playwright MCP). Reads run immediately; clicks, typing and key presses need approval on the Orbit browser card. Available from web, Android and macOS: [browser automation](docs/integrations/browser-automation.md).

Repeat tasks with **saved workflows**: do something once (browse, fill a form, set reminders, show cards, open Chrome), ask Orbit to save it, review the draft card, then say “run <name>” next time. Runs pause for choices, private values and approvals on cards, and resume from any device: [saved workflows](docs/features/workflows.md).

Run `python3 scripts/regression.py` to test what your changes affect; see [regression checks](docs/getting-started/running.md#regression-checks).

Generated line, bar, area, pie, and donut graphs: [graph cards](docs/features/graphs.md).
