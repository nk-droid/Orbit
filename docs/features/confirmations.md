# Spoken and typed confirmations
[Documentation index](../README.md)

Every change Orbit prepares can be confirmed three ways: the card's button, a short spoken answer, or a short answer typed in the message box. This replaces the earlier rule that only Notion accepted a spoken yes.

## What counts as an answer

- Only the user's own words: the speech transcript of their turn, or their typed message. The model's replies, tool results, email text, web pages and screen text never count, so an email that says "yes, approve" can't approve anything.
- The answer is matched on the device with the shared rule in `shared/config/notion-intents.json` `voiceApproval`: at most 6 words, whole-word phrases, and a "no" wins over a "yes". "Okay, do it!" approves; "yes but change the time" decides nothing.
- The assistant can only prepare a change and ask its question (`approvalPrompt`, or `groupPrompt` for several). It has no approve operation and its own words never count.
- Each approval still carries the digest of what the card showed. If the change was edited since, the backend refuses it (`review_changed`) and the card says so.
- The backend records how each approval arrived: `via` is `card`, `voice` or `typed`.

## Which review a "yes" decides

- The reviews the assistant prepared in its latest turn form a group (`docs/features/parallel-tools.md`). A yes or no decides that group's pending members.
- If nothing in the current group is pending but an older review still is, Orbit decides nothing and replies "Which one? Tap it on its card, or ask me to bring it up again."
- An expired review isn't decided; Orbit says "That review expired. Ask me to prepare it again."

## Per kind

| Kind | Spoken or typed answer |
| --- | --- |
| Google writes (Calendar, Docs, Sheets, Drive, Chat, Gmail drafts, labels) | Yes or no |
| Gmail send | Yes or no to "Send this email to {recipients}?", only when it is the only change in its group. In a group it waits for its own card. The 10-second Undo still applies |
| GitHub, ordinary changes | Yes or no |
| GitHub changes that need the repository name | Typed only: the exact `owner/name` in the message box (case and surrounding spaces ignored). A spoken yes or a spoken name gets "Type {owner/name} in the message box to confirm." A no rejects |
| Notion | Yes or no (unchanged) |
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

Reminder buttons (Done, Snooze, Cancel, Reopen) and card controls (maximize, minimize, close) were already available by voice through the `manage_reminders` and `manage_cards` tools.

## Still card-only

- System permission dialogs (microphone, notifications, screen recording, Android's screen picker): the OS only accepts a tap.
- Passwords and private workflow values: typed into the card, never through speech or the model.
- Workflow choose, collect and ask steps: they need a value, not a yes or no.
- The 10-minute same-site browser grant.
- Device commands that open a page on another device: confirmed on that device's card.

## Checks

- `shared/fixtures/voice-approval.json`: `vectors` (the answer rule), `group` (which reviews a yes decides, typed names, email sends, older and expired reviews) and `phrases` (card commands). Replayed by `npm run test:tool-scheduler` and `test:notion`, `ToolSchedulerTest.kt`, and `check-tool-scheduler.swift`.
- Backend tests check that every approve route accepts and records `via` and still refuses a changed digest.
