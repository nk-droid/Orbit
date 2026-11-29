# Implementation plan: Slack integration

Status: Planned only. No Slack backend, model tool, connection UI or runtime adapter is implemented.

Ordering rule: every task depends only on earlier tasks. Backend first, then web as the first end-to-end client, then Android and macOS with identical behaviour.

**Before starting:** resolve D1–D5 in `design.md` §13. The plan assumes the recommended choices: extract the shared action engine, use the full slice-1 scopes, use an HTTPS tunnel if Slack needs HTTPS, a 10 s undo, and include `schedule` and `react`.

## Phase 0: Slack app and contracts

- [ ] 1. Spike: create the internal Slack app and record the server's real behaviour (needs your Slack workspace; no product code)
  - Create a Slack app in your test workspace. Record its app ID, and add the slice-1 user scopes and a redirect URL.
  - Verify whether `http://localhost:8000/api/slack/oauth/callback` is accepted. If it isn't, set up an HTTPS tunnel and record the URL pattern (D3).
  - With a test user token, run `tools/list` on `https://mcp.slack.com/mcp`. Save `shared/fixtures/mcp-schemas/slack.json`, plus one sanitised sample result per used tool in `shared/fixtures/mcp-samples/slack/`.
  - Confirm:
    - the token response shape, and whether token rotation applies;
    - the `auth.test` fields;
    - whether results include permalinks, member counts and the Slack Connect (external) flag;
    - how `send` reports success;
    - whether elicitation is used.
  - **Stop and report** if a planned capability doesn't exist.
  - _Requirements: 1.1, 1.2, 4.3_

- [ ] 2. Shared configuration
  - `shared/config/slack-tool.json`: tool name `slack`, description, instruction, intents and their enums, limits, and the warning texts.
  - `shared/config/slack-intents.json`: intent → MCP tool, argument template, result extractor. Filled from task 1.
  - Slack scopes; the read allowlist and the write blocklist (upload, create conversation, canvas and list writes); the disclosure text and version.
  - _Requirements: 2.x, 3.8, 4.1, 5.1, 5.2_

## Phase 1: Backend

- [ ] 3. Extract the provider-neutral action engine (D1)
  - Move the digest, schema validation, action insert, reconcile, approve, cancel, confirm, elicitation, `run` and `launch` logic from `workspace/gateway.py` into `backend/src/orbit/integrations/actions.py` behind a `Provider` interface.
  - The Google gateway becomes the first provider.
  - Add `ALTER TABLE workspace_actions ADD COLUMN provider TEXT NOT NULL DEFAULT 'google'`, run idempotently.
  - **All Workspace checks in `test_workspace.py` must pass unchanged.** Add one test that a pre-migration database still works.
  - _Requirements: 6.1–6.3_

- [ ] 4. Undo window and reconciliation hooks in the engine
  - Add the `sending_scheduled` and `sending` states, the 10 s timer, and Undo, which only works in `sending_scheduled`.
  - On startup, `sending_scheduled` actions become `cancelled` with a "not sent" message.
  - Add a provider hook `reconcile(action) -> succeeded | unknown`.
  - This is the same mechanism the Google spec's Gmail send needs. If that spec is built first, reuse its version.
  - _Requirements: 3.5, 3.7, S14_

- [ ] 5. Integration disclosure
  - Add `integration_disclosures (uid, provider, version, accepted_at)` and `POST /api/integrations/{provider}/disclosure`.
  - Shared with the Google spec. If that spec is built first, reuse it.
  - _Requirements: 5.1_

- [ ] 6. Slack OAuth and connections: `backend/src/orbit/slack/oauth.py`, `store.py`
  - The `slack_connections` table.
  - Connect: hashed state, PKCE, sealed payload, at most 10 pending attempts.
  - Callback: exchange with `oauth.v2.user.access`, verify with `auth.test`, record team and user, seal tokens, and refuse `wrong_account`.
  - Rotation-aware refresh with a per-connection lock.
  - Disconnect with `auth.revoke`.
  - Report `not_configured` without the environment settings.
  - Routes: `GET /api/slack/status`, `POST /api/slack/connect`, `GET /api/slack/oauth/callback`, `POST /api/slack/connections/{id}/label` and `POST /api/slack/connections/{id}/disconnect`.
  - _Requirements: 1.1–1.10_

- [ ] 7. Slack provider and intents: `backend/src/orbit/slack/provider.py`, `intents.py`
  - The MCP session to `mcp.slack.com/mcp` with the user token, reusing `workspace/transport.py`.
  - A catalog cache (10 min) with a schema-hash check.
  - Intents from §5: result shaping, mrkdwn to text, mention and channel resolution, and screening.
  - Destination resolution for reviews: name, type, member count, external flag, and the thread parent excerpt.
  - Broadcast detection and the "Allow notifying everyone" flag in the digest.
  - First-time DM detection.
  - The blocklist and `unsupported_in_orbit`.
  - A per-account limiter with `Retry-After` handling.
  - Reconciliation by reading the latest 20 messages of the destination.
  - Route: `POST /api/slack/tool {operation, intent?, connectionId?, params, operationId}`, plus action routes shared with the engine: `GET /api/integrations/actions`, `.../{id}`, approve, cancel, undo and confirm.
  - _Requirements: 2.1–2.7, 3.1–3.10, 4.1–4.3_

- [ ] 8. Backend tests: `backend/tests/test_slack.py`
  - Use a fake Slack MCP server from the recorded schema and an `httpx.MockTransport` for OAuth and the Web API. Cover:
    - OAuth state, PKCE and replay; `wrong_account` (S2); revoked token (S3); scope gaps;
    - account selection (S11);
    - read shaping and screening (S9);
    - broadcast blocking and the toggle (S4); the large-channel and external warnings;
    - undo (S6); concurrent Send (S8); `unknown` and reconciliation (S7); restart during undo (S14);
    - blocked tools (S10); rate limits (S12);
    - account isolation; no tokens in responses or logs.
  - _Requirements: 1–5_

- [ ] 9. Backend property-based tests: `backend/tests/test_slack_properties.py` (Hypothesis)
  - **mrkdwn to text and mention resolution:** the output never contains raw `<@…>`, `<!…>`, `<#…>` or control characters.
  - **Broadcast detection:** catches every generated encoding, covering `<!channel>`, `<!here|…>`, `<!everyone>`, plain `@here` with Unicode confusables or zero-width characters, and case variants. It never flags text without a broadcast.
  - **Permalink validator:** only https on `*.slack.com` and `app.slack.com`.
  - **Send `RuleBasedStateMachine`:** propose, approve with the right or wrong digest, toggle broadcast, undo, cancel, expire, a concurrent approve, a crash during `sending`, and reconcile, all on a fake post counter. Invariants:
    - at most one post per action;
    - no post after undo or cancel, or with a broadcast but no toggle;
    - `unknown` never re-posts;
    - reconciliation only moves `unknown` to `succeeded`.
  - _Requirements: 2.6, 3.4–3.7, 7.2_

- [ ] 10. Contract fixture
  - Generate and verify `shared/fixtures/slack-contract.json`, covering status, a read, a search, a review with warnings, the undo countdown, success, and the unknown-then-reconciled path.
  - _Requirements: 7.5_

- [ ] 11. Checkpoint: backend complete
  - The existing tests (47 plus any added by other specs) pass, together with the new Slack tests.

## Phase 2: Web (first end-to-end)

- [ ] 12. Web Slack client
  - `lib/slack.ts` (a store, following `WorkspaceStore`).
  - The `slack` declaration in `firebase.ts` and dispatch in `live-voice.ts`, with no approve path.
  - Cards: `slack_accounts` (with the disclosure acceptance and "waiting for admin approval"), `slack_messages`, and `slack_review` (warnings, broadcast toggle, Send/Cancel, Undo countdown, result, Check Slack).
  - "Slack accounts" in the menu.
  - Open in Slack with permalink validation.
  - Add `scripts/check-slack.mjs`: contract replay, the model can't send or toggle broadcast, the countdown and Undo, permalink refusal (S13), and the account switch clearing state.
  - _Requirements: 3.2–3.5, 3.8, 5.1, 7.1–7.3, 7.5_

- [ ] 13. Setup and onboarding update (all clients' shared contracts)
  - Add `slack` to the connectable services in `setup-tool.json` when configured, with instruction text.
  - Update `shared/fixtures/setup.json`, `SetupStoreTest.kt` and `scripts/check-setup.swift`, which currently assert that Slack is an error, so they assert the new configured and unconfigured behaviour.
  - Update the web `setup.ts` and its check.
  - _Requirements: 7.4_

- [ ] 14. Checkpoint: Slack on web
  - In the test workspace: connect, read `#test`, search, prepare "Tell #test hello from Orbit", Undo once, then Send.
  - Try a message containing `@here` and confirm it's blocked until toggled.
  - Simulate an `unknown` outcome and reconcile.
  - Run `npm run build` and all `test:*` scripts.

## Phase 3: Native parity

- [ ] 15. Android
  - `SlackStore.kt`; the `slack` declaration and dispatch in `VoiceViewModel.kt`; cards in Compose.
  - Open in Slack uses `ACTION_VIEW` without a package, after host validation.
  - Add the menu entry, `SlackContractTest.kt` and the updated `SetupStoreTest.kt`.
  - Run `./gradlew testDebugUnitTest assembleDebug`.
  - _Requirements: 7.1–7.5_

- [ ] 16. macOS
  - `Features/Slack/SlackStore.swift`; the declaration and dispatch in `VoiceSession.swift`; SwiftUI cards.
  - Open in Slack uses `NSWorkspace.open` after validation.
  - Add the menu entry. Copy `SlackTool.json` in `run-macos.sh`.
  - Add `scripts/check-slack.swift` and the updated `check-setup.swift`.
  - Run `swift build`.
  - _Requirements: 7.1–7.5_

## Phase 4: Docs and acceptance

- [ ] 17. Documentation
  - Add `docs/slack.md`: creating the internal Slack app, scopes, redirect and tunnel, admin approval, behaviour, limits and data handling.
  - Add the Slack routes to `docs/architecture/api.md`.
  - Remove "Slack remains planned" from `README.md`, `docs/features/assistant.md`, `docs/getting-started/onboarding.md` and `docs/getting-started/running.md`.
  - Update `.kiro/steering/product.md`.

- [ ] 18. Manual acceptance on all three platforms
  - Edge cases S1–S14.
  - Prepare on the phone and send from the Mac card (S8).
  - Regression of the Google Workspace review flow after the engine extraction.

## Test plan summary

| Layer | Tool | What it proves |
| --- | --- | --- |
| Refactor guard | Workspace regression checks unchanged (task 3) | Extracting the engine doesn't change Google behaviour |
| Text and broadcast safety | Hypothesis (task 9) | No raw Slack markup reaches the model; every broadcast encoding is caught; only Slack permalinks open |
| Posting | Hypothesis `RuleBasedStateMachine` (task 9) | At most one post; never after undo or cancel; no automatic re-post from `unknown` |
| Gateway behaviour | pytest + fake Slack MCP + mock Web API (task 8) | OAuth, scopes, selection, warnings, limits, blocklist, isolation |
| Contract | `slack-contract.json` (tasks 10, 12, 15, 16) | All clients render identical cards |
| Setup | Updated setup fixtures and tests (task 13) | Slack is offered only when configured; consent can't be completed by a tool |
| End to end | Manual in a test workspace (tasks 14, 18) | Real OAuth, admin approval, posting, reconciliation, cross-device send |
