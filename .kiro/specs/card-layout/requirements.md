# Requirements: card layout and pop-open animation

Derived from `design.md`. Applies to web, Android and macOS. Assumes the recommended decisions D1–D8 (design §12). Builds on `card-controls`.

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

2.1 THE system SHALL place cards in slots on both sides of the orb, filling the slots in the order defined for the viewport class (design §4.3), starting at the center row and alternating right then left.
2.2 THE system SHALL choose the slots from the viewport class: XL with three rows (six slots), XL with a short window and L with two rows (four slots), a short landscape window with one row (two slots), M with two columns under the orb, and S portrait as one stack.
2.3 THE system SHALL size cards from the stage width with the clamp in `shared/config/card-layout.json`, and SHALL scroll content inside a card that is taller than its slot.
2.4 A card SHALL keep its slot until it is closed, minimized or the viewport class changes, and a freed slot SHALL be used by the next new card.
2.5 WHEN the viewport class changes, THE system SHALL reassign cards in removed slots to the remaining slots by recency, overlapping if needed, with a 240 ms animation.
2.6 THE stage SHALL NOT scroll on L and XL.

## Requirement 3: Overlap with the latest card on top

**User story:** As a user, when there are many cards, I want them to overlap with the newest one in front.

3.1 WHEN every slot is occupied, THE system SHALL place a new card on top of the stack whose top card is the oldest and does not need the user, or the oldest top card if every top card needs the user.
3.2 THE system SHALL offset each covered card by 14 px toward the screen edge and 14 px down, so that its header strip stays visible, and SHALL show at most 3 strips per stack.
3.3 THE newest card SHALL have the highest z-order on the stage.
3.4 WHEN the user selects a peeking strip, THE system SHALL raise that card to the top of its stack, make it the most recent card for z-order, and keep later-added cards above it.
3.5 THE system SHALL keep a header strip of every card that needs the user visible and selectable, and SHALL show its "Needs you" text.
3.6 WHEN a card in a stack closes, THE system SHALL close the gap in the offsets with a 200 ms animation.
3.7 On S portrait, THE system SHALL show the newest card as the front card with up to 4 older cards as 32 px header strips above it.

## Requirement 4: The orb stays centered on big screens

**User story:** As a user on a large screen, I want Orbit to stay in the middle, so that the screen feels stable.

4.1 On XL and L, THE orb SHALL stay at the center of the stage, horizontally and vertically, and SHALL NOT move or resize when cards open or close.
4.2 On M, THE orb SHALL stay horizontally centered in a fixed upper position that doesn't change when cards open or close.
4.3 On S portrait, THE orb MAY dock at the top center at 76 px/dp/pt while cards are open, and SHALL return to the center when no cards remain.
4.4 WHILE a card is maximized, THE orb SHALL move to the top center at 76 px/dp/pt and stay horizontally centered, then return when the card is restored.
4.5 THE system SHALL keep every card out of the orb zone and its response text column.
4.6 THE response text under the orb SHALL stay within a column no wider than the orb diameter plus 80 px, and long text SHALL scroll within it.
4.7 THE orb diameter SHALL be `clamp(150, 0.35 × stage height, 260)`, and MAY shrink to 180 on narrow L windows to make room for cards.

## Requirement 5: Accessibility

5.1 Reading and Tab order SHALL follow recency, newest first, regardless of screen position.
5.2 Covered cards SHALL be reachable through peek strips that are buttons labelled "Bring {title} to front".
5.3 WHEN a card opens, THE system SHALL announce "{title} card opened" in a polite live region, and SHALL move focus only if the user asked for that card.
5.4 A stack SHALL announce how many cards it holds.
5.5 THE layout SHALL not rely on color alone for cards that need the user.
5.6 Card widths SHALL grow with text scaling up to the clamp, and the layout SHALL fall back to a lower class if content cannot fit.

## Requirement 6: Shared model and testing

6.1 Each platform SHALL compute slot assignments with a pure layout model (`card-layout.ts`, `CardLayout.kt`, `CardLayout.swift`) that replays `shared/fixtures/card-layout.json`.
6.2 THE numbers in design §4 SHALL be defined once in `shared/config/card-layout.json`.
6.3 THE tests SHALL include a seeded random geometry property on each platform: no card intersects the orb zone, every card is inside the stage, the newest card has the highest z, cards that need the user keep a visible strip, and slots are stable when unrelated cards close.
6.4 THE web checks SHALL include a DOM check of positions, z-order, peek buttons and announcements, and an opt-in real-Chrome check at 1440×900, 1024×700, 820×1180, 390×844 and 844×390 that compares measured boxes with the orb zone.

## Requirement 7: iPhone and iPad

7.1 THE iPhone and iPad SHALL use the same stage and layout engine as Android and the Mac: the orb centered with its state and hint, docked at the top once cards need the room, and cards overlapping with the newest on top. There SHALL be no separate phone column layout.
7.2 WHILE the orb is docked on a stage narrower than 700 pt, THE line beside it SHALL show only the reply, error or hint on one line, as Android does. On wider stages the state label SHALL stay on one line.
7.3 THE composer SHALL stay above the keyboard and inside the safe areas.
7.4 Every tappable control SHALL have a hit area of at least 44 pt, including plain-style icon buttons, whose whole frame SHALL respond (`contentShape`), not only the glyph.
7.5 THE toolbar SHALL show the date when the stage is wider than 360 pt and the time always, and the dock SHALL show the microphone state under the field on narrow screens, as on Android.
