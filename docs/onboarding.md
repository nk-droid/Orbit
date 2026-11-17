# New-user onboarding

Orbit now asks for an account before opening the assistant on web, Android, and macOS. This gives one Firebase user ID across devices and a verified identity for shared-backend APIs. An end user uses Orbit's configured Firebase project; they do not need a Firebase account, their own cloud project, API keys, the Firebase CLI, or development tokens.

## What a new user needs

| Needed now | How Orbit handles it |
| --- | --- |
| Email address and password | Create account or sign in. Name is optional. The forms require at least eight characters for a new password; Firebase also applies its project password policy. |
| Access to that inbox | Firebase sends a verification link. Open it, return to Orbit, and choose “I’ve verified my email.” Resend and password-reset flows are available. |
| Internet access | Account operations and the current Gemini Live feature use the cloud. Offline/on-device inference is future work. |
| Understanding of audio handling | Voice and typed requests use cloud processing. Microphone capture starts explicitly; the app does not save raw audio or persistent conversation history. See [running](running.md) for details. |
| A microphone and permission | Permission is requested when Orbit/the microphone is tapped, after account onboarding. Typing does not request it. Denying it does not delete or prevent access to the account. |
| Reminder timezone and alerts | Reminder tools use the device timezone and store the resolved instant and IANA zone. Enable notifications from the assistant’s overflow menu when needed; sign-in does not request this permission. |
| A speaker or headphones | Used for Gemini’s spoken response. Existing platform audio routing applies. |

A Google or Slack connection is not required for voice. Orbit sign-in does not grant Calendar, Gmail, Docs, Sheets, Maps, Slack, or Chrome access. Those integrations remain separate features with their own account selection, permissions, and approval flows.

## Sign-in flow

Web and Android use the Firebase Auth SDK; the Mac uses Firebase's Auth REST API with its own Keychain session storage. All three enforce the same verified-account entry rule.

```mermaid
flowchart TD
    Launch["Open Orbit"] --> Restore["Restore a saved Firebase session if available"]
    Restore --> Account{"Signed-in account available?"}
    Account -->|"No"| Form["Sign in or create an account"]
    Form --> Auth["Firebase Authentication"]
    Auth -->|"Failure"| Retry["Show error; allow retry or password reset"]
    Retry --> Form
    Auth -->|"Success"| Verified{"Email verified?"}
    Account -->|"Yes"| Verified
    Verified -->|"No"| Verify["Open email link, then refresh verification in Orbit"]
    Verify --> Auth
    Verified -->|"Yes"| Assistant["Enter the assistant directly"]
    Assistant --> Input["Type immediately, or explicitly start the microphone"]
```

There is no welcome/voice-introduction acknowledgement after verification. Entering the assistant does not automatically start the microphone or request screen access. Google service accounts are connected separately; they do not replace the Orbit login.

## Implemented journey

1. Open Orbit. A loading state restores the existing session without flashing the assistant.
2. Choose **Create account** or **Sign in**. Sign-up accepts an optional name, email, and password. The app does not save the password.
3. For an unverified account, show the verification page instead of voice. A failed email delivery leaves the account available, with Resend available for another attempt.
4. Open the email link in a browser. Back in the app, **I’ve verified my email** refreshes the account and token. Verification also works if another device opens the link.
5. Open the assistant immediately once the account is verified. There is no separate welcome/voice-introduction screen or **Open Orbit** button. Entering the assistant does not turn on the microphone.
6. Typing from idle connects Firebase AI Logic Live with speaker playback only. Tapping Orbit/the microphone refreshes identity as needed and requests capture permission. Tapping again or **End conversation** stops it.
7. The overflow menu identifies the signed-in account and offers **Sign out**. Sign-out stops/cancels voice and removes the visible transcript before another account can use the workspace. Pending reminder edits trigger a discard warning; sign-out clears that account’s local reminder cache/outbox and native alerts. Server-synced reminders remain in the account.

Returning users use the same account on any client. An already verified account goes straight to the assistant on every device, without a local acknowledgement flag. Forgetting the password opens a Firebase reset-link flow with a generic response that does not disclose whether an account exists.

One Orbit account is active per app/browser session. Within that Orbit account, users can now connect multiple Google accounts through the Google accounts card after server configuration. Connections belong to Firebase UID plus an opaque connection ID; Google subject identity deduplicates reconnects. Slack connections remain planned. See [Google Workspace](google-workspace.md).

## Glass appearance

Account screens follow the system light/dark appearance using a shared sage, sky, and sand palette. The Mac uses native Liquid Glass on macOS 26+ and native-material fallbacks on older supported systems. Web and Android use matching translucent surfaces, rounded controls, and soft backgrounds. Mac/web honor reduced-transparency settings with more opaque surfaces. Android keeps the background static and avoids live blur to limit rendering cost.

## Platform behavior

| Aspect | Web on Mac | Android / S23 FE | Native macOS |
| --- | --- | --- | --- |
| Identity service | Firebase Auth JavaScript SDK | Firebase Auth Kotlin SDK | Official Firebase Auth REST API |
| Session persistence | Firebase SDK-managed browser persistence | Firebase SDK-managed app persistence | Refresh token in Orbit's own macOS login-keychain item; ID token in memory |
| Startup | SDK restores account | SDK restores account | Keychain refresh token renews the session, then account details are fetched |
| Email links | Firebase's hosted browser handler | Same hosted handler; return to app and refresh | Same hosted handler; return to app and refresh |
| After verification | Assistant opens directly | Assistant opens directly | Assistant opens directly |
| Microphone permission | Browser site permission, localhost or HTTPS | Android runtime permission | macOS microphone permission |
| Switching apps/tabs | Hiding the tab ends voice | Backgrounding the activity ends voice | Switching windows continues voice; hiding/closing Orbit, lock, sleep, or End voice stops it |
| Signing out | Firebase SDK clears session; workspace unmounts and stops voice | Firebase SDK clears session; voice and transcript reset | Orbit deletes only its own refresh-token item, clears identity, and stops voice |

The Mac REST client uses the same Firebase project and creates the same kind of account as the SDK clients. It uses an ephemeral HTTP session and stores only its refresh token in the traditional macOS login keychain. This works with the current ad-hoc signed command-line build, whose missing Keychain Sharing entitlement prevents Firebase Auth's Apple SDK from using the Data Protection Keychain. A build/signature change may cause macOS to ask for permission to access the saved item. If storage is unavailable, the app explains that sign-in will last only for the current session. It never falls back to a plaintext token file.

## Shared backend and data

`GET /api/me` requires a Firebase ID token in `Authorization: Bearer …`. The server validates the signature using Google's public certificates, the configured project audience and issuer, expiry, subject, and authentication time. Unverified accounts receive HTTP 403; invalid or missing tokens receive HTTP 401. The returned UID and email come from verified claims, never a caller-supplied UID. Responses have `Cache-Control: no-store`.

The backend uses Google's token-verification library and caches public certificates according to their cache headers. Verification needs internet access but no downloaded service-account private key. `ORBIT_FIREBASE_PROJECT_ID` overrides the repository's shared project mapping when deploying the backend independently. Certificate-service failures return HTTP 503.

Firebase Auth stores account identity and optional display name. Legacy introduction flags are ignored and no longer read or written. Reminders now persist separately from conversation history in the shared FastAPI SQLite store, with an account-bound local cache and pending outbox. Google connections and action records now use the same private SQLite backend with encrypted credentials and task payloads. No Firestore database or persistent conversation-history store has been added. The clients need FastAPI for reminder sync, but not just to sign in or use voice; `/api/me` is the identity boundary for subsequent shared-backend features.

The assistant workspace requires a verified account, but this UI gate is not a per-user billing or quota system. App Check independently protects Firebase AI Logic. Web/Android SDKs can supply Firebase Auth identity to Firebase services; the Mac REST identity currently protects Orbit's app/backend access while Live inference continues through its existing App Check flow. Server-side AI entitlements and per-user limits are separate release work.

The current backend accepts valid ID tokens until expiry; it does not perform an Admin API revocation/disabled-user lookup on every request. Add stronger session revocation checks when implementing sensitive provider actions.

## Project configuration

Email/password authentication is enabled in `my-first-firebase-projec-901d0`, and email enumeration protection is enabled. Provider configuration is recorded in `firebase.json` and was applied using:

```sh
DEBUG= npx -y firebase-tools@latest deploy --only auth --project my-first-firebase-projec-901d0
```

This only enables email/password; no Google OAuth scopes or Workspace consent settings are changed. Google one-click sign-in can be added later as another identity provider, with account linking to preserve the existing UID. It should request identity scopes during sign-in and service scopes only when a user connects a service.

Orbit email/password signup is open to users who can verify their email. It does not depend on a Google OAuth test-user allowlist and does not change a Google Workspace OAuth app's testing or publishing state.

## Verification

The following checks have passed:

- Web: signup, display name, email verification, wrong-password rejection, password reset, signin with the same UID, and signout against the local Auth emulator.
- Native Mac: signup, signin, email verification refresh, password reset, token refresh, signout, and an isolated create/read/delete check of Orbit's keychain storage.
- Backend: cryptographic token verification, missing/forged/altered/expired tokens, another project's identity, invalid identity claims, unverified email, and certificate-service outages.
- Real project: email/password provider and enumeration protection inspected; each platform's configuration reaches the live Auth API and correctly rejects a deliberately nonexistent account.
- All three clients build. Android on-phone account acceptance and visual browser acceptance remain interactive checks; no browser automation connection was available during implementation.

Tests use temporary fake accounts in the emulator and send no real emails. From `orbit/`, start it in one terminal:

```sh
DEBUG= npm_config_cache="$PWD/.cache/npm" npx -y firebase-tools@latest emulators:start --only auth --project my-first-firebase-projec-901d0
```

Then run the web check from `frontends/web/`:

```sh
npm run test:auth
```

Run the native check from `orbit/`:

```sh
ORBIT_AUTH_EMULATOR_HOST=127.0.0.1:9099 ./scripts/run-macos.sh --check-auth
```

Run backend tests from `backend/`:

```sh
uv run --extra dev pytest -q
```

The Mac emulator override is debug-only and only accepts `127.0.0.1:9099`. The web test explicitly connects to that emulator; ordinary app launches use the real Firebase project. Emulator tokens are not accepted by the backend's production signature verifier. No real user accounts were created or verification/reset emails sent by these automated checks.

## Still needed for a public release

Use the production App Check providers and signed native builds described in [running](running.md); do not distribute the local debug tokens. Configure real deployed domains and test Firebase's verification/reset email templates and deliverability. Add published privacy/terms/support links using the actual product details.

Account deletion/export, stronger session revocation, per-user usage controls, and provider-data retention remain release work. Google connection ownership checks are implemented; configuration and real-service acceptance remain pending. Language preferences and provider permissions remain future work. Reminder timezone is resolved in the assistant and notification permission is available from its overflow menu.

## Optional local screen model

Screen awareness has a separate per-device setup and one confirmation per app initialization/account. No screen permission is required for signup or normal voice/text use. Native Android needs a verified private model (download or import); macOS needs Apple Intelligence enabled and its system model ready; web needs desktop Chrome with image-capable Gemini Nano and its browser-managed model download. Images/local answers stay out of account sync and history. See [screen awareness](screen-awareness.md), including the measured Gemini Nano availability result for the S23 FE.
