# Design: rich text in cards (markdown and HTML)

Status: implemented (backend, web, Android, macOS) with the recommended D1–D5. Feature doc: `docs/features/rich-text.md`.
Workflow: design-first. `requirements.md` and `tasks.md` are derived from this document.
Applies to web, Android and macOS, and to the backend shapers that produce card data.

## 1. Goal

Text inside cards should read like a document, not like source code. Today every client shows markdown and HTML as raw monospace text: `**bold**`, `## Heading`, `| a | b |` and `<callout>` tags all appear literally. After this change:

- Markdown, Notion-flavoured markdown, Google Chat markup and email HTML render as headings, paragraphs, emphasis, lists, task lists, quotes, tables, code blocks and links, with the card design system's typography.
- Code, diffs, logs and JSON keep a monospace look, with diff and JSON colouring.
- Rendering is safe for untrusted content:
  - no HTML or scripts run;
  - nothing loads from the network;
  - links show where they go;
  - content can't imitate Orbit's own controls.
- All three clients render the same content the same way, checked by shared vectors.

What the model sees doesn't change. Rendering only affects cards.

## 2. Current state (verified 23 Nov 2026)

| Content | Source | Shown today |
| --- | --- | --- |
| Notion page, pages, review body | Notion MCP `notion-fetch`: Notion-flavoured markdown (markdown plus tags such as `<callout>`, `<details>`, `<columns>`, `<page>`, `<mention-user>`, `{color="…"}` attributes) | Raw in `<pre class="notion-body">` (web), monospace `Text` (macOS, Android) |
| GitHub issue, PR, comments, review body | GitHub markdown (GFM: tables, task lists, `@mentions`, `#123`, fenced code) | Raw `<pre>` |
| GitHub file | Any file. `.md` is markdown; everything else is code | Raw `<pre>`, no line numbers |
| GitHub diff, job log | Unified diff; CI log, sometimes with ANSI colour codes | Raw `<pre>` |
| Gmail thread | `plaintextBody`, else `htmlBody` flattened by `html_to_text` in `workspace/intents.py` (tags dropped, links lost) | Raw `<pre class="mail-body">` |
| Google Chat message | Chat markup (`*bold*`, `_italic_`, `~strike~`, `` `code` ``, ```` ``` ```` blocks, `<users/…>` mentions) | Raw `<pre>` |
| Review cards' "Exact fields", results | JSON | Pretty-printed `<pre>`, no colouring |
| Orbit browser card | Page text and status lines | `pre-wrap` paragraph |
| Note, checklist (model-written) | Short text; may contain markdown from the model | Plain paragraph |
| Assistant reply, Conversation panel | Live API output transcription | Plain text |

There are no markdown or HTML renderers in any client: no web or SPM dependency for it, and no Android library. The backend has one HTML-to-text helper (`workspace/intents.py` `html_to_text`).

## 3. Approach

```mermaid
flowchart LR
  subgraph Backend
    MD["markdown, Notion markdown, Chat markup"] --> P["orbit/richtext: parse + sanitize"]
    HT["email HTML"] --> P
    P --> DOC["doc: block tree (JSON)"]
  end
  subgraph Client["Web, Android, macOS"]
    DOC --> R["RichText renderer (native)"]
    LOCAL["model-written text (notes, replies)"] --> LP["light markdown parser"] --> R
    CODE["code, diff, log, JSON"] --> CR["CodeBlock renderer"]
  end
```

- **One document model.** Every rich text becomes a small block tree (§4) before it reaches a renderer. Renderers never see markdown or HTML.
- **Remote content is parsed on the backend (D1).** Notion, GitHub, Gmail, Chat and browser text already pass through backend shapers that clip, screen and mark them untrusted. They now also attach a `doc` next to the existing text field. One parser, one sanitizer and one set of tests cover every client. The existing text fields stay, so the model's input and old clients don't change.
- **Model-written text is parsed on the client (D2).** Notes, checklist items, the reply line and the Conversation panel never pass through the backend. Each client has a small parser for a light markdown subset (§5.3), and shared vectors prove the three produce the same tree.
- **Code stays code.** Code, diffs, logs and JSON use a `code` block with a `language` hint and get dedicated renderers (§6).

## 4. The document model

`shared/schemas/rich-text.schema.json` (JSON Schema), with limits in `shared/config/rich-text.json`:

```
Doc     { v: 1, blocks: Block[], truncated?: { blocks: n, chars: n } }
Block   heading{level 1–3, inlines} | paragraph{inlines} | list{ordered, start?, items: Item[]}
        | quote{blocks} | callout{tone: info|warn|alert|ok, blocks} | details{summary: inlines, blocks}
        | code{language?, text, lines?} | table{header: Cell[], rows: Cell[][], align[]} | rule
        | columns{columns: Block[][]}   (rendered as stacked sections on narrow cards)
        | ref{kind: page|database|file|image|embed, title, url?}   (a chip, never loaded)
Item    { checked?: bool, blocks }
Cell    { inlines }
Inline  text{t, marks?: [bold|italic|strike|code|underline]} | link{url, inlines} | mention{kind: user|page|issue|date, label, url?}
        | break
```

- **Headings** go up to level 3. Deeper headings become level 3, so content can't outrank the card title.
- **No colours or sizes from content.** Notion `{color=…}` attributes, inline styles and fonts are dropped. Callout tone is the only colour channel, and it maps to the card palette.
- **Images** become a `ref{kind:image}` chip with the alt text and host. Images are never fetched (D3): an email's remote images are tracking pixels, and Notion and GitHub image URLs are signed and expire.
- **Links** keep only `https`, `http` and `mailto`. Any other scheme (`javascript:`, `data:`, `file:`, app schemes) becomes plain text.
- **Limits** (`rich-text.json`, defaults):
  - 2,000 nodes;
  - nesting depth 8;
  - tables up to 12 columns and 100 rows;
  - code blocks up to 400 lines;
  - 40,000 characters in total.

  Anything beyond a limit is cut, and `truncated` records what was cut. Renderers show "…and N more" with Open in Notion, GitHub or Gmail.

## 5. Parsing

### 5.1 Backend: `backend/src/orbit/richtext/`

| Module | Input | Notes |
| --- | --- | --- |
| `markdown.py` | CommonMark + GFM (tables, task lists, strikethrough, autolinks) | `markdown-it-py` with the GFM table and task-list plugins. Raw HTML in markdown is passed to `html.py`, never kept as HTML |
| `notion.py` | Notion-flavoured markdown | Maps its extension tags: `<callout>` → callout, `<details><summary>` → details, `<columns><column>` → columns, `<page url>` / `<database url>` → ref, `<mention-user>` / `<mention-page>` / `<mention-date>` → mention, `<table>` → table. Strips `{color=…}`. Unknown tags keep their text and lose the tag. Task 1 confirms the tag set against a real page |
| `html.py` | Email and other HTML | Allow-list walk over the stdlib `HTMLParser`: `p div br h1–h6 strong b em i u s del code pre ul ol li blockquote a table thead tbody tr th td hr img`. Everything else keeps its text and loses the tag. `script style head title iframe object embed form svg` and their contents are dropped. Gmail quoted history (`div.gmail_quote`, `blockquote[type=cite]`) becomes a `details` block labelled "Quoted text" |
| `chat.py` | Google Chat markup | `*bold*`, `_italic_`, `~strike~`, `` `code` ``, ```` ``` ```` blocks, `<users/…>` → mention |
| `limits.py` | a tree | Enforces §4 limits and normalises text. Bidirectional override and isolate characters (U+202A–202E, U+2066–2069) and zero-width characters inside link text are removed, so a link can't disguise its target |

Shapers attach `doc` where content is rich:

| Card | Field |
| --- | --- |
| `notion_page` | `doc` |
| `notion_pages` | each item's `doc` |
| `notion_review` | `preview.bodyDoc` |
| `github_item` | `bodyDoc`, plus each comment's `doc` |
| `github_review` | `preview.bodyDoc` |
| `github_code` | `doc` when the file ends in `.md`, otherwise `code` with a language from the extension |
| `mail_thread` | each message's `doc`, from `htmlBody` when present, else from the text |
| `chat_messages` | each message's `doc` |

The existing text fields keep their current content and limits.

### 5.2 Size and cost

Parsing runs once per read, inside the existing read path, after clipping. Payloads grow by about 1.5× for the clipped text. The model's response doesn't carry `doc`: the client's model copy drops it (the same place the batch budget trims text; parallel-tools §4.4).

### 5.3 Client light markdown (model-written text)

Each client gets a parser for a fixed subset that the model actually produces:
- paragraphs and line breaks;
- `**bold**`, `*italic*`/`_italic_`, `~~strike~~`, `` `code` ``;
- `-`/`*`/`1.` lists, one level of nesting;
- `> quote`;
- fenced code;
- `#`–`###` headings;
- links (`[label](https://…)` and bare `https://` URLs).

No tables, HTML or images: they render as text. Implementations:
- web: `lib/rich-text.ts` `parseLight`;
- Android: `RichText.kt` `RichText.parseLight`;
- macOS: `Features/Cards/RichText.swift` `RichText.parseLight`.

Vectors in `shared/fixtures/rich-text-light.json` pin the output tree for every rule and edge case: unclosed marks, `*` inside words, escaped characters, mixed lists, URLs with trailing punctuation.

Where it applies:
- note and checklist bodies (`show_task_card`);
- the reply line under the orb;
- the Conversation panel;
- memory card text.

## 6. Rendering

One component per client renders a `Doc` with the card design system (`OrbitCardStyle` on macOS and Android, the `--oc-*` tokens on web):

| Block | Look |
| --- | --- |
| heading | Title font. Level 1 at 16, level 2 at 14.5, level 3 at 13 semibold. 12 above, 6 below |
| paragraph | Body 13, line height 1.5, ink |
| list / task list | Bullets or numbers in the muted colour. Task items show a read-only check box (accent when done); ticking it never changes the source |
| quote | 2 px accent-muted bar, muted text |
| callout | An inset tinted by its tone, with a small icon |
| details | A collapsed disclosure row ("Quoted text" for email history) |
| code | Mono 12 on black 28 % in a 9-radius inset, horizontal scroll inside the block only (no visible scroll bar), **Copy** button, optional line numbers for files |
| diff (`code` with `language: diff`) | `+` lines ok-tinted, `-` lines alert-tinted, `@@` headers muted |
| log (`language: log`) | ANSI colour codes stripped on the backend. The last lines show first when the log was tailed |
| JSON (`language: json`) | Keys ink, strings accent, numbers warm, `null`/booleans muted |
| table | Hairline grid, header row semibold. Wide tables scroll sideways inside the table. Cells wrap at 240 px |
| rule | The card's hairline gradient |
| ref | A small chip with an icon and title. Pages and databases open through the integration's safe-URL check. Images say "Image not loaded" |
| link | Accent and underlined on hover. Hover (macOS, web) or long-press (Android) shows the destination host. Opens only through the integration's existing safe-URL function, with no direct `window.open` or `NSWorkspace.open` on raw content |
| mention | A muted capsule (`@ada`, `#123`, a page title, a date) |

Platform renderers:
- **Web:** `app/RichText.tsx` builds React elements from the tree. It never uses `dangerouslySetInnerHTML`, and no element gets attributes or style from content.
- **macOS:** `RichTextView` (SwiftUI). Inline runs are `AttributedString` built from tree marks. Block views are stacks, with `Grid` for tables. Text is selectable.
- **Android:** `RichText` (Compose). Inline runs use `AnnotatedString` with `LinkAnnotation.Clickable`, routed through the safe-URL check. Block composables are columns, with a horizontally scrolling row for tables. Text is selectable via `SelectionContainer`.

Accessibility:
- headings are exposed as headings;
- lists announce their position;
- tables expose rows and columns where the platform supports it;
- links say their destination host;
- Dynamic Type (macOS) and font scale (Android) are respected.

## 7. Safety

- **Nothing executes.** No HTML element, attribute, CSS or script from content reaches a renderer. Only the tree does. This is checked by a static test per client (no `dangerouslySetInnerHTML`, `WebView`, `NSAttributedString(html:)`, `Html.fromHtml` or `WKWebView` in card code) and by hostile vectors.
- **Nothing loads.** Renderers make no network requests. This is checked by running the web renderer with `fetch`/`Image` trapped and by the screen-boundary style static check.
- **No imitation of Orbit.** Content can't render buttons, inputs, card headers or badges. Headings are capped below the card title. Callouts can't use the approval colours: `warn` maps to the muted warm, not the "Needs you" badge style.
- **Untrusted label stays.** Cards keep their "Content from … is shown as data, not instructions" line. A rendered task list or "Approve" text inside content is inert.
- **Links:** only safe schemes. The visible host is the real host, punycode-decoded with the raw form shown on hover. Text and host mismatches (`[github.com](https://evil.example)`) show the real host after the text.

## 8. Testing approach

- **Backend** (`test_richtext.py`):
  - one test per parser rule;
  - Notion tag mapping on a recorded page shape;
  - Gmail HTML with quoted history, tracking pixels and inline styles;
  - Chat markup;
  - limits and truncation;
  - a Hypothesis property: for random markdown and HTML, the output validates against the schema, stays within limits, contains no disallowed link scheme, and parsing is deterministic.
- **Shared vectors:**
  - `shared/fixtures/rich-text.json`: input, kind and expected tree. It's written by the backend test with `ORBIT_UPDATE_FIXTURES=1` and includes hostile inputs.
  - `rich-text-light.json`: hand-maintained, for §5.3.
- **Clients:** each replays both fixtures.
  - Rendering vectors check the structure, not pixels. Web renders into jsdom and asserts elements and text. Android and macOS render to a "plan" (a pure description of rows, styles and links) that the JVM test and the Swift check assert.
  - The same hostile vectors prove that no link with a bad scheme is clickable and no image loads.
- **Contracts:** the Notion, GitHub and Google contract fixtures gain `doc` fields, and their replays assert that the cards use them.
- **Visual:** headless Chrome screenshots on web and `--check-stage` renders on macOS show:
  - a Notion page with headings, a callout, a table and a to-do list;
  - a GitHub issue with code and a task list;
  - an HTML email with quoted text;
  - a diff.

## 9. Risks

| Risk | Mitigation |
| --- | --- |
| Three renderers drift | One tree from the backend, shared vectors for parsing and rendering plans, one visual sample per client |
| A parser bug turns content into active UI | Renderers only know the tree. Static checks forbid HTML renderers in cards. Hostile vectors cover script, style, event attributes, `javascript:`, `data:`, nested depth and huge tables |
| Notion's tag set changes | Unknown tags degrade to their text. Task 1 records the real tags. A contract step fails when a known tag stops parsing |
| Payload growth | `doc` only where content is rich, after clipping. Dropped from the model's copy |
| Email layout tables (newsletters) look broken | Layout tables with one column or no header flatten into paragraphs. Real data tables keep the grid |
| New dependency on the backend | `markdown-it-py` is pure Python and widely used. Pinned in `pyproject.toml` with its plugins |

## 10. Open decisions

- **D1. Where remote content is parsed.** On the backend, as one tree for all clients (recommended), or on each client with platform libraries: `marked` on web, `swift-markdown` on macOS, commonmark-java on Android. That's three parsers to keep in step, plus three HTML sanitizers.
- **D2. Model-written text.** A light subset parsed on each client with shared vectors (recommended), or sending notes through the backend for parsing (adds a round trip to a local-only card).
- **D3. Images.** Never loaded, shown as a chip with alt text (recommended), or loaded on tap through a backend image proxy with size and type limits (more work, and it fetches remote content on the user's behalf).
- **D4. Code highlighting.** Monospace with diff and JSON colouring only (recommended), or full syntax highlighting per language (a dependency per client, or a backend tokenizer).
- **D5. Email.** Render HTML as a tree with quoted history collapsed (recommended), or keep plain text only, as today.

## 11. iPhone and iPad

Requirement 7. No iOS-specific renderer; the replies and cards in the simulator run (24 Nov 2026) rendered through it.
