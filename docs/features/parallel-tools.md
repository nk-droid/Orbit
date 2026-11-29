# Parallel tool calls and approval groups

Spec: `.kiro/specs/parallel-tools/`. Config: `shared/config/parallel.json`.

One instruction can cover up to 10 items in any integration: "read my recent Notion pages", "open these three PRs", "comment 'shipped' on A, B and C". Gemini Live can send independent calls as one batch. Orbit runs them in parallel within each provider's limit, keeps order-dependent calls in order, and lets the user decide the prepared changes together.

## Which calls run in parallel

`parallel.json` `tools` marks every model tool `parallel` or `ordered`. A tool that isn't listed runs ordered.

| Class | Tools | Why |
| --- | --- | --- |
| parallel | `notion`, `github`, `google_workspace`, `google_maps` | Every operation reads, or prepares a review that only the user can approve |
| ordered | reminders, tasks, cards, setup, memory, workflows, device commands, Chrome, screen awareness, `browse_web`, `orbit_settings` | They change local or shared state that a later call may assume |

`scripts/check-tool-parity.py` fails if a declared tool is missing from the file, if a parallel tool has an operation outside the reviewed set, or if a parallel tool's instruction lacks the shared multi-item rule (`parallel.json` `instruction`).

## Clients: the tool scheduler

Web `lib/tool-scheduler.ts`, Android `ToolScheduler.kt`, Apple `Features/Voice/ToolScheduler.swift` (shared by macOS and iOS). For each `toolCall` message:

1. Ordered calls run one after another in request order.
2. Parallel calls run alongside them, at most `clientCalls` (4) at a time.
3. Responses go back together, in request order.
4. One failed or cancelled call doesn't stop the others. If the account changes or the session stops mid-batch, every result is dropped.
5. Post-call effects (workflow recording, card labels, browser screenshots, reminder cards) run after the batch, in request order.

When a turn has more than `batchReads` (3) parallel calls to one tool, the model's copy of each result has long text cut to that tool's `batchChars` (3,000 characters). The cards keep what the backend returned.

Platform differences:
- **Apple:** a call cancelled before it runs gets no response. Web answers it with "Action cancelled.". The lanes are main-actor tasks rather than a `TaskGroup`, because the toolchain rejects main-actor task-group children.
- **Android:** the Live SDK has no tool-call cancellation event, so cancellation means coroutine cancellation.

## Backend: per-provider limits

`backend/src/orbit/limiter.py` keeps one slot pool per (provider, Orbit account, connection). Every outgoing call takes a slot: tool calls, review previews, approval re-reads and token refreshes. Approved changes also take an `approvedRuns` slot.

| Provider | In flight | Approved runs at once | Max retry wait |
| --- | --- | --- | --- |
| Notion | 3 | 3 | 10 s |
| GitHub | 3 | 1 | 10 s |
| Google Workspace | 4 | 2 | 10 s |
| Google Maps | 4 per account, plus the existing process-wide cap | – | 5 s |

A read that gets `rate_limited` with a wait hint of at most the max wait (`Retry-After`, `x-ratelimit-reset`, Notion's `retry_after_seconds`) is retried once. Without a hint it isn't retried. Approved changes are never retried; they keep their `unknown` handling. A Google change that waits on the user's confirmation holds only the approved-run slot, so it doesn't block reads.

The limiter is in-process asyncio (decision D1). Each MCP call still opens its own session (D4).

## Reading many items

The model sends one read call per item in the same turn. Notion also has `intent=pages` (1–10 page IDs or URLs): one ordinary page read per ID, run in parallel through the limiter. The response has one `notion_pages` card item per page, with up to 3,000 characters each. A page that fails carries its code without hiding the others, and more than 10 IDs are refused before any Notion call. Each page read is its own action, so the 24-hour purge and the shared-location guard apply per page.

Notion list results (search, recent, query) carry an `id` taken from the notion.so URL when Notion leaves it out, so the model can open what it listed.

## Approval groups

Web `lib/approval-group.ts`, Android `ApprovalGroup.kt`, macOS `Features/Voice/ApprovalGroup.swift`. Vectors: `shared/fixtures/voice-approval.json` `group`.

- **Membership.** The reviews prepared in one model turn, from any integration, form a group of at most 10. The user's next own words seal it, and a later review starts a new group.
- **Pending changes card.** A group of two or more gets a **Pending changes** card listing every change. It has **Approve all**, which covers the changes a tap can approve, and **Reject all**. Each change keeps its own card and buttons. The card needs the user, so it's never evicted or closed by the assistant.
- **Changes Approve all leaves out.** GitHub high-tier changes (typed `owner/name`), Gmail sends (10 s undo) and Google changes waiting on a confirmation stay on their own cards, marked "Needs its own confirmation".
- **Spoken or typed answer.** A yes or no decides every pending member of the group, from any integration, except a GitHub change that needs its `owner/name` typed and a Gmail send in a group of two or more (see [confirmations](confirmations.md)). It follows the same `voiceApproval` rule: the user's own short whole-phrase answer, where a no wins. With nothing pending in the current group but an older review still waiting, Orbit asks which one.
- **The question.** The last review in a batch carries `groupPrompt`, for example "3 changes are ready: …. Should I go ahead with all 3? Say yes or no.". The other members' results tell the model to ask it once.
- **How each change runs.** Each member is approved with its own digest, `operationId` and `via`. A member whose target changed gets `review_changed` and fails alone.

## Guards checked again at approval

A shared write prepared in the same turn as a private read can reach the backend first. The Notion shared-location guard and the GitHub private-to-public guard therefore also run at approval time. If the tier would now be higher, approval returns `review_changed` and nothing runs.

## Verification

- `backend/tests/test_parallel.py` covers:
  - limiter caps and connection isolation;
  - the bounded retry;
  - a Hypothesis property over random batches;
  - Notion `pages`: 10 pages at 300 ms in under 1.5 s with at most 3 in flight;
  - GitHub, Google and Maps caps;
  - approved runs that never overlap on GitHub;
  - the approval-time guards;
  - group approvals that run once even when two devices approve together.
- Contracts:
  - `notion-contract.json` gains `pages`, a group of three approved by voice, and list IDs.
  - `github-contract.json` gains parallel issue reads and a group of two.
- Clients:
  - `shared/fixtures/tool-scheduler.json` is replayed by `npm run test:tool-scheduler`, `ToolSchedulerTest.kt` and `scripts/check-tool-scheduler.swift`.
  - The group vectors are replayed by the same three.
  - The Notion and GitHub contract replays (`test:notion`, `test:github`, `NotionContractTest.kt`, `GitHubContractTest.kt`, `check-notion.swift`, `check-github.swift`) cover the new steps.
- Not yet covered: a live check against real Notion and GitHub, which needs the user's workspace and GitHub App. The Google contract wasn't extended, because Google responses didn't change shape.
