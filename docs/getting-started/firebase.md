# Configure Firebase for Orbit

1. [Documentation index](../README.md)
2. [Complete setup](running.md)
3. [Firebase AI Logic architecture](../architecture/firebase-ai-logic.md)

Complete this guide before launching a client. It configures Firebase Authentication, AI Logic, platform app identities and development App Check tokens. Google Workspace OAuth, Maps keys and Notion/GitHub connections are separate [backend integrations](running.md#turn-on-the-remaining-features).

Commands run from the repository root in Bash or zsh. Replace uppercase placeholder values with your own. The Node/npm and Python prerequisites are in [Run Orbit](running.md#before-you-start).

## 1. Choose the Firebase project

Use a Firebase project you administer, or one whose owner has given you access. The app IDs in `shared/config/apps.json` identify a particular project; downloading this repository does not grant access to it. An Orbit end user signs up inside the app and does not need Firebase Console access. The developer performing this setup does.

```sh
npx -y firebase-tools@latest --version
npx -y firebase-tools@latest login
npx -y firebase-tools@latest projects:list
```

For a terminal without a local browser callback, use `npx -y firebase-tools@latest login --no-localhost`. Sign in with the account that can manage the intended project.

Set a shell variable for the commands below:

```sh
export ORBIT_SETUP_PROJECT=YOUR_FIREBASE_PROJECT_ID
```

If you need a project, create one in the [Firebase Console](https://console.firebase.google.com/) or run:

```sh
npx -y firebase-tools@latest projects:create "$ORBIT_SETUP_PROJECT" --display-name "Orbit"
```

The ID must be globally unique. Select it for this checkout:

```sh
npx -y firebase-tools@latest use "$ORBIT_SETUP_PROJECT"
```

**Expected result:** the CLI lists the intended project, and `.firebaserc` points its default project at that ID. Use that same project throughout this guide. Check the project's quotas, region availability and billing requirements for the APIs/models you intend to use; Maps billing is configured separately.

## 2. Register each client app

Register only the clients you will run, or all four for the complete setup. Reuse an existing matching registration instead of creating duplicates:

```sh
npx -y firebase-tools@latest apps:list --project "$ORBIT_SETUP_PROJECT"
```

| Orbit target | Firebase app type | Package or bundle ID |
| --- | --- | --- |
| Web | Web | No native package ID |
| Android | Android | `com.orbit.app` |
| macOS | Apple / iOS registration | `com.orbit.macos` |
| iPhone/iPad | Apple / iOS registration | `com.orbit.ios` |

The Mac and iOS app are separate Firebase registrations even though they share Swift sources. Registering an Apple app does not require downloading the Auth Apple SDK; Orbit uses the Auth REST API on Apple platforms.

To create registrations with the CLI:

```sh
npx -y firebase-tools@latest apps:create WEB "Orbit web" --project "$ORBIT_SETUP_PROJECT"
npx -y firebase-tools@latest apps:create ANDROID "Orbit Android" --package-name com.orbit.app --project "$ORBIT_SETUP_PROJECT"
npx -y firebase-tools@latest apps:create IOS "Orbit macOS" --bundle-id com.orbit.macos --project "$ORBIT_SETUP_PROJECT"
npx -y firebase-tools@latest apps:create IOS "Orbit iOS" --bundle-id com.orbit.ios --project "$ORBIT_SETUP_PROJECT"
```

If web registration offers to create a Firebase Hosting site, choose No for this local setup; Vite does not need a Hosting site.

Copy the **Firebase app ID** returned for each registration into `shared/config/apps.json`. These are the `1:…:web:…`, `1:…:android:…` or `1:…:ios:…` values, not the package ID, project number or API key. A full mapping has this shape:

```json
{
  "projectId": "YOUR_FIREBASE_PROJECT_ID",
  "apps": {
    "web": "YOUR_WEB_FIREBASE_APP_ID",
    "android": "YOUR_ANDROID_FIREBASE_APP_ID",
    "macos": "YOUR_MACOS_FIREBASE_APP_ID",
    "ios": "YOUR_IOS_FIREBASE_APP_ID"
  }
}
```

Replace every app ID you intend to configure. If setting up one platform, pass that platform to the configuration helper in step 5; the helper otherwise attempts every entry in this map. Keep the native application IDs unchanged unless you also update their build configuration, Firebase registrations and signing setup. `ORBIT_IOS_BUNDLE_ID` can override the iOS build ID, but it must still match its Firebase plist.

**Expected result:** `apps:list` and the mapping agree on project, app IDs and native package/bundle IDs.

## 3. Enable Authentication

In the intended Firebase project, open **Authentication → Get started / Sign-in method**. Enable **Email/Password** and save it. Orbit's signup, sign-in, verification and password reset use this provider.

Under Authentication settings:

1. Add the web development hosts you use to **Authorized domains**, including `localhost` and `127.0.0.1` where required. A fresh project may require adding development domains explicitly.
2. Keep the project's hosted email-action handler available. Test the verification and password-reset email templates with an address you can actually read.
3. Add deployed domains if you later serve the web app on a different origin.

The provider declaration is also in `firebase.json`. For a project whose Authentication configuration you manage through this repository, `npx -y firebase-tools@latest deploy --only auth --project "$ORBIT_SETUP_PROJECT"` applies that declaration. Review which project the command targets before running it.

Google sign-in is not required for Orbit identity. Connecting Gmail or another service happens after verification and uses a separate OAuth consent flow. The Auth emulator is optional for tests; ordinary app launches use real Firebase Auth unless explicitly configured otherwise.

**Expected result:** Email/Password is enabled. A real signup later receives an email verification link, and refreshing verification in Orbit opens guided setup.

## 4. Provision AI Logic and App Check

From the repository root:

```sh
npx -y firebase-tools@latest init ailogic --project "$ORBIT_SETUP_PROJECT"
```

Follow the setup for the **Gemini Developer API**, which is the backend selected in Orbit's client code. This provisions AI Logic; SDK configuration files alone do not enable it. Preserve the existing `firebase.json` Authentication/emulator configuration if the CLI offers to update the file. [Firebase AI Logic setup](https://firebase.google.com/docs/ai-logic/get-started)

In Google Cloud's API Library for that same project, ensure the **Firebase App Check API** is enabled. Open Firebase **App Check** and verify the client app registrations. The local builds use registered debug tokens; production attestation has a separate setup in step 8.

Orbit requests limited-use App Check tokens for cloud model calls. That code setting does not by itself prove the Console's replay-protection policy is enforced. Review the Firebase AI Logic API's App Check metrics/settings when configuring enforcement. [App Check and replay protection](https://firebase.google.com/docs/ai-logic/app-check)

Do not put a separately generated Gemini API key in the app or `backend/.env`. Orbit initializes Firebase AI Logic with each app's Firebase SDK configuration.

## 5. Download SDK configuration and register debug tokens

Run the repository helper after updating the project/app mapping:

```sh
python3 scripts/configure-firebase.py
```

For a single client, or a selected set:

```sh
python3 scripts/configure-firebase.py web
python3 scripts/configure-firebase.py android
python3 scripts/configure-firebase.py macos ios
```

The helper reads `shared/config/apps.json`, calls `apps:sdkconfig`, registers one App Check debug token per app/installation and writes local files with restricted permissions. It uses your Firebase CLI login and needs permission to read app configuration and create debug tokens. It prints saved-file status, not the tokens.

| Client | SDK configuration | Development App Check configuration |
| --- | --- | --- |
| Web | `frontends/web/src/lib/firebase-config.json` | `frontends/web/.env.local`, `VITE_FIREBASE_APPCHECK_DEBUG_TOKEN` |
| Android | `frontends/android/app/google-services.json` | `frontends/android/firebase-debug.properties`, `appCheckDebugToken` |
| macOS | `frontends/macos/Support/GoogleService-Info.plist` | `frontends/macos/Support/FirebaseDebug.plist` |
| iOS | `frontends/ios/Support/GoogleService-Info.plist` | `frontends/ios/Support/FirebaseDebug.plist` |

`.firebase/voice-secrets.json` stores the helper's token map and `.firebase/installation-id` identifies this installation. All of these local files are ignored by Git. Re-running the helper reuses saved tokens; it does not automatically replace a token revoked in the Console.

The helper preserves an existing iOS `GoogleService-Info.plist`. When changing that client to another project, back up the plist privately outside the repository and remove the local copy before rerunning the helper, or supply the matching downloaded config. Other generated platform configs are refreshed from the selected app IDs.

**Expected result:** one `SDK config and registered App Check development token saved privately` message per requested platform. In Firebase App Check, the corresponding app has an `Orbit <platform> <installation>` debug-token entry. Do not paste token values into issues or screenshots.

## 6. Match the backend project and model configuration

Create `backend/.env` as described in [backend setup](running.md#shared-backend). Set:

```dotenv
ORBIT_FIREBASE_PROJECT_ID=YOUR_FIREBASE_PROJECT_ID
```

This must match `shared/config/apps.json` and all generated SDK configs. The backend validates Firebase token audience/issuer against it. A mismatch can leave Live working while reminders and other backend requests fail authentication.

Model choices are shared configuration:

| File | Field | Configured value |
| --- | --- | --- |
| `shared/config/voice.json` | `model` | `gemini-3.1-flash-live-preview` |
| `shared/config/voice.json` | `voice` | `Puck` |
| `shared/config/voice.json` | `promptModel` | `gemini-3.8-flash-tts` |
| `shared/config/hybrid-tasks.json` | Cloud task models | `gemini-3.5-flash-lite`; learning takes its job model |
| `shared/config/memory-tool.json` | `extraction.model` | `gemini-3.5-flash-lite` |

Confirm access to the configured models using [Firebase's supported-model reference](https://firebase.google.com/docs/ai-logic/models). A Live request needs a Live-compatible model, fixed-prompt speech needs a TTS model, and structured learning needs a model supporting the configured JSON output. If changing a name, use the appropriate field and capability; rebuild native apps and restart Live sessions to load shared configuration. Firebase Remote Config is not used by Orbit.

## 7. Verify from the app

Return to [Run Orbit](running.md), start the backend and one client, then:

1. Create an Orbit account with an accessible email address and verify it.
2. Finish or defer guided setup.
3. Type `What is 7 times 8?`. Expect a spoken reply and caption while the microphone stays off. This checks the client config, App Check and Live model together.
4. Start the microphone explicitly, grant permission and ask another question. End the conversation afterward. This additionally checks capture and output on that device.
5. Ask `Remind me to stretch in ten minutes`. Expect a saved/synced reminder. If Live works but this fails, investigate the backend address, project ID, account verification and server logs.

A successful SDK build does not verify real credentials. A working system-voice greeting does not establish that cloud prompt TTS succeeded, because it has a fallback. Provider integrations are verified separately in their guides.

## 8. Production provider configuration

Local debug tokens authorize development clients and are not distribution credentials. A public build needs the real platform provider and registration:

| Platform | Provider selected by Orbit | Additional setup |
| --- | --- | --- |
| Web | reCAPTCHA Enterprise | Register the web app/site/domains; build with `VITE_FIREBASE_RECAPTCHA_ENTERPRISE_SITE_KEY`. The development token is not included in production builds |
| Android | Play Integrity | Register the production app/signing identity, configure Play Integrity/App Check and release signing; release builds require HTTPS backend traffic |
| Apple | App Attest | Configure the app identity, developer team, entitlements and App Check provider for the signed target; validate on real devices |

Keep Firebase Auth authorized domains, backend HTTPS routing and OAuth callbacks consistent with the deployed installation. Production signing/provider acceptance is not included in the local launchers.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Helper reports permission denied | CLI account, project ID and app IDs; access to app configuration and App Check token creation |
| `SERVICE_DISABLED` | AI Logic provisioning and Firebase App Check API in the selected project |
| Invalid/rejected debug token | Correct app registration and local token; a revoked token needs replacement in both Console and the helper's private token map |
| Signup provider disabled | Enable Email/Password in this exact project |
| No verification email | Address, spam folder, email templates and send limits; use resend, then refresh verification in Orbit |
| Verification remains pending | Open the most recent valid email action, return to Orbit and use its verification refresh control |
| Live model not found/unavailable | Model name, Gemini Developer API selection, project access and quotas; restart the session after editing config |
| Live works but backend returns 401/403 | Matching backend Firebase project, current token and verified email; restart the backend after changing `.env` |
| iOS config still points at another project | Existing iOS plist is preserved by the helper; replace it with the intended app's config |
| Web production build cannot start AI | Supply the production reCAPTCHA Enterprise site key/provider; a debug token is development-only |

For token replacement, stop the affected client, register a replacement for the correct Firebase app, update the corresponding private helper-map entry, and rerun the helper for that platform. Do not rotate encryption keys or delete application data to fix an App Check token problem.
