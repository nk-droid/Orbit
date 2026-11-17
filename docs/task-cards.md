# Contextual task cards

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
    Presentation --> Deck["Current workspace deck; at most eight cards"]
    ReminderCard --> Deck
    GoogleCard --> Deck
    Deck --> Visible["Visible cards"]
    Visible -->|"Minimize"| Shelf["In background shelf"]
    Shelf -->|"Restore"| Visible
    Visible -->|"Dismiss or clear"| Remove["Remove presentation from this workspace"]
```

Dismissing a card does not delete a reminder or cancel an already executing Google action. Presentation/checklist state is not saved conversation history or cross-device card sync. Reconnecting voice keeps the deck; signing out or recreating the workspace clears it.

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
| Action result | A real reminder error or revision conflict | Shows the reason; an inline conflict offers **Use latest saved version** |

Reminder titles, due dates, timezones, status, and pending changes are rendered from the current reminder store. They update as the reminder syncs or changes on another device. An item with a pending local operation stays visibly pending; an offline copy is labeled as a device copy. Notification delivery remains subject to the device's settings and [reminder limits](reminders.md). Card buttons use the displayed reminder ID and revision and the same authenticated operation pipeline as voice/text tools. A stale revision cannot silently overwrite another device.

Each card also offers **Minimize**, which puts it on an **In background** shelf. Restoring it returns it to the visible deck; checklist state and account/task bindings are retained. Backend refreshes keep minimized cards in the shelf. These controls do not modify the underlying task.

Cards are presentation in the current account's workspace, with at most eight retained and the newest shown first. The deck is not a saved conversation history or a synchronized task database. Notes, checklist checkmarks, card order, and dismissals are local and disappear when that workspace is recreated or the account signs out. Reconnecting or stopping voice does not itself clear the visible deck. The overflow menu offers **Clear task cards**. Dismissing a reminder card or evicting an old card never deletes/cancels its underlying reminder. Saved reminders persist in the shared backend and can be shown again by asking.

## Presentation contract and extension points

`shared/config/card-tool.json` defines `show_task_card`. Its request contract is in `shared/schemas/task-card.schema.json`: `kind` (`note`, `checklist`, or `chart`), a plain-text `title` up to 120 Unicode code points, a `body` up to 1,200, and up to twelve checklist strings of at most 200 code points each. A checklist requires items; notes and graphs have no checklist items. A chart requires the bounded declarative `chart` object described in [graphs](graphs.md). Whitespace-only text, extra fields, and malformed types are rejected before a card is added. Successful tool results say `displayed`, `localOnly: true`, and `externalActionExecuted: false`.

The model cannot provide reminder/Google action IDs, action handlers, trusted status badges, raw HTML, executable links, or arbitrary buttons in a presentation request. All strings are rendered as text. Reminder cards are projected by client code from actual owned tool results, not from generated card payloads. Successful tool-call IDs are deduplicated by the Live controller, so replaying a call does not append duplicate cards. Updates to one reminder reuse its card.

The client renderers are `TaskCards.tsx`, `TaskCardsView.swift`, and `TaskCards.kt`; each has a small card store and trusted internal card kinds. Add future service cards through an explicit trusted result adapter plus a native renderer and locally registered actions. Calendar, Gmail, Google Chat, Docs, and Sheets are implemented through the separate [Google Workspace gateway](google-workspace.md), which supplies trusted provider cards. Slack and Maps remain planned. Chrome uses its separate [local browser-action flow](browser-actions.md#browser-request-flow). Do not present a generated plan as evidence that one of those services was queried or changed.

## Validation

Web: `npm run build`, `npm run test:cards`, `npm run test:assistant`, and `npm run test:reminders` from `frontends/web/`. Checks cover malformed/forged payload rejection, local checklist toggling, owned reminder projection, update/call deduplication, pagination, deck bounds, dismissal, and the existing voice/text lifecycle.

Native Mac: `./scripts/run-macos.sh --check-cards` builds and runs a real Firebase Live request through the native controller. It verifies a generated checklist, spoken PCM, and transcript with microphone capture off and diagnostic playback muted. It creates no real reminder and executes no provider action. Android builds with `./scripts/run-android.sh --build-only`; phone interaction and notification acceptance still require a connected device.

The original presentation-only card feature adds no persisted conversation history. Google connection/action tables and OAuth are now introduced separately by the Workspace gateway; provider payloads follow its retention rules. The [Firebase function-calling guide](https://firebase.google.com/docs/ai-logic/function-calling) describes the model-to-client tool exchange; presentation remains distinct from action execution.
