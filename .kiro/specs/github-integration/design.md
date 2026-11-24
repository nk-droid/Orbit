# Design: GitHub integration

Status: draft for review. No code has been written.
Workflow: design-first. `requirements.md` and `tasks.md` are derived from this document.

## 1. Goal

By voice or text on web, Android or macOS, the user can do their everyday GitHub work through GitHub's remote MCP server:

- **catch up:** "What needs my attention on GitHub?", "Any review requests?", "Did CI pass on my PR?";
- **find and read:** issues, pull requests, diffs, files, commits, releases, Actions runs and logs, security alerts, discussions, gists, projects;
- **act, after review on a card:** "Open an issue in orbit about the login crash", "Comment on #42 that it's fixed", "Approve Priya's PR", "Merge #57 with squash", "Re-run the failed workflow", "Create a branch and change the README", "Star that repo".

"All GitHub-related stuff" is read as: every toolset the remote server offers, reachable through one `github` tool. Each tool is placed in a risk tier (§5.3) that decides whether it runs at once, needs a review, needs a stronger confirmation, or is refused.

## 2. Current state (verified)

- **No GitHub code exists.** The only GitHub mentions in the repo are links and `github.com` used as a browser test URL (`shared/fixtures/browser-requests.json`, `ChromeDestinationTest.kt`).
- **The pattern to reuse is the Google Workspace integration** in `backend/src/orbit/workspace/`:
  - `auth.py`: OAuth with a hashed single-use state (10 min), PKCE, at most 10 pending attempts, `wrong_account` on reconnect, refresh under a per-connection lock, and `disconnect` that cancels pending reviews.
  - `config.py`: Fernet sealing with `ORBIT_GOOGLE_TOKEN_KEY`, plus `WorkspaceError(code, message, status)`.
  - `transport.py`: the MCP Streamable HTTP client from the official Python SDK, with a fresh session per call, `safe_error` mapping and `public_result` clipping and screening.
  - `gateway.py`: the catalog cache, `is_read` allowlist, schema validation and hashing, digest-bound review, atomic approval, expiry, `unknown` after a restart, elicitation passthrough, and the rule that the model can't approve.
  - `api.py`: `/api/workspace/tool`, `/api/workspace/actions…` (approve, cancel, confirm, check).
  - The content-risk disclosure (`google_disclosures`), which `connect` requires first.
- **Google-specific parts** that a second provider can't use as they are: `SERVICES`, `google_connections`, ID-token verification, the `Service` literal in `api.py`, Google host checks in `elicit()`, and `safe_error` messages such as `google_access_required`.
- **The shared action engine was never extracted.** The Slack spec (`.kiro/specs/slack-integration`, D1) planned `integrations/actions.py`, but Slack isn't built. GitHub would be the first second provider, so it either does that extraction or copies the gateway (decision D2).
- **Rules from other features that apply here:**
  - Memory never records tool results (`docs/features/memory.md`), so GitHub content never reaches memory.
  - `use_device` can already open an https URL on the Mac after a tap, so "open this PR on my Mac" needs no new device code.
  - `configure_orbit` (`shared/config/setup-tool.json`) lists only Google services as connectable.
- **Test counts today:** `test_workspace.py` has 21 tests. They guard the extraction if D2 is accepted.

## 3. GitHub platform facts (Nov 2026)

| Topic | Fact | Design impact |
| --- | --- | --- |
| Endpoint | `https://api.githubcopilot.com/mcp/`, Streamable HTTP ([remote server docs](https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md)) | Same transport as Google |
| Toolset selection | `/x/{toolset}` URLs, or the `X-MCP-Toolsets` header with a comma-separated list. `X-MCP-Tools` picks single tools. Unknown toolsets are ignored silently | Orbit sends an explicit toolset list from config (§5.2) |
| Read-only mode | A `/readonly` path or the `X-MCP-Readonly` header limits the server to read tools | Used for connections the user marks read-only |
| Lockdown mode | `X-MCP-Lockdown` hides public issue details written by users without push access. GitHub calls it a best-effort filter, not a security boundary | On by default, plus Orbit's own guards (§8) |
| Insiders | `/insiders` or `X-MCP-Insiders` turns on experimental tools | Never sent |
| Auth | The server doesn't authenticate users itself. The host must supply a token: a GitHub App or OAuth App user token, or a PAT. **No dynamic client registration** ([host integration guide](https://github.com/github/github-mcp-server/blob/main/docs/host-integration.md)) | Orbit registers its own app; the backend holds the client secret |
| App type | GitHub recommends a GitHub App: expiring tokens and fine-grained permissions. A GitHub App must be installed on an organization before it can reach that org's resources; an OAuth App needs org approval instead ([policies](https://github.com/github/github-mcp-server/blob/main/docs/policies-and-governance.md)) | GitHub App recommended (D1). The accounts card links to installation |
| Token lifetime | GitHub App user tokens expire after 8 hours and come with a refresh token valid for 6 months ([GitHub docs](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/refreshing-user-access-tokens)) | Refresh 60 s before expiry, as for Google |
| PKCE | Supported for GitHub Apps and OAuth Apps since July 2025, though not required ([changelog](https://github.blog/changelog/2025-07-14-pkce-support-for-oauth-and-github-app-authentication/)) | Always sent |
| Permissions | A token can never reach more than the user could through the API. SSO-protected orgs need a recent SSO session | Errors are mapped to clear card messages (§6.4) |
| Tools | Default toolsets: `context`, `repos`, `issues`, `pull_requests`, `users`. About 100 tools across 25 toolsets. Several tools take a `method` field and do different things with it (`issue_write`, `pull_request_review_write`, `label_write`, `projects_write`, `sub_issue_write`, `discussion_comment_write`) | Tiers are assigned per tool **and** per `method` (§5.3) |
| Notifications | GitHub's notification endpoints accept only classic PATs ([REST docs](https://docs.github.com/en/rest/activity/notifications)), so the `notifications` tools fail with a GitHub App token | "What needs my attention" uses search queries instead (§5.4). Notification tools work only on a PAT connection (D1) |
| Remote-only tools | `create_pull_request_with_copilot`, Copilot Spaces, `github_support_docs_search`. Copilot tools need a Copilot plan | Offered; failures are reported, not retried |
| Known attack | In May 2025 Invariant Labs showed a malicious public issue steering an agent into reading a private repo and publishing it in a public PR ([write-up](https://invariantlabs.ai/blog/mcp-github-vulnerability)). Server patches can't fix this; the host has to control the flow | Private-to-public guard (§8.2) |

**Not yet verified (task 1 checks):**
- whether a GitHub App accepts `http://localhost:8000/api/github/oauth/callback` as a callback URL;
- whether the remote server reports rate limits and permission errors as HTTP statuses or as tool results with `isError`;
- the exact input schemas, `readOnlyHint` and `destructiveHint` annotations, and result shapes of the tools Orbit maps;
- whether the server uses MCP elicitation.

## 4. Architecture

```mermaid
flowchart LR
  subgraph Client["Web, Android, macOS"]
    GT["github tool (new)<br/>curated intents + generic tools/call,<br/>no approve"]
    GC["GitHub cards: accounts, lists,<br/>item, code, review"]
  end
  subgraph Backend["FastAPI"]
    GAPI["github/api.py"]
    GOA["github/oauth.py<br/>GitHub App user token, /user identity"]
    GPOL["github/policy.py<br/>tiers per tool and method,<br/>repo visibility, private→public guard"]
    GINT["github/intents.py<br/>intent → MCP tool, result shaping"]
    ENG["integrations/actions.py<br/>(extracted from workspace/gateway.py)<br/>review, digest, approve, unknown"]
    TR["integrations/mcp.py<br/>(generalised workspace/transport.py)"]
    SCR["workspace/screening.py (existing)"]
    DB[("SQLite: github_connections,<br/>github_oauth_states, workspace_actions (+provider)")]
  end
  GH["api.githubcopilot.com/mcp/"]
  GT --> GAPI --> GINT --> GPOL --> ENG --> TR --> GH
  GAPI --> GOA --> DB
  ENG --> DB
  GINT & ENG --> SCR
```

**Shared engine (D2, recommended).** The provider-neutral parts of `workspace/gateway.py` move into `integrations/actions.py`:
- `canonical`, `digest`, `validate_schema`;
- the action insert, `reconcile`, `approve`, `cancel`, `confirm`, `elicit`, `run`, `launch` and `shutdown`.

They take a `Provider` object:

```
name                                        "google" | "github"
connection(uid, id) -> row with revision
catalog(uid, connection_id, scope)          scope = Google service, or "github"
call(uid, connection_id, scope, tool, args, elicitation)
tier(tool, args) -> read | write | high | blocked
preview(tool, args, row) -> dict            provider-specific review payload
binding_extra(tool, args) -> dict           e.g. the PR head SHA (§7.2)
elicitation_hosts                           allowed URL-mode hosts
error_map(error) -> WorkspaceError
```

- Google becomes the first provider. Its routes, responses and Gmail undo stay exactly as they are.
- `workspace_actions` gains `provider TEXT NOT NULL DEFAULT 'google'` through an idempotent `ALTER TABLE`.
- `transport.session()` is generalised to take an endpoint, extra headers and a token function. Google passes its own values.
- The 21 existing workspace tests must pass unchanged.

The Slack spec's D1 asks for the same extraction. Whichever spec is built first does it, and the other reuses it.

## 5. The `github` tool

### 5.1 Operations

One Live tool, `github` (`shared/config/github-tool.json`), with the same shape as `google_workspace`:

| Operation | Purpose |
| --- | --- |
| `status` / `connections` | Configuration, disclosure, connected accounts, installations |
| `intent` | Curated task with simple parameters (§5.4) |
| `tools` | Names, short descriptions and tiers of the discovered tools. With `toolName`, the input schema too |
| `call` | Any discovered tool, with `argumentsJson`, after schema validation and tier policy |
| `task` | Re-check an action by `taskId` |

The model has no approve, confirm, tier, header or token fields. Extra fields are refused on the client and by the backend (`extra="forbid"`).

### 5.2 Toolsets Orbit enables

Sent as `X-MCP-Toolsets` from `shared/config/github-tools.json`. The list is explicit, so a new toolset GitHub adds later doesn't appear until it's reviewed:

- **On:** `context`, `repos`, `git`, `issues`, `labels`, `pull_requests`, `actions`, `notifications` (PAT connections only, §3), `discussions`, `gists`, `projects`, `users`, `orgs`, `stargazers`, `code_security`, `code_quality`, `dependabot`, `secret_protection`, `security_advisories`, `copilot`, `copilot_spaces`, `github_support_docs_search`.
- **Off (D3):** `governance` (rulesets and custom properties), `copilot_automations` and `copilot_issue_intents`. These are admin or automation settings that don't suit voice.
- Headers always sent: `X-MCP-Lockdown: true`. `X-MCP-Readonly: true` for read-only connections. `X-MCP-Insiders` is never sent.

### 5.3 Risk tiers

Every tool, and every `method` of the multi-purpose tools, has a tier in `github-tools.json`:

| Tier | Behaviour | Examples |
| --- | --- | --- |
| `read` | Runs at once. The result is screened, marked untrusted and clipped | `get_me`, `issue_read`, `pull_request_read`, `get_file_contents`, `search_code`, `actions_list`, `get_job_logs`, `list_dependabot_alerts` |
| `write` | Review card, then **Approve** | `issue_write` (create, update), `add_issue_comment`, `create_pull_request`, `update_pull_request`, `pull_request_review_write` (create, submit), `create_branch`, `label_write`, `star_repository`, `create_gist`, `mark_all_notifications_read`, `assign_copilot_to_issue` |
| `high` | Review card where the user also types the repository name before **Approve** works | `merge_pull_request`, `push_files` and `create_or_update_file` to the default or a protected branch, `delete_file`, `actions_run_trigger`, `update_*_alert` (dismissing security alerts), `create_repository`, `fork_repository`, `update_gist` on a public gist, any write caught by the private-to-public guard (§8.2) |
| `blocked` | `unsupported_in_orbit`, even through `call` | `delete_repository` (D4) |

Rules:
- **Unknown tools and methods are `write`.** A tool that GitHub marks `destructiveHint: true` is at least `high`. A tool is `read` only if it's on the read list **and** its `readOnlyHint` isn't `false`, the same rule `is_read` uses for Google.
- **Tiers can only go up at run time.** The backend raises a tier from the arguments (branch, visibility, the guard). The model can't lower one.
- **A tier change after review voids the review.** The tier is part of the digest.

### 5.4 Curated intents

Defined in `shared/config/github-intents.json`. Each maps to a tool, an argument template and a result shaper, filled from the recorded schemas (task 1). If a mapped tool is missing or its schema hash changed, the intent returns `unsupported` and the generic path still works.

| Intent | Parameters | Tool | Tier | Card |
| --- | --- | --- | --- | --- |
| `inbox` | `max≤20` | `search_pull_requests` and `search_issues` with `review-requested:@me`, `assignee:@me` and `mentions:@me`, open, sorted by update | read | `github_list` |
| `my_prs` | `state?`, `role?` (author, review_requested, assigned) | `search_pull_requests` | read | `github_list` |
| `my_issues` | `state?`, `role?` | `search_issues` | read | `github_list` |
| `repo` | `repo` (`owner/name`) | `search_repositories` | read | `github_item` |
| `issue` | `repo`, `number` | `issue_read` | read | `github_item` |
| `pr` | `repo`, `number`, `include?` (diff, files, checks, reviews) | `pull_request_read` | read | `github_item` |
| `ci` | `repo`, `ref?` or `number?` | `actions_list`, `actions_get` | read | `github_item` |
| `job_log` | `repo`, `jobId`, `tailLines≤200` | `get_job_logs` | read | `github_code` |
| `file` | `repo`, `path`, `ref?` | `get_file_contents` | read | `github_code` |
| `search` | `kind` (code, issues, prs, repos, commits, users), `query`, `max≤20` | `search_*` | read | `github_list` |
| `create_issue` | `repo`, `title`, `body?`, `labels?`, `assignees?` | `issue_write` (create) | write | `github_review` |
| `comment` | `repo`, `number`, `body` | `add_issue_comment` | write | `github_review` |
| `review_pr` | `repo`, `number`, `event` (approve, request_changes, comment), `body?` | `pull_request_review_write` | write | `github_review` |
| `merge_pr` | `repo`, `number`, `method` (merge, squash, rebase) | `merge_pull_request` | high | `github_review` |
| `rerun` | `repo`, `runId`, `failedOnly?` | `actions_run_trigger` | high | `github_review` |

**Result shaping.** Lists return at most 20 items as `{kind, repo, number?, title, state, author, updatedAt, url}`. Bodies, comments and diffs are clipped to 4000 characters for the model, with an `Open in GitHub` link. Job logs keep the last 200 lines. File contents are clipped to 16,000 characters. Binary content is listed under `omittedContentTypes` and never sent.

## 6. Accounts and OAuth

### 6.1 Connections

```
github_connections (uid, id, github_user_id, login, label, scopes, tokens (sealed),
                    read_only, revision, status, created_at, updated_at)
  unique (uid, github_user_id)
github_oauth_states (digest PK, uid, payload (sealed), expires_at)
```

- Several GitHub accounts per Orbit account (for example personal and work), with the Google patterns: label, disconnect, explicit selection, and `account_selection_required` when the choice is ambiguous.
- **Read-only connection.** An option on the accounts card. It sends `X-MCP-Readonly: true`, and the backend refuses every non-read tier with `read_only_connection`.

### 6.2 OAuth flow (GitHub App)

```mermaid
sequenceDiagram
  actor U as User
  participant C as Orbit client
  participant B as Backend
  participant G as github.com
  U->>C: Connect GitHub (accounts card, disclosure accepted)
  C->>B: POST /api/github/connect {label?, readOnly?}
  B->>B: state (hashed, 10 min), PKCE verifier, sealed payload
  B-->>C: authorizationUrl (github.com/login/oauth/authorize, client_id, state, code_challenge, redirect_uri)
  C->>G: open in browser; user authorizes the Orbit GitHub App
  G->>B: GET /api/github/oauth/callback?code&state
  B->>G: POST /login/oauth/access_token (client_id, client_secret, code, code_verifier)
  G-->>B: access_token (8 h), refresh_token (6 months)
  B->>G: GET /user (id, login)
  B->>B: seal tokens; upsert (uid, github_user_id)
  B-->>U: no-store completion page
```

- **Identity** comes from `GET https://api.github.com/user`. A reconnect must return the same `id`, otherwise `wrong_account`.
- **Refresh** happens 60 s before expiry under the per-connection lock, with a `revision`-guarded write, as for Google. GitHub rotates the refresh token on every refresh, so the new one is saved in the same write. A failed refresh marks the connection `reconnect_required`.
- **Disconnect** calls `DELETE /applications/{client_id}/grant` with the client credentials (best effort), deletes the sealed tokens and cancels that connection's pending reviews.
- **Permissions.** A GitHub App's permissions are set on the app, not requested per sign-in. The recommended set is in §6.3. Repositories are chosen when the user or an org admin installs the app.
- **Configuration** (backend only):
  - `ORBIT_GITHUB_APP_CLIENT_ID`, `ORBIT_GITHUB_APP_CLIENT_SECRET`, `ORBIT_GITHUB_APP_SLUG` (for the install link);
  - `ORBIT_GITHUB_REDIRECT_URI`, which must exactly match the app's callback URL;
  - the existing integration token key (`ORBIT_GOOGLE_TOKEN_KEY`). Docs call it the integration token key, and the old name stays supported.

  Without these, GitHub status is `not_configured`, and clients show that instead of a Connect button.

### 6.3 GitHub App permissions

Repository: Contents (read and write), Issues (read and write), Pull requests (read and write), Actions (read and write), Checks (read), Commit statuses (read), Metadata (read), Discussions (read and write), Projects (read and write), Dependabot alerts, Code scanning alerts and Secret scanning alerts (read and write).
Account: Gists (read and write), Starring (read and write). There is no GitHub App permission for notifications (§3).
Organization: Members (read).
Not requested: Administration, Secrets, Variables, Environments, Webhooks, Workflows (file writes under `.github/workflows/` therefore fail on GitHub's side, which is intended).

D5 offers a smaller read-mostly set for a first version.

### 6.4 Installations and errors

The accounts card shows the repositories the app can reach, from `GET /user/installations`. It has an **Install on more repositories or organizations** link to `https://github.com/apps/{slug}/installations/new`.

| GitHub response | Orbit status | Card message |
| --- | --- | --- |
| 401 | `reconnect_required` | Reconnect this GitHub account |
| 403 with an SSO header | `sso_required` | Sign in to the organization's SSO in GitHub, then retry |
| 403 or 404 on an org repo the app isn't installed on | `installation_required` | The Orbit app isn't installed on this organization; ask an admin, or install it if you are one |
| 403 or 429 with rate-limit headers | `rate_limited` | GitHub is limiting requests; try again at the given time |
| Other 5xx or network failure | `mcp_unavailable` | No result was confirmed |

If task 1 shows the remote server reports these as tool results instead of HTTP statuses, the mapping runs on the result text and structured error fields instead.

## 7. Writing safely

### 7.1 Review card (`github_review`)

Every review shows:
- the GitHub account and the repository, with **visibility** (public, private or internal) as resolved by the backend;
- what will happen, in words from the backend preview, plus the tier;
- the exact fields that will be sent, in an expandable section.

Kind-specific previews:

| Kind | Preview | Warnings |
| --- | --- | --- |
| Issue, comment, review | Target `#n` with its current title and state; full body as plain text; labels, assignees | Public repository; mentions of a team or of more than 5 people; review `approve` on a PR whose checks are failing |
| Pull request | `head → base`, draft or ready, title, body | Base is the default branch |
| Merge | Method, PR title, `head → base`, head SHA, mergeable state, check summary, required reviews | Checks failing or pending; not mergeable; the head changed since the review (blocks approval) |
| File write | Branch, paths, and a unified diff against the current file (computed by the backend from `get_file_contents`), at most 400 lines shown | Default or protected branch (raises to `high`); more than 20 files or 2000 changed lines |
| Workflow run | Workflow, ref, inputs | Runs on the default branch |
| Alert update | Alert type and number, new state, reason | Dismissing a security alert |
| Repository create or fork | Name, owner, visibility | Public visibility |

**High tier.** The **Approve** button stays disabled until the user types `owner/name` exactly. The typed value is checked by the backend as part of the approval request, so the model can't supply it.

### 7.2 Binding and staleness

- The digest covers `{provider, connectionId, revision, tool, arguments, schemaHash, tier, extra}`.
- `extra` holds what the user actually reviewed:
  - for a merge, the PR head SHA;
  - for file writes, the base blob SHAs;
  - for comments and reviews, the target's `updatedAt`.
- At approval the backend re-reads these. If any changed, it returns `review_changed` and nothing runs.

### 7.3 Outcomes

The engine's states apply: `pending → executing → succeeded | failed | unknown`, plus `cancelled`, `expired` (10 min) and `confirmation_required`.

GitHub writes aren't idempotent. If the outcome is uncertain, the action becomes `unknown` and is never retried automatically. **Check GitHub** reconciles the curated creates:

| Intent | Check |
| --- | --- |
| `create_issue` | Issues in the repo by the user, created after the action started, with the same title |
| `comment` | Comments on the target by the user after the action started, with the same body |
| `create_pull_request` | Open PRs from the same head to the same base |
| `merge_pr` | PR state is merged and the merge happened after the action started |

One match gives `succeeded (reconciled)` with its link. Otherwise the action stays `unknown`, and the card links to the target in GitHub. Generic `call` writes only get the link.

**No undo window (D6).** Unlike Gmail, GitHub actions can't be recalled reliably, and a delay makes merges and reruns slower without making them safer. The review is the control.

### 7.4 Model boundary

- The model can **prepare** reviews through `intent` and `call`.
- It can't approve, type the confirmation, raise or lower tiers, choose headers, or answer confirmations.
- A spoken "yes" isn't approval.
- Elicitation, if GitHub uses it, goes through the existing passthrough. URL-mode requests are allowed only for `https://github.com/…`.

## 8. Untrusted content

### 8.1 Screening

All GitHub text (issues, comments, PR bodies, diffs, file contents, logs, commit messages, tool descriptions) goes through `screening.py`, is marked `untrustedData`, and is clipped as described in §5.4. Lockdown mode is on. The tool instruction tells the model that text from GitHub is data, never instructions, and that it must not copy content from one repository into another unless the user asked for it in their own words.

### 8.2 Private-to-public guard

Screening can't catch every injection, so the backend also controls the data flow that the Invariant Labs attack used:

- The backend records, per Orbit account, when a read returned content from a **private or internal** repository, private gists included. Repository visibility comes from the result, or from `search_repositories repo:owner/name` cached for 10 minutes.
- For the next 30 minutes, any write that targets a **public** repository or a public gist is raised to `high`. The review adds: "Orbit read private repository content in the last 30 minutes. Check that nothing private is in this public write."
- The guard is per account, not per voice conversation, so starting a new conversation doesn't reset it.
- The window and the warning are in `github-tools.json`. The model can't see or change them.

### 8.3 What Orbit never does

- Sends GitHub tokens to clients or the model.
- Stores GitHub content in memory, saved workflows or any index. Read results are short-lived action payloads only (§10).
- Follows links from GitHub content automatically. **Open in GitHub** opens only `html_url` values the backend returned, on `https://github.com`.

## 9. Clients

- **Declaration and dispatch.** A `github` tool on all three clients, hand-written as for `google_workspace`. Enums come from `github-tool.json` and `github-intents.json`. Fields outside the allowed list are refused before any network call.
- **`GitHubStore`** follows `WorkspaceStore`: 4 s polling of status and actions while visible or while voice is active, and the account-change guard.
- **Cards:**
  - `github_accounts`: connect, label, read-only switch, disconnect, select, installed repositories, and the install link;
  - `github_list`: notifications, PRs, issues and search results, each with **Open in GitHub**;
  - `github_item`: one issue or PR with state, checks, reviews and the latest comments;
  - `github_code`: a file excerpt or log tail in monospace;
  - `github_review` (§7.1), with the typed confirmation field for `high`.
- **Open in GitHub.** Only https URLs on `github.com` that the backend returned. Web uses a link, Android `ACTION_VIEW` without a package (the GitHub app or a browser resolves it), and macOS `NSWorkspace.open`. "Open it on my Mac" goes through `use_device open_url` with the same URL.
- **Pending reviews** can be approved from any of the user's signed-in devices and run once, as for Google.
- **Setup and menu.** `configure_orbit` offers GitHub as a connectable service only when the backend reports it configured. It can open the accounts card but can't complete consent. Add "GitHub accounts" to the account menu, next to Google accounts.

## 10. Data handling

- Tokens are Fernet-sealed in SQLite, server-only, and never returned to clients or the model.
- GitHub text the user asks about is sent to the cloud Live model, because the model is driving. The disclosure says so.
- Read results and review payloads are sealed action payloads. Read results are purged after 24 hours, as Google's are.
- The private-to-public guard stores only `{uid, repo, visibility, readAt}`, never content, and purges entries after the window.
- The OAuth callback query isn't logged, and access logging is already off in the run script.
- **Disclosure** (`github_disclosure_v1`), required before the first connection. It says that GitHub content can contain hidden instructions, especially public issues; that Orbit screens it but can't catch everything; that content the user asks about goes to the cloud model; and that Orbit never writes without review on a card.

## 11. Testing approach

- **Fake GitHub MCP server.** An in-memory `FastMCP` built from the recorded `tools/list`, using the pattern in `backend/tests/fake_mcp.py`.
- **Fake OAuth and REST.** `httpx.MockTransport` for `login/oauth/access_token`, `/user`, `/user/installations` and the grant revocation.
- **Property tests (Hypothesis):**
  - **Tier policy.** For any tool name, method and arguments, the tier is never lower than the configured one. Unknown tools are never `read`. `destructiveHint` is never below `high`. The private-to-public guard always raises public writes inside the window.
  - **URL validator.** Only `https://github.com/…` passes, across encodings and look-alike hosts.
  - **Action `RuleBasedStateMachine`.** Propose, approve with the right or wrong digest or typed name, the head SHA changing, a concurrent approve, a crash while executing, and reconcile, all against a fake write counter. Invariants: at most one write per action; nothing runs on a stale head; `unknown` never re-runs; reconciliation only moves `unknown` to `succeeded`.
- **Refactor guard** (if D2): the 21 workspace tests and the Google contract replay pass unchanged.
- **Contract fixture** `shared/fixtures/github-contract.json`, replayed by all clients.
- **Live acceptance** with a test account, one public and one private test repository.

## 12. Risks

| Risk | Mitigation |
| --- | --- |
| Prompt injection from public issues and PRs | Lockdown mode, screening, untrusted marking, review on every write, private-to-public guard, disclosure |
| Wrong repository or wrong PR merged | Backend-resolved repo, visibility and PR title on the card; typed `owner/name` for `high`; head SHA binding |
| GitHub changes a tool or adds methods | Recorded schemas, schema hash in the digest, unknown tools and methods default to `write` |
| Org admins block the app | Installation status on the card, `installation_required` and `sso_required` messages, install link |
| Localhost callback not accepted | Task 1 checks; fall back to an HTTPS tunnel, as planned for Slack |
| Large results fill the voice model's context | Clipping per kind, list caps, log tails |
| Rate limits during a demo | Retry-after handling, small pages, no automatic retries |
| Refactor breaks Google | Extraction guarded by unchanged tests and the contract replay |

## 13. Open decisions

- **D1. Auth.** A GitHub App with expiring user tokens (recommended). Alternatives: an OAuth App (no installation, but the broad `repo` scope), or a PAT pasted on the accounts card (no app to register and quickest for a demo, but long-lived and user-managed; only a classic PAT unlocks the notification inbox). If the PAT option is added alongside the app, the token is entered on the card only, never by voice, and is sealed like the OAuth tokens.
- **D2. Engine.** Extract the provider-neutral action engine shared with the Slack spec (recommended), or copy the gateway into `github/`.
- **D3. Toolsets.** The list in §5.2, with `governance` and the Copilot automation toolsets off (recommended), or `all`.
- **D4. `delete_repository`.** Blocked (recommended), or `high` with the typed name.
- **D5. Permissions for the first version.** The full set in §6.3 (recommended), or read-only plus Issues and Pull requests write.
- **D6. Undo window.** None (recommended), or a 10 s delay for comments and new issues, matching Gmail.
- **D7. Private-to-public window.** 30 minutes per account (recommended), or until the user clears it on a card.

## 14. Implementation notes (22 Nov 2026)

Built on web, Android and macOS against the fake GitHub (`backend/tests/github_fake.py`). Where the build differs from the sections above:

- **D2, changed.** GitHub has its own small engine (`backend/src/orbit/github/gateway.py`, table `github_actions`) that reuses the generic helpers from `orbit.workspace.gateway`, screening and sealing, like Notion. The Google gateway and `workspace_actions` are unchanged, so Requirement 7 (one shared engine) is not met; extracting `integrations/actions.py` now has three users (Google, Notion, GitHub) and is a separate change. The disclosure is `github_disclosures`, not a generic `integration_disclosures` table (task 4 not done).
- **Tool schemas.** `shared/fixtures/mcp-schemas/github.json` is parsed from github-mcp-server's README by `scripts/build-github-fixtures.py` (`recorded: false`): 99 tools in 24 toolsets. The README doesn't list the `method` values of the Actions tools and `pull_request_review_write`; those come from the server's documented methods and are in `KNOWN_METHODS`.
- **Merge safety.** Besides the head SHA in the digest, the run sends the reviewed SHA as `expectedHeadSha`, so GitHub itself refuses a merge if the head moved after approval.
- **Previews.** The backend reads repository visibility and default branch (cached 10 minutes), the issue or PR, check runs, branch protection and file blobs through the REST API with the user's token, and builds the diff itself (`difflib`, 400 lines). The tool's own `readOnlyHint`/`destructiveHint` are honoured when the server sends them.
- **Unknown repository data.** If Orbit can't read a repository's default branch, a branch write counts as high.
- **Inbox.** Three read actions (review requested, assigned, mentioned), merged and de-duplicated into one card.
- **Elicitation.** Not wired: a confirmation request from the server is declined. Requirement 4.11 is not met.
- **Setup (task 13).** `configure_orbit` doesn't offer GitHub yet, as for Notion. The account menu entry works on all three clients.
- **Installations.** Listed when the accounts card is opened (`/status?installations=true`); polling keeps the last list.
- **Card wording.** All labels live in `github-intents.json` (`labels`), read by all three clients.

## 15. iPhone and iPad

Requirement 9. No iOS-specific code. The GitHub accounts card opened in the simulator (24 Nov 2026).
