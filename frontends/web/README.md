# Orbit web client

Orbit in the browser: React 19 and TypeScript 5.9 (strict), built with Vite 7. Voice and typed chat connect straight to Gemini Live through the Firebase AI Logic JS SDK; everything account-owned goes through the [backend](../../backend/README.md).

## Requirements

- Node.js ^20.19 or >=22.12
- Local Firebase configuration (see below)
- Desktop Chrome for screen awareness (Gemini Nano through the Prompt API)

## Run

```sh
cd frontends/web
npm ci
npm run dev        # http://localhost:5173
```

Or run `./scripts/run-web.sh` from the repository root. Start the backend too (`./scripts/run-backend.sh`) for anything past voice. Vite proxies `/api` to `http://127.0.0.1:8000`.

The microphone needs localhost or HTTPS. Opening the dev server from another device over plain HTTP on the LAN allows typing but not the microphone.

## Firebase configuration

These files are ignored and must never be committed:

- `src/lib/firebase-config.json`: the web app's Firebase SDK config;
- `.env.local`: `VITE_FIREBASE_APPCHECK_DEBUG_TOKEN`, the registered App Check debug token for development.

On a new checkout, `python3 scripts/configure-firebase.py` from the repository root writes both. See [Firebase setup](../../docs/getting-started/running.md#firebase-setup).

Other build-time variables:

| Variable | Purpose |
| --- | --- |
| `VITE_FIREBASE_RECAPTCHA_ENTERPRISE_SITE_KEY` | App Check provider for production builds. Not configured; a production build without it has no working App Check |
| `VITE_FIREBASE_AUTH_EMULATOR_URL` | Points sign-in at the Firebase Auth emulator; also enables `test:auth` |

## Layout

```
src/app/        React components: App (the single assistant screen), AccountGate, Onboarding, cards, Settings
src/lib/        Logic, one module per feature:
                  live-voice.ts      Live session and tool-call dispatch
                  firebase.ts        Firebase app, Live model and the tool declarations
                  reminders, tasks, memory, workspace, maps, browser-session, workflows, device-commands, ...
                  screen-awareness.ts, nano-vision.ts, screen-policy.ts, local-speaker.ts   On-device screen awareness
public/orbit-capture.js   AudioWorklet producing 16 kHz PCM
scripts/check-*.mjs       Feature checks (Node + Vite SSR, jsdom where needed)
```

Tool names, descriptions and enums come from `../../shared/config/`. Parameter schemas are hand-written in `src/lib/firebase.ts` and must match the Android and macOS declarations; `python3 scripts/check-tool-parity.py` checks that.

## Checks

```sh
npm run build                 # TypeScript check and production bundle
npm run test:assistant        # one feature check; package.json lists them all
```

- Each `test:*` script runs product modules with fakes at the edges: a fake Live session, fake backend responses and shared fixtures from `../../shared/fixtures/`. They don't call Gemini, Firebase or Google.
- `test:screen-canary` plants tokens in a synthetic screen and checks they never reach the cloud conversation, logs, storage or synced memory.
- `test:auth` needs the Firebase Auth emulator.
- The real-browser and real-backend checks (`scripts/check-card-layout-browser.mjs` and `scripts/check-*-live.mjs`) run with `python3 scripts/regression.py --real` from the repository root.

## Platform limits

- Chrome actions can't launch Chrome from a web page. Orbit shows a tap-to-open card or hands off to the native app via `orbit-browser://`.
- Screen awareness works only in desktop Chrome with Gemini Nano available. There is no cloud fallback.
- Reminder notifications need the tab open, and hiding the tab ends voice.
- Name and email dictation on the account screen uses the browser's speech recognition, which in Chrome is a server-side service. It never reaches Gemini, but it isn't on-device.

See [Web](../../docs/getting-started/running.md#web) in the run guide and the [documentation index](../../docs/README.md).
