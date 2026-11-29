# Design: prefer-on-device inference

Status: Implemented on web, Android, macOS and iOS; real Nano, quality and physical-device acceptance remains open.

## 1. Scope

Independent short tasks use a ready local model when input fits the task budget, with user-controlled Firebase AI Logic cloud fallback. Tasks are memory learning, card summaries, draft rewrites, offline reminders, continue-card titles and workflow names. Live conversation is cloud-only. Screen analysis has a separate local-only implementation.

## 2. Components

| Layer | Source |
| --- | --- |
| Shared task settings and routing vectors | `shared/config/hybrid-tasks.json`, `shared/fixtures/hybrid-routing.json` |
| Web runner | `frontends/web/src/lib/hybrid-task.ts` |
| Android runner and Nano state | `HybridTask.kt`, `HybridTaskModel.kt`, `GeminiNano.kt`; card entry points in `HybridUi.kt` |
| Apple runner and JSON generation | `Features/Hybrid/HybridTask.swift`, `HybridTaskModel.swift`, `HybridLocalSchema.swift` |
| Memory server checks and source persistence | `backend/src/orbit/memory/api.py`, `store.py`, `guard.py` |
| Screen isolation | `scripts/check-screen-boundary.py`, web `test:screen-canary` |

The backend validates and stores learned facts but does not invoke models. All cloud requests originate in client Firebase AI Logic SDKs.

## 3. Platform runtimes

| Platform | Local model | Cloud and source handling |
| --- | --- | --- |
| Web | Gemini Nano through Firebase AI Logic and desktop Chrome Prompt API | `PREFER_ON_DEVICE` when fallback is enabled, `ONLY_ON_DEVICE` when disabled, `ONLY_IN_CLOUD` for cloud routes. Source comes from `inferenceSource` |
| Android | Gemini Nano through `firebase-ai-ondevice` 16.0.0-beta08 and AICore on supported phones | Matching prefer/local-only modes, cloud route when unavailable or over budget and allowed. Source comes from `inferenceSource` |
| macOS | Apple Foundation Models on macOS 26+ with Apple Intelligence | Direct `LanguageModelSession`; Firebase AI Logic for permitted fallback. Source comes from the executed branch |
| iOS | Shared Apple runner on iOS 26+ with Apple Intelligence | Matching Apple routing; iOS 17–25 can use cloud-eligible tasks when permitted |

Nano availability and downloads are checked at runtime. Android inference requires foreground execution. Web deployment needs the browser's Prompt API enablement for its origin. Apple tasks check system-model availability. Task routing never starts a download by itself.

References: [Firebase hybrid inference](https://firebase.google.com/docs/ai-logic/hybrid), [web setup](https://firebase.google.com/docs/ai-logic/hybrid/web/get-started), [Android setup](https://firebase.google.com/docs/ai-logic/hybrid/android/get-started), [Apple Foundation Models](https://developer.apple.com/documentation/foundationmodels).

## 4. Architecture

```mermaid
flowchart LR
    Feature[Memory or card feature] --> Runner[Client hybrid runner]
    Config[Shared task configuration] --> Runner
    Runner --> Route{Ready local model and within budget?}
    Route -->|Yes| Local[Nano or Apple Foundation Models]
    Route -->|No, cloud allowed| Cloud[Firebase AI Logic cloud model]
    Route -->|No, cloud forbidden| Refuse[Local unavailable: send nothing]
    Local --> Validate[Validate result and source]
    Cloud --> Validate
    Validate --> Result[Value, inference source, model and duration]
```

### 4.1 Runner contract

1. Check platform/task support, local readiness, input budget and the device fallback setting.
2. Run a fresh one-shot request with no tools, chat session or screen state. A cloud route skips local inference. Apple uses guided generation for JSON tasks.
3. Validate schema and output limits. `memory_learning` permits one cloud retry for invalid local output when fallback is enabled. Other invalid results fail.
4. Return the checked value, `source: on_device|in_cloud` and model; web also records duration. Web/Android use the SDK source when present, otherwise label only local-only mode as local and other modes as cloud. Apple labels its executed branch.

### 4.2 Shared configuration

`hybrid-tasks.json` supplies platforms/local platforms, model, instructions, `localChars`, token limits, output kind and schemas. Local budgets are 9,000 characters for learning/summaries, 6,000 for rewrites and 500 for offline reminders; title budgets and output caps are also in the file. Cloud tasks use `gemini-3.8-flash`; learning takes the configured model/instruction from its claimed job. Offline reminders have `cloudModel: null` and are enabled only for web/macOS/iOS.

### 4.3 User control

**Use the cloud when this device can't run it** is a per-device setting, enabled by default. Off means a task cannot send input to the cloud. Every displayed result identifies **On this device** or **In the cloud**. Learned memories retain inference provenance separately from who created the fact.

## 5. Memory learning

The client claims a learning job, supplies only the user's own turns and relevant saved memories, runs `memory_learning`, then posts checked operations to `/api/memory/learned` with optional `{source, model}` metadata. Over-budget jobs use the cloud only when allowed. The server applies identical evidence/overlap/anchoring/category/rate checks for every source and stores `source_inference`; Settings displays the source on learned facts.

## 6. Summaries and rewrites

**Summarize** uses mail-thread or Chat-card messages framed as untrusted data and returns up to 120 words of plain text on that card. It does not upload the summary to Live, memory or sync. **Shorter/Friendlier** uses a draft body, prepares a fresh review with its own operation ID/digest, and cancels the superseded proposal. The user approves the resulting review. Local matching of the user's card commands is described in `docs/features/confirmations.md`; model output cannot trigger these actions.

## 7. Offline reminder capture

When Live cannot connect, a typed reminder keyword request can run `offline_reminder` on web/macOS/iOS only. The local result passes reminder/device-time validation, appears as a draft and queues a normal create operation after **Save**. It reports pending sync until acknowledged. Without a local model, nothing is sent; Android has no offline reminder parser.

## 8. Short titles

Continue cards can use up to 12 recent turns from the account-owned `/api/conversations/{id}/peek` without taking the lease. Workflow title suggestions use step metadata, with editable name/description. Unavailable generation falls back to the fixed card wording.

## 9. Privacy boundaries

Screen images, OCR, questions and answers never enter the hybrid runner. Screen modules may use only `ONLY_ON_DEVICE` and their reviewed local adapters. Passwords and private dictation audio cannot enter task prompts. Provider/card text is untrusted data; plain-text results cannot invoke tools or approve changes. Cloud inference uses the Firebase app, App Check and limited-use tokens.

## 10. Verification

- Web `test:hybrid` uses the real Firebase SDK with fake Prompt API/cloud boundaries and shared routing vectors.
- Android `HybridTaskTest.kt` covers local/cloud/refusal routes, source/mode choices and offline-reminder refusal.
- `check-hybrid.swift` covers shared Apple routing; `check-hybrid-local.swift` runs real Foundation Models on synthetic learning and summary input.
- Backend memory tests cover source storage and source-independent evidence checks.
- The screen boundary and web canary guard privacy and exclusion of summaries from Live/memory.

## 11. Acceptance limits

Real Nano execution in Chrome and supported Android hardware, local-output quality, broader real cloud fallback and physical iOS behavior require acceptance. Preview SDK/device support is checked at runtime. Source labels and privacy settings must stay visible even when fallback is frequent. The S23 FE's recorded unavailable AICore state exercises fallback/refusal; it does not establish Nano behavior on another phone.

## 12. Implementation decisions

- **D1 Android:** Nano through Firebase AI Logic when AICore reports ready; otherwise permitted cloud/refusal.
- **D2 Fallback:** per device, on by default.
- **D3 Invalid local output:** one permitted cloud retry for learning; fail other invalid tasks.
- **D4 Apple JSON:** guided generation through `HybridLocalSchema`.
- **D5 Long learning jobs:** whole-job cloud route when permitted.
- **D6 Quality:** structured/evidence guards are implemented; the broader quality evaluation remains an unchecked task.
- **D7 Offline Save:** explicit local draft and Save before outbox submission.

## 13. iPhone and iPad

Requirement 9 uses one Swift source tree and `Design/Platform.swift`; `frontends/ios/project.yml` generates the iOS 17+ target. `run-ios.sh`, `apple-resources.sh` and `check-ios-compile.sh` provide build/resource checks. The iOS Firebase app is `com.orbit.ios`; private SDK/debug files are under `frontends/ios/Support/`. Simulator calls use localhost, while a phone needs `ORBIT_IOS_BACKEND` and `ORBIT_IOS_TEAM`.

Decisions: **D-iOS1** shared Swift; **D-iOS2** minimum iOS 17, local tasks need 26; **D-iOS3** voice stops on backgrounding, locked-screen continuation pending despite the audio background declaration; **D-iOS4** screen requests refused with no cloud fallback; **D-iOS5** Talk to Orbit shortcut pending; **D-iOS6** XcodeGen, generated project ignored.

Simulator compilation/runtime evidence is recorded in `docs/platforms/ios/README.md`. Physical iPhone/iPad audio, App Attest, notifications and layout remain pending.

## 14. Android Nano integration

`GeminiNano.kt` owns availability, download and warm-up without prompt data. `NanoVision.kt` scales a frame to 1024 pixels and uses `ONLY_ON_DEVICE`, rejecting any non-local `inferenceSource`. Missing/failing Nano may use installed FastVLM through LiteRT-LM for screen analysis; screen data never uses cloud fallback. Hybrid short tasks use their own permitted-cloud runner. Supported-phone Nano acceptance is task 26.

