# Kiro and Firebase AI Logic

1. [Documentation index](README.md)

This guide describes how Kiro supports Orbit's development workflow and how Firebase AI Logic supplies client inference. Source links and local verification records identify implementation and acceptance limits.

For a fresh installation, start with [complete setup](getting-started/running.md) and [Firebase project configuration](getting-started/firebase.md). The detailed technical guides are [Kiro development](development/kiro.md) and [Firebase AI Logic architecture](architecture/firebase-ai-logic.md); [Using Orbit](getting-started/using-orbit.md) covers first-use checks.

## Firebase AI Logic

Firebase AI Logic supplies inference SDKs for web, Android and the shared macOS/iOS codebase. Firebase Authentication supplies account identity; App Check protects cloud requests. FastAPI stores and coordinates account data and integrations. Model requests originate in the clients.

| Use | Source evidence | Inference and controls |
| --- | --- | --- |
| Live audio and typed conversation | Web [`firebase.ts`](../frontends/web/src/lib/firebase.ts) and [`live-voice.ts`](../frontends/web/src/lib/live-voice.ts); Android [`VoiceViewModel.kt`](../frontends/android/app/src/main/kotlin/com/orbit/app/VoiceViewModel.kt); Apple [`VoiceSession.swift`](../frontends/macos/Orbit/Features/Voice/VoiceSession.swift) | Gemini Live in the cloud, Gemini Developer API backend, limited-use App Check tokens. Typing leaves the microphone off |
| Fixed account/setup prompts | Web [`prompt-voice.ts`](../frontends/web/src/lib/prompt-voice.ts); Android [`CloudPromptVoice.kt`](../frontends/android/app/src/main/kotlin/com/orbit/app/CloudPromptVoice.kt) | Firebase AI Logic TTS for fixed text; system speech fallback. Passwords never enter prompts |
| Short tasks | Web [`hybrid-task.ts`](../frontends/web/src/lib/hybrid-task.ts); Android [`HybridTask.kt`](../frontends/android/app/src/main/kotlin/com/orbit/app/HybridTask.kt); Apple [`HybridTask.swift`](../frontends/macos/Orbit/Features/Hybrid/HybridTask.swift) | Prefer a ready local model within the input budget; cloud fallback only when the device setting permits it. Results display their source |
| Web local inference | [`nano-vision.ts`](../frontends/web/src/lib/nano-vision.ts), `hybrid-task.ts` | Gemini Nano through Firebase AI Logic and Chrome's Prompt API. The SDK reports `inferenceSource` |
| Android local inference | [`GeminiNano.kt`](../frontends/android/app/src/main/kotlin/com/orbit/app/GeminiNano.kt), [`NanoVision.kt`](../frontends/android/app/src/main/kotlin/com/orbit/app/NanoVision.kt) | `firebase-ai-ondevice` with AICore on supported devices; availability checks and user-started download |
| Apple local inference | `HybridTask.swift`, [`HybridLocalSchema.swift`](../frontends/macos/Orbit/Features/Hybrid/HybridLocalSchema.swift), [`LocalVision.swift`](../frontends/macos/Orbit/Features/Screen/LocalVision.swift) | Apple Foundation Models directly, with guided JSON generation; Firebase AI Logic supplies eligible cloud fallback |

Configured models live in [`voice.json`](../shared/config/voice.json), [`hybrid-tasks.json`](../shared/config/hybrid-tasks.json) and [`memory-tool.json`](../shared/config/memory-tool.json): `gemini-3.1-flash-live-preview` with Puck for conversation, `gemini-3.8-flash-tts` for fixed prompts, and `gemini-3.8-flash` for cloud short tasks. These are repository settings; another Firebase project must have access to the selected models.

Dependencies are `firebase` ^13.3 on web, Android BoM 35.2.0 plus `firebase-ai-ondevice` 16.0.0-beta08, and `firebase-ios-sdk` 13.2.0 for both Apple targets (`FirebaseAILogic`, `FirebaseAppCheck`).

### Project and client setup

AI Logic is enabled once in the intended Firebase project, then each client uses its own registered Firebase app and private SDK config. The registration mapping lives in `shared/config/apps.json`; `scripts/configure-firebase.py` fetches configurations and registers development App Check tokens for selected platforms. Firebase Auth Email/Password and verification establish Orbit identity. The backend's Firebase project must match the client configs or shared-data requests will fail even when direct Live calls work.

Development cloud requests use debug attestation and limited-use App Check tokens; production builds select reCAPTCHA Enterprise, Play Integrity or App Attest. Limited-use token configuration and Console replay-protection enforcement are separate settings. Backend OAuth/encryption credentials are distinct from Firebase SDK configuration. See [the full Firebase setup sequence](getting-started/firebase.md).

### How the calls run

The Live wrapper creates the AI Logic service using the Gemini Developer API backend, supplies the shared model/voice/instruction and declares its tools. Typed turns leave microphone capture off; explicit voice starts capture after permission. Audio and transcript events drive the visible state and playback queue. Model function calls return to the client dispatcher, which validates and calls local handlers or FastAPI. A provider write returns a review, not an execution result; only the user's allowed confirmation can execute it.

Fixed signup/setup speech uses a separate TTS generation request with fixed prompt text and system-speech fallback. It is not the account dictation path. Passwords stay in manual secure fields.

Short tasks have their own one-shot runner. Local readiness, platform eligibility, the configured input budget and the device's fallback setting select local, cloud or refusal. Web/Android use Firebase AI Logic Nano modes; Apple uses Foundation Models directly and AI Logic for permitted cloud generation. Output is validated before being used; learning permits one cloud retry for invalid local output when allowed. A rewrite creates a fresh review rather than silently sending its generated text.

### Routing and privacy

- **Cloud conversation:** speech, typed requests, function calling and transcription use Firebase AI Logic. Tools can read data or prepare changes; the user approves supported reviews.
- **Prefer local:** memory learning, mail/Chat summaries, draft rewrites, continue-card titles and workflow names run on Nano or Apple Foundation Models when ready and within budget. **Use the cloud when this device can't run it** controls fallback. Turning it off selects local-only execution or refusal.
- **Local-only screen:** web and Android Nano requests use `ONLY_ON_DEVICE` and reject a non-local source. Android can use installed FastVLM through LiteRT-LM. Mac uses Vision OCR plus Foundation Models. Screen content cannot enter Live, memory or backend sync. iPhone/iPad screen analysis is unavailable.
- **Offline reminders:** web and Apple clients can parse a typed reminder locally, show a draft, and queue it after Save. Android has no offline reminder parser.
- **Source labels:** `on_device`/`in_cloud` uses the SDK report on web/Android or the executed Apple branch. If a web/Android report is absent, only local-only mode receives the local label; other modes are labelled cloud. Learned facts retain source metadata and the same server evidence checks.


The [architecture guide](architecture/firebase-ai-logic.md) includes source entry points, the six task budgets, call flows, initialization, source-label handling, strict screen checks and verification commands. The [feature guide](features/hybrid-inference.md) explains controls and user-visible results.

References: [Firebase hybrid inference](https://firebase.google.com/docs/ai-logic/hybrid), [Live API](https://firebase.google.com/docs/ai-logic/live-api), [App Check](https://firebase.google.com/docs/ai-logic/app-check). Product details: [hybrid tasks](features/hybrid-inference.md), [screen awareness](features/screen-awareness.md), [assistant](features/assistant.md).

## Kiro

Kiro's repository artifacts organize requirements, design, tasks and ongoing checks. There are 13 spec directories: browser automation, card controls, card layout, cross-device memory, cross-device task continuation, GitHub, Google Workspace/Maps, hybrid inference, Notion, parallel tools, rich text, saved workflows and Slack. Each contains `requirements.md`, `design.md` and `tasks.md`; Slack is planned.

| Capability | Repository evidence | Role |
| --- | --- | --- |
| Specs | [`.kiro/specs/`](../.kiro/specs/), including hybrid [requirements](../.kiro/specs/hybrid-inference/requirements.md), [design](../.kiro/specs/hybrid-inference/design.md), [tasks](../.kiro/specs/hybrid-inference/tasks.md) | Acceptance criteria, platform decisions, shared contracts and implementation checklists; unchecked tasks expose outstanding work |
| Steering | [Product](../.kiro/steering/product.md), [tech](../.kiro/steering/tech.md), [structure](../.kiro/steering/structure.md), [contracts](../.kiro/steering/cross-platform-contracts.md), [hybrid rules](../.kiro/steering/hybrid-inference.md) | Persistent development context for platform parity, approvals and private data |
| Save hook | [`regression-on-save.json`](../.kiro/hooks/regression-on-save.json) | Configures targeted backend/web/shared-contract checks via `regression.py --hook-save` |
| Completion hook | [`regression-on-stop.json`](../.kiro/hooks/regression-on-stop.json) | Configures affected-suite checks and evidence reporting at the end of an agent run |
| Privacy hook | [`privacy-on-save.json`](../.kiro/hooks/privacy-on-save.json) | Configures screen boundaries and relevant client privacy checks for matching files |
| Contract hook | [`tool-contract-parity.json`](../.kiro/hooks/tool-contract-parity.json) | Compares web, Kotlin and Swift tool declarations against shared configuration |
| MCP | [`.kiro/settings/mcp.json`](../.kiro/settings/mcp.json) | Configures Firebase inspection/documentation, Orbit diagnostics and Playwright for development |
| Agent skills | [`.kiro/skills/`](../.kiro/skills/) | Firebase AI Logic, Auth and setup guidance available to the development agent |

The workflow follows a spec's requirements, design and tasks, then implements matching behavior in web, Kotlin and shared Swift using common configuration and fixtures. Hooks invoke repository scripts; [`orbit_diagnostics_mcp.py`](../scripts/orbit_diagnostics_mcp.py) exposes `check_demo_readiness`, `get_client_capabilities` and `get_verification_report`. Development MCP servers are distinct from Orbit's runtime integrations.

### Reproduce the Kiro environment

Open the `orbit` directory itself in Kiro so workspace-relative scripts/configuration resolve correctly. Install Node/npm, Python/uv and the web/backend dependencies. Sign the Firebase CLI into the developer account used for project inspection, then check the three MCP servers in Kiro's server view. The diagnostics server can use `backend/.venv` for its MCP dependency; it currently exposes web/Android/macOS readiness, while iOS uses its separate compile/build suite.

The five steering files load with `inclusion: always`. They tell the agent where features live, how frontend schemas must agree, who may approve changes and which inference paths may receive private content. The Firebase skills supply API/platform guidance; they do not become product runtime dependencies.

### Follow a feature task

Read its numbered requirements, design and checklist item, then identify shared configuration and fixture changes. Implement the backend contract and matching TypeScript/Kotlin/shared Swift behavior, or document a supported platform gap. Preserve the user-action boundary: an agent implementing a model tool must not add a way for model output to approve that tool's actions. Changes to private screen processing must keep the hybrid runner/cloud modes outside the screen boundary.

Save hooks run only for paths matching their explicit regular expressions. The end-of-run hook invokes affected suites and respects recorded fingerprints. Inspect matching hook results; adding a file can require extending a matcher or running its check manually. Native builds, optional real components and unavailable prerequisites are reported separately.

### Inspect checks and evidence

```sh
python3 scripts/check-tool-parity.py
python3 scripts/check-screen-boundary.py
python3 scripts/regression.py
python3 scripts/orbit_diagnostics_mcp.py --report full
```

The report records commands, checkout fingerprint, outcomes, durations, check kinds and skips. Static checks establish source constraints; mocked checks exercise controlled boundaries; builds establish compilation; real checks name the actual component exercised. None of these categories is interchangeable with physical-device or real-provider acceptance.

Repository configuration records the development setup. Hook invocation history requires a captured Kiro session or run log. See [Develop Orbit with Kiro](development/kiro.md) for exact prerequisites, MCP commands, hook triggers/timeouts, example tasks, diagnostic parameters and troubleshooting.

References: [Kiro specs](https://kiro.dev/docs/specs/), [Kiro hooks](https://kiro.dev/docs/hooks/), [Orbit MCP roles](architecture/mcp.md).

## Verification limits

`python3 scripts/regression.py --all --real` last ran on 29 November 2026 at commit `1660e73`, with no uncommitted changes. All 90 checks passed: 2 static, 55 with mocked boundaries, 27 builds and 6 against real components. They include 587 backend tests, 194 Android unit tests, the iOS Catalyst compilation and the iOS Simulator build. The real checks are the Playwright browser tests, card layout in Chrome, tasks, device commands and memory against a real backend with test sign-in, and Apple Foundation Models with synthetic input. Builds were incremental.

Two optional checks were skipped: the Firebase Auth emulator check and the Mac's local vision check. The run did not exercise Gemini Live, provider accounts or physical devices. Reports are written to `.cache/regression-evidence/`, which Git ignores, and `latest.json` is replaced by each full run.

Manual evidence recorded in feature guides includes iOS Simulator account/typed Live flows, Google reads with two accounts, a Gmail send with the undo window, and Maps weather/place/route responses. These records are separate from automated fixtures and do not establish coverage of every provider operation.

Outstanding acceptance includes real Nano in Chrome and on supported Android hardware, local-task quality and broader cloud fallback, physical iPhone/iPad audio and notifications, approved Calendar/Docs/Sheets/Chat/Drive writes, real Notion/GitHub execution and production App Check/signing. iOS stops voice when backgrounded; locked-screen conversation and a Talk to Orbit App Shortcut are pending. Slack has no runtime integration. Public hosting and distribution are not configured.
