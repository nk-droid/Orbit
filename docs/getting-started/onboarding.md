# New-user onboarding

[Documentation index](../README.md)

Orbit now asks for an account before opening the assistant on web, Android, and macOS. This gives one Firebase user ID across devices and a verified identity for shared-backend APIs. An end user uses Orbit's configured Firebase project; they do not need a Firebase account, their own cloud project, API keys, the Firebase CLI, or development tokens.

## What a new user needs

| Needed now | How Orbit handles it |
| --- | --- |
| Name, then email, then a manually entered password | Orbit welcomes new users and asks one question at a time. Skip name is available. Returning users choose Sign in and start at email. Passwords use a secure field and never enter dictation or AI prompts; Firebase also applies its password policy. |
| Access to that inbox | Firebase sends a verification link. Open it, return to Orbit, and choose “I’ve verified my email.” Resend and password-reset flows are available. |
| Internet access | Account operations and normal Gemini Live voice/text use the cloud. Private screen inference uses a separate local model. |
| Understanding of audio handling | Voice and typed requests use cloud processing. Microphone capture starts explicitly; the app never saves raw audio. Conversation memory is off until you turn it on in Settings → Memory ([memory](../features/memory.md)). See [running](running.md) for details. |
| A microphone and permission | Permission is requested when Orbit/the microphone is tapped, after account onboarding. Typing does not request it. Denying it does not delete or prevent access to the account. |
| Reminder timezone and alerts | Reminder tools use the device timezone and store the resolved instant and IANA zone. The optional setup card or Settings offers notification controls; signing in alone does not request permission. |
| A speaker or headphones | Used for Gemini’s spoken response. Existing platform audio routing applies. |

A Google or Slack connection is not required for voice. Orbit sign-in does not grant Calendar, Gmail, Docs, Sheets, Maps, Slack, or Chrome access. Those integrations remain separate features with their own account selection, permissions, and approval flows.

## Sign-in flow

Web and Android use the Firebase Auth SDK; the Mac uses Firebase's Auth REST API with its own Keychain session storage. All three require a verified account, then resolve onboarding before rendering the main Orbit screen.

```mermaid
flowchart TD
    Launch["Open Orbit"] --> Restore["Restore a saved Firebase session"]
    Restore --> Account{"Signed in?"}
    Account -->|"No"| WelcomeAccount["Orbit on the left; one question on the right"]
    WelcomeAccount --> Name["Ask name, or allow Skip name"]
    WelcomeAccount -->|"Returning user: Sign in"| Email["Ask email; type or explicitly dictate"]
    Name --> Email
    Email --> Password["Stop dictation; enter password manually in secure field"]
    Password --> Auth["Firebase Authentication; no password sent to AI"]
    Auth -->|"Failure; clear password"| Password
    Auth -->|"Success"| Verified{"Email verified?"}
    Account -->|"Yes"| Verified
    Verified -->|"No"| Verify["Open email verification link and refresh"]
    Verify --> Verified
    Verified -->|"Yes"| Saved{"Onboarding finished or deferred on this device?"}
    Saved -->|"No"| Welcome["Welcome user and introduce supported integrations"]
    Welcome --> Guide["Guided onboarding: choices, text, or explicit voice"]
    Guide -->|"Start using Orbit or Set up later"| Assistant["Show the main Orbit screen"]
    Saved -->|"Yes"| Assistant
    Assistant -->|"Settings: Set up Orbit again"| Guide
```

The welcome is a useful onboarding step rather than an acknowledgement of a voice introduction. Integrations are optional: **Set up later** enters the main screen, and **Start using Orbit** finishes the guide. Opening onboarding does not start the microphone, request notifications, open Google consent, or capture the screen.

## Account welcome and private password entry

The account screen places the animated Orbit visual and voice controls on the left, with a minimal question and input on the right. Narrow screens use a compact Orbit header above the form. The right side has no duplicate logo or heavy card frame. The signup route opens with **Hello. I’m Orbit.** and asks for a name, then email, then password. Each screen contains one input; previous questions are replaced rather than shown as a form or transcript. The password step displays the selected email with **Edit email**. **Already use Orbit? Sign in** skips the name question; recovery asks only for email.

Prompts come from [`account-journey.json`](../../shared/config/account-journey.json). Orbit reads these prompts in its own voice (the Live voice from [`voice.json`](../../shared/config/voice.json)) using Firebase AI Logic text-to-speech (`promptModel`, Preview). This works before an account exists because Firebase AI Logic needs App Check, not a signed-in user. Only Orbit's fixed prompt texts are ever sent; each client refuses any other text, so nothing you type or say goes to the cloud on these screens. Each prompt is synthesised once per launch. If cloud speech fails, takes over 8 seconds, or the browser blocks audio, the system/browser voice reads it instead. Tap the Orbit visual to read the current prompt again. The orb shows its speaking state while a prompt plays. Spoken prompts (the greeting, each question and the verification instruction) aren't repeated as on-screen text; field labels stay visible, and screen readers still get the full prompt from the step heading. In guided setup, Orbit's spoken replies likewise aren't shown as a transcript (web keeps it for screen readers). **Use voice** is optional for name/email; recognized text is shown for review before Continue. Common replies such as “My name is Asha” and “My email is asha at example dot com” are normalized locally. Name, email and password never enter an AI call, and account details are not passed to `configure_orbit`.

The password screen has no dictation control. Advancing, going back, changing modes, backgrounding, or leaving cancels account dictation; stale results are ignored using a session generation. Speech input has a short timeout. macOS also offers **Finish dictation**. Passwords use browser password input, Android password transformation/keyboard, or macOS SecureField. They are held only for the Auth request and cleared after submission, identity changes, and mode changes. They are never spoken, included in onboarding messages, logged by this UI, or saved in setup preferences. Signing out clears identity drafts.

macOS dictation checks local recognition support and requests both microphone and speech permission only on a voice-button tap; Android uses the on-device SpeechRecognizer when available. Unavailable recognition falls back to typed entry. Web uses its browser's speech service, which may process dictation remotely; it does not use Gemini Live for account entry. See [Apple local recognition](https://developer.apple.com/documentation/speech/sfspeechrecognitionrequest/requiresondevicerecognition), [Android on-device recognition](https://developer.android.com/reference/android/speech/SpeechRecognizer#createOnDeviceSpeechRecognizer(android.content.Context)), and [browser recognition](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition).

Email verification remains required. After verification, the same split presentation continues into supported integrations before showing the main assistant.

## Guided setup flow

After verification, integrations continue before the main Orbit screen. Orbit, voice controls, and the latest spoken reply stay on the left. Only the current integration question, its required controls, and a compact text input appear on the right. There is a small progress indicator rather than a catalogue or a row of integration tabs. The main orb workspace, main toolbar, and main composer are not rendered underneath this flow. An unfinished guide resumes on the same device; completed or deferred onboarding is not shown again automatically. Choose **Set up Orbit again** in Settings to revisit it.

Use integration choices, the onboarding text box, or **Talk with Orbit**. The voice button explicitly requests microphone access and asks the current Live session to welcome and guide the user. It uses the existing reply protection and audio pipeline. **Stop listening** stops the conversation. Typed replies use speaker playback without microphone capture.

| Integration / step | What Orbit can do |
| --- | --- |
| Introduction | Briefly introduce available integrations, then continue through them one at a time. A voice/text command can still jump to a particular integration. Graphs need no separate account connection. |
| Google apps | Select Gmail, Chat, Calendar, Docs, and/or Sheets. “Connect Gmail and Calendar” starts real backend OAuth preparation directly. “Connect Google” without app choices asks which services are wanted first. The user opens **Continue with Google**, selects an account, and grants access on Google's page. Repeat to add more accounts. Actual connection grants determine readiness. |
| Reminders / notifications | Reminders need no external account. The existing real notification control requests permission for this device. Timezone already comes from the device. Skip keeps saved reminders available. |
| Voice | Start explicitly with **Use voice** or **Talk with Orbit**. Android also offers **Enable Hey Orbit**, using its existing permission and foreground-service flow. It is not offered on desktop. |
| Chrome | Open Chrome on the current device. Native Mac also offers profile discovery and the real profile-folder access picker. Desktop supports profiles and Guest; Android uses its current Chrome profile. Web can show its existing native handoff card. |
| Private screen awareness | Open the separate local panel, prepare its device-specific model, approve first access, and choose a source. Return using **Done · keep screen access**. Screen images, OCR, private questions, and local answers never enter cloud onboarding. |
| Ready | Review the connected-account count, then **Start using Orbit**. Skipped features remain available from the main screen, the account menu and Settings. |

```mermaid
flowchart TD
    Start["Verified account; onboarding not finished"] --> Welcome["Welcome and supported integration choices"]
    Welcome --> Input{"Choice, typed reply, or explicit voice"}
    Input -->|"Text or voice"| Live["Gemini Live reads configure_orbit status"]
    Input -->|"Selection"| Local["Validate current step and choices"]
    Live --> Local
    Local -->|"Connect: missing services"| Clarify["Ask which Google apps the user wants"]
    Clarify --> Input
    Local -->|"Connect: explicit services"| Config{"Host Google configuration available?"}
    Config -->|"No"| Other["Explain availability; choose another integration or skip"]
    Other --> Input
    Config -->|"Yes"| Prepare["Call the real Google connection preparation endpoint"]
    Prepare -->|"Prepared"| Consent["User opens Google consent and chooses an account"]
    Prepare -->|"Failure"| Other
    Consent --> Status["Read actual connected accounts and granted services"]
    Local -->|"Device permission"| Device["User uses the real OS / screen permission control"]
    Device --> Status
    Local -->|"Navigate, Back, or Skip"| Save["Save account-bound device progress"]
    Status --> Save
    Save -->|"More integrations"| Input
    Local -->|"Start using Orbit or Set up later"| Main["Render the main Orbit screen"]
```

The shared contract is [`setup-tool.json`](../../shared/config/setup-tool.json). Model actions are `status`, `services`, `connect`, `navigate`, `prepare`, `next`, `skip`, `back`, `dismiss`, and `restart`. `status`/`restart` take only `action`. Other actions bind the current step; `navigate` additionally takes a supported `target`. Stale step replies and unsupported fields/actions are rejected. `connect` can receive exact service IDs from a user command at any active onboarding step. A missing selection returns `needs_details`; unavailable host setup returns `unavailable` without an external request. A valid request invokes the real WorkspaceStore connection handler and reports `awaiting_google_consent` only after a safe Google authorization link was prepared. Replayed Live call IDs reuse the existing result rather than preparing a second connection.

OAuth preparation does not grant consent, select a hidden account, or prove an integration is connected. The Google account picker supplies the account identity; Orbit never asks users to type passwords, OAuth client secrets, API keys, or development tokens. Device permission controls remain explicit. Google writes retain their separate review cards and additional provider confirmations. Screen approval remains once per app initialization/account, followed by the real OS source picker. Unsupported Slack, Maps, persistent history, and workflow integrations are not offered as connectable features.

Google host configuration stays with the operator. Before it is configured, Google choices remain visible with an availability explanation and a disabled Connect button. The user can continue with other integrations or **Set up later**. Refresh checks the real backend; a failed request cannot reuse an old consent link. Authorization links for a different app selection stay hidden.

Progress is keyed by Firebase UID in browser localStorage, Android SharedPreferences, or macOS UserDefaults. Version 2 stores a stable step ID, selected service IDs, and active/finished state. Version 1's numeric steps migrate by their original IDs; completed/deferred users stay completed/deferred rather than being forced through onboarding again. Progress is local per device and is never treated as evidence of a grant. Real Google connections are shared backend data. Missing/corrupt storage starts the guide, and storage failure keeps the flow usable for the current session with an explanation. Setup can always be deferred.

## Implemented journey

1. Restore a session or start the split welcome conversation. Signup asks name, email, and a manually entered password in sequence; name is optional. Signin skips name, and recovery asks only for email.
2. Verify email through Firebase's email link and refresh verification in Orbit. Unverified accounts cannot reach onboarding or the main workspace.
3. Load this account's onboarding progress before showing the main screen. A new user sees the welcome and integration choices; an unfinished user resumes their current step.
4. Tell Orbit what to connect, select choices, or skip optional integrations. Orbit asks for missing app choices and starts available connection flows on command. Consent and permissions stay in their actual provider/OS controls.
5. Choose **Start using Orbit** or **Set up later** to enter the minimal main assistant. Returning users with saved completion/defer enter it directly. Settings can reopen onboarding.
6. Normal typed and voice requests use the same existing Live session path. The onboarding UI does not add a second model provider. Memory, if turned on, applies to the main assistant.
7. Sign-out stops voice and clears visible private workspace state. Pending reminder edits retain the existing discard warning; server-synced data remains owned by the same Firebase UID.

One Orbit account is active per client session. Multiple Google accounts belong to that Firebase UID and opaque backend connection IDs. Google connections do not replace the Orbit login. See [Google Workspace](../integrations/google-workspace.md).

## Glass appearance

Account screens follow the system light/dark appearance using a shared sage, sky, and sand palette. The Mac uses native Liquid Glass on macOS 26+ and native-material fallbacks on older supported systems. Web and Android use matching translucent surfaces, rounded controls, and soft backgrounds. Mac/web honor reduced-transparency settings with more opaque surfaces. Android keeps the background static and avoids live blur to limit rendering cost.

## Platform behavior

| Aspect | Web on Mac | Android / S23 FE | Native macOS |
| --- | --- | --- | --- |
| Identity service | Firebase Auth JavaScript SDK | Firebase Auth Kotlin SDK | Official Firebase Auth REST API |
| Session persistence | Firebase SDK-managed browser persistence | Firebase SDK-managed app persistence | Refresh token in Orbit's own macOS login-keychain item; ID token in memory |
| Startup | SDK restores account | SDK restores account | Keychain refresh token renews the session, then account details are fetched |
| Email links | Firebase's hosted browser handler | Same hosted handler; return to app and refresh | Same hosted handler; return to app and refresh |
| After verification | Onboarding before main screen unless finished/deferred | Same | Same; loading state resolves preferences before main screen |
| Onboarding progress | Local to UID in this browser profile | Local to UID in app preferences | Local to UID in UserDefaults |
| Microphone permission | Browser site permission, localhost or HTTPS | Android runtime permission | macOS microphone permission |
| Switching apps/tabs | Hiding the tab ends voice | Background conversation / Hey Orbit require separate explicit controls; see [background voice](../platforms/android/android-background-voice.md) | Switching windows continues voice; hiding/closing Orbit, lock, sleep, or End voice stops it |
| Signing out | Firebase SDK clears session; workspace unmounts and stops voice | Firebase SDK clears session; voice and transcript reset | Orbit deletes only its own refresh-token item, clears identity, and stops voice |

The Mac REST client uses the same Firebase project and creates the same kind of account as the SDK clients. It uses an ephemeral HTTP session and stores only its refresh token in the traditional macOS login keychain. This works with the current ad-hoc signed command-line build, whose missing Keychain Sharing entitlement prevents Firebase Auth's Apple SDK from using the Data Protection Keychain. A build/signature change may cause macOS to ask for permission to access the saved item. If storage is unavailable, the app explains that sign-in will last only for the current session. It never falls back to a plaintext token file.

## Shared backend and data

`GET /api/me` requires a Firebase ID token in `Authorization: Bearer …`. The server validates the signature using Google's public certificates, the configured project audience and issuer, expiry, subject, and authentication time. Unverified accounts receive HTTP 403; invalid or missing tokens receive HTTP 401. The returned UID and email come from verified claims, never a caller-supplied UID. Responses have `Cache-Control: no-store`.

The backend uses Google's token-verification library and caches public certificates according to their cache headers. Verification needs internet access but no downloaded service-account private key. `ORBIT_FIREBASE_PROJECT_ID` overrides the repository's shared project mapping when deploying the backend independently. Certificate-service failures return HTTP 503.

Firebase Auth stores account identity and optional display name. Legacy introduction flags are ignored and no longer read or written. Reminders now persist separately from conversation history in the shared FastAPI SQLite store, with an account-bound local cache and pending outbox. Google connections and action records now use the same private SQLite backend with encrypted credentials and task payloads. No Firestore database has been added. Memory (conversations for 24 hours and long-term facts) is stored encrypted in the same backend SQLite store when turned on. The clients need FastAPI for reminder sync, but not just to sign in or use voice; `/api/me` is the identity boundary for subsequent shared-backend features.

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

Account deletion/export, stronger session revocation, per-user usage controls, and provider-data retention remain release work. Google connection ownership checks are implemented; host configuration and real-service acceptance remain pending. Language preferences remain future work. The onboarding conversation guides existing provider and device permission controls; it does not configure cloud infrastructure. Reminder timezone is resolved from the device and notification permission is available from setup or the account menu.

### Setup checks

Run `npm run test:account-journey`, `npm run test:setup`, `npm run test:onboarding`, `npm run test:assistant`, and `npm run test:workspace` from `frontends/web/`. The account journey verifies sequential fields, speech-to-password cancellation, verification, identity clearing, signin, and reset using isolated Auth/speech adapters. The setup and onboarding checks use an isolated component DOM, actual App routing, and shared invalid-request fixtures; it requests no real permissions. The assistant check exercises actual Live dispatch with a fake transport, including connection commands and replayed setup call IDs.

From `frontends/android/`, run `GRADLE_USER_HOME="$PWD/.cache/gradle" ./gradlew --no-daemon --max-workers=1 :app:testDebugUnitTest`. From `orbit/`, run the pure native setup check:

```sh
swiftc -module-cache-path .cache/setup-swift-modules -parse-as-library frontends/macos/Orbit/Features/Account/SetupStore.swift scripts/check-setup.swift -o .cache/check-setup
.cache/check-setup
```

These verify actual readiness gates, missing-detail questions, connection preparation, account isolation, stable-ID persistence and legacy migration, skip/back/dismiss/restart, malformed arguments, and storage failures. Actual microphone/OAuth/notification/screen prompts and voice recognition still require interactive acceptance on each device. No real Google consent or provider action is performed by these tests.

## Optional local screen model

Screen awareness has a separate per-device setup and one confirmation per app initialization/account. No screen permission is required for signup or normal voice/text use. Native Android needs a verified private model (download or import); macOS needs Apple Intelligence enabled and its system model ready; web needs desktop Chrome with image-capable Gemini Nano and its browser-managed model download. Images/local answers stay out of account sync and history. See [screen awareness](../features/screen-awareness.md), including the measured Gemini Nano availability result for the S23 FE.
