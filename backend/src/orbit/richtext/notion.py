"""Notion-flavoured markdown to the rich text tree (spec §5.1). `notion-fetch` returns an envelope: a preamble line, then
<page url><ancestor-path/><properties>{…}</properties><iconMetadata/><content>markdown</content></page>, or a <database>
with data sources, schema and views (task 1 of the spec, recorded 23 Nov 2026). Only <content> is rendered; a database
becomes a reference chip. Block tags map to tree blocks, colour attributes are dropped and unknown tags keep their text."""
import re
from . import html as html_rich, markdown
BLOCK_TAGS = ("callout", "details", "columns", "column", "page", "database", "table", "file", "pdf", "video", "audio", "image", "embed", "synced_block", "synced_block_reference", "meeting-notes", "unknown", "toggle", "empty-block")
OPEN = re.compile(r"^[ \t]*<(" + "|".join(re.escape(tag) for tag in BLOCK_TAGS) + r")\b([^>]*?)(/?)>", re.M)
COLOR = re.compile(r'\s*\{\s*color\s*=\s*"[^"]*"\s*\}')
TONES = {"red": "alert", "orange": "warn", "yellow": "warn", "brown": "warn", "green": "ok", "blue": "info", "purple": "info", "pink": "info", "gray": "info", "default": "info"}
def _matching(text, tag, start):
    """Index just after the </tag> that closes the <tag …> ending at `start`, honouring nesting; len(text) when unclosed."""
    depth, position = 1, start
    pattern = re.compile(rf"<(/?){re.escape(tag)}\b[^>]*?(/?)>")
    for match in pattern.finditer(text, start):
        if match.group(1): depth -= 1
        elif not match.group(2): depth += 1
        if depth == 0: return match.start(), match.end()
    return len(text), len(text)
def _tone(values):
    color = (values.get("color") or "").replace("_background", "").replace("_bg", "")
    return TONES.get(color, "info")
def _link(value):
    """Notion wraps some links in double braces: {{https://app.notion.com/…}}."""
    return re.sub(r"^\{\{(.*)\}\}$", r"\1", value or "")
def segment(text):
    """Blocks for a run of Notion markdown that may contain block tags."""
    text = COLOR.sub("", text or "")
    out, position = [], 0
    while True:
        match = OPEN.search(text, position)
        if not match:
            out.extend(markdown.to_blocks(text[position:])); return out
        out.extend(markdown.to_blocks(text[position:match.start()]))
        tag, values, selfclose = match.group(1), markdown.attrs(match.group(2)), match.group(3) == "/"
        if selfclose: inner, after = "", match.end()
        else:
            inner_end, after = _matching(text, tag, match.end())
            inner = text[match.end():inner_end]
        position = after
        if tag == "callout": out.append({"type": "callout", "tone": _tone(values), "blocks": segment(inner)})
        elif tag in ("details", "toggle"):
            summary = re.search(r"<summary>(.*?)</summary>", inner, re.S)
            body = inner[summary.end():] if summary else inner
            out.append({"type": "details", "summary": markdown.inline_of(summary.group(1)) if summary else [{"type": "text", "t": "Details"}], "blocks": segment(body)})
        elif tag == "columns":
            columns, cursor = [], 0
            for column in re.finditer(r"<column\b[^>]*>", inner):
                if column.start() < cursor: continue
                end, cursor = _matching(inner, "column", column.end())
                columns.append(segment(inner[column.end():end]))
            out.append({"type": "columns", "columns": columns or [segment(inner)]})
        elif tag == "column": out.extend(segment(inner))
        elif tag in ("page", "database"):
            out.append({"type": "ref", "kind": tag, "title": html_rich.text_of(html_rich.parse(inner)).strip() or values.get("title", ""), "url": _link(values.get("url"))})
        elif tag == "table":
            source = f"<table>{inner}</table>"
            if values.get("header-row") == "true": source = re.sub(r"<tr\b[^>]*>(.*?)</tr>", lambda row: "<tr>" + row.group(1).replace("<td", "<th").replace("</td>", "</th>") + "</tr>", source, count=1, flags=re.S)
            out.extend(html_rich.to_blocks(source))
        elif tag in ("file", "pdf", "video", "audio", "embed", "image"):
            title = html_rich.text_of(html_rich.parse(inner)).strip() or values.get("caption", "") or values.get("name", "")
            out.append({"type": "ref", "kind": "image" if tag == "image" else "embed" if tag in ("embed", "video", "audio") else "file", "title": title, "url": values.get("src") or values.get("url", "")})
        elif tag == "empty-block": continue
        else: out.extend(segment(inner))  # synced blocks, meeting notes, unknown: their content
def to_blocks(text, title=None, url=None):
    """The page's content blocks; a database is a reference chip; plain markdown without an envelope is parsed as is."""
    text = text or ""
    content = re.search(r"<content>(.*?)(?:</content>|$)", text, re.S)
    if content: return segment(content.group(1))
    if re.match(r"\s*(?:[^<\n]*\n)?\s*<database\b", text):
        head = re.search(r"<database\b([^>]*)>", text)
        values = markdown.attrs(head.group(1)) if head else {}
        return [{"type": "ref", "kind": "database", "title": title or "Database", "url": _link(values.get("url")) or url or ""}]
    text = re.sub(r"</?(?:page|ancestor-path|properties|iconMetadata)\b[^>]*>", "", re.sub(r"<(properties|iconMetadata|ancestor-path)>.*?</\1>", "", text, flags=re.S))
    return segment(text)
