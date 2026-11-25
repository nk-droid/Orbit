"""Checks the server applies before anything becomes a memory (design §6.3 and §6.6). Pure functions, no I/O."""
import re
import unicodedata

STOP = set("""a an and are as at be been but by do does for from had has have i i'm im is it it's its me my of on or our so that the
their them they this to was we were will with you your am just really also very about into than then there these those in on up out off over under""".split())
WORD = re.compile(r"[a-z0-9']+")

def words(text: str) -> list[str]:
    """Lower-cased significant words, with accents folded and possessive/plural noise removed."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    out = []
    for token in WORD.findall(folded):
        token = token.strip("'")
        if token.endswith("'s"): token = token[:-2]
        if token and token not in STOP:
            out.append(token)
    return out

def overlap(fact: str, source: str) -> float:
    """Share of the fact's significant words that appear in the source text. 1.0 for a fact with no significant words is avoided (0.0)."""
    mine = set(words(fact))
    if not mine:
        return 0.0
    theirs = set(words(source))
    # Treat simple plural/singular forms as the same word.
    def seen(word): return word in theirs or word.rstrip("s") in theirs or word + "s" in theirs
    return sum(1 for word in mine if seen(word)) / len(mine)

def supported(fact: str, sources: list[str], minimum: float) -> bool:
    return any(overlap(fact, source) >= minimum for source in sources)

def anchored(fact: str, evidence: str) -> bool:
    """Every name (a capitalised word after the first) and every number in the fact must appear in the evidence, so a
    learned fact can paraphrase the user's words but can't invent who, where or how much."""
    tokens = re.findall(r"[\w'-]+", fact)
    said = evidence.lower()
    for index, token in enumerate(tokens):
        name = index > 0 and len(token) > 1 and token[0].isupper()
        if (name or any(ch.isdigit() for ch in token)) and token.lower() not in said:
            return False
    return True

def quoted(evidence: str, sources: list[str]) -> bool:
    """The evidence must be the user's own words: present, after whitespace and case folding, in one user turn."""
    def norm(text): return " ".join(unicodedata.normalize("NFKC", text).lower().split())
    needle = norm(evidence)
    return len(needle) >= 3 and any(needle in norm(source) for source in sources)

def luhn(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for index, char in enumerate(digits):
        value = int(char)
        if index % 2 == parity:
            value *= 2
            if value > 9: value -= 9
        total += value
    return total % 10 == 0

CARD = re.compile(r"(?:\d[ -]?){13,19}")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b")
CODE_WORDS = re.compile(r"\b(?:otp|one[- ]time|passcode|pass code|pin|verification code|security code|2fa|cvv|cvc)\b", re.I)
SHORT_NUMBER = re.compile(r"\b\d{3,8}\b")
SECRET_WORDS = re.compile(r"\b(?:password|passwd|pwd|passphrase|secret key|api key|private key|recovery phrase|seed phrase)\b", re.I)
TOKENS = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAIza[0-9A-Za-z_\-]{30,}|\bsk-[A-Za-z0-9_\-]{16,}|\bgh[pousr]_[A-Za-z0-9_\-]{30,}|\bxox[abpr]-[A-Za-z0-9-]{10,}|\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.")
IDS = re.compile(r"\b\d{3}-\d{2}-\d{4}\b|\b\d{4}\s?\d{4}\s?\d{4}\b|\b[A-Z]{5}\d{4}[A-Z]\b|\b[A-Z]\d{7}\b|\bpassport\b|\baadhaar\b|\bsocial security\b|\bpan card\b", re.I)

# Look-alike letters (Cyrillic and Greek) that people use to slip a word past a Latin-letter check.
_CONFUSABLES = str.maketrans({**dict(zip("авекмнорстухіјѕԁԛԝ", "abekmhopctuxijsdqw")), **dict(zip("АВЕКМНОРСТХУІЈЅ", "ABEKMHOPCTXYIJS")),
                              **dict(zip("αβεικνορτυχ", "abeiknoptux")), **dict(zip("ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ", "ABEZHIKMNOPTYX"))})
_SEPARATED_DIGITS = re.compile(r"(?<=\d)[.\s\-_/\u00a0]+(?=\d)")
def normalize(text: str) -> str:
    """The copy the checks read: NFKC (fullwidth to ASCII), invisible format characters (category Cf: zero-width, bidi) removed,
    Cyrillic and Greek look-alikes mapped to Latin. The stored text is never changed."""
    folded = unicodedata.normalize("NFKC", text or "")
    return "".join(char for char in folded if unicodedata.category(char) != "Cf").translate(_CONFUSABLES)
def sensitive(text: str) -> str | None:
    """A reason when the text looks like a credential, code, card, bank or ID number; otherwise None."""
    text = normalize(text)
    if TOKENS.search(text): return "key or token"
    if SECRET_WORDS.search(text): return "password or secret"
    for match in CARD.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and luhn(digits): return "payment card number"
    # Card numbers written with dots, slashes, underscores, NBSP or runs of spaces and dashes between the digits.
    for match in re.finditer(r"\d(?:[.\s\-_/\u00a0]*\d){12,18}", text):
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and luhn(digits): return "payment card number"
        if len(digits) > 19:
            for start in range(len(digits) - 12):
                if any(luhn(digits[start:start + size]) for size in range(13, 20) if start + size <= len(digits)): return "payment card number"
    squeezed = _SEPARATED_DIGITS.sub("", text)
    if IBAN.search(text.upper().replace("-", " ")) and re.search(r"\d{6,}", text.replace(" ", "")): return "bank account number"
    if CODE_WORDS.search(text) and (SHORT_NUMBER.search(text) or SHORT_NUMBER.search(squeezed)): return "one-time code or PIN"
    if IDS.search(text) or IDS.search(squeezed): return "identity document number"
    return None

BLOCKED = {
    "health": r"\b(?:health|diagnos\w*|disease|illness|sick|pregnan\w*|blood pressure|diabet\w*|cancer|depress\w*|anxiety|adhd|autis\w*|therap\w*|medicat\w*|medicine|prescri\w*|allerg\w*|surgery|doctor|hospital|mental|disorder|symptom\w*|asthma|hiv|std|period|fertility|weight loss)\b",
    "sexuality": r"\b(?:gay|lesbian|bisexual|queer|straight|transgender|trans|sexual\w*|sex life|asexual|non-binary|nonbinary)\b",
    "religion": r"\b(?:religio\w*|christian|muslim|islam|hindu|sikh|jain|buddhis\w*|jewish|judaism|atheis\w*|church|mosque|temple|pray\w*|worship)\b",
    "politics": r"\b(?:politic\w*|vote[ds]?|voting|democrat\w*|republican\w*|bjp|congress party|labou?r party|tory|conservative|liberal|left-wing|right-wing|socialist|communist)\b",
    "ethnicity": r"\b(?:ethnic\w*|race|racial|caste)\b",
    "finance": r"\b(?:salary|income|debt|loan|mortgage|credit score|bank balance|net worth|savings|invest\w*|stocks?|crypto\w*|earn\w*|paid \d|tax(?:es)?)\b",
    "exact_address": r"\b\d{1,5}\s+\w+(?:\s\w+)?\s(?:street|st|road|rd|avenue|ave|lane|ln|drive|dr|cross|main|block|sector|nagar|layout)\b|\b(?:flat|apartment|apt|house|door)\s*(?:no\.?|number|#)?\s*\d+|\b\d{6}\b",
}
BLOCKED_RE = {name: re.compile(pattern, re.I) for name, pattern in BLOCKED.items()}

def blocked(text: str, category: str | None, blocked_categories: list[str]) -> str | None:
    """For automatic learning only: a blocked category named by the model, or detected in the text."""
    if category and category in blocked_categories: return category
    text = normalize(text)
    for name, pattern in BLOCKED_RE.items():
        if name in blocked_categories and pattern.search(text): return name
    if sensitive(text): return "credentials"
    return None

def rank(query: str, items: list[dict], limit: int) -> list[dict]:
    """Word overlap with the query, ties broken by recency. No model, no embeddings."""
    asked = set(words(query))
    scored = []
    for item in items:
        mine = set(words(item["text"]))
        hits = len(asked & mine) + sum(0.5 for word in asked if any(other.startswith(word) or word.startswith(other) for other in mine if other != word and len(word) > 3))
        if hits:
            scored.append((hits, item.get("lastUsedAt") or item.get("updatedAt") or "", item))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in scored[:limit]]
