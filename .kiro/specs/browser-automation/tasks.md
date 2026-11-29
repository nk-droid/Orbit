# Implementation plan: browser automation

Status: Implemented on the backend and all clients; optional real-browser and physical-device acceptance is tracked in tasks.md. See [feature guide](../../../docs/integrations/browser-automation.md).

Ordering rule: every task depends only on earlier tasks. Phases 1–2 produce a working web slice; phase 3 adds Android and macOS with the same behaviour (if decision D1 approves them).

**Implementation decisions:** decisions D1–D6 in `design.md` §14. The implementation uses the choices:
- all client implementations go through the backend gateway;
- an isolated backend browser;
- per-origin grants;
- dialogs are auto-dismissed;
- this work comes after the device registry from `cross-device-task-continuation` (task 3 there).

## Phase 0: Shared contracts and spike

- [x] 1. Shared configuration
  - Add `shared/config/browser-automation.json`:
    - tool name `browse_web`, description, instruction (when to use `open_chrome` instead; approval wording; data handling);
    - operations and their classes;
    - the pinned Playwright MCP package version;
    - timeouts and limits, status labels, and the sensitive-field pattern.
  - Add `shared/fixtures/browser-urls.json` with allowed and blocked URL vectors: IP encodings, IPv6, IDN, ports, local suffixes.
  - _Requirements: 3.1, 5.1, 8.1_

- [x] 2. Spike: confirm Playwright MCP behaviour on this Mac (time-boxed, no product code)
  - Run the pinned server over stdio with the design's flags, using the backend's `mcp` client in a scratch script under `.cache/`.
  - Record the tool list and the allowlisted tools' input schemas into `shared/fixtures/playwright-mcp-tools.json`.
  - Confirm:
    - `--browser chrome --headless --isolated` works with the installed Chrome;
    - `--proxy-server` routes all requests, including redirects and WebSockets;
    - whether HTTP/3 or QUIC bypasses the proxy;
    - the shape of `browser_snapshot` refs;
    - how screenshots come back (MCP image content);
    - dialog behaviour;
    - `browser_evaluate` with a ref.
  - Write the findings into `design.md` §5 and §8. **Stop and report** if a finding breaks the design, for example a proxy bypass.
  - _Requirements: 2.1, 2.2, 5.2_

## Phase 1: Backend

- [x] 3. Egress proxy: `backend/src/orbit/browser/egress.py`
  - An asyncio HTTP forward proxy with `CONNECT` support, bound to `127.0.0.1` on a random port.
  - It resolves each host once, rejects any non-public address with `ipaddress`, connects to the validated IP, allows ports 80 and 443 only, and caps connection counts.
  - It handles `ORBIT_ENV=test` with `ORBIT_BROWSER_TEST_ALLOW`.
  - _Requirements: 5.2–5.5_

- [x] 4. URL validator: `backend/src/orbit/browser/urls.py`
  - Implements the `navigate` rules, and is shared with the proxy's host checks.
  - _Requirements: 5.1_

- [x] 5. Session manager: `backend/src/orbit/browser/sessions.py`
  - Launches the child through `mcp.client.stdio` with the exact argument list; per-session temp directory with mode 700; the schema-hash check against `playwright-mcp-tools.json`.
  - Limits: one per account and two per process.
  - Per-session asyncio lock; idle and total timers.
  - Shutdown: close, then SIGTERM, then SIGKILL, then remove the directory. Hook into the FastAPI `lifespan`, next to the existing workspace shutdown.
  - Start-up cleanup.
  - The last screenshot is held in memory.
  - _Requirements: 2.1–2.7_

- [x] 6. Gateway: `backend/src/orbit/browser/gateway.py` and SQLite tables `browser_sessions` and `browser_actions`
  - Operation mapping and blocking of all other tools.
  - Snapshot screening through `workspace.screening.screen` and truncation.
  - Dialog auto-dismissal.
  - The sensitive-field probe (internal `browser_evaluate` with a fixed function).
  - Interaction actions:
    - digest and snapshot hash;
    - 5-minute expiry;
    - atomic approval reservation;
    - stale check by re-snapshot;
    - `unknown` on timeouts.
  - Origin grants.
  - `operationId` dedupe.
  - 24 h purge.
  - No logging of page or typed content.
  - _Requirements: 3.1–3.5, 4.1–4.7, 6.1–6.5, 7.1, 7.2_

- [x] 7. Routes: `backend/src/orbit/browser/api.py`
  - The endpoints in `design.md` §11. All of them use `current_account` and `Cache-Control: no-store`, and forbid extra fields.
  - Record `requestedByDevice` and `decidedByDevice` through `current_device` when the device registry is present.
  - Close sessions on device revocation or sign-out.
  - Register the router in `main.py`.
  - _Requirements: 2.5, 4.2, 4.3, 7.3, 8.2, 8.3_

- [x] 8. Backend unit and integration tests: `backend/tests/test_browser.py`
  - **Fake Playwright server.** Use an in-memory MCP server built with `mcp.server.fastmcp` that mimics the allowlisted tools, following the pattern of `test_official_mcp_sdk_protocol`. It covers:
    - mapping, and refusal of non-allowlisted tools;
    - screening and truncation;
    - approval, rejection and expiry;
    - concurrent approvals that run once (threads);
    - the stale snapshot check;
    - `unknown` on timeout with no retry;
    - origin grants, including cross-origin navigation under a grant (B9);
    - the sensitive-field refusal (B8);
    - operation ID replay and reuse (B6);
    - session limits (B10) and the busy lock (B12);
    - sign-out closing the session (B13);
    - dialog dismissal (B14);
    - account isolation (404s);
    - schema-hash mismatch (B11);
    - restart cleanup (B7).
  - **Egress proxy.** Use local test servers to check private-address rejection, redirect-to-loopback rejection (B1), the rebinding defence with a fake resolver (B2), and port rejection.
  - **Real Playwright** (opt-in `@pytest.mark.playwright`, skipped when Node or Chrome is missing): navigate to a local fixture site under `ORBIT_ENV=test`, snapshot, click a button after approval, confirm the page changed, confirm a redirect to `127.0.0.1:<other port>` is blocked, and confirm teardown leaves no child process.
  - _Requirements: all of 2–7_

- [x] 9. Backend property-based tests: `backend/tests/test_browser_properties.py` (Hypothesis)
  - **URL validator and proxy address check.** For generated hosts, covering IPv4 as dotted, decimal, octal and hex; IPv6, including mapped and scoped forms; IDN; random public and private ranges; ports and suffixes:
    - accepted URLs never resolve to a non-public address;
    - every vector in `browser-urls.json` behaves as listed.
  - **Approval state machine** (`RuleBasedStateMachine`). Rules include propose, approve with the right or a wrong digest, reject, expire, page change, concurrent approve, replay, grant, origin change and crash. Invariants:
    - each action executes at most once;
    - no action executes without approval or a covering grant;
    - `stale`, `rejected` and `expired` actions never execute;
    - `unknown` is terminal;
    - replays are byte-identical.
  - _Requirements: 4.1–4.7, 5.1–5.3, 7.1_

- [x] 10. Contract fixture
  - A pytest test runs a scripted session against the fake server and writes or verifies `shared/fixtures/browser-automation-contract.json`, with normalised IDs and timestamps.
  - _Requirements: 8.4_

- [x] 11. Checkpoint: backend complete
  - The existing backend tests and the new tests pass.
  - Run the opt-in real-Playwright test on this Mac.

## Phase 2: Web client

- [x] 12. Web tool and store
  - Add `frontends/web/src/lib/browser-session.ts`: requests through `service.web`, polling (2 s while busy or pending, 10 s while visible, none when hidden), and the account-change guard, following the `WorkspaceStore` pattern.
  - Add the `browse_web` declaration in `firebase.ts` and the dispatch in `live-voice.ts`. There is no approve operation.
  - _Requirements: 4.3, 7.3, 7.4_

- [x] 13. Web card
  - New trusted kind `browser_session` in `task-cards.ts` and `TaskCards.tsx`, showing:
    - URL and title, and the screenshot `<img>` from a data URL;
    - the step log and the pending-action details;
    - Approve, Reject, Allow on this site, Stop browsing, and Open this page (a plain `rel="noopener noreferrer"` link);
    - the cloud-data notice and the unavailable state.
  - _Requirements: 1.3, 4.8, 6.4, 8.1_

- [x] 14. Web tests: `scripts/check-browser-session.mjs` (jsdom with a fake transport)
  - Replay the contract fixture.
  - The model tool can't approve.
  - The card renders every digest-bound field.
  - The account switch clears state.
  - The unavailable state.
  - `test:browser` verifies the separate `open_chrome` contract.
  - _Requirements: 1.1, 4.3, 4.8, 8.4_

- [x] 15. Checkpoint: web end to end
  - Run the backend and web, sign in, and say "Open example.org and tell me what it says". Snapshot text is used; no approval is needed.
  - Then "click More information": an approval card appears; approve; the page changes.
  - Retry with DevTools offline during the approval.
  - Run `npm run build` and all `test:*` scripts.

## Phase 3: Android and macOS (if D1 approves)

- [x] 16. Android
  - `BrowserSessionStore.kt` follows the `WorkspaceStore.kt` pattern.
  - Add the `browse_web` declaration and dispatch in `VoiceViewModel.kt`, with polling through `OrbitRuntime`.
  - Add the card in `TaskCards.kt`. "Open this page" calls the existing `ChromeActions.openImmediately` with `{action: "open", url}`.
  - Add `BrowserSessionContractTest.kt`, which replays the contract fixture.
  - Run `./gradlew testDebugUnitTest assembleDebug`.
  - _Requirements: 1.3, 8.1–8.4_

- [x] 17. macOS
  - `Features/Browser/BrowserSessionStore.swift`.
  - Add the `browse_web` declaration and dispatch in `VoiceSession.swift`.
  - Add `BrowserSessionCardView.swift`. "Open this page" uses the existing `ChromeActions.shared.launch(ChromeRequest(["action": "open", "url": …]))` with the current target.
  - Add `scripts/check-browser-session.swift`, which replays the contract fixture.
  - Copy `BrowserAutomation.json` in `run-macos.sh`.
  - Run `swift build`.
  - _Requirements: 1.3, 8.1–8.4_

## Phase 4: Docs and acceptance

- [x] 18. Documentation
  - Update `docs/integrations/browser-actions.md`: add the automation section, and correct "FastAPI does not drive browsers".
  - Add the browser endpoints to `docs/architecture/api.md`.
  - Add a host setup section (Node 20+, pinned package, Chrome or `npx playwright install chromium` on Linux).
  - Update `README.md` and `.kiro/steering/product.md`.
  - _Requirements: 2.7_

- [ ] 19. Manual acceptance run (checklist recorded in the doc)
  - Start on Android, approve a click on the Mac card (B5).
  - A site grant, then a cross-origin click (B9).
  - A password field (B8).
  - A redirect to localhost, using a public redirector pointed at `127.0.0.1` (B1).
  - Restart the backend mid-action (B7).
  - "Open this page in my browser" on each platform (B15).
  - `open_chrome` regression on all client implementations.
  - _Requirements: 1.1–8.4, B1–B15_

## Test plan summary

| Layer | Tool | What it proves |
| --- | --- | --- |
| URL and egress properties | Hypothesis (task 9) | No accepted URL or proxied connection reaches a non-public address, across encodings and rebinding |
| Approval state machine | Hypothesis `RuleBasedStateMachine` (task 9) | At-most-once execution; no execution without approval or grant; stale, rejected and expired never run; replay identity |
| Gateway behaviour | pytest + fake MCP server (task 8) | Tool allowlist, screening, sensitive-field guard, limits, locking, isolation, restart handling |
| Real browser | Opt-in pytest with Playwright MCP and Chrome (task 8) | Actual navigation, snapshot refs, approval-gated click, blocked redirect, clean teardown |
| Contract | `browser-automation-contract.json` (task 10) | All clients parse the same responses identically |
| Clients | jsdom check, Android JVM test, Swift check (tasks 14, 16, 17) | Card fields, no approval path in the model tool, account isolation |
| Regression | Existing `test:browser`, `ChromeRequestTest`, `check-browser.swift` | Local Chrome contract is covered |
| End to end | Manual runs (tasks 15, 19) | Real voice flow, cross-device approval, fallbacks |

## Phase iOS (Requirement 9)

- [x] 20. Orbit browser and Chrome hand-off on iOS
  - `ChromeActionsIOS.swift`, Settings row, simulator check of the Orbit browser and the missing-Chrome refusal (24 Nov).
  - _Requirements: 9.1, 9.2, 9.3_
- [ ] 21. Chrome installed on a physical iPhone
  - Open a URL in Chrome and confirm profile and Guest requests are refused.
  - _Requirements: 9.2_
