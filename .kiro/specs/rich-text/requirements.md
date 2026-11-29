# Requirements: rich text in cards (markdown and HTML)

Status: Implemented on backend and all clients; real-provider corpus and manual rendering acceptance remain in tasks.md. See [feature guide](../../../docs/features/rich-text.md).

Derived from `design.md`. Cards on web, Android, macOS and iOS render markdown, Notion-flavoured markdown, Google Chat markup and email HTML as clean, safe documents, and show code, diffs, logs and JSON as readable code.

## Requirement 1: One document model

**User story:** As a developer, I want every rich text to become the same small tree, so the three clients render it the same way.

1.1 THE file `shared/schemas/rich-text.schema.json` SHALL define the document tree (blocks: heading 1–3, paragraph, list with optional task items, quote, callout, details, code, table, rule, columns, ref; inlines: text with marks, link, mention, break).
1.2 THE file `shared/config/rich-text.json` SHALL hold the limits (nodes, depth, table size, code lines, characters), the allowed link schemes, and the renderer labels ("Copy", "Quoted text", "Image not loaded", "…and N more").
1.3 WHEN content exceeds a limit, THE system SHALL cut it, record what was cut in `truncated`, and THE card SHALL say "…and N more" with the integration's Open link.

## Requirement 2: Remote content is parsed once, on the backend

**User story:** As a user, I want Notion pages, GitHub issues, emails and Chat messages to read like documents.

2.1 THE backend SHALL parse CommonMark and GFM (tables, task lists, strikethrough, autolinks) into the tree.
2.2 THE backend SHALL map Notion-flavoured markdown tags (callout, details, columns, page and database references, user, page and date mentions, tables) to the tree. It SHALL drop colour attributes, and SHALL keep the text of unknown tags.
2.3 THE backend SHALL convert email HTML through an allow-list into the tree. It SHALL drop scripts, styles, frames, forms and SVG with their contents, and SHALL collapse Gmail quoted history into a details block labelled "Quoted text".
2.4 THE backend SHALL parse Google Chat markup (bold, italic, strike, code, code blocks, user mentions).
2.5 THE Notion page, pages and review, GitHub item, comments, review and markdown file, Gmail thread and Chat message card data SHALL carry a `doc` next to their existing text fields, and the existing text fields SHALL not change.
2.6 THE client SHALL drop `doc` from the model's copy of a tool result.

## Requirement 3: Model-written text renders lightly

**User story:** As a user, I want notes and replies that the assistant writes with `**bold**` or lists to look formatted, not show symbols.

3.1 EACH client SHALL parse the light markdown subset (paragraphs, breaks, bold, italic, strike, inline code, lists with one nesting level, quotes, fenced code, headings 1–3, links) for note and checklist bodies, the reply line, the Conversation panel and memory card text.
3.2 THE three parsers SHALL produce the trees in `shared/fixtures/rich-text-light.json` exactly.
3.3 Anything outside the subset (tables, HTML, images) SHALL render as plain text.

## Requirement 4: Clean rendering with the card design

**User story:** As a user, I want rich text to match the glass cards: readable type, calm spacing, nothing jarring.

4.1 EACH client SHALL render every block and inline type with the card design system as specified in design §6, including headings capped below the card title, read-only task check boxes, tone-tinted callouts, collapsible details, hairline tables that scroll sideways inside the table, and mention capsules.
4.2 Code blocks SHALL use the mono font in an inset with a Copy button. They SHALL scroll sideways inside the block with no visible scroll bar. Files SHALL show line numbers.
4.3 Diffs SHALL tint added and removed lines. Logs SHALL arrive without ANSI codes. JSON SHALL colour keys, strings, numbers and literals.
4.4 Text SHALL be selectable. Headings, lists, tables and links SHALL be exposed to assistive technology. Font scaling SHALL be respected.

## Requirement 5: Safe for untrusted content

**User story:** As a user, I want a hostile page or email to stay inert in a card.

5.1 NO renderer SHALL interpret HTML, CSS or scripts from content. Card code SHALL not use `dangerouslySetInnerHTML`, web views, `NSAttributedString(html:)` or `Html.fromHtml`, and a static check SHALL enforce it.
5.2 NO renderer SHALL make network requests. Images SHALL render as a chip with alt text and host, and SHALL never load.
5.3 Links SHALL keep only `https`, `http` and `mailto`. Other schemes SHALL render as text. Links SHALL open only through the integration's existing safe-URL check, and SHALL show their real host (punycode-decoded) when the text names a different one.
5.4 Bidirectional override, isolate and zero-width characters SHALL be removed from link text.
5.5 Content SHALL not set colours, sizes or fonts, and SHALL not render controls or card chrome. The untrusted-content line on each card SHALL stay.

## Requirement 6: Verification on every client

6.1 THE backend tests SHALL cover each parser rule, Notion tags, email HTML (quoted history, tracking pixels, inline styles), Chat markup and limits, and SHALL include a Hypothesis property. The property is that output validates against the schema, stays within limits, has no disallowed scheme, and is deterministic.
6.2 `shared/fixtures/rich-text.json`, written by the backend test with `ORBIT_UPDATE_FIXTURES=1`, SHALL include hostile inputs. Web, Android and macOS SHALL replay it and `rich-text-light.json` through their renderers, asserting structure via DOM (web) or render plans (Android, macOS).
6.3 THE Notion, GitHub and Google contract fixtures SHALL carry `doc` fields, and every client's replay SHALL assert that the cards render them.
6.4 Visual samples SHALL exist for web (headless Chrome) and macOS (`--check-stage`): a Notion page, a GitHub issue, an HTML email with quoted text, and a diff.
6.5 `python3 scripts/regression.py --all` and `python3 scripts/check-tool-parity.py` SHALL pass.

## Requirement 7: iPhone and iPad

7.1 THE iOS app SHALL render rich text with the macOS renderer and pass the same fixtures (`check-rich-text.swift` covers both because the code is shared).
7.2 Links SHALL open through `Platform.open` (the system handler) and copy through `Platform.copy`.
