"""Rich text for cards (spec: .kiro/specs/rich-text). Every function returns a finished document
({"v": 1, "blocks": [...]}) that obeys shared/schemas/rich-text.schema.json and the limits in shared/config/rich-text.json.
Parsing never raises: broken input degrades to plain text."""
import re
from . import chat as _chat, html as _html, markdown as _markdown, notion as _notion
from .limits import CONFIG, finish, strip_ansi
def _safe(build, fallback):
    """`fallback` is the plain text to show if parsing fails, or a function that makes it (it can fail too, so it runs here)."""
    try: return finish(build())
    except Exception:  # RecursionError included
        try:
            text = fallback() if callable(fallback) else fallback
            return finish([{"type": "paragraph", "inlines": [{"type": "text", "t": text}]}]) if text else finish([])
        except Exception: return finish([])
def from_markdown(text, soft_breaks=True, github_repo=None):
    return _safe(lambda: _markdown.to_blocks(text, soft_breaks, github_repo), text)
def from_notion(text, title=None, url=None): return _safe(lambda: _notion.to_blocks(text, title, url), text)
def from_html(value): return _safe(lambda: _html.to_blocks(value), lambda: _html.text_of(_html.parse(value)) if value else "")
def from_chat(text): return _safe(lambda: _chat.to_blocks(text), text)
def from_plain(text):
    """Plain text: blank lines split paragraphs, single line breaks stay breaks."""
    def build():
        out = []
        for paragraph in re.split(r"\n\s*\n", (text or "").replace("\r\n", "\n")):
            lines = [line for line in paragraph.split("\n")]
            inlines = []
            for index, line in enumerate(lines):
                if index: inlines.append({"type": "break"})
                inlines.append({"type": "text", "t": line})
            if paragraph.strip(): out.append({"type": "paragraph", "inlines": inlines})
        return out
    return _safe(build, text)
def code_language(path):
    """A display hint for a file: diff, json, markdown, log, or the extension."""
    name = (path or "").lower().rsplit("/", 1)[-1]
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    for language, extensions in CONFIG["codeLanguages"].items():
        if ext in extensions: return language
    return ext[:20] or None
def is_markdown(path): return code_language(path) == "markdown"
__all__ = ["from_markdown", "from_notion", "from_html", "from_chat", "from_plain", "code_language", "is_markdown", "strip_ansi", "CONFIG"]
