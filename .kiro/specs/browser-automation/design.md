# Design: browser automation

Status: draft for review. No code has been written.
Workflow: design-first. `requirements.md` and `tasks.md` are derived from this document.

## 1. Goal

The user asks Orbit to do something on a website, for example "Find the opening hours on example.org" or "Search the docs for rate limits and open the first result". Orbit navigates, reads and interacts with pages, and shows what it is doing. Any interaction that could change something requires the user's approval.

## 2. Current behaviour (verified in code)

Today `open_chrome` **launches** a browser. It cannot read or control pages on any platform. `docs/integrations/browser-actions.md` lists "Read pages/history, close/reorder tabs, click forms" as unavailable everywhere.

| Platform | Mechanism | Code | Capabilities |
| --- | --- | --- | --- |
| macOS | Runs `Google Chrome.app/Contents/MacOS/Google Chrome` through `Process` with fixed flags (`--profile-directory=`, `--guest`, `--new-window`, URL). No shell, no AppleScript, no debugging port. The launch is queued until the spoken reply drains, then the app yields activation to Chrome. | `ChromeActions.swift`, `ChromeRequest.swift` | Open, search, new tab, new window, named profile (reads only `Local State` through a user-granted file), Guest. Page loading isn't verified. |
| Android | Explicit `ACTION_VIEW` intent to `com.android.chrome` with `Browser.EXTRA_CREATE_NEW_TAB`. In the foreground it launches after the reply drains; in the background it posts a tap-to-open notification. | `ChromeActions.kt`, `ChromeRequest.kt`, `ChromeDestination.kt` | Open, search, new tab. No profiles, Guest or windows. |
| Web | No launch. Shows a card with an `orbit-browser://chrome?request=` handoff to the native app on the same device, or a plain link. | `browser-actions.ts` | Handoff only; no verified result. |
| Handoff receivers | `BrowserLinkActivity.kt` and the macOS URL handler revalidate the request, require a verified account, and show a confirmation dialog. | | |

Shared validation lives in `shared/config/browser-tool.json` and `shared/fixtures/browser-requests.json`: http/https only, no embedded credentials, URLs up to 2048 characters, queries up to 512.

**This design keeps all of the above unchanged.** `open_chrome` remains the way to open the user's own browser. Automation is a separate capability with its own tool.

## 3. Where Playwright MCP can run

Facts from the [Playwright MCP README](https://github.com/microsoft/playwright-mcp), summarised:
- It is a Node.js 20+ MCP server that controls Chrome, Chromium, Firefox or WebKit through Playwright, and works from accessibility snapshots rather than screenshots.
- It offers stdio and HTTP transports.
- It has three modes: a persistent profile, an isolated in-memory profile (`--isolated`), and an `--extension` mode that attaches to the user's running Chrome or Edge through the "Playwright Extension".
- Origin allow and block lists are explicitly *not* a security boundary and don't affect redirects.
- The project states the server itself is not a security boundary.

| Option | Where the browser runs | Logged-in sessions | Fit |
| --- | --- | --- | --- |
| **A. Backend-hosted, isolated** | Next to FastAPI (this Mac in development); headless; fresh profile per session | None | **Chosen for the first slice.** Works for web, Android and macOS through one gateway, and reuses the backend's existing `mcp` client |
| B. Inside the web page | Not possible: an MCP server can't run in a browser tab | | Rejected |
| C. `--extension` on the user's own Chrome | The user's real Chrome on the Mac, with their logins | Yes | Later, opt-in phase (§12). Much higher risk: personal pages would be sent to the cloud model, and actions run as the user |
| D. Native automation on Android | No Playwright support for driving Chrome on the phone in this setup | | Rejected; Android uses option A |

**Consequence for "web uses Playwright MCP".** The web client calls the backend, and the backend drives Playwright MCP. The browser being automated runs on the backend host, not inside the user's tab. Because the gateway sits on the backend, macOS and Android can use the same tool with no browser code on the device (decision D1). Each device's existing `open_chrome` still opens the user's own Chrome.

## 4. Architecture

```mermaid
flowchart LR
  subgraph Clients["Web, Android, macOS"]
    TOOL["browse_web tool handler<br/>(no approve)"]
    CARD["Orbit browser card<br/>URL, screenshot, step log,<br/>approve / reject / stop"]
    OPEN["open_chrome (existing)<br/>'Open this page in my Chrome'"]
    LV["Live session (existing)"]
  end
  subgraph Backend["FastAPI process"]
    ACC["current_account (existing)"]
    BAPI["browser/api.py"]
    GW["browser/gateway.py<br/>allowlisted tools, approval,<br/>sensitive-field guard, screening"]
    SES["browser/sessions.py<br/>one MCP stdio child per session"]
    EG["browser/egress.py<br/>filtering HTTP/CONNECT proxy<br/>public IPs only"]
    SCR["workspace/screening.py (existing)"]
    DB[("SQLite<br/>browser_sessions, browser_actions")]
  end
  PW["npx @playwright/mcp@0.0.86<br/>--isolated --headless<br/>--proxy-server=egress"]
  NET["Public websites"]
  LV -->|tool call| TOOL -->|"Bearer ID token"| BAPI
  CARD --> BAPI
  BAPI --> ACC
  BAPI --> GW --> SES -->|"MCP over stdio"| PW
  GW --> SCR
  GW --> DB
  PW -->|all traffic| EG --> NET
  CARD --> OPEN
```

**Reused components:**
- The `mcp` Python client already in `pyproject.toml` (`ClientSession`; `stdio_client` instead of `streamable_http_client`).
- `current_account`.
- `workspace/screening.py`, which screens untrusted content for instruction-like or credential-extraction text.
- `gateway.canonical` and the digest pattern for approvals.
- The `public_result` truncation pattern.
- `TaskCardStore` on each client.
- The existing `open_chrome` for hand-off to the user's own browser.

No existing component is replaced. `docs/integrations/browser-actions.md` is updated, because it currently says FastAPI never drives browsers.

## 5. Playwright MCP process configuration

Each browser session starts one child process. The command line is built by the gateway; no part of it comes from the model or the client.

```
npx --yes @playwright/mcp@0.0.86
  --isolated                         # in-memory profile, nothing written to disk
  --headless
  --browser chrome                   # installed Chrome on this Mac; "chromium" on Linux hosts
  --proxy-server http://127.0.0.1:<egress-port>
  --block-service-workers
  --no-webmcp                        # don't expose page-registered tools to the model
  --output-dir <per-session temp dir, mode 700>
  --timeout-action 5000 --timeout-navigation 30000
  --viewport-size 1280x800
  --snapshot-mode full
```

**Not used:**
- `--extension`, `--cdp-endpoint` or `--user-data-dir`.
- `--allow-unrestricted-file-access`.
- `--caps` (so no storage, network, devtools or vision tools).
- `--port`, so there is no network listener.
- `--secrets`, `--storage-state` or `--init-script`.

**Version pinning.** The package version is pinned in `shared/config/browser-automation.json`. The gateway checks the server's reported tool list at start-up and refuses to run if any allowlisted tool is missing or its input schema hash differs from the pinned fixture. This is the same idea as Workspace's `schema_hash` check.

**Limits:**
- At most one session per account and two per backend process (configurable).
- 10 minutes idle and 30 minutes total per session.
- A cap on child memory is out of scope on macOS; the limits are documented.

**Process hygiene.** On close, expiry, sign-out or backend shutdown, the gateway calls `browser_close`, terminates the child (SIGTERM, then SIGKILL after 5 s), and deletes the output directory. Orphaned temp directories are removed on start-up.

## 6. Tools exposed to the model

**New Live tool `browse_web`** (`shared/config/browser-automation.json`). The model never sees raw Playwright tool names or arguments. The gateway maps each operation to exactly one Playwright tool.

| `browse_web` operation | Playwright MCP tool | Class |
| --- | --- | --- |
| `start` | (launch child, empty page) | read |
| `status` | (gateway state) | read |
| `navigate {url}` | `browser_navigate` | read (URL validated, §8) |
| `back` | `browser_navigate_back` | read |
| `snapshot` | `browser_snapshot` | read |
| `find {text}` | `browser_find` | read |
| `wait {text, seconds≤10}` | `browser_wait_for` | read |
| `tabs {action: list/select/close, index?}` | `browser_tabs` (no `new`) | read |
| `click {ref, element}` | `browser_click` | **interaction** |
| `type {ref, element, text, submit?}` | `browser_type` | **interaction**, sensitive-field guard |
| `select {ref, element, values}` | `browser_select_option` | **interaction** |
| `press {key}` | `browser_press_key` | **interaction** |
| `close` | `browser_close` | read |

The `screenshot` view is not a model operation. The gateway calls `browser_take_screenshot` (JPEG, viewport only) after each action for the **user's card**. Screenshots are never returned to the model.

**Blocked.** Every other Playwright tool is refused by the gateway even if the server offers it. This includes:
- `browser_evaluate` (except the internal sensitive-field probe described below) and `browser_run_code_unsafe`;
- `browser_file_upload`, `browser_drop`, `browser_drag`;
- `browser_handle_dialog`, `browser_route`;
- cookie and storage tools, `browser_set_storage_state`;
- `browser_pdf_save`, tracing and video tools;
- `browser_fill_form`, `browser_mouse_*_xy`, `browser_resize`, `browser_emulate_media`.

The single internal exception: the gateway calls `browser_evaluate` itself with a fixed, read-only function to inspect one element before `type` (§9).

**Dialogs.** JavaScript dialogs are dismissed by the gateway. The model is told "The page showed a dialog: <text>"; it cannot accept dialogs (decision D4).

**What the model receives.** A result is `{status, url, title, snapshot: <accessibility text up to 24 000 chars>, truncated, untrustedData: true, externalContent: true}`. It passes through `screening.screen()` before return. If screening rejects the content, the model gets `{status: "content_blocked", url}`, and the user's card still shows the screenshot.

## 7. Approval for interactions

Read operations run immediately. Interactions create a **browser action** that waits for the user, using the same pattern as `workspace_actions`.

**Action record.** `{id, operationId, sessionId, tool, element, ref, text (masked for display if long), url, origin, snapshotHash, digest, status, expiresAt}`.

**Digest:** `sha256(canonical({sessionId, tool, ref, element, text, values, key, url, snapshotHash}))`. `snapshotHash` is the hash of the snapshot that produced `ref`. Playwright refs are only valid for that snapshot.

**User controls** (card buttons only; the model can't call these):
- `POST /api/browser/actions/{id}/approve {digest}`: runs once.
- `POST /api/browser/actions/{id}/reject`.
- **Allow interactions on this site for 10 minutes** (`POST /api/browser/sessions/{id}/grants {origin}`). While the grant is active, `click`, `select` and `press` on exactly that origin run without a per-action prompt.
  - `type` always requires approval when `submit=true` or when the guard flags the field.
  - A grant never covers a different origin. If an interaction navigates to a new origin, later interactions need approval again.
  - Grants are in memory, per session, and cleared on close.

**Staleness.** Before executing an approved action, the gateway takes a fresh snapshot. If its hash differs from `snapshotHash`, the action becomes `stale`. Nothing runs, and the model is told to re-snapshot and propose again. This prevents approving "click Buy" on one page and having it run against a changed page.

**Action states.**

```mermaid
stateDiagram-v2
  [*] --> pending_approval: interaction proposed
  [*] --> executing: interaction under active origin grant
  pending_approval --> executing: approve [digest matches, not expired, session ready]
  pending_approval --> rejected: reject
  pending_approval --> expired: 5 min, or session closed
  executing --> stale: page snapshot changed before run
  executing --> succeeded: tool returned without isError
  executing --> failed: tool returned isError or validation failed
  executing --> unknown: timeout, crash or disconnect during the call
  succeeded --> [*]
  failed --> [*]
  unknown --> [*]
  rejected --> [*]
  expired --> [*]
  stale --> [*]
```

**Idempotency.**
- Model-facing calls carry an `operationId`. A retry with the same ID and body returns the stored action. Reusing the ID with a different body gets 409. Reads are not stored after 24 h.
- Approval reserves execution atomically (`UPDATE … WHERE status='pending_approval'`). Concurrent approvals from two devices therefore run the interaction once.
- An `unknown` interaction is never retried automatically. The card says "Check the page before trying again", and the model is told the same.

**Session states.** The states are `starting`, `ready`, `busy`, `closed`, `failed` and `expired`. Only one tool call runs at a time per session, guarded by an asyncio lock. While `busy`, other calls return `session_busy`.

## 8. Network safety (SSRF and egress)

The automated browser runs on the backend host. Without controls it could reach `127.0.0.1:8000`, the LAN, router admin pages, or cloud metadata at `169.254.169.254`. Playwright MCP's origin lists are not a boundary and don't stop redirects. Controls are therefore enforced on the network path.

1. **URL validation before `navigate`.** Reuse the existing browser rules: http/https only, no credentials, length ≤ 2048, no whitespace or control characters. Also block:
   - non-default ports, except 80 and 443;
   - IP literals in any form (decimal, octal, hex, IPv4-mapped IPv6);
   - `localhost` and the `*.local`, `*.internal`, `*.home.arpa` and `*.localhost` suffixes.
2. **Filtering egress proxy** (`browser/egress.py`, asyncio, loopback-only, one random port per backend process). All browser traffic goes through `--proxy-server`. For every HTTP request and `CONNECT`, it:
   - resolves the host once;
   - rejects the request if *any* resolved address is loopback, private, link-local, CGNAT (100.64/10), multicast, reserved or unspecified (IPv4 and IPv6, using `ipaddress`);
   - otherwise connects to the **resolved IP**, which prevents DNS rebinding between check and use.

   Redirects, subresources, WebSockets and service workers all pass through the proxy, so the check covers them. Service workers are blocked anyway.
3. **WebRTC, QUIC and DNS-over-HTTPS** could bypass a proxy. Chrome is started by Playwright with the proxy for all schemes. The proxy only allows ports 80 and 443. Blocking QUIC (UDP 443) relies on Chrome honouring the proxy for HTTP/3, which it does by falling back to TCP when a proxy is set [I]. This needs verifying in task 6. If it can't be verified, the risk is listed as residual.
4. **Test origins.** Tests need a local fixture site. An `ORBIT_BROWSER_TEST_ALLOW` setting adds one exact `host:port` to the allow rules. It is read only when `ORBIT_ENV=test`, and refuses to start otherwise.

## 9. Sensitive data rules

- **No logins in slice 1.** Sessions are isolated and start signed out. Orbit doesn't type passwords or one-time codes, and doesn't accept stored credentials.
- **Sensitive-field guard.** Before `type`, the gateway calls `browser_evaluate` on the target ref with a fixed function. It reads `tagName`, `type`, `autocomplete`, `name`, `id` and the `aria-label` length. It blocks the action with `sensitive_field` when any of these hold:
  - the field type is `password`;
  - `autocomplete` contains `password`, `one-time-code` or `cc-`;
  - the name, id or label matches `/pass(word|code)|otp|cvv|cvc|card.?num|iban|ssn|pin\b/i`.

  The evaluate tool is never exposed to the model.
- **Purchases and payments.** The instruction tells the model not to propose them. Interactions always need approval unless a site grant exists. Text to be typed is shown in full on the approval card.
- **What goes to the cloud.** Page accessibility snapshots go to the Gemini Live model, because the model is driving. This is ordinary public web content from a signed-out browser. It differs from local screen awareness, which never leaves the device, and the card states this. Screenshots stay between the backend and the user's card.
- **Persistence:**
  - Action rows store the tool, element description, URL, status and a typed-text preview.
  - Snapshots and screenshots are kept in memory only, with the last screenshot per session, and dropped on close.
  - Rows are deleted 24 h after the session closes.
  - Nothing is encrypted at rest, because no secrets are stored. The guard keeps passwords out.

## 10. Client behaviour (same on all three platforms)

**`browse_web` tool handler.**
- Forwards the operation to `POST /api/browser/tool` with a fresh `operationId`, and returns the result to the model.
- There is no approve, reject or grant operation.
- When the result is `approval_required`, the model must tell the user to approve on the card.

**Orbit browser card** (new trusted card kind `browser_session`). It shows:
- the current URL and title, plus the latest screenshot (polled while visible);
- a step log of the last 10 actions with status;
- pending approval details: action, element, text, origin and expiry;
- buttons: **Approve**, **Reject**, **Allow on this site for 10 min**, **Stop browsing**, and **Open this page in my browser**.

  "Open this page in my browser" uses the existing `open_chrome` path on macOS and Android, and a plain link on web. It hands the current URL to the user's own browser. Session cookies are not transferred.

**Polling.** `GET /api/browser/sessions/current` every 2 s while the card is visible and a session is `busy` or an action is pending. Otherwise every 10 s while the card is visible, and none when hidden.

**Cross-device.** Sessions and actions belong to the account, not the device, so a session started on the phone appears on the Mac card and can be approved there. When the device registry from `cross-device-task-continuation` exists, the gateway records `requestedByDevice` and `decidedByDevice`. Without it, these fields are `null` (decision D5).

**Lifecycle.**
- Ending the Live conversation doesn't close the session.
- **Stop browsing**, sign-out, idle expiry or the 30 minute cap closes it.
- Screen awareness private mode doesn't affect it, because no local screen data is involved.

## 11. API

| Endpoint | Purpose |
| --- | --- |
| `POST /api/browser/tool` | `{operation, operationId, url?, ref?, element?, text?, submit?, values?, key?, tabs?}` → `{status, session, result?, action?}` |
| `GET /api/browser/sessions/current` | Session state, last screenshot as a data URL ≤ 300 kB, step log, pending actions |
| `POST /api/browser/actions/{id}/approve` | `{digest}`, UI only |
| `POST /api/browser/actions/{id}/reject` | `{}` |
| `POST /api/browser/sessions/{id}/grants` | `{origin}`, UI only, 10 min |
| `POST /api/browser/sessions/{id}/close` | `{}` |
| `GET /api/browser/status` | `{available, reason}`: whether Node, the pinned package and the browser are present on the host |

All endpoints depend on `current_account`, return `Cache-Control: no-store`, and forbid extra fields.

**Status values:** `ok`, `approval_required`, `session_busy`, `content_blocked`, `sensitive_field`, `url_blocked`, `stale`, `unavailable`, `not_found`, `expired`.

## 12. Later phases

1. **Extension mode on the user's Mac Chrome** (option C). Opt-in per session, with a separate consent explaining that personal page content goes to the cloud model. Tab-group colouring (`--session-name`, `--session-color`) shows which tabs Orbit controls. macOS only, and only when the backend runs on that Mac.
2. Task-continuation integration: a `browser.interaction` step kind, approved through the task flow.
3. Sign-in support with user-supplied storage state. Needs its own privacy design.
4. A containerised browser host for deployment.

## 13. Risks

| Risk | Mitigation |
| --- | --- |
| Prompt injection from page content steers the model | Interactions need approval or a same-origin grant; content screening; snapshots marked untrusted; no evaluate or upload tools; dialogs auto-dismissed |
| SSRF to the backend host or LAN | Pre-validation plus a resolving egress proxy that connects by IP; ports 80 and 443 only |
| Playwright MCP updates change tools | Pinned version and schema-hash check at start-up |
| Resource use on the demo Mac | One session per account, two per process, idle and total timeouts |
| Snapshot size and latency over voice | 24 000 character cap; the model is told to use `find` before a full snapshot |
| Approval fatigue | Per-origin 10-minute grant for click, select and press only |
| Headless pages behave differently or block bots | The card offers "Open this page in my browser" as a fallback |

## 14. Open decisions

- **D1.** Enable `browse_web` on macOS and Android through the same backend gateway (recommended, since no device code drives a browser), or on web only.
- **D2.** Isolated backend browser for slice 1 (recommended), or start with extension mode on your Mac Chrome.
- **D3.** Per-origin 10-minute interaction grant (recommended), or approval for every interaction.
- **D4.** Auto-dismiss dialogs (recommended), or offer "accept" behind approval.
- **D5.** Build after the device registry from the task-continuation spec (recommended, so approvals show the device), or independently with device fields left null.
- **D6.** Hypothesis as a test dependency, shared with the other spec.

## 15. Implementation notes (19 Nov 2026)

### Decisions applied

D1, D2, D3, D4 and D6 use the recommended options. For **D5**, the device registry from the task-continuation spec doesn't exist yet, so the browser feature was built independently. `requestedByDevice` and `decidedByDevice` are stored as `null` until the registry exists.

### Spike findings (task 2, `@playwright/mcp@0.0.86`, server 1.66.0-alpha, Chrome headless on this Mac)

**Tool arguments and results:**
- Elements are addressed with **`target`** (a snapshot ref such as `e3`), not `ref`. The gateway maps Orbit's `ref` to `target`.
- `browser_snapshot`, `browser_find`, `browser_evaluate` and `browser_take_screenshot` accept a **`filename`** that writes to disk. The gateway never sends it, and the API rejects unknown fields.
- `browser_navigate` and interaction results link to snapshot files rather than inlining them. The gateway always takes its own `browser_snapshot` afterwards.
- Results include "Ran Playwright code" sections that echo typed text and host paths. The gateway never forwards raw result text; it extracts the page URL, title and YAML snapshot only.

**Dialogs.** A dialog appears as `### Modal state` with `["alert" dialog with message "…"]`. Other tools fail until `browser_handle_dialog {accept: false}` dismisses it.

**Proxy routing:**
- `--proxy-server` plus `--proxy-bypass "<-loopback>"` routes loopback traffic through the proxy too. A 302 redirect to another loopback port was blocked at the proxy, and the private server received 0 requests.
- Chrome's own flags are passed through `--config` (`browser.launchOptions.args`): `--disable-quic`, `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`, `--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1` and `--disable-background-networking`.
- QUIC is disabled by flag, and local DNS resolution is disabled, so name lookups go only through the proxy.

**Teardown.** The MCP stdio client terminates the npx/node process tree on exit. The test verifies no `playwright/mcp` processes remain and the session folder is removed.

### Design change: approval binding

§7 originally bound approvals to a hash of the whole snapshot. Real pages with clocks, counters or ads would make every approval stale. Approvals now bind:
- the page **URL**;
- the target **ref**;
- that element's **snapshot line** (role and accessible name, for example `button "Add to basket"`);
- the action's arguments.

Before running, the gateway takes a fresh snapshot. If the URL changed, or the ref now points at a different element line, the action is `stale` and nothing runs.

### Additional rules found during implementation

- **Enter** is excluded from site grants, because it can submit forms.
- If the browser can't inspect a field before typing, typing is refused.
- Read-operation replay is kept in memory for 10 minutes; reads are harmless to repeat after a restart. Interaction replay uses the `browser_actions` table.
- Validation and availability outcomes (`url_blocked`, `invalid_arguments`, `unknown_ref`, `unavailable`, `session_busy`) are returned to the model as result statuses with HTTP 200. Ownership errors stay 404, and `operationId` reuse stays 409.
- A navigation that lands on the proxy's block page reports `url_blocked` with the blocked hosts.

## 16. iPhone and iPad

Requirement 9.

- The Orbit browser is the shared Swift store and card; in the simulator (24 Nov 2026) it opened example.com on the backend, read it and closed the session.
- `iOS/ChromeActionsIOS.swift` replaces the Mac's AppleScript launcher. It checks `canOpenURL` for `googlechromes://` (declared in `LSApplicationQueriesSchemes`), opens a single URL, and refuses everything else. In the simulator, without Chrome, the assistant explained that Chrome isn't installed and offered the Orbit browser.
- Workflow steps that wait for a device say "Waiting for this iPhone to open Chrome." through `Platform.deviceNoun`.
