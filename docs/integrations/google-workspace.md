# Google Workspace in Orbit

1. [Documentation index](../README.md)

Orbit provides a shared Google Workspace gateway for Gmail, Chat, Calendar, Docs, Sheets and Drive. Web, Android, macOS and iOS use the same authenticated FastAPI backend. Typed input and Firebase AI Logic Live voice discover tools, read account data and prepare reviewed writes. OAuth credentials and token encryption are configured on the backend.

## What is available

The default transport calls Google's REST APIs through tools defined in `backend/src/orbit/workspace/rest.py`. Each tool has a name, JSON input schema, read classification and a result shape used by the gateway, intents and cards. `ORBIT_GOOGLE_TRANSPORT=mcp` selects Google's preview MCP catalogs for supported services; Drive uses REST.

| Service | Reads (run at once) | Writes (need approval on the review card) |
| --- | --- | --- |
| Gmail | `search_threads`, `get_thread`, `get_message`, `list_labels`, `list_drafts` | `create_draft`, `modify_labels`. Sending is the separate `mail.send` flow with its 10 s undo |
| Google Calendar | `list_calendars`, `list_events` (recurring events expanded), `get_event`, `query_free_busy` | `create_event`, `update_event`, `delete_event` (guests aren't emailed unless `sendUpdates` is set) |
| Google Docs | `read_doc` (title and text, tables as rows) | `append_text`, `replace_text` |
| Google Sheets | `get_spreadsheet`, `get_values` | `update_values`, `append_values` |
| Google Chat | `search_conversations`, `list_messages`, `search_messages` | `send_message` |
| Google Drive | `search_files` (words, name, folder, type, date, shared with me), `list_folder`, `get_file`, `read_file` (Docs and Slides as text, Sheets as CSV, text, CSV, JSON and Markdown files up to 1 MB), `list_permissions` | `create_folder`, `create_file` (text or a Google Doc), `update_file_content` (text files), `rename_file`, `move_file`, `copy_file`, `trash_file`, `restore_file`, `share_file` (one person by email as viewer, commenter or editor), `unshare_file` |

- Read results show as cards, not raw JSON: when a read succeeds the backend adds `result.view` (`workspace/views.py`). Mail and Chat messages use the mail and chat cards; events, labels, drafts, calendars, busy times, spaces and sheet lists are rows; a Doc is plain text; cell values are a table that scrolls inside the card. Links open only on https Google hosts (`calendar.google.com`, `www.google.com`, `docs.google.com`, `mail.google.com`, `meet.google.com`). Unknown tools keep the raw data view. Clients drop `result.view` from what they send back to the model.
- Which tools run without review is decided by `readTools` in `shared/config/google-workspace.json`; `tests/test_google_rest.py` fails if a write is ever listed there.
- Drive uses the full `https://www.googleapis.com/auth/drive` scope (decision: all access). Orbit never deletes a file permanently (only trash, which can be restored for 30 days), never shares publicly or with "anyone with the link", and never transfers ownership. Every Drive change shows a review card that names the files and folders it touches (`driveTargets`). Search queries are built from typed fields with quotes escaped, so the model can't inject Drive query syntax. Drive has no Google MCP server, so it works only with the REST transport.
- **Setup for Drive:** enable the **Google Drive API**, add the `https://www.googleapis.com/auth/drive` scope under Google Auth Platform → Data access, then **Reconnect** each Google account with Google Drive ticked. Until then Drive requests say the account needs to be reconnected.
- Chat has no text search in its REST API, so `search_messages` scans the 50 most recent messages of the 8 most recently active spaces and says so in its result.
- Chat works only for Google Workspace accounts and needs a Chat app configured under Google Chat API → Configuration; personal Gmail accounts get no spaces.
- **File previews:** `preview_file` (Drive) and the Preview button on Gmail attachments show images, PDFs, Google and Office documents (as PDF), Markdown, HTML, text and CSV on the card; the model gets only the file's details. See `docs/features/file-previews.md`.
- With several connected accounts, a request may name the account by its email, label or email domain instead of its `connectionId`. The backend accepts that only when exactly one of the user's accounts matches; otherwise it asks which account to use.
- Docs and Sheets accept document/spreadsheet IDs from their links; Drive search and folder tools can resolve files through the connected account.
- Google's preview MCP servers are optional: set `ORBIT_GOOGLE_TRANSPORT=mcp` in `backend/.env` once the Cloud project is enrolled in the Developer Preview. The gateway then discovers Google's own tool catalogs instead.

## User flow

1. Sign in to Orbit with a verified email. Google service connections are separate from that sign-in.
2. Open **··· → Google accounts and tasks**, or ask Orbit about Google connections. A glass card appears on the same assistant screen.
3. After server setup, choose services, select **Add Google account**, then **Continue with Google**. Consent opens in a browser; Orbit stops voice before opening it. Return to Orbit and refresh.
4. Repeat to add a personal, work, or other account. Label each connection and select the account to use. Reconnecting updates the same Google identity; it cannot silently replace it with another identity. Multiple accounts never change the Orbit login.
5. Ask by typing or speaking. Examples: “Read today's events from my Work account,” “Find unread Gmail threads from Alex,” “Read this Google Doc: [document ID],” or “Set A1 in this spreadsheet to 42.” Ask Orbit to clarify the account when ambiguous.
6. Reads produce a card identifying the service and Google account, plus the real provider result. The assistant can summarize that result. Provider content is rendered as plain text/JSON, including HTML strings.
7. Writes produce a **pending review card** with the account, tool and exact arguments. The user can approve through the card or their own spoken/typed answer under the [confirmation rules](../features/confirmations.md). Gmail sends need their own confirmation and retain the undo window. Editing a proposal requires a fresh review/digest.
8. Google can request an additional form or URL confirmation. Orbit displays it separately. A user must answer the form or finish the Google page and continue; Orbit never auto-accepts it.
9. Ask “Check that task” to retrieve the returned task's actual state. Approving a review is not proof of success. In-flight tasks continue on the backend even if voice stops. Cards refresh their state while the app is open; **Refresh accounts and tasks** can recover pending tasks on another client.

Before configuration, the account card says Google services are not set up and disables **Add Google account**. Voice and reminders retain their existing behavior. A stopped backend is shown as a connection error in the account card, rather than as a successful Google connection.

## Account connection flow

This flow is available after backend OAuth configuration and required Google access are supplied. Repeating it adds multiple Google accounts under the same Firebase UID.

```mermaid
sequenceDiagram
    actor User
    participant Client as Orbit connection card
    participant API as FastAPI OAuth service
    participant Google as Google OAuth in browser
    participant DB as Private SQLite
    User->>Client: Add or reconnect a Google account, choose services
    Client->>API: POST connect with Firebase ID token
    API->>DB: Store expiring single-use state, PKCE, nonce, and owner binding
    API-->>Client: Return authorization URL
    Client->>Client: Stop cloud voice before opening consent
    User->>Google: Choose account and grant requested access
    Google->>API: Browser callback with state and authorization code
    API->>Google: Exchange code and validate Google identity and nonce
    API->>DB: Encrypt tokens, save connection under Firebase UID and Google subject
    API-->>User: No-store completion page, no tokens returned to the browser
    Client->>API: Refresh owned connections
    API-->>Client: Safe connection IDs, labels, services, and status
```

An existing Google subject is reconnected rather than duplicated. Explicit reconnect cannot silently switch to another Google identity. Connection selection is local to each Orbit workspace; saved connection ownership is shared through the backend.

## Tool execution flow

A Firebase Live function call can discover tools, request a read, prepare a write, or query a returned task. It cannot approve a write or answer a Google confirmation.

```mermaid
flowchart TD
    Tool["google_workspace call from the client"] --> Auth["Verify Firebase UID and backend configuration"]
    Auth --> Account{"Owned Google account is unambiguous?"}
    Account -->|"No"| Choose["Ask user to select or connect an account"]
    Account -->|"Yes"| Validate["Discover actual tool schema; validate arguments and screen untrusted data"]
    Validate --> Read{"Tool is on the conservative read allowlist?"}
    Read -->|"Yes"| Execute["Execute through the configured REST or MCP transport"]
    Read -->|"No"| Pending["Save pending review with exact account, tool, arguments, digest, and expiry"]
    Pending --> Review{"Human review card action"}
    Review -->|"Cancel or expire"| NoWrite["Do not execute the prepared write"]
    Review -->|"Approve change"| Binding["Recheck digest, connection revision, schema, and expiry"]
    Binding -->|"Stale or changed"| NewReview["Reject approval; prepare a fresh review"]
    Binding -->|"Valid"| Reserve["Atomically reserve execution"]
    Reserve --> Execute
    Execute --> Confirmation{"Google requests additional human confirmation?"}
    Confirmation -->|"Yes"| Human["Display provider form or allowed Google URL"]
    Human -->|"User answers the current challenge"| Execute
    Confirmation -->|"No or confirmation completed"| Result["Save actual task outcome; clients poll and show result cards"]
```

The configured transport, enabled APIs and OAuth scopes determine available operations. Missing configuration produces an unavailable state. Voice can stop while approved backend work continues.

## Google task lifecycle

```mermaid
stateDiagram-v2
    [*] --> Pending: A write needs review
    [*] --> Executing: An allowlisted read starts
    Pending --> Executing: Valid user approval reserves execution
    Pending --> Cancelled: User cancels before execution
    Pending --> Expired: Review expires
    Executing --> ConfirmationRequired: Google requests human input
    ConfirmationRequired --> Executing: User answers the bound challenge
    Executing --> Succeeded: Provider transport returns a successful result
    Executing --> Failed: Known rejection or read failure
    Executing --> Unknown: Ambiguous write outcome or process loss
    ConfirmationRequired --> Unknown: Backend restarts; live session is lost
    Succeeded --> [*]
    Failed --> [*]
    Cancelled --> [*]
    Expired --> [*]
    Unknown --> [*]
```

`Succeeded` means the configured transport returned a successful result; inspect that result to establish what Google did. `Unknown` is not permission to retry a write with a new operation ID. Check Google first. A provider confirmation is separate from Orbit's review, and declining one does not undo an earlier external change.

## Summaries and rewrites

- **Summarize** on mail thread and Chat messages cards writes a short summary of the card's messages, on the device when it can and otherwise in the cloud. It stays on the card: it isn't sent to the conversation, stored or synced.
- **Shorter** and **Friendlier** on email and Chat drafts waiting for review rewrite the draft, prepare a new review through the same intent (new operation ID and digest) and cancel the old one. You still review and press Send or Post. The assistant has no rewrite operation.
- See [prefer-on-device features](../features/hybrid-inference.md).

## Platform behavior

| Aspect | Web | Android, including S23 FE | Native macOS on MacBook Air |
| --- | --- | --- | --- |
| Google tools | Typed/voice tool requests through FastAPI | Same gateway, native Kotlin controls | Same gateway, native SwiftUI controls |
| Account ownership | Several Google accounts per Firebase UID | Same saved connections | Same saved connections |
| Account selection | Explicit card selection, local to this workspace | Local selection for this app workspace | Local selection for this app workspace |
| Consent | Opens a Google browser tab | Opens default browser through an Android intent | Opens default browser through NSWorkspace |
| OAuth callback | Browser returns to backend | Browser returns to the same backend; refresh in app | Same backend callback; refresh in app |
| Credentials | Only Firebase ID token goes to Orbit API | Same | Same; existing Mac REST Firebase login remains |
| Read presentation | Sourced Google result card | Native sourced result card | Native sourced result card |
| Writes | Exact review, then explicit click | Exact review, then explicit tap | Exact review, then explicit click |
| Additional Google confirmation | Form/link inside task card | Native fields/link | Native fields/link |
| Network loss | Google changes are never put in a silent offline queue | Same | Same |
| Shared pending review | Stored in backend, recovered via menu | Can review the same pending task | Can review the same pending task |
| Duplicate approval | Backend atomically starts a pending task once across all clients | Same guard | Same guard |
| Unknown write outcome | Check Google; never automatically repeat the write | Same | Same |
| Voice lifecycle | Existing microphone/background behavior retained | Optional background voice/Hey Orbit; backend tasks continue; writes still need visible approval | Hiding/sleep stops voice; backend tasks continue |
| Card dismissal | Hides card only, leaves saved task | Same | Same |

All clients reach one FastAPI backend and persistent SQLite database to share connections and reviews. Users connect their own accounts. Main conversation inference is cloud Live; Summarize and Shorter/Friendlier use the separate prefer-local runner.

The selected connection is local UI state, not a global default. The model receives the selected connection ID with account status; requests bind an explicit connection ID. Changing the visible selection does not retarget an already prepared review. Signing out clears the local workspace and stops its polling; it does not disconnect server-side Google accounts or silently cancel already approved work. Pending reviews are account-owned and expire.

iOS uses the shared Swift stores, account cards and review UI. OAuth opens in the system browser; it returns to the same backend callback. See [iOS setup](../platforms/ios/README.md).

## Server configuration, when ready

Complete [core setup](../getting-started/running.md) first: a running backend, matching Firebase project, a verified Orbit user and a valid `ORBIT_GOOGLE_TOKEN_KEY`. Google provider consent belongs to the end user's Google account; the OAuth client and encryption key belong to the operator.

### 1. Choose the Google Cloud project and APIs

Use a Cloud project you administer. It may be the Firebase project's underlying Cloud project, but Workspace OAuth does not need to use the same project as Firebase Auth.

In **Google Cloud Console → APIs & Services → Library**, enable the services you want:

| Orbit service | API to enable |
| --- | --- |
| Gmail | Gmail API (`gmail.googleapis.com`) |
| Calendar | Google Calendar API |
| Docs | Google Docs API (`docs.googleapis.com`) |
| Sheets | Google Sheets API (`sheets.googleapis.com`) |
| Drive and previews | Google Drive API (`drive.googleapis.com`) |
| Chat | Google Chat API (`chat.googleapis.com`), plus its app configuration |

Orbit's default `ORBIT_GOOGLE_TRANSPORT=rest` uses these REST APIs. Developer Preview enrollment and Google's preview MCP API enablement apply only when selecting `mcp`. Drive is REST-only. If you choose MCP, follow [Google's MCP project/client requirements](https://developers.google.com/workspace/guides/configure-mcp-servers) as well as the steps here.

### 2. Configure consent, audience and scopes

Open **Google Auth Platform** in the selected Cloud project. Configure app branding/contact details and the audience. Use Internal only when every intended account belongs to the eligible organization; otherwise use External and configure its testing/publishing state. While External is in Testing, add the actual Google accounts you will connect as test users. An Orbit Firebase signup does not add a Google OAuth test user.

In Data access, configure the scopes for the selected services. The backend requests `openid`, `email` and `profile` to bind Google identity, plus the following scopes read directly from `shared/config/google-workspace.json`:

| Service | Requested scopes |
| --- | --- |
| Gmail | `https://www.googleapis.com/auth/gmail.readonly`<br>`https://www.googleapis.com/auth/gmail.compose`<br>`https://www.googleapis.com/auth/gmail.modify` |
| Google Chat | `https://www.googleapis.com/auth/chat.spaces.readonly`<br>`https://www.googleapis.com/auth/chat.memberships.readonly`<br>`https://www.googleapis.com/auth/chat.messages.readonly`<br>`https://www.googleapis.com/auth/chat.messages.create`<br>`https://www.googleapis.com/auth/chat.users.readstate`<br>`https://www.googleapis.com/auth/chat.users.spacesettings` |
| Google Calendar | `https://www.googleapis.com/auth/calendar.events`<br>`https://www.googleapis.com/auth/calendar.calendarlist.readonly`<br>`https://www.googleapis.com/auth/calendar.events.freebusy` |
| Google Docs | `https://www.googleapis.com/auth/documents` |
| Google Sheets | `https://www.googleapis.com/auth/spreadsheets` |
| Google Drive | `https://www.googleapis.com/auth/drive` |

Select only the integrations you intend to connect in Orbit. A Google connection retains its granted service set; adding Drive or another service requires reconnecting and granting that additional access. If a restricted/sensitive scope or organizational policy needs verification/admin approval, complete the provider's process before expecting access. [Google OAuth web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server)

Chat is intended for Google Workspace accounts. Configure the Chat app's metadata/visibility under **Google Chat API → Configuration** as appropriate for your organization. Merely enabling the API does not configure the Chat app, and a personal Gmail account is not a Workspace Chat account. [Chat API configuration](https://developers.google.com/workspace/chat/configure-chat-api)

### 3. Create a Web application OAuth client

Under Google Auth Platform → Clients, create a **Web application** client. Register this authorized redirect URI for local desktop development:

```text
http://localhost:8000/api/google/oauth/callback
```

The scheme, host, port and path must exactly match `ORBIT_GOOGLE_REDIRECT_URI`. `localhost` and `127.0.0.1` are different redirect strings. The callback is FastAPI on port 8000, not Vite on 5173. For optional MCP mode, apply the additional AI-agent client setting required by Google's MCP setup.

For a physical iPhone/iPad or a phone without localhost forwarding, use a reachable HTTPS callback such as `https://YOUR_BACKEND_HOST/api/google/oauth/callback` and register that exact address. The backend validator accepts HTTPS or loopback HTTP, not plain HTTP on a LAN IP. With Android adb development, forwarding port 8000 can also make the phone browser's localhost callback reach the Mac.

Download the OAuth client JSON. It must contain a top-level `web` object with `client_id` and `client_secret`. An Android/iOS client, Firebase SDK config or Desktop OAuth JSON is not this file.

### 4. Store backend credentials

From the root, create the private directory and copy your downloaded file:

```sh
mkdir -p backend/.secrets
cp "/PATH/TO/DOWNLOADED_OAUTH_CLIENT.json" backend/.secrets/google-oauth-client.json
chmod 600 backend/.secrets/google-oauth-client.json
```

Edit the existing `backend/.env`:

```dotenv
ORBIT_GOOGLE_OAUTH_CLIENT_FILE=.secrets/google-oauth-client.json
ORBIT_GOOGLE_TOKEN_KEY=YOUR_GENERATED_FERNET_KEY
ORBIT_GOOGLE_REDIRECT_URI=http://localhost:8000/api/google/oauth/callback
ORBIT_GOOGLE_TRANSPORT=rest
ORBIT_GMAIL_SEND=send
ORBIT_GMAIL_UNDO_SECONDS=10
```

Replace the key placeholder with the Fernet key created in [backend setup](../getting-started/running.md#shared-backend). The relative OAuth-file path is resolved from `backend/`. Keep the same key with the same database. To restrict mail actions to drafts, set `ORBIT_GMAIL_SEND=draft_only`. Neither the secret JSON nor encryption key belongs in a frontend bundle.

Restart FastAPI after changing `.env` or the OAuth client file. Refresh the Google account panel in Orbit. **Expected result:** configuration is available and account connection is enabled. That status does not prove the APIs/scopes have been accepted yet.

### 5. Connect the account inside Orbit

1. Sign in with a verified Orbit account.
2. Open **Google accounts and tasks**, accept the Google content notice and choose services.
3. Choose **Add Google account**, then **Continue with Google**. Use an account allowed by the OAuth audience/testing policy.
4. Inspect the requested permissions and complete Google consent. A successful callback displays the backend completion page; return to Orbit and refresh connections.
5. Give the connection a useful label such as Personal or Work. Repeat for another account if needed. Requests should name a connection when more than one is eligible.

Connections are stored under the Orbit UID and the Google identity returned by OAuth. Reconnecting an existing connection must not silently switch it to a different Google identity. Sign-out of Orbit does not revoke Google-wide consent; Disconnect removes Orbit's local grant, and the Google Account's permissions page can revoke provider consent.

### 6. Verify reads, previews and reviewed writes

Use a known test resource in the account you connected:

- Gmail: list/search a known thread and read it; the card names the account and contains actual messages or a clear empty result.
- Calendar: read today's events. Docs/Sheets: provide a known document/spreadsheet link you can access.
- Drive: find a file, then preview a supported small PDF/image/document. The preview stays in the card; metadata-only model results do not establish that preview bytes loaded successfully.
- Chat: list spaces on a Workspace account, then read a space where the account is a member.

For a write, ask for a harmless change to a test resource and inspect the prepared review. First cancel it and verify there is no success claim. Prepare again if you want to approve; confirm using the supported user control and wait for the actual result. For mail send, verify the undo countdown and delivery using a mailbox you control. The assistant's acknowledgement alone is not the provider result.

### Connection troubleshooting

| Error/state | Action |
| --- | --- |
| `not_configured` | Backend key, Web OAuth JSON path/content and server restart |
| `redirect_uri_mismatch` | Exact registered URI versus backend variable; check scheme/host/port/path |
| Callback page cannot open on a phone | Device-local localhost, adb forwarding, HTTPS callback and backend reachability |
| `access_denied` | Consent declined, missing OAuth test user or organization policy |
| Invalid/missing scope or `scope_required` | API/scope configuration and reconnect with the required selected service |
| `reconnect_required` | Refresh grant is invalid/expired/revoked; reconnect the same identity |
| `chat_app_missing` or no usable Chat spaces | Configured Chat app, Workspace account and space membership |
| Read works but write denied | Granted write scope and resource permissions; inspect the actual provider error |
| Ambiguous account | Name/select the account; do not infer one from a similarly named profile |
| `unknown` write result | Check the provider or the offered reconciliation control; do not send a fresh duplicate write |

OAuth publishing, restricted/sensitive-scope verification and organization access controls remain Google's configuration processes. The setup above establishes the local connection path; use the provider's production requirements when distributing it publicly.

## Runtime and security details

- Every API except the OAuth callback validates the current verified Firebase bearer identity. Connections and actions are looked up by **Firebase UID + opaque connection/action ID**. Google subject identity deduplicates accounts within that UID; email is a label, not an ownership key.
- OAuth uses random single-use state, PKCE S256, an ID-token nonce and audience validation, verified Google email, offline consent, and refresh tokens held only by the backend. State expires after ten minutes. Reconnecting an existing connection requires the same Google subject.
- Google tokens, OAuth state payloads, task arguments/results, and confirmation forms are encrypted with Fernet in the private backend SQLite store. Credentials never enter Firebase model tool results or client storage. Read payloads are removed after 24 hours of inactivity; write reviews/results currently remain as action records. This is **not** full conversation history, and raw audio is not saved.
- Provider base URLs and optional MCP endpoints are fixed by backend configuration. Caller-supplied server URLs and external JSON-schema references are rejected. Tool arguments are checked against the current server schema. Only a conservative named read allowlist can run without review; unknown tools require review even if their annotation claims to be read-only.
- Each review expires after ten minutes and binds immutable arguments, the account connection revision, and schema hash. Reconnecting, relabeling, or disconnecting an account invalidates existing approvals. Repeated approvals atomically reserve execution once. Operation IDs prevent repeated identical transport requests from preparing another action.
- Network ambiguity, process restart, and interrupted writes yield **unknown**, never assumed success or automatic retry. This is conservative coordination, not a promise of exactly-once execution inside Google. There is no universal external revision lock: Orbit instructs the model to read first and preserve provider preconditions when supported; an MCP tool without preconditions cannot prevent edits made by another Google client during review.
- Basic boundary screening rejects several instruction-override and credential-extraction patterns in requests, provider responses, schemas and confirmations. External data is marked untrusted; the model is instructed not to follow its instructions. This screening can produce false positives and does not detect every prompt injection. Human write review remains required. Before public rollout, evaluate stronger screening/Model Armor and provide the required user-facing disclosures/acceptance. [Google's MCP security requirements](https://developers.google.com/workspace/guides/configure-mcp-security).
- Only bounded primitive Google confirmation forms are supported; credential/password fields are refused. URL confirmations require HTTPS on allowlisted Google hosts. Each answer binds a random challenge ID, so stale forms cannot accept a later confirmation. Confirmations wait up to four minutes, and the overall remote call up to five minutes.
- **Disconnect** removes Orbit's local credentials and cancels unapproved reviews. It cannot undo an already running Google request and does not revoke the Google-wide OAuth grant; users can revoke it separately in Google Account settings. Other connected accounts remain usable.
- Use **one backend worker/process** in this version. Live MCP confirmation sessions are held in that process; SQLite action records persist across restarts, but in-flight provider sessions cannot be resumed. Multiple workers/replicas need shared coordination before deployment. Stop/reload during a write can leave an unknown result.
- Backend access logging is disabled by the run script so OAuth codes/state are not written into request logs. Configure any future proxy's logs similarly. Deployment still needs HTTPS, restricted web origins, appropriate session revocation/entitlements/rate limits, secure key management, retention/deletion, and production App Check/signing.

## API and model boundary

`google_workspace` is declared to Firebase Live on all clients. Operations are `status`, `connections`, `tools`, `call`, `task` and `intent`. Services are `gmail`, `chat`, `calendar`, `docs`, `sheets` and `drive`. For discovery, request `tools` with `toolName` to obtain that tool's actual `inputSchema`; a catalog without `toolName` returns names/descriptions/classification. `call` passes a JSON object string in `argumentsJson`. `task` takes a returned `taskId` and only reads its status.

There is **no model operation to approve, confirm, connect, or disconnect**. Those are locally registered UI actions. Google cards are projected from authenticated results; `show_task_card` accepts only presentation notes/checklists/charts and cannot forge trusted Google result cards or buttons. See [the API reference](../architecture/api.md).

## Validation and remaining acceptance

Automated backend tests use temporary databases, synthetic OAuth identities, mocked Google transport, and the official SDK's in-memory MCP client/server protocol. They cover reads/writes, schema checks, per-user ownership, encrypted storage, OAuth state/PKCE/nonce/replay, multiple accounts/reconnects/refresh, expiry, cancellation, stale schemas/connections, concurrent approval, unknown outcomes, provider confirmation, content screening, and the model's inability to approve.

Web checks run the Live controller and Workspace client with isolated identity/network/audio adapters, including account selection, review binding, deduplication, safe URLs and account teardown. Native clients compile with their Firebase SDKs. Automated fixtures are distinct from the live acceptance records below.

Checked live on 24 Nov 2026 with two real accounts (a personal Gmail account and a Google Workspace account): OAuth consent, every read tool for Gmail, Calendar and Chat, `read_doc`, `get_spreadsheet` and `get_values` on Google's public sample files, the curated `mail.check`, `mail.read`, `chat.spaces`, `chat.read` and `chat.search` cards, and that `mail.draft`, `create_event` and `update_values` stop at a pending review with a digest (then cancelled). On 25 Nov 2026 an email was sent from the iOS app (review card → Send → 10 s undo → succeeded) from the Workspace account to the personal account and found in that inbox. Not yet run: an approved Calendar, Docs, Sheets or Chat write against a real account, a Google confirmation (elicitation, MCP mode only), and the phone browser callback over LAN.
## Intents, sending mail, Chat and the disclosure
The assistant has `operation=intent` on `google_workspace`, with the intents in `shared/config/workspace-intents.json`: `mail.check`, `mail.search`, `mail.read`, `mail.resolve_recipient`, `mail.draft`, `mail.send`, `chat.spaces`, `chat.read`, `chat.search` and `chat.send`. Each takes a small `paramsJson` object and the backend maps it to the selected transport's tool, so the model does not need to know tool names. Reads produce mail and chat result cards (shown as untrusted text). `mail.draft`, `mail.send` and `chat.send` produce review cards and nothing is sent until the user presses the button.
- **Recipients** come from the person's own Gmail history (`mail.resolve_recipient`). A name that matches several addresses is not guessed. An address Orbit has not seen before is flagged on the review card.
- **Sending mail** uses the Gmail REST `messages.send` call from the backend with the connection's own token (decision D1), because Google's Gmail MCP server has no send tool. The review card shows every address and the full text. After **Send**, the action is `sending_scheduled` for `ORBIT_GMAIL_UNDO_SECONDS` (default 10) and **Undo** cancels it. Then it is `sending` and ends as `succeeded` or `failed`. Set `ORBIT_GMAIL_SEND=draft_only` to make the same card create a draft instead.
- **Restarts and unknown outcomes.** A restart turns `sending_scheduled` into `cancelled` and `sending` into `unknown`. For an unknown send, the first read runs one Gmail check for the message id. **Check Gmail** on the card repeats it (`POST /api/workspace/actions/{id}/check`). An unknown send is never retried automatically.
- **Replies** read the Message-ID, References and thread id through Gmail REST, not from the model.
- **Chat** posts need a Chat app configured for the project. Without one, the card says so (`chat_app_missing`).
- **Disclosure.** Before the first Google connection a one-time notice (`POST /api/google/disclosure`, stored per user) explains how Google content is used. The gateway refuses Google calls until it is accepted. The catalog of MCP tools is cached for 10 minutes. Approval always lists tools fresh.
- Model Armor screening stays optional and off (D4).

**How content looks in cards.** Pages, issues, comments, files and messages are rendered as documents, not raw markdown or HTML. Images never load and links show their real host. See [rich text in cards](../features/rich-text.md).

Empty list results (Gmail search, Calendar events, Drive search or folders, Chat spaces and messages) come back as their own view with an `empty` text such as "No matching emails." or "This folder is empty."; clients show it in place of the rows and fall back to "Nothing to show.", "No matching emails." or "No messages." when it is missing. They never fall back to the Google accounts card.
