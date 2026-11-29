# Orbit on iPhone and iPad

1. [Documentation index](../../README.md)

The iOS target builds with Xcode and has iOS Simulator runtime evidence. Physical iPhone/iPad acceptance remains pending. Its requirements and tasks are in [the hybrid-inference spec](../../../.kiro/specs/hybrid-inference/).

## Shared Apple implementation

macOS and iOS compile [`frontends/macos/Orbit/`](../../../frontends/macos/Orbit/). Stores, tool declarations, card models, approvals, Live sessions and contract checks use shared Swift code. `Design/Platform.swift` supplies URL opening, copying, device wording and other platform adapters. Mac-specific capture, Chrome automation and window/menu code use `#if os(macOS)`; `Orbit/iOS/` contains the iOS entry, audio session, Chrome handoff and screen refusal.

`App/OrbitWorkspace.swift` uses the common card stage on iPhone, iPad and Mac. Narrow stages dock the orb when cards are present and adapt the composer to the keyboard and safe areas. iOS panels use sheets; card controls have 44-point hit areas.

[`frontends/ios/project.yml`](../../../frontends/ios/project.yml) defines the XcodeGen target; the generated `.xcodeproj` is ignored. `scripts/run-ios.sh` stages shared resources with `scripts/apple-resources.sh`, generates the project, builds, and optionally installs/launches it.

## Set up

For your own Firebase project, follow [the full Firebase setup](../../getting-started/firebase.md) before running the iOS helper. The [complete setup guide](../../getting-started/running.md#iphone-and-ipad) covers dependencies, backend encryption/networking and first launch; [Using Orbit](../../getting-started/using-orbit.md) covers behavior after signing in.

1. Install Xcode 26.2+ with an iOS Simulator runtime and select its developer directory:

   ```sh
   sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
   sudo xcodebuild -license accept
   brew install xcodegen
   ```

2. Configure the registered `com.orbit.ios` Firebase app using `python3 scripts/configure-firebase.py ios` from the root while signed in to Firebase CLI. The helper downloads `frontends/ios/Support/GoogleService-Info.plist` if missing and writes the registered App Check debug token to `FirebaseDebug.plist`. Both are private ignored files; debug builds require the debug configuration.
3. Start `./scripts/run-backend.sh`. The Simulator uses `http://127.0.0.1:8000/api`. A physical device needs a reachable backend address set with `ORBIT_IOS_BACKEND`, Developer Mode and an Apple signing team in `ORBIT_IOS_TEAM`.

## Run

```sh
./scripts/run-ios.sh
./scripts/run-ios.sh --build-only
ORBIT_IOS_TEAM=ABCDE12345 ORBIT_IOS_BACKEND=http://192.168.1.20:8000/api ./scripts/run-ios.sh --device
./scripts/check-ios-compile.sh
python3 scripts/regression.py --suite ios
```

`--device` builds for a physical device. The compile check uses a Mac Catalyst target with the command-line tools; it checks shared UIKit code but does not prove iPhone-only APIs. The regression suite also builds for the Simulator when Xcode, XcodeGen and Firebase configuration are present, and reports skips when prerequisites are missing.

## Features and limits

| Feature | iOS behavior |
| --- | --- |
| Account and setup | Firebase Auth REST identity, verified email, keychain session, fixed cloud TTS prompts with system fallback, optional on-device name/email dictation. Passwords are typed |
| Voice and typing | Firebase AI Logic Live; `AVAudioSession` play-and-record/voice-chat setup. Typing does not enable the microphone |
| Backgrounding and lock | Voice stops when the app backgrounds. Declaring `UIBackgroundModes: audio` does not implement locked-screen continuation |
| Reminders | Shared backend/outbox and local notifications, with Done and Snooze actions |
| Memory, tasks, device commands, workflows, cards and integrations | Shared Swift stores and contracts; the same account and review rules apply |
| Short tasks | Apple Foundation Models on eligible iOS 26+ devices, with user-controlled Firebase cloud fallback; local-only offline reminder capture |
| Chrome | Opens a URL through Chrome's iOS scheme when installed; refuses named profiles, Guest and window/tab control |
| Screen awareness | Unavailable; requests return an explicit explanation, with no cloud fallback |
| Hey Orbit | Unavailable; Android supplies the wake-word implementation |
| OAuth and external links | Open through `UIApplication` in the system browser |

## Verification and remaining acceptance

The [29 November 2026 regression run](../../implementation.md#verification-limits) included successful Catalyst compilation and an iOS Simulator build. Shared Swift logic is covered by standalone contract checks and tool parity.

Manual records from 24–25 November describe simulator sign-in restore, typed Live input, reminder notifications, charts/checklists, card controls, the Orbit browser, memory, device commands to the Mac, integration panels, microphone permission and an approved Gmail send with undo. These checks do not validate physical-device microphone quality or App Attest.

Pending: physical iPhone/iPad spoken input, Bluetooth/audio route changes and interruptions, cold-launch notification actions, App Attest, iPad Split View, an automated simulator UI smoke check, locked-screen conversation and a Talk to Orbit App Shortcut. Screen awareness has no iOS capture implementation.

See [Firebase AI Logic usage](../../implementation.md#firebase-ai-logic) and [running](../../getting-started/running.md) for shared setup and inference boundaries.
