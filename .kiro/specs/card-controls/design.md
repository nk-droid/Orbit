# Design: interacting with Orbit cards

Status: draft for review. Platforms: web (React), Android (Compose), macOS (SwiftUI). Decisions to confirm are in §10.

Where cards sit on screen, and how they animate, is specified separately in `.kiro/specs/card-layout/`. This spec covers what each control does, not where cards are placed.

## 1. Goal

Let people manage the task-card deck the way they manage windows: minimize, restore, maximize, close, and act on the whole deck. Make the same controls available by voice ("close the reminder card", "make the chart bigger", "clear everything"). Never let card management hide or cancel something that still needs the user.

## 2. What exists today

| Control | Web `TaskCards.tsx` / `task-cards.ts` | Android `TaskCards.kt` / `TaskCardStore.kt` | macOS `TaskCardsView.swift` / `TaskCardStore.swift` |
| --- | --- | --- | --- |
| Minimize to the **In background** shelf | `−` button, `minimize(id)` | same | same |
| Restore from the shelf | shelf button, `restore(id)` | same | same |
| Dismiss (close) | `×` button, `dismiss(id)`; remembered in `dismissed` so background refreshes don't bring it back | same | same |
| Clear all | menu **Clear task cards**, `clear()` | menu | menu |
| Maximize | none | none | none |
| Undo | none | none | none |
| Voice control | none. The model can only create note, checklist and chart cards (`show_task_card`) | none | none |
| Deck limit | the newest 8 are kept (`slice(-maxCards)`) | `takeLast(8)` | `suffix(8)` |

Gaps found while reviewing:

- **Silent eviction.** The 8-card limit drops the oldest card even when it is a pending Google review, a browser approval, or a workflow run that's waiting on the user. The underlying task is not cancelled, but its controls disappear from the screen.
- **No way to view a large card.** Charts, workflow drafts and browser screenshots are cramped in a 520–560 px column.
- **Each client implements the deck rules separately**, and there is no shared test that they agree.
- **Closing is irreversible.** One accidental tap removes a card. Closing a trusted card brings it back only when the next explicit result arrives.

## 3. Concepts

| Term | Meaning |
| --- | --- |
| Card view | Each card has exactly one view: `normal` (in the deck), `minimized` (on the shelf) or `maximized` (filling the card area). At most one card is maximized. |
| Needs attention | A card whose underlying task waits on the user. Examples: a Google review (`pending`, `confirmation_required`), a browser session with a pending action, a workflow draft, a workflow run in `waiting_user`, `waiting_approval` or `paused`, a reminder conflict, and a Chrome hand-off card not yet tapped. It is computed by client code from trusted state, never from model input. |
| Closed | Removed from the deck. Trusted cards stay suppressed from background refreshes (today's `dismissed` set) until an explicit request shows them again. |
| Undo | The last close or close-all can be reversed for a short time. |

## 4. Interaction model

### 4.1 Per-card controls (card header)

| Control | Normal | Maximized | Minimized (shelf chip) |
| --- | --- | --- | --- |
| Minimize `−` | → minimized | → minimized (exits maximized) | — |
| Maximize `⤢` / Restore size `⤡` | → maximized | → normal | chip menu: **Maximize** |
| Close `×` | → closed, Undo offered | → closed, Undo offered | chip menu: **Close** |
| Tap chip | — | — | → normal, moved to the top of the deck |

Keyboard and system integration:

- **Web:** Esc returns a maximized card to normal. Focus moves into a maximized card and returns to its Maximize button afterwards. Header buttons keep visible labels for screen readers.
- **macOS:** Esc, plus menu items **Cards ▸ Minimize Card**, **Maximize Card** and **Close Card**, each acting on the focused or maximized card. Plus **Minimize All**, **Restore All** and **Close All**.
- **Android:** the system back gesture exits maximized before it leaves the screen. TalkBack custom actions for minimize, maximize and close on each card.

### 4.2 Deck controls

- **Minimize all.** Every visible card goes to the shelf, including cards that need attention. Minimizing never cancels anything, and attention cards show a badge on the shelf.
- **Restore all.** Every shelf card returns to the deck in its previous order.
- **Close all** (today's **Clear task cards**). Closes every card that doesn't need attention. Attention cards stay, with the note "N cards still need you". Undo restores all of them.
- The shelf shows a count and an attention badge, for example "In background · 3 · 1 needs you".

### 4.3 Maximize presentation (decision D2)

- **Web and macOS:** the maximized card fills the card area, which is the right-hand panel on wide layouts and the full content area on narrow ones. The Orbit presence and the input bar stay visible, so voice keeps working. Other cards stay in the deck underneath, and their count shows as "+N cards".
- **Android:** the maximized card fills the screen below the top bar, with the dock still visible.
- Card content adapts as follows:
  - Charts grow to the available height and show the data table by default.
  - Browser screenshots scale to full width.
  - Workflow drafts show all steps without truncation.
  - Checklists, notes and reminder lists simply have more room.

### 4.4 Close and undo (decision D3)

- Closing shows a snackbar/toast: "Closed ‘{title}’ · Undo", for 8 seconds or until the next close.
- Undo puts the card back with its view, position, checklist state and trusted bindings.
- The undo buffer holds the last close operation only. Close-all counts as one operation.
- Undo is local presentation state. Closing a card never deletes a reminder, cancels a Google or browser action, or cancels a workflow run, and undo never re-runs anything.

### 4.5 Deck limit (fixes silent eviction)

- The soft limit stays at 8 cards (`card-tool.json maxCards`).
- When a new card would exceed it, the oldest card that doesn't need attention and isn't maximized is closed. It isn't offered for undo, and the shelf note says "Older cards were closed".
- Attention cards are never evicted.
- A hard cap of 16 bounds memory. Beyond it, new generated note, checklist and chart cards are refused with a tool error ("Close some cards first"). Trusted cards still appear, and the oldest non-attention card is closed to make room.

## 5. Voice and text control (decision D1)

A new model tool, `manage_cards`, is defined in `shared/config/card-tool.json` next to `show_task_card`:

| Field | Values |
| --- | --- |
| `action` | `list`, `minimize`, `restore`, `maximize`, `unmaximize`, `close`, `minimize_all`, `restore_all`, `close_all`, `undo` |
| `cardId` | An opaque ID from the latest `list` result. Required for single-card actions. |

`list` returns `{cards: [{cardId, kind, title, view, needsAttention}], maximized, shelfCount}`:

- Titles are the displayed titles. For trusted cards the title is generic ("Google task", "Workflow run: Price check"). No card bodies, reminder text, Google content or private values are included.
- Card IDs are random per workspace and can't be guessed or reused across sessions.

Rules (decision D6):

- The model may **minimize, restore, maximize and unmaximize** any card. Minimizing an attention card succeeds, and the result says the card still needs the user.
- The model **may not close** a card that needs attention. The tool returns `needs_user` with the reason, and the assistant tells the user to close it on the card. `close_all` closes only cards that don't need attention and reports how many remain.
- `undo` reverses only a close that the model itself made in the current turn sequence. A user's own close can be undone only by the user's Undo button.
- No action touches the underlying task. Results always include `externalActionExecuted: false`.
- The assistant instruction: use `list` before acting when the target is ambiguous, prefer the most recent matching card, confirm briefly ("Closed the checklist."), and never claim a pending review was handled by closing it.

Typed commands go through the same tool. There is no separate text parser.

## 6. Shared deck model

The deck rules are a pure state machine, implemented once per platform and tested against one shared fixture.

```
DeckState = { cards: [CardEntry], maximized: id | null, undo: UndoEntry | null, suppressed: Set<id> }
CardEntry = { id, kind, title, view: normal|minimized, order, attention: bool, trusted: bool }
operations: add(card) · update(id, patch) · minimize(id) · restore(id) · maximize(id) · unmaximize()
            close(id, by: user|model) · minimizeAll() · restoreAll() · closeAll(by) · undo(by) · expireUndo()
```

- `maximized` is a separate pointer, so a maximized card's underlying view is `normal`.
- `update` is today's upsert for trusted projections. It keeps view, order and checklist state.
- `add` of a suppressed trusted card is ignored unless it is explicit. That is today's behaviour, now part of the model.
- `shared/fixtures/card-deck.json` holds operation sequences with the expected `DeckState` after each step. It covers eviction with attention cards, maximize/minimize interplay, undo expiry, model-close refusal and the hard cap. Web `check-cards.mjs`, Android `CardDeckTest.kt` and `scripts/check-card-deck.swift` replay it.

Files:

| Platform | Model | UI |
| --- | --- | --- |
| Web | `src/lib/card-deck.ts` (new, pure), used by `task-cards.ts` | `TaskCards.tsx` (header buttons, maximize layer, undo toast), `App.tsx` (menu items, Esc) |
| Android | `CardDeck.kt` (new, pure), used by `TaskCardStore.kt` | `TaskCards.kt`, `MainActivity.kt` (menu, back handling) |
| macOS | `Features/Cards/CardDeck.swift` (new, pure), used by `TaskCardStore.swift` | `TaskCardsView.swift`, `OrbitApp.swift` (Cards menu commands, Esc) |
| Model tool | `shared/config/card-tool.json` (`manage_cards`) | Declarations in `firebase.ts`, `VoiceViewModel.kt` and `TaskCardStore.swift` (`CardTool`), dispatch in `live-voice.ts`, `VoiceViewModel.kt` and `VoiceSession.swift` |

The attention flag comes from each store's trusted state:

| Card kind | Needs attention when |
| --- | --- |
| `workspace` | status is `pending` or `confirmation_required` |
| `browser_session` | it has a pending action |
| `workflow_draft` | always, until saved or discarded |
| `workflow_run` | status is `waiting_user`, `waiting_approval` or `paused` |
| `result` | it's a reminder conflict |
| `browser` (Chrome hand-off) | not yet submitted |

## 7. Accessibility

- Every control has a text label: "Minimize {title}", "Maximize {title}", "Restore {title} to normal size", "Close {title}".
- A maximized card is announced as a region, and focus is trapped within it on web.
- The undo toast is a polite live region with a focusable Undo button.
- Attention badges are announced as text ("needs you"), not by colour alone.
- Reduced motion: no animated transitions for maximize or minimize.

## 8. Edge cases

| Case | Behaviour |
| --- | --- |
| A trusted refresh updates a maximized card | Stays maximized, and the content updates |
| A maximized card is closed or minimized | Nothing is maximized afterwards; focus returns to the deck |
| The card being maximized becomes stale (e.g. a run completes) | Stays maximized; its attention flag clears |
| An attention card is minimized and then its task completes | The shelf badge clears. The card stays on the shelf until restored or closed |
| Undo after the same trusted card was re-projected | Undo is dropped, because the card is already back |
| Sign-out or account switch | The deck, undo buffer and suppressed set are cleared, as today |
| The model calls with a stale `cardId` | `not_found`, plus the current list |
| Voice says "close it" during a Google review | `needs_user`; the assistant explains that the review stays until the user approves or cancels it |
| Screen-awareness local mode | Card controls are unchanged. `manage_cards` isn't available while the cloud session is paused, as today |

## 9. Testing

- **Shared fixture** (`card-deck.json`), replayed on all three platforms, with at least 25 sequences.
- **Seeded random property** on each platform: for random operation sequences, at most one card is maximized; attention cards are never evicted or model-closed; undo restores the exact pre-close state; card count ≤ 16.
- **Web DOM check** (`check-cards.mjs`): the header buttons, maximize layer, Esc, focus return, undo toast and shelf badge.
- **Web assistant check** (`check-assistant.mjs`): `manage_cards` dispatch, and refusals for forged IDs, attention closes and unknown fields.
- **Contract:** `manage_cards` results never include card bodies or private values. A test scans results built from workflow, reminder and Google cards.
- **Manual:** keyboard (web, macOS), TalkBack/VoiceOver, Android back gesture, and voice commands on all three platforms.

## 10. Decisions to confirm

| # | Question | Recommendation | Alternatives |
| --- | --- | --- | --- |
| D1 | Should Orbit manage cards by voice? | Yes, with the `manage_cards` tool | UI only |
| D2 | What does maximize look like? | It fills the card area in the same window, with voice and the input bar still visible (full screen below the top bar on Android) | Separate window on macOS; browser fullscreen API on web |
| D3 | Close safety | Undo toast for 8 seconds, no confirmation dialogs | Confirm before closing trusted cards; no undo |
| D4 | Pinning cards (exempt from eviction, kept at the top) | Not in this slice. Attention cards are already protected | Add a pin control |
| D5 | Keep the deck layout (views, order) across reloads or devices | No. Cards stay session-only, as today | Persist per device; sync via the backend |
| D6 | May the model close or minimize cards that need attention? | Minimize yes, close no | Both allowed; neither allowed |

## 11. iPhone and iPad

Requirement 8. The controls are the shared Swift views, so iOS behaves like the Mac. The simulator run on 24 Nov 2026 showed the shelf's Maximize and Close buttons answering only on their 8 to 9 pt glyphs, because plain-style buttons hit-test drawn pixels only. Their frames now use `contentShape(Rectangle())` and measure 42 x 44 pt. Minimize, restore, close and Undo were exercised in the simulator.
