# Orbit macOS client

Orbit as a native Mac app, sharing Swift sources with [iOS](../../docs/platforms/ios/README.md): Swift 6 and SwiftUI, built with Swift Package Manager, using `firebase-ios-sdk` 13.2.0 (FirebaseAILogic and FirebaseAppCheck). Voice and typed chat connect straight to Gemini Live through Firebase AI Logic; account data goes through the [backend](../../backend/README.md).

Mac-only features: native Chrome launch with profiles, Guest, tabs and windows; opening pages sent from your other devices after a tap; and on-device screen awareness with Vision OCR plus Apple Foundation Models.

For a fresh checkout, follow [Firebase setup](../../docs/getting-started/firebase.md), [backend configuration](../../docs/getting-started/running.md#shared-backend) and [Mac launch/signing](../../docs/getting-started/running.md#native-macos). See [Using Orbit](../../docs/getting-started/using-orbit.md) for first-use checks.

## Requirements

- To run: macOS 14 or later. To build: Swift 6 with the macOS 26 SDK or later (Xcode 26+ or its Command Line Tools), because the sources import Foundation Models. Check with `xcrun --sdk macosx --show-sdk-version`. The full Xcode app is optional.
- Screen awareness needs macOS 26 with Apple Intelligence turned on.
- Local Firebase configuration (see below)

## Build and run

From the repository root:

```sh
./scripts/run-macos.sh               # build, bundle, sign and open frontends/macos/dist/Orbit.app
./scripts/run-macos.sh --build-only  # build and bundle without opening
```

The script builds the debug binary, copies `shared/config/*.json`, the theme, fonts and icon into the app bundle, signs it and opens it. Rebuild after changing anything in `shared/config/`. The app reaches the backend at `http://127.0.0.1:8000/api`; start it with `./scripts/run-backend.sh`.

Developer checks such as `--check-voice`, `--check-typed` and `--check-audio` are described in [Native macOS](../../docs/getting-started/running.md#native-macos).

### Signing and permissions

By default the app is signed ad hoc, so each build has a new signature and macOS asks again for Screen Recording, Microphone and keychain access. To keep permissions across builds, create a self-signed code-signing certificate named `Orbit Local Signing` (the script uses it automatically) or set `ORBIT_SIGN_IDENTITY`. Steps: [Mac permissions after a rebuild](../../docs/getting-started/running.md#mac-permissions-after-a-rebuild).

Sign-in uses the Firebase Auth REST API (`AccountStore.swift`) instead of the Auth SDK, which would need Keychain Sharing on ad hoc builds.

## Firebase configuration

These files are ignored and must never be committed:

- `Support/GoogleService-Info.plist`: the Mac app's Firebase config;
- `Support/FirebaseDebug.plist`: the registered App Check debug token.

On a new checkout, `python3 scripts/configure-firebase.py` from the repository root writes both. See [Firebase setup](../../docs/getting-started/running.md#firebase-setup). The release App Check provider is App Attest, which needs proper signing and isn't verified.

## Layout

```
Orbit/App/          OrbitApp.swift (entry, window, URL handoff, debug --check-* handlers), Settings
Orbit/Design/       Shared Apple platform adapters, glass theme and presence views
Orbit/iOS/          iPhone/iPad entry, audio, Chrome handoff and screen-unavailable adapter
Orbit/Features/     One folder per feature: Account, Browser, Cards, Devices, Google, Memory,
                    Reminders, Screen, Tasks, Voice, Workflows, Workspace
                      *Model.swift   pure rules, compiled alone by the Swift check scripts
                      *Store.swift   state, network and tool declarations
                      *View.swift    SwiftUI
Support/Info.plist  App metadata and privacy usage strings
```

Tool parameter schemas are hand-written in the Swift tool files (for example `BrowseTool` in `Features/Browser/BrowserSessionStore.swift`) and must match web and Android; `python3 scripts/check-tool-parity.py` checks that. Use `ObservableObject` with `@StateObject` for view state; the `@State` macro plugin isn't available in this command-line build.

## Checks

```sh
cd frontends/macos && swift build --configuration debug
```

Short tasks prefer Apple Foundation Models on macOS 26+ and use Firebase AI Logic cloud fallback only when the per-device setting permits it. The same hybrid runner supplies iOS 26+; screen capture remains Mac-only.

There is no XCTest target. Feature logic is checked by standalone scripts compiled with the model file they test, for example:

```sh
mkdir -p .cache
swiftc -parse-as-library frontends/macos/Orbit/Features/Core/OrbitSafety.swift frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift scripts/check-browser-session.swift -o .cache/check-browser-session
.cache/check-browser-session
```

`python3 scripts/regression.py --suite macos` builds the app and runs the standalone Swift checks, including `check-hybrid-local` on the real Apple model when available. `--privacy` runs the screen boundary and local Vision/model check. The `ios` suite compiles shared Apple code for Catalyst and builds the Simulator target when prerequisites are present. The app UI, ScreenCaptureKit capture and TCC permissions are tested by hand.

See [Native macOS](../../docs/getting-started/running.md#native-macos) and the [documentation index](../../docs/README.md).
