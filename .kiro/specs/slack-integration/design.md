# Design: Slack integration

Status: Planned only. No Slack backend, model tool, connection UI or runtime adapter is implemented.
Workflow: design-first. `requirements.md` and `tasks.md` are derived from this document.

## 1. Goal

By voice or text on web, Android, macOS or iOS, the user can:
- **check** what's happening in Slack: "What did the team say in #launch today?", "Any messages from Priya?";
- **find** channels, people and messages;
- **post** with explicit review: "Tell #launch I'll be 10 minutes late", "Reply in that thread: approved", "DM Sam the link".

## 2. Current state (verified)

**No Slack code exists.** Slack is listed as planned in `README.md`, `docs/features/assistant.md`, `docs/getting-started/onboarding.md`, `shared/config/setup-tool.json` and `.kiro/steering/product.md`.
- The setup instruction tells the model never to offer Slack.
- `SetupStoreTest.kt` and `scripts/check-setup.swift` assert that navigating to `slack` is an error.
- `shared/fixtures/setup.json` contains `slack` as an invalid service.

These tests and fixtures change once Slack is implemented (task 13).

**Reusable pieces in the backend** (`backend/src/orbit/workspace/`):
- OAuth state, PKCE and nonce handling (`auth.py`).
- Fernet sealing (`config.py`).
- The MCP Streamable HTTP transport with safe error mapping (`transport.py`).
- Content screening (`screening.py`).
- The action engine (`gateway.py`): pending review, digest binding, expiry, atomic approval, `unknown` outcomes, MCP elicitation passthrough, and the model-cannot-approve rule.

That code is Google-specific in places: `SERVICES`, `google_connections`, Google ID-token checks and the scope-to-service mapping.

## 3. Slack platform facts (from Slack's docs, Nov 2026)

Summarised from the [Slack MCP server overview](https://docs.slack.dev/ai/slack-mcp-server/):

| Topic | Fact | Design impact |
| --- | --- | --- |
| Endpoint | `https://mcp.slack.com/mcp`, JSON-RPC over Streamable HTTP; no SSE; **no dynamic client registration** | Same transport as Google; fixed endpoint |
| App identity | MCP clients must be a registered Slack app with a **hard-coded app ID**. **Only Marketplace-published or internal apps** may use MCP | Orbit is used as an internal app created in your own workspace. Public distribution needs Marketplace review |
| Auth | Confidential OAuth with `client_id`/`client_secret`. User tokens come from `https://slack.com/oauth/v2_user/authorize` and `oauth.v2.user.access`. PKCE is supported | A backend-held secret, as with Google |
| Admin control | Workspace admins approve and manage MCP clients through app approval | The first connection may wait for admin approval |
| Capabilities | Search messages, files, users and channels; list the user's channels; read channels and threads; send, schedule and draft messages; create conversations; reactions; canvases; user profiles; channel members; file upload (two steps); lists | Slice 1 uses a subset (§5) |
| Scopes (user token) | Search: `search:read.public/.private/.mpim/.im`, `search:read.users`. Read: `channels:history`, `groups:history`, `mpim:history`, `im:history`, `channels:read`, `groups:read`, `im:read`, `mpim:read`. Profiles: `users:read`. Send: `chat:write`. Reactions: `reactions:read/write` | Slice 1 requests only these (§6.2) |
| Rate limits | Same as the Web API, per tool: Tier 2 (20+/min) for user, channel and list searches; Tier 3 (50+/min) for reading channels and threads; special limits for search and send | Per-account limiter plus `Retry-After` handling |
| IP allowlist | If the app sets allowed IP ranges, MCP calls from other IPs fail | Document for deployment |
| Exact tool names and schemas | Not listed in full on the page; file upload uses `slack_get_file_upload_url` and `slack_complete_file_upload` | Task 1 records the real `tools/list` |

**Not yet verified.** Whether Slack accepts an `http://localhost` OAuth redirect URL for this app type. Slack has historically required HTTPS redirect URLs. Task 1 checks this. If HTTPS is required, local development needs an HTTPS tunnel to `localhost:8000`, or a deployed backend (decision D3).

## 4. Architecture

```mermaid
flowchart LR
  subgraph Client["Web, Android, macOS"]
    ST["slack tool (new)<br/>curated intents + generic fallback,<br/>no approve"]
    SC["Slack cards: accounts, messages,<br/>search, message review"]
    CP["Conversation panel<br/>(from Google spec, if built)"]
  end
  subgraph Backend["FastAPI"]
    SAPI["slack/api.py"]
    SOA["slack/oauth.py<br/>user-token OAuth, team + user identity"]
    SINT["slack/intents.py<br/>intent → MCP tool, result shaping,<br/>mention and channel resolution"]
    ENG["integrations/actions.py<br/>(extracted from workspace/gateway.py)<br/>review, digest, approve, undo, unknown"]
    TR["workspace/transport.py (existing)<br/>MCP Streamable HTTP"]
    SCR["screening.py (existing)"]
    DB[("SQLite: slack_connections,<br/>workspace_actions (+provider)")]
  end
  SLK["mcp.slack.com/mcp"]
  ST --> SAPI --> SINT --> ENG --> TR --> SLK
  SAPI --> SOA --> DB
  ENG --> DB
  SINT & ENG --> SCR
  SINT --> SC
```

**One justified refactor.** The provider-neutral parts of `workspace/gateway.py` move into `integrations/actions.py`:
- digest, `validate_schema`;
- the action insert, reconcile, approve, cancel and confirm logic;
- elicitation, `run` and `launch`.

These functions take a small `Provider` interface: `{name, catalog(uid, connectionId), call(uid, connectionId, tool, args, elicitation), is_read(tool), connection(uid, id) -> {revision}}`.
- The Google gateway becomes the first provider and keeps its public routes and behaviour.
- `workspace_actions` gains a `provider` column, defaulting to `'google'` through a lightweight migration with `ALTER TABLE … ADD COLUMN`.

**Why the refactor.** Duplicating approval and `unknown` handling for a second provider would risk the two copies drifting in security-critical code. The Workspace regression checks must pass unchanged, and act as the guard.

The alternative is to copy the gateway into `slack/` (decision D1).

## 5. Capabilities in slice 1

**New Live tool `slack`** (`shared/config/slack-tool.json`). It has curated intents plus the generic fallback that the Google tool has.

| Intent | Parameters | Slack MCP capability | Class |
| --- | --- | --- | --- |
| `status` / `connections` | | (backend) | read |
| `channels` | `query?`, `types?` (public, private, dm, group_dm) | List or search channels | read |
| `people` | `query` (name or email) | Search users | read |
| `read` | `channelId`, `since?` (24 h default), `max≤30` | Read channel | read |
| `thread` | `channelId`, `threadTs` | Read thread | read |
| `search` | `query`, `since?`, `from?`, `in?`, `max≤20` | Search messages | read |
| `send` | `channelId` or `userId` (DM), `text ≤ 4000`, `threadTs?` | Send message | **write, review, undo** |
| `react` | `channelId`, `ts`, `emoji` | Add reaction | **write, review** |
| `schedule` | `channelId`, `text`, `postAtLocal` | Schedule message | **write, review** |
| `tools` / `call` / `task` | as in `google_workspace` | Any discovered tool | read only if allowlisted, otherwise review |

The mapping from intent to tool name and arguments lives in `shared/config/slack-intents.json`. It is filled from the recorded schemas (task 1).
- If a mapped tool is missing or its schema hash changes, the intent returns `unsupported`.

**Blocked in slice 1, even through the generic path:**
- the file upload tools, because the two-step upload needs byte uploads Orbit doesn't support;
- creating conversations or channels;
- writing canvases and lists.

These return `unsupported_in_orbit`. Reading canvases, lists and profiles through the generic path is allowed only if the tool is on the read allowlist.

**Result shaping.** `SlackMessage` is:

```
{channel: {id, name, type}, user: {id, name}, text, ts, threadTs?, replyCount?, permalink?, reactions?}
```

- `text` is converted from mrkdwn to plain text, at most 2000 characters, with user and channel mentions resolved to names by the backend.
- Messages are screened and marked untrusted.

## 6. Accounts and OAuth

### 6.1 Connections

The table is `slack_connections (uid, id, team_id, team_name, slack_user_id, label, scopes, tokens (sealed), revision, status, created_at, updated_at)`. It is unique on `(uid, team_id, slack_user_id)`.

Several Slack workspaces per Orbit account are supported, with the same patterns as Google: label, disconnect, explicit selection, and an ambiguous choice returning `account_selection_required`.

### 6.2 OAuth flow

```mermaid
sequenceDiagram
  actor U as User
  participant C as Orbit client
  participant B as Backend
  participant S as Slack
  U->>C: Connect Slack (accounts card; disclosure accepted)
  C->>B: POST /api/slack/connect {label?}
  B->>B: state (hashed, 10 min), PKCE verifier, sealed payload
  B-->>C: authorizationUrl (slack.com/oauth/v2_user/authorize, user_scope=…, state, code_challenge)
  C->>S: open in browser; user picks workspace and approves (admin approval may be needed)
  S->>B: GET /api/slack/oauth/callback?code&state
  B->>S: oauth.v2.user.access (client_id, client_secret, code, code_verifier, redirect_uri)
  S-->>B: authed_user {id, access_token, scope, refresh_token?, expires_in?}, team {id, name}
  B->>S: auth.test with the user token (verifies team and user)
  B->>B: seal tokens; upsert (uid, team_id, slack_user_id)
  B-->>U: no-store completion page
```

- **Scopes requested** (user scopes only, slice 1): `search:read.public`, `search:read.private`, `search:read.mpim`, `search:read.im`, `search:read.users`, `channels:read`, `groups:read`, `im:read`, `mpim:read`, `channels:history`, `groups:history`, `mpim:history`, `im:history`, `users:read`, `chat:write`, `reactions:read` and `reactions:write`.
  - No `files:*`, `canvases:write` or `lists:write`.
  - Decision D2 can drop private, DM and reaction scopes for a smaller first version.
- **Granted scopes.** The connection records the scopes Slack actually returned. Intents needing a missing scope return `scope_required`.
- **Token rotation.** If Slack returns `refresh_token` and `expires_in`, because token rotation is on for the app, the backend refreshes 60 s before expiry with the same per-connection lock as Google. Otherwise the token is treated as long-lived until revoked. A 401, `invalid_auth` or `token_revoked` response marks the connection as needing reconnection.
- **Reconnect** with the same team and user updates the row. A different Slack user on reconnect is refused (`wrong_account`).
- **Disconnect** calls `auth.revoke` with the user token as best effort, deletes the sealed tokens, and cancels that connection's pending reviews.
- **Configuration** (backend only):
  - `ORBIT_SLACK_CLIENT_ID`, `ORBIT_SLACK_CLIENT_SECRET`, `ORBIT_SLACK_APP_ID`;
  - `ORBIT_SLACK_REDIRECT_URI`, which must exactly match the app's redirect URL;
  - the existing `ORBIT_GOOGLE_TOKEN_KEY` Fernet key, renamed in docs to the integration token key. The old variable name stays supported.

  Without these, Slack status is `not_configured`.

## 7. Posting safely

### 7.1 Review card (`slack_review`)

The card shows:
- the workspace and account label;
- the **destination resolved by the backend**: `#channel-name` (public or private, member count), "Direct message to Sam Lee", or "Thread in #launch: <first 80 chars of the parent>";
- the message as it will appear, with mentions shown as names;
- warnings, each computed by the backend:
  - "Mentions @channel / @here / @everyone, which notifies N people";
  - "Channel has more than 50 members";
  - "Shared with external organisation (Slack Connect)", when Slack reports it;
  - "First time messaging this person";
- for `schedule`, the local post time plus the timezone.

**Broadcast mentions.** `@channel`, `@here` and `@everyone` are **blocked unless** the user turns on "Allow notifying everyone" on that card. That toggle changes the digest.

**Buttons:** **Send**, **Cancel**, then a 10-second **Undo** countdown, then the result with **Open in Slack**.

### 7.2 States

This reuses the action engine. The `slack.send` action goes through:

`pending → sending_scheduled (10 s undo) → sending → succeeded | failed | unknown`, plus `cancelled` and `expired`.

The digest is the hash of the canonical `{connectionId, revision, destination, threadTs, text, allowBroadcast}`.

### 7.3 Unknown outcome and reconciliation

A Slack post isn't idempotent. If the send call times out or the process restarts during `sending`, the action is `unknown`. **Check Slack** (and an automatic one-shot on the next read) reads the destination's latest 20 messages or replies, looking for a message by the connected user with exactly the same text, posted after the action's `sending` time:

| Outcome | Result |
| --- | --- |
| One match | `succeeded (reconciled)`, with its permalink |
| No match | Remains `unknown`. The card says "Not found in the last 20 messages. Check Slack before sending again." |
| Several matches | Remains `unknown`, with links |

Orbit never re-posts automatically.

### 7.4 Model boundary

- The model can call `send`, `react` and `schedule` to **prepare** reviews.
- It can't approve, toggle broadcast, undo or confirm.
- A spoken "yes" isn't approval.
- Slack elicitation forms, if the server sends them, use the existing elicitation passthrough.

## 8. Shared concerns with the other specs

| Concern | Source spec | Use here |
| --- | --- | --- |
| Content-risk disclosure before the first connection | `google-workspace-and-maps` §8 | Generalised to `integration_disclosures (uid, provider, version, accepted_at)`; Slack has its own text and version |
| Conversation panel | `google-workspace-and-maps` §7.3 | Slack cards appear in it, if it's built |
| Device attribution on approvals | `cross-device-task-continuation` | `requestedByDevice` and `decidedByDevice` when the device registry exists, otherwise null |
| Undo window and reconciliation pattern | `google-workspace-and-maps` §6 | Same UI and timing (10 s) |

This spec doesn't require the others to be built first. Where a shared piece doesn't exist yet, the Slack tasks create the minimal version, for example the disclosure table.

## 9. Clients

- **Declarations.** A `slack` tool declaration and dispatch on all client targets, following the existing hand-written pattern. Enums come from `slack-tool.json`.
- **`SlackStore`** follows the `WorkspaceStore` pattern: 4 s polling of status and actions while visible or voice is active, and the account-change guard.
- **Cards:**
  - `slack_accounts`: connect, label, disconnect, select, with admin-approval guidance;
  - `slack_messages`: the read, thread or search result, with **Open in Slack** per message;
  - `slack_review` (§7.1).
- **Open in Slack** uses the permalink Slack returned. It must be https on `*.slack.com` or `app.slack.com`.
  - web: a link;
  - Android: `ACTION_VIEW` without a package, so the Slack app or browser resolves it;
  - macOS: `NSWorkspace.open`.

  Model-built URLs are rejected.
- **Setup and onboarding.** `setup-tool.json` adds `slack` as a connectable service once the backend reports it is configured. The connect action starts OAuth preparation and never completes consent. Shared fixtures and the Android and Swift setup tests are updated (task 13).
- **Menu.** "Slack accounts" in the overflow menu, next to Google accounts.

## 10. Data handling

- Tokens are Fernet-sealed in SQLite, server-only, and never returned to clients or the model.
- Message text is sent to the cloud Live model when the user asks Orbit to read or summarise it. This is stated in the disclosure.
- Read results are kept only as short-lived action payloads, sealed and purged after 24 h, as Google read results are.
- Review payloads are sealed and kept with the action.
- Slack data isn't copied into any other store, index or log. This follows Slack's data-usage terms for API data, as stated in Slack's announcement.
- The OAuth callback query isn't logged; access logging is already disabled by the run script.

## 11. Testing approach

- **Fake Slack MCP server.** In-memory `FastMCP` built from the recorded schema, using the existing pattern.
- **Fake Slack OAuth and Web API.** `httpx.MockTransport` for `oauth.v2.user.access`, `auth.test` and `auth.revoke`.
- **Property tests (Hypothesis):**
  - **mrkdwn to text and mention resolution.** Arbitrary input never yields raw `<@U…>`, `<!channel>` or control characters in the output, and text is never lost beyond the length cap.
  - **Broadcast detection.** Every encoding of `@channel`, `@here` and `@everyone`, including `<!channel>`, `<!here|here>`, `<!subteam^…>` and full-width or zero-width variants, is detected before review.
  - **Send state machine.** At most one post per action; nothing after undo or cancel; `unknown` never re-posts; reconciliation only moves `unknown` to `succeeded`.
  - **Permalink validator.** Only https Slack hosts pass.
- **Refactor guard.** The Workspace regression checks must pass unchanged after the action engine is extracted (task 3).
- **Contract fixtures** shared by all client tests.
- **Live acceptance** in a test workspace with a test channel.

## 12. Risks

| Risk | Mitigation |
| --- | --- |
| Slack requires HTTPS redirect URLs | Task 1 verifies; use an HTTPS tunnel locally, or deploy (D3) |
| Workspace admin must approve the app | Documented; the accounts card shows "Waiting for admin approval" when Slack reports it |
| Tool names or schemas differ from expectations | Recorded schemas, hash checks, `unsupported` fallback |
| Posting to the wrong channel or person | Backend-resolved destination on the review; first-time and size warnings; 10 s undo |
| Mass notification | Broadcast mentions blocked unless toggled on the card |
| Prompt injection in Slack messages | Screening, untrusted marking, review on every write, disclosure |
| Refactor breaks Google | Extraction guarded by the existing tests; Google routes unchanged |
| Rate limits during demos | Per-account limiter, `Retry-After` handling, small page sizes |

## 13. Open decisions

- **D1.** Extract the shared action engine (recommended), or copy the gateway logic into a separate Slack module.
- **D2.** Scopes for slice 1: the full list in §6.2 (recommended), or public channels only (no private, DM or reaction scopes) for faster admin approval.
- **D3.** OAuth redirect for local development, if HTTPS is required: an HTTPS tunnel to `localhost:8000` (recommended), or a deployed backend.
- **D4.** Undo window: 10 s, matching Gmail (recommended), or none.
- **D5.** Include `schedule` and `react` in slice 1 (recommended), or `send` only.
