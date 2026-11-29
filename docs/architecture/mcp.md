# MCP in Orbit: two separate roles

1. [Documentation index](../README.md)

Orbit uses the Model Context Protocol in two unrelated places. They have different users, credentials and safety rules, and nothing connects them.

| | Development agent MCP | Application MCP |
| --- | --- | --- |
| Who uses it | Kiro, the coding agent, while you build Orbit | Orbit's backend, while a user talks to Orbit |
| Configured in | `.kiro/settings/mcp.json` | `shared/config/*.json` and `backend/src/orbit/` |
| Runs as | Local stdio processes on your Mac | Remote HTTPS MCP servers, or a stdio child of the backend |
| Credentials | Your Firebase CLI login | Each Orbit user's own OAuth tokens or the backend's API key |
| Reaches users' data | No. It inspects the Firebase project and this machine | Yes, for the signed-in user only, after their consent |
| Shipped with Orbit | No | Yes |

Never point one at the other: the development agent must not hold Orbit users' tokens, and Orbit's backend must not use your developer login.

For Kiro specs, steering and hooks alongside these servers, see [the Kiro implementation guide](../implementation.md#kiro).

## Development agent MCP (`.kiro/settings/mcp.json`)

| Server | Purpose | Tools exposed |
| --- | --- | --- |
| `firebase` | The official [Firebase MCP server](https://firebase.google.com/docs/ai-assistance/mcp-server) (`firebase-tools@15.37.0`). It finds `firebase.json` and `.firebaserc` in the directory it starts in | Core tools (project, apps, SDK config, environment, security rules, init, deploy), plus `--only auth,developerknowledge`: Authentication users and Google developer documentation search |
| `orbit-diagnostics` | Orbit's own read-only diagnostics, `scripts/orbit_diagnostics_mcp.py` | `check_demo_readiness`, `get_client_capabilities`, `get_verification_report` |
| `playwright` | A browser for testing the web client's flows at `http://127.0.0.1:5173` | Playwright's browser tools |

### Firebase MCP server

- **Why only `auth` and `developerknowledge`:** Orbit uses Firebase Authentication, App Check and AI Logic. It has no Firestore, Storage, Realtime Database, Functions, Hosting, Messaging, Remote Config or Crashlytics, so those feature groups are left off. There is no MCP feature group for AI Logic or App Check; the core tools and the docs search cover them. The core tools are always on.
- **Version:** pinned to `firebase-tools@15.37.0`, the release this was tested with. Update the pin deliberately.
- **Login:** it uses your Firebase CLI login (`npx firebase-tools login`). Nothing extra is stored.
- **Write tools exist.** The core group always includes `firebase_create_project`, `firebase_create_app`, `firebase_create_android_sha`, `firebase_init`, `firebase_deploy`, `firebase_update_environment` and `firebase_logout`, and the `auth` group includes `auth_update_user` and `auth_set_sms_region_policy`. Only read tools are auto-approved (see below); Kiro asks before every write. Approve one only after checking it targets your own Firebase project (the `projectId` in `shared/config/apps.json`) and that you meant to change it.
- **Read tools that are auto-approved:** `firebase_get_environment`, `firebase_get_project`, `firebase_list_apps`, `firebase_list_projects`, `firebase_get_sdk_config`, `firebase_get_security_rules`, `firebase_validate_security_rules`, `firebase_read_resources` and the three `developerknowledge_*` tools.
- **`auth_get_users` is not auto-approved**, because it returns real users' emails. Use it only for test accounts.
- `firebase_get_sdk_config` returns client SDK configs. They aren't secrets in the Firebase sense, but they belong in the ignored local files, not in commits.

### Firebase agent skills (`.kiro/skills/`)

Three skills from [firebase/agent-skills](https://github.com/firebase/agent-skills), vendored from commit `99954a30898bb5ddc8152ee10e124dc3b4106bf7` (Apache 2.0, license included in each folder):

| Skill | Use in Orbit |
| --- | --- |
| `firebase-ai-logic-basics` | Live API, App Check, hybrid and on-device inference on web, Android and Apple platforms |
| `firebase-auth-basics` | Email and password sign-in, verification, the Auth emulator |
| `firebase-basics` | CLI login, project selection and downloading app config files |

They are instructions and reference pages only; none contains scripts. Kiro loads a skill's full text only when a request matches its description. Orbit's own rules still win where they're stricter, for example: never use `PREFER_ON_DEVICE` for screen data ([hybrid inference](../../.kiro/steering/hybrid-inference.md)), and Apple clients sign in through the Auth REST API instead of the Auth SDK.

To update: clone the repository, review the diff of these three folders, copy them over and record the new commit here.

### Orbit diagnostics server

A small stdio server that tells the agent whether a client can run the demo on this machine or a connected phone, and why not. Every answer comes from a check run at that moment. It doesn't change anything.

| Tool | Returns |
| --- | --- |
| `check_demo_readiness(client)` | `demoReady`, the blocking problems with the check that failed and how to fix it, features that aren't ready, and every non-passing check. Android reports each connected phone separately |
| `get_client_capabilities(client)` | Each feature with status `ready`, `blocked`, `unverified` or `not_supported`, what blocks it, and the tools the client declares to Gemini (parsed from source by `check-tool-parity.py`) |
| `get_verification_report(kind)` | The newest `full` or `privacy` evidence report that ran checks: commands, results, durations, counts, skips, mocked versus real, and whether the code changed since (`stale`) |

**What it checks.** Backend: the venv, `/api/health`, which `.env` keys are set (names only), the Google OAuth client, the Maps key, npx and Chrome for the Orbit browser. Firebase: each client's ignored config files and App Check debug token. Web: the Node version, `node_modules`, the dev server, desktop Chrome. Android: the SDK, JDK 17, whether the APK is older than the source, and for each phone over adb: authorization, CPU ABI, API level, free storage, whether Orbit and Chrome are installed, the `adb reverse` port and the FastVLM model file. macOS: the OS and Swift versions, whether `Orbit.app` is older than the source, a stable signing identity, and Apple's on-device model availability through a small Swift probe.

**What it can't check**, reported as `unknown` with a manual step: Gemini Nano inside Chrome, macOS privacy grants (TCC), and whether real Gemini, Firebase Auth or Google APIs answer. It runs no model and makes no cloud request.

**Sanitising.** Values from `.env` files are never read into results, only key names. Results replace the repository and home paths, emails, long token-like strings and `key=value` secrets with placeholders, and mask device serials to their last four characters. Its only network request is to `http://127.0.0.1:8000/api/health`.

**Run it in a terminal**, from the repository root:

```sh
python3 scripts/orbit_diagnostics_mcp.py --check all
python3 scripts/orbit_diagnostics_mcp.py --capabilities android
python3 scripts/orbit_diagnostics_mcp.py --report privacy
```

As an MCP server it needs the `mcp` package, so when started with a Python that lacks it, it switches to `backend/.venv` by itself (run `cd backend && uv sync --extra dev` once). Settings exported only in the backend's own terminal aren't visible to it; it reads `backend/.env` and its own environment.

### No machine-specific paths

`.kiro/settings/mcp.json` is committed, so it contains no absolute paths, user names or secrets. Both Orbit servers rely on Kiro starting them in the workspace root: `scripts/orbit_diagnostics_mcp.py` is a relative path, and the Firebase server finds the project from its working directory. Kiro's docs don't state the working directory. If a server fails to start after cloning to another folder, check its log in the MCP Servers view; `firebase_get_environment` reports the project directory it found.

Machine-specific settings, such as a server only you use or an API key, go in the user-level `~/.kiro/settings/mcp.json`, which isn't in the repository. Kiro merges the two, and the workspace file wins for servers with the same name. Reference secrets as `${VAR}` in `env`; Kiro expands only variables you approve in its **Mcp Approved Env Vars** setting.

## Application MCP (the backend)

These serve Orbit's users. The model in a user's Live session never talks to them directly: clients call backend routes, and the backend calls the MCP server with that user's credentials after its own checks.

| Integration | MCP server | Transport and credentials | Code | Guide |
| --- | --- | --- | --- | --- |
| Gmail, Chat, Calendar, Docs, Sheets (optional preview transport) | Google's remote MCP servers, for example `https://gmailmcp.googleapis.com/mcp/v1` | Streamable HTTP with the user's OAuth token, sealed in SQLite | `backend/src/orbit/workspace/` | [Google Workspace](../integrations/google-workspace.md) |
| Google Maps | `https://mapstools.googleapis.com/mcp` (Maps Experience agent tools) | Streamable HTTP with the backend's `ORBIT_MAPS_API_KEY` | `backend/src/orbit/maps/` | [Google Maps](../integrations/google-maps.md) |
| Notion | `https://mcp.notion.com/mcp` | Streamable HTTP, per-user rotating OAuth credentials | `backend/src/orbit/notion/` | [Notion](../integrations/notion.md) |
| GitHub | `https://api.githubcopilot.com/mcp/` | Streamable HTTP, GitHub App user tokens | `backend/src/orbit/github/` | [GitHub](../integrations/github.md) |
| Orbit browser | `@playwright/mcp@0.0.86`, started by the backend per session | stdio child, signed-out browser, public-address-only egress proxy | `backend/src/orbit/browser/` | [Browser automation](../integrations/browser-automation.md) |

Rules that apply to all of them: tool schemas are checked against recorded fixtures in `shared/fixtures/`, results are screened and marked untrusted, writes need a prepared review and the user's own allowed confirmation, and the model can't approve. The default Workspace transport is REST (`workspace/rest.py`), including Drive; MCP is enabled only by operator configuration.

The development `playwright` server and the backend's Playwright MCP are separate processes with separate purposes: one lets the coding agent drive a test browser, the other is the product's browser for users.
