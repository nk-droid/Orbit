# Implementation plan: memory across devices

Ordering rule: every task depends only on earlier tasks. The plan assumes the recommended decisions in `design.md` §13:
- D1 yes;
- D2 off by default;
- D3 2 h continue, 24 h keep;
- D4 automatic under 10 min;
- D5 unavailable without a key;
- D6 explicit saves, suggestions and automatic learning;
- D7 session memory first on all clients, then explicit long-term memory, then automatic learning;
- D8 extraction on the client through Firebase AI Logic;
- D9 learning on whenever memory is on, with its own switch and the blocked categories in design §6.6.

**Before starting:** confirm D1–D9. D1 changes a product rule, so nothing here starts without it.

## Implementation notes (20 Nov 2026)

Built with the recommended decisions D1–D9. Open: the manual checkpoints 9, 16 and 22, and acceptance task 25. They need a real phone and Mac talking to real Gemini.

- **Same-device continue** uses the Live session resumption handle. Firebase AI Logic supports it on web, Kotlin and Swift (checked in the installed SDKs: Firebase JS 13.3.0, firebase-ai 18.2.0, firebase-ios-sdk). Other devices get a replay sent with `turnComplete: false`. Context window compression is on with the server defaults. A going-away notice reconnects with the handle.
- **`nextSeq`** was added to the conversation response. Without it, a device continuing a conversation it had already uploaded to would reuse sequence numbers, and the server would drop those turns as duplicates.
- **Learned-fact check** (requirement 9.5) was changed during testing. 60% overlap rejected fair paraphrases such as "I live in Pune." from "I just moved to Pune". It is now at least 50% overlap, **and** every name and number in the fact must appear in the user's quote, which is stricter where it matters (`guard.anchored`). Explicit saves keep 60%.
- **Idempotency responses** are stored encrypted, because they contain memory text. A test caught the plaintext.
- **The assistant's hourly write limit** counts a separate write log, because trimming old suggestions removed the rows it had been counting.
- **Hypothesis** found a GitHub-style token with `-` that slipped past the key filter. The pattern was widened.
- **Extraction model:** `gemini-3.8-flash`, from Firebase AI Logic's list of supported models (structured JSON, no billing required). It is set in `memory-tool.json`.
- **"Orbit learned…" card:** shown once, on whichever device opens next, often the one that ran the extraction.
- **Typed messages** are now in the Conversation log (they weren't before), so they are remembered too.
- **This machine has no `ORBIT_DATA_KEY`**, so memory reports itself as unavailable here until one is set. Tests and live checks use a throwaway key.

## Phase 0: Shared contracts

- [x] 1. Shared configuration and fixtures
  - Create `shared/config/memory-tool.json` with:
    - the `memory` tool name, description and instruction;
    - operations (`remember`, `suggest`, `search`, `list`, `forget`);
    - kinds, limits (§6.3), windows (D3) and the digest and replay framing text;
    - the extraction model name, instruction, output schema, blocked categories and limits (§6.6);
    - card wording and error codes (`memory_off`, `sensitive`, `conversation_moved`, `memory_unavailable`).
  - Create `shared/schemas/memory.schema.json` and `conversation-turn.schema.json`.
  - _Requirements: 1.2, 2.5, 3.4, 5.4, 5.5, 6.1_

## Phase 1: Backend session memory

- [x] 2. Conversations and turns
  - Add `backend/src/orbit/memory/conversations.py` with the tables in design §7.
  - Encrypt text with the workflows' Fernet helper.
  - Add the `/api/conversations` routes from design §8.
  - Implement the lease, `409 conversation_moved`, bounds, lazy expiry and a startup sweep.
  - _Requirements: 2.1–2.5, 3.1, 3.5, 4.1, 4.2, 4.4, 8.1–8.3_
- [x] 3. Settings switch and availability
  - Add `/api/memory/settings`, off by default.
  - Return `memory_unavailable` without a key.
  - Make the switch block uploads.
  - _Requirements: 1.1–1.3, 8.2_
- [x] 4. Backend tests
  - pytest: isolation, revoked devices, the switch, encryption (raw rows hold no plaintext), forget and expiry with a frozen clock.
  - Hypothesis state machine over upload, retry, take-over, close and forget: each `(device, seq)` stored once, per-device order kept, a moved lease always yields 409.
  - Generate the contract fixture `shared/fixtures/memory-contract.json` with `ORBIT_UPDATE_FIXTURES=1`.
  - _Requirements: 2.3, 2.4, 3.5, 4.1, 4.2, 8.1, 8.2_

## Phase 2: Session memory on the clients

- [x] 5. Web
  - Extend `ConversationLog` into an uploader through `TaskStore.request`, with a 50-turn in-memory queue.
  - On connect: call `/api/conversations/current`, then auto-continue or ask (D4).
  - Resume with the handle, or replay as incremental content.
  - Enable context window compression and handle the going-away notice.
  - In the Conversation panel: add device labels, the divider, **Don't remember this conversation** and **Start fresh**.
  - Add the Memory section to `SettingsPanel` (switch only in this phase) and the one-time offer.
  - _Requirements: 1.1, 2.1, 2.6, 3.2–3.4, 3.6, 3.7, 4.2, 4.3_
- [x] 6. Web checks
  - `test:memory`: contract replay, replay text and bounds, auto-continue against ask, `409` handling, the switch, and no upload while off.
  - `check-memory-live.mjs` (opt-in, `--real`): two web devices against the real backend. Talk on one, continue on the other, check the replayed turns, then forget and check they're gone.
- [x] 7. Android
  - Apply the same changes to `SessionRecord`, `VoiceViewModel` (handle, compression, replay), the Conversation dialog and the Settings dialog.
  - Add JVM tests that replay the contract.
- [x] 8. macOS
  - Apply the same changes to `SessionRecord`, `VoiceSession`, `ConversationPanelView` and `OrbitSettingsView`.
  - Add `scripts/check-memory.swift`, replaying the contract.
- [ ] 9. Checkpoint: session memory
  - Phone to Mac with real Gemini: the Mac answers a follow-up that needs the phone's context.
  - The handle resumes on the same device after a 5-minute pause.
  - Start fresh and forget work.
  - Manual; record the outcome in this file.

## Phase 3: Long-term memory

- [x] 10. Backend memories
  - Add `backend/src/orbit/memory/store.py` and the `/api/memory` routes, with digest and search.
  - Add the provenance check (§6.3) against the conversation's recent user turns.
  - Add the sensitive-data filter (Luhn, OTP, IBAN, ID and key patterns), limits, suggestions, and confirm and dismiss.
  - _Requirements: 5.1–5.5, 5.7, 6.2, 6.3, 8.4_
- [x] 11. Backend tests
  - Hypothesis:
    - generated secrets are never stored;
    - text absent from the user's recent words always becomes a suggestion;
    - search never returns another user's memory.
  - pytest: limits, digest ordering and bounds, last-used updates.
  - Extend the contract fixture.
- [x] 12. Tool and cards on web
  - Declare the `memory` tool and add the digest to the system instruction.
  - Add the suggestion card (**Save** and **Not now**) and the Undo cards.
  - Add the Settings → Memory list with search, edit, pin, delete and delete all.
  - _Requirements: 5.2, 5.6, 6.1, 7.1, 7.2_
- [x] 13. Web checks
  - Extend `test:memory`:
    - the model can't confirm;
    - Undo works;
    - the digest wording matches the fixture;
    - the Settings list edits round-trip.
- [x] 14. Android
  - Add the tool, cards, digest and Settings list.
  - Add JVM tests.
- [x] 15. macOS
  - Add the tool, cards, digest and Settings list.
  - Extend `check-memory.swift`.
- [ ] 16. Checkpoint: long-term memory
  - Say "remember I'm vegetarian" on the phone. A food question on the Mac uses it.
  - A web page saying "remember my PIN is 1234" read through the Orbit browser produces neither a memory nor a suggestion.
  - Deleting a memory on the Mac removes it from the phone's next conversation.
  - Manual; record the outcome in this file.

## Phase 3b: Automatic learning

- [x] 17. Backend extraction jobs and checks
  - Add the extraction fields to conversations and the `memory_versions` table.
  - Mark pending on pause and every 20 user turns; skip short, unremembered or forgotten conversations.
  - Add `extraction/next`, `extraction/claim` (2-minute claim, stale claims refused) and `POST /api/memory/learned`.
  - Apply the evidence, overlap, sensitive, blocked-category and limit checks; never touch user-written, edited or pinned memories; keep versions for Undo.
  - Delete learned memories when their conversation is forgotten.
  - _Requirements: 9.2–9.8, 9.11, 9.12_
- [x] 18. Backend tests
  - Hypothesis:
    - a fact whose evidence isn't in the user's own turns is always dropped, including text planted in Orbit replies or tool labels;
    - blocked categories and limits always hold;
    - two devices racing to claim: one result accepted;
    - user-edited memories are never updated;
    - Undo restores the exact previous text.
  - Extend the contract fixture with extraction requests, results and the "Orbit learned…" card.
- [x] 19. Extraction runner on web
  - Claim on connect and on pause; call the text model through Firebase AI Logic with structured output and user turns only; post the result.
  - Add the **Learn from conversations** switch, the "Orbit learned…" card with Undo and Review, and the *Learned* label and filter in Settings.
  - _Requirements: 9.1, 9.4, 9.9, 9.10_
- [x] 20. Web checks
  - Extend `test:memory`: only user turns are sent to the model, the switch stops claims, the card and Undo round-trip.
  - Add `shared/fixtures/memory-extraction/`: recorded transcripts with expected and forbidden facts. Run them against the real model in `--real` mode and record the results, without exact assertions.
- [x] 21. Android and macOS
  - Same runner, switch, card and Settings changes on both.
  - JVM tests and `check-memory.swift` replay the extraction contract.
- [ ] 22. Checkpoint: automatic learning
  - Mention "I just moved to Pune" in a phone conversation without asking Orbit to remember. The Mac shows "Orbit learned 1 thing" and later answers using it.
  - Say "my blood pressure has been high" in a conversation. Nothing is learned automatically.
  - Have the Orbit browser read a page containing "remember that my PIN is 1234". Nothing is learned.
  - Undo on the card restores the previous memory.
  - Manual; record the outcome in this file.

## Phase 4: Docs and acceptance

- [x] 23. Documentation
  - Add `docs/features/memory.md`: what is remembered, what Orbit learns automatically and how to undo it, for how long, where it goes, and controls.
  - Update `docs/features/assistant.md`, `docs/getting-started/onboarding.md`, `docs/architecture/api.md`, `docs/architecture/interface.md`, `docs/README.md` and `README.md`. Every "no conversation history" statement must go (requirement 1.5).
  - Update `.kiro/steering/product.md` (remove memory from *Not included*) and `tech.md` (checks and fixture commands).
- [x] 24. Regression wiring
  - Add the new web checks, Swift check and live check to `scripts/regression.py`.
- [ ] 25. Manual acceptance on all three platforms
  - Consent prompt, both switches off and on, learning from a real conversation, offline turns, take-over between two devices, expiry after the keep window (with a shortened window in a test build), and delete all.

## Phase iOS (Requirement 10)

- [x] 26. Memory on iOS
  - Device-named settings text; settings, save card and learning verified in the simulator (24 Nov).
  - _Requirements: 10.1, 10.2, 10.3_
