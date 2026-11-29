# Prefer-on-device features

1. [Documentation index](../README.md)

Short Orbit tasks prefer a ready device model and use Gemini in the cloud only when the per-device setting allows it. Results show **On this device** or **In the cloud**. The configuration is [`shared/config/hybrid-tasks.json`](../../shared/config/hybrid-tasks.json); the [Kiro spec](../../.kiro/specs/hybrid-inference/) records requirements and acceptance tasks.

| Feature | Entry point | Web | Android | macOS and iOS |
| --- | --- | --- | --- | --- |
| Memory learning | Learn from conversations enabled | Nano, else permitted cloud | Nano, else permitted cloud | Apple, else permitted cloud |
| Summarize | Mail thread and Chat cards | Nano, else permitted cloud | Nano, else permitted cloud | Apple, else permitted cloud |
| Shorter / Friendlier | Email and Chat draft reviews | Nano, else permitted cloud | Nano, else permitted cloud | Apple, else permitted cloud |
| Continue-card title | Conversation continuation card | Nano, else permitted cloud | Nano, else permitted cloud | Apple, else permitted cloud |
| Suggest a name | Workflow draft card | Nano, else permitted cloud | Nano, else permitted cloud | Apple, else permitted cloud |
| Offline reminder capture | Typed reminder when Live cannot connect | Nano only | Unavailable | Apple only |

Live conversation uses cloud inference. Screen awareness follows its own [local-only path](screen-awareness.md) and cannot use this runner.

## How a task decides where to run

1. A ready local model and input within `localChars` select local inference. Routing does not start a download.
2. If local inference is unavailable or the input exceeds budget, the task uses its cloud model only when **Settings → Privacy → Use the cloud when this device can't run it** is enabled (default on).
3. With fallback disabled, unavailable local inference fails without sending the input. A local-only task has no cloud model regardless of this setting.
4. The runner validates the result. Memory learning permits one cloud retry for invalid local output when fallback is enabled; other invalid outputs fail.

Web and Android use Firebase AI Logic `PREFER_ON_DEVICE` for eligible local routes with fallback enabled, `ONLY_ON_DEVICE` when fallback is disabled, and a cloud route for over-budget input. Their result source uses `inferenceSource` when present. Without a source report, only `ONLY_ON_DEVICE` is labelled local and other modes are labelled cloud. Apple clients use Foundation Models directly and Firebase AI Logic for cloud calls, recording the branch that produced the result. Guided generation supplies structured JSON for Apple tasks.

## Feature data

- **Learning:** the user's own conversation turns. The server checks facts against those words and records `source.inference`; Settings labels learned facts by inference location.
- **Summaries:** messages already held by the selected card, framed as untrusted data. Summaries stay on that card and are neither sent to Live nor stored or synced.
- **Rewrites:** the draft body. The result prepares a fresh review with its own operation ID and digest and cancels the superseded proposal. Sending still requires user approval under the [confirmation rules](confirmations.md).
- **Continue title:** up to 12 recent turns from the account-owned `GET /api/conversations/{id}/peek`; peeking does not take the conversation lease.
- **Workflow name:** step descriptions and metadata. The user can edit the suggested name and description before saving.
- **Offline reminder:** typed text and device-local time, sent only to the local model. Validation produces a draft; **Save** queues a reminder operation. The UI reports pending sync until the outbox is acknowledged.

## Platform requirements

- **Web:** desktop Chrome with Gemini Nano and the Prompt API available. Localhost development uses Chrome's setup flags; a deployed origin needs the relevant browser enablement. An origin without the API takes the permitted cloud path. See [web screen setup](screen-awareness.md#web-on-the-mac).
- **Android:** `firebase-ai-ondevice` 16.0.0-beta08 and a supported AICore device. `GeminiNano.kt` checks availability and offers a user-started download. Inference needs foreground execution. Unsupported phones use permitted cloud inference or report local unavailability. Offline reminder parsing is not enabled on Android.
- **Apple:** macOS/iOS 26+ with Apple Intelligence and a ready system model. Earlier supported OS versions use permitted cloud inference for eligible tasks; offline capture requires the local model.
- **Budgets:** learning and summaries accept up to 9,000 characters locally; rewrites up to 6,000; offline reminders up to 500. Other limits are in the shared task configuration. Model context limits still apply within these budgets.

## Checks and acceptance

| Check | Coverage |
| --- | --- |
| `npm run test:hybrid` | Real Firebase SDK with fake Prompt API/cloud boundaries: routes, labels, budgets, fallback refusal, validation, offline capture and rewrite reviews |
| `scripts/check-hybrid.swift` | Shared routing vectors and validation in Swift, used by both Apple clients |
| `scripts/check-hybrid-local.swift` | Real Apple Foundation Models with synthetic learning and summary inputs |
| `HybridTaskTest.kt` | Android routing vectors, Nano availability/mode decisions and offline-reminder refusal |
| `backend/tests/test_memory.py` | Source metadata, evidence guards and owner-only peek |
| `scripts/check-screen-boundary.py`, `test:screen-canary` | Screen isolation and exclusion of local summary content from Live/memory |

Real Nano in Chrome and on supported Android hardware, broader local-task quality, real cloud fallback and physical iOS acceptance remain pending. The [implementation guide](../implementation.md#firebase-ai-logic) links the implementation evidence.
