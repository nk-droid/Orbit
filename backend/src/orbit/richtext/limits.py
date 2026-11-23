"""Limits and clean-up for the rich text tree (spec: .kiro/specs/rich-text §4, §7): node, depth, table, code and character
caps; safe link schemes only; bidi and zero-width characters removed from link text; empty nodes dropped; adjacent text
with the same marks merged. Every parser ends here, so these rules hold for all content."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
ROOT = Path(__file__).resolve().parents[4]
CONFIG = json.loads((ROOT / "shared/config/rich-text.json").read_text())
LIMITS = CONFIG["limits"]
SCHEMES = set(CONFIG["linkSchemes"])
HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
def safe_url(value):
    """https, http or mailto, with no credentials, controls or spaces; anything else is None (rendered as plain text)."""
    if not isinstance(value, str): return None
    value = value.strip()
    if not value or len(value) > 2000 or CONTROL.search(value) or HIDDEN.search(value) or any(char.isspace() for char in value): return None
    try: part = urlsplit(value)
    except ValueError: return None
    scheme = part.scheme.lower()
    if scheme not in SCHEMES: return None
    if scheme in ("http", "https"):
        if not part.hostname or part.username or part.password: return None
    elif not part.path or "@" not in part.path: return None
    return value
def strip_ansi(text): return ANSI.sub("", text or "")
def clean_text(text, hidden=False):
    text = CONTROL.sub("", (text or "").replace("\r\n", "\n").replace("\r", "\n"))
    return HIDDEN.sub("", text) if hidden else text
class _Budget:
    def __init__(self):
        self.nodes, self.chars, self.cut_blocks, self.cut_chars = 0, 0, 0, 0
    def take(self, chars=0):
        if self.nodes >= LIMITS["nodes"] or self.chars >= LIMITS["chars"]: return False
        self.nodes += 1; self.chars += chars
        return True
def _inlines(items, budget, in_link=False):
    out = []
    for item in items or []:
        kind = item.get("type")
        if kind == "text":
            text = clean_text(item.get("t", ""), hidden=in_link)
            if not text: continue
            room = LIMITS["chars"] - budget.chars
            if room <= 0: budget.cut_chars += len(text); continue
            if len(text) > room: budget.cut_chars += len(text) - room; text = text[:room]
            if not budget.take(len(text)): budget.cut_chars += len(text); continue
            marks = sorted(set(item.get("marks") or []))
            node = {"type": "text", "t": text, **({"marks": marks} if marks else {})}
            if out and out[-1]["type"] == "text" and out[-1].get("marks") == node.get("marks"): out[-1]["t"] += text
            else: out.append(node)
        elif kind == "link":
            url, inner = safe_url(item.get("url")), _inlines(item.get("inlines"), budget, in_link=True)
            if not inner: inner = [{"type": "text", "t": url or ""}] if url else []
            if url and inner and budget.take(): out.append({"type": "link", "url": url, "inlines": inner})
            else:  # an unsafe link keeps its text, never its target
                for node in inner:
                    if out and node["type"] == "text" and out[-1]["type"] == "text" and out[-1].get("marks") == node.get("marks"): out[-1]["t"] += node["t"]
                    else: out.append(node)
        elif kind == "mention":
            label = clean_text(item.get("label", ""), hidden=True).strip()[:200]
            if label and budget.take(len(label)):
                url = safe_url(item.get("url"))
                out.append({"type": "mention", "kind": item.get("kind") if item.get("kind") in ("user", "page", "issue", "date") else "page", "label": label, **({"url": url} if url else {})})
        elif kind == "break":
            if out and out[-1]["type"] != "break" and budget.take(): out.append({"type": "break"})
    # Trim the edges only; spaces between marked runs ("a **b** c") are content.
    while out and (out[-1]["type"] == "break" or (out[-1]["type"] == "text" and not out[-1]["t"].strip())): out.pop()
    while out and (out[0]["type"] == "break" or (out[0]["type"] == "text" and not out[0]["t"].strip())): out.pop(0)
    if out and out[0]["type"] == "text": out[0]["t"] = out[0]["t"].lstrip()
    if out and out[-1]["type"] == "text": out[-1]["t"] = out[-1]["t"].rstrip()
    return [node for node in out if node["type"] != "text" or node["t"]]
def _text_of(block):
    """The plain text of a block, for content nested deeper than the depth limit."""
    parts = []
    def walk(value):
        if isinstance(value, dict):
            if value.get("type") == "text": parts.append(value.get("t", ""))
            elif value.get("type") == "mention": parts.append(value.get("label", ""))
            elif value.get("type") == "code": parts.append(value.get("text", ""))
            for key in ("inlines", "blocks", "summary", "items", "header", "rows", "columns"):
                if key in value: walk(value[key])
        elif isinstance(value, list):
            for item in value: walk(item)
    walk(block)
    return " ".join(part for part in parts if part).strip()
def _blocks(items, budget, depth):
    out = []
    for block in items or []:
        if budget.nodes >= LIMITS["nodes"] or budget.chars >= LIMITS["chars"]: budget.cut_blocks += 1; continue
        kind = block.get("type")
        if depth >= LIMITS["depth"] and kind not in ("paragraph", "heading", "code", "rule", "ref"):
            text = _text_of(block)
            if text: block = {"type": "paragraph", "inlines": [{"type": "text", "t": text}]}; kind = "paragraph"
            else: continue
        if kind in ("heading", "paragraph"):
            inlines = _inlines(block.get("inlines"), budget)
            if not inlines or not budget.take(): continue
            node = {"type": kind, "inlines": inlines}
            if kind == "heading": node = {"type": "heading", "level": max(1, min(LIMITS["headingLevel"], int(block.get("level") or 1))), "inlines": inlines}
            out.append(node)
        elif kind == "list":
            items_out = []
            for item in block.get("items") or []:
                inner = _blocks(item.get("blocks"), budget, depth + 1)
                if inner or item.get("checked") is not None:
                    items_out.append({**({"checked": bool(item["checked"])} if item.get("checked") is not None else {}), "blocks": inner})
            if items_out and budget.take():
                node = {"type": "list", "ordered": bool(block.get("ordered")), "items": items_out}
                if block.get("ordered") and isinstance(block.get("start"), int) and block["start"] != 1: node["start"] = block["start"]
                out.append(node)
        elif kind in ("quote", "callout"):
            inner = _blocks(block.get("blocks"), budget, depth + 1)
            if inner and budget.take():
                out.append({"type": "quote", "blocks": inner} if kind == "quote" else {"type": "callout", "tone": block.get("tone") if block.get("tone") in CONFIG["calloutTones"] else "info", "blocks": inner})
        elif kind == "details":
            inner, summary = _blocks(block.get("blocks"), budget, depth + 1), _inlines(block.get("summary"), budget)
            if inner and budget.take(): out.append({"type": "details", "summary": summary or [{"type": "text", "t": "Details"}], "blocks": inner})
        elif kind == "code":
            text = clean_text(block.get("text", "")).rstrip("\n")
            if not text.strip(): continue
            lines = text.split("\n")
            if len(lines) > LIMITS["codeLines"]: budget.cut_chars += sum(len(line) + 1 for line in lines[LIMITS["codeLines"]:]); text = "\n".join(lines[: LIMITS["codeLines"]])
            room = LIMITS["chars"] - budget.chars
            if len(text) > room: budget.cut_chars += len(text) - room; text = text[: max(room, 0)]
            if text and budget.take(len(text)):
                language = str(block.get("language") or "").strip().lower()[:20]
                out.append({"type": "code", "text": text, **({"language": language} if language else {}), **({"lines": True} if block.get("lines") else {})})
        elif kind == "table":
            columns = LIMITS["tableColumns"]
            def cells(row):
                values = []
                for cell in (row or [])[:columns]:
                    inlines = _inlines(cell, budget)
                    if inlines and inlines[-1]["type"] == "text" and len(inlines[-1]["t"]) > LIMITS["cellChars"]: inlines[-1]["t"] = inlines[-1]["t"][: LIMITS["cellChars"]] + "…"
                    values.append(inlines)
                return values
            header = cells(block.get("header"))
            rows = [cells(row) for row in (block.get("rows") or [])[: LIMITS["tableRows"]]]
            budget.cut_blocks += max(0, len(block.get("rows") or []) - LIMITS["tableRows"])
            width = max([len(header)] + [len(row) for row in rows] + [0])
            if width and budget.take():
                pad = lambda row: row + [[] for _ in range(width - len(row))]
                node = {"type": "table", "header": pad(header) if header else [], "rows": [pad(row) for row in rows]}
                align = [value if value in ("left", "center", "right") else None for value in (block.get("align") or [])][:width]
                if any(align): node["align"] = align + [None] * (width - len(align))
                out.append(node)
        elif kind == "rule":
            if out and out[-1]["type"] != "rule" and budget.take(): out.append({"type": "rule"})
        elif kind == "columns":
            columns = [inner for inner in (_blocks(column, budget, depth + 1) for column in block.get("columns") or []) if inner]
            if len(columns) == 1: out.extend(columns[0])
            elif columns and budget.take(): out.append({"type": "columns", "columns": columns})
        elif kind == "ref":
            title = clean_text(str(block.get("title") or ""), hidden=True).strip()[:200]
            ref_kind = block.get("kind") if block.get("kind") in ("page", "database", "file", "image", "embed") else "page"
            url = safe_url(block.get("url"))
            if (title or url) and budget.take(len(title)):
                out.append({"type": "ref", "kind": ref_kind, "title": title or CONFIG["labels"]["refKinds"][ref_kind], **({"url": url} if url else {})})
    while out and out[-1]["type"] == "rule": out.pop()
    while out and out[0]["type"] == "rule": out.pop(0)
    return out
def finish(blocks):
    """The final document: limits applied, empty nodes dropped, truncation recorded."""
    budget = _Budget()
    out = _blocks(blocks, budget, 0)
    doc = {"v": 1, "blocks": out}
    if budget.cut_blocks or budget.cut_chars: doc["truncated"] = {"blocks": budget.cut_blocks, "chars": budget.cut_chars}
    return doc
