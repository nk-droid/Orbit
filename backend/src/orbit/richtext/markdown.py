"""CommonMark + GFM (tables, task lists, strikethrough, autolinks) to the rich text tree (spec §5.1), with markdown-it-py.
Raw HTML inside markdown goes through the HTML allow-list, never kept as HTML. Options: `soft_breaks` keeps single line
breaks (GitHub comments and Notion treat them as breaks; files don't), `github_repo` turns @user and #123 into mentions."""
import re
from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin
from . import html as html_rich
_md = MarkdownIt("commonmark", {"linkify": True, "html": True, "typographer": False, "maxNesting": 100}).enable(["table", "strikethrough", "linkify"]).use(tasklists_plugin)
_md.validateLink = lambda url: True  # links are checked once, in limits.safe_url, so unsafe ones keep their text
TAG = re.compile(r"^<(/?)([a-zA-Z][\w-]*)([^>]*?)(/?)>$", re.S)
ATTR = re.compile(r'([\w-]+)\s*=\s*"([^"]*)"|([\w-]+)\s*=\s*\'([^\']*)\'')
INLINE_MARKS = {"b": "bold", "strong": "bold", "i": "italic", "em": "italic", "u": "underline", "s": "strike", "del": "strike", "strike": "strike", "code": "code", "kbd": "code"}
MENTIONS = {"mention-user": "user", "mention-page": "page", "mention-database": "page", "mention-date": "date", "mention-link-preview": "page"}
def attrs(text): return {match.group(1) or match.group(3): match.group(2) if match.group(1) else match.group(4) for match in ATTR.finditer(text or "")}
class _Inline:
    """Turns an inline token's children into inline nodes, tracking marks, links and Notion mentions."""
    def __init__(self, soft_breaks, github_repo):
        self.soft_breaks, self.repo = soft_breaks, github_repo
        self.images = []
    def convert(self, children):
        out, marks, stack = [], [], []  # stack: open links and mentions, each (node, previous out)
        def text(value, extra=()):
            if not value: return
            current = sorted(set(marks) | set(extra))
            for node in self._github(value) if self.repo is not None and "code" not in current else [{"type": "text", "t": value}]:
                if node["type"] == "text" and current: node["marks"] = current
                out.append(node)
        for token in children or []:
            kind = token.type
            if kind == "text": text(token.content)
            elif kind == "softbreak": out.append({"type": "break"} if self.soft_breaks else {"type": "text", "t": " "})
            elif kind == "hardbreak": out.append({"type": "break"})
            elif kind == "code_inline": text(token.content, ("code",))
            elif kind in ("strong_open", "em_open", "s_open"): marks.append({"strong_open": "bold", "em_open": "italic", "s_open": "strike"}[kind])
            elif kind in ("strong_close", "em_close", "s_close"):
                mark = {"strong_close": "bold", "em_close": "italic", "s_close": "strike"}[kind]
                if mark in marks: marks.remove(mark)
            elif kind == "link_open":
                stack.append(({"type": "link", "url": token.attrGet("href") or "", "inlines": []}, out)); out = stack[-1][0]["inlines"]
            elif kind == "link_close" and stack and stack[-1][0]["type"] == "link":
                node, previous = stack.pop(); out = previous; out.append(node)
            elif kind == "image":
                alt = "".join(child.content for child in token.children or []) or token.content
                self.images.append({"type": "ref", "kind": "image", "title": alt.strip(), "url": token.attrGet("src") or ""})
            elif kind == "html_inline":
                match = TAG.match(token.content.strip())
                if not match: continue
                closing, name, rest, selfclose = match.group(1) == "/", match.group(2).lower(), match.group(3), match.group(4) == "/"
                if name == "input": continue  # task-list check box, handled on the list item
                if name == "br": out.append({"type": "break"})
                elif name in INLINE_MARKS:
                    if closing and INLINE_MARKS[name] in marks: marks.remove(INLINE_MARKS[name])
                    elif not closing and not selfclose: marks.append(INLINE_MARKS[name])
                elif name == "a":
                    if not closing: stack.append(({"type": "link", "url": attrs(rest).get("href", ""), "inlines": []}, out)); out = stack[-1][0]["inlines"]
                    elif stack and stack[-1][0]["type"] == "link": node, previous = stack.pop(); out = previous; out.append(node)
                elif name in MENTIONS:
                    values = attrs(rest)
                    if name == "mention-date" and (selfclose or not closing):
                        label = " → ".join(value for value in (values.get("start"), values.get("end")) if value)
                        if selfclose or label: out.append({"type": "mention", "kind": "date", "label": label}); continue
                    if selfclose: out.append({"type": "mention", "kind": MENTIONS[name], "label": values.get("title") or values.get("url", ""), "url": values.get("url", "")})
                    elif not closing: stack.append(({"type": "mention", "kind": MENTIONS[name], "label": "", "url": values.get("url", ""), "_inlines": []}, out)); out = stack[-1][0]["_inlines"]
                    elif stack and stack[-1][0]["type"] == "mention":
                        node, previous = stack.pop(); out = previous
                        node["label"] = "".join(item.get("t", "") for item in node.pop("_inlines") if item["type"] == "text").strip() or node["label"]
                        if node["label"]: out.append(node)
        while stack:  # unclosed links or mentions keep their text
            node, previous = stack.pop()
            inner = node.get("inlines") if node["type"] == "link" else node.get("_inlines")
            previous.extend(inner or []); out = previous
        return out
    def _github(self, value):
        """@user and #123 as mentions (GitHub markdown only)."""
        out, last = [], 0
        for match in re.finditer(r"(?<![\w/@.-])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))(?![\w-])|(?<![\w&/#])#(\d{1,7})\b", value):
            if match.start() > last: out.append({"type": "text", "t": value[last:match.start()]})
            if match.group(1): out.append({"type": "mention", "kind": "user", "label": "@" + match.group(1), "url": f"https://github.com/{match.group(1)}"})
            else: out.append({"type": "mention", "kind": "issue", "label": "#" + match.group(2), **({"url": f"https://github.com/{self.repo}/issues/{match.group(2)}"} if self.repo else {})})
            last = match.end()
        if last < len(value): out.append({"type": "text", "t": value[last:]})
        return out
def _blocks(tokens, start, end, inline):
    """Block tokens [start, end) to blocks."""
    out, i = [], start
    def close_of(index):
        depth, j = 0, index
        while j < end:
            depth += tokens[j].nesting
            if depth == 0: return j
            j += 1
        return end - 1
    while i < end:
        token = tokens[i]
        kind = token.type
        if kind == "heading_open":
            out.append({"type": "heading", "level": int(token.tag[1]), "inlines": inline.convert(tokens[i + 1].children)})
            i = close_of(i) + 1; continue
        if kind == "paragraph_open":
            converted = inline.convert(tokens[i + 1].children)
            if converted: out.append({"type": "paragraph", "inlines": converted})
            if inline.images: out.extend(inline.images); inline.images = []
            i = close_of(i) + 1; continue
        if kind in ("bullet_list_open", "ordered_list_open"):
            close = close_of(i); items, j = [], i + 1
            while j < close:
                if tokens[j].type == "list_item_open":
                    item_close = close_of(j)
                    checked = None
                    if "task-list-item" in (tokens[j].attrGet("class") or ""):
                        first = next((t for t in tokens[j:item_close] if t.type == "inline"), None)
                        box = next((c for c in (first.children or []) if c.type == "html_inline" and "task-list-item-checkbox" in c.content), None) if first else None
                        checked = bool(box and "checked" in box.content)
                    items.append({**({"checked": checked} if checked is not None else {}), "blocks": _blocks(tokens, j + 1, item_close, inline)})
                    j = item_close + 1
                else: j += 1
            start_attr = token.attrGet("start")
            out.append({"type": "list", "ordered": kind == "ordered_list_open", "items": items, **({"start": int(start_attr)} if start_attr else {})})
            i = close + 1; continue
        if kind == "blockquote_open":
            close = close_of(i); out.append({"type": "quote", "blocks": _blocks(tokens, i + 1, close, inline)}); i = close + 1; continue
        if kind in ("fence", "code_block"):
            out.append({"type": "code", "text": token.content, "language": (token.info or "").split()[0] if token.info else ""}); i += 1; continue
        if kind == "hr": out.append({"type": "rule"}); i += 1; continue
        if kind == "table_open":
            close = close_of(i); header, rows, align, row, section = [], [], [], None, None
            for t in tokens[i + 1:close]:
                if t.type == "thead_open": section = "head"
                elif t.type == "tbody_open": section = "body"
                elif t.type == "tr_open": row = []
                elif t.type in ("th_open", "td_open"):
                    style = t.attrGet("style") or ""
                    if section == "head": align.append("left" if "left" in style else "center" if "center" in style else "right" if "right" in style else None)
                elif t.type == "inline" and row is not None: row.append(inline.convert(t.children))
                elif t.type == "tr_close":
                    if section == "head": header = row
                    else: rows.append(row)
                    row = None
            out.append({"type": "table", "header": header, "rows": rows, "align": align})
            i = close + 1; continue
        if kind == "html_block":
            out.extend(html_rich.to_blocks(token.content)); i += 1; continue
        i += 1
    return out
MAX_INPUT = 300_000
LABEL_BUDGET = 200_000
_BRACKETS = re.compile(r"\\.|[\[\]]", re.S)
def _limit_brackets(text):
    """markdown-it looks for the end of a link label from every '[' and re-reads everything in between, so cost grows with
    brackets x length (50,000 unclosed '[' take 10 s). Each '[' is charged the length it makes the parser read (to its ']',
    or to the end if none); once the total passes LABEL_BUDGET the rest are escaped and stay literal text. Linear, skips
    backslash pairs, and leaves ordinary documents untouched."""
    if text.count("[") < 50: return text
    opens, costs, stack = [], [], []
    for match in _BRACKETS.finditer(text):
        token = match.group(0)
        if token == "[": stack.append(len(opens)); opens.append(match.start()); costs.append(len(text) - match.start())
        elif token == "]" and stack:
            index = stack.pop(); costs[index] = match.start() - opens[index]
    total, escape = 0, []
    for position, cost in zip(opens, costs):
        total += cost
        if total > LABEL_BUDGET: escape.append(position)
    if not escape: return text
    out, last = [], 0
    for position in escape: out.append(text[last:position]); out.append("\\["); last = position + 1
    out.append(text[last:])
    return "".join(out)
def to_blocks(text, soft_breaks=True, github_repo=None):
    inline = _Inline(soft_breaks, github_repo)
    tokens = _md.parse(_limit_brackets((text or "")[:MAX_INPUT]))
    return _blocks(tokens, 0, len(tokens), inline)
def inline_of(text, soft_breaks=True):
    """Inline nodes for a short markdown string (a Notion <summary>, a table cell)."""
    blocks = to_blocks(text, soft_breaks)
    out = []
    for block in blocks:
        if block.get("inlines"):
            if out: out.append({"type": "text", "t": " "})
            out.extend(block["inlines"])
    return out
