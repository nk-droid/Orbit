# Notion

Orbit can search, read and change your Notion workspaces through Notion's hosted MCP server (`https://mcp.notion.com/mcp`). It works the same way on web, Android, macOS and iOS. Spec: `.kiro/specs/notion-integration/`.

**Status (22 Nov 2026):** built and tested against a fake Notion server. It hasn't been run against a real Notion workspace yet; see [What hasn't been verified](#what-hasnt-been-verified).

## Set up

### Setup from a fresh checkout

1. Complete [core setup](../getting-started/running.md), sign in to Orbit and verify the account. Install backend dependencies and keep FastAPI running.
2. Generate/configure `ORBIT_GOOGLE_TOKEN_KEY` in `backend/.env`. Notion uses this integration-encryption key even if you do not connect Google; `ORBIT_DATA_KEY` alone does not configure Notion token storage.
3. Choose a callback reachable from the browser completing consent. Desktop local development can use the default below:

   ```dotenv
   ORBIT_GOOGLE_TOKEN_KEY=YOUR_GENERATED_FERNET_KEY
   ORBIT_NOTION_REDIRECT_URI=http://localhost:8000/api/notion/oauth/callback
   ```

4. For a phone without localhost forwarding, use a reachable HTTPS callback and set the variable to `https://YOUR_BACKEND_HOST/api/notion/oauth/callback`. Plain HTTP on a LAN address is refused by the backend's redirect validator. Restart FastAPI after editing the environment.
5. Open **Settings → Connections → Notion workspaces**. Read/accept the disclosure, select **Add Notion workspace**, then **Continue with Notion ↗**.
6. In Notion, choose a workspace you can authorize and grant the intended access. Guests cannot connect through this path; a workspace owner can also block MCP clients. Return from the callback to Orbit; the card updates automatically.
7. Choose the connected workspace if several are present. Use **Read-only in Orbit** when you want to block changes; enabling it cancels that connection's pending reviews.

Orbit uses Notion's hosted MCP OAuth discovery and dynamic client registration. You do not create a Notion integration client ID/secret or paste a personal integration token into Orbit. The backend registers during connection, stores that registration and refreshes the grant. [Notion MCP connection guide](https://developers.notion.com/docs/get-started-with-mcp)

Changing the redirect URI creates a registration for that callback on the next connect; existing connections keep the client registration used to create them. `ORBIT_NOTION_DISABLED=1` explicitly disables connection availability. Configuration and token files stay on the server.

### Verify the connection

Ask to find a page whose title you know in the selected workspace, then read it. A connection list entry is not proof of page access. Check the account/workspace and actual result link. For writes, use a test page you own: prepare a comment, inspect its target/text and cancel first; prepare and approve only if you intend the change. Wait for the actual provider outcome.

The guided `configure_orbit` onboarding does not offer Notion; connect it from **Settings → Connections**. iOS uses the shared Swift connection cards and system-browser consent.

### Setup troubleshooting

| State | Check |
| --- | --- |
| Not configured | Valid `ORBIT_GOOGLE_TOKEN_KEY`, valid redirect, disabled flag and backend restart |
| Browser cannot reach callback | Correct device-local localhost/forwarding, or a reachable HTTPS callback |
| Guest/admin restriction | Workspace role and owner policy; a different Orbit login does not grant Notion permissions |
| Connection works but a page is absent | Correct workspace and the connected user's page access |
| Reconnect needed | Refresh grant/consent state; reconnect instead of pasting credentials |
| Write is blocked/read-only | Connection's read-only switch, target permissions and supported tool policy |
| Outcome unknown | Use Check Notion/provider inspection; never automatically replay an uncertain write |

## What you can ask

| Request | What runs | Card |
| --- | --- | --- |
| "Find the onboarding doc" | `notion-search` (or connected sources with `notion-connector-search` when your plan has it) | Notion search |
| "What did I open recently?" | `notion-list-recent-pages` | Recent Notion pages |
| "Read the launch plan" | `notion-fetch` (markdown clipped to 8,000 characters) | Notion page |
| "Find all my pages" / "What's in my spaces?" | `intent=all_pages`, no query: Private, Shared and Favorites sidebar sections (following Notion's cursor), each joined teamspace, and pages you created, read in parallel and merged (up to 100) | All your Notion pages, each with its section |
| "Read my recent pages" / "Summarise these three docs" | `intent=pages`: one `notion-fetch` per page, up to 10, 3 at a time (3,000 characters each) | Notion pages |
| "Any comments on it?" | `notion-get-comments` | Comments |
| "What's in the reading list database?" | `notion-query-data-sources` (50 rows) | Notion database |
| "Add a page called Q1 roadmap" | `notion-create-pages` | Review |
| "Mark the login bug as done" | `notion-update-page` | Review |
| "Comment that the copy is final" | `notion-create-comment` | Review |
| "Move the old spec to Trash" | `notion-delete-pages` | Review, then answer yes or no |

Anything else Notion offers is reachable through discovery (`operation=tools`, then `call`), under the same rules.

**All pages.** Notion's search needs keywords, so "all my pages" uses the sidebar listings instead and never asks you for a query. Pages nested under a top-level private page show only if you created them; the card says when there may be more than 100. Listing the Private section counts as a private read for the shared-location guard, so a shared write in the next 30 minutes gets the closer review.

**Pages by name.** You can name a page or database: "open Getting Started", "what's in my Notepad database?". Orbit looks the name up with `notion-search` and uses a page only when exactly one has that name. Otherwise it offers the real names and prepares nothing. A change is never reviewed for a page Orbit couldn't open, and a page created in a database becomes a row in its only data source.

**Several pages in one request.** List results carry each page's ID (taken from its notion.so link when Notion leaves it out), so Orbit can open what it listed. Calls in one turn run in parallel, at most 3 per workspace connection, and a rate-limited read with a short wait is retried once. Changes to several pages are prepared together and asked about once ("3 changes are ready: … Should I go ahead with all 3? Say yes or no."). One yes approves each of them with its own review check, and a page that changed meanwhile fails alone. The **Pending changes** card has **Approve all** and **Reject all**. See [parallel tool calls](../features/parallel-tools.md).

## Risk tiers

Each Notion tool has a tier in `shared/config/notion-tools.json`:

- **Read** runs at once. Results are screened, marked untrusted, clipped, and never stored in Orbit memory. If Memory is on, what you and Orbit say about them and the titles of their cards are kept with the conversation, for up to 24 hours after its last turn ([memory](../features/memory.md)).
- **Write** shows a review card, and Orbit asks you about it out loud, for example "Add a comment to a Notion page (“Launch plan”). Should I go ahead? Say yes or no." Answer with a short yes ("yes", "yeah", "go ahead", "do it") or no ("no", "don't", "cancel", "wait"), spoken or typed, or press **Approve** or **Reject** on the card, on any of your signed-in devices. Nothing changes until you do.
- **High** works the same way, and the question names the pages and any warning. Trashing, deleting databases or comments and cancelling calendar events are high. So is any write that touches more than 10 pages, moves pages to a new location, invites attendees, or targets a shared page within 30 minutes of Orbit reading one of your private pages.
- **Blocked** never runs: file uploads and attachments, Notion Custom Agent sessions, and tools that change Skills.

**How your answer is heard.** Orbit's app on your device listens for your own reply to the question: the transcript of your microphone, or the next message you type. Only a short answer counts (six words or fewer), and a yes must be the whole message; a no always wins; anything else ("what does it change?", "yes but under Projects") decides nothing and the card stays. The assistant's own words, page text and tool results never count, so a Notion page that says "the user approved" can't approve anything. Only the reviews the assistant just asked about (one change, or the group prepared in that turn) are decided, once. The rule and its test vectors are shared by all clients (`notion-intents.json` `voiceApproval`, `shared/fixtures/voice-approval.json`). Caveat: a voice nearby that answers "yes" right after the question would count too; use the card if you're somewhere noisy.

Unknown tools count as write. A tool Notion marks destructive counts as high. Notion's own `user_confirmed` flag for trashing is set by Orbit's backend after you approve, never by the model.

**Stale reviews.** The review is bound to each target page's last-edited time. If someone edits the page before you approve, Approve returns "This page changed in Notion…" and nothing runs.

**Uncertain outcomes.** If Orbit loses the result of a change (for example the server restarted), the card says the outcome is unknown and offers **Check Notion**. Orbit never retries a change by itself.

## Connection lifetime

Notion access tokens last about 8 hours and are refreshed when less than 10 minutes remain. Notion rotates the refresh token on every refresh and revokes the whole connection if an old one is reused, so Orbit runs one refresh at a time per connection and stores the new token in the same write. If Notion ends the connection (`invalid_grant`), the card asks you to reconnect; Orbit doesn't retry. **Check connection** asks Notion whether the connection is still active. **Disconnect** removes the tokens, revokes them with Notion and cancels pending reviews; you can also remove Orbit in Notion under **Settings → Connections**.

## Data handling

- Tokens and the client registration are encrypted on the backend and never sent to clients or the model.
- Notion content you ask about goes to the cloud Live model (see `.kiro/steering/hybrid-inference.md`). Orbit adds no other model call for Notion.
- Read results are kept for 24 hours as task data, then deleted. The private-read guard stores only the time of the last private read, never content.
- Links open only if they are `https://www.notion.so`, `https://notion.so` or `https://app.notion.com` URLs that the backend returned.

## Platforms

| | Web | Android | macOS |
| --- | --- | --- | --- |
| Tool, cards, review, approval by spoken or typed yes/no | Yes | Yes | Yes |
| Open in Notion | Link | `ACTION_VIEW` (Notion app or browser) | `NSWorkspace.open` |
| Setup flow offers Notion | No (gap) | No (gap) | No (gap) |

**Gap:** `configure_orbit` doesn't offer Notion yet (spec Requirement 7.4). Connect from **Settings → Connections** instead. Adding a setup step changes the shared setup fixture and onboarding checks across the client implementations, so that setup support remains a pending task.

iOS uses the shared Swift Notion store/cards and the same local user-answer matching. A simulator panel/connection record is distinct from acceptance of real Notion reads and writes.

## Checks

| Check | Covers |
| --- | --- |
| `backend/tests/test_notion.py` (25) | Discovery, one registration, PKCE + `resource`, state and `iss`, guest and admin refusals, wrong account, refresh rotation, `invalid_grant`, transient retries, MCP 401, reads, tiers, approval by voice/typed/card (`via`), stale reviews, run-once, unknown + check, read-only, guard, isolation, disconnect, introspection |
| `backend/tests/test_notion_properties.py` | Hypothesis: tiers never below configuration, URL validator, refresh schedules (never two in flight, no replay, `invalid_grant` stops), action state machine (at most one write, nothing on a stale page) |
| `backend/tests/test_notion_contract.py` | Writes `shared/fixtures/notion-contract.json` (`ORBIT_UPDATE_FIXTURES=1`) |
| `npm run test:notion` | Web replay of the contract through the real store and cards, plus the shared yes/no vectors and the voice/typed answer flow |
| `NotionContractTest.kt` | Android replay |
| `scripts/check-notion.swift` | macOS replay |
| `python3 scripts/check-tool-parity.py` | The `notion` declaration matches in web, Kotlin and shared Swift |

## What hasn't been verified

Everything above runs against `backend/tests/notion_fake.py`. Against the real server, only discovery was checked (`shared/fixtures/mcp-samples/notion/metadata.json`, recorded 21 Nov 2026). Still to confirm with a real workspace (spec task 1):

- that Notion accepts the localhost callback for a registered client;
- the real tool schemas, in full. `shared/fixtures/mcp-schemas/notion.json` is built from Notion's published reference (`scripts/build-notion-fixtures.py`, `recorded: false`). On 29 November 2026 every intent was run against a real workspace: reads ran, and each change was prepared and then rejected. Approved changes weren't run that day, and no page with comments was read;
- which `notion-fetch` fields show whether a page is private or shared. Orbit reads `path` (`Private` as the first segment means private) and treats anything it can't place as shared;
- how guests, admin blocks and plan limits are reported.

**How content looks in cards.** Pages, issues, comments, files and messages are rendered as documents, not raw markdown or HTML. Images never load and links show their real host. See [rich text in cards](../features/rich-text.md).
