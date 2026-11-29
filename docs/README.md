# Orbit documentation

Start with [running Orbit](getting-started/running.md) to set up a client and the shared backend. For an overview of request handling, permissions, and local versus cloud processing, read [how Orbit works](architecture/flows.md).

For a fresh checkout, follow [complete setup](getting-started/running.md), [Firebase configuration](getting-started/firebase.md), then [Using Orbit](getting-started/using-orbit.md). See [Kiro and Firebase AI Logic usage](implementation.md) for implementation evidence.

All shell commands in these guides run from the repository root unless a guide says otherwise. Each guide records its own configuration requirements and verification limits.

## Getting started

| Guide | Covers |
| --- | --- |
| [Run Orbit](getting-started/running.md) | Firebase configuration, launching web, Android, macOS and iOS, the backend, troubleshooting, and regression checks |
| [Firebase project setup](getting-started/firebase.md) | Own project/app registration, Auth, AI Logic, App Check tokens, model configuration and production providers |
| [Using Orbit](getting-started/using-orbit.md) | First launch, example requests and expected results, reviews, notifications, memory, screen access and workflows |
| [New-user onboarding](getting-started/onboarding.md) | Signup, signin, email verification, voice entry, integration setup, and release requirements |

## Architecture

| Guide | Covers |
| --- | --- |
| [How Orbit works](architecture/flows.md) | System overview images, request flows, privacy boundaries, and source-code entry points |
| [Backend API](architecture/api.md) | Authentication, endpoints, ownership, and request/response contracts |
| [MCP roles](architecture/mcp.md) | Development-agent MCP servers (Firebase, Orbit diagnostics, Playwright) versus the backend's application MCP integrations |
| [Shared interface](architecture/interface.md) | Visual language, layout, fonts, and differences across web, Android, and macOS |
| [Firebase AI Logic architecture](architecture/firebase-ai-logic.md) | SDK initialization, Live/TTS flows, tool dispatch, six hybrid tasks, inference sources and local-only screen boundaries |
| [Device time and UTC storage](architecture/timekeeping.md) | Device timezones, scheduling, conversions, daylight saving, and storage |

## Development

| Guide | Covers |
| --- | --- |
| [Develop with Kiro](development/kiro.md) | Editor prerequisites, steering/specs, Firebase skills, MCP setup, event hooks, diagnostics and verification evidence |
| [Kiro and Firebase AI Logic](implementation.md) | How the development workflow and inference layer connect to source and checks |
| [Diagram artwork](diagrams/README.md) | Image sources, visual conventions and regeneration commands |

## Features

| Guide | Covers |
| --- | --- |
| [Assistant](features/assistant.md) | Voice and typed input, runtime states, audio behavior, and tool dispatch |
| [Reminders](features/reminders.md) | Scheduling, notifications, offline changes, synchronization, and conflicts |
| [Task cards](features/task-cards.md) | Card types, controls, layout, and trusted action results |
| [File previews](features/file-previews.md) | Card-only Drive files and Gmail attachments, format handling, and model boundaries |
| [Rich text](features/rich-text.md) | Shared document rendering, safe links, and model-text parsing |
| [Parallel tools](features/parallel-tools.md) | Bounded provider concurrency, retries, and grouped reviews |
| [Spoken and typed confirmations](features/confirmations.md) | Approving any review with a spoken or typed yes or no, card commands, and what stays card-only |
| [Graph cards](features/graphs.md) | Generated data, frontend renderers, chart payloads, and data origin |
| [Local screen awareness](features/screen-awareness.md) | Capture consent, local models, platform setup, and privacy |
| [Prefer-on-device features](features/hybrid-inference.md) | Memory learning, summaries, rewrites, titles and offline reminders on the device's model, with labelled cloud fallback |
| [Task continuation](features/task-continuation.md) | Shared tasks, device identity, approvals, offline commands, and results |
| [Memory](features/memory.md) | Continue a conversation on another device, facts Orbit keeps or learns about you, and how to see and delete them |
| [Device commands](features/device-commands.md) | Show a card on another of your devices, or open a page on your Mac after a tap there |
| [Saved workflows](features/workflows.md) | Saving, running, reviewing, and resuming reusable workflows |

## Integrations

| Guide | Covers |
| --- | --- |
| [Google Workspace](integrations/google-workspace.md) | Gmail, Chat, Calendar, Docs, Sheets, multiple accounts, OAuth, and write reviews |
| [Google Maps](integrations/google-maps.md) | Places, routes, weather, API configuration, and device location |
| [Notion](integrations/notion.md) | Notion workspaces through Notion's hosted MCP server, OAuth, review cards, and the shared-location guard |
| [GitHub](integrations/github.md) | GitHub App setup, the remote MCP server, risk tiers, typed confirmation for merges, and the private-to-public guard |
| [Chrome actions](integrations/browser-actions.md) | Opening local Chrome, profiles, Guest, tabs, windows, and web handoff |
| [Browser automation](integrations/browser-automation.md) | The separate server browser, Playwright MCP, interaction approvals, and setup |

## Platform guides

| Guide | Covers |
| --- | --- |
| [iPhone and iPad](platforms/ios/README.md) | Shared Apple sources, Xcode/Firebase setup, simulator and device builds, platform limits and pending acceptance |

## Android guides

Web and macOS setup is covered in [Run Orbit](getting-started/running.md). Android has additional guides for the command-line toolchain and phone-specific behavior.

| Guide | Covers |
| --- | --- |
| [Android from VS Code](platforms/android/android-vscode.md) | SDK installation, USB/Wi-Fi debugging, building, installation, and storage troubleshooting |
| [Background voice and Hey Orbit](platforms/android/android-background-voice.md) | Background listening, wake detection, notifications, recovery, and lifecycle limits |
| [Android app actions](platforms/android/android-app-actions.md) | Opening Chrome from the phone and handling background requests |
