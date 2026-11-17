# Orbit backend API

FastAPI is the shared service for account-owned reminders and Google Workspace integrations. Live voice inference runs directly through the Firebase AI Logic SDK in each client; FastAPI does not relay audio. Voice itself works independently; reminder sync requires FastAPI.

## Protected request flow

This applies to private reminder and Workspace routes, as well as `/api/me`. Public health and API documentation routes do not use this gate. Live audio bypasses FastAPI entirely.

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
    Route -->|"Allowed"| Service["Run reminder or Workspace service"]
    Service --> Response["Return account-scoped response with no-store caching"]
```

A request-body UID never chooses the acting account. Firebase identity verification also does not grant access to a Google account: Workspace execution separately checks its owned OAuth connection and scopes.

## Current endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Service metadata and documentation links |
| `GET /api/me` | Verified Firebase account identity; requires `Authorization: Bearer <Firebase ID token>` |
| `GET /api/reminders` | Paginated reminders owned by the verified account |
| `POST /api/reminders/operations` | Idempotent create/edit/complete/cancel/snooze/reopen |
| `GET /api/health` | Backend health: `{"status":"ok","app":"orbit"}` |
| `GET /docs` | Interactive API documentation |
| `GET /openapi.json` | Machine-readable API schema |

The connectivity-only echo endpoint has been removed. There is no generic chat or conversation-history endpoint; Google provider calls use the Workspace routes below. The assistant workspaces now make real Live model requests through Firebase; these are separate from the FastAPI routes.

During local development, the Mac can use `http://127.0.0.1:8000`. A phone can access the service through the Mac's Wi-Fi address or `adb reverse tcp:8000 tcp:8000`. These are service transport settings; the product UI no longer contains a connection-test form.

`/api/me` now validates the Firebase token signature, configured project audience and issuer, expiration, subject, and authentication time. It returns `uid`, `email`, `displayName`, and `emailVerified` from verified claims, with `Cache-Control: no-store`. Missing/invalid tokens return 401, unverified email returns 403, and certificate-service outages return 503. Google public certificates are cached; no service-account private key is required. Set `ORBIT_FIREBASE_PROJECT_ID` when deploying outside the checkout.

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

Data is in `backend/.data/orbit.sqlite3` by default (`ORBIT_DB_PATH` overrides it). The private directory is ignored by version control. Use one shared backend with persistent local storage for this version; multiple independently deployed SQLite replicas would have separate data. No server-side notification worker or Firebase database is provisioned. See [reminders](reminders.md) for client scheduling and offline behavior.

## Google connections and remote MCP tools

All endpoints below require the same verified Firebase bearer token. Responses contain only the current UID's records; a supplied UID cannot override that owner. Requests forbid extra fields. Google access/refresh tokens and OAuth secrets are never returned. See [Google Workspace](google-workspace.md) for configuration and limitations.

| Endpoint | Request / result |
| --- | --- |
| `GET /api/workspace/status` | `configured`, available services, own `connections`, setup message |
| `GET /api/google/connections` | Same safe connection/status representation |
| `POST /api/google/connect` | `{services: [gmail/chat/calendar/docs/sheets], connectionId?: existing ID, label?: string}` → short-lived `authorizationUrl`; UI opens it explicitly |
| `POST /api/google/connections/{id}/label` | `{label}`; updates label and connection revision |
| `POST /api/google/connections/{id}/disconnect` | `{}`; removes local grant, cancels unapproved reviews |
| `POST /api/workspace/tool` | `operation`, optional `service`, `connectionId`, `toolName`, `taskId`, `arguments` object, `operationId` UUID |
| `GET /api/workspace/actions` | Up to 30 own pending/executing/confirmation/unknown actions for handoff |
| `GET /api/workspace/actions/{id}` | `{status: task, action}`; reconciles expiry/restart state |
| `POST /api/workspace/actions/{id}/approve` | `{digest}` from the exact displayed review; UI only |
| `POST /api/workspace/actions/{id}/cancel` | `{}`; cancels pending reviews, or declines a waiting provider confirmation |
| `POST /api/workspace/actions/{id}/confirm` | `{challengeId, choice: accept/decline/cancel, content?: object}` from the current provider form; UI only |

The public browser callback is `GET /api/google/oauth/callback?state=…&code=…` (or `error`). It is bound to the initiating account through expiring single-use state, PKCE, and nonce validation. It returns a small no-store HTML completion/error page with no tokens or redirect to a caller-supplied URL. Do not log its query parameters.

For `/workspace/tool`, operations are `status`, `connections`, `tools`, `call`, and `task`. `tools` requires `service`; an exact `toolName` returns that tool's live `inputSchema`, while catalog discovery returns names, descriptions, and read/review classification. `call` requires `service`, a discovered `toolName`, schema-valid `arguments`, and an unambiguous owned Google connection. `task` requires a previously returned action UUID in `taskId` and only reads it. Model-facing clients translate `argumentsJson` into the backend's object `arguments`. The tool has no approval or OAuth operation.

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

A write returns `action.status=pending`, exact arguments/account/service/tool, a digest, and expiry. It has not executed. UI approval uses the returned action ID and digest. Approval binds the connection revision and schema, and reserves execution atomically. Retrying the same operation ID with identical arguments returns the original action; reusing it with different arguments returns 409. Do not retry an unknown Google write with a new operation ID.

Action states are `pending`, `executing`, `confirmation_required`, `succeeded`, `failed`, `unknown`, `cancelled`, and `expired`. `succeeded` means the MCP call returned without `isError`; the result still determines what Google actually did. A provider URL/form challenge is separate from Orbit's review and must be answered by a human. `challengeId` rejects stale confirmation forms. Clients poll active tasks; voice does not need to remain connected. Pending reviews expire after ten minutes; in-flight sessions are limited to five minutes and cannot survive a backend restart.

Missing configuration returns explicit `configured:false` for status and HTTP 503 for Google execution/connection. Known provider access/configuration errors include `reconnect_required`, `google_access_required`, and `scope_required`. A Google 401 must not be mistaken for permission to switch accounts or replay a write. Other errors cover schema mismatch, stale connection/review, content screening, and missing ownership. An uncertain write result remains `unknown` and requires checking Google before another attempt.
