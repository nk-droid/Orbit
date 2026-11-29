# Implementation plan: Google Workspace and Maps

Status: Implemented across backend and clients; live read, Maps and Gmail-send evidence is documented, with broader provider write acceptance open. See [feature guide](../../../docs/integrations/google-workspace.md).

Ordering rule: every task depends only on earlier tasks. Following decision D6, Maps comes first, because it needs only an API key. Gmail and Chat follow once preview access and OAuth are configured. Native parity follows each web slice.

**Implementation decisions:** D1–D6 in `design.md` §14. The implementation uses the choices: REST send with undo, Grounding Lite, a session-only conversation panel, Model Armor optional and off, recipients resolved from Gmail history, and the build order Maps → Gmail → Chat → native → Calendar.

## Phase 0: Configuration and contracts

- [x] 1. Shared configuration
  - `shared/config/maps.json`:
    - tool name `google_maps`, description and instruction (disclosure line, no invented directions, ask for an area when location is missing);
    - operations, limits, rate limits;
    - allowed Maps URL hosts.
  - `shared/config/workspace-intents.json`: intent → MCP tool, argument template, result extractor, card kind.
  - Update `shared/config/workspace-tool.json`: add `operation=intent`, plus instruction text for intents, recipient confirmation and the 10 s undo.
  - Update `google-workspace.json` `readTools` to the current Gmail and Chat tool lists.
  - Add the disclosure text and version.
  - _Requirements: 1.3, 5.1–5.6, 6.2, 8.1_

- [ ] 2. Record real tool schemas (needs your credentials; can run in parallel with the Maps work)
  - **Maps:** with `ORBIT_MAPS_API_KEY` (or the Demo Key), run `tools/list` on `mapstools.googleapis.com/mcp` and save `shared/fixtures/mcp-schemas/mapstools.json`.
  - **Gmail and Chat:** after OAuth and preview access, run `tools/list` with a test account and save `gmail.json` and `chat.json`.
  - Record one sanitised sample result per used tool, with no personal data, into `shared/fixtures/mcp-samples/`.
  - **Stop and report** if a mapped tool or field doesn't exist.
  - _Requirements: 1.3_

## Phase 1: Maps vertical (backend → web)

- [x] 3. Backend Maps client: `backend/src/orbit/maps/`
  - `client.py`: a Streamable HTTP MCP session with `X-Goog-Api-Key`, a tool allowlist, and a schema-hash check against the fixture.
  - `shape.py`: Place, Route and Weather payloads that keep the summary, citations and attribution.
  - `limits.py`: per-account hourly and daily counters in SQLite, plus a process concurrency cap.
  - `api.py`: `POST /api/maps/tool {operation, operationId, params, nearMe?}`. Location isn't persisted or logged.
  - Map Maps URLs from `resolve_maps_urls`.
  - Return `not_configured` without a key.
  - _Requirements: 5.1–5.7, 7.2_

- [x] 4. Backend Maps tests
  - A fake mapstools FastMCP server built from the recorded schema covers:
    - page-size and detail caps;
    - traffic only on request;
    - reuse of the route token;
    - only the requested weather kinds;
    - rate limits (W10);
    - a missing key (W12);
    - no location in the database or logs (assert by capturing logging);
    - the schema-mismatch error.
  - Hypothesis:
    - location rounding (never more precise than 0.01°);
    - the Maps URL validator (only allowed hosts and https).
  - _Requirements: 5.x, 6.5, 7.2_

- [x] 5. Web: Maps tool, location and cards
  - Add the `google_maps` declaration in `firebase.ts` and the dispatch in `live-voice.ts`.
  - `lib/location.ts` uses coarse geolocation with explicit prompting and rounding.
  - Add the `places` and `route` cards (sources right after the summary, Google Maps links, attribution, Open in Google Maps).
  - Add **About Google content** to the menu.
  - Add the location step in `setup.ts` and `setup-tool.json`.
  - _Requirements: 6.1, 6.3, 6.5, 7.1, 7.3, 7.4_

- [x] 6. Web Conversation panel
  - An in-memory list of input and output transcription segments and card references per `LiveVoice` session, opened from the menu and from "Sources" on Maps cards.
  - It is cleared on `stop()` when a session ends, and on sign-out.
  - _Requirements: 6.4_

- [x] 7. Web Maps checks: `scripts/check-maps.mjs`
  - Contract replay.
  - Sources come directly after the summary.
  - The disclosure flag is honoured once per session.
  - Model-built URLs are refused (W11).
  - Location denial (W9).
  - The panel clears on session end (W14).
  - _Requirements: 6.1–6.5, 7.3, 9.2_

- [ ] 8. Checkpoint: Maps on web
  - With the key configured, ask "Find coffee near me" and "How long to drive from here to the airport at 8 am?". Check the cards, sources, spoken disclosure and Conversation panel.
  - Run `npm run build` and all `test:*` scripts.

## Phase 2: Gmail vertical (needs OAuth, preview access and task 2)

- [x] 9. Prerequisites in the existing gateway
  - Add the catalog cache (§5). `get_tool` and `approve` use it, with re-listing on a hash mismatch.
  - Add the disclosure acceptance table and `POST /api/google/disclosure`. `/google/connect` refuses with `disclosure_required` until it is accepted.
  - The existing tests must pass unchanged.
  - Add tests for cache invalidation on reconnect and relabel, and for the disclosure gate (W13).
  - _Requirements: 1.1, 1.4, 8.1, 8.2_

- [x] 10. Intent layer: `backend/src/orbit/workspace/intents.py` and route `POST /api/workspace/tool` with `operation=intent`
  - Template-based argument building, validated against the cached schema.
  - Result extractors that produce `MailThreadSummary` and `MailMessage`, with HTML converted to text using a safe stdlib parser.
  - Screening.
  - `unsupported` on a missing tool or changed schema (W7).
  - Intents: `mail.check`, `mail.search`, `mail.read`, `mail.resolve_recipient`, `mail.draft` (a review through the existing pending action).
  - _Requirements: 1.3, 2.1–2.5, 3.1_

- [x] 11. Gmail send: `backend/src/orbit/workspace/gmail_send.py`
  - The MIME builder (§6.3), with the Orbit Message-ID and reply headers fetched by the backend.
  - The `gmail.send` action kind added to `workspace_actions`, with the new states `sending_scheduled` and `sending`.
  - The 10 s undo timer, which survives a client disconnect but not a backend restart. On restart, scheduled actions become `cancelled`: nothing was sent, and the user is told.
  - REST `drafts.create` then `drafts.send` through `httpx` with the connection's access token.
  - `unknown` on timeouts, and reconciliation through `messages.list q=rfc822msgid:`.
  - The first-time recipient flag.
  - _Requirements: 3.2–3.10_

- [x] 12. Gmail backend tests
  - A fake gmail MCP server built from the fixture, plus an `httpx.MockTransport` Gmail REST fake, covering:
    - recipient candidates come only from real messages (W1);
    - header injection is rejected (W2);
    - undo creates nothing (W3);
    - a timeout gives `unknown`, then reconciliation to `succeeded` or `failed` (W4);
    - concurrent Send runs once (W5);
    - injected content is screened (W6);
    - draft-only mode (D1).
  - Hypothesis:
    - MIME round trip and no header injection for arbitrary Unicode and adversarial input;
    - recipient extraction never invents addresses;
    - a `RuleBasedStateMachine` for send: at most one `drafts.send`, never after undo or cancel, no automatic resend from `unknown`, and `succeeded` is never downgraded.
  - _Requirements: 3.x_

- [x] 13. Web mail cards and tool
  - Add `operation=intent` to the `google_workspace` declaration.
  - Cards: `mail_list`, `mail_thread`, and `email_review` (with first-time flags, Send/Cancel, the Undo countdown, then the result with Open in Gmail, and Check Gmail when `unknown`).
  - Add the disclosure acceptance UI on the Google accounts card.
  - Extend `scripts/check-workspace.mjs` with contract replay, the countdown and Undo, the model having no Send, and the disclosure gate.
  - _Requirements: 2.x, 3.2, 3.3, 3.5, 3.7, 8.1, 9.2_

- [ ] 14. Checkpoint: Gmail on web
  - With a test Google account: check unread, read one, resolve a recipient, prepare an email to yourself, Undo once, then Send.
  - Simulate an unknown outcome with the test hook and reconcile.

## Phase 3: Chat vertical

- [x] 15. Chat intents
  - `chat.spaces`, `chat.read`, `chat.search`, and `chat.send` (a review through the existing pending action).
  - The conversation name is resolved by the backend.
  - The missing Chat app is detected and reported as a setup problem (W8).
  - Elicitation passthrough is unchanged.
  - Add backend tests with a fake chat MCP server.
  - _Requirements: 4.1–4.5_

- [x] 16. Web chat cards (the live checkpoint below is still open)
  - Add the `chat_messages` and `chat_review` cards, with checks.
  - Checkpoint: post to a test space after review.
  - _Requirements: 4.x, 9.3_

## Phase 4: Native parity (Android, then macOS)

- [x] 17. Android
  - Add the `google_maps` declaration and `intent` in `VoiceViewModel.kt`.
  - `LocationHelper.kt` uses `ACCESS_COARSE_LOCATION` in the manifest, with a runtime request on the first "near me".
  - Add the cards in `TaskCards.kt` and `WorkspaceCards.kt`.
  - "Open in Google Maps" sends `ACTION_VIEW` without a package, after host validation.
  - Add the Conversation panel, About Google content, the location setup step, and the disclosure acceptance.
  - Add JVM contract tests for mail, chat and maps.
  - Run `./gradlew testDebugUnitTest assembleDebug`.
  - _Requirements: 9.1, 9.2_

- [x] 18. macOS
  - Add the declarations in `VoiceSession.swift`.
  - `LocationHelper.swift` uses CoreLocation, with `NSLocationUsageDescription` in `Info.plist`.
  - Add the SwiftUI cards. "Open in Google Maps" uses `NSWorkspace.open` after host validation.
  - Add the Conversation panel, menu item, setup step and disclosure.
  - Copy `Maps.json` and `WorkspaceIntents.json` in `run-macos.sh`.
  - Add `scripts/check-google-cards.swift` for contract replay.
  - Run `swift build`.
  - _Requirements: 9.1, 9.2_

## Phase 5: Calendar (phase 2 scope; separate approval)

- [ ] 19. Calendar intents
  - `calendar.agenda`, `calendar.free`, and `calendar.create` (a review, with the location from a selected Maps place).
  - Cards and tests on all clients.
  - _Requirements: design §10_

## Phase 6: Docs and acceptance

- [x] 20. Documentation
  - Update `docs/integrations/google-workspace.md`: intents, Gmail send through REST, the undo window, reconciliation, Chat, and the disclosure.
  - Add `docs/integrations/google-maps.md`: setup, the key, limits, attribution, location, and the Conversation panel.
  - Update `docs/architecture/api.md`, `README.md` and `.kiro/steering/product.md`.

- [ ] 21. Manual acceptance on all client implementations
  - Edge cases W1–W14.
  - A cross-device check: prepare an email on the phone and send it from the Mac card (W5).
  - Regression of the generic `tools`/`call` path and existing review cards.

## Implementation notes (19 Nov 2026)

Built with decisions D1 to D6 as recommended. Open: tasks 2 (live recording), 8, 14, the 16 checkpoint and 21 need credentials or hands-on acceptance. Task 19 (Calendar) was not started because it needs separate approval.

- **Fixtures are not recorded.** No Maps key, OAuth client or Workspace preview access exists on the build machine. `scripts/build-mcp-fixtures.py` writes `shared/fixtures/mcp-schemas/*` and `mcp-samples/*` from Google's published reference, marked `"recorded": false`. Hash checks only warn until a recording sets it to true. The live `inputSchema` is still validated at runtime.
- **Field casing.** Orbit sends camelCase as published. `maps/client.py:conform()` renames to snake_case if the live schema declares it. Shapers read both.
- **Place names.** The published place view has no name field, so names come from the summary's `[n]` citation text. This is an inference to confirm on the first live answer.
- **Route link.** `compute_routes` returns no URL, so the backend builds the Open in Google Maps link with Google's documented directions URL scheme. Maps links are accepted only on the four Google Maps hosts over https.
- **Gateway.** Catalog cache TTL is 10 minutes; approval lists tools fresh. The disclosure gate required one edit to the existing `tests/test_workspace.py` `setup` fixture (it inserts `google_disclosures` rows). No existing assertion changed.
- **Gmail send.** New action tool `gmail.send` with statuses `sending_scheduled` and `sending`. `ORBIT_GMAIL_SEND=draft_only` selects the D1 alternative. A restart turns `sending_scheduled` into `cancelled` and `sending` into `unknown`.
- **Check script name.** Task 7's web check is `scripts/check-google.mjs` (`npm run test:google`), covering Maps, mail and chat together.
- **Setup `location` step** sits after `screen` and before `done`, is optional, and is not part of readiness. This changed `check-setup.mjs`, `check-setup.swift` and `SetupStoreTest.kt`.
- **Android naming.** The transcript class is `SessionRecord` because `Conversation` clashes with the LiteRT-LM class.
- **macOS.** `@State` cannot compile with the command-line toolchain here (no SwiftUI macro plugin), so the panel state lives in an `ObservableObject`.
- **Not verified:** nothing has run against real Google, and Android and macOS UI were compiled and unit-checked but not run on a device.

## Test plan summary

| Layer | Tool | What it proves |
| --- | --- | --- |
| MIME and send | Hypothesis (task 12) | No header injection; exact round trip; at most one send; undo and cancel never send; `unknown` never resends |
| Recipients | Hypothesis (task 12) | Only addresses present in real messages |
| Maps | Hypothesis (task 4) | Location rounding, URL host validation |
| Gateway | pytest + fake MCP servers built from recorded schemas (tasks 4, 9, 12, 15) | Intent mapping, caps, limits, screening, `unsupported` fallback, cache invalidation, disclosure gate |
| Gmail REST | `httpx.MockTransport` (task 12) | Create, send, timeout and reconcile paths |
| Regression | Workspace regression checks | Generic gateway unchanged |
| Contract | Shared fixtures (tasks 7, 13, 17, 18) | All clients render the same cards |
| UI | jsdom checks; native contract checks | Sources placement, disclosure, Undo countdown, model can't send |
| Live | Manual with test accounts (tasks 8, 14, 16, 21) | Real Google behaviour, attribution, cross-device approval |

## Phase iOS (Requirement 10)

- [x] 22. Google on iOS (shared code, system-browser sign-in, CoreLocation)
  - _Requirements: 10.1, 10.2, 10.3_
- [ ] 23. Real account check on iOS once the OAuth client and Maps key exist
  - _Requirements: 10.1_

## Revision: REST transport (design §16)

- [x] 24. `workspace/rest.py` tools for Gmail, Calendar, Docs, Sheets and Chat; `transport` dispatch with `ORBIT_GOOGLE_TRANSPORT`; `tests/test_google_rest.py`; the limiter test runs in both modes.
- [x] 25. Live check with two real accounts: reads on every service, curated mail and chat cards, writes stop at a pending review.
- [ ] 26. One approved write per service against a test resource, from a client's review card.
- [x] 27. Google Drive with full access (`drive` scope): REST tools, read views, named targets on reviews, clients' service lists and link hosts, tests.
- [ ] 28. Add the Drive scope and API in Google Cloud, reconnect both accounts, and run one read and one reviewed write on Drive.

