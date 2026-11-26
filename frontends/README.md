# Orbit clients

Orbit has four client targets sharing one [backend](../backend/README.md), one Firebase project and the contracts in [`shared/`](../shared/). macOS and iOS compile the same Swift sources with platform-specific adapters.

| Client | Technology | Guide |
| --- | --- | --- |
| Web | React 19, TypeScript, Vite | [Web](web/README.md) |
| Android | Kotlin, Jetpack Compose | [Android](android/README.md) |
| macOS | Swift 6, SwiftUI, Swift Package Manager | [macOS](macos/README.md) |
| iPhone and iPad | SwiftUI, XcodeGen | [iOS](../docs/platforms/ios/README.md) |

## Shared contracts

- **Configuration** in `shared/config/`: tool names, instructions, enums, limits, models and service addresses. Web imports it, Android embeds it in `BuildConfig`, and Apple scripts copy it into app bundles.
- **Tool schemas** in web `firebase.ts`, Android `VoiceViewModel.kt` and the Swift tool files. `python3 scripts/check-tool-parity.py` compares these three declaration sets; iOS uses shared Swift.
- **Fixtures** in `shared/fixtures/`: backend-route contracts and shared routing, layout, controls and privacy vectors, replayed by the applicable web, Kotlin and Swift checks.
- **Approvals** come from the user's own card, speech transcript or typed input under the [confirmation rules](../docs/features/confirmations.md). The model prepares actions.
- **Inference** follows [hybrid rules](../.kiro/steering/hybrid-inference.md): cloud Live, eligible local short tasks, local-only screen. iOS screen awareness is unavailable.

See [Kiro and Firebase AI Logic usage](../docs/implementation.md). Run `python3 scripts/regression.py` from the root for affected suites; include `ios` when shared Apple code changes.
