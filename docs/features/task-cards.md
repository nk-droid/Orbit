# Contextual task cards

1. [Documentation index](../README.md)

Orbit keeps one assistant screen. Task cards appear below its mark when a request benefits from structured content; the input bar stays available. The mark becomes smaller while cards are visible. Dismissing or clearing cards restores the quiet layout. There are no new feature tabs.

Try typing or saying:

- “Show a checklist card for preparing a short presentation.”
- “Show a note card summarizing these ideas.”
- “Remind me to stretch in ten minutes.”
- “Show my reminders.”

Voice and text use the same card handlers on web, native Android, and native macOS. Short conversational responses can remain a caption rather than producing a card every time.

Graphs are available as session-only cards. Ask “Generate an illustrative bar chart of daily steps” or provide your own numbers. See [graph cards and data generation](graphs.md).

## Card data flow

Generated presentation and authenticated task state enter the deck through different handlers. A model cannot forge a reminder or Google approval by drawing a card.

```mermaid
flowchart TD
    Generated["show_task_card from Gemini Live"] --> Validate["Validate note, checklist, or chart presentation schema"]
    Validate -->|"Valid"| Presentation["Create a presentation-only card"]
    Validate -->|"Invalid or forged fields"| Reject["Reject the payload"]
    Reminders["Authenticated reminder result and local saved reminder"] --> ReminderCard["Project a trusted reminder card with owned ID and revision"]
    Google["Authenticated Google connection or action result"] --> GoogleCard["Project a trusted account/task card and registered UI controls"]
    Presentation --> Deck["Current workspace deck; no automatic closing"]
    ReminderCard --> Deck
    GoogleCard --> Deck
    Deck --> Visible["Visible cards"]
    Visible -->|"Minimize"| Shelf["In background shelf"]
    Shelf -->|"Restore"| Visible
    Visible -->|"Maximize"| Max["Maximized card"]
    Max -->|"Restore size or Esc"| Visible
    Visible -->|"Close"| Undo["Removed, Undo for 8 s"]
```

Closing a card does not delete a reminder or cancel an already executing Google action. Presentation/checklist state is not saved conversation history or cross-device card sync. Reconnecting voice keeps the deck; signing out or recreating the workspace clears it.

## Current card types

| Card | Source | Interaction and persistence |
| --- | --- | --- |
| Graph | Generated/provided/calculated/model-reported source data | Native/frontend line, bar, area, pie, donut charts; legends and expandable table; session-only |
| Note | Generated presentation text | Read and dismiss; local to this workspace |
| Suggested checklist | Generated preparation/plan steps | Check/uncheck locally; no workflow or external task is executed |
| Reminder | Authenticated `manage_reminders` result, bound to the local account-owned reminder record | Done, snooze ten minutes, cancel, and reopen; uses the existing durable reminder outbox and shared backend |
| Reminder list | Authenticated list result and pagination metadata | Scroll results, mark done/reopen, and fetch the next page |
| Google accounts | Authenticated connection status | Add/select/label/reconnect/disconnect several accounts; unavailable until backend configuration |
| Google task/result | Authenticated MCP action bound to exact account/arguments | Review and approve a write, cancel a pending review, answer Google confirmation, and read the actual result |
| Pending changes | Reviews the assistant prepared in one turn, from any integration ([parallel tool calls](parallel-tools.md)) | Lists every change; **Approve all** (changes a tap can approve) and **Reject all**; each change keeps its own card. Needs the user while any change is pending, so it's never evicted or closed by the assistant |
| Rich text in any card | Markdown, Notion pages, GitHub text, email HTML, Chat markup ([rich text](rich-text.md)) | Rendered as documents: headings, lists, task lists (read-only), tables, callouts, code with Copy; images never load |
| Notion pages | Authenticated `notion` `intent=pages` result | One section per page (3,000 characters), failed pages say so, Open in Notion |
| Action result | A real reminder error or revision conflict | Shows the reason; an inline conflict offers **Use latest saved version** |

Reminder titles, due dates, timezones, status, and pending changes are rendered from the current reminder store. They update as the reminder syncs or changes on another device. An item with a pending local operation stays visibly pending; an offline copy is labeled as a device copy. Notification delivery remains subject to the device's settings and [reminder limits](reminders.md). Card buttons use the displayed reminder ID and revision and the same authenticated operation pipeline as voice/text tools. A stale revision cannot silently overwrite another device.

## Card controls
Every card header has **Maximize**, **Minimize** and **Close**. Spec: `.kiro/specs/card-controls/`.

| Control | Result |
| --- | --- |
| Minimize | Sends the card to the **In background** shelf. Checklist state and account/task bindings are kept |
| Shelf chip | Restores the card to the top of the deck. Each chip also has Maximize and Close |
| Maximize | The card fills the card area (full screen below the top bar on Android) while the orb and input bar stay available. Charts show their data table, and other cards show "+N more cards". **Restore size**, Esc (web, macOS) or the back gesture (Android) returns it. Only one card is maximized at a time |
| Close | Removes the card and shows **Undo** for 8 seconds. Closing a card never deletes a reminder or cancels a Google, browser or workflow action. A closed trusted card isn't brought back by background refreshes, only by an explicit request |
| Minimize all / Restore all / Close all | Account menu on every platform, plus the **Cards** menu on macOS. Close all keeps cards that need you and says how many remain; one Undo covers the whole operation |

**Cards that need you.** A card needs attention when its task waits on you: a pending Google review, a browser approval, an unsaved workflow draft, a workflow run waiting for you or paused, a reminder conflict, or (web only) an unopened Chrome request. These cards are never evicted when the deck is full and are never closed by Close all or by the assistant. They show **Needs you** in the header and count on the shelf.

**Deck size.** No card is ever closed automatically. Older cards stay open behind newer ones until you close them, or you ask Orbit to close them. At sixteen cards, new generated notes, checklists and charts are refused until some cards are closed. Trusted cards, such as reminders, Google results and approvals, still appear.

**Voice and text.** The `manage_cards` tool (`shared/config/card-tool.json`) lets Orbit list, minimize, restore, maximize, unmaximize, close, minimize all, restore all, close all and undo. It sees only opaque card IDs, kinds, titles, views and the needs-attention flag, never card contents. It can minimize a card that needs you but can't close it (`needs_user`), and `undo` reverses only closes the assistant made. Say "close the checklist", "make the chart bigger", "minimize everything" or "clear all cards".

Accessibility: every control has a text label that includes the card title; TalkBack custom actions and VoiceOver actions expose minimize, maximize and close; the undo message is a polite live region; no animation under reduced motion.

The deck rules are one pure model per platform (`card-deck.ts`, `CardDeck.kt`, `CardDeck.swift`) that replays `shared/fixtures/card-deck.json`. That fixture is generated by `scripts/generate-card-deck-fixture.py`, the reference model: change a rule there, regenerate, then make every platform pass.

Cards are presentation in the current account's workspace. The deck is not a saved conversation history or a synchronized task database. Notes, checklist checkmarks, card order, views and closes are local and disappear when that workspace is recreated or the account signs out. Reconnecting or stopping voice does not itself clear the visible deck. Saved reminders persist in the shared backend and can be shown again by asking.

## Card structure

Every card on every client has a fixed header (icon, eyebrow, title and the maximize, minimize and close buttons) and a body that scrolls inside the card. A card that has a footer keeps it fixed under the body. Only the Google Maps cards (places, route, weather) have one: "From Google Maps", the **About Google content** button and the source links. Other cards have no footer area at all. The rule lives in `MapsSourcesFooter` (macOS and iOS), `MapsSourcesFooter` in `GoogleCards.tsx` (web) and `GoogleModel.cardHasFooter` (Android).

## Layout and pop-open
Cards share one stage with the orb (spec: `.kiro/specs/card-layout/`). New cards pop out of the Orbit logo into a slot, and minimized or closed cards shrink back into it. Slots come from `shared/config/card-layout.json`; the reference model is `scripts/generate-card-layout-fixture.py`, replayed by `card-layout.ts`, `CardLayout.kt` and `CardLayout.swift`.
| Class | Window | Orb | Slots (fill order) |
| --- | --- | --- | --- |
| XL3 | width 1280+ and height 760+ | Centered, never shrinks | right-upper, left-upper, right-lower, left-lower (two big cards per side) |
| L2 | width 900+ | Centered; 180 in a window narrower than 960 | right-upper, left-upper, right-lower, left-lower |
| L1 | height under 520 and room for two cards beside the orb | Centered | right, left |
| M | width 600–899, including a portrait tablet | Horizontally centered near the top | Two columns below the orb |
| S | width under 600 | Docked at the top, 76 size; reply on one line beside it | One full-width slot |
Cards pop out of the orb's center and travel to the far left and right edges of the screen: on XL3, L2 and L1 the left column starts 24 px from the left edge and the right column ends 24 px from the right edge, leaving the space around the orb clear. Every card is an independent, full card; cards never attach to each other or collapse into header strips.

- **Full screen:** when every slot is taken, a new card goes to the slot whose front card is calmest (doesn't need the user), then oldest. It is offset 40 px per level toward the orb and down (up near the bottom), and is never placed over the orb zone. On S (phones), where there is no room beside the card, each later card starts 40 px lower and is that much shorter (at most half the slot), so every earlier card's header stays visible.
- **Front card:** pressing anywhere on a card brings it to the front without moving it. The newest card is on top until another card is pressed or dragged.
- **Dragging:** on web and macOS, drag a card by its header (not its buttons) to put it anywhere on the stage. On release it stays at that spot, comes to the front and gives up its slot, so the next new card can use the slot. A dragged card is kept inside the stage when the window shrinks, and keeps its spot across layout classes. It may be dropped over the orb, since the user chose that spot. Positions are session-only, and minimizing or closing a card forgets them.
- **Maximize:** while a card is maximized, the orb docks at the top center and dragging is off. Reduced motion replaces the pop with a short fade.

Cards are sized so that exactly four (two per side) fit on XL3 and L2 without overlapping: width is 34% of the window, up to 560, and limited by the space beside the orb; height is 45% of the window on XL3 (up to 560) and 44% on L2 (up to 520). The fifth card is the first to overlay an older one. Every placed card stays open.

Platform gaps:
- Android uses the same layout model (cascade, press to raise) but has no drag gesture yet. `TaskCardStore.move` exists so the store stays in step with the other clients.
- There is no keyboard alternative for dragging on any client. Cards are always placed automatically, so dragging is optional.

## Presentation contract and extension points

**macOS look.** Cards use one design system, `frontends/macos/Orbit/Design/OrbitCardStyle.swift`, built on the `shared/design/glass.json` tokens:
- **Shell:** an 18 pt continuous-corner shell, drawn with Liquid Glass (`glassEffect`) on macOS 26 and later and a material fallback on earlier versions. The shell has a lit top edge tinted by the card's state.
- **Controls:** capsule glass buttons, with `.orbitPrimary()` for a card's main action and `.orbitDestructive()` for Disconnect. Checkboxes and fields use the same system. `TaskCardsView` applies these styles to every card body, so feature views shouldn't set system button, toggle or field styles.
- **Grouping:** each account, notice or change sits in its own inset group (`orbitInset`), and status labels are `OrbitBadge`s.
- **Preview:** `ORBIT_STAGE_SAMPLE=accounts Orbit.app/Contents/MacOS/Orbit --check-stage` renders sample account cards to `/tmp/orbit-stage.png`. The offscreen render can't draw glass, scroll views or text fields.


`shared/config/card-tool.json` defines `show_task_card`. Its request contract is in `shared/schemas/task-card.schema.json`: `kind` (`note`, `checklist`, or `chart`), a plain-text `title` up to 120 Unicode code points, a `body` up to 1,200, and up to twelve checklist strings of at most 200 code points each. A checklist requires items; notes and graphs have no checklist items. A chart requires the bounded declarative `chart` object described in [graphs](graphs.md). Whitespace-only text, extra fields, and malformed types are rejected before a card is added. Successful tool results say `displayed`, `localOnly: true`, and `externalActionExecuted: false`.

The model cannot provide reminder/Google action IDs, action handlers, trusted status badges, raw HTML, executable links, or arbitrary buttons in a presentation request. All strings are rendered as text. Reminder cards are projected by client code from actual owned tool results, not from generated card payloads. Successful tool-call IDs are deduplicated by the Live controller, so replaying a call does not append duplicate cards. Updates to one reminder reuse its card.

The client renderers are `TaskCards.tsx`, `TaskCardsView.swift`, and `TaskCards.kt`; each has a small card store and trusted internal card kinds. Add future service cards through an explicit trusted result adapter plus a native renderer and locally registered actions. Calendar, Gmail, Google Chat, Docs, and Sheets are implemented through the separate [Google Workspace gateway](../integrations/google-workspace.md), which supplies trusted provider cards. Slack and Maps remain planned. Chrome uses its separate [local browser-action flow](../integrations/browser-actions.md#browser-request-flow). Do not present a generated plan as evidence that one of those services was queried or changed.

## Validation

Web: `npm run build`, `npm run test:cards` (includes the shared deck fixture, 300 random deck runs and `manage_cards` safety), `npm run test:card-controls` (the real cards, shelf and undo in a DOM), `npm run test:card-layout` (the shared layout fixture, random layouts and the stage DOM; `node scripts/check-card-layout-browser.mjs` runs it in real Chrome and saves screenshots to `.cache/layout/`), `npm run test:assistant`, and `npm run test:reminders` from `frontends/web/`. Checks cover malformed/forged payload rejection, local checklist toggling, owned reminder projection, update/call deduplication, pagination, deck bounds, dismissal, and the existing voice/text lifecycle.

Native Mac: `./scripts/run-macos.sh --check-cards` builds and runs a real Firebase Live request through the native controller. It verifies a generated checklist, spoken PCM, and transcript with microphone capture off and diagnostic playback muted. It creates no real reminder and executes no provider action. Android's `CardDeckTest.kt` and `scripts/check-card-deck.swift` replay the same deck fixture. Android builds with `./scripts/run-android.sh --build-only`; phone interaction and notification acceptance still require a connected device.

Presentation card state is session-local. The Workspace gateway stores Google connections/actions separately; provider payloads follow its retention rules. Optional Memory stores conversation turns and facts under its own retention and encryption rules. The [Firebase function-calling guide](https://firebase.google.com/docs/ai-logic/function-calling) describes the model-to-client tool exchange; presentation remains distinct from action execution.
