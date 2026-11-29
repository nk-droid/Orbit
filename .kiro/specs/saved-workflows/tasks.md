# Implementation plan: saved workflows (generic)

Status: Implemented on backend and all clients; optional real-browser and wider workflow acceptance remains open. See [feature guide](../../../docs/features/workflows.md).

Ordering rule: every task depends only on earlier tasks. The adapter interface and engine come first, then the slice-1 adapters, then web, then native.

**Implementation decisions:** D1–D9 in `design.md` §15. The implementation uses the choices.

## Phase 0: Contracts and fixtures

- [x] 1. Shared schemas and configuration
  - `workflow.schema.json` (definition, control steps, adapter steps, parameters, scope, policy) and `workflow-run.schema.json`.
  - `shared/config/workflows.json`: tool name, description and instruction; limits; effect labels; the consequential pattern; status labels.
  - _Requirements: 1.1, 2.6, 5.5_

- [x] 2. Generic fixture sites
  - Extend `backend/tests/browser_fake.py` with generated site families:
    - a **search** site (query parameters → result links);
    - a **listing** site (item pages with structured fields);
    - a **form** site (text, select and file inputs; Submit; confirmation);
    - a **price** site (numbers to collect).
  - Variants: renamed controls, duplicate controls separated by headings, a sign-in wall, a CAPTCHA, and injected instructions.
  - Add a `browser_file_upload` fake if D3.
  - _Requirements: test support_

## Phase 1: Engine and adapters (backend)

- [x] 3. Step-adapter interface and contract test suite
  - `workflows/adapters/base.py` (`StepAdapter`, `OperationSpec`, effect classes).
  - `tests/adapter_contract.py`: a reusable suite every adapter must pass. It covers the `from_trace` → `validate` → `execute` round trip, classification, scope refusal, private-value handling, and the safe re-entry declaration.
  - _Requirements: 1.1, 1.4_

- [x] 4. Unified action trace
  - The `workflow_trace` table. Backend adapters record their own events.
  - `POST /api/workflows/trace` for client-reported device and local events.
  - Literal values are kept only by reference, or sealed for 24 h.
  - Purge after 24 h.
  - Tests: no page text, bodies or screenshots are stored; screen awareness is never recorded.
  - _Requirements: 1.3, 2.1_

- [x] 5. Browser gateway extensions (existing browser tests must stay green)
  - Run-scoped grants.
  - Review batches, with `POST /api/browser/batches/{id}/approve`.
  - `runId`/`stepId` scope enforcement.
  - Per-step link provenance.
  - The approved attach-file action (D3), with documents stored mode 700, at most 5 MB.
  - _Requirements: 4.1, 4.2, 5.3, 5.4, 10.x_

- [x] 6. Templates, conditions and the matcher (`workflows/match.py`)
  - Templates and escaping per context (text, JSON argument, URL path or query, with host and scheme fixed).
  - Simple `if` conditions.
  - The browser element matcher.
  - _Requirements: 3.6, 7.1_

- [x] 7. Slice-1 adapters (each passes the contract suite from task 3)
  - `browser`: open, find, act, fill, attach (D3); consequential rules; re-entry by re-opening.
  - `reminders`: create, complete, snooze and list, through the reminder operations with deterministic operation IDs.
  - `cards`: note, checklist and chart from templates or item lists.
  - `device`: `open_chrome`, delegated to the executor device.
  - `google`: `call` through the existing gateway and review, active only when configured.
  - _Requirements: 1.2, 5.1, 5.2, 7.3_

- [x] 8. Draft generation and validation (`workflows/draft.py`)
  - Skeleton from the trace through the adapters.
  - Candidate parameters, with private-looking values proposed as private.
  - Loop detection for repeated sequences.
  - The validation rules from §7.3, the ratchet, and the digest.
  - Drafts from a saved version (for editing).
  - _Requirements: 2.2–2.5, 2.7_

- [x] 9. Storage
  - Tables: `workflows` (versioned), `workflow_drafts`, `workflow_runs`, `workflow_run_steps`, `workflow_outputs`, `workflow_ledger`, `workflow_private_values`, `workflow_documents`.
  - Private values sealed with `ORBIT_DATA_KEY`, falling back to `ORBIT_GOOGLE_TOKEN_KEY`.
  - _Requirements: 6.1, 6.3, 8.1, 8.4_

- [x] 10. Run engine (`workflows/engine.py`)
  - The state machine from §8.2.
  - Control steps: `foreach`, `choose`, `collect`, `assist`, `ask`, `if`.
  - Backend, assistant, device and user step dispatch.
  - Active scope and output validation.
  - Pause timers. Resume after restart or from any device.
  - Ledger. One active run per workflow.
  - Private values substituted only inside backend adapters.
  - _Requirements: 3.x, 4.x, 5.x, 6.x, 8.x_

- [x] 11. Routes (`workflows/api.py`)
  - The endpoints in §10. Card-only routes are separate from model routes. All use `current_account`, `operationId` and no-store.
  - _Requirements: 2.5, 2.6, 3.1, 3.2_

- [x] 12. Integration tests (`tests/test_workflows.py`)
  - At least four different workflows end to end, each saved from a manual session and replayed with one command:
    - search → collect → choose → foreach fill/submit;
    - price check → chart card → reminder;
    - a reminder batch;
    - an open-Chrome device step.
  - All of W1–W17.
  - A scan of every model-facing response for private values.
  - Isolation; card-only controls.
  - _Requirements: all_

- [x] 13. Property-based tests (`tests/test_workflows_properties.py`, Hypothesis)
  - A **workflow generator** over the slice-1 adapters, control steps and generated fixture sites.
  - Properties from design §12:
    1. record and replay;
    2. safety;
    3. privacy;
    4. scope;
    5. idempotency across crash and resume.
  - Engine `RuleBasedStateMachine`.
  - Template and matcher properties.
  - _Requirements: 2.x, 4.x, 5.x, 6.x, 7.x, 8.x_

- [x] 14. Contract fixture and real-browser test
  - `shared/fixtures/workflow-contract.json`.
  - An opt-in real Playwright test that saves and replays a form workflow on a local fixture site.
  - _Requirements: 9.3_

- [x] 15. Checkpoint: backend complete
  - `python3 scripts/regression.py --suite backend --real` passes.

## Phase 2: Web

- [x] 16. Web client
  - `lib/workflows.ts`: the store, polling, the trace reporter for `open_chrome` and cards, and the device step runner.
  - The `workflows` declaration in `firebase.ts` and dispatch in `live-voice.ts`. Attach `runId` and `stepId` to tool calls made during assistant steps.
  - Draft and run cards; the Workflows menu; document upload (D3).
  - _Requirements: 2.5, 3.2, 4.3, 5.4, 6.2, 9.1, 9.2_

- [x] 17. Web checks (`scripts/check-workflows.mjs`)
  - Contract replay.
  - The model can't save, approve or choose.
  - Private values are masked.
  - The draft card lists every capability, site and consequential mark.
  - Add `test:workflows` to `package.json` and `WEB_CHECKS` in `scripts/regression.py`.
  - _Requirements: 2.6, 5.6, 6.2, 9.3_

- [ ] 18. Checkpoint: two different workflows, saved and replayed from web
  - Use the price check with a chart and a reminder, and the form workflow with choose, a batch review and Submit approval.

## Phase 3: Native parity

- [x] 19. Android: the store, trace reporter, device step runner (its existing `ChromeActions`), cards, menu, the declaration and dispatch in `VoiceViewModel.kt`, and `WorkflowContractTest.kt`.
- [x] 20. macOS: the same in `Features/Workflows/`, `VoiceSession.swift`, and `scripts/check-workflows.swift`. Add the check to `SWIFT_CHECKS` in `scripts/regression.py`.

## Phase 4: Docs and acceptance

- [x] 21. Documentation
  - Add `docs/features/workflows.md`: concepts, saving, running, adapters, approvals, private values, the ledger, limits, how to add an adapter, and site terms.
  - Add the workflow routes to `docs/architecture/api.md`.
  - Update `README.md` and `.kiro/steering/product.md`.
- [ ] 22. Manual acceptance on all client implementations
  - The six examples from design §1 that slice 1 supports.
  - W1–W17.

## Implementation notes (19 Nov 2026)
- Task 1: `workflow-run.schema.json` was not added; run views are pinned by `shared/fixtures/workflow-contract.json` instead.
- Task 9: storage uses `workflow_steps` (checkpoints) and keeps run outputs and sealed private values on `workflow_runs`, instead of separate `workflow_outputs` and `workflow_private_values` tables.
- Task 16: tool calls during assistant steps aren't tagged with `runId`/`stepId`; the backend scopes the account's browser while the step waits (`browser/scope.py`), which covers every client.
- Tasks 19–20: Android and macOS have the store, cards, menu, declaration, device runner and contract checks. Uploading and choosing stored files is web-only for now.
- Task 18 (web checkpoint with a live model) and task 22 (manual acceptance on all client implementations) still need a person with the apps running.
- Found while testing on real Chrome: Playwright MCP 0.0.86 uses frame-prefixed refs such as `f2e5`. The browser gateway, `/api/browser/tool` and the workflow matcher now accept them.

## Test plan summary

| Layer | Tool | What it proves |
| --- | --- | --- |
| Adapter contract | Shared suite (task 3) for every adapter | New capabilities plug in safely without engine changes |
| Generated workflows | Hypothesis (task 13) | Record and replay, safety, privacy, scope and idempotency for arbitrary workflows, not just one domain |
| Engine | Hypothesis `RuleBasedStateMachine` (task 13) | Monotonic checkpoints, single active run, crash and resume, frozen terminal states |
| Templates and matcher | Hypothesis (task 13) | Fixed hosts and schemes; unique-candidate matching |
| Integration | pytest across four different workflow types (task 12) | End-to-end save and one-command replay; W1–W17 |
| Real browser | Opt-in Playwright (task 14) | Works on real Chrome |
| Clients | Contract fixture and checks (tasks 17, 19, 20) | Identical cards; the model can't save, approve or choose |
| Regression | `scripts/regression.py` and hooks | Later changes re-run every affected suite |

## Phase iOS (Requirement 11)

- [x] 23. Workflows card on iOS (simulator, 24 Nov)
  - _Requirements: 11.1_
- [ ] 24. Run a saved workflow end to end from the iPhone
  - _Requirements: 11.1, 11.2_
