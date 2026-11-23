"""Rich text in cards (spec: .kiro/specs/rich-text): markdown, Notion markdown, email HTML and Chat markup to the shared
tree, with limits and hostile inputs. Writes shared/fixtures/rich-text.json (ORBIT_UPDATE_FIXTURES=1), which web,
Android and macOS replay through their renderers."""
import json
import os
from pathlib import Path
from hypothesis import HealthCheck, given, settings, strategies as st
from jsonschema import Draft202012Validator
from orbit import richtext
from orbit.richtext.limits import LIMITS
ROOT = Path(__file__).resolve().parents[2]
SCHEMA = Draft202012Validator(json.loads((ROOT / "shared/schemas/rich-text.schema.json").read_text()))
FIXTURE = ROOT / "shared/fixtures/rich-text.json"
NOTION_PAGE = '''Here is the result of "Launch plan":
<page url="https://www.notion.so/Launch-plan-1a2b3c4d5e6f708192a3b4c5d6e7f809" icon="🚀">
<ancestor-path></ancestor-path>
<properties>
{"title":"Launch plan"}
</properties>
<iconMetadata>{"type":"emoji","emoji":"🚀"}</iconMetadata>
<content>
## Goals {color="blue"}
Ship the **beta** to <mention-user url="user://abc">Ada</mention-user> by <mention-date start="2026-12-01"/>.
<callout icon="⚠️" color="red_bg">
Freeze the API first.
</callout>
<callout icon="💡" color="green_bg">
Demo went *well*.
</callout>
- [x] Write the spec
- [ ] Record the demo
  - [ ] Edit the video
<details>
<summary>Open questions</summary>
Who owns <code>release-notes</code>?
</details>
<columns>
<column>
Left side
</column>
<column>
Right side
</column>
</columns>
<table header-row="true">
<tr><td>Owner</td><td>Task</td></tr>
<tr><td>Ada</td><td>API</td></tr>
</table>
<page url="https://www.notion.so/Child-0f1e2d3c4b5a69788796a5b4c3d2e1f0">Child notes</page>
<database url="https://www.notion.so/Tasks-aaaabbbbccccddddeeeeffff00001111" inline="true">Tasks</database>
<unknown-block>Kept text</unknown-block>
<p />
</content>
</page>'''
NOTION_DATABASE = '''<database url="https://www.notion.so/Reading-list-1234567890abcdef1234567890abcdef" inline="false" icon="📚">
The title of this database is: Reading list
<data-sources><data-source url="collection://x"><sqlite-table>CREATE TABLE x (id TEXT)</sqlite-table></data-source></data-sources>
</database>'''
EMAIL = '''<html><head><style>p { color: red }</style><title>Hi</title></head><body>
<div style="font-family:Comic Sans">Hi Ada,<br>The <b>report</b> is <a href="https://reports.example.com/q3" onclick="steal()">ready</a>.
Unsubscribe <a href="javascript:alert(1)">here</a>.</div>
<img src="https://tracker.example.com/open.gif" width="1" height="1">
<img src="https://cdn.example.com/chart.png" alt="Q3 chart">
<table role="presentation"><tr><td><p>Layout cell one</p></td><td><p>Layout cell two</p></td></tr></table>
<table><tr><th>Region</th><th>Revenue</th></tr><tr><td>EU</td><td>12</td></tr><tr><td>US</td><td>30</td></tr></table>
<ul><li>First</li><li>Second<ol><li>Nested</li></ol></li></ul>
<script>document.cookie</script><iframe src="https://evil.example"></iframe><form action="https://evil.example"><input name="pw"></form>
<p>Caf&eacute; &amp; more &lt;tags&gt;</p>
<div class="gmail_quote">On Mon, Bob wrote:<blockquote class="gmail_quote">Earlier message <a href="https://old.example">link</a></blockquote></div>
</body></html>'''
CASES = [
    ("headings and emphasis", "markdown", {}, "# One\n## Two\n#### Four becomes three\n\nSome **bold**, *italic*, ~~strike~~, `code` and ***both***."),
    ("links: safe, unsafe and relative", "markdown", {}, "[site](https://example.com) [mail](mailto:ada@example.com) [js](javascript:alert(1)) [data](data:text/html,x) [file](file:///etc/passwd) [rel](/docs) <https://auto.example> and bare https://bare.example/path."),
    ("lists: bullets, numbers from 3, tasks, nesting", "markdown", {}, "- a\n- b\n  - b1\n\n3. three\n4. four\n\n- [x] done\n- [ ] todo"),
    ("quote, code, rule, table, image", "markdown", {}, "> quoted **text**\n\n```python\nprint('hi')\n```\n\n---\n\n| Left | Center | Right |\n|:-----|:------:|------:|\n| a | b | c |\n\n![Diagram](https://img.example/d.png)"),
    ("raw HTML in markdown", "markdown", {}, "Hello <b>bold</b> <u>under</u><br>next\n\n<script>alert(1)</script>\n\n<div onclick=\"x()\">div text</div>"),
    ("GitHub: mentions, issues, soft breaks", "markdown", {"github_repo": "ada/site"}, "Thanks @ada for #12.\nNext line stays a line.\n\nEmail a@b.com is not a mention, nor is #notanumber."),
    ("markdown file: soft breaks are spaces", "markdown", {"soft_breaks": False}, "A sentence that\nwraps in the file."),
    ("Notion page envelope", "notion", {}, NOTION_PAGE),
    ("Notion database envelope", "notion", {"title": "Reading list"}, NOTION_DATABASE),
    ("Notion review body without an envelope", "notion", {}, "Status update {color=\"gray\"}\n\n<callout>All good</callout>"),
    ("email HTML", "html", {}, EMAIL),
    ("Chat markup", "chat", {}, "Hi *team*, _quick_ ~old~ update with `npm test` for <users/123> and <users/all>: <https://ci.example/run/1|the run>\n```\nexit 0\n```"),
    ("plain text paragraphs and breaks", "plain", {}, "Line one\nline two\n\nSecond paragraph"),
    ("hostile: bidi and zero-width in link text", "markdown", {}, "[github.com\u202egnp.exe](https://evil.example/a) [pay\u200bpal](https://evil.example/b)"),
    ("hostile: depth bomb", "markdown", {}, "> " * 30 + "deep"),
    ("hostile: wide and long table", "markdown", {}, "| " + " | ".join(f"c{i}" for i in range(20)) + " |\n|" + "---|" * 20 + "\n" + "\n".join("| " + " | ".join(str(r) for _ in range(20)) + " |" for r in range(150))),
    ("hostile: long code block", "markdown", {}, "```\n" + "\n".join(f"line {i}" for i in range(500)) + "\n```"),
    ("hostile: HTML attributes and styles", "html", {}, '<p style="position:fixed;top:0;font-size:90px;color:red" onmouseover="x()">Big <span style="color:#f00">red</span> <a href=" javascript:alert(1)">x</a> <a href="https://user:pw@example.com">creds</a></p><svg><a href="https://in.svg">svg link</a></svg>'),
]
def build(kind, options, text):
    if kind == "markdown": return richtext.from_markdown(text, **options)
    if kind == "notion": return richtext.from_notion(text, **options)
    if kind == "html": return richtext.from_html(text)
    if kind == "chat": return richtext.from_chat(text)
    return richtext.from_plain(text)
def walk(value):
    if isinstance(value, dict):
        yield value
        for item in value.values(): yield from walk(item)
    elif isinstance(value, list):
        for item in value: yield from walk(item)
def texts(doc): return " ".join(node["t"] for node in walk(doc) if node.get("type") == "text")
def urls(doc): return [node["url"] for node in walk(doc) if isinstance(node.get("url"), str)]
def first(doc, kind): return next((node for node in walk(doc) if node.get("type") == kind), None)
def test_every_case_is_a_valid_document():
    for name, kind, options, text in CASES:
        doc = build(kind, options, text)
        errors = [error.message for error in SCHEMA.iter_errors(doc)]
        assert not errors, (name, errors[:3])
        assert all(url.startswith(("https:", "http:", "mailto:")) for url in urls(doc)), name
def test_markdown_rules():
    doc = build(*CASES[0][1:])
    assert [block["level"] for block in doc["blocks"] if block["type"] == "heading"] == [1, 2, 3]
    marks = {node["t"]: node.get("marks") for node in walk(doc) if node.get("type") == "text"}
    assert marks["bold"] == ["bold"] and marks["italic"] == ["italic"] and marks["strike"] == ["strike"] and marks["code"] == ["code"] and marks["both"] == ["bold", "italic"]
    links = build(*CASES[1][1:])
    assert urls(links) == ["https://example.com", "mailto:ada@example.com", "https://auto.example", "https://bare.example/path"]
    assert "js" in texts(links) and "rel" in texts(links), "unsafe and relative links keep their text"
    lists = build(*CASES[2][1:])
    numbered = [block for block in lists["blocks"] if block["type"] == "list" and block["ordered"]][0]
    tasks = [block for block in lists["blocks"] if block["type"] == "list" and "checked" in block["items"][0]][0]
    assert numbered["start"] == 3 and [item["checked"] for item in tasks["items"]] == [True, False]
    rich = build(*CASES[3][1:])
    table = first(rich, "table")
    assert table["align"] == ["left", "center", "right"] and first(rich, "code")["language"] == "python" and first(rich, "rule") is not None
    assert first(rich, "ref") == {"type": "ref", "kind": "image", "title": "Diagram", "url": "https://img.example/d.png"}
    raw = build(*CASES[4][1:])
    assert "alert" not in texts(raw) and "div text" in texts(raw) and any(node.get("marks") == ["underline"] for node in walk(raw) if node.get("type") == "text")
def test_github_mentions_and_breaks():
    doc = build(*CASES[5][1:])
    mentions = [(node["kind"], node["label"], node.get("url")) for node in walk(doc) if node.get("type") == "mention"]
    assert mentions == [("user", "@ada", "https://github.com/ada"), ("issue", "#12", "https://github.com/ada/site/issues/12")]
    assert first(doc, "break") is not None and "a@b.com" in texts(doc)
    assert first(build(*CASES[6][1:]), "break") is None
def test_notion_envelope_and_tags():
    doc = build(*CASES[7][1:])
    kinds = [block["type"] for block in doc["blocks"]]
    assert kinds[:4] == ["heading", "paragraph", "callout", "callout"] and "details" in kinds and "columns" in kinds and "table" in kinds
    assert "Launch plan" not in texts(doc), "the envelope (preamble, properties, icon) isn't content"
    assert "{color" not in json.dumps(doc), "colour attributes are dropped"
    assert [block["tone"] for block in doc["blocks"] if block["type"] == "callout"] == ["alert", "ok"]
    assert {(node["kind"], node["label"]) for node in walk(doc) if node.get("type") == "mention"} == {("user", "Ada"), ("date", "2026-12-01")}
    table = first(doc, "table")
    assert [cell[0]["t"] for cell in table["header"]] == ["Owner", "Task"] and len(table["rows"]) == 1
    refs = [(block["kind"], block["title"]) for block in doc["blocks"] if block["type"] == "ref"]
    assert refs == [("page", "Child notes"), ("database", "Tasks")] and "Kept text" in texts(doc)
    database = build(*CASES[8][1:])
    assert database["blocks"] == [{"type": "ref", "kind": "database", "title": "Reading list", "url": "https://www.notion.so/Reading-list-1234567890abcdef1234567890abcdef"}]
def test_email_html():
    doc = build(*CASES[10][1:])
    body = texts(doc)
    for gone in ("color: red", "document.cookie", "steal", "pw", "Comic"): assert gone not in body and gone not in json.dumps(doc), gone
    assert "https://reports.example.com/q3" in urls(doc) and not any("tracker" in url or "evil" in url for url in urls(doc))
    assert "here" in body, "the javascript: link keeps its text"
    assert {"type": "ref", "kind": "image", "title": "Q3 chart", "url": "https://cdn.example.com/chart.png"} in doc["blocks"]
    assert "Layout cell one" in body and len([block for block in doc["blocks"] if block["type"] == "table"]) == 1, "layout tables flatten; the data table stays"
    assert "Café & more <tags>" in body
    quoted = doc["blocks"][-1]
    assert quoted["type"] == "details" and quoted["summary"][0]["t"] == "Quoted text" and "Earlier message" in texts(quoted)
def test_chat_markup():
    doc = build(*CASES[11][1:])
    marks = {node["t"]: node.get("marks") for node in walk(doc) if node.get("type") == "text"}
    assert marks["team"] == ["bold"] and marks["quick"] == ["italic"] and marks["old"] == ["strike"] and marks["npm test"] == ["code"]
    assert [node["label"] for node in walk(doc) if node.get("type") == "mention"] == ["@someone", "@all"]
    assert urls(doc) == ["https://ci.example/run/1"] and first(doc, "code")["text"] == "exit 0"
def test_hostile_inputs_are_contained():
    bidi = build(*CASES[13][1:])
    assert all("\u202e" not in node["t"] and "\u200b" not in node["t"] for node in walk(bidi) if node.get("type") == "text")
    deep = build(*CASES[14][1:])
    depth = lambda value, level=0: max([level] + [depth(block, level + 1) for block in value.get("blocks", [])]) if isinstance(value, dict) else level
    assert max(depth(block) for block in deep["blocks"]) <= LIMITS["depth"] and "deep" in texts(deep)
    table = first(build(*CASES[15][1:]), "table")
    assert len(table["header"]) == LIMITS["tableColumns"] and len(table["rows"]) == LIMITS["tableRows"]
    code = build(*CASES[16][1:])
    assert len(first(code, "code")["text"].split("\n")) == LIMITS["codeLines"] and code["truncated"]["chars"] > 0
    styled = build(*CASES[17][1:])
    assert "position" not in json.dumps(styled) and "svg link" not in texts(styled) and urls(styled) == []
def test_limits_cap_nodes_and_record_truncation():
    doc = richtext.from_markdown("\n".join(f"- item {index}" for index in range(5000)))
    assert sum(1 for _ in walk(doc)) < LIMITS["nodes"] * 3 and doc["truncated"]["blocks"] + doc["truncated"]["chars"] > 0
    assert not list(SCHEMA.iter_errors(doc))
def test_parsing_never_raises():
    for value in (None, "", "<", "<<<>>>", "```", "| a |\n|-|", "<table><tr><td>", "<callout>", "<page url=\"x\">", "\x00\x1b[31mred"):
        for build_one in (richtext.from_markdown, richtext.from_notion, richtext.from_html, richtext.from_chat, richtext.from_plain):
            doc = build_one(value)
            assert doc["v"] == 1 and not list(SCHEMA.iter_errors(doc))
ALPHABET = st.sampled_from(list("ab \n*_~`#>-|[]()<>/!\"=:.1") + ["https://x.test", "javascript:", "<b>", "</b>", "<a href=", "<callout>", "</callout>", "<script>", "```", "- [ ] ", "<mention-user url=\"u\">", "\u202e", "\u200b"])
@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(parts=st.lists(ALPHABET, max_size=80), kind=st.sampled_from(["markdown", "notion", "html", "chat", "plain"]))
def test_property_output_is_valid_bounded_safe_and_deterministic(parts, kind):
    text = "".join(parts)
    doc = build(kind, {}, text)
    assert not list(SCHEMA.iter_errors(doc))
    assert all(url.startswith(("https:", "http:", "mailto:")) for url in urls(doc))
    assert sum(len(node.get("t", "")) for node in walk(doc) if node.get("type") == "text") <= LIMITS["chars"]
    assert build(kind, {}, text) == doc
def test_shapers_attach_documents():
    from orbit.workspace import intents as google
    thread = google.thread({"messages": [{"id": "m1", "subject": "Hi", "htmlBody": EMAIL, "plaintextBody": "plain"}]})
    assert thread["messages"][0]["text"] == "plain" and first(thread["messages"][0]["doc"], "details") is not None, "HTML renders as a tree; the text field is unchanged"
    chat = google.chat_messages({"messages": [{"messageId": "c1", "plaintextBody": "*hi*"}]})
    assert chat["messages"][0]["doc"]["blocks"][0]["inlines"][0]["marks"] == ["bold"]
    from orbit.github import intents as github
    log = github.card("job_log", {"repo": "ada/site", "jobId": 1}, [{"content": [{"type": "text", "text": "\x1b[31mFAIL\x1b[0m ok"}]}])
    assert log["text"] == "FAIL ok" and log["language"] == "log"
def test_fixture():
    cases = [{"name": name, "kind": kind, **({"options": options} if options else {}), "input": text, "doc": build(kind, options, text)} for name, kind, options, text in CASES]
    text = json.dumps({"description": "Rich text vectors (spec: .kiro/specs/rich-text), written by backend/tests/test_richtext.py from the real parsers. Each client renders every `doc` and checks structure: no clickable unsafe link, no image loaded, headings capped, tables bounded. Inputs are for reference; clients never parse them.",
                       "schema": "shared/schemas/rich-text.schema.json", "cases": cases}, indent=1, ensure_ascii=False) + "\n"
    if os.getenv("ORBIT_UPDATE_FIXTURES") == "1": FIXTURE.write_text(text)
    assert FIXTURE.exists(), "Run once with ORBIT_UPDATE_FIXTURES=1."
    assert json.loads(FIXTURE.read_text()) == json.loads(text), "The parser output changed. Review, then regenerate with ORBIT_UPDATE_FIXTURES=1."
