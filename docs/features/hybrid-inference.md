# Prefer-on-device features

[Documentation index](../README.md)

Some short Orbit tasks run on your device's own model when it has one, and use Gemini in the cloud when it doesn't. Every result says where it ran: **On this device** or **In the cloud**. Spec: `.kiro/specs/hybrid-inference/`.

| Feature | Where you find it | Web | macOS | Android |
| --- | --- | --- | --- | --- |
| Memory learning | Automatic, with **Learn from conversations** on | Gemini Nano in desktop Chrome, else cloud | Apple's on-device model, else cloud | Cloud |
| Summarize | Mail thread and Chat messages cards | Nano, else cloud | Apple, else cloud | Cloud |
| Shorter / Friendlier | Email and Chat drafts waiting for review | Nano, else cloud | Apple, else cloud | Cloud |
| Continue-card title | "Continue the conversation?" card | Nano, else cloud | Apple, else cloud | Cloud |
| Suggest a name | Saved-workflow draft card | Nano, else cloud | Apple, else cloud | Cloud |
| Offline reminder capture | Typing a reminder while Orbit can't connect | Nano only | Apple only | Not available |

Not included, ever: screen awareness, which stays on the device with no cloud fallback, and the Live conversation, which always runs in the cloud.

## How a task decides where to run

1. If the device's model is ready now and the input is within the task's budget (`localChars` in `shared/config/hybrid-tasks.json`), it runs on the device. Nothing is downloaded to make it ready.
2. Otherwise, if **Settings → Privacy → Use the cloud when this device can't run it** is on (the default), it runs on the task's cloud model through Firebase AI Logic with App Check.
3. Otherwise it doesn't run, and nothing is sent.

On web, Firebase AI Logic's `PREFER_ON_DEVICE` mode also falls back to the cloud if Nano fails mid-request; `ONLY_ON_DEVICE` is used when the setting is off. On macOS, Orbit does the same itself, because the pinned `firebase-ios-sdk` 13.2.0 has no hybrid model. Apple's model uses guided generation for JSON tasks: without it, its free-text JSON wasn't usable in testing.

Memory learning retries once in the cloud if the device's answer isn't valid JSON (and the setting allows it). Other tasks fail instead of using a bad answer.

## What each feature sends

- **Memory learning:** only what you said, as before. The server checks every fact against your own words the same way whichever model produced it, and records where it was learned ("Learned on this device" in Settings → Memory).
- **Summarize:** the card's messages, framed as untrusted data. The summary appears on the card only; it isn't sent to the conversation, stored or synced.
- **Shorter / Friendlier:** the draft's text. The rewrite becomes a **new** review (new operation ID and digest) and the old review is cancelled. You still press Send or Post. The assistant can't ask for a rewrite.
- **Continue-card title:** the last 12 turns of the conversation you're offered (`GET /api/conversations/{id}/peek`, your own account only, no lease taken).
- **Suggest a name:** the draft's step descriptions, which are already metadata only. You edit the name and description before using them.
- **Offline reminder capture:** what you typed and the device's local time, to the device's model only. The reminder is checked with the usual reminder rules, shown as a draft, and queued in the outbox when you tap **Save**. It says "will sync when Orbit reconnects" until it does.

## Limits

- **Web:** Gemini Nano needs desktop Chrome with the Prompt API available. A deployed site would also need Chrome's [Prompt API origin trial](https://developer.chrome.com/origintrials/#/view_trial/2533837740349325313); without it, everything falls back to the cloud. Localhost works with the Chrome flag (see [screen awareness setup](screen-awareness.md)).
- **macOS:** Apple's model needs macOS 26 with Apple Intelligence on, and about 4,096 tokens per request.
- **Android:** Gemini Nano through Firebase AI Logic (`firebase-ai-ondevice`, the ML Kit Prompt API on AICore) on phones Google supports, for example the Galaxy S25 and Pixel 9 and newer. Settings → Privacy shows the on-device model and offers **Download Gemini Nano** when AICore can fetch it. Requests use `PREFER_ON_DEVICE` when the cloud is allowed and `ONLY_ON_DEVICE` when it isn't, and the result is labelled from `inferenceSource`. Phones AICore doesn't support (the S23 FE reports `UNAVAILABLE`) run these tasks in the cloud and say so; with the setting off, they don't run. Gemini Nano needs Orbit in the foreground and handles about 4,000 tokens per request, so long input goes to the cloud (`localChars`).
- Long conversations (over about 9,000 characters of your words) are learned in the cloud.

## Checks

| Check | What it proves |
| --- | --- |
| `npm run test:hybrid` | Real Firebase SDK on-device and cloud paths with a fake Prompt API: routing, source labels, no local attempt over budget, nothing sent with the setting off, one retry for learning, local-only offline capture, rewrites as new reviews |
| `scripts/check-hybrid.swift` | The same routing vectors and rules on macOS |
| `scripts/check-hybrid-local.swift` (real) | Apple's model returns valid learning JSON quoting the user and a usable summary (about 6 s and 2 s on the M5 MacBook Air) |
| `HybridTaskTest.kt` | The same routing on Android, which never routes locally |
| `backend/tests/test_memory.py` | Learned facts record their source and get identical checks for every source; peek is owner-only and takes no lease |
| `scripts/check-screen-boundary.py` | Screen code can't use the runner or any mode other than `ONLY_ON_DEVICE` |

Not verified here: Gemini Nano itself in Chrome (the web check uses a fake Prompt API) and the cloud fallback against real Gemini.
