# Requirements: parallel tool calls and group approval

Status: Implemented in backend, web, Kotlin and shared Swift; live-provider batch acceptance remains open. See [feature guide](../../../docs/features/parallel-tools.md).

Derived from `design.md`. One instruction can read or change up to 10 items in any integration. Orbit runs independent calls in parallel within each provider's limit, keeps order-dependent calls in order, and lets the user approve a group of changes at once.

## Requirement 1: Every tool declares how it may run

**User story:** As a developer, I want one place that says which tools may run in parallel, so every client schedules calls the same way.

1.1 THE file `shared/config/parallel.json` SHALL classify every model tool as `parallel` or `ordered`, and SHALL hold `clientCalls`, `batchMax`, `group.max` and the per-provider limits.
1.2 A tool missing from `parallel.json` SHALL run `ordered`.
1.3 A tool SHALL be `parallel` only if every one of its operations either reads or returns `review_required`. The tool parity check SHALL fail otherwise.
1.4 THE tool parity check SHALL fail if any tool declared on web, Android, macOS or iOS is missing from `parallel.json`.

## Requirement 2: Clients run independent calls in parallel

**User story:** As a user, I want "open these five emails" or "check these three PRs" to finish in about the time of one.

2.1 WHEN one model turn contains several `parallel` calls, each client SHALL run them concurrently, at most `clientCalls` (4) at a time.
2.2 THE client SHALL run `ordered` calls one after another in their original order, as it does today.
2.3 THE client SHALL send all responses of a turn together, in the original call order.
2.4 IF a call is cancelled or fails, THEN THE client SHALL return that call's error and SHALL still finish the other calls.
2.5 IF the account changes or the session stops during a batch, THEN THE client SHALL drop every late result.
2.6 THE client SHALL run post-call hooks (workflow recording, card labels, browser screenshots) in request order after the batch finishes.

## Requirement 3: The backend respects provider limits

**User story:** As a user, I want parallel requests not to get Orbit blocked by Notion, GitHub or Google.

3.1 THE backend SHALL run at most `inFlight` calls at the same time for one (provider, account, connection), across every source: tool calls, previews, approval re-reads and token refreshes.
3.2 THE backend SHALL run at most `approvedRuns` approved changes at the same time for one (provider, account, connection).
3.3 WHEN a read gets `rate_limited` with a wait hint of at most `maxWaitSeconds`, THE backend SHALL wait and retry it once. Without a hint, it SHALL NOT retry.
3.4 THE backend SHALL NOT retry an approved change on `rate_limited`. The change SHALL keep its existing `unknown` handling.
3.5 WHEN each provider call takes 300 ms, 10 parallel reads to one connection SHALL finish in under 1.5 s, for each of Notion, GitHub, Google Workspace and Maps.

## Requirement 4: Many reads fit in one turn

**User story:** As a user, I want "read all my recent pages" to read every page, not just list them.

4.1 EVERY list result item that the model can open next SHALL carry the id or URL accepted by the tool's single-item read. Notion list items SHALL get `id` from the notion.so URL when Notion omits it.
4.2 WHEN a turn has more than 3 parallel calls to one tool, THE client SHALL cut each long text in the model's copy of those results to the tool's `batchChars` limit (default 3,000 characters); the cards keep the backend's result.
4.3 THE Notion tool SHALL offer `intent=pages` for 1–10 page ids or URLs. It SHALL return one item per page, a failed page SHALL carry its code without hiding the others, and more than 10 pages SHALL be refused with `invalid_params` before any Notion call.
4.4 EACH item read inside a batch SHALL be recorded as its own read action, so purges and shared-location guards apply to it.

## Requirement 5: One approval for a group of changes

**User story:** As a user, I want one question or one tap for "comment on A, B and C", not three.

5.1 THE pending reviews returned in one model turn, from any integration and up to `group.max` (10), SHALL form a group. WHEN the user next speaks or types, THE group SHALL take no more members, and the next review SHALL start a new group.
5.2 WHEN a group has 2 or more reviews, THE client SHALL show a **Pending changes** card that lists every member, offers **Approve all** and **Reject all**, and keeps each member's own controls. The card SHALL never be evicted or auto-closed.
5.3 **Approve all** SHALL leave out members that need more than a tap, such as GitHub high-tier reviews, and SHALL mark them "Needs its own confirmation".
5.4 The user's own short yes/no SHALL decide eligible pending members of the active group across integrations. High-tier GitHub actions require typed owner/name, Gmail send requires its own confirmation, and expired/older reviews SHALL not be inferred from the answer.
5.5 THE last review result in a group SHALL carry a `groupPrompt` that names the count and every target, says which members need the card, and tells the model to ask once.
5.6 EACH member SHALL be approved with its own digest, `operationId` and `via`, and IF one member fails its checks (for example `review_changed`), THEN only that member SHALL fail.
5.7 THE model SHALL still be unable to approve. A group SHALL be decided only by card controls or the user's own short yes or no.
5.8 THE Notion and GitHub shared-location guards SHALL also check at approval time, so a change prepared in the same batch as a private read gets the raised tier.

## Requirement 6: The model knows how to do this

6.1 THE instruction of every `parallel` tool SHALL tell the model to handle up to 10 items in one turn with one call per item, to prepare all changes in the same turn and ask the group's question once, to say how many matched when there are more than 10, and to summarise what it read briefly.
6.2 THE Notion instruction SHALL NOT tell the model to stop after the first review or to offer the card instead of reading.

## Requirement 7: Verification on every client

7.1 THE shared fixture `tool-scheduler.json` SHALL describe batches with expected start order, overlap and response order, and web, Android, macOS and iOS SHALL each replay it.
7.2 THE `voice-approval.json` fixture SHALL gain group vectors (mixed integrations, a high-tier member, a changed member, a new turn, an 11th review), replayed on every client.
7.3 THE Notion and GitHub contract fixtures SHALL gain parallel-read and group-approval steps, recorded from the backend and replayed on every client. (Google's responses don't change shape, so its contract is unchanged.)
7.4 THE backend tests SHALL cover 3.1–3.5 and SHALL include a Hypothesis property over random batches.
7.5 `python3 scripts/check-tool-parity.py` and `python3 scripts/regression.py --all` SHALL pass.

## Requirement 8: iPhone and iPad

8.1 THE iOS app SHALL use the macOS `ToolScheduler.swift` and tool declarations unchanged.
8.2 `check-tool-parity.py` SHALL fail if `frontends/ios/project.yml` stops including `../macos/Orbit` or excludes anything under it, so the iOS app can't drop a tool declaration.
