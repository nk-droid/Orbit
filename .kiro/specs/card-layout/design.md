# Design: card layout and pop-open animation

Status: draft for review. Platforms: web (React), Android (Compose), macOS (SwiftUI). Decisions to confirm are in §12. Wireframes are in `wireframes.svg` in this folder.

This spec changes where cards appear and how they arrive. It builds on `card-controls` (minimize, maximize, close, undo, the 8/16 deck limits and cards that need the user). It does not change what cards contain or how they are created.

## 1. Goal

1. Cards **pop open from the Orbit logo**, and go back into it when minimized or closed.
2. Cards are **spread around the screen** in several positions instead of one column. When there are more cards than positions, cards **overlap**, and the **latest card is always on top**.
3. On large screens the **Orbit logo stays in the center** whether or not cards are open. On a phone in portrait it may move.

## 2. What exists today

| Platform | Layout code | Behaviour with cards open |
| --- | --- | --- |
| Web | `App.tsx` `.orbit-workspace`, `styles/global.css` (the `@media (min-width:900px)` rule near line 47) | Two columns: orb on the left (shrinks), one scrolling column of cards on the right. Below 900 px the cards stack under a 116 px orb |
| Android | `MainActivity.kt` (`beside` = width ≥ 840 dp, or ≥ 600 dp and height < 500 dp) | Orb column and one card column side by side. Otherwise one column under the orb |
| macOS | `OrbitApp.swift` (`geometry.size.width >= 900`) | Same split: presence left, one scrolling card column (max 560 pt) right |

Problems this spec fixes:

- The orb moves left and shrinks as soon as a card appears, so it never stays put.
- Every card goes in one column, so several cards mean a long scroll and the newest card may be off screen.
- A new card just appears. Nothing connects it to Orbit.

## 3. Concepts

| Term | Meaning |
| --- | --- |
| Stage | The area between the top bar and the input dock. All card geometry is relative to it |
| Anchor | The Orbit logo (orb). It sits at the center of the stage and is the origin and destination of every card animation |
| Slot | A fixed card position on the stage, such as "right-upper". Each slot holds a stack of one or more cards |
| Stack | The cards sharing a slot. The newest is on top; older cards peek out beneath it as header strips |
| Recency | Each card's rank by when it was added, explicitly shown or raised by the user. The highest recency is the top of its stack and has the highest z-order across the stage |
| Viewport class | A size class (XL, L, M, S) that decides the slots, as in §5 |

## 4. Layout rules

### 4.1 The anchor stays put

- **XL and L screens (any orientation):** the orb is at the exact center of the stage, horizontally and vertically. It doesn't move, shrink or change when the first card opens or the last one closes. Its response text sits below it.
- **M (portrait tablet and narrow windows):** the orb stays horizontally centered and sits in the upper part of the stage. This position is fixed for the class, so it doesn't change when cards appear.
- **S portrait phone:** the orb may move. With no cards it is centered as today. With cards it docks at the top center at a smaller size (76 dp / 76 pt / 76 px), and returns to the center when the last card closes.
- **S landscape phone:** treated like L, with a smaller orb.
- Cards never cover the orb or its response text. The orb zone is excluded from every slot.
- While a card is **maximized**, the orb moves up to the top center of the stage at the small size and stays horizontally centered (decision D3). It returns to its normal position on restore.

### 4.2 Response text

The text under the orb (the spoken reply caption, state label and errors) keeps a fixed column no wider than the orb zone (the orb diameter plus 80 px). Long text scrolls inside that column and never runs under a card.

### 4.3 Slots and fill order (decision D1)

Cards fill slots from the center outward, alternating right then left, so a single card isn't pushed to a corner.

| Class | Rows | Slots and fill order |
| --- | --- | --- |
| XL (width ≥ 1280, height ≥ 760) | 3 | 1 right-middle, 2 left-middle, 3 right-upper, 4 left-upper, 5 right-lower, 6 left-lower |
| XL (height < 760) and L (width 900–1279) | 2 | 1 right-upper, 2 left-upper, 3 right-lower, 4 left-lower |
| L landscape phone or short window (height < 520, width ≥ 560) | 1 | 1 right, 2 left |
| M (width 600–899) | orb on top | 1 below-left, 2 below-right, 3 second row left, 4 second row right (two columns under the orb) |
| S portrait phone (width < 600) | one stack | 1 front card, older cards peek above it (§4.5) |

### 4.4 Slot geometry

All values are for the stage. `W` and `H` are the stage width and height. The orb diameter is `D`.

- Orb: `D = clamp(150, 0.35·H, 260)`. On XL and L it is never reduced because cards are open. On narrow L windows (stage width under 960) `D` may shrink to 180 so cards fit.
- Card width: `cw = clamp(280, 0.26·W, 420)`. Gap from orb zone to card: 24. Outer margin: 24.
- Left cards: right edge at `W/2 − D/2 − 24`. Right cards: left edge at `W/2 + D/2 + 24`.
- Rows: card height `ch = min(0.44·H, 520)` for two rows; `0.30·H` for three rows (min 220); `0.8·H` for one row. Rows are spaced evenly in the stage with 16 between them.
- Card content that is taller than `ch` scrolls inside the card.
- The stage never scrolls on L and XL. If the viewport is too narrow for `W ≥ D + 2·(cw_min + 24 + 24)` (about 868 with `cw_min` 280), it falls back to class M.

### 4.5 Overlap (decision D2)

A new card goes to the next free slot in fill order. When every slot is occupied:

1. Choose the target stack whose top card is the oldest and doesn't need the user. If every stack's top card needs the user, choose the stack with the oldest top card.
2. Place the new card on top of that stack, offset 14 px toward the screen edge and 14 px down from the card below. The offset repeats for each card, so older cards show as header strips (title and "needs you" badge) beneath.
3. Show at most 3 peeking strips per stack. Cards beneath that are hidden but remain in the deck.
4. Selecting a peeking strip raises that card to the top of its stack. The raised card becomes the most recent card for z-order (decision D5). A card that is added later still goes on top of it.

On S portrait the stack is one stack: the newest card is the front card, filling the width below the orb, and up to 4 older cards peek as 32 px header strips above it, oldest at the top.

Constraints:

- **Latest on top.** The newest card always has the highest z-order on the stage. If cards from different stacks touch, the newer card is drawn above the older one.
- **A card that needs the user is never fully covered.** Its header strip stays visible and selectable.
- **Slots are sticky.** A card keeps its slot until closed, so cards don't jump when others open or close. A freed slot is reused by the next new card.
- **When the class changes** (window resize, rotation) and slots disappear, the cards in removed slots are reassigned to the remaining slots by recency, overlapping if needed, with animation.
- The deck limits from `card-controls` apply (8 cards normally, 16 hard cap). With 6 slots on XL, overlap starts at the 7th card. With 4 slots on L it starts at the 5th, and with 2 slots on a short window at the 3rd.

### 4.6 Minimized and maximized cards

- Minimized cards leave the stage and appear as chips on the shelf (unchanged). The slot is freed.
- A maximized card fills the stage below the small orb. Other cards stay in their slots underneath, hidden, and return when the card is restored.

## 5. Viewport classes

Measured on the stage (web CSS px, Android dp, macOS pt), not the screen.

| Class | Stage width | Typical devices |
| --- | --- | --- |
| XL | ≥ 1280 | Desktop and laptop windows, large tablets in landscape |
| L | 900 – 1279 | Small laptop windows, tablets in landscape, foldables open |
| M | 600 – 899 | Tablets in portrait, narrow windows |
| S | < 600 | Phones in portrait. A phone in landscape is class L-short (one row) when its width is at least 560 |

## 6. Pop-open animation

The animation shows that the card comes from Orbit. It is short and never blocks input.

| Event | Animation |
| --- | --- |
| New card | The card starts hidden behind the orb at 20% scale at the orb center, then travels to its slot while scaling to 100% and fading in. 320 ms, spring-like ease-out (cubic-bezier .2 .9 .25 1). During the first 100 ms it is drawn below the orb so it appears to come out from behind it. The orb pulses once (scale 1.04, 180 ms) as it opens |
| Several cards at once | Each card is delayed 60 ms after the previous one, up to 5 (the rest start together), so they fan out |
| Other cards displaced by a new top card | They shift to the peek offsets over 200 ms |
| Minimize | The card shrinks toward the orb (240 ms) and a chip appears on the shelf |
| Close | The card shrinks toward the orb and fades (200 ms). Undo reverses it by popping the card out of the orb again |
| Restore from the shelf, or Undo | Same pop-open as a new card |
| Raise a peeking card | It moves to the top of its stack (160 ms) |
| Maximize / restore size | The card grows from its slot to the stage and back (240 ms). The orb moves to and from the top center |
| Layout class change | Cards glide to their new slots (240 ms) |

Rules:

- Animations are cancelable. A new action replaces any running one without jumping.
- Focus and screen reader announcements don't wait for animations.
- With reduced motion on, there's no travel or scaling: cards fade in and out in place within 120 ms.
- Animations use transform and opacity only on web, so they don't re-layout.

How the origin is known:

- **Web:** the orb's bounding box is read when a card mounts, and the card's start transform is set as CSS variables. The transition runs on the next frame.
- **Android:** the orb's position is reported by `onGloballyPositioned`. Cards animate an offset and scale with `Animatable`.
- **macOS:** the orb publishes its frame through an anchor preference, and cards animate with `withAnimation(.spring)`.

## 7. Layout model

The slot assignment is a pure model, one per platform, so the platforms agree and it can be tested without a screen.

```
input:  viewport { width, height, orientation, platform }   (stage size)
        cards   [{ id, recency, attention, view: normal|maximized }]  (minimized cards are excluded)
        assignments (the previous slots, to keep them sticky)
output: class        XL|L|M|S, plus rows and slot list
        orb          { x, y, size, mode: center|top|docked }
        placements   [{ id, slot, stackIndex, z, rect }]   rect in stage coordinates
        peeks        [{ id, rect }]                          visible header strips of covered cards
```

Operations: `layout(viewport, cards, assignments)`, which is a pure function.

Files:

| Platform | Model | UI |
| --- | --- | --- |
| Web | `src/lib/card-layout.ts` (new, pure) | `TaskCards.tsx` (positions cards absolutely in a stage layer), `App.tsx` (orb stays centered; removes the two-column grid), `styles/global.css` |
| Android | `CardLayout.kt` (new, pure) | `TaskCards.kt` (a `Box` stage with `offset` and `zIndex`), `MainActivity.kt` (replaces the `beside` branching) |
| macOS | `Features/Cards/CardLayout.swift` (new, pure) | `TaskCardsView.swift`, `OrbitApp.swift` (replaces the `HStack`/`ScrollView` split) |

`shared/config/card-layout.json` holds the numbers in §4 (class breakpoints, card width clamp, gaps, offsets, peek count, animation times), so the platforms read one source. The reference model is `scripts/generate-card-layout-fixture.py`, which writes `shared/fixtures/card-layout.json` with viewports, card sequences and the expected outputs. Each platform replays it. This is the same arrangement as the card deck fixture.

## 8. Interaction with other features

| Feature | Behaviour |
| --- | --- |
| `card-controls` | The shelf, undo, close all and `manage_cards` are unchanged. Maximize uses the stage as in §4.6. Eviction still follows the deck limits. A raised peeking card is a user action and updates recency but never changes whether a card needs the user |
| Onboarding screens | They use the welcome layout, not the stage. No change. The card deck shown during guided setup uses the stage rules inside the surface it already has |
| Screen-awareness local mode | The stage is replaced by the local panel, as today. Cards return afterwards in their previous slots |
| Browser session card with a screenshot | Fits a slot with the same height rules. The screenshot scales to the card width. Maximize shows it larger |
| Workflow draft and run cards | Tall content scrolls inside the card. These cards need the user, so they are never fully covered |
| Keyboard (on-screen) on a phone | The stage shrinks by the keyboard height. The S layout keeps the front card visible |

## 9. Accessibility

- Reading and Tab order follow recency, newest first, regardless of position on screen. Covered cards are reachable through their peek strips, which are buttons labelled "Bring {title} to front".
- A new card is announced in a polite live region ("{title} card opened"). Focus doesn't move unless the user asked for the card (a button tap or an explicit request).
- Every card is a labelled region. A stack announces "{n} cards stacked here".
- The orb remains a button: "Talk to Orbit" or "Stop Orbit", unchanged.
- Reduced motion and large text: card widths grow with text size up to the clamp, and the model falls back to a lower class if content wouldn't fit.
- Color isn't the only signal for cards that need the user: the header shows "Needs you" text.

## 10. Edge cases

| Case | Behaviour |
| --- | --- |
| One card | Center-row slot on the right. The orb stays centered |
| A card is updated by background refresh | It keeps its slot and recency. It doesn't pop again |
| An explicit request shows an existing card | It is raised to the top and gets the pop animation again |
| Window resized across a class boundary while animating | The animation retargets to the new slots |
| Very short window (height < 360) | Card height is capped at `0.8·H`, text scrolls inside the card, and the response text shrinks |
| Two cards raised in quick succession | Recency order is the order of the actions |
| Card closes while others overlap it | Peeking cards shift up to fill the offsets (200 ms) |
| Hard cap reached | Behaviour from `card-controls`. The layout only displays cards that exist |
| RTL languages | Slot fill order mirrors (left first). Offsets mirror |
| Mobile landscape with the dock visible | The stage is the area above the dock, so slots shrink with it |

## 11. Testing

- **Layout fixture** (`card-layout.json`), replayed on all three platforms. It covers: every class at several sizes, fill order, sticky slots, slot reuse, overlap target choice, peek strips, class changes, maximized, and cards that need the user.
- **Geometry properties** (seeded random, on each platform): no card rectangle intersects the orb zone, every rectangle is inside the stage, the newest card has the highest z, a card that needs the user always has a visible header strip, and slot assignment is stable when unrelated cards close.
- **Web DOM check:** renders the real stage with the layout model's output and asserts inline positions, z-order, peek buttons and the "opened" announcement. jsdom has no layout engine, so sizes come from the model.
- **Real browser check (opt-in, Chrome):** loads the app at 1440×900, 1024×700, 820×1180, 390×844 and 844×390, opens 1, 4 and 9 cards through the store, and compares measured bounding boxes with the orb zone and stage. It also records screenshots for review.
- **Animation check:** a unit test for the transform values (start and end) from the model, and a reduced-motion test.
- **Manual:** pop-open and return, overlap with 9 cards, rotation, window resize, and TalkBack and VoiceOver on stacks.

## 12. Decisions to confirm

| # | Question | Recommendation | Alternatives |
| --- | --- | --- | --- |
| D1 | In what order do cards take positions? | Center-out, alternating right then left (§4.3) | Fixed corners first; right column first |
| D2 | What happens when the screen is full? | New cards overlap the stack whose top card is oldest and doesn't need the user, with up to 3 peeking strips | Shrink all cards; scroll the stage; refuse new cards |
| D3 | Where does the orb go while a card is maximized? | Up to the top center at small size, still horizontally centered | Stay in the center behind the card; hide it |
| D4 | Can users drag cards to reposition them? | Not in this slice | Drag with snapping to slots; free drag |
| D5 | Does selecting a peeking card raise it above newer cards? | Yes, it becomes the most recent for z-order; newly added cards still land above it | A raised card stays under cards added earlier than the raise |
| D6 | Where do minimized and closed cards go? | Back into the logo, with a chip on the shelf for minimized cards | Fade out in place |
| D7 | Is a portrait tablet a "big screen"? | No: class M keeps the orb horizontally centered near the top and uses two columns below | Treat it as XL |
| D8 | Does the orb ever shrink on big screens when cards open? | No, except to 180 when a narrow L window needs the room | Shrink slightly as the number of cards grows |

## 13. Implementation amendments
The shipped model differs from the text above in these ways. `shared/config/card-layout.json` and `scripts/generate-card-layout-fixture.py` are authoritative.
- The orb zone is ±(D/2 + 40) wide, and cards sit 24 beyond the zone, not 24 from the orb.
- Minimum card widths: XL3 and L2 are 260, L1 is 200.
- Covered cards are not diagonally offset. They show as full-width header strips stacked at the top of the slot box: 28 high, 32 on S. The top card shrinks by strip height × strip count.
- Classification order: height under 520 with room for L1 gives L1; else width under 600 gives S; else under 900 gives M; else width 1280+ and height 760+ gives XL3; else L2. L1 fits when `w >= D + 80 + 2 × (200 + 24 + 24)`.
- The model is a state machine (add, remove, raise, setAttention, resize, maximize) with sticky slots. A class change reassigns every card by recency, oldest first.
- Covered cards that need the user get strips first.
- The deck evicts at 8 cards, so at most 8 are placed.
- Android and macOS render covered and hidden cards as strips or not at all, so their local view state is lost. Web keeps them mounted.
- On S, the docked orb shows the reply on one line beside it.

## Revision 2: independent cards at the screen edges (supersedes the stack and strip rules)

The user asked for cards that pop out of the orb's center and travel to the very left or right of the screen, that never attach to each other, and that can be dragged by the header. This revision replaces §4.4, §4.5, D2, D5 and the strip notes above. Requirements 3.2–3.7 and 5.2 are superseded by the rules below.

- **Edge slots.** On XL3, L2 and L1, left slots start at `card.margin` from the left edge and right slots end at `card.margin` from the right edge. Slot order, rows and card sizes are unchanged. M and S keep their column and full-width boxes.
- **No strips.** There is no `covered` state. Every placed card is a full card with a rect. Placements carry `level` (cascade level within a slot) and `moved` (dragged by the user).
- **Cascade.** When every slot holds a card, a new card picks the slot whose front card does not need the user, then the oldest front card, then the lowest slot index. It takes the lowest free level there. Level n shifts n × `cascade.step` (40) toward the orb and down (up when the slot is at the bottom), clamped to the slot's lane, which never reaches the orb zone. On S, level n starts n × step lower and is that much shorter, at most half the box, so each earlier header stays visible.
- **Raise.** Pressing anywhere on a card raises it (z-order only; it does not move).
- **Move.** `move(id, x, y)` records a user drop. The card keeps that top-left corner, leaves its slot (`slot: -1`, `level: 0`), and becomes the most recent card. Its rect is clamped to the stage at render time. A class change reassigns only slotted cards; dragged cards keep their position. Dragged cards may overlap the orb zone because the user put them there. Drag starts after `animation.dragThreshold` (4) px from the header, never from header buttons, and is off while a card is maximized.
- **Platforms.** Web (pointer events on the header) and macOS (`DragGesture` on the header) implement drag. Android shares the model and press-to-raise but has no drag gesture yet.
- **Tests.** The fixture adds `move` steps. The random property checks on all three platforms now assert: cards are full and the same size (on S, at most half a box shorter); slotted cards stay out of the orb zone; dragged cards stay at the drop point clamped to the stage; edge slots touch the margins. The DOM check covers press to raise and header drag. The real-Chrome check also drags a card at 1440×900 and 1024×700.

## Revision 3: four big cards, no automatic closing

- XL3 uses the same four slots as L2 (right-upper, left-upper, right-lower, left-lower). Card width is 34% of the window, up to 560, limited by the space beside the orb and rounded to whole units, so both edge margins are exact. Height is 45% of the window on XL3 (up to 560) and 44% on L2 (up to 520). Four cards fit without overlapping, and the fifth is the first to cascade.
- The deck has no soft limit. `softMax` is removed from `card-tool.json`, and `add` never closes a card. Older cards stay open behind newer ones until the user closes them (or asks Orbit to). The hard cap of 16 still refuses new generated notes, checklists and charts. This supersedes card-controls requirements 4.2 and 4.4 (the eviction part).
- Checks on all three platforms assert that four cards don't overlap on 1920×1000, 1440×800, 1280×760, 1024×700 and 900×600, and that an add never removes a card.

## 14. iPhone and iPad

Requirement 7; the iOS client itself is in hybrid-inference.

- The first iOS build had its own phone layout: a small orb with its label at the top and cards in a scrolling column. It looked different from Android, so it was removed on 24 Nov 2026. `OrbitWorkspace.layout` now always uses `regularLayout`, so iPhone, iPad and Mac share the stage, toolbar and dock with the layout engine replayed from `shared/fixtures/card-layout.json`.
- Docked line: Android shows only the reply beside a docked orb. On a 402 pt iPhone the Mac's label plus reply left about 66 pt for the reply and wrapped "STANDBY", so narrow stages now match Android and wide ones keep the label with `fixedSize()`.
- Toolbar and dock follow Android's narrow rules (date above 360 pt, microphone state under the field below 700 pt). Narrow Mac windows follow them too.
- The account initial draws a 28 pt circle inside a 44 pt tap area. The Google button, microphone button and send button keep 44 pt frames with `contentShape(Rectangle())`.
- Glass uses `glassEffect` on iOS 26 with a material fallback on iOS 17 to 25.
