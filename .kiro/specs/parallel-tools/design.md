# Design: parallel tool calls and group approval

Status: implemented (web, Android, macOS, backend). Implementation notes in §9.
Workflow: design-first. `requirements.md` and `tasks.md` are derived from this document.
Builds on `.kiro/specs/notion-integration` (§15 voice approval) and `.kiro/specs/github-integration`. Replaces the Notion-only draft `notion-parallel`.

## 1. Goal

One instruction can cover several items in any integration, and Orbit finishes it in one go:

- **read many:** "Read my recent Notion pages", "Open the last five emails from Sam", "What's the CI status on these three PRs?", "Weather in Paris, Rome and Berlin";
- **change many:** "Comment 'shipped' on A, B and C", "Draft replies to these three emails", "Label these four issues bug";
- **approve once:** the user sees one group card, or for integrations that accept a spoken answer, hears one question and answers once.

Up to 10 items per instruction. Orbit runs independent calls in parallel, within each provider's rate limit, and keeps the calls that depend on order in order.

The mechanism is generic: one client scheduler, one backend limiter and one approval group, shared by every tool. Each tool only declares whether its calls may run in parallel and what its provider's limits are.

## 2. Current state (verified 22 Nov 2026)

Evidence from the user's local database (`backend/.data/orbit.sqlite3`, `notion_actions`, metadata only) and the live Notion server (`.cache/notion_diag.py`, read-only):

| Observation | Source |
| --- | --- |
| "Read all my pages" (18:28) ran one `notion-list-recent-pages` call and **no `notion-fetch`**: the model never opened a page | `notion_actions` |
| Three `notion-create-pages` reviews arrived **in the same second**: Gemini Live already sends independent calls as one batch | `notion_actions.created_at` |
| They finished 18.8 s, 45.3 s and 57.4 s after creation, one after another | `updated_at - created_at` |
| Notion list results carry `type`, `url` and `title` but **no `id`**, so the model has nothing to pass to the page read | live result shape |

Code paths, true for every tool:

- **Clients run a batch of calls one at a time.** Each loop awaits every call before starting the next, then sends all responses together:
  - web: `frontends/web/src/lib/live-voice.ts` (`for (const call of message.functionCalls)`, then `sendFunctionResponses`);
  - macOS: `VoiceSession.swift` (`for call in request.functionCalls`);
  - Android: `VoiceViewModel.kt` (`for (call in event.functionCalls)`).

  A batch of N backend calls takes the sum of N calls, whatever the tool.
- **The backend has no shared concurrency limit.** Notion, GitHub, Google Workspace and Maps each map a provider 429 to `rate_limited` (`notion/transport.py`, `github/transport.py`, `workspace/transport.py`, `maps/client.py`), but nothing stops Orbit from sending more calls than a provider allows, and nothing retries.
- **Each MCP call opens a new session** (`_session` in the Notion, GitHub and Workspace transports), which adds a handshake per call.
- **Approval is one review at a time.** Each client remembers only the latest Notion review (`asked`). Google and GitHub reviews have one card each. The browser already has a batch approval (`/api/browser/batches/{id}/approve`), but its steps are an ordered plan, not independent changes.
- **Instructions push the model to stop early.** Notion's says to ask a review's approvalPrompt "and stop" after the first `review_required`; several say to offer the card instead of reading.

## 3. Constraints

- **Live API:** function calls in one `toolCall` message are answered together with `sendFunctionResponses`, matched by call ID. Calls in one batch can't depend on each other's results, because the model gets them all at once. Orbit still sends responses in request order to keep logs readable.
- **Provider limits** (defaults, tunable in shared config, D2):

  | Provider | Published limit | Orbit default per connection |
  | --- | --- | --- |
  | Notion | about 3 requests/s on average ([rate limits](https://developers.notion.com/guides/mcp/rate-limits.md)) | 3 in flight |
  | GitHub | 5,000 requests/h; secondary limits on concurrency and on content creation ([REST best practices](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api)) | 3 reads in flight, approved writes one at a time |
  | Google Workspace | per-user quota units per second (Gmail, Chat, Calendar, Docs, Sheets) | 4 in flight |
  | Google Maps | per-key quota, plus Orbit's own `maps/limits.py` | 4 in flight per account |

- **Safety rules that stay:**
  - The model only prepares. A parallel call can never run a change; it can only create a review.
  - Each review keeps its own digest, staleness binding and run-once guarantee.
  - Approval comes from a card control, or, only where steering allows it (Notion today), the user's own short yes or no.
  - GitHub high-tier changes still need the typed `owner/name`, one review at a time.
  - Tiers only go up.
- **Order-dependent tools stay in order.** Reminders, tasks, cards, setup, memory, workflows, device commands, Chrome actions, screen awareness and the Orbit browser change local or shared state that later calls in the same batch may assume, so they keep today's sequential behaviour.

## 4. Architecture

```mermaid
flowchart LR
  subgraph Client["Web, Android, macOS"]
    SCHED["tool scheduler<br/>parallel lane (cap 4)<br/>ordered lane"]
    GROUP["approval group<br/>reviews from one model turn"]
  end
  subgraph Backend["FastAPI"]
    LIMIT["orbit/limiter.py<br/>per (provider, account, connection)<br/>slots + bounded retry"]
    GW["notion / github / workspace / maps gateways (existing)"]
  end
  P["Notion, GitHub, Google"]
  SCHED --> GW --> LIMIT --> P
  GW --> GROUP
```

### 4.1 Shared configuration: `shared/config/parallel.json`

```json
{
  "clientCalls": 4,
  "batchMax": 10,
  "tools": {
    "notion": "parallel", "github": "parallel", "google_workspace": "parallel", "google_maps": "parallel",
    "manage_reminders": "ordered", "manage_tasks": "ordered", "show_task_card": "ordered", "manage_cards": "ordered",
    "configure_orbit": "ordered", "memory": "ordered", "workflows": "ordered", "use_device": "ordered",
    "open_chrome": "ordered", "request_screen_awareness": "ordered", "browse_web": "ordered"
  },
  "providers": {
    "notion": { "inFlight": 3, "approvedRuns": 3, "maxWaitSeconds": 10 },
    "github": { "inFlight": 3, "approvedRuns": 1, "maxWaitSeconds": 10 },
    "google": { "inFlight": 4, "approvedRuns": 2, "maxWaitSeconds": 10 },
    "maps":   { "inFlight": 4, "approvedRuns": 0, "maxWaitSeconds": 5 }
  },
  "group": { "max": 10 }
}
```

- A tool missing from `tools` is `ordered`. Parallel is opt-in.
- **Rule for `parallel`:** a tool may be marked parallel only if none of its operations changes anything without a user approval. Every operation either reads, or returns `review_required`. A check enforces this from each tool's intent tiers (§6).
- All three clients read `clientCalls`, `tools` and `group`. The backend reads `providers`.

### 4.2 Client tool scheduler

One scheduler per client replaces the body of the sequential loop. It doesn't know about any specific tool:

1. Look up each call's class in `parallel.json`.
2. Run the `ordered` calls one after another, in request order, in one lane, exactly as today.
3. Run the `parallel` calls concurrently, at most `clientCalls` at a time, alongside the ordered lane.
4. Wait for all of them, then send every response together, in the original call order.

Each call keeps its own cancellation check (`toolCallCancellation`), duplicate-ID check and per-call timeout. The generation check runs before each call starts and before responses are sent, so results from before a sign-out or account switch are dropped. One failing call doesn't cancel the others; each returns its own error. Post-call hooks (workflow recording, conversation card labels, browser screenshots) run in request order after all calls finish, so their side effects stay deterministic.

Implementation per client:
- web: a small `runBatch(calls, classify, handle, cap)` in `lib/tool-scheduler.ts`, using a counting semaphore over promises;
- Android: `ToolScheduler.kt`, coroutines with `kotlinx.coroutines.sync.Semaphore`;
- macOS: `ToolScheduler.swift`, a `TaskGroup` that keeps at most `cap` child tasks running.

### 4.3 Backend limiter: `backend/src/orbit/limiter.py`

- **Slots.** One async semaphore per (provider, Orbit account, connection), sized `inFlight`. Every outgoing provider call acquires it: tool reads, review previews, the re-reads done during approval, and token refreshes. Parallel requests from any device or source share one cap. Approved changes also take a separate `approvedRuns` slot, so GitHub runs approved writes one at a time.
- **Bounded retry.** When a call inside a slot fails with `rate_limited` and the provider gave a wait of at most `maxWaitSeconds`, the limiter waits and retries it once. Without a wait hint it doesn't retry. Approved changes are never retried by the limiter. They keep their own `unknown` handling, because a provider may have applied a change before answering 429.
- **Wait hint.** Each transport already turns a 429 into `rate_limited`. They now also attach `retryAfterSeconds`, from `Retry-After`, `x-ratelimit-reset`, or Notion's `retry_after_seconds`.
- **Scope.** The limiter is in-process: asyncio inside the existing server, with no new process or queue (D1).

### 4.4 Batch reads where a list can't be opened

Parallel calls are the generic way to read many items: the model sends one read call per item in the same turn. Two gaps need small per-tool fixes:

- **Openable ids.** Every list result item the model might open next must carry the id or URL that the tool's single-item read accepts. Notion lists get `id` from the notion.so URL (the last 32 hex characters, as a dashed UUID). Implementation starts with an audit of GitHub (`inbox`, `my_prs`, `my_issues`, `search`) and Google (`mail.check`, `mail.search`, `chat.read`) lists, which fixes any list that doesn't carry an id.
- **Context budget.** When a turn has more than `batchReads` (3) parallel calls to the same tool, the client cuts long text in the model's copy of each result to the tool's `batchChars` (3,000 characters, `parallel.json`). Ten reads therefore stay near 30k characters. The cards keep what the backend returned. (Implemented on the client instead of a `budget: "batch"` request field, so no backend route changed.)

Notion also gets a `pages` intent (1–10 ids). It does the same work as parallel `page` reads in one call, which helps when the model would otherwise read pages one turn at a time. Whether GitHub and Google get similar `many` intents is D6.

### 4.5 Approval groups

- **Group.** The pending reviews returned in **one model turn**, from any integration, form a group: from the first `review_required` after the user last spoke or typed, until the user's next turn. At most `group.max` (10). Each client keeps the group in one shared `ApprovalGroup` store. For Notion, it replaces the single `asked` review.
- **Group card.** When a group has 2 or more reviews, the client shows one **Pending changes** card. It lists every change with its integration, summary and target, in the order they were prepared. It has:
  - **Approve all**: approves every member that can be approved by a tap alone;
  - **Reject all**: rejects every pending member;
  - the existing per-review controls for each member, unchanged.

  Members that need more than a tap are marked "Needs its own confirmation" and left out of Approve all. These are GitHub high-tier reviews, which need the typed `owner/name`, and any review whose own card asks for extra input. The group card is a card that needs the user, so it is never evicted or auto-closed.
- **Spoken or typed answer.** A yes or no decides only the members whose integration allows a spoken approval (`voiceApproval` enabled in its intents config; Notion only today). The same `voice-approval.json` rule applies: a short whole-phrase yes or no from the user's own transcript or typed message, where a no wins and anything else decides nothing. Members from other integrations stay pending on the card.
- **Question.** The last `review_required` result in a group carries a `groupPrompt`, built on the client from the members, for example: "I've prepared 3 Notion comments (“A”, “B”, “C”) and a Gmail draft. Should I add the comments? Say yes or no. The draft needs a tap on its card." The tool result tells the model to ask it once and stop.
- **Running.** Approve all, or a yes, sends one approve request per member through the scheduler (cap `clientCalls`), each with its own digest, `operationId` and `via`. The backend runs each one once, under `approvedRuns`. There is no new backend route: members stay ordinary reviews, so every signed-in device sees and can act on them individually.
- **Partial failure.** A member whose target changed since its review gets `review_changed` and fails alone; the others run. The group card shows each outcome, and the model checks results with each tool's `task` operation before reporting.

### 4.6 Instruction changes

A shared rule is appended to the instructions of every `parallel` tool (`*-tool.json`), with a parity check that it's present:

- When the user asks about several items, handle all of them, up to 10, in this turn. Send one call per item in the same turn: those calls run in parallel.
- For changes to several items, prepare all of them in the same turn, then ask the group's question once.
- If more than 10 items match, say how many there are and do the first 10, or ask the user to narrow the request.
- Summarise what you read in a few sentences; the cards hold the full text.

Notion's "ask … and stop" and "offer the card instead of reading" lines are replaced by these rules.

## 5. Data and privacy

Nothing new is stored or sent. Parallel reads are the same reads as before, with the same audit rows and 24-hour purge. The shared-location guards in Notion and GitHub still record each private read, including reads inside a batch. Today they check only when a change is prepared, so a shared write prepared in parallel with a private read could arrive first and miss the tier raise. The guards therefore also check at approval time (§7, task 3). Results go to the cloud Live model, as single reads already do (`hybrid-inference.md`, cloud-allowed backend tools). Screen awareness stays `ordered` and local-only; the scheduler never changes where any request runs.

## 6. Testing approach

- **Classification check** (`scripts/check-tool-parity.py`, `contracts` suite):
  - every tool name in the three client declarations appears in `parallel.json`;
  - every `parallel` tool has no operation that runs a change without review: each intent in its intents config is read-tier, or write, high or blocked, and maps has only reads;
  - each `parallel` tool's instruction contains the shared rule.
- **Backend limiter** (`test_limiter.py`):
  - with a fake provider at 300 ms per call, 10 reads finish in under 1.5 s (cap 3 gives about 1.2 s; serial would take 3 s), and in-flight calls never exceed `inFlight`;
  - a `rate_limited` read with a 1 s hint is retried once and succeeds; without a hint it isn't retried;
  - an approved change that gets `rate_limited` isn't retried;
  - GitHub approved runs never overlap;
  - Hypothesis property: for random providers, batch sizes 1–10, latencies and failures, every call returns exactly once, in-flight calls never exceed the cap, retries happen at most once, and failures keep their codes.
  - The same timing test runs once per integration through its real gateway with a slowed fake MCP server (Notion, GitHub, Workspace) and a fake Maps client.
- **Client scheduler** (shared vectors in `shared/fixtures/tool-scheduler.json`, replayed by `check-tool-scheduler.mjs`, `ToolSchedulerTest.kt`, `check-tool-scheduler.swift`). Each vector lists calls with class, fake latency and outcome, and the expected start order, overlap and response order:
  - 4 slow parallel calls finish in about one call's time;
  - ordered calls in the same batch start strictly in order;
  - responses always come back in request order;
  - a cancelled call returns its error while the others finish;
  - an account change mid-batch drops every result;
  - a tool missing from the config runs ordered.
- **Approval groups** (`voice-approval.json` gains a `group` section, replayed on every client):
  - a yes approves the 3 Notion members and leaves a Gmail member pending;
  - a no rejects the Notion members only;
  - Approve all skips a GitHub high-tier member;
  - "only the first" decides nothing;
  - a changed member fails alone;
  - a new user turn starts a new group;
  - an 11th review isn't added to the group.
- **Contracts.** `notion-contract.json` gains `pages` (3 pages, one missing) and three comment reviews approved together. `github-contract.json` gains three issue reads in parallel and two label reviews approved together. `google-contract.json` gains three `mail.read` calls in parallel with `budget: batch`. Each is replayed on all three clients.

## 7. Risks

| Risk | Mitigation |
| --- | --- |
| Rate limits during a batch | Per-provider slots, one bounded retry for reads only, partial results with codes |
| Large reads fill the model's context | `budget: batch` cuts each result to `batchChars`; at most 10 items |
| One yes approves more than the user meant | It only covers voice-approvable members; the question names every target and the count; the group card lists them; per-review controls stay; max 10 |
| A write prepared in the same batch as a private read misses the shared-location guard | Guards also check at approval time, against reads recorded up to then, and raise the tier if needed. This is a new check in the Notion and GitHub gateways (task 3) |
| Parallel calls reorder side effects | Only tools whose calls never change anything without approval run in parallel; a check enforces it |
| A provider applied an approved change but answered 429 | Approved changes are never retried by the limiter; they keep the existing `unknown` handling |
| A slow call holds up the batch | Per-call timeout; the batch returns once every call finishes or times out |

## 8. Open decisions

- **D1. Workers.** An in-process asyncio limiter (recommended), or a separate task queue (needs a broker; not worth it for one server).
- **D2. Limits.** The defaults in §4.1 (recommended), or tune per account plan where providers publish one.
- **D3. Group answer.** One yes or no for the voice-approvable members (recommended), or also accept "only A and C" (needs language understanding on the device, which the local matcher can't do reliably).
- **D4. MCP session reuse.** A fresh session per call for now, measured after D1 (recommended), or a pool of sessions per connection (faster, with more state to manage).
- **D5. Ordered tools.** Keep every tool in §4.1 marked ordered as it is (recommended), or later split read-only operations, such as `memory` recall and `manage_reminders` list, into the parallel lane per operation.
- **D6. Batch intents.** Only Notion `pages` (recommended, because parallel calls cover the rest), or also add GitHub and Google `many` read intents now.

## 9. Implementation notes (22 Nov 2026)

- Decisions taken as recommended: D1 in-process limiter (`backend/src/orbit/limiter.py`), D2 the §4.1 defaults (`shared/config/parallel.json`), D3 one yes or no for the voice members, D4 a fresh MCP session per call, D5 ordered tools stay ordered, D6 only Notion `pages`.
- **Context budget** is applied on the client to the model's copy (§4.4), so `budget: "batch"` doesn't exist.
- **Group lifetime.** The user's next words seal a group: nothing more joins it, and the next review starts a new group. A sealed group can still be answered with a yes or no, or decided on its card. This matches the previous single-review behaviour, where the review the assistant last asked about stayed answerable.
- **Approval-time guards** return `review_changed` when the tier would now be higher, so the user gets a fresh review with the raised tier and its warning.
- **Google Workspace**: reads and discovery take a call slot. An approved change takes only the approved-run slot, because it may wait on the user's Google confirmation. Gmail send keeps its own path.
- **Maps** keeps its process-wide cap and adds the per-account slot.
- **Platform differences**:
  - macOS doesn't answer a call that was cancelled before it ran, as before this change.
  - macOS lanes are main-actor tasks, because the toolchain rejects main-actor task-group children.
  - Android has no Live tool-call cancellation event.
- **Not done**:
  - The Google contract fixture wasn't extended, because Google responses didn't change shape.
  - The live check against real Notion and GitHub is still to run (task 12).
- Feature doc: `docs/features/parallel-tools.md`.

## 10. iPhone and iPad

Requirement 8. `ios_findings()` in `check-tool-parity.py` checks the iOS project spec. Because the sources are the same, `check-tool-scheduler.swift` and the scheduler fixture cover iOS.
