# Design: Prefer-on-device inference for cloud-allowed tasks

Status: draft for review. No code has been written.
Workflow: design-first. `requirements.md` and `tasks.md` are derived from this document.

## 1. Goal

Run Orbit's short, one-shot text tasks on the device's own model when it has one, and fall back to the cloud model when it doesn't. The user gets the same feature on every device, and on capable devices the input never leaves the device.

Four features, in build order:

1. **Memory learning on the device first** (slice 1). The learning job that reads the user's own words runs locally when it can.
2. **Summarize and rewrite on cards** (slice 2). **Summarize** on mail threads and Chat messages; **Shorter** and **Friendlier** on email and Chat drafts awaiting review.
3. **Offline reminder capture** (slice 3). Typed reminder requests are understood locally while the Live session is unavailable, and queued in the existing outbox.
4. **Short titles** (slice 4). A one-line summary on the "Continue the conversation?" card, and a name and description for a saved-workflow draft.

**Out of scope, permanently:** screen awareness stays `ONLY_ON_DEVICE` with no fallback, and nothing in this spec may touch the screen path. The Live conversation stays in the cloud; hybrid inference doesn't support the Live API.

## 2. Current state (verified)

- **Memory learning** is the only one-shot model call today. Each client claims a job from `POST /api/conversations/{id}/extraction/claim` and calls the cloud model named in the job (`gemini-3.8-flash`, from `shared/config/memory-tool.json` → `extraction`) with a JSON response schema. The result goes to `POST /api/memory/learned`, where the server checks each fact against the user's own words (`guard.quoted`, `guard.overlap`, `guard.anchored`, blocked categories) before saving.
  - Web: `createExtractionModel` in `frontends/web/src/lib/firebase.ts`, called from `memory-extract.ts`.
  - Android: `MemoryStore.kt` `extract()`, `FirebaseAI.getInstance(...).generativeModel(...)`.
  - macOS: `MemoryStore.swift` `extract()`, `FirebaseAI.firebaseAI(...).generativeModel(...)`.
- **A claim can be large.** A conversation keeps up to 300 turns and 120,000 characters (`limits.conversationTurns`, `conversationChars`). On-device models take about 4,000 to 6,000 tokens per request.
- **Saved facts record who made them** (`memories.source_by`: `learned`, `assistant`, `user`, `confirmed`), not which model produced them.
- **Cards:** `mail_thread` and `chat_messages` read cards and `email_review` / `chat_review` write reviews exist on all three clients (`recordGoogle` in each `WorkspaceStore`). No card has a Summarize or rewrite action.
- **Reminders** keep an offline outbox per client with operation IDs. Without a Live session nothing understands typed text: `hybrid-inference.md` says "No local model answers in its place."
- **Screen awareness** uses `InferenceMode.ONLY_ON_DEVICE` on web (`nano-vision.ts`), Apple Foundation Models on macOS (`LocalVision.swift`) and LiteRT FastVLM on Android. `check-screen-boundary.py` and `test:screen-canary` guard it.

## 3. Platform facts (Firebase docs, Nov 2026)

| | Web | Android | macOS |
| --- | --- | --- | --- |
| Hybrid in Firebase AI Logic | `InferenceMode.PREFER_ON_DEVICE` in the JS SDK, already in the installed `firebase` ^13.3 | `OnDeviceConfig(mode = PREFER_ON_DEVICE)` from the separate beta library `firebase-ai-ondevice` (16.0.0-beta08, not in the BoM; ML Kit Prompt API through AICore) | `HybridModel(primary: systemModel, secondary: cloudModel)` in the docs (SDK 12.13+); **not present** in the pinned `firebase-ios-sdk` 13.2.0 checkout, and `LocalVision.swift` notes Firebase 13 removed its system-model wrappers |
| Local model | Gemini Nano (Chrome Prompt API), desktop Chrome only | Gemini Nano through AICore, [specific devices](https://developers.google.com/ml-kit/genai#prompt-device) | Apple Foundation Models, macOS 26 with Apple Intelligence |
| On-device limits | One request, text and JPEG/PNG, JSON or enum output; no chat, no tools | One request, text and one bitmap, English and Korean validated, 4,000 tokens, under about 256 output tokens recommended, foreground only, per-app quota (`BUSY`) | Text only through Firebase; Foundation Models directly takes about 4,096 tokens |
| Automatic fallback | To `gemini-2.5-flash-lite` unless `inCloudParams.model` is set; also for unsupported inputs | To the named cloud model; not for chat or tools | n/a in 13.2.0 |
| Which model answered | `response.inferenceSource` (`ON_DEVICE` / `IN_CLOUD`) | The response reports it | Orbit's own code must record it |
| This hardware | Works where Nano is installed (screen awareness already uses it) | The S23 FE returned AICore `UNAVAILABLE` on 17 Nov 2026 | Apple's model is available on the M5 MacBook Air |

Sources: [hybrid overview](https://firebase.google.com/docs/ai-logic/hybrid), [web](https://firebase.google.com/docs/ai-logic/hybrid-on-device-inference), [Android](https://firebase.google.com/docs/ai-logic/hybrid/android/get-started), [Apple](https://firebase.google.com/docs/ai-logic/hybrid/ios/get-started). All three are Preview or Experimental.

**Production web note.** Desktop Chrome serves the Prompt API to other origins only through the [Prompt API origin trial](https://developer.chrome.com/origintrials/#/view_trial/2533837740349325313). On localhost it works with the Chrome flag. Without a trial token, deployed web would always fall back to the cloud. No deployment exists yet.

## 4. Architecture

```mermaid
flowchart LR
  subgraph Client["Web, Android, macOS"]
    F["Feature code<br/>(memory learning, card actions,<br/>offline capture, titles)"]
    H["HybridTask runner (new)<br/>route → local or cloud → validate<br/>→ result + source"]
    L["Local model<br/>web: Nano via SDK<br/>macOS: Foundation Models<br/>Android: none (D1)"]
    C["Cloud model<br/>Firebase AI Logic, App Check<br/>limited-use tokens"]
  end
  CFG["shared/config/hybrid-tasks.json (new)"]
  B["Backend (unchanged checks;<br/>records inference source)"]
  F --> H
  H --> L
  H --> C
  CFG --> H
  F --> B
```

### 4.1 One runner per client

`HybridTask` (web `lib/hybrid-task.ts`, Android `HybridTask.kt`, macOS `Features/Hybrid/HybridTask.swift`) runs one task from `hybrid-tasks.json`:

1. **Route.** If the task is disabled on this platform, the user turned fallback off and no local model exists, or the input is over the task's `localChars` budget, decide before calling anything:

   | Local model ready | Input within budget | Cloud allowed | Route |
   | --- | --- | --- | --- |
   | yes | yes | any | local |
   | no, or over budget | | yes | cloud |
   | no, or over budget | | no | refuse with `local_unavailable` (nothing sent) |

2. **Run.**
   - **Web:** one `getGenerativeModel` with `mode: PREFER_ON_DEVICE`, `inCloudParams: { model: task.cloudModel, generationConfig: { responseMimeType, responseSchema } }` and `onDeviceParams: { promptOptions: { responseConstraint: schema } }`. When the route is cloud (over budget, or no Prompt API), use `ONLY_IN_CLOUD` so the SDK doesn't attempt local first.
   - **macOS:** Orbit's own fallback. Try `LanguageModelSession(model: SystemLanguageModel.default, tools: [])` with a fresh session per request; on unavailability or failure, call the Firebase cloud model. JSON is parsed from text, because the `@Generable` macro isn't usable in the command-line build (D4).
   - **Android:** cloud only in this spec (D1).

3. **Validate** the output against the task's schema and limits. Malformed local output is retried once in the cloud only if cloud is allowed (D3); otherwise the task fails.

4. **Return** `{value, source: "on_device" | "in_cloud", model, durationMs}`. `source` comes from `inferenceSource` on web and from the branch taken on macOS and Android. It's never inferred.

The runner has no tools, no chat history and no access to screen state. Its import is refused in screen modules by `check-screen-boundary.py` (task 3).

### 4.2 Shared task config (`shared/config/hybrid-tasks.json`)

```json
{
  "version": 1,
  "tasks": {
    "memory_learning": { "platforms": ["web", "macos", "android"], "local": ["web", "macos"], "cloudModel": "gemini-3.8-flash",
                         "localChars": 12000, "maxOutputTokens": 512, "output": "json", "retryInCloudOnInvalid": true },
    "card_summary":    { "platforms": ["web", "macos", "android"], "local": ["web", "macos"], "cloudModel": "gemini-2.5-flash-lite",
                         "localChars": 12000, "maxOutputTokens": 256, "output": "text" },
    "offline_reminder":{ "platforms": ["web", "macos"], "local": ["web", "macos"], "cloudModel": null,
                         "localChars": 500, "maxOutputTokens": 128, "output": "json" }
  }
}
```

`draft_rewrite`, `continue_title` and `workflow_title` follow the same shape. The instructions and schemas also live here, so the three clients send identical prompts. `localChars` is a character budget that keeps the request under the smallest on-device token limit with margin; values are set from task 2's measurements.

### 4.3 User control and disclosure

- **Settings → Privacy → "Use the cloud when this device can't run it"** (per device, default on; D2). Off means a task that can't run locally doesn't run.
- Every result shows its source: "On this device" or "In the cloud", on the card or in the memory list.
- The memory disclosure and the in-app notice name both paths: "Learning runs on this device when it can, otherwise through Gemini in the cloud."

## 5. Slice 1: memory learning on the device first

- **Flow.** Unchanged claim and post. `extract()` on each client calls `HybridTask("memory_learning", prompt)` instead of the cloud model directly.
- **Over-budget jobs.** When the claim's user turns exceed `localChars`, choose (D5): send the whole job to the cloud (recommended for slice 1), or split it into local chunks and merge the operations.
- **Server.** `POST /api/memory/learned` accepts an optional `inference: {source, model}`. It's stored on each saved fact as `source_inference` (nullable column, idempotent `ALTER TABLE`), returned in the memory item as `source.inference`, and never used to relax a check. Every check in §2 stays identical for both sources.
- **UI.** Settings → Memory shows "Learned on this device" or "Learned in the cloud" on learned facts.
- **Quality guard.** The server's evidence checks already drop facts the user didn't say. Task 6 compares the local and cloud results on the shared fixture conversations to decide whether local is good enough (D6).

## 6. Slice 2: summarize and rewrite on cards

- **Summarize** on `mail_thread` and `chat_messages` cards. Input: the card's own messages (already shown to the user and already sent to the Live model when it read them), framed as untrusted data. Output: up to 120 words of plain text shown on the card, labelled with its source. Not sent to the Live conversation, not stored, not synced.
- **Shorter / Friendlier** on `email_review` and `chat_review` cards. The runner rewrites the draft body; the card then prepares a **new** review through the existing workspace route as a user action (`operationId`, new digest) and cancels the old one. The model can't trigger it; the user must review and approve the new draft as usual.
- **Browser page summaries** are left for later: the card doesn't hold page text today.

## 7. Slice 3: offline reminder capture

This changes a rule in `.kiro/steering/hybrid-inference.md` ("No local model answers in its place") and must update it in the same change.

- **When.** Only while the Live session can't connect (offline, App Check failure or quota) and the typed text looks like a reminder request (a small keyword check: remind, reminder, alarm, "don't let me forget").
- **Local only.** `cloudModel: null`. If no local model exists, show the usual "Orbit can't connect" message.
- **Output.** `{title, dueLocal?, delayMinutes?}`, validated by the existing reminder and device-time rules (`DeviceTime`), with the device's timezone.
- **Confirmation.** A reminder draft card with **Save** (D7). Save queues a normal create operation in the outbox; the card says "Saved on this device, will sync when Orbit reconnects." Nothing claims it synced until the outbox confirms.
- **Platforms.** Web and macOS. Android has no local text model (D1).

## 8. Slice 4: short titles

- **Continue card.** The device offering to continue a conversation has its replayed turns; the runner writes a one-line summary ("Planning Saturday's hike with Sam"). Fallback: the existing "Continue the conversation?" text.
- **Workflow draft.** A name (max 40 characters) and a one-sentence description from the draft's step metadata, which is already metadata-only. The user can edit both before saving.

## 9. Privacy and safety rules

- Only data already classed as cloud-allowed in `hybrid-inference.md` may use the runner. Screen images, OCR text, screen questions and answers, passwords and dictation audio never do.
- `check-screen-boundary.py` gains two rules: screen modules may not import the runner, and `PREFER_ON_DEVICE` / `PREFER_IN_CLOUD` / `ONLY_IN_CLOUD` may not appear in screen code.
- Card and mail text is untrusted. Prompts frame it as data, outputs are plain text with no links or actions, and a summary can't trigger a tool.
- Cloud calls use the same Firebase app, App Check and limited-use tokens as today.
- No new data is stored except `source_inference` on learned facts.

## 10. Testing approach

- **Web (`test:hybrid`)**: the real Firebase browser SDK with a fake Prompt API and a fake cloud transport, the pattern in `check-nano.mjs`. Covers routing (local ready, missing, over budget, fallback off), source labelling from `inferenceSource`, invalid local JSON and the cloud retry, and that `ONLY_IN_CLOUD` is used for over-budget input.
- **macOS (`check-hybrid.swift`)**: the runner's routing and validation as pure logic against `hybrid-tasks.json`; plus a real run of the memory task on Apple's model with a synthetic conversation, like `check-local-vision`, recorded as a real check.
- **Android (`HybridTaskTest.kt`)**: routing returns cloud for every task, and `offline_reminder` is refused.
- **Backend**: `source_inference` is stored and returned, absent is fine, and every learned-fact check is identical for both sources (property test over the existing guard fixtures).
- **Shared fixture** `shared/fixtures/hybrid-routing.json`: routing vectors (platform, model availability, input length, setting) → route, replayed by all three clients.
- **Quality**: a fixture set of conversations with the facts a person would expect, run through both paths (task 6). Reported, not pass/fail, until D6 is decided.
- **Privacy**: the screen boundary check and `test:screen-canary` keep passing; a new canary asserts that a card summary isn't sent to the Live session.

## 11. Risks

| Risk | Mitigation |
| --- | --- |
| Local model finds poor or wrong facts | The server's evidence checks are unchanged; source recorded for comparison; D6 can turn local learning off |
| Inputs exceed on-device limits | Character budget routes to the cloud before trying; D5 for chunking |
| Preview APIs change | Runner isolates SDK calls; parity and routing fixtures catch drift |
| Users assume "local" when it fell back | Source shown on every result; setting to forbid fallback |
| Screen path accidentally switched to hybrid | New boundary rules, canary check, steering rule |
| Prompt injection in mail or Chat text | Data framing, plain-text output, no tools, no actions from summaries |
| Deployed web has no Prompt API without an origin trial | Documented; it falls back to the cloud |
| Android gets no local benefit | D1; revisit when AICore supports the test phone |

## 12. Open decisions

- **D1. Android.** Cloud only for now (recommended, the S23 FE has no AICore model), add the beta `firebase-ai-ondevice` behind a capability check, or reuse the LiteRT runtime with a small text model.
- **D2. Fallback default.** "Use the cloud when this device can't run it" on by default (recommended, matches today's behaviour), or off.
- **D3. Invalid local output.** Retry once in the cloud (recommended for memory learning), or fail.
- **D4. macOS structured output.** Parse JSON from text (recommended, works in the command-line build), or move to an Xcode build to use `@Generable`.
- **D5. Long learning jobs.** Send to the cloud (recommended for slice 1), or chunk locally and merge.
- **D6. Local learning quality bar.** Ship local learning only if it keeps at least the agreed share of the cloud's accepted facts on the fixture set, or ship and monitor.
- **D7. Offline capture confirmation.** A draft card with Save (recommended), or save directly with Undo.

## 13. The iOS client (iPhone and iPad)

Requirement 9. Built on branch `ios-support`; guide: `docs/platforms/ios/README.md`. iOS-only behaviour for single features is in each feature's spec (card-layout, card-controls, cross-device-memory, cross-device-task-continuation, browser-automation, google-workspace-and-maps, notion-integration, github-integration, saved-workflows, rich-text, parallel-tools).

### One Swift codebase (D-iOS1)

The macOS client is SwiftUI. Of its 72 Swift files, 50 used no Mac-only API: the models and stores (reminders, tasks, memory, Notion, GitHub, Google, workflows, browser session, cards, card layout, card deck, approval groups, tool scheduler, rich text) and the Live session, Firebase AI Logic, App Check, REST sign-in and keychain code. The other 22 used AppKit mostly to open a URL, copy to the pasteboard, or for window and menu chrome. So iOS compiles the same sources:

```
frontends/macos/Orbit/            shared Swift (path unchanged, so every script and check keeps working)
  Design/Platform.swift           openURL, copy, device noun, haptics, confirmations, header control size
  App/OrbitWorkspace.swift        the assistant screen both apps show
  iOS/                            #if os(iOS): OrbitiOSApp, OrbitAudioSession, ChromeActionsIOS, ScreenAwarenessIOS
frontends/ios/project.yml         XcodeGen spec: the app target uses ../macos/Orbit (nothing under it excluded)
frontends/ios/Support/            GoogleService-Info.plist and FirebaseDebug.plist (both gitignored)
scripts/run-ios.sh [--build-only] [--device]
scripts/apple-resources.sh        copy_apple_resources: shared/config and design assets for both Apple bundles
scripts/check-ios-compile.sh      Catalyst proxy compile (arm64-apple-ios17.0-macabi), needs only the Command Line Tools
```

- Excluded from iOS by `#if os(macOS)`: the window, menu commands and Settings scene in `OrbitApp.swift`, `ChromeActions.swift` (AppleScript and process launch), screen capture and `LocalVision.swift`. iOS replaces Chrome and screen with the files in `iOS/`.
- Tool declarations, model-field allowlists and contract replays are the same Swift on both platforms, so `check-tool-parity.py` and the Swift checks cover iOS.
- Rejected: a separate iOS codebase (doubles parity work), Mac Catalyst as the product (the Mac app is already native), React Native or Flutter (a fifth stack; none of the Live, Foundation Models or Vision code carries over).

### Model calls on iOS

| Request | On iOS |
| --- | --- |
| Live voice and typed input | Same as macOS. `AVAudioSession` `.playAndRecord` / `.voiceChat` with Bluetooth and speaker (`OrbitAudioSession.swift`) |
| Fixed account prompts | Cloud TTS with the system-voice fallback |
| Name and email dictation | `SFSpeechRecognizer`, `requiresOnDeviceRecognition = true`; unavailable without on-device support |
| "Hey Orbit" | Not available: iOS has no always-listening microphone for apps. Replacement is D-iOS5 |
| Screen awareness | Refused (D-iOS4). iOS captures other apps only through a ReplayKit broadcast extension, a separate memory-capped process. The tool, the menu and typed screen requests show "Screen awareness isn't available on iPhone or iPad yet." No cloud fallback |
| Hybrid tasks, memory learning, offline reminder capture | Apple Foundation Models on iOS 26+ with Apple Intelligence; otherwise the per-device cloud setting decides |
| App Check | App Attest on devices; debug provider on the simulator and debug builds (`FirebaseDebug.plist`, written by `scripts/configure-firebase.py ios`) |

### Backend and Firebase

- The simulator reaches `http://127.0.0.1:8000`. A phone needs the Mac's LAN address (`ORBIT_IOS_BACKEND`); `shared/config/service.json` has an `ios` entry. ATS allows local networking only.
- Firebase app `1:270482381937:ios:4fb4ae85113d8c19788fd0` (`com.orbit.ios`, listed in `shared/config/apps.json`), separate from the Mac's `com.orbit.macos`. `python3 scripts/configure-firebase.py ios` registers a debug App Check token without displaying it and keeps an existing `GoogleService-Info.plist`.
- Device signing for a real iPhone needs an Apple developer team (`ORBIT_IOS_TEAM`).

### Decisions

- **D-iOS1 Code sharing:** one Swift codebase with a generated Xcode target. Accepted.
- **D-iOS2 Minimum iOS:** iOS 17; Foundation Models features need iOS 26 and say so. Accepted.
- **D-iOS3 Background conversation:** `UIBackgroundModes: audio` is declared, but voice still stops when the app goes to the background (`scenePhase == .background`). Continuing a live conversation with the screen locked, like Android's foreground service, is not built.
- **D-iOS4 Screen awareness:** refused in the first release. A broadcast extension with on-device Vision OCR and Foundation Models is a possible later project.
- **D-iOS5 Wake word replacement:** an App Shortcut "Talk to Orbit" for Siri and the Action button. Accepted, not built.
- **D-iOS6 Project generation:** XcodeGen; the `.xcodeproj` is generated and gitignored. Rejected: Tuist, a committed project.

### Verification (24 Nov 2026)

- Xcode 27.2 simulator build through `run-ios.sh`; the full regression (`--all`) passes, including the `ios` suite.
- Simulator run on iPhone 18 Pro against the local backend: sign-in restore, typed Live conversation, reminders with a real notification banner, chart and checklist cards, card controls, Orbit browser, memory save and learning, device list and a note sent to the Mac, the Notion, GitHub, Google and workflow panels, Chrome and screen refusals, and the microphone permission reaching LISTENING. Spoken input, Google with a real OAuth client, iPad and a physical iPhone were not tested.

## 14. Revision of D1: Gemini Nano on Android (25 Nov 2026)

Firebase AI Logic now runs Gemini Nano on Android (`firebase-ai-ondevice` 16.0.0-beta08 with `firebase-ai` 18.2.0, the ML Kit Prompt API on AICore), with the same `InferenceMode` values as web.

- **Screen awareness (local only):** `NanoVision.kt` sends one frame (scaled to 1024 px) and the question with `ONLY_ON_DEVICE`, and rejects any answer whose `inferenceSource` isn't `ON_DEVICE`. Phones without Gemini Nano keep LiteRT-LM with FastVLM-0.5B. If Gemini Nano fails during a session, the frame goes to FastVLM when it's installed; never to a cloud model. `check-screen-boundary.py` lists `NanoVision.kt` as a screen file and allows exactly one `OnDeviceConfig`, in that mode.
- **Hybrid tasks:** `HybridTask` routes "local" when `GeminiNano.ready` and the input fits `localChars`, using `PREFER_ON_DEVICE` when the per-device cloud setting allows it and `ONLY_ON_DEVICE` when it doesn't, like web. Results are labelled from `inferenceSource`. Without Gemini Nano, the existing cloud path (setting on) or refusal (setting off) applies.
- **Status and download:** `GeminiNano.kt` holds only availability (`checkStatus`), the AICore download (a user button in Settings or the screen panel) and warm-up; it never sees a prompt.
- **Limits:** foreground only, about 4,000 tokens per request, English and Korean validated, AICore quotas (`BUSY`). Offline reminder capture stays web, macOS and iOS for now.
- **Verification:** builds and JVM tests (routing vectors, modes, status labels) pass. The S23 FE path (`UNAVAILABLE` → FastVLM and cloud) is unchanged. Not yet run on a phone with Gemini Nano.

