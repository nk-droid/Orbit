---
inclusion: always
---
# Hybrid inference rules

Orbit uses cloud models for conversation and on-device models for anything private to the screen. Every model call belongs to exactly one of the classes below. A new model call must be added to this file, in the same change, before it ships.

## Local only (never cloud, no fallback)

| Request | Web | Android | macOS |
| --- | --- | --- | --- |
| Screen awareness: images, OCR text, the local question and the local answer | Gemini Nano via Firebase AI Logic `InferenceMode.ONLY_ON_DEVICE` (desktop Chrome Prompt API) | Gemini Nano via Firebase AI Logic `InferenceMode.ONLY_ON_DEVICE` (`firebase-ai-ondevice`, ML Kit Prompt API on AICore) when the phone supports it; otherwise LiteRT-LM with FastVLM-0.5B in app storage | Vision OCR + Apple Foundation Models (macOS 26+) |
| Reading screen answers aloud | Browser voice marked `localService` | Installed voice with network synthesis off | System voice |
| "Hey Orbit" wake word | n/a | Vosk, offline | n/a |
| Name and email dictation on the account screen | Exception: the browser's `SpeechRecognition`, which in Chrome sends audio to the browser vendor's speech service. Not on-device; see below | `SpeechRecognizer.createOnDeviceSpeechRecognizer` | `SFSpeechRecognizer` with `requiresOnDeviceRecognition = true`; unavailable if the locale has no on-device support |

- Screen data never enters Gemini Live, the backend, Google tools, cards, memory, history or cloud speech synthesis.
- Cloud voice stops before local analysis starts (Android also disarms the wake word).
- Passwords are always typed. They never reach speech recognition or any model.
- Web dictation is a known gap: it never goes to Gemini, but Orbit can't keep it on the device. Don't describe web dictation as local. Closing the gap means using an on-device recognition option the browser verifies, or turning web dictation off.

iOS uses on-device account dictation and system speech, shares the Apple hybrid runner on iOS 26+, and refuses screen capture. Its Live conversation is cloud-only; no iOS screen content is sent to a fallback.

## Cloud allowed

| Request | Model and path | Condition |
| --- | --- | --- |
| Live conversation (voice and typed) | `shared/config/voice.json` `model`, Firebase AI Logic Live API, `GoogleAIBackend`, limited-use App Check tokens | Signed in. Cloud only, never on-device |
| Fixed account and setup prompts spoken in Orbit's voice | `voice.json` `promptModel` (TTS) | Fixed prompt texts only, never user data. Falls back to the system voice |
| Memory learning | Hybrid: Gemini Nano (web, `PREFER_ON_DEVICE`) or Apple Foundation Models (macOS/iOS) when ready and the job fits, otherwise `gemini-3.5-flash-lite` via Firebase AI Logic. Android: Gemini Nano (`PREFER_ON_DEVICE` / `ONLY_ON_DEVICE`) when AICore has it, otherwise cloud | Memory and **Learn from conversations** both on. Input is only the user's own turns. Fallback needs the per-device "Use the cloud when this device can't run it" setting |
| Card summaries (mail thread, Chat messages) and draft rewrites (email and Chat reviews) | Hybrid, same runner (`hybrid-task.ts`, `HybridTask.swift`, `HybridTask.kt`), cloud model from `shared/config/hybrid-tasks.json` | The user taps Summarize, Shorter or Friendlier, or says or types that command (`confirmations.json` `phrases`, matched on the device from the user's own words). Input is the card's own content, already shown to the user. Summaries are never sent to the Live session, stored or synced; a rewrite becomes a new review that needs approval |
| Continue-card titles and saved-workflow names | Hybrid, same runner | The last 12 turns of a continuable conversation (own account), or a workflow draft's step metadata. Shown on the card only |
| Orbit browser screenshots shown to the model | Sent to the Live session as content, marked untrusted | Only after **Let Orbit see this browser** on the card, for that session |
| Google Workspace, Maps, Notion, GitHub, browser automation | Backend tools; their results go to the Live model | The usual per-feature consent and review rules |

The backend calls no model itself. Cloud model calls use Firebase AI Logic with App Check. Web/Android Nano also uses Firebase AI Logic; Apple local tasks use Foundation Models directly, and Android FastVLM uses LiteRT-LM.

## When a model is unavailable

- **Local-only request, model missing or failing:** show the specific local state (unsupported device or browser, Apple Intelligence off, model downloading, download needed, inference error) with setup guidance. **Never** retry in the cloud, never ask the cloud model to answer instead, and never send the request anywhere else.
- **Local speech unavailable:** show the answer as text only.
- **Cloud TTS for prompts fails:** use the system voice with the same fixed text.
- **Live session unavailable** (network, App Check, quota): say so in the UI and let the user retry. Typed messages also go through the Live session, so they wait for it too. No local model answers in its place, with one exception: **offline reminder capture** (web, macOS and iOS). A typed request that reads as a reminder is interpreted by the device's own model only (`offline_reminder`, no cloud model), validated with the reminder rules and shown as a draft the user saves into the outbox. Without a local model the text isn't sent anywhere.
- **Hybrid task, local model missing or failing:** the runner uses the task's cloud model only when the per-device setting allows it, and labels the result "In the cloud". With the setting off, the task doesn't run. On Android the local model is Gemini Nano through Firebase AI Logic; phones AICore doesn't support (for example the Galaxy S23 FE) take the cloud path when allowed.
- **Memory learning fails:** the job is released and retried later by a device. No fact is saved without a server-checked result.

## Verifying the inference source

- **Hybrid tasks:** every result records `on_device` or `in_cloud` from the SDK's `inferenceSource` when present (web/Android), otherwise local only for `ONLY_ON_DEVICE` and cloud for other modes, or from the executed branch (macOS/iOS) and shows it to the user; learned facts store it (`memories.source_inference`). It's never used to relax a check.
- **Web:** use `InferenceMode.ONLY_ON_DEVICE` and reject any response whose `inferenceSource` isn't `ON_DEVICE`. Keep the non-network fallback endpoint so a lost Chrome adapter can't upload. Never switch to `PREFER_ON_DEVICE` or `PREFER_IN_CLOUD`.
- **Android:** screen frames go to Gemini Nano only through `NanoVision` with `InferenceMode.ONLY_ON_DEVICE`, and any answer whose `inferenceSource` isn't `ON_DEVICE` is rejected; it is the one screen file allowed an `OnDeviceConfig`, and only that mode (`check-screen-boundary.py`). Without Gemini Nano, FastVLM weights are downloaded from the pinned public URL into private app storage and verified by size and SHA-256 before use, and inference runs through LiteRT-LM in-process. If Gemini Nano fails during a session, the frame goes to FastVLM when it's installed, never to the cloud. Gemini Nano's download goes through AICore and is started only by a user button.
- **macOS:** check `SystemLanguageModel` availability before capture, use a fresh session per frame with no tools, and pass only local OCR text.
- **Tests:** each client keeps a check that the screen path can't reach a cloud endpoint (`check-screen-policy.swift`, `ScreenPolicyTest.kt`, `npm run test:screen` / `test:nano`). `npm run test:screen-canary` (web, runtime) and `scripts/check-screen-boundary.py` (all clients, static) check that screen content never reaches cloud requests, logs, storage or synced memory. `python3 scripts/regression.py --privacy` runs them all, and the `privacy-on-save` hook runs it on screen code. A change to any local path must keep them passing.
- **Docs:** state the model and where it runs in the feature doc. Don't claim a request is on-device unless the code checks it.

## Adding or changing a model call

1. Classify it as local-only or cloud-allowed here, with its unavailable behaviour.
2. For local-only: write the source check and a test that fails if the request could reach the network.
3. For cloud: say what user data is sent and which user control enables it, in the feature doc and the in-app notice.
4. Implement it across web, Android and both Apple targets, or record the platform gap in this table. iOS shares the macOS code: hybrid tasks use Apple Foundation Models on iOS 26+ exactly as on macOS, dictation uses `SFSpeechRecognizer` with on-device recognition, and screen awareness is not available on iOS (the tool refuses; no cloud fallback).
