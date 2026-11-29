# Implementation plan: parallel tool calls and group approval

Status: Implemented in backend, web, Kotlin and shared Swift; live-provider batch acceptance remains open. See [feature guide](../../../docs/features/parallel-tools.md).

Ordering rule: every task depends only on earlier tasks. Shared config and the backend come first, then web end to end, then Android and macOS with the same behaviour.

**Implementation decisions:** D1–D6 in `design.md` §8. The implementation uses the choices:
- an in-process asyncio limiter;
- the default limits in design §4.1;
- one yes or no for the voice-approvable members of a group;
- a fresh MCP session per call;
- the ordered tools stay ordered;
- only Notion gets a batch intent (`pages`).

## Phase 1: Shared config and backend

- [x] 1. Shared configuration
  - Add `shared/config/parallel.json` (design §4.1).
  - Add `batchChars: 3000` to the limits of Notion, GitHub, Google Workspace and Maps.
  - Add `pages` to `notion-intents.json`. Add the group card labels (Pending changes, Approve all, Reject all, Needs its own confirmation) and the `groupPrompt` wording.
  - Append the shared multi-item rule to every `parallel` tool's instruction; remove Notion's "and stop" and "offer the card instead" lines.
  - Bundle `parallel.json` on Android (`BuildConfig`) and macOS (`scripts/run-macos.sh`).
  - _Requirements: 1.1, 1.2, 4.2, 4.3, 5.2, 5.5, 6.1, 6.2_
- [x] 2. Parity check
  - In `scripts/check-tool-parity.py`, check that every declared tool appears in `parallel.json`, that each `parallel` tool has only read-tier or review-returning operations, and that each `parallel` instruction has the shared rule.
  - _Requirements: 1.3, 1.4_
- [x] 3. Limiter (`backend/src/orbit/limiter.py`)
  - `slot(provider, uid, connection, kind="call" | "approved")` is an async context manager over semaphores sized from `parallel.json`.
  - `call_with_retry(...)` retries a read once on `rate_limited` with a hint of at most `maxWaitSeconds`. It never retries approved changes.
  - Wire it into the Notion, GitHub and Workspace transports (calls, previews, approval re-reads, token refresh) and the Maps client.
  - Add `retryAfterSeconds` to each transport's `rate_limited` error.
  - Make the Notion and GitHub shared-location guards also check at approval time.
  - _Requirements: 3.1–3.4, 5.8_
- [x] 4. Batch budget, list ids and Notion `pages`
  - Cut long result fields in the client model-response copy when a batch exceeds `batchReads`, using `batchChars`; cards retain the backend result. No backend batch-budget field is used.
  - Derive Notion list `id`s from URLs.
  - Audit the GitHub and Google list shapes and add any missing ids.
  - Add the Notion `pages` intent (one read action per page through the limiter; refuse more than 10 before any call).
  - _Requirements: 4.1–4.4_
- [x] 5. Backend tests
  - `test_limiter.py`:
    - the timing bound and in-flight cap;
    - a single retry with a hint and none without;
    - approved changes not retried;
    - GitHub approved runs never overlap;
    - a Hypothesis property over random batches.
  - One slowed-fake timing test per integration gateway (Notion, GitHub, Workspace, Maps).
  - Tests for `budget: batch`, list ids, `pages` (3 pages with one missing; 11 refused), and the approval-time guard.
  - Extend `test_notion_contract.py`, `test_github_contract.py` and `test_google_contract.py` with parallel-read and group-approval steps, and regenerate the fixtures.
  - _Requirements: 3.5, 4.1–4.4, 5.6, 5.8, 7.3, 7.4_

## Phase 2: Web

- [x] 6. Tool scheduler (`frontends/web/src/lib/tool-scheduler.ts`, `live-voice.ts`)
  - Add `runBatch`: an ordered lane, a parallel lane capped at `clientCalls`, responses in request order, per-call cancellation and duplicate checks, and the generation check before each start and before sending.
  - Move the post-call hooks after the batch, in request order.
  - Send `budget: "batch"` when a turn has more than 3 parallel reads to one tool.
  - _Requirements: 2.1–2.6, 4.2_
- [x] 7. Approval groups (`lib/approval-group.ts`, `lib/voice-approval.ts`, `lib/notion.ts`, `app/PendingChangesCard.tsx`)
  - The group store collects `review_required` results from every integration within one turn (max 10) and resets on the user's next speech boundary or typed message.
  - The last review result carries `groupPrompt`.
  - Approve all and Reject all go through the scheduler; high-tier members are excluded.
  - A spoken or typed yes or no decides only the voice-approvable members.
  - Notion's single `asked` review moves into the group store.
  - _Requirements: 5.1–5.7_
- [x] 8. Web checks
  - Add `scripts/check-tool-scheduler.mjs`, replaying `shared/fixtures/tool-scheduler.json` (write the vectors here).
  - Add the group vectors in `voice-approval.json` to `check-notion.mjs`, and new contract steps to `check-notion.mjs`, `check-github.mjs` and `check-google.mjs`.
  - Add `test:tool-scheduler` to `package.json` and register it in `scripts/regression.py`.
  - Run `npm run build` and every `test:*` script.
  - _Requirements: 7.1–7.3_

## Phase 3: Native parity

- [x] 9. Android
  - Add `ToolScheduler.kt` (coroutines and `Semaphore`) and use it in `VoiceViewModel.kt`.
  - Add `ApprovalGroup.kt` and a Pending changes card; move Notion's `asked` into it.
  - Add the `pages` intent to the Notion declaration.
  - Add `ToolSchedulerTest.kt`, the group vectors, and the new steps in the Notion, GitHub and Google contract tests.
  - Run `./gradlew testDebugUnitTest assembleDebug`.
  - _Requirements: 2.1–2.6, 4.2, 5.1–5.7, 7.1–7.3_
- [x] 10. macOS
  - Add `ToolScheduler.swift` (a `TaskGroup` with a cap) and use it in `VoiceSession.swift`.
  - Add `ApprovalGroup.swift` and `PendingChangesCardView.swift`; move Notion's `asked` into it.
  - Add the `pages` intent to the Notion declaration.
  - Add `scripts/check-tool-scheduler.swift`, the group vectors, and the new steps in `check-notion.swift`, `check-github.swift` and `check-google.swift`.
  - Run `swift build` and `./scripts/run-macos.sh --build-only`.
  - _Requirements: 2.1–2.6, 4.2, 5.1–5.7, 7.1–7.3_

## Phase 4: Docs and acceptance

- [x] 11. Docs and steering
  - Add `docs/features/parallel-tools.md` (classes, limits, scheduler, groups).
  - Update the Notion, GitHub and Google integration docs and `docs/features/task-cards.md` (Pending changes card).
  - Update steering: `cross-platform-contracts.md` (the `parallel.json` classification, the scheduler fixture and the group approval rules) and the `product.md` lines.
- [ ] 12. Regression and live check (regression done; the live Notion and GitHub check is still open)
  - Run `python3 scripts/check-tool-parity.py` and `python3 scripts/regression.py --all`.
  - With real accounts where configured:
    - Notion "read my recent pages": `notion_actions` shows one `notion-fetch` per page, created within about a second, all finished within a few seconds;
    - Notion "comment 'test' on these three pages" with one spoken yes: three succeeded actions with `approvedVia: voice`;
    - GitHub "show me these three issues": three reads overlapping in time (needs the user's GitHub App).

    Record the timings in `docs/features/parallel-tools.md`.
  - _Requirements: all_

## Phase iOS (Requirement 8)

- [x] 13. iOS tool parity check (`ios_findings`)
  - _Requirements: 8.1, 8.2_
