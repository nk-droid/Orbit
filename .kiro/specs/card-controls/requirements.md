# Requirements: interacting with Orbit cards

Derived from `design.md`. Applies to web, Android and macOS. Assumes the recommended decisions D1–D6 (design §10).

## Requirement 1: Card views

**User story:** As a user, I want to minimize, maximize and restore cards, so that I can focus on one card or clear space without losing anything.

1.1 THE system SHALL give each card exactly one view: normal, minimized or maximized, and SHALL allow at most one maximized card at a time.
1.2 WHEN the user chooses Minimize on a normal or maximized card, THE system SHALL move it to the In background shelf and SHALL keep its checklist state and trusted bindings.
1.3 WHEN the user chooses a shelf chip, THE system SHALL return that card to the normal view at the top of the deck.
1.4 WHEN the user chooses Maximize, THE system SHALL show that card filling the card area while the Orbit presence and the input bar stay available, and SHALL return any previously maximized card to normal.
1.5 WHEN the user chooses Restore size, presses Esc (web, macOS) or uses the back gesture (Android) on a maximized card, THE system SHALL return it to normal and SHALL move focus back to its Maximize control.
1.6 WHILE a card is maximized, THE system SHALL show how many other cards are in the deck.
1.7 Card view changes SHALL NOT modify, cancel or re-run the card's underlying reminder, Google action, browser action or workflow run.

## Requirement 2: Closing and undo

**User story:** As a user, I want to close cards, and undo a close I didn't mean.

2.1 WHEN the user closes a card, THE system SHALL remove it from the deck and SHALL offer Undo for 8 seconds or until the next close.
2.2 WHEN the user chooses Undo, THE system SHALL restore the closed card or cards with their previous view, position, checklist state and trusted bindings.
2.3 THE system SHALL keep closed trusted cards out of background refreshes until an explicit request shows them again.
2.4 Closing a card SHALL NOT delete a reminder, cancel a Google or browser action, or cancel a workflow run.

## Requirement 3: Deck actions

**User story:** As a user, I want to act on all cards at once.

3.1 THE system SHALL offer Minimize all, Restore all and Close all on every platform: in the account menu, plus the Cards menu on macOS.
3.2 WHEN the user chooses Close all, THE system SHALL close every card that doesn't need attention, SHALL keep attention cards, SHALL say how many still need the user, and SHALL offer one Undo for the whole operation.
3.3 THE shelf SHALL show the number of minimized cards and how many of them need attention, as text.

## Requirement 4: Cards that need the user are never lost

**User story:** As a user, I don't want a pending approval or a waiting workflow to disappear from my screen.

4.1 THE system SHALL compute a needs-attention flag for each card only from trusted client state, using the rules in design §6.
> Superseded (card-layout revision 3): no card is closed automatically. 4.2 and the eviction part of 4.4 no longer apply; the 16-card refusal of generated cards remains.

4.2 WHEN adding a card would exceed 8 cards, THE system SHALL close the oldest card that neither needs attention nor is maximized, and SHALL say that older cards were closed.
4.3 THE system SHALL NOT evict a card that needs attention.
4.4 IF the deck holds 16 cards, THEN THE system SHALL refuse new generated note, checklist and chart cards with a tool error. It SHALL still show trusted cards by closing the oldest card that doesn't need attention.

## Requirement 5: Voice and text control

**User story:** As a user, I want to say "close the checklist" or "make the chart bigger".

5.1 THE system SHALL provide a `manage_cards` model tool with the actions list, minimize, restore, maximize, unmaximize, close, minimize_all, restore_all, close_all and undo, and SHALL refuse unknown actions and fields.
5.2 THE `list` result SHALL contain only an opaque card ID, kind, displayed title, view and needs-attention flag for each card, and SHALL NOT contain card bodies, reminder or Google content, or private values.
5.3 IF the model asks to close a card that needs attention, THEN THE system SHALL refuse with `needs_user` and a reason, and `close_all` from the model SHALL close only cards that don't need attention.
5.4 THE model's `undo` SHALL reverse only a close that the model made, and SHALL NOT reverse the user's own closes.
5.5 IF a `cardId` is unknown or stale, THEN THE system SHALL return `not_found` with the current list.
5.6 Every `manage_cards` result SHALL include `externalActionExecuted: false`.

## Requirement 6: Accessibility

6.1 Every card control SHALL have a text label that includes the card title.
6.2 Android SHALL expose minimize, maximize and close as TalkBack custom actions. macOS SHALL expose them to VoiceOver and as Cards menu commands.
6.3 THE undo message SHALL be announced politely, and its Undo control SHALL be keyboard reachable.
6.4 WHEN reduced motion is on, THE system SHALL change views without animation.

## Requirement 7: Parity and testing

7.1 Each platform SHALL implement the deck rules in a pure model (`card-deck.ts`, `CardDeck.kt`, `CardDeck.swift`) that replays `shared/fixtures/card-deck.json`.
7.2 THE tests SHALL include a seeded random property on each platform: one maximized card at most, attention cards never evicted or model-closed, undo exact, and at most 16 cards.
7.3 THE `manage_cards` declaration SHALL be identical in meaning on all three clients and SHALL be defined once in `shared/config/card-tool.json`.

## Requirement 8: Card controls on iPhone and iPad

8.1 THE iOS app SHALL offer the same card controls as the other clients: maximize, minimize to the In background shelf, close with the 8 s Undo, and the account menu's Minimize, Restore and Close all, with the same labels and rules for cards that need the user.
8.2 THE shelf's Restore, Maximize and Close buttons SHALL each have a hit area of at least 44 pt.
