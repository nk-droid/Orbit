# Implementation plan: Notion integration

Status: Implemented on the backend and all clients; fake-server checks and real discovery are documented, while broader workspace acceptance remains open. See [feature guide](../../../docs/integrations/notion.md).

Ordering rule: every task depends only on earlier tasks. The backend comes first, then web as the first end-to-end client, then Android and macOS with identical behaviour.

**Implementation decisions:** D1–D7 in `design.md` §13. The implementation uses the choices:
- reuse or extract the shared action engine;
- dynamic client registration;
- OAuth only, no bearer MCP tokens;
- the §5.3 blocked list;
- no undo window;
- a 30-minute shared-location window;
- no page summaries.

## Phase 0: Real server behaviour and contracts

- [ ] 1. Spike (partly done: unauthenticated discovery recorded on 21 Nov 2026 in `shared/fixtures/mcp-samples/notion/metadata.json`; the authorized part needs your Notion account): record the real Notion MCP server's behaviour (needs your Notion account and a test workspace; no product code)
  - Create a test workspace with a private page, a teamspace page, a database with a few rows, and a second member account.
  - Run discovery against `https://mcp.notion.com/mcp`: the `401`, `WWW-Authenticate`, and the protected-resource and authorization-server metadata. Save the metadata, without secrets, to `shared/fixtures/mcp-samples/notion/metadata.json`.
  - Register a client with `redirect_uris: ["http://localhost:8000/api/notion/oauth/callback"]`, `token_endpoint_auth_method: "none"` and the grant types `authorization_code` and `refresh_token`. Record whether the localhost redirect is accepted and whether a `client_secret` comes back.
  - Complete one authorization by hand with PKCE and `resource`. Record:
    - the token response shape (`expires_in`, `user_id`, `workspace_id`);
    - that the refresh token rotates;
    - what happens when the previous token, and then an older one, is replayed.
  - With the token, use the Python `mcp` SDK (2025 handshake) to run `tools/list`. Save `shared/fixtures/mcp-schemas/notion.json`, plus one sanitised sample result per mapped tool in `shared/fixtures/mcp-samples/notion/`.
  - Confirm:
    - whether the 2025 handshake works without `Mcp-Name`;
    - the `readOnlyHint` and `destructiveHint` annotations;
    - which `notion-fetch` fields show a page's parent path, location (private, teamspace, shared with guests, published), `last_edited_time` and URL;
    - how a guest, an admin block, `no_access`, a plan-gated tool and `rate_limited` appear (HTTP status, `isError` or `structuredContent.error`);
    - whether the server uses elicitation;
    - whether `revocation_endpoint` and `introspection_endpoint` are advertised.
  - **Stop and report** if a planned capability doesn't exist, or a mapped tool behaves differently.
  - _Requirements: 1.1–1.3, 1.7, 1.12, 2.2, 3.5–3.7, 4.2_
- [x] 2. Shared configuration
  - `shared/config/notion-tool.json`: the tool name `notion`, description, instruction (§8.1 untrusted data, no cross-page copying unless asked, Orbit memory vs Notion memories, discover before `call`), operations and limits.
  - `shared/config/notion-tools.json`: tiers per tool, the blocked list, the raise rules (bulk over 10, private to shared, external attendees), the guard window and warning text, clipping limits, and the allowed URL hosts.
  - `shared/config/notion-intents.json`: intent → tool, argument template, result shaper and card kind, filled in from task 1; the disclosure text and version.
  - _Requirements: 3.1–3.5, 4.1–4.4, 6.1, 6.2, 6.6, 6.7, 8.1_

## Phase 1: Backend

- [x] 3. Shared action engine (D1, revised: Notion has its own engine on the shared helpers; see design §14)
  - If `backend/src/orbit/integrations/actions.py` and `integrations/mcp.py` already exist (from the GitHub or Slack spec), reuse them.
  - Otherwise, extract them from `workspace/gateway.py` and `workspace/transport.py` as the GitHub design §4 describes. Add `provider` to `workspace_actions` with an idempotent `ALTER TABLE`, and make `transport.session()` take an endpoint, headers and a token function.
  - The existing workspace tests and the Google contract replay must pass unchanged.
  - _Requirements: 8.4_
- [x] 4. Notion OAuth (`backend/src/orbit/notion/oauth.py`, `store.py`, `config.py`)
  - Tables `notion_clients`, `notion_connections` and `notion_oauth_states` (§6.1), created idempotently.
  - Discovery with a 24-hour cache and the issuer and `S256` checks; one registration per issuer, stored sealed; state, PKCE and `resource` on the authorize and token requests; the `iss` check; identity from the token response and `notion-get-self`; `wrong_account`.
  - Refresh under a per-connection lock with a re-read inside it, one guarded write, `invalid_grant` terminal, bounded retries for transient errors, and the one-step fallback (§6.3).
  - Disconnect (cancels pending reviews; revocation as a best effort) and Check connection (introspection).
  - `not_configured` when `ORBIT_NOTION_REDIRECT_URI` is missing.
  - Tests: a fake authorization server with rotating refresh tokens that revokes the grant on replay, plus a Hypothesis `RuleBasedStateMachine` for the refresh invariants (Requirement 2).
  - _Requirements: 1.1–1.12, 2.1–2.6_
- [x] 5. Policy, intents and routes (`notion/policy.py`, `intents.py`, `api.py`)
  - Tier resolution with the annotation rules, the blocked list, the run-time raises, the read-only connection check, and the shared-location guard (§8.2).
  - Intents from `notion-intents.json` with result shaping and clipping, screening through `screening.py`, and the error map (§6.4).
  - Routes:
    - `/api/notion/status`, `/connections`, `/connect`, `/oauth/callback`, `/disclosure`;
    - `/api/notion/tool` (status, connections, intent, tools, call, task);
    - `/api/notion/actions…` (approve with digest and user confirmation, cancel, check).

    Every route depends on `current_account` and filters by `uid`. Mutating requests carry an `operationId`.
  - Preview and binding: the backend-resolved title, parent path and location; `last_edited_time` and schema binding; `review_changed`.
  - Reconciliation for the curated writes (§7.3).
  - Tests: a fake Notion MCP server from the recorded schemas; property tests for the tier policy and the URL validator; the action state machine.
  - _Requirements: 3.1–3.7, 4.1–4.5, 5.1–5.7, 6.1–6.6_
- [x] 6. Contract fixture
  - `backend/tests/test_notion_contract.py` writes `shared/fixtures/notion-contract.json` with `ORBIT_UPDATE_FIXTURES=1`, from the real routes against the fakes. It covers connect, every intent, each tier, the guard, `review_changed`, `unknown` and reconcile, and the error codes.
  - _Requirements: 8.2_

## Phase 2: Web (first end-to-end client)

- [x] 7. Web tool and store
  - Add the `notion` declaration in `frontends/web/src/lib/firebase.ts`, the `MODEL_FIELDS` allowlist, and a dispatch branch in `live-voice.ts`.
  - Add `frontends/web/src/lib/notion.ts` (the `NotionStore` from §9).
  - Add the `scripts/check-tool-parity.py` mappings.
  - _Requirements: 7.1, 7.3, 8.5_
- [x] 8. Web cards and setup (setup entry not done; see design §14)
  - `notion_accounts`, `notion_list`, `notion_page`, and `notion_review` with the typed confirmation.
  - Open in Notion; "Notion workspaces" in the account menu; Notion in `configure_orbit` when configured.
  - `npm run test:notion` replays the contract and checks that the model can't approve.
  - _Requirements: 5.1, 5.2, 5.8, 6.6, 7.2, 7.4–7.6_

## Phase 3: Android and macOS

- [x] 9. Android
  - The declaration in `VoiceViewModel.kt` with `modelFields`, the dispatch branch, `NotionStore.kt`, the four cards, `ACTION_VIEW` links, the menu entry and the setup entry.
  - `NotionContractTest.kt` replays the fixture.
  - _Requirements: 7.1–7.6, 8.2_
- [x] 10. macOS
  - The `NotionTool` Swift declaration with `modelFields`, the dispatch branch in `VoiceSession.swift`, `NotionStore.swift`, the four cards, `NSWorkspace.open`, the menu entry and the setup entry.
  - `scripts/run-macos.sh` copies the three config files into the bundle.
  - `scripts/check-notion.swift` replays the fixture.
  - _Requirements: 7.1–7.6, 8.2_

## Phase 4: Docs and acceptance

- [x] 11. Docs and steering
  - Add `docs/integrations/notion.md`: setup, the disclosure, tiers, the guard, errors, and the platform table.
  - Update `docs/architecture/flows.md`, plus the steering files: `product.md` (what exists) and `tech.md` (env, fixture commands).
  - Update the `cross-platform-contracts.md` fixture table.
  - _Requirements: 8.1_
- [ ] 12. Regression and live acceptance (regression done; live acceptance needs a real workspace)
  - Run `python3 scripts/regression.py --all` (shared config changed) and `python3 scripts/check-tool-parity.py`, and build both native clients.
  - Run the live acceptance on the test workspace from task 1:
    - connect;
    - search, read a page and query the database;
    - create a page, comment, update a property, and trash a page with the user confirmation;
    - check that the guard fires after reading a private page;
    - check that a refresh survives 9 hours;
    - approve from a second device.

    Record the results in the integration doc. Don't claim anything that wasn't run.
  - _Requirements: all_

## Phase iOS (Requirement 9)

- [x] 13. Notion card on iOS (simulator, 24 Nov)
  - _Requirements: 9.1_
- [ ] 14. Review and approve a Notion change from the iPhone, including the spoken yes
  - _Requirements: 9.1, 9.2_
