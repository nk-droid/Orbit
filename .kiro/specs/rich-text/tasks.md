# Implementation plan: rich text in cards

Status: Implemented on backend and all clients; real-provider corpus and manual rendering acceptance remain in tasks.md. See [feature guide](../../../docs/features/rich-text.md).

Ordering rule: every task depends only on earlier tasks. The backend comes first, then web end to end, then Android and macOS with the same behaviour.

**Implementation decisions:** D1–D5 in `design.md` §10. The implementation uses the choices:
- parse remote content on the backend;
- parse model-written text on each client;
- never load images;
- colour only diffs and JSON;
- render email HTML as a tree.

## Phase 1: Shared contract and backend

- [x] 1. Spike: real shapes (read-only)
  - Record the tag and attribute structure, not the content, of a few real Notion pages: callout, toggle, columns, table, to-do, mentions, page and database links.
  - Do the same for a GitHub issue with a task list and an HTML email from the connected Gmail account, if one is configured.
  - Note anything design §5.1 doesn't cover.
  - _Requirements: 2.2, 2.3_
- [x] 2. Schema and config
  - `shared/schemas/rich-text.schema.json` (design §4).
  - `shared/config/rich-text.json`: limits, link schemes, labels, and the callout tone map.
  - _Requirements: 1.1, 1.2_
- [x] 3. Parsers (`backend/src/orbit/richtext/`)
  - `markdown.py` (`markdown-it-py` with GFM plugins, pinned).
  - `notion.py`, `html.py` (allow-list walk, Gmail quote collapse, layout-table flattening), `chat.py`.
  - `limits.py` (limits, truncation, removal of bidi and zero-width characters in links, scheme filter, ANSI stripping for logs).
  - _Requirements: 1.3, 2.1–2.4, 5.3, 5.4_
- [x] 4. Shapers
  - Attach `doc`/`bodyDoc` in the Notion intents (`page`, `pages`, review preview), the GitHub intents (item, comments, review, `.md` files; a code language from the file extension), and the Google intents (`mail_thread` from `htmlBody` when present, `chat_messages`).
  - Existing fields are unchanged.
  - _Requirements: 2.5_
- [x] 5. Backend tests
  - `test_richtext.py`: each rule, Notion tags, email HTML, Chat, limits, hostile inputs, and the Hypothesis property.
  - Write `shared/fixtures/rich-text.json`.
  - Regenerate the Notion, GitHub and Google contract fixtures with `doc` fields.
  - _Requirements: 6.1, 6.2, 6.3_

## Phase 2: Web

- [x] 6. Model and parser (`frontends/web/src/lib/rich-text.ts`)
  - Tree types from the schema.
  - `parseLight` for design §5.3, with `shared/fixtures/rich-text-light.json` written here by hand.
  - Drop `doc` from the model's copy of results in the tool scheduler.
  - _Requirements: 2.6, 3.1–3.3_
- [x] 7. Renderer (`app/RichText.tsx`, `app/CodeBlock.tsx`, CSS in `styles/global.css`)
  - Every block and inline (design §6).
  - Code with Copy and line numbers; diff, log and JSON colouring.
  - Links through each integration's safe-URL function, with host disclosure.
  - Use it in the Notion, GitHub, Gmail, Chat, review, note/checklist and Conversation cards, and on the reply line.
  - _Requirements: 4.1–4.4, 5.1–5.5_
- [x] 8. Web checks
  - `scripts/check-rich-text.mjs` replays both fixtures in jsdom, with `fetch`/`Image` trapped.
  - A static check that card code has no `dangerouslySetInnerHTML`.
  - Contract replays assert `doc` rendering.
  - Headless Chrome samples saved to `.cache/web-richtext-*.png`.
  - Add `test:rich-text`.
  - _Requirements: 6.2–6.4_

## Phase 3: Native parity

- [x] 9. Android
  - `RichText.kt`: tree model, `parseLight`, a Compose renderer using `AnnotatedString` and `LinkAnnotation`, and a pure `RichTextPlan` for tests.
  - `CodeBlock.kt`.
  - Use them in the same cards.
  - `RichTextTest.kt` replays both fixtures through the plan.
  - A static check for `WebView` and `Html.fromHtml` in card code.
  - Run `./gradlew testDebugUnitTest assembleDebug`.
  - _Requirements: 3–6_
- [x] 10. macOS
  - `Features/Cards/RichText.swift`: tree model, `parseLight`, a SwiftUI `RichTextView` using `AttributedString` and `Grid`, and a plan for checks.
  - `CodeBlockView`.
  - Use them in the same cards.
  - `scripts/check-rich-text.swift` replays both fixtures.
  - A static check for `NSAttributedString(html:)` and `WKWebView` in card code.
  - A `--check-stage` sample (`ORBIT_STAGE_SAMPLE=richtext`).
  - Run `swift build` and `./scripts/run-macos.sh --build-only`.
  - _Requirements: 3–6_

## Phase 4: Docs and acceptance

- [x] 11. Docs
  - Add `docs/features/rich-text.md`.
  - Update `docs/features/task-cards.md`, and the Notion, GitHub and Google integration docs (what renders, what doesn't, and that images never load).
  - Add the new fixtures to the steering `cross-platform-contracts.md` table.
- [ ] 12. Regression and live check (regression passes; on-device and real-account checks still open)
  - Run `python3 scripts/regression.py --all` and `python3 scripts/check-tool-parity.py`.
  - With the real workspace, open a rich Notion page, a GitHub issue and, if Google is configured, an HTML email on each client. Compare them with the samples.
  - _Requirements: all_

## Phase iOS (Requirement 7)

- [x] 13. Rich text on iOS through the shared renderer and `Platform` link and copy calls
  - _Requirements: 7.1, 7.2_
