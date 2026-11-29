# Orbit backend API

1. [Documentation index](../README.md)

FastAPI supplies authenticated account data and integration coordination for all clients: reminders, devices, tasks, memory, workflows, Google Workspace/Maps, Notion, GitHub, browser automation and same-computer Chrome actions. Live audio and client model calls bypass FastAPI.

## Protected request flow

This applies to account-owned routes, as well as `/api/me`. Public health and API documentation routes do not use this gate. Live audio bypasses FastAPI entirely.

```mermaid
flowchart TD
    Request["Client calls a protected API with Firebase ID token"] --> Bearer{"Bearer token present and bounded?"}
    Bearer -->|"No"| Unauthorized["401: sign in again"]
    Bearer -->|"Yes"| Verify["Verify signature, project, issuer, expiry, and identity claims"]
    Verify -->|"Certificate service unavailable"| Unavailable["503: retry when verification is available"]
    Verify -->|"Invalid token"| Unauthorized
    Verify -->|"Valid token"| Email{"Email verified?"}
    Email -->|"No"| Forbidden["403: verify email first"]
    Email -->|"Yes"| Owner["Derive acting UID from verified claims"]
    Owner --> Route["Validate endpoint input and resource ownership"]
    Route -->|"Resource absent or owned by someone else"| Missing["404: no access to that record"]
    Route -->|"Allowed"| Service["Run the account-owned service"]
    Service --> Response["Return account-scoped response with no-store caching"]
```

A request-body UID never chooses the acting account. Firebase identity verification also does not grant access to a Google account: Workspace execution separately checks its owned OAuth connection and scopes.

## Core endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Service metadata and documentation links |
| `GET /api/me` | Verified Firebase account identity; requires `Authorization: Bearer <Firebase ID token>` |
| `GET /api/reminders` | Paginated reminders owned by the verified account |
| `POST /api/reminders/operations` | Idempotent create/edit/complete/cancel/snooze/reopen |
| `POST /api/devices/register` | Registers or re-registers this installation; returns the device and a one-time credential |
| `GET /api/devices`, `POST /api/devices/{id}/label`, `POST /api/devices/{id}/revoke`, `POST /api/devices/current/revoke` | Device list, rename and revoke (task-device credential required except for register) |
| `POST /api/tasks/commands` | One idempotent task command (create, revise, submit, approve, reject, set_step, focus, cancel) |
| `GET /api/tasks?state=active|recent&after=`, `GET /api/tasks/{id}`, `GET /api/tasks/{id}/events?after=&limit=` | Task checkpoints and the append-only event log |
| `GET /api/device-commands/devices`, `POST /api/device-commands`, `GET /api/device-commands/inbox`, `GET /api/device-commands/{id}`, `POST /api/device-commands/{id}/result` | Ask another of your devices to show a card or (Mac only, after a tap there) open a page. See [device commands](../features/device-commands.md) |
| `/api/conversations/*`, `/api/memory/*` | Conversation memory across devices and long-term memory, off until the user turns it on. See [memory](../features/memory.md) |
| `GET /api/health` | Backend health: `{"status":"ok","app":"orbit"}` |
| `GET /docs` | Interactive API documentation |
| `GET /openapi.json` | Machine-readable API schema |

Conversation memory routes are opt-in and described in [Memory](../features/memory.md). Gemini Live model requests use the client Firebase SDKs.

During local development, the Mac can use `http://127.0.0.1:8000`. A phone can access the service through the Mac's Wi-Fi address or `adb reverse tcp:8000 tcp:8000`. All clients must reach the same service to share account-owned records.

`/api/me` validates the Firebase token signature, configured project audience and issuer, expiration, subject, and authentication time. It returns `uid`, `email`, `displayName`, and `emailVerified` from verified claims, with `Cache-Control: no-store`. Missing/invalid tokens return 401, unverified email returns 403, and certificate-service outages return 503. Google public certificates are cached; no service-account private key is required. Set `ORBIT_FIREBASE_PROJECT_ID` when deploying outside the checkout.

Private integrations and saved data must use this verified UID and enforce per-resource ownership. Never accept a request-body UID as the acting user. Full-session revocation checks are still separate work. The current public health endpoint carries no user data.

## Reminder operations

Both reminder routes require the same verified Firebase ID token as `/api/me`. The acting UID comes only from that token; clients cannot choose an owner. Queries and mutations always include that UID. Neither route returns another account’s records. Responses disable HTTP caching.

`GET /api/reminders?limit=200&after=UUID` returns `{ "items": [...], "nextCursor": null }`. Continue using `nextCursor` until null. Each item contains `id`, `title`, offset-aware `dueAt` normalized to UTC, IANA `timezone`, `status` (`pending`, `completed`, `cancelled`), `revision`, `dueVersion`, `createdAt`, and `updatedAt`.

Example JSON body for `POST /api/reminders/operations`:

```json
{
  "operationId": "ac167b25-27c5-4d9c-99a7-b055b2cbf82d",
  "id": "580a17c1-ebae-4a84-baf2-56f72b6cd83d",
  "action": "create",
  "expectedRevision": 0,
  "title": "Pick up the parcel",
  "dueAt": "2026-11-20T17:00:00+05:30",
  "timezone": "Asia/Kolkata"
}
```

Generate fresh UUIDs for the operation and new reminder. Retry a lost response with **the same operation ID and identical body**. Successful operations are recorded transactionally with the reminder and return `{ "reminder": {...} }`; repeating one returns the original acknowledgment without applying it again. Reusing an operation ID with a different body returns 409.

Updates use the existing reminder ID and its current revision. `edit` accepts title/dueAt/timezone; `snooze` requires dueAt and optionally timezone; `complete`, `cancel`, and `reopen` accept no editable fields. Every successful change increments revision. A changed due instant or reactivation increments dueVersion, which identifies notification occurrences independently of title edits. A stale revision returns 409 with `detail.message` and `detail.current`. A missing or differently owned reminder returns 404. Invalid UUIDs, naive dates, unsupported IANA zones, blank titles, unknown fields, and invalid action bodies return 422. Past due instants are accepted so delayed offline operations can reconcile; clients show them as overdue.

Data is in `backend/.data/orbit.sqlite3` by default (`ORBIT_DB_PATH` overrides it). The private directory is ignored by version control. Use one shared backend with persistent local storage for this version; multiple independently deployed SQLite replicas would have separate data. No server-side notification worker or Firebase database is provisioned. See [reminders](../features/reminders.md) for client scheduling and offline behavior.

## Google connections and Workspace tools

All endpoints below require the same verified Firebase bearer token. Responses contain only the current UID's records; a supplied UID cannot override that owner. Requests forbid extra fields. Google access/refresh tokens and OAuth secrets are never returned. See [Google Workspace](../integrations/google-workspace.md) for configuration and limitations.

| Endpoint | Request / result |
| --- | --- |
| `GET /api/workspace/status` | `configured`, available services, own `connections`, setup message |
| `GET /api/google/connections` | Same safe connection/status representation |
| `POST /api/google/connect` | `{services: [gmail/chat/calendar/docs/sheets/drive], connectionId?: existing ID, label?: string}` → short-lived `authorizationUrl`; UI opens it explicitly |
| `POST /api/google/connections/{id}/label` | `{label}`; updates label and connection revision |
| `POST /api/google/connections/{id}/disconnect` | `{}`; removes local grant, cancels unapproved reviews |
| `POST /api/workspace/tool` | `operation`, optional `service`, `connectionId`, `toolName`, `taskId`, `arguments` object, `operationId` UUID |
| `GET /api/workspace/actions` | Up to 30 own pending/executing/confirmation/unknown actions for handoff |
| `GET /api/workspace/actions/{id}` | `{status: task, action}`; reconciles expiry/restart state |
| `POST /api/workspace/actions/{id}/approve` | `{digest, via?: card|voice|typed}` from the displayed review; user action only |
| `POST /api/workspace/actions/{id}/check` | `{}`; one Gmail check for a send whose outcome is `unknown`; returns the updated action |
| `POST /api/google/disclosure` | `{version}`; records that this user accepted the current Google content notice. Status responses include `disclosure` |
| `POST /api/maps/tool` | `{operation: places|route|along_route|weather, operationId, params, nearMe?: {lat, lng}}` → `{card, summary}`; needs `ORBIT_MAPS_API_KEY`; 60/hour, 300/day per account. See [Google Maps](../integrations/google-maps.md) |
| `POST /api/workspace/actions/{id}/cancel` | `{via?: card|voice|typed}`; cancels a review or declines a waiting provider confirmation |
| `POST /api/workspace/actions/{id}/confirm` | `{challengeId, choice: accept/decline/cancel, content?: object}` from the current provider form; UI only |

The public browser callback is `GET /api/google/oauth/callback?state=…&code=…` (or `error`). It is bound to the initiating account through expiring single-use state, PKCE, and nonce validation. It returns a small no-store HTML completion/error page with no tokens or redirect to a caller-supplied URL. Do not log its query parameters.

For `/workspace/tool`, operations are `status`, `connections`, `tools`, `call`, `task`, and `intent` (a named intent from `shared/config/workspace-intents.json` with a `paramsJson` object). `tools` requires `service`; an exact `toolName` returns that tool's live `inputSchema`, while catalog discovery returns names, descriptions, and read/review classification. `call` requires `service`, a discovered `toolName`, schema-valid `arguments`, and an unambiguous owned Google connection. `task` requires a previously returned action UUID in `taskId` and only reads it. Model-facing clients translate `argumentsJson` into the backend's object `arguments`. The tool has no approval or OAuth operation. Gmail sends add the action statuses `sending_scheduled` (undo window) and `sending`.

Example **preparation**, using a tool/schema that the selected server actually exposes:

```json
{
  "operation": "call",
  "service": "sheets",
  "connectionId": "<owned connection UUID>",
  "toolName": "update_values",
  "arguments": {"spreadsheetId": "<explicit spreadsheet ID>", "range": "Sheet1!A1", "values": [[42]]},
  "operationId": "<fresh UUID>"
}
```

A write returns `action.status=pending`, exact arguments/account/service/tool, a digest, and expiry. It has not executed. User approval uses the returned action ID and digest. Speech/typed answers are matched locally from the user's own words; the model cannot call approve. Approval binds the connection revision and schema, and reserves execution atomically. Retrying the same operation ID with identical arguments returns the original action; reusing it with different arguments returns 409. Do not retry an unknown Google write with a new operation ID.

Action states are `pending`, `executing`, `confirmation_required`, `succeeded`, `failed`, `unknown`, `cancelled`, and `expired`. `succeeded` means the configured transport returned a successful result; the result still determines what Google actually did. A provider URL/form challenge is separate from Orbit's review and must be answered by a human. `challengeId` rejects stale confirmation forms. Clients poll active tasks; voice does not need to remain connected. Pending reviews expire after ten minutes; in-flight sessions are limited to five minutes and cannot survive a backend restart.

Missing configuration returns explicit `configured:false` for status and HTTP 503 for Google execution/connection. Known provider access/configuration errors include `reconnect_required`, `google_access_required`, and `scope_required`. A Google 401 must not be mistaken for permission to switch accounts or replay a write. Other errors cover schema mismatch, stale connection/review, content screening, and missing ownership. An uncertain write result remains `unknown` and requires checking Google before another attempt.

## Notion and GitHub

Both integrations use the verified Firebase account, encrypted backend tokens and digest-bound review routes. Each prefix is `/api/notion` or `/api/github`.

| Relative endpoint | Purpose |
| --- | --- |
| `GET /status`, `POST /disclosure`, `POST /connect` | Configuration, accepted notice and connection preparation |
| `GET /oauth/callback` | Provider callback bound to single-use state; public browser route |
| `POST /connections/{id}/disconnect`, `/label`, `/read-only` | Account-owned connection controls |
| `POST /tool` | Discovery, reads, curated intents and write preparation; no approve operation |
| `GET /actions`, `GET /actions/{id}` | Review and actual result retrieval |
| `POST /actions/{id}/approve` | Reviewed digest and `via` (`card`, `voice`, `typed`); GitHub high-tier actions also require typed `owner/name` |
| `POST /actions/{id}/cancel`, `/check` | Reject a review or reconcile an uncertain result |

Notion also has `POST /connections/{id}/check`. See [Notion](../integrations/notion.md) and [GitHub](../integrations/github.md) for schemas, guards, OAuth and acceptance limits.

## Same-computer Chrome actions

`GET /api/chrome/status` and `POST /api/chrome/open` require a verified account and a loopback client. The latter validates `operationId`, action (`open`, `search`, `navigate`, `new_tab`, `new_window`), mode, profile and URL/query, and deduplicates retries. Chrome data is stored in the backend's Orbit profile directory. Remote web clients use native handoff cards. See [Chrome actions](../integrations/browser-actions.md).

## File previews

`POST /api/files/preview` prepares an account-owned Drive or Gmail attachment preview; `GET /api/files/preview/{id}` retrieves its content with authentication. Model results expose file metadata only. See [file previews](../features/file-previews.md).

## Browser automation

All of these routes require the same verified Firebase bearer token and return `Cache-Control: no-store`. They operate only on the caller's own session and actions; another account gets 404. See [browser automation](../integrations/browser-automation.md) for behaviour and safety.

| Endpoint | Request / result |
| --- | --- |
| `GET /api/browser/status` | `{available, reason, package, notice}`: whether the host can launch Playwright MCP |
| `POST /api/browser/tool` | `{operation, operationId?, url?, ref?, element?, text?, submit?, values?, key?, tabAction?, index?, seconds?, direction?, accept?}`, where `operation` is one of start, status, navigate, back, snapshot, find, wait, tabs, scroll, hover, screenshot, click, type, select, press, dialog, close. Reads return `{status: ok, url, title, snapshot, truncated, untrustedData}`; scroll adds `scroll: {direction, moved, atEnd, atTop}`; screenshot returns `modelImage: {mimeType, data}` once allowed on the card. Interactions return `{status: approval_required, action}` (or run directly under a site grant; `dialog` with `accept: true` always needs the card). Other statuses: `dialog_open` (with `dialog`, `action`), `permission_required`, `url_blocked`, `content_blocked`, `sensitive_field`, `session_busy`, `no_session`, `unavailable`, `unknown_ref`, `invalid_arguments` |
| `GET /api/browser/sessions/current` | `{status, session: {id, status, url, title, origin, grants, log, screenshot?, dialog?, modelScreenshots, screenshotRequested}, actions, notice}` |
| `POST /api/browser/sessions/{id}/screenshots` | `{allow, via?: card|voice|typed}`; grants screenshot sharing through the user's confirmation |
| `POST /api/browser/sessions/{id}/grants` | `{origin}`; must equal the current page's origin; card only |
| `POST /api/browser/sessions/{id}/close` | `{}`; closes the browser and expires pending reviews |
| `GET /api/browser/actions/{id}` | `{status: task, action}` |
| `POST /api/browser/actions/{id}/approve` | `{digest}` from the displayed card; runs once; user confirmation only |
| `POST /api/browser/actions/{id}/reject` | `{}` |

**Action states:** `pending_approval`, `executing`, `succeeded`, `failed`, `unknown`, `rejected`, `expired`, `stale`.

**`operationId` rules:**

- Repeating an `operationId` with the same body returns the original response.
- Reusing it with a different body returns 409.

Workflow review batches (created by workflow runs for form fields; card only):

| Endpoint | Request / result |
| --- | --- |
| `GET /api/browser/batches/{id}` | `{id, digest, status, actions}` |
| `POST /api/browser/batches/{id}/approve` | `{digest}`; approves the actions in order and stops at the first one that doesn't succeed |
| `POST /api/browser/batches/{id}/reject` | `{}` |

## Saved workflows

Same authentication, ownership (404 for other accounts) and `no-store` rules. See [saved workflows](../features/workflows.md). Errors are `{detail: {code, message, …}}`.

| Endpoint | Request / result | Who |
| --- | --- | --- |
| `POST /api/workflows/drafts` | `{name, since?}` → draft without `digest` | assistant |
| `GET /api/workflows/drafts/{id}` | full draft view with `digest`, `errors`, `effects`, `private` (names and whether set) | card |
| `POST /api/workflows/drafts/{id}/changes` | `{expectedRevision, changes}` with assistant ops (`set_meta`, `rename_param`, `make_private`, `parameterize`, `add_parameter`, `insert`, `wrap_foreach`, `remove_step`, `mark_consequential`) | assistant |
| `POST /api/workflows/drafts/{id}/edit` | same, plus card ops (`set_default`, `set_private_value`, `set_document`, `unmark_consequential`, `add_site`, `remove_site`, `set_policy`, `rename`) | card |
| `POST /api/workflows/drafts/{id}/save` | `{digest}` of the reviewed view → `{status: saved, workflow, privateStored}` | card |
| `POST /api/workflows/drafts/{id}/discard` | `{}` | card |
| `GET /api/workflows` | `{workflows}` | both |
| `GET /api/workflows/{name, slug or id}` | one workflow; `409 choose_workflow` with `candidates` when ambiguous | both |
| `POST /api/workflows/{id}/edit` | new draft from the saved version | card |
| `POST /api/workflows/{id}/rename`, `/delete` | `{name}`, `{}` | card |
| `GET /api/workflows/{id}/ledger`, `POST …/ledger/clear` | handled loop items; `{key}` to forget one | card |
| `POST /api/workflows/runs/start` | `{workflow, params?, timezone?, operationId?}` → `{status: started or already_running, run}` | both |
| `GET /api/workflows/runs?active=true`, `GET /api/workflows/runs/{id}` | run views: `status`, `reason`, `steps`, `waiting`, `cards`, `private` (set flags only) | both |
| `POST /api/workflows/runs/{id}/step-done` | `{path, output}` for a `collect` or `assist` step | assistant |
| `POST /api/workflows/runs/{id}/answer` | `{param, value}`; public values only (`403 card_only` otherwise) | assistant |
| `POST /api/workflows/runs/{id}/guide` | `{path, ref, field?}` for a step waiting with `needs_guidance` | both |
| `POST /api/workflows/runs/{id}/values` | `{values}` including private values and files | card |
| `POST /api/workflows/runs/{id}/choose` | `{path, indices}` | card |
| `POST /api/workflows/runs/{id}/continue`, `/skip-item`, `/cancel` | `{}` | card (cancel: both) |
| `GET /api/workflows/device-steps` | device steps waiting for this account | clients |
| `POST /api/workflows/runs/{id}/device-result` | `{path, status, detail?}` | clients |
| `POST /api/workflows/trace` | `{capability: cards or device, op, args}`: local successes to learn from | clients |
| `GET /api/workflows/documents`, `POST /api/workflows/documents`, `POST …/documents/{id}/delete` | stored files: `{name, mime, data (base64)}` | card |

**Run states:** `running`, `waiting_assistant`, `waiting_device`, `waiting_user`, `waiting_approval`, `paused`, `completed`, `failed`, `cancelled`. Step checkpoints add `done`, `skipped`, `rejected`, `unknown`.

"Card" routes aren't exposed through the assistant's `workflows` tool on any client; the backend also enforces the assistant/card split where it matters (private values, approval marks, saving needs the reviewed digest).

## Devices and tasks
Cross-device tasks need a Firebase bearer token **and** an `X-Orbit-Device: <deviceId>.<secret>` header from `POST /api/devices/register`. Responses use `Cache-Control: no-store`. See [task continuation](../features/task-continuation.md) for behavior and [`shared/schemas`](../../shared/schemas) (`device`, `task`, `task-event`, `task-command`) for the shapes; `shared/fixtures/task-contract.json` records real responses.

`POST /api/tasks/commands` takes `{commandId, taskId, type, expectedRevision, payload, source}` and returns `{task, events, replayed}`. A repeated `commandId` with the same body returns the original response with `replayed: true`; with a different body it is `409 command_reused`. Errors are `{"detail": {"code", "message", "current"?}}`:

| Status | Code | Meaning |
| --- | --- | --- |
| 401 | `device_unregistered` | Register this device again and retry |
| 403 | `device_revoked` | Stop; this device was removed |
| 403 | `user_action_required` | Approve, reject, tick and focus can't come from the assistant |
| 404 | `not_found` | No such task for this account (also for another account's task) |
| 409 | `revision_conflict`, `invalid_transition`, `approval_stale` | The task changed; `current` has the latest checkpoint |
| 409 | `task_busy` | The task is being applied; retry after the next poll |
| 409 | `command_reused` | The command ID was used for a different change |
| 422 | `invalid_command`, `step_locked` | The plan is invalid, or it changes a step that is already done or applied |

Backend settings: `ORBIT_TASK_APPROVAL_SECONDS` (default 86400).
