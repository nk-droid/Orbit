"""Find the same element again on a fresh page, by role and accessible name. Never guesses."""
import re

_LINE = re.compile(r"^(\s*)-\s+(.*?)\s*\[ref=((?:f\d+)?e\d+)\]")
_ATTR = re.compile(r"\s*\[[^\]]*\]")
_ROLE = re.compile(r'^([a-zA-Z][\w-]*)(?:\s+"(.*)")?')
_TEXT = re.compile(r'^\s*-\s+(?:text|heading|paragraph)(?::\s*|\s+")(.+?)"?(?:\s*\[|$)')


def parse_line(line):
    """`button "Apply now"` → ("button", "Apply now")."""
    match = _ROLE.match((line or "").strip())
    return (match.group(1).lower(), match.group(2) or "") if match else ("", "")


def matcher_from_line(line):
    role, name = parse_line(line)
    return {"role": role, "name": name, "match": "exact"}


def candidates(snapshot):
    """(ref, role, name, context) for each element; context is the nearest preceding heading or text."""
    rows, context = [], ""
    for raw in (snapshot or "").splitlines():
        text = _TEXT.match(raw)
        match = _LINE.match(raw)
        if match:
            role, name = parse_line(_ATTR.sub("", match.group(2)).rstrip(":"))
            rows.append((match.group(3), role, name, context))
            if role == "heading" and name:
                context = name
        elif text:
            context = text.group(1).strip()
    return rows


def find(snapshot, matcher):
    """Return (ref, count). ref is set only when exactly one candidate fits."""
    role, name = matcher.get("role", "").lower(), matcher.get("name", "")
    how = matcher.get("match", "exact")
    def fits(candidate):
        if how == "exact":
            return candidate == name
        if how == "icase":
            return candidate.casefold() == name.casefold()
        return name.casefold() in candidate.casefold()
    found = [row for row in candidates(snapshot) if row[1] == role and fits(row[2])]
    if matcher.get("near"):
        near = matcher["near"].casefold()
        found = [row for row in found if near in row[3].casefold()]
    if "nth" in matcher and len(found) > 1:
        index = matcher["nth"]
        found = [found[index]] if isinstance(index, int) and 0 <= index < len(found) else []
    return (found[0][0] if len(found) == 1 else None), len(found)
