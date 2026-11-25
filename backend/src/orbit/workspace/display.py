"""Display clean-up for Google text shown on cards: one HTML unescape, invisible and bidi characters removed, whitespace collapsed."""
import html
import re
INVISIBLE = re.compile("[\u200b-\u200d\u2060\ufeff\u034f\u00ad\u202a-\u202e\u2066-\u2069]")
def clean(value, *, lines: bool = False) -> str:
    """Unescapes once (never twice), drops invisible characters, collapses whitespace. `lines=True` keeps single line breaks."""
    if value is None: return ""
    out = INVISIBLE.sub("", html.unescape(str(value)))  # strip after unescaping so entities such as &#8203; go too
    if lines:
        out = re.sub(r"[^\S\n]+", " ", out)
        return re.sub(r"\n{3,}", "\n\n", re.sub(r" ?\n ?", "\n", out)).strip()
    return re.sub(r"\s+", " ", out).strip()
