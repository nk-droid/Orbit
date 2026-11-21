---
inclusion: always
---
# Hybrid inference rules

Orbit uses cloud models for conversation and on-device models for anything private to the screen. Every model call belongs to exactly one of the classes below. A new model call must be added to this file, in the same change, before it ships.

## Local only (never cloud, no fallback)

| Request | Web | Android | macOS |
| --- | --- | --- | --- |
| Screen awareness: images, OCR text, the local question and the local answer | Gemini Nano via Firebase AI Logic `InferenceMode.ONLY_ON_DEVICE` (desktop Chrome Prompt API) | LiteRT-LM with FastVLM-0.5B in app storage | Vision OCR + Apple Foundation Models (macOS 26+) |
| Reading screen answers aloud | Browser voice marked `localService` | Installed voice with network synthesis off | System voice |
| "Hey Orbit" wake word | n/a | Vosk, offline | n/a |
| Name and email dictation on the account screen | Exception: the browser's `SpeechRecognition`, which in Chrome sends audio to the browser vendor's speech service. Not on-device; see below | `SpeechRecognizer.createOnDeviceSpeechRecognizer` | `SFSpeechRecognizer` with `requiresOnDeviceRecognition = true`; unavailable if the locale has no on-device support |

- Screen data never enters Gemini Live, the backend, Google tools, cards, memory, history or cloud speech synthesis.
- Cloud voice stops before local analysis starts (Android also disarms the wake word).
- Passwords are always typed. They never reach speech recognition or any model.
- Web dictation is a known gap: it never goes to Gemini, but Orbit can't keep it on the device. Don't describe web dictation as local. Closing the gap means using an on-device recognition option the browser verifies, or turning web dictation off.

## Cloud allowed

| Request | Model and path | Condition |
| --- | --- | --- |
| Live conversation (voice and typed) | `shared/config/voice.json` `model`, Firebase AI Logic Live API, `GoogleAIBackend`, limited-use App Check tokens | Signed in. Cloud only, never on-device |
| Fixed account and setup prompts spoken in Orbit's voice | `voice.json` `promptModel` (TTS) | Fixed prompt texts only, never user data. Falls back to the system voice |
| Memory learning | `gemini-3.8-flash` via Firebase AI Logic, run by a client device | Memory and **Learn from conversations** both on. Input is only the user's own turns |
| Orbit browser screenshots shown to the model | Sent to the Live session as content, marked untrusted | Only after **Let Orbit see this browser** on the card, for that session |
| Google Workspace, Maps, browser automation | Backend tools; their results go to the Live model | The usual per-feature consent and review rules |

The backend calls no model itself. Model calls happen on clients through Firebase AI Logic, so App Check and the account's Firebase project govern them.

## When a model is unavailable

- **Local-only request, model missing or failing:** show the specific local state (unsupported device or browser, Apple Intelligence off, model downloading, download needed, inference error) with setup guidance. **Never** retry in the cloud, never ask the cloud model to answer instead, and never send the request anywhere else.
- **Local speech unavailable:** show the answer as text only.
- **Cloud TTS for prompts fails:** use the system voice with the same fixed text.
- **Live session unavailable** (network, App Check, quota): say so in the UI and let the user retry. Typed messages also go through the Live session, so they wait for it too. No local model answers in its place.
- **Memory learning fails:** the job is released and retried later by a device. No fact is saved without a server-checked result.

## Verifying the inference source

- **Web:** use `InferenceMode.ONLY_ON_DEVICE` and reject any response whose `inferenceSource` isn't `ON_DEVICE`. Keep the non-network fallback endpoint so a lost Chrome adapter can't upload. Never switch to `PREFER_ON_DEVICE` or `PREFER_IN_CLOUD`.
- **Android:** weights are downloaded from the pinned public URL into private app storage and verified by size and SHA-256 before use. Inference runs through LiteRT-LM in-process; the screen path has no network client.
- **macOS:** check `SystemLanguageModel` availability before capture, use a fresh session per frame with no tools, and pass only local OCR text.
- **Tests:** each client keeps a check that the screen path can't reach a cloud endpoint (`check-screen-policy.swift`, `ScreenPolicyTest.kt`, `npm run test:screen` / `test:nano`). `npm run test:screen-canary` (web, runtime) and `scripts/check-screen-boundary.py` (all clients, static) check that screen content never reaches cloud requests, logs, storage or synced memory. `python3 scripts/regression.py --privacy` runs them all, and the `privacy-on-save` hook runs it on screen code. A change to any local path must keep them passing.
- **Docs:** state the model and where it runs in the feature doc. Don't claim a request is on-device unless the code checks it.

## Adding or changing a model call

1. Classify it as local-only or cloud-allowed here, with its unavailable behaviour.
2. For local-only: write the source check and a test that fails if the request could reach the network.
3. For cloud: say what user data is sent and which user control enables it, in the feature doc and the in-app notice.
4. Implement it on all three clients, or record the platform gap in this table.
