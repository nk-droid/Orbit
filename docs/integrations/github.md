# GitHub

Orbit can catch you up on GitHub, read issues, pull requests, files, CI and logs, and make changes after you review them, through GitHub's remote MCP server (`https://api.githubcopilot.com/mcp/`). It works the same way on web, Android and macOS. Spec: `.kiro/specs/github-integration/`.

**Status (22 Nov 2026):** built and tested against a fake GitHub. It hasn't been run against real GitHub yet; see [What hasn't been verified](#what-hasnt-been-verified).

## Set up

### 1. Create a GitHub App

On GitHub: **Settings → Developer settings → GitHub Apps → New GitHub App** (or `https://github.com/settings/apps/new`).

- **Name:** anything, for example "Orbit (Ada)". The URL name becomes the app's *slug*.
- **Homepage URL:** any URL, for example `http://localhost:5173`.
- **Redirect URI** (called "Callback URL" on older versions of the form), under **Identifying and authorizing users**: `http://localhost:8000/api/github/oauth/callback`. Leave **Allow wildcard matching** off, and save the app. It must match `ORBIT_GITHUB_REDIRECT_URI` exactly if you change it. If GitHub won't accept localhost, use an HTTPS tunnel (ngrok, Cloudflare Tunnel) and set the variable to `https://<tunnel>/api/github/oauth/callback`.
- **Expire user authorization tokens:** on. Tokens then last 8 hours and are refreshed automatically.
- **Webhook:** off (untick **Active**).
- **Permissions** (design §6.3):
  - Repository: Contents, Issues, Pull requests, Actions, Discussions and Projects read and write; Checks, Commit statuses and Metadata read; Dependabot alerts, Code scanning alerts and Secret scanning alerts read and write.
  - Account: Gists and Starring read and write.
  - Organization: Members read.
  - Not requested: Administration, Secrets, Variables, Environments, Webhooks, Workflows. Writing under `.github/workflows/` is refused by GitHub, as intended.
- **Where can this app be installed:** your choice ("Only on this account" is enough to start).

Then **Generate a new client secret**.

### 2. Configure the backend

In `backend/.env` (see `backend/.env.example`):

```sh
ORBIT_GITHUB_APP_CLIENT_ID=Iv23...        # the app's Client ID
ORBIT_GITHUB_APP_CLIENT_SECRET=...         # the secret from step 1
ORBIT_GITHUB_APP_SLUG=orbit-ada            # github.com/apps/<slug>
```

Tokens are encrypted with `ORBIT_GOOGLE_TOKEN_KEY`, which Google and Notion already use. Restart the backend and rebuild the native apps (the GitHub config is copied in at build time).

### 3. Install and connect

1. Install the app on the repositories or organizations you want (`https://github.com/apps/<slug>/installations/new`, also linked from the card). An organization admin may need to approve it.
2. In Orbit: account menu → **GitHub accounts** → read the notice → **I understand** → **Add GitHub account** → **Continue with GitHub ↗**, and authorize.
3. Back in Orbit, **Refresh accounts and changes**. The card lists where the app is installed. You can connect several GitHub accounts and mark any of them read-only.

## What you can ask

| Request | What runs | Card |
| --- | --- | --- |
| "What needs my attention on GitHub?" | `search_pull_requests` (review requested) and `search_issues` (assigned, mentioned) | List |
| "My open PRs" / "My issues" | `search_pull_requests` / `search_issues` | List |
| "Show issue 42 in ada/site" | `issue_read` (issue and comments) | Item |
| "Did CI pass on PR 57?" | `pull_request_read` (PR, check runs, reviews, comments) | Item |
| "Latest CI runs in ada/site" | `actions_list` | Item |
| "Show the log of job 123" | `get_job_logs` (last 200 lines) | Code |
| "Read README.md in ada/site" | `get_file_contents` (16,000 characters) | Code |
| "Search code for parseConfig" | `search_code` (also issues, PRs, repos, commits, users) | List |
| "Open an issue about the login crash" | `issue_write` (create) | Review |
| "Comment that it's fixed" | `add_issue_comment` | Review |
| "Approve Priya's PR" | `pull_request_review_write` | Review |
| "Merge #57 with squash" | `merge_pull_request` | Review, type `owner/name` |
| "Re-run the failed jobs" | `actions_run_trigger` | Review, type `owner/name` |

Anything else GitHub's server offers is reachable through discovery (`operation=tools`, then `call`), under the same rules.

**Several items in one request.** Reads in one turn run in parallel, at most 3 per connection, and approved changes run one at a time (GitHub's secondary limits). Changes prepared together appear on a **Pending changes** card. **Approve all** covers the ones a tap can approve; changes that need the typed `owner/name` stay on their own card. A spoken yes never approves a GitHub change. The private-to-public guard is checked again at approval, so a public write prepared in the same turn as a private read gets the higher tier. See [parallel tool calls](../features/parallel-tools.md).

## Risk tiers

Every tool, and every `method` of the multi-purpose tools, has a tier in `shared/config/github-tools.json`:

- **Read** runs at once. Results are screened, marked untrusted, clipped, and purged after 24 hours.
- **Write** shows a review card: account, repository and visibility, a plain description, kind-specific details and warnings, and the exact fields. Nothing changes until you press **Approve**, on any of your signed-in devices.
- **High** also needs the repository's `owner/name` typed before **Approve** works. Merges, file deletes, workflow runs and re-runs, dismissing security alerts, creating or forking repositories, and file writes to the default or a protected branch are high.
- **Blocked** never runs: deleting repositories, rulesets and custom properties.

Unknown tools and unknown `method` values count as write. A tool GitHub marks destructive is at least high. The model can only prepare a change; approving, rejecting and typing the name are card controls.

**Stale reviews.** A merge is bound to the pull request's head commit, and Orbit also sends that SHA to GitHub as `expectedHeadSha`. File writes are bound to each file's current blob, and comments and reviews to the target's last update. If any of these change before you approve, Approve returns `review_changed` and nothing runs.

**Uncertain outcomes.** If Orbit loses a result (for example the server restarted mid-merge), the card says the outcome is unknown and offers **Check GitHub**, which looks for exactly one matching issue, comment, merge or pull request created after the action started. Orbit never retries by itself.

## Private-to-public guard

A public issue can try to trick an assistant into copying private code into a public place (the Invariant Labs attack, May 2025). For 30 minutes after Orbit reads content from a private or internal repository (or a private gist) on your Orbit account, any write to a public repository or public gist becomes high and carries the warning "Orbit read private repository content in the last 30 minutes. Check that nothing private is in this public write." The guard stores only the repository, its visibility and the time, never the content, and the model can't see or clear it.

Lockdown mode (`X-MCP-Lockdown: true`) is always on, the toolset list is explicit (`X-MCP-Toolsets`), read-only connections also send `X-MCP-Readonly: true`, and insiders tools are never enabled.

## Errors

| Message | Meaning |
| --- | --- |
| Reconnect this GitHub account | GitHub ended the connection (expired or revoked refresh token). Orbit doesn't retry |
| Sign in to the organization's SSO | The organization uses SAML SSO and needs a recent sign-in on GitHub |
| The Orbit app isn't installed… | Install the app on that repository or organization, or ask an admin |
| GitHub is limiting requests | Rate limit; try again later. Orbit doesn't retry |

## Data handling

- Tokens are encrypted on the backend and never sent to clients or the model. Disconnect revokes the grant with GitHub.
- GitHub content you ask about goes to the cloud Live model (see `.kiro/steering/hybrid-inference.md`). Orbit adds no other model call for GitHub.
- GitHub content is never stored in Orbit memory or saved workflows. Read results are deleted after 24 hours.
- Links open only if they are `https://github.com` URLs that the backend returned.

## Platforms

| | Web | Android | macOS |
| --- | --- | --- | --- |
| Tool, cards, review, typed confirmation, diff | Yes | Yes | Yes |
| Open in GitHub | Link | `ACTION_VIEW` (GitHub app or browser) | `NSWorkspace.open` |
| Setup flow offers GitHub | No (gap) | No (gap) | No (gap) |

**Gap:** `configure_orbit` doesn't offer GitHub (or Notion) yet (spec task 13). Connect from the account menu.

## Checks

| Check | Covers |
| --- | --- |
| `backend/tests/test_github.py` | OAuth, state replay, wrong account (G1), refresh and terminal errors (G2), installation and SSO errors (G3, G4), headers, inbox, PR checks, log tail (G17), file clipping, blocked/unknown tool/unknown method (G10–G12), default and protected branch with diff (G13), run-once (G8), typed name with failing checks (G6), new commit blocks merge (G7), guard (G5), unknown + Check GitHub (G9, G18), two accounts (G14), read-only (G15), isolation, disconnect |
| `backend/tests/test_github_properties.py` | Hypothesis: tiers never below configuration, guard always raises public writes, only `https://github.com` URLs (G16), merge state machine |
| `backend/tests/test_github_contract.py` | Writes `shared/fixtures/github-contract.json` |
| `npm run test:github`, `GitHubContractTest.kt`, `scripts/check-github.swift` | Contract replay on each client |
| `python3 scripts/check-tool-parity.py` | The `github` declaration matches on all clients |

## What hasn't been verified

Everything above runs against `backend/tests/github_fake.py`. Against the real server, only the unauthenticated challenge was checked (401 with `resource_metadata`). Still to confirm with a GitHub App and a test account (spec task 1):

- that GitHub accepts the localhost callback;
- the real tool schemas. `shared/fixtures/mcp-schemas/github.json` is parsed from the server's README (`scripts/build-github-fixtures.py`, `recorded: false`). The intents' argument names follow it; if a real schema differs, the intent returns `invalid_arguments` and the model can fall back to discovery;
- the `method` values of the Actions and review tools, which the README doesn't list;
- whether errors (SSO, missing installation, rate limits) arrive as HTTP statuses or as tool results. Orbit maps both;
- whether the server uses MCP elicitation. Orbit doesn't wire it, so a confirmation request is declined (spec Requirement 4.11 is not met yet).

**How content looks in cards.** Pages, issues, comments, files and messages are rendered as documents, not raw markdown or HTML. Images never load and links show their real host. See [rich text in cards](../features/rich-text.md).
