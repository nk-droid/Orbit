# Orbit clients

Three native implementations of the same assistant. They share one [backend](../backend/README.md), one Firebase project and the contracts in `../shared/`.

| Client | Technology | README |
| --- | --- | --- |
| Web | React 19, TypeScript, Vite | [web/README.md](web/README.md) |
| Android | Kotlin, Jetpack Compose | [android/README.md](android/README.md) |
| macOS | Swift 6, SwiftUI | [macos/README.md](macos/README.md) |

## What they share

- **Tool definitions and settings** in `../shared/config/`: tool names, descriptions, instructions, enums, limits, the voice model and service addresses. Web imports them, Android bakes them into `BuildConfig`, macOS copies them into the app bundle.
- **Tool parameter schemas**, hand-written in each client (`web/src/lib/firebase.ts`, `VoiceViewModel.kt`, the Swift tool files). They must match field for field; `python3 scripts/check-tool-parity.py` and the `tool-contract-parity` hook check that.
- **Contract fixtures** in `../shared/fixtures/`, recorded from the real backend routes and replayed by every client's tests.
- **Rules:** the model can only prepare actions, approvals happen on cards, mutating requests carry an `operationId`, and screen data stays on the device. See [cross-platform contracts](../.kiro/steering/cross-platform-contracts.md) and [hybrid inference](../.kiro/steering/hybrid-inference.md).

A feature exists once per client with matching names, for example `reminders.ts`, `RemindersViewModel.kt` and `ReminderStore.swift`. Change all three together, or document the platform gap in the feature's doc.

Run `python3 scripts/regression.py` from the repository root to test every client your change affects.
