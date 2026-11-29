# Implementation plan: interacting with Orbit cards

Status: Implemented across all clients; interactive accessibility acceptance remains in tasks.md. See [feature guide](../../../docs/features/task-cards.md).

Each task depends only on earlier tasks. The implementation decisions are D1–D6 in `design.md` §10. Run `python3 scripts/regression.py` after each task; the hooks also run it on save and at the end of each agent run.

## Phase 1: Shared model

- [x] 1. Deck fixture and tool definition
  - Write `shared/fixtures/card-deck.json` with at least 25 operation sequences and the expected state after each step. Cover: attention protection without auto-closing, the hard cap, maximize ↔ minimize, close and undo (including expiry and re-projection), close-all with attention cards, model-close refusal, model undo scope, and stale IDs.
  - Add `manage_cards` (name, description, instruction, actions, limits `hardMax: 16`, `undoSeconds: 8`) to `shared/config/card-tool.json`.
  - _Requirements: 4.2–4.4, 5.1, 7.1, 7.3_

- [x] 2. Web deck model (`frontends/web/src/lib/card-deck.ts`)
  - A pure state machine from design §6. `TaskCardStore` delegates view, close, Undo and generated-card guard to it.
  - Replay the fixture and add the seeded property in `scripts/check-cards.mjs`.
  - _Requirements: 1.1, 2.1–2.3, 4.2–4.4, 7.1, 7.2_

- [x] 3. Android deck model (`CardDeck.kt`)
  - `TaskCardStore.kt` delegates to it. Add `CardDeckTest.kt` (fixture replay plus the seeded property) and the `orbit.cardDeck` test property in `build.gradle.kts`.
  - _Requirements: 7.1, 7.2_

- [x] 4. macOS deck model (`Features/Cards/CardDeck.swift`)
  - `TaskCardStore.swift` delegates to it. Add `scripts/check-card-deck.swift` and its `SWIFT_CHECKS` entry in `scripts/regression.py`.
  - _Requirements: 7.1, 7.2_

## Phase 2: Attention flags

- [x] 5. Compute needs-attention from trusted state on each platform
  - Inputs: workspace actions, browser session pending actions, workflow drafts and runs, reminder conflicts, and unsubmitted Chrome hand-offs.
  - Feed the flag into the deck model through `update`.
  - Tests use states from the existing contract fixtures (`browser-automation-contract.json`, `workflow-contract.json`).
  - _Requirements: 4.1_

## Phase 3: User controls

- [x] 6. Web UI
  - Add Maximize and Restore size buttons to the header in `TaskCards.tsx`.
  - Add the maximize layer with the "+N cards" note, focus trap, Esc and focus return.
  - Add the undo toast as a live region.
  - Add a menu to the shelf chips (Maximize, Close) and the shelf count with attention badge.
  - Add Minimize all, Restore all and Close all to the `App.tsx` menu, with the shared labels.
  - Make card content adapt when maximized: chart height and table, browser screenshot, workflow steps.
  - Extend the DOM checks in `check-cards.mjs`.
  - _Requirements: 1.2–1.6, 2.1–2.2, 3.1–3.3, 6.1, 6.3, 6.4_

- [x] 7. Android UI
  - Same controls in `TaskCards.kt`, with a full-screen maximized view below the top bar and back-gesture handling.
  - TalkBack custom actions, a snackbar with Undo, and menu items in `MainActivity.kt`.
  - _Requirements: 1.2–1.6, 2.1–2.2, 3.1–3.3, 6.1–6.4_

- [x] 8. macOS UI
  - Same controls in `TaskCardsView.swift`, a maximized view in the card area, and Esc.
  - A **Cards** menu (Minimize, Maximize and Close Card; Minimize All, Restore All, Close All) in `OrbitApp.swift`.
  - VoiceOver actions and the undo toast.
  - _Requirements: 1.2–1.6, 2.1–2.2, 3.1–3.3, 6.1–6.4_

## Phase 4: Voice and text

- [x] 9. `manage_cards` on all clients
  - Declarations in `firebase.ts`, `VoiceViewModel.kt` and the Swift `CardTool`.
  - Dispatch in `live-voice.ts`, `VoiceViewModel.kt` and `VoiceSession.swift`.
  - Opaque per-workspace card IDs, the list projection (no bodies), refusals (`needs_user`, `not_found`, unknown fields) and model-scoped undo.
  - Tests:
    - web `check-assistant.mjs`;
    - Android `CardDeckTest.kt`;
    - Swift `check-card-deck.swift`;
    - a scan showing that list results built from reminder, Google and workflow cards contain no bodies or private values.
  - _Requirements: 5.1–5.6, 7.3_

## Phase 5: Docs and acceptance

- [x] 10. Documentation
  - Update `docs/features/task-cards.md` (controls, attention rule, voice commands, undo, limits), `docs/features/assistant.md` (example commands) and `.kiro/steering/product.md`.
  - _Requirements: all_

- [ ] 11. Manual acceptance on all client implementations
  - Keyboard (web, macOS), TalkBack and VoiceOver, the Android back gesture.
  - Voice: "close the checklist", "make the chart bigger", "minimize everything", "clear all cards" while a Google review is pending (it must stay), and "undo".
  - _Requirements: all_

## Implementation notes (19 Nov 2026)
- Task 1: `scripts/generate-card-deck-fixture.py` supplies the reference model. The deck uses `manageCards.hardMax` and `undoSeconds`; adds do not close existing cards.
- Task 5: a Chrome request is "unsubmitted" on web only. Android and macOS have no Chrome card, so nothing is flagged there.
- Task 6: the web DOM check is `scripts/check-card-controls.mjs` (`npm run test:card-controls`).
- Tasks 7–8: Android and macOS build and pass the shared fixture replay. The controls have not been exercised on a phone or with VoiceOver and TalkBack.
- Task 11 (manual acceptance) is still open.

## Phase iOS (Requirement 8)

- [x] 12. Card controls on iOS
  - Shelf hit areas fixed; minimize, restore, close and Undo verified in the simulator (24 Nov).
  - _Requirements: 8.1, 8.2_
