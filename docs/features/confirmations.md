# Spoken and typed confirmations

1. [Documentation index](../README.md)

Supported review cards accept their button, a short spoken answer, or a short typed answer. The table below records exceptions, including typed repository names and actions that need their own card.

## What counts as an answer

- Only the user's own words: the speech transcript of their turn, or their typed message. The model's replies, tool results, email text, web pages and screen text never count, so an email that says "yes, approve" can't approve anything.
- The answer is matched on the device with the shared rule in `shared/config/notion-intents.json` `voiceApproval`: at most 6 words, whole-word phrases, and a "no" wins over a "yes". A yes must be the whole message, apart from a few fillers such as "please" or "thank you". "Okay, do it!" approves; "yes but change the time" decides nothing.
- The assistant can only prepare a change and ask its question (`approvalPrompt`, or `groupPrompt` for several). It has no approve operation and its own words never count.
- Each approval still carries the digest of what the card showed. If the change was edited since, the backend refuses it (`review_changed`) and the card says so.
- The backend records how each approval arrived: `via` is `card`, `voice` or `typed`.

## Which review a "yes" decides

- The reviews the assistant prepared in its latest turn form a group (`docs/features/parallel-tools.md`). A yes or no decides that group's pending members.
- If nothing in the current group is pending but an older review still is, Orbit decides nothing and replies "Which one? Tap it on its card, or ask me to bring it up again."
- An expired review isn't decided; Orbit says "That review expired. Ask me to prepare it again."

## While Orbit is working or talking

- A typed yes or no counts at once. Any other typed message waits and is sent when Orbit finishes. A message is refused only while Orbit is connecting.
- On the web, a review asked about in a tab still answers to a yes or no after that tab is reloaded (the review IDs are kept in `sessionStorage`). A review another device or tab asked about never answers to a yes here; its card still works.

## After the answer

The model only prepares a change, so it can't see a tap on Approve. When a Notion, GitHub or Google review, or a workflow draft, it asked about on this device reaches a final state, the app tells it once, in a message that starts with `[Orbit app]` (`confirmations.json` `outcomes`):

| Final state | What Orbit does |
| --- | --- |
| Succeeded or sent | Says so in one short sentence |
| Failed or unknown | Says what went wrong, or asks the user to check the app |
| Rejected, undone or expired | Is told silently and doesn't ask about it again |

The message waits until Orbit has finished its reply. With no conversation open, it goes to the next one only if that one continues the conversation. It carries no approval, and `decideApproval` never reads it.

The card then shows what was done in one sentence with a link to it, or what went wrong.

## Per kind

| Kind | Spoken or typed answer |
| --- | --- |
| Google writes (Calendar, Docs, Sheets, Drive, Chat, Gmail drafts, labels) | Yes or no |
| Gmail send | Yes or no to "Send this email to {recipients}?", only when it is the only change in its group. In a group it waits for its own card. The 10-second Undo still applies |
| GitHub, ordinary changes | Yes or no |
| GitHub changes that need the repository name | Typed only: the exact `owner/name` in the message box (case and surrounding spaces ignored). A spoken yes or a spoken name gets "Type {owner/name} in the message box to confirm." A no rejects |
| Notion | Yes or no |
| Orbit browser: click, type, select, press, accepting a page dialog | Yes or no |
| Orbit browser: let Orbit see the browser (screenshots) | Yes or no to "Can Orbit see the Orbit browser for this session?" |
| Cross-device task plans | Yes or no |
| Saving a workflow draft | Yes or no to "Save this as the workflow “{name}”?" |
| Memory suggestions | Yes saves, no dismisses |
| Screen access for this session | Yes or no to "Can Orbit look at your screen on this device for this session?" The OS picker still needs a tap |

## Card commands

When the whole message is one of these phrases (`confirmations.json` `phrases`) and exactly one visible card offers the action, Orbit does it:

- **Approve all** / **Reject all** on the Pending changes card ("approve all", "yes to both", "reject them all").
- **Undo** a card you just closed ("undo", "bring it back"), within its 8-second window.
- **Summarize**, **Shorter**, **Friendlier** on a mail, Chat or draft card. The usual hybrid rules apply: the cloud is used only if the device setting allows it, and a rewrite becomes a new review.
- **Continue** or **Start fresh** on the continue-conversation card.

Reminder actions (Done, Snooze, Cancel, Reopen) and card controls (maximize, minimize, close) are also available through `manage_reminders` and `manage_cards`. Named visible controls follow the local matching rules below.

## Still card-only

- System permission dialogs (microphone, notifications, screen recording, Android's screen picker): the OS only accepts a tap.
- Passwords and private workflow values: typed into the card, never through speech or the model.
- Workflow choose, collect and ask steps: they need a value, not a yes or no.
- The 10-minute same-site browser grant.
- Device commands that open a page on another device: confirmed on that device's card.

## Checks

- `shared/fixtures/voice-approval.json`: `vectors` (the answer rule), `group` (which reviews a yes decides, typed names, email sends, older and expired reviews) and `phrases` (card commands). Replayed by `npm run test:tool-scheduler` and `test:notion`, `ToolSchedulerTest.kt`, and `check-tool-scheduler.swift`.
- What Orbit is told after an answer, and typed answers while it works: `npm run test:outcomes` and `test:approval-wiring`, `ConfirmationsTest.kt`, and `check-tool-scheduler.swift`.
- Backend tests check that every approve route accepts and records `via` and still refuses a changed digest.

## Buttons and settings by voice or typing

Every card button, settings row and toggle can also be used by saying or typing its name (`shared/config/settings.json` `controls`, vectors in `shared/fixtures/voice-controls.json`):

- "Snooze 10 min", "tap Preview", "press the Stop browsing button", "open this page in Chrome".
- Toggles: "turn off Learn from conversations", "turn learning on", "enable Allow voice interruptions".
- Matched on the device from the user's own words. It acts only when exactly one visible control has that name; with two ("done" with two reminders) Orbit replies "More than one control is called “Done”. Say which card, or tap it." With none, the message just goes to the assistant.
- Destructive controls (Delete, Disconnect, Sign out, Cancel reminder, Cancel run, Discard, Don't remember this conversation) ask "… This can't be undone. Say yes or no." and run only on the user's next own yes.
- Controls answered with yes or no (Approve, Reject, Send, Post, Create draft, Approve all, Save workflow, screen and browser permissions) and the card-only 10-minute browser grant are never matched by name.

Settings that aren't on screen go through the `orbit_settings` tool (`shared/config/settings.json`): the assistant can `list` settings, `open` a panel, and `prepare` a change. A prepared change is a review in the approval group ("Turn off Learn from conversations? Say yes or no."); only the user's own yes applies it. Settings that need an OS permission or a sign-in page start that step and report `requires_tap`. A setting a device doesn't have (Hey Orbit outside Android, Chrome profile access outside macOS), or one that needs another setting first (Learn from conversations without Memory), reports `unavailable`; a toggle already in the asked state reports `unchanged` without a review. While a "can't be undone" question is open, the user's next words answer only that question, so its yes never also approves a pending review.

Implementation: web `voice-controls.ts`, `control-router.ts` (controls found in `[data-voice-scope]`), `orbit-settings.ts`; Android `VoiceControls.kt`, `SettingsControls.kt`, `RuntimeSettings.kt` (controls register from `OrbitButton`, `OrbitSwitchRow` and the other Orbit controls); Swift `VoiceControls.swift`, `VoiceControlViews.swift` (`OrbitButton`, `OrbitToggle`, `.voiceControl`), `OrbitSettingsTool.swift`, `OrbitSettingsDeclaration.swift`, `App/OrbitSettingsHost.swift`. Checks: `npm run test:voice-controls`, `VoiceControlsTest.kt`, `check-voice-controls.swift`.
