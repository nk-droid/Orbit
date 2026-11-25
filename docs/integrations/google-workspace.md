# Google Workspace in Orbit

[Documentation index](../README.md)

Orbit now has a shared Google MCP gateway for Gmail, Google Chat, Google Calendar, Google Docs, and Google Sheets. Web, Kotlin Android, and native macOS use the same authenticated backend. Both typed requests and Firebase AI Logic Live voice can discover tools, read data, and prepare writes. Credentials and Google project configuration are deliberately left for later; no Google account or project was configured by this change.

## What is available

The backend calls Google's generally available REST APIs (Gmail, Calendar, Docs, Sheets, Chat) with the account's OAuth token, through a fixed set of tools Orbit defines in `backend/src/orbit/workspace/rest.py`. No Google Workspace Developer Preview enrollment is needed. Each tool has a name, a description, a JSON input schema and a read-only flag, and returns its result in the shape the gateway, the curated intents and the cards already use, so tool discovery (`operation=tools`), reviews, screening and cards work exactly as before.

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
- Docs and Sheets need the document or spreadsheet ID (from its link). There is no Drive search or file picker.
- Google's preview MCP servers are still supported: set `ORBIT_GOOGLE_TRANSPORT=mcp` in `backend/.env` once the Cloud project is enrolled in the Developer Preview. The gateway then discovers Google's own tool catalogs instead.

## User flow

1. Sign in to Orbit with a verified email as before. Google service connections are separate from that sign-in.
2. Open **··· → Google accounts and tasks**, or ask Orbit about Google connections. A glass card appears on the same assistant screen.
3. After server setup, choose services, select **Add Google account**, then **Continue with Google**. Consent opens in a browser; Orbit stops voice before opening it. Return to Orbit and refresh.
4. Repeat to add a personal, work, or other account. Label each connection and select the account to use. Reconnecting updates the same Google identity; it cannot silently replace it with another identity. Multiple accounts never change the Orbit login.
5. Ask by typing or speaking. Examples: “Read today's events from my Work account,” “Find unread Gmail threads from Alex,” “Read this Google Doc: [document ID],” or “Set A1 in this spreadsheet to 42.” Ask Orbit to clarify the account when ambiguous.
6. Reads produce a card identifying the service and Google account, plus the real provider result. The assistant can summarize that result. Provider content is rendered as plain text/JSON, including HTML strings.
7. Writes produce a **pending review card** with the account, tool and exact arguments. Nothing is written until **Approve change** is clicked. **Cancel** cancels a pending review. Any edit to the proposal needs a new review; spoken “yes” is not an approval mechanism.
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
    Read -->|"Yes"| Execute["Execute through Google's remote MCP server"]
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

The MCP servers and their scopes determine which operations exist. Before configuration, Orbit reports that services are unavailable; the diagram does not mean personal Google account acceptance has been completed. Voice can stop while approved backend work continues.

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
    Executing --> Succeeded: MCP returns without an error result
    Executing --> Failed: Known rejection or read failure
    Executing --> Unknown: Ambiguous write outcome or process loss
    ConfirmationRequired --> Unknown: Backend restarts; live session is lost
    Succeeded --> [*]
    Failed --> [*]
    Cancelled --> [*]
    Expired --> [*]
    Unknown --> [*]
```

`Succeeded` means the MCP call returned without `isError`; inspect the result to know what Google actually did. `Unknown` is not permission to retry a write with a new operation ID. Check Google first. A provider confirmation is separate from Orbit's review, and declining one does not undo an earlier external change.

## Summaries and rewrites

- **Summarize** on mail thread and Chat messages cards writes a short summary of the card's messages, on the device when it can and otherwise in the cloud. It stays on the card: it isn't sent to the conversation, stored or synced.
- **Shorter** and **Friendlier** on email and Chat drafts waiting for review rewrite the draft, prepare a new review through the same intent (new operation ID and digest) and cancel the old one. You still review and press Send or Post. The assistant has no rewrite operation.
- See [prefer-on-device features](../features/hybrid-inference.md).

## Behavior by machine

| Aspect | Earlier Orbit build | Web | Android, including S23 FE | Native macOS on MacBook Air |
| --- | --- | --- | --- | --- |
| Google tools | Unavailable | Typed/voice tool requests through FastAPI | Same gateway, native Kotlin controls | Same gateway, native SwiftUI controls |
| Account ownership | Orbit Firebase identity only | Several Google accounts per Firebase UID | Same saved connections | Same saved connections |
| Account selection | No Google selector | Explicit card selection, local to this workspace | Local selection for this app workspace | Local selection for this app workspace |
| Consent | No service authorization | Opens a Google browser tab | Opens default browser through an Android intent | Opens default browser through NSWorkspace |
| OAuth callback | None | Browser returns to backend | Browser returns to the same backend; refresh in app | Same backend callback; refresh in app |
| Credentials | No new Google credentials | Only Firebase ID token goes to Orbit API | Same | Same; existing Mac REST Firebase login remains |
| Read presentation | Generated notes and real reminder cards | Sourced Google result card | Native sourced result card | Native sourced result card |
| Writes | Reminder operations only | Exact review, then explicit click | Exact review, then explicit tap | Exact review, then explicit click |
| Additional Google confirmation | None | Form/link inside task card | Native fields/link | Native fields/link |
| Network loss | Reminder outbox persists | Google changes are never put in a silent offline queue | Same | Same |
| Shared pending review | None | Stored in backend, recovered via menu | Can review the same pending task | Can review the same pending task |
| Duplicate approval | Not applicable | Backend atomically starts a pending task once across all clients | Same guard | Same guard |
| Unknown write outcome | Not applicable | Check Google; never automatically repeat the write | Same | Same |
| Voice lifecycle | Existing Live voice + text | Existing microphone/background behavior retained | Optional background voice/Hey Orbit; backend tasks continue; writes still need visible approval | Hiding/sleep stops voice; backend tasks continue |
| Card dismissal | Local to this workspace | Hides card only, leaves saved task | Same | Same |

All clients must reach **one backend and its persistent SQLite database** to share connections/reviews. With the current local setup the backend runs on the Mac. A phone still needs that Mac/backend online; deploying the backend later removes that dependency. This feature does not create a second backend on the phone or require Android Studio. It also adds no local/on-device Google inference: Live conversation and source summarization still use the existing cloud Firebase model.

The selected connection is local UI state, not a global default. The model receives the selected connection ID with account status; requests bind an explicit connection ID. Changing the visible selection does not retarget an already prepared review. Signing out clears the local workspace and stops its polling; it does not disconnect server-side Google accounts or silently cancel already approved work. Pending reviews are account-owned and expire.

## Server configuration, when ready

No credentials are required just to build the clients. Configure **the backend only** when testing Google access:

1. Enable the REST APIs you need in the OAuth project's Google Cloud console: Gmail API, Google Calendar API, Google Docs API, Google Sheets API and, for Chat, Google Chat API with a configured Chat app. No Developer Preview access is needed (only for the optional `ORBIT_GOOGLE_TRANSPORT=mcp` mode).
2. Configure Google Auth Platform branding, audience, and consent scopes. Create a **Web application** OAuth client and select **Use this client for an AI-powered agent**. A downloaded desktop/installed client from the old Orbit is not the client type used by this callback flow. [Google's client requirements](https://developers.google.com/workspace/guides/configure-mcp-servers).
3. For Chat writes, configure a Chat app under Google Chat API → Configuration. Read-only Chat use has fewer setup requirements. [Chat configuration](https://developers.google.com/workspace/chat/api/guides/configure-mcp-server).
4. Register the exact backend redirect URI. For this Mac's development backend: `http://localhost:8000/api/google/oauth/callback`. On Android over USB, `adb reverse tcp:8000 tcp:8000` must also work for the phone's browser callback. For another computer, a physical phone over LAN, or deployment, use an HTTPS callback reachable from that browser and update the redirect setting. `localhost` always means the device opening the URL.
5. Save the downloaded JSON as `backend/.secrets/google-oauth-client.json`. It must contain a `web` object with `client_id` and `client_secret`. Keep it out of frontend bundles, version control, and conversation messages.
6. Copy `backend/.env.example` to `backend/.env`, then set `ORBIT_GOOGLE_OAUTH_CLIENT_FILE`, `ORBIT_GOOGLE_TOKEN_KEY`, and `ORBIT_GOOGLE_REDIRECT_URI`. Generate a Fernet key once using the command below and save it securely. The same key must accompany the same database; replacing it makes existing encrypted connections/tasks unreadable.

```sh
cd backend
.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

7. Restart `./scripts/run-backend.sh` from the Orbit root. Open the account card, connect accounts, and test one read per service before approving a small test write in a deliberately chosen test resource.

OAuth publishing is still Google's publishing process. Orbit signup itself is open independently, but an External OAuth application in Testing still uses its test-user restrictions. Public Google integration requires the applicable publishing/verification, consent, sensitive/restricted-scope handling, privacy disclosures, and organization access policies; Firebase sign-in does not bypass these. Configure only services needed for the trial. [Google OAuth web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server), [Workspace authorization](https://developers.google.com/workspace/guides/auth-overview).

## Runtime and security details

- Every API except the OAuth callback validates the current verified Firebase bearer identity. Connections and actions are looked up by **Firebase UID + opaque connection/action ID**. Google subject identity deduplicates accounts within that UID; email is a label, not an ownership key.
- OAuth uses random single-use state, PKCE S256, an ID-token nonce and audience validation, verified Google email, offline consent, and refresh tokens held only by the backend. State expires after ten minutes. Reconnecting an existing connection requires the same Google subject.
- Google tokens, OAuth state payloads, task arguments/results, and confirmation forms are encrypted with Fernet in the private backend SQLite store. Credentials never enter Firebase model tool results or client storage. Read payloads are removed after 24 hours of inactivity; write reviews/results currently remain as action records. This is **not** full conversation history, and raw audio is not saved.
- Only fixed official MCP endpoints are allowed. Caller-supplied server URLs and external JSON-schema references are rejected. Tool arguments are checked against the current server schema. Only a conservative named read allowlist can run without review; unknown tools require review even if their annotation claims to be read-only.
- Each review expires after ten minutes and binds immutable arguments, the account connection revision, and schema hash. Reconnecting, relabeling, or disconnecting an account invalidates existing approvals. Repeated approvals atomically reserve execution once. Operation IDs prevent repeated identical transport requests from preparing another action.
- Network ambiguity, process restart, and interrupted writes yield **unknown**, never assumed success or automatic retry. This is conservative coordination, not a promise of exactly-once execution inside Google. There is no universal external revision lock: Orbit instructs the model to read first and preserve provider preconditions when supported; an MCP tool without preconditions cannot prevent edits made by another Google client during review.
- Basic boundary screening rejects several instruction-override and credential-extraction patterns in requests, provider responses, schemas and confirmations. External data is marked untrusted; the model is instructed not to follow its instructions. This screening can produce false positives and does not detect every prompt injection. Human write review remains required. Before public rollout, evaluate stronger screening/Model Armor and provide the required user-facing disclosures/acceptance. [Google's MCP security requirements](https://developers.google.com/workspace/guides/configure-mcp-security).
- Only bounded primitive Google confirmation forms are supported; credential/password fields are refused. URL confirmations require HTTPS on allowlisted Google hosts. Each answer binds a random challenge ID, so stale forms cannot accept a later confirmation. Confirmations wait up to four minutes, and the overall remote call up to five minutes.
- **Disconnect** removes Orbit's local credentials and cancels unapproved reviews. It cannot undo an already running Google request and does not revoke the Google-wide OAuth grant; users can revoke it separately in Google Account settings. Other connected accounts remain usable.
- Use **one backend worker/process** in this version. Live MCP confirmation sessions are held in that process; SQLite action records persist across restarts, but in-flight provider sessions cannot be resumed. Multiple workers/replicas need shared coordination before deployment. Stop/reload during a write can leave an unknown result.
- Backend access logging is disabled by the run script so OAuth codes/state are not written into request logs. Configure any future proxy's logs similarly. Deployment still needs HTTPS, restricted web origins, appropriate session revocation/entitlements/rate limits, secure key management, retention/deletion, and production App Check/signing.

## API and model boundary

`google_workspace` is declared to Firebase Live on all three clients. Operations are `status`, `connections`, `tools`, `call`, and `task`. Services are `gmail`, `chat`, `calendar`, `docs`, and `sheets`. For discovery, request `tools` with `toolName` to obtain that tool's actual `inputSchema`; a catalog without `toolName` returns names/descriptions/classification. `call` passes a JSON object string in `argumentsJson`. `task` takes a returned `taskId` and only reads its status.

There is **no model operation to approve, confirm, connect, or disconnect**. Those are locally registered UI actions. Google cards are projected from authenticated results; `show_task_card` accepts only presentation notes/checklists/charts and cannot forge trusted Google result cards or buttons. See [the API reference](../architecture/api.md).

## Validation and remaining acceptance

Automated backend tests use temporary databases, synthetic OAuth identities, mocked Google transport, and the official SDK's in-memory MCP client/server protocol. They cover reads/writes, schema checks, per-user ownership, encrypted storage, OAuth state/PKCE/nonce/replay, multiple accounts/reconnects/refresh, expiry, cancellation, stale schemas/connections, concurrent approval, unknown outcomes, provider confirmation, content screening, and the model's inability to approve.

Web checks exercise the actual Live controller and workspace client with isolated identity/network/audio adapters, including account selection, pending reviews, approval binding, tool-call deduplication, safe URLs, dismissals, and responses arriving after account changes. Native macOS and Android are compiled with their real Firebase SDKs. A typed arithmetic request was also verified on the connected S23 FE against the real Live service: audio and a visible answer arrived, the app remained responsive, and the microphone stayed off. The user also confirmed that spoken input now receives a spoken response after the Android receive-loop fix. No personal Google account, email, event, document, sheet, or Chat message was touched by these tests.

Checked live on 24 Nov 2026 with two real accounts (a personal Gmail account and a Google Workspace account): OAuth consent, every read tool for Gmail, Calendar and Chat, `read_doc`, `get_spreadsheet` and `get_values` on Google's public sample files, the curated `mail.check`, `mail.read`, `chat.spaces`, `chat.read` and `chat.search` cards, and that `mail.draft`, `create_event` and `update_values` stop at a pending review with a digest (then cancelled). On 25 Nov 2026 an email was sent from the iOS app (review card → Send → 10 s undo → succeeded) from the Workspace account to the personal account and found in that inbox. Not yet run: an approved Calendar, Docs, Sheets or Chat write against a real account, a Google confirmation (elicitation, MCP mode only), and the phone browser callback over LAN.
## Intents, sending mail, Chat and the disclosure
The assistant also has `operation=intent` on `google_workspace`, with the intents in `shared/config/workspace-intents.json`: `mail.check`, `mail.search`, `mail.read`, `mail.resolve_recipient`, `mail.draft`, `mail.send`, `chat.spaces`, `chat.read`, `chat.search` and `chat.send`. Each takes a small `paramsJson` object and the backend turns it into the discovered MCP tool call, so the model does not need to know tool names. Reads produce mail and chat result cards (shown as untrusted text). `mail.draft`, `mail.send` and `chat.send` produce review cards and nothing is sent until the user presses the button.
- **Recipients** come from the person's own Gmail history (`mail.resolve_recipient`). A name that matches several addresses is not guessed. An address Orbit has not seen before is flagged on the review card.
- **Sending mail** uses the Gmail REST `messages.send` call from the backend with the connection's own token (decision D1), because Google's Gmail MCP server has no send tool. The review card shows every address and the full text. After **Send**, the action is `sending_scheduled` for `ORBIT_GMAIL_UNDO_SECONDS` (default 10) and **Undo** cancels it. Then it is `sending` and ends as `succeeded` or `failed`. Set `ORBIT_GMAIL_SEND=draft_only` to make the same card create a draft instead.
- **Restarts and unknown outcomes.** A restart turns `sending_scheduled` into `cancelled` and `sending` into `unknown`. For an unknown send, the first read runs one Gmail check for the message id. **Check Gmail** on the card repeats it (`POST /api/workspace/actions/{id}/check`). An unknown send is never retried automatically.
- **Replies** read the Message-ID, References and thread id through Gmail REST, not from the model.
- **Chat** posts need a Chat app configured for the project. Without one, the card says so (`chat_app_missing`).
- **Disclosure.** Before the first Google connection a one-time notice (`POST /api/google/disclosure`, stored per user) explains how Google content is used. The gateway refuses Google calls until it is accepted. The catalog of MCP tools is cached for 10 minutes. Approval always lists tools fresh.
- Model Armor screening stays optional and off (D4).
Calendar changes are not part of this work and remain as before.

**How content looks in cards.** Pages, issues, comments, files and messages are rendered as documents, not raw markdown or HTML. Images never load and links show their real host. See [rich text in cards](../features/rich-text.md).

Empty list results (Gmail search, Calendar events, Drive search or folders, Chat spaces and messages) come back as their own view with an `empty` text such as "No matching emails." or "This folder is empty."; clients show it in place of the rows and fall back to "Nothing to show.", "No matching emails." or "No messages." when it is missing. They never fall back to the Google accounts card.
