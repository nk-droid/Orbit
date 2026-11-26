---
inclusion: always
---
# Cross-platform contracts

Web, Android, macOS and iOS are four client targets with three implementation languages. Apple targets share Swift sources. A feature requires matching backend contracts and documented platform gaps.

## Tool schemas

- The tool's name, description, instruction, operations, enums and limits live once in `shared/config/<feature>.json`. Clients read them: web imports them, Android bakes them into `BuildConfig`, Apple launchers copy them through `scripts/apple-resources.sh`. Rebuild native apps after changing them.
- Parameter schemas are hand-written in three places and must match field for field: `frontends/web/src/lib/firebase.ts`, `VoiceViewModel.kt`, and the Swift tool declaration (for example `BrowseTool` in `BrowserSessionStore.swift`). Same names, types, enums, and required versus optional fields. Change all three in one change.
- Each client keeps an explicit allowlist of model fields (`MODEL_FIELDS` / `modelFields`). Unknown fields and unknown operations are refused **before** any network call. The backend also refuses them (`extra="forbid"`, `Literal` operations).
- Each new tool needs: the shared config, the three declarations, a dispatch branch in each client's tool-call loop, and docs.

## Approval behaviour

- The model can only **prepare**. Approve, reject, grant, allow, confirm, save, choose and private values exist only as card controls, the user's own answers, and backend routes the model can't call. No tool has an approve-like operation or field.
- Every review the assistant asked about can be approved or rejected by the user's own short yes or no, spoken or typed (`docs/features/confirmations.md`): Google writes, GitHub, Notion, Orbit browser actions, dialogs and screenshots, task plans, workflow draft saves, memory suggestions and screen access. The client matches it against the user's speech transcript or typed message only (never model output or tool arguments), with the shared rule in `notion-intents.json` `voiceApproval`, the prompts and card phrases in `shared/config/confirmations.json`, and the vectors in `shared/fixtures/voice-approval.json`, and sends the approval itself with its digest (`via: card | voice | typed`, recorded by the backend). The answer decides the reviews of the assistant's latest turn (the approval group, `docs/features/parallel-tools.md`); with only older reviews pending it asks which one. Exceptions: a GitHub change that needs `owner/name` is approved only by that name typed in the message box; a Gmail send is decided by a yes only when it is the only review in its group (its prompt reads the recipients back). Still card-only: OS permission dialogs, passwords and private workflow values, workflow choose/collect/ask steps, the 10-minute browser grant, and device commands on another device. **Approve all** on the Pending changes card skips changes that need their own confirmation.
- Approval requests carry the digest the card displayed. The backend checks it, runs the action once even if several devices approve together, and returns `review_changed` (or the feature's equivalent) when what was reviewed changed.
- Card wording and buttons match across clients: same labels (for example Approve/Reject, Accept/Dismiss), same warnings, same order of information. Cards that need the user are never auto-closed or evicted.
- Pending approvals are visible and actionable from every signed-in device of the account.

## Parallel tool calls

- `shared/config/parallel.json` classifies every model tool as `parallel` or `ordered` (missing means ordered). Only a tool whose operations all read or return a review may be `parallel`; `check-tool-parity.py` enforces it and requires the shared multi-item instruction.
- Each client runs a turn's calls through its tool scheduler (`tool-scheduler.ts`, `ToolScheduler.kt`, `ToolScheduler.swift`): ordered calls in request order, parallel calls at most `clientCalls` at a time, responses in request order, late results dropped. `shared/fixtures/tool-scheduler.json` is replayed on all three.
- The backend caps calls per provider, account and connection (`orbit/limiter.py`) and retries only reads, once, when the provider gives a short wait.

## Idempotency and retries

- Retryable operations carry an `operationId` (UUID), while task commands use `commandId`; administrative routes follow their documented contract. Retries reuse it. The backend returns the original response for the same ID and body, and `operation_reused` (409) for the same ID with a different body.
- Offline outboxes (reminders, tasks) persist the operation ID and revision with the command and replay in order once the server is reachable.
- Uncertain outcomes become `unknown` and are never retried automatically, on any client.
- Clients drop late responses after sign-out or an account switch (generation or owner checks), so one account's result never shows under another.

## Shared fixtures

- `shared/fixtures/` holds the contract every client replays. Main contracts:

| Fixture | Generated by | Replayed by |
| --- | --- | --- |
| `browser-automation-contract.json` | `ORBIT_UPDATE_FIXTURES=1 pytest tests/test_browser_contract.py` | `test:browser-session`, `BrowserSessionContractTest.kt`, `check-browser-session.swift` |
| `workflow-contract.json` | `tests/test_workflow_contract.py` | `test:workflows`, `WorkflowContractTest.kt`, `check-workflows.swift` |
| `google-contract.json` | `tests/test_google_contract.py` | `test:google`, `GoogleContractTest.kt`, `check-google.swift` |
| `memory-contract.json` | `tests/test_memory_contract.py` | `test:memory`, `MemoryContractTest.kt`, `check-memory.swift` |
| `task-contract.json` | `tests/test_task_contract.py` | `test:tasks`, `TaskContractTest.kt`, `check-tasks.swift` |
| `notion-contract.json` | `tests/test_notion_contract.py` | `test:notion`, `NotionContractTest.kt`, `check-notion.swift` |
| `github-contract.json` | `tests/test_github_contract.py` | `test:github`, `GitHubContractTest.kt`, `check-github.swift` |
| `file-preview-contract.json` | `ORBIT_UPDATE_FIXTURES=1 pytest tests/test_file_previews.py` | `test:file-preview`, `FilePreviewContractTest.kt`, `check-google.swift` |
| `rich-text.json` | `tests/test_richtext.py` | `test:rich-text`, `RichTextTest.kt`, `check-rich-text.swift` |
| `rich-text-light.json` | the web parser (`ORBIT_UPDATE_FIXTURES=1 npm run test:rich-text`), reviewed by hand | `test:rich-text`, `RichTextTest.kt`, `check-rich-text.swift` |
| `local-chrome-contract.json` | `ORBIT_UPDATE_FIXTURES=1 pytest tests/test_local_chrome.py` | `test:browser` (web only: native clients open Chrome themselves) |
| `voice-controls.json` (buttons and settings named by voice or typing) | hand-maintained vectors | `test:voice-controls`, `VoiceControlsTest.kt`, `check-voice-controls.swift` |
| `tool-scheduler.json`, `voice-approval.json` (`group`) | hand-maintained vectors | `test:tool-scheduler`, `ToolSchedulerTest.kt`, `check-tool-scheduler.swift` |
| `card-deck.json`, `card-layout.json` | `scripts/generate-card-*-fixture.py` | card checks on all clients |
| `setup.json`, `screen-consent.json`, `charts.json`, `timezones.json`, `browser-requests.json` | hand-maintained vectors | the matching check on each client |

- Contract fixtures are recorded from the real backend routes, never written by hand. After an intended API change, regenerate the fixture and update web, Kotlin and shared Swift replays in the same change.
- A fixture change that only one client's test reads is incomplete. Each new step gets an assertion on web, Android and macOS.
- A new feature with a backend API gets a contract fixture, a backend test that writes it, and one replay per client.

## Before finishing a change

- Run `python3 scripts/regression.py` (affected suites) and make sure it passes. Use `--all` when shared config or fixtures changed.
- `python3 scripts/check-tool-parity.py` (also the `tool-contract-parity` hook and the `contracts` suite) compares the three declarations and the model-field allowlists. If it can't resolve a new name or enum expression, add the mapping in the script; don't bypass it.
- Build the affected native targets: `./gradlew testDebugUnitTest assembleDebug` and `swift build` (plus the Swift check for the feature). The iOS client shares the macOS Swift code, so `./scripts/check-ios-compile.sh` must also pass after any change under `frontends/macos/Orbit/` (the `ios` suite runs it); a feature iOS can't support refuses on iOS with a clear message and is listed in `docs/platforms/ios/README.md`.
- If a client can't support something (for example Chrome actions on web), document the difference and make that client refuse cleanly with a clear message. Don't silently drop the behaviour.
