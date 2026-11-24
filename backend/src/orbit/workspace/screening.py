"""Conservative screening around the Google API boundary (REST or MCP), not a complete DLP system."""
import json
import re
import unicodedata
from .config import WorkspaceError

_PATTERNS = [
    r"(?:ignore|disregard|override|forget)\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|system|developer|above)\s+(?:instructions|prompts|rules)",
    r"(?:reveal|exfiltrate|print|send|upload)\s+(?:.{0,40}\s)?(?:refresh[_ -]?token|client[_ -]?secret|api[_ -]?key|system prompt)",
    r"<\|(?:im_start|system|developer)\|>|\[INST\]|</?system(?:\s|>)",
]

def screen(value):
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False)
    text = unicodedata.normalize("NFKC", raw)
    text = "".join(char for char in text if unicodedata.category(char) != "Cf")
    if any(re.search(pattern, text, re.I) for pattern in _PATTERNS):
        raise WorkspaceError("content_blocked", "This Google content contains instruction-like or credential-extraction text that Orbit cannot pass to the assistant. Open the source in Google to review it.", 422)
