# Implementation plan: card layout and pop-open animation

Each task depends only on earlier tasks. The plan assumes the recommended decisions D1–D8 in `design.md` §12 and that `card-controls` is already implemented. Run `python3 scripts/regression.py` after each task. The hooks also run it on save and when an agent run finishes.

## Phase 1: Shared model

- [x] 1. Layout configuration and reference model
  - Write `shared/config/card-layout.json`: class breakpoints (XL 1280, L 900, M 600), row rules, card width clamp, gaps, offsets, peek counts (3 and 4), orb sizes, animation durations and easing.
  - Write `scripts/generate-card-layout-fixture.py`, the reference model for `layout(viewport, cards, assignments)`.
  - Generate `shared/fixtures/card-layout.json` with:
    - every class at several sizes;
    - fill order and slot reuse;
    - sticky slots;
    - overlap target choice, including cards that need the user;
    - peek strips and the 3-strip limit;
    - raising a peeking card;
    - class changes that remove slots;
    - maximized;
    - the S portrait stack.
  - _Requirements: 2.1–2.6, 3.1–3.7, 4.1–4.7, 6.2_

- [x] 2. Web layout model (`frontends/web/src/lib/card-layout.ts`)
  - A pure function that replays the fixture. Add the geometry property (seeded random) to a new `scripts/check-card-layout.mjs` and register `test:card-layout` in `package.json`.
  - _Requirements: 6.1, 6.3_

- [x] 3. Android layout model (`CardLayout.kt`)
  - `CardLayoutTest.kt` replays the fixture and runs the geometry property. Add the `orbit.cardLayout` test property in `build.gradle.kts`.
  - _Requirements: 6.1, 6.3_

- [x] 4. macOS layout model (`Features/Cards/CardLayout.swift`)
  - `scripts/check-card-layout.swift` replays the fixture and runs the geometry property. Add its `SWIFT_CHECKS` entry in `scripts/regression.py`.
  - _Requirements: 6.1, 6.3_

## Phase 2: Stage and positions

- [x] 5. Web stage
  - Replace the two-column `.orbit-workspace` grid and the `.task-card-deck` column with a stage layer. Cards are positioned from the model with CSS variables (`--x`, `--y`, `--w`, `--h`, `--z`).
  - The orb stays centered on XL and L. Its response text uses a fixed-width column. Add the M and S layouts and the S portrait stack.
  - Peek strips are buttons ("Bring {title} to front"). Recency drives Tab order.
  - Keep the shelf, undo toast and maximize from `card-controls`.
  - Update `check-card-controls.mjs` and add a DOM check for positions, z-order and announcements to `check-card-layout.mjs`.
  - _Requirements: 2.x, 3.x, 4.x, 5.1–5.4_

- [x] 6. Android stage
  - Replace the `beside` branching in `MainActivity.kt` with a `Box` stage. Cards use `offset` and `zIndex` from `CardLayout`.
  - Handle S portrait, rotation and the on-screen keyboard (the stage shrinks by the keyboard height). Add TalkBack labels for peek strips.
  - _Requirements: 2.x, 3.x, 4.x, 5.x_

- [x] 7. macOS stage
  - Replace the `HStack`/`ScrollView` split in `OrbitApp.swift` with a `ZStack` stage. Cards use `.offset` and `.zIndex`.
  - Add VoiceOver labels for peek strips and handle window resizing across classes.
  - _Requirements: 2.x, 3.x, 4.x, 5.x_

## Phase 3: Animation

- [x] 8. Pop-open and return animations on all three platforms
  - Publish the orb's frame as the origin (web: bounding box on mount, Android: `onGloballyPositioned`, macOS: anchor preference).
  - Implement: pop-open with the orb pulse and stagger, shrink into the orb for minimize and close, restore and Undo pop-open, raise, class-change glide, maximize.
  - Reduced motion: a 120 ms fade. Retarget running animations instead of restarting them.
  - Web uses transform and opacity only. Add a unit test of the start and end transforms and a reduced-motion test.
  - _Requirements: 1.1–1.8_

## Phase 4: Verification and docs

- [x] 9. Real-browser layout check (opt-in)
  - Script that opens the web app at 1440×900, 1024×700, 820×1180, 390×844 and 844×390 in Chrome, opens 1, 4 and 9 cards through the store, asserts no card box intersects the orb zone and every card is inside the stage, and saves screenshots to `.cache/layout/`.
  - Wire it into `scripts/regression.py --real`.
  - _Requirements: 6.4_

- [x] 10. Documentation
  - Update `docs/features/task-cards.md` (layout, overlap, pop-open, orb position by class), `docs/architecture/interface.md` and `.kiro/steering/product.md`. Copy `shared/config/card-layout.json` in `scripts/run-macos.sh` if macOS reads it from the bundle, and note the new fixture command in `.kiro/steering/tech.md`.
  - _Requirements: all_

- [ ] 11. Manual acceptance on all three platforms
  - Pop-open and return, one card and nine cards, rotation, window resize across class boundaries, a card that needs the user under a stack, TalkBack and VoiceOver on stacks, reduced motion, and the orb staying centered on a desktop window.
  - _Requirements: all_

## Implementation notes
- Tasks 1–10 are done and `python3 scripts/regression.py --all --real` passes on all suites, including the real-Chrome check (screenshots in `.cache/layout/`).
- Android and macOS animations and the stage UI have been built and unit-checked but not exercised on a phone or in a running window. The real-Chrome check disables transitions.
- Covered cards on Android and macOS lose local view state (see design §13).
- Task 11 stays open until manual acceptance, including TalkBack and VoiceOver on stacks.

## Phase iOS (Requirement 7)

- [x] 12. Shared stage on iPhone
  - Remove the phone column layout; `layout` always uses `regularLayout`. Android-style toolbar date, dock microphone line and 28 pt account circle (24 Nov).
  - _Requirements: 7.1, 7.3, 7.5_
- [x] 13. Docked line and touch targets
  - Reply-only docked line below 700 pt; 44 pt hit areas for plain icon buttons. Verified in the simulator (24 Nov).
  - _Requirements: 7.2, 7.4_
- [ ] 14. iPad and accessibility check
  - Split View and Slide Over widths, Dynamic Type, VoiceOver order and Reduce Motion on iOS.
  - _Requirements: 7.1, 7.4_
