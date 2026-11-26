# Orbit iOS client

The iPhone/iPad target compiles the shared SwiftUI sources in [`../macos/Orbit/`](../macos/Orbit/) using [`project.yml`](project.yml).

Start with [Firebase project setup](../../docs/getting-started/firebase.md) and [the complete installation guide](../../docs/getting-started/running.md#iphone-and-ipad). See the [iOS guide](../../docs/platforms/ios/README.md) for Xcode, Firebase, signing, simulator/device commands, inference and outstanding physical-device acceptance. Run `./scripts/run-ios.sh` from the root, or `--build-only` to compile without installing or launching.

Live conversation uses Firebase AI Logic. Short tasks use Apple Foundation Models on eligible iOS 26+ devices, with user-controlled Firebase cloud fallback. Screen awareness and Hey Orbit are unavailable. Locked-screen conversation and the Talk to Orbit App Shortcut remain pending; voice stops when the app backgrounds.
