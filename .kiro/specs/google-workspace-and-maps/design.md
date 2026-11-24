# Design: Google Workspace and Maps

Status: draft for review. No code has been written.
Workflow: design-first. `requirements.md` and `tasks.md` are derived from this document.

## 1. Goal

Orbit should handle everyday Google requests quickly and safely by voice or text on web, Android and macOS:

| Area | Examples |
| --- | --- |
| Maps | "Find a quiet café near me", "How long to drive to the airport at 8?", "Petrol stations on the way to Pune" |
| Gmail | "Any new email from Priya?", "Read the latest one", "Reply that I'll join", "Email Alex the agenda" |
| Google Chat | "What's new in the Design space?", "Tell the team space I'm running late" |
| Calendar, later phase | "What's on today?", "Add lunch at that café on Friday" |

## 2. Current state (verified in code and against Google docs, 19 Nov 2026)

### 2.1 What works today

- **Gateway.** `backend/src/orbit/workspace/` is a generic remote-MCP gateway for Gmail, Chat, Calendar, Docs and Sheets (`shared/config/google-workspace.json`).
  - It uses the official `mcp` SDK over Streamable HTTP.
  - Each connected account is OAuth'd with PKCE, a nonce and hashed one-time state, with Fernet-encrypted tokens. Several Google accounts can be linked to one Orbit account.
- **Model tool `google_workspace`.** It offers the operations `status`, `connections`, `tools` (discover), `call` (with `argumentsJson`) and `task`.
  - Reads run when the tool is on `readTools`.
  - Everything else becomes a `pending` review action. The digest binds the connection revision and tool schema, and the review expires after 10 minutes. Execution is reserved atomically, an unclear outcome becomes `unknown`, and Google form or URL elicitations are passed through.
  - The model can't approve.
- **Content screening.** `screening.py` applies three regexes against instruction-override and credential-extraction text.
- **Clients.** All three have a `WorkspaceStore` that polls every 4 s, plus account and action cards. Result cards render provider output as text or JSON.
- **Tests.** 18 backend tests cover OAuth, ownership, approval, concurrency, unknown outcomes, elicitation and screening.

### 2.2 What blocks real use

| # | Finding | Effect |
| --- | --- | --- |
| G1 | Not configured on this machine: no `backend/.env`, no `.secrets/google-oauth-client.json`, no Fernet key | Every Google request returns "not set up" |
| G2 | Gmail, Chat, Calendar, Docs and Sheets MCP servers are **Developer Preview** and need program membership | Needs your Google account to be accepted, outside Orbit's control |
| G3 | **The Gmail MCP server has no send tool.** Its tools are `create_draft`, `get_message`, `get_thread`, `label_*`, `unlabel_*`, `list_drafts`, `list_labels` and `search_threads` ([Gmail MCP reference](https://developers.google.com/workspace/gmail/api/reference/mcp)) | "Send an email" can only make a draft today |
| G4 | The Chat MCP server **does** have `send_message`, plus `search_conversations`, `list_messages`, `search_messages`, `list_memberships`, `mark_as_read`/`unread` and notification settings ([Chat MCP reference](https://developers.google.com/workspace/chat/api/reference/mcp)). Writes need a configured Chat app | Chat send fits the existing review flow |
| G5 | The generic flow makes the model discover tools, then fetch a schema, then build `argumentsJson`. That is 2–3 round trips per request, and `gateway.get_tool` lists the catalog again on every call and every approval | Slow and error-prone over voice |
| G6 | Result cards show raw JSON | Hard to read; no email, message or place layout |
| G7 | `readTools` includes `get_draft` and `get_profile`, which the current Gmail server doesn't list | Harmless, but out of date |
| G8 | Google requires screening for indirect prompt injection with Model Armor *or* a documented own solution that users accept ([Gmail MCP security note](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)). Orbit has regexes and docs, but no user-facing disclosure or acceptance | A compliance gap before real accounts |
| G9 | No Maps support at all | |
| G10 | No way to resolve "Alex" to an email address | The model would guess addresses |

### 2.3 Maps options (researched)

| Option | Facts | Fit |
| --- | --- | --- |
| **A. Maps Grounding Lite MCP** (`https://mapstools.googleapis.com/mcp`) | Tools: `search_places`, `compute_routes`, `search_along_route`, `lookup_weather`, `resolve_names`, `resolve_maps_urls`. Streamable HTTP. Auth is an **API key** (`X-Goog-Api-Key`) or OAuth scope `maps-platform.mapstools`. Needs billing; a free Maps Demo Key exists for prototyping. Results include `googleMapsLinks.placeUrl` and `attribution` ([Grounding Lite](https://developers.google.com/maps/ai/grounding-lite)) | **Chosen.** No per-user Google sign-in, not in Developer Preview, includes routes, and reuses the backend's MCP client |
| B. Firebase AI Logic "Grounding with Google Maps" | GA in the SDKs, but only for non-Live models (for example `gemini-3.8-flash` and `gemini-3.5-flash-lite`). Routing and search-along-route aren't supported yet ([Firebase docs](https://firebase.google.com/docs/ai-logic/grounding-google-maps)) | Not usable from the Live session Orbit runs. Would need a second model call per request. Kept as a fallback (decision D2) |

**Attribution rules for both options.** Sources must follow the content they support and be viewable in one interaction. Voice-first apps must also:
- show sources in a **companion UI with a verbatim record of the voice conversation**;
- **actively disclose** at the time of the interaction that answers may include Google Maps content;
- keep a **persistent disclosure**, for example in a settings menu.

Orbit currently shows only the latest reply (§7.3 addresses this).

**Also relevant.** Firebase AI Logic requires App Check enforcement from 2 November 2026. Orbit already uses App Check, so nothing changes, but debug tokens must stay registered.

## 3. Scope

**In scope:**
1. **Curated intents** on top of the existing generic gateway: Gmail check, search, read, draft and send; Chat find-space, read and send; Maps places, routes, along-route search and weather. Each intent is one model call, one backend call, and one typed card.
2. **Gmail send.** An Orbit review card, then the Gmail REST API (`users.drafts.create` and `users.drafts.send`) under the `gmail.compose` scope Orbit already requests, with a 10-second undo window and reconciliation of uncertain sends.
3. **Recipient resolution** from the user's own Gmail history. Every resolved address is shown in the review.
4. **Maps** through Grounding Lite with a server-held API key, optional coarse device location, attribution-compliant place and route cards, and the voice disclosures.
5. **A session transcript panel** (in memory only) on every client, to meet the Maps voice-first requirement and to make Google results reviewable.
6. **Prompt-injection disclosure and acceptance** before the first Google account connection, and an option to add Model Armor (decision D4).
7. Catalog caching, refreshed `readTools`, and typed result cards.

**Later phases:** Calendar agenda and creating an event from a place (§10), Drive search, contacts through the People API, Classroom and Slides, and attachments.

**Unchanged:**
- the generic `google_workspace` operations (`status`, `connections`, `tools`, `call`, `task`), kept as the fallback for anything not curated;
- OAuth, connection storage, the action state machine, elicitation handling, and the model's inability to approve.

## 4. Architecture

```mermaid
flowchart LR
  subgraph Client["Web, Android, macOS"]
    GW_T["google_workspace tool<br/>(+ curated intents)"]
    MAP_T["google_maps tool (new)"]
    LOC["Coarse location helper<br/>(explicit permission)"]
    CARDS["Typed cards: mail list, thread,<br/>email review, chat, places, route"]
    TX["Session transcript panel<br/>(in memory)"]
  end
  subgraph Backend["FastAPI"]
    INT["workspace/intents.py<br/>intent → MCP tool + argument builder"]
    GWY["workspace/gateway.py (existing)<br/>review, approve, unknown, elicitation"]
    CAT["catalog cache (new)<br/>per connection + service, 10 min"]
    MAIL["workspace/gmail_send.py (new)<br/>MIME builder, REST drafts.create/send,<br/>undo window, reconciliation"]
    MAPS["maps/ (new)<br/>Grounding Lite MCP client, API key,<br/>rate limits, result shaping"]
    SCR["screening.py (+ optional Model Armor)"]
  end
  GWS["Google Workspace MCP<br/>gmail, chat, calendar…"]
  GREST["Gmail REST API"]
  MAPSMCP["mapstools.googleapis.com/mcp"]
  GW_T --> INT --> CAT --> GWY --> GWS
  INT --> MAIL --> GREST
  MAP_T --> MAPS --> MAPSMCP
  LOC --> MAP_T
  GWY & MAIL & MAPS --> SCR
  INT & MAPS --> CARDS
  CARDS --> TX
```

## 5. Curated intents (`google_workspace`)

The tool gains one operation, `intent`, with an `intent` name and typed parameters. The model no longer needs discovery for common requests.

| Intent | Parameters | Maps to | Class |
| --- | --- | --- | --- |
| `mail.check` | `connectionId?`, `since?` (`1d` default), `max≤10` | `search_threads` with `is:unread newer_than:<since>` (in:inbox) | read |
| `mail.search` | `query` (Gmail search syntax, ≤ 300 chars), `max≤10` | `search_threads` | read |
| `mail.read` | `threadId` or `messageId` | `get_thread` / `get_message` | read |
| `mail.draft` | `to[]`, `cc[]?`, `subject`, `body`, `replyToMessageId?` | `create_draft` (MCP) | write, review |
| `mail.send` | Same as `mail.draft`, or `draftId` | Orbit `gmail.send` action (§6) | write, review, undo |
| `mail.resolve_recipient` | `name` | `search_threads` `from:<name> OR to:<name>`, newest 20; extracts distinct addresses | read |
| `chat.spaces` | `query?` | `search_conversations` | read |
| `chat.read` | `conversationId`, `max≤20` | `list_messages` | read |
| `chat.search` | `query` | `search_messages` | read |
| `chat.send` | `conversationId`, `text ≤ 4000`, `threadId?` | `send_message` | write, review |

**Mapping table.** `shared/config/workspace-intents.json` holds, for each intent: the MCP tool name, a parameter-to-argument template, a result extractor (JSONPath-like field picks), and the card kind.

The **exact MCP input and output schemas aren't published in full** in the reference pages I read. Task 2 records them from a real `tools/list` once preview access exists, and the mapping is checked against them.
- If a mapped tool is missing or its schema hash changes, the intent returns `unsupported` with the reason.
- The model can then use the generic `tools`/`call` path, which still works.

**Catalog cache.** Key `(uid, connectionId, service)`, TTL 10 minutes, storing `{tools, schema hashes}`. It is invalidated on reconnect, label change or a schema mismatch.
- `get_tool` and `approve` read from the cache.
- The approval-time schema check still compares hashes. On a cache miss it lists the tools again, so the existing safety guarantee holds.

**Result shaping.** The backend turns MCP results into compact, typed payloads for the model *and* the card:
- `MailThreadSummary`: `{threadId, from, subject, snippet ≤ 200, date, unread, labels}`.
- `MailMessage`: the body as plain text ≤ 8000 characters, with HTML stripped to text and remote content never loaded.
- `ChatMessage`: `{sender, text ≤ 2000, time, threadId}`.

The full provider JSON stays in the action record for "Show raw".

**Account choice** is unchanged. An explicit `connectionId` or exactly one eligible account is required, otherwise the intent returns `account_selection_required`.

## 6. Gmail send

### 6.1 Why the REST API

The Gmail MCP server stops at drafts (G3). Orbit already requests `gmail.compose`, which allows creating and sending drafts through the Gmail API, and `gmail.readonly` for checking results.

Sending through REST keeps the decision with the user, on Orbit's own review card. It also lets Orbit control the message headers, which is what makes reconciliation possible.

The alternative (decision D1) is draft-only: Orbit creates the draft and shows **Open in Gmail to send**. That needs no extra code path but more taps.

### 6.2 Flow

```mermaid
sequenceDiagram
  actor U as User
  participant C as Client
  participant B as Backend
  participant G as Gmail REST
  U->>C: "Email Alex the agenda for Friday"
  C->>B: intent mail.resolve_recipient {name: "Alex"}
  B-->>C: candidates [alex@x.com (12 threads), alex.k@y.org (1)]
  Note over C: model asks the user if ambiguous
  C->>B: intent mail.send {to, subject, body}
  B->>B: build MIME, validate, digest, action pending (gmail.send)
  B-->>C: review card: From, To, Cc, Subject, full body, "first time writing to" flags
  U->>C: Send (card button)
  C->>B: approve {digest}
  B->>B: status=sending_scheduled, undoUntil=now+10 s
  U-->>C: (optional) Undo within 10 s → cancelled, nothing created
  B->>G: drafts.create(raw MIME with Message-ID <orbit.{actionId}@{senderDomain}>)
  B->>G: drafts.send(draftId)
  G-->>B: message {id, threadId}
  B-->>C: succeeded {messageId, threadId}
```

### 6.3 Rules

- **MIME builder** (`gmail_send.py`, Python `email.message.EmailMessage` with `policy.SMTP`):
  - `From` is the connection's email.
  - At most 20 recipients in total, each validated as an `addr-spec`. Display names are encoded with RFC 2047.
  - Subject ≤ 250 characters. The body is plain text, ≤ 100 kB, UTF-8.
  - **No CR or LF** is allowed in any header value. No attachments, no BCC in slice 1, no custom headers.
  - Replies set `In-Reply-To`/`References` from the original message's headers, fetched by the backend rather than supplied by the model, and the same `threadId`.
- **Digest** is the hash of the canonical `{connectionId, connectionRevision, from, to, cc, subject, body, replyTo}`.
- **New `gmail.send` states:** `pending → sending_scheduled → sending → succeeded | failed | unknown`, plus `cancelled` (undo) and `expired`. These are added to the existing `workspace_actions` lifecycle, reusing its table, digest, expiry and reservation.
- **Undo.** The backend waits 10 s after approval before calling Gmail. Cancel during `sending_scheduled` moves the action to `cancelled`; nothing has been created at Google. After `sending` starts, undo is no longer offered.
- **Reconciliation.** If `drafts.send` times out or the process restarts, the action is `unknown`. The **Check Gmail** button, and an automatic one-shot check on the next read, run `users.messages.list q="rfc822msgid:<orbit.{actionId}@…>"` (readonly scope):
  - found in Sent → `succeeded (reconciled)`;
  - a draft with that Message-ID still exists → `failed (not sent; draft kept)`, with an **Open draft** link;
  - neither → still `unknown`.

  Orbit never re-sends automatically.
- **First-time recipient flag.** The review marks any recipient with no earlier thread in the account ("You haven't emailed this address before").

### 6.4 Recipient resolution

`mail.resolve_recipient` returns at most 5 candidates `{name, email, lastContact, threadCount}`. They are extracted only from the user's own messages that the search returned, are never invented, and are screened.

The instruction requires the model to ask when there is more than one candidate or none. Contacts through the People API is a later phase (decision D5).

## 7. Google Maps (`google_maps` tool)

### 7.1 Tool

| Operation | Grounding Lite tool | Server-side limits |
| --- | --- | --- |
| `places {query, nearMe?, pageSize≤5, details?}` | `search_places` | `page_size` capped at 5 unless the user asks to compare more (max 10); `include_extended_details` only when `details=true` |
| `route {origin, destination, stops?≤5, mode, departAt?/arriveAt?, traffic?}` | `compute_routes` | No polyline; alternatives only if asked; traffic-aware only if `traffic=true` |
| `along_route {query, origin, destination}` or `{routeToken}` | `search_along_route` | `DRIVE` default |
| `weather {place or nearMe, when?, kinds[]}` | `lookup_weather` | `kinds` from `WEATHER`, `AIR_QUALITY`, `POLLEN` |
| `open {placeUrl}` | (client only) | Opens a validated Google Maps URL |

`resolve_names` and `resolve_maps_urls` are used internally. They aren't exposed separately. `resolve_maps_urls` handles a Maps link the user pastes.

### 7.2 Backend

- `maps/client.py` opens a Streamable HTTP MCP session to `https://mapstools.googleapis.com/mcp` with the header `X-Goog-Api-Key: $ORBIT_MAPS_API_KEY`.
  - The key exists **only on the backend**, restricted to the Maps Experience agent tools API, and by server IP in production.
  - It is not related to the Firebase API key in client configs.
- Results are shaped into:
  - `Place {name, address, location, rating?, openNow?, placeUrl, reviewsUrl?, attribution}`;
  - `Route {distanceText, durationText, mode, departure, arrival?, attribution, retrievalToken?}`;
  - `Weather {...}`.

  The tool's `summary` and its `[n]` citations are kept, so the card can place sources immediately after the text.
- **Location.** The client sends `nearMe` as `{lat, lng}` rounded to 2 decimals (about 1.1 km) only after the user grants permission and asks for something nearby. The backend uses it as `location_bias` and **doesn't store it**: it isn't written to the database or logs.
- **Limits.**
  - Per account: 60 Maps calls per hour and 300 per day.
  - Per process: a cap on concurrent calls.
  - Configurable in `shared/config/maps.json`. Over the limit returns `rate_limited`.
- **Availability.** If `ORBIT_MAPS_API_KEY` isn't set, the result is `not_configured`. Maps doesn't need Workspace preview access or a Google account connection, only a signed-in Orbit account.

### 7.3 Attribution and disclosure (compliance)

- **Places card.**
  - The summary text is followed **immediately** by its sources.
  - Each place shows its name, address, open-now status and rating if returned, a link built from `placeUrl` with the label "Google Maps", and the Grounding Lite attribution text.
  - Everything is visible on the card without extra navigation.
- **Route card.** Distance, duration, mode, times, attribution, and **Open in Google Maps**. Orbit never invents turn-by-turn directions; the instruction forbids it.
- **Active disclosure.** The first Maps answer in each Live session includes a spoken line, "This uses Google Maps information; sources are on the card". The tool result carries `discloseOnce: true` and the instruction requires it. The card also shows "From Google Maps" text.
- **Persistent disclosure.** The account menu gets an **About Google content** item: "Answers may include Google Maps content. Sources appear on result cards and in the conversation panel."
- **Companion UI with the verbatim record.**
  - A new **Conversation** panel on every client (overflow menu, and a "Sources" tap on any Maps card) lists the current session's input and output transcriptions **verbatim**, with the cards attached at the point they appeared.
  - It is **memory only** and cleared when the session ends or the user signs out. This keeps Orbit's "no persistent history" rule.
  - Decision D3: confirm that a session-scoped record meets your reading of the requirement. Google's text doesn't specify how long the record must be kept.
- **Opening Maps:**
  - web uses `<a target=_blank rel="noopener noreferrer">`;
  - Android uses `ACTION_VIEW` without a package, so the Maps app or browser resolves it;
  - macOS uses `NSWorkspace.open`.
  - In every case the URL must be https on `www.google.com/maps`, `maps.google.com`, `maps.app.goo.gl` or `google.com/maps`, as returned by Google. Model-built URLs are rejected.

### 7.4 Device location (new permission on all clients)

| Platform | Mechanism | New config |
| --- | --- | --- |
| Web | `navigator.geolocation.getCurrentPosition({enableHighAccuracy: false, maximumAge: 300000})` | None (secure context already required) |
| Android | `ACCESS_COARSE_LOCATION` only, via the fused or platform `LocationManager` | Manifest permission; runtime request on the first "near me" |
| macOS | CoreLocation `requestWhenInUseAuthorization`, reduced accuracy | `NSLocationUsageDescription` in `Info.plist` |

- Location is requested only after an explicit "near me" request, never at launch.
- If permission is denied, the model asks for a city or area instead.
- The setup guide gets an optional "Location for nearby places" step on every platform (§9).

## 8. Safety and consent

- **Writes.** Every write (`mail.draft`, `mail.send`, `chat.send`, and generic `call` writes) keeps the human review card. The card shows:
  - the account (label and email);
  - for chat, the space or person name, resolved by the backend from `search_conversations` rather than taken from the model;
  - the full text.

  A spoken "yes" is still not approval.
- **Prompt injection (G8).**
  - Before the **first** Google account connection on an Orbit account, the account card shows a disclosure. It says that emails, chat messages and documents can contain hidden instructions, that Orbit screens them but can't catch everything, and that Orbit never sends or posts without the user's review. The user taps **I understand**.
  - Acceptance is stored server-side with a version (`google_disclosure_v1`, timestamp). Connections are refused with `disclosure_required` until it exists.
- **Model Armor (decision D4).** An optional `ORBIT_MODEL_ARMOR_TEMPLATE` makes `screen()` also call the Model Armor sanitize API on provider responses and outgoing write bodies. If it's unavailable, the request fails closed for writes and falls back to regex screening for reads. Off by default.
- **Data handling.**
  - Mail and chat content is sent to the cloud Live model when the user asks Orbit to read or summarise it. This is the existing behaviour, now stated in the disclosure.
  - Bodies in `workspace_actions` stay Fernet-encrypted.
  - Read results are purged after 24 h, as today.
- **Scopes** are unchanged for Gmail and Chat. Maps uses an API key, so there is no new user scope. Public release still needs Google's restricted-scope verification for `gmail.modify`/`gmail.compose`, as today.

## 9. Client changes (same on all three platforms)

1. **Tool declarations.**
   - `google_workspace` gains `operation=intent` with `intent` (enum) and `paramsJson`.
   - A new `google_maps` tool is added.
   - Both are hand-written in `firebase.ts`, `VoiceViewModel.kt` and the Swift tool files, following the existing pattern. The enums come from the shared config.
2. **Cards (new trusted kinds):**
   - `mail_list`: threads with sender, subject, snippet, time and unread state;
   - `mail_thread`;
   - `email_review`: From/To/Cc/Subject/body, first-time flags, **Send**/**Cancel**, then a 10 s **Undo** countdown, then the result with **Open in Gmail**;
   - `chat_messages`;
   - `chat_review`;
   - `places`;
   - `route`.

   Existing generic `workspace` cards remain for uncurated tools.
3. **Conversation panel** (in memory) and **About Google content** in the account menu.
4. **Location helper** and the optional setup step. The `setup-tool.json` steps gain `location`. The model still can't grant it.
5. **Disclosure acceptance** UI on the Google accounts card.

## 10. Calendar (phase 2, outline)

- `calendar.agenda {day}` maps to `list_events`.
- `calendar.free {range}` maps to `find_free_time`.
- `calendar.create {title, start, end, location?: Place}` creates a review card. The event location comes from a Maps place the user selected (`placeUrl` and address). Times use the existing `DeviceTime` rules.

## 11. Configuration you'll need to provide

| Item | Where | Needed for |
| --- | --- | --- |
| Google Workspace Developer Preview membership | Google | Gmail, Chat, Calendar MCP |
| Web OAuth client with "Use this client for an AI-powered agent" | `backend/.secrets/google-oauth-client.json` | All Workspace |
| `ORBIT_GOOGLE_TOKEN_KEY` (Fernet) | `backend/.env` | All Workspace |
| Gmail API and Gmail MCP API enabled; Chat API, Chat MCP API and a Chat app configured | Google Cloud | Mail; Chat send |
| Maps Experience agent tools API enabled with billing, plus a restricted API key (or the Demo Key for prototyping) | `ORBIT_MAPS_API_KEY` in `backend/.env` | Maps |
| Optional Model Armor template | `ORBIT_MODEL_ARMOR_TEMPLATE` | D4 |

**Recommended build order.** Maps can be built and demoed first, because it needs only an API key. Mail and Chat need preview access.

## 12. Testing approach

- **Fake MCP servers.** In-memory `FastMCP` servers for gmail, chat and mapstools, whose schemas are recorded from the real servers (task 2), using the existing `test_official_mcp_sdk_protocol` pattern.
- **Fake Gmail REST.** `httpx.MockTransport` that simulates `drafts.create`, `drafts.send` and `messages.list`, including timeouts and lost responses.
- **Property tests (Hypothesis):**
  - **MIME builder.** For arbitrary Unicode names, subjects and bodies, and adversarial strings containing CR, LF and header-like text, the output parses back to the same fields, contains no injected headers, and every recipient is a validated address.
  - **Recipient extraction.** It never returns an address absent from the input messages.
  - **Location rounding.** The output is always within 0.01° and never more precise.
  - **Maps URL validator.** Only the allowed Google hosts pass.
  - **Send state machine.** At most one `drafts.send` per action, nothing sent after undo or cancel, `unknown` never auto-resends, and reconciliation never changes `succeeded` to anything else.
- **Contract fixtures.** These are shared by all clients' tests.
- **Live acceptance** after configuration: one test account and one test Chat space, with reads and writes against deliberately chosen test resources.

## 13. Risks

| Risk | Mitigation |
| --- | --- |
| Preview tools change names or schemas | Recorded schemas, hash checks, `unsupported` fallback to the generic path |
| Sending to the wrong person | Recipient resolution shows candidates; review lists every address; first-time flag; 10 s undo |
| Header or MIME injection | Strict builder; CR/LF rejected; property tests |
| Uncertain send | `unknown` plus Message-ID reconciliation; never auto-resend |
| Maps cost | Page-size and detail caps; per-account rate limits; traffic only on request |
| Maps compliance for voice | Card sources next to the text, spoken disclosure once per session, persistent menu disclosure, session conversation panel |
| Location privacy | Opt-in, coarse, rounded, not stored, only for "near me" |
| Prompt injection from mail or chat | Screening (optionally Model Armor), untrusted marking, review on every write, disclosure accepted by the user |

## 14. Open decisions

- **D1. Email sending.** Send through the Gmail REST API after an Orbit review with a 10 s undo (recommended), or draft only with "Open in Gmail to send".
- **D2. Maps provider.** Grounding Lite MCP on the backend (recommended), or Firebase AI Logic Maps grounding through a second non-Live model call from the client (no routes).
- **D3. Conversation panel.** Is an in-memory, session-only panel acceptable for the Maps "verbatim record" requirement? The alternative is persisting transcripts, which would change Orbit's privacy position.
- **D4. Model Armor.** Optional and off (recommended for the hackathon), or required for Workspace.
- **D5. Contacts.** Gmail-history recipient resolution only (recommended), or also the People API (new scope).
- **D6. Build order.** Maps → Gmail → Chat → native parity → Calendar (recommended).

## 15. iPhone and iPad

Requirement 10. The Google stores and cards are shared Swift. `LocationHelper` asks for when-in-use authorization on first use. The Google accounts card opened in the simulator (24 Nov 2026); a real connection is untested because this machine has no OAuth client or Maps key.

## 16. Revision: Google's REST APIs instead of the preview MCP servers (24 Nov 2026)

Google's Workspace MCP servers answer `tools/list` for any project but refuse every call unless the Cloud project is enrolled in the Workspace Developer Preview (Gmail, Calendar: "requires ... enrolled in the Google Workspace Developer Preview Program"; Chat: "Chat MCP access is not enabled for this project"). The user chose not to enroll.

- `workspace/rest.py` defines a fixed catalog per service with the MCP tool names the intents use (`search_threads`, `get_thread`, `create_draft`, `search_conversations`, `list_messages`, `search_messages`, `send_message`) plus Calendar, Docs and Sheets tools, and returns MCP-shaped results (`content` text and `structuredContent`). `transport.catalog` and `transport.call` dispatch to it unless `ORBIT_GOOGLE_TRANSPORT=mcp`.
- Nothing above the transport changed: discovery, schema validation, screening, digest-bound reviews, the approved-run slot, intents and cards.
- Reads versus writes still come only from `readTools`; a test fails if a REST write is listed there.
- Google errors become tool errors carrying Google's reason (for example a disabled API or a missing Chat app); 401 asks for a reconnect and 429 goes through the shared limiter.
- Rejected: a community Google Workspace MCP server run locally (third-party code holding the tokens and defining tool behaviour).

