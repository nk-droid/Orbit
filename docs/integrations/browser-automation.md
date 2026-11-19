# Browser automation (`browse_web`)

[Documentation index](../README.md)

Orbit can look things up and act on public websites for you, in a browser that runs on the Orbit server. On this Mac that is the same machine as the backend. The browser is driven by [Playwright MCP](https://github.com/microsoft/playwright-mcp), pinned to version 0.0.86. It's available from web, Android and macOS through the backend.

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

- **Run immediately (reads):** start, status, navigate, back, snapshot, find, wait, tabs, close.
- **Need your approval on the card (interactions):** click, type, select, press.
  - An approval binds the page URL and the exact element line from the snapshot, for example `button "Add to basket"`.
  - If the page changed before the action runs, it's marked **Page changed** and nothing happens.
  - An approval expires after 5 minutes.
- **Allow clicks on this site for 10 min:** click, select and press then run without a prompt on that one site.
  - Typing, and the Enter key (which can submit forms), still always ask.
  - Moving to another site needs approval again.
- **Outcome unknown:** if the browser didn't confirm an action, it's marked unknown and never retried automatically. Check the page first.
- **The model can't approve, grant or close.** Those are card buttons only.

## Safety

- **Allowed tools.** Only these Playwright tools are used: navigate, back, snapshot, find, wait, tabs (no new tabs), click, type, select, press, screenshot and close.
  - The gateway runs JavaScript evaluation only internally, as a fixed read-only check of a field before typing. It is never exposed to the model.
  - File upload, drag and drop, dialog acceptance, network routing, cookies and storage, PDF and tracing are refused.
  - Orbit never passes Playwright's `filename` options, so the model can't make the browser write files.
  - At start-up the backend checks Playwright's tool schemas against `shared/fixtures/playwright-mcp-tools.json` and refuses to run if they changed.
- **Network.**
  - Navigation accepts only public http/https names on ports 80 and 443. IP addresses in any encoding, `localhost`, `.local`, `.internal`, `.home.arpa` and similar names are refused.
  - Every browser request then goes through a loopback proxy. It resolves each host once and refuses private, loopback, link-local, CGNAT, multicast and reserved addresses. It connects to the address it checked, which defends against DNS rebinding. Redirects to private addresses are blocked.
  - Chrome is started with QUIC off, WebRTC limited to proxied UDP, and no local DNS resolution. Loopback traffic is forced through the proxy (`<-loopback>`).
- **Sensitive fields.** Orbit refuses to type into password, one-time-code and payment fields, or fields labelled that way.
- **Prompt injection.** Page text goes through the same screening as Google content and is marked untrusted. Pages that look like instructions to the assistant are withheld from the model. JavaScript dialogs are dismissed and their text reported.
- **Data handling.**
  - Page text is sent to the cloud voice model while Orbit browses, because the model is driving. The card says so.
  - Screenshots go only to your card.
  - Snapshots and screenshots are kept in memory.
  - Action records, including any text you approved to type, are deleted 24 hours after the session closes. Nothing is logged.
- **Limits.**
  - One session per account and two per backend process.
  - A session closes after 10 minutes idle or 30 minutes in total, when you tap **Stop browsing**, and when you sign out.
  - A backend restart closes sessions. Pending reviews expire, and actions that were running become unknown.

## Setup

The backend host needs Node.js 20+ and Google Chrome. On Linux, use `ORBIT_BROWSER_CHANNEL=chromium` after `npx playwright install chromium`. The first session downloads `@playwright/mcp@0.0.86` through `npx`. `GET /api/browser/status` reports whether the host is ready.

| Setting | Purpose |
| --- | --- |
| `ORBIT_BROWSER_CHANNEL` | Browser channel, `chrome` by default |
| `ORBIT_BROWSER_DIR` | Per-session working folders (mode 700), default `backend/.data/browser-sessions` |
| `ORBIT_ENV=test` + `ORBIT_BROWSER_TEST_ALLOW=host:port` | Tests only: allow one local fixture site. Refused outside `ORBIT_ENV=test` |

## Platform behaviour

| | Web | Android | macOS |
| --- | --- | --- | --- |
| Tool | `browse_web` through `/api/browser` | Same | Same |
| Card | Screenshot, steps, approvals, site grant, Stop | Same | Same |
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
