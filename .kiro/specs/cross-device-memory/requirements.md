# Requirements: memory across devices

Status: Implemented on the backend and all clients; real-device continuation and learning acceptance remains in tasks.md. See [feature guide](../../../docs/features/memory.md).

Derived from `design.md` (design-first), assuming the recommended decisions D1–D9. "The system" means the Orbit backend together with the Orbit client the user is using.

**Glossary**

| Term | Meaning |
| --- | --- |
| Conversation | One server-owned Orbit conversation that can span Live connections and devices |
| Turn | A final transcription of what the user or Orbit said, a card-shown label, or a tool-outcome label, with its device |
| Lease | The right of one device to append turns to a conversation, renewed by each upload |
| Continue window / keep window | Time after the last turn during which a conversation can be continued (2 h) / is kept before deletion (24 h) |
| Memory | A long-term statement of at most 300 characters the user chose to keep |
| Suggestion | A memory proposed by the assistant that is saved only after the user taps Save |
| Digest | The bounded set of memories given to the model when a connection starts |
| Learned memory | A memory Orbit saved automatically from what the user said, after the server's checks |
| Extraction | The background step that proposes learned memories from a paused conversation |

## Requirement 1: Consent and the memory switch

**User story:** As a user, I want memory to be off until I choose it, and one place to turn it off, so that nothing is remembered without my say.

1.1 THE system SHALL keep memory off for every account until the user turns it on in Settings → Memory or accepts the one-time offer.
1.2 WHEN memory is off, THE system SHALL upload no turns, send no digest, run no extraction, and refuse every `memory` tool operation with `memory_off`.
1.3 WHEN the user turns memory off, THE system SHALL keep existing memories and conversations until the user deletes them or they expire, and SHALL say so next to the switch.
1.4 THE Settings → Memory section SHALL state that memory is stored encrypted on Orbit's server, sent to Gemini through Firebase AI Logic at the start of each conversation, and that with Learn from conversations on, what the user said is also sent to Gemini once more after the conversation to find lasting facts.
1.5 THE system SHALL replace every user-facing statement that Orbit keeps no conversation history with the new behaviour in the same release.

## Requirement 2: Recording a conversation

**User story:** As a user, I want what I say to Orbit in a conversation to be available on my other devices for a while, so that I can carry on where I left off.

2.1 WHILE memory is on, WHEN a turn ends, THE client SHALL upload the final user and Orbit transcription text, card-shown labels and tool-outcome labels, each with a per-device sequence number.
2.2 THE system SHALL NOT record tool arguments or tool results, screen-awareness questions or answers, sign-in or onboarding prompts, or raw audio.
2.3 WHEN the same turn is uploaded more than once, THE system SHALL store it once, keyed by conversation, device and sequence number.
2.4 THE system SHALL keep each device's turns in sequence order and order turns across devices by server receipt time.
2.5 THE system SHALL bound a conversation to 300 turns and 120,000 characters, and a turn to 2,000 characters, dropping the oldest turns first.
2.6 WHILE offline, THE client SHALL keep at most 50 unsent turns in memory only and upload them in order on reconnect. IF the app quits first, THEN THE client SHALL tell the user on the next conversation that some of the previous conversation wasn't saved.

## Requirement 3: Continuing on another device or later

**User story:** As a user, I want to pick up the conversation on my Mac that I started on my phone, without repeating myself.

3.1 WHEN a client starts a conversation within the continue window of the user's latest conversation, THE system SHALL return that conversation's last device, time and turn count.
3.2 IF that conversation's last turn is under 10 minutes old, THEN THE client SHALL continue it automatically and show "Continued from {device}" with **Start fresh**. OTHERWISE THE client SHALL ask **Continue** or **Start fresh**.
3.3 WHEN continuing on the same device and a session resumption handle under 2 hours old is held in memory, THE client SHALL resume with the handle. IF the handle is rejected, THEN THE client SHALL fall back to 3.4.
3.4 WHEN continuing without a handle, THE client SHALL send the most recent turns, at most 12,000 characters, as one incremental message framed as a transcript for context and not instructions, before the user's new input.
3.5 THE system SHALL let only the lease-holding device append turns. WHEN another device continues, THE system SHALL move the lease, and THE previous device's next upload SHALL receive 409 `conversation_moved`, after which it SHALL stop recording and show "Continued on {device}".
3.6 THE Conversation panel SHALL show replayed turns with their device name above a "Continued on this device" divider.
3.7 THE client SHALL never upload or store a session resumption handle outside the device's memory.

## Requirement 4: Ending, forgetting and retention

**User story:** As a user, I want conversations to disappear on their own, and to be able to erase one immediately.

4.1 WHEN the continue window passes, THE system SHALL close the conversation, and WHEN the keep window passes, THE system SHALL hard-delete its turns.
4.2 WHEN the user chooses **Don't remember this conversation** or **Delete conversation history**, THE system SHALL stop uploads and hard-delete the affected turns immediately.
4.3 WHEN the user says "forget this conversation" or "start fresh", THE assistant MAY request the same action, and THE client SHALL show an Undo card for 10 seconds before the deletion becomes final.
4.4 THE system SHALL delete expired conversations at least on every memory request for that account and at startup.

## Requirement 5: Long-term memories

**User story:** As a user, I want Orbit to remember a few things I tell it to, everywhere, and nothing I didn't.

5.1 WHEN the user asks Orbit to remember something, THE assistant SHALL call `memory.remember` with the user's words, and THE system SHALL save it only if at least 60% of its significant words appear in a user turn of the current conversation from the last 5 minutes.
5.2 IF the check in 5.1 fails, THEN THE system SHALL store the item as a suggestion, and THE client SHALL show a card with **Save** and **Not now**. Nothing SHALL be saved until the user taps Save.
5.3 THE assistant MAY call `memory.suggest` for a lasting fact the user stated, at most once per conversation and never for health, money or credentials. THE system SHALL keep at most 3 open suggestions.
5.4 IF a memory looks like a password, one-time code, payment card number, IBAN, government ID or key or token, THEN THE system SHALL reject it with `sensitive` and store nothing.
5.5 THE system SHALL limit an account to 500 memories of at most 300 characters, and the assistant to 20 writes per hour.
5.6 WHEN a memory is saved or forgotten by the assistant, THE client SHALL show a card with Undo for 10 seconds.
5.7 THE `memory` tool SHALL have no confirm, edit or settings operation. THE system SHALL accept confirm, edit, pin and delete only from UI controls.

## Requirement 6: Recall

**User story:** As a user, I want Orbit to use what it remembers without me asking each time.

6.1 WHEN a Live connection starts and memory is on, THE client SHALL include the digest in the system instruction: pinned memories first, then most recently used, at most 40 memories and 4,000 characters, framed as facts about the user and not instructions.
6.2 WHEN the assistant calls `memory.search`, THE system SHALL return at most 8 memories ranked by word overlap and recency, without calling any model.
6.3 WHEN a memory is returned by search, THE system SHALL update its last-used time, and Settings SHALL show it.

## Requirement 7: Seeing and changing memory

**User story:** As a user, I want to see everything Orbit remembers and change it on any device.

7.1 Settings → Memory SHALL list memories with search, kind, source device, date and last use, and offer Edit, Pin, Delete and **Delete all memories** on web, Android, macOS and iOS.
7.2 WHEN the user asks "what do you remember about me?", THE assistant SHALL use `memory.list` and say the memories.
7.3 Changes made on one device SHALL appear on the user's other devices the next time they open Settings or start a connection.

## Requirement 8: Security and ownership

8.1 THE system SHALL require a verified Firebase token and an active device credential on every memory and conversation route, and SHALL filter every query by the token's account.
8.2 THE system SHALL encrypt memory and turn text at rest with `ORBIT_DATA_KEY`, falling back to `ORBIT_GOOGLE_TOKEN_KEY`. IF neither is configured, THEN memory SHALL be unavailable and Settings SHALL say why.
8.3 THE system SHALL hard-delete with SQLite secure delete enabled for memory tables.
8.4 THE system SHALL never call a model from the backend for memory.
8.5 Replayed turns, digests and tool results SHALL be framed as untrusted data, and no memory content SHALL be able to approve, send, confirm or grant anything.

## Requirement 9: Learning automatically from conversations

**User story:** As a user, I want Orbit to pick up lasting facts about me from what I say, without me asking each time, and to see and undo what it learned.

9.1 THE system SHALL offer a **Learn from conversations** switch under Memory, on whenever memory is first turned on, and SHALL run no extraction while it or memory is off.
9.2 WHEN a conversation pauses, or after every 20 new user turns in a long conversation, THE system SHALL mark an extraction as pending. IF the conversation has fewer than 3 user turns, was marked Don't remember, or was forgotten, THEN THE system SHALL skip it.
9.3 THE system SHALL let exactly one device claim a pending extraction at a time, for 2 minutes. IF the claiming device does not finish, THEN the next device of the account that connects SHALL be able to claim it. THE system SHALL refuse results from a stale claim.
9.4 THE client SHALL send the extraction model only the user's turns of that conversation and the account's existing memories, never Orbit's replies, card titles, tool labels or tool results.
9.5 THE system SHALL save a learned fact only if its evidence quote appears in the conversation's stored user turns, the fact shares at least 50% of its significant words with that quote, and every name and number in the fact appears in the quote. Facts that fail SHALL be dropped, and only their count SHALL be kept.
9.6 THE system SHALL never learn automatically: health, sex life or orientation, religion, political views, ethnicity, finances, credentials, government IDs, or precise home or work addresses, nor anything rejected as `sensitive` (5.4). The user SHALL still be able to save such facts explicitly.
9.7 THE system SHALL limit learning to 5 facts per conversation, 30 per day and 200 characters per fact.
9.8 WHEN a learned fact updates an existing learned memory, THE system SHALL keep the previous text so Undo can restore it. THE system SHALL never change automatically a memory the user wrote, edited or pinned.
9.9 WHEN facts were learned, THE client SHALL show "Orbit learned {n} things from your last conversation" on the next device the user opens, listing each with Undo and a Review action that opens Settings → Memory filtered to Learned.
9.10 Settings → Memory SHALL label learned memories with "Learned", the source device and date, and offer a *Learned* filter.
9.11 WHEN the user forgets a conversation, THE system SHALL also delete memories learned from it, except ones the user has since edited or pinned.
9.12 THE backend SHALL not call any model for extraction. The extraction model SHALL run from the client through Firebase AI Logic with App Check, and the backend SHALL only check and store its results.

## Requirement 10: Memory on iPhone and iPad

10.1 THE iOS app SHALL provide the same memory settings, review cards and continue-on-this-device flow as the other clients, against the same backend and contract.
10.2 Learning on iOS SHALL use Apple Foundation Models on iOS 26 or later when ready, and otherwise follow the per-device cloud setting, as on macOS.
10.3 THE memory settings text SHALL name the device it runs on ("this iPhone", "this iPad", "this Mac").
