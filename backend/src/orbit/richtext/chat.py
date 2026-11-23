"""Google Chat message markup to the rich text tree (spec §5.1): *bold*, _italic_, ~strike~, `code`, ```blocks```,
<users/…> mentions and <url|label> links. Line breaks are kept."""
import re
INLINE = re.compile(r"(?P<code>`[^`\n]+`)|(?P<bold>(?<![\w*])\*(?=\S)[^*\n]+?(?<=\S)\*(?![\w*]))|(?P<italic>(?<![\w_])_(?=\S)[^_\n]+?(?<=\S)_(?![\w_]))"
                    r"|(?P<strike>(?<![\w~])~(?=\S)[^~\n]+?(?<=\S)~(?![\w~]))|(?P<user><users/(?:\d+|all)>)|(?P<link><(?P<href>https?://[^|>\s]+)(?:\|(?P<label>[^>]+))?>)|(?P<url>https?://[^\s<>]+[^\s<>.,;:!?)\]])")
def inlines(text, marks=()):
    out, last = [], 0
    def plain(value):
        lines = value.split("\n")
        for index, line in enumerate(lines):
            if index: out.append({"type": "break"})
            if line: out.append({"type": "text", "t": line, **({"marks": list(marks)} if marks else {})})
    for match in INLINE.finditer(text):
        plain(text[last:match.start()]); last = match.end()
        kind = match.lastgroup
        if kind == "code": out.append({"type": "text", "t": match.group(0)[1:-1], "marks": sorted(set(marks) | {"code"})})
        elif kind in ("bold", "italic", "strike"): out.extend(inlines(match.group(0)[1:-1], tuple(sorted(set(marks) | {kind}))))
        elif kind == "user": out.append({"type": "mention", "kind": "user", "label": "@all" if match.group(0).endswith("all>") else "@someone"})
        elif kind == "link": out.append({"type": "link", "url": match.group("href"), "inlines": [{"type": "text", "t": match.group("label") or match.group("href")}]})
        else: out.append({"type": "link", "url": match.group(0), "inlines": [{"type": "text", "t": match.group(0)}]})
    plain(text[last:])
    return out
def to_blocks(text):
    out = []
    for index, part in enumerate(re.split(r"```", text or "")):
        if index % 2: out.append({"type": "code", "text": part.strip("\n")}); continue
        for paragraph in re.split(r"\n{2,}", part):
            if paragraph.strip(): out.append({"type": "paragraph", "inlines": inlines(paragraph.strip("\n"))})
    return out
