# Firebase AI Logic in Orbit

1. [Documentation index](../README.md)
2. [Firebase setup](../getting-started/firebase.md)
3. [Kiro and implementation overview](../implementation.md)

Firebase AI Logic is the client inference layer for cloud conversation, fixed-prompt speech and supported Nano requests. It connects Orbit's TypeScript, Kotlin and shared Swift clients to the configured models. FastAPI handles identity checks, persisted data, provider OAuth and action coordination. It does not receive the Live audio stream or invoke a model.

## Responsibilities

| Component | Responsibility in Orbit |
| --- | --- |
| Firebase Authentication | Orbit account signup/sign-in, email verification, password reset and ID tokens |
| Firebase App Check | Client attestation/debug-token verification for Firebase AI Logic requests; Orbit requests limited-use tokens |
| Firebase AI Logic Live | Bidirectional audio, typed turns, response transcription and model function calls |
| Firebase AI Logic generation | Fixed-prompt TTS and cloud-eligible short tasks; web/Android on-device SDK adapters |
| Apple Foundation Models | Direct local short tasks on macOS/iOS and OCR-based Mac screen answers |
| LiteRT-LM | Local FastVLM screen analysis on Android when needed |
| FastAPI and SQLite | Account-owned records, encrypted memory/tokens, reviewed integrations and durable commands |

These are independent boundaries. App Check is not an Orbit user identity. Firebase Auth is not consent to access Gmail. The backend currently authenticates its own API through Firebase ID tokens/device credentials; it does not enforce App Check on every FastAPI route.

## SDKs and source entry points

| Platform | Dependency | Main implementation |
| --- | --- | --- |
| Web | `firebase` ^13.3 in `frontends/web/package.json` | [`firebase.ts`](../../frontends/web/src/lib/firebase.ts), [`live-voice.ts`](../../frontends/web/src/lib/live-voice.ts) |
| Android | BoM 35.2.0, `firebase-ai`, plus `firebase-ai-ondevice` 16.0.0-beta08 | [`VoiceViewModel.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/VoiceViewModel.kt), [`HybridTask.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/HybridTask.kt) |
| macOS/iOS | `firebase-ios-sdk` 13.2.0, `FirebaseAILogic` and `FirebaseAppCheck` products | [`VoiceSession.swift`](../../frontends/macos/Orbit/Features/Voice/VoiceSession.swift), [`HybridTask.swift`](../../frontends/macos/Orbit/Features/Hybrid/HybridTask.swift) |

Web dependencies are locked through npm, Android uses Gradle and both Apple targets use the shared Swift sources. Apple account sign-in uses the Firebase Auth REST API and keychain storage. The iOS target has its own Firebase registration and app bundle even though its Live and hybrid code is shared with macOS.

## Configuration and initialization

`shared/config/apps.json` maps the Firebase project and app IDs. Each local SDK config must belong to that mapping. The [Firebase setup guide](../getting-started/firebase.md) creates the files and registered debug tokens without embedding them in tracked source.

The essential web initialization is:

```ts
const app = ensureAppCheck(config, options)
const ai = getAI(app, {
  backend: new GoogleAIBackend(),
  useLimitedUseAppCheckTokens: true,
})
const model = getLiveGenerativeModel(ai, voiceModelParams(options))
```

This is the relevant call sequence from `firebase.ts`; `ensureAppCheck` supplies the development debug provider or production reCAPTCHA Enterprise provider. Kotlin uses `GenerativeBackend.googleAI()` with the limited-use flag; Swift uses `.googleAI()` and `useLimitedUseAppCheckTokens: true`. Provider selection is the Gemini Developer API in all three implementations.

AI Logic is provisioned in the Firebase project before clients run. A Firebase config/API key identifies the client project; it is not a replacement for enabling the service, registering App Check or obtaining provider OAuth grants. [Official setup](https://firebase.google.com/docs/ai-logic/get-started)

## Live conversation

### Model and session settings

[`shared/config/voice.json`](../../shared/config/voice.json) supplies:

| Setting | Value/role |
| --- | --- |
| `model` | `gemini-3.1-flash-live-preview` |
| `voice` | `Puck` |
| `systemInstruction` | Shared assistant behavior and tool/privacy rules |
| `maxOutputTokens` | 4,096 response tokens |
| `playbackBufferMs` | 160 ms playback-buffer target |
| `protectSpeakerReplies` | Reply protection enabled |
| `replyEchoGuardMs` | 200 ms local echo tail |
| `promptModel` | Separate `gemini-3.8-flash-tts` fixed-prompt model |

The clients request audio responses and input/output transcriptions. Capture converts microphone audio to 16 kHz PCM; playback consumes the model's 24 kHz PCM. Orbit manages the capture/playback buffers and runtime states around the Live SDK transport. A model turn ending does not mean buffered playback has drained.

```mermaid
sequenceDiagram
    actor User
    participant Client as Orbit client
    participant AI as Firebase AI Logic / Gemini Live
    participant API as FastAPI
    User->>Client: Type or explicitly start microphone
    Client->>AI: Connect with model, instruction and tools
    alt Typed input
        Client->>AI: Text turn; microphone remains off
    else Voice input
        Client->>AI: Stream captured PCM
    end
    opt Tool requested
        AI->>Client: Function name, arguments and call ID
        Client->>Client: Validate and route the call
        Client->>API: Account-owned operation when needed
        API-->>Client: Read result or prepared review
        Client-->>AI: Bounded untrusted tool result
    end
    AI-->>Client: Audio, transcript and turn events
    Client-->>User: Buffered speech, caption and cards
```

Typing can start from idle and receive spoken output without requesting microphone access. Explicitly starting voice enables capture after permission. Reply protection suppresses outgoing captured samples during Orbit's playback/echo tail; **Allow voice interruptions** changes that local behavior. End conversation closes the session and releases audio. [Assistant runtime](../features/assistant.md), [Live API reference](https://firebase.google.com/docs/ai-logic/live-api)

### Function calling and approvals

Function declarations use shared names/instructions/enums but are implemented in the three client languages. `check-tool-parity.py` compares their schemas and model-field allowlists. Each client validates before dispatch, deduplicates relevant calls and drops late results after account teardown.

- `notion`, `github`, `google_workspace` and `google_maps` can run independent reads/review preparations in parallel within the configured caps.
- Reminders, tasks, cards, device commands, setup, memory, workflows, Chrome, screen requests, browser operations and settings use ordered handling.
- `show_task_card` can create presentation content; it cannot forge a trusted provider result or an approval button.
- A prepared write is not an executed write. The user's own card action or supported locally matched transcript/typed answer supplies approval. Model output and tool arguments cannot approve.

The server checks account ownership, operation identity, reviewed arguments/digest and provider-specific guards. An uncertain external write stays unknown and is not automatically replayed by inference recovery. [Tool scheduling](../features/parallel-tools.md), [confirmations](../features/confirmations.md), [backend contracts](api.md)

## Fixed account and setup speech

Account/setup prompts can be spoken before a full assistant conversation exists. Web [`prompt-voice.ts`](../../frontends/web/src/lib/prompt-voice.ts), Android [`CloudPromptVoice.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/CloudPromptVoice.kt) and the Apple account prompt implementation generate configured fixed text through Firebase AI Logic TTS. Failure falls back to system speech.

This is separate from user dictation. Native name/email dictation uses on-device recognition where available; web uses browser recognition, which may use the browser vendor's service. Passwords are manually typed into secure fields and never enter dictation, setup prompts or Live messages. A greeting spoken by a system fallback is not evidence that the cloud TTS request succeeded.

## Prefer-local short tasks

### Shared contracts

[`hybrid-tasks.json`](../../shared/config/hybrid-tasks.json) supplies platform eligibility, instructions, local input budgets, cloud model, output limits and source labels:

| Task | Local input budget | Output ceiling | Data and result |
| --- | --- | --- | --- |
| `memory_learning` | 9,000 characters | 512 tokens, JSON | Claimed user-turn learning job; evidence-checked facts posted to backend |
| `card_summary` | 9,000 | 256 tokens, text | Mail/Chat messages; summary remains on its card |
| `draft_rewrite` | 6,000 | 512 tokens, text | Draft body; prepares a fresh reviewed proposal |
| `offline_reminder` | 500 | 128 tokens, JSON | Typed reminder/local time; local draft with Save and outbox sync |
| `continue_title` | 4,000 | 32 tokens, text | Recent owned conversation turns; title on continuation card |
| `workflow_title` | 4,000 | 96 tokens, JSON | Workflow step metadata; editable name/description |

These character budgets select a route; they do not guarantee the local model can fit every input in its token context. Learning takes its cloud model/instruction from the claimed job (`memory-tool.json` configures `gemini-3.8-flash`). Other cloud-eligible tasks use `gemini-3.8-flash`. Offline reminders have no cloud model and are enabled on web/macOS/iOS only.

### Routing

1. Confirm the task supports this platform and check local readiness without starting a download.
2. If ready and within budget, select local inference.
3. Otherwise select cloud only if the task has a cloud model and **Use the cloud when this device can't run it** permits it.
4. If no permitted route exists, report unavailable and send no task input to a model.
5. Validate output. Memory learning permits one cloud retry for invalid local output when allowed; other invalid output fails. Runtime local-model errors may fall back only under the same cloud permission.

The setting is per device and defaults on. It controls these tasks, not cloud Live, provider tool results or screen policy. A card summary running locally does not mean the email was never sent to the cloud: ordinary mail-reading tools can already return content to Live. The label describes the particular short task's inference.

### Web and Android

Web [`hybrid-task.ts`](../../frontends/web/src/lib/hybrid-task.ts) uses Firebase AI Logic with `PREFER_ON_DEVICE` when local inference may fall back, `ONLY_ON_DEVICE` when fallback is forbidden and `ONLY_IN_CLOUD` when routing directly to cloud. It checks Chrome's text-model availability, supplies Prompt API constraints for JSON tasks and validates the result.

Android [`HybridTask.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/HybridTask.kt) uses matching modes through `OnDeviceConfig`; [`GeminiNano.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/GeminiNano.kt) owns AICore availability/download/warm-up. [`HybridUi.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/HybridUi.kt) supplies card entry points/source badges. Nano needs a supported phone and foreground execution. Unsupported devices take permitted cloud/refusal paths.

Both runners use `inferenceSource` when reported. If it is absent, their label policy is local only for an `ONLY_ON_DEVICE` request and cloud for other modes. This is more conservative than assuming a preferred-local request stayed local. Screen adapters enforce their own stricter source check described below.

### Apple

The shared [`HybridTask.swift`](../../frontends/macos/Orbit/Features/Hybrid/HybridTask.swift) checks `SystemLanguageModel` readiness on macOS/iOS 26+. It creates a fresh Foundation Models session without tools, with guided generation in [`HybridLocalSchema.swift`](../../frontends/macos/Orbit/Features/Hybrid/HybridLocalSchema.swift) for JSON tasks. Cloud fallback calls Firebase AI Logic only when permitted. The executed branch supplies the inference source.

All clients return the checked value, source and model. Web also records task duration. Learned facts retain source metadata, but that metadata never relaxes the server's evidence checks.

## Local-only screen processing

| Client | Implementation | Enforcement |
| --- | --- | --- |
| Web | [`nano-vision.ts`](../../frontends/web/src/lib/nano-vision.ts), Chrome Nano image input | `ONLY_ON_DEVICE`, reject non-`ON_DEVICE` response, non-network `firebase-on-device-only://blocked` fallback base URL |
| Android Nano | [`NanoVision.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/NanoVision.kt) | `ONLY_ON_DEVICE`, strict source check; locally fall back to installed FastVLM when needed |
| Android FastVLM | [`LocalScreenModel.kt`](../../frontends/android/app/src/main/kotlin/com/orbit/app/LocalScreenModel.kt), LiteRT-LM | Verified model file in private storage, inference in-process |
| macOS | [`LocalVision.swift`](../../frontends/macos/Orbit/Features/Screen/LocalVision.swift) | Local Vision OCR and Foundation Models, fresh session, no tools/cloud route |
| iOS | [`ScreenAwarenessIOS.swift`](../../frontends/macos/Orbit/iOS/ScreenAwarenessIOS.swift) | Explicit unavailable result; no capture implementation |

Model download/setup may use the network; screen frames and local questions/answers do not use cloud inference. The hybrid runner is excluded from screen modules. Cloud voice stops before analysis, and Android disarms the wake listener. The user's session approval and OS source picker are separate; the model grants neither.

Local screen content is excluded from Live, FastAPI, provider tools, memory, history and cloud speech synthesis. Mac answers use OCR text rather than full image interpretation. See [screen setup and consent](../features/screen-awareness.md).

## Source checks and verification

| Check | What it exercises |
| --- | --- |
| `python3 scripts/check-tool-parity.py` | Declarations/allowlists and scheduler classification across web/Kotlin/shared Swift |
| `python3 scripts/check-screen-boundary.py` | Static private-screen boundaries and rule self-tests |
| Web `test:assistant`, `test:audio` | Client dispatch/audio with controlled transports |
| Web `test:nano`, `test:hybrid`, `test:screen-canary` | Real SDK adapters with fake local/cloud boundaries and privacy canaries |
| Android `HybridTaskTest.kt`, `ScreenPolicyTest.kt` | Routing, modes, validation and screen policy logic |
| `check-hybrid.swift`, `check-hybrid-local.swift` | Shared Apple rules, plus real Foundation Models on synthetic inputs when ready |
| Backend memory tests | Inference metadata, account ownership and evidence checks |
| Mac `--check-typed` / `--check-voice` | Optional real Firebase Live diagnostics |

Mocked SDK-boundary checks do not establish that real Nano weights ran on a device. A build does not establish App Check/provider acceptance. Read [regression evidence](../getting-started/running.md#evidence-reports) for the actual check kinds/skips and perform the platform acceptance steps before making runtime claims.

## Extending the inference layer

Classify a proposed model call in [hybrid steering](../../.kiro/steering/hybrid-inference.md), define shared configuration and update the relevant Kiro spec. Implement web, Kotlin and shared Apple behavior or record an explicit platform gap. Keep model tools separate from user approvals, frame external content as data, validate output and state what can leave the device. Native shared-config changes require rebuilding; Live settings require a fresh session.

Use [the supported-model reference](https://firebase.google.com/docs/ai-logic/models) when changing a model and [App Check guidance](https://firebase.google.com/docs/ai-logic/app-check) when configuring attestation/replay protection. Orbit's model selection is bundled shared configuration, not Remote Config.
