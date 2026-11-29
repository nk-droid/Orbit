# Design: card stage and pop-open animation

Status: Implemented across all clients; iPad/accessibility acceptance remains open.

## 1. Goal

Cards animate from the Orbit logo into independent positions at the edges of a shared stage. The orb stays centered on wide stages and docks on compact stages or during maximize. Cards can overlap in a cascade; the most recently added or raised card has the highest z-order. Adding a card never closes another card.

## 2. Implementation

| Layer | Source |
| --- | --- |
| Shared geometry | `shared/config/card-layout.json` |
| Reference and vectors | `scripts/generate-card-layout-fixture.py`, `shared/fixtures/card-layout.json` |
| Web model/UI | `src/lib/card-layout.ts`, `TaskCards.tsx`, `App.tsx` |
| Android model/UI | `CardLayout.kt`, `CardStage.kt`, `MainActivity.kt` |
| Shared Apple model/UI | `Features/Cards/CardLayout.swift`, `TaskCardsView.swift`, `App/OrbitWorkspace.swift` |

Card contents, approvals and mutations remain owned by their feature stores. `card-controls` defines minimize/maximize/close/Undo.

## 3. Concepts

The **stage** is the area between toolbar and composer. The **orb zone** reserves space for the presence and reply. A **slot** is a stable base position; each independent card has a cascade **level**, z-order and rectangle. A user-moved card has `slot: -1` and keeps a clamped drop position. **Recency** changes on add, explicit show or raise.

## 4. Layout rules

### 4.1 Orb and reply

Wide stages center the orb. Compact stages dock it above cards; maximize docks it at the top. Slotted cards do not intersect its reserved zone. Reply text stays within its own area; narrow shared Apple stages use a reply-only docked line and wider stages retain the state label.

### 4.2 Slot geometry

The configuration defines stage-relative units: CSS pixels, Android dp and Apple points. Card width targets 34% of the stage up to 560, constrained by space beside the orb. Left/right edge slots touch the 24-unit margin. XL3 height targets 45% up to 560; L2 uses 44% up to 520. Geometry is rounded so edge margins remain exact. Content scrolls within each card.

### 4.3 Fill order

XL3 and L2 have four slots: right-upper, left-upper, right-lower, left-lower. L1 has right/left. M has two columns and two rows below the orb. S has one compact stack. Four cards fit independently in the wide four-slot classes; the fifth cascades.

### 4.4 Cascade

Use a free slot first. When all slots are occupied, prefer a slot whose front card does not need the user, then the oldest front card, then the lowest index. Use its lowest free level. Each level offsets 40 units toward the orb and down (up for bottom slots), clamped to the lane. All placements remain full cards. On S the offset reduces the available height by at most half the box while leaving underlying headers reachable.

### 4.5 Raise and move

Pressing a card raises z-order without moving it. Web pointer gestures and macOS header dragging record a drop after a 4-unit threshold. Header buttons do not start a drag; maximize disables drag. A moved card leaves its slot and is clamped to stage bounds at rendering. Resize reassigns slotted cards; moved cards retain their position. Android has raise/model support without a drag gesture; iOS touch-drag acceptance is not claimed.

### 4.6 Minimize and maximize

Minimize moves the card to the In background shelf and frees its slot. Restore and Undo animate from the orb. One maximized card fills the stage below the docked orb; other cards retain their underlying state. Adding cards does not evict them. Generated notes/checklists/charts are refused at the 16-card generated-card guard; trusted result cards can still be shown.

## 5. Viewport classes

Breakpoints in config are XL width 1280/height 760, L width 900, M width 600 and short height 520. The model also checks whether the orb plus minimum side-card widths fit; a constrained viewport falls back to a compact class. Use the model/fixtures for exact class selection instead of duplicating breakpoints in UI code.

## 6. Animation

New/restore/Undo cards start behind the orb at 20% scale and travel to their placement over 320 ms. Batches stagger 60 ms for up to five cards. Minimize takes 240 ms, close 200 ms, raise 160 ms, maximize and class changes 240 ms. Reduced motion uses a fade within 120 ms. Input, focus and announcements do not wait for animation; interrupted animations can be replaced.

## 7. Pure layout model

Input: stage viewport, card IDs/recency/attention/view and retained assignments. Output: class, orb geometry, slots and per-card rectangle/level/z-order/moved state. The model supports `layout`, `raise`, `move` and assignment reconciliation. Shared fixture replays and seeded geometry checks run in TypeScript, Kotlin and Swift; iOS compiles the Swift implementation.

## 8. Feature interactions

Card layout changes presentation only. It does not approve reviews, execute browser actions or change reminders/workflow runs. Local screen mode uses its own panel and pauses cloud conversation; returning restores the deck. Keyboard/safe areas constrain the stage. Tall integration cards scroll internally; maximized screenshots and charts use the available area.

## 9. Accessibility

Controls have title-aware labels, keyboard or native accessibility actions and visible needs-attention text. Covered cards remain reachable through raise controls. Reduced motion avoids travel. Apple plain icon buttons have a full 44-point rectangular hit area. Dynamic Type, VoiceOver, iPad Split View and device-sized interaction remain manual acceptance items.

## 10. Edge cases

Explicit show raises an existing card; background refresh preserves placement and view. Minimized cards remain on the shelf. Maximize is unique, and leaving maximize restores other placements. Resize/rotation clamps cards and reassigns vanished slots. Closed trusted cards stay suppressed until an explicit request restores them. The user's dragged card may overlap the orb zone; automatic slots may not.

## 11. Checks

`test:card-layout`, `CardLayoutTest.kt` and `check-card-layout.swift` replay the same vectors. Geometry properties cover non-overlapping base slots, full-card cascades, orb exclusion, sticky slots, drop clamping and class changes. `check-card-layout-browser.mjs` is an optional real-Chrome measurement/drag check. The Apple iOS suite compiles the shared stage for UIKit and the Simulator.

## 12. Implementation decisions

D1: configured edge slots/fill order. D2: independent full-card cascade. D3: maximize docks the orb. D4: compact phones use the shared stage. D5: press raises recency; later cards may appear above it. D6: sticky slots and retained drop positions. D7: transform/opacity animation with reduced-motion fade. D8: shared pure-model fixture. Exact constants live in `card-layout.json`.

## 13. Deck policy

There is no automatic closing or soft-limit eviction. The generated-card guard is 16; trusted results are not silently discarded to satisfy it. Close/Close all and `manage_cards` respect needs-attention rules. Close Undo lasts 8 seconds and changes only presentation.

## 14. iPhone and iPad

`OrbitWorkspace.regularLayout` supplies the same stage, toolbar and dock on Apple clients. Below 700 points the docked line shows the reply only; the toolbar shows the date above 360 points and time always. Icon controls retain 44-point rectangular hit areas. Glass uses `glassEffect` on iOS 26 with a material fallback on iOS 17–25. Physical iPad/accessibility acceptance is pending.
