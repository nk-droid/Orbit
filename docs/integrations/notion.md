# Notion

Orbit can search, read and change your Notion workspaces through Notion's hosted MCP server (`https://mcp.notion.com/mcp`). It works the same way on web, Android and macOS. Spec: `.kiro/specs/notion-integration/`.

**Status (22 Nov 2026):** built and tested against a fake Notion server. It hasn't been run against a real Notion workspace yet; see [What hasn't been verified](#what-hasnt-been-verified).

## Set up

- **Server.** Notion needs only the integration token key that Google already uses (`ORBIT_GOOGLE_TOKEN_KEY` in `backend/.env`). Orbit registers itself with Notion's server the first time someone connects and stores that registration; there is no client ID or secret to configure.
- **Callback.** The default is `http://localhost:8000/api/notion/oauth/callback`. Set `ORBIT_NOTION_REDIRECT_URI` to change it. Changing it makes Orbit register a new client on the next connect; existing connections keep refreshing with the client they were created with.
- **Turning it off.** `ORBIT_NOTION_DISABLED=1` makes the status `not_configured`.
- **Connect.** Open the account menu → **Notion workspaces**, read and accept the notice, then **Add Notion workspace** and **Continue with Notion ↗**. Pick the workspace in Notion and allow Orbit. Guests of a workspace can't connect, and a workspace owner can block MCP clients in Notion's settings; Orbit shows a message for both.
- **Several workspaces.** Each connection is one workspace. With more than one, choose a workspace on the card (or say which), otherwise Orbit asks.
- **Read-only.** Tick **Read-only in Orbit** to stop all changes for that workspace. Pending reviews for it are cancelled.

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

**Several pages in one request.** List results carry each page's ID (taken from its notion.so link when Notion leaves it out), so Orbit can open what it listed. Calls in one turn run in parallel, at most 3 per workspace connection, and a rate-limited read with a short wait is retried once. Changes to several pages are prepared together and asked about once ("3 changes are ready: … Should I go ahead with all 3? Say yes or no."). One yes approves each of them with its own review check, and a page that changed meanwhile fails alone. The **Pending changes** card has **Approve all** and **Reject all**. See [parallel tool calls](../features/parallel-tools.md).

## Risk tiers

Each Notion tool has a tier in `shared/config/notion-tools.json`:

- **Read** runs at once. Results are screened, marked untrusted, clipped, and never stored in Orbit memory.
- **Write** shows a review card, and Orbit asks you about it out loud, for example "Add a comment to a Notion page (“Launch plan”). Should I go ahead? Say yes or no." Answer with a short yes ("yes", "yeah", "go ahead", "do it") or no ("no", "don't", "cancel", "wait"), spoken or typed, or press **Approve** or **Reject** on the card, on any of your signed-in devices. Nothing changes until you do.
- **High** works the same way, and the question names the pages and any warning. Trashing, deleting databases or comments and cancelling calendar events are high. So is any write that touches more than 10 pages, moves pages to a new location, invites attendees, or targets a shared page within 30 minutes of Orbit reading one of your private pages.
- **Blocked** never runs: file uploads and attachments, Notion Custom Agent sessions, and tools that change Skills.

**How your answer is heard.** Orbit's app on your device listens for your own reply to the question: the transcript of your microphone, or the next message you type. Only a short answer counts (six words or fewer); a no always wins; anything else ("what does it change?", "yes but under Projects") decides nothing and the card stays. The assistant's own words, page text and tool results never count, so a Notion page that says "the user approved" can't approve anything. Only the reviews the assistant just asked about (one change, or the group prepared in that turn) are decided, once. The rule and its test vectors are shared by all clients (`notion-intents.json` `voiceApproval`, `shared/fixtures/voice-approval.json`). Caveat: a voice nearby that answers "yes" right after the question would count too; use the card if you're somewhere noisy.

Unknown tools count as write. A tool Notion marks destructive counts as high. Notion's own `user_confirmed` flag for trashing is set by Orbit's backend after you approve, never by the model.

**Stale reviews.** The review is bound to each target page's last-edited time. If someone edits the page before you approve, Approve returns "This page changed in Notion…" and nothing runs.

**Uncertain outcomes.** If Orbit loses the result of a change (for example the server restarted), the card says the outcome is unknown and offers **Check Notion**. Orbit never retries a change by itself.

## Connection lifetime

Notion access tokens last about 8 hours and are refreshed when less than 10 minutes remain. Notion rotates the refresh token on every refresh and revokes the whole connection if an old one is reused, so Orbit runs one refresh at a time per connection and stores the new token in the same write. If Notion ends the connection (`invalid_grant`), the card asks you to reconnect; Orbit doesn't retry. **Check connection** asks Notion whether the connection is still active. **Disconnect** removes the tokens, revokes them with Notion and cancels pending reviews; you can also remove Orbit in Notion under **Settings → Connections**.

## Data handling

- Tokens and the client registration are encrypted on the backend and never sent to clients or the model.
- Notion content you ask about goes to the cloud Live model (see `.kiro/steering/hybrid-inference.md`). Orbit adds no other model call for Notion.
- Read results are kept for 24 hours as task data, then deleted. The private-read guard stores only the time of the last private read, never content.
- Links open only if they are `https://www.notion.so` or `https://notion.so` URLs that the backend returned.

## Platforms

| | Web | Android | macOS |
| --- | --- | --- | --- |
| Tool, cards, review, approval by spoken or typed yes/no | Yes | Yes | Yes |
| Open in Notion | Link | `ACTION_VIEW` (Notion app or browser) | `NSWorkspace.open` |
| Setup flow offers Notion | No (gap) | No (gap) | No (gap) |

**Gap:** `configure_orbit` doesn't offer Notion yet (spec Requirement 7.4). Connect from the account menu instead. Adding a setup step changes the shared setup fixture and onboarding checks on all three clients, so it's a separate change.

## Checks

| Check | Covers |
| --- | --- |
| `backend/tests/test_notion.py` (25) | Discovery, one registration, PKCE + `resource`, state and `iss`, guest and admin refusals, wrong account, refresh rotation, `invalid_grant`, transient retries, MCP 401, reads, tiers, approval by voice/typed/card (`via`), stale reviews, run-once, unknown + check, read-only, guard, isolation, disconnect, introspection |
| `backend/tests/test_notion_properties.py` | Hypothesis: tiers never below configuration, URL validator, refresh schedules (never two in flight, no replay, `invalid_grant` stops), action state machine (at most one write, nothing on a stale page) |
| `backend/tests/test_notion_contract.py` | Writes `shared/fixtures/notion-contract.json` (`ORBIT_UPDATE_FIXTURES=1`) |
| `npm run test:notion` | Web replay of the contract through the real store and cards, plus the shared yes/no vectors and the voice/typed answer flow |
| `NotionContractTest.kt` | Android replay |
| `scripts/check-notion.swift` | macOS replay |
| `python3 scripts/check-tool-parity.py` | The `notion` declaration matches on all three clients |

## What hasn't been verified

Everything above runs against `backend/tests/notion_fake.py`. Against the real server, only discovery was checked (`shared/fixtures/mcp-samples/notion/metadata.json`, recorded 21 Nov 2026). Still to confirm with a real workspace (spec task 1):

- that Notion accepts the localhost callback for a registered client;
- the real tool schemas. `shared/fixtures/mcp-schemas/notion.json` is built from Notion's published reference (`scripts/build-notion-fixtures.py`, `recorded: false`). The curated intents' argument names (for example `page_id`, `markdown`, `page_ids`) follow that reference; if a real schema differs, the intent returns `invalid_arguments` and the model can fall back to discovery;
- which `notion-fetch` fields show whether a page is private or shared. Orbit reads `path` (`Private` as the first segment means private) and treats anything it can't place as shared;
- how guests, admin blocks and plan limits are reported.

**How content looks in cards.** Pages, issues, comments, files and messages are rendered as documents, not raw markdown or HTML. Images never load and links show their real host. See [rich text in cards](../features/rich-text.md).
