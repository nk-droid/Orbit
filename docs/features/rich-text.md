# Rich text in cards

1. [Documentation index](../README.md)

Available on web, Android, macOS and iOS. Apple targets share the Swift parser and renderer; source content remains subject to each integration's consent and confirmation rules.

Spec: `.kiro/specs/rich-text/`. Schema: `shared/schemas/rich-text.schema.json`. Config, limits and labels: `shared/config/rich-text.json`.

Cards render markdown, Notion pages, GitHub text, email HTML and Google Chat markup as documents instead of raw source. That covers headings, emphasis, lists and task lists, quotes, callouts, collapsible sections, tables, code blocks, page chips and mentions.

## How it works

- **Remote content is parsed once, on the backend** (`backend/src/orbit/richtext/`).
  - `markdown.py`: CommonMark and GFM, with `markdown-it-py`.
  - `notion.py`: Notion's `notion-fetch` envelope. Only `<content>` renders; a database becomes a chip. It also handles callouts, details, columns, tables, page and database chips and mentions, and drops colour attributes.
  - `html.py`: an allow-list for email.
    - Scripts, styles, frames, forms and SVG are dropped, together with their contents.
    - Gmail quoted history is collapsed under "Quoted text".
    - Tracking pixels are removed.
    - Layout tables are flattened into paragraphs.
  - `chat.py`: Google Chat markup.
  - `limits.py`: every document ends here. It caps nodes, depth, table size, code lines and characters, keeps only safe link schemes, and removes bidi and zero-width characters from link text.
- **Shapers attach a `doc`** next to the existing text fields:

  | Integration | Where the `doc` goes |
  | --- | --- |
  | Notion | page, each item of pages, and `bodyDoc` on reviews |
  | GitHub | `bodyDoc` and comment `doc` on items, `bodyDoc` on reviews, `doc` on markdown files, and a `language` hint on every code card |
  | Gmail | each message in a thread |
  | Google Chat | each message |

  The text fields don't change, and the model never receives a `doc`: each client removes `doc` and `bodyDoc` from its copy of a tool result.
- **Model-written text is parsed on each device** with a light markdown subset. This covers notes, checklists, chart notes, the reply line and Orbit's lines in the Conversation panel. The implementations are:
  - web: `lib/rich-text.ts` `parseLight`, the reference implementation;
  - Android: `RichText.kt`;
  - Apple: `Features/Cards/RichText.swift` (shared by macOS/iOS).

  The TypeScript, Kotlin and Swift parsers produce the trees in `shared/fixtures/rich-text-light.json`. Tables, HTML and images in model text stay plain text. Drafts you're about to send (emails, Chat messages) are shown as typed, because formatting there would misrepresent what gets sent.
- **Renderers are native:**

  | Client | Renderer | Code blocks |
  | --- | --- | --- |
  | Web | `app/RichText.tsx` | `CodeBlock` |
  | Android | `RichTextUi.kt` | `CodeBlock.kt` |
  | macOS and iOS | `RichTextView.swift` | `CodeBlockView` |

  Code blocks have Copy, line numbers for files, coloured diffs and JSON, and logs with their colour codes removed. Wide code and tables scroll sideways inside their own box, with no visible scroll bar.

## Safety

- **Nothing in the content runs.** Renderers only see the tree. A static check on each client fails if card code uses `dangerouslySetInnerHTML`, a web view, `Html.fromHtml` or an HTML attributed string.
- **Nothing loads.** An image is shown as a chip with its alt text and host, saying "Image not loaded".
- **Links:**
  - Only `https`, `http` and `mailto` are kept; any other link keeps its text but isn't clickable.
  - A link shows its real host, decoded from punycode, whenever its text names a different domain.
  - Links open only after passing the URL check.
- **Content can't look like Orbit.** Content can't set colours, fonts or sizes. Headings stay smaller than the card title, task boxes are read-only, and the untrusted-content line on each card stays.

## Verification

- **Backend:** `backend/tests/test_richtext.py` covers each rule, the Notion envelope and tags, email HTML, Chat, limits, hostile inputs and a Hypothesis property. It writes `shared/fixtures/rich-text.json` with `ORBIT_UPDATE_FIXTURES=1`.
- **Clients:** each one replays both fixtures.
  - Web: `npm run test:rich-text`. Running it with `ORBIT_UPDATE_FIXTURES=1` rewrites the light vectors from the reference parser.
  - Android: `RichTextTest.kt`.
  - macOS: `scripts/check-rich-text.swift`.
- **Contracts:** the Notion, GitHub and Google contract fixtures carry the `doc` fields, and every client's replay asserts them.
- **macOS sample:** `ORBIT_STAGE_SAMPLE=richtext Orbit.app/Contents/MacOS/Orbit --check-stage` renders sample cards to `/tmp/orbit-stage.png` (override with `ORBIT_STAGE_PNG`). The offscreen renderer can't draw scroll views, so long cards overlap there.
- **Real Notion check:** on 23 Nov 2026 I recorded the envelope structure of real Notion pages (tags only, no content): `page`, `ancestor-path`, `properties`, `iconMetadata`, `content`, `code`, `database` and `data-sources`.
- **Not yet checked on screen:**
  - Android rendering on a device.
  - A web screenshot pass.
  - A real HTML email (Google isn't configured on this machine).
