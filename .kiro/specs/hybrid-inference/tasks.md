# Implementation plan: Prefer-on-device inference for cloud-allowed tasks

Status: Implemented on web, Android, macOS and iOS; real Nano, quality and physical-device acceptance remains open. See [feature guide](../../../docs/features/hybrid-inference.md).

Ordering rule: every task depends only on earlier tasks. Shared config and guards first, then slice 1 end to end on web, then macOS and Android, then slices 2 to 4.

Implementation decisions D1–D7 are recorded in design §12:
- Android uses ready AICore Nano with permitted cloud fallback/refusal;
- fallback is on by default;
- invalid local learning output permits one cloud retry when fallback is enabled;
- Apple JSON tasks use guided generation;
- over-budget learning jobs use the cloud only when fallback is enabled;
- broader learning-quality acceptance remains pending;
- offline capture shows a draft card with Save.

## Phase 0: Measurements and contracts

- [ ] 1. Local-model measurements and quality acceptance (partially recorded)
  - **Recorded:** guided Apple memory JSON succeeded on synthetic input, with a usable card summary. Real Chrome Nano and the length/quality sweep remain pending; the pinned Apple SDK has no hybrid wrapper used by Orbit.
  - On desktop Chrome with Nano, and on this Mac with Apple's model, run the memory learning instruction and schema on 10 synthetic conversations of increasing length.
  - Record per model: the largest input that succeeds, latency, whether JSON comes back valid, and the facts found versus the cloud model.
  - Confirm the web SDK reports `inferenceSource` for `PREFER_ON_DEVICE` with a `responseConstraint`, and what it does when the Prompt API rejects an input as too long.
  - Confirm `firebase-ios-sdk` 13.2.0 has no hybrid model API, and check whether a newer release adds one.
  - **Stop and report** if local JSON output is unusable on either platform.
  - _Requirements: 1.1, 1.2, 1.6_

- [x] 2. Shared configuration and fixtures
  - `shared/config/hybrid-tasks.json`: the six tasks from design §4.2, with budgets from task 1, instructions, schemas and limits.
  - `shared/fixtures/hybrid-routing.json`: routing vectors (platform, local model state, input length, fallback setting, task) → route.
  - Add every task to the cloud-allowed table in `.kiro/steering/hybrid-inference.md`, and the offline-capture exception to its unavailable-model section.
  - _Requirements: 1.4, 5.6, 7.3_

- [x] 3. Privacy guards
  - `scripts/check-screen-boundary.py`: fail if a screen module imports the hybrid runner, or if any inference mode other than `ONLY_ON_DEVICE` appears in screen code. Add the leaks to the rule self-test.
  - Extend `test:screen-canary` so a card summary token never reaches the Live session or memory upload.
  - _Requirements: 7.1, 7.2, 4.2_

## Phase 1: Slice 1 on web (first end to end)

- [x] 4. Web hybrid runner: `frontends/web/src/lib/hybrid-task.ts`
  - Routing from design §4.1, `PREFER_ON_DEVICE` with `inCloudParams` and `onDeviceParams.promptOptions.responseConstraint`, `ONLY_IN_CLOUD` for cloud routes, validation, one cloud retry, and `{value, source, model, durationMs}`.
  - The "Use the cloud when this device can't run it" setting in Settings → Privacy, stored per device.
  - `scripts/check-hybrid.mjs` (`test:hybrid`): real Firebase SDK with a fake Prompt API and fake cloud transport; routing fixture replay; H1–H5.
  - _Requirements: 1.1–1.7, 2.1, 2.3, 8.2_

- [x] 5. Memory learning through the runner (web and backend)
  - `memory-extract.ts` calls the runner with `memory_learning`.
  - Backend: optional `inference: {source, model}` on `POST /api/memory/learned`; `source_inference` column (idempotent `ALTER TABLE`); returned as `source.inference`.
  - Backend tests: stored and returned, absent is fine, and a property test that every learned-fact check gives the same result for both sources (H6).
  - Regenerate `shared/fixtures/memory-contract.json` and update the three memory replays.
  - Settings → Memory labels; the memory disclosure and notice text.
  - _Requirements: 2.2, 2.4, 3.1–3.5_

- [ ] 6. Quality evaluation (D6)
  - Evaluate 20 synthetic conversations against expected user facts using local and cloud learning, scored by server-accepted facts.
  - Record the results and remaining quality risks for acceptance.
  - _Requirements: 3.4_

- [ ] 7. Checkpoint: slice 1 on web
  - In desktop Chrome with Nano: a short conversation learns locally (H1), a long one goes to the cloud (H2), and fallback off with Nano disabled sends nothing (H4).
  - `python3 scripts/regression.py --all` and `--privacy` pass.

## Phase 2: Native hybrid runners

- [x] 8. macOS runner: `Features/Hybrid/HybridTask.swift`
  - Apple Foundation Models with a fresh session and guided JSON generation; Firebase cloud fallback; source from the executed branch.
  - `MemoryStore.swift` uses it. Settings toggle and labels.
  - `scripts/check-hybrid.swift`: routing fixture replay; plus a real run of `memory_learning` on Apple's model with a synthetic conversation, recorded as a real check in the `macos` regression suite.
  - _Requirements: 1.1–1.7, 2.1–2.3, 3.1, 8.1, 8.2_

- [x] 9. Android runner: `HybridTask.kt` (card actions in `HybridUi.kt`)
  - Nano when AICore reports ready and input fits; otherwise permitted cloud/refusal. Offline reminder capture is refused. `HybridTaskTest.kt` replays routing and source/mode decisions.
  - `HybridTaskTest.kt`: routing fixture replay (H12).
  - Run `./gradlew testDebugUnitTest assembleDebug`.
  - _Requirements: 8.1–8.3_

## Phase 3: Card and title tasks

- [x] 10. Card summaries and draft rewrites (all clients)
  - Summarize on `mail_thread` and `chat_messages`; Shorter and Friendlier on `email_review` and `chat_review`, which prepare a new review and cancel the old one as a user action.
  - Contract checks: the model can't trigger either action; the rewrite needs Approve (H7, H8).
  - _Requirements: 4.1–4.5_

- [x] 11. Offline reminder capture (web, macOS and iOS)
  - Keyword check, local-only runner call, `DeviceTime` validation, draft card with Save, outbox create with a new operation ID, "will sync" message.
  - Checks: H9–H11, and nothing is sent anywhere without a local model.
  - _Requirements: 5.1–5.5_

- [x] 12. Short titles (all clients)
  - Continue-card summary with the default text as fallback; workflow draft name and description, editable before Save.
  - _Requirements: 6.1, 6.2_

## Phase 4: Docs and acceptance

- [x] 13. Documentation
  - Add `docs/features/hybrid-inference.md`: which tasks run where, the setting, source labels, limits, and the deployed-web origin trial caveat.
  - Update `docs/features/memory.md`, `docs/integrations/google-workspace.md`, `docs/features/reminders.md` and `docs/features/workflows.md` for their implemented behavior.
  - Update `.kiro/steering/product.md`.

- [ ] 14. Manual acceptance
  - Edge cases H1–H13 on desktop Chrome, this Mac and the Android phone.
  - Disconnect the network on the Mac and capture a reminder; reconnect and confirm it syncs once.
  - Full regression: `python3 scripts/regression.py --all --real` and `--privacy`.

## Test plan summary

| Layer | Tool | What it proves |
| --- | --- | --- |
| Routing | `hybrid-routing.json` replayed by `test:hybrid`, `check-hybrid.swift`, `HybridTaskTest.kt` | All clients pick the same route for the same conditions |
| Web adapter | Real Firebase SDK, fake Prompt API and cloud (task 4) | Local when possible, cloud when not, nothing sent when fallback is off, source from `inferenceSource` |
| Apple model | Real Foundation Models run (task 8) | Memory learning works on this Mac's model |
| Server checks | Backend property test (task 5) | Learned facts are judged identically whatever model produced them |
| Quality | Fixture comparison (task 6) | Whether local learning is good enough to ship |
| Privacy | Screen boundary rules and canary (task 3) | Screen code can't use the runner or a fallback mode; summaries don't reach the Live session |
| End to end | Manual (tasks 7, 14) | Real Nano, real Apple model, real cloud fallback, offline capture and sync |

## Phase iOS: the iOS client (Requirement 9)

- [x] 15. Platform shim and shared entry point
  - `Design/Platform.swift`; shared views call it instead of `NSWorkspace`, `NSPasteboard` and `NSCursor`. `OrbitWorkspace` is the screen both apps show. macOS-only files sit behind `#if os(macOS)`.
  - _Requirements: 9.1, 9.2_
- [x] 16. iOS target and scripts
  - `frontends/ios/project.yml` (Info.plist: microphone, speech, notifications, location and local-network text; `LSApplicationQueriesSchemes: googlechromes, googlechrome`; `UIBackgroundModes: audio`; ATS local networking), `.gitignore` entries, `scripts/run-ios.sh`, `scripts/apple-resources.sh`, `scripts/check-ios-compile.sh`.
  - _Requirements: 9.10, 9.11_
- [x] 17. App entry, audio and App Check
  - `iOS/OrbitiOSApp.swift`, `iOS/OrbitAudioSession.swift` with interruption and route handling, App Check provider selection.
  - _Requirements: 9.3, 9.4_
- [x] 18. Local-only paths
  - On-device dictation, `iOS/ScreenAwarenessIOS.swift` refusal (typed screen requests show the reason, fixed 24 Nov), Foundation Models hybrid tasks, device wording through `Platform.deviceNoun`.
  - _Requirements: 9.5, 9.6, 9.8, 9.9_
- [x] 19. Firebase registration and a real typed Live check
  - Registered `com.orbit.ios`, added the plist and debug token (`configure-firebase.py ios`), and ran a typed conversation in the simulator.
  - _Requirements: 9.3_
- [x] 20. Regression
  - The `ios` suite in `regression.py` (Catalyst compile, simulator build when Xcode is present).
  - _Requirements: 9.11_
- [ ] 21. Background conversation with the screen locked (D-iOS3)
  - Keep a live session running in the background while it's active, stop it when the session ends, and show the state in the Dynamic Island or lock screen.
  - _Requirements: 9.4_
- [ ] 22. App Shortcut "Talk to Orbit" (D-iOS5)
  - An `AppShortcutsProvider` that opens Orbit and starts a conversation.
  - _Requirements: 9.7_
- [ ] 23. Simulator smoke check
  - `run-ios.sh --check`: boot, install, launch, and read the rendered account screen and stage, run by the `ios` suite.
  - _Requirements: 9.11_
- [ ] 24. Manual acceptance on a physical iPhone and an iPad
  - Spoken input, audio routes and interruptions, Bluetooth, notification actions from a cold launch, App Attest, and the iPad stage in Split View.
  - _Requirements: 9.3, 9.4_

## Android Gemini Nano (design §14)

- [x] 25. `GeminiNano.kt` (status, download, warm-up), `NanoVision.kt` (screen, `ONLY_ON_DEVICE`, source check, FastVLM fallback), `HybridTask` local branch, Settings row, routing vectors, boundary check, docs.
- [ ] 26. Run screen awareness and a card summary on a phone Google lists for Gemini Nano, and confirm the S23 FE still uses FastVLM and the cloud.

