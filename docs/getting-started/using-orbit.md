# Use Orbit after setup

1. [Documentation index](../README.md)
2. [Complete setup](running.md)
3. [Account and onboarding reference](onboarding.md)

Start the shared backend and the client you want to use. Sign in with a verified Orbit account. The same account on another device gives access to its shared reminders, tasks, connections and opt-in Memory; the backend must be reachable from both devices.

## First launch

1. Choose signup, enter your email and a manually typed password, and open the verification email. Return to Orbit and refresh verification.
2. Complete guided setup or select **Set up later**. You can reopen it with **Set up Orbit again** in Settings.
3. On the main screen, type a simple question. Typing starts speaker playback and leaves the microphone off.
4. To speak, tap the orb or microphone, allow microphone access and ask a question. The state moves through Connecting, Listening, Working and Speaking according to audio/session events.
5. Choose **End conversation** when finished. This releases the microphone, playback and Live session. Returning to the app does not automatically restart recording.

The account menu opens Settings and Conversation. **Settings → Connections** opens your Google, Notion and GitHub accounts, saved workflows and the Orbit browser. Features appear as cards on the same workspace. A provider's missing-configuration message means the operator must finish that provider's setup; repeating the voice request does not create credentials.

## Check your setup with example requests

Use data and resources you own. Read the actual cards and result states before relying on a completed action.

| Feature | Try | Expected result |
| --- | --- | --- |
| Typed conversation | `What is 7 times 8?` | A reply/caption, with no microphone permission request |
| Voice | Start the mic and ask a short question | Captured input receives a spoken reply; End conversation stops it |
| Reminder | `Remind me to stretch in ten minutes` | A reminder with device-local due time, local save and sync status |
| Reminder list | `List my reminders` | Account-owned reminder cards, not Google Calendar events |
| Task plan | `Make a plan to pack a bag and remind me tomorrow at 8 am` | A draft with checklist/reminder steps; review/approve before consequential steps run |
| Presentation | `Show a checklist for packing a bag` | A session card with checklist controls |
| Chart | `Show an illustrative bar chart of 3, 5 and 8 for A, B and C` | A labelled illustrative chart, rendered locally from generated data |
| Google account | `List my Google connections` | Connected account labels/status; choose one explicitly if ambiguous |
| Gmail | `Find unread email in my Work account` | Real result cards from the selected connected account |
| Drive | `Find PDF files in my Google Drive` | A sourced file list; preview content stays in its card |
| Calendar | `Show today's events in my Work account` | Real events using the request's device timezone |
| Maps | `What is the weather in Bengaluru?` | A Maps weather card with attribution; no location permission needed for a named city |
| Notion | `Find my Launch plan page in Notion` | A read result from the connected workspace |
| GitHub | `Read issue 1 in OWNER/REPOSITORY` | Repository/issue result from the connected GitHub account, if it has access |
| Orbit browser | `Open https://example.com in the Orbit browser and tell me the page title` | A separate server-browser card and actual page result |
| Local Chrome | `Open https://example.com in Chrome` | Platform launch or a user-controlled handoff; this does not read the page |
| Memory | With Memory enabled, `Remember that I prefer tea` | An evidence-checked saved fact or a suggestion requiring your confirmation |
| Cross-device | `Show a note saying Hello on my Mac` | Delivery status and a card on your active Mac; the sender does not claim delivery before a result |

Google requests may require selecting an account; Notion/GitHub need their own connection. A result can be empty because the connected account has no matching data. Use a known test resource before diagnosing that as a failure.

## Reviews and voice controls

Reads normally run immediately. Writes, task-plan approval, workflow saves and other consequential actions produce review cards. Inspect the target, account, proposed text/fields and warnings. Supported reviews accept the card control or your own short spoken/typed yes/no; the model cannot approve them.

- Only your own input counts. A model reply, email, tool result or web page containing “yes” cannot approve a change.
- Several reviews from one assistant turn can form a **Pending changes** group. **Approve all** excludes changes needing their own confirmation.
- GitHub high-tier actions need the exact repository `owner/name` typed by you. Speaking that name is not the typed confirmation.
- Gmail sends need their own confirmation and retain the configured undo window; choose Undo during that window to cancel.
- A stale/expired review needs to be prepared again. An unknown external outcome needs checking, not an automatic retry.
- OS permission prompts, private workflow values, passwords, choice/value steps and receiving-device page-opening approval require their direct controls.

You can name one visible control, such as `Snooze 10 min`, `Preview` or `Stop browsing`. It runs only when that control is unambiguous. Duplicate names require specifying the card or using its button. Destructive controls ask for a separate confirmation. Settings requests use `orbit_settings` to prepare a change and ask for your decision. See [confirmations](../features/confirmations.md) for the exact exceptions.

## Notifications and synchronization

Open Settings and enable notifications on each device you want to alert. Android also offers precise-timing access. Create a short future reminder and wait for an actual notification; a saved record does not prove the OS delivered it.

The clients keep account-bound reminder/task outboxes for offline changes already prepared. Open clients synchronize with the backend. There is no background cloud-push service that instantly retracts a notification on a closed device. Web notifications require the page to stay open; native OS delivery is subject to permissions, Focus/battery settings and device state.

For a cross-device check, sign in to two clients with the same account, create a reminder on one, and verify it appears on the other. Device-command targets must have Orbit running. Opening a page on a target Mac waits for approval on that Mac. See [reminders](../features/reminders.md), [task plans](../features/task-continuation.md) and [device commands](../features/device-commands.md).

## Memory and local inference

Memory is off by default. Enable it in **Settings → Memory** after configuring backend encryption. Inspect saved facts there, edit/pin as needed, and use the delete controls when you finish a test. Conversation turns are retained for 24 hours; continuation is offered within the configured two-hour window. **Learn from conversations** separately controls automatic learning from your own words.

**Use the cloud when this device can't run it** applies to short tasks: learning, summaries, draft rewrites and titles. It does not turn the cloud Live conversation into an offline assistant. A summary/rewrite shows **On this device** or **In the cloud**. Turning fallback off makes unsupported/over-budget local tasks refuse without sending that task to the cloud.

With a ready local model, web and Apple clients can capture a typed reminder draft when Live cannot connect. Save queues the operation, and the card reports pending sync until acknowledged. Android has no offline reminder parser. See [hybrid features](../features/hybrid-inference.md).

## Private screen awareness

Available on desktop Chrome web, supported Android configurations and macOS. iPhone/iPad screen requests explicitly report unavailable.

1. Type “See my screen” for one look or “Watch my screen” to keep watching. Orbit recognizes a typed request like this on the device and opens the local panel. You can also ask by voice or use the screen step of **Set up Orbit again** in Settings. For a private question, type it in the panel rather than saying it during cloud conversation.
2. Prepare/check the local model. Chrome and Android Nano downloads require a user gesture; other Android phones can install the verified FastVLM model. Mac needs Apple Intelligence ready.
3. Approve Orbit's session request, then choose the screen/window/tab/app in the OS picker. Preparing a model is not permission to capture.
4. Cloud voice stops before local analysis; Android also disarms Hey Orbit. Read the answer in the private panel. Mac uses OCR text and cannot interpret visual chart shapes or pictures.
5. **Done · keep screen access** clears local text/pauses analysis while retaining the session source/approval. **Stop screen access** revokes it and releases the source. Use Stop when finished sharing.

Screen images, OCR, local questions and answers do not enter Live, backend sync, Memory or provider tools. Failure stays local; there is no cloud fallback. See [screen setup and limits](../features/screen-awareness.md).

## Saved workflows

Perform a small supported task once, such as browsing a public page and creating a reminder. Ask to save that activity as a named workflow. Inspect the draft's steps, sites, accounts, parameters and approval marks. Enter private values directly in the card and save through its control or supported save confirmation.

Ask `Run WORKFLOW_NAME`. The run card reports whether it needs a value, choice, approval, browser guidance or a device. Resume from the relevant control; an assistant cannot invent a private value or approve its own action. File upload/selection is provided on web; other clients can list stored files. See [workflows](../features/workflows.md).

## Platform behavior during use

| Client | Voice/session behavior |
| --- | --- |
| Web | Hiding the tab stops voice; reopen and provide explicit input |
| Android | Backgrounding stops voice unless Background conversation is explicitly enabled. Hey Orbit is an optional local wake listener with an ongoing Stop notification |
| macOS | Switching windows keeps an active conversation; hide/close, lock or sleep stops it |
| iOS | Backgrounding stops voice; locked-screen continuation is pending |

Before leaving a shared computer, stop screen access and listening, then sign out. Sign-out stops local sessions and clears visible private state; deleting synced records uses their dedicated controls. A prompt about unsent edits requires deciding whether to discard them or finish synchronization.
