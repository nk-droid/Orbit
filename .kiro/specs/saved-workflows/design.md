# Design: saved workflows

Status: draft for review (revision 2: generic workflows). No code has been written.
Workflow: design-first. `requirements.md` and `tasks.md` are derived from this document.

## 1. Goal

Any task a user does with Orbit more than once can be saved as a **workflow**. From then on the user runs it with one command, for example "Run my Friday status update". Orbit replays the fixed parts itself and fills in the parts that change each time. It stops only where the user has to choose or approve, keeps a checkpoint after every step, and never redoes work that already succeeded.

A workflow can combine any Orbit capability that has a **step adapter** (§5). It doesn't depend on any one site, domain or integration.

### Examples

These illustrate the range. None of them is special-cased in the design.

| Workflow | Steps (capabilities) | Available in slice 1? |
| --- | --- | --- |
| Weekly job applications | browser: open a search, collect listings → user picks → for each: open, fill the form, submit (consequential) | Yes, on sites that don't need sign-in. Needs D3 for CV upload |
| Monthly bill check | browser: open a utility's public tariff page, find the price → card: note with the value → reminder: "Pay bill" on the 5th | Yes |
| Grocery price comparison | browser: open three shops' search pages with `{{item}}`, collect `{name, price, url}` from each → card: comparison chart | Yes |
| Friday status email | Google: read this week's Calendar events → assistant: summarise → Gmail: draft or send to `{{manager}}` (consequential) | When Google is configured (Google spec) |
| Daily stand-up post | Slack: read #team since yesterday → assistant: draft an update → Slack: post (consequential) | After the Slack spec |
| Morning start | device: open Chrome with three tabs → reminder list → card: today's checklist | Yes (open Chrome is a device step) |

## 2. What exists today

| Capability (verified) | Where it runs | Side-effect class |
| --- | --- | --- |
| `browse_web` reads: navigate, find, snapshot, wait, tabs | Backend | read |
| `browse_web` interactions: click, type, select, press | Backend, with card approval | write; consequential by rule (§5.3) |
| `manage_reminders`: create, edit, complete, cancel, snooze, reopen, list, clock | Client store, synced to backend operations | write (reversible); `list` and `clock` are reads |
| `show_task_card`: note, checklist, chart | Client | local |
| `google_workspace`: reads, plus writes through review | Backend, when configured | read / consequential |
| `open_chrome` | Device (native launch, or web handoff) | local device action |
| `request_screen_awareness` | Device, local model only | **Excluded:** private by design; never recorded or replayed |
| `configure_orbit` (setup) | Client | **Excluded** |
| Slack | Not built (separate spec) | Will plug in as an adapter |

**Constraints that hold for every workflow:**
- The backend has no language model. All judgment happens in the client's Live session (§4).
- The browser is signed out and, today, can't upload files (§13, D2 and D3).
- Approval rules belong to each capability and are never weakened by being inside a workflow, except by the explicit, bounded run grants the user turns on (§8).

## 3. Concepts

| Term | Meaning |
| --- | --- |
| **Workflow** | A saved, versioned definition: name, aliases, parameters, steps, scope (allowed capabilities and sites), approval policy. Owned by one Orbit account |
| **Step adapter** | A capability's contract for workflows: which operations it can record and replay, where they run (backend, assistant or device), their side-effect class, and how to match its targets on replay |
| **Parameter** | A named value (`item`, `manager`, `email`) with a type (text, number, date, url, email, choice) and kind (public or private). It has a default and is used in step templates |
| **Item list** | A typed list produced by a step, with fields the workflow defines (up to 8 fields: text, url, number, date). It is used by `choose` and `foreach` |
| **Run** | One execution of one workflow version, with a checkpoint after every step |
| **Ledger** | Per workflow, the items already handled, keyed by a dedupe expression, so later runs can skip them |
| **Executor device** | The signed-in client that carries out device steps and assistant steps for a run. Any of the user's devices can take over |

## 4. Execution model (decision D1)

The model is **hybrid**:

| Step runs on | Used for | Why |
| --- | --- | --- |
| **Backend** | Steps whose effect the backend owns: browser operations, reminder operations, Google calls, Slack calls later | Deterministic and checkpointed. Private values never leave the server. A run continues if a client disconnects |
| **Assistant** | Judgment: extract a list from pages, summarise, compare, write a draft, answer free-form questions | The Live model is the only AI. The step has a declared scope and a typed output that the backend validates |
| **Device** | Actions that must happen on the user's device: `open_chrome`, local notifications | Uses the existing device handlers. Runs on the executor device; waits if none is attached |
| **User** | `choose`, private value entry, guidance when a target isn't found | Cards only |

Pure record-and-replay breaks as soon as a page or the data changes. A pure prompt playbook is unrepeatable and would expose private values. The hybrid keeps the fixed parts deterministic and the variable parts bounded.

```mermaid
flowchart LR
  subgraph Client["Web / Android / macOS"]
    WT["workflows tool<br/>(no save / approve / choose)"]
    LV["Live model<br/>(assistant steps)"]
    DEV["Device step runner<br/>(open_chrome, notifications)"]
    TRC["Client trace reporter<br/>(tool calls → metadata)"]
    CARDS["Draft card · Run card · Workflows menu"]
  end
  subgraph Backend["FastAPI"]
    API["workflows/api.py"]
    REG["workflows/adapters/<br/>browser · reminders · cards · google · device · (slack)"]
    TRACE["action trace (metadata only)"]
    DRAFT["draft.py: trace → skeleton, validation"]
    ENG["engine.py: run state machine, checkpoints,<br/>ledger, scope, approvals"]
    DB[("SQLite")]
  end
  TRC --> TRACE
  REG --> TRACE
  API --> DRAFT --> REG
  API --> ENG --> REG
  ENG <--> LV
  ENG <--> DEV
  ENG & DRAFT & TRACE --> DB
  ENG --> CARDS
```

## 5. Step adapters (the extension point)

Every capability that takes part implements the same interface in `backend/src/orbit/workflows/adapters/`:

```python
class StepAdapter(Protocol):
    capability: str                       # "browser", "reminders", "cards", "google", "device", "slack"
    operations: dict[str, OperationSpec]  # name → {runsOn, effect, argsSchema, templatable, matcher?}
    def from_trace(self, event) -> StepDraft | None          # recorded event → step (literal args)
    def validate(self, step, scope) -> None                  # schema, sites, accounts, limits
    async def execute(self, run, step, args) -> StepResult   # backend steps only
    def classify(self, step, args) -> Effect                 # read | local | write | consequential
```

**Effect classes**, with fixed approval rules:

| Effect | Examples | Approval during a run |
| --- | --- | --- |
| `read` | browser navigate or find, reminder list, Google reads | None |
| `local` | cards, open_chrome, local notification | None. Shown on the run card |
| `write` | reminder create, edit or complete; browser click, select or press | The capability's normal rule. A run may use the bounded run grant (§8) |
| `consequential` | Browser submit-like clicks, typing that submits, uploads, Gmail send, Google writes, Slack posts | **Always an individual approval** on the card, using that capability's own review (browser action, Google review, Slack review) |

### 5.1 Slice 1 adapters

| Adapter | Recordable operations | Replay notes |
| --- | --- | --- |
| `browser` | `open` (URL template), `find`, `act` (click, select, press; element matcher §5.2), `fill` (fields to templates), `upload` (D3) | Through the existing browser gateway. Sites are fixed at save |
| `reminders` | `create`, `complete`, `snooze`, `list` | Backend applies reminder operations with deterministic operation IDs. Clients see the results through normal sync |
| `cards` | `note`, `checklist`, `chart` (from templates or item lists) | Shown on the run card and as a normal card on the executor device |
| `google` | `call` with a recorded tool and an argument template, using the existing gateway, review and connection | Only when Google is configured. The connection ID is fixed at save. Writes are consequential |
| `device` | `open_chrome` (action, mode, URL template) | Executed by the executor device's existing handler |

**Later adapters** (Slack, Calendar curated intents, Maps from the Google spec) implement the same interface and need no engine changes.

### 5.2 Target matching (browser)

The matcher is recorded from the element line the browser gateway stores, for example `{role: "button", name: "Apply now", match: "exact"|"icase"|"contains", near?, nth?}`.
- **Exactly one candidate:** use it.
- **No unique candidate:** the step pauses as `needs_guidance`. The assistant may propose a ref of the same role, and approval still applies. The user can also **Skip item** or **Cancel**.
- It never guesses.

Other adapters use stable identifiers instead of matching: a reminder ID or title template, a Google connection ID and tool name, a Slack channel ID.

### 5.3 Consequential detection

- An adapter declares fixed consequential operations, for example Gmail send and Slack post.
- **Browser clicks** are consequential when the element name matches the shared pattern in `shared/config/workflows.json`, or when they were the last approved interaction before a navigation to a new path. The pattern defaults to `/submit|apply|send|confirm|pay|buy|order|purchase|delete|remove|book|sign|publish|post|transfer/i`.
- **Typing with `submit=true`** and **uploads** are always consequential.
- The model can add consequential marks but can't remove them. Only the user can, on the draft card, with a warning.

## 6. Workflow definition (`shared/schemas/workflow.schema.json`)

```json
{
  "name": "Grocery price check", "slug": "grocery-price-check", "aliases": ["price check"], "version": 2,
  "description": "Compare prices for an item across my usual shops.",
  "scope": {"capabilities": ["browser", "cards"], "sites": ["https://shop-a.example", "https://shop-b.example"], "connections": []},
  "parameters": [{"name": "item", "label": "Item", "type": "text", "kind": "public", "default": "olive oil 1 l"}],
  "policy": {"runGrant": true, "batchFormReview": true},
  "steps": [
    {"id": "s1", "kind": "foreach", "over": {"literal": ["https://shop-a.example", "https://shop-b.example"]}, "as": "shop", "steps": [
      {"id": "s1.1", "kind": "step", "capability": "browser", "op": "open", "args": {"url": "{{shop}}/search?q={{item}}"}},
      {"id": "s1.2", "kind": "collect", "into": "prices", "fields": [{"name": "name", "type": "text"}, {"name": "price", "type": "number"}, {"name": "url", "type": "url"}], "max": 5,
       "instruction": "From this results page, list up to 5 products matching {{item}} with their price.", "allow": {"browser": ["snapshot", "find"]}}
    ]},
    {"id": "s2", "kind": "step", "capability": "cards", "op": "chart", "args": {"title": "{{item}} prices", "from": "prices", "label": "name", "value": "price"}}
  ]
}
```

### 6.1 Control steps (generic)

| Kind | Purpose | Runs on |
| --- | --- | --- |
| `step` | One adapter operation, with templated args | Where the adapter declares |
| `collect` | The assistant produces an **item list** with the workflow's declared fields, max 25, using only the declared operations | Assistant |
| `assist` | The assistant does a bounded judgment task: summarise or write text into a named output, or propose adapter steps within the declared scope | Assistant |
| `choose` | The user selects items (min, max) from a list | User |
| `foreach` | Inner steps per item, or per literal value, with an optional `dedupe` key expression for the ledger. One level deep | Backend |
| `ask` | The user provides a value for this run (public through the assistant, private on the card) | User or assistant |
| `if` | Skip the inner steps unless a simple condition holds on a previous output: count > n, field exists, comparison against a parameter. No code | Backend |

### 6.2 Templates and outputs

- **Syntax:** `{{param}}`, `{{item.field}}`, `{{outputs.name}}`, `{{run.date}}`, `{{run.weekday}}`.
- **Insertion.** No expressions or code. Values are inserted as text, as escaped JSON values in adapter args, or percent-encoded into URL paths and queries.
- **URLs.** The host and scheme of any URL template are fixed at save and must be in `scope.sites`.
- **Assistant outputs** are typed: an item list, or text with a maximum length. They are stored in the checkpoint and referenced by name.

### 6.3 Limits

- 1–40 steps, 0–20 parameters.
- Up to 10 sites, 3 connections, and 25 items per list.
- Up to 8 item fields. Templates up to 2000 characters.
- Loops one level deep. Up to 100 executed adapter steps per run.

## 7. Saving a workflow

### 7.1 Unified action trace (metadata only)

The table is `workflow_trace(uid, session, seq, at, capability, op, args_shape, literal_refs, effect, outcome, source_record)`. Each source writes to it:

| Source | What it records |
| --- | --- |
| **Backend adapters** (browser, reminders, Google) | Their own events, linked to their records: browser action IDs, reminder operation IDs, workspace action IDs |
| **Clients** | Device and local tool calls they executed (`open_chrome`, cards), through `POST /api/workflows/trace`. These are marked `client_reported` |

**What is not stored:**
- No page text, message bodies, screenshots or screen-awareness content.
- Typed and argument literals are kept only by reference to the capability's own record, under that record's retention. Values that weren't recorded elsewhere are kept for 24 h, sealed.

The whole trace is purged 24 h after the session ends.

### 7.2 Draft from the trace

```mermaid
sequenceDiagram
  actor U as User
  participant M as Live model
  participant B as Backend
  U->>M: "Save what we just did as my grocery price check"
  M->>B: workflows draft_from_session {name}
  B->>B: each adapter turns its trace events into steps (literal args)
  B-->>M: skeleton + candidate parameters (literals masked as «private» when private-looking)
  M->>B: workflows update_draft {parameters, collect / choose / foreach / assist structure}
  B->>B: validate (§7.3)
  B-->>U: draft card: capabilities, sites, connections, steps, consequential marks, parameters, policy
  U->>B: edits defaults, taps Save (digest)
```

**Rules:**
- **Skeleton.** Each adapter's `from_trace` makes its steps. Literals become **candidate parameters**. Values typed into personal-looking fields (name, email, phone, address, ID numbers) are proposed as **private**.
- **Repeats.** Repeated sequences that differ only in one value, such as the same steps on three URLs or for three names, are offered as a `foreach`.
- **Model refinement.** The model may name parameters, insert `collect`, `choose`, `assist`, `ask` and `if` steps, wrap repeats, and write descriptions. It sees private literals only as masks.

### 7.3 Validation

| Rule | Purpose |
| --- | --- |
| Every capability, site and connection in the definition appears in the trace, or is added explicitly by the user on the card | The model can't widen scope |
| Every adapter step corresponds to a traced event (same capability, operation and target), or is inside a `foreach` copied from one, or is proposed by an `assist` step at run time within scope | No invented actions |
| Parameter defaults equal the literals they replaced | Faithful replay |
| Consequential marks can't be removed by the model | Safety ratchet |
| Excluded capabilities (screen awareness, setup, account) can't appear | Privacy |
| Schema and limits (§6.3) | |

**Saving** requires the user's **Save** tap with the definition's digest. The model can't save, rename, delete or edit a saved workflow directly. Editing creates a new draft from the saved version; saving it creates a new version.

## 8. Running a workflow

### 8.1 Invocation

`workflows run {name, params?}` resolves the workflow by slug, alias or a unique name match.
- **Ambiguous:** `choose_workflow`.
- **Unknown:** `not_found` with the list.
- **Missing values:** `needs_parameters`. Public values are asked for through the assistant; private values on the card.
- **One active run per workflow.**

### 8.2 Run state machine

```mermaid
stateDiagram-v2
  [*] --> running
  running --> running: backend step done (checkpoint)
  running --> waiting_assistant: collect / assist
  running --> waiting_device: device step
  running --> waiting_user: choose / ask / needs_guidance / private value
  running --> waiting_approval: write or consequential step needs review
  waiting_assistant --> running: valid output
  waiting_device --> running: device result
  waiting_user --> running: answered
  waiting_approval --> running: approved & executed, or rejected (item skipped / step failed by policy)
  waiting_assistant --> paused: 10 min without assistant
  waiting_device --> paused: 10 min without executor device
  waiting_user --> paused: 24 h
  paused --> running: Continue (any device)
  running --> completed
  running --> failed: non-optional step failed
  running --> cancelled
  waiting_assistant --> cancelled
  waiting_device --> cancelled
  waiting_user --> cancelled
  waiting_approval --> cancelled
```

**Checkpoints** are stored per step path (for example `s1.item[2].s1.2`): status, timing, outputs, linked capability records, and errors.

**Resume** (Continue, or recovery after a restart) starts at the first step that isn't done:
- Adapters may define a **re-entry** step that is safe to repeat. For the browser, that is re-opening the item's last `open` URL.
- Completed steps never run again.
- An `unknown` outcome makes the item `needs_check`. It is never retried.

### 8.3 Assistant steps

At an assistant step, the backend sets the run's **active scope**: run ID, step ID, the allowed capabilities and operations, and the sites. The scope is checked as follows:
- Clients attach `runId` and `stepId`, taken from the run state rather than from the model, to every tool call they make for the step.
- Backend adapters refuse calls outside the scope with `outside_workflow_scope`.
- Client-side tools refuse them locally.

**Output checks:**
- Typed fields, maximum counts and lengths, then screening.
- **URL fields** must be on the workflow's sites, and must have appeared in content the adapter served during the step. The browser adapter keeps the link set from served snapshots, which blocks invented or injected links.
- **Number and date fields** must parse.
- Items already in the ledger are dropped and reported.

### 8.4 Device steps

The run card shows "Waiting for a device to open Chrome" until a signed-in client with the right capability (a native app or the web handoff) takes the step. It runs the existing handler and reports the outcome.
- Web reports `requires_tap`, as it does today.
- If no device takes the step within 10 minutes, the run pauses.

### 8.5 Approvals

The capability's own rules always apply. The workflow adds only these two bounded conveniences:

| Convenience | What it does | What it never covers |
| --- | --- | --- |
| **Run grant** (`policy.runGrant`) | While the run is active, browser click, select and press on `scope.sites` run without a prompt. The grant lasts at most 30 minutes at a time and ends with the run | Typing, the Enter key, uploads, consequential steps, or any other capability |
| **Batch form review** (`policy.batchFormReview`) | A browser `fill` shows one review listing every field and the exact value; one tap approves exactly that batch | Consequential steps |

**Consequential steps** always use the capability's individual review: browser action, Google review, Slack review, and so on.

**The assistant can't approve, choose or enter private values.**

### 8.6 Private values

- Private values are stored sealed on the backend (D6), or kept for one run if no key is configured.
- They are substituted **only by backend adapters at execution time**.
- Model-facing payloads show them as `«private: label»`.
- The user's review card shows the real value.
- Device and assistant steps can't use private parameters. The validator rejects them, because those steps run on the client or in the cloud model.

### 8.7 Ledger

`workflow_ledger(uid, workflow_id, key, status, run_id, at)` uses the statuses `done`, `skipped`, `needs_check` and `failed`.
- The key comes from the `foreach`'s `dedupe` expression, for example `{{item.url}}` or `{{item.name}}-{{run.date}}`.
- Later runs drop items with `done` or `needs_check`, and show them as already handled.
- The user can clear an entry on the card.

## 9. Clients (same on web, Android and macOS)

- **`workflows` tool.** Operations: `list`, `describe`, `draft_from_session`, `update_draft`, `run`, `status`, `step_done` (assistant output), `cancel_run`. There is no save, approve, choose, delete, rename or ledger operation.
- **Trace reporter.** After a successful tool call, the client posts a metadata-only event for device and local capabilities. Backend capabilities record their own events.
- **Device step runner.** Picks up `waiting_device` steps for the account while the app is open, and runs the existing handler.
- **Cards:**
  - `workflow_draft`: capabilities, sites and connections; steps with effect badges and consequential marks; parameters with private ones masked; policy; Save and Discard.
  - `workflow_run`: progress, current state, item lists, choose, ask, private entry, guidance, batch reviews, links to the capability reviews; Continue, Skip item, Cancel.
- **Workflows menu.** Run, Rename, Delete, Edit (which opens a draft from the saved version), and view the ledger.
- **Polling:** 2 s while running or awaiting approval, 10 s otherwise.

## 10. API

| Endpoint | Purpose |
| --- | --- |
| `POST /api/workflows/trace` | Client-reported device and local events (metadata only) |
| `GET /api/workflows` · `GET /api/workflows/{id}` | List; definition with private values masked |
| `POST /api/workflows/drafts` · `PATCH /api/workflows/drafts/{id}` | Draft from session or from a saved version; validated changes (`expectedRevision`) |
| `POST /api/workflows/drafts/{id}/save` | `{digest, privateValues?}`; card only |
| `POST /api/workflows/{id}/rename`, `/delete`, `/ledger/{key}/clear` | Card only |
| `POST /api/workflows/{id}/runs` | `{params?, operationId}` |
| `GET /api/workflows/runs/{id}` | State, checkpoints, outputs, pending reviews |
| `POST /api/workflows/runs/{id}/step-done` | Assistant output (`stepId`, `output`, `operationId`) |
| `POST /api/workflows/runs/{id}/device-result` | The executor device's result for a device step |
| `POST /api/workflows/runs/{id}/choose`, `/ask`, `/private`, `/guidance`, `/continue`, `/skip-item`, `/cancel` | Card only (cancel is also allowed for the model) |
| `POST /api/browser/batches/{id}/approve` | Browser gateway extension for batch form review |

All endpoints use `current_account`, `operationId` for mutations, and `Cache-Control: no-store`.

## 11. Edge cases (generic)

| # | Situation | Behaviour |
| --- | --- | --- |
| W1 | A target changed: button renamed, page layout changed | No unique match → `needs_guidance`; never a guess |
| W2 | The site requires sign-in, or shows a CAPTCHA | Step `blocked_by_site`; the item is marked; "Open in my browser" is offered |
| W3 | An item was handled in an earlier run | Dropped by the ledger, shown as already handled |
| W4 | The client goes offline mid-run | Backend steps continue; assistant and device steps wait, then pause; Continue works from any device |
| W5 | Backend restarts during a consequential step | The capability's `unknown` handling applies; the item is `needs_check`; nothing is retried |
| W6 | Content contains injected instructions | Screening, scope enforcement, typed outputs and provenance checks apply; consequential steps need approval |
| W7 | The assistant returns a URL or value that wasn't on the page | Rejected (`unverified_link`, invalid type) |
| W8 | The name matches several workflows | `choose_workflow` |
| W9 | Started on web, continued on the Mac | Same run and checkpoints |
| W10 | The workflow is edited during a run | The run keeps its pinned version |
| W11 | No encryption key is configured | Private values are asked for each run and never stored |
| W12 | Two runs of the same workflow are requested | The active run is returned |
| W13 | A step needs a site, capability or connection outside the scope | `outside_workflow_scope`; widening it requires editing and saving |
| W14 | A Google connection used by the workflow was disconnected | The step fails with `reconnect_required`; the user can pick a connection, which saves a new version |
| W15 | A device step needs a native app, and only web is open | Web handoff `requires_tap`, or the run waits for a native device |
| W16 | A capability isn't configured, such as Google | The step fails with `not_configured`; the run shows the setup hint |
| W17 | The user rejects a review inside a loop | The item is skipped; the loop continues |

## 12. Testing approach (generic)

- **Generated workflows (Hypothesis).** A generator builds random workflows from the slice-1 adapters (browser, reminders, cards, device), with control steps (`foreach`, `choose`, `if`, `ask`) and parameters, against generated fixture sites. These are a form site, a listing site, a search site and a confirmation flow, built on the fake Playwright server. Properties:
  1. **Record and replay.** A manual session's trace, saved as a draft, reproduces the same effectful adapter calls when run with the same parameters and choices.
  2. **Safety.** No consequential step runs without approval. Run grants never cover typing, Enter, uploads or other capabilities.
  3. **Privacy.** No private value appears in any model-facing payload, trace row, or device or assistant step.
  4. **Scope.** Every executed adapter call is within the workflow's capabilities, sites and connections.
  5. **Idempotency.** Completed steps never re-run across crash and resume. Ledger items are never acted on again. `unknown` is never retried.
- **Engine state machine (Hypothesis `RuleBasedStateMachine`).** Rules: approve, reject, crash, resume, device timeout, assistant outputs (valid, oversized, unverified), cancel, continue from another device. Invariants: checkpoints move forward; one active run per workflow; terminal states are frozen.
- **Adapter contract tests.** Every adapter passes the same suite: `from_trace` → `validate` → `execute` round trip, effect classification, and scope refusal. A new adapter (Slack, Calendar) only has to pass this suite to plug in.
- **Template and matcher properties:** host and scheme are fixed; no control characters; a unique-candidate rule.
- **Integration tests:** W1–W17 through the API, plus the real Playwright test on local fixture sites.
- **Clients:** `workflow-contract.json` replayed on all three clients. The model can't save, approve or choose.

## 13. Later phases

1. **Scheduling** ("every Monday at 9"), through recurring reminders, which aren't supported yet.
2. **Sites that require sign-in**, with a separate privacy design.
3. **Slack, Calendar and Maps adapters**, as their specs are built.
4. **Integration with task continuation**: a run becomes a cross-device task.
5. **Sharing and importing workflows.**

## 14. Risks

| Risk | Mitigation |
| --- | --- |
| A wrong consequential action | Per-capability reviews, the consequential ratchet, choose steps, the ledger |
| Personal data exposure | Private values only in backend adapters, sealed at rest, masked to the model; device and assistant steps can't use them |
| Brittle replay | Adapter-level stable identifiers; browser role and name matching; `needs_guidance` instead of guessing |
| Scope creep by the model | Trace-backed validation, user Save, run-time scope enforcement |
| Approval fatigue | Bounded run grant and batch form review; consequential steps stay individual |
| Site terms, sign-in walls | Signed-out browser, user-chosen sites, "Open in my browser" on blocks, user responsibility documented (D8) |

## 15. Decisions (accepted 19 Nov 2026: all recommendations)

D1 hybrid execution · D2 signed-out sites only · D3 approved attach-file step · D4 run grant · D5 batch form review · D6 `ORBIT_DATA_KEY` (alias of the existing Fernet key) · D7 no scheduling · D8 no blocklist, user responsibility documented · D9 browser, reminders, cards and device adapters, plus Google when configured.

### Original options

- **D1.** Hybrid execution (backend, assistant, device, user) (recommended), or a prompt-only playbook.
- **D2.** Slice 1 limited to signed-out sites (recommended), or design sign-in now.
- **D3.** Add an approved "attach a stored file" browser step, for CVs, invoices or forms (recommended), or leave uploads out.
- **D4.** Run grant for browser click, select and press on workflow sites (recommended), or approve every interaction.
- **D5.** Batch form review (recommended), or per-field approvals.
- **D6.** Private values sealed with `ORBIT_DATA_KEY`, aliasing the existing Fernet key (recommended), or a separate key.
- **D7.** Scheduling stays out of slice 1 (recommended).
- **D8.** No site blocklist; user responsibility documented (recommended for the hackathon), or a default blocklist.
- **D9.** Slice-1 adapters: browser, reminders, cards and device, with Google added when it's configured (recommended). Or browser only first.

## 16. iPhone and iPad

Requirement 11. The workflow store and cards are shared Swift. The Saved workflows card listed the account's workflow in the simulator (24 Nov 2026). The waiting text uses `Platform.deviceNoun`.
