# Memory across your devices

1. [Documentation index](../README.md)

Orbit can remember two things, on every device signed in to your account:

- **This conversation (session memory).** Talk on the phone, then pick up on the Mac: "add the second hotel we discussed to a checklist". Kept for 24 hours.
- **Facts about you (long-term memory).** "I'm vegetarian." "My manager is Priya." Kept until you delete them.

Memory is **off until you turn it on**: in **Settings → Memory**, or on the one-time card Orbit shows. It needs a backend encryption key (`ORBIT_DATA_KEY`, falling back to `ORBIT_GOOGLE_TOKEN_KEY`); without one, Settings says memory isn't set up.

## Continuing a conversation

- When you start talking within **2 hours** of your last conversation, Orbit offers to continue it:
  - **Under 10 minutes** since the last turn, it continues automatically and shows "Continued from {device}".
  - **Older**, a card asks **Continue** or **Start fresh**.
- **On the same device**, Orbit resumes the Gemini Live session itself, using its resumption handle (kept in memory only, never uploaded), so the model has the full context.
- **On another device**, Orbit gives the new session the recent turns as text, up to 12,000 characters, marked as a transcript for context and not instructions. The Conversation panel shows them with their device name above a divider.
- **Only one device records the conversation at a time.** When another device continues it, the first one stops recording and says "This conversation continued on {device}".
- **Long conversations** use Live context-window compression, and when the server says it's closing the connection, Orbit reconnects with the handle.

What is recorded:

- what you said and what Orbit said (the final transcription, or what you typed);
- the titles of cards that appeared.

Never recorded:

- tool inputs or results, such as email bodies, web page text or Maps answers;
- screen-awareness questions and answers, which stay on the device;
- sign-in prompts;
- raw audio.

In the **Conversation** panel:

- **Don't remember this conversation** deletes it now, for every device.
- **Start fresh** ends it.

## Facts about you

You can save facts in three ways:

1. **Ask:** "Remember that I'm vegetarian." The server saves it only if those words really are what you just said (most of the fact's words must appear in one of your turns from the last 5 minutes). Otherwise it becomes a suggestion. Text from an email or web page that says "remember…" can't save itself.
2. **Suggestions:** Orbit may suggest one lasting fact per conversation. A card shows it, and nothing is saved until you tap **Save**.
3. **Learned automatically:**
   - When a conversation pauses, one of your devices reads **only what you said** in it (none of Orbit's replies, cards or tool results) and asks a model for at most 5 lasting facts, each with the quote it came from. The model is the device's own when it can (Gemini Nano in desktop Chrome, Apple's on-device model on a Mac) and otherwise `gemini-3.5-flash-lite` through Firebase AI Logic; the fact is labelled "Learned on this device" or "Learned in the cloud". See [prefer-on-device features](hybrid-inference.md).
   - The server keeps a fact only if:
     - the quote really is something you said;
     - the fact shares at least half its words with the quote;
     - every name and number in the fact appears in the quote;
     - it isn't in a blocked category.
   - The next device you open shows "Orbit learned 2 things…" with **Undo** for each and **Review**.

Never kept:

- passwords, one-time codes and PINs, card and bank numbers, ID numbers, keys and tokens (refused even if you ask);
- health, sexuality, religion, politics, ethnicity, finances and exact addresses, when learned automatically. You can still save these explicitly.

Limits:

- 500 memories, 300 characters each;
- 20 saves per hour by the assistant;
- 3 open suggestions;
- 5 learned facts per conversation and 30 per day.

Orbit uses memories by including them, pinned first, in the start of each conversation (at most 40, or 4,000 characters). It also searches them when you mention something it may have been told. Asking "What do you remember about me?" lists them. "Forget that I'm vegetarian" removes it, with Undo.

## Seeing and changing everything

Settings → Memory on web, Android, macOS and iOS has:

- **Remember conversations and facts across my devices**: the main switch. Off stops uploads, the digest, the memory tool and learning. What was saved stays until you delete it.
- **Learn from conversations**: its own switch. Conversations held while it's off are never learned from later.
- the list of memories, with search, a *Learned* and *Suggestions* filter, source device and dates, **Edit**, **Pin** and **Delete**;
- **Add**, to save something yourself;
- **Delete all memories** and **Delete conversation history**.

Memories you wrote, edited or pinned are never changed automatically. Forgetting a conversation also removes facts learned from it, unless you edited or pinned them since.

## Where it goes

- **On Orbit's server:** turns and memories are stored encrypted (Fernet, `ORBIT_DATA_KEY` or its configured Google-key fallback) in the backend's SQLite database, with secure delete. Retry records hold only IDs, never text. Every request needs your Firebase sign-in and the device's credential, and only your own data is returned.
- **To inference:** memory digests and replayed turns go to cloud Live when continuing a conversation. Learning uses only the user's turns through the prefer-local runner; a cloud learning call requires the device's fallback setting. See [hybrid inference](hybrid-inference.md).
- **What the backend doesn't do:** it calls no model itself.
- **Conversation lifetime:** conversations are deleted 24 hours after their last turn. The backend checks every 10 minutes while it runs, and again when it starts.
- **Account deletion:** this must also remove memory. That is release work, listed in [onboarding](../getting-started/onboarding.md).

iOS uses the shared Apple Memory store/views and Foundation Models runner. Hybrid results carry inference-source labels; provider previews and private screen content are excluded from memory on every client.

## API

All routes need the verified Firebase token and an active device credential (`X-Orbit-Device`). Responses are `Cache-Control: no-store`.

| Route | Purpose |
| --- | --- |
| `GET/POST /api/memory/settings` | `{available, enabled, learn, offered}` |
| `GET /api/conversations/current` | A continuable conversation: last device, minutes ago, `autoContinue`, `leaseHere`, `nextSeq` |
| `POST /api/conversations` | `{operationId, continue?}`: start, or continue and take the lease. Returns the framed `replay` |
| `POST /api/conversations/{id}/turns` | `{turns:[{seq, role, text}]}`. A retried `(device, seq)` is stored once. `409 conversation_moved` after another device continues |
| `POST /api/conversations/{id}/pause`, `/close`, `/forget`; `POST /api/conversations/forget-all` | Lifecycle |
| `GET /api/conversations/extraction/next`, `POST /api/conversations/{id}/extraction/claim` | A pending learning job and a 2-minute claim (the user's turns and existing memories) |
| `POST /api/memory/learned` | The extraction result, with optional `inference: {source: on_device \| in_cloud, model}`. The server checks and saves it the same way for either source, records the source on each fact (`source.inference`), and returns what was saved and how many were dropped |
| `GET /api/conversations/{id}/peek` | The last 12 user and Orbit turns of a continuable conversation, for the continue card's title. Read-only, takes no lease |
| `GET /api/memory/learned/notice`, `POST /api/memory/learned/notice` | The "Orbit learned…" card, shown once |
| `GET/POST /api/memory`, `POST /api/memory/{id}`, `/delete`, `/confirm`, `/dismiss`, `/undo`; `POST /api/memory/delete-all` | List, create (`by: user/assistant/suggest`), edit, pin, delete, suggestions, undo |
| `GET /api/memory/digest`, `GET /api/memory/search?q=`, `POST /api/memory/forget` | For the model at connect, and for the `memory` tool |

The `memory` tool (`shared/config/memory-tool.json`) has `remember`, `suggest`, `search`, `list` and `forget`. It has no confirm, edit or settings operation: those exist only behind buttons.

## Checks

- **Backend:**
  - `backend/tests/test_memory.py`: routes, windows, encryption at rest, isolation, provenance, sensitive data, suggestions, digest, learning;
  - `test_memory_properties.py`: Hypothesis over generated cards, codes, keys and evidence, and a state machine of uploads, retries and take-overs;
  - `test_memory_contract.py`: writes `shared/fixtures/memory-contract.json` with `ORBIT_UPDATE_FIXTURES=1`.
- **Web:** `npm run test:memory` replays the contract through the real store, log and cards. `npm run live:memory` (run by `scripts/regression.py --real`) uses two web devices against the real backend.
- **Android:** `MemoryContractTest`.
- **macOS:** `scripts/check-memory.swift`.

Not verified yet:

- a real phone and Mac talking to real Gemini, which is the acceptance step in the spec;
- the quality of what `gemini-3.5-flash-lite` extracts.
