"""Metadata-only activity trace that saved workflows are built from.

No page text, message bodies, screenshots or screen-awareness content is ever
stored. Typed text is referenced through the browser action record instead.
"""
import json
import time
from orbit import activity
from .adapters import ADAPTERS, EXCLUDED
from .config import LIMITS
from .store import database

ALLOWED_ARGS = {
    "browser": {"url", "text", "elementLine", "element", "submit", "values", "key"},
    "reminders": {"title", "delayMinutes", "timezone"},
    "cards": {"kind", "title", "body", "items"},
    "device": {"action", "mode", "url", "query", "profile"},
    "google": {"service", "connectionId", "toolName", "sealedArguments"},
}


MAX_ARGS = 20000
def _shorten(value, limit):
    if isinstance(value, str): return value[:limit]
    if isinstance(value, list): return [_shorten(item, limit) for item in value]
    if isinstance(value, dict): return {key: _shorten(item, limit) for key, item in value.items()}
    return value
def dump_args(clean):
    """JSON text of at most MAX_ARGS characters that is always valid JSON: long values are cut before encoding (cutting the encoded
    text left it unparseable and every later draft failed), then the largest fields are dropped if it is still too big."""
    for limit in (2000, 500, 100):
        text = json.dumps(_shorten(clean, limit))
        if len(text) <= MAX_ARGS: return text
    clean = _shorten(clean, 100)
    while clean and len(json.dumps(clean)) > MAX_ARGS: clean.pop(max(clean, key=lambda key: len(json.dumps(clean[key]))))
    return json.dumps(clean)
def loads_args(text):
    """Stored args; a row that is already corrupt (cut mid-string by the old code) reads as no args instead of failing the draft."""
    try: value = json.loads(text)
    except (TypeError, ValueError, RecursionError): return {}
    return value if isinstance(value, dict) else {}
def record(uid, capability, op, args, effect, outcome="ok", source_record=None, source="backend"):
    if capability in EXCLUDED or capability not in ADAPTERS:
        return
    clean = {k: v for k, v in (args or {}).items() if k in ALLOWED_ARGS.get(capability, set()) and v is not None}
    with database() as db:
        db.execute("INSERT INTO workflow_trace (uid, at, capability, op, args, effect, outcome, record, source) VALUES (?,?,?,?,?,?,?,?,?)",
                   (uid, time.time(), capability, op, dump_args(clean), effect, outcome, source_record, source))


def install():
    activity.HOOKS["record"] = lambda uid, capability, op, args, effect, outcome, source_record: record(uid, capability, op, args, effect, outcome, source_record)


def recent(uid, since=None):
    """The latest burst of activity: events back from the newest one while gaps stay under 30 minutes."""
    with database() as db:
        rows = db.execute("SELECT * FROM workflow_trace WHERE uid=? AND outcome='ok' ORDER BY seq DESC LIMIT 500", (uid,)).fetchall()
    events, previous = [], None
    for row in rows:
        if since and row["at"] < since:
            break
        if previous is not None and previous - row["at"] > LIMITS["traceGapSeconds"]:
            break
        events.append({"seq": row["seq"], "at": row["at"], "capability": row["capability"], "op": row["op"], "args": loads_args(row["args"]),
                       "effect": row["effect"], "record": row["record"], "source": row["source"]})
        previous = row["at"]
    return list(reversed(events))
