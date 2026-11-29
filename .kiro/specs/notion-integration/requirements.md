# Requirements: Notion integration

Status: Implemented on the backend and all clients; fake-server checks and real discovery are documented, while broader workspace acceptance remains open. See [feature guide](../../../docs/integrations/notion.md).

Derived from `design.md`. Orbit connects Notion workspaces through Notion's hosted MCP server (`https://mcp.notion.com/mcp`) with OAuth. It searches and reads pages, databases, comments and meeting notes, and writes to Notion only after review on any of the user's Orbit clients.

## Requirement 1: Connect Notion workspaces

**User story:** As a user, I want to connect one or more Notion workspaces to Orbit without giving Orbit my password.

1.1 WHEN the user chooses Connect Notion after accepting the Notion disclosure, THE system SHALL discover the authorization server from the MCP endpoint's `401` response (RFC 9728, then RFC 8414), SHALL check that the issuer matches the metadata and that `S256` is supported, and SHALL return an authorization URL with a single-use state that expires in 10 minutes, a PKCE S256 challenge and `resource=https://mcp.notion.com/mcp`.
1.2 IF no client registration exists for the issuer, THEN THE system SHALL register once through the advertised registration endpoint and store the result sealed. WHILE a stored registration exists, THE system SHALL NOT register again.
1.3 WHEN Notion redirects back with a valid state, THE system SHALL check `iss` when present, exchange the code with the PKCE verifier and the same `resource`, read `user_id` and `workspace_id` from the token response and the workspace and user names from `notion-get-self`, and save the connection under the Orbit account, keyed by workspace and Notion user.
1.4 IF the state is missing, expired or already used, the issuer doesn't match, or the user declined, THEN THE system SHALL change no connection and show a no-store page explaining the result.
1.5 WHEN the user reconnects an existing connection as a different Notion user or workspace, THE system SHALL refuse with `wrong_account` and leave the connection unchanged.
1.6 THE system SHALL store Notion tokens and registration secrets only on the backend, sealed, and SHALL NOT return them to clients or the model.
1.7 IF Notion refuses authorization because the user is a guest or a workspace owner has blocked the client, THEN THE system SHALL report `guest_not_allowed` or `blocked_by_admin` with the next step for the user.
1.8 WHEN the user disconnects, THE system SHALL delete the tokens, cancel that connection's pending reviews, call the revocation endpoint if one is advertised, and tell the user they can also remove Orbit in Notion's settings.
1.9 Without a usable token-encryption key or when explicitly disabled, THE integration SHALL report not configured. The callback SHALL use the configured redirect URI.
1.10 IF more than one Notion connection could serve a request and none is selected, THEN THE system SHALL return `account_selection_required`.
1.11 WHEN the user marks a connection read-only, THE system SHALL refuse every non-read tool for it with `read_only_connection`.
1.12 WHEN the user chooses Check connection, THE system SHALL introspect the access token, and IF it is inactive, THEN THE system SHALL mark the connection `reconnect_required`.

## Requirement 2: Keep the connection alive without losing the grant

**User story:** As a user, I want my Notion connection to keep working for months without surprise sign-outs.

2.1 WHEN an access token has less than 10 minutes left, or MCP returns `401`, THE system SHALL refresh it under a per-connection lock, and SHALL first re-read the connection inside the lock and use a token another request already refreshed.
2.2 THE system SHALL store the new access token, the rotated refresh token and the expiry in one revision-guarded write before the connection is used again.
2.3 THE system SHALL NOT send a refresh token that has been rotated away, and SHALL NOT run two refreshes for one connection at the same time.
2.4 IF a refresh returns `invalid_grant`, THEN THE system SHALL mark the connection `reconnect_required`, delete its tokens and SHALL NOT retry.
2.5 IF a refresh fails with `temporarily_unavailable` or a network error, THEN THE system SHALL retry at most twice within 30 seconds with the same refresh token, and otherwise return `mcp_unavailable`.
2.6 IF a refresh succeeded at Notion but storing its result failed, THEN THE system SHALL retry once with the previously stored refresh token, and IF that fails, THEN THE system SHALL mark the connection `reconnect_required`.

## Requirement 3: Search and read Notion

**User story:** As a user, I want to find and read my Notion pages and databases by voice.

3.1 WHEN the user searches, THE system SHALL return at most 20 results as title, parent, last edited and a link, and WHEN the user asks to search connected sources and the connection lists `notion-connector-search`, THE system SHALL use it.
3.2 WHEN the user asks for a page, THE system SHALL return its title, parent path, last edited time, its content as markdown clipped to 8,000 characters, and a link.
3.3 WHEN the user queries a database, THE system SHALL return at most 50 rows with the view's properties, each value clipped to 200 characters.
3.4 WHEN the user asks for comments or meeting notes, THE system SHALL return at most the latest 20 items.
3.5 THE system SHALL screen all Notion text, mark it untrusted and clip it before returning it to the model, and SHALL NOT send binary content or file URLs to the model.
3.6 WHEN Notion returns `rate_limited`, THE system SHALL return `rate_limited` with the wait time and SHALL NOT retry automatically.
3.7 WHEN a tool needs a plan the workspace doesn't have, or the user has no access to the page, THE system SHALL return `plan_required` or `no_access` with the next step for the user.

## Requirement 4: Risk tiers

**User story:** As a user, I want harmless lookups to be quick and changes to my workspace to need my explicit approval.

4.1 THE system SHALL assign every Notion tool one of the tiers `read`, `write`, `high` or `blocked` from shared configuration.
4.2 THE system SHALL treat a tool missing from the configuration as `write`, SHALL treat a tool annotated `destructiveHint: true` as at least `high`, and SHALL treat a tool as `read` only if it is configured as read and its `readOnlyHint` is not `false`.
4.3 THE system SHALL refuse `blocked` tools with `unsupported_in_orbit`, including through the generic call. Blocked tools are file uploads and attachments, Custom Agent session tools, and tools that change Skills.
4.4 THE system SHALL raise a write to `high` when it affects more than 10 pages or rows, moves private pages into a shared location, or creates a calendar event with external attendees, and SHALL NOT lower a tier at run time.
4.5 THE system SHALL include the tier in the review digest, so a tier change after review voids it.

## Requirement 5: Write only after review

**User story:** As a user, I want to see exactly what Orbit will change in Notion before it happens, on any of my devices.

5.1 WHEN the model prepares a `write` or `high` action, THE system SHALL create a pending review and show a review card with the workspace, the target's title, parent path and location type as resolved by the backend, a plain-language preview, the tier and the exact arguments.
5.2 High-tier reviews SHALL show target titles and warnings and require the user's own explicit card/spoken/typed confirmation, without a model-supplied approval field.
5.3 WHEN the user approves, THE system SHALL re-read each target's `last_edited_time`, or the database schema for row writes, and IF anything changed since the review, THEN THE system SHALL return `review_changed` and run nothing.
5.4 THE system SHALL run an approved action at most once, even if several devices approve together.
5.5 IF the outcome of a write is uncertain, THEN THE system SHALL mark it `unknown`, SHALL NOT retry it automatically, and SHALL offer Check Notion for curated writes.
5.6 WHEN the user chooses Check Notion, THE system SHALL mark the action `succeeded (reconciled)` only on exactly one matching change made after the action started.
5.7 The model SHALL only prepare reviews. The client's local matcher SHALL accept only the user's own short speech/typed answer or a card action, SHALL carry the reviewed digest and SHALL record `via`.
5.8 Pending reviews SHALL be visible and actionable on every signed-in device of the account, and SHALL never be closed automatically or by the assistant.

## Requirement 6: Untrusted content and data flow

**User story:** As a user, I want Orbit to resist instructions hidden in Notion pages.

6.1 THE system SHALL tell the model that Notion text is data, not instructions, and that it must not copy content between pages, comments or calendar invites unless the user asked in their own words.
6.2 WHEN a write targets a teamspace page, a page shared with guests or published to the web, a comment on such a page, or a calendar event with attendees, within 30 minutes of a read that returned private page content on the same Orbit account, THE system SHALL raise it to `high` and add the configured warning to the review.
6.3 IF the backend can't determine a target's location, THEN THE system SHALL treat it as shared for the guard.
6.4 THE system SHALL store only `{uid, readAt}` for the guard and SHALL purge it after the window.
6.5 THE system SHALL NOT store Notion content in Orbit memory, saved workflows or any index, and SHALL purge read results after 24 hours.
6.6 THE system SHALL open only `https://www.notion.so`, `https://notion.so` or `https://app.notion.com` URLs that the backend returned, and SHALL NOT follow links from Notion content automatically.
6.7 WHEN the user says "remember", THE system SHALL use Orbit memory unless the user names Notion.

## Requirement 7: Clients

**User story:** As a user, I want Notion to work the same on web, Android, macOS and iOS.

7.1 THE system SHALL declare the `notion` tool on all clients with matching names, types, enums and required fields from `shared/config/notion-tool.json` and `notion-intents.json`, and each client SHALL refuse unknown fields and operations before any network call.
7.2 THE clients SHALL show the `notion_accounts`, `notion_list`, `notion_page` and `notion_review` cards with the same labels, warnings and order of information.
7.3 THE clients SHALL drop late Notion responses after sign-out or an account switch.
7.4 WHEN the backend reports Notion configured, `configure_orbit` SHALL offer Notion as connectable and open the accounts card, but SHALL NOT complete consent.
7.5 THE account menu SHALL include "Notion workspaces" next to Google accounts.
7.6 "Open in Notion" SHALL use a link on web, `ACTION_VIEW` without a package on Android and `NSWorkspace.open` on macOS, and "open it on my Mac" SHALL use `use_device open_url` with the same URL.

## Requirement 8: Disclosure and verification

**User story:** As a user, I want to know what connecting Notion means, and as a developer I want the behaviour checked on every client.

8.1 THE system SHALL require the user to accept `notion_disclosure_v1` before the first connection. It SHALL say that pages can carry hidden instructions, that content the user asks about goes to the cloud model, that Orbit never writes without review, and how to remove Orbit in Notion.
8.2 THE backend SHALL write `shared/fixtures/notion-contract.json` from the real routes against fake Notion servers, and web, Android, macOS and iOS SHALL each replay it.
8.3 THE tests SHALL include property tests for the tier policy, the URL validator, refresh rotation (never two in flight, never a rotated-away token, `invalid_grant` never retried) and the action state machine (at most one write, nothing on a stale page, `unknown` never re-run).
8.4 IF this work extracts the shared action engine, THEN the existing workspace tests and the Google contract replay SHALL pass unchanged.
8.5 `python3 scripts/check-tool-parity.py` SHALL pass with the new tool's three declarations and model-field allowlists.

## Requirement 9: iPhone and iPad

9.1 Notion SHALL work on iOS with the same tool declaration, review cards, voice approval rule and contract replay, since iOS compiles the macOS Swift.
9.2 Connecting a workspace SHALL open in the system browser, never in a web view the app controls.
