# Orbit on iPhone and iPad

Spec: the iOS client is Requirement 9 of `.kiro/specs/hybrid-inference/`; iOS behaviour for each feature is in that feature's spec (card-layout, card-controls, cross-device-memory, cross-device-task-continuation, browser-automation, google-workspace-and-maps, notion-integration, github-integration, saved-workflows, rich-text, parallel-tools). Status: builds with Xcode and runs in the iOS Simulator (tested 24 Nov 2026); not yet run on a physical iPhone or iPad.

## How it's built

iOS and macOS share one Swift codebase, `frontends/macos/Orbit/`:
- macOS-only code (window and menus, Chrome profile launching, screen capture) is behind `#if os(macOS)`.
- iOS-only code lives in `frontends/macos/Orbit/iOS/` behind `#if os(iOS)`:
  - the app entry;
  - the iOS Chrome hand-off;
  - the screen-awareness refusal;
  - the audio session.
- iPhone and iPad use the same stage layout as the Mac and Android (`OrbitWorkspace.regularLayout` with the shared card-layout engine): the orb centered with its state and hint, docked at the top once cards need the room.
- Shared code calls `Design/Platform.swift` for the few differences: opening links, copying, the device name, haptics and confirmations.

The workspace wiring (`App/OrbitWorkspace.swift`) is the same on both platforms, so the tool declarations, stores and contract replays are the same code. `scripts/check-tool-parity.py` and the Swift checks therefore cover iOS too.

The Xcode project is generated from `frontends/ios/project.yml` by XcodeGen and isn't committed. `scripts/run-ios.sh` does the following:
1. Stages the same bundle resources as the Mac app (`scripts/apple-resources.sh`), plus the iOS Firebase files and the app icon.
2. Generates the project.
3. Builds the app.
4. Installs and launches it.

## Set up

1. **Xcode 26 or later** from the App Store, with the iOS platform and simulator: Xcode → Settings → Components. Then run:
   ```sh
   sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
   sudo xcodebuild -license accept
   brew install xcodegen
   ```
2. **Firebase iOS app.** In project `my-first-firebase-projec-901d0`, add an Apple app with bundle ID `com.orbit.ios`. Download its `GoogleService-Info.plist` to `frontends/ios/Support/GoogleService-Info.plist`; this file is gitignored.
3. **App Check debug token** for the simulator and debug builds. Run `python3 scripts/configure-firebase.py ios` (Firebase CLI signed in). It registers a debug token for the iOS app without displaying it and saves it to `frontends/ios/Support/FirebaseDebug.plist` (gitignored). It keeps an existing `GoogleService-Info.plist` and downloads one only if it's missing. Debug builds refuse to start Firebase without this file.
4. **A real iPhone** also needs:
   - your Apple developer team (`ORBIT_IOS_TEAM`);
   - Developer Mode on the phone;
   - the backend reachable from the phone: run it on `0.0.0.0` and set `ORBIT_IOS_BACKEND=http://<Mac LAN IP>:8000/api`.

## Run

```sh
./scripts/run-backend.sh                    # in its own terminal
./scripts/run-ios.sh                        # iOS Simulator (booted one, else the first iPhone)
./scripts/run-ios.sh --build-only           # build only
ORBIT_IOS_TEAM=ABCDE12345 ORBIT_IOS_BACKEND=http://192.168.1.20:8000/api ./scripts/run-ios.sh --device
./scripts/check-ios-compile.sh              # Command Line Tools only: compile the iOS code for UIKit (Mac Catalyst)
```

`python3 scripts/regression.py --suite ios` runs the Catalyst compile, and the Simulator build when Xcode, XcodeGen and the Firebase plist are present. Otherwise it skips the build and says why.

## What's different on iOS

| Feature | iOS |
| --- | --- |
| Account, prompts, on-device dictation, setup, live voice and typing, reminders (with Done and Snooze on notifications), memory, device commands, tasks, workflows, cards, rich text, approval groups, Google, Maps, Notion, GitHub, Orbit browser | Same as the other clients |
| Hybrid tasks and offline reminder capture | Apple Foundation Models on iOS 26 with Apple Intelligence. The per-device cloud setting applies, as on macOS |
| Layout | iPhone: the orb is docked at the top, cards stack in a column, the composer sits above the keyboard, and panels are sheets. iPad: the same stage as the Mac. Touch targets are 44 pt |
| Live conversation with the screen locked | Audio continues while a conversation is running (`UIBackgroundModes: audio`, D3). In this first version, voice still stops when the app moves to the background; enabling the locked-screen path needs a device test |
| `open_chrome` | Opens a page in Chrome (`googlechromes://`) when Chrome is installed. Profiles, Guest, windows and tabs are refused with the reason, as on Android |
| Screen awareness | Not available (D4). The tool refuses and says to use the Mac, web or Android. It never falls back to the cloud |
| "Hey Orbit" | Not available: iOS doesn't allow an always-listening microphone |
| Opening links and OAuth | Safari, through `UIApplication.open` |

## Not verified yet

- An Xcode build against the real iOS SDK. Catalyst can accept a few APIs that iPhone doesn't have.
- Running on the simulator or a device: audio routes and interruptions, the Bluetooth hands-free profile, notification actions on a cold launch, the phone layout on real screen sizes, and App Attest on a device.
- A typed Live round trip with the iOS Firebase app registered.
