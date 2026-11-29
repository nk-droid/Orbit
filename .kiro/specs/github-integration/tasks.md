# Implementation plan: GitHub integration

Status: Implemented on the backend and all clients with fake-server checks; GitHub App configuration and real-provider acceptance remain open. See [feature guide](../../../docs/integrations/github.md).

Ordering rule: every task depends only on earlier tasks. Backend first, then web as the first end-to-end client, then Android and macOS with identical behaviour.

**Implementation decisions:** D1–D7 in `design.md` §13. The implementation uses the choices:
- a GitHub App;
- a provider-local action engine using shared Workspace helpers; optional consolidation remains unchecked;
- the §5.2 toolset list;
- `delete_repository` blocked;
- the full §6.3 permissions;
- no undo window;
- a 30-minute private-to-public window.

## Phase 0: GitHub App and contracts

- [ ] 1. Spike (partly done: the unauthenticated 401 challenge was checked; the authorized part needs your GitHub App and account): create the GitHub App and record the server's real behaviour (needs your GitHub account; no product code)
  - Create a GitHub App with the §6.3 permissions, "Expire user authorization tokens" on, and the callback `http://localhost:8000/api/github/oauth/callback`. Record whether GitHub accepts the localhost callback. If it doesn't, set up an HTTPS tunnel and record the pattern.
  - Install it on a test account with one public and one private test repository.
  - With a test user token and the §5.2 headers, run `tools/list` on `https://api.githubcopilot.com/mcp/`. Save `shared/fixtures/mcp-schemas/github.json`, plus one sanitised sample result per mapped tool in `shared/fixtures/mcp-samples/github/`.
  - Confirm:
    - the token and refresh response shapes, and that the refresh token rotates;
    - the `readOnlyHint` and `destructiveHint` annotations, and the `method` values of the multi-purpose tools;
    - whether 401, 403 (SSO, missing installation), 404 and rate limits arrive as HTTP statuses or as `isError` tool results, and which headers or fields identify them;
    - whether results include `html_url`, repository visibility, the PR head SHA, mergeable state and check status;
    - that the notification tools fail with the app token, as the REST docs say;
    - whether the server uses elicitation.
  - **Stop and report** if a planned capability doesn't exist or a mapped tool behaves differently.
  - _Requirements: 1.1, 1.2, 2.7, 2.9, 3.2_

- [x] 2. Shared configuration
  - `shared/config/github-tool.json`: tool name `github`, description, instruction (untrusted data, no cross-repository copying unless the user asked, discover before `call`), operations and limits.
  - `shared/config/github-tools.json`: toolsets, headers, tiers per tool and per `method`, the blocked list, the branch rule, the guard window and warning text, and the clipping limits.
  - `shared/config/github-intents.json`: intent → tool, argument template, result shaper and card kind, filled from task 1; the disclosure text and version.
  - _Requirements: 2.1–2.7, 3.1–3.6, 5.2, 6.1, 6.2_

## Phase 1: Backend

- [ ] 3. Optional provider-neutral action engine refactor (D2) — not implemented; GitHub has its own engine on the shared helpers, see design §14
  - Move `canonical`, `digest`, `validate_schema` and the action insert, `reconcile`, `approve`, `cancel`, `confirm`, `elicit`, `run`, `launch` and `shutdown` from `workspace/gateway.py` into `backend/src/orbit/integrations/actions.py`, behind the `Provider` interface in design §4.
  - Generalise `workspace/transport.py` into `integrations/mcp.py` (endpoint, headers, token function, error map). Google passes its current values.
  - Add `ALTER TABLE workspace_actions ADD COLUMN provider TEXT NOT NULL DEFAULT 'google'`, run idempotently.
  - **Workspace and Google contract/property checks must pass.** Add one test that a pre-migration database still works.
  - If the Slack spec already did this extraction, reuse it and skip to task 4.
  - _Requirements: 7.1–7.3_

- [ ] 4. Generalise the disclosure — not done; GitHub uses github_disclosures
  - Add `integration_disclosures (uid, provider, version, accepted_at)` and `POST /api/integrations/{provider}/disclosure`. Google keeps `google_disclosures` and its route; reading falls back to it.
  - Shared with the Slack spec. If that spec is built first, reuse it.
  - _Requirements: 6.1_

- [x] 5. GitHub OAuth and connections: `backend/src/orbit/github/oauth.py`, `store.py`, `config.py`
  - The `github_connections` and `github_oauth_states` tables.
  - Connect: hashed state, PKCE, sealed payload, at most 10 pending attempts.
  - Callback: exchange the code, read `GET /user`, refuse `wrong_account`, seal the tokens.
  - Refresh with rotation under the per-connection lock, with the `revision` guard.
  - Disconnect with grant revocation; the read-only flag; the installations list from `GET /user/installations`.
  - `not_configured` without the environment settings.
  - Routes: `GET /api/github/status`, `POST /api/github/connect`, `GET /api/github/oauth/callback`, `POST /api/github/connections/{id}/label`, `.../read-only` and `.../disconnect`.
  - _Requirements: 1.1–1.11_

- [x] 6. Tier policy and private-to-public guard: `backend/src/orbit/github/policy.py`
  - `tier(tool, args)`: the configured tier per tool and `method`, unknown means `write`, `destructiveHint` means at least `high`, the default or protected branch rule, and the read-only connection.
  - The repository visibility cache (10 min) and the guard table `github_private_reads (uid, repo, visibility, read_at)`, with purge.
  - The blocked list with `unsupported_in_orbit`.
  - _Requirements: 3.1–3.5, 5.1–5.3_

- [x] 7. GitHub provider and intents: `backend/src/orbit/github/provider.py`, `intents.py`, `api.py`
  - The MCP session to `api.githubcopilot.com/mcp/` with the user token and the §5.2 headers, through `integrations/mcp.py`.
  - The catalog cache (10 min) with the schema hash check.
  - The error map from design §6.4, using what task 1 recorded.
  - The intents from §5.4, with result shaping and clipping, screening, and the `html_url` allowlist.
  - Review previews from §7.1: backend-resolved target title and state, check summary, mergeable state, and the diff for file writes; warnings; the reviewed state (`extra`) in the digest; `review_changed` at approval.
  - The typed `owner/name` check on approval for `high`.
  - Reconciliation for the curated creates, comments and merges (§7.3).
  - Routes: `POST /api/github/tool`, `GET /api/github/actions`, `GET /api/github/actions/{id}`, and per-action `/approve`, `/cancel`, `/check`. Approve accepts the digest, `via` and typed repository confirmation when required. Generic integration routes are not implemented.
  - _Requirements: 2.1–2.9, 4.1–4.12_

- [x] 8. Backend tests: `backend/tests/test_github.py`
  - Use a fake GitHub MCP server from the recorded schema and an `httpx.MockTransport` for OAuth and REST. Cover:
    - OAuth state, PKCE and replay; `wrong_account` (G1); refresh failure (G2); installation and SSO errors (G3, G4); account selection (G14); read-only (G15);
    - read shaping, clipping (G17) and screening; lockdown and toolset headers on every request; no insiders header;
    - tiers: blocked (G10), unknown tool (G11), unknown method (G12), default branch (G13);
    - reviews: previews and warnings (G6), typed confirmation, stale head (G7), concurrent approval (G8);
    - `unknown` and reconciliation (G9, G18);
    - the private-to-public guard (G5);
    - account isolation; no tokens in responses or logs.
  - _Requirements: 1–6_

- [x] 9. Backend property-based tests: `backend/tests/test_github_properties.py` (Hypothesis)
  - **Tier policy:** for arbitrary tool names, methods, annotations and arguments, the tier is never below the configured one; unknown is never `read`; `destructiveHint` is never below `high`; a public write inside the guard window is always `high`.
  - **URL validator:** only `https://github.com/…` passes, across percent-encoding, user-info, ports, IDN and look-alike hosts.
  - **Action `RuleBasedStateMachine`:** propose, approve with the right or wrong digest or typed name, head SHA change, concurrent approve, crash while executing, and reconcile, all on a fake write counter. Invariants:
    - at most one write per action;
    - nothing runs on a stale head or without the typed name for `high`;
    - `unknown` never re-runs;
    - reconciliation only moves `unknown` to `succeeded`.
  - _Requirements: 3.1–3.4, 4.4–4.9, 5.2, 8.2_

- [x] 10. Contract fixture
  - Generate and verify `shared/fixtures/github-contract.json`, covering status, the inbox, a PR with checks, a file excerpt, a `write` review, a `high` merge review with failing checks, `review_changed`, success, and the unknown-then-reconciled path.
  - _Requirements: 8.5_

- [x] 11. Checkpoint: backend complete
  - `cd backend && .venv/bin/python -m pytest -q -p no:cacheprovider` passes, with the existing tests unchanged.

## Phase 2: Web (first end-to-end)

- [x] 12. Web GitHub client
  - `lib/github.ts` (a store following `WorkspaceStore`).
  - The `github` declaration in `firebase.ts` and dispatch in `live-voice.ts`, with no approve or confirmation path.
  - Cards: `github_accounts` (disclosure, install link, read-only switch), `github_list`, `github_item`, `github_code`, and `github_review` (warnings, diff, typed confirmation for `high`, Approve/Cancel, result, Check GitHub).
  - "GitHub accounts" in the account menu. Open in GitHub with URL validation.
  - Add `scripts/check-github.mjs` and `"test:github"` in `package.json`: contract replay, the model can't approve or type the confirmation, URL refusal (G16), and the account switch clearing state. Add `github` keys to `WEB_CHECKS` in `scripts/regression.py`.
  - _Requirements: 4.2–4.4, 4.10, 6.1, 8.1–8.3, 8.5_

- [ ] 13. Setup and onboarding (shared contracts) — not done; see design §14
  - Add `github` to `configure_orbit` as a connectable service when configured, with instruction text.
  - Update `shared/fixtures/setup.json`, `frontends/web/scripts/check-setup.mjs`, `SetupStoreTest.kt` and `scripts/check-setup.swift`.
  - _Requirements: 8.4_

- [ ] 14. Checkpoint: GitHub on web
  - With the test account: connect, ask "what needs my attention", read a PR with checks, read a file, create an issue in the private repo, comment on it, and merge a test PR with the typed name.
  - Read the private repo, then ask to comment on the public repo, and confirm the guard raises it to `high`.
  - Push a commit to a PR after its merge review is shown, and confirm `review_changed`.
  - Run `npm run build` and all `test:*` scripts.

## Phase 3: Native parity

- [x] 15. Android
  - `GitHubStore.kt`; the `github` declaration and dispatch in `VoiceViewModel.kt`; Compose cards.
  - Open in GitHub uses `ACTION_VIEW` without a package, after validation.
  - Add the menu entry, `GitHubContractTest.kt` and the updated `SetupStoreTest.kt`.
  - Run `./gradlew testDebugUnitTest assembleDebug compileReleaseKotlin`.
  - _Requirements: 8.1–8.5_

- [x] 16. macOS
  - `Features/GitHub/GitHubModel.swift` (pure rules), `GitHubStore.swift`; the declaration and dispatch in `VoiceSession.swift`; SwiftUI cards (use `ObservableObject` and `@StateObject`, not `@State` macros).
  - Open in GitHub uses `NSWorkspace.open` after validation.
  - Add the menu entry. Copy the GitHub config files into the bundle in `run-macos.sh`.
  - Add `scripts/check-github.swift` and its `SWIFT_CHECKS` entry, and update `check-setup.swift`.
  - Run `swift build` and `./scripts/run-macos.sh --build-only`.
  - _Requirements: 8.1–8.5_

## Phase 4: Docs and acceptance

- [x] 17. Documentation
  - Add `docs/integrations/github.md`: creating the GitHub App, permissions, callback and tunnel, installing on orgs, SSO, toolsets and tiers, the private-to-public guard, limits and data handling.
  - Add the GitHub routes to `docs/architecture/api.md`, and a row to the integrations table in `docs/README.md`.
  - Update `README.md`, `docs/features/assistant.md`, `docs/getting-started/onboarding.md`, `docs/getting-started/running.md` and `backend/.env.example`.
  - Update `.kiro/steering/product.md` with the GitHub safety rules.

- [ ] 18. Manual acceptance on all client implementations
  - Edge cases G1–G18.
  - Prepare a merge on the phone and approve it on the Mac (G8).
  - "Open that PR on my Mac" through `use_device`.
  - Regression of the Google Workspace review flow after the engine extraction.
  - Full regression: `python3 scripts/regression.py --all --real`.

## Test plan summary

| Layer | Tool | What it proves |
| --- | --- | --- |
| Refactor guard | Existing Google tests unchanged (task 3) | Extracting the engine doesn't change Google behaviour |
| Tier and flow safety | Hypothesis (task 9) | No tool runs below its tier; public writes after private reads always need the typed name; only GitHub URLs open |
| Actions | Hypothesis `RuleBasedStateMachine` (task 9) | At most one write; nothing on a stale head; no automatic re-run from `unknown` |
| Gateway behaviour | pytest + fake GitHub MCP + mock REST (task 8) | OAuth, headers, selection, errors, previews, guard, isolation |
| Contract | `github-contract.json` (tasks 10, 12, 15, 16) | All clients render identical cards |
| Setup | Updated setup fixtures and tests (task 13) | GitHub is offered only when configured; consent can't be completed by a tool |
| End to end | Manual with a test account (tasks 14, 18) | Real OAuth, installation, reads, reviews, merges, guard, cross-device approval |

## Phase iOS (Requirement 9)

- [x] 19. GitHub card on iOS (simulator, 24 Nov)
  - _Requirements: 9.1_
- [ ] 20. Review and approve a GitHub change from the iPhone
  - _Requirements: 9.1, 9.2_
