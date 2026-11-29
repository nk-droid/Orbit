# Orbit backend

The shared FastAPI service for Orbit's web, Android, macOS and iOS clients. It verifies Firebase sign-in, stores account data in SQLite, and runs Google Workspace through REST (or optional preview MCP), Maps/Notion/GitHub through remote MCP servers, an isolated Playwright MCP browser, and local Chrome actions for web on the backend computer.

The backend calls no AI model. Model calls originate on clients: cloud inference and web/Android Nano use Firebase AI Logic; Apple on-device inference uses Foundation Models directly, and Android FastVLM uses LiteRT-LM, so you can try voice without this service. You need it for reminders, sync, memory, cross-device tasks, device commands, saved workflows, Google integrations and the Orbit browser.

Start with [complete setup](../docs/getting-started/running.md#shared-backend) for a fresh checkout, key generation, platform networking and first-use checks. Provider guides walk through Google, Maps, Notion and GitHub configuration.

## Requirements

- Python 3.11 or later, managed with [uv](https://docs.astral.sh/uv/)
- For the Orbit browser: Node.js 20+ and Google Chrome (`npx` downloads `@playwright/mcp@0.0.86` on first use)

## Run

```sh
cd backend
uv sync --extra dev
cp .env.example .env        # then fill in what you need (see Configuration)
uv run uvicorn orbit.main:app --host 0.0.0.0 --port 8000 --reload --no-access-log
```

Or run `./scripts/run-backend.sh` from the repository root, which does the last step.

- Health: <http://127.0.0.1:8000/api/health>
- Interactive API docs: <http://127.0.0.1:8000/docs>
- Full reference: [docs/architecture/api.md](../docs/architecture/api.md)

Clients reach it at `/api` (web, through the Vite proxy) or `http://127.0.0.1:8000/api` (macOS, and Android through `adb reverse tcp:8000 tcp:8000`). The addresses are in `shared/config/service.json`.

## Configuration

Settings come from environment variables, loaded from `backend/.env` at startup. `.env.example` lists them with comments. Never commit `.env` or anything in `.secrets/`.

| Variable | Needed for | Without it |
| --- | --- | --- |
| `ORBIT_FIREBASE_PROJECT_ID` | Verifying Firebase ID tokens. Must match the clients' Firebase project | Defaults to the project in `shared/config/apps.json` |
| `ORBIT_DATA_KEY` | Encrypting memory and private workflow values (Fernet key) | Falls back to `ORBIT_GOOGLE_TOKEN_KEY`; with neither, memory is unavailable and private workflow values are never stored |
| `ORBIT_GOOGLE_OAUTH_CLIENT_FILE`, `ORBIT_GOOGLE_TOKEN_KEY`, `ORBIT_GOOGLE_REDIRECT_URI` | Google Workspace (Gmail, Chat, Calendar, Docs, Sheets, Drive) | Google status is `not_configured` |
| `ORBIT_GOOGLE_TRANSPORT` | Workspace transport | `rest`; `mcp` selects Google's preview servers |
| `ORBIT_CHROME_DATA_DIR` | Chrome profiles for same-computer web actions | `backend/.data/chrome-profiles` |
| `ORBIT_GITHUB_APP_CLIENT_ID`, `ORBIT_GITHUB_APP_CLIENT_SECRET` | GitHub App user authorization | GitHub reports not configured |
| `ORBIT_GITHUB_APP_SLUG` | App installation link | No generated install-on-more-repositories link |
| `ORBIT_GITHUB_REDIRECT_URI` | Exact GitHub callback | `http://localhost:8000/api/github/oauth/callback` |
| `ORBIT_NOTION_REDIRECT_URI` | Notion dynamic-registration callback | `http://localhost:8000/api/notion/oauth/callback` |
| `ORBIT_NOTION_DISABLED` | Disable the Notion integration | Enabled unless set to `1` |
| `ORBIT_MAPS_API_KEY` | Google Maps places, routes and weather | Maps is unavailable |
| `ORBIT_GMAIL_SEND`, `ORBIT_GMAIL_UNDO_SECONDS` | Gmail send mode (`send` or `draft_only`) and the undo window (default 10 s) | Send with a 10 s undo |
| `ORBIT_DB_PATH` | SQLite location | `backend/.data/orbit.sqlite3` |
| `ORBIT_DOCUMENTS_DIR` | Files for workflow attach steps | `backend/.data/documents` |
| `ORBIT_BROWSER_CHANNEL`, `ORBIT_BROWSER_DIR` | Orbit browser channel and per-session folders. The folder's contents are deleted at every backend start, so never point it at a shared folder | `chrome`, `backend/.data/browser-sessions` |

Generate a Fernet key with:

```sh
uv run python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Keep the same keys for the same database; data encrypted with a lost key can't be read. Google and Maps require operator-supplied configuration. The integration guides record live read/Maps acceptance and a Gmail send; automated tests use isolated fakes. See [Google Workspace](../docs/integrations/google-workspace.md) and [Google Maps](../docs/integrations/google-maps.md) for setup.

## How requests are protected

- Every route that touches user data depends on `current_account` (`accounts.py`): a verified Firebase ID token with a verified email. Queries filter by that account's `uid`.
- Operations that support retries use an `operationId` or task `commandId`. Repeating the same identifier/body returns the recorded result; conflicting reuse is refused. Individual administrative routes have their own contracts.
- Google writes, browser clicks and typing, task approvals and workflow saves are approved through user-action routes bound to the displayed review digest. Supported spoken/typed confirmations are matched locally from the user's words; `via` records `card`, `voice` or `typed`. No model-facing operation can approve.
- Tokens, memory and private values are encrypted at rest with Fernet. Access logging is off in the run script, so OAuth callbacks and tokens don't reach logs.
- CORS allows any origin without credentials, for local development on localhost and the LAN. Requests still need a Firebase ID token. Tighten this before any deployment; none is included.

## Layout

```
src/orbit/
  main.py             App, CORS, startup recovery, /api/health, /api/me
  accounts.py         Firebase ID token verification (current_account)
  reminders.py        /api/reminders and the shared SQLite connection
  timekeeping.py      UTC timestamp handling
  devices.py          Device registry and server-issued device credentials
  device_commands.py  /api/device-commands: show a card or open a page on another device
  activity.py         Session activity records used by saved workflows
  tasks/              Cross-device tasks: digest-bound approval, durable command outbox
  memory/             Conversations across devices, remembered and learned facts (encrypted)
  workflows/          Saved workflows: drafts, runs, adapters, triggers
  workspace/          Google REST/optional MCP gateway, OAuth, reviews, Gmail send, file previews
  notion/, github/    Provider OAuth, remote MCP, guarded writes and review routes
  local_chrome.py     Loopback-only Chrome actions for web on the backend computer
  maps/               Google Maps through the Maps Experience agent tools MCP server
  browser/            Orbit browser: Playwright MCP sessions, approvals, egress proxy
tests/                pytest suites, fakes (fake_mcp.py, browser_fake.py) and contract fixture writers
```

Shared tool definitions and limits live in `../shared/config/`; the backend reads them directly.

## Tests

```sh
cd backend
uv run --extra dev pytest -q -m 'not playwright'     # isolated backend tests
ORBIT_TEST_PLAYWRIGHT=1 uv run --extra dev pytest -q -m playwright   # real Playwright MCP and Chrome
```

- Fakes stand in for Firebase token checks, the Google and Maps MCP servers and Playwright MCP. Property-based tests use Hypothesis.
- Several tests write the contract fixtures in `shared/fixtures/` that every client replays. After an intended API change, regenerate them with `ORBIT_UPDATE_FIXTURES=1`, for example `ORBIT_UPDATE_FIXTURES=1 uv run pytest tests/test_browser_contract.py`. The full list is in [`.kiro/steering/tech.md`](../.kiro/steering/tech.md).
- `python3 scripts/regression.py` from the repository root runs the backend suite with everything else your change affects. See [regression checks](../docs/getting-started/running.md#regression-checks).

## Not included

Production deployment/hosting, managed production persistence, edge rate limiting and complete real-provider acceptance. See [verification boundaries](../docs/implementation.md#verification-limits).
