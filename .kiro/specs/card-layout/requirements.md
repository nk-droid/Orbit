# Requirements: card layout and pop-open animation

Status: Implemented across all clients; iPad/accessibility acceptance remains open. See [feature guide](../../../docs/features/task-cards.md).

Derived from `design.md`. Applies to web, Android, macOS and iOS. Uses the implementation decisions D1–D8 (design §12). Builds on `card-controls`.

## Requirement 1: Cards pop open from the Orbit logo

**User story:** As a user, I want each card to come out of the Orbit logo, so that it's clear Orbit produced it.

1.1 WHEN a card is added, restored from the shelf or restored by Undo, THE system SHALL animate it from behind the orb at the orb's center to its position, taking about 320 ms.
1.2 WHEN several cards appear together, THE system SHALL start them 60 ms apart, for up to five cards.
1.3 WHEN a card is minimized, THE system SHALL animate it into the orb and then show its shelf chip.
1.4 WHEN a card is closed, THE system SHALL animate it into the orb and fade it out.
1.5 WHEN a card is maximized or restored to normal size, THE system SHALL animate between its position and the stage.
1.6 WHEN reduced motion is on, THE system SHALL fade cards in and out in place within 120 ms, without travel or scaling.
1.7 A new action SHALL replace a running animation without a visual jump, and animations SHALL NOT delay input, focus or announcements.
1.8 A background update to an existing card SHALL NOT replay its pop-open animation. An explicit request that shows an existing card SHALL.

## Requirement 2: Cards use positions around the screen

**User story:** As a user, I want cards spread around the screen, so that I can see several at once without scrolling one column.

2.1 THE system SHALL use configured fill order: right-upper, left-upper, right-lower, left-lower in four-slot classes.
2.2 XL3 and L2 SHALL use four edge slots, L1 two side slots, M two columns/two rows below the orb, and S one compact stack.
2.3 THE system SHALL size cards from the stage width with the clamp in `shared/config/card-layout.json`, and SHALL scroll content inside a card that is taller than its slot.
2.4 A card SHALL keep its slot until it is closed, minimized or the viewport class changes, and a freed slot SHALL be used by the next new card.
2.5 WHEN the viewport class changes, THE system SHALL reassign cards in removed slots to the remaining slots by recency, overlapping if needed, with a 240 ms animation.
2.6 THE stage SHALL NOT scroll on L and XL.

## Requirement 3: Overlap with the latest card on top

**User story:** As a user, when there are many cards, I want them to overlap with the newest one in front.

3.1 WHEN every slot is occupied, THE system SHALL place a new card on top of the stack whose top card is the oldest and does not need the user, or the oldest top card if every top card needs the user.
3.2 THE system SHALL cascade full cards by `cascade.step` (40 units) toward the orb and down/up within the slot lane, with no header-strip-only presentation.
3.3 THE newest card SHALL have the highest z-order on the stage.
3.4 WHEN the user presses a card, THE system SHALL raise its recency and z-order without moving it.
3.5 Cards that need the user SHALL retain reachable controls and their Needs you text and SHALL NOT be auto-closed.
3.6 WHEN assignments change, THE system SHALL animate the layout using the configured shift duration.
3.7 On S, full-card cascade offsets SHALL leave underlying headers reachable and reduce height by at most half the box.

## Requirement 4: The orb stays centered on big screens

**User story:** As a user on a large screen, I want Orbit to stay in the middle, so that the screen feels stable.

4.1 On XL and L, THE orb SHALL stay at the center of the stage, horizontally and vertically, and SHALL NOT move or resize when cards open or close.
4.2 On M, THE orb SHALL stay horizontally centered in a fixed upper position that doesn't change when cards open or close.
4.3 On S portrait, THE orb MAY dock at the top center at 76 px/dp/pt while cards are open, and SHALL return to the center when no cards remain.
4.4 WHILE a card is maximized, THE orb SHALL move to the top center at 76 px/dp/pt and stay horizontally centered, then return when the card is restored.
4.5 Automatically slotted cards SHALL stay outside the orb/reply zone; user-dragged cards MAY overlap it and SHALL be clamped to the stage.
4.6 THE response text under the orb SHALL stay within a column no wider than the orb diameter plus 80 px, and long text SHALL scroll within it.
4.7 THE orb diameter SHALL be `clamp(150, 0.35 × stage height, 260)`, and MAY shrink to 180 on narrow L windows to make room for cards.

## Requirement 5: Accessibility

5.1 Reading and Tab order SHALL follow recency, newest first, regardless of screen position.
5.2 Covered cards SHALL remain reachable through the stage's labelled raise controls.
5.3 WHEN a card opens, THE system SHALL announce "{title} card opened" in a polite live region, and SHALL move focus only if the user asked for that card.
5.4 A stack SHALL announce how many cards it holds.
5.5 THE layout SHALL not rely on color alone for cards that need the user.
5.6 Card widths SHALL grow with text scaling up to the clamp, and the layout SHALL fall back to a lower class if content cannot fit.

## Requirement 6: Shared model and testing

6.1 Each platform SHALL compute slot assignments with a pure layout model (`card-layout.ts`, `CardLayout.kt`, `CardLayout.swift`) that replays `shared/fixtures/card-layout.json`.
6.2 THE numbers in design §4 SHALL be defined once in `shared/config/card-layout.json`.
6.3 Seeded geometry checks SHALL cover orb exclusion for slotted cards, in-stage rectangles, highest-recency z-order, full-card cascades, sticky slots and clamped moved cards.
6.4 Web DOM checks SHALL cover placements, raising, header drag and announcements; optional real-Chrome checks SHALL measure viewport geometry and drag behavior.

## Requirement 7: iPhone and iPad

7.1 THE iPhone and iPad SHALL use the same stage and layout engine as Android and the Mac: the orb centered with its state and hint, docked at the top once cards need the room, and cards overlapping with the newest on top. There SHALL be no separate phone column layout.
7.2 WHILE the orb is docked on a stage narrower than 700 pt, THE line beside it SHALL show only the reply, error or hint on one line, as Android does. On wider stages the state label SHALL stay on one line.
7.3 THE composer SHALL stay above the keyboard and inside the safe areas.
7.4 Every tappable control SHALL have a hit area of at least 44 pt, including plain-style icon buttons, whose whole frame SHALL respond (`contentShape`), not only the glyph.
7.5 THE toolbar SHALL show the date when the stage is wider than 360 pt and the time always, and the dock SHALL show the microphone state under the field on narrow screens, as on Android.
