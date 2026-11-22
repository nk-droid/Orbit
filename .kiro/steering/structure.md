---
inclusion: always
---

# Orbit repository structure

```
backend/src/orbit/
  main.py            FastAPI app, CORS, /api/health, /api/me
  accounts.py        Firebase ID token verification (current_account dependency)
  reminders.py       /api/reminders (list, operations), SQLite at backend/.data/orbit.sqlite3
  timekeeping.py     UTC timestamp canonicalisation and migration
  workspace/         Google remote MCP gateway: api.py (routes), auth.py (OAuth PKCE, token refresh),
                     gateway.py (tool discovery, review/approve, elicitation), transport.py (MCP client),
                     store.py (tables), screening.py (prompt-injection filter), config.py (env, Fernet)
  notion/            Notion hosted MCP: oauth.py (discovery, DCR, rotating refresh), policy.py (tiers, guard),
                     gateway.py (reviews, typed confirmation, run once), intents.py, transport.py, api.py
  github/            GitHub remote MCP: oauth.py (GitHub App, rotating refresh, installations), policy.py (tiers per
                     tool and method, private-to-public guard), gateway.py (reviews, head/blob binding, typed owner/name), intents.py, api.py
backend/tests/       pytest suites for accounts, api, reminders, workspace

frontends/web/src/
  app/               React components: App (single assistant screen), AccountGate, Onboarding, cards
  lib/               Logic: live-voice (session + tool dispatch), firebase (model + tool schemas),
                     live-audio, reminders, workspace, setup, task-cards, chart-data, device-time,
                     browser-actions, screen-awareness, screen-policy, nano-vision, account
frontends/web/public/orbit-capture.js   AudioWorklet that produces 16 kHz PCM
frontends/web/scripts/check-*.mjs       Node + jsdom checks, one per feature (check-screen-canary.mjs: screen data never leaves the device)
scripts/regression.py                   Affected suites, --privacy, evidence reports in .cache/regression-evidence/
scripts/check-tool-parity.py            Web/Kotlin/Swift tool declaration parity
scripts/check-screen-boundary.py        Static screen privacy boundary on all three clients
scripts/orbit_diagnostics_mcp.py        Read-only dev MCP server: demo readiness, client capabilities, verification report
.kiro/skills/                           Firebase agent skills (AI Logic, Auth, basics), copied from firebase/agent-skills

frontends/android/app/src/main/kotlin/com/orbit/app/
  OrbitRuntime.kt    Process-wide coordinator (voice, wake, background service, screen, Chrome)
  VoiceViewModel.kt  Live session, tool declarations and dispatch
  *ViewModel.kt, *Store.kt   Feature state (accounts, reminders, setup, workspace, cards)
  Screen*.kt, LocalScreenModel.kt   MediaProjection capture and LiteRT-LM inference
  BackgroundVoiceService.kt, WakeWordEngine.kt, ListeningPolicy.kt   Background voice and Hey Orbit
frontends/android/app/src/{debug,release}/   App Check provider and diagnostics per build type
frontends/android/app/src/test/              JVM unit tests using shared fixtures

frontends/macos/Orbit/
  App/OrbitApp.swift          App entry, window, URL handoff, debug --check-* handlers
  Design/                     Glass theme and presence views
  Features/{Account,Browser,Cards,Reminders,Screen,Voice,Workspace}/   One folder per feature
frontends/macos/Support/Info.plist

shared/config/       Tool definitions, voice model, service URLs, setup steps, Google services
shared/fixtures/     Cross-platform test vectors
shared/schemas/      task-card JSON schema
shared/design/       glass.json theme, fonts, macOS icon
scripts/             run-*.sh launchers, Swift check scripts, Firebase/model setup helpers
docs/                Feature docs and Mermaid flows (docs/architecture/flows.md)
```

## Conventions

- Each feature exists once per client with matching names: for example `reminders.ts`, `RemindersViewModel.kt`, `ReminderStore.swift`. Keep behaviour aligned across all three and update the shared fixture when rules change.
- New model tools need: a definition in `shared/config/`, a schema in each client's Live model setup, a dispatch branch in each client's tool-call loop, and docs in `docs/`.
- Feature documentation lives in `docs/<feature>.md`; update it in the same change as the behaviour.
- `.cache/` at the repo root holds local build logs, downloaded models and scratch scripts. It is gitignored and not part of the product.
