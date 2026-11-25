"""HTML (email bodies, HTML inside markdown) to the rich text tree through an allow-list (spec §5.1). Nothing from the HTML
survives except text, structure and safe link targets: no attributes, styles, scripts or remote loads. Gmail's quoted
history becomes a collapsed "Quoted text" block, tracking pixels disappear and layout tables flatten into paragraphs."""
import re
from html.parser import HTMLParser
from .limits import CONFIG
MAX_DEPTH = 100  # deeper nesting is flattened to text (recursion below follows the tree)
DROP = {"script", "style", "head", "title", "iframe", "object", "embed", "form", "svg", "math", "noscript", "template", "select", "textarea", "button", "audio", "video", "canvas", "meta", "link", "base"}
VOID = {"br", "hr", "img", "input", "meta", "link", "base", "col", "area", "source", "wbr", "param", "track"}
BLOCK = {"p", "div", "section", "article", "main", "header", "footer", "aside", "nav", "center", "body", "html", "figure", "figcaption", "address", "dl", "dt", "dd", "fieldset", "legend", "details", "summary"}
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 3, "h5": 3, "h6": 3}
MARKS = {"b": "bold", "strong": "bold", "i": "italic", "em": "italic", "cite": "italic", "u": "underline", "ins": "underline", "s": "strike", "del": "strike", "strike": "strike", "code": "code", "tt": "code", "kbd": "code", "samp": "code"}
class Node:
    __slots__ = ("tag", "attrs", "children", "parent")
    def __init__(self, tag, attrs=None, parent=None):
        self.tag, self.attrs, self.children, self.parent = tag, dict(attrs or {}), [], parent
class _Tree(HTMLParser):
    """A tolerant light DOM: unknown end tags are ignored, unclosed tags close with their parent, dropped tags lose their contents."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.node = Node("root"); self.dropping = 0; self.depth = 0; self.flat = False
    def handle_starttag(self, tag, attrs):
        if self.flat: return
        if self.depth >= MAX_DEPTH and not self.dropping: self.flat = True; return  # past the depth limit only text is kept
        if self.dropping: self.dropping += tag not in VOID; return
        if tag in DROP:
            if tag not in VOID: self.dropping = 1
            return
        if tag == "p" and self._open("p"): self._close("p")  # a <p> closes an open <p>
        if tag == "li" and self._open("li", stop=("ul", "ol")): self._close("li")
        if tag in ("td", "th") and self._open(tag, stop=("tr",)): self._close(tag)
        if tag == "tr" and self._open("tr", stop=("table",)): self._close("tr")
        node = Node(tag, [(key, value or "") for key, value in attrs], self.node)
        self.node.children.append(node)
        if tag not in VOID: self.node = node; self.depth += 1
    def handle_startendtag(self, tag, attrs):
        if self.dropping or tag in DROP: return
        self.node.children.append(Node(tag, [(key, value or "") for key, value in attrs], self.node))
    def handle_endtag(self, tag):
        if self.flat: return
        if self.dropping:
            if tag not in VOID: self.dropping -= 1
            return
        if self._open(tag): self._close(tag)
    def handle_data(self, data):
        if not self.dropping and data: self.node.children.append(data)
    def _open(self, tag, stop=()):
        node = self.node
        while node is not None and node.tag != "root":
            if node.tag == tag: return True
            if node.tag in stop: return False
            node = node.parent
        return False
    def _close(self, tag):
        while self.node.tag != "root":
            closing = self.node; self.node = self.node.parent; self.depth -= 1
            if closing.tag == tag: return
def parse(value):
    tree = _Tree()
    try: tree.feed(value or ""); tree.close()
    except Exception: pass  # a broken document keeps what was parsed so far
    return tree.root
def text_of(node):
    if isinstance(node, str): return node
    if node.tag == "br": return "\n"
    return "".join(text_of(child) for child in node.children)
def _space(text): return re.sub(r"[ \t\n\r\f\v\u00a0]+", " ", text)
def _quoted(node):
    classes = node.attrs.get("class", "").split()
    return "gmail_quote" in classes or "gmail_extra" in classes or (node.tag == "blockquote" and node.attrs.get("type") == "cite") or "yahoo_quoted" in classes or node.attrs.get("id") == "appendonsend"
def _pixel(node):
    def size(key):
        value = node.attrs.get(key, "")
        match = re.match(r"\s*(\d+)", value) or re.search(rf"{key}\s*:\s*(\d+)px", node.attrs.get("style", ""))
        return int(match.group(1)) if match else None
    width, height = size("width"), size("height")
    return (width is not None and width <= 2) or (height is not None and height <= 2) or "display:none" in node.attrs.get("style", "").replace(" ", "")
def _layout_table(node):
    rows = [row for row in _descend(node, "tr")]
    if node.attrs.get("role") == "presentation" or any(_descend(cell, "table") for row in rows for cell in row.children if isinstance(cell, Node)): return True
    headers = any(isinstance(cell, Node) and cell.tag == "th" for row in rows for cell in row.children)
    widths = [len([cell for cell in row.children if isinstance(cell, Node) and cell.tag in ("td", "th")]) for row in rows]
    return not rows or max(widths or [0]) <= 1 or (not headers and len(rows) <= 1)
def _descend(node, tag):
    found = []
    for child in node.children:
        if isinstance(child, Node):
            if child.tag == tag: found.append(child)
            elif child.tag != "table": found.extend(_descend(child, tag))
    return found
def inlines(node, marks=()):
    out = []
    for child in node.children if isinstance(node, Node) else [node]:
        if isinstance(child, str):
            text = _space(child)
            if text: out.append({"type": "text", "t": text, **({"marks": sorted(set(marks))} if marks else {})})
            continue
        tag = child.tag
        if tag == "br": out.append({"type": "break"})
        elif tag == "a":
            inner = inlines(child, marks)
            out.append({"type": "link", "url": child.attrs.get("href", ""), "inlines": inner})
        elif tag in MARKS: out.extend(inlines(child, marks + (MARKS[tag],)))
        elif tag == "img":
            if not _pixel(child):
                alt = _space(child.attrs.get("alt", "")).strip()
                out.append({"type": "text", "t": f"[{alt or CONFIG['labels']['refKinds']['image']}]", **({"marks": sorted(set(marks))} if marks else {})})
        elif tag == "input": continue
        else: out.extend(inlines(child, marks))
    return out
INLINE_BLOCKERS = BLOCK | set(HEADINGS) | {"ul", "ol", "li", "blockquote", "pre", "table", "hr", "tr", "td", "th", "tbody", "thead", "tfoot"}
def blocks(node):
    """Block-level conversion: runs of inline content become paragraphs; block tags become their tree blocks."""
    out, run = [], []
    def flush():
        if not run: return
        holder = Node("span"); holder.children = list(run); run.clear()
        inline = inlines(holder)
        if any(item["type"] != "text" or item["t"].strip() for item in inline): out.append({"type": "paragraph", "inlines": inline})
    for child in node.children:
        if isinstance(child, str) or child.tag not in INLINE_BLOCKERS:
            if isinstance(child, Node) and child.tag == "img" and not _pixel(child) and _safe_src(child):
                flush(); out.append({"type": "ref", "kind": "image", "title": _space(child.attrs.get("alt", "")).strip() or CONFIG["labels"]["imageNotLoaded"], "url": _safe_src(child)})
                continue
            run.append(child); continue
        flush()
        tag = child.tag
        if _quoted(child):
            inner = blocks(child)
            if inner: out.append({"type": "details", "summary": [{"type": "text", "t": CONFIG["labels"]["quoted"]}], "blocks": inner})
        elif tag in HEADINGS: out.append({"type": "heading", "level": HEADINGS[tag], "inlines": inlines(child)})
        elif tag in ("ul", "ol"):
            items = [{"blocks": blocks(li)} for li in child.children if isinstance(li, Node) and li.tag == "li"]
            start = child.attrs.get("start", "")
            out.append({"type": "list", "ordered": tag == "ol", "items": items, **({"start": int(start)} if tag == "ol" and start.isdigit() else {})})
        elif tag == "li": out.append({"type": "list", "ordered": False, "items": [{"blocks": blocks(child)}]})
        elif tag == "blockquote": out.append({"type": "quote", "blocks": blocks(child)})
        elif tag == "pre": out.append({"type": "code", "text": text_of(child).strip("\n")})
        elif tag == "hr": out.append({"type": "rule"})
        elif tag == "table":
            if _layout_table(child):
                for row in _descend(child, "tr"):
                    for cell in row.children:
                        if isinstance(cell, Node): out.extend(blocks(cell))
            else:
                rows = [[inlines(cell) for cell in row.children if isinstance(cell, Node) and cell.tag in ("td", "th")] for row in _descend(child, "tr")]
                first = _descend(child, "tr")[0]
                header_row = any(isinstance(cell, Node) and cell.tag == "th" for cell in first.children)
                out.append({"type": "table", "header": rows[0] if header_row else [], "rows": rows[1:] if header_row else rows})
        else: out.extend(blocks(child))
    flush()
    return out
def _safe_src(node):
    from .limits import safe_url
    url = safe_url(node.attrs.get("src"))
    return url if url and not url.startswith("mailto:") else None
def to_blocks(value): return blocks(parse(value))
