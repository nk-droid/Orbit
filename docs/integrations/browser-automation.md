# Browser automation (`browse_web`)

1. [Documentation index](../README.md)

Orbit can look things up and act on public websites for you, in a browser that runs on the Orbit server. On this Mac that is the same machine as the backend. The browser is driven by [Playwright MCP](https://github.com/microsoft/playwright-mcp), pinned to version 0.0.86. It's available from web, Android, macOS and iOS through the backend.

It is **not** your Chrome:

- It starts signed out, with an in-memory profile.
- It can't see your tabs, cookies, passwords or history.
- To open a page in your own browser, use **Open this page in my browser** on the card, which uses the existing `open_chrome` path.

Try:

- "Open example.org and tell me what it says."
- "Search the Python docs for asyncio timeouts and open the first result."
- "Click More information." This shows an approval card first.

## How it works

```mermaid
sequenceDiagram
  actor U as User
  participant C as Orbit client
  participant B as FastAPI /api/browser
  participant P as Playwright MCP (stdio child)
  participant X as Egress proxy
  U->>C: "Open example.org and click More information"
  C->>B: browse_web start, navigate
  B->>P: browser_navigate → browser_snapshot → screenshot
  P->>X: every request (redirects included)
  X-->>P: public addresses only
  B-->>C: page text (untrusted) to the model, screenshot to the card
  C->>B: browse_web click (ref from snapshot)
  B-->>C: approval_required (bound to URL + element line)
  U->>C: Approve on the card
  C->>B: POST /actions/{id}/approve {digest}
  B->>P: fresh snapshot, unchanged? → browser_click
  B-->>C: succeeded, new page state
```

### Reads and interactions

- **Run immediately (reads):** start, status, navigate, back, snapshot, find, wait, tabs, scroll, hover, screenshot, close.
  - **scroll** takes `direction` (down, up, top, bottom) and optionally a `ref` to scroll inside a list or bring an element into view. Orbit runs its own fixed scroll script; the model supplies only the direction and ref. After scrolling it waits half a second so lazy-loaded content can appear, then returns the new snapshot and whether the page reached the top or end.
  - **hover** moves the pointer over an element, for menus and tooltips that only appear on hover.
  - **screenshot** shows the page image to the model, only after your own screenshot-sharing confirmation (see below).
- **Need your approval on the card (interactions):** click, type, select, press.
  - An approval binds the page URL and the exact element line from the snapshot, for example `button "Add to basket"`.
  - If the page changed before the action runs, it's marked **Page changed** and nothing happens.
  - An approval expires after 5 minutes.
- **Allow clicks on this site for 10 min:** click, select and press then run without a prompt on that one site.
  - Typing, and the Enter key (which can submit forms), still always ask.
  - Moving to another site needs approval again.
- **Outcome unknown:** if the browser didn't confirm an action, it's marked unknown and never retried automatically. Check the page first.
- **The model can't approve, grant, close or allow screenshots.** Those are card buttons only.

### Pop-up dialogs

- **Alerts** (only an OK button) are closed automatically. The step reads "Closed a page alert: …" and the text is reported to the model as untrusted.
- **Confirm, prompt and leave-page dialogs** stay open. The card shows "The page asks: …" with **Accept** and **Dismiss**. While a dialog is open, other browse calls return `dialog_open` with the dialog text.
- The model can dismiss a dialog by itself (`dialog` with `accept: false`). Accepting always needs you on the card, including under a site grant. For a prompt dialog the model can suggest an answer (`text`), which the card shows before you accept. Orbit refuses to answer prompts that ask for passwords, codes or payment details.

### Letting Orbit see the page

- By default screenshots go only to your card. When the model asks for one, it gets `permission_required` and the card shows **Orbit wants to see this page** with **Let Orbit see this browser** and **Not now**. You can also turn it on from the card yourself, and turn it off with **Stop sharing screenshots**.
- Permission covers only the current Orbit browser session. It ends when the session closes.
- Each screenshot is taken fresh. If the page text looks like instructions to the assistant, the image is withheld too.
- The client sends the image to Gemini as a separate content message marked as untrusted page content, just before the tool result. Your own screen and your Chrome are never included.

## Safety

- **Allowed tools.** Only these Playwright tools are used: navigate, back, snapshot, find, wait, tabs (no new tabs), click, type, select, press, hover, handle dialog, screenshot and close.
  - The gateway runs JavaScript evaluation only internally, with fixed Orbit scripts: a read-only check of a field before typing, and scrolling. It is never exposed to the model.
  - Dialogs are accepted only after you tap Accept on the card.
  - File upload, drag and drop, network routing, cookies and storage, PDF and tracing are refused.
  - Orbit never passes Playwright's `filename` options, so the model can't make the browser write files.
  - At start-up the backend checks Playwright's tool schemas against `shared/fixtures/playwright-mcp-tools.json` and refuses to run if they changed.
- **Network.**
  - Navigation accepts only public http/https names on ports 80 and 443. IP addresses in any encoding, `localhost`, `.local`, `.internal`, `.home.arpa` and similar names are refused.
  - Every browser request then goes through a loopback proxy. It resolves each host once and refuses private, loopback, link-local, CGNAT, multicast and reserved addresses. It connects to the address it checked, which defends against DNS rebinding. Redirects to private addresses are blocked.
  - Chrome is started with QUIC off, WebRTC limited to proxied UDP, and no local DNS resolution. Loopback traffic is forced through the proxy (`<-loopback>`).
- **Sensitive fields.** Orbit refuses to type into password, one-time-code and payment fields, or fields labelled that way.
- **Prompt injection.** Page text goes through the same screening as Google content and is marked untrusted. Pages that look like instructions to the assistant are withheld from the model, as text and as screenshots. Dialog text is reported as untrusted.
- **Data handling.**
  - Page text is sent to the cloud voice model while Orbit browses, because the model is driving. The card says so.
  - Screenshots go only to your card, unless you confirmed **Let Orbit see this browser** for the session. Then the model also receives the screenshots it asks for.
  - Snapshots and screenshots are kept in memory.
  - Action records, including any text you approved to type, are deleted 24 hours after the session closes. Nothing is logged.
- **Limits.**
  - One session per account and two per backend process.
  - A session closes after 10 minutes idle or 30 minutes in total, when you tap **Stop browsing**, and when you sign out.
  - A backend restart closes sessions. Pending reviews expire, and actions that were running become unknown.

## Setup

Complete [backend setup](../getting-started/running.md#shared-backend). Install Node/npm and Google Chrome on the computer running FastAPI, and ensure that the backend process can find `npx` on PATH. The phone itself does not run Playwright MCP.

On a machine where Chrome is already installed, no separate `playwright install` is needed for the default `chrome` channel. The first runtime session may take longer while `npx` fetches the pinned MCP package; keep network access available for that initial setup.

To verify, start FastAPI, sign in to a configured client and ask `Open https://example.com in the Orbit browser`. Expect a browser card with a real page title/snapshot. Prepare a harmless interaction and inspect/reject its review before granting any interaction. Do not test with localhost/private-network pages: the runtime egress policy blocks them by design. Stop browsing when finished.

If the browser reports unavailable, distinguish a missing Node/npx executable, missing browser channel, initial package-download failure and a blocked destination. Backend health only proves FastAPI is running. A separate developer Playwright MCP server in Kiro does not configure the runtime browser.

The backend host needs Node.js 20+ and Google Chrome. On Linux, use `ORBIT_BROWSER_CHANNEL=chromium` after `npx playwright install chromium`. The first session downloads `@playwright/mcp@0.0.86` through `npx`. `GET /api/browser/status` reports whether the host is ready.

| Setting | Purpose |
| --- | --- |
| `ORBIT_BROWSER_CHANNEL` | Browser channel, `chrome` by default |
| `ORBIT_BROWSER_DIR` | Per-session working folders (mode 700), default `backend/.data/browser-sessions` |
| `ORBIT_ENV=test` + `ORBIT_BROWSER_TEST_ALLOW=host:port` | Tests only: allow one local fixture site. Refused outside `ORBIT_ENV=test` |

Supported action reviews, screenshot-sharing consent and accepting page dialogs can use the user's own spoken/typed yes/no under the [confirmation rules](../features/confirmations.md). The same-site 10-minute grant stays card-only. iOS uses shared Swift browser cards and URL-only local Chrome handoff; screen access remains unavailable.

## Platform behaviour

| | Web | Android | macOS |
| --- | --- | --- | --- |
| Tool | `browse_web` through `/api/browser` | Same | Same |
| Card | Screenshot, steps, approvals, dialog Accept/Dismiss, screenshot sharing, site grant, Stop | Same | Same |
| Open this page | New tab in the browser hosting Orbit | Chrome, through the existing intent | Chrome, through the existing launcher and current target |
| Polling | Every 2 s while busy or awaiting approval, 10 s otherwise; paused while the tab is hidden | Same while the app is visible or voice is active | Same while the window is open |

A pending approval can be approved from any of your signed-in devices. It runs once even if two devices tap Approve together.

## Tests

| Layer | Command |
| --- | --- |
| Backend (fake Playwright server with the pinned schemas, proxy, approvals, limits) | `cd backend && .venv/bin/python -m pytest -q tests/test_browser.py` |
| Property-based (URL and IP encodings, proxy decisions, approval state machine) | `.venv/bin/python -m pytest -q tests/test_browser_properties.py` |
| Real Playwright and Chrome (click after approval, private redirect blocked, clean teardown) | `ORBIT_TEST_PLAYWRIGHT=1 .venv/bin/python -m pytest -q -m playwright` |
| Contract fixture shared by all clients | `tests/test_browser_contract.py`; regenerate with `ORBIT_UPDATE_FIXTURES=1` after an intended API change |
| Web | `npm run test:browser-session` |
| Android | `./gradlew testDebugUnitTest` (`BrowserSessionContractTest`) |
| macOS | `swiftc -parse-as-library frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift scripts/check-browser-session.swift -o .cache/check-browser-session && .cache/check-browser-session` |
| Everything affected by your changes | `python3 scripts/regression.py` (see [running](../getting-started/running.md#regression-checks)) |
