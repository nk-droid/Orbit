---
inclusion: always
---

# Orbit tech stack and commands

## Stack (from manifests in the repo)

| Part | Technology | Key versions |
| --- | --- | --- |
| Backend `backend/` | Python, FastAPI, Uvicorn, SQLite, `mcp` client, `google-auth`, `cryptography` (Fernet), `playwright` (Chrome for Orbit web on the same computer, `channel="chrome"`, no browser download) | Python >=3.11 (local venv is 3.14), managed with `uv` |
| Web `frontends/web/` | React 19, TypeScript 5.9 (strict), Vite 7, `firebase` JS SDK ^13.3, Recharts 3.10, Temporal polyfill | Node ^20.19 or >=22.12 |
| Android `frontends/android/` | Kotlin, Jetpack Compose (BOM 2025.08.01), Firebase BoM 35.2.0 (`firebase-ai`, `firebase-auth`, App Check), `firebase-ai-ondevice` (Gemini Nano), Vosk, LiteRT-LM, Vico charts | compileSdk/targetSdk 36, minSdk 26, JVM 17, arm64-v8a only by default |
| iOS `frontends/ios/` | The macOS Swift sources (shared), XcodeGen project, UIKit via SwiftUI, AVAudioSession | iOS 17 minimum; Foundation Models need iOS 26; requires Xcode and XcodeGen for Simulator/device builds; `scripts/check-ios-compile.sh` compiles the iOS code for Mac Catalyst with the Command Line Tools |
| macOS `frontends/macos/` | Swift 6 tools, SwiftUI, Swift Package Manager, `firebase-ios-sdk` 13.2.0 (FirebaseAILogic, FirebaseAppCheck), ScreenCaptureKit, Vision, FoundationModels | macOS 14 minimum; screen analysis needs macOS 26 |

Firebase project: `my-first-firebase-projec-901d0` (`shared/config/apps.json`, `.firebaserc`).

## Firebase AI Logic usage

- Live voice on all clients: `GoogleAIBackend` / `.googleAI()`, `useLimitedUseAppCheckTokens: true`, audio response modality, input and output transcription.
- On-device through Firebase AI Logic: screen analysis on web and Android (`InferenceMode.ONLY_ON_DEVICE`, checks `inferenceSource === ON_DEVICE`; never switch these to `PREFER_ON_DEVICE`), and hybrid tasks on web and Android (`PREFER_ON_DEVICE` when the cloud is allowed, else `ONLY_ON_DEVICE`). Android uses `firebase-ai-ondevice` 16.0.0-beta08 (Gemini Nano on AICore, foreground only, about 4,000 tokens per request).
- App Check providers: web uses a debug token in dev or reCAPTCHA Enterprise (`VITE_FIREBASE_RECAPTCHA_ENTERPRISE_SITE_KEY`, not configured). Android uses debug or Play Integrity. Apple clients use debug or App Attest.
- Apple clients sign in with the Firebase Auth REST API (`AccountStore.swift`), not the Auth SDK, to avoid Keychain Sharing on ad-hoc builds.

## Shared contracts

- `shared/config/*.json` holds tool names, descriptions, instructions, the voice model, service URLs and setup steps. Android bakes them into `BuildConfig` at build time; Apple launchers stage them into each app bundle through `scripts/apple-resources.sh`; web imports them. Rebuild native apps after changing them.
- Tool parameter schemas are hand-written separately in `frontends/web/src/lib/firebase.ts`, `VoiceViewModel.kt`, and the Swift tool files. Change all three together.
- `shared/fixtures/*.json` are cross-platform test vectors (time, charts, setup, browser requests, screen consent, browser and workflow API contracts).

## Commands (run from the repo root unless noted)

```sh
./scripts/run-backend.sh                 # FastAPI on :8000
./scripts/run-web.sh                     # Vite on :5173, proxies /api to :8000
./scripts/run-macos.sh [--build-only]    # builds frontends/macos/dist/Orbit.app (debug, ad-hoc signed)
./scripts/run-android.sh [--build-only]  # builds and installs debug APK, sets up adb reverse
./scripts/run-ios.sh [--build-only]      # XcodeGen, Simulator build/install; --device for a phone
```

Verification (last full run 19 Nov 2026 on this Mac, `python3 scripts/regression.py --all --real`: all passed; `test:auth` needs the Auth emulator):

```sh
cd backend && .venv/bin/python -m pytest -q          # 204 tests (+2 real Playwright tests with ORBIT_TEST_PLAYWRIGHT=1)
cd frontends/web && npm run build && npm run test:<name>   # google, notion, github, device-commands, memory, tasks, tasks-properties, card-layout, card-controls, workflows, browser-session, setup, onboarding, account-journey, reminders, assistant, cards, workspace, audio, time, browser, screen, charts, nano, auth
cd frontends/android && ./gradlew testDebugUnitTest assembleDebug   # 55 JVM tests
cd frontends/macos && swift build --configuration debug
./scripts/check-ios-compile.sh                      # iOS code compiled for UIKit (Mac Catalyst proxy), Command Line Tools only
./scripts/run-ios.sh [--build-only|--device]        # needs Xcode + XcodeGen + frontends/ios/Support/GoogleService-Info.plist
# Swift logic checks: swiftc -parse-as-library <Feature>.swift scripts/check-<name>.swift (see docs/*.md)
```

There is no CI, no XCTest target and no Android instrumented tests. `python3 scripts/regression.py` runs every suite affected by uncommitted changes (`--all` for everything, `--real` adds the real Playwright and real-backend checks, `--privacy` runs every screen privacy check). Kiro hooks run it on save (`regression-on-save`, fast and targeted; `privacy-on-save` for screen code; `tool-contract-parity` runs `scripts/check-tool-parity.py` for tool configs and declarations) and when an agent run finishes (`regression-on-stop`, all affected suites, with an evidence report in `.cache/regression-evidence/latest.md` that separates static, mocked, real and build checks and lists every skip). When reporting verification, quote that report's kinds and skips rather than calling mocked checks integration tests. After any change, make sure it passes; after an intended browser API change, regenerate `shared/fixtures/browser-automation-contract.json` or `shared/fixtures/workflow-contract.json` with `ORBIT_UPDATE_FIXTURES=1`; the card deck fixture comes from `python3 scripts/generate-card-deck-fixture.py` and the card layout fixture from `python3 scripts/generate-card-layout-fixture.py`. The memory contract fixture is written by `ORBIT_UPDATE_FIXTURES=1 .venv/bin/python -m pytest tests/test_memory_contract.py`. The Google contract fixture is written by `ORBIT_UPDATE_FIXTURES=1 .venv/bin/python -m pytest tests/test_google_contract.py`; the MCP schemas and samples under `shared/fixtures/` come from `python3 scripts/build-mcp-fixtures.py` (published docs, `recorded: false`) until a live recording replaces them. The GitHub contract fixture is written by `ORBIT_UPDATE_FIXTURES=1 .venv/bin/python -m pytest tests/test_github_contract.py` (backend dir), and its tool schemas by `python3 scripts/build-github-fixtures.py` (the server README, `recorded: false`). The Notion contract fixture is written by `ORBIT_UPDATE_FIXTURES=1 .venv/bin/python -m pytest tests/test_notion_contract.py` (backend dir), and its tool schemas by `python3 scripts/build-notion-fixtures.py` (published reference, `recorded: false`). The task contract fixture is written by `ORBIT_UPDATE_FIXTURES=1 .venv/bin/python -m pytest tests/test_task_contract.py` (backend dir). `--real` also runs `check-card-layout-browser.mjs` in real Chrome `check-device-commands-live.mjs`, `check-memory-live.mjs` and `check-tasks-live.mjs` (two web devices against the real backend, using `backend/tests/task_server.py` in place of Firebase sign-in).

## Development MCP servers

`.kiro/settings/mcp.json` configures the coding agent only; Orbit's backend MCP integrations (Google Workspace, Maps, Playwright browser) serve users and are separate. See `docs/architecture/mcp.md`.

- Keep `mcp.json` portable: relative paths only (servers start in the workspace root), no user names, home paths or secrets. Machine-specific entries belong in `~/.kiro/settings/mcp.json`.
- `firebase` (`firebase-tools@15.37.0 mcp --only auth,developerknowledge`): inspect the project, apps, SDK configs, rules and Auth. Ask before any write tool (create, init, deploy, update user, logout); never use them unless the user asked for that change.
- `orbit-diagnostics` (`scripts/orbit_diagnostics_mcp.py`): use `check_demo_readiness` before saying a client can or can't run the demo, and `get_verification_report` before claiming what was tested. Quote check IDs and fixes; `unknown` means it must be checked by hand.
- `playwright`: drive the web client at `http://127.0.0.1:5173` for frontend flow tests.

## Engineering rules

- Long-running commands (dev servers, `run-*.sh` without `--build-only`) are run by the user in their own terminal.
- Never commit or print files ignored for secrets: `.firebase/`, `frontends/web/.env.local`, `frontends/web/src/lib/firebase-config.json`, `frontends/android/app/google-services.json`, `frontends/ios/Support/GoogleService-Info.plist`, `frontends/ios/Support/FirebaseDebug.plist`, `frontends/android/firebase-debug.properties`, `frontends/macos/Support/GoogleService-Info.plist`, `frontends/macos/Support/FirebaseDebug.plist`, `backend/.env`, `backend/.secrets/`.
- Backend routes that touch user data depend on `current_account` (verified Firebase ID token with verified email) and filter by `uid`.
- Mutating operations from clients carry an `operationId` for idempotent retries.
